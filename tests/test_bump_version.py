"""scripts/bump_version.py edits the version file and the changelog, and nothing else."""

from __future__ import annotations

import importlib.util
import os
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
fragments = bump.changelog_fragments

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


def _commit(root: Path, subject: str) -> None:
    _git(root, "commit", "--allow-empty", "-m", subject)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "src" / "ontolint_profile").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text(PYPROJECT)
    (tmp_path / "src" / "ontolint_profile" / "_version.py").write_text(VERSION_FILE)
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG)
    (tmp_path / ".changelog.d").mkdir()
    (tmp_path / ".changelog.d" / "README.md").write_text("guide\n")
    (tmp_path / ".changelog.d" / "10-later.fixed.md").write_text("- repair it\n")
    (tmp_path / ".changelog.d" / "9-earlier.fixed.md").write_text("- mend it — twice\n", encoding="utf-8")
    (tmp_path / ".changelog.d" / "new-flag.added.md").write_text("- a flag\n  - with a detail\n")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _commit(tmp_path, "feat: first thing")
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
    assert sorted(line[3:] for line in status) == [
        ".changelog.d/10-later.fixed.md",
        ".changelog.d/9-earlier.fixed.md",
        ".changelog.d/new-flag.added.md",
        "CHANGELOG.md",
        "src/ontolint_profile/_version.py",
    ]
    assert (repo / ".changelog.d" / "README.md").is_file()
    assert _git(repo, "log", "-1", "--format=%s").strip() == "feat: first thing"  # nothing was committed
    assert _git(repo, "tag") == ""  # nothing was tagged


def test_pyproject_and_lockfile_are_never_touched(repo: Path) -> None:
    (repo / "uv.lock").write_text("lock\n")
    _git(repo, "add", ".")
    _commit(repo, "build: add lock")
    bump.apply(repo, "patch", today=TODAY)
    assert (repo / "pyproject.toml").read_text(encoding="utf-8") == PYPROJECT
    assert (repo / "uv.lock").read_text(encoding="utf-8") == "lock\n"


def test_the_section_is_assembled_from_the_fragments_by_category_and_issue_number(repo: Path) -> None:
    section = bump.apply(repo, "minor", today=TODAY).section
    assert section == (
        "## [0.2.0] - 2026-11-08\n\n### Added\n\n- a flag\n  - with a detail\n\n"
        "### Fixed\n\n- mend it — twice\n- repair it\n"
    )
    assert section in _changelog(repo)
    assert "first thing" not in section  # commit subjects are no longer a source


def test_the_unreleased_pointer_survives_a_release(repo: Path) -> None:
    pointer = f"## [Unreleased]\n\n{fragments.POINTER}\n\n## [0.1.0]"
    (repo / "CHANGELOG.md").write_text(CHANGELOG.replace("## [0.1.0]", pointer, 1), encoding="utf-8")
    _git(repo, "add", ".")
    _commit(repo, "docs: unreleased")
    text = bump.apply(repo, "patch", today=TODAY).files[repo / "CHANGELOG.md"]
    assert text.index(fragments.POINTER) < text.index("## [0.1.1]") < text.index("## [0.1.0]")
    assert fragments.POINTER not in release_check.release_notes(text, "0.1.1")


def test_a_hand_written_unreleased_entry_stops_the_release(repo: Path) -> None:
    (repo / "CHANGELOG.md").write_text(CHANGELOG.replace("## [0.1.0]", "## [Unreleased]\n\n- pending\n\n## [0.1.0]", 1))
    _git(repo, "add", ".")
    _commit(repo, "docs: unreleased")
    with pytest.raises(bump.BumpError, match="Unreleased"):
        bump.apply(repo, "patch", today=TODAY)
    assert _git(repo, "status", "--porcelain") == ""


def test_an_untracked_fragment_is_refused_and_kept(repo: Path) -> None:
    stray = repo / ".changelog.d" / "stray.added.md"
    stray.write_text("- not committed\n")
    with pytest.raises(bump.BumpError, match="untracked"):
        bump.apply(repo, "patch", today=TODAY)
    assert stray.is_file()


def test_an_ignored_fragment_is_refused_and_kept(repo: Path) -> None:
    (repo / ".git" / "info" / "exclude").write_text("stray*\n")
    stray = repo / ".changelog.d" / "stray.added.md"
    stray.write_text("- ignored by git\n")
    with pytest.raises(bump.BumpError, match="untracked"):
        bump.apply(repo, "patch", today=TODAY)
    assert stray.is_file()


def test_an_entry_that_was_already_released_stops_the_release(repo: Path) -> None:
    (repo / ".changelog.d" / "again.added.md").write_text("- the old thing\n")
    _git(repo, "add", ".")
    _commit(repo, "docs: came back with a squash merge")
    with pytest.raises(bump.BumpError, match="again.added.md"):
        bump.apply(repo, "patch", today=TODAY)
    assert _git(repo, "status", "--porcelain") == ""


@pytest.mark.parametrize("suffix", ["a1", "b2", "rc1"])
def test_an_entry_listed_under_a_pre_release_still_goes_into_the_final_release(repo: Path, suffix: str) -> None:
    # docs/releasing.md: a pre-release section is written by hand and the files stay for the final release.
    pre = f"## [0.2.0{suffix}] - 2026-02-02\n\n### Fixed\n\n- repair it\n\n"
    (repo / "CHANGELOG.md").write_text(CHANGELOG.replace("## [0.1.0]", f"{pre}## [0.1.0]", 1), encoding="utf-8")
    _git(repo, "add", ".")
    _commit(repo, "chore: pre-release")
    plan = bump.apply(repo, "minor", today=TODAY)
    assert "- repair it" in release_check.release_notes(plan.files[repo / "CHANGELOG.md"], "0.2.0")


def test_a_final_release_below_a_pre_release_still_counts_as_released(repo: Path) -> None:
    pre = "## [0.2.0rc1] - 2026-02-02\n\n- something else\n\n"
    (repo / "CHANGELOG.md").write_text(CHANGELOG.replace("## [0.1.0]", f"{pre}## [0.1.0]", 1), encoding="utf-8")
    (repo / ".changelog.d" / "again.added.md").write_text("- the old thing\n")
    _git(repo, "add", ".")
    _commit(repo, "docs: came back")
    with pytest.raises(bump.BumpError, match=r"again\.added\.md"):
        bump.apply(repo, "minor", today=TODAY)


def test_a_preview_includes_an_uncommitted_entry(repo: Path) -> None:
    (repo / ".changelog.d" / "mine.added.md").write_text("- not committed yet\n")
    assert "- not committed yet" in bump.apply(repo, "patch", today=TODAY, dry_run=True).section


def test_a_preview_survives_an_output_encoding_that_lacks_a_character(repo: Path) -> None:
    (repo / ".changelog.d" / "arrow.added.md").write_text("- a \u2192 b\n", encoding="utf-8")
    script = _install_scripts(repo)
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(script / "bump_version.py"), "patch", "--dry-run"],
        capture_output=True,
        check=False,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
    )
    assert result.returncode == 0, result.stderr
    assert b"- a ? b" in result.stdout


def test_a_misnamed_fragment_stops_the_release_before_anything_is_written(repo: Path) -> None:
    (repo / ".changelog.d" / "oops.fix.md").write_text("- lost?\n")
    _git(repo, "add", ".")
    _commit(repo, "docs: oops")
    with pytest.raises(bump.BumpError, match="oops.fix.md"):
        bump.apply(repo, "patch", today=TODAY)
    assert _git(repo, "status", "--porcelain") == ""


def test_new_section_goes_above_the_newest_release_and_keeps_the_rest(repo: Path) -> None:
    text = bump.apply(repo, "minor", today=TODAY).files[repo / "CHANGELOG.md"]
    assert text.startswith("# Changelog\n\nIntro text.\n\n## [0.2.0] - 2026-11-08")
    assert text.index("## [0.2.0]") < text.index("## [0.1.0]")
    assert "## [0.1.0] - 2026-01-01\n\nFirst release.\n\n### Added\n\n- the old thing\n" in text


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


def test_a_release_with_no_fragments_still_has_a_non_empty_section(repo: Path) -> None:
    _git(repo, "rm", "-q", ".changelog.d/*.*.md")
    _commit(repo, "docs: none pending")
    text = bump.apply(repo, "patch", today=TODAY).files[repo / "CHANGELOG.md"]
    assert "No notable changes." in release_check.release_notes(text, "0.1.1")
    assert release_check.verify("v0.1.1", "0.1.1", text) == []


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
    assert plan.consumed
    assert all(path.is_file() for path in plan.consumed)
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


def _install_scripts(repo: Path) -> Path:
    script = repo / "scripts"
    script.mkdir()
    for name in ("bump_version.py", "changelog_fragments.py"):
        (script / name).write_text((ROOT / "scripts" / name).read_text(encoding="utf-8"), encoding="utf-8")
    return script


def test_cli_prints_the_next_steps_without_doing_them(repo: Path) -> None:
    script = _install_scripts(repo)
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(script / "bump_version.py"), "minor"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert "0.1.0 -> 0.2.0" in result.stdout
    assert "git commit" in result.stdout
    assert "uv sync --reinstall-package ontolint-profile" in result.stdout
    assert 'git tag -a v0.2.0 -m "' in result.stdout
    assert "docs/releasing.md" in result.stdout
    assert _git(repo, "tag") == ""


def test_cli_dry_run_shows_the_section_that_would_be_written(repo: Path) -> None:
    script = _install_scripts(repo)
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
    script = _install_scripts(repo)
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
