"""Release hygiene: one version source, a --version flag, and a typed package."""

import re
import runpy
import tomllib
from importlib import metadata, resources
from pathlib import Path
from typing import cast
from urllib.parse import unquote

import pytest

import ontolint_profile

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


# The forms a release tag can name; scripts/release_check.py accepts the same ones.
RELEASABLE = re.compile(r"\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?")


def test_the_version_is_one_a_release_tag_can_name() -> None:
    assert RELEASABLE.fullmatch(ontolint_profile.__version__)


@pytest.mark.parametrize(
    ("version", "releasable"),
    [
        ("1.2.3", True),
        ("1.2.3a1", True),
        ("1.2.3b2", True),
        ("1.2.3rc10", True),
        ("1.2", False),
        ("1.2.3rc", False),
        ("1.2.3-rc1", False),
        ("1.2.3.dev1", False),
        ("1.2.3.post1", False),
        ("1.2.3+local", False),
    ],
)
def test_releasable_versions_match_the_release_gate(version: str, releasable: bool) -> None:
    gate = runpy.run_path(str(ROOT / "scripts" / "release_check.py"))["version_from_tag"]
    if releasable:
        assert gate(f"v{version}") == version
    else:
        with pytest.raises(ValueError, match="not a release tag"):
            gate(f"v{version}")
    assert bool(RELEASABLE.fullmatch(version)) is releasable


def _strings(value: object) -> list[str]:
    """Every string in a TOML value, keys included: Ruff's per-file-ignores names its paths in keys."""
    if isinstance(value, dict):
        return [s for key, item in cast("dict[str, object]", value).items() for s in (key, *_strings(item))]
    if isinstance(value, list):
        return [s for item in cast("list[object]", value) for s in _strings(item)]
    return [value] if isinstance(value, str) else []


def test_tool_configuration_names_only_paths_that_exist() -> None:
    # A block copied from another project keeps naming that project's files, and no tool here reports it.
    paths = [s for s in _strings(PYPROJECT["tool"]) if re.fullmatch(r"(src|tests|scripts)(/[\w./*?-]+)?", s)]
    assert {"src", "tests", "scripts"} <= set(paths)
    assert [p for p in paths if not any(ROOT.glob(p))] == []


def test_mutation_testing_is_installed_and_targets_existing_files() -> None:
    # pytest-gremlins skips a missing path without a word, however it is spelled.
    assert any(r.startswith("pytest-gremlins") for r in PYPROJECT["dependency-groups"]["dev"])
    paths = PYPROJECT["tool"]["pytest-gremlins"]["paths"]
    assert paths
    assert [p for p in paths if not (ROOT / p).exists()] == []


def test_pyproject_takes_its_version_from_the_package() -> None:
    assert "version" not in PYPROJECT["project"]
    assert "version" in PYPROJECT["project"]["dynamic"]
    assert PYPROJECT["tool"]["setuptools"]["dynamic"]["version"] == {"attr": "ontolint_profile._version.__version__"}


def test_installed_metadata_matches_the_package_version() -> None:
    assert metadata.version("ontolint-profile") == ontolint_profile.__version__


def test_python_requirement_and_build_backend_are_declared() -> None:
    assert PYPROJECT["project"]["requires-python"] == ">=3.13"
    assert PYPROJECT["build-system"]["build-backend"] == "setuptools.build_meta"
    assert any(r.startswith("setuptools>=77") for r in PYPROJECT["build-system"]["requires"])


def test_package_ships_a_py_typed_marker() -> None:
    assert resources.files("ontolint_profile").joinpath("py.typed").is_file()
    assert "py.typed" in PYPROJECT["tool"]["setuptools"]["package-data"]["ontolint_profile"]


def test_changelog_documents_the_current_version() -> None:
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{ontolint_profile.__version__}]" in changelog


def test_readme_does_not_contradict_the_implementation() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8").lower()
    for stale in ("out of scope until", "early prototype. the first capability"):
        assert stale not in readme
    for command in (
        "population",
        "diff",
        "regression",
        "--sparql",
        "--shapes",
        "--manifest",
        "--reasoning",
        "--identity",
    ):
        assert command in readme


def test_readme_links_resolve_outside_the_repository() -> None:
    # The README is the PyPI project page, where a relative link or image is broken.
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    targets = re.findall(r'\]\(([^)]+)\)|(?:src|href)="([^"]+)"', readme)
    assert targets
    assert [a or b for a, b in targets if not (a or b).startswith(("https://", "#"))] == []


_GITHUB_DOCS_LINK = re.compile(r"https://github\.com/arnaudgelas/ontolint-profile/(blob|tree)/main/([^)#?\s]+)")


def _readme_repository_links(readme: str) -> list[tuple[str, str]]:
    """(``blob`` or ``tree``, path) of each link to this repository, the path as it is on disk."""
    return [(kind, unquote(path)) for kind, path in _GITHUB_DOCS_LINK.findall(readme)]


def _broken_readme_repository_links(readme: str, root: Path) -> list[str]:
    """Links whose path is not in ``root``, or is not what the link says: a ``blob`` is a file, a ``tree`` a folder."""
    broken: list[str] = []
    for kind, path in _readme_repository_links(readme):
        target = (root / path).resolve()
        found = target.is_file() if kind == "blob" else target.is_dir()
        if not (found and target.is_relative_to(root.resolve())):
            broken.append(f"{kind}/main/{path}")
    return broken


def test_readme_github_links_resolve_in_the_repository() -> None:
    # Absolute GitHub links are shown on PyPI too, so their repository paths must exist.
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    links = _readme_repository_links(readme)
    for doc in (
        "docs/shacl-support.md",
        "docs/shacl-coverage-loss.md",
        "docs/migrating-to-schema-4.md",
    ):
        assert ("blob", doc) in links
    assert _broken_readme_repository_links(readme, ROOT) == []


@pytest.mark.parametrize(
    ("link", "accepted"),
    [
        ("blob/main/docs/a.md", True),
        ("blob/main/docs/a.md#part", True),
        ("blob/main/docs/with%20space.md", True),
        ("tree/main/docs", True),
        ("blob/main/docs/gone.md", False),
        ("tree/main/gone", False),
        ("blob/main/docs", False),  # a folder
        ("tree/main/docs/a.md", False),  # a file
        ("blob/main/../outside.md", False),  # exists, but not in the repository
        ("blob/main/%2E%2E/outside.md", False),
        ("tree/main/..", False),
    ],
)
def test_readme_github_link_check(link: str, accepted: bool, tmp_path: Path) -> None:  # noqa: FBT001
    root = tmp_path / "repository"
    (root / "docs").mkdir(parents=True)
    for file in (root / "docs" / "a.md", root / "docs" / "with space.md", tmp_path / "outside.md"):
        file.touch()
    readme = f"[a link](https://github.com/arnaudgelas/ontolint-profile/{link})"
    assert (_broken_readme_repository_links(readme, root) == []) is accepted


def test_the_readme_names_the_current_output_schema() -> None:
    # PyPI shows the README of a release for good: that of 0.4.0 still called schema 4 unreleased
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"The current output schema is `{ontolint_profile.SCHEMA_VERSION}`" in readme
    assert "not yet released" not in readme
