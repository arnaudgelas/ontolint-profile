"""A ``--source-map`` entry for a graph the data does not have is reported (#188)."""

import json
from pathlib import Path
from typing import Any

import pytest

from ontolint_profile import ProfileOptions, profile_files
from ontolint_profile.cli import main

G1, G2 = "https://e.test/g/1", "https://e.test/g/2"
TRIG = f"<{G1}> {{ <https://e.test/a> a <https://e.test/C> }} <{G2}> {{ <https://e.test/b> a <https://e.test/C> }}"


def _files(tmp_path: Path, data: str = TRIG, suffix: str = "trig") -> tuple[Path, Path]:
    ontology, path = tmp_path / "o.ttl", tmp_path / f"d.{suffix}"
    ontology.write_text("", encoding="utf-8")
    path.write_text(data, encoding="utf-8")
    return ontology, path


def _provenance(files: tuple[Path, Path], source_map: dict[str, str] | None) -> dict[str, Any]:
    return profile_files(*files, options=ProfileOptions(source_map=source_map))["provenance"]


def test_keys_without_a_graph_are_listed_in_the_report(tmp_path: Path) -> None:
    found = _provenance(_files(tmp_path), {G1: "crm", G2 + "/": "erp", "a": "x"})
    assert found["unmatched_source_map_graphs"] == ["a", G2 + "/"]
    assert found["graphs"][G1]["source"] == "crm"
    assert found["graphs"][G2]["source"] == "unattributed"


@pytest.mark.parametrize("source_map", [None, {}, {G1: "crm"}, {G1: "crm", G2: "crm"}])
def test_the_list_is_empty_when_every_key_matches(source_map: dict[str, str] | None, tmp_path: Path) -> None:
    assert _provenance(_files(tmp_path), source_map)["unmatched_source_map_graphs"] == []


@pytest.mark.parametrize("output", ["json", "text"])
def test_the_command_warns_and_names_the_graphs_there_are(
    output: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ontology, data = _files(tmp_path)
    arguments = ["population", "--ontology", str(ontology), "--data", str(data), "--format", output]
    assert main([*arguments, "--source-map", f"{G1}=crm", "--source-map", f"{G2}x=erp"]) == 0
    out, err = capsys.readouterr()
    assert err.startswith("warning: ")
    assert f"{G2}x" in err
    assert G2 in err.replace(f"{G2}x", "")
    assert err.count("\n") == 1
    if output == "json":
        json.loads(out)
    assert main([*arguments, "--source-map", f"{G1}=crm"]) == 0
    assert capsys.readouterr().err == ""


def test_the_warning_stays_short_for_many_graphs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    many = "".join(f"<https://e.test/many/{i:03}> {{ <https://e.test/a> a <https://e.test/C> }}\n" for i in range(60))
    ontology, data = _files(tmp_path, many)
    assert main(["population", "--ontology", str(ontology), "--data", str(data), "--source-map", "nope=x"]) == 0
    err = capsys.readouterr().err
    assert len(err) < 1000
    assert "60" in err


def test_the_command_warns_when_the_input_has_no_graphs_to_map(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ontology, data = _files(tmp_path, "<https://e.test/a> a <https://e.test/C> .", "ttl")
    assert main(["population", "--ontology", str(ontology), "--data", str(data), "--source-map", f"{G1}=crm"]) == 0
    out, err = capsys.readouterr()
    assert err.startswith("warning: ")
    assert "--source-map" in err
    assert json.loads(out)["provenance"] is None
