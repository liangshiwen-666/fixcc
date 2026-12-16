"""Infer suggestions the compiler did not provide.

GCC and Clang only offer a ``did you mean`` when their own spellchecker finds a
candidate within its (short) edit distance.  When it gives up — and for compilers
such as MSVC that never suggest anything — fixcc can still look at the *source*
and find a declared name one edit away from the one that was used.

The inference is deliberately narrow:

* the candidate must be a **declaration** (a type, then a name, then ``(``,
  ``=``, ``;``, ``[`` or ``,``) — never a use, so ``return foo(1);`` is not a
  declaration of ``foo``;
* the distance must be exactly 1 (Damerau-Levenshtein, so ``mian``/``main`` is
  one transposition);
* declarations in the same file win over declarations elsewhere.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

from .model import Diagnostic, FixCcError, FixIt, SourceFile, Span

#: Keywords that start a statement, not a declaration.
_STATEMENT_KEYWORDS = (
    "return|if|while|for|switch|else|do|case|sizeof|goto|break|continue|default"
)

#: A declaration line: at least one type token, then the name.
_DECLARATION_RE = re.compile(
    r"(?m)^[ \t]*(?!" + _STATEMENT_KEYWORDS + r"\b)"
    r"(?:[A-Za-z_][A-Za-z0-9_]*[ \t*]+)+"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_]*)[ \t]*(?=[\(=;,\[])"
)

_IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

#: Type keywords, longest first so ``unsigned`` wins over ``signed``.
_TYPE_KEYWORDS = (
    "unsigned",
    "signed",
    "double",
    "float",
    "void",
    "char",
    "int",
    "long",
    "short",
    "bool",
)

#: Messages that name a missing identifier, in GCC/Clang/MSVC wording.
_MISSING_PATTERNS = (
    re.compile(
        r"['‘](?P<name>[A-Za-z_][A-Za-z0-9_]*)['’]?\s*:?\s*undeclared", re.IGNORECASE
    ),
    re.compile(r"undeclared identifier\s+['‘](?P<name>[^'’]+)['’]", re.IGNORECASE),
    re.compile(r"has no member named\s+['‘](?P<name>[^'’]+)['’]", re.IGNORECASE),
    re.compile(r"unknown type name\s+['‘](?P<name>[^'’]+)['’]", re.IGNORECASE),
    re.compile(r"use of undeclared identifier\s+['‘](?P<name>[^'’]+)['’]", re.IGNORECASE),
)

#: MSVC error codes whose message names the identifier that is missing,
#: regardless of the UI language.  English C2065 says
#: ``'ame': undeclared identifier``; the localized message only changes the
#: wording, not the code or the quoted name.
_MSVC_NAME_CODES = frozenset({"C2065", "C3861", "C4013", "C2039", "C2653"})

_CODE_RE = re.compile(r"\[(C\d+)\]\s*$")

_QUOTED_NAME_RE = re.compile(r"['‘“](?P<name>[A-Za-z_][A-Za-z0-9_]*)['’”“]")


class Declaration:
    """One declared name, with its exact byte position."""

    __slots__ = ("path", "line", "byte_column", "length", "name")

    def __init__(self, path, line, byte_column, length, name):
        self.path = path
        self.line = line
        self.byte_column = byte_column
        self.length = length
        self.name = name

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Declaration {self.name} at {self.path}:{self.line}:{self.byte_column}>"


def damerau_levenshtein(a: str, b: str) -> int:
    """Edit distance with transposition (``mian`` -> ``main`` is 1)."""
    if a == b:
        return 0
    rows, cols = len(a) + 1, len(b) + 1
    table = [[0] * cols for _ in range(rows)]
    for i in range(rows):
        table[i][0] = i
    for j in range(cols):
        table[0][j] = j
    for i in range(1, rows):
        for j in range(1, cols):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            table[i][j] = min(
                table[i - 1][j] + 1,
                table[i][j - 1] + 1,
                table[i - 1][j - 1] + cost,
            )
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                table[i][j] = min(table[i][j], table[i - 2][j - 2] + 1)
    return table[rows - 1][cols - 1]


def _line_and_column(text: str, index: int) -> Tuple[int, int]:
    line = text.count("\n", 0, index) + 1
    line_start = text.rfind("\n", 0, index) + 1
    return line, len(text[line_start:index].encode("utf-8")) + 1


def declarations(path: str) -> List[Declaration]:
    """Every declaration in ``path`` (empty when the file cannot be read)."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return []

    found: List[Declaration] = []
    for match in _DECLARATION_RE.finditer(text):
        name = match.group("name")
        line, column = _line_and_column(text, match.start("name"))
        found.append(Declaration(path, line, column, len(name.encode("utf-8")), name))
    return found


def missing_name(message: str) -> Optional[str]:
    """Extract the identifier a diagnostic says is missing."""
    code_match = _CODE_RE.search(message)
    if code_match and code_match.group(1) in _MSVC_NAME_CODES:
        quoted = _QUOTED_NAME_RE.search(message)
        if quoted:
            return quoted.group("name")
    for pattern in _MISSING_PATTERNS:
        match = pattern.search(message)
        if match:
            return match.group("name")
    return None


def _align_to_target(diagnostic: Diagnostic, target: str) -> None:
    """Point a column-less diagnostic at the identifier it names.

    MSVC's classic format reports only the line; ``/diagnostics:column`` adds
    the column, but a user-supplied command may still omit it.  If the
    position does not already hold ``target``, move it to the first whole-word
    occurrence on the reported line.
    """
    try:
        source = SourceFile.load(diagnostic.file)
    except OSError:
        return
    try:
        length = identifier_length(source, diagnostic.line, diagnostic.byte_column)
        start = source.offset(diagnostic.line, diagnostic.byte_column)
    except FixCcError:
        return
    here = source.data[start : start + length].decode("utf-8", errors="replace")
    if here == target:
        return
    line_text = source.line_text(diagnostic.line)
    match = re.search(
        r"(?<![A-Za-z0-9_])" + re.escape(target) + r"(?![A-Za-z0-9_])", line_text
    )
    if match:
        diagnostic.byte_column = len(line_text[: match.start()].encode("utf-8")) + 1


def score(candidate: str, target: str) -> Tuple[int, int]:
    """Rank a candidate: edit distance first, then length difference.

    The length difference breaks ties such as ``nxxx`` -> ``name`` (same length)
    versus ``nxxx`` -> ``x`` (much shorter), which are the same edit distance.
    """
    return (
        damerau_levenshtein(candidate, target),
        abs(len(candidate) - len(target)),
    )


def near_miss(
    target: str, candidates: Sequence[Declaration], max_distance: int = 1
) -> List[Declaration]:
    """Declarations within ``max_distance`` of ``target``, closest first."""
    scored = []
    for candidate in candidates:
        if candidate.name == target:
            continue
        distance = damerau_levenshtein(candidate.name, target)
        if 0 < distance <= max_distance:
            scored.append((score(candidate.name, target), candidate))
    scored.sort(key=lambda item: (item[0], item[1].path, item[1].line))
    return [candidate for _, candidate in scored]


def identifier_length(source: SourceFile, line: int, byte_column: int) -> int:
    """Length in bytes of the identifier starting at ``(line, byte_column)``."""
    start, end = source.line_bounds(line)
    offset = source.offset(line, byte_column)
    match = _IDENTIFIER_RE.match(source.data[offset:end].decode("utf-8", errors="replace"))
    return len(match.group(0).encode("utf-8")) if match else 0


def enrich(
    diagnostics: Sequence[Diagnostic],
    paths: Sequence[str],
    max_distance: int = 1,
) -> List[Diagnostic]:
    """Attach inferred fixits to diagnostics that have none.

    A diagnostic such as ``'ame' undeclared`` with no ``did you mean`` gets a
    fixit that replaces the identifier at the diagnostic's own position with the
    nearest declared name.  Diagnostics that already carry fixits are untouched.
    """
    cache: Dict[str, List[Declaration]] = {}
    for diagnostic in diagnostics:
        if diagnostic.fixits:
            continue
        target = missing_name(diagnostic.message)
        if not target:
            continue
        _align_to_target(diagnostic, target)

        # A misspelled type is usually a keyword with a stray prefix or suffix
        # (``nmeint`` -> ``int``), which no edit distance would find.
        if diagnostic.message.lower().startswith("unknown type name"):
            for keyword in _TYPE_KEYWORDS:
                if target.endswith(keyword) and target != keyword:
                    _attach(
                        diagnostic,
                        Declaration(
                            diagnostic.file,
                            diagnostic.line,
                            diagnostic.byte_column,
                            len(target.encode("utf-8")),
                            keyword,
                        ),
                    )
                    break
            continue

        pool: List[Declaration] = []
        for path in paths:
            if path not in cache:
                cache[path] = declarations(path)
            pool.extend(cache[path])
        if not pool:
            continue

        candidates = near_miss(target, pool, max_distance)
        if not candidates:
            continue
        same_file = [c for c in candidates if c.path == diagnostic.file]
        best = (same_file or candidates)[0]
        # Refuse a guess when two candidates are equally good: a larger
        # distance is only useful if the winner is unambiguous.
        if len(candidates) > 1 and score(candidates[1].name, target) == score(
            best.name, target
        ):
            continue
        _attach(diagnostic, best)
    return list(diagnostics)


def _attach(diagnostic: Diagnostic, best: Declaration) -> bool:
    """Append an inferred fixit to ``diagnostic``. Returns ``False`` if unsafe."""
    try:
        source = SourceFile.load(diagnostic.file)
    except OSError:
        return False
    length = identifier_length(source, diagnostic.line, diagnostic.byte_column)
    if not length:
        return False

    diagnostic.fixits.append(
        FixIt(
            span=Span(diagnostic.file, diagnostic.line, diagnostic.byte_column, length),
            text=best.name,
            origin="inferred",
        )
    )
    if "did you mean" not in diagnostic.message.lower():
        diagnostic.message = (
            f"{diagnostic.message.rstrip('?')}; did you mean '{best.name}'?"
        )
    return True
