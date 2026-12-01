"""Parsers that turn raw compiler output into :class:`~fixcc.model.Diagnostic`."""

from .gcc_json import parse_gcc_json
from .gcc_text import parse_gcc_fixits, parse_gcc_text

#: Ordered list of ``(name, parser)`` pairs tried by :func:`parse_auto`.
PARSERS = (
    ("gcc-json", parse_gcc_json),
    ("gcc-fixits", parse_gcc_fixits),
    ("gcc-text", parse_gcc_text),
)

__all__ = ["PARSERS", "parse_auto", "parse_gcc_json", "parse_gcc_text", "parse_gcc_fixits"]


def parse_auto(text: str):
    """Parse ``text`` with the first parser that recognises it.

    Returns ``(diagnostics, parser_name)``.  ``gcc-text`` is the always-works
    fallback, so this never returns ``None`` for non-empty input.
    """
    for name, parser in PARSERS:
        diagnostics = parser(text)
        if diagnostics is not None:
            return diagnostics, name
    return [], "none"