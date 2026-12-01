"""Configuration file support.

fixcc reads ``fixcc.toml`` — or the ``[tool.fixcc]`` table of
``pyproject.toml`` — from the current directory or any parent directory.
Command line flags always win over the file.

Example ``fixcc.toml``::

    [fixcc]
    only = "spelling"     # "spelling" | "all"
    backup = true
    color = "auto"        # "auto" | "always" | "never"
    compiler = "gcc"
    diff = false
    inject = true
    recheck = true
    infer = true
    max_distance = 1
    advice = true
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.9 / 3.10
    tomllib = None  # type: ignore[assignment]

#: Files looked for, in order, inside each directory.
CONFIG_FILENAMES = ("fixcc.toml", "pyproject.toml")

#: Recognised keys. Anything else is ignored (and reported in ``unknown``).
KNOWN_KEYS = (
    "only",
    "backup",
    "color",
    "compiler",
    "diff",
    "inject",
    "recheck",
    "infer",
    "max_distance",
    "advice",
)

_COLORS = {"auto": None, "always": True, "never": False, "true": True, "false": False}


class ConfigError(Exception):
    """Raised when a configuration file cannot be read or understood."""


def find_config(start: Optional[str] = None) -> Optional[str]:
    """Return the nearest configuration file at or above ``start``."""
    current = os.path.abspath(start or os.getcwd())
    while True:
        for name in CONFIG_FILENAMES:
            candidate = os.path.join(current, name)
            if os.path.isfile(candidate):
                return candidate
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent


def _read_table(path: str) -> Dict[str, Any]:
    if tomllib is None:
        raise ConfigError(
            f"reading {path} needs Python 3.11+ (tomllib); "
            "pass --no-config to ignore configuration files"
        )
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:  # pragma: no cover - bad file
        raise ConfigError(f"invalid TOML in {path}: {exc}") from exc

    if os.path.basename(path) == "pyproject.toml":
        table = data.get("tool", {}).get("fixcc")
        if table is None:
            return {}
        if not isinstance(table, dict):
            raise ConfigError(f"[tool.fixcc] in {path} must be a table")
        return table

    table = data.get("fixcc", data)
    if not isinstance(table, dict):
        raise ConfigError(f"[fixcc] in {path} must be a table")
    return table


def _normalise(table: Dict[str, Any]) -> Dict[str, Any]:
    """Coerce raw TOML values into the types the CLI expects."""
    result: Dict[str, Any] = {}
    for key, value in table.items():
        if key not in KNOWN_KEYS:
            continue
        if key == "color":
            if isinstance(value, bool):
                result[key] = value
            elif isinstance(value, str) and value.lower() in _COLORS:
                result[key] = _COLORS[value.lower()]
            continue
        if key == "max_distance":
            result[key] = int(value)
            continue
        if key in ("backup", "diff", "inject", "recheck", "infer", "advice"):
            result[key] = bool(value)
            continue
        result[key] = str(value)
    return result


def load_config(
    path: Optional[str] = None,
    enabled: bool = True,
    start: Optional[str] = None,
) -> Dict[str, Any]:
    """Load configuration, or return ``{}`` when disabled or absent.

    ``path`` forces a specific file (``--config``); otherwise the nearest
    ``fixcc.toml`` / ``pyproject.toml`` is used.
    """
    if not enabled:
        return {}
    target = path or find_config(start)
    if not target:
        return {}
    if not os.path.isfile(target):
        raise ConfigError(f"no such configuration file: {target}")
    return _normalise(_read_table(target))