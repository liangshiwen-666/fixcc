"""End-to-end tests for :mod:`fixcc.cli`."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import fixture  # noqa: F401  (path bootstrap)

from fixcc.cli import EXIT_APPLIED, EXIT_OK, main, _split_command as split_command

#: Some CI images have no GCC; those tests are skipped rather than failed.
HAVE_GCC = shutil.which("gcc") is not None


def run(argv):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


class SplitCommandTest(unittest.TestCase):
    """``fixcc [options] -- <compiler command>`` must split on the first ``--``."""

    def test_splits_at_double_dash(self):
        head, command = split_command(["a.c", "--", "gcc", "-c", "a.c"])
        self.assertEqual(head, ["a.c"])
        self.assertEqual(command, ["gcc", "-c", "a.c"])

    def test_keeps_flags_after_the_separator(self):
        head, command = split_command(["--yes", "--", "gcc", "-fsyntax-only", "-O2", "a.c"])
        self.assertEqual(head, ["--yes"])
        self.assertEqual(command, ["gcc", "-fsyntax-only", "-O2", "a.c"])

    def test_without_separator_nothing_is_a_command(self):
        head, command = split_command(["a.c", "b.c"])
        self.assertEqual(head, ["a.c", "b.c"])
        self.assertEqual(command, [])


class JsonReportTest(unittest.TestCase):
    def test_json_mode_reports_parsed_fixits(self):
        code, out, _ = run(["--json", fixture("undeclared.c")])
        self.assertEqual(code, EXIT_OK)
        payload = json.loads(out)
        self.assertEqual(payload["parser"], "gcc-json")
        fixit = payload["diagnostics"][0]["fixits"][0]
        self.assertEqual(fixit["text"], "finish2")
        self.assertEqual(fixit["byte_column"], 13)

    def test_no_files_is_an_error(self):
        code, _, err = run([])
        self.assertEqual(code, 3)
        self.assertIn("no input files", err)

    def test_clean_file_reports_nothing_to_fix(self):
        """A file that compiles must not look like a parse failure."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "clean.c")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("int main(void) { return 0; }\n")
            code, out, err = run([path])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("nothing to fix", out)
        self.assertEqual(err, "")

    def test_unparseable_output_is_reported_as_such(self):
        """A command whose output is not a diagnostic must say so."""
        code, _, err = run(["--", sys.executable, "-c", "print('hello')"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("could not parse compiler output", err)
        self.assertIn("-v", err)

    @unittest.skipUnless(HAVE_GCC, "gcc not available")
    def test_spelling_filter_hints_at_only_all(self):
        code, out, _ = run([fixture("missing_semicolon.c")])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("no applicable fixits", out)
        self.assertIn("--only=all", out)


class DryRunTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "a.c")
        shutil.copyfile(fixture("undeclared.c"), self.path)

    def tearDown(self):
        self.folder.cleanup()

    def test_dry_run_does_not_touch_the_file(self):
        before = read_bytes(self.path)
        code, out, _ = run(["--yes", "--dry-run", "--diff", self.path])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("finish2", out)
        self.assertEqual(read_bytes(self.path), before)

    def test_no_applies_nothing(self):
        before = read_bytes(self.path)
        code, out, _ = run(["--no", self.path])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("nothing applied", out)
        self.assertEqual(read_bytes(self.path), before)

    def test_non_interactive_dry_run_previews_everything(self):
        """A dry run in a pipe must not silently do nothing."""
        before = read_bytes(self.path)
        with mock.patch("sys.stdin", io.StringIO("")):
            code, out, _ = run(["--dry-run", "--diff", self.path])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("would write", out)
        self.assertIn("finish2", out)
        self.assertEqual(read_bytes(self.path), before)

    def test_non_interactive_without_dry_run_applies_nothing(self):
        """Default policy without a TTY is to skip, never to block."""
        before = read_bytes(self.path)
        with mock.patch("sys.stdin", io.StringIO("")):
            code, out, _ = run([self.path])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("nothing applied", out)
        self.assertEqual(read_bytes(self.path), before)

    @unittest.skipUnless(HAVE_GCC, "gcc not available")
    def test_yes_applies_and_the_file_compiles(self):
        code, out, _ = run(["--yes", "--no-backup", self.path])
        self.assertEqual(code, EXIT_APPLIED)
        self.assertIn("1 fix(es)", out)
        self.assertIn(b"finish2", read_bytes(self.path))
        # --no-backup must not leave a .bak behind.
        self.assertFalse(os.path.isfile(self.path + ".fixcc.bak"))


if __name__ == "__main__":
    unittest.main()