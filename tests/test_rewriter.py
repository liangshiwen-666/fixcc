"""Tests for :mod:`fixcc.rewriter`."""

from __future__ import annotations

import os
import tempfile
import unittest

from helpers import bootstrap

bootstrap()

from fixcc.model import FixIt, SourceFile, Span
from fixcc.rewriter import apply_fixits, render_diff


class ApplyFixitsTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "a.c")
        with open(self.path, "wb") as handle:
            handle.write(b"int r = finish(x);\n")

    def tearDown(self):
        self.folder.cleanup()

    def _source(self):
        return SourceFile.load(self.path)

    def test_applies_and_backs_up(self):
        source = self._source()
        fixit = FixIt(span=Span("a.c", 1, 9, 6), text="finish2")
        result = apply_fixits([(source, fixit)], backup=True)
        self.assertEqual(result.total, 1)
        with open(self.path, "rb") as handle:
            self.assertEqual(handle.read(), b"int r = finish2(x);\n")
        self.assertTrue(os.path.isfile(self.path + ".fixcc.bak"))
        self.assertIn("a.c: 1 fix(es)", result.summary())

    def test_dry_run_leaves_the_file_untouched(self):
        source = self._source()
        fixit = FixIt(span=Span("a.c", 1, 9, 6), text="finish2")
        result = apply_fixits([(source, fixit)], backup=True, dry_run=True)
        self.assertEqual(result.total, 1)
        self.assertTrue(result.dry_run)
        with open(self.path, "rb") as handle:
            self.assertEqual(handle.read(), b"int r = finish(x);\n")
        self.assertFalse(os.path.isfile(self.path + ".fixcc.bak"))

    def test_no_backup_flag(self):
        source = self._source()
        fixit = FixIt(span=Span("a.c", 1, 9, 6), text="finish2")
        apply_fixits([(source, fixit)], backup=False)
        self.assertFalse(os.path.isfile(self.path + ".fixcc.bak"))

    def test_multiple_fixits_in_one_file(self):
        source = self._source()
        # 'finish' at byte column 9 (6 bytes) and 'x' at byte column 16.
        fixits = [
            FixIt(span=Span("a.c", 1, 9, 6), text="start"),
            FixIt(span=Span("a.c", 1, 16, 1), text="y"),
        ]
        result = apply_fixits([(source, fixit) for fixit in fixits], backup=False)
        self.assertEqual(result.total, 2)
        with open(self.path, "rb") as handle:
            self.assertEqual(handle.read(), b"int r = start(y);\n")

    def test_empty_fixit_list_is_a_no_op(self):
        result = apply_fixits([], backup=True)
        self.assertEqual(result.total, 0)
        self.assertEqual(result.summary(), "no changes written")


class RenderDiffTest(unittest.TestCase):
    def test_unified_diff_contains_the_change(self):
        diff = render_diff(b"int a;\n", b"int b;\n", "a.c")
        self.assertIn("-int a;", diff)
        self.assertIn("+int b;", diff)
        self.assertIn("a/a.c", diff)


if __name__ == "__main__":
    unittest.main()