# Publishing to PyPI (one-time, ~5 minutes)

fixcc publishes through **Trusted Publishing** (OIDC), so no API token is ever
stored in GitHub or on your machine. You do the browser steps once; after that
every tagged release publishes itself.

## Before you start

1. **Create the GitHub repository** (if it does not exist yet) and push:

   ```bash
   cd GCC-update
   git remote add origin git@github.com:liangshiwen-666/fixcc.git
   git push -u origin main
   ```

2. **Replace the placeholder** `liangshiwen-666/fixcc` in these files with your real
   repository:

   - `README.md` (badge + links)
   - `pyproject.toml` (`[project.urls]`)
   - `CHANGELOG.md` (the compare links at the bottom)

   ```bash
   grep -rl "liangshiwen-666/fixcc" . | xargs sed -i 's|liangshiwen-666/fixcc|liangshiwen-666/fixcc|g'
   ```

3. **Create a PyPI account** at <https://pypi.org/account/register/> and
  verify your email.

## Step 1 — pending publisher on PyPI (2 min)

Go to <https://pypi.org/manage/account/publisher/> and add:

| Field | Value |
|---|---|
| PyPI project name | `fixcc` |
| Owner | `liangshiwen-666` |
| Repository name | `fixcc` |
| Workflow filename | `publish.yml` |
| Environment name | `pypi` |

Leave it *pending* — it becomes active on the first successful publish.

## Step 2 — GitHub environment (1 min)

Open <https://github.com/liangshiwen-666/fixcc/settings/environments/new>:

- Name: `pypi`
- Optionally tick **Required reviewers** and add yourself (recommended: a
  release then needs one click).

## Step 3 — cut the release (1 min)

```bash
# make sure pyproject.toml and src/fixcc/__init__.py agree on the version
python -m unittest discover -s tests

git commit -am "release: v0.1.0"
git tag v0.1.0
git push origin main --tags
```

Then create a GitHub release for the tag
(<https://github.com/liangshiwen-666/fixcc/releases/new>). The `publish.yml`
workflow builds the sdist + wheel and uploads them to PyPI.

## Step 4 — verify (1 min)

- <https://pypi.org/project/fixcc/0.1.0/> should show the files.
- In a clean environment:

  ```bash
  pip install fixcc==0.1.0
  fixcc --version
  fixcc --list-fixits main.c
  ```

## If it fails

The workflow uploads `dist/` as an artifact. Download it and run
`twine check dist/*` locally. A version number can never be reused, so bump the
patch version, update both version strings, tag again.

## Local dry run

You do not need PyPI credentials to check the package:

```bash
python -m build            # sdist + wheel
twine check dist/*         # metadata warnings
pip install dist/*.whl     # install into a throwaway venv
fixcc --version
```