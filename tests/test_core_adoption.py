"""Core metrics: term usage/eligibility flags and the top-level adoption section."""

from typing import Any

import pytest
from rdflib import RDF, RDFS, BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL

from ontolint_profile import ProfileOptions, profile_population
from tests.conftest import EX, graph


def _profile(ontology: Graph, data: Graph, **kwargs: Any) -> dict[str, Any]:
    return profile_population(ontology, data, **kwargs).as_dict()


def _term(profile: dict[str, Any], term: URIRef, kind: str) -> dict[str, Any]:
    found = [t for t in profile["terms"] if t["kind"] == kind and t["term"] == str(term)]
    assert len(found) == 1
    return found[0]


def _abstract(*terms: URIRef) -> ProfileOptions:
    return ProfileOptions(abstract_terms=frozenset(str(t) for t in terms))


# --- usage rate ---------------------------------------------------------------------------


def test_class_usage_rate_is_over_typed_subjects() -> None:
    onto = graph((EX.C, RDF.type, OWL.Class), (EX.D, RDF.type, OWL.Class))
    data = graph((EX.a, RDF.type, EX.C), (EX.b, RDF.type, EX.C), (EX.c, RDF.type, EX.D), (EX.u, EX.p, EX.a))
    profile = _profile(onto, data)
    c = _term(profile, EX.C, "class")
    assert c["usage_denominator"] == "typed_subjects"
    assert c["usage_rate"] == pytest.approx(2 / 3)


def test_property_usage_rate_is_over_all_subjects() -> None:
    onto = graph((EX.p, RDF.type, OWL.ObjectProperty))
    data = graph((EX.a, RDF.type, EX.C), (EX.a, EX.p, EX.x), (EX.b, EX.p, EX.x), (EX.c, EX.q, EX.x), (EX.d, EX.q, EX.x))
    p = _term(_profile(onto, data), EX.p, "property")
    assert p["usage_denominator"] == "subjects"
    assert p["usage_rate"] == pytest.approx(2 / 4)


def test_unobserved_term_in_a_populated_graph_has_a_real_zero_rate() -> None:
    onto = graph((EX.C, RDF.type, OWL.Class))
    assert _term(_profile(onto, graph((EX.a, RDF.type, EX.D))), EX.C, "class")["usage_rate"] == 0.0


def test_usage_rate_is_none_not_zero_on_an_empty_graph() -> None:
    onto = graph((EX.C, RDF.type, OWL.Class), (EX.p, RDF.type, OWL.ObjectProperty))
    profile = _profile(onto, Graph())
    assert _term(profile, EX.C, "class")["usage_rate"] is None
    assert _term(profile, EX.C, "class")["usage_denominator"] == "typed_subjects"
    assert _term(profile, EX.p, "property")["usage_rate"] is None
    assert _term(profile, EX.p, "property")["usage_denominator"] == "subjects"


def test_class_usage_rate_is_none_when_nothing_is_typed() -> None:
    onto = graph((EX.C, RDF.type, OWL.Class))
    assert _term(_profile(onto, graph((EX.a, EX.p, EX.b))), EX.C, "class")["usage_rate"] is None


# --- eligibility, abstract, deprecated ----------------------------------------------------


def test_plain_declared_term_is_eligible_and_not_abstract() -> None:
    onto = graph((EX.C, RDF.type, OWL.Class))
    c = _term(_profile(onto, Graph()), EX.C, "class")
    assert c["eligible"] is True
    assert c["abstract"] is False


def test_deprecated_term_is_ineligible_unless_requested() -> None:
    onto = graph((EX.D, RDF.type, OWL.Class), (EX.D, OWL.deprecated, Literal(True)))
    assert _term(_profile(onto, Graph()), EX.D, "class")["eligible"] is False
    assert _term(_profile(onto, Graph(), include_deprecated=True), EX.D, "class")["eligible"] is True


def test_abstract_terms_come_from_options_and_are_never_eligible() -> None:
    onto = graph((EX.Abs, RDF.type, OWL.Class), (EX.Other, RDF.type, OWL.Class))
    profile = _profile(onto, Graph(), options=_abstract(EX.Abs))
    abstract = _term(profile, EX.Abs, "class")
    assert abstract["abstract"] is True
    assert abstract["eligible"] is False
    assert abstract["status"] == "excluded_by_scope"
    assert _term(profile, EX.Other, "class")["abstract"] is False


def test_abstract_stays_ineligible_even_with_include_deprecated() -> None:
    onto = graph((EX.Abs, RDF.type, OWL.Class))
    options = ProfileOptions(include_deprecated=True, abstract_terms=frozenset({str(EX.Abs)}))
    assert _term(_profile(onto, Graph(), options=options), EX.Abs, "class")["eligible"] is False


def test_observed_abstract_term_keeps_its_observed_status() -> None:
    onto = graph((EX.Abs, RDF.type, OWL.Class))
    profile = _profile(onto, graph((EX.a, RDF.type, EX.Abs)), options=_abstract(EX.Abs))
    term = _term(profile, EX.Abs, "class")
    assert term["status"] == "observed_valid"
    assert term["eligible"] is False


def test_abstract_property_is_excluded_by_scope_and_out_of_unused_lists() -> None:
    onto = graph((EX.p, RDF.type, OWL.ObjectProperty), (EX.Abs, RDF.type, OWL.Class))
    profile = _profile(onto, Graph(), options=_abstract(EX.p, EX.Abs))
    assert _term(profile, EX.p, "property")["status"] == "excluded_by_scope"
    assert not profile["unused_properties"]
    assert not profile["unused_classes"]


def test_abstract_does_not_hide_other_unused_terms() -> None:
    onto = graph((EX.Abs, RDF.type, OWL.Class), (EX.U, RDF.type, OWL.Class))
    profile = _profile(onto, Graph(), options=_abstract(EX.Abs))
    assert list(profile["unused_classes"]) == [str(EX.U)]


# --- annotation-only, declared types, sources ----------------------------------------------


def test_annotation_only_property() -> None:
    onto = graph(
        (EX.note, RDF.type, OWL.AnnotationProperty),
        (EX.mixed, RDF.type, OWL.AnnotationProperty),
        (EX.mixed, RDF.type, OWL.ObjectProperty),
        (EX.plain, RDF.type, OWL.ObjectProperty),
    )
    profile = _profile(onto, Graph())
    assert _term(profile, EX.note, "property")["annotation_only"] is True
    assert _term(profile, EX.mixed, "property")["annotation_only"] is False
    assert _term(profile, EX.plain, "property")["annotation_only"] is False


def test_classes_are_never_annotation_only() -> None:
    onto = graph((EX.C, RDF.type, OWL.Class))
    assert _term(_profile(onto, Graph()), EX.C, "class")["annotation_only"] is False


def test_declared_types_are_sorted_iris() -> None:
    onto = graph(
        (EX.p, RDF.type, OWL.FunctionalProperty),
        (EX.p, RDF.type, OWL.ObjectProperty),
        (EX.C, RDF.type, OWL.Class),
        (EX.R, RDF.type, RDFS.Class),
        (EX.R, RDF.type, OWL.Class),
    )
    profile = _profile(onto, Graph())
    assert _term(profile, EX.p, "property")["declared_types"] == sorted(
        [str(OWL.FunctionalProperty), str(OWL.ObjectProperty)]
    )
    assert _term(profile, EX.C, "class")["declared_types"] == [str(OWL.Class)]
    assert _term(profile, EX.R, "class")["declared_types"] == sorted([str(OWL.Class), str(RDFS.Class)])


def test_declared_types_are_empty_for_undeclared_and_domain_only_terms() -> None:
    onto = graph((EX.p, RDFS.domain, EX.A))
    profile = _profile(onto, graph((EX.a, RDF.type, EX.Ext), (EX.a, EX.q, EX.b)))
    assert _term(profile, EX.p, "property")["declared"] is True
    assert _term(profile, EX.p, "property")["declared_types"] == []
    assert _term(profile, EX.Ext, "class")["declared_types"] == []
    assert _term(profile, EX.q, "property")["declared_types"] == []


def test_sources_are_left_for_the_pipeline_to_fill() -> None:
    onto = graph((EX.C, RDF.type, OWL.Class), (EX.p, RDF.type, OWL.ObjectProperty))
    profile = _profile(onto, graph((EX.a, RDF.type, EX.C), (EX.a, EX.p, EX.b)))
    assert all(t["sources"] is None for t in profile["terms"])
    assert profile["terms"]


# --- observed only in metadata -------------------------------------------------------------


def test_declared_unused_term_seen_as_subject_or_object_is_observed_only_in_metadata() -> None:
    onto = graph(
        (EX.C, RDF.type, OWL.Class),
        (EX.D, RDF.type, OWL.Class),
        (EX.E, RDF.type, OWL.Class),
        (EX.p, RDF.type, OWL.ObjectProperty),
        (EX.q, RDF.type, OWL.ObjectProperty),
    )
    data = graph(
        (EX.C, RDFS.label, Literal("C")),  # as subject
        (EX.x, EX.rel, EX.D),  # as object of a non-type triple
        (EX.x, EX.q, EX.p),  # q is used; p only appears as an object
    )
    profile = _profile(onto, data)
    assert _term(profile, EX.C, "class")["observed_only_in_metadata"] is True
    assert _term(profile, EX.D, "class")["observed_only_in_metadata"] is True
    assert _term(profile, EX.E, "class")["observed_only_in_metadata"] is False
    assert _term(profile, EX.p, "property")["observed_only_in_metadata"] is True
    assert _term(profile, EX.q, "property")["observed_only_in_metadata"] is False  # really used


def test_undeclared_and_used_terms_are_not_observed_only_in_metadata() -> None:
    onto = graph((EX.C, RDF.type, OWL.Class))
    profile = _profile(onto, graph((EX.a, RDF.type, EX.C), (EX.a, EX.p, EX.C)))
    assert _term(profile, EX.C, "class")["observed_only_in_metadata"] is False
    assert _term(profile, EX.p, "property")["observed_only_in_metadata"] is False


# --- adoption section ----------------------------------------------------------------------


def _adoption_fixture() -> tuple[Graph, Graph]:
    onto = graph(
        (EX.A, RDF.type, OWL.Class),
        (EX.B, RDF.type, OWL.Class),
        (EX.Dep, RDF.type, OWL.Class),
        (EX.Dep, OWL.deprecated, Literal(True)),
        (EX.Abs, RDF.type, OWL.Class),
        (EX.p, RDF.type, OWL.ObjectProperty),
        (EX.q, RDF.type, OWL.ObjectProperty),
        (EX.r, RDF.type, OWL.ObjectProperty),
        (EX.r, OWL.deprecated, Literal(True)),
    )
    data = graph(
        (EX.x, RDF.type, EX.A),
        (EX.y, RDF.type, EX.A),
        (EX.z, RDF.type, EX.Ext),
        (EX.x, EX.p, EX.y),
        (EX.y, EX.p, EX.z),
        (EX.x, EX.ext, EX.z),
    )
    return onto, data


def test_class_adoption_by_term_and_by_volume() -> None:
    onto, data = _adoption_fixture()
    classes = _profile(onto, data, options=_abstract(EX.Abs))["adoption"]["classes"]
    assert classes["eligible_declared"] == 2  # A, B
    assert classes["observed_declared"] == 1
    assert classes["adoption_rate_by_term"] == 0.5
    assert classes["adoption_rate_by_volume"] == pytest.approx(2 / 3)  # 2 of 3 rdf:type assertions use a declared class
    assert classes["never_observed"] == {"count": 1, "terms": [str(EX.B)], "truncated": False}
    assert classes["excluded_deprecated"] == 1
    assert classes["excluded_abstract"] == 1
    assert classes["observed_only_in_metadata"] == 0


def test_property_adoption_by_term_and_by_volume() -> None:
    onto, data = _adoption_fixture()
    props = _profile(onto, data)["adoption"]["properties"]
    assert props["eligible_declared"] == 2  # p, q (r is deprecated)
    assert props["observed_declared"] == 1
    assert props["adoption_rate_by_term"] == 0.5
    assert props["adoption_rate_by_volume"] == pytest.approx(2 / 3)  # 2 of 3 non-type triples
    assert props["never_observed"] == {"count": 1, "terms": [str(EX.q)], "truncated": False}
    assert props["excluded_deprecated"] == 1
    assert props["excluded_abstract"] == 0


def test_include_deprecated_puts_deprecated_terms_back_in_the_eligible_set() -> None:
    onto, data = _adoption_fixture()
    profile = _profile(onto, data, include_deprecated=True)
    classes = profile["adoption"]["classes"]
    assert classes["eligible_declared"] == 4  # A, B, Dep, Abs (no abstract set given)
    assert classes["never_observed"]["terms"] == sorted([str(EX.B), str(EX.Dep), str(EX.Abs)])
    assert classes["excluded_deprecated"] == 0
    assert profile["adoption"]["properties"]["eligible_declared"] == 3


def test_abstract_terms_never_inflate_never_observed_even_with_include_deprecated() -> None:
    onto, data = _adoption_fixture()
    options = ProfileOptions(include_deprecated=True, abstract_terms=frozenset({str(EX.Abs)}))
    classes = _profile(onto, data, options=options)["adoption"]["classes"]
    assert str(EX.Abs) not in classes["never_observed"]["terms"]
    assert classes["excluded_abstract"] == 1


def test_adoption_rates_are_none_without_eligible_terms_or_volume() -> None:
    adoption = _profile(Graph(), Graph())["adoption"]
    for kind in ("classes", "properties"):
        assert adoption[kind]["eligible_declared"] == 0
        assert adoption[kind]["observed_declared"] == 0
        assert adoption[kind]["adoption_rate_by_term"] is None
        assert adoption[kind]["adoption_rate_by_volume"] is None
        assert adoption[kind]["never_observed"] == {"count": 0, "terms": [], "truncated": False}


def test_volume_rate_is_none_when_data_has_no_type_assertions() -> None:
    onto = graph((EX.A, RDF.type, OWL.Class))
    assert _profile(onto, graph((EX.a, EX.p, EX.b)))["adoption"]["classes"]["adoption_rate_by_volume"] is None


def test_never_observed_list_is_sorted_and_capped_at_one_hundred() -> None:
    onto = graph(*[(EX[f"C{i:03d}"], RDF.type, OWL.Class) for i in range(150)])
    never = _profile(onto, Graph())["adoption"]["classes"]["never_observed"]
    assert never["count"] == 150
    assert never["truncated"] is True
    assert never["terms"] == [str(EX[f"C{i:03d}"]) for i in range(100)]


def test_never_observed_at_exactly_the_cap_is_not_truncated() -> None:
    onto = graph(*[(EX[f"C{i:03d}"], RDF.type, OWL.Class) for i in range(100)])
    never = _profile(onto, Graph())["adoption"]["classes"]["never_observed"]
    assert never["count"] == 100
    assert len(never["terms"]) == 100
    assert never["truncated"] is False


def test_adoption_counts_observed_only_in_metadata_separately_from_never_observed() -> None:
    onto = graph((EX.C, RDF.type, OWL.Class), (EX.p, RDF.type, OWL.ObjectProperty))
    data = graph((EX.C, RDFS.label, Literal("C")), (EX.a, EX.q, EX.p))
    adoption = _profile(onto, data)["adoption"]
    assert adoption["classes"]["observed_only_in_metadata"] == 1
    assert adoption["properties"]["observed_only_in_metadata"] == 1
    assert adoption["classes"]["never_observed"]["count"] == 1  # still not observed as used


def test_declared_class_entity_rate() -> None:
    onto = graph((EX.A, RDF.type, OWL.Class))
    data = graph(
        (EX.x, RDF.type, EX.A),
        (EX.y, RDF.type, EX.Ext),
        (EX.z, RDF.type, EX.A),
        (EX.z, RDF.type, EX.Ext),
        (EX.u, EX.p, EX.x),  # untyped: not a typed entity
    )
    assert _profile(onto, data)["adoption"]["declared_class_entity_rate"] == pytest.approx(2 / 3)


def test_declared_class_entity_rate_is_none_without_typed_entities() -> None:
    onto = graph((EX.A, RDF.type, OWL.Class))
    assert _profile(onto, Graph())["adoption"]["declared_class_entity_rate"] is None
    assert _profile(onto, graph((EX.a, EX.p, BNode())))["adoption"]["declared_class_entity_rate"] is None


def test_volume_rate_counts_observed_deprecated_classes() -> None:
    onto = graph(
        (EX.A, RDF.type, OWL.Class),
        (EX.Dep, RDF.type, OWL.Class),
        (EX.Dep, OWL.deprecated, Literal(True)),
    )
    data = graph((EX.x, RDF.type, EX.A), (EX.y, RDF.type, EX.Dep), (EX.z, RDF.type, EX.Dep), (EX.w, RDF.type, EX.Ext))
    classes = _profile(onto, data)["adoption"]["classes"]
    assert classes["eligible_declared"] == 1  # eligibility excludes Dep ...
    assert classes["adoption_rate_by_volume"] == pytest.approx(3 / 4)  # ... but volume measures usage
