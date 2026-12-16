"""Tests for :mod:`fixcc.compiler` — compiler and diagnostics detection."""

from __future__ import annotations

import unittest
from unittest import mock

from helpers import bootstrap

bootstrap()

from fixcc.compiler import (  # noqa: E402
    CLANG,
    DIAGNOSTIC_FLAGS,
    GCC,
    GCC_LEGACY,
    MSVC,
    ZIG,
    clear_cache,
    compiler_family,
    diagnostic_dialect,
)


class FamilyTest(unittest.TestCase):
    def test_gcc_names(self):
        for name in ("gcc", "g++", "gcc-13", "gcc.exe"):
            self.assertEqual(compiler_family(name), GCC, name)

    def test_clang_names(self):
        for name in ("clang", "clang++", "clang-18", "clang++.exe"):
            self.assertEqual(compiler_family(name), CLANG, name)

    def test_other_drivers(self):
        self.assertEqual(compiler_family("cl"), MSVC)
        self.assertEqual(compiler_family("zig"), ZIG)
        self.assertEqual(compiler_family("tcc"), "")


class DialectTest(unittest.TestCase):
    def setUp(self):
        clear_cache()

    def tearDown(self):
        clear_cache()

    def _dialect(self, compiler, version_line):
        with mock.patch("fixcc.compiler.shutil.which", return_value="/usr/bin/gcc"), mock.patch(
            "fixcc.compiler.probe_version", return_value=version_line
        ):
            return diagnostic_dialect(compiler)

    def test_modern_gcc_uses_json(self):
        self.assertEqual(
            self._dialect("gcc", "gcc (Ubuntu 15.2.0-16ubuntu1) 15.2.0"), GCC
        )
        self.assertEqual(DIAGNOSTIC_FLAGS[GCC], "-fdiagnostics-format=json")

    def test_legacy_gcc_uses_fixit_lines(self):
        """Ubuntu 22.04 ships GCC 11, which rejects -fdiagnostics-format=json."""
        dialect = self._dialect("gcc", "gcc (Ubuntu 11.4.0-1ubuntu1~22.04) 11.4.0")
        self.assertEqual(dialect, GCC_LEGACY)
        self.assertEqual(
            DIAGNOSTIC_FLAGS[dialect], "-fdiagnostics-parseable-fixits"
        )

    def test_mingw_gcc_version_is_parsed(self):
        line = (
            "gcc (mingw-w64 x86_64-msvcrt-posix-seh, built by b. sanders) 15.2.0"
        )
        self.assertEqual(self._dialect("gcc", line), GCC)

    def test_apples_gcc_is_clang(self):
        self.assertEqual(
            self._dialect("gcc", "apple clang version 17.0.0 (clang-1700.0.13.5)"),
            CLANG,
        )

    def test_unprobeable_gcc_keeps_json(self):
        self.assertEqual(self._dialect("gcc", ""), GCC)

    def test_clang_needs_no_probe(self):
        self.assertEqual(diagnostic_dialect("clang"), CLANG)

    def test_msvc_and_zig_have_no_probe(self):
        self.assertEqual(diagnostic_dialect("cl"), MSVC)
        self.assertEqual(diagnostic_dialect("zig"), ZIG)
        self.assertEqual(DIAGNOSTIC_FLAGS.get(MSVC), "/diagnostics:column")


if __name__ == "__main__":
    unittest.main()
