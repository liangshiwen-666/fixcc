"""Configuration file support.

fixcc reads ``fixcc.toml`` — or the ``[tool.fixcc]`` table of
``pyproject.toml`` — from the current directory or any parent directory.
Command line flags always win over the file.

Example ``fixcc.toml``::

    [fixcc]
    only = "all"          # "all" | "spelling"
    backup = true
    color = "auto"        # "auto" | "always" | "never"
    compiler = "gcc"
    diff = false
    inject = true
    recheck = true
    infer = true
    max_distance = 3
    advice = true
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # Python 3.9 / 3.10
    try:
        import tomli as tomllib  # type: ignore[import-not-found,no-redef]
    except ModuleNotFoundError:  # pragma: no cover - broken/manual install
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
            f"reading {path} needs tomllib (Python 3.11+) or tomli "
            "(Python 3.9–3.10); pass --no-config to ignore configuration files"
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


#: Values accepted by ``only``.
_ONLY_VALUES = ("all", "spelling")


def _validate(key: str, value: Any) -> Optional[str]:
    """Return a warning string when a value is not usable, else ``None``."""
    if key == "only" and str(value) not in _ONLY_VALUES:
        return f"key 'only' must be one of {'/'.join(_ONLY_VALUES)}"
    if key == "max_distance":
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            return "key 'max_distance' must be a positive integer"
    if key == "color" and not isinstance(value, (bool, str)):
        return "key 'color' must be 'auto', 'always', 'never' or a boolean"
    if key in ("backup", "diff", "inject", "recheck", "advice", "infer"):
        if not isinstance(value, bool):
            return f"key '{key}' must be a boolean"
    if key in ("compiler",):
        if not isinstance(value, str) or not value:
            return "key 'compiler' must be a non-empty string"
    return None


def _normalise(table: Dict[str, Any], warnings: Optional[List[str]] = None) -> Dict[str, Any]:
    """Coerce raw TOML values into the types the CLI expects.

    Unknown keys and unusable values are reported through ``warnings`` instead of
    being dropped silently — a typo like ``max_distace`` used to do nothing at
    all, which is exactly the kind of thing a config file should complain about.
    """
    result: Dict[str, Any] = {}
    for key, value in table.items():
        if key not in KNOWN_KEYS:
            if warnings is not None:
                hint = ""
                close = [k for k in KNOWN_KEYS if k.startswith(key[:3])]
                if close:
                    hint = f" (did you mean '{close[0]}'?)"
                warnings.append(f"unknown key '{key}'{hint}")
            continue
        problem = _validate(key, value)
        if problem:
            if warnings is not None:
                warnings.append(problem)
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


def load_config_checked(
    path: Optional[str] = None,
    enabled: bool = True,
    start: Optional[str] = None,
) -> Tuple[Dict[str, Any], List[str], Optional[str]]:
    """Load configuration and report problems.

    Returns ``(values, warnings, path)``.  ``path`` is the file that was used
    (``None`` when there is none), so callers can show it.
    """
    if not enabled:
        return {}, [], None
    target = path or find_config(start)
    if not target:
        return {}, [], None
    if not os.path.isfile(target):
        raise ConfigError(f"no such configuration file: {target}")
    warnings: List[str] = []
    values = _normalise(_read_table(target), warnings)
    return values, warnings, target


def load_config(
    path: Optional[str] = None,
    enabled: bool = True,
    start: Optional[str] = None,
) -> Dict[str, Any]:
    """Load configuration, or return ``{}`` when disabled or absent.

    ``path`` forces a specific file (``--config``); otherwise the nearest
    ``fixcc.toml`` / ``pyproject.toml`` is used.
    """
    values, _warnings, _path = load_config_checked(path, enabled, start)
    return values
