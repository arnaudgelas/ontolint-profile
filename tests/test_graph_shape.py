"""Metric family 1: scale and graph shape."""

import pytest
from rdflib import RDF, BNode, Graph, Literal, URIRef
from rdflib.namespace import XSD

from ontolint_profile import profile_population
from tests.conftest import EX, graph

EMPTY = Graph()


def _shape(data: Graph) -> dict:
    return profile_population(EMPTY, data).as_dict()["graph"]


def test_object_kinds_are_partitioned_and_sum_to_triples() -> None:
    b = BNode()
    shape = _shape(
        graph(
            (EX.a, EX.p, EX.b),
            (EX.a, EX.q, Literal("x")),
            (EX.a, EX.r, Literal(3)),
            (EX.a, EX.s, b),
        )
    )
    assert shape["triples"] == 4
    assert shape["uri_object_triples"] == 1
    assert shape["literal_object_triples"] == 2
    assert shape["blank_object_triples"] == 1
    assert shape["uri_object_triples"] + shape["literal_object_triples"] + shape["blank_object_triples"] == 4


def test_ratios_state_their_denominator_and_none_when_it_is_zero() -> None:
    shape = _shape(graph((EX.a, EX.p, Literal("x")), (EX.a, EX.q, EX.b), (EX.a, EX.r, EX.c), (EX.a, EX.s, EX.d)))
    assert shape["literal_to_resource_ratio"] == pytest.approx(1 / 3)
    assert shape["blank_node_object_ratio"] == 0.0
    only_literals = _shape(graph((EX.a, EX.p, Literal("x"))))
    assert only_literals["literal_to_resource_ratio"] is None  # undefined, not infinite or zero


def test_empty_graph_has_counts_but_no_rates() -> None:
    shape = _shape(Graph())
    assert shape["triples"] == 0
    assert shape["subjects"] == 0
    assert shape["typed_entity_rate"] is None
    assert shape["untyped_entity_rate"] is None
    assert shape["literal_to_resource_ratio"] is None
    assert shape["blank_node_object_ratio"] is None
    assert shape["out_degree"]["max"] is None


def test_unique_counts_and_typing_rates() -> None:
    shape = _shape(
        graph(
            (EX.a, RDF.type, EX.C),
            (EX.a, EX.p, EX.b),
            (EX.b, EX.p, EX.a),  # b is an entity without rdf:type
            (EX.c, EX.p, EX.a),
        )
    )
    assert shape["subjects"] == 3
    assert shape["typed_subjects"] == 1
    assert shape["untyped_subjects"] == 2
    assert shape["typed_entity_rate"] == pytest.approx(1 / 3)
    assert shape["untyped_entity_rate"] == pytest.approx(2 / 3)
    assert shape["predicates"] == 1  # rdf:type is excluded, consistent with data_predicates
    assert shape["objects"] == 3  # C, b, a


def test_self_loops_are_counted() -> None:
    shape = _shape(graph((EX.a, EX.p, EX.a), (EX.a, EX.p, EX.b), (EX.b, EX.q, EX.b)))
    assert shape["self_loops"] == 2


def test_degree_distribution_exposes_a_hub_the_mean_hides() -> None:
    triples = [(EX.hub, EX.p, URIRef(f"{EX}t{i}")) for i in range(200)]
    triples += [(URIRef(f"{EX}s{i}"), EX.p, EX.t0) for i in range(99)]
    shape = _shape(graph(*triples))
    out = shape["out_degree"]
    assert out["count"] == 100  # 1 hub + 99 leaves
    assert out["max"] == 200
    assert out["median"] == 1
    assert out["p95"] == 1
    assert out["mean"] == pytest.approx(299 / 100)
    assert shape["in_degree"]["max"] == 100  # t0: from hub and 99 leaves
    assert shape["out_degree_tail"]["hub_threshold"] >= 1
    assert shape["out_degree_tail"]["entities_above_p99"] >= 1


def test_literals_do_not_receive_in_degree() -> None:
    shape = _shape(graph((EX.a, EX.p, Literal("x")), (EX.b, EX.p, Literal("x"))))
    assert shape["in_degree"]["count"] == 0
    assert shape["in_degree"]["max"] is None


def test_datatype_survives_in_literal_counts() -> None:
    shape = _shape(graph((EX.a, EX.p, Literal("1", datatype=XSD.integer))))
    assert shape["literal_object_triples"] == 1
