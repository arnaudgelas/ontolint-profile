# Contributing to ontolint-profile

Bug reports and pull requests are welcome. For a large change, or one that changes the output, open an issue first
so the design can be agreed before you write it.

Report a security problem privately, with
[*Report a vulnerability*](https://github.com/arnaudgelas/ontolint-profile/security/advisories/new), not in an issue
or a pull request. The [security policy](SECURITY.md) says what to include and what to expect.

Contributions are accepted under the [Apache License 2.0](LICENSE), the license of the project.

## Set up

You need [uv](https://docs.astral.sh/uv/) and Python 3.13 or newer.

```bash
uv sync --locked
```

## Check your change

CI runs these, and runs the tests on Linux, macOS and Windows. Run them all before you push.

```bash
uv run --locked ruff format --check
uv run --locked ruff check
uv run --locked pyright
uv run --locked mypy
uv run --locked mypy --platform win32
uv run --locked pytest -n auto -W error
```

CI also runs the tests with the lowest and with the highest `pyshacl` and `rdflib` that `pyproject.toml` allows, on
every pull request, before a release, and every Monday. Run this too if you change either bound. The last command puts
your environment back.

```bash
uv pip install --resolution lowest-direct --upgrade-package pyshacl --upgrade-package rdflib -r pyproject.toml
uv run --no-sync python scripts/check_dependency_range.py lowest
uv run --no-sync pytest -n auto -W error
```

```bash
uv pip install --resolution highest --upgrade-package pyshacl --upgrade-package rdflib -r pyproject.toml
uv run --no-sync python scripts/check_dependency_range.py highest
uv run --no-sync pytest -n auto -W error
```

```bash
uv sync --locked
```

`uv run ruff format` and `uv run ruff check --fix` fix most style findings. Pyright runs in strict mode; mypy checks
`src/`. A `noqa`, `type: ignore` or `pyright: ignore` names the rule it silences, and says why where that is not
obvious.

CI also builds the distributions, installs the wheel, and runs the tests again from the unpacked sdist. Run this too
if you change packaging, or add a test that reads a file outside `src/` and `tests/`: `MANIFEST.in` decides what the
sdist holds. It works on Linux and macOS, from the root of the repository, replaces `dist/`, and stops at the first
command that fails.

```bash
(
set -e
rm -rf dist
export RUNNER_TEMP="$(mktemp -d)"
uv build --out-dir dist
uv run --locked twine check --strict dist/*
uv venv "$RUNNER_TEMP/smoke"
uv pip install --python "$RUNNER_TEMP/smoke/bin/python" dist/*.whl
"$RUNNER_TEMP/smoke/bin/ontolint-profile" --version
uv export --locked --all-groups --all-extras --no-emit-project --output-file "$RUNNER_TEMP/requirements.txt"
mkdir "$RUNNER_TEMP/sdist"
tar -xzf dist/*.tar.gz -C "$RUNNER_TEMP/sdist"
uv venv "$RUNNER_TEMP/sdist-venv"
uv pip install --python "$RUNNER_TEMP/sdist-venv/bin/python" -r "$RUNNER_TEMP/requirements.txt"
cd "$RUNNER_TEMP"/sdist/*/
uv pip install --python "$RUNNER_TEMP/sdist-venv/bin/python" --no-deps .
"$RUNNER_TEMP/sdist-venv/bin/python" -m pytest -p no:cacheprovider -n auto -W error
)
```

## Write the change

- **Tests.** A fix comes with a test that fails without it. Say in the pull request how you know a new test can fail.
  If you remove or loosen a check, say so.
- **Dependencies.** Keep the runtime set small. A database-specific adapter belongs in its own package.
  `pyshacl` and `rdflib` have upper bounds, because the profiler relies on private behaviour of both. Raise a bound
  only when `tests/test_shapes_dependency_contract.py` and the rest of the tests pass on the new version. A failure in
  that file means the code in `shapes.py` that mirrors the library has to be read again. When you change a bound,
  update "Supported versions" in [`docs/population-metrics.md`](docs/population-metrics.md) too; a test compares them.
- **Output keys.** Every key in a profile, a diff or a regression report has a row in
  [`docs/metric-catalog.md`](docs/metric-catalog.md); a test fails when one it produces has none.
- **Schema version.** Adding a key is compatible. Removing or renaming a key, or changing what it means, needs a new
  `SCHEMA_VERSION` in `src/ontolint_profile/_version.py`.
- **Comparability.** A new `context` key needs a decision: does `diff` refuse, warn or ignore when two profiles
  differ in it, or when an older profile lacks it? A test fails until the key is classified in
  `tests/test_metric_fate.py`.
- **Numbers that move.** If the same data gives different numbers than before, say so in the changelog entry, even
  when no key changes.
- **Workflows.** Pin every action to a full commit SHA and give the token no more than it needs. Tests check the
  pins and the workflow-level `permissions`; what a job grants itself is for review.

## Coding agents

You may use a coding agent, and you do not have to. [`AGENTS.md`](AGENTS.md) tells it what is easy to get wrong here;
`CLAUDE.md` only makes Claude Code read the same file. Neither asks for a plugin or a service, and the rules in this
guide are the same with and without an agent. You answer for what you submit, so read it first.

Keep your own setup out of the repository. `CLAUDE.local.md` and `.claude/settings.local.json` are ignored by git. For
the files of other tools, use `.git/info/exclude`, which is yours alone.

## Changelog

Do not edit `CHANGELOG.md`. Add one file to `.changelog.d/`; see [its README](.changelog.d/README.md). A change users
cannot notice needs no file.

The `Changelog entry` check fails when a pull request changes `src/`, the schema version or what installing the
package requires, and adds no file there. If users cannot notice the change, or a pending entry already covers it,
add the `no-changelog` label instead. That takes triage or write access, so without it, ask a maintainer.

## Commits and history

`main` has a linear history: pull requests are merged with *Squash and merge* or *Rebase and merge*.

- Branch from `main`. To catch up, rebase; do not merge `main` into your branch. *Rebase and merge* skips merge
  commits, so GitHub reports conflicts you already resolved, and a change made inside a merge commit is lost when
  the branch is rebased.

  ```bash
  git fetch origin
  git rebase origin/main
  git push --force-with-lease --force-if-includes
  ```

  Never use `--force`. In a fork, fetch and rebase from the remote for this repository, often called `upstream`. If the push is refused,
  the remote branch has commits yours never had: look at them before you go on. `--force-with-lease` alone would
  overwrite them once you have fetched.

- If your branch is built on another open pull request and that one is squash-merged, replay only your own commits.
  `<old-tip>` is the last commit of the other branch that yours contains:

  ```bash
  git fetch origin
  git rebase --onto origin/main <old-tip>
  ```

  Then run the three commands above, which push the result.

- A commit message says why the change exists. Recent history uses prefixes such as `fix:`, `feat:`, `docs:`,
  `test:`, `ci:` and `build:`, with `!` for a breaking change.

## Pull requests

Fill in [the template](.github/pull_request_template.md). Keep the headings of its required sections; the comments
under each say what to write and what to do when a section does not apply. Keep one pull request to one concern. Say
what you ran and what you did not. All checks must pass. `Changelog entry` does not block merging, but do not
leave it failing: see [Changelog](#changelog).

## Releases

Maintainers release by following [`docs/releasing.md`](docs/releasing.md).
