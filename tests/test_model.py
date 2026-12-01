"""Tests for :mod:`fixcc.model`."""

from __future__ import annotations

import unittest

from helpers import bootstrap  # noqa: F401  (path bootstrap)

bootstrap()

from fixcc.model import (
    FixCcError,
    FixIt,
    SourceFile,
    Span,
    is_safe_custom_value,
)


class SourceFileTest(unittest.TestCase):
    def test_offset_uses_byte_columns(self):
        source = SourceFile("a.c", b"int finish;\n")
        self.assertEqual(source.offset(1, 1), 0)
        self.assertEqual(source.offset(1, 5), 4)
        self.assertEqual(source.offset(2, 1), 12)

    def test_offset_is_byte_based_not_character_based(self):
        # '/* 中文 */ x' — 'x' is the 14th byte but only the 12th character.
        source = SourceFile("a.c", "/* 中文 */ x\n".encode("utf-8"))
        self.assertEqual(source.offset(1, 14), 13)

    def test_line_text_strips_newline(self):
        source = SourceFile("a.c", b"one\r\ntwo\r\n")
        self.assertEqual(source.line_text(1), "one\r")
        self.assertEqual(source.line_text(2), "two\r")

    def test_offset_rejects_out_of_range_line(self):
        source = SourceFile("a.c", b"one\n")
        with self.assertRaises(FixCcError):
            source.offset(9, 1)

    def test_apply_preserves_crlf_and_encoding(self):
        original = "int a;\r\nint b;\r\n".encode("utf-8")
        source = SourceFile("a.c", original)
        source.apply([FixIt(Span("a.c", 1, 5, 1), "x").to_edit(source)])
        self.assertEqual(source.data, "int x;\r\nint b;\r\n".encode("utf-8"))

    def test_apply_multiple_edits_is_offset_safe(self):
        source = SourceFile("a.c", b"aa bb cc\n")
        source.apply(
            [
                FixIt(Span("a.c", 1, 1, 2), "XX").to_edit(source),
                FixIt(Span("a.c", 1, 7, 2), "YY").to_edit(source),
            ]
        )
        self.assertEqual(source.data, b"XX bb YY\n")

    def test_apply_rejects_overlap(self):
        source = SourceFile("a.c", b"abcdef\n")
        with self.assertRaises(FixCcError):
            source.apply(
                [
                    FixIt(Span("a.c", 1, 1, 4), "X").to_edit(source),
                    FixIt(Span("a.c", 1, 3, 4), "Y").to_edit(source),
                ]
            )

    def test_save_writes_backup(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.c")
            with open(path, "wb") as handle:
                handle.write(b"int a;\n")
            source = SourceFile.load(path)
            source.apply([FixIt(Span("a.c", 1, 5, 1), "b").to_edit(source)])
            backup = source.save(backup=True)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), b"int b;\n")
            with open(backup, "rb") as handle:
                self.assertEqual(handle.read(), b"int a;\n")


class CustomValueTest(unittest.TestCase):
    def test_identifier_accepted(self):
        self.assertTrue(is_safe_custom_value("finish2", "finish"))

    def test_same_value_accepted(self):
        self.assertTrue(is_safe_custom_value("finish", "finish"))

    def test_punctuation_accepted_for_punctuation_fixit(self):
        self.assertTrue(is_safe_custom_value(";", ""))

    def test_any_token_accepted_for_punctuation_fixit(self):
        # Punctuation contexts accept any single-line token; the diff is shown
        # before anything is written, so the user stays in control.
        self.assertTrue(is_safe_custom_value("finish2", ";"))

    def test_whitespace_rejected(self):
        self.assertFalse(is_safe_custom_value("a b", "a"))

    def test_newline_rejected(self):
        self.assertFalse(is_safe_custom_value("a\nb", "a"))

    def test_empty_rejected(self):
        self.assertFalse(is_safe_custom_value("", "abc"))


class SpanTest(unittest.TestCase):
    def test_insertion_detection(self):
        self.assertTrue(Span("a.c", 3, 7, 0).is_insertion)
        self.assertFalse(Span("a.c", 3, 7, 1).is_insertion)

    def test_resolve_returns_absolute_offsets(self):
        source = SourceFile("a.c", b"abc\ndef\n")
        self.assertEqual(Span("a.c", 2, 2, 2).resolve(source), (5, 7))


if __name__ == "__main__":
    unittest.main()