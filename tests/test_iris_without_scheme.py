"""N-Triples and N-Quads forbid an IRI without a scheme. rdflib accepts one with a colon, and it is counted (#235)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from rdflib import Graph, Literal, Namespace, URIRef

from ontolint_profile import ProfileOptions, profile_files, profile_files_as_profile, profile_population, text_report

E = Namespace("http://e.test/")
S, P, OBJ, G = (f"<http://e.test/{name}>" for name in "spog")
BAD = "path/to:thing"


def _profile(tmp_path: Path, text: str, suffix: str = "nq", **options: Any) -> dict[str, Any]:
    ontology, data = tmp_path / "o.ttl", tmp_path / f"d.{suffix}"
    ontology.write_text("", encoding="utf-8")
    data.write_text(text, encoding="utf-8")
    return profile_files(ontology, data, options=ProfileOptions(**options))


@pytest.mark.parametrize(
    "line",
    [
        f"<{BAD}> {P} {OBJ} .",
        f"{S} <{BAD}> {OBJ} .",
        f"{S} {P} <{BAD}> .",
        f'{S} {P} "x"^^<{BAD}> .',
    ],
)
@pytest.mark.parametrize("suffix", ["nt", "nq"])
def test_each_position_of_a_triple_is_counted(tmp_path: Path, line: str, suffix: str) -> None:
    graph = _profile(tmp_path, f"{S} {P} {OBJ} .\n{line}\n", suffix)["graph"]
    assert graph["iris_without_scheme"] == {"count": 1, "samples": [BAD]}
    assert graph["triples"] == 2  # kept as written


def test_a_graph_name_is_listed(tmp_path: Path) -> None:
    profile = _profile(
        tmp_path, f"{S} {P} {OBJ} {G} .\n{S} {P} {OBJ} <{BAD}> .\n{S} {P} {OBJ} _:b .\n{S} {P} {OBJ} .\n"
    )
    assert profile["provenance"]["graph_names_without_scheme"] == [BAD]
    assert profile["graph"]["iris_without_scheme"] == {"count": 0, "samples": []}


@pytest.mark.parametrize("iri", ["#a:b", "//host:80/x", "1a:b", "a_b:c", "é:b", "-a:b", "/a:b", "?q=a:b", "a%20b:c"])
def test_what_is_no_scheme(tmp_path: Path, iri: str) -> None:
    assert _profile(tmp_path, f"{S} {P} <{iri}> .")["graph"]["iris_without_scheme"]["samples"] == [iri]


@pytest.mark.parametrize(
    "iri", ["http://e.test/x", "urn:isbn:1", "mailto:a@e.test", "z39.50r://x", "a+b-c.1:x", "HTTP://x", "a:"]
)
def test_what_is_a_scheme(tmp_path: Path, iri: str) -> None:
    assert _profile(tmp_path, f"{S} {P} <{iri}> .")["graph"]["iris_without_scheme"] == {"count": 0, "samples": []}


def test_an_iri_is_counted_once_and_samples_are_capped(tmp_path: Path) -> None:
    lines = [f"<a/{i:02d}:x> {P} <a/{(i + 1) % 30:02d}:x> ." for i in range(30)]
    found = _profile(tmp_path, "\n".join(lines))["graph"]["iris_without_scheme"]
    assert found == {"count": 30, "samples": [f"a/{i:02d}:x" for i in range(20)]}


def test_each_named_graph_has_its_own_count(tmp_path: Path) -> None:
    profile = _profile(tmp_path, f"{S} {P} <{BAD}> {G} .\n{S} {P} {OBJ} <http://e.test/h> .")
    graphs = profile["provenance"]["graphs"]
    counts = {name: entry["profile"]["graph"]["iris_without_scheme"]["count"] for name, entry in graphs.items()}
    assert counts == {"http://e.test/g": 1, "http://e.test/h": 0}


def test_a_relative_iri_that_was_resolved_is_not_counted(tmp_path: Path) -> None:
    graph = _profile(tmp_path, f"{S} {P} <thing> .", "ttl")["graph"]
    assert (graph["iris_without_scheme"]["count"], graph["relative_iri_count"]) == (0, 1)


def test_an_excluded_predicate_is_out_of_scope(tmp_path: Path) -> None:
    text = f"{S} {P} <{BAD}> ."
    profile = _profile(tmp_path, text, excluded_predicates=frozenset({"http://e.test/p"}))
    assert profile["graph"]["iris_without_scheme"]["count"] == 0


def test_a_graph_of_the_caller_is_counted_too() -> None:
    data = Graph()
    data.add((URIRef("no-colon"), E.p, Literal("x", datatype=URIRef("type"))))
    assert profile_population(Graph(), data).graph["iris_without_scheme"] == {
        "count": 2,
        "samples": ["no-colon", "type"],
    }


def test_the_text_report_names_one(tmp_path: Path) -> None:
    ontology, data = tmp_path / "o.ttl", tmp_path / "d.nt"
    ontology.write_text("", encoding="utf-8")
    for iri, expected in ((BAD, [f"IRIs without a scheme: 1, kept as written, for example <{BAD}>"]), ("a:b", [])):
        data.write_text(f"{S} {P} <{iri}> .", encoding="utf-8")
        report = text_report(profile_files_as_profile(ontology, data))
        assert [line for line in report.splitlines() if "scheme" in line] == expected
