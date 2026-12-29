"""scripts/release_check.py: the gate that stops a mismatched or undocumented release."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "release_check.py"

CHANGELOG = """# Changelog

## [Unreleased]

Pending entries are in [`.changelog.d/`](.changelog.d/). Do not add them here.

## [0.2.0] - 2027-01-05

### Added

- the second thing

## [0.1.0] - 2026-12-13

First release.

### Added

- the first thing

[0.2.0]: https://example.test/releases/v0.2.0
[0.1.0]: https://example.test/releases/v0.1.0
"""


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release_check", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["release_check"] = module
    spec.loader.exec_module(module)
    return module


rc = _load()


@pytest.mark.parametrize(
    ("tag", "version"),
    [("v0.1.0", "0.1.0"), ("v12.34.56", "12.34.56"), ("v1.0.0rc1", "1.0.0rc1"), ("v1.0.0a2", "1.0.0a2")],
)
def test_valid_tags_map_to_pep440_versions(tag: str, version: str) -> None:
    assert rc.version_from_tag(tag) == version


@pytest.mark.parametrize(
    "tag", ["0.1.0", "v1", "v1.2", "v1.2.3.4", "v1.2.3-rc.1", "v1.2.3.dev1", "vX.Y.Z", "", "v1.2.3 "]
)
def test_malformed_tags_are_rejected(tag: str) -> None:
    with pytest.raises(ValueError, match="tag"):
        rc.version_from_tag(tag)


def test_verify_passes_when_tag_version_and_changelog_agree() -> None:
    assert rc.verify("v0.1.0", "0.1.0", CHANGELOG) == []


def test_verify_reports_a_tag_that_differs_from_the_package_version() -> None:
    errors = rc.verify("v0.2.0", "0.1.0", CHANGELOG)
    assert any("0.2.0" in e and "0.1.0" in e for e in errors)


def test_verify_requires_a_changelog_section_for_the_version() -> None:
    errors = rc.verify("v0.3.0", "0.3.0", CHANGELOG)
    assert any("CHANGELOG" in e for e in errors)


def test_verify_requires_a_release_date() -> None:
    undated = CHANGELOG.replace("## [0.2.0] - 2027-01-05", "## [0.2.0]")
    assert any("date" in e for e in rc.verify("v0.2.0", "0.2.0", undated))


def test_verify_rejects_an_empty_changelog_section() -> None:
    empty = "# Changelog\n\n## [0.2.0] - 2027-01-05\n\n## [0.1.0] - 2026-12-13\n\nx\n"
    assert any("empty" in e for e in rc.verify("v0.2.0", "0.2.0", empty))


def test_verify_rejects_a_malformed_tag_without_raising() -> None:
    assert rc.verify("0.1.0", "0.1.0", CHANGELOG)


def test_release_notes_are_only_the_requested_section() -> None:
    notes = rc.release_notes(CHANGELOG, "0.2.0")
    assert "the second thing" in notes
    assert "the first thing" not in notes
    assert "Pending entries" not in notes
    assert "## [" not in notes


def test_release_notes_drop_trailing_link_definitions() -> None:
    notes = rc.release_notes(CHANGELOG, "0.1.0")
    assert "the first thing" in notes
    assert "example.test" not in notes


def test_release_notes_for_unknown_version_raise() -> None:
    with pytest.raises(ValueError, match="CHANGELOG"):
        rc.release_notes(CHANGELOG, "9.9.9")


def test_version_is_not_confused_by_prefix_matches() -> None:
    text = "## [0.1.0] - 2026-01-01\n\nold\n\n## [0.10.0] - 2026-02-01\n\nnew\n"
    assert rc.release_notes(text, "0.10.0").strip() == "new"
    assert rc.release_notes(text, "0.1.0").strip() == "old"


@pytest.mark.parametrize(
    ("version", "expected"), [("0.1.0", False), ("1.0.0rc1", True), ("1.0.0a1", True), ("1.0.0b3", True)]
)
def test_prerelease_detection(version: str, expected: bool) -> None:
    assert rc.is_prerelease(version) is expected


def test_package_version_is_read_from_the_version_module() -> None:
    from ontolint_profile import __version__  # noqa: PLC0415

    assert rc.package_version(ROOT) == __version__


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, cwd=ROOT, check=False
    )


@pytest.fixture
def released(tmp_path: Path) -> Path:
    """A tree as it is at a release commit; the repository itself has entries pending between releases."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "src" / "ontolint_profile").mkdir(parents=True)
    (tmp_path / ".changelog.d").mkdir()
    for name in ("release_check.py", "changelog_fragments.py"):
        source = (ROOT / "scripts" / name).read_text(encoding="utf-8")
        (tmp_path / "scripts" / name).write_text(source, encoding="utf-8")
    (tmp_path / "src" / "ontolint_profile" / "_version.py").write_text('__version__ = "0.2.0"\n')
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    return tmp_path


def _verify(root: Path, tag: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, str(root / "scripts" / "release_check.py"), "verify", tag],
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_verify_accepts_a_release_commit(released: Path) -> None:
    result = _verify(released, "v0.2.0")
    assert result.returncode == 0, result.stderr


def test_cli_verify_refuses_a_final_release_with_a_pending_entry(released: Path) -> None:
    (released / ".changelog.d" / "late.fixed.md").write_text("- merged late\n")
    result = _verify(released, "v0.2.0")
    assert result.returncode == 1
    assert "late.fixed.md" in result.stderr


def test_a_pre_release_may_leave_entries_pending() -> None:
    text = CHANGELOG.replace("## [0.2.0]", "## [0.2.0rc1]")
    assert rc.verify("v0.2.0rc1", "0.2.0rc1", text, ["late.fixed.md"]) == []


def test_verify_refuses_a_hand_written_unreleased_entry() -> None:
    text = CHANGELOG.replace("## [Unreleased]\n", "## [Unreleased]\n\n- by hand\n")
    assert any("Unreleased" in e for e in rc.verify("v0.2.0", "0.2.0", text))


def test_cli_verify_fails_with_a_clear_message_on_mismatch() -> None:
    result = _run("verify", "v99.0.0")
    assert result.returncode == 1
    assert "error:" in result.stderr
    assert result.stdout == ""


def test_cli_notes_prints_the_current_section() -> None:
    from ontolint_profile import __version__  # noqa: PLC0415

    result = _run("notes", f"v{__version__}")
    assert result.returncode == 0
    assert result.stdout.strip()
    assert "## [" not in result.stdout


def test_cli_prerelease_prints_a_lowercase_boolean() -> None:
    assert _run("prerelease", "v1.0.0rc1").stdout.strip() == "true"
    assert _run("prerelease", "v1.0.0").stdout.strip() == "false"


def test_cli_version_prints_the_package_version() -> None:
    from ontolint_profile import __version__  # noqa: PLC0415

    result = _run("version")
    assert result.returncode == 0
    assert result.stdout.strip() == __version__
