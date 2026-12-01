"""The interactive ``y / n / e`` prompt.

Deliberately dependency-free (plain ``input()``) so that ``pip install fixcc``
is the only setup step.  When stdin is not a terminal the prompter never blocks:
it falls back to the ``--yes`` / ``--no`` policy, which keeps fixcc usable in
scripts and CI.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from enum import Enum
from typing import Optional, TextIO

from .model import Diagnostic, FixIt, SourceFile, is_safe_custom_value


class Decision(Enum):
    ACCEPT = "accept"
    SKIP = "skip"
    CUSTOM = "custom"
    ACCEPT_ALL = "accept-all"
    QUIT = "quit"


class AutoPolicy(Enum):
    ASK = "ask"
    YES = "yes"
    NO = "no"


@dataclass
class Turn:
    """One question: apply this fixit to this file?"""

    diagnostic: Diagnostic
    fixit: FixIt
    source: SourceFile

    @property
    def original(self) -> str:
        return self.fixit.original(self.source)


_BANNER = (
    "  fixcc - turn \"did you mean X?\" into a decision\n"
    "  [y]es  [n]o  [e]dit value  [a]ll remaining  [q]uit  [?]help\n"
)

_HELP = (
    "  y  apply this suggestion\n"
    "  n  skip it (leave the code untouched)\n"
    "  e  type your own replacement value (not for insertions)\n"
    "  a  apply this and every remaining suggestion\n"
    "  q  stop now, keep what was already applied\n"
    "  ?  show this help\n"
)


class Prompter:
    """Renders one :class:`Turn` at a time and collects the user's decision."""

    def __init__(
        self,
        stdin: Optional[TextIO] = None,
        stdout: Optional[TextIO] = None,
        color: Optional[bool] = None,
        policy: AutoPolicy = AutoPolicy.ASK,
        force_interactive: bool = False,
    ) -> None:
        self.stdin = stdin or sys.stdin
        self.stdout = stdout or sys.stdout
        self.policy = policy
        self.interactive = force_interactive or bool(
            getattr(self.stdin, "isatty", lambda: False)()
        )
        if color is None:
            # Colour follows the *output* stream: a piped stdout must stay clean
            # even when the prompt itself is forced interactive.
            color = bool(getattr(self.stdout, "isatty", lambda: False)())
        self.color = color
        self._banner_shown = False
        #: Last value the user typed at the ``e`` prompt, if any.
        self.last_custom: Optional[str] = None

    # -- output helpers -----------------------------------------------------

    def _write(self, text: str) -> None:
        self.stdout.write(text)
        self.stdout.flush()

    def _paint(self, text: str, code: str) -> str:
        if not self.color:
            return text
        return f"\033[{code}m{text}\033[0m"

    def _rule(self) -> None:
        self._write("  " + "-" * 68 + "\n")

    # -- rendering ----------------------------------------------------------

    def render(self, turn: Turn, index: int, total: int) -> None:
        if not self._banner_shown:
            self._write(_BANNER)
            self._banner_shown = True

        diagnostic = turn.diagnostic
        fixit = turn.fixit
        source = turn.source

        self._rule()
        header = f"  {diagnostic.location()}  {diagnostic.kind}"
        self._write(self._paint(header, "1;33" if diagnostic.is_error else "1;36"))
        self._write("\n")
        self._write(f"  {diagnostic.message}\n")
        if diagnostic.option:
            self._write(self._paint(f"  [{diagnostic.option}]", "2"))
            self._write("\n")
        if diagnostic.hint:
            self._write(self._paint(f"  hint  {diagnostic.hint}", "1;35"))
            self._write("\n")

        line_text = source.line_text(diagnostic.line)
        start, end = fixit.span.resolve(source)
        line_start, _ = source.line_bounds(diagnostic.line)
        caret_at = start - line_start
        caret_len = max(end - start, 1)

        number = f"{diagnostic.line:>5} | "
        self._write(self._paint(f"  {number}{line_text}\n", "0;37"))
        marker = " " * caret_at + "^" * caret_len
        gutter = " " * (len(number) - 2) + "| "
        self._write(self._paint(f"  {gutter}{marker}\n", "1;32"))

        if fixit.is_insertion:
            self._write(f"  fix   insert {fixit.text!r}\n")
        else:
            self._write(f"  fix   {turn.original!r} -> {fixit.text!r}\n")
            self._write(self._paint(f"  -     {line_text}\n", "1;31"))
            self._write(self._paint(f"  +     {self._preview(turn)}\n", "1;32"))

        self._write(f"  [{index}/{total}] apply? ")

    def _preview(self, turn: Turn) -> str:
        """Return the source line as it would look after this fixit."""
        source = turn.source
        start, end = turn.fixit.span.resolve(source)
        line_start, line_end = source.line_bounds(turn.diagnostic.line)
        head = source.data[line_start:start]
        tail = source.data[end:line_end]
        merged = head + turn.fixit.text.encode("utf-8") + tail
        return merged.decode("utf-8", errors="replace")

    # -- interaction --------------------------------------------------------

    def ask(self, turn: Turn, index: int, total: int) -> Decision:
        if not self.interactive:
            return Decision.ACCEPT if self.policy is AutoPolicy.YES else Decision.SKIP

        self.render(turn, index, total)
        while True:
            try:
                answer = self.stdin.readline()
            except KeyboardInterrupt:
                self._write("\n")
                return Decision.QUIT
            if answer == "":  # EOF (Ctrl+D, or a closed pipe)
                self._write("\n")
                return Decision.QUIT
            choice = answer.strip().lower()
            if choice in ("y", "yes", ""):
                return Decision.ACCEPT
            if choice in ("n", "no"):
                return Decision.SKIP
            if choice in ("a", "all"):
                return Decision.ACCEPT_ALL
            if choice in ("q", "quit"):
                return Decision.QUIT
            if choice in ("?", "help"):
                self._write(_HELP)
                self._write("  apply? ")
                continue
            if choice in ("e", "edit"):
                if turn.fixit.is_insertion:
                    # Inserting at the caret would corrupt the line, so a
                    # custom value makes no sense here.
                    self._write(
                        "  this suggestion inserts text, so there is nothing to\n"
                        "  replace: use y to insert it or n to skip\n"
                    )
                    self._write("  apply? ")
                    continue
                value = self._read_custom(turn)
                if value is None:
                    self._write("  apply? ")
                    continue
                return Decision.CUSTOM
            self._write("  please answer y, n, e, a or q: ")

    def _read_custom(self, turn: Turn) -> Optional[str]:
        original = turn.original
        self._write(f"  new value (was {original!r}): ")
        try:
            raw = self.stdin.readline()
        except KeyboardInterrupt:
            self._write("\n")
            return None
        if raw == "":
            self._write("\n")
            return None
        value = raw.strip()
        if not is_safe_custom_value(value, original):
            self._write(
                "  rejected: keep it on one line, no spaces or newlines "
                "(identifiers must stay identifiers)\n"
            )
            return None
        self.last_custom = value
        return value


def confirm_summary(count: int, dry_run: bool) -> bool:
    """Ask for a final go/no-go before writing.  Non-interactive always agrees."""
    if not sys.stdin.isatty():
        return True
    verb = "write" if not dry_run else "preview"
    answer = input(f"  {verb} {count} change(s)? [Y/n] ").strip().lower()
    return answer in ("", "y", "yes")