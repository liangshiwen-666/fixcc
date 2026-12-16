"""Default diagnosis: classify common errors and offer concrete next steps.

A compiler says *what* went wrong but rarely *what to do about it*.  This module
looks at each diagnostic and assigns a category plus a concrete direction, and —
when the fix is safe and unambiguous — attaches a fixit of its own.

Everything here runs **by default**, without any flag, because these are the
mistakes that account for most first-compile failures:

==============================  ==========================================
category                        what fixcc offers
==============================  ==========================================
``missing-include``             insert ``#include <...>`` at the top of the file
``link-library``                add ``-lm`` / ``-pthread`` to the command
``missing-return``              a direction (where the return is missing)
``missing-header``              a direction (check the include path)
``format-mismatch``             a direction (which specifier is wrong)
``uninitialized``               a direction (initialise before use)
``type-mismatch``               a direction (which types differ)
``assignment-as-condition``     a direction (check for ``=`` vs ``==``)
``array-out-of-bounds``         a direction (which indices are valid)
``switch-fallthrough``          a direction (add ``break;`` if unintended)
``namespace-typo``              replace e.g. ``st`` with ``std``
==============================  ==========================================

Only *safe* fixes become fixits.  Inserting an include is safe; guessing a
return value is not, so those cases only get a direction.
"""

from __future__ import annotations

import os
import re
from typing import Dict, List, Optional, Sequence

from .infer import damerau_levenshtein, identifier_length
from .model import Diagnostic, FixIt, SourceFile, Span

#: Function name -> header that declares it.
_FUNCTION_HEADERS: Dict[str, str] = {
    # stdio
    "printf": "stdio.h", "fprintf": "stdio.h", "sprintf": "stdio.h",
    "snprintf": "stdio.h", "vprintf": "stdio.h", "scanf": "stdio.h",
    "fscanf": "stdio.h", "sscanf": "stdio.h", "puts": "stdio.h",
    "putchar": "stdio.h", "getchar": "stdio.h", "gets": "stdio.h",
    "fgets": "stdio.h", "fputs": "stdio.h", "fopen": "stdio.h",
    "fclose": "stdio.h", "fread": "stdio.h", "fwrite": "stdio.h",
    "fseek": "stdio.h", "ftell": "stdio.h", "feof": "stdio.h",
    "perror": "stdio.h", "remove": "stdio.h", "rename": "stdio.h",
    # stdlib
    "malloc": "stdlib.h", "calloc": "stdlib.h", "realloc": "stdlib.h",
    "free": "stdlib.h", "exit": "stdlib.h", "atoi": "stdlib.h",
    "atol": "stdlib.h", "atof": "stdlib.h", "rand": "stdlib.h",
    "srand": "stdlib.h", "qsort": "stdlib.h", "bsearch": "stdlib.h",
    "abs": "stdlib.h", "labs": "stdlib.h", "getenv": "stdlib.h",
    "system": "stdlib.h",
    # string
    "strlen": "string.h", "strcpy": "string.h", "strncpy": "string.h",
    "strcat": "string.h", "strncat": "string.h", "strcmp": "string.h",
    "strncmp": "string.h", "strchr": "string.h", "strrchr": "string.h",
    "strstr": "string.h", "strtok": "string.h", "memcpy": "string.h",
    "memmove": "string.h", "memset": "string.h", "memcmp": "string.h",
    # math
    "sqrt": "math.h", "pow": "math.h", "sin": "math.h", "cos": "math.h",
    "tan": "math.h", "asin": "math.h", "acos": "math.h", "atan": "math.h",
    "atan2": "math.h", "log": "math.h", "log10": "math.h", "log2": "math.h",
    "exp": "math.h", "floor": "math.h", "ceil": "math.h", "fabs": "math.h",
    "round": "math.h", "fmod": "math.h", "fmax": "math.h", "fmin": "math.h",
    # time
    "time": "time.h", "clock": "time.h", "difftime": "time.h",
    "localtime": "time.h", "gmtime": "time.h", "strftime": "time.h",
    # posix
    "open": "fcntl.h", "close": "unistd.h", "read": "unistd.h",
    "write": "unistd.h", "sleep": "unistd.h", "usleep": "unistd.h",
    "getpid": "unistd.h", "unlink": "unistd.h",
}

#: Function name -> linker flag that provides it.
_FUNCTION_LIBS: Dict[str, str] = {
    "sqrt": "-lm", "pow": "-lm", "sin": "-lm", "cos": "-lm", "tan": "-lm",
    "asin": "-lm", "acos": "-lm", "atan": "-lm", "atan2": "-lm",
    "log": "-lm", "log10": "-lm", "log2": "-lm", "exp": "-lm",
    "floor": "-lm", "ceil": "-lm", "fabs": "-lm", "round": "-lm",
    "fmod": "-lm", "fmax": "-lm", "fmin": "-lm",
    "pthread_create": "-pthread", "pthread_join": "-pthread",
    "pthread_mutex_lock": "-pthread", "pthread_mutex_unlock": "-pthread",
}

#: ``implicit declaration of function 'printf'``
_IMPLICIT_RE = re.compile(
    r"implicit declaration of function\s+['‘](?P<name>[A-Za-z_][A-Za-z0-9_]*)['’]",
    re.IGNORECASE,
)

#: C++: ``‘st’ has not been declared`` / ``‘st’ is not a class or namespace``
_NAMESPACE_PATTERNS = (
    # GCC: ‘st’ has not been declared
    re.compile(
        r"['‘](?P<name>[A-Za-z_][A-Za-z0-9_]*)['’]\s*"
        r"(?:has not been declared|is not a class or namespace"
        r"|does not name a type)",
        re.IGNORECASE,
    ),
    # Clang: use of undeclared identifier ‘st’
    re.compile(
        r"use of undeclared identifier\s+['‘](?P<name>[A-Za-z_][A-Za-z0-9_]*)['’]",
        re.IGNORECASE,
    ),
)

#: Namespaces fixcc knows about, used for a distance-1 match.
_KNOWN_NAMESPACES = (
    "std", "chrono", "filesystem", "this_thread", "ios", "os", "sys", "net",
)

#: ``expected ‘,’ or ‘;’ before ‘return’`` / MSVC's ``missing ';' before``
_SEMICOLON_RE = re.compile(
    r"(?:expected|missing)\b[^\n]*['‘];['’][^\n]*\bbefore\b", re.IGNORECASE
)

#: Localized MSVC C2143: ``语法错误: 缺少“;”(在“return”的前面)``
_LOCALIZED_SEMICOLON_RE = re.compile(r"缺少\s*[“'‘];[”'’]")

#: ``array subscript 5 is above array bounds of 'int[3]'``
_ARRAY_BOUNDS_RE = re.compile(
    r"array subscript (?P<index>\d+) is (?:above|outside) array bounds of "
    r"['‘](?P<type>[^'’]*)\[(?P<size>\d+)\]['’]",
    re.IGNORECASE,
)

#: ``undefined reference to `sqrt'``
_UNDEFINED_RE = re.compile(r"undefined reference to\s[`‘'\"](?P<name>[^’'\"]+)[’'\"]")


class Advice:
    """A category plus a concrete direction, and an optional safe fix."""

    __slots__ = ("category", "direction", "fixit_text")

    def __init__(self, category: str, direction: str, fixit_text: Optional[str] = None):
        self.category = category
        self.direction = direction
        self.fixit_text = fixit_text

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Advice {self.category}>"


def classify(diagnostic: Diagnostic) -> Optional[Advice]:
    """Return an :class:`Advice` for ``diagnostic``, or ``None``."""
    message = diagnostic.message
    lowered = message.lower()

    match = _IMPLICIT_RE.search(message)
    if match:
        name = match.group("name")
        header = _FUNCTION_HEADERS.get(name)
        if header:
            return Advice(
                "missing-include",
                f"'{name}' is declared in <{header}>; add the include at the top "
                f"of the file",
                f"#include <{header}>\n",
            )
        return Advice(
            "missing-declaration",
            f"'{name}' is used before it is declared; add a prototype or include "
            f"the header that declares it",
        )

    match = _UNDEFINED_RE.search(message)
    if match:
        name = match.group("name")
        flag = _FUNCTION_LIBS.get(name)
        if flag:
            return Advice(
                "link-library",
                f"'{name}' needs {flag}; add it to the link command",
            )
        return Advice(
            "undefined-symbol",
            f"'{name}' is not defined anywhere; check for a misspelled definition "
            f"or a missing source file",
        )

    match = next(
        (m for m in (p.search(message) for p in _NAMESPACE_PATTERNS) if m), None
    )
    if match:
        name = match.group("name")
        for namespace in _KNOWN_NAMESPACES:
            if name != namespace and damerau_levenshtein(name, namespace) == 1:
                return Advice(
                    "namespace-typo",
                    f"'{name}' is one edit away from the namespace '{namespace}'",
                    namespace,
                )
        return Advice(
            "undeclared-name",
            f"'{name}' is used before it is declared; check the spelling and the "
            f"include",
        )

    if _SEMICOLON_RE.search(message) or _LOCALIZED_SEMICOLON_RE.search(message):
        return Advice(
            "missing-semicolon",
            "the previous statement is missing a ';'; add it at the end of that "
            "line",
        )

    if "control reaches end of non-void function" in lowered:
        return Advice(
            "missing-return",
            "this function returns a value but can fall off the end; add a "
            "return before the closing brace",
        )

    if "no such file or directory" in lowered and "fatal error" in lowered:
        return Advice(
            "missing-header",
            "the header was not found; check the spelling and the include path "
            "(-I)",
        )

    if "format" in lowered and "expects argument" in lowered:
        return Advice(
            "format-mismatch",
            "the conversion specifier and the argument types differ; check the "
            "format string",
        )

    if "used uninitialized" in lowered or "uninitialized" in lowered:
        return Advice(
            "uninitialized",
            "this variable is read before being written; initialise it at the "
            "point of declaration",
        )

    if "suggest parentheses around assignment" in lowered or (
        "assignment used as truth value" in lowered
    ):
        return Advice(
            "assignment-as-condition",
            "did you mean '==' instead of '='? GCC can add the parentheses, but "
            "check the comparison is what you wanted",
        )

    match = _ARRAY_BOUNDS_RE.search(message)
    if match:
        size = int(match.group("size"))
        return Advice(
            "array-out-of-bounds",
            f"index {match.group('index')} is outside the array; valid indices "
            f"are 0..{size - 1} (size {size})",
        )

    if "fall through" in lowered or "implicit-fallthrough" in lowered:
        return Advice(
            "switch-fallthrough",
            "this case falls through to the next one; add 'break;' if that is "
            "not intended",
        )

    if "incompatible" in lowered and "argument" in lowered:
        return Advice(
            "type-mismatch",
            "the argument type does not match the parameter; check the declared "
            "types",
        )

    return None


def from_linker_output(output: str, paths: Sequence[str]) -> List[Diagnostic]:
    """Turn ``undefined reference`` lines into diagnostics so they can be advised.

    Linker errors come from ``ld``, not from the compiler proper, so they never
    appear in the JSON stream.  Without this they would be invisible.
    """
    sources = [path for path in dict.fromkeys(paths) if os.path.isfile(path)]
    if not sources:
        return []
    found: List[Diagnostic] = []
    for match in _UNDEFINED_RE.finditer(output):
        found.append(
            Diagnostic(
                kind="error",
                message=match.group(0),
                file=sources[0],
                line=1,
                byte_column=1,
            )
        )
    return found


def _attach_namespace(diagnostic: Diagnostic, replacement: str) -> None:
    """Replace the identifier at the diagnostic position with a namespace."""
    if diagnostic.fixits or not replacement:
        return
    try:
        source = SourceFile.load(diagnostic.file)
    except OSError:
        return
    length = identifier_length(source, diagnostic.line, diagnostic.byte_column)
    if not length:
        return
    diagnostic.fixits.append(
        FixIt(
            span=Span(diagnostic.file, diagnostic.line, diagnostic.byte_column, length),
            text=replacement,
            origin="advice",
        )
    )


def _attach_semicolon(diagnostic: Diagnostic, source) -> None:
    """Insert ``;`` at the end of the previous non-empty line."""
    if source is None or diagnostic.fixits:
        return
    line = diagnostic.line - 1
    while line >= 1 and not source.line_text(line).strip():
        line -= 1
    if line < 1:
        return
    text = source.line_text(line).rstrip()
    if not text or text[-1] in ";{}":
        return
    column = len(text.encode("utf-8")) + 1
    diagnostic.fixits.append(
        FixIt(
            span=Span(diagnostic.file, line, column, 0),
            text=";",
            origin="advice",
        )
    )


def _already_included(source: SourceFile, header: str) -> bool:
    pattern = re.compile(r"#\s*include\s*[<\"][^>\"]*" + re.escape(header) + r"[>\"]")
    return bool(pattern.search(source.text()))


def advise(
    diagnostics: Sequence[Diagnostic],
    sources: Dict[str, SourceFile],
) -> List[Diagnostic]:
    """Attach a category, a direction and (when safe) a fixit to each diagnostic.

    Diagnostics are processed in order; a fixit is inserted at the top of the
    file only when the header is not already included.
    """
    for diagnostic in diagnostics:
        if diagnostic.category:
            continue
        advice = classify(diagnostic)
        if advice is None:
            continue
        diagnostic.category = advice.category
        diagnostic.hint = advice.direction

        if advice.category == "namespace-typo":
            _attach_namespace(diagnostic, advice.fixit_text)
            continue

        if advice.category == "missing-semicolon":
            _attach_semicolon(diagnostic, source=sources.get(diagnostic.file))
            continue

        if not advice.fixit_text:
            continue

        if diagnostic.fixits:
            if advice.category != "missing-include":
                # The compiler already offered something; do not compete.
                continue
            # GCC inserts the include at the caret, which lands inside the
            # function body.  Ours goes at the top of the file instead.
            diagnostic.fixits = [
                fixit
                for fixit in diagnostic.fixits
                if not fixit.text.lstrip().startswith("#include")
            ]
            if diagnostic.fixits:
                continue

        source = sources.get(diagnostic.file)
        if source is None:
            continue
        header = advice.fixit_text.strip().split("<")[-1].rstrip(">\n")
        if _already_included(source, header):
            continue
        diagnostic.fixits.insert(
            0,
            FixIt(
                span=Span(diagnostic.file, 1, 1, 0),
                text=advice.fixit_text,
                origin="advice",
            ),
        )
    return list(diagnostics)
