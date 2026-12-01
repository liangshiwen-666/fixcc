"""Applying accepted fixits back to disk."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from .model import Edit, FixIt, SourceFile


@dataclass
class ApplyResult:
    """Outcome of a rewrite pass."""

    changed: List[Tuple[str, int]] = field(default_factory=list)
    backups: List[str] = field(default_factory=list)
    dry_run: bool = False

    @property
    def total(self) -> int:
        return sum(count for _, count in self.changed)

    def summary(self) -> str:
        if not self.changed:
            return "no changes written"
        parts = [f"{path}: {count} fix(es)" for path, count in self.changed]
        prefix = "dry-run, would write " if self.dry_run else "wrote "
        return prefix + ", ".join(parts)


def apply_fixits(
    accepted: List[Tuple[SourceFile, FixIt]],
    backup: bool = True,
    dry_run: bool = False,
) -> ApplyResult:
    """Apply ``accepted`` fixits, grouped per file, in a single descending pass.

    ``accepted`` pairs a loaded :class:`SourceFile` with the fixit to apply.
    Overlapping edits raise :class:`FixCcError` instead of being merged.
    """
    result = ApplyResult(dry_run=dry_run)
    per_file: Dict[str, List[Edit]] = {}
    sources: Dict[str, SourceFile] = {}

    for source, fixit in accepted:
        edit = fixit.to_edit(source)
        if edit.start == edit.end and not edit.payload:
            continue  # nothing to insert
        per_file.setdefault(source.path, []).append(edit)
        sources[source.path] = source

    for path, edits in per_file.items():
        source = sources[path]
        written = source.apply(edits)
        if not written:
            continue
        if dry_run:
            # Roll back so the caller can keep previews side by side.
            source.data = source.original
            source.modified = False
        else:
            result.backups.append(source.save(backup=backup) or "")
        result.changed.append((path, written))

    result.backups = [path for path in result.backups if path]
    return result


def render_diff(before: bytes, after: bytes, path: str, context: int = 1) -> str:
    """Render a compact unified diff between two byte buffers."""
    import difflib

    before_text = before.decode("utf-8", errors="replace").splitlines(keepends=True)
    after_text = after.decode("utf-8", errors="replace").splitlines(keepends=True)
    label = path.lstrip("/\\")
    diff = difflib.unified_diff(
        before_text,
        after_text,
        fromfile=f"a/{label}",
        tofile=f"b/{label}",
        n=context,
    )
    return "".join(diff)