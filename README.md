# fixcc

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
git clone https://github.com/your-name/fixcc.git
cd fixcc
pip install -e .
```

---

## Usage

```bash
fixcc main.c                          # compile with gcc, then ask per suggestion
fixcc a.c b.c                         # several files at once
fixcc -- gcc -fopenmp -c main.c       # your own compiler command
fixcc --yes main.c                    # accept everything (non-interactive)
fixcc --no main.c                     # show what would change, change nothing
fixcc --dry-run --diff main.c         # preview the unified diff only
fixcc --only=all main.c               # also non-spelling fixits (`;`, `)`, ...)
fixcc --json main.c                   # machine-readable report, for agents/CI
fixcc --verify main.c                 # recompile afterwards and report what is left
```

### Keys at the prompt

| Key | Effect |
|---|---|
| `y` | apply this suggestion |
| `n` | skip it, leave the source untouched |
| `e` | type your own replacement (validated) |
| `a` | apply this one and every remaining suggestion |
| `q` | stop, keeping what was already applied |
| `?` | help |

### Exit codes

| Code | Meaning |
|---|---|
| `0` | nothing to do, or everything skipped |
| `1` | at least one fix was written |
| `2` | the compiler failed but no diagnostic could be parsed |
| `3` | fixcc itself failed (bad usage, missing file, ...) |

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
  `--no` policy, so it is safe in scripts and CI.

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

### Supported diagnostics

| Source | Format | Quality |
|---|---|---|
| GCC 14+ | `-fdiagnostics-format=json` | exact byte ranges, best |
| GCC 6+ | `-fdiagnostics-parseable-fixits` | exact byte ranges |
| any GCC | plain stderr | span recovered from the `^~~~` caret marker |
| Clang | *not yet* | planned: `--error-format=json` / parseable fixits |

`fixcc` injects `-fdiagnostics-format=json` automatically for GCC when you do not
pass your own `-fdiagnostics-format` (disable with `--no-inject`).

---

## Limitations

- **Spelling suggestions only, by default.** `--only=spelling` keeps the prompt
  focused on `did you mean` cases; `--only=all` includes mechanical fixits such as
  a missing `;`.
- **One file at a time per prompt.** Suggestions are grouped per file and applied
  in a single pass, but the prompt order follows the compiler's output order.
- **No Clang support yet** (see [Roadmap](docs/ROADMAP.md)).
- **No undo beyond the backup file.** `git diff` is your friend.

---

## Roadmap

See [docs/ROADMAP.md](docs/ROADMAP.md). Short version:

- [x] MVP: parse, prompt, rewrite
- [x] `--dry-run`, `--diff`, `--yes`, `--no`, `--only`, `--json`
- [ ] Clang support
- [ ] `--jobs` / parallel builds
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

Please keep the three layers independent: a new compiler format should be a new
parser module, not a change to the prompter or the rewriter.

---

## License

MIT — see [LICENSE](LICENSE).