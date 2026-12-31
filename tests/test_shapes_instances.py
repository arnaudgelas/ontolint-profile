"""Being an instance follows ``rdfs:subClassOf`` over any number of steps in a shapes graph (#184, #219), and the
parameters a component or function declares are not shapes that validate data (#185)."""

from __future__ import annotations

from typing import Any

import pytest
from rdflib import Graph, URIRef

from ontolint_profile.shapes import profile_shapes, properties_by_target_class

EX = "http://example.org/"
PREFIXES = f"""@prefix ex: <{EX}> . @prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> . @prefix owl: <http://www.w3.org/2002/07/owl#> .
"""
# one, two and three steps below the class that SHACL names, and a cycle on the way
CHAINS = {
    "direct": "",
    "one step": "ex:T rdfs:subClassOf {top} .",
    "two steps": "ex:T rdfs:subClassOf ex:M . ex:M rdfs:subClassOf {top} .",
    "three steps": "ex:T rdfs:subClassOf ex:M . ex:M rdfs:subClassOf ex:N . ex:N rdfs:subClassOf {top} .",
    "cycle": "ex:T rdfs:subClassOf ex:M . ex:M rdfs:subClassOf ex:T , {top} .",
}


def _graph(text: str) -> Graph:
    return Graph().parse(data=PREFIXES + text, format="turtle")


def _profile(shapes: str, data: str = "ex:a a ex:C .") -> dict[str, Any]:
    return profile_shapes(_graph(data), _graph(shapes))


def _typed(chain: str, top: str) -> tuple[str, str]:
    """The type to give a node so that it is an instance of ``top`` over ``chain``, and the triples that make it so."""
    return (top if chain == "direct" else "ex:T"), CHAINS[chain].format(top=top)


@pytest.mark.parametrize("top", ["rdfs:Class", "owl:Class"])
@pytest.mark.parametrize("chain", CHAINS)
def test_an_implicit_class_target_is_found_over_any_number_of_steps(chain: str, top: str) -> None:
    kind, triples = _typed(chain, top)
    report = _profile(f"{triples} ex:C a {kind} , sh:NodeShape ; sh:class ex:D .")
    shape, graph = report["shapes"][EX + "C"], report["graph"]
    assert shape["target_node_count"] == 1
    assert shape["status"] == "observed_invalid"
    assert (graph["violating_node_count"], graph["conforming_node_count"]) == (1, 0)
    assert graph["violation_result_count"] == 1


@pytest.mark.parametrize("chain", CHAINS)
def test_the_properties_of_a_class_are_found_over_any_number_of_steps(chain: str) -> None:
    kind, triples = _typed(chain, "rdfs:Class")
    shapes = _graph(f"{triples} ex:C a {kind} , sh:NodeShape ; sh:property [ sh:path ex:p ; sh:minCount 1 ] .")
    assert properties_by_target_class(shapes) == {URIRef(EX + "C"): {URIRef(EX + "p")}}


@pytest.mark.parametrize("chain", CHAINS)
@pytest.mark.parametrize("validator", ["sh:validator", "sh:nodeValidator"])
def test_a_custom_component_is_run_over_any_number_of_steps(validator: str, chain: str) -> None:
    kind, triples = _typed(chain, "sh:ConstraintComponent")
    query = (
        'a sh:SPARQLAskValidator ; sh:ask "ASK { FILTER($value > $max) }"'
        if validator == "sh:validator"
        else 'a sh:SPARQLSelectValidator ; sh:select "SELECT $this WHERE { FILTER($this <= $max) }"'
    )
    report = _profile(
        f"""{triples} ex:K a {kind} ; sh:parameter [ sh:path ex:max ] ; {validator} [ {query} ] .
        ex:S a sh:NodeShape ; sh:targetNode 3 , 7 ; ex:max 5 ."""
    )
    assert (report["graph"]["violating_node_count"], report["graph"]["conforming_node_count"]) == (1, 1)


@pytest.mark.parametrize("chain", CHAINS)
@pytest.mark.parametrize("kind_of_shape", ["sh:NodeShape", "sh:PropertyShape"])
def test_a_shape_typed_through_a_subclass_is_validated(kind_of_shape: str, chain: str) -> None:
    kind, triples = _typed(chain, kind_of_shape)
    path = "sh:path ex:p ; sh:minCount 1" if kind_of_shape == "sh:PropertyShape" else "sh:class ex:D"
    report = _profile(f"{triples} ex:C a {kind} , rdfs:Class ; {path} .")
    assert (report["graph"]["violating_node_count"], report["graph"]["conforming_node_count"]) == (1, 0)


def test_a_subclass_stated_in_the_data_does_not_make_a_class_of_a_shape() -> None:
    # SHACL types are read from the shapes graph
    report = _profile(
        "ex:C a ex:T , sh:NodeShape ; sh:class ex:D .",
        "ex:a a ex:C . ex:T rdfs:subClassOf rdfs:Class .",
    )
    assert report["shapes"][EX + "C"]["status"] == "not_observed"
    assert report["graph"]["violation_result_count"] == 0


def test_the_shapes_graph_and_the_ids_of_blank_shapes_do_not_change() -> None:
    text = "ex:C a rdfs:Class , {kind} ; sh:property [ a {inner} ; sh:path ex:p ; sh:minCount 1 ] ."
    deep = "ex:T rdfs:subClassOf ex:M . ex:M rdfs:subClassOf sh:PropertyShape . "
    shapes = _graph(deep + text.format(kind="sh:NodeShape", inner="ex:T"))
    before = set(shapes)
    ids = set(profile_shapes(_graph("ex:a a ex:C ."), shapes)["shapes"])
    assert set(shapes) == before
    without = _graph(text.format(kind="sh:NodeShape", inner="ex:T"))  # the same blank node, its type unexplained
    assert ids == set(profile_shapes(_graph("ex:a a ex:C ."), without)["shapes"])


COMPONENT = """ex:K a sh:ConstraintComponent ; sh:parameter {parameter} ;
    sh:nodeValidator [ a sh:SPARQLSelectValidator ; sh:select "SELECT $this WHERE {{ }}" ] .
ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:class ex:C .
"""


@pytest.mark.parametrize(
    "parameter",
    [
        "[ sh:path ex:max ]",
        "[ a sh:Parameter ; sh:path ex:max ; sh:datatype ex:D ] , [ sh:path ex:flag ; sh:optional true ]",
        "[ sh:path ex:max ] , [ sh:path ex:min ]",
        "[ sh:path ex:max ; sh:or ( [ sh:datatype ex:D ] [ sh:class ex:E ; sh:not [ sh:class ex:F ] ] ) ]",
        "[ sh:path ex:max ; sh:minCout 1 ]",
        "ex:max-parameter . ex:max-parameter sh:path ex:max . ex:K rdfs:label 'k'",
    ],
)
def test_a_declared_parameter_is_not_a_shape(parameter: str) -> None:
    graph = _profile(COMPONENT.format(parameter=parameter))["graph"]
    assert (graph["shape_count"], graph["node_shape_count"], graph["property_shape_count"]) == (1, 1, 0)
    assert graph["shapes_without_targets"] == []
    assert graph["shape_coverage_rate"] == 1.0
    assert graph["skipped_constraints"] == []
    assert graph["conforming_node_count"] == 1


def test_the_parameter_of_a_function_is_not_a_shape() -> None:
    graph = _profile(
        """ex:f a sh:SPARQLFunction ; sh:parameter [ sh:path ex:x ] ; sh:returnType ex:D ; sh:select "SELECT 1 {}" .
        ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:class ex:C ."""
    )["graph"]
    assert graph["shape_count"] == 1


@pytest.mark.parametrize(
    "use",
    [
        "ex:P sh:targetClass ex:C .",
        "ex:S sh:property ex:P .",
        "ex:S sh:and ( ex:P ) .",
    ],
)
def test_a_parameter_that_is_also_used_as_a_shape_stays_one(use: str) -> None:
    text = COMPONENT.format(parameter="ex:P") + f"ex:P sh:path ex:p ; sh:minCount 1 . {use}"
    report = _profile(text)
    assert EX + "P" in report["shapes"]
    assert report["graph"]["violating_node_count"] == 1


def test_a_shape_that_only_a_parameter_refers_to_stays_when_it_is_declared_as_one() -> None:
    text = (
        COMPONENT.format(parameter="[ sh:path ex:max ; sh:node ex:Limit ]")
        + "ex:Limit a sh:NodeShape ; sh:class ex:D ."
    )
    assert set(_profile(text)["shapes"]) == {EX + "S", EX + "Limit"}


DEEP = "ex:T rdfs:subClassOf ex:M . ex:M rdfs:subClassOf {top} . "
VALID = "ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:class ex:D . "


@pytest.mark.parametrize(
    "unused",
    [
        DEEP.format(top="sh:ConstraintComponent") + "ex:X a ex:T .",  # no parameter
        DEEP.format(top="sh:PropertyShape") + "ex:X a ex:T .",  # no path
        DEEP.format(top="sh:PropertyShape") + "ex:X a ex:T ; sh:path ex:p , ex:q .",
        DEEP.format(top="sh:NodeShape") + "ex:X a ex:T ; sh:path ex:p .",
        # shacl.ttl says so of sh:Parameter
        "sh:Parameter rdfs:subClassOf sh:PropertyShape . ex:f a sh:SPARQLFunction ; sh:parameter [ a sh:Parameter ] .",
    ],
)
def test_an_ill_formed_node_that_nothing_uses_costs_no_verdict(unused: str) -> None:
    # pyshacl refuses the whole shapes graph for such a node once its type is stated
    report = _profile(VALID + unused)
    assert "error" not in report
    assert report["shapes"][EX + "S"]["violating_node_count"] == 1
