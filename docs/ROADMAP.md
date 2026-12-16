# Roadmap

The plan below is the one this repository is being built against. Week numbers
assume ~10–15 h/week of part-time work with AI assistance.

| Phase | Weeks | Goal | Status |
|---|---|---|---|
| 0 探路 | 1 | collect real diagnostics, pick formats | ✅ done |
| 1 MVP | 2 | parse → prompt → rewrite end to end | ✅ done |
| 2 打磨 | 3–4 | daily-driver quality | ✅ done |
| 3 正式化 | 5–6 | publishable, CI, docs | ⏳ in progress |
| 4 开源 | 7 | release v0.1.0 | ⬜ |
| 5 生态 | 8–9 | Clang, LSP adapter, agent mode | ⬜ |

---

## Phase 0 — 探路 (week 1) ✅

- [x] Capture real `did you mean` output from GCC 15.2 (MinGW) and confirm the
      available machine-readable formats.
- [x] Verify `-fdiagnostics-format=json` exposes `fixits[].start/next` with
      `byte-column` (GCC 14+).
- [x] Verify `-fdiagnostics-parseable-fixits` works on the same input.
- [x] Verify plain-text caret markers can recover a span when no fix-it exists.
- [x] Decide: Python, zero runtime dependencies, GCC first.

## Phase 1 — MVP (week 2) ✅

- [x] `pyproject.toml`, `src/fixcc` layout, `fixcc` console script.
- [x] `model.py` — byte-span primitives, `SourceFile`, validation.
- [x] `parsers/gcc_json.py` — exact spans from JSON.
- [x] `parsers/gcc_text.py` — caret-marker recovery + `fix-it:` lines.
- [x] `tui.py` — `y/n/e/a/q/?` prompt with before/after preview.
- [x] `rewriter.py` — descending single-pass splice, backup, dry-run.
- [x] `cli.py` — default command, `-- <cmd>`, `--json`, `--verify`.
- [x] 66 unit tests, all green.

**Exit criterion:** `fixcc jishu_pi.c` really patches a file and the patched
file compiles. ✅ verified.

## Phase 2 — 打磨 (weeks 3–4) ⏳

- [x] `--dry-run` / `--diff` / `--yes` / `--no` / `--only`.
- [x] Non-TTY fallback so CI never hangs.
- [x] Config file support (`fixcc.toml` / `[tool.fixcc]`), CLI flags win.
- [x] Grouped summary: per-file counts plus how many were skipped.
- [x] Console encoding hardening (UTF-8 pipes, `errors="replace"` everywhere).
- [x] Linker typo inference (`int mian()` → `int main()`).
- [x] CI matrix (Linux / macOS / Windows, Python 3.9–3.13), issue templates,
      `CONTRIBUTING.md`, pre-commit hook.
- [ ] Use it on a real project for 10 consecutive days; fix what annoys you.
- [ ] `--jobs N` for parallel *fixcc* runs (note: `-j` is already forwarded).

## Phase 3 — 正式化 (weeks 5–6) ⏳

- [x] GitHub Actions matrix: Linux / macOS / Windows, Python 3.9–3.13.
- [x] `CONTRIBUTING.md`, issue templates, `good first issue` labels.
- [x] `pre-commit` hook definition (`.pre-commit-hooks.yaml`).
- [x] `CHANGELOG.md` (Keep a Changelog) and `docs/RELEASING.md`.
- [x] Trusted Publishing workflow (`.github/workflows/publish.yml`).
- [ ] Publish v0.1.0 to PyPI (needs the one-time publisher setup).
- [ ] Demo GIF in the README.
- [ ] `good first issue` labels on the first real reports.

## Phase 4 — 开源 (week 7)

- [ ] Tag `v0.1.0`, write the release notes.
- [ ] Post to r/C_Programming, Hacker News, V2EX, Gitee.
- [ ] Triage the first week of issues.

## Phase 5 — 生态 (weeks 8–9, optional)

- [x] **Clang support** — `-fdiagnostics-parseable-fixits`, fixture-tested
      against recorded Clang output, and exercised live by the macOS CI jobs
      (Apple Clang).
- [x] **More default diagnoses** — the default-diagnosis layer now also covers
      assignment-as-condition, array-out-of-bounds and switch-fallthrough, and
      the inference distance default is 3 with an ambiguity guard: a guess is
      only accepted when the closest match is unique.
- [ ] **LSP adapter** — expose the same fixits as code actions so the data has a
      second consumer (this is the cheap 1/3 of the original "L3" idea).
- [ ] **Agent mode** — `--json` report → model decides *whether* and *what* →
      print a unified diff → one confirmation. This is the original "agent
      conversation" idea in its real form.
- [x] **MSVC** — real `cl.exe` CI job: `/diagnostics:column`, C2065/C4013
      inference and linker hints.
- [ ] More compilers: `tcc`.

---

## Explicit non-goals

- **Forking GCC or Clang.** If a fix belongs upstream (for example making the C
  front end emit `gcc_id_fixit` for undeclared identifiers), it goes upstream as a
  patch, not into a fork nobody will install.
- **Replacing `clangd`.** IDE users are better served by code actions.
- **Editing code without showing a diff.** Every change is previewed first.
