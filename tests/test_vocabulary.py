"""Metric families 2-4: vocabulary adoption, class and property population."""

from typing import Any

import pytest
from rdflib import RDF, RDFS, Literal
from rdflib.namespace import OWL, XSD

from ontolint_profile import PopulationProfile, profile_population
from tests.conftest import EX, graph


def _terms(profile: PopulationProfile, kind: str) -> dict[str, dict[str, Any]]:
    return {t["term"]: t for t in profile.as_dict()["terms"] if t["kind"] == kind}


def test_term_status_distinguishes_observed_unused_and_undeclared() -> None:
    ontology = graph((EX.Used, RDF.type, OWL.Class), (EX.Unused, RDF.type, OWL.Class))
    data = graph((EX.a, RDF.type, EX.Used), (EX.b, RDF.type, EX.External))
    classes = _terms(profile_population(ontology, data), "class")
    assert classes[str(EX.Used)]["status"] == "observed_valid"
    assert classes[str(EX.Used)]["declared"] is True
    assert classes[str(EX.Unused)]["status"] == "not_observed"
    assert classes[str(EX.Unused)]["assertion_count"] == 0
    # An external vocabulary term is unknown, never 'invalid'.
    assert classes[str(EX.External)]["status"] == "observed_unknown"
    assert classes[str(EX.External)]["declared"] is False


def test_no_status_claims_invalidity_in_phase_one() -> None:
    ontology = graph((EX.p, RDF.type, OWL.ObjectProperty), (EX.p, RDFS.domain, EX.A))
    data = graph((EX.x, RDF.type, EX.B), (EX.x, EX.p, EX.y), (EX.x, EX.q, EX.y))
    statuses = {t["status"] for t in profile_population(ontology, data).as_dict()["terms"]}
    assert "observed_invalid" not in statuses  # domain/range evaluation is Phase 2


def test_class_counts() -> None:
    ontology = graph((EX.C, RDF.type, OWL.Class), (EX.D, RDF.type, OWL.Class))
    data = graph((EX.a, RDF.type, EX.C), (EX.b, RDF.type, EX.C), (EX.a, RDF.type, EX.D))
    classes = _terms(profile_population(ontology, data), "class")
    assert classes[str(EX.C)]["assertion_count"] == 2
    assert classes[str(EX.C)]["distinct_entity_count"] == 2
    assert classes[str(EX.D)]["distinct_entity_count"] == 1
    assert classes[str(EX.C)]["inferred_count"] == 0


def test_multi_typed_entity_is_counted_once_as_typed() -> None:
    ontology = graph((EX.C, RDF.type, OWL.Class), (EX.D, RDF.type, OWL.Class))
    data = graph((EX.a, RDF.type, EX.C), (EX.a, RDF.type, EX.D))
    profile = profile_population(ontology, data).as_dict()
    assert profile["graph"]["typed_subjects"] == 1
    assert sum(t["assertion_count"] for t in profile["terms"] if t["kind"] == "class") == 2


def test_deprecated_class_does_not_inflate_unused_rate_by_default() -> None:
    ontology = graph(
        (EX.Live, RDF.type, OWL.Class),
        (EX.Old, RDF.type, OWL.Class),
        (EX.Old, OWL.deprecated, Literal(True)),
    )
    data = graph((EX.a, RDF.type, EX.Other))
    default = profile_population(ontology, data)
    assert default.unused_classes == (str(EX.Live),)
    assert _terms(default, "class")[str(EX.Old)]["deprecated"] is True
    assert _terms(default, "class")[str(EX.Old)]["status"] == "excluded_by_scope"
    explicit = profile_population(ontology, data, include_deprecated=True)
    assert explicit.unused_classes == (str(EX.Live), str(EX.Old))
    assert _terms(explicit, "class")[str(EX.Old)]["status"] == "not_observed"


def test_deprecated_but_observed_term_stays_observed() -> None:
    ontology = graph((EX.Old, RDF.type, OWL.Class), (EX.Old, OWL.deprecated, Literal(True)))
    data = graph((EX.a, RDF.type, EX.Old))
    assert _terms(profile_population(ontology, data), "class")[str(EX.Old)]["status"] == "observed_valid"


def test_property_counts_and_object_kind_split() -> None:
    ontology = graph((EX.p, RDF.type, OWL.DatatypeProperty))
    data = graph(
        (EX.a, EX.p, Literal("x")),
        (EX.b, EX.p, Literal("x")),
        (EX.b, EX.p, EX.res),
    )
    p = _terms(profile_population(ontology, data), "property")[str(EX.p)]
    assert p["assertion_count"] == 3
    assert p["distinct_subject_count"] == 2
    assert p["distinct_object_count"] == 2
    assert p["literal_count"] == 2
    assert p["resource_count"] == 1
    assert p["status"] == "observed_valid"


def test_property_values_per_subject_distribution_shows_the_tail() -> None:
    triples = [(EX.big, EX.p, Literal(i)) for i in range(50)]
    triples += [(getattr(EX, f"s{i}"), EX.p, Literal("v")) for i in range(49)]
    p = _terms(profile_population(graph((EX.p, RDF.type, RDF.Property)), graph(*triples)), "property")[str(EX.p)]
    dist = p["values_per_subject"]
    assert dist["count"] == 50
    assert dist["median"] == 1
    assert dist["max"] == 50
    assert dist["p99"] == 50  # nearest rank ceil(0.99*50)=50
    assert p["multi_value_subject_count"] == 1
    assert p["single_value_subject_count"] == 49


def test_zero_value_rate_is_null_without_an_applicable_population() -> None:
    p = _terms(profile_population(graph((EX.p, RDF.type, RDF.Property)), graph((EX.a, EX.p, EX.b))), "property")
    assert p[str(EX.p)]["zero_value_rate"] is None  # no declared domain, so no population to measure against
    assert p[str(EX.p)]["zero_value_applicability"] == "not_applicable"


def test_datatype_and_language_distribution() -> None:
    data = graph(
        (EX.a, EX.p, Literal("1", datatype=XSD.integer)),
        (EX.b, EX.p, Literal("2", datatype=XSD.integer)),
        (EX.c, EX.p, Literal("plain")),
        (EX.d, EX.p, Literal("bonjour", lang="fr")),
        (EX.e, EX.p, Literal("hello", lang="en")),
    )
    p = _terms(profile_population(graph((EX.p, RDF.type, RDF.Property)), data), "property")[str(EX.p)]
    assert p["datatypes"] == {
        str(XSD.integer): 2,
        str(XSD.string): 1,  # RDF 1.1: a plain literal is xsd:string
        str(RDF.langString): 2,
    }
    assert p["languages"] == {"en": 1, "fr": 1}


def test_rdf_type_is_not_reported_as_a_property() -> None:
    profile = profile_population(graph(), graph((EX.a, RDF.type, EX.C)))
    assert str(RDF.type) not in {t["term"] for t in profile.as_dict()["terms"]}


def test_terms_are_stably_ordered() -> None:
    ontology = graph((EX.B, RDF.type, OWL.Class), (EX.A, RDF.type, OWL.Class), (EX.z, RDF.type, RDF.Property))
    data = graph((EX.x, RDF.type, EX.C))
    terms = profile_population(ontology, data).as_dict()["terms"]
    keys = [(t["kind"], t["term"]) for t in terms]
    assert keys == sorted(keys)


@pytest.mark.parametrize("include_terms", [True, False])
def test_include_terms_toggles_inventory_but_keeps_aggregates(include_terms: bool) -> None:
    ontology = graph((EX.C, RDF.type, OWL.Class), (EX.U, RDF.type, OWL.Class))
    profile = profile_population(ontology, graph((EX.a, RDF.type, EX.C)), include_terms=include_terms)
    d = profile.as_dict()
    assert bool(d["terms"]) is include_terms
    assert tuple(d["unused_classes"]) == (str(EX.U),)
    assert d["graph"]["triples"] == 1
