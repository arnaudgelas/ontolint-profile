"""Doc principles as executable checks: no score, no silent conversions, JSON-safe."""

import json
from collections.abc import Iterator
from typing import Any, cast

from rdflib import RDF, Literal
from rdflib.namespace import OWL

from ontolint_profile import profile_population
from tests.conftest import EX, graph

FORBIDDEN_KEYS = {"score", "quality", "quality_score", "grade", "health", "rating"}


def _walk_keys(value: Any) -> Iterator[Any]:
    if isinstance(value, dict):
        for k, v in cast("dict[Any, Any]", value).items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(value, (list, tuple)):
        for v in cast("list[Any]", value):
            yield from _walk_keys(v)


def _sample() -> dict[str, Any]:
    ontology = graph((EX.C, RDF.type, OWL.Class), (EX.U, RDF.type, OWL.Class), (EX.p, RDF.type, OWL.DatatypeProperty))
    data = graph((EX.a, RDF.type, EX.C), (EX.a, EX.p, Literal("x")), (EX.a, EX.q, EX.b))
    return profile_population(ontology, data).as_dict()


def test_profile_has_no_universal_score() -> None:
    assert not (set(_walk_keys(_sample())) & FORBIDDEN_KEYS)


def test_profile_is_json_serialisable_and_round_trips() -> None:
    profile = _sample()
    assert json.loads(json.dumps(profile, sort_keys=True)) == json.loads(json.dumps(profile))


def test_unused_term_is_an_observation_not_a_defect() -> None:
    profile = _sample()
    unused = next(t for t in profile["terms"] if t["term"] == str(EX.U))
    assert unused["status"] == "not_observed"
    assert "defect" not in json.dumps(profile).lower()


def test_status_values_belong_to_the_documented_model() -> None:
    allowed = {
        "observed_valid",
        "observed_invalid",
        "observed_unknown",
        "not_observed",
        "not_applicable",
        "not_evaluable",
        "excluded_by_scope",
    }
    assert {t["status"] for t in _sample()["terms"]} <= allowed


def test_profile_does_not_mutate_inputs() -> None:
    ontology = graph((EX.C, RDF.type, OWL.Class))
    data = graph((EX.a, RDF.type, EX.C))
    before = (set(ontology), set(data))
    profile_population(ontology, data)
    assert (set(ontology), set(data)) == before


def test_profile_is_deterministic() -> None:
    assert _sample() == _sample()


def test_backward_compatible_top_level_fields_remain() -> None:
    profile = _sample()
    for key in (
        "ontology_triples",
        "declared_classes",
        "declared_properties",
        "observed_classes",
        "observed_predicates",
        "unused_classes",
        "unused_properties",
        "undeclared_classes",
        "undeclared_predicates",
    ):
        assert key in profile
