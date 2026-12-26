"""Release hygiene: one version source, a --version flag, and a typed package."""

import re
import tomllib
from importlib import metadata, resources
from pathlib import Path

import ontolint_profile

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_version_is_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", ontolint_profile.__version__)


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
