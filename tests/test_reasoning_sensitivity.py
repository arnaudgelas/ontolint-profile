"""Found on real data (FOAF + a FOAF card): asserted-mode violations that subclass reasoning would resolve.

A dataset typed foaf:Person that uses a property whose domain is foaf:Agent has no violation, but asserted mode cannot
see the hierarchy. The profile must say how many 'incompatible' results depend on that, in either mode.
"""

import json
from typing import Any

import pytest
from rdflib import RDF, RDFS, Graph
from rdflib.namespace import OWL

from ontolint_profile import profile_population
from tests.conftest import EX, graph


def _ontology() -> Graph:
    return graph(
        (EX.Animal, RDF.type, OWL.Class),
        (EX.Dog, RDF.type, OWL.Class),
        (EX.Dog, RDFS.subClassOf, EX.Animal),
        (EX.Plant, RDF.type, OWL.Class),
        (EX.eats, RDF.type, OWL.ObjectProperty),
        (EX.eats, RDFS.domain, EX.Animal),
        (EX.eats, RDFS.range, EX.Animal),
    )


def _data() -> Graph:
    return graph(
        (EX.rex, RDF.type, EX.Dog),  # a Dog is an Animal: only reasoning can tell
        (EX.rex, EX.eats, EX.bone),
        (EX.bone, RDF.type, EX.Dog),
        (EX.fern, RDF.type, EX.Plant),  # a Plant is never an Animal: a real violation either way
        (EX.fern, EX.eats, EX.rex),
        (EX.ghost, EX.eats, EX.rex),  # untyped subject: unknown in both modes
    )


def _sensitivity(mode: str = "asserted") -> dict[str, Any]:
    profile = profile_population(_ontology(), _data(), reasoning=mode)  # type: ignore[arg-type]
    return profile.as_dict()["semantic"]["reasoning_sensitivity"]


@pytest.mark.parametrize("mode", ["asserted", "rdfs"])
def test_both_views_are_reported_whichever_mode_was_run(mode: str) -> None:
    domain = _sensitivity(mode)["domain"]
    assert domain["incompatible_asserted"] == 2  # rex eats, and fern eats
    assert domain["incompatible_rdfs"] == 1  # only fern is really wrong
    assert domain["resolved_by_subclass_reasoning"] == 1


def test_range_is_reported_too() -> None:
    range_ = _sensitivity()["range"]
    assert range_["incompatible_asserted"] == 3  # the objects bone, rex and rex are all only Dogs
    assert range_["incompatible_rdfs"] == 0  # and a Dog is an Animal
    assert range_["resolved_by_subclass_reasoning"] == 3


def test_a_genuine_violation_is_never_resolved_away() -> None:
    domain = _sensitivity()["domain"]
    assert domain["incompatible_rdfs"] >= 1
    assert domain["resolved_by_subclass_reasoning"] < domain["incompatible_asserted"]


def test_unknown_does_not_change_with_reasoning() -> None:
    domain = _sensitivity()["domain"]
    assert domain["unknown_asserted"] == domain["unknown_rdfs"] == 1  # ghost is untyped either way


def test_status_and_evaluation_are_labelled() -> None:
    result = _sensitivity()
    assert result["status"] == "evaluated"
    assert "rdfs:subClassOf" in result["basis"]


def test_the_main_results_still_follow_the_requested_mode() -> None:
    asserted = profile_population(_ontology(), _data()).as_dict()["semantic"]["domain_range"]["domain"]
    rdfs = profile_population(_ontology(), _data(), reasoning="rdfs").as_dict()["semantic"]["domain_range"]["domain"]
    assert (asserted["incompatible"], rdfs["incompatible"]) == (2, 1)


def test_without_a_hierarchy_there_is_nothing_to_resolve_and_no_second_pass() -> None:
    flat = graph((EX.A, RDF.type, OWL.Class), (EX.p, RDFS.domain, EX.A))
    result = profile_population(flat, graph((EX.x, RDF.type, EX.A), (EX.x, EX.p, EX.y))).as_dict()
    sensitivity = result["semantic"]["reasoning_sensitivity"]
    assert sensitivity["status"] == "not_applicable"
    assert "subClassOf" in sensitivity["reason"]
    assert "domain" not in sensitivity


def test_no_data_gives_none_not_zero_where_a_rate_would_be_undefined() -> None:
    result = profile_population(_ontology(), Graph()).as_dict()["semantic"]["reasoning_sensitivity"]
    assert result["status"] == "evaluated"
    assert result["domain"]["resolved_share"] is None


def test_share_of_asserted_violations_that_reasoning_resolves() -> None:
    domain = _sensitivity()["domain"]
    assert domain["resolved_share"] == pytest.approx(0.5)  # 1 of the 2 asserted-mode violations


def test_deterministic_json_and_no_score() -> None:
    first = json.dumps(_sensitivity(), sort_keys=True, allow_nan=False)
    assert first == json.dumps(_sensitivity(), sort_keys=True, allow_nan=False)
    assert "score" not in first


def test_unresolved_imports_do_not_hide_the_hierarchy_effect() -> None:
    ontology = _ontology()
    ontology.add((EX.onto, OWL.imports, EX.other))
    result = profile_population(ontology, _data()).as_dict()["semantic"]["reasoning_sensitivity"]
    assert result["domain"]["resolved_by_subclass_reasoning"] == 1
