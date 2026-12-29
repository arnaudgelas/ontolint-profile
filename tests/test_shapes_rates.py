import copy
import json
import textwrap
from typing import Any

import pytest
from rdflib import Graph

from ontolint_profile.shapes import profile_shapes

_PREFIXES = """
@prefix ex: <https://example.test/> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
"""
_EX = "https://example.test/"
_RATE_KEYS = ("missing_property", "invalid_value", "excess_value")

_PERSON_SHAPE = """
ex:PersonShape a sh:NodeShape ;
    sh:targetClass ex:Person ;
    sh:property [ sh:path ex:name ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:string ] .
"""


def ttl(body: str) -> Graph:
    g = Graph()
    g.parse(data=_PREFIXES + textwrap.dedent(body), format="turtle")
    return g


def _check(block: dict[str, Any], missing: int, invalid: int, excess: int, targets: int) -> None:
    for name, n in zip(_RATE_KEYS, (missing, invalid, excess), strict=True):
        assert block[f"{name}_node_count"] == n, name
        assert block[f"{name}_rate"] == n / targets, name


def test_rates_per_bucket() -> None:
    data = ttl(
        """
        ex:a a ex:Person .
        ex:b a ex:Person ; ex:name 42 .
        ex:c a ex:Person ; ex:name "x", "y" .
        ex:d a ex:Person ; ex:name "ok" .
        ex:e a ex:Person ; ex:name 7, "z" .
        """
    )
    r = profile_shapes(data, ttl(_PERSON_SHAPE))
    # missing: a; invalid: b, e; excess: c, e
    _check(r["graph"], 1, 2, 2, 5)
    _check(r["shapes"][_EX + "PersonShape"], 1, 2, 2, 5)
    assert r["graph"]["missing_property_rate"] == 0.2
    assert r["graph"]["invalid_value_rate"] == 0.4
    # existing keys untouched
    assert r["graph"]["missing_property_count"] == 1
    assert r["graph"]["violation_rate"] == 0.8


def test_node_counted_once_per_bucket_but_violation_counts_all() -> None:
    shapes = ttl(
        """
        ex:S a sh:NodeShape ; sh:targetClass ex:Person ;
            sh:property [ sh:path ex:name ; sh:minCount 1 ] ;
            sh:property [ sh:path ex:email ; sh:minCount 1 ] .
        """
    )
    data = ttl("ex:a a ex:Person . ex:b a ex:Person ; ex:name 'n' ; ex:email 'e' .")
    r = profile_shapes(data, shapes)
    g = r["graph"]
    assert g["missing_property_count"] == 2
    assert g["missing_property_node_count"] == 1
    assert g["missing_property_rate"] == 0.5
    assert g["invalid_value_node_count"] == 0 and g["invalid_value_rate"] == 0.0
    assert g["excess_value_node_count"] == 0 and g["excess_value_rate"] == 0.0


def test_all_conforming_rates_zero_not_none() -> None:
    data = ttl('ex:a a ex:Person ; ex:name "A" .')
    r = profile_shapes(data, ttl(_PERSON_SHAPE))
    _check(r["graph"], 0, 0, 0, 1)
    for name in _RATE_KEYS:
        assert r["graph"][f"{name}_rate"] == 0.0
        assert r["shapes"][_EX + "PersonShape"][f"{name}_rate"] == 0.0


def test_no_target_nodes_rates_none() -> None:
    data = ttl("ex:z ex:q 1 .")
    r = profile_shapes(data, ttl(_PERSON_SHAPE))
    for block in (r["graph"], r["shapes"][_EX + "PersonShape"]):
        for name in _RATE_KEYS:
            assert block[f"{name}_rate"] is None
            assert block[f"{name}_node_count"] == 0


def test_no_shapes_rates_none() -> None:
    r = profile_shapes(ttl("ex:a a ex:Person ."), Graph())
    for name in _RATE_KEYS:
        assert r["graph"][f"{name}_rate"] is None
        assert r["graph"][f"{name}_node_count"] == 0


def test_per_shape_rates_use_that_shapes_targets() -> None:
    shapes = ttl(
        _PERSON_SHAPE
        + """
        ex:EmpShape a sh:NodeShape ; sh:targetClass ex:Employee ;
            sh:property [ sh:path ex:badge ; sh:minCount 1 ] .
        """
    )
    data = ttl(
        """
        ex:a a ex:Person ; ex:name "A" .
        ex:b a ex:Person .
        ex:c a ex:Employee ; ex:badge "1" .
        ex:d a ex:Employee .
        ex:e a ex:Employee .
        ex:f a ex:Employee .
        """
    )
    r = profile_shapes(data, shapes)
    _check(r["shapes"][_EX + "PersonShape"], 1, 0, 0, 2)
    _check(r["shapes"][_EX + "EmpShape"], 3, 0, 0, 4)
    # graph: 6 distinct targets, 4 distinct nodes missing something
    _check(r["graph"], 4, 0, 0, 6)


def test_graph_rate_counts_node_once_across_shapes() -> None:
    shapes = ttl(
        """
        ex:S1 a sh:NodeShape ; sh:targetClass ex:Person ; sh:property [ sh:path ex:name ; sh:minCount 1 ] .
        ex:S2 a sh:NodeShape ; sh:targetClass ex:Person ; sh:property [ sh:path ex:email ; sh:minCount 1 ] .
        """
    )
    data = ttl("ex:a a ex:Person . ex:b a ex:Person ; ex:name 'n' ; ex:email 'e' .")
    r = profile_shapes(data, shapes)
    assert r["graph"]["missing_property_count"] == 2
    assert r["graph"]["missing_property_node_count"] == 1
    assert r["graph"]["missing_property_rate"] == 0.5
    assert r["shapes"][_EX + "S1"]["missing_property_node_count"] == 1
    assert r["shapes"][_EX + "S2"]["missing_property_node_count"] == 1


def test_non_target_focus_nodes_not_counted() -> None:
    # loose on purpose: pyshacl reports nested sh:node results on the same (target) focus node
    shapes = ttl(
        """
        ex:Inner a sh:NodeShape ; sh:property [ sh:path ex:code ; sh:minCount 1 ] .
        ex:Outer a sh:NodeShape ; sh:targetClass ex:Person ;
            sh:property [ sh:path ex:addr ; sh:node ex:Inner ] .
        """
    )
    data = ttl("ex:a a ex:Person ; ex:addr ex:home . ex:home ex:street 'x' .")
    r = profile_shapes(data, shapes)
    assert r["graph"]["target_node_count"] == 1
    for name in _RATE_KEYS:
        n = r["graph"][f"{name}_node_count"]
        assert 0 <= n <= 1
        assert r["graph"][f"{name}_rate"] == n / 1


def test_bucket_membership_other_components() -> None:
    shapes = ttl(
        """
        ex:S a sh:NodeShape ; sh:targetClass ex:Person ;
            sh:property [ sh:path ex:age ; sh:minInclusive 0 ] ;
            sh:property [ sh:path ex:k ; sh:class ex:Thing ] ;
            sh:property [ sh:path ex:c ; sh:qualifiedValueShape [ sh:datatype xsd:string ] ;
                          sh:qualifiedMinCount 1 ] .
        """
    )
    data = ttl("ex:a a ex:Person ; ex:age -1 ; ex:c 5 . ex:b a ex:Person ; ex:age 3 ; ex:c 'x' .")
    r = profile_shapes(data, shapes)
    g = r["graph"]
    assert g["invalid_value_node_count"] == 1  # a (minInclusive)
    assert g["missing_property_node_count"] == 1  # a (qualified min)
    assert g["invalid_value_rate"] == 0.5 and g["missing_property_rate"] == 0.5
    assert g["excess_value_rate"] == 0.0


def test_json_deterministic_unmutated_no_score() -> None:
    data = ttl('ex:a a ex:Person . ex:b a ex:Person ; ex:name 1, "x" .')
    shapes = ttl(_PERSON_SHAPE)
    d0, s0 = set(data), set(shapes)
    r1 = profile_shapes(data, shapes, ontology=Graph())
    r2 = profile_shapes(copy.deepcopy(data), copy.deepcopy(shapes), ontology=Graph())
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    assert set(data) == d0 and set(shapes) == s0
    assert "score" not in r1["graph"]
    for e in r1["shapes"].values():
        assert "score" not in e
        for name in _RATE_KEYS:
            assert f"{name}_rate" in e and f"{name}_node_count" in e


_OWL = "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n"
_ANY_SHAPE = "ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:property [ sh:path ex:p ; sh:minCount 1 ] ."


def test_an_ontology_that_cannot_be_mixed_in_is_an_error_in_the_section_not_a_crash() -> None:
    cyclic = ttl(_OWL + "ex:U a owl:Class ; owl:unionOf _:l . _:l rdf:first ex:C ; rdf:rest _:l .")

    result = profile_shapes(ttl("ex:a a ex:C ."), ttl(_ANY_SHAPE), ontology=cyclic)

    assert result["error"].startswith("shacl_validation_failed: ValueError: List contains a recursive")
    assert result["graph"]["conforming_node_count"] is None
    assert result["violations"] is None


def test_mixing_in_the_ontology_logs_nothing(caplog: pytest.LogCaptureFixture) -> None:
    ontology = ttl(_OWL + 'ex:k a owl:NamedIndividual ; ex:p "abc"^^xsd:dateTime .')
    data = ttl("ex:a a ex:C .")
    caplog.clear()

    profile_shapes(data, ttl(_ANY_SHAPE), ontology=ontology)

    assert caplog.records == []
