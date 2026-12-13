"""A paged or omitted term inventory is not evidence that terms disappeared (found by auditing the metric catalog)."""

import copy
from typing import Any

import pytest
from rdflib import RDF, Graph
from rdflib.namespace import OWL

from ontolint_profile import ProfileOptions, profile_population
from ontolint_profile.diff import diff_profiles, regression_report
from tests.conftest import EX, graph

TERMS = 8


def _ontology() -> Graph:
    return graph(*[(EX[f"C{i}"], RDF.type, OWL.Class) for i in range(TERMS)])


def _data() -> Graph:
    return graph(*[(EX[f"x{i}"], RDF.type, EX[f"C{i}"]) for i in range(TERMS)])


def _profile(**options: Any) -> dict[str, Any]:
    return profile_population(_ontology(), _data(), options=ProfileOptions(**options)).as_dict()


FULL = _profile()
NOT_EVALUABLE = "not_evaluable"


@pytest.mark.parametrize(
    "options",
    [{"terms_limit": 2}, {"terms_offset": 1}, {"include_terms": False}],
    ids=["limit", "offset", "omitted"],
)
@pytest.mark.parametrize("side", ["after", "before"])
def test_term_level_claims_are_withheld_when_either_inventory_is_incomplete(options: dict[str, Any], side: str) -> None:
    partial = _profile(**options)
    before, after = (FULL, partial) if side == "after" else (partial, FULL)
    result = diff_profiles(before, after)
    assert result["comparable"] is True  # the graph itself is comparable
    for key in ("new_terms", "became_unused", "became_used", "adoption_velocity"):
        assert result["terms"][key]["status"] == NOT_EVALUABLE, key
    assert result["growth"]["classes"]["status"] == NOT_EVALUABLE
    assert result["growth"]["properties"]["status"] == NOT_EVALUABLE
    assert result["churn"]["terms"]["status"] == NOT_EVALUABLE
    assert result["drift"]["languages"]["status"] == NOT_EVALUABLE


def test_the_reason_says_which_side_is_incomplete() -> None:
    assert "after" in diff_profiles(FULL, _profile(terms_limit=2))["terms"]["became_unused"]["reason"]
    assert "before" in diff_profiles(_profile(terms_limit=2), FULL)["terms"]["became_unused"]["reason"]


def test_what_does_not_depend_on_the_inventory_is_still_reported() -> None:
    result = diff_profiles(FULL, _profile(terms_limit=2))
    assert result["growth"]["graph"]["triples"]["delta"] == 0
    assert isinstance(result["terms"]["new_undeclared_classes"], list)  # from the top-level lists, not from terms
    assert result["drift"]["typed_entity_rate"]["delta"] == 0


def test_a_warning_explains_it() -> None:
    warnings = diff_profiles(FULL, _profile(terms_limit=2))["warnings"]
    assert any("terms inventory is incomplete" in w for w in warnings)


def test_a_complete_page_is_complete() -> None:
    result = diff_profiles(FULL, _profile(terms_limit=TERMS + 100))
    assert isinstance(result["terms"]["became_unused"], list)
    assert result["terms"]["became_unused"] == []
    assert not any("incomplete" in w for w in result["warnings"])


def test_identical_complete_profiles_are_unchanged() -> None:
    result = diff_profiles(FULL, copy.deepcopy(FULL))
    assert result["terms"]["became_unused"] == []
    assert result["churn"]["terms"]["churn_rate"] == 0.0
    assert result["growth"]["classes"] == []


def test_profiles_without_a_page_descriptor_are_assumed_complete() -> None:
    legacy = copy.deepcopy(FULL)
    del legacy["terms_page"]
    result = diff_profiles(legacy, copy.deepcopy(legacy))
    assert result["terms"]["became_unused"] == []


def test_a_real_removal_is_still_reported_when_both_are_complete() -> None:
    smaller = profile_population(
        _ontology(), graph(*[(EX[f"x{i}"], RDF.type, EX[f"C{i}"]) for i in range(TERMS - 2)])
    ).as_dict()
    result = diff_profiles(FULL, smaller)
    assert len(result["terms"]["became_unused"]) == 2


def test_regression_reports_not_evaluable_instead_of_inventing_history() -> None:
    report = regression_report([FULL, _profile(terms_limit=2), copy.deepcopy(FULL)])
    for key in ("term_history", "terms_became_unused", "terms_reappeared"):
        assert report[key]["status"] == NOT_EVALUABLE, key
    assert len(report["pairs"]) == 2  # graph-level comparison still happens
