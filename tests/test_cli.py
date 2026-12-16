"""End-to-end tests for :mod:`fixcc.cli`."""

from __future__ import annotations

import contextlib
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import fixture  # noqa: F401  (path bootstrap)

from fixcc.cli import (
    EXIT_APPLIED,
    EXIT_OK,
    _build_command as build_command,
    _diagnosis_command,
    _split_command as split_command,
    build_parser,
    main,
)

#: MinGW's cc1.exe cannot open files whose path is not valid in the ANSI
#: codepage, so a build test is meaningless under a non-ASCII temp directory.
HAVE_GCC = shutil.which("gcc") is not None
ASCII_TEMP = tempfile.gettempdir().isascii()
GCC_VERSION = ""
if HAVE_GCC:
    try:
        GCC_VERSION = subprocess.run(
            [shutil.which("gcc"), "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=5,
        ).stdout.decode("utf-8", errors="replace").lower()
    except (OSError, subprocess.SubprocessError):
        pass
GNU_TOOLCHAIN = "gcc" in GCC_VERSION and "clang" not in GCC_VERSION
GNU_LINKER = platform.system() == "Linux" or "mingw" in GCC_VERSION
HAS_CPP_DRIVER = shutil.which("g++") is not None or shutil.which("clang++") is not None


def run(argv):
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


class ApplyPlanTest(unittest.TestCase):
    """Agent mode: fixcc reports, the agent edits, fixcc applies."""

    def _plan(self, folder, edits, command=None):
        path = os.path.join(folder, "plan.json")
        payload = {
            "fixcc": "0.1.0",
            "command": command or [],
            "diagnostics": [{"fixits": edits}],
        }
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        return path

    def test_applies_the_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.c")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("int r = finish(x);\n")
            plan = self._plan(folder, [{
                "file": source, "text": "finish2",
                "line": 1, "byte_column": 9, "byte_length": 6,
            }])
            code, out, _ = run(["--apply-plan", plan, "--yes", "--no-backup"])
            with open(source, "r", encoding="utf-8") as handle:
                body = handle.read()
        self.assertEqual(code, EXIT_APPLIED)
        self.assertIn("finish2", body)
        self.assertIn("1 fix(es)", out)

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.c")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("int r = finish(x);\n")
            plan = self._plan(folder, [{
                "file": source, "text": "finish2",
                "line": 1, "byte_column": 9, "byte_length": 6,
            }])
            code, _, _ = run(["--apply-plan", plan, "--yes", "--dry-run"])
            with open(source, "r", encoding="utf-8") as handle:
                body = handle.read()
        self.assertEqual(code, EXIT_OK)
        self.assertIn("finish(x)", body)

    def test_empty_plan_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            plan = self._plan(folder, [])
            code, out, _ = run(["--apply-plan", plan, "--yes"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("no edits", out)

    def test_missing_plan_is_an_error(self):
        code, _, err = run(["--apply-plan", "/definitely/not/here.json"])
        self.assertEqual(code, 3)
        self.assertIn("cannot read plan", err)

    def test_malformed_plan_is_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "plan.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("{ not json")
            code, _, err = run(["--apply-plan", path, "--yes"])
        self.assertEqual(code, 3)
        self.assertIn("invalid JSON", err)


@unittest.skipUnless(HAVE_GCC and ASCII_TEMP, "needs gcc and an ASCII temp path")
class ResponseFileTest(unittest.TestCase):
    """``@args.txt`` support (CMake and friends pass flags this way)."""

    @unittest.skipUnless(HAVE_GCC, "needs a C compiler")
    def test_expands_a_response_file(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.c")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("int finish2(int n){return n;}\n"
                             "int main(void){int r = finish(3);return r;}\n")
            rsp = os.path.join(folder, "args.txt")
            with open(rsp, "w", encoding="utf-8") as handle:
                handle.write(f"{source}\n")
            code, out, _ = run(["--yes", "--no-backup", "--no-color", "@" + rsp])
            body = read_bytes(source)
        self.assertIn("1 fix(es)", out)
        self.assertIn(b"finish2", body)

    @unittest.skipUnless(HAVE_GCC, "needs a C compiler")
    def test_nested_response_files(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.c")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("int finish2(int n){return n;}\n"
                             "int main(void){int r = finish(3);return r;}\n")
            inner = os.path.join(folder, "inner.txt")
            with open(inner, "w", encoding="utf-8") as handle:
                handle.write(f"{source}\n")
            outer = os.path.join(folder, "outer.txt")
            with open(outer, "w", encoding="utf-8") as handle:
                handle.write(f"@{inner}\n")
            code, out, _ = run(["--yes", "--no-backup", "--no-color", "@" + outer])
        self.assertIn("1 fix(es)", out)

    @unittest.skipUnless(HAVE_GCC, "needs a C compiler")
    def test_quoted_path_with_a_space(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a b.c")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("int finish2(int n){return n;}\n"
                             "int main(void){int r = finish(3);return r;}\n")
            rsp = os.path.join(folder, "args.txt")
            with open(rsp, "w", encoding="utf-8") as handle:
                handle.write(f'"{source}"\n')
            code, out, _ = run(["--yes", "--no-backup", "--no-color", "@" + rsp])
            body = read_bytes(source)
        self.assertIn("1 fix(es)", out)
        self.assertIn(b"finish2", body)

    def test_missing_response_file_is_an_error(self):
        code, _, err = run(["@/definitely/not/here.txt"])
        self.assertEqual(code, 3)
        self.assertIn("response file not found", err)

    def test_deep_nesting_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            first = os.path.join(folder, "0.txt")
            previous = first
            for index in range(1, 15):
                current = os.path.join(folder, f"{index}.txt")
                with open(current, "w", encoding="utf-8") as handle:
                    handle.write(f"@{previous}\n")
                previous = current
            code, _, err = run(["@" + previous])
        self.assertEqual(code, 3)
        self.assertIn("nested more than", err)


class ParallelListingTest(unittest.TestCase):
    def test_jobs_scans_files_in_parallel(self):
        from unittest import mock

        from fixcc.model import Diagnostic, FixIt, Span

        def fake_analyse(path):
            return [Diagnostic(
                kind="error",
                message="'ame' undeclared",
                file=path,
                line=1,
                byte_column=1,
                fixits=[FixIt(span=Span(path, 1, 1, 3), text="name")],
            )]

        with mock.patch("fixcc.cli.analyse", fake_analyse):
            code, out, _ = run(["--jobs", "3", "--list-fixits", "a.c", "b.c", "c.c"])
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(out.count("fix(es) available"), 1)
        self.assertIn("3 fix(es) available", out)
        for name in ("a.c", "b.c", "c.c"):
            self.assertIn(name, out)

    def test_jobs_is_ignored_for_a_single_file(self):
        with mock.patch("fixcc.cli.analyse") as analyse:
            analyse.return_value = []
            run(["--jobs", "4", "--list-fixits", "a.c"])
        self.assertEqual(analyse.call_count, 0)


@unittest.skipUnless(HAVE_GCC and ASCII_TEMP, "needs gcc and an ASCII temp path")
class ListFixitsTest(unittest.TestCase):
    @unittest.skipUnless(HAVE_GCC, "needs a C compiler")
    def test_lists_fixits_without_changing_anything(self):
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.c")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("int finish2(int n){return n;}\n"
                             "int main(void){int r = finish(3);return r;}\n")
            before = read_bytes(source)
            code, out, _ = run(["--list-fixits", "--no-color", source])
            after = read_bytes(source)
        self.assertEqual(code, EXIT_OK)
        self.assertIn("finish2", out)
        self.assertIn("fix(es) available", out)
        self.assertEqual(before, after)


class VersionTest(unittest.TestCase):
    def test_version_block_mentions_the_environment(self):
        code, out, _ = run(["--version"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("fixcc", out)
        self.assertIn("python", out)
        self.assertIn("platform", out)
        self.assertIn("compilers", out)

    def test_version_block_mentions_authorship(self):
        code, out, _ = run(["--version"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("homepage", out)
        self.assertIn("author", out)
        self.assertIn("license", out)
        self.assertIn("compilers", out)

    def test_version_block_mentions_maintainer_fields(self):
        code, out, _ = run(["--version"])
        self.assertEqual(code, EXIT_OK)
        for field in ("author", "org", "email", "license", "homepage"):
            self.assertIn(field, out)

    def test_doctor_reports_the_setup(self):
        code, out, _ = run(["doctor"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("fixcc doctor", out)
        self.assertIn("defaults", out)
        self.assertIn("only=all", out)

    def test_doctor_is_not_treated_as_a_file(self):
        """`fixcc doctor` must not try to compile a file named 'doctor'."""
        code, out, err = run(["doctor"])
        self.assertNotIn("no such file", err)
        self.assertEqual(code, EXIT_OK)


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


class PassThroughTest(unittest.TestCase):
    """fixcc is a compiler wrapper: unknown flags go to the compiler."""

    def setUp(self):
        from fixcc.compiler import clear_cache

        clear_cache()

    def tearDown(self):
        from fixcc.compiler import clear_cache

        clear_cache()

    def _build(self, argv, compiler=None):
        parser = build_parser()
        args, extra = parser.parse_known_args(argv)
        args.command = []
        args.extra = extra
        args.inject = True
        args.no_inject = False
        if compiler is not None:
            args.compiler = compiler
        # Compiler selection tests should not depend on which toolchains the
        # current runner happens to have installed.
        with mock.patch("fixcc.cli.shutil.which", side_effect=lambda name: name), mock.patch(
            "fixcc.cli.subprocess.run",
            return_value=mock.Mock(stdout=b"gcc (GCC) 15.2.0"),
        ):
            return build_command(args)

    def _build_with_toolchains(self, argv, toolchains, compiler=None):
        parser = build_parser()
        args, extra = parser.parse_known_args(argv)
        args.command = []
        args.extra = extra
        args.inject = True
        args.no_inject = False
        if compiler is not None:
            args.compiler = compiler
        available = set(toolchains)
        with mock.patch(
            "fixcc.cli.shutil.which",
            side_effect=lambda name: name if name in available else None,
        ), mock.patch(
            "fixcc.cli.subprocess.run",
            return_value=mock.Mock(stdout=b"gcc (GCC) 15.2.0"),
        ):
            return build_command(args)

    def test_default_syntax_checks_only(self):
        self.assertEqual(
            self._build(["a.c"]),
            ["gcc", "-fdiagnostics-format=json", "-fsyntax-only", "a.c"],
        )

    def test_unknown_flags_are_forwarded(self):
        self.assertEqual(
            self._build(["-O2", "-c", "a.c"]),
            ["gcc", "-fdiagnostics-format=json", "-O2", "-c", "a.c"],
        )

    def test_output_flag_is_forwarded(self):
        self.assertEqual(
            self._build(["-o", "app", "a.c"]),
            ["gcc", "-fdiagnostics-format=json", "-o", "app", "a.c"],
        )

    def test_include_flag_is_forwarded(self):
        self.assertEqual(
            self._build(["-I", "inc", "a.c"]),
            ["gcc", "-fdiagnostics-format=json", "-I", "inc", "a.c"],
        )

    def test_c_files_stay_on_gcc(self):
        self.assertEqual(
            self._build(["a.c"]),
            ["gcc", "-fdiagnostics-format=json", "-fsyntax-only", "a.c"],
        )

    def test_cpp_files_use_gxx(self):
        command = self._build_with_toolchains(["a.cpp"], {"gcc", "g++"})
        self.assertEqual(command[0], "g++")
        self.assertEqual(command[1], "-fdiagnostics-format=json")

    def test_cpp_extension_variants(self):
        for name in ("a.cc", "a.cxx", "a.c++", "a.hpp"):
            self.assertEqual(
                self._build_with_toolchains([name], {"gcc", "g++"})[0], "g++", name
            )

    def test_cpp_falls_back_to_clangxx(self):
        command = self._build_with_toolchains(["a.cpp"], {"gcc", "clang++"})
        self.assertEqual(command[0], "clang++")

    def test_cpp_driver_missing_uses_gcc_fallback(self):
        command = self._build_with_toolchains(["a.cpp"], {"gcc"})
        self.assertEqual(command[0], "gcc")

    def test_explicit_compiler_wins_over_the_extension(self):
        self.assertEqual(
            self._build(["--compiler", "clang++", "a.cpp"])[0], "clang++"
        )

    def test_x_cxx_forces_cpp_for_a_c_file(self):
        command = self._build_with_toolchains(["-x", "c++", "a.c"], {"gcc", "g++"})
        self.assertEqual(command[0], "g++")

    def test_exe_suffix_is_recognised(self):
        """``gcc.exe``/``zig.exe`` (Windows, or a Windows zig called from WSL)."""
        self.assertEqual(self._build(["--compiler", "gcc.exe", "a.c"])[0], "gcc.exe")
        command = self._build(["--compiler", "zig.exe", "a.c"])
        self.assertEqual(command[:2], ["zig.exe", "cc"])

    def test_objc_and_objcpp_extensions(self):
        # .m is plain Objective-C (C family), .mm is Objective-C++.
        self.assertEqual(self._build_with_toolchains(["a.m"], {"gcc", "g++"})[0], "gcc")
        self.assertEqual(self._build_with_toolchains(["a.mm"], {"gcc", "g++"})[0], "g++")

    def test_msvc_uses_zs(self):
        parser = build_parser()
        args, extra = parser.parse_known_args(["--compiler", "cl", "a.c"])
        args.command = []
        args.extra = extra
        args.compiler = "cl"
        args.inject = True
        args.no_inject = False
        command = build_command(args)
        self.assertEqual(command, ["cl", "/diagnostics:column", "/Zs", "a.c"])

    def test_msvc_output_flags_are_not_treated_as_files(self):
        """argparse sees /Fe:... as a positional; cl sees it as an option."""
        command = self._build_with_toolchains(["/Fe:app.exe", "a.c"], set(), compiler="cl")
        self.assertEqual(command, ["cl", "/diagnostics:column", "/Fe:app.exe", "a.c"])

    def test_msvc_keeps_an_existing_file_that_starts_with_a_slash(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.c")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("int main(void) { return 0; }\n")
            command = self._build_with_toolchains([path], set(), compiler="cl")
        self.assertEqual(command[-1], path)

    def test_msvc_explicit_diagnostics_flag_is_respected(self):
        command = self._build_with_toolchains(
            ["/diagnostics:caret", "a.c"], set(), compiler="cl"
        )
        self.assertEqual(command.count("/diagnostics:caret"), 1)
        self.assertNotIn("/diagnostics:column", command)

    def test_apple_gcc_alias_uses_clang_diagnostics(self):
        parser = build_parser()
        args, extra = parser.parse_known_args(["a.c"])
        args.command = []
        args.extra = extra
        args.compiler = "gcc"
        args.inject = True
        args.no_inject = False
        with mock.patch("fixcc.cli.shutil.which", return_value="/usr/bin/gcc"), mock.patch(
            "fixcc.cli.subprocess.run",
            return_value=mock.Mock(stdout=b"Apple clang version 17.0.0"),
        ):
            command = build_command(args)
        self.assertIn("-fdiagnostics-parseable-fixits", command)
        self.assertNotIn("-fdiagnostics-format=json", command)

    def test_msvc_diagnosis_drops_output_flags(self):
        command = _diagnosis_command(["cl", "/c", "/Foa.obj", "a.c"])
        self.assertEqual(
            command, ["cl", "/Zs", "/diagnostics:column", "/we4013", "a.c"]
        )

    def test_library_flags_move_after_the_sources(self):
        """The linker only resolves symbols that appear before -l flags."""
        self.assertEqual(
            self._build(["-lm", "a.c"]),
            ["gcc", "-fdiagnostics-format=json", "a.c", "-lm"],
        )

    def test_library_flag_with_output_flag(self):
        self.assertEqual(
            self._build(["-o", "app", "a.c", "-lm"]),
            ["gcc", "-fdiagnostics-format=json", "-o", "app", "a.c", "-lm"],
        )

    def test_gcc_gets_json_diagnostics(self):
        self.assertEqual(
            self._build(["a.c"], compiler="gcc"),
            ["gcc", "-fdiagnostics-format=json", "-fsyntax-only", "a.c"],
        )

    def test_versioned_gcc_is_recognised(self):
        self.assertEqual(
            self._build(["a.c"], compiler="gcc-15"),
            ["gcc-15", "-fdiagnostics-format=json", "-fsyntax-only", "a.c"],
        )

    def test_clang_gets_parseable_fixits(self):
        """Clang has no JSON format; fix-it lines carry the same ranges."""
        self.assertEqual(
            self._build(["a.c"], compiler="clang"),
            ["clang", "-fdiagnostics-parseable-fixits", "-fsyntax-only", "a.c"],
        )

    def test_versioned_clang_is_recognised(self):
        self.assertEqual(
            self._build(["a.c"], compiler="clang++-18"),
            ["clang++-18", "-fdiagnostics-parseable-fixits", "-fsyntax-only", "a.c"],
        )

    def test_unknown_compiler_gets_no_diagnostic_flag(self):
        self.assertEqual(
            self._build(["a.c"], compiler="tcc"),
            ["tcc", "-fsyntax-only", "a.c"],
        )

    def test_explicit_diagnostic_flag_is_respected(self):
        """A user-supplied -fdiagnostics flag is forwarded, never duplicated."""
        command = self._build(["-fdiagnostics-format=json", "a.c"], compiler="clang")
        self.assertEqual(command.count("-fdiagnostics-format=json"), 1)
        self.assertEqual(command[0], "clang")

    def test_explicit_command_wins(self):
        parser = build_parser()
        head, command = split_command(["--", "gcc", "-o", "app", "a.c"])
        args, extra = parser.parse_known_args(head)
        args.command = command
        args.extra = extra
        args.inject = True
        args.no_inject = False
        with mock.patch("fixcc.cli._diagnostic_family", return_value="gcc"):
            self.assertEqual(
                build_command(args),
                ["gcc", "-fdiagnostics-format=json", "-o", "app", "a.c"],
            )


class JsonReportTest(unittest.TestCase):
    @unittest.skipUnless(HAVE_GCC and ASCII_TEMP, "needs gcc and an ASCII fixture path")
    def test_json_mode_reports_parsed_fixits(self):
        code, out, _ = run(["--json", fixture("undeclared.c")])
        self.assertEqual(code, EXIT_OK)
        payload = json.loads(out)
        self.assertIn(payload["parser"], ("gcc-json", "gcc-fixits", "gcc-text"))
        # Clang may attach the fix-it to a separate "note: did you mean ..."
        # diagnostic, so look across all of them.
        fixits = [
            fixit
            for diagnostic in payload["diagnostics"]
            for fixit in diagnostic["fixits"]
        ]
        self.assertTrue(fixits, out)
        fixit = fixits[0]
        self.assertEqual(fixit["text"], "finish2")
        self.assertEqual(fixit["byte_column"], 13)

    def test_no_files_is_an_error(self):
        code, _, err = run([])
        self.assertEqual(code, 3)
        self.assertIn("no input files", err)

    @unittest.skipUnless(HAVE_GCC and ASCII_TEMP, "needs gcc and an ASCII temp path")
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

    @unittest.skipUnless(GNU_LINKER and ASCII_TEMP, "needs GNU linker and ASCII temp path")
    def test_link_failure_is_not_reported_as_success(self):
        """A file with no fixable diagnostic can still fail to build."""
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.c")
            with open(source, "w", encoding="utf-8") as handle:
                # No main, and no near-miss definition to suggest.
                handle.write("int foo(void) { return 0; }\n")
            code, out, _ = run(["-o", os.path.join(folder, "app"), source])
        # The syntax pass is clean, then the real build fails at link time.
        self.assertEqual(code, 2)
        self.assertIn("build failed", out)
        self.assertNotIn("nothing applied", out)

    @unittest.skipUnless(HAVE_GCC and ASCII_TEMP, "needs a C compiler and an ASCII temp path")
    def test_builds_a_clean_file(self):
        """`fixcc -o app ok.c` must still produce the binary."""
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "ok.c")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("int main(void) { return 0; }\n")
            output = os.path.join(folder, "app")
            code, out, _ = run(["--no", "-o", output, source])
            produced = output if os.path.isfile(output) else output + ".exe"
            self.assertTrue(os.path.isfile(produced), out)
        self.assertEqual(code, EXIT_OK)
        self.assertIn("build ok", out)

    @unittest.skipUnless(GNU_LINKER and ASCII_TEMP, "needs GNU linker and ASCII temp path")
    def test_linker_typo_is_fixed_and_the_binary_built(self):
        """`int mian()` must be renameable to `main` via the linker hint."""
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.c")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("int mian(void) { return 0; }\n")
            output = os.path.join(folder, "app")
            code, out, _ = run(["--yes", "--no-backup", "-o", output, source])
            produced = output if os.path.isfile(output) else output + ".exe"
            self.assertTrue(os.path.isfile(produced), out)
            with open(source, "r", encoding="utf-8") as handle:
                self.assertIn("int main(void)", handle.read())
        self.assertEqual(code, EXIT_APPLIED)
        self.assertIn("1 fix(es) in 1 file(s)", out)
        self.assertIn("build ok", out)

    @unittest.skipUnless(HAVE_GCC and ASCII_TEMP, "needs a C compiler and an ASCII temp path")
    def test_builds_the_binary_after_fixing(self):
        """A wrapper must leave you with a binary, not just a patched file."""
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "a.c")
            shutil.copyfile(fixture("undeclared.c"), source)
            output = os.path.join(folder, "app")
            code, out, _ = run(["--yes", "--no-backup", "-o", output, source])
            produced = output if os.path.isfile(output) else output + ".exe"
            self.assertTrue(os.path.isfile(produced), out)
        self.assertEqual(code, EXIT_APPLIED)
        self.assertIn("build ok", out)
        self.assertIn("no diagnostics left", out)

    @unittest.skipUnless(HAVE_GCC and ASCII_TEMP, "needs gcc and an ASCII temp path")
    def test_unfixable_diagnostic_hints_at_only_all(self):
        """A diagnostic with no candidate must say what to try next."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a.c")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("int main(void) { return wibble(1); }\n")
            # GCC < 14 treats an implicit declaration as a warning; make it an
            # error so the exit code is the same across compiler versions.
            code, out, _ = run(["-Werror", path])
        # The build failed and nothing was applied.
        self.assertEqual(code, 2)
        self.assertIn("none fixable", out)
        self.assertIn("no candidate found", out)
        self.assertIn("--max-distance", out)


@unittest.skipUnless(HAVE_GCC and ASCII_TEMP, "needs gcc and an ASCII temp path")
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
        self.assertIn("would apply", out)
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
        self.assertIn("1 fix(es) in 1 file(s)", out)
        self.assertIn(b"finish2", read_bytes(self.path))
        # --no-backup must not leave a .bak behind.
        self.assertFalse(os.path.isfile(self.path + ".fixcc.bak"))


if __name__ == "__main__":
    unittest.main()
