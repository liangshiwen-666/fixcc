# Releasing fixcc

> First-time setup (PyPI pending publisher, GitHub environment) is in
> [PYPI-SETUP.md](PYPI-SETUP.md). This file is the recurring checklist.

Releases are published to PyPI through **Trusted Publishing**, so no API token
is stored anywhere.

## One-time setup

1. On <https://pypi.org/manage/account/publisher/> create a *pending* publisher:
   - PyPI project name: `fixcc`
   - Owner: your GitHub user/org
   - Repository: `liangshiwen-666/fixcc`
   - Workflow filename: `publish.yml`
   - Environment: `pypi`
2. Create a `pypi` environment in the repository settings
   (<https://github.com/liangshiwen-666/fixcc/settings/environments>) and require
   a review before deployment.

## Cutting a release

```bash
# 1. bump the version in pyproject.toml and src/fixcc/__init__.py
# 2. move the Unreleased notes in CHANGELOG.md under the new version
# 3. run the checks
python -m unittest discover -s tests
python -m pyflakes src tests

# 4. tag and push
git commit -am "release: vX.Y.Z"
git tag vX.Y.Z
git push origin master --tags
```

5. Publish the GitHub release for the new tag — `publish.yml` builds the sdist
   and wheel and uploads them to PyPI.
6. Verify: <https://pypi.org/project/fixcc/X.Y.Z/> and
   `pip install fixcc==X.Y.Z && fixcc --version`.

## If publishing fails

The workflow uploads `dist/` as an artifact. Download it and inspect with
`twine check dist/*` before retrying; a version number can never be reused, so
bump the patch version and tag again.
