# Releasing

Releases are cut by pushing a version tag. The `Release` workflow (`.github/workflows/release.yml`) then verifies the
tag, re-runs every CI check, builds the distributions once, publishes them to PyPI, and creates the GitHub release.
There is no PyPI token anywhere: PyPI trusts this repository's workflow through OpenID Connect (trusted publishing).

## One-time setup

These steps need the repository owner's accounts and cannot be done from the repository itself. Nothing in the
workflow can check or enforce them: a release pipeline without them still runs, and then publishes on a single tag
push. Part 1 is PyPI, part 2 is the GitHub repository. Every command below is read-only (`GET`) unless it is marked
**WRITE**; run the writes as the repository owner.

### 1. PyPI and TestPyPI

1. **Register a trusted publisher on PyPI.** Before the project exists, register a *pending publisher* (*Account
   settings, Publishing, Add a new pending publisher*); once it exists, add the publisher on the project's
   *Publishing* page. Enter:

   | Field | Value |
   |---|---|
   | PyPI project name | `ontolint-profile` |
   | Owner | `arnaudgelas` |
   | Repository name | `ontolint-profile` |
   | Workflow filename | `release.yml` |
   | Environment name | `pypi` |

   A pending publisher creates the project on the first successful publish; the name is only reserved once that upload
   succeeds.
2. **Do the same on TestPyPI** (test.pypi.org) with environment name `testpypi`. Optional, but it is the only way to
   rehearse the pipeline (see *Rehearsing on TestPyPI*).

### 2. GitHub repository settings (manual, owner only)

State observed read-only on 2026-12-26, before any of this was applied (issue #21):

| Protection | Observed | Wanted |
|---|---|---|
| Environment `pypi` | exists; no protection rules, no deployment restriction | required reviewer; deployments only from tags `v*` |
| Environment `testpypi` | does not exist (404) | exists, unrestricted (rehearsals run from branches) |
| Tag ruleset for `v*` | none | deletion and updates blocked, no bypass |
| `main` | no branch protection; one ruleset named `main` (id 29428584, **enforcement `disabled`**: deletion, non-fast-forward, linear history) | that ruleset active, plus required status checks |
| Collaborators | the owner only | |

Why each one matters: a file published to PyPI can never be replaced, so the last gate must be a person (environment
reviewer); a moved or deleted tag would break the link between a release and its source (tag ruleset); and the
pipeline's own check that the tag is on `main` is only as good as `main` (branch protection).

Set `R=arnaudgelas/ontolint-profile`, use `gh` signed in as the owner (an account without admin rights cannot read
these settings and gets 403 or 404, which looks like "not configured"), and apply in this order.

**a. Environments.** The reviewer is the owner. `prevent_self_review` must stay `false` while the owner is the only
reviewer, or the first release can never be approved. A `PUT` replaces the environment's configuration, so send the
reviewer and the policy type in one call, then add the tag pattern.

```bash
R=arnaudgelas/ontolint-profile
ME=$(gh api user --jq .id)
```

**WRITE**, `pypi`:

```bash
gh api -X PUT "repos/$R/environments/pypi" --input - <<EOF
{"prevent_self_review": false,
 "reviewers": [{"type": "User", "id": $ME}],
 "deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
EOF
gh api -X POST "repos/$R/environments/pypi/deployment-branch-policies" -f name='v*' -f type=tag
```

Between the two calls nothing can deploy to `pypi`; that is the safe failure. **WRITE**, `testpypi` (no rules):

```bash
gh api -X PUT "repos/$R/environments/testpypi"
```

Verify: `pypi` lists one reviewer, `custom_branch_policies` is `true`, and the only policy is the tag `v*`.

```bash
gh api "repos/$R/environments/pypi" --jq '{reviewers: [.protection_rules[].reviewers[]?.reviewer.login], branch_policy: .deployment_branch_policy}'
gh api "repos/$R/environments/pypi/deployment-branch-policies" --jq '.branch_policies[] | {name, type}'
gh api "repos/$R/environments/testpypi" --jq '{name, protection_rules}'
```

**b. Protect the release tags.** Deleting or moving a published tag must be impossible. **WRITE**:

```bash
gh api -X POST "repos/$R/rulesets" --input - <<'EOF'
{"name": "release-tags", "target": "tag", "enforcement": "active",
 "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
 "bypass_actors": [],
 "rules": [{"type": "deletion"}, {"type": "update"}]}
EOF
```

Optional, restrict who may create a release tag. Bypass is per ruleset, so this needs a ruleset of its own where
repository admins (role id 5) may bypass; in the same ruleset as the two rules above, nobody could ever tag a release.
**WRITE**:

```bash
gh api -X POST "repos/$R/rulesets" --input - <<'EOF'
{"name": "release-tags-creation", "target": "tag", "enforcement": "active",
 "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
 "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
 "rules": [{"type": "creation"}]}
EOF
```

Verify: both rulesets are `active`, and the owner can bypass only the creation one.

```bash
gh api "repos/$R/rulesets" --jq '.[] | {id, name, target, enforcement}'
gh api "repos/$R/rulesets/<id>" --jq '{rules: [.rules[].type], bypass_actors, current_user_can_bypass}'
```

**c. Protect `main`.** Update the existing, disabled ruleset instead of adding a second one. Find its id (`gh api
"repos/$R/rulesets" --jq '.[] | select(.name=="main") | .id'`). **WRITE**, replacing its rules and enabling it:

```bash
gh api -X PUT "repos/$R/rulesets/<id>" --input - <<'EOF'
{"name": "main", "target": "branch", "enforcement": "active",
 "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
 "bypass_actors": [],
 "rules": [
   {"type": "deletion"}, {"type": "non_fast_forward"}, {"type": "required_linear_history"},
   {"type": "required_status_checks",
    "parameters": {"strict_required_status_checks_policy": false,
                   "required_status_checks": [
                     {"context": "Format, lint and types"},
                     {"context": "Tests (ubuntu-latest)"},
                     {"context": "Tests (macos-26-intel)"},
                     {"context": "Tests (windows-latest)"},
                     {"context": "Supported pyshacl and rdflib range"},
                     {"context": "Build and check distributions"}]}}]}
EOF
```

What changes in daily work: nothing reaches `main` without the required checks, `main` cannot be force-pushed or deleted,
and history stays linear, so merge with *squash* or *rebase*, never a merge commit (the repository still allows merge
commits; the ruleset rejects them). With no bypass actor, the owner cannot push to `main` directly either, release
commits included. The context names are the job names in `ci.yml` (a test in `tests/test_workflows.py` keeps them in
step); a name that no job reports blocks every merge until the ruleset is corrected. To back out, set `enforcement` to
`disabled`. Required pull request approvals are deliberately not listed: with one maintainer nobody could approve.

Verify: `gh api "repos/$R/rules/branches/main" --jq '.[].type'` lists the four rule types, and a pull request shows the
checks above as *Required*.

### Done when

The read-back commands above show what is listed, and the first release run stops at *Publish to PyPI* with *Waiting
for review* until you approve it. Do not test the tag rules by deleting or moving a real release tag: if the rules were
missing, that would succeed. Until all of this is applied, issue #21 stays open.

## Cutting a release

1. Make sure `main` is green and your working tree has no uncommitted changes to tracked files.
2. Preview the bump: `uv run python scripts/bump_version.py minor --dry-run` (or `major`, `patch`, or an explicit
   `X.Y.Z`). It prints the files it would change or delete and the changelog section it would add, and writes nothing.
3. Run it for real: `uv run python scripts/bump_version.py minor`. It never commits, tags or pushes. It:
   - edits `src/ontolint_profile/_version.py`, the only place the version is written (`pyproject.toml` reads it
     and `uv.lock` does not record it);
   - adds a dated section and its link definition to `CHANGELOG.md`, assembled from the files in
     [`.changelog.d/`](../.changelog.d/README.md);
   - deletes those files.

   It stops if `.changelog.d/` holds an untracked or misnamed file or one whose text is already in a final release, or if
   `[Unreleased]` holds an entry.
4. Run `uv sync --reinstall-package ontolint-profile`. The version is dynamic, so an editable install keeps the
   old one in its metadata until reinstalled, and `tests/test_release.py` would fail until then. A fresh install, as
   in CI, is not affected.
5. Review `git diff`. Parallel pull requests cannot see each other's entries, so merge duplicates and remove
   claims that a later change made untrue. The script only recognises an already released entry when its text is
   unchanged, so look for reworded repeats too. The `Changelog entry` check asks when the package or what it
   requires changes, a label turns it off and it does not block merging, so also read `git log` since the previous
   tag for a change that has none, a dependency update for example. The release page is generated from this section,
   and an empty or undated section blocks the release.
6. Commit and merge to `main` through your normal review: `git commit -am "chore: release X.Y.Z"`.
7. Update `main` and check locally: `python scripts/release_check.py verify vX.Y.Z`. It fails if a pull request
   was merged after you ran the bump and left its file in `.changelog.d/`. Move that text into the new section by
   hand, delete the file, and merge that change before tagging.
8. Tag and push: `git tag -a vX.Y.Z -m "ontolint-profile X.Y.Z" && git push origin vX.Y.Z`.
9. Approve the `pypi` environment deployment when GitHub asks for it. Read the run first: the version in the
   `Verify` and `Build` logs must be the one you mean to publish, because nothing after the approval can be undone.

The bump script only produces final versions. For a pre-release, edit `_version.py` and `CHANGELOG.md` by hand, and
leave the files in `.changelog.d/` for the final release. To cut that release, first set `_version.py` back to the
last final version and commit that (the script reads neither a pre-release version nor a dirty tree), then move the new section above the pre-release.

Pre-releases use PEP 440 suffixes in both the version and the tag (`1.0.0rc1`, tag `v1.0.0rc1`) and are marked as
pre-releases on GitHub.

### Rehearsing on TestPyPI

A broken release job can only be fully tested by a real release, so rehearse what can be rehearsed. Run the `Release`
workflow manually from the *Actions* tab on the branch you want to check. A manual run never publishes to PyPI (its
`publish-pypi` and `github-release` jobs are skipped, even if you select a tag): it runs the CI checks, builds, and
uploads to TestPyPI only, through the `testpypi` environment.

- It exercises everything except the tag-only parts: the build, the smoke test, the OIDC token exchange and the upload
  action. It does not exercise the tag, version and changelog verification, the `pypi` approval, or the GitHub release.
  Run the first locally with `python scripts/release_check.py verify vX.Y.Z`.
- Files are uploaded with `skip-existing`, so a version already on TestPyPI is not uploaded again and the run still
  succeeds. Look for the "skipping" lines in the log; to rehearse a changed build, use a version TestPyPI has not seen
  (a pre-release such as `X.Y.ZrcN` on the branch).
- A rehearsal version needs its own dated `## [X.Y.ZrcN] - YYYY-MM-DD` section in `CHANGELOG.md`, like a real
  pre-release: the CI checks that the run starts with fail without it. Commit both on the branch.
- Do not rehearse the tag path by pushing a throwaway `v*` tag: it would run the real pipeline, and once the tag rules
  are active the tag could not be deleted. Rehearse it in a fork if you must (the fork has its own environments and the
  PyPI publisher refuses it, so nothing is published).
- After changing `release.yml`, run `actionlint` on it and a manual rehearsal before the next real release.

## What the pipeline guarantees

- The tag, `_version.py` and `CHANGELOG.md` agree, or nothing is built. A final release also needs `.changelog.d/`
  to hold no entry.
- The tagged commit is reachable from `main` (not necessarily its tip).
- The same checks as CI pass: format, lint, pyright, mypy (including `--platform win32`), tests with warnings as errors.
- The wheel and sdist are built once; the exact files that were built and checked are the ones published and attached.
- `twine check --strict` passes and a clean install of the wheel reports the expected version.
- Third-party actions are pinned to commit SHAs, and the build restores no dependency cache. Only the publishing jobs
  can request an OIDC token, and the job that can write to the repository (`github-release`) runs only after the PyPI
  upload succeeded.
- Only a pushed `v*` tag reaches PyPI. A manual run, on a branch or on a tag, can reach TestPyPI only.

What the pipeline cannot guarantee, because it lives in the repository settings: that a person approves the PyPI
upload, that release tags stay put, and that `main` holds only reviewed, checked code. Those are the settings in part 2
of the setup; without them a single push of a matching tag from a commit on `main` publishes.

## If something goes wrong

- **A check fails before publishing.** Nothing was published. Fix forward, then move the tag only if it was never
  pushed. If the tag was pushed, delete it (`git push origin :refs/tags/vX.Y.Z`), fix, and tag again; the `release-tags`
  ruleset blocks that deletion: set its `enforcement` to `disabled`, delete the tag, and enable it again straight away.
- **PyPI publish succeeded but the GitHub release failed.** Re-run the failed job. The upload is not repeated.
- **A bad version reached PyPI.** A published file can never be replaced or re-uploaded under the same version. *Yank*
  the release on PyPI (it stays installable only when pinned exactly), then publish a fixed `X.Y.Z+1`.
- **The approval never appears, or the run says the environment `pypi` does not allow this ref.** The environment's
  deployment policy must list the tag pattern `v*` with type `tag` (not a branch pattern).
- **The publisher is rejected.** The workflow filename and the environment name on PyPI must match
  `release.yml` and `pypi` exactly, including case.
