"""Which shapes a result counts for: SHACL's focus nodes, followed through ``sh:property`` (issue #71)."""

import random
import sys
from typing import Any

import pytest
from rdflib import Graph, URIRef
from rdflib.term import Node

from ontolint_profile.shapes import _cyclic, profile_shapes  # pyright: ignore[reportPrivateUsage]

_PREFIXES = """
@prefix ex: <https://example.test/> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
"""
_EX = "https://example.test/"


def ttl(body: str) -> Graph:
    g = Graph()
    g.parse(data=_PREFIXES + body, format="turtle")
    return g


def run(shapes: str, data: str, ontology: str = "") -> dict[str, Any]:
    return profile_shapes(ttl(data), ttl(shapes), ontology=ttl(ontology))


def numbers(block: dict[str, Any]) -> tuple[Any, ...]:
    """(targets, results, violating nodes)."""
    return (block["target_node_count"], block["violation_result_count"], block["violating_node_count"])


def shape(report: dict[str, Any], name: str) -> dict[str, Any]:
    return report["shapes"][_EX + name]


_SHARED = """
ex:A sh:targetClass ex:C ; sh:property ex:P .
ex:B sh:targetClass ex:D ; sh:property ex:P .
ex:P sh:path ex:p ; sh:minCount 1 .
"""


def test_a_shared_property_shape_fails_only_the_node_shape_whose_target_fails() -> None:
    r = run(_SHARED, "ex:a a ex:C . ex:b a ex:D ; ex:p 1 .")
    assert (shape(r, "A")["status"], numbers(shape(r, "A"))) == ("observed_invalid", (1, 1, 1))
    assert (shape(r, "B")["status"], numbers(shape(r, "B"))) == ("observed_valid", (1, 0, 0))
    assert shape(r, "B")["severity_distribution"] == {"Info": 0, "Violation": 0, "Warning": 0}
    assert shape(r, "B")["missing_property_node_count"] == 0
    assert numbers(shape(r, "P")) == (2, 1, 1)
    assert numbers(r["graph"]) == (2, 1, 1)


def test_a_node_targeted_by_both_counts_one_result_for_each() -> None:
    # pyshacl evaluates ex:P once per node shape, so the report holds two copies of the result
    r = run(_SHARED, "ex:a a ex:C, ex:D .")
    assert numbers(shape(r, "A")) == (1, 1, 1)
    assert numbers(shape(r, "B")) == (1, 1, 1)
    assert numbers(shape(r, "P")) == (1, 2, 1)
    assert numbers(r["graph"]) == (1, 2, 1)


_DEEP = """
ex:Order sh:targetClass ex:Order ; sh:property ex:Lines .
ex:Invoice sh:targetClass ex:Invoice ; sh:property ex:Lines .
ex:Lines sh:path ex:line ; sh:property ex:Sku .
ex:Sku sh:path ex:sku ; sh:minCount 1 .
"""


def test_a_failing_value_node_fails_the_target_that_leads_to_it() -> None:
    data = (
        "ex:o1 a ex:Order ; ex:line ex:l1, ex:l2 . ex:o2 a ex:Order ; ex:line ex:l3 . ex:l1 ex:sku 1 . ex:l3 ex:sku 2 ."
    )
    r = run(_DEEP, data + " ex:i a ex:Invoice ; ex:line ex:l3 .")
    assert numbers(shape(r, "Order")) == (2, 1, 1)
    assert (shape(r, "Order")["missing_property_node_count"], shape(r, "Order")["violation_rate"]) == (1, 0.5)
    assert (shape(r, "Invoice")["status"], numbers(shape(r, "Invoice"))) == ("observed_valid", (1, 0, 0))
    assert numbers(shape(r, "Lines")) == (3, 1, 1)  # focus nodes: the two orders and the invoice
    assert numbers(shape(r, "Sku")) == (3, 1, 1)  # focus nodes: the three lines, not the orders
    # graph-level nodes stay the declared targets: ex:l2 is not one, ex:o1 fails through it
    assert numbers(r["graph"]) == (3, 1, 1)
    assert r["graph"]["conforming_node_count"] == 2
    assert (r["graph"]["missing_property_node_count"], r["graph"]["missing_property_rate"]) == (1, 1 / 3)


def test_each_evaluation_of_a_shared_value_counts_once_per_ancestor() -> None:
    # one bad line under two orders and one invoice: three copies in the report
    r = run(
        _DEEP, "ex:o1 a ex:Order ; ex:line ex:l . ex:o2 a ex:Order ; ex:line ex:l . ex:i a ex:Invoice ; ex:line ex:l ."
    )
    assert numbers(shape(r, "Order")) == (2, 2, 2)
    assert numbers(shape(r, "Invoice")) == (1, 1, 1)
    assert numbers(shape(r, "Sku")) == (1, 3, 1)
    assert numbers(r["graph"]) == (3, 3, 3)


@pytest.mark.parametrize(
    ("path", "data"),
    [
        ("ex:next", "ex:a ex:next ex:v ."),
        ("[ sh:inversePath ex:next ]", "ex:v ex:next ex:a ."),
        ("( ex:next ex:next )", "ex:a ex:next ex:m . ex:m ex:next ex:v ."),
        ("[ sh:alternativePath ( ex:next ex:other ) ]", "ex:a ex:other ex:v ."),
        ("[ sh:zeroOrMorePath ex:next ]", "ex:a ex:next ex:v . ex:a ex:ok 1 ."),
        ("[ sh:oneOrMorePath ex:next ]", "ex:a ex:next ex:v ."),
        ("[ sh:zeroOrOnePath ex:next ]", "ex:a ex:next ex:v ; ex:ok 1 ."),
    ],
)
def test_value_nodes_follow_every_kind_of_path(path: str, data: str) -> None:
    r = run(
        f"ex:A sh:targetNode ex:a ; sh:property ex:Step . ex:B sh:targetNode ex:b ; sh:property ex:Step . "
        f"ex:Step sh:path {path} ; sh:property ex:Has . ex:Has sh:path ex:ok ; sh:minCount 1 .",
        data + " ex:b ex:ok 1 .",  # some paths lead back to the focus node itself
    )
    assert numbers(shape(r, "A")) == (1, 1, 1)
    assert shape(r, "B")["status"] == "observed_valid"
    assert numbers(r["graph"]) == (2, 1, 1)


def test_a_property_shape_with_its_own_target_does_not_pass_its_results_up() -> None:
    r = run(
        "ex:A sh:targetNode ex:a ; sh:property ex:P . ex:P sh:targetNode ex:own ; sh:path ex:p ; sh:minCount 1 .",
        "ex:a ex:p 1 . ex:own ex:q 1 .",
    )
    assert (shape(r, "A")["status"], numbers(shape(r, "A"))) == ("observed_valid", (1, 0, 0))
    assert numbers(shape(r, "P")) == (2, 1, 1)
    assert numbers(r["graph"]) == (2, 1, 1)


def test_an_anonymous_shared_property_shape() -> None:
    r = run(
        "ex:A sh:targetNode ex:a ; sh:property _:p . ex:B sh:targetNode ex:b ; sh:property _:p . "
        "_:p sh:path ex:p ; sh:minCount 1 .",
        "ex:b ex:p 1 .",
    )
    assert numbers(shape(r, "A")) == (1, 1, 1)
    assert numbers(shape(r, "B")) == (1, 0, 0)


@pytest.mark.parametrize(
    "reference",
    ["sh:node ex:N", "sh:and ( ex:N )", "sh:or ( ex:N )", "sh:xone ( ex:N )", "sh:not ex:N",
     "sh:property [ sh:path ex:self ; sh:qualifiedValueShape ex:N ; sh:qualifiedMinCount 1 ]"],
)  # fmt: skip
def test_a_shape_reached_by_reference_takes_no_results_from_another_shapes_route(reference: str) -> None:
    r = run(
        f"ex:N sh:property ex:P . ex:User sh:targetNode ex:u ; {reference} . "
        "ex:Other sh:targetNode ex:o ; sh:property ex:P . ex:P sh:path ex:p ; sh:minCount 1 .",
        "ex:u ex:p 1 ; ex:self ex:u . ex:o ex:q 1 .",
    )
    assert shape(r, "N")["status"] == "not_applicable"
    assert shape(r, "N")["violation_result_count"] == 0
    assert numbers(shape(r, "Other")) == (1, 1, 1)
    # sh:not is the one reference that fails here, on the referencing shape itself
    assert shape(r, "User")["violation_result_count"] == (1 if reference == "sh:not ex:N" else 0)


def test_two_constraints_that_report_alike_are_both_counted() -> None:
    r = run(
        "ex:A sh:targetNode ex:a ; sh:property ex:P . ex:B sh:targetNode ex:a ; sh:property ex:P . "
        'ex:P sh:path ex:p ; sh:class ex:K, ex:L ; sh:message "no" .',
        "ex:a ex:p ex:v .",
    )
    assert shape(r, "A")["violation_result_count"] == 2
    assert shape(r, "B")["violation_result_count"] == 2
    assert shape(r, "P")["violation_result_count"] == 4
    assert r["graph"]["violation_result_count"] == 4


def test_a_deactivated_property_shape_hands_nothing_down() -> None:
    r = run(
        "ex:A sh:targetNode ex:a ; sh:property ex:Mid . ex:Mid sh:path ex:p ; sh:deactivated true ; "
        "sh:property ex:Leaf . ex:Leaf sh:path ex:q ; sh:minCount 1 .",
        "ex:a ex:p ex:v .",
    )
    assert shape(r, "A")["status"] == "observed_valid"
    assert shape(r, "Leaf")["status"] == "excluded_by_scope"
    assert numbers(r["graph"]) == (1, 0, 0)


@pytest.mark.filterwarnings("ignore::pyshacl.errors.ShapeRecursionWarning")
def test_a_recursive_shape_keeps_the_results_it_finds() -> None:
    # SHACL leaves recursive shapes undefined; a failure pyshacl finds deep in the chain must not be lost
    r = run(
        "ex:A sh:targetNode ex:a ; sh:property ex:Next . "
        "ex:Next sh:path ex:next ; sh:property ex:Next, ex:Has . ex:Has sh:path ex:ok ; sh:minCount 1 .",
        "ex:a ex:ok 1 ; ex:next ex:b . ex:b ex:ok 1 ; ex:next ex:c .",
    )
    assert "error" not in r
    # not checked in full, so no per-shape node numbers (#75); the result is still attributed to the shape that led
    # there, and the node it condemns counts as violating
    assert (shape(r, "A")["status"], shape(r, "A")["violation_result_count"]) == ("not_evaluable", 1)
    assert numbers(r["graph"]) == (1, 1, 1)
    assert r["graph"]["unevaluated_node_count"] == 0


def test_value_nodes_come_from_the_graph_pyshacl_validates() -> None:
    # pyshacl adds the ontology's axioms to the data: ex:K is a value of the path although the data never says so
    r = run(
        "ex:A sh:targetNode ex:a ; sh:property ex:Type . ex:B sh:targetNode ex:b ; sh:property ex:Type . "
        "ex:Type sh:path ( ex:kind <http://www.w3.org/2000/01/rdf-schema#subClassOf> ) ; sh:property ex:Has . "
        "ex:Has sh:path ex:ok ; sh:minCount 1 .",
        "ex:a ex:kind ex:K . ex:b ex:q 1 .",
        "ex:K a owl:Class ; <http://www.w3.org/2000/01/rdf-schema#subClassOf> ex:Top . ex:Top a owl:Class .",
    )
    assert numbers(shape(r, "A")) == (1, 1, 1)
    assert numbers(shape(r, "Has")) == (1, 1, 1)
    assert shape(r, "B")["status"] == "observed_valid"


def test_a_result_on_a_node_typed_only_by_the_ontology_is_not_lost() -> None:
    # pyshacl also targets the ontology's named individuals; the reported targets are those of the data
    r = run(
        "ex:A sh:targetClass ex:K ; sh:property ex:P . ex:P sh:path ex:p ; sh:minCount 1 .",
        "ex:a a ex:K ; ex:p 1 .",
        "ex:x a owl:NamedIndividual, ex:K .",
    )
    assert (shape(r, "A")["status"], numbers(shape(r, "A"))) == ("observed_invalid", (1, 1, 0))
    assert numbers(r["graph"]) == (1, 1, 0)


def test_a_target_typed_only_by_the_ontology_fails_the_shapes_that_select_it() -> None:
    # ex:x is an ex:C in the data and an ex:D only in the ontology: both node shapes validate it
    r = run(
        "ex:A sh:targetClass ex:C ; sh:property ex:P . ex:B sh:targetClass ex:D ; sh:property ex:P . "
        "ex:P sh:path ex:p ; sh:minCount 1 .",
        "ex:x a ex:C . ex:ok a ex:D ; ex:p 1 .",
        "ex:x a owl:NamedIndividual, ex:D .",
    )
    assert (shape(r, "A")["status"], numbers(shape(r, "A"))) == ("observed_invalid", (1, 1, 1))
    # ex:x is not one of ex:B's targets in the data, so it is not among its violating nodes; the result still counts
    assert (shape(r, "B")["status"], numbers(shape(r, "B"))) == ("observed_invalid", (1, 1, 0))


def test_an_ontology_blank_node_keeps_one_identity_between_validation_and_attribution() -> None:
    r = run(
        "ex:S sh:targetClass ex:O ; sh:property [ sh:path ex:line ; sh:property [ sh:path ex:sku ; sh:minCount 1 ] ] .",
        "ex:a a ex:O .",
        "ex:a a owl:NamedIndividual ; ex:line [ a owl:Class ] .",
    )
    assert numbers(shape(r, "S")) == (1, 1, 1)
    assert numbers(r["graph"]) == (1, 1, 1)


_RECURSIVE = "ex:R sh:targetClass ex:Z ; sh:property ex:Q . ex:Q sh:path ex:n ; sh:property ex:Q . "


@pytest.mark.parametrize("data", ["ex:x a ex:C .", "ex:x a ex:C . ex:z a ex:Z ; ex:n ex:z2 ."])
def test_a_recursive_shape_elsewhere_does_not_change_how_results_are_split(data: str) -> None:
    r = run(
        _RECURSIVE + "ex:A sh:targetClass ex:C ; sh:property ex:P . ex:B sh:targetClass ex:C ; sh:property ex:P . "
        "ex:P sh:path ex:p ; sh:minCount 1 .",
        data,
    )
    assert numbers(shape(r, "A")) == (1, 1, 1)
    assert numbers(shape(r, "B")) == (1, 1, 1)


@pytest.mark.filterwarnings("ignore::pyshacl.errors.ShapeRecursionWarning")
def test_a_recursive_branch_leaves_the_other_property_shapes_exact() -> None:
    r = run(
        "ex:A sh:targetNode ex:x ; sh:property ex:P, ex:Q . ex:B sh:targetNode ex:x ; sh:property ex:P . "
        "ex:P sh:path ex:p ; sh:minCount 1 . ex:Q sh:path ex:n ; sh:property ex:Q .",
        "ex:x ex:n ex:y . ex:y ex:n ex:x .",
    )
    # ex:A has a recursive property shape, so it has no node verdict (#75); its one result is still counted once
    assert (shape(r, "A")["status"], shape(r, "A")["violation_result_count"]) == ("not_evaluable", 1)
    assert numbers(shape(r, "B")) == (1, 1, 1)


def _walk_nowhere(*_args: object) -> dict[object, object]:
    """``_Routes.walk`` as if it reached no focus node."""
    return {}


def test_a_result_that_cannot_be_traced_is_put_on_every_shape_above_it(monkeypatch: pytest.MonkeyPatch) -> None:
    # defence in depth: were the walk ever to disagree with pyshacl, nothing may read as valid
    monkeypatch.setattr("ontolint_profile.shapes._Routes.walk", _walk_nowhere)
    r = run(_SHARED, "ex:a a ex:C . ex:b a ex:D ; ex:p 1 .")
    assert (shape(r, "A")["status"], shape(r, "B")["status"]) == ("observed_invalid", "observed_invalid")
    assert numbers(r["graph"]) == (2, 1, 1)


@pytest.mark.filterwarnings("ignore::pyshacl.errors.ShapeRecursionWarning")
def test_focus_nodes_of_mutually_recursive_shapes_do_not_depend_on_visiting_order() -> None:
    # a walk that remembered what it found for one shape while looking for another gave counts that changed per run
    r = run(
        "ex:S sh:targetNode ex:a ; sh:property ex:A . ex:A sh:path ex:p ; sh:property ex:B . "
        "ex:B sh:path ex:q ; sh:property ex:A .",
        "ex:a ex:p ex:b . ex:b ex:q ex:c . ex:c ex:p ex:d . ex:d ex:q ex:e .",
    )
    assert shape(r, "A")["target_node_count"] == 3  # a, c, e
    assert shape(r, "B")["target_node_count"] == 2  # b, d


@pytest.mark.filterwarnings("ignore::pyshacl.errors.ShapeRecursionWarning")
def test_a_shape_that_is_its_own_property_shape_counts_the_nodes_it_hands_itself() -> None:
    # its results are on those nodes: left out of its focus nodes, it read invalid with no violating node
    r = run(
        "ex:S sh:targetNode ex:a ; sh:property ex:P . ex:P sh:path ex:p ; sh:property ex:P, ex:M . "
        "ex:M sh:path ex:ok ; sh:minCount 1 .",
        "ex:a ex:p ex:b ; ex:ok 1 . ex:b ex:p ex:c .",
    )
    assert numbers(shape(r, "P")) == (3, 2, None)  # a, b, c; b and c lack ex:ok; recursive, so not evaluable


def test_the_shapes_on_a_cycle_are_those_that_reach_themselves() -> None:
    rng = random.Random(0)  # noqa: S311 - reproducible graphs, not secrets
    for _ in range(500):
        nodes: list[Node] = [URIRef(f"{_EX}{n}") for n in range(rng.randint(1, 8))]
        graph = {n: [c for c in nodes if rng.random() < 0.2] for n in nodes}
        expected: set[Node] = set()
        for start in nodes:
            seen: set[Node] = set()
            todo = list(graph[start])
            while todo:
                node = todo.pop()
                if node not in seen:
                    seen.add(node)
                    todo.extend(graph[node])
            if start in seen:
                expected.add(start)
        assert _cyclic(graph) == expected


def test_a_cycle_longer_than_the_recursion_limit_is_found() -> None:
    nodes: list[Node] = [URIRef(f"{_EX}{n}") for n in range(sys.getrecursionlimit() * 2)]
    assert _cyclic({n: [nodes[(i + 1) % len(nodes)]] for i, n in enumerate(nodes)}) == set(nodes)
