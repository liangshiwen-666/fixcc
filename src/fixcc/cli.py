"""Command line entry point for fixcc."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import (
    __author__,
    __email__,
    __homepage__,
    __license__,
    __org__,
    __version__,
)
from .advice import advise, from_linker_output
from .compiler import (
    DIAGNOSTIC_FLAGS,
    DIAGNOSTIC_MODES,
    MSVC,
    ZIG,
    compiler_family as _compiler_family,
    diagnostic_dialect as _diagnostic_family,
)
from .config import ConfigError, load_config, load_config_checked
from .infer import enrich
from .linker import source_files, suggest_from_linker
from .lsp import analyse
from .model import Diagnostic, FixCcError, FixIt, SourceFile, Span
from .parsers import parse_auto
from .rewriter import apply_fixits, render_diff
from .tui import AutoPolicy, Decision, Prompter, Turn

EXIT_OK = 0
EXIT_APPLIED = 1
EXIT_UNPARSED = 2
EXIT_ERROR = 3

def _decode(raw: bytes) -> str:
    """Decode compiler output, tolerating a non-UTF-8 console codepage."""
    for encoding in ("utf-8", "gbk", "cp936", "latin-1"):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\ufffd" not in text:
            return text
    return raw.decode("utf-8", errors="replace")


#: Maximum response-file nesting, matching GCC's own guard.
_MAX_RESPONSE_DEPTH = 10


def _split_response(text: str) -> List[str]:
    """Split a response file the way GCC does.

    Whitespace separates arguments and a quote at the start of an argument
    groups until the matching quote.  A backslash escapes only when it precedes
    whitespace, a quote or another backslash — a Windows path such as
    ``C:\\Users\\me`` must survive intact.
    """
    tokens: List[str] = []
    current: List[str] = []
    quote = ""
    started = False
    index = 0
    length = len(text)

    while index < length:
        char = text[index]

        if char == "\\" and index + 1 < length:
            following = text[index + 1]
            if following.isspace() or following in "\\'\"": 
                current.append(following)
                started = True
                index += 2
                continue

        if quote:
            if char == quote:
                quote = ""
            else:
                current.append(char)
            started = True
            index += 1
            continue

        if char in ("'", '"') and not started:
            quote = char
            started = True
            index += 1
            continue

        if char.isspace():
            if started:
                tokens.append("".join(current))
                current = []
                started = False
            index += 1
            continue

        current.append(char)
        started = True
        index += 1

    if started:
        tokens.append("".join(current))
    return tokens


def expand_response_files(
    argv: Sequence[str], depth: int = 0
) -> List[str]:
    """Expand ``@file`` arguments into their contents, recursively."""
    if depth > _MAX_RESPONSE_DEPTH:
        raise FixCcError(
            f"response files nested more than {_MAX_RESPONSE_DEPTH} deep"
        )
    result: List[str] = []
    for token in argv:
        if len(token) > 1 and token.startswith("@"):
            path = token[1:]
            if not os.path.isfile(path):
                raise FixCcError(f"response file not found: {path}")
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as handle:
                    content = handle.read()
            except OSError as exc:
                raise FixCcError(f"cannot read response file {path}: {exc}") from exc
            result.extend(expand_response_files(_split_response(content), depth + 1))
        else:
            result.append(token)
    return result


def _split_command(argv: Sequence[str]) -> Tuple[List[str], List[str]]:
    """Split ``fixcc [options] -- <compiler command>`` into its two halves.

    ``argparse.REMAINDER`` swallows the ``--`` separator, so the split is done
    by hand: everything after the first ``--`` is the compiler command.
    """
    args = list(argv)
    if "--" in args:
        index = args.index("--")
        return args[:index], args[index + 1 :]
    return args, []


#: Extensions that must be compiled and linked as C++.
_CPP_SUFFIXES = (
    ".cpp", ".cc", ".cxx", ".c++", ".cp", ".hpp", ".hh", ".hxx", ".h++",
    # Objective-C++ is C++ with the ObjC runtime.
    ".mm",
)

#: ``-x c++`` / ``-x cpp`` force C++ regardless of the file extension.
_CPP_LANGUAGES = ("c++", "cpp", "c++-header")


def _wants_cpp(args: argparse.Namespace) -> bool:
    """True when the command line asks for C++ (by flag or by extension)."""
    extra = list(getattr(args, "extra", None) or [])
    files = list(args.files or [])
    for index, flag in enumerate(extra):
        if flag == "-x":
            # argparse may have pushed the language into files, so look there
            # when -x is the last unknown flag.
            if index + 1 < len(extra):
                language = extra[index + 1]
            elif index == len(extra) - 1 and files:
                language = files[0]
            else:
                language = ""
            if language.lower() in _CPP_LANGUAGES:
                return True
        elif flag.startswith("-x") and flag[2:].lower() in _CPP_LANGUAGES:
            return True
    return any(
        str(path).lower().endswith(_CPP_SUFFIXES) for path in (args.files or [])
    )


def _effective_compiler(args: argparse.Namespace) -> str:
    """The compiler to use: explicit choice, else gcc/g++ by language.

    ``--compiler`` (or ``compiler`` in the config) always wins; without it a
    ``.cpp``/``.cc``/``.cxx`` file — or ``-x c++`` — selects ``g++``, and
    everything else stays on ``gcc``.  ``.c`` files are never affected.
    """
    explicit = getattr(args, "compiler", None)
    if explicit:
        return explicit
    if _wants_cpp(args):
        for candidate in ("g++", "clang++"):
            if shutil.which(candidate):
                return candidate
    return "gcc"


def _is_msvc_option(token: str) -> bool:
    """True for a ``cl`` option that argparse mistook for an input file.

    MSVC accepts ``/Fe:app.exe``, ``/DDEBUG``, ``/std:c++20`` and friends.
    argparse only knows ``-`` options, so these arrive in ``args.files``.  A
    Windows path never starts with ``/`` followed by a letter, and an option
    such as ``/Fe:app.exe`` is not an existing file.
    """
    return (
        len(token) > 1
        and token.startswith("/")
        and token[1].isalpha()
        and not os.path.isfile(token)
    )


def _build_command(args: argparse.Namespace) -> List[str]:
    """Build the compiler command line.

    Three shapes are supported::

        fixcc a.c                     -> gcc -fsyntax-only a.c
        fixcc -O2 -c a.c              -> gcc -O2 -c a.c      (pass-through)
        fixcc -- gcc -o app a.c       -> gcc -o app a.c      (explicit)
    """
    compiler = _effective_compiler(args)
    family = _compiler_family(compiler)
    # ``zig cc`` is clang with a different driver name.
    driver = [compiler, "cc"] if family == ZIG else [compiler]
    if args.command:
        command = list(args.command)
    else:
        extra = list(getattr(args, "extra", None) or [])
        files = list(getattr(args, "files", None) or [])
        if family == MSVC:
            kept = []
            for token in files:
                if _is_msvc_option(token):
                    extra.append(token)
                else:
                    kept.append(token)
            files = kept
        if not files:
            raise FixCcError("no input files; pass files or use `-- <compiler command>`")
        if extra:
            # The user is driving the compiler: forward every unknown flag and
            # drop -fsyntax-only, which would conflict with -o / -c.
            # Libraries are moved behind the sources, because the linker only
            # resolves symbols that appear before them.
            plain = [flag for flag in extra if not flag.startswith(("-l", "-L"))]
            libs = [flag for flag in extra if flag.startswith(("-l", "-L"))]
            command = [*driver, *plain, *files, *libs]
        elif family == ZIG:
            # zig 0.17's -fsyntax-only fails to rename its temp object.
            command = [*driver, "-o", os.devnull, *files]
        else:
            syntax = "/Zs" if family == MSVC else "-fsyntax-only"
            command = [*driver, syntax, *files]

    if getattr(args, "inject", True) and not getattr(args, "no_inject", False):
        dialect = _diagnostic_family(command[0])
        driver_length = 2 if dialect == ZIG and command[1:2] == ["cc"] else 1
        if dialect == MSVC:
            already = any(flag.lower().startswith("/diagnostics:") for flag in command)
        else:
            already = any(flag.startswith("-fdiagnostics") for flag in command)
        flag = DIAGNOSTIC_FLAGS.get(dialect)
        if flag and not already:
            # Insert after the driver, so 'zig cc' stays intact.
            command.insert(driver_length, flag)
    return command


def _run(command: Sequence[str]) -> Tuple[int, str]:
    try:
        completed = subprocess.run(list(command), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except FileNotFoundError as exc:
        raise FixCcError(f"cannot run {command[0]!r}: {exc}") from exc
    return completed.returncode, _decode(completed.stdout)


def _source_candidates(args: argparse.Namespace) -> List[str]:
    """Source files to scan when the linker reports a missing symbol."""
    candidates = list(args.files)
    if args.command:
        candidates.extend(arg for arg in args.command if not arg.startswith("-"))
    return source_files(candidates)


def _looks_like_typo(diagnostic: Diagnostic) -> bool:
    """Fallback heuristic for suggestions GCC does not phrase as a question."""
    if not diagnostic.fixits:
        return False
    return all(fixit.is_spelling for fixit in diagnostic.fixits)


def _has_advice_fixit(diagnostic: Diagnostic) -> bool:
    """True when :mod:`fixcc.advice` attached a safe default fix."""
    return any(fixit.origin == "advice" for fixit in diagnostic.fixits)


def _select(diagnostics: Sequence[Diagnostic], only: str) -> List[Tuple[Diagnostic, FixIt]]:
    """Flatten diagnostics into ``(diagnostic, fixit)`` questions.

    ``spelling`` keeps the high-signal set: compiler suggestions, inferred
    names, and the safe default fixes from :mod:`fixcc.advice`.
    """
    selected: List[Tuple[Diagnostic, FixIt]] = []
    for diagnostic in diagnostics:
        if only == "spelling" and not (
            diagnostic.is_spelling
            or _looks_like_typo(diagnostic)
            or _has_advice_fixit(diagnostic)
        ):
            continue
        for fixit in diagnostic.fixits:
            selected.append((diagnostic, fixit))
    return selected


def _load_existing(paths: Sequence[str]) -> Dict[str, SourceFile]:
    """Load the subset of ``paths`` that exists, ignoring the rest."""
    loaded: Dict[str, SourceFile] = {}
    for path in dict.fromkeys(paths):
        if not os.path.isfile(path):
            continue
        try:
            loaded[path] = SourceFile.load(path)
        except OSError:
            continue
    return loaded


def _load_sources(paths: Sequence[str]) -> Dict[str, SourceFile]:
    sources: Dict[str, SourceFile] = {}
    for path in dict.fromkeys(paths):
        if not os.path.isfile(path):
            raise FixCcError(f"no such file: {path}")
        sources[path] = SourceFile.load(path)
    return sources


def _simulate(accepted: Sequence[Tuple[SourceFile, FixIt]]) -> Dict[str, bytes]:
    """Return the post-edit bytes per file without touching the disk."""
    per_file: Dict[str, Tuple[SourceFile, List[FixIt]]] = {}
    for source, fixit in accepted:
        entry = per_file.setdefault(source.path, (source, []))
        entry[1].append(fixit)
    result: Dict[str, bytes] = {}
    for path, (source, fixits) in per_file.items():
        clone = SourceFile(path, source.data)
        clone.apply([fixit.to_edit(source) for fixit in fixits])
        result[path] = clone.data
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fixcc",
        description=(
            'Turn the compiler\'s "did you mean X?" into an interactive '
            "yes / no / edit prompt."
        ),
        epilog=(
            "fixcc is a compiler wrapper: flags it does not know are passed\n"
            "straight through to the compiler.\n"
            "\n"
            "examples:\n"
            "  fixcc main.c                      # syntax-check, then ask\n"
            "  fixcc -O2 -c main.c               # your own flags, still asks\n"
            "  fixcc -o app main.c               # build, then ask\n"
            "  fixcc -- gcc -fopenmp -c main.c   # explicit command\n"
            "  fixcc --yes main.c                # accept everything\n"
            "  fixcc --dry-run --diff main.c     # preview only\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("files", nargs="*", help="source files to check")
    parser.add_argument("-y", "--yes", action="store_true", help="accept every suggestion")
    parser.add_argument("-n", "--no", action="store_true", help="skip every suggestion")
    parser.add_argument("--dry-run", action="store_true", help="show diffs but never write")
    parser.add_argument(
        "--diff", action="store_true", default=None, help="print a unified diff of the result"
    )
    parser.add_argument(
        "--only",
        choices=("spelling", "all"),
        default=None,
        help="all: every fixit (default); spelling: only 'did you mean' fixes",
    )
    parser.add_argument(
        "--backup", dest="backup", action="store_true", default=None,
        help="keep a .fixcc.bak copy (default)",
    )
    parser.add_argument("--no-backup", dest="backup", action="store_false", help="no backup file")
    parser.add_argument(
        "--color", dest="color", action="store_true", default=None, help="force ANSI colour"
    )
    parser.add_argument("--no-color", dest="color", action="store_false", help="disable colour")
    parser.add_argument("--json", action="store_true", help="print a JSON report and exit")
    parser.add_argument(
        "--verify",
        action="store_true",
        default=True,
        help="re-run the compiler after applying (default)",
    )
    parser.add_argument(
        "--no-recheck",
        dest="no_recheck",
        action="store_true",
        default=None,
        help="do not re-run the compiler after applying",
    )
    parser.add_argument(
        "--compiler", default=None, help="compiler for the default command (default: gcc)"
    )
    parser.add_argument(
        "--no-inject", dest="no_inject", action="store_true",
        help="do not add -fdiagnostics-format=json automatically",
    )
    parser.add_argument(
        "--inject", dest="inject", action="store_true", default=None,
        help="add the compiler's diagnostics flag automatically (default)",
    )
    parser.add_argument(
        "--no-advice",
        dest="no_advice",
        action="store_true",
        default=None,
        help="do not add the default diagnosis (missing includes, -lm, ...)",
    )
    parser.add_argument(
        "--max-distance",
        type=int,
        default=None,
        metavar="N",
        help="inference edit distance (default: 3, unambiguous matches only)",
    )
    parser.add_argument(
        "--no-infer",
        dest="no_infer",
        action="store_true",
        default=None,
        help="do not infer suggestions the compiler did not provide",
    )
    parser.add_argument(
        "--list-fixits",
        action="store_true",
        help="list every suggestion without changing anything",
    )
    parser.add_argument(
        "--apply-plan",
        metavar="PATH",
        help="apply a JSON plan produced by --json (agent mode)",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=1,
        metavar="N",
        help="scan files in parallel with --list-fixits",
    )
    parser.add_argument(
        "--max-rounds",
        type=int,
        default=3,
        metavar="N",
        help="fix/rebuild rounds before stopping (default: 3)",
    )
    parser.add_argument(
        "--config",
        default=None,
        metavar="PATH",
        help="read options from PATH (fixcc.toml or pyproject.toml)",
    )
    parser.add_argument(
        "--no-config",
        dest="no_config",
        action="store_true",
        help="ignore fixcc.toml / [tool.fixcc]",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="show raw compiler output")
    parser.add_argument(
        "--force-tty",
        action="store_true",
        help="prompt even when stdin is not a terminal (testing, scripted demos)",
    )
    parser.add_argument(
        "--version", action="store_true", help="show version and environment"
    )
    return parser


#: Compilers fixcc looks for, in report order.
_REPORTED_COMPILERS = ("gcc", "clang", "cl", "zig")


def _compiler_versions() -> List[str]:
    """``name version`` for every compiler found on PATH."""
    report = []
    for name in _REPORTED_COMPILERS:
        path = shutil.which(name)
        if not path:
            continue
        family = _compiler_family(name)
        version = "(msvc)" if family == MSVC else ""
        try:
            if family == MSVC:
                first = []
            else:
                completed = subprocess.run(
                    [path, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT
                )
                first = _decode(completed.stdout).strip().splitlines()
            if first and not version:
                version = first[0]
        except OSError:  # pragma: no cover - unreadable binary
            version = "(unreadable)"
        report.append(f"{name} {version}".rstrip())
    return report


def _version_lines(args: argparse.Namespace) -> List[str]:
    """The ``--version`` block: environment, toolchain and authorship."""
    compilers = _compiler_versions()
    lines = [f"fixcc {__version__}"]
    lines.append(
        f"  python     {platform.python_version()} "
        f"({platform.python_implementation()})"
    )
    lines.append(f"  platform   {platform.platform()}")
    lines.append(
        "  compilers  " + ("; ".join(compilers) if compilers else "none on PATH")
    )
    from .config import find_config

    config = None if args.no_config else find_config(os.getcwd())
    lines.append(f"  config     {config or 'none (using defaults)'}")
    lines.append(f"  homepage   {__homepage__}")
    lines.append(f"  author     {__author__}")
    lines.append(f"  org        {__org__}")
    lines.append(f"  email      {__email__}")
    lines.append(f"  license    {__license__}")
    return lines


def _doctor(config: Dict[str, Any], args: argparse.Namespace) -> int:
    """Report whether this machine is set up for fixcc. Read-only."""
    out = sys.stdout
    out.write(f"fixcc doctor - fixcc {__version__}\n\n")

    def row(name: str, value: str, ok: bool = True, note: str = "") -> None:
        mark = "ok " if ok else "!! "
        line = f"  {mark}{name:<10} {value}"
        if note:
            line += f"  {note}"
        out.write(line + "\n")

    row("python", platform.python_version(), True, platform.python_implementation())
    row("platform", platform.platform())

    for name in _REPORTED_COMPILERS:
        path = shutil.which(name)
        if not path:
            row(name, "not found", False, "optional")
            continue
        family = _compiler_family(name)
        mode = DIAGNOSTIC_MODES.get(_diagnostic_family(name), "unknown")
        if family == MSVC:
            # cl has no --version; it prints usage and exits non-zero.
            row(name, "(msvc)", True, mode)
            continue
        version = "(unreadable)"
        try:
            completed = subprocess.run(
                [path, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT
            )
            first = _decode(completed.stdout).strip().splitlines()
            if first:
                version = first[0]
        except OSError:  # pragma: no cover - unreadable binary
            pass
        row(name, version, True, mode)

    if args.no_config:
        row("config", "disabled (--no-config)")
    elif config:
        row("config", args.config or "found", True, f"{len(config)} key(s)")
    else:
        row("config", "none", True, "using defaults")

    probe = os.path.join(os.getcwd(), ".fixcc-write-test")
    try:
        with open(probe, "w", encoding="utf-8") as handle:
            handle.write("ok\n")
        os.remove(probe)
        row("write", os.getcwd(), True, "writable")
    except OSError as exc:
        row("write", os.getcwd(), False, str(exc))

    defaults = " ".join(
        [
            f"only={args.only}",
            f"backup={'yes' if args.backup else 'no'}",
            f"color={args.color if args.color is not None else 'auto'}",
            f"compiler={_effective_compiler(args)}",
            f"recheck={'no' if args.no_recheck else 'yes'}",
            f"infer={'no' if args.no_infer else 'yes'}",
            f"max_distance={args.max_distance}",
            f"advice={'no' if args.no_advice else 'yes'}",
        ]
    )
    out.write("\n  defaults  " + defaults + "\n")
    return EXIT_OK


def _harden_streams() -> None:
    """Make output UTF-8 and never let an unencodable character raise.

    A real Windows console already handles Unicode through WriteConsoleW, so
    only ``errors`` is relaxed there; a pipe or CI log gets UTF-8 explicitly.
    """
    for stream in (sys.stdout, sys.stderr):
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            if getattr(stream, "isatty", lambda: False)():
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):  # pragma: no cover - exotic streams
            pass


def _apply_config(args: argparse.Namespace) -> None:
    """Fill options the user did not pass from the configuration file."""
    config, warnings, config_path = load_config_checked(
        path=args.config,
        enabled=not args.no_config,
        start=os.getcwd(),
    )
    for warning in warnings:
        where = config_path or "configuration"
        sys.stderr.write(f"fixcc: {where}: {warning}\n")
    if args.only is None:
        args.only = config.get("only", "all")
    if args.backup is None:
        args.backup = config.get("backup", True)
    if args.color is None:
        args.color = config.get("color", None)
    if args.compiler is None:
        args.compiler = config.get("compiler")
    if args.diff is None:
        args.diff = config.get("diff", False)
    if args.inject is None:
        args.inject = config.get("inject", True)
    if args.no_recheck is None:
        args.no_recheck = not config.get("recheck", True)
    if args.no_infer is None:
        args.no_infer = not config.get("infer", True)
    if args.max_distance is None:
        args.max_distance = int(config.get("max_distance", 3))
    if args.no_advice is None:
        args.no_advice = not config.get("advice", True)


#: Flags that only make sense for a real build, dropped for the diagnosis pass.
_DROP_WITH_ARGUMENT = {"-o", "-MF", "-MT", "-MQ", "-isystem", "-include", "-imacros"}
_DROP_FLAGS = {"-c", "-MD", "-MMD", "-MP", "-M", "-MM", "-save-temps"}


def _diagnosis_command(command_line: Sequence[str]) -> List[str]:
    """Derive a syntax-only command that reports *every* diagnostic.

    A real build stops at the first error, so the diagnosis pass must not
    produce output: ``-o``/``-c`` are dropped and ``-fsyntax-only`` added.
    """
    if not command_line:
        return list(command_line)
    family = _compiler_family(command_line[0])
    if not family:
        # Not a compiler we recognise (e.g. `-- python -c ...`): leave it be.
        return list(command_line)
    if family == MSVC:
        return _msvc_diagnosis_command(command_line)
    if family == ZIG:
        # Drop -fsyntax-only (broken in zig 0.17) and compile to nothing.
        result = [t for t in command_line if t != "-fsyntax-only"]
        if "-o" in result:
            index = result.index("-o")
            del result[index : index + 2]
        return [*result[:2], "-o", os.devnull, *result[2:]]

    result: List[str] = []
    skip = False
    for token in command_line:
        if skip:
            skip = False
            continue
        if token in _DROP_WITH_ARGUMENT:
            skip = True
            continue
        if token in _DROP_FLAGS:
            continue
        result.append(token)
    if "-fsyntax-only" not in result:
        result.append("-fsyntax-only")
    return result


#: MSVC flags that only make sense for a real build.
_MSVS_DROP_FLAGS = {"/c", "/MD", "/MDd", "/MT", "/MTd", "/LD", "/link"}
_MSVS_DROP_PREFIXES = ("/FO", "/FE", "/FD", "/FM", "/FP", "/FI", "/U")


def _msvc_diagnosis_command(command_line: Sequence[str]) -> List[str]:
    """``cl /Zs`` reports syntax errors without producing an object file.

    Column numbers (``/diagnostics:column``) are needed for exact spans, and
    C4013 (implicit function declaration) is promoted to an error so a
    misspelled call such as ``finish()`` is reported at all — GCC and Clang
    reject implicit declarations by default.
    """
    result: List[str] = []
    for token in command_line:
        if token in _MSVS_DROP_FLAGS:
            continue
        if token.upper().startswith(_MSVS_DROP_PREFIXES):
            continue
        result.append(token)
    additions: List[str] = []
    if not any(token.upper() == "/ZS" for token in result):
        additions.append("/Zs")
    if not any(token.lower().startswith("/diagnostics:") for token in result):
        additions.append("/diagnostics:column")
    if not any(token.upper() == "/WE4013" for token in result):
        additions.append("/we4013")
    result[1:1] = additions
    return result


def _report_empty(parser_name: str, returncode: int, output: str, args, rounds: int = 1) -> int:
    """Explain a round that produced nothing to fix. Returns the exit code."""
    if parser_name == "none":
        # The compiler ran but we could not read its output at all.
        sys.stderr.write(
            f"fixcc: could not parse compiler output "
            f"(compiler exit {returncode})\n"
        )
        if args.verbose:
            sys.stderr.write(output)
        else:
            sys.stderr.write("  re-run with -v to see the raw output\n")
        return EXIT_OK if returncode == 0 else EXIT_UNPARSED
    if returncode != 0:
        # Nothing fixable, but the build still failed (link errors, missing
        # files, ...). Saying "nothing to fix" and exiting 0 would hide it.
        sys.stdout.write(
            f"fixcc: compiler exited {returncode} with no fixable diagnostics\n"
        )
        return EXIT_UNPARSED
    if rounds > 1:
        sys.stdout.write("fixcc: build ok, no diagnostics left\n")
    else:
        sys.stdout.write("fixcc: no diagnostics - nothing to fix\n")
    return EXIT_OK


def _list_fixits_parallel(paths: Sequence[str], jobs: int, parser_name: str) -> int:
    """Scan several files at once with a thread pool (read-only).

    Each worker runs the compiler and the inference layers for one file; the
    results are printed in the original order. Only the listing is
    parallelised — applying edits stays serial and interactive.
    """
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=max(jobs, 1)) as pool:
        results = list(pool.map(analyse, paths))

    total = 0
    for path, diagnostics in zip(paths, results):
        if not diagnostics:
            continue
        for diagnostic in diagnostics:
            sys.stdout.write(
                f"{diagnostic.location()}: {diagnostic.kind}: {diagnostic.message}\n"
            )
            if diagnostic.fixits:
                for fixit in diagnostic.fixits:
                    total += 1
                    action = (
                        f"insert {fixit.text!r}"
                        if fixit.is_insertion
                        else repr(fixit.text)
                    )
                    sys.stdout.write(f"    [{fixit.origin}] {action}\n")
            elif diagnostic.hint:
                sys.stdout.write(f"    [hint] {diagnostic.hint}\n")
    sys.stdout.write(f"fixcc: {total} fix(es) available (parser: {parser_name})\n")
    return EXIT_OK


def _list_fixits(diagnostics, parser_name: str) -> int:
    """Print the suggestions as a table and change nothing."""
    if not diagnostics:
        sys.stdout.write("fixcc: no diagnostics\n")
        return EXIT_OK
    total = 0
    for diagnostic in diagnostics:
        sys.stdout.write(
            f"{diagnostic.location()}: {diagnostic.kind}: {diagnostic.message}\n"
        )
        if diagnostic.fixits:
            for fixit in diagnostic.fixits:
                total += 1
                action = (
                    f"insert {fixit.text!r}"
                    if fixit.is_insertion
                    else f"{fixit.original(_SOURCES[fixit.span.file])!r} -> "
                    f"{fixit.text!r}"
                )
                sys.stdout.write(f"    [{fixit.origin}] {action}\n")
        elif diagnostic.hint:
            sys.stdout.write(f"    [hint] {diagnostic.hint}\n")
    sys.stdout.write(f"fixcc: {total} fix(es) available (parser: {parser_name})\n")
    return EXIT_OK


def _apply_plan(path: str, args: argparse.Namespace) -> int:
    """Apply a JSON plan produced by ``--json``.

    The plan is the contract between fixcc and an agent: fixcc reports what it
    can fix, the agent (or the user) edits the list, fixcc applies the rest.
    """
    try:
        with open(path, "r", encoding="utf-8") as handle:
            plan = json.load(handle)
    except OSError as exc:
        raise FixCcError(f"cannot read plan {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise FixCcError(f"invalid JSON in {path}: {exc}") from exc

    edits = []
    for diagnostic in plan.get("diagnostics") or []:
        for fixit in diagnostic.get("fixits") or []:
            try:
                span = Span(
                    fixit["file"],
                    int(fixit["line"]),
                    int(fixit["byte_column"]),
                    int(fixit.get("byte_length", 0)),
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise FixCcError(f"malformed fixit in {path}: {exc}") from exc
            edits.append(FixIt(span=span, text=str(fixit.get("text", "")),
                               origin=str(fixit.get("origin", "plan"))))

    if not edits:
        sys.stdout.write("fixcc: plan contains no edits\n")
        return EXIT_OK

    sources = _load_sources([edit.span.file for edit in edits])
    accepted = [(sources[edit.span.file], edit) for edit in edits]

    if not args.yes:
        for source, edit in accepted:
            turn = Turn(
                diagnostic=Diagnostic(
                    kind="plan",
                    message=f"plan edit from {path}",
                    file=source.path,
                    line=edit.span.line,
                    byte_column=edit.span.byte_column,
                ),
                fixit=edit,
                source=source,
            )
            prompter = Prompter(color=args.color, force_interactive=args.force_tty)
            decision = prompter.ask(turn, 1, 1)
            if decision is Decision.SKIP:
                accepted.remove((source, edit))
            elif decision is Decision.QUIT:
                break

    result = apply_fixits(accepted, backup=args.backup, dry_run=args.dry_run)
    sys.stdout.write(f"fixcc: {result.summary()}\n")

    if args.dry_run or args.no_recheck or not result.total:
        return EXIT_OK if args.dry_run else (EXIT_APPLIED if result.total else EXIT_OK)

    # The plan carries the command that produced it, so the build can be
    # re-checked without guessing the flags.
    command = plan.get("command")
    if command:
        build_rc, build_output = _run(command)
        if build_rc == 0:
            sys.stdout.write("fixcc: build ok\n")
        else:
            sys.stdout.write(f"fixcc: build failed (exit {build_rc})\n")
            if args.verbose:
                sys.stdout.write(build_output)
    return EXIT_APPLIED


#: Loaded sources, kept for the --list-fixits pass.
_SOURCES: Dict[str, SourceFile] = {}


def _prepare(
    diagnostics: List[Diagnostic], args: argparse.Namespace
) -> List[Diagnostic]:
    """Run the inference and advice layers over freshly parsed diagnostics."""
    candidates = _source_candidates(args)
    _SOURCES.update(_load_existing(candidates))
    if diagnostics and not args.no_infer:
        diagnostics = enrich(diagnostics, candidates, args.max_distance)
    if diagnostics and not args.no_advice:
        diagnostics = advise(diagnostics, _load_existing(candidates))
    return diagnostics


def _ask(
    questions: Sequence[Tuple[Diagnostic, FixIt]], args: argparse.Namespace
) -> List[Tuple[SourceFile, FixIt]]:
    """Prompt for each question and return the accepted edits."""
    sources = _load_sources([fixit.span.file for _, fixit in questions])
    accept_all = args.yes or (args.dry_run and not sys.stdin.isatty())
    if accept_all:
        return [(sources[f.span.file], f) for _, f in questions]
    if args.no:
        return []
    return _interact(questions, sources, args)


def _apply(
    accepted: Sequence[Tuple[SourceFile, FixIt]],
    questions: Sequence[Tuple[Diagnostic, FixIt]],
    args: argparse.Namespace,
) -> int:
    """Write the accepted edits (or preview them) and report. Returns fixes applied."""
    if args.diff or args.dry_run:
        originals = {source.path: source.original for source, _ in accepted}
        for path, new_bytes in _simulate(accepted).items():
            sys.stdout.write(render_diff(originals[path], new_bytes, path))
    if not accepted:
        if not sys.stdin.isatty() and not (args.yes or args.no):
            sys.stdout.write(
                "fixcc: nothing applied (no terminal detected; "
                "use --yes to accept or --dry-run to preview)\n"
            )
        else:
            sys.stdout.write("fixcc: nothing applied\n")
        return 0
    result = apply_fixits(accepted, backup=args.backup, dry_run=args.dry_run)
    _report(result, skipped=len(questions) - len(accepted), total=len(questions))
    return result.total


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    _harden_streams()
    head, command = _split_command(sys.argv[1:] if argv is None else argv)
    try:
        head = expand_response_files(head)
        command = expand_response_files(command)
    except FixCcError as exc:
        sys.stderr.write(f"fixcc: {exc}\n")
        return EXIT_ERROR
    args, extra = parser.parse_known_args(head)
    # Always present: an empty list means "use the default compiler command".
    args.command = command
    # Unknown flags are forwarded to the compiler.
    args.extra = extra
    _apply_config(args)

    if args.version:
        sys.stdout.write("\n".join(_version_lines(args)) + "\n")
        return EXIT_OK

    if len(args.files) == 1 and args.files[0] == "doctor" and not args.command:
        return _doctor(load_config(path=args.config, enabled=not args.no_config), args)

    if len(args.files) == 1 and args.files[0] == "lsp" and not args.command:
        from .lsp import main as lsp_main

        return lsp_main([])

    # --jobs only applies to the read-only listing; applying stays serial.
    if args.list_fixits and args.jobs > 1 and len(args.files) > 1 and not args.command:
        return _list_fixits_parallel(args.files, args.jobs, "parallel")

    if args.yes and args.no:
        parser.error("--yes and --no are mutually exclusive")

    try:
        if args.apply_plan:
            return _apply_plan(args.apply_plan, args)

        command_line = _build_command(args)
        diag_command = _diagnosis_command(command_line)
        candidates = _source_candidates(args)
        applied_total = 0
        rounds = 0

        while True:
            rounds += 1

            # Pass 1: syntax-only, so every diagnostic is reported (a real
            # build stops at the first error).
            returncode, output = _run(diag_command)
            diagnostics, parser_name = parse_auto(output)
            if returncode == 0 and not output.strip():
                # GCC's JSON mode prints "[]" for a clean compile, but clang
                # and older GCC print nothing at all. Both mean "clean".
                parser_name = "clean"
            elif (
                returncode == 0
                and parser_name == "none"
                and _compiler_family(command_line[0]) == MSVC
            ):
                # cl prints its banner and the source file names even when
                # there are no diagnostics.
                parser_name = "clean"

            if args.verbose:
                sys.stdout.write(output)
                if output and not output.endswith("\n"):
                    sys.stdout.write("\n")

            # The report must contain everything fixcc can do, including
            # inferred names and default advice, so an agent can act on it.
            diagnostics = _prepare(diagnostics, args)

            if args.json:
                _emit_json(diagnostics, parser_name, command_line)
                return EXIT_OK

            if args.list_fixits:
                return _list_fixits(diagnostics, parser_name)

            if not diagnostics:
                code = _report_empty(parser_name, returncode, output, args, rounds)
                if code != EXIT_OK:
                    return code
                # Clean: fall through to the real build below.
                break

            questions = _select(diagnostics, args.only)

            if not questions:
                _report_unfixable(diagnostics, args, parser_name)
                if args.dry_run:
                    return EXIT_OK
                if returncode != 0:
                    return EXIT_UNPARSED
                # Syntax is clean: fall through to the real build below.
                break

            accepted = _ask(questions, args)
            applied_total += _apply(accepted, questions, args)

            if args.dry_run:
                return EXIT_OK
            if args.no or not accepted:
                # Explicit --no, or nothing was chosen: do not keep looping.
                return EXIT_APPLIED if applied_total else EXIT_OK
            if args.no_recheck:
                return EXIT_APPLIED
            if rounds >= args.max_rounds:
                sys.stdout.write(
                    f"fixcc: stopping after {rounds} round(s); run again to continue\n"
                )
                break

        if args.dry_run:
            return EXIT_OK

        # Pass 2: the real command. Link errors only appear here.
        build_rc, build_output = _run(command_line)
        if build_rc == 0:
            sys.stdout.write("fixcc: build ok\n")
            return EXIT_APPLIED if applied_total else EXIT_OK

        link = suggest_from_linker(build_output, candidates)
        if not link:
            link = from_linker_output(build_output, candidates)
        link = _prepare(link, args)
        link_questions = _select(link, args.only)

        if link_questions and rounds < args.max_rounds:
            accepted = _ask(link_questions, args)
            applied_total += _apply(accepted, link_questions, args)
            if args.dry_run:
                return EXIT_OK
            build_rc, build_output = _run(command_line)
            if build_rc == 0:
                sys.stdout.write("fixcc: build ok\n")
                return EXIT_APPLIED

        sys.stdout.write(f"fixcc: build failed (exit {build_rc})\n")
        if args.verbose:
            sys.stdout.write(build_output)
            if build_output and not build_output.endswith("\n"):
                sys.stdout.write("\n")
        return EXIT_UNPARSED

    except (FixCcError, ConfigError) as exc:
        sys.stderr.write(f"fixcc: {exc}\n")
        return EXIT_ERROR
    except KeyboardInterrupt:
        sys.stderr.write("\nfixcc: interrupted\n")
        return EXIT_ERROR


def _interact(
    questions: Sequence[Tuple[Diagnostic, FixIt]],
    sources: Dict[str, SourceFile],
    args: argparse.Namespace,
) -> List[Tuple[SourceFile, FixIt]]:
    policy = AutoPolicy.ASK
    prompter = Prompter(color=args.color, policy=policy, force_interactive=args.force_tty)
    accepted: List[Tuple[SourceFile, FixIt]] = []
    applied_all = False

    for index, (diagnostic, fixit) in enumerate(questions, start=1):
        source = sources[fixit.span.file]
        if applied_all:
            accepted.append((source, fixit))
            continue
        turn = Turn(diagnostic=diagnostic, fixit=fixit, source=source)
        decision = prompter.ask(turn, index, len(questions))
        if decision is Decision.ACCEPT:
            accepted.append((source, fixit))
        elif decision is Decision.ACCEPT_ALL:
            accepted.append((source, fixit))
            applied_all = True
        elif decision is Decision.CUSTOM:
            accepted.append((source, _with_text(fixit, prompter.last_custom)))
        elif decision is Decision.QUIT:
            break
    return accepted


def _report_unfixable(diagnostics, args, parser_name: str) -> None:
    """Explain why nothing was offered, and what to try next."""
    total_fixits = sum(len(d.fixits) for d in diagnostics)

    if total_fixits and args.only == "spelling":
        sys.stdout.write(
            f"fixcc: {len(diagnostics)} diagnostic(s), "
            f"{total_fixits} fixit(s) hidden by --only=spelling\n"
        )
        sys.stdout.write("  try: fixcc --only=all ...\n")
        return

    sys.stdout.write(
        f"fixcc: {len(diagnostics)} diagnostic(s), none fixable "
        f"(parser: {parser_name})\n"
    )
    for diagnostic in diagnostics[:5]:
        sys.stdout.write(f"  {diagnostic.location()}: {diagnostic.message}\n")
        if diagnostic.hint:
            sys.stdout.write(f"    hint  {diagnostic.hint}\n")
    if len(diagnostics) > 5:
        sys.stdout.write(f"  ... and {len(diagnostics) - 5} more\n")

    hints = []
    if args.only == "spelling":
        hints.append("--only=all")
    if not args.no_infer and args.max_distance < 4:
        hints.append(f"--max-distance {args.max_distance + 2}")
    if hints:
        sys.stdout.write("  no candidate found; try " + " ".join(hints) + "\n")


def _report(result, skipped: int, total: int) -> None:
    """Print the post-run summary: what changed, what was skipped, backups."""
    verb = "would apply" if result.dry_run else "applied"
    if result.changed:
        sys.stdout.write(
            f"fixcc: {verb} {result.total} fix(es) in {len(result.changed)} file(s)\n"
        )
        for path, count in result.changed:
            sys.stdout.write(f"  {path}: {count}\n")
    else:
        sys.stdout.write(f"fixcc: {verb} nothing\n")
    if skipped:
        sys.stdout.write(f"fixcc: skipped {skipped} of {total} suggestion(s)\n")
    if result.backups:
        sys.stdout.write("fixcc: backup at " + ", ".join(result.backups) + "\n")


def _with_text(fixit: FixIt, text: str) -> FixIt:
    return FixIt(span=fixit.span, text=text, origin="user")


def _emit_json(diagnostics, parser_name, command) -> None:
    payload = {
        "fixcc": __version__,
        "parser": parser_name,
        "command": list(command),
        "diagnostics": [
            {
                "kind": d.kind,
                "message": d.message,
                "location": d.location(),
                "option": d.option,
                "fixits": [
                    {
                        "file": f.span.file,
                        "text": f.text,
                        "origin": f.origin,
                        "line": f.span.line,
                        "byte_column": f.span.byte_column,
                        "byte_length": f.span.byte_length,
                    }
                    for f in d.fixits
                ],
            }
            for d in diagnostics
        ],
    }
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
