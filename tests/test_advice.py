"""Tests for :mod:`fixcc.advice` — the default diagnosis layer."""

from __future__ import annotations

import os
import tempfile
import unittest

from helpers import bootstrap

bootstrap()

from fixcc.advice import advise, classify  # noqa: E402
from fixcc.model import Diagnostic, FixIt, SourceFile, Span  # noqa: E402


def write(folder, name, body):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(body)
    return path


def diagnostic(message, path="a.c", line=1, column=1, fixits=None):
    return Diagnostic(
        kind="error",
        message=message,
        file=path,
        line=line,
        byte_column=column,
        fixits=list(fixits or []),
    )


class ClassifyTest(unittest.TestCase):
    def test_missing_include(self):
        advice = classify(diagnostic("implicit declaration of function ‘printf’"))
        self.assertEqual(advice.category, "missing-include")
        self.assertEqual(advice.fixit_text, "#include <stdio.h>\n")
        self.assertIn("top of the file", advice.direction)

    def test_missing_include_for_math(self):
        advice = classify(diagnostic("implicit declaration of function ‘sqrt’"))
        self.assertEqual(advice.fixit_text, "#include <math.h>\n")

    def test_unknown_function_gets_a_direction_only(self):
        advice = classify(diagnostic("implicit declaration of function ‘wibble’"))
        self.assertEqual(advice.category, "missing-declaration")
        self.assertIsNone(advice.fixit_text)

    def test_link_library(self):
        advice = classify(diagnostic("undefined reference to `sqrt'"))
        self.assertEqual(advice.category, "link-library")
        self.assertIn("-lm", advice.direction)

    def test_link_pthread(self):
        advice = classify(diagnostic("undefined reference to `pthread_create'"))
        self.assertIn("-pthread", advice.direction)

    def test_undefined_symbol(self):
        advice = classify(diagnostic("undefined reference to `wibble'"))
        self.assertEqual(advice.category, "undefined-symbol")

    def test_namespace_typo(self):
        advice = classify(diagnostic("‘st’ has not been declared", "a.cpp"))
        self.assertEqual(advice.category, "namespace-typo")
        self.assertEqual(advice.fixit_text, "std")

    def test_clang_namespace_wording(self):
        advice = classify(
            diagnostic("use of undeclared identifier ‘st’", "a.cpp")
        )
        self.assertEqual(advice.category, "namespace-typo")
        self.assertEqual(advice.fixit_text, "std")

    def test_unknown_namespace_is_not_guessed(self):
        """`vectr` is close to `vector`, but that is not a namespace."""
        advice = classify(
            diagnostic("‘vectr’ is not a class or namespace", "a.cpp")
        )
        self.assertEqual(advice.category, "undeclared-name")
        self.assertIsNone(advice.fixit_text)

    def test_undeclared_cpp_name(self):
        advice = classify(diagnostic("‘wibble’ has not been declared", "a.cpp"))
        self.assertEqual(advice.category, "undeclared-name")
        self.assertIsNone(advice.fixit_text)

    def test_missing_semicolon(self):
        advice = classify(diagnostic("expected ‘,’ or ‘;’ before ‘return’"))
        self.assertEqual(advice.category, "missing-semicolon")
        self.assertIsNone(advice.fixit_text)
        self.assertIn("previous statement", advice.direction)

    def test_msvc_missing_semicolon_english(self):
        advice = classify(diagnostic("syntax error: missing ';' before 'return' [C2143]"))
        self.assertEqual(advice.category, "missing-semicolon")

    def test_msvc_missing_semicolon_localized(self):
        """C2143 and the quoted semicolon are locale-independent."""
        advice = classify(diagnostic("语法错误: 缺少“;”(在“return”的前面) [C2143]"))
        self.assertEqual(advice.category, "missing-semicolon")

    def test_msvc_c2143_missing_paren_is_not_a_semicolon(self):
        """C2143 also covers other missing tokens; only ';' gets this advice."""
        self.assertIsNone(
            classify(diagnostic("syntax error: missing ')' before ';' [C2143]"))
        )

    def test_missing_return(self):
        advice = classify(
            diagnostic("control reaches end of non-void function ‘main’")
        )
        self.assertEqual(advice.category, "missing-return")
        self.assertIsNone(advice.fixit_text)

    def test_missing_header(self):
        advice = classify(diagnostic("fatal error: foo.h: No such file or directory"))
        self.assertEqual(advice.category, "missing-header")

    def test_format_mismatch(self):
        advice = classify(
            diagnostic("format ‘%d’ expects argument of type ‘int’")
        )
        self.assertEqual(advice.category, "format-mismatch")

    def test_uninitialized(self):
        advice = classify(diagnostic("‘x’ is used uninitialized in this function"))
        self.assertEqual(advice.category, "uninitialized")

    def test_assignment_as_condition(self):
        advice = classify(
            diagnostic("suggest parentheses around assignment used as truth value")
        )
        self.assertEqual(advice.category, "assignment-as-condition")
        self.assertIn("==", advice.direction)
        self.assertIsNone(advice.fixit_text)

    def test_array_out_of_bounds(self):
        advice = classify(
            diagnostic("array subscript 5 is above array bounds of 'int[3]'")
        )
        self.assertEqual(advice.category, "array-out-of-bounds")
        self.assertIn("0..2", advice.direction)
        self.assertIsNone(advice.fixit_text)

    def test_switch_fallthrough(self):
        advice = classify(
            diagnostic("this statement may fall through to the next case")
        )
        self.assertEqual(advice.category, "switch-fallthrough")
        self.assertIn("break", advice.direction)
        self.assertIsNone(advice.fixit_text)

    def test_unrelated_message_has_no_advice(self):
        self.assertIsNone(classify(diagnostic("undefined label ‘foo’")))


class AdviseTest(unittest.TestCase):
    def test_inserts_the_include_at_the_top(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "a.c", "int main(void) {\n    printf(\"x\");\n}\n")
            source = SourceFile.load(path)
            d = diagnostic("implicit declaration of function ‘printf’", path, 2, 5)
            advise([d], {path: source})
            self.assertEqual(len(d.fixits), 1)
            fixit = d.fixits[0]
            self.assertEqual((fixit.span.line, fixit.span.byte_column), (1, 1))
            self.assertEqual(fixit.text, "#include <stdio.h>\n")
            self.assertEqual(fixit.origin, "advice")
            start, end = fixit.span.resolve(source)
            self.assertEqual((start, end), (0, 0))

    def test_skips_when_already_included(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "a.c", "#include <stdio.h>\nint main(void) {}\n")
            source = SourceFile.load(path)
            d = diagnostic("implicit declaration of function ‘printf’", path)
            advise([d], {path: source})
            self.assertEqual(d.fixits, [])
            self.assertEqual(d.category, "missing-include")

    def test_replaces_gccs_badly_positioned_include(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "a.c", "int main(void) {\n    printf(\"x\");\n}\n")
            source = SourceFile.load(path)
            gcc_fixit = FixIt(span=Span(path, 2, 5, 0), text="#include <stdio.h>\n",
                              origin="gcc-json")
            d = diagnostic("implicit declaration of function ‘printf’", path, 2, 5,
                           [gcc_fixit])
            advise([d], {path: source})
            self.assertEqual(len(d.fixits), 1)
            self.assertEqual(d.fixits[0].origin, "advice")
            self.assertEqual((d.fixits[0].span.line, d.fixits[0].span.byte_column), (1, 1))

    def test_does_not_compete_with_other_fixits(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "a.c", "int main(void) {}\n")
            source = SourceFile.load(path)
            existing = FixIt(span=Span(path, 1, 5, 4), text="name", origin="gcc-json")
            d = diagnostic("undefined reference to `sqrt'", path, fixits=[existing])
            advise([d], {path: source})
            self.assertEqual(d.fixits, [existing])
            self.assertEqual(d.category, "link-library")
            self.assertIn("-lm", d.hint)

    def test_missing_file_is_ignored(self):
        d = diagnostic("implicit declaration of function ‘printf’", "/nope/a.c")
        advise([d], {})
        self.assertEqual(d.fixits, [])

    def test_sets_category_and_hint(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "a.c", "int main(void) {}\n")
            source = SourceFile.load(path)
            d = diagnostic("control reaches end of non-void function ‘main’", path)
            advise([d], {path: source})
            self.assertEqual(d.category, "missing-return")
            self.assertIn("return", d.hint)

    def test_msvc_missing_semicolon_inserts_on_the_previous_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(
                folder,
                "a.c",
                "int main(void) {\n    int x = 1\n    return x;\n}\n",
            )
            source = SourceFile.load(path)
            d = diagnostic(
                "语法错误: 缺少“;”(在“return”的前面) [C2143]", path, 3, 5
            )
            advise([d], {path: source})
            self.assertEqual(d.category, "missing-semicolon")
            fixit = d.fixits[0]
            self.assertEqual(
                (fixit.span.line, fixit.span.byte_column, fixit.text),
                (2, 14, ";"),
            )


if __name__ == "__main__":
    unittest.main()
