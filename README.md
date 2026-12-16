# fixcc

[![CI](https://github.com/liangshiwen-666/fixcc/actions/workflows/ci.yml/badge.svg)](https://github.com/liangshiwen-666/fixcc/actions/workflows/ci.yml)

**Turn the compiler's `did you mean 'finish2'?` into a decision.**

```
$ fixcc jishu_pi.c
  jishu_pi.c:14:13  error  implicit declaration of function 'finish'; did you mean 'finish2'?
   14 |     int r = finish(start + end);
      |             ^~~~~~
   fix   'finish' -> 'finish2'
   -     int r = finish(start + end);
   +     int r = finish2(start + end);

  [1/1] apply? [y]es [n]o [e]dit value [a]ll [q]uit ›
```

`y` applies it, `n` leaves the code alone, `e` lets you type the value you actually
meant. That is the whole idea: the compiler already knows the answer, it just has
nowhere to put it.

---

## Why

GCC and Clang spend real effort finding near-miss identifiers and then print the
suggestion as *text you have to retype by hand*:

```
jishu_pi.c:36:24: error: 'finish' undeclared (first use in this function); did you mean 'finish2'?
   36 |     int r = finish(start + end);
      |             ^~~~~~
      |             finish2
```

Meanwhile the same information exists in a machine-readable form
(`-fdiagnostics-format=json`, `-fdiagnostics-parseable-fixits`, LSP code actions) —
it is just never surfaced as something you can *accept*. `fixcc` is the missing
layer between the diagnostic and the keyboard.

It is aimed at the places an IDE cannot follow you:

- SSH / remote build machines
- CI logs and one-off build scripts
- Makefile / CMake builds where you compile from the terminal anyway
- teaching, where seeing the before/after diff *is* the lesson

> In an IDE, use `clangd`'s code actions — they are better at this than any CLI.
> `fixcc` is for the terminal.

---

## Install

```bash
pip install fixcc
```

Or straight from a clone (no dependencies, Python 3.9+):

```bash
git clone https://github.com/liangshiwen-666/fixcc.git
cd fixcc
pip install -e .
```

### WSL

WSL is fully supported (tested on Ubuntu, Python 3.14, GCC 15.2 — the JSON
parser is used, so spans are byte-exact). The repository ships a one-shot
installer that creates a launcher in `~/.local/bin` and adds it to `PATH`:

```bash
bash scripts/install-wsl.sh
fixcc --version
```

It installs nothing globally and needs no network: the launcher just runs
`python3 -m fixcc` from `src/`, so edits on the Windows side apply immediately.

> Ubuntu 24.04+ ships an externally-managed Python (PEP 668), so plain
> `pip install -e .` is refused. Use the script above, or a venv:
>
> ```bash
> python3 -m venv ~/.venv-fixcc && source ~/.venv-fixcc/bin/activate
> pip install -e .
> ```

---

## Usage

```bash
fixcc main.c                          # syntax-check, then ask per suggestion
fixcc a.c b.c                         # several files at once
fixcc -O2 -c main.c                   # your own flags - passed straight to gcc
fixcc -o app main.c                   # build, then ask (linker typos too)
fixcc -- gcc -fopenmp -c main.c       # explicit compiler command
fixcc --yes main.c                    # accept everything (non-interactive)
fixcc --no main.c                     # show what would change, change nothing
fixcc --dry-run --diff main.c         # preview the unified diff only
fixcc --only=spelling main.c          # only 'did you mean' fixes (narrow)
fixcc --json main.c                   # machine-readable plan, for agents/CI
fixcc --apply-plan plan.json          # apply a plan an agent edited
fixcc --list-fixits main.c            # list suggestions, change nothing
fixcc --no-recheck main.c             # do not re-run the compiler afterwards
fixcc --max-rounds 5 main.c           # fix/rebuild up to 5 times (default 3)
fixcc --max-distance 3 main.c         # infer names up to 3 edits away
fixcc --list-fixits --jobs 4 *.c      # scan several files at once
fixcc --no-infer main.c               # trust the compiler only
fixcc --no-advice main.c              # skip the default diagnosis
fixcc --version                       # version + environment block
fixcc doctor                          # check this machine is set up
```

### Using a local Clang

If you keep a Clang build outside `PATH` (a portable tarball, a `dpkg -x`
extract), source the helper before running fixcc:

```bash
. scripts/clang-env.sh      # adds clang-root/usr/bin and the runtime libs
fixcc --compiler clang++ main.cpp
```

`scripts/install-clang-wsl.sh` fetches the Ubuntu debs without `sudo` and
extracts them into `~/clang-root`.

### C and C++

The compiler is picked from the file extension: `.c` uses `gcc`, while `.cpp`,
`.cc`, `.cxx`, `.c++` and `.hpp` use `g++` (or `clang++` when `g++` is absent).
`-x c++` forces C++ and `--compiler` always wins. C files are never affected.

```bash
fixcc main.c          # gcc
fixcc main.cpp        # g++ automatically
fixcc --compiler clang++ main.cpp
```

C++ namespace typos are inferred too: `st::string` → `std::string`, because
`st` is one edit away from the known namespace `std`.

fixcc is a **compiler wrapper**: any flag it does not recognise (`-O2`, `-c`,
`-o`, `-I`, `-D`, `-lm`, ...) is forwarded to the compiler untouched. Library
flags (`-l`, `-L`) are moved behind the sources, where the linker can use them.

It always runs **two passes**: a syntax-only pass that reports *every* diagnostic
(a real build stops at the first error), then the real command. So `fixcc -o app
a.c` fixes what it can and still leaves you with a binary — including when the
source was already clean.

After applying fixes, fixcc **re-runs the compiler automatically** — a wrapper
that leaves you without a binary is not much of a wrapper. It then loops: one
typo often uncovers the next, so it keeps fixing and rebuilding until the build
is clean or `--max-rounds` (default 3) is reached. The final line reports
`build ok, no diagnostics left` or the remaining exit code.

### Keys at the prompt

| Key | Effect |
|---|---|
| `y` | apply this suggestion |
| `n` | skip it, leave the source untouched |
| `e` | type your own replacement (validated; insertions only offer `y`/`n`) |
| `a` | apply this one and every remaining suggestion |
| `q` | stop, keeping what was already applied |
| `?` | help |

### Exit codes

| Code | Meaning |
|---|---|
| `0` | nothing to do, everything skipped, or a `--dry-run` preview |
| `1` | at least one fix was written |
| `2` | the build failed and nothing could be fixed (unparsed output, link error, or every fixit filtered out) |
| `3` | fixcc itself failed (bad usage, missing file, ...) |

### `fixcc --version`

```
$ fixcc --version
fixcc 0.2.0
  python     3.14.4 (CPython)
  platform   Linux-6.6.114.1-microsoft-standard-WSL2-x86_64-with-glibc2.43
  compilers  gcc gcc (Ubuntu 15.2.0-16ubuntu1) 15.2.0
  config     none (using defaults)
  homepage   https://github.com/liangshiwen-666/fixcc
  author     梁世文
  org        国防科技大学
  email      liangshiwen@nudt.edu.cn
  license    MIT
```

The same block is what you attach to a bug report: version, interpreter,
platform, the compilers found on `PATH`, and the config file in use.

### Agent mode

`--json` is the contract between fixcc and an agent: fixcc reports every edit it
can make, the agent (a model, or you) removes or rewrites entries, fixcc applies
the rest and rebuilds.

```bash
fixcc --json -o app main.c > plan.json     # 1. fixcc proposes
# 2. edit plan.json: delete the fixits you do not want, or change "text"
fixcc --apply-plan plan.json               # 3. fixcc applies + rebuilds
```

The plan is plain JSON:

```json
{
  "fixcc": "0.2.0",
  "command": ["gcc", "-fdiagnostics-format=json", "-o", "app", "main.c"],
  "diagnostics": [
    {
      "kind": "error",
      "message": "'ame' undeclared (first use in this function); did you mean 'name'?",
      "fixits": [
        {
          "file": "main.c",
          "text": "name",
          "origin": "gcc-json",
          "line": 4,
          "byte_column": 1,
          "byte_length": 3
        }
      ]
    }
  ]
}
```

`origin` tells the agent where an edit came from: `gcc-json`, `gcc-fixits`,
`inferred` (fixcc's own spellchecker) or `advice` (the default diagnosis).
`--apply-plan` shows a diff and asks before writing; `--yes` skips the prompt.

### Editor integration (LSP)

`fixcc-lsp` (or `fixcc lsp`) is a small language server that exposes the same
fixits as **code actions**, so the terminal prompt is not the only way in:

```json
{"jsonrpc": "2.0", "id": 1, "method": "initialize"}
{"jsonrpc": "2.0", "id": 2, "method": "textDocument/diagnostic",
 "params": {"textDocument": {"uri": "file:///tmp/a.c"}}}
{"jsonrpc": "2.0", "id": 3, "method": "textDocument/codeAction",
 "params": {"textDocument": {"uri": "file:///tmp/a.c"},
            "range": {"start": {"line": 0, "character": 0},
                      "end": {"line": 0, "character": 0}},
            "context": {"diagnostics": []}}}
```

It speaks LSP over stdio with `Content-Length` framing, reports
`positionEncoding: utf-16`, and returns `quickfix` actions whose `edit.changes`
contain the exact `TextEdit`. Example client config (VS Code):

```json
{
  "languageserver.fixcc": {
    "command": "fixcc-lsp",
    "args": []
  }
}
```

The server shells out to `gcc`/`clang` for the file, then runs the same
inference and advice layers as the CLI — one data path, two front ends.

### `fixcc doctor`

```
$ fixcc doctor
fixcc doctor - fixcc 0.2.0

  ok python     3.14.4  CPython
  ok platform   Linux-6.6.114.1-microsoft-standard-WSL2-x86_64-with-glibc2.43
  ok gcc        gcc (Ubuntu 15.2.0-16ubuntu1) 15.2.0  json
  !! clang      not found  optional
  !! cl         not found  optional
  ok config     none  using defaults
  ok write      /home/you/project  writable

  defaults  only=all backup=yes color=auto compiler=gcc recheck=yes infer=yes max_distance=3
```

Read-only: it never modifies anything, so it is safe to run anywhere.

### Configuration

fixcc reads `fixcc.toml`, or the `[tool.fixcc]` table of `pyproject.toml`, from
the current directory or any parent. Command line flags always win.

```toml
[fixcc]
only = "all"          # "all" | "spelling"
backup = true
color = "auto"        # "auto" | "always" | "never"
compiler = "gcc"
diff = false
inject = true
recheck = true
infer = true
max_distance = 3
advice = true
```

```bash
fixcc --config team.toml main.c    # use a specific file
fixcc --no-config main.c           # ignore configuration entirely
```

Unknown keys and unusable values are reported (with a "did you mean" hint) and
ignored, so a typo such as `max_distace` no longer silently does nothing:

```
fixcc: team.toml: unknown key 'max_distace' (did you mean 'max_distance'?)
fixcc: team.toml: key 'only' must be one of all/spelling
```

### Safety

- Every rewrite is a **byte-level splice**, so line endings (LF/CRLF), encoding and
  the trailing newline are preserved exactly.
- A `.fixcc.bak` copy is written next to each modified file unless you pass
  `--no-backup`.
- `--dry-run` never writes anything, and overlapping suggestions are rejected
  instead of being merged.
- Custom input is validated: identifiers must stay identifiers, and anything with
  whitespace or newlines is refused.
- When stdin is not a terminal, `fixcc` never blocks — it applies the `--yes` /
  `--no` policy, so it is safe in scripts and CI. A non-interactive
  `--dry-run` previews every suggestion (it writes nothing, so there is nothing
  to lose).

---

## How it works

```
compiler output ──▶ parser ──▶ diagnostics ──▶ prompter ──▶ rewriter ──▶ disk
                    (3 formats)   (byte spans)   (y/n/e)    (atomic splice)
```

Three independent layers, each usable on its own:

| Module | Responsibility |
|---|---|
| `fixcc.parsers` | Turn raw compiler output into `Diagnostic` / `FixIt` objects with **byte** spans. Tries `gcc-json` (GCC 14+), then `gcc-fixits`, then plain `gcc-text` (caret-marker recovery). |
| `fixcc.tui` | Render one suggestion with a before/after preview and collect `y/n/e/a/q`. |
| `fixcc.rewriter` | Apply accepted fixits per file in one descending pass, with backup and diff. |
| `fixcc.linker` | Infer fixes for ``undefined reference to `main'`` when a *definition* is misspelled. |
| `fixcc.config` | Read `fixcc.toml` / `[tool.fixcc]`, with CLI flags taking precedence. |

### Supported diagnostics

| Source | Format | Quality |
|---|---|---|
| GCC 14+ | `-fdiagnostics-format=json` | exact byte ranges, best |
| GCC 6+ | `-fdiagnostics-parseable-fixits` | exact byte ranges |
| any GCC | plain stderr | span recovered from the `^~~~` caret marker |
| Clang | `-fdiagnostics-parseable-fixits` | exact byte ranges (verified live on 21.1.8) |
| Clang | plain stderr | span recovered from the `^~~~` caret marker |
| MSVC | `/diagnostics:column` + `error C2065: ...` | exact character columns; the suggestion is inferred from source |
| anything else | plain stderr | best effort, may find no fixits |

`fixcc` injects `-fdiagnostics-format=json` for GCC 14+, uses
`-fdiagnostics-parseable-fixits` for older GCC and Clang, and adds
`/diagnostics:column` (plus `/we4013` on the diagnosis pass) for MSVC — unless
you pass your own `-diagnostics` flag (disable with `--no-inject`). Versioned
binaries such as `gcc-15` and `clang++-18` are recognised too, and the compiler
is probed rather than trusted by name alone (macOS's `gcc` is Apple Clang).

Clang is exercised live on the macOS CI runners (Apple Clang) and was verified
locally on 21.1.8. MSVC has a dedicated `windows-latest` CI job that activates
the Visual Studio developer environment and runs the real `cl.exe` tests.

For MSVC, slash options are recognised as compiler flags, so this works from
`cmd` and PowerShell:

```bat
fixcc --compiler cl /Fe:app.exe main.c
```

Without extra options fixcc runs `cl /Zs` (syntax-only); pass output flags such
as `/Fe:` to perform a real build and let fixcc rebuild after a fix.

### Default diagnosis

Without any flag, fixcc also classifies the common first-compile failures and
either fixes them or says exactly what to do:

| Category | What you get |
|---|---|
| `missing-include` | inserts `#include <stdio.h>` **at the top of the file** (GCC puts it at the caret, inside the body) |
| `link-library` | tells you to add `-lm` / `-pthread` (also detected in `ld` output, which never reaches the JSON stream) |
| `missing-return` | points at the function that can fall off the end |
| `missing-header` | check the spelling and the `-I` path |
| `missing-semicolon` | inserts the `;` at the end of the previous line |
| `format-mismatch` | which conversion specifier is wrong |
| `uninitialized` | initialise before use |
| `type-mismatch` | which argument type differs |
| `assignment-as-condition` | a direction: check for `=` vs `==` |
| `array-out-of-bounds` | a direction: which indices are valid (e.g. `0..2` for `int[3]`) |
| `switch-fallthrough` | a direction: add `break;` if unintended |
| `namespace-typo` | replaces e.g. `st` with `std` |
| `undeclared-name` | a direction: check the spelling and the include |
| `undeclared-name` | a direction: check the spelling and the include |

```
  a.c:4:1  error
  implicit declaration of function ‘printf’
  [-Wimplicit-function-declaration]
  hint  ‘printf’ is declared in <stdio.h>; add the include at the top of the file
      4 | printf(“%d”,name);
        | ^
  fix   insert ‘#include <stdio.h>
’
```

Disable with `--no-advice` or `advice = false` in the config.

> Some of these only appear once the compiler does real work:
> `assignment-as-condition` needs `-Wall`, and `array-out-of-bounds` /
> `switch-fallthrough` need optimisation and code generation, which
> `-fsyntax-only` skips. Pass the flags you want — `fixcc -Wall -Wextra -O2 -c
> a.c` — and fixcc forwards them untouched.

### Inferred suggestions

GCC and Clang only offer `did you mean` when their own spellchecker finds a
candidate within a short edit distance, and MSVC never suggests anything. When a
diagnostic has no fixit, fixcc looks at the **source** and finds a declared name
a few edits away:

```
b.c:3:1: error: ‘nxxx’ undeclared (first use in this function)
  fix   'nxxx' -> 'name'          ← inferred, GCC offered nothing
```

The candidate must be a declaration (a type, then a name, then `(`, `=`, `;`,
`[` or `,`), so `return foo(1);` is never mistaken for a declaration of `foo`.
Declarations in the same file win. The default distance is 3, and a guess is
refused when two candidates are equally near: only the **unique** closest match
is accepted, which is what makes a larger distance safe. Raise it further with
`--max-distance N` (or `max_distance` in the config) when the compiler stays
silent — GCC and Clang already cover 1–2 themselves. Disable with `--no-infer`.

A misspelled **type** gets a dedicated rule, because no edit distance would find
it: `nmeint` ends with the keyword `int`, so fixcc offers `int`.

When nothing can be offered, fixcc prints the diagnostics it could not fix plus
the exact flags to try:

```
fixcc: 1 diagnostic(s), none fixable (parser: gcc-json)
  fix.c:8:21: ‘nxxx’ undeclared (first use in this function)
  no candidate found; try --only=all --max-distance 3
```

---

## Limitations

- **Every fixit, by default.** `--only=all` (the default) applies anything the
  compiler or fixcc can fix, so `fixcc -o app a.c` usually leaves a working
  binary. `--only=spelling` narrows it to `did you mean` cases.
- **One file at a time per prompt.** Suggestions are grouped per file and applied
  in a single pass, but the prompt order follows the compiler's output order.
- **Linker typos are a heuristic.** A misspelled *definition* — `int mian()`
  instead of `int main()` — is a valid identifier, so no compiler diagnostic
  exists. fixcc reads `undefined reference to 'main'` and offers to rename the
  nearest definition one edit away. The candidate must look like a definition
  and be exactly one Damerau-Levenshtein step away, but it is still a guess:
  always read the diff.
- **No Clang support yet** (see [Roadmap](docs/ROADMAP.md)).
- **No undo beyond the backup file.** `git diff` is your friend.

---

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md). Short version:

- [x] MVP: parse, prompt, rewrite
- [x] `--dry-run`, `--diff`, `--yes`, `--no`, `--only`, `--json`
- [x] Config file (`fixcc.toml` / `[tool.fixcc]`)
- [x] Grouped summary + linker typo inference
- [x] Clang support (`-fdiagnostics-parseable-fixits`, fixture-tested)
- [x] MSVC support (real `cl.exe` CI job; `/diagnostics:column`, C4013, linker hints)
- [x] Inferred suggestions when the compiler offers none (`--max-distance`)
- [x] Fix/rebuild loop (`--max-rounds`)
- [ ] `--jobs` / parallel fixcc runs
- [ ] LSP code-action adapter (reuse the same fixit data)
- [ ] Agent mode: feed the JSON report to a model, show a diff, ask once

---

## Contributing

Issues and PRs are welcome — especially **real compiler output** from your own
projects. A fixture that reproduces a parsing bug is worth more than a prose bug
report.

```bash
pip install -e ".[dev]"
python -m unittest discover -s tests
```

Please keep the layers independent: a new compiler format should be a new parser
module, not a change to the prompter or the rewriter. See
[CONTRIBUTING.md](CONTRIBUTING.md) for the module map.

### pre-commit

```yaml
repos:
  - repo: https://github.com/liangshiwen-666/fixcc
    rev: v0.2.0
    hooks:
      - id: fixcc
```

---

## Changelog

See [CHANGELOG.md](CHANGELOG.md). Release process: [docs/RELEASING.md](docs/RELEASING.md), first-time PyPI setup: [docs/PYPI-SETUP.md](docs/PYPI-SETUP.md).

## License

MIT — see [LICENSE](LICENSE).
