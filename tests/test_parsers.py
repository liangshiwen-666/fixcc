"""Tests for :mod:`fixcc.parsers`."""

from __future__ import annotations

import unittest

from helpers import bootstrap, read_fixture

bootstrap()

from fixcc.model import SourceFile
from fixcc.parsers import parse_auto, parse_gcc_fixits, parse_gcc_json, parse_gcc_text

GCC_JSON = """[{"kind": "error",
  "message": "implicit declaration of function 'finish'; did you mean 'finish2'?",
  "option": "-Wimplicit-function-declaration",
  "children": [],
  "column-origin": 1,
  "locations": [{"caret": {"file": "a.c", "line": 14, "display-column": 13,
                           "byte-column": 13, "column": 13}}],
  "fixits": [{"start": {"file": "a.c", "line": 14, "byte-column": 13},
              "next": {"file": "a.c", "line": 14, "byte-column": 19},
              "string": "finish2"}],
  "escape-source": false}]"""

GCC_TEXT = """a.c: In function 'main':
a.c:14:13: error: implicit declaration of function 'finish'; did you mean 'finish2'? [-Wimplicit-function-declaration]
   14 |     int r = finish(start + end);
      |             ^~~~~~
      |             finish2
"""

GCC_FIXITS = GCC_TEXT + 'fix-it:"a.c":{14:13-14:19}:"finish2"\n'

WINDOWS_TEXT = """C:\\work\\a.c:14:13: error: 'finish' undeclared; did you mean 'finish2'?
   14 |     int r = finish(start + end);
      |             ^~~~~~
"""


class GccJsonTest(unittest.TestCase):
    def test_parses_fixit_span(self):
        diagnostics = parse_gcc_json(GCC_JSON)
        self.assertEqual(len(diagnostics), 1)
        fixit = diagnostics[0].fixits[0]
        self.assertEqual(fixit.span.line, 14)
        self.assertEqual(fixit.span.byte_column, 13)
        self.assertEqual(fixit.span.byte_length, 6)
        self.assertEqual(fixit.text, "finish2")

    def test_message_and_option(self):
        diagnostic = parse_gcc_json(GCC_JSON)[0]
        self.assertIn("did you mean", diagnostic.message)
        self.assertEqual(diagnostic.option, "-Wimplicit-function-declaration")

    def test_returns_none_for_non_json(self):
        self.assertIsNone(parse_gcc_json(GCC_TEXT))

    def test_concatenated_arrays_are_merged(self):
        """GCC prints one array per translation unit: [][]."""
        second = GCC_JSON.replace('"finish2"', '"finish3"')
        merged = parse_gcc_json(GCC_JSON + "\n" + second)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[1].fixits[0].text, "finish3")

    def test_tolerates_leading_noise(self):
        noisy = "gcc: warning: something unrelated\n" + GCC_JSON
        self.assertEqual(len(parse_gcc_json(noisy)), 1)

    def test_skips_cross_line_fixits(self):
        payload = GCC_JSON.replace('"line": 14, "byte-column": 19', '"line": 15, "byte-column": 1')
        self.assertEqual(parse_gcc_json(payload)[0].fixits, [])


class GccTextTest(unittest.TestCase):
    def test_caret_span_and_suggestion(self):
        diagnostics = parse_gcc_text(GCC_TEXT)
        self.assertEqual(len(diagnostics), 1)
        fixit = diagnostics[0].fixits[0]
        self.assertEqual((fixit.span.byte_column, fixit.span.byte_length), (13, 6))
        self.assertEqual(fixit.text, "finish2")
        self.assertEqual(fixit.origin, "gcc-text")

    def test_windows_drive_letter_path(self):
        diagnostics = parse_gcc_text(WINDOWS_TEXT)
        self.assertEqual(diagnostics[0].file, "C:\\work\\a.c")
        self.assertEqual(diagnostics[0].line, 14)

    def test_no_suggestion_yields_no_fixit(self):
        text = "a.c:1:1: error: expected ';'\n    1 | int x\n      | ^\n"
        self.assertEqual(parse_gcc_text(text)[0].fixits, [])

    def test_curly_quotes_in_utf8_locale(self):
        """GCC prints ‘finish2’ in UTF-8 locales."""
        text = (
            "a.c:14:13: error: ‘finish’ undeclared; did you mean ‘finish2’?\n"
            "   14 |     int r = finish(x);\n"
            "      |             ^~~~~~\n"
        )
        fixit = parse_gcc_text(text)[0].fixits[0]
        self.assertEqual(fixit.text, "finish2")
        self.assertEqual((fixit.span.byte_column, fixit.span.byte_length), (13, 6))

    def test_returns_none_when_nothing_matches(self):
        self.assertIsNone(parse_gcc_text("all good\n"))


class GccFixitsTest(unittest.TestCase):
    def test_attaches_fixit_line(self):
        diagnostics = parse_gcc_fixits(GCC_FIXITS)
        fixit = diagnostics[0].fixits[-1]
        self.assertEqual(fixit.origin, "gcc-fixits")
        self.assertEqual((fixit.span.byte_column, fixit.span.byte_length), (13, 6))

    def test_insertion_fixit(self):
        text = (
            "a.c:3:9: error: expected ';'\n"
            "    3 | int y = 1\n"
            "      |         ^\n"
            'fix-it:"a.c":{3:9-3:9}:";"\n'
        )
        fixit = parse_gcc_fixits(text)[0].fixits[-1]
        self.assertTrue(fixit.is_insertion)
        self.assertEqual(fixit.text, ";")

    def test_returns_none_without_fixit_lines(self):
        self.assertIsNone(parse_gcc_fixits(GCC_TEXT))


class ParseAutoTest(unittest.TestCase):
    def test_prefers_json(self):
        _, name = parse_auto(GCC_JSON)
        self.assertEqual(name, "gcc-json")

    def test_falls_back_to_fixits(self):
        _, name = parse_auto(GCC_FIXITS)
        self.assertEqual(name, "gcc-fixits")

    def test_falls_back_to_text(self):
        diagnostics, name = parse_auto(GCC_TEXT)
        self.assertEqual(name, "gcc-text")
        self.assertEqual(len(diagnostics), 1)


class ClangTest(unittest.TestCase):
    """Clang shares the ``fix-it:`` format; only the message wording differs."""

    def test_parseable_fixits(self):
        text = read_fixture("clang_fixits.txt")
        diagnostics = parse_gcc_fixits(text)
        self.assertEqual(len(diagnostics), 1)
        fixit = diagnostics[0].fixits[-1]
        self.assertEqual(fixit.text, "name")
        self.assertEqual((fixit.span.line, fixit.span.byte_column), (3, 1))
        self.assertEqual(fixit.span.byte_length, 3)

    def test_plain_text_caret_marker(self):
        text = read_fixture("clang_plain.txt")
        diagnostics = parse_gcc_text(text)
        self.assertEqual(len(diagnostics), 1)
        fixit = diagnostics[0].fixits[0]
        self.assertEqual(fixit.text, "name")
        self.assertEqual((fixit.span.byte_column, fixit.span.byte_length), (1, 3))

    def test_member_access_fixit(self):
        text = read_fixture("clang_member.txt")
        fixit = parse_gcc_fixits(text)[0].fixits[-1]
        self.assertEqual(fixit.text, "x")
        self.assertEqual((fixit.span.line, fixit.span.byte_column), (5, 15))
        self.assertEqual(fixit.span.byte_length, 2)

    def test_auto_detects_the_fixits_parser(self):
        _, name = parse_auto(read_fixture("clang_fixits.txt"))
        self.assertEqual(name, "gcc-fixits")

    def test_clang_puts_the_fixit_after_the_declared_here_note(self):
        """Real clang output: fix-it follows a later note, belongs to the error."""
        text = (
            "/tmp/a.c:14:13: error: call to undeclared function 'finish'; ISO C99 "
            "and later do not support implicit function declarations "
            "[-Wimplicit-function-declaration]\n"
            "   14 |     int r = finish(start + end);\n"
            "      |             ^\n"
            "/tmp/a.c:14:13: note: did you mean 'finish2'?\n"
            "/tmp/a.c:5:5: note: 'finish2' declared here\n"
            "    5 | int finish2(int n)\n"
            "      |     ^\n"
            "      |     finish2\n"
            'fix-it:"/tmp/a.c":{14:13-14:19}:"finish2"\n'
            "1 error generated.\n"
        )
        diagnostics = parse_gcc_fixits(text)
        self.assertEqual(diagnostics[0].kind, "error")
        self.assertEqual(len(diagnostics[0].fixits), 1)
        fixit = diagnostics[0].fixits[0]
        self.assertEqual(fixit.text, "finish2")
        self.assertEqual((fixit.span.line, fixit.span.byte_column), (14, 13))

    def test_octal_escaped_fixit_filename(self):
        """Clang octal-escapes non-ASCII bytes in the fix-it file name."""
        text = (
            "/tmp/\u6881/a.c:2:13: error: 'foo' undeclared; did you mean 'bar'?\n"
            "    2 | int x = foo;\n"
            "      |         ^~~\n"
            'fix-it:"/tmp/\\346\\242\\201/a.c":{2:9-2:12}:"bar"\n'
        )
        diagnostics = parse_gcc_fixits(text)
        fixits = [f for d in diagnostics for f in d.fixits]
        self.assertEqual(len(fixits), 1)
        self.assertEqual(fixits[0].text, "bar")
        self.assertEqual(fixits[0].span.file, "/tmp/\u6881/a.c")

    def test_span_targets_the_right_bytes(self):
        source = SourceFile("a.c", b"// 1\n// 2\name += 1;\n")
        fixit = parse_gcc_fixits(read_fixture("clang_fixits.txt"))[0].fixits[-1]
        start, end = fixit.span.resolve(source)
        self.assertEqual(source.data[start:end], b"ame")


class EndToEndSpanTest(unittest.TestCase):
    """The parsed byte column must address the right bytes on disk."""

    def test_json_span_targets_the_identifier(self):
        source = SourceFile("a.c", b"// filler\n" * 13 + b"    int r = finish(x);\n")
        fixit = parse_gcc_json(GCC_JSON)[0].fixits[0]
        start, end = fixit.span.resolve(source)
        self.assertEqual(source.data[start:end], b"finish")


if __name__ == "__main__":
    unittest.main()
