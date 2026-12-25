"""scripts/bump_version.py edits the version file and the changelog, and nothing else."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


bump = _load("bump_version")
release_check = _load("release_check")

TODAY = date(2026, 11, 8)
URL = "https://github.com/example/proj"
PYPROJECT = f'[project]\nname = "x"\ndynamic = ["version"]\n\n[project.urls]\nHomepage = "{URL}"\n'
VERSION_FILE = '__version__ = "0.1.0"\n'
CHANGELOG = f"""# Changelog

Intro text.

## [0.1.0] - 2026-01-01

First release.

### Added

- the old thing

[0.1.0]: {URL}/releases/tag/v0.1.0
"""


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],  # noqa: S607
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def _commit(root: Path, subject: str, body: str = "") -> None:
    _git(root, "commit", "--allow-empty", "-m", f"{subject}\n\n{body}" if body else subject)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "src" / "ontolint_profile").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text(PYPROJECT)
    (tmp_path / "src" / "ontolint_profile" / "_version.py").write_text(VERSION_FILE)
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG)
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _commit(tmp_path, "feat: first thing")
    _git(tmp_path, "tag", "-a", "v0.1.0", "-m", "0.1.0")
    _commit(tmp_path, "fix(loader): repair it")
    _commit(tmp_path, "docs: explain it")
    _commit(tmp_path, "test: cover it")
    _commit(tmp_path, "build(deps): bump a thing")
    _commit(tmp_path, "chore: release 0.1.0")
    _commit(tmp_path, "feat!: drop the old flag")
    _commit(tmp_path, "refactor: tidy", "BREAKING CHANGE: output moved")
    _commit(tmp_path, "not conventional")
    return tmp_path


def _changelog(repo: Path) -> str:
    return (repo / "CHANGELOG.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("current", "request_", "expected"),
    [
        ((0, 1, 0), "patch", (0, 1, 1)),
        ((0, 1, 9), "minor", (0, 2, 0)),
        ((1, 2, 3), "major", (2, 0, 0)),
        ((0, 1, 0), "0.1.1", (0, 1, 1)),
        ((0, 1, 0), "3.0.0", (3, 0, 0)),
    ],
)
def test_next_version(current: tuple[int, int, int], request_: str, expected: tuple[int, int, int]) -> None:
    assert bump.next_version(current, request_) == expected


@pytest.mark.parametrize("bad", ["0.1.0", "0.0.9", "1.0", "1.0.0rc1", "v1.0.0", "", "1.0.0.0", "-1.0.0", "x"])
def test_next_version_rejects(bad: str) -> None:
    with pytest.raises(bump.BumpError):
        bump.next_version((0, 1, 0), bad)


def test_read_version(repo: Path) -> None:
    assert bump.read_version(repo) == (0, 1, 0)


def test_a_static_version_in_pyproject_is_refused(repo: Path) -> None:
    (repo / "pyproject.toml").write_text(PYPROJECT.replace('dynamic = ["version"]', 'version = "0.1.0"'))
    with pytest.raises(bump.BumpError, match="static version"):
        bump.read_version(repo)


@pytest.mark.parametrize("content", ["", "version = '0.1.0'\n", '__version__ = "0.1.0"\n__version__ = "0.1.1"\n'])
def test_a_missing_or_ambiguous_version_line_is_refused(repo: Path, content: str) -> None:
    (repo / "src" / "ontolint_profile" / "_version.py").write_text(content)
    with pytest.raises(bump.BumpError, match="exactly one"):
        bump.read_version(repo)


def test_apply_edits_only_the_version_file_and_the_changelog(repo: Path) -> None:
    plan = bump.apply(repo, "minor", today=TODAY)
    assert plan.new == (0, 2, 0)
    assert (repo / "src" / "ontolint_profile" / "_version.py").read_text(encoding="utf-8") == '__version__ = "0.2.0"\n'
    status = _git(repo, "status", "--porcelain").splitlines()
    assert sorted(line[3:] for line in status) == ["CHANGELOG.md", "src/ontolint_profile/_version.py"]
    assert _git(repo, "log", "-1", "--format=%s").strip() == "not conventional"  # nothing was committed
    assert _git(repo, "tag").split() == ["v0.1.0"]  # nothing was tagged


def test_pyproject_and_lockfile_are_never_touched(repo: Path) -> None:
    (repo / "uv.lock").write_text("lock\n")
    _git(repo, "add", ".")
    _commit(repo, "build: add lock")
    bump.apply(repo, "patch", today=TODAY)
    assert (repo / "pyproject.toml").read_text(encoding="utf-8") == PYPROJECT
    assert (repo / "uv.lock").read_text(encoding="utf-8") == "lock\n"


def test_changelog_groups_commits_since_the_previous_tag(repo: Path) -> None:
    text = bump.apply(repo, "minor", today=TODAY).files[repo / "CHANGELOG.md"]
    new = text.split("## [0.1.0]")[0]
    assert "## [0.2.0] - 2026-11-08" in new
    assert "### Breaking changes" in new
    assert "- drop the old flag" in new
    assert "- tidy" in new  # a BREAKING CHANGE trailer promotes a refactor
    assert "- **loader:** repair it" in new
    assert "### Documentation" in new
    assert "### Maintenance" in new
    assert "- **deps:** bump a thing" in new  # build(deps): is maintenance, with its scope kept
    assert "- not conventional" in new
    assert "release 0.1.0" not in new
    assert "first thing" not in new  # already released under v0.1.0


def test_new_section_goes_above_the_newest_release_and_keeps_the_rest(repo: Path) -> None:
    text = bump.apply(repo, "minor", today=TODAY).files[repo / "CHANGELOG.md"]
    assert text.startswith("# Changelog\n\nIntro text.\n\n## [0.2.0] - 2026-11-08")
    assert text.index("## [0.2.0]") < text.index("## [0.1.0]")
    assert "## [0.1.0] - 2026-01-01\n\nFirst release.\n\n### Added\n\n- the old thing\n" in text


def test_an_unreleased_block_is_left_where_it_is(repo: Path) -> None:
    (repo / "CHANGELOG.md").write_text(CHANGELOG.replace("## [0.1.0]", "## [Unreleased]\n\n- pending\n\n## [0.1.0]", 1))
    _git(repo, "add", ".")
    _commit(repo, "docs: unreleased")
    text = bump.apply(repo, "patch", today=TODAY).files[repo / "CHANGELOG.md"]
    assert text.index("## [Unreleased]") < text.index("## [0.1.1]") < text.index("## [0.1.0]")
    assert "- pending" in text


def test_link_definition_is_added_newest_first_from_the_project_url(repo: Path) -> None:
    text = bump.apply(repo, "minor", today=TODAY).files[repo / "CHANGELOG.md"]
    new_link = f"[0.2.0]: {URL}/releases/tag/v0.2.0"
    old_link = f"[0.1.0]: {URL}/releases/tag/v0.1.0"
    assert new_link in text
    assert text.index(new_link) < text.index(old_link)
    assert text.endswith(old_link + "\n")


def test_the_repository_url_comes_from_pyproject(repo: Path) -> None:
    (repo / "pyproject.toml").write_text(PYPROJECT.replace(URL, "https://github.com/other/place/"))
    _git(repo, "add", ".")
    _commit(repo, "build: move")
    text = bump.apply(repo, "patch", today=TODAY).files[repo / "CHANGELOG.md"]
    assert "[0.1.1]: https://github.com/other/place/releases/tag/v0.1.1" in text


def test_a_missing_homepage_is_refused(repo: Path) -> None:
    (repo / "pyproject.toml").write_text('[project]\nname = "x"\ndynamic = ["version"]\n')
    _git(repo, "add", ".")
    _commit(repo, "build: drop url")
    with pytest.raises(bump.BumpError, match="Homepage"):
        bump.apply(repo, "patch", today=TODAY)


def test_the_generated_section_passes_the_release_gate(repo: Path) -> None:
    plan = bump.apply(repo, "minor", today=TODAY)
    text = plan.files[repo / "CHANGELOG.md"]
    assert release_check.verify("v0.2.0", "0.2.0", text) == []
    assert "No notable changes" not in release_check.release_notes(text, "0.2.0")


def test_a_release_with_no_commits_still_has_a_non_empty_section(repo: Path) -> None:
    _git(repo, "tag", "-a", "v0.1.5", "-m", "x")  # nothing after this tag
    (repo / "src" / "ontolint_profile" / "_version.py").write_text('__version__ = "0.1.5"\n')
    _git(repo, "add", ".")
    _commit(repo, "chore: release 0.1.5")
    text = bump.apply(repo, "patch", today=TODAY).files[repo / "CHANGELOG.md"]
    assert release_check.verify("v0.1.6", "0.1.6", text) == []


def test_existing_section_is_refused(repo: Path) -> None:
    (repo / "CHANGELOG.md").write_text(CHANGELOG.replace("## [0.1.0]", "## [0.1.1] - 2026-02-02\n\nx\n\n## [0.1.0]", 1))
    _git(repo, "add", ".")
    _commit(repo, "docs: pre-written")
    with pytest.raises(bump.BumpError, match="already has a section"):
        bump.apply(repo, "patch", today=TODAY)


def test_a_missing_changelog_is_created(repo: Path) -> None:
    (repo / "CHANGELOG.md").unlink()
    _git(repo, "add", "-A")
    _commit(repo, "docs: drop changelog")
    text = bump.apply(repo, "patch", today=TODAY).files[repo / "CHANGELOG.md"]
    assert text.startswith("# Changelog")
    assert release_check.verify("v0.1.1", "0.1.1", text) == []


def test_dry_run_writes_nothing(repo: Path) -> None:
    plan = bump.apply(repo, "patch", today=TODAY, dry_run=True)
    assert plan.new == (0, 1, 1)
    assert (repo / "src" / "ontolint_profile" / "_version.py").read_text(encoding="utf-8") == VERSION_FILE
    assert _changelog(repo) == CHANGELOG
    assert _git(repo, "status", "--porcelain").strip() == ""


def test_no_changelog_leaves_it_alone(repo: Path) -> None:
    plan = bump.apply(repo, "patch", today=TODAY, changelog=False)
    assert repo / "CHANGELOG.md" not in plan.files
    assert _changelog(repo) == CHANGELOG


def test_dirty_tracked_files_are_refused_but_untracked_ones_are_not(repo: Path) -> None:
    (repo / "scratch.txt").write_text("untracked")
    bump.apply(repo, "patch", today=TODAY, dry_run=True)
    (repo / "pyproject.toml").write_text(PYPROJECT + "\n# edited\n")
    with pytest.raises(bump.BumpError, match="uncommitted"):
        bump.apply(repo, "patch", today=TODAY)


def test_previous_tag_is_the_highest_tag_below_the_new_version(repo: Path) -> None:
    for tag in ("v0.1.3", "v0.2.0", "v0.10.0", "vnext", "v1.0.0rc1"):
        _git(repo, "tag", tag)
    assert bump.previous_tag(repo, (0, 2, 0)) == "v0.1.3"
    assert bump.previous_tag(repo, (0, 10, 1)) == "v0.10.0"  # numeric, not lexical, ordering
    assert bump.previous_tag(repo, (0, 1, 0)) is None


@pytest.mark.parametrize(
    ("subject", "kind", "text"),
    [
        ("feat: add x", "feat", "add x"),
        ("fix(cli): repair y", "fix", "**cli:** repair y"),
        ("feat!: drop z", "breaking", "drop z"),
        ("ci: add workflow", "other", "add workflow"),
        ("perf: faster", "perf", "faster"),
        ("whatever happened", "other", "whatever happened"),
    ],
)
def test_classify(subject: str, kind: str, text: str) -> None:
    entry = bump.classify(subject, "abc1234")
    assert (entry.kind, entry.text) == (kind, text)


@pytest.mark.parametrize("subject", ["chore: release 0.2.0", "chore(release): release 1.0.0", "Merge branch 'x'"])
def test_release_and_merge_commits_are_not_listed(subject: str) -> None:
    assert bump.classify(subject, "abc1234") is None


def test_cli_prints_the_next_steps_without_doing_them(repo: Path) -> None:
    script = repo / "scripts"
    script.mkdir()
    (script / "bump_version.py").write_text((ROOT / "scripts" / "bump_version.py").read_text(encoding="utf-8"))
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(script / "bump_version.py"), "minor"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert "0.1.0 -> 0.2.0" in result.stdout
    assert "git commit" in result.stdout
    assert "uv sync --reinstall-package ontolint-profile" in result.stdout
    assert 'git tag -a v0.2.0 -m "' in result.stdout
    assert "docs/releasing.md" in result.stdout
    assert _git(repo, "tag").split() == ["v0.1.0"]


def test_cli_dry_run_shows_the_section_that_would_be_written(repo: Path) -> None:
    script = repo / "scripts"
    script.mkdir()
    (script / "bump_version.py").write_text((ROOT / "scripts" / "bump_version.py").read_text(encoding="utf-8"))
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(script / "bump_version.py"), "patch", "--dry-run"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "would change" in result.stdout
    assert "## [0.1.1] - " in result.stdout
    assert (repo / "src" / "ontolint_profile" / "_version.py").read_text(encoding="utf-8") == VERSION_FILE


def test_cli_errors_are_one_line_on_stderr(repo: Path) -> None:
    script = repo / "scripts"
    script.mkdir()
    (script / "bump_version.py").write_text((ROOT / "scripts" / "bump_version.py").read_text(encoding="utf-8"))
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(script / "bump_version.py"), "0.0.1"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 1
    assert result.stderr.startswith("error: ")
    assert "Traceback" not in result.stderr
    assert result.stdout == ""


def test_the_release_procedure_documents_the_script() -> None:
    text = (ROOT / "docs" / "releasing.md").read_text(encoding="utf-8")
    assert "scripts/bump_version.py" in text
    assert "--dry-run" in text
    assert "--reinstall-package" in text
