"""Parser for Microsoft Visual C++ diagnostics.

MSVC has no machine-readable fixit format, so this parser only recovers the
position and the message::

    a.c(3,1): error C2065: 'ame': undeclared identifier

The suggestion itself is added later by :mod:`fixcc.infer`, which looks for a
declared name one edit away.  Columns are 1-based character columns (MSVC does
not count bytes), which is identical to a byte column for ASCII source.
"""

from __future__ import annotations

import re
from typing import List, Optional

from ..model import Diagnostic

#: ``file(line,column): error C2065: message``; the column is optional in
#: MSVC's classic format (``/diagnostics:classic`` is the default).
_HEADER_RE = re.compile(
    r"^(?P<file>.+?)\((?P<line>\d+)(?:,(?P<column>\d+))?\):\s*"
    r"(?P<kind>fatal error|error|warning)\s+(?P<code>C\d+):\s*(?P<message>.*)$"
)


def parse_msvc(text: str) -> Optional[List[Diagnostic]]:
    """Parse MSVC output, or return ``None`` when nothing is recognised."""
    if not text.strip():
        return None

    diagnostics: List[Diagnostic] = []
    for line in text.splitlines():
        match = _HEADER_RE.match(line.strip())
        if not match:
            continue
        diagnostics.append(
            Diagnostic(
                kind=match.group("kind"),
                message=f"{match.group('message')} [{match.group('code')}]",
                file=match.group("file"),
                line=int(match.group("line")),
                # Classic MSVC output has no column; inference locates the
                # identifier on the reported line.
                byte_column=int(match.group("column") or 1),
            )
        )
    return diagnostics or None
