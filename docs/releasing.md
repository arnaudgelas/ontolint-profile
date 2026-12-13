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

1. Make sure `main` is green.
2. Set the new version in `src/ontolint_profile/_version.py`. It is the only place the version is written.
3. In `CHANGELOG.md`, add a section `## [X.Y.Z] - YYYY-MM-DD` listing what changed, and add its link definition at
   the bottom. The release page is generated from this section, and an empty or undated section blocks the release.
4. Run `uv lock` if dependencies changed, commit, and merge to `main` through your normal review.
5. Check locally: `python scripts/release_check.py verify vX.Y.Z`.
6. Tag and push: `git tag -a vX.Y.Z -m "ontolint-profile X.Y.Z" && git push origin vX.Y.Z`.
7. Approve the `pypi` environment deployment when GitHub asks for it.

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
