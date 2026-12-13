# Releasing

Releases are cut by pushing a version tag. The `Release` workflow (`.github/workflows/release.yml`) then verifies the
tag, re-runs every CI check, builds the distributions once, publishes them to PyPI, and creates the GitHub release.
There is no PyPI token anywhere: PyPI trusts this repository's workflow through OpenID Connect (trusted publishing).

## One-time setup

These steps need the repository owner's accounts and cannot be done from the repository itself.

1. **Register a pending publisher on PyPI.** PyPI calls the registration a *trusted publisher*; because the project
   does not exist on PyPI yet, it is a *pending* one. Use *Account settings,
   Publishing, Add a new pending publisher* and enter:

   | Field | Value |
   |---|---|
   | PyPI project name | `ontolint-profile` |
   | Owner | `arnaudgelas` |
   | Repository name | `ontolint-profile` |
   | Workflow filename | `release.yml` |
   | Environment name | `pypi` |

   The pending publisher creates the project on the first successful publish. Until then, nobody else can claim a
   publisher for that name from this repository, but the name itself is only reserved once the first upload succeeds.
2. **Do the same on TestPyPI** (test.pypi.org) with environment name `testpypi`. This is optional but recommended: it
   lets you rehearse the whole pipeline with a manual run.
3. **Create the two GitHub environments** (*Settings, Environments*): `pypi` and `testpypi`. On `pypi`, add yourself as
   a required reviewer so that every publish needs an explicit approval, and restrict deployment to tags matching `v*`.
4. **Protect the tags.** Add a tag ruleset for `v*` that restricts creation and blocks deletion and updates, so a
   published tag cannot be moved.
5. **Protect `main`.** Require the `CI` checks to pass before merging. The release workflow refuses a tag whose commit
   is not reachable from `main`, but branch protection is what keeps unreviewed code off it.

## Cutting a release

1. Make sure `main` is green and your working tree has no uncommitted changes to tracked files.
2. Preview the bump: `uv run python scripts/bump_version.py minor --dry-run` (or `major`, `patch`, or an explicit
   `X.Y.Z`). It prints the files it would change and the changelog section it would add, and writes nothing.
3. Run it for real: `uv run python scripts/bump_version.py minor`. It edits exactly two files and never commits,
   tags or pushes:
   - `src/ontolint_profile/_version.py`, the only place the version is written (`pyproject.toml` reads it and
     `uv.lock` does not record it);
   - `CHANGELOG.md`, with a new dated section built from the conventional-commit subjects since the previous
     `vX.Y.Z` tag, grouped into breaking changes, added, fixed, performance, documentation and maintenance, plus its
     link definition. A `[Unreleased]` block, if any, stays where it is.
4. Run `uv sync --reinstall-package ontolint-profile`. The version is dynamic, so an editable install keeps the
   old one in its metadata until reinstalled, and `tests/test_release.py` would fail until then. A fresh install, as
   in CI, is not affected.
5. Review `git diff` and edit the changelog wording where a commit subject reads badly. The release page is generated
   from this section, and an empty or undated section blocks the release.
6. Commit and merge to `main` through your normal review: `git commit -am "chore: release X.Y.Z"`.
7. Check locally: `python scripts/release_check.py verify vX.Y.Z`.
8. Tag and push: `git tag -a vX.Y.Z -m "ontolint-profile X.Y.Z" && git push origin vX.Y.Z`.
9. Approve the `pypi` environment deployment when GitHub asks for it.

The bump script only produces final versions. For a pre-release, edit `_version.py` and `CHANGELOG.md` by hand.

Pre-releases use PEP 440 suffixes in both the version and the tag (`1.0.0rc1`, tag `v1.0.0rc1`) and are marked as
pre-releases on GitHub.

### Rehearsing on TestPyPI

Run the `Release` workflow manually from the *Actions* tab. A manual run never publishes to PyPI: it builds from the
selected branch and uploads to TestPyPI only, skipping files that already exist there.

## What the pipeline guarantees

- The tag, `_version.py` and `CHANGELOG.md` agree, or nothing is built.
- The tagged commit is reachable from `main`.
- The same checks as CI pass: format, lint, pyright, mypy (including `--platform win32`), tests with warnings as errors.
- The wheel and sdist are built once; the exact files that were built and checked are the ones published and attached.
- `twine check --strict` passes and a clean install of the wheel reports the expected version.
- Third-party actions are pinned to commit SHAs. Only the publishing jobs can request an OIDC token, and the job that
  can write to the repository (`github-release`) runs only after the PyPI upload succeeded.

## If something goes wrong

- **A check fails before publishing.** Nothing was published. Fix forward, then move the tag only if it was never
  pushed. If the tag was pushed, delete it (`git push origin :refs/tags/vX.Y.Z`), fix, and tag again; the tag ruleset
  may need to be lifted temporarily.
- **PyPI publish succeeded but the GitHub release failed.** Re-run the failed job. The upload is not repeated.
- **A bad version reached PyPI.** A published file can never be replaced or re-uploaded under the same version. *Yank*
  the release on PyPI (it stays installable only when pinned exactly), then publish a fixed `X.Y.Z+1`.
- **The pending publisher is rejected.** The workflow filename and the environment name on PyPI must match
  `release.yml` and `pypi` exactly, including case.
