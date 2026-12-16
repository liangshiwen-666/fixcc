"""Which compiler is this, and which diagnostics dialect does it speak?

fixcc supports several toolchains and each one reports diagnostics differently:

==============================  ==============================================
dialect                         diagnostics
==============================  ==============================================
``gcc`` (GNU GCC >= 14)         ``-fdiagnostics-format=json``
``gcc-legacy`` (GNU GCC < 14)   ``-fdiagnostics-parseable-fixits``
``clang`` (Clang / Apple Clang) ``-fdiagnostics-parseable-fixits``
``zig``                          ``zig cc`` — Clang underneath, fix-it lines
``msvc``                         ``/diagnostics:column``, ``error C####`` headers
==============================  ==============================================

The distinction matters in practice: Ubuntu 22.04 ships GCC 11, which rejects
``-fdiagnostics-format=json``, and on macOS ``gcc`` is usually Apple Clang.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from typing import Optional

GCC = "gcc"
GCC_LEGACY = "gcc-legacy"
CLANG = "clang"
MSVC = "msvc"
ZIG = "zig"

#: Diagnostics flag per dialect. MSVC has none (and is intentionally absent).
DIAGNOSTIC_FLAGS = {
    GCC: "-fdiagnostics-format=json",
    GCC_LEGACY: "-fdiagnostics-parseable-fixits",
    CLANG: "-fdiagnostics-parseable-fixits",
    ZIG: "-fdiagnostics-parseable-fixits",
    MSVC: "/diagnostics:column",
}

#: Human-readable mode shown by ``fixcc doctor``.
DIAGNOSTIC_MODES = {
    GCC: "json",
    GCC_LEGACY: "fixits",
    CLANG: "fixits",
    ZIG: "fixits",
    MSVC: "column+inferred",
}

_VERSION_RE = re.compile(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?")

#: Cache of ``compiler name -> dialect`` so ``--version`` / doctor stay quick.
_DIALECT_CACHE = {}


def compiler_family(compiler: str) -> str:
    """Classify a compiler executable by name as gcc/clang/msvc/zig or ``""``."""
    base = os.path.basename(compiler).lower()
    # ``gcc.exe`` on Windows, ``zig.exe`` when a Windows zig is called from WSL.
    if base.endswith(".exe"):
        base = base[: -len(".exe")]
    if base in ("gcc", "g++", "cc", "c++") or base.startswith(("gcc-", "g++-")):
        return GCC
    if base in ("clang", "clang++") or base.startswith(("clang-", "clang++-")):
        return CLANG
    if base in ("cl", "cl.exe"):
        return MSVC
    if base == "zig":
        return ZIG
    return ""


def probe_version(path: str) -> str:
    """First ``--version`` line of a compiler, lower-cased, or ``""``."""
    try:
        result = subprocess.run(
            [path, "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    output = result.stdout.decode("utf-8", errors="replace")
    lines = output.strip().splitlines()
    return lines[0].lower() if lines else ""


def _gcc_major(version_line: str) -> Optional[int]:
    """Major version of GNU gcc from its ``--version`` line."""
    tokens = _VERSION_RE.findall(version_line)
    if not tokens:
        return None
    return int(tokens[-1][0])


def diagnostic_dialect(compiler: str) -> str:
    """Diagnostic dialect for ``compiler``, by name and (for gcc) by version."""
    if compiler in _DIALECT_CACHE:
        return _DIALECT_CACHE[compiler]

    family = compiler_family(compiler)
    dialect = family
    if family == GCC:
        path = shutil.which(compiler)
        line = probe_version(path) if path else ""
        if "clang" in line:
            # macOS: /usr/bin/gcc is Apple Clang.
            dialect = CLANG
        elif line:
            major = _gcc_major(line)
            # GCC 14 added -fdiagnostics-format=json; older gcc rejects it.
            if major is not None and major < 14:
                dialect = GCC_LEGACY

    _DIALECT_CACHE[compiler] = dialect
    return dialect


def clear_cache() -> None:
    """Forget cached dialects (used by tests)."""
    _DIALECT_CACHE.clear()
