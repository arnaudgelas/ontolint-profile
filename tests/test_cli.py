import json
from pathlib import Path

import pytest

from ontolint_profile import __version__
from ontolint_profile.cli import main

ONTOLOGY = "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n<https://example.test/C> a owl:Class .\n"
DATA = "<https://example.test/a> a <https://example.test/C> .\n"


@pytest.fixture
def files(tmp_path: Path) -> tuple[str, str]:
    (tmp_path / "o.ttl").write_text(ONTOLOGY)
    (tmp_path / "d.ttl").write_text(DATA)
    return str(tmp_path / "o.ttl"), str(tmp_path / "d.ttl")


def test_json_output_contains_context_graph_and_terms(
    files: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["population", "--ontology", files[0], "--data", files[1]]) == 0
    out = json.loads(capsys.readouterr().out)
    assert {"context", "graph", "terms"} <= set(out)
    assert out["context"]["dataset"]["digest"].startswith("sha256:")


def test_no_terms_flag_omits_inventory_only(files: tuple[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["population", "--ontology", files[0], "--data", files[1], "--no-terms"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["terms"] == []
    assert out["graph"]["triples"] == 1


def test_text_output_states_scope(files: tuple[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["population", "--ontology", files[0], "--data", files[1], "--format", "text"]) == 0
    out = capsys.readouterr().out
    assert "data triples: 1" in out
    assert "reasoning: none" in out
    assert "typed entity rate" in out


def test_include_deprecated_flag_is_accepted(files: tuple[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["population", "--ontology", files[0], "--data", files[1], "--include-deprecated"]) == 0


def test_unreadable_input_is_a_clean_error_not_a_traceback(
    tmp_path: Path, files: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["population", "--ontology", str(tmp_path / "missing.ttl"), "--data", files[1]])
    assert code == 2
    assert "missing.ttl" in capsys.readouterr().err


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"ontolint-profile {__version__}"
