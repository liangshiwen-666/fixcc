"""Core data model for fixcc.

Coordinates are **1-based byte columns inside a line**, which is exactly what
GCC emits (``byte-column`` in ``-fdiagnostics-format=json`` and ``{l:c-l:c}``
in ``-fdiagnostics-parseable-fixits``).  Byte columns are resolved to absolute
offsets only when a :class:`SourceFile` is available, so the parsers stay free
of file I/O and a rewrite can never disturb line endings or multi-byte text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Tuple

#: Matches the "did you mean 'x'?" fragment GCC and clang put in a diagnostic.
_SPELLING_RE = re.compile(r"did you mean", re.IGNORECASE)

#: Conservative C identifier check, used for custom user input.
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class FixCcError(Exception):
    """Base class for all fixcc errors."""


@dataclass(frozen=True)
class Span:
    """A byte range inside one line of one file.

    ``byte_column`` is 1-based and counts bytes, matching GCC.  ``byte_length``
    is the number of bytes covered; ``0`` means "insert before this column".
    """

    file: str
    line: int
    byte_column: int
    byte_length: int

    @property
    def is_insertion(self) -> bool:
        return self.byte_length == 0

    def resolve(self, source: "SourceFile") -> Tuple[int, int]:
        """Return absolute ``[start, end)`` byte offsets for this span."""
        start = source.offset(self.line, self.byte_column)
        return start, start + self.byte_length

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return f"{self.file}:{self.line}:{self.byte_column}+{self.byte_length}"


@dataclass
class FixIt:
    """One machine-readable suggestion attached to a diagnostic."""

    span: Span
    text: str
    #: Where the suggestion came from: ``gcc-json``, ``gcc-fixits``,
    #: ``gcc-text`` or ``user``.
    origin: str = "gcc-json"

    @property
    def is_spelling(self) -> bool:
        """True when the replacement looks like a plain identifier."""
        return bool(_IDENTIFIER_RE.match(self.text))

    @property
    def is_insertion(self) -> bool:
        return self.span.is_insertion

    def original(self, source: "SourceFile") -> str:
        start, end = self.span.resolve(source)
        return source.data[start:end].decode("utf-8", errors="replace")

    def to_edit(self, source: "SourceFile") -> "Edit":
        start, end = self.span.resolve(source)
        return Edit(start=start, end=end, payload=self.text.encode("utf-8"))


@dataclass
class Edit:
    """A resolved change: replace ``[start, end)`` with ``payload``."""

    start: int
    end: int
    payload: bytes


@dataclass
class Diagnostic:
    """One compiler diagnostic with zero or more candidate fixits."""

    kind: str
    message: str
    file: str
    line: int
    byte_column: int
    fixits: List[FixIt] = field(default_factory=list)
    option: Optional[str] = None
    #: Diagnosis category from :mod:`fixcc.advice` ("" when unknown).
    category: str = ""
    #: Concrete next step for the user ("" when unknown).
    hint: str = ""

    @property
    def is_spelling(self) -> bool:
        """True when the diagnostic text itself offers a spelling suggestion."""
        return bool(_SPELLING_RE.search(self.message))

    @property
    def is_error(self) -> bool:
        return self.kind == "error"

    def location(self) -> str:
        return f"{self.file}:{self.line}:{self.byte_column}"


class SourceFile:
    """Byte-accurate view of one file on disk."""

    def __init__(self, path: str, data: bytes) -> None:
        self.path = path
        self.data = data
        #: Pristine copy, used for the ``.fixcc.bak`` backup.
        self.original = data
        self._line_starts = self._compute_line_starts(data)
        self.modified = False

    @staticmethod
    def _compute_line_starts(data: bytes) -> List[int]:
        starts = [0]
        for index, byte in enumerate(data):
            if byte == 0x0A:  # '\n'
                starts.append(index + 1)
        return starts

    @classmethod
    def load(cls, path: str) -> "SourceFile":
        with open(path, "rb") as handle:
            return cls(path, handle.read())

    # -- coordinate helpers -------------------------------------------------

    @property
    def line_count(self) -> int:
        return len(self._line_starts)

    def offset(self, line: int, byte_column: int) -> int:
        """Convert a 1-based ``(line, byte-column)`` pair to a 0-based offset."""
        if line < 1 or line > self.line_count:
            raise FixCcError(
                f"{self.path}:{line}: line out of range "
                f"(file has {self.line_count} lines)"
            )
        return self._line_starts[line - 1] + max(byte_column - 1, 0)

    def line_bounds(self, line: int) -> Tuple[int, int]:
        """Return the ``[start, end)`` byte range of a 1-based line."""
        start = self._line_starts[line - 1]
        end = self._line_starts[line] - 1 if line < self.line_count else len(self.data)
        return start, end

    def text(self) -> str:
        return self.data.decode("utf-8", errors="replace")

    def line_text(self, line: int) -> str:
        start, end = self.line_bounds(line)
        return self.data[start:end].decode("utf-8", errors="replace")

    # -- rewriting ----------------------------------------------------------

    def apply(self, edits: Iterable[Edit]) -> int:
        """Apply ``edits`` in one pass, from the end of the file backwards.

        Returns the number of edits written. Overlapping edits raise instead of
        being silently merged.
        """
        ordered = sorted(edits, key=lambda edit: edit.start, reverse=True)
        written = 0
        previous_start: Optional[int] = None
        for edit in ordered:
            if previous_start is not None and edit.end > previous_start:
                raise FixCcError(
                    f"{self.path}: overlapping edits at byte {edit.start} "
                    f"and {previous_start}"
                )
            self.data = self.data[: edit.start] + edit.payload + self.data[edit.end :]
            previous_start = edit.start
            written += 1
        if written:
            self.modified = True
        return written

    def save(self, backup: bool = True) -> Optional[str]:
        """Write the buffer back, optionally keeping a ``.fixcc.bak`` copy."""
        backup_path = self.path + ".fixcc.bak"
        if backup:
            with open(backup_path, "wb") as handle:
                handle.write(self.original)
        with open(self.path, "wb") as handle:
            handle.write(self.data)
        return backup_path if backup else None


def is_safe_custom_value(value: str, original: str) -> bool:
    """Validate a user-supplied replacement.

    The only hard rule is that the value must stay on one line and must not
    introduce whitespace, quotes or newlines — otherwise a typo could silently
    turn into a broken literal.  When the original text is an identifier the
    replacement has to be an identifier too, so ``finish`` cannot become
    ``finish 2``.
    """
    if value == original:
        return True
    if not value or any(char.isspace() or ord(char) < 32 for char in value):
        return False
    if _IDENTIFIER_RE.match(original or ""):
        return bool(_IDENTIFIER_RE.match(value))
    return True
