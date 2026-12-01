"""Tests for :mod:`fixcc.config`."""

from __future__ import annotations

import os
import tempfile
import unittest

from helpers import bootstrap

bootstrap()

from fixcc.cli import _apply_config, build_parser  # noqa: E402
from fixcc.config import ConfigError, find_config, load_config  # noqa: E402


def write(folder, name, body):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(body)
    return path


class LoadConfigTest(unittest.TestCase):
    def test_reads_fixcc_toml(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(
                folder,
                "fixcc.toml",
                '[fixcc]\nonly = "all"\nbackup = false\ncompiler = "clang"\n',
            )
            config = load_config(path=path)
        self.assertEqual(config["only"], "all")
        self.assertIs(config["backup"], False)
        self.assertEqual(config["compiler"], "clang")

    def test_reads_tool_fixcc_from_pyproject(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(
                folder,
                "pyproject.toml",
                '[tool.fixcc]\nonly = "all"\ndiff = true\n',
            )
            config = load_config(path=path)
        self.assertEqual(config["only"], "all")
        self.assertIs(config["diff"], True)

    def test_pyproject_without_the_table_is_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "pyproject.toml", '[project]\nname = "x"\n')
            self.assertEqual(load_config(path=path), {})

    def test_colour_names_are_mapped(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "fixcc.toml", '[fixcc]\ncolor = "never"\n')
            self.assertIs(load_config(path=path)["color"], False)

    def test_unknown_keys_are_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "fixcc.toml", '[fixcc]\nnonsense = 1\nonly = "all"\n')
            self.assertEqual(load_config(path=path), {"only": "all"})

    def test_disabled_returns_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "fixcc.toml", '[fixcc]\nonly = "all"\n')
            self.assertEqual(load_config(path=path, enabled=False), {})

    def test_missing_explicit_file_raises(self):
        with self.assertRaises(ConfigError):
            load_config(path="/definitely/not/here.toml")

    def test_invalid_toml_raises(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "fixcc.toml", "this is not toml [[[\n")
            with self.assertRaises(ConfigError):
                load_config(path=path)


class FindConfigTest(unittest.TestCase):
    def test_finds_the_nearest_file(self):
        with tempfile.TemporaryDirectory() as folder:
            nested = os.path.join(folder, "a", "b")
            os.makedirs(nested)
            expected = write(folder, "fixcc.toml", "[fixcc]\n")
            self.assertEqual(find_config(start=nested), expected)

    def test_returns_none_when_absent(self):
        with tempfile.TemporaryDirectory() as folder:
            nested = os.path.join(folder, "a")
            os.makedirs(nested)
            # A temp tree has no config above it, so this must be None.
            self.assertIsNone(find_config(start=nested))


class ApplyConfigTest(unittest.TestCase):
    def test_cli_flags_win_over_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "fixcc.toml", '[fixcc]\nonly = "all"\nbackup = false\n')
            parser = build_parser()
            args = parser.parse_args(["--config", path, "--only", "spelling", "a.c"])
            _apply_config(args)
        self.assertEqual(args.only, "spelling")  # explicit flag
        self.assertIs(args.backup, False)  # from the file

    def test_file_fills_the_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(
                folder,
                "fixcc.toml",
                '[fixcc]\nonly = "all"\ncompiler = "clang"\nrecheck = false\n',
            )
            parser = build_parser()
            args = parser.parse_args(["--config", path, "a.c"])
            _apply_config(args)
        self.assertEqual(args.only, "all")
        self.assertEqual(args.compiler, "clang")
        self.assertIs(args.no_recheck, True)


if __name__ == "__main__":
    unittest.main()