# Changelog

All notable changes to fixcc are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

Nothing yet.

## [0.2.0] - 2026-12-16

### Added

- **Real MSVC support** — `cl.exe` diagnostics now work end to end:
  `/diagnostics:column` is injected, column-less classic output is still
  accepted, and C4013 (implicit function declaration) is promoted to an error
  on the diagnosis pass so misspelled calls are reported. Suggestions are
  inferred from the source for C2065, C4013, C3861, C2039 and C2653 even when
  the compiler UI is localized. MSVC slash options such as `/Fe:app.exe` and
  `/Fo:a.obj` are treated as compiler flags, and clean `cl` runs no longer look
  like unparseable output.
- **MSVC linker hints** — `LNK2019` (unresolved external symbol) and `LNK1561`
  (missing entry point) feed the same near-miss linker suggestions as GNU `ld`.
- **Real MSVC CI job** — a dedicated `windows-latest` job activates the Visual
  Studio developer environment and runs `tests/test_msvc_cl.py` against the
  real `cl.exe`, plus a build smoke test.
- **Compiler dialect detection** — GCC 14+ JSON, GCC < 14 fix-it lines, Apple
  Clang behind the `gcc` alias, `zig cc` and MSVC each get the right
  diagnostics flags. Shared detection lives in `fixcc.compiler`.

### Fixed

- Clean compiles with no output (Clang, GCC < 14, MSVC banners) no longer
  report "could not parse compiler output".
- Clang fix-it lines that follow a trailing `declared here` note are attached
  to the error, and C-style escaped (non-ASCII) file names are decoded.
- LSP `file://` URIs with Windows drive letters convert to usable paths.
- Ubuntu 22.04's GCC 11 rejects `-fdiagnostics-format=json`; fixcc now falls
  back to `-fdiagnostics-parseable-fixits`.
- Text diagnostics in UTF-8 locales (curly quotes) and the missing-semicolon
  advice for MSVC C2143 are handled.

### Changed

- Compiler selection tests no longer depend on which toolchains a runner
  happens to have installed; CI surfaces failing test names as annotations.

## [0.1.0] - 2026-12-01

First public release. fixcc is a compiler wrapper that turns the compiler's
`did you mean 'x'?` into an interactive **yes / no / edit** decision.

### Added

- **Interactive prompt** — `y` applies, `n` skips, `e` lets you type the value
  you actually meant, `a` accepts the rest, `q` stops, `?` explains.
  Every suggestion is shown with a caret marker and a before/after preview.
- **Compiler wrapper semantics** — unrecognised flags are forwarded untouched,
  so `fixcc -O2 -c a.c`, `fixcc -o app a.c`, `fixcc -I inc -lm a.c` and
  `fixcc -- gcc -fopenmp -c a.c` all work. `-fsyntax-only` is dropped when you
  pass your own flags.
- **Four diagnostic sources** — GCC 14+ `-fdiagnostics-format=json`,
  GCC 6+ / Clang `-fdiagnostics-parseable-fixits`, plain stderr with the span
  recovered from the `^~~~` caret marker, and MSVC `error C2065: ...` headers.
  The right flag is injected automatically for `gcc`/`clang`, including
  versioned names.
- **`--version` maintainer fields** — author (梁世文), organization (国防科技大学)
  and email (liangshiwen@nudt.edu.cn) are printed.
- **`--jobs N`** — `--list-fixits` scans several files at once with a thread
  pool (read-only; applying stays serial and interactive).
- **Zig** — `zig cc` is recognised as a driver (`--compiler zig`, or
  `zig.exe` from WSL); no JSON format, so fix-it lines are used.
- **Objective-C** — `.m` uses the C family, `.mm` uses C++; verified live with
  clang 21 on `-fsyntax-only`.
- **Config validation** — unknown keys (with a "did you mean" hint) and
  unusable values are reported on stderr instead of being ignored.
- **`--list-fixits`** — print every suggestion with its origin and change nothing.
- **Clang verified live** — 21.1.8 extracted without `sudo`; C, C++,
  semicolon fixits and namespace typos all work. `scripts/clang-env.sh` sets up
  the environment.
- **MSVC** — `cl` is recognised as a compiler family: the default command uses
  `/Zs` (syntax check only) and output flags such as `/c` or `/Fo` are dropped
  for the diagnosis pass.
- **C++ namespaces** — `st::string` is fixed to `std::string` (distance-1 match
  against the known namespaces).
- **C and C++** — the compiler now follows the file extension: `.c` stays on
  `gcc`, `.cpp`/`.cc`/`.cxx`/`.hpp` use `g++` (or `clang++`), `-x c++` forces
  C++, and `--compiler` always wins.
- **LSP server** — `fixcc-lsp` / `fixcc lsp` exposes the same fixits as
  `textDocument/diagnostic` + `textDocument/codeAction` quick fixes (UTF-16
  positions), so editors can offer them without the terminal prompt.
- **Agent mode** — `--json` now emits a complete plan (including inferred
  and advice edits) and `--apply-plan` applies a plan an agent has edited, then
  rebuilds. Each fixit carries its `file` and an `origin`.
- **Two-pass build** — fixcc first runs a syntax-only pass (a real build stops at
  the first error), then the real command. `fixcc -o app a.c` now fixes what it
  can *and* leaves a working binary, even when the source was already clean.
- **Missing semicolons are inferred** — GCC emits no fixit for the most common
  beginner error, so fixcc inserts the `;` at the end of the previous line.
- **Every fixit by default** — `--only` now defaults to `all`; `--only=spelling`
  is the narrow mode.
- **Default diagnosis** — without any flag, common first-compile failures are
  classified and either fixed or given a concrete direction: missing
  `#include` (inserted at the top of the file, not at the caret), missing
  `-lm`/`-pthread`, missing `return`, missing header, format mismatch,
  uninitialised use, type mismatch, assignment-as-condition (check for `=`
  vs `==`), array-out-of-bounds (which indices are valid), switch-fallthrough
  (add `break;` if unintended). Linker errors are read from `ld` output,
  which never appears in the JSON stream. `--no-advice` disables it.
- **Inferred suggestions** — when a diagnostic carries no fixit (MSVC always,
  GCC/Clang when their spellchecker gives up), fixcc scans the source for a
  declared name one edit away and offers it. Candidates must be declarations,
  never uses; same-file matches win; distance is configurable with
  `--max-distance` / `max_distance`, and `--no-infer` disables it.
- **Ambiguity guard on inferred names** — the default inference distance is now
  3, and a candidate is only accepted when it is the **unique** closest match:
  if two declarations are equally near, fixcc refuses to guess and says so.
  That is what makes a larger distance safe to ship as the default.
- **Richer `--version`** — `fixcc --version` prints a block instead of one
  line: version, Python, platform, the compilers found on `PATH`, the config
  file in use, homepage, author and licence. It is the block to attach to a
  bug report.
- **Linker typo inference** — a misspelled *definition* (`int mian()` instead of
  `int main()`) is a valid identifier no compiler can diagnose. fixcc reads
  `undefined reference to 'main'` and offers to rename the nearest definition
  one Damerau-Levenshtein step away.
- **Fix → rebuild loop** — fixcc re-runs the compiler after each round and keeps
  going while there is something to fix (`--max-rounds`, default 3), so one
  invocation can take a file all the way to a working binary.
- **Configuration file** — `fixcc.toml` or `[tool.fixcc]` in `pyproject.toml`,
  found at or above the working directory. Command line flags always win.
  `--config PATH` and `--no-config`.
- **Machine-readable report** — `--json` emits diagnostics and fixits for CI or
  an agent to consume.
- **Preview and batch modes** — `--dry-run`, `--diff`, `--yes`, `--no`,
  `--only=spelling|all`, `--no-recheck`, `--color/--no-color`.
- **Safety** — byte-exact splicing preserves line endings and encoding,
  `.fixcc.bak` backups by default, overlapping edits rejected, custom input
  validated, and no blocking when stdin is not a terminal.
- **Grouped summary** — per-file counts plus how many suggestions were skipped.
- **WSL support** — `scripts/install-wsl.sh` creates a `~/.local/bin/fixcc`
  launcher; no network or global install required.

### Notes

- Clang support is implemented against the documented `fix-it:` format and
  covered by fixtures recorded from real Clang output; it has not been
  exercised against a live Clang in CI.
- 142 tests, `pyflakes` clean, CI on Linux / macOS / Windows with
  Python 3.9–3.13. Verified live on Windows (MinGW GCC 15.2) and in WSL
  (Ubuntu, GCC 15.2); Clang and MSVC paths are covered by recorded fixtures.

[Unreleased]: https://github.com/liangshiwen-666/fixcc/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/liangshiwen-666/fixcc/releases/tag/v0.2.0
[0.1.0]: https://github.com/liangshiwen-666/fixcc/releases/tag/v0.1.0
