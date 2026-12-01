"""Shared helpers for the fixcc test-suite (stdlib ``unittest`` only).

Importing this module is enough to make ``src/`` importable; call
:func:`bootstrap` explicitly if you prefer the dependency to be visible.
"""

from __future__ import annotations

import os
import sys

_TESTS = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(os.path.dirname(_TESTS), "src")
FIXTURES = os.path.join(_TESTS, "fixtures")


def bootstrap() -> None:
    """Put ``src/`` on ``sys.path`` so the tests run from a fresh clone."""
    if _SRC not in sys.path:
        sys.path.insert(0, _SRC)


def fixture(name: str) -> str:
    """Absolute path of a file under ``tests/fixtures``."""
    return os.path.join(FIXTURES, name)


def read_fixture(name: str) -> str:
    """Contents of a file under ``tests/fixtures``."""
    with open(fixture(name), "r", encoding="utf-8") as handle:
        return handle.read()


bootstrap()