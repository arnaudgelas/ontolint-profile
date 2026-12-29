"""scripts/changelog_fragments.py, and the rules this repository's own pending entries must follow."""

from pathlib import Path

import changelog_fragments as fragments
import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_the_pending_entries_of_this_repository_are_valid() -> None:
    fragments.load(ROOT)  # raises on a misnamed or malformed file


def test_nothing_is_written_by_hand_under_unreleased() -> None:
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert fragments.POINTER in changelog
    assert fragments.unreleased_entries(changelog) == "", "add a file to .changelog.d/ instead (see its README)"


def _write(root: Path, name: str, text: str) -> None:
    (root / ".changelog.d").mkdir(exist_ok=True)
    (root / ".changelog.d" / name).write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    "name",
    ["x.fix.md", "x.fix.added.md", "x.md", "added.md", "X.added.md", "x_y.added.md", "x.added.txt", ".x.added.md"],
)
def test_a_misnamed_file_is_an_error_not_a_skipped_entry(tmp_path: Path, name: str) -> None:
    _write(tmp_path, name, "- entry\n")
    with pytest.raises(ValueError, match="not named"):
        fragments.load(tmp_path)


def test_a_directory_is_an_error(tmp_path: Path) -> None:
    (tmp_path / ".changelog.d" / "x.added.md").mkdir(parents=True)
    with pytest.raises(ValueError, match="not named"):
        fragments.load(tmp_path)


def test_a_symbolic_link_is_refused(tmp_path: Path) -> None:
    # A link could publish the text of a file outside the folder, and releasing would delete only the link.
    (tmp_path / ".changelog.d").mkdir()
    (tmp_path / "elsewhere").write_text("- not an entry\n")
    try:
        (tmp_path / ".changelog.d" / "x.added.md").symlink_to(tmp_path / "elsewhere")
    except OSError:
        pytest.skip("this account cannot create symbolic links")
    with pytest.raises(ValueError, match="symbolic link"):
        fragments.load(tmp_path)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "\n",
        "- \n",
        "no bullet\n",
        "- ok\n## [9.9.9]\n",
        "- ok\n### Fixed\n",
        "- ok\n[1.0.0]: https://x\n",
        "- ok\nlazy\n",
    ],
)
def test_content_that_would_corrupt_the_release_section_is_refused(tmp_path: Path, text: str) -> None:
    _write(tmp_path, "x.added.md", text)
    with pytest.raises(ValueError, match="x.added.md"):
        fragments.load(tmp_path)


def test_a_byte_order_mark_is_accepted_and_another_encoding_is_named(tmp_path: Path) -> None:
    _write(tmp_path, "a.added.md", "\ufeff- a\n")
    assert [f.text for f in fragments.load(tmp_path)] == ["- a"]
    (tmp_path / ".changelog.d" / "b.added.md").write_bytes("- caf\u00e9\n".encode("latin-1"))
    with pytest.raises(ValueError, match="b.added.md: is not UTF-8"):
        fragments.load(tmp_path)


@pytest.mark.parametrize("text", ["- ok\n ```\n", "- ok\n ## [9.9.9]\n", "- ok\u2028## [0.0.1]\n", "- ok\f## x\n"])
def test_text_outside_the_list_item_is_refused(tmp_path: Path, text: str) -> None:
    _write(tmp_path, "x.added.md", text)
    with pytest.raises(ValueError, match="x.added.md"):
        fragments.load(tmp_path)


@pytest.mark.parametrize(
    "changelog",
    [
        "## [unreleased]\n\n- x\n",
        "## Unreleased\n\n- x\n",
        "## [Unreleased]\n\n## [Unreleased]\n\n- x\n",
        "## [Unreleased]\n\n[#1]: https://x\n- x\n",
        "# Changelog\n\n- x\n\n## [Unreleased]\n",
    ],
)
def test_a_hand_written_entry_is_found_wherever_it_hides(changelog: str) -> None:
    assert "- x" in fragments.unreleased_entries(changelog)


@pytest.mark.parametrize("bullet", ["*", "+"])
def test_any_bullet_above_the_first_section_is_found(bullet: str) -> None:
    assert fragments.unreleased_entries(f"# Changelog\n\n{bullet} x\n\n## [Unreleased]\n") == f"{bullet} x"


def test_every_problem_is_reported_at_once(tmp_path: Path) -> None:
    _write(tmp_path, "a.fix.md", "- a\n")
    _write(tmp_path, "b.added.md", "b\n")
    with pytest.raises(ValueError, match=r"a\.fix\.md.*b\.added\.md"):
        fragments.load(tmp_path)


def test_guide_and_system_files_are_not_entries(tmp_path: Path) -> None:
    _write(tmp_path, "README.md", "# guide\n")
    _write(tmp_path, ".DS_Store", "junk")
    assert fragments.load(tmp_path) == []
    assert fragments.load(tmp_path / "nowhere") == []


def test_every_category_renders_under_its_heading_in_a_fixed_order(tmp_path: Path) -> None:
    for category in reversed(fragments.CATEGORIES):
        _write(tmp_path, f"x.{category}.md", f"\n- {category}\n\n  more\n\n")
    lines = fragments.render(fragments.load(tmp_path))
    assert [line for line in lines if line.startswith("### ")] == [f"### {t}" for t in fragments.CATEGORIES.values()]
    assert "- added\n\n  more" in lines


@pytest.mark.parametrize(
    ("body", "entries"),
    [(f"\n{fragments.POINTER}\n\n", ""), ("\n", ""), ("\n### Fixed\n\n- x\n", "### Fixed\n\n- x")],
)
def test_unreleased_entries(body: str, entries: str) -> None:
    for tail in ("", "## [0.1.0]\n\n- old\n", "[0.1.0]: https://x\n"):
        assert fragments.unreleased_entries(f"## [Unreleased]\n{body}{tail}") == entries
    assert fragments.unreleased_entries("## [0.1.0]\n\n- old\n") == ""


def test_the_contributor_guide_names_every_category() -> None:
    guide = (ROOT / ".changelog.d" / "README.md").read_text(encoding="utf-8")
    for category in fragments.CATEGORIES:
        assert f"`{category}`" in guide
