# Contributing to fixcc

Thanks for considering it. fixcc is small on purpose — three independent layers
plus a thin CLI — and the fastest way to get a change merged is to keep it inside
one layer.

## Getting set up

```bash
git clone https://github.com/liangshiwen-666/fixcc.git
cd fixcc
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m unittest discover -s tests
python -m pyflakes src tests
```

No runtime dependencies, Python 3.9+. If `gcc` is on `PATH` a few tests also
compile real files; they skip cleanly when it is not.

## The layers

| Module | Owns | Do not put here |
|---|---|---|
| `model.py` | byte spans, `SourceFile`, validation | parsing, I/O policy |
| `parsers/` | raw compiler output → `Diagnostic` | prompting, rewriting |
| `linker.py` | `undefined reference` heuristics | compiler parsing |
| `tui.py` | the y/n/e prompt and its rendering | file access |
| `rewriter.py` | applying edits, backups, diffs | user interaction |
| `config.py` | `fixcc.toml` / `[tool.fixcc]` | CLI parsing |
| `cli.py` | wiring, exit codes, output | business logic |

A new compiler format should be **a new parser module** registered in
`parsers/__init__.py`, not a branch inside an existing one.

## The most useful contribution: a fixture

Most bugs here are parsing bugs. A file under `tests/fixtures/` that reproduces
the problem, plus the raw compiler output in a test, is worth more than a long
description.

```python
GCC_JSON = """[{"kind": "error", ...}]"""

def test_my_case(self):
    diagnostics = parse_gcc_json(GCC_JSON)
    self.assertEqual(diagnostics[0].fixits[0].text, "expected")
```

## Style

- Standard library only, no new runtime dependencies.
- Type hints on public functions; `from __future__ import annotations` at the top.
- Comments explain **why**, not what.
- Keep `pyflakes` clean.
- Tests use `unittest` (no pytest required), though pytest can run them too.

## What will not be merged

- **A GCC or Clang fork.** If a fix belongs upstream — for example making the C
  front end emit `gcc_id_fixit` for undeclared identifiers — please send it
  upstream. fixcc deliberately works with stock compilers.
- **Auto-applying without a diff.** Every change is previewed first.
- **A second TUI framework.** The prompt is plain `input()` so that `pip install
  fixcc` is the only setup step.

## Reporting a bug

Please include the **raw compiler output** (`fixcc -v ...`) and a minimal source
file. Without the exact diagnostic shape most reports cannot be reproduced.