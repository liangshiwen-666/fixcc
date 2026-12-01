"""Parser for GCC's ``-fdiagnostics-format=json`` output (GCC 14+).

Example::

    [{"kind": "error",
      "message": "implicit declaration of function 'finish'; did you mean 'finish2'?",
      "locations": [{"caret": {"file": "a.c", "line": 14, "byte-column": 13}}],
      "fixits": [{"start": {"file": "a.c", "line": 14, "byte-column": 13},
                  "next":  {"file": "a.c", "line": 14, "byte-column": 19},
                  "string": "finish2"}]}]

This is the highest-quality source: every fixit carries an exact byte range.
"""

from __future__ import annotations

import json
from typing import List, Optional

from ..model import Diagnostic, FixIt, Span

_Fields = ("file", "line", "byte-column")


def _extract_json(text: str) -> Optional[list]:
    """Return the first JSON array in ``text``, or ``None``.

    GCC may prepend unrelated lines (for example ``gcc: error: ...``), so the
    whole payload is not guaranteed to be valid JSON on its own.
    """
    stripped = text.strip()
    if not stripped:
        return None
    try:
        data = json.loads(stripped)
        return data if isinstance(data, list) else None
    except json.JSONDecodeError:
        pass
    start = stripped.find("[")
    end = stripped.rfind("]")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(stripped[start : end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, list) else None


def _location(point: dict) -> Optional[tuple]:
    if not isinstance(point, dict) or "file" not in point:
        return None
    line = point.get("line")
    column = point.get("byte-column", point.get("column"))
    if not isinstance(line, int) or not isinstance(column, int):
        return None
    return str(point["file"]), line, column


def _fixits_from(entry: dict) -> List[FixIt]:
    fixits: List[FixIt] = []
    for raw in entry.get("fixits") or []:
        if not isinstance(raw, dict):
            continue
        start = _location(raw.get("start"))
        next_point = _location(raw.get("next"))
        text = raw.get("string")
        if start is None or next_point is None or not isinstance(text, str):
            continue
        if start[0] != next_point[0] or start[1] != next_point[1]:
            # Cross-line fixits are rare and unsafe to apply blindly.
            continue
        length = max(next_point[2] - start[2], 0)
        fixits.append(
            FixIt(span=Span(start[0], start[1], start[2], length), text=text, origin="gcc-json")
        )
    return fixits


def _dedupe(fixits: List[FixIt]) -> List[FixIt]:
    seen = set()
    unique: List[FixIt] = []
    for fixit in fixits:
        key = (fixit.span.file, fixit.span.line, fixit.span.byte_column,
               fixit.span.byte_length, fixit.text)
        if key in seen:
            continue
        seen.add(key)
        unique.append(fixit)
    return unique


def parse_gcc_json(text: str) -> Optional[List[Diagnostic]]:
    """Parse GCC JSON diagnostics, or return ``None`` if ``text`` is not JSON."""
    data = _extract_json(text)
    if data is None:
        return None

    diagnostics: List[Diagnostic] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        caret = None
        for location in entry.get("locations") or []:
            if isinstance(location, dict):
                caret = _location(location.get("caret"))
                if caret:
                    break
        if caret is None:
            continue

        fixits = _fixits_from(entry)
        for child in entry.get("children") or []:
            if isinstance(child, dict):
                fixits.extend(_fixits_from(child))

        diagnostics.append(
            Diagnostic(
                kind=str(entry.get("kind", "error")),
                message=str(entry.get("message", "")),
                file=caret[0],
                line=caret[1],
                byte_column=caret[2],
                fixits=_dedupe(fixits),
                option=entry.get("option"),
            )
        )
    return diagnostics