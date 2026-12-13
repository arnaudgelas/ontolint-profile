"""Core metrics, graph shape additions: asserted/inferred triples, components, isomorphism."""

from typing import Any

from rdflib import RDF, RDFS, BNode, Graph, Literal
from rdflib.namespace import OWL

from ontolint_profile import profile_population
from ontolint_profile.stats import summarize
from tests.conftest import EX, graph


def _shape(data: Graph, ontology: Graph | None = None, **kwargs: Any) -> dict[str, Any]:
    return profile_population(ontology or Graph(), data, **kwargs).as_dict()["graph"]


def _components(data: Graph) -> dict[str, Any]:
    return _shape(data)["connected_components"]


def test_asserted_triples_equal_triples_and_nothing_is_inferred_by_default() -> None:
    shape = _shape(graph((EX.a, RDF.type, EX.C), (EX.a, EX.p, EX.b)))
    assert shape["asserted_triples"] == shape["triples"] == 2
    assert shape["inferred_triples"] == 0


def test_inferred_triples_count_type_facts_only_present_via_subclass_closure() -> None:
    ontology = graph((EX.A, RDFS.subClassOf, EX.B), (EX.B, RDFS.subClassOf, EX.C))
    data = graph((EX.x, RDF.type, EX.A), (EX.y, RDF.type, EX.A), (EX.y, RDF.type, EX.B))
    shape = _shape(data, ontology, reasoning="rdfs")
    # x: B, C ; y: C (y/B is already asserted)
    assert shape["inferred_triples"] == 3
    assert shape["asserted_triples"] == shape["triples"] == 3  # inference is never added to asserted


def test_asserted_mode_ignores_the_hierarchy() -> None:
    ontology = graph((EX.A, RDFS.subClassOf, EX.B))
    assert _shape(graph((EX.x, RDF.type, EX.A)), ontology)["inferred_triples"] == 0


def test_empty_graph_has_no_components_and_no_largest_size() -> None:
    comps = _components(Graph())
    assert comps["count"] == 0
    assert comps["largest_size"] is None
    assert comps["size_distribution"] == summarize([])


def test_components_are_weakly_connected_and_ignore_direction() -> None:
    comps = _components(graph((EX.a, EX.p, EX.b), (EX.b, EX.p, EX.c), (EX.d, EX.p, EX.c), (EX.e, EX.p, EX.f)))
    assert comps["count"] == 2
    assert comps["largest_size"] == 4
    assert comps["size_distribution"] == summarize([4, 2])


def test_cycles_form_one_component() -> None:
    comps = _components(graph((EX.a, EX.p, EX.b), (EX.b, EX.p, EX.c), (EX.c, EX.p, EX.a)))
    assert comps["count"] == 1
    assert comps["largest_size"] == 3


def test_subject_with_only_type_and_literal_triples_is_a_singleton() -> None:
    comps = _components(graph((EX.a, RDF.type, EX.C), (EX.b, EX.p, Literal("x")), (EX.c, EX.p, EX.d)))
    assert comps["count"] == 3
    assert comps["largest_size"] == 2
    assert comps["size_distribution"] == summarize([1, 1, 2])


def test_rdf_type_does_not_join_entities_and_classes_are_not_nodes() -> None:
    comps = _components(graph((EX.a, RDF.type, EX.C), (EX.b, RDF.type, EX.C)))
    assert comps["count"] == 2
    assert comps["largest_size"] == 1


def test_a_class_referenced_by_a_non_type_triple_is_a_node() -> None:
    comps = _components(graph((EX.a, EX.p, EX.C), (EX.b, EX.p, EX.C), (EX.a, RDF.type, EX.C)))
    assert comps["count"] == 1
    assert comps["largest_size"] == 3  # a, b, C


def test_blank_nodes_are_nodes() -> None:
    blank = BNode()
    comps = _components(graph((EX.a, EX.p, blank), (blank, EX.q, EX.b)))
    assert comps["count"] == 1
    assert comps["largest_size"] == 3


def test_literals_never_join_components() -> None:
    comps = _components(graph((EX.a, EX.p, Literal("same")), (EX.b, EX.p, Literal("same"))))
    assert comps["count"] == 2
    assert comps["largest_size"] == 1


def test_component_metrics_do_not_depend_on_insertion_order() -> None:
    triples = [(EX.a, EX.p, EX.b), (EX.c, EX.p, EX.d), (EX.d, EX.p, EX.e)]
    assert _components(graph(*triples)) == _components(graph(*reversed(triples)))


def test_isomorphic_subgraphs_are_explicitly_not_evaluable() -> None:
    iso = _shape(graph((EX.a, EX.p, EX.b)))["isomorphic_subgraphs"]
    assert iso["status"] == "not_evaluable"
    assert isinstance(iso["reason"], str)
    assert iso["reason"].strip()


def test_new_graph_keys_exist_on_the_empty_graph_too() -> None:
    shape = _shape(Graph(), graph((EX.C, RDF.type, OWL.Class)))
    for key in ("named_graph_count", "asserted_triples", "inferred_triples", "connected_components"):
        assert key in shape
    assert shape["asserted_triples"] == 0
    assert shape["inferred_triples"] == 0
