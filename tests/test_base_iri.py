"""Relative IRIs must neither depend on the working directory nor leak local paths (found on real RDF/XML data).

rdflib resolves a relative Turtle IRI against the *current directory* as a file:// URI when no base is given, and leaves
a relative RDF/XML reference as is. Both are wrong for a report that is compared and shared.
"""

import json
import os
from pathlib import Path
from typing import Any, cast

import pytest

from ontolint_profile import PLACEHOLDER_BASE, ProfileOptions, profile_files
from ontolint_profile.cli import main

PREFIXES = "@prefix e: <https://e.test/> .\n"
ONTOLOGY = "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n<https://e.test/C> a owl:Class .\n"
RELATIVE_TTL = PREFIXES + "<a> e:p <b#frag> , <#me> , <./c> .\n<a> a e:C .\n"
RELATIVE_XML = (
    '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:e="https://e.test/">'
    '<rdf:Description rdf:about="a"><e:p rdf:resource="images/"/></rdf:Description></rdf:RDF>'
)
ABSOLUTE_TTL = PREFIXES + "e:a e:p e:b .\ne:a a e:C .\n"


def _files(tmp_path: Path, data: str, name: str = "d.ttl") -> tuple[Path, Path]:
    onto = tmp_path / "o.ttl"
    onto.write_text(ONTOLOGY)
    path = tmp_path / name
    path.write_text(data)
    return onto, path


def test_the_placeholder_is_an_unresolvable_reserved_name() -> None:
    assert PLACEHOLDER_BASE.endswith("/")
    assert ".invalid" in PLACEHOLDER_BASE  # RFC 6761: can never name a real host


def test_the_profile_does_not_depend_on_the_working_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    onto, data = _files(tmp_path, RELATIVE_TTL)
    here, elsewhere = tmp_path / "here", tmp_path / "elsewhere" / "deeper"
    here.mkdir()
    elsewhere.mkdir(parents=True)
    results: list[Any] = []
    for cwd in (here, elsewhere):
        monkeypatch.chdir(cwd)
        results.append(profile_files(onto, data, observed_at=None)["terms"])
    assert results[0] == results[1]


@pytest.mark.parametrize(("name", "content"), [("d.ttl", RELATIVE_TTL), ("d.rdf", RELATIVE_XML)])
def test_no_local_path_ever_reaches_the_report(tmp_path: Path, name: str, content: str) -> None:
    onto, data = _files(tmp_path, content, name)
    text = json.dumps(profile_files(onto, data, options=ProfileOptions(identity=None)), default=str)
    assert "file://" not in text
    assert str(tmp_path) not in text.replace(str(onto), "").replace(
        str(data), ""
    )  # the input paths are the identifiers


@pytest.mark.parametrize(("name", "content", "expected"), [("d.ttl", RELATIVE_TTL, 4), ("d.rdf", RELATIVE_XML, 2)])
def test_relative_iris_are_counted_not_hidden(tmp_path: Path, name: str, content: str, expected: int) -> None:
    onto, data = _files(tmp_path, content, name)
    graph = profile_files(onto, data)["graph"]
    assert graph["relative_iri_count"] == expected  # a, b#frag, #me, c  /  a, images/


def test_absolute_data_has_no_relative_iris(tmp_path: Path) -> None:
    onto, data = _files(tmp_path, ABSOLUTE_TTL)
    assert profile_files(onto, data)["graph"]["relative_iri_count"] == 0


def test_context_says_which_base_was_used_and_whether_it_was_supplied(tmp_path: Path) -> None:
    onto, data = _files(tmp_path, RELATIVE_TTL)
    unsupplied = profile_files(onto, data)["context"]["dataset"]
    assert (unsupplied["base_iri"], unsupplied["base_iri_supplied"]) == (PLACEHOLDER_BASE, False)
    supplied = profile_files(onto, data, options=ProfileOptions(data_base_iri="https://w3.test/dir/"))["context"]
    assert (supplied["dataset"]["base_iri"], supplied["dataset"]["base_iri_supplied"]) == ("https://w3.test/dir/", True)


@pytest.mark.parametrize(("name", "content"), [("d.ttl", RELATIVE_TTL), ("d.rdf", RELATIVE_XML)])
def test_a_supplied_base_resolves_relative_references(tmp_path: Path, name: str, content: str) -> None:
    onto, data = _files(tmp_path, content, name)
    out = profile_files(onto, data, options=ProfileOptions(data_base_iri="https://w3.test/dir/"))
    namespaces: set[str] = {
        n["namespace"] for t in out["terms"] for n in cast("list[dict[str, str]]", t.get("object_namespaces") or [])
    }
    assert all(not ns.startswith(PLACEHOLDER_BASE) for ns in namespaces)
    assert any(ns.startswith("https://w3.test/dir/") for ns in namespaces)


def test_once_a_base_is_supplied_the_relative_count_is_unknowable_not_zero(tmp_path: Path) -> None:
    onto, data = _files(tmp_path, RELATIVE_TTL)
    out = profile_files(onto, data, options=ProfileOptions(data_base_iri="https://w3.test/dir/"))
    assert out["graph"]["relative_iri_count"] is None  # they were resolved before they could be counted


def test_the_base_applies_to_named_graph_files_too(tmp_path: Path) -> None:
    onto, data = _files(tmp_path, PREFIXES + "<g1> { <a> e:p <b> . }\n", "d.trig")
    out = profile_files(onto, data, options=ProfileOptions(data_base_iri="https://w3.test/dir/"))
    assert "https://w3.test/dir/g1" in out["provenance"]["graphs"]


def test_the_ontology_base_is_independent(tmp_path: Path) -> None:
    onto = tmp_path / "o.ttl"
    onto.write_text("@prefix owl: <http://www.w3.org/2002/07/owl#> .\n<C> a owl:Class .\n")
    data = tmp_path / "d.ttl"
    data.write_text(ABSOLUTE_TTL)
    out = profile_files(onto, data, options=ProfileOptions(ontology_base_iri="https://o.test/ns/"))
    assert "https://o.test/ns/C" in out["declared_classes"]
    assert out["context"]["ontology"]["base_iri"] == "https://o.test/ns/"


def test_cli_flags_and_validation(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    onto, data = _files(tmp_path, RELATIVE_TTL)
    base = ["population", "--ontology", str(onto), "--data", str(data)]
    assert main([*base, "--base-iri", "https://w3.test/dir/"]) == 0
    out: dict[str, Any] = json.loads(capsys.readouterr().out)
    assert out["context"]["dataset"]["base_iri"] == "https://w3.test/dir/"
    for bad in ("relative/path", "", "mailto:x@y.z"):
        assert main([*base, "--base-iri", bad]) == 2
        assert capsys.readouterr().err.startswith("error: ")


def test_text_report_tells_the_reader_what_to_do(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    onto, data = _files(tmp_path, RELATIVE_TTL)
    main(["population", "--ontology", str(onto), "--data", str(data), "--format", "text"])
    out = capsys.readouterr().out
    assert "relative IRIs: 4" in out
    assert "--base-iri" in out


def test_the_cwd_is_really_irrelevant_to_the_cli_too(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    onto, data = _files(tmp_path, RELATIVE_TTL)
    outputs: list[Any] = []
    previous = Path.cwd()
    try:
        for sub in ("a", "b/c"):
            (tmp_path / sub).mkdir(parents=True, exist_ok=True)
            os.chdir(tmp_path / sub)
            main(["population", "--ontology", str(onto), "--data", str(data), "--no-terms"])
            outputs.append(json.loads(capsys.readouterr().out)["graph"])
    finally:
        os.chdir(previous)
    assert outputs[0] == outputs[1]
