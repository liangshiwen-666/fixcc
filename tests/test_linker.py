"""Tests for :mod:`fixcc.linker`."""

from __future__ import annotations

import os
import tempfile
import unittest

from helpers import bootstrap, fixture

bootstrap()

from fixcc.linker import (  # noqa: E402
    damerau_levenshtein,
    missing_symbols,
    source_files,
    suggest_from_linker,
)
from fixcc.model import SourceFile  # noqa: E402

LINKER_OUTPUT = """\
/usr/bin/ld: /tmp/app.o: in function `_start':
(.text+0x1b): undefined reference to `main'
collect2: error: ld returned 1 exit status
"""


def write(folder, name, body):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(body)
    return path


class DistanceTest(unittest.TestCase):
    def test_identical_is_zero(self):
        self.assertEqual(damerau_levenshtein("main", "main"), 0)

    def test_transposition_counts_as_one(self):
        self.assertEqual(damerau_levenshtein("mian", "main"), 1)

    def test_substitution_counts_as_one(self):
        self.assertEqual(damerau_levenshtein("ame", "name"), 1)

    def test_far_apart_is_larger(self):
        self.assertGreater(damerau_levenshtein("mian", "calculate"), 1)


class MissingSymbolsTest(unittest.TestCase):
    def test_backtick_quotes(self):
        self.assertEqual(missing_symbols(LINKER_OUTPUT), ["main"])

    def test_typographic_quotes(self):
        text = "undefined reference to ‘compute_pi’\n"
        self.assertEqual(missing_symbols(text), ["compute_pi"])

    def test_plain_quotes(self):
        text = 'undefined reference to "helper"\n'
        self.assertEqual(missing_symbols(text), ["helper"])

    def test_deduplicates(self):
        text = "undefined reference to `main'\nundefined reference to `main'\n"
        self.assertEqual(missing_symbols(text), ["main"])

    def test_no_symbols(self):
        self.assertEqual(missing_symbols("everything is fine\n"), [])

    def test_msvc_lnk2019_english(self):
        text = (
            "nodef.obj : error LNK2019: unresolved external symbol finish "
            "referenced in function main\n"
            "nodef.exe : fatal error LNK1120: 1 unresolved externals\n"
        )
        self.assertEqual(missing_symbols(text), ["finish"])

    def test_msvc_lnk2019_localized(self):
        text = (
            "nodef.obj : error LNK2019: 无法解析的外部符号 finish，"
            "函数 main 中引用了该符号\n"
        )
        self.assertEqual(missing_symbols(text), ["finish"])

    def test_msvc_lnk2019_strips_the_x86_underscore(self):
        text = (
            "nodef.obj : error LNK2019: unresolved external symbol _finish "
            "referenced in function _main\n"
        )
        self.assertEqual(missing_symbols(text), ["finish"])

    def test_msvc_lnk1561_means_main_is_missing(self):
        text = "LINK : fatal error LNK1561: entry point must be defined\n"
        self.assertEqual(missing_symbols(text), ["main"])


class SourceFilesTest(unittest.TestCase):
    def test_keeps_only_sources(self):
        paths = ["a.c", "-o", "app", "b.cpp", "README.md"]
        self.assertEqual(source_files(paths), ["a.c", "b.cpp"])


class SuggestFromLinkerTest(unittest.TestCase):
    def test_finds_the_misspelled_definition(self):
        path = fixture("mian.c")
        diagnostics = suggest_from_linker(LINKER_OUTPUT, [path])
        self.assertEqual(len(diagnostics), 1)
        fixit = diagnostics[0].fixits[0]
        self.assertEqual(fixit.text, "main")
        self.assertEqual(fixit.origin, "linker")
        self.assertEqual((fixit.span.line, fixit.span.byte_column), (2, 5))

    def test_mingw_reports_winmain_when_main_is_missing(self):
        """MinGW's startup references WinMain, so `int mian()` still maps to main."""
        text = (
            "crtexewin.c:(.text+0x119): undefined reference to `WinMain'\n"
            "collect2.exe: error: ld returned 1 exit status\n"
        )
        diagnostics = suggest_from_linker(text, [fixture("mian.c")])
        self.assertEqual(len(diagnostics), 1)
        self.assertEqual(diagnostics[0].fixits[0].text, "main")

    def test_msvc_missing_entry_point(self):
        text = "LINK : fatal error LNK1561: 必须定义入口点\n"
        diagnostics = suggest_from_linker(text, [fixture("mian.c")])
        self.assertEqual(len(diagnostics), 1)
        self.assertEqual(diagnostics[0].fixits[0].text, "main")

    def test_fixit_rewrites_the_right_bytes(self):
        path = fixture("mian.c")
        source = SourceFile.load(path)
        fixit = suggest_from_linker(LINKER_OUTPUT, [path])[0].fixits[0]
        start, end = fixit.span.resolve(source)
        self.assertEqual(source.data[start:end], b"mian")

    def test_correct_definition_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "ok.c", "int main(void) { return 0; }\n")
            self.assertEqual(suggest_from_linker(LINKER_OUTPUT, [path]), [])

    def test_distant_name_is_not_suggested(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "x.c", "int compute(void) { return 0; }\n")
            self.assertEqual(suggest_from_linker(LINKER_OUTPUT, [path]), [])

    def test_statement_is_not_a_definition(self):
        """`return foo(1);` must not be treated as a definition of foo."""
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.c", "int f(void) {\n    return foo(1);\n}\n")
            text = "undefined reference to `foo'\n"
            self.assertEqual(suggest_from_linker(text, [path]), [])

    def test_typographic_linker_output(self):
        path = fixture("mian.c")
        text = "undefined reference to ‘main’\n"
        self.assertEqual(len(suggest_from_linker(text, [path])), 1)

    def test_missing_file_is_skipped(self):
        self.assertEqual(suggest_from_linker(LINKER_OUTPUT, ["/nope/a.c"]), [])


if __name__ == "__main__":
    unittest.main()
