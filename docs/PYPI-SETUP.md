# Publishing to PyPI (one-time, ~5 minutes)

fixcc publishes through **Trusted Publishing** (OIDC), so no API token is ever
stored in GitHub or on your machine. You do the browser steps once; after that
every tagged release publishes itself.

## Before you start

1. The GitHub repository already exists. Push the current branch:

   ```bash
   cd GCC-update
   git remote -v
   git push -u origin master
   ```

2. Repository URLs have already been updated to `liangshiwen-666/fixcc`.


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

git commit -am "release: vX.Y.Z"
git tag vX.Y.Z
git push origin master --tags
```

Then create a GitHub release for the tag
(<https://github.com/liangshiwen-666/fixcc/releases/new>). The `publish.yml`
workflow builds the sdist + wheel and uploads them to PyPI.

## Step 4 — verify (1 min)

- <https://pypi.org/project/fixcc/X.Y.Z/> should show the files.
- In a clean environment:

  ```bash
  pip install fixcc==X.Y.Z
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
