"""End-to-end tests against a real MSVC toolchain (``cl.exe``).

The ordinary Windows CI matrix has no Visual Studio developer environment, so
``cl`` is not on ``PATH`` there and these tests skip.  The dedicated MSVC job
activates it with ``ilammy/msvc-dev-cmd`` and runs them for real.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import platform
import shutil
import tempfile
import unittest

from helpers import bootstrap, fixture

bootstrap()

from fixcc.cli import EXIT_APPLIED, EXIT_OK, main  # noqa: E402

HAVE_CL = platform.system() == "Windows" and shutil.which("cl") is not None


def run(argv):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


@unittest.skipUnless(HAVE_CL, "needs MSVC cl.exe (Visual Studio developer prompt)")
class RealMsvcTest(unittest.TestCase):
    def test_fixes_implicit_declaration_and_builds(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.c")
            shutil.copyfile(fixture("undeclared.c"), source)
            output = os.path.join(folder, "app.exe")
            obj = os.path.join(folder, "a.obj")
            code, out, err = run(
                [
                    "--compiler", "cl", "--yes", "--no-backup", "--no-color",
                    "/Fo:" + obj, "/Fe:" + output, source,
                ]
            )
            with open(source, "r", encoding="utf-8") as handle:
                body = handle.read()
            self.assertTrue(os.path.isfile(output), out + err)
        self.assertEqual(code, EXIT_APPLIED, out + err)
        self.assertIn("finish2(start + end)", body)
        self.assertIn("1 fix(es) in 1 file(s)", out)
        self.assertIn("build ok", out)

    def test_inserts_a_missing_semicolon(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.c")
            with open(source, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(
                    "int main(void) {\n"
                    "    int x = 1\n"
                    "    return x;\n"
                    "}\n"
                )
            code, out, err = run(
                [
                    "--compiler", "cl", "--yes", "--no-backup", "--no-color",
                    "/Fo:" + os.path.join(folder, "a.obj"),
                    "/Fe:" + os.path.join(folder, "a.exe"),
                    source,
                ]
            )
            with open(source, "r", encoding="utf-8") as handle:
                body = handle.read().replace("\r\n", "\n")
        self.assertEqual(code, EXIT_APPLIED, out + err)
        self.assertIn("int x = 1;", body)

    def test_missing_entry_point_is_renamed(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "mian.c")
            shutil.copyfile(fixture("mian.c"), source)
            output = os.path.join(folder, "app.exe")
            obj = os.path.join(folder, "mian.obj")
            code, out, err = run(
                [
                    "--compiler", "cl", "--yes", "--no-backup", "--no-color",
                    "/Fo:" + obj, "/Fe:" + output, source,
                ]
            )
            with open(source, "r", encoding="utf-8") as handle:
                body = handle.read()
            self.assertTrue(os.path.isfile(output), out + err)
        self.assertEqual(code, EXIT_APPLIED, out + err)
        self.assertIn("int main(", body)
        self.assertIn("build ok", out)

    def test_clean_file_builds(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.c")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("int main(void) { return 0; }\n")
            output = os.path.join(folder, "app.exe")
            code, out, err = run(
                [
                    "--compiler", "cl", "--no-color",
                    "/Fo:" + os.path.join(folder, "a.obj"),
                    "/Fe:" + output, source,
                ]
            )
            self.assertTrue(os.path.isfile(output), out + err)
        self.assertEqual(code, EXIT_OK, out + err)
        self.assertIn("nothing to fix", out)
        self.assertIn("build ok", out)

    def test_json_reports_the_inferred_fixit(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.c")
            shutil.copyfile(fixture("undeclared.c"), source)
            code, out, err = run(["--compiler", "cl", "--json", source])
        self.assertEqual(code, EXIT_OK, err)
        payload = json.loads(out)
        self.assertEqual(payload["parser"], "msvc")
        self.assertIn("/diagnostics:column", payload["command"])
        fixits = [
            fixit
            for diagnostic in payload["diagnostics"]
            for fixit in diagnostic["fixits"]
        ]
        self.assertTrue(fixits, out)
        self.assertEqual(fixits[0]["text"], "finish2")
        self.assertEqual(fixits[0]["origin"], "inferred")


if __name__ == "__main__":
    unittest.main()
