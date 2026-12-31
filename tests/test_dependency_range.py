"""The check that CI tests the end of the dependency range it means to test (#204)."""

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


def test_the_locked_environment_is_inside_the_range(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.argv", ["check_dependency_range.py", "highest"])
    assert check_dependency_range.main() in {0, 1}  # 1 where CI runs the suite on the lowest versions
    assert "outside" not in capsys.readouterr().err
    monkeypatch.setattr("sys.argv", ["check_dependency_range.py"])
    assert check_dependency_range.main() == 2
