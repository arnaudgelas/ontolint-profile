"""A query that reads ``$shapesGraph`` costs the shape that uses it its verdict, not the whole validation (#192)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from rdflib import Graph

from ontolint_profile import ProfileOptions, profile_files
from ontolint_profile.shapes import profile_shapes

EX = "http://example.org/"
PREFIXES = f"@prefix ex: <{EX}> . @prefix sh: <http://www.w3.org/ns/shacl#> .\n"
OTHER = "ex:T a sh:NodeShape ; sh:targetNode ex:b , ex:c ; sh:class ex:D ."
DATA = "ex:a a ex:C . ex:b a ex:C . ex:c a ex:D ."


def _profile(shapes: str) -> dict[str, Any]:
    return profile_shapes(
        Graph().parse(data=PREFIXES + DATA, format="turtle"), Graph().parse(data=PREFIXES + shapes, format="turtle")
    )


def _constraint(query: str) -> str:
    return f'ex:S a sh:NodeShape ; sh:targetNode ex:a ; sh:sparql [ sh:select """{query}""" ] .'


def _component(role: str, kind: str, query: str) -> str:
    predicate = "sh:ask" if kind == "Ask" else "sh:select"
    return f"""ex:K a sh:ConstraintComponent ; sh:parameter [ sh:path ex:max ] ;
        {role} [ a sh:SPARQL{kind}Validator ; {predicate} \"\"\"{query}\"\"\" ] .
    ex:S a sh:NodeShape ; sh:targetNode ex:a ; ex:max 1 ."""


READS = {
    "select": _constraint("SELECT $this WHERE { GRAPH $shapesGraph { ?s ?p ?o } }"),
    "question mark": _constraint("SELECT $this WHERE { GRAPH ?shapesGraph { ?s ?p ?o } }"),
    "in a filter": _constraint("SELECT $this WHERE { FILTER(bound($shapesGraph)) }"),
    "after a comma": _constraint("SELECT $this WHERE { FILTER(sameTerm($this,$shapesGraph)) }"),
    "after an operator": _constraint("SELECT $this WHERE { FILTER($this!=$shapesGraph) }"),
    "negated": _constraint("SELECT $this WHERE { FILTER(!?shapesGraph) }"),
    "in a comment": _constraint("SELECT $this WHERE { # not $shapesGraph\n }"),  # pyshacl refuses this one too
    "ask": _component("sh:validator", "Ask", "ASK { GRAPH $shapesGraph { ?s ?p ?o } }"),
    "select validator": _component(
        "sh:nodeValidator", "Select", "SELECT $this WHERE { GRAPH $shapesGraph { ?s ?p ?o } }"
    ),
}


@pytest.mark.parametrize("shapes", READS.values(), ids=READS)
def test_only_the_shape_that_reads_the_shapes_graph_loses_its_verdict(shapes: str) -> None:
    report = _profile(f"{shapes} {OTHER}")
    assert "error" not in report
    graph = report["graph"]
    assert report["shapes"][EX + "S"]["status"] == "not_evaluable"
    assert report["shapes"][EX + "T"]["status"] == "observed_invalid"
    assert graph["skipped_constraints"] == [{"shape": EX + "S", "construct": "sparql_shapes_graph"}]
    assert (graph["conforming_node_count"], graph["violating_node_count"], graph["unevaluated_node_count"]) == (1, 1, 1)
    assert graph["unevaluated_by_construct"] == {"sparql_shapes_graph": 1}
    assert graph["violation_result_count"] == 1


@pytest.mark.parametrize("shapes", READS.values(), ids=READS)
def test_a_finding_of_another_constraint_of_the_shape_stays(shapes: str) -> None:
    report = _profile(f"{shapes} ex:S sh:class ex:D .")
    assert report["graph"]["violating_node_count"] == 1
    assert {v["component"] for v in report["violations"]} == {"ClassConstraintComponent"}


def test_a_shape_that_negates_it_loses_its_verdict_too() -> None:
    report = _profile(f"{READS['select']} ex:N a sh:NodeShape ; sh:targetNode ex:b ; sh:not ex:S .")
    assert "error" not in report
    assert (report["graph"]["conforming_node_count"], report["graph"]["unevaluated_node_count"]) == (0, 2)


@pytest.mark.parametrize("where", ["ex:S sh:deactivated true .", ""])
def test_a_deactivated_shape_or_constraint_costs_nothing(where: str) -> None:
    shapes = READS["select"] if where else READS["select"].replace("[ sh:select", "[ sh:deactivated true ; sh:select")
    report = _profile(f"{shapes} {where} {OTHER}")
    assert "error" not in report
    assert report["graph"]["skipped_constraints"] == []
    assert report["graph"]["unevaluated_node_count"] == 0


def test_a_component_no_shape_uses_costs_nothing() -> None:
    report = _profile(READS["ask"].replace("ex:max 1", "sh:class ex:C") + OTHER)
    assert "error" not in report
    assert report["graph"]["skipped_constraints"] == []


def test_two_validators_that_differ_only_in_reading_it_are_still_a_choice() -> None:
    more = 'ex:K sh:validator [ a sh:SPARQLAskValidator ; sh:ask "ASK { }" ] .'
    report = _profile(f"{READS['ask']} {more} {OTHER}")
    assert "error" not in report
    assert report["shapes"][EX + "S"]["status"] == "not_evaluable"


def test_the_shapes_graph_of_the_caller_is_not_changed() -> None:
    shapes = Graph().parse(data=PREFIXES + READS["select"], format="turtle")
    before = set(shapes)
    profile_shapes(Graph(), shapes)
    assert set(shapes) == before


def test_an_ill_formed_query_still_fails_the_validation() -> None:
    # SHACL 1.0, section 5.2.1: MINUS makes the shapes graph ill-formed
    report = _profile(_constraint("SELECT $this WHERE { MINUS { ?s ?p ?o } }"))
    assert report["error"].startswith("shacl_validation_failed")


def test_a_variable_that_pyshacl_takes_for_it_does_not_fail_the_validation() -> None:
    report = _profile(_constraint("SELECT $this WHERE { $this a ?shapesGraphs }"))
    assert "error" not in report
    assert [entry["construct"] for entry in report["graph"]["skipped_constraints"]] == ["sparql_shapes_graph"]


def test_the_text_report_says_that_results_can_be_withheld(tmp_path: Path) -> None:
    data, shapes = tmp_path / "d.ttl", tmp_path / "s.ttl"
    data.write_text(PREFIXES + DATA, encoding="utf-8")
    shapes.write_text(PREFIXES + READS["select"], encoding="utf-8")
    text = profile_files(data, data, format="text", options=ProfileOptions(shapes_path=shapes))
    assert "results can be withheld for 1" in text
