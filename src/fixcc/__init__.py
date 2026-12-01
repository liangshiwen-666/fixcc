"""fixcc - turn the compiler's "did you mean X?" into a decision.

Public API::

    from fixcc import parse_auto, SourceFile, Prompter

The package is intentionally small: parsing, prompting and rewriting are three
independent modules so each can be tested (and reused) on its own.
"""

from __future__ import annotations

__version__ = "0.1.0"
__author__ = "fixcc contributors"
__license__ = "MIT"
__homepage__ = "https://github.com/your-name/fixcc"

from .model import (  # noqa: E402
    Diagnostic,
    Edit,
    FixCcError,
    FixIt,
    SourceFile,
    Span,
    is_safe_custom_value,
)
from .parsers import parse_auto  # noqa: E402
from .rewriter import ApplyResult, apply_fixits, render_diff  # noqa: E402
from .tui import AutoPolicy, Decision, Prompter, Turn  # noqa: E402

__all__ = [
    "__version__",
    "__author__",
    "__license__",
    "__homepage__",
    "ApplyResult",
    "AutoPolicy",
    "Decision",
    "Diagnostic",
    "Edit",
    "FixCcError",
    "FixIt",
    "Prompter",
    "SourceFile",
    "Span",
    "Turn",
    "apply_fixits",
    "is_safe_custom_value",
    "parse_auto",
    "render_diff",
]