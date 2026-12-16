"""Parsers for GCC's human-readable diagnostics.

Two flavours are supported:

``gcc-text``
    Plain ``gcc -fsyntax-only`` output.  The span is recovered from the
    ``^~~~~`` caret marker that GCC prints under the offending source line, and
    the replacement text comes from ``did you mean 'x'`` in the message.

``gcc-fixits``
    ``gcc -fdiagnostics-parseable-fixits`` output, which appends a machine
    readable line per suggestion::

        fix-it:"a.c":{14:13-14:19}:"finish2"

    This works on far more GCC versions than the JSON format and carries exact
    byte ranges, so it is preferred over ``gcc-text`` whenever present.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from ..model import Diagnostic, FixIt, Span

#: ``file:line:column: error: message``
_HEADER_RE = re.compile(
    r"^(?P<file>.*?):(?P<line>\d+):(?P<column>\d+):\s*"
    r"(?P<kind>fatal error|error|warning|note):\s*(?P<message>.*)$"
)

#: ``   14 |     int r = finish(start + end);``
_SOURCE_RE = re.compile(r"^\s*(?P<line>\d+) \| (?P<content>.*)$")

#: ``      |             ^~~~~~``
_MARKER_RE = re.compile(r"^\s*\| (?P<marker>.*)$")

#: ``fix-it:"a.c":{14:13-14:19}:"finish2"``
_FIXIT_RE = re.compile(
    r'^fix-it:"(?P<file>.*)":\{(?P<l1>\d+):(?P<c1>\d+)-(?P<l2>\d+):(?P<c2>\d+)\}:"(?P<text>.*)"$'
)

#: ``did you mean 'finish2'?`` — locale-dependent quotes (curly in UTF-8 locales)
_DID_YOU_MEAN_RE = re.compile(
    r"did you mean ['‘](?P<text>[^'’]*)['’]", re.IGNORECASE
)

_OCTAL_RE = re.compile(r"\\([0-7]{3})")


def _unescape(raw: str) -> str:
    """Decode C-style escapes in a fix-it line (``\\346``, ``\\"``, ``\\\\``).

    Clang octal-escapes non-ASCII bytes in the file name and quotes in the
    replacement text.  Quote-free identifiers still need the file name, or the
    fix-it cannot be matched to its diagnostic.
    """
    out = bytearray()
    index = 0
    length = len(raw)
    while index < length:
        char = raw[index]
        if char == "\\" and index + 1 < length:
            rest = raw[index + 1 :]
            octal = _OCTAL_RE.match(raw, index)
            if octal:
                out.append(int(octal.group(1), 8))
                index += 4
                continue
            following = rest[0]
            simple = {"n": 10, "t": 9, "r": 13, "\\": 92, '"': 34}
            if following in simple:
                out.append(simple[following])
                index += 2
                continue
        out.extend(char.encode("utf-8"))
        index += 1
    return out.decode("utf-8", errors="replace")


def _byte_column(content: str, char_index: int) -> int:
    """Convert a 0-based character index into a 1-based byte column."""
    return len(content[:char_index].encode("utf-8")) + 1


def _byte_length(content: str, char_index: int, char_count: int) -> int:
    chunk = content[char_index : char_index + char_count]
    return len(chunk.encode("utf-8"))


def _parse_blocks(text: str) -> List[Tuple[Diagnostic, int]]:
    """Parse diagnostics plus their caret spans.

    Returns ``(diagnostic, order)`` pairs where ``order`` is the index of the
    header line, used later to attach ``fix-it:`` lines to the right diagnostic.
    """
    lines = text.splitlines()
    blocks: List[Tuple[Diagnostic, int]] = []
    index = 0

    while index < len(lines):
        header = _HEADER_RE.match(lines[index])
        if not header:
            index += 1
            continue

        message = header.group("message")
        diagnostic = Diagnostic(
            kind=header.group("kind"),
            message=message,
            file=header.group("file"),
            line=int(header.group("line")),
            byte_column=int(header.group("column")),
        )
        order = index
        index += 1

        # Collect the source echo and the caret marker that follow the header.
        source_content: Optional[str] = None
        while index < len(lines):
            candidate = lines[index]
            if _HEADER_RE.match(candidate) or candidate.startswith("fix-it:"):
                break
            source_match = _SOURCE_RE.match(candidate)
            if source_match and source_content is None:
                source_content = source_match.group("content")
                index += 1
                continue
            marker_match = _MARKER_RE.match(candidate)
            if marker_match and source_content is not None:
                marker = marker_match.group("marker")
                caret = marker.find("^")
                if caret != -1:
                    run = 0
                    while caret + run < len(marker) and marker[caret + run] in "^~":
                        run += 1
                    start_col = _byte_column(source_content, caret)
                    length = _byte_length(source_content, caret, run)
                    suggestion = _DID_YOU_MEAN_RE.search(message)
                    text = suggestion.group("text") if suggestion else None
                    if text is not None:
                        diagnostic.fixits.append(
                            FixIt(
                                span=Span(
                                    diagnostic.file, diagnostic.line, start_col, length
                                ),
                                text=text,
                                origin="gcc-text",
                            )
                        )
                index += 1
                continue
            break

        blocks.append((diagnostic, order))
    return blocks


def parse_gcc_text(text: str) -> Optional[List[Diagnostic]]:
    """Parse plain GCC output.  Returns ``None`` when nothing is recognised."""
    if not text.strip():
        return None
    blocks = _parse_blocks(text)
    if not blocks:
        return None
    return [diagnostic for diagnostic, _ in blocks]


def parse_gcc_fixits(text: str) -> Optional[List[Diagnostic]]:
    """Parse ``-fdiagnostics-parseable-fixits`` output.

    Returns ``None`` when the input contains no ``fix-it:`` lines, so that
    :func:`~fixcc.parsers.parse_auto` can fall through to plain text parsing.
    """
    if "fix-it:" not in text:
        return None

    blocks = _parse_blocks(text)
    if not blocks:
        return None

    diagnostics = [diagnostic for diagnostic, _ in blocks]
    orders = [order for _, order in blocks]

    for line_index, line in enumerate(text.splitlines()):
        match = _FIXIT_RE.match(line.strip())
        if not match:
            continue
        file_name = _unescape(match.group("file"))
        start_line = int(match.group("l1"))
        start_col = int(match.group("c1"))
        end_line = int(match.group("l2"))
        end_col = int(match.group("c2"))
        if start_line != end_line:
            # Cross-line replacements are rare and unsafe to apply blindly.
            continue
        length = max(end_col - start_col, 0)

        # Attach to the closest preceding error/warning for the same file.
        # Clang prints the fix-it line after its trailing note ("'finish2'
        # declared here"), not directly after the error it belongs to.
        target = None
        fallback = None
        for position in range(len(orders) - 1, -1, -1):
            if orders[position] <= line_index and diagnostics[position].file == file_name:
                fallback = diagnostics[position]
                if diagnostics[position].kind in ("error", "warning"):
                    target = diagnostics[position]
                    break
        if target is None:
            target = fallback
        if target is None:
            continue

        candidate = FixIt(
            span=Span(file_name, start_line, start_col, length),
            text=_unescape(match.group("text")),
            origin="gcc-fixits",
        )
        # A fix-it line carries the authoritative range, so it replaces any
        # fixit the plain-text pass derived from the caret marker.
        key = (candidate.span.line, candidate.span.byte_column, candidate.text)
        for position, existing in enumerate(target.fixits):
            if (existing.span.line, existing.span.byte_column, existing.text) == key:
                target.fixits[position] = candidate
                break
        else:
            target.fixits.append(candidate)

    return diagnostics
