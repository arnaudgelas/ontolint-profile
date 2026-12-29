"""scripts/check_changelog_entry.py and the workflow that runs it."""

import subprocess
import sys
from pathlib import Path
from typing import Any

import check_changelog_entry as check
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SOURCE = "src/ontolint_profile/cli.py"


def _uncovered(changes: list[tuple[str, str]], **content: tuple[str, str]) -> list[str]:
    files = {check.PROJECT_FILE: content.get("project", ("", "")), check.VERSION_FILE: content.get("version", ("", ""))}
    return check.uncovered(changes, files.__getitem__)


VERSIONS = 'SCHEMA_VERSION = "4"\n__version__ = "0.3.0"\n'
PROJECT = (
    '[project]\nrequires-python = ">=3.13"\ndependencies = ["rdflib>=7.6.0"]\n[dependency-groups]\ndev = ["ruff>=1"]\n'
)


@pytest.mark.parametrize(
    "changes",
    [
        [],
        [("M", "tests/test_cli.py"), ("M", ".github/workflows/ci.yml"), ("M", "uv.lock"), ("M", "docs/releasing.md")],
        [("M", SOURCE), ("A", ".changelog.d/1-x.fixed.md")],
    ],
    ids=["nothing", "no-package", "added-entry"],
)
def test_nothing_is_missing(changes: list[tuple[str, str]]) -> None:
    assert _uncovered(changes) == []


@pytest.mark.parametrize(
    "other",
    [
        ("M", "tests/test_cli.py"),
        ("M", ".changelog.d/README.md"),
        ("M", ".changelog.d/1-somebody-elses.fixed.md"),
        ("D", ".changelog.d/1-x.fixed.md"),
        ("A", ".changelog.d/1-x.fix.md"),
        ("A", ".changelog.d/sub/1-x.fixed.md"),
        ("M", "CHANGELOG.md"),
    ],
)
def test_only_a_new_well_named_entry_counts(other: tuple[str, str]) -> None:
    assert _uncovered([("M", SOURCE), other]) == [SOURCE]


@pytest.mark.parametrize("status", ["A", "M", "D"])
def test_adding_changing_or_removing_source_asks_for_an_entry(status: str) -> None:
    assert _uncovered([(status, SOURCE)]) == [SOURCE]


def test_every_file_of_the_package_counts_not_only_python() -> None:
    marker = "src/ontolint_profile/py.typed"
    assert _uncovered([("D", marker)]) == [marker]


@pytest.mark.parametrize(
    ("after", "asks"),
    [
        (VERSIONS.replace("0.3.0", "0.4.0"), False),
        (VERSIONS.replace('"4"', '"5"'), True),
        (VERSIONS.replace("0.3.0", "0.4.0").replace('"4"', '"5"'), True),
    ],
    ids=["release", "schema", "both"],
)
def test_the_version_file_asks_unless_only_the_version_moved(after: str, asks: bool) -> None:
    found = _uncovered([("M", check.VERSION_FILE)], version=(VERSIONS, after))
    assert found == ([check.VERSION_FILE] if asks else [])


@pytest.mark.parametrize(
    ("old", "new", "asks"),
    [
        ("rdflib>=7.6.0", "rdflib>=8", True),
        (">=3.13", ">=3.14", True),
        ("[dependency-groups]", '[project.scripts]\nx = "y:z"\n[dependency-groups]', True),
        ("ruff>=1", "ruff>=2", False),
        ("requires-python", "# a comment\nrequires-python", False),
    ],
    ids=["runtime", "python", "script", "development", "comment"],
)
def test_the_project_file_asks_when_an_installation_changes(old: str, new: str, asks: bool) -> None:
    found = _uncovered([("M", check.PROJECT_FILE)], project=(PROJECT, PROJECT.replace(old, new)))
    assert found == ([check.PROJECT_FILE] if asks else [])


def _git(root: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],  # noqa: S607
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _write_and_commit(root: Path, name: str, text: str = "- x\n") -> str:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", name)
    return _git(root, "rev-parse", "HEAD")


def _check(root: Path, base: str, head: str) -> subprocess.CompletedProcess[str]:
    script = ROOT / "scripts" / "check_changelog_entry.py"
    return subprocess.run(  # noqa: S603
        [sys.executable, str(script), base, head], cwd=root, capture_output=True, text=True, check=False
    )


def test_the_command_judges_only_what_the_branch_changed(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q", "-b", "main")
    start = _write_and_commit(tmp_path, "README.md")
    _git(tmp_path, "switch", "-q", "-c", "topic")
    topic = _write_and_commit(tmp_path, "src/pkg/a name.py")
    _git(tmp_path, "switch", "-q", "main")
    # an entry that lands on main meanwhile must not excuse the branch
    base = _write_and_commit(tmp_path, ".changelog.d/2-other.added.md")

    refused = _check(tmp_path, base, topic)
    assert refused.returncode == 1
    assert "src/pkg/a name.py" in refused.stderr
    assert check.OPT_OUT_LABEL in refused.stderr

    _git(tmp_path, "switch", "-q", "topic")
    covered = _write_and_commit(tmp_path, ".changelog.d/1-mine.fixed.md")
    assert _check(tmp_path, base, covered).returncode == 0
    assert _check(tmp_path, start, start).returncode == 0


def test_what_the_base_gained_meanwhile_is_not_blamed_on_the_branch(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q", "-b", "main")
    _write_and_commit(tmp_path, "README.md")
    _git(tmp_path, "switch", "-q", "-c", "topic")
    topic = _write_and_commit(tmp_path, "tests/test_x.py")
    _git(tmp_path, "switch", "-q", "main")
    base = _write_and_commit(tmp_path, "src/pkg/theirs.py")
    assert _check(tmp_path, base, topic).returncode == 0


def test_moving_a_file_out_of_the_package_asks_for_an_entry(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    base = _write_and_commit(tmp_path, "src/pkg/old.py", "value = 1\n" * 20)
    (tmp_path / "tools").mkdir()
    _git(tmp_path, "mv", "src/pkg/old.py", "tools/old.py")
    _git(tmp_path, "commit", "-q", "-m", "move")
    result = _check(tmp_path, base, "HEAD")
    assert result.returncode == 1
    assert "src/pkg/old.py" in result.stderr


def test_a_squashed_parent_does_not_excuse_a_stacked_branch(tmp_path: Path) -> None:
    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    _write_and_commit(origin, "README.md")
    _git(origin, "switch", "-q", "-c", "parent")
    _write_and_commit(origin, "src/pkg/a.py")
    _write_and_commit(origin, ".changelog.d/1-a.added.md")
    _git(origin, "switch", "-q", "-c", "child")
    _write_and_commit(origin, "src/pkg/b.py")
    _git(origin, "switch", "-q", "main")
    _git(origin, "merge", "-q", "--squash", "parent")
    _git(origin, "commit", "-q", "-m", "parent, squashed")
    # what the workflow checks out: the merge of the branch into its base, two commits deep
    _git(origin, "switch", "-q", "-c", "merge-ref")
    _git(origin, "merge", "-q", "--no-ff", "--no-edit", "child")
    _git(tmp_path, "clone", "-q", "--depth=2", "--branch=merge-ref", origin.as_uri(), "checkout")

    result = _check(tmp_path / "checkout", "HEAD^1", "HEAD")
    assert result.returncode == 1, result.stderr
    assert "src/pkg/b.py" in result.stderr
    assert "src/pkg/a.py" not in result.stderr


def test_a_released_entry_brought_back_by_a_stacked_branch_does_not_count(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q", "-b", "main")
    _write_and_commit(tmp_path, "README.md")
    _git(tmp_path, "switch", "-q", "-c", "parent")
    _write_and_commit(tmp_path, ".changelog.d/1-a.added.md", "- the parent's change\n")
    _git(tmp_path, "switch", "-q", "-c", "child")
    child = _write_and_commit(tmp_path, SOURCE)
    # the parent is squashed into main and released, so the child's merge would add its entry file again
    _git(tmp_path, "switch", "-q", "main")
    _git(tmp_path, "merge", "-q", "--squash", "parent")
    _git(tmp_path, "commit", "-q", "-m", "parent, squashed")
    _git(tmp_path, "rm", "-q", ".changelog.d/1-a.added.md")
    base = _write_and_commit(tmp_path, "CHANGELOG.md", "## [0.1.0]\n\n### Added\n\n- the parent's change\n")
    _git(tmp_path, "switch", "-q", "-c", "merge-ref")
    _git(tmp_path, "merge", "-q", "--no-ff", "--no-edit", child)

    refused = _check(tmp_path, base, "HEAD")
    assert refused.returncode == 1, refused.stderr
    assert SOURCE in refused.stderr

    covered = _write_and_commit(tmp_path, ".changelog.d/2-b.added.md", "- the child's change\n")
    assert _check(tmp_path, base, covered).returncode == 0


def test_a_revision_git_does_not_know_is_an_error_not_a_pass(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    result = _check(tmp_path, "0" * 40, "HEAD")
    assert result.returncode == 2
    assert "git failed" in result.stderr


def test_the_command_reads_both_versions_of_the_project_file(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    base = _write_and_commit(tmp_path, "pyproject.toml", PROJECT)
    development = _write_and_commit(tmp_path, "pyproject.toml", PROJECT.replace("ruff>=1", "ruff>=2"))
    assert _check(tmp_path, base, development).returncode == 0
    runtime = _write_and_commit(tmp_path, "pyproject.toml", PROJECT.replace("rdflib>=7.6.0", "rdflib>=8"))
    refused = _check(tmp_path, base, runtime)
    assert refused.returncode == 1
    assert "pyproject.toml" in refused.stderr

    broken = _write_and_commit(tmp_path, "pyproject.toml", "[project\n")
    result = _check(tmp_path, base, broken)
    assert result.returncode == 2
    assert "cannot read pyproject.toml" in result.stderr


# Spelled out: taking the list from the script would drop a test together with a key.
@pytest.mark.parametrize(
    "key", ["dependencies", "optional-dependencies", "requires-python", "scripts", "gui-scripts", "entry-points"]
)
def test_every_installation_key_is_compared(key: str) -> None:
    found = _uncovered([("M", check.PROJECT_FILE)], project=("[project]\n", f'[project]\n{key} = "x"\n'))
    assert found == [check.PROJECT_FILE]


@pytest.mark.parametrize("table", ["build-system", "tool.setuptools.package-data"])
def test_how_the_package_is_built_is_compared(table: str) -> None:
    found = _uncovered([("M", check.PROJECT_FILE)], project=("", f'[{table}]\nx = "y"\n'))
    assert found == [check.PROJECT_FILE]


def test_renaming_a_pending_entry_is_not_writing_one(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    _write_and_commit(tmp_path, ".changelog.d/1-theirs.fixed.md", "- a sentence about something else\n" * 3)
    base = _git(tmp_path, "rev-parse", "HEAD")
    _git(tmp_path, "mv", ".changelog.d/1-theirs.fixed.md", ".changelog.d/1-theirs.changed.md")
    head = _write_and_commit(tmp_path, SOURCE)
    assert _check(tmp_path, base, head).returncode == 1


def test_each_side_is_read_from_its_own_revision(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q", "-b", "main")
    _write_and_commit(tmp_path, "pyproject.toml", PROJECT)
    _git(tmp_path, "switch", "-q", "-c", "topic")
    topic = _write_and_commit(tmp_path, "pyproject.toml", PROJECT.replace("ruff>=1", "ruff>=2"))
    # neither a later commit on the branch nor one on the base belongs to what is judged
    _write_and_commit(tmp_path, "pyproject.toml", PROJECT.replace("rdflib>=7.6.0", "rdflib>=9"))
    _git(tmp_path, "switch", "-q", "main")
    base = _write_and_commit(tmp_path, "pyproject.toml", PROJECT.replace("rdflib>=7.6.0", "rdflib>=8"))
    result = _check(tmp_path, base, topic)
    assert result.returncode == 0, result.stderr


def test_a_project_file_that_appears_or_disappears_is_read_as_empty(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    start = _write_and_commit(tmp_path, "README.md")
    added = _write_and_commit(tmp_path, "pyproject.toml", PROJECT)
    _git(tmp_path, "rm", "-q", "pyproject.toml")
    _git(tmp_path, "commit", "-q", "-m", "remove")
    assert _check(tmp_path, start, added).returncode == 1
    assert _check(tmp_path, added, "HEAD").returncode == 1


def test_the_workflow_runs_the_check_and_honours_the_label() -> None:
    workflow: dict[Any, Any] = yaml.safe_load((ROOT / ".github" / "workflows" / "changelog.yml").read_text("utf-8"))
    triggers = workflow.get("on", workflow.get(True))  # YAML 1.1 reads a bare `on` as True
    assert isinstance(triggers, dict)
    # exactly this: dropping "opened" skips new pull requests, a branch or path filter skips some altogether
    assert triggers == {
        "pull_request": {"types": ["opened", "synchronize", "reopened", "edited", "labeled", "unlabeled"]}
    }
    assert "concurrency" not in workflow  # a cancelled run reads as not passing
    job = workflow["jobs"]["entry"]
    # the whole condition: without the "!", only labelled pull requests would be checked
    label = f"'{check.OPT_OUT_LABEL}'"
    assert job["if"] == f"${{{{ !contains(github.event.pull_request.labels.*.name, {label}) }}}}"
    checkout, run = job["steps"]
    assert checkout["with"]["fetch-depth"] == 2  # the merge commit and its parents
    assert "ref" not in checkout["with"]  # the default is the merge commit
    assert run["run"] == "python3 scripts/check_changelog_entry.py HEAD^1 HEAD"
