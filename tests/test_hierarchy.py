import copy
import json
from typing import Any

from rdflib import RDF, RDFS, BNode, Graph, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL
from rdflib.term import Node

from ontolint_profile.hierarchy import analyze_hierarchy
from tests.conftest import EX, graph


def classes(*names: URIRef) -> list[tuple[object, object, object]]:
    return [(n, RDF.type, OWL.Class) for n in names]


def run(onto: Graph, types: dict[Node, frozenset[URIRef]]) -> dict[str, Any]:
    return analyze_hierarchy(onto, Graph(), types)


def test_depth_chain_and_diamond_longest_path() -> None:
    onto = graph(
        *classes(EX.A, EX.B, EX.C, EX.D),
        (EX.B, RDFS.subClassOf, EX.A),
        (EX.C, RDFS.subClassOf, EX.B),
        (EX.D, RDFS.subClassOf, EX.A),
        (EX.D, RDFS.subClassOf, EX.C),
    )
    out = run(onto, {})["classes"]
    assert {k: v["depth"] for k, v in out.items()} == {
        str(EX.A): 0,
        str(EX.B): 1,
        str(EX.C): 2,
        str(EX.D): 3,
    }
    assert out[str(EX.A)]["direct_subclass_count"] == 2
    assert out[str(EX.D)]["is_leaf"] is True
    assert out[str(EX.A)]["is_leaf"] is False


def test_cycle_gives_none_depth() -> None:
    onto = graph(
        *classes(EX.A, EX.B, EX.C),
        (EX.A, RDFS.subClassOf, EX.B),
        (EX.B, RDFS.subClassOf, EX.A),
        (EX.C, RDFS.subClassOf, EX.A),
    )
    out = run(onto, {})["classes"]
    assert out[str(EX.A)]["depth"] is None and out[str(EX.A)]["in_cycle"] is True
    assert out[str(EX.B)]["in_cycle"] is True
    assert out[str(EX.C)]["depth"] is None and out[str(EX.C)]["in_cycle"] is False


def test_untyped_excluded_and_rdfs_class_declared() -> None:
    onto = graph((EX.A, RDF.type, RDFS.Class), *classes(EX.B), (EX.B, RDFS.subClassOf, EX.A))
    types: dict[Node, frozenset[URIRef]] = {EX.x: frozenset({EX.B}), EX.y: frozenset({EX.Ext})}
    data = analyze_hierarchy(onto, graph((EX.untyped, EX.p, EX.o)), types)
    g = data["graph"]
    assert g["typed_entities"] == 2
    assert g["hierarchy_coverage_rate"] == 0.5
    assert g["leaf_typed_entity_rate"] == 0.5
    assert data["classes"][str(EX.B)]["instance_entity_count"] == 1
    assert data["classes"][str(EX.A)]["instance_entity_count"] == 0


def test_multi_typing_and_generic() -> None:
    onto = graph(*classes(EX.A, EX.B))
    types: dict[Node, frozenset[URIRef]] = {
        EX.x: frozenset({EX.A, EX.B}),
        EX.y: frozenset({EX.A, OWL.Thing}),
        EX.z: frozenset({EX.B}),
        EX.w: frozenset({RDFS.Resource}),
    }
    g = run(onto, types)["graph"]
    assert g["multi_typed_entity_count"] == 2
    assert g["multi_typing_rate"] == 0.5
    assert g["generic_type_entity_count"] == 2
    assert g["generic_type_rate"] == 0.5
    assert g["classes_per_entity"]["max"] == 2
    assert g["classes_per_entity"]["count"] == 4
    custom = analyze_hierarchy(onto, Graph(), types, generic_types=frozenset({EX.A}))
    assert custom["graph"]["generic_type_entity_count"] == 2


def test_disjoint_pair_all_disjoint_and_blank_member() -> None:
    onto = graph(*classes(EX.A, EX.B, EX.C, EX.D), (EX.A, OWL.disjointWith, EX.B))
    axiom = BNode()
    onto.add((axiom, RDF.type, OWL.AllDisjointClasses))
    head = BNode()
    Collection(onto, head, [EX.C, EX.D])
    onto.add((axiom, OWL.members, head))
    bad = BNode()
    head2 = BNode()
    Collection(onto, head2, [EX.A, BNode()])
    onto.add((bad, RDF.type, OWL.AllDisjointClasses))
    onto.add((bad, OWL.members, head2))
    types: dict[Node, frozenset[URIRef]] = {
        EX.x: frozenset({EX.A, EX.B}),
        EX.y: frozenset({EX.C, EX.D, EX.A}),
        EX.z: frozenset({EX.A}),
    }
    d = run(onto, types)["disjointness"]
    assert d["axiom_count"] == 3
    assert d["not_evaluable_axioms"] == 1
    assert d["co_occurrence_entity_count"] == 2  # entities, not pairs: y has two disjoint pairs but counts once
    assert d["co_occurrence_rate"] == 2 / 3
    assert "co_occurrence_count" not in d
    assert "violation_rate" not in d
    assert d["truncated"] is False
    assert [s["entity"] for s in d["sample"]] == [str(EX.x), str(EX.y)]
    assert d["sample"][0]["classes"] == [str(EX.A), str(EX.B)]


def test_sample_truncated() -> None:
    onto = graph(*classes(EX.A, EX.B), (EX.A, OWL.disjointWith, EX.B))
    types: dict[Node, frozenset[URIRef]] = {EX[f"e{i:03d}"]: frozenset({EX.A, EX.B}) for i in range(150)}
    d = run(onto, types)["disjointness"]
    assert d["co_occurrence_entity_count"] == 150
    assert len(d["sample"]) == 100
    assert d["truncated"] is True


def test_empty_data_rates_none() -> None:
    out = run(graph(*classes(EX.A)), {})
    g = out["graph"]
    assert g["typed_entities"] == 0
    for k in (
        "multi_typing_rate",
        "generic_type_rate",
        "hierarchy_coverage_rate",
        "leaf_typed_entity_rate",
    ):
        assert g[k] is None
    assert g["classes_per_entity"]["count"] == 0
    assert out["disjointness"]["co_occurrence_rate"] is None
    assert out["disjointness"]["co_occurrence_entity_count"] == 0


def test_deterministic_unmutated_no_score() -> None:
    onto = graph(*classes(EX.A, EX.B), (EX.B, RDFS.subClassOf, EX.A), (EX.A, OWL.disjointWith, EX.B))
    data = graph((EX.x, RDF.type, EX.A))
    types: dict[Node, frozenset[URIRef]] = {EX.x: frozenset({EX.A, EX.B}), EX.y: frozenset({EX.A})}
    before = (set(onto), set(data), copy.deepcopy(types))
    first = analyze_hierarchy(onto, data, types)
    second = analyze_hierarchy(onto, data, types)
    assert first == second
    assert repr(first) == repr(second)
    assert (set(onto), set(data), types) == before
    assert "score" not in repr(first)
    json.dumps(first)
    assert list(first["classes"]) == sorted(first["classes"])
