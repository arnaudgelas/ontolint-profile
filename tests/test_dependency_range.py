"""The check that CI tests the end of the dependency range it means to test (#204)."""

from importlib.metadata import version
from pathlib import Path
from typing import Any

import check_dependency_range
import pytest

_PROJECT: dict[str, Any] = {"project": {"dependencies": ["pyshacl>=0.40.2,<0.41", "rdflib>=7.6.0,<7.7"]}}
_LOCK: dict[str, Any] = {
    "package": [{"name": "pyshacl", "version": "0.40.3"}, {"name": "rdflib", "version": "7.6.0"}, {"name": "local"}]
}


@pytest.mark.parametrize(
    ("end", "pyshacl", "expected"),
    [
        ("lowest", "0.40.2", []),
        ("lowest", "0.40.3", ["pyshacl 0.40.3 is not the lower bound of <0.41,>=0.40.2"]),
        ("highest", "0.40.3", []),
        ("highest", "0.40.4", []),
        ("highest", "0.40.2", ["pyshacl 0.40.2 is older than the locked 0.40.3"]),
        ("highest", "0.41.0", ["pyshacl 0.41.0 is outside <0.41,>=0.40.2"]),
        ("lowest", "0.31.0", ["pyshacl 0.31.0 is outside <0.41,>=0.40.2"]),
    ],
)
def test_only_the_end_that_was_asked_for_is_accepted(end: str, pyshacl: str, expected: list[str]) -> None:
    installed = {"pyshacl": pyshacl, "rdflib": "7.6.0"}
    assert check_dependency_range.problems(end, _PROJECT, _LOCK, installed) == expected


def test_the_command_reports_the_installed_versions_and_fails_on_a_problem(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # its own files: the source distribution, which CI also tests, has no uv.lock
    installed = version("rdflib")
    (tmp_path / "uv.lock").write_text(
        f"""[[package]]
name = "pyshacl"
version = "{version("pyshacl")}"

[[package]]
name = "rdflib"
version = "{installed}"
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(check_dependency_range, "ROOT", tmp_path)

    def run(end: str, bound: str) -> int:
        dependencies = f'["pyshacl>={version("pyshacl")}", "rdflib>={bound}"]'
        (tmp_path / "pyproject.toml").write_text(f"[project]\ndependencies = {dependencies}\n", encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["check_dependency_range.py", end])
        return check_dependency_range.main()

    assert run("lowest", installed) == 0
    assert f"rdflib {installed}" in capsys.readouterr().out
    assert run("highest", "7.0") == 0
    assert run("lowest", "7.0") == 1
    assert f"rdflib {installed} is not the lower bound of >=7.0" in capsys.readouterr().err


def test_the_end_has_to_be_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["check_dependency_range.py"])
    assert check_dependency_range.main() == 2
