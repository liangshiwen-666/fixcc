"""Heuristic suggestions for linker errors.

A misspelled function *definition* — ``int mian()`` instead of ``int main()`` —
is a perfectly valid identifier, so the compiler emits **no diagnostic at all**.
The link step then fails with::

    undefined reference to `main'

This module turns that into the same kind of suggestion the compiler would have
produced, so the y/n/e prompt can offer to rename the near-miss definition.
It is deliberately conservative: the candidate must look like a definition (a
type, then a name, then ``(``) and be exactly one Damerau-Levenshtein step away
from the missing symbol — ``mian`` and ``main`` are one transposition apart.
"""

from __future__ import annotations

import re
from typing import Dict, List, Sequence, Tuple

from .model import Diagnostic, FixIt, Span

#: ``undefined reference to `main'`` — GCC uses backtick+quote, clang and the
#: C++ front end use typographic quotes, some toolchains use plain quotes.
_UNDEFINED_RE = re.compile(r"undefined reference to [`‘'\"](?P<name>[^’'\"]+)[’'\"]")

#: MSVC linker errors: ``LNK2019`` (unresolved external) and ``LNK1561``
#: (entry point missing).  Their wording is localized.
_MSVC_LNK_RE = re.compile(r"LNK(?P<code>\d+)\b")

_MSVC_WORD_RE = re.compile(r"[A-Za-z_?][A-Za-z0-9_?@$]*")

#: English filler around the symbol in ``LNK2019: unresolved external symbol
#: foo referenced in function main``; localized messages contain only the
#: symbol and the function name, which are ASCII identifiers.
_MSVC_LNK_NOISE = frozenset(
    {
        "unresolved",
        "external",
        "symbol",
        "referenced",
        "in",
        "function",
        "error",
        "fatal",
        "see",
        "declaration",
        "and",
    }
)

_IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

#: Keywords that start a statement, not a definition. Without this guard
#: ``return foo(1);`` would look like a definition of ``foo``.
_STATEMENT_KEYWORDS = (
    "return|if|while|for|switch|else|do|case|sizeof|goto|break|continue|default"
)

#: A definition line: at least one type token, then the name, then ``(``.
_DEFINITION_RE = re.compile(
    r"(?m)^[ \t]*(?!" + _STATEMENT_KEYWORDS + r"\b)"
    r"(?:[A-Za-z_][A-Za-z0-9_]*[ \t*]+)+"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_]*)[ \t]*\("
)

#: File extensions worth scanning for definitions.
SOURCE_SUFFIXES = (".c", ".cc", ".cpp", ".cxx", ".c++", ".m", ".mm")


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
    """Return the 1-based line and **byte** column of a character index."""
    line = text.count("\n", 0, index) + 1
    line_start = text.rfind("\n", 0, index) + 1
    column = len(text[line_start:index].encode("utf-8")) + 1
    return line, column


def missing_symbols(output: str) -> List[str]:
    """Extract the symbol names the linker could not resolve."""
    seen: Dict[str, None] = {}
    for match in _UNDEFINED_RE.finditer(output):
        seen.setdefault(match.group("name"), None)
    for name in _msvc_missing_symbols(output):
        seen.setdefault(name, None)
    return list(seen)


def _msvc_missing_symbols(output: str) -> List[str]:
    """Symbols named by MSVC's ``LNK2019`` / missing-entry-point errors."""
    found: List[str] = []
    for line in output.splitlines():
        match = _MSVC_LNK_RE.search(line)
        if not match:
            continue
        code = int(match.group("code"))
        if code == 1561:
            # "entry point must be defined" — the CRT looked for main().
            found.append("main")
            continue
        if code != 2019:
            continue
        for word in _MSVC_WORD_RE.findall(line[match.end() :]):
            if word.lower() in _MSVC_LNK_NOISE:
                continue
            # The C compiler decorates symbols with a leading underscore on
            # x86; the definition in the source does not carry it.
            if word.startswith("_"):
                word = word[1:]
            if _IDENTIFIER_RE.fullmatch(word):
                found.append(word)
            break
    return found


def source_files(paths: Sequence[str]) -> List[str]:
    """Keep only the arguments that look like source files."""
    return [path for path in dict.fromkeys(paths) if path.lower().endswith(SOURCE_SUFFIXES)]


def suggest_from_linker(output: str, paths: Sequence[str]) -> List[Diagnostic]:
    """Build suggestions for ``undefined reference`` errors.

    Returns one :class:`Diagnostic` per near-miss definition found. The fixit
    renames the definition to the missing symbol, which is exactly what the
    y/n/e prompt shows as ``'mian' -> 'main'``.
    """
    targets = missing_symbols(output)
    if not targets:
        return []

    # MinGW's startup object references WinMain when no main() is found, so
    # ``int mian()`` reports "undefined reference to WinMain" on Windows.
    # Treat that as "main is missing" so the same suggestion works there.
    if any(name in ("WinMain", "wWinMain") for name in targets) and "main" not in targets:
        targets = list(targets) + ["main"]

    diagnostics: List[Diagnostic] = []
    seen = set()

    for path in source_files(paths):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            continue

        for match in _DEFINITION_RE.finditer(text):
            name = match.group("name")
            for target in targets:
                if name == target:
                    continue
                if damerau_levenshtein(name, target) != 1:
                    continue
                line, column = _line_and_column(text, match.start("name"))
                key = (path, line, column, target)
                if key in seen:
                    continue
                seen.add(key)
                diagnostics.append(
                    Diagnostic(
                        kind="error",
                        message=(
                            f"undefined reference to '{target}'; "
                            f"'{name}' looks like a typo"
                        ),
                        file=path,
                        line=line,
                        byte_column=column,
                        fixits=[
                            FixIt(
                                span=Span(
                                    path, line, column, len(name.encode("utf-8"))
                                ),
                                text=target,
                                origin="linker",
                            )
                        ],
                    )
                )
    return diagnostics
