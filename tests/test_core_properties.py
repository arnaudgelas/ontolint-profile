"""Core metrics, per-property additions: zero-value, uniqueness, namespaces, loops, types, inverse."""

from typing import Any

import pytest
from rdflib import RDF, RDFS, BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL

from ontolint_profile import profile_population
from tests.conftest import EX, graph


def _prop(ontology: Graph, data: Graph, term: URIRef = EX.p, **kwargs: Any) -> dict[str, Any]:
    terms = profile_population(ontology, data, **kwargs).as_dict()["terms"]
    found = [t for t in terms if t["kind"] == "property" and t["term"] == str(term)]
    assert len(found) == 1
    return found[0]


def _declared(*extra: tuple[Any, Any, Any]) -> Graph:
    return graph((EX.p, RDF.type, OWL.ObjectProperty), *extra)


# --- zero-value applicability -------------------------------------------------------------


def test_zero_value_rate_is_over_subjects_of_the_single_domain() -> None:
    onto = _declared((EX.p, RDFS.domain, EX.A))
    data = graph(
        (EX.a1, RDF.type, EX.A),
        (EX.a2, RDF.type, EX.A),
        (EX.a3, RDF.type, EX.A),
        (EX.a1, EX.p, EX.x),
        (EX.b1, RDF.type, EX.B),  # not in the domain: neither numerator nor denominator
        (EX.u, EX.p, EX.y),  # untyped subject: not counted
    )
    prop = _prop(onto, data)
    assert prop["zero_value_applicability"] == "applicable"
    assert prop["domain_subject_count"] == 3
    assert prop["zero_value_subject_count"] == 2
    assert prop["zero_value_rate"] == pytest.approx(2 / 3)


def test_zero_value_uses_the_type_index_of_the_active_mode() -> None:
    onto = _declared((EX.p, RDFS.domain, EX.A), (EX.Sub, RDFS.subClassOf, EX.A))
    data = graph((EX.s, RDF.type, EX.Sub))
    asserted = _prop(onto, data)
    rdfs = _prop(onto, data, reasoning="rdfs")
    assert asserted["domain_subject_count"] == 0
    assert asserted["zero_value_rate"] is None  # no domain subjects: undefined, not 0
    assert rdfs["domain_subject_count"] == 1
    assert rdfs["zero_value_subject_count"] == 1
    assert rdfs["zero_value_rate"] == 1.0


def test_no_domain_is_not_applicable() -> None:
    prop = _prop(_declared(), graph((EX.a, EX.p, EX.b)))
    assert prop["zero_value_applicability"] == "not_applicable"
    assert prop["domain_subject_count"] is None
    assert prop["zero_value_rate"] is None


def test_undeclared_property_is_not_applicable() -> None:
    prop = _prop(Graph(), graph((EX.a, EX.p, EX.b)))
    assert prop["zero_value_applicability"] == "not_applicable"
    assert prop["zero_value_rate"] is None


def test_several_domains_are_not_evaluable() -> None:
    onto = _declared((EX.p, RDFS.domain, EX.A), (EX.p, RDFS.domain, EX.B))
    prop = _prop(onto, graph((EX.a, RDF.type, EX.A)))
    assert prop["zero_value_applicability"] == "not_evaluable"
    assert prop["domain_subject_count"] is None
    assert prop["zero_value_rate"] is None


def test_non_uri_domain_is_not_evaluable() -> None:
    onto = _declared((EX.p, RDFS.domain, BNode()))
    prop = _prop(onto, graph((EX.a, RDF.type, EX.A)))
    assert prop["zero_value_applicability"] == "not_evaluable"
    assert prop["zero_value_rate"] is None


def test_unobserved_property_with_a_domain_has_all_domain_subjects_at_zero() -> None:
    onto = _declared((EX.p, RDFS.domain, EX.A))
    prop = _prop(onto, graph((EX.a, RDF.type, EX.A), (EX.b, RDF.type, EX.A)))
    assert prop["domain_subject_count"] == 2
    assert prop["zero_value_subject_count"] == 2
    assert prop["zero_value_rate"] == 1.0


# --- object uniqueness --------------------------------------------------------------------


def test_object_uniqueness_rate() -> None:
    data = graph((EX.a, EX.p, EX.o1), (EX.b, EX.p, EX.o1), (EX.c, EX.p, EX.o2))
    assert _prop(_declared(), data)["object_uniqueness_rate"] == pytest.approx(2 / 3)


def test_object_uniqueness_is_none_without_assertions() -> None:
    assert _prop(_declared(), graph((EX.a, EX.q, EX.b)))["object_uniqueness_rate"] is None


# --- object namespaces --------------------------------------------------------------------


def test_namespace_is_the_iri_up_to_and_including_the_last_hash_or_slash() -> None:
    data = graph(
        (EX.a, EX.p, URIRef("https://a.test/ns#x")),
        (EX.a, EX.p, URIRef("https://a.test/ns#y")),
        (EX.a, EX.p, URIRef("https://b.test/z/1")),
        (EX.a, EX.p, Literal("not a resource")),
    )
    prop = _prop(_declared(), data)
    assert prop["object_namespaces"] == [
        {"namespace": "https://a.test/ns#", "count": 2},
        {"namespace": "https://b.test/z/", "count": 1},
    ]
    assert prop["object_namespaces_other"] == 0


def test_namespaces_are_capped_at_ten_with_a_tie_break_and_an_other_bucket() -> None:
    triples: list[tuple[Any, Any, Any]] = []
    for i in range(12):
        triples.append((EX.a, EX.p, URIRef(f"https://ns{i:02d}.test/x")))
    triples += [(EX.a, EX.p, URIRef(f"https://ns11.test/y{i}")) for i in range(3)]  # ns11 is the biggest
    prop = _prop(_declared(), graph(*triples))
    namespaces = prop["object_namespaces"]
    assert len(namespaces) == 10
    assert namespaces[0] == {"namespace": "https://ns11.test/", "count": 4}
    # Remaining ties at count 1 are broken by namespace ascending: ns00..ns08, then ns09 is cut.
    assert [n["namespace"] for n in namespaces[1:]] == [f"https://ns{i:02d}.test/" for i in range(9)]
    assert prop["object_namespaces_other"] == 2  # ns09, ns10


def test_unobserved_property_has_empty_namespaces() -> None:
    prop = _prop(_declared(), Graph())
    assert prop["object_namespaces"] == []
    assert prop["object_namespaces_other"] == 0


# --- self loops ---------------------------------------------------------------------------


def test_self_loop_count_and_rate_over_resource_assertions() -> None:
    blank = BNode()
    data = graph(
        (EX.a, EX.p, EX.a),
        (blank, EX.p, blank),
        (EX.a, EX.p, EX.b),
        (EX.a, EX.p, Literal("x")),  # literals are not in the denominator
    )
    prop = _prop(_declared(), data)
    assert prop["self_loop_count"] == 2
    assert prop["self_loop_rate"] == pytest.approx(2 / 3)


def test_self_loop_rate_is_none_when_there_are_no_resource_objects() -> None:
    prop = _prop(_declared(), graph((EX.a, EX.p, Literal("x"))))
    assert prop["self_loop_count"] == 0
    assert prop["self_loop_rate"] is None


# --- subject / object types ---------------------------------------------------------------


def test_subject_and_object_types_split_typed_untyped_and_literal() -> None:
    data = graph(
        (EX.a, RDF.type, EX.A),
        (EX.x, RDF.type, EX.B),
        (EX.a, EX.p, EX.x),
        (EX.a2, RDF.type, EX.A),
        (EX.a2, EX.p, EX.y),  # y is untyped
        (EX.a3, EX.p, Literal("v")),  # a3 is untyped
    )
    prop = _prop(_declared(), data)
    assert prop["subject_types"] == {
        "classes": [{"class": str(EX.A), "count": 2}],
        "untyped": 1,
        "other": 0,
        "limit": 10,
        "truncated": False,
    }
    assert prop["object_types"] == {
        "classes": [{"class": str(EX.B), "count": 1}],
        "untyped": 1,
        "other": 0,
        "literal": 1,
        "limit": 10,
        "truncated": False,
    }


def test_subject_types_are_capped_at_ten_with_an_other_count() -> None:
    triples: list[tuple[Any, Any, Any]] = []
    for i in range(12):
        triples += [(EX[f"s{i:02d}"], RDF.type, EX[f"C{i:02d}"]), (EX[f"s{i:02d}"], EX.p, EX.o)]
    prop = _prop(_declared(), graph(*triples))
    assert [c["class"] for c in prop["subject_types"]["classes"]] == [str(EX[f"C{i:02d}"]) for i in range(10)]
    assert prop["subject_types"]["other"] == 2
    assert prop["subject_types"]["untyped"] == 0


def test_subject_types_follow_the_reasoning_mode() -> None:
    onto = _declared((EX.Sub, RDFS.subClassOf, EX.Super))
    data = graph((EX.s, RDF.type, EX.Sub), (EX.s, EX.p, EX.o))
    asserted = {c["class"] for c in _prop(onto, data)["subject_types"]["classes"]}
    rdfs = {c["class"] for c in _prop(onto, data, reasoning="rdfs")["subject_types"]["classes"]}
    assert asserted == {str(EX.Sub)}
    assert rdfs == {str(EX.Sub), str(EX.Super)}


# --- inverse and reciprocal ---------------------------------------------------------------


def test_plain_property_has_no_inverse_block() -> None:
    assert _prop(_declared(), graph((EX.a, EX.p, EX.b)))["inverse"] is None


def test_inverse_of_is_seen_from_both_directions() -> None:
    onto = graph(
        (EX.p, RDF.type, OWL.ObjectProperty),
        (EX.q, RDF.type, OWL.ObjectProperty),
        (EX.p, OWL.inverseOf, EX.q),
    )
    data = graph((EX.a, EX.p, EX.b), (EX.c, EX.p, EX.d), (EX.b, EX.q, EX.a))
    p = _prop(onto, data, EX.p)["inverse"]
    q = _prop(onto, data, EX.q)["inverse"]
    assert p == {
        "inverse_of": [str(EX.q)],
        "inverse_assertion_count": 1,
        "reciprocal_count": 1,
        "reciprocal_rate": 0.5,
    }
    assert q == {
        "inverse_of": [str(EX.p)],
        "inverse_assertion_count": 2,
        "reciprocal_count": 1,
        "reciprocal_rate": 1.0,
    }


def test_inverse_of_is_sorted_when_there_are_several() -> None:
    onto = _declared((EX.p, OWL.inverseOf, EX.z), (EX.p, OWL.inverseOf, EX.b))
    inverse = _prop(onto, graph((EX.a, EX.p, EX.b)))["inverse"]
    assert inverse["inverse_of"] == [str(EX.b), str(EX.z)]


def test_symmetric_property_is_its_own_inverse() -> None:
    onto = graph((EX.p, RDF.type, OWL.SymmetricProperty))
    data = graph((EX.a, EX.p, EX.b), (EX.b, EX.p, EX.a), (EX.c, EX.p, EX.d))
    inverse = _prop(onto, data)["inverse"]
    assert inverse["inverse_of"] == [str(EX.p)]
    assert inverse["inverse_assertion_count"] == 3
    assert inverse["reciprocal_count"] == 2
    assert inverse["reciprocal_rate"] == pytest.approx(2 / 3)


def test_a_self_loop_on_a_symmetric_property_is_its_own_counterpart() -> None:
    onto = graph((EX.p, RDF.type, OWL.SymmetricProperty))
    inverse = _prop(onto, graph((EX.a, EX.p, EX.a)))["inverse"]
    assert inverse["reciprocal_count"] == 1


def test_unobserved_inverse_property_has_no_reciprocal_rate() -> None:
    onto = _declared((EX.p, OWL.inverseOf, EX.q))
    inverse = _prop(onto, graph((EX.a, EX.other, EX.b)))["inverse"]
    assert inverse["reciprocal_count"] == 0
    assert inverse["reciprocal_rate"] is None


def test_literal_objects_are_never_reciprocal() -> None:
    onto = graph((EX.p, RDF.type, OWL.SymmetricProperty))
    inverse = _prop(onto, graph((EX.a, EX.p, Literal("x"))))["inverse"]
    assert inverse["reciprocal_count"] == 0


def test_multi_typed_subject_adds_one_count_per_class() -> None:
    data = graph((EX.s, RDF.type, EX.A), (EX.s, RDF.type, EX.B), (EX.s, EX.p, EX.o))
    prop = _prop(_declared(), data)
    assert prop["subject_types"]["classes"] == [{"class": str(EX.A), "count": 1}, {"class": str(EX.B), "count": 1}]
    assert prop["subject_types"]["untyped"] == 0


def test_blank_node_objects_are_in_no_namespace_and_not_in_other() -> None:
    data = graph((EX.a, EX.p, BNode()), (EX.a, EX.p, URIRef("https://a.test/x")))
    prop = _prop(_declared(), data)
    assert prop["object_namespaces"] == [{"namespace": "https://a.test/", "count": 1}]
    assert prop["object_namespaces_other"] == 0


def test_namespace_counts_are_per_assertion() -> None:
    data = graph((EX.a, EX.p, URIRef("https://a.test/x")), (EX.b, EX.p, URIRef("https://a.test/x")))
    assert _prop(_declared(), data)["object_namespaces"] == [{"namespace": "https://a.test/", "count": 2}]


def test_zero_value_subject_count_is_none_when_not_applicable() -> None:
    assert _prop(_declared(), graph((EX.a, EX.p, EX.b)))["zero_value_subject_count"] is None
    onto = _declared((EX.p, RDFS.domain, EX.A), (EX.p, RDFS.domain, EX.B))
    assert _prop(onto, graph((EX.a, EX.p, EX.b)))["zero_value_subject_count"] is None
