"""Tests for :mod:`fixcc.infer` and the MSVC parser."""

from __future__ import annotations

import os
import tempfile
import unittest

from helpers import bootstrap, fixture

bootstrap()

from fixcc.infer import (  # noqa: E402
    damerau_levenshtein,
    declarations,
    enrich,
    identifier_length,
    missing_name,
    near_miss,
)
from fixcc.model import Diagnostic, FixIt, SourceFile, Span  # noqa: E402
from fixcc.parsers import parse_auto, parse_msvc  # noqa: E402

MSVC_OUTPUT = """\
a.c(3,1): error C2065: 'ame': undeclared identifier
"""


def write(folder, name, body):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(body)
    return path


class DeclarationTest(unittest.TestCase):
    def test_finds_functions_and_variables(self):
        names = {d.name for d in declarations(fixture("infer.c"))}
        self.assertIn("mian", names)
        self.assertIn("name", names)
        self.assertIn("count", names)

    def test_a_statement_is_not_a_declaration(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.c", "int f(void) {\n    return foo(1);\n}\n")
            names = {d.name for d in declarations(path)}
        self.assertNotIn("foo", names)

    def test_missing_file_is_empty(self):
        self.assertEqual(declarations("/nope/a.c"), [])

    def test_byte_column(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "b.c", "int abc = 0;\n")
            declaration = declarations(path)[0]
        self.assertEqual((declaration.line, declaration.byte_column), (1, 5))
        self.assertEqual(declaration.length, 3)


class DistanceTest(unittest.TestCase):
    def test_transposition_is_one(self):
        self.assertEqual(damerau_levenshtein("mian", "main"), 1)

    def test_identical_is_zero(self):
        self.assertEqual(damerau_levenshtein("name", "name"), 0)


class MissingNameTest(unittest.TestCase):
    def test_msvc_c4013_uses_the_code_independent_of_wording(self):
        message = "“finish”未定义；假设外部返回 int [C4013]"
        self.assertEqual(missing_name(message), "finish")

    def test_msvc_c4013_english(self):
        message = "'finish' undefined; assuming extern returning int [C4013]"
        self.assertEqual(missing_name(message), "finish")

    def test_msvc_c2065_chinese(self):
        message = "“ame”: 未声明的标识符 [C2065]"
        self.assertEqual(missing_name(message), "ame")

    def test_gcc_wording(self):
        self.assertEqual(missing_name("'ame' undeclared"), "ame")

    def test_clang_wording(self):
        self.assertEqual(
            missing_name("use of undeclared identifier 'ame'; did you mean 'name'?"),
            "ame",
        )

    def test_msvc_wording(self):
        self.assertEqual(missing_name("'ame': undeclared identifier [C2065]"), "ame")

    def test_member_wording(self):
        self.assertEqual(
            missing_name("'struct point' has no member named 'xx'"), "xx"
        )

    def test_no_name(self):
        self.assertIsNone(missing_name("expected '; before 'return'"))


class NearMissTest(unittest.TestCase):
    def test_picks_the_closest(self):
        pool = declarations(fixture("infer.c"))
        best = near_miss("ame", pool)
        self.assertEqual(best[0].name, "name")

    def test_same_name_is_excluded(self):
        pool = declarations(fixture("infer.c"))
        self.assertNotIn("name", [d.name for d in near_miss("name", pool)])

    def test_distant_name_is_not_suggested(self):
        pool = declarations(fixture("infer.c"))
        self.assertEqual(near_miss("zzzzzz", pool), [])


class IdentifierLengthTest(unittest.TestCase):
    def test_measures_the_token_at_the_position(self):
        source = SourceFile("a.c", b"int r = finish(x);\n")
        self.assertEqual(identifier_length(source, 1, 9), 6)


class EnrichTest(unittest.TestCase):
    def _diagnostic(self, path, line=6, column=12):
        return Diagnostic(
            kind="error",
            message="'ame' undeclared (first use in this function)",
            file=path,
            line=line,
            byte_column=column,
        )

    def test_adds_a_fixit_the_compiler_omitted(self):
        path = fixture("infer.c")
        diagnostics = enrich([self._diagnostic(path)], [path])
        fixit = diagnostics[0].fixits[0]
        self.assertEqual(fixit.text, "name")
        self.assertEqual(fixit.origin, "inferred")
        self.assertEqual((fixit.span.line, fixit.span.byte_column), (6, 12))

    def test_fixit_replaces_the_right_bytes(self):
        path = fixture("infer.c")
        source = SourceFile.load(path)
        fixit = enrich([self._diagnostic(path)], [path])[0].fixits[0]
        start, end = fixit.span.resolve(source)
        self.assertEqual(source.data[start:end], b"ame")

    def test_message_mentions_the_suggestion(self):
        path = fixture("infer.c")
        message = enrich([self._diagnostic(path)], [path])[0].message
        self.assertIn("did you mean 'name'?", message)

    def test_existing_fixits_are_left_alone(self):
        path = fixture("infer.c")
        existing = FixIt(span=Span(path, 6, 12, 3), text="name", origin="gcc-json")
        diagnostic = self._diagnostic(path)
        diagnostic.fixits.append(existing)
        result = enrich([diagnostic], [path])
        self.assertEqual(len(result[0].fixits), 1)
        self.assertIs(result[0].fixits[0], existing)

    def test_no_candidate_changes_nothing(self):
        path = fixture("infer.c")
        diagnostic = self._diagnostic(path)
        diagnostic.message = "'zzzzzz' undeclared"
        result = enrich([diagnostic], [path])
        self.assertEqual(result[0].fixits, [])

    def test_unknown_type_name_with_stray_prefix(self):
        """`nmeint` is `int` with a prefix; no edit distance finds that."""
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "t.c", "nmeint main(void) { return 0; }\n")
            diagnostic = Diagnostic(
                kind="error",
                message="unknown type name ‘nmeint’",
                file=path,
                line=1,
                byte_column=1,
            )
            enrich([diagnostic], [path])
            fixit = diagnostic.fixits[0]
            self.assertEqual(fixit.text, "int")
            self.assertEqual(fixit.origin, "inferred")
            source = SourceFile.load(path)
            start, end = fixit.span.resolve(source)
            self.assertEqual(source.data[start:end], b"nmeint")

    def test_unknown_type_without_a_keyword_is_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "t.c", "wibble main(void) { return 0; }\n")
            diagnostic = Diagnostic(
                kind="error",
                message="unknown type name ‘wibble’",
                file=path,
                line=1,
                byte_column=1,
            )
            self.assertEqual(enrich([diagnostic], [path])[0].fixits, [])

    def test_same_file_wins_over_another_file(self):
        with tempfile.TemporaryDirectory() as folder:
            target = write(folder, "t.c", "int name = 0;\nint ame = 1;\n")
            other = write(folder, "o.c", "int nane = 0;\n")
            diagnostic = self._diagnostic(target, line=2, column=5)
            fixit = enrich([diagnostic], [other, target])[0].fixits[0]
            self.assertEqual(fixit.span.file, target)
            self.assertEqual(fixit.text, "name")

    def test_ambiguous_candidates_are_refused(self):
        """Two names at the same distance must not produce a guess."""
        with tempfile.TemporaryDirectory() as folder:
            path = write(
                folder,
                "t.c",
                "int nxxa = 0;\nint nxxb = 0;\nint main(void) { return nxxx; }\n",
            )
            # Both candidates are exactly one edit from the target.
            self.assertEqual(damerau_levenshtein("nxxa", "nxxx"), 1)
            self.assertEqual(damerau_levenshtein("nxxb", "nxxx"), 1)
            diagnostic = Diagnostic(
                kind="error",
                message="'nxxx' undeclared (first use in this function)",
                file=path,
                line=3,
                byte_column=25,
            )
            result = enrich([diagnostic], [path])
            self.assertEqual(result[0].fixits, [])

    def test_unique_candidate_at_distance_three_is_accepted(self):
        """With max_distance=3 a lone candidate three edits away is used."""
        with tempfile.TemporaryDirectory() as folder:
            path = write(
                folder,
                "t.c",
                "int name = 0;\nint main(void) { return nxxx; }\n",
            )
            self.assertEqual(damerau_levenshtein("name", "nxxx"), 3)
            diagnostic = Diagnostic(
                kind="error",
                message="'nxxx' undeclared (first use in this function)",
                file=path,
                line=2,
                byte_column=25,
            )
            result = enrich([diagnostic], [path], max_distance=3)
            fixit = result[0].fixits[0]
            self.assertEqual(fixit.text, "name")
            self.assertEqual(fixit.origin, "inferred")


class MsvcParserTest(unittest.TestCase):
    def test_parses_the_header(self):
        diagnostics = parse_msvc(MSVC_OUTPUT)
        self.assertEqual(len(diagnostics), 1)
        self.assertEqual(diagnostics[0].file, "a.c")
        self.assertEqual((diagnostics[0].line, diagnostics[0].byte_column), (3, 1))
        self.assertIn("C2065", diagnostics[0].message)

    def test_path_with_spaces_and_drive(self):
        text = "C:\\work dir\\a.c(12,4): error C2143: syntax error: missing ';'\n"
        diagnostic = parse_msvc(text)[0]
        self.assertEqual(diagnostic.file, "C:\\work dir\\a.c")
        self.assertEqual((diagnostic.line, diagnostic.byte_column), (12, 4))

    def test_warning_kind(self):
        text = "a.c(1,1): warning C4101: 'x': unreferenced local variable\n"
        self.assertEqual(parse_msvc(text)[0].kind, "warning")

    def test_returns_none_for_gcc_output(self):
        self.assertIsNone(parse_msvc("a.c:3:1: error: something\n"))

    def test_auto_falls_through_to_msvc(self):
        _, name = parse_auto(MSVC_OUTPUT)
        self.assertEqual(name, "msvc")

    def test_end_to_end_with_inference(self):
        """MSVC gives no fixit; enrich must supply one."""
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "a.c", "int name = 0;\nint main(void) {\n    return ame;\n}\n")
            diagnostics = parse_msvc(
                "a.c(3,12): error C2065: 'ame': undeclared identifier\n"
            )
            diagnostics[0].file = path
            enrich(diagnostics, [path])
            fixit = diagnostics[0].fixits[0]
            source = SourceFile.load(path)
            start, end = fixit.span.resolve(source)
            self.assertEqual(source.data[start:end], b"ame")
            self.assertEqual(fixit.text, "name")

    def test_header_without_a_column(self):
        """MSVC's classic format reports only the line."""
        text = "a.c(3): error C2065: 'ame': undeclared identifier\n"
        diagnostic = parse_msvc(text)[0]
        self.assertEqual((diagnostic.line, diagnostic.byte_column), (3, 1))

    def test_infers_the_identifier_when_the_column_is_missing(self):
        """The column falls back to the identifier's place on the line."""
        with tempfile.TemporaryDirectory() as folder:
            path = write(
                folder,
                "a.c",
                "int name = 0;\nint main(void) {\n    return ame;\n}\n",
            )
            diagnostics = parse_msvc("a.c(3): error C2065: 'ame': undeclared identifier\n")
            diagnostics[0].file = path
            enrich(diagnostics, [path])
            fixit = diagnostics[0].fixits[0]
            self.assertEqual((fixit.span.line, fixit.span.byte_column), (3, 12))
            self.assertEqual(fixit.text, "name")

    def test_localized_c4013_and_c2065_still_infer(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(
                folder,
                "a.c",
                "int finish2(int n){return n;}\n"
                "int main(void){return finish(1);}\n",
            )
            diagnostics = parse_msvc(
                "a.c(2,23): error C4013: “finish”未定义；假设外部返回 int\n"
            )
            diagnostics[0].file = path
            enrich(diagnostics, [path])
            self.assertEqual(diagnostics[0].fixits[0].text, "finish2")


if __name__ == "__main__":
    unittest.main()
