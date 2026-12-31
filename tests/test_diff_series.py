"""Per-source drift, source/tenant attribution and term history across a series (contract phase A)."""

import copy
import json
from typing import Any

import pytest

from ontolint_profile.diff import check_comparable, diff_profiles, regression_report

Profile = dict[str, Any]


def term(name: str, kind: str = "class", count: int = 1) -> dict[str, Any]:
    return {"term": name, "kind": kind, "declared": True, "assertion_count": count}


def source(
    triples: int,
    *,
    undeclared: int = 0,
    violation: float | None = None,
    with_domain_range: bool = True,
) -> dict[str, Any]:
    entry: dict[str, Any] = {"triples": triples, "undeclared_class_count": undeclared}
    if with_domain_range:
        entry["domain_range"] = {"domain": {"violation_rate": violation}, "range": {"violation_rate": None}}
    return entry


def make(
    *,
    terms: list[dict[str, Any]] | None = None,
    sources: dict[str, Any] | None = None,
    provenance: bool = True,
    **context: Any,
) -> Profile:
    ctx: dict[str, Any] = {
        "schema_version": "1",
        "profiler_version": "0.1.0",
        "ontology": {"identifier": "o", "digest": "sha256:o1", "format": "turtle"},
        "dataset": {"identifier": "d", "digest": "sha256:d1", "format": "turtle"},
        "reasoning": "none",
        "input_inference": "none",
        "lexical_validation": "exact",
        "data_status": "asserted",
        "excluded_namespaces": [],
        "excluded_predicates": ["http://www.w3.org/1999/02/22-rdf-syntax-ns#type"],
        "named_graph_scope": "single_graph",
        "sample": None,
        "completeness": "complete_input",
    }
    ctx.update(context)
    profile: Profile = {
        "context": ctx,
        "graph": {"triples": 10, "subjects": 5, "predicates": 3, "objects": 8, "typed_subjects": 4},
        "undeclared_classes": [],
        "undeclared_predicates": [],
        "provenance": {"sources": sources if sources is not None else {}} if provenance else None,
    }
    if terms is not None:
        profile["terms"] = terms
    return profile


def with_ctx(key: str, value: Any) -> Profile:
    profile = make()
    profile["context"][key] = value
    return profile


# ------------------------------------------------------------ drift sources


def test_drift_sources_not_evaluable_without_provenance() -> None:
    for before, after in ((make(provenance=False), make()), (make(), make(provenance=False))):
        result = diff_profiles(before, after)["drift"]["sources"]
        assert result["status"] == "not_evaluable"
        assert isinstance(result["reason"], str)
        assert result["reason"]


def test_drift_sources_added_removed_triple_share() -> None:
    before = make(sources={"alpha": source(60), "beta": source(40), "gone": source(0)})
    after = make(sources={"alpha": source(30), "beta": source(30), "new": source(40)})
    result = diff_profiles(before, after)["drift"]["sources"]
    assert result["status"] == "evaluated"
    assert result["added"] == ["new"]
    assert result["removed"] == ["gone"]
    share = result["triple_share"]
    assert share["alpha"]["before"] == pytest.approx(0.6)
    assert share["alpha"]["after"] == pytest.approx(0.3)
    assert share["alpha"]["delta"] == pytest.approx(-0.3)
    assert share["beta"]["delta"] == pytest.approx(-0.1)
    assert set(share) == {"alpha", "beta", "gone", "new"}  # union of sources
    assert share["gone"] == {"before": 0.0, "after": None, "delta": None}
    assert share["new"] == {"before": None, "after": pytest.approx(0.4), "delta": None}
    # added/removed sources never appear in the per-source delta maps (no invented 0)
    assert "new" not in result["undeclared_class_count"]
    assert "gone" not in result["undeclared_class_count"]
    assert "new" not in result["domain_violation_rate"]
    assert "gone" not in result["domain_violation_rate"]


def test_triple_share_none_when_total_zero() -> None:
    before = make(sources={"alpha": source(0)})
    after = make(sources={"alpha": source(5)})
    share = diff_profiles(before, after)["drift"]["sources"]["triple_share"]["alpha"]
    assert share["before"] is None
    assert share["after"] == pytest.approx(1.0)
    assert share["delta"] is None


def test_undeclared_class_delta_and_domain_violation_delta() -> None:
    before = make(sources={"alpha": source(10, undeclared=1, violation=0.1), "beta": source(10, violation=None)})
    after = make(sources={"alpha": source(10, undeclared=4, violation=0.4), "beta": source(10, violation=0.2)})
    result = diff_profiles(before, after)["drift"]["sources"]
    # same {before, after, delta} shape as every sibling in the block
    assert result["undeclared_class_count"]["alpha"] == {"before": 1, "after": 4, "delta": 3}
    assert result["undeclared_class_count"]["beta"] == {"before": 0, "after": 0, "delta": 0}
    alpha = result["domain_violation_rate"]["alpha"]
    assert (alpha["before"], alpha["after"]) == (0.1, 0.4)
    assert alpha["delta"] == pytest.approx(0.3)
    beta = result["domain_violation_rate"]["beta"]
    assert beta == {"before": None, "after": 0.2, "delta": None}


def test_domain_violation_delta_none_safe_when_domain_range_absent() -> None:
    before = make(sources={"alpha": source(10, with_domain_range=False)})
    after = make(sources={"alpha": source(10, violation=0.5)})
    delta = diff_profiles(before, after)["drift"]["sources"]["domain_violation_rate"]["alpha"]
    assert delta == {"before": None, "after": 0.5, "delta": None}


def test_drift_sources_empty_provenance_is_evaluated_and_empty() -> None:
    result = diff_profiles(make(), make())["drift"]["sources"]
    assert result["status"] == "evaluated"
    assert result["added"] == [] and result["removed"] == []
    assert result["triple_share"] == {}


def test_drift_sources_json_deterministic_inputs_unmutated() -> None:
    before = make(sources={"b": source(1), "a": source(2)})
    after = make(sources={"a": source(3), "b": source(4)})
    snapshot = (copy.deepcopy(before), copy.deepcopy(after))
    first = diff_profiles(before, after)
    assert (before, after) == snapshot
    assert json.dumps(first, sort_keys=True) == json.dumps(diff_profiles(before, after), sort_keys=True)
    assert list(first["drift"]["sources"]["triple_share"]) == ["a", "b"]
    assert "score" not in json.dumps(first).lower()


# --------------------------------------------------------------- attribution


@pytest.mark.parametrize("key", ["source_system", "tenant"])
def test_attribution_source_system_and_tenant(key: str) -> None:
    changed = diff_profiles(with_ctx(key, "x"), with_ctx(key, "y"))["attribution"]
    assert changed[key] == "changed"
    same = diff_profiles(with_ctx(key, "x"), with_ctx(key, "x"))["attribution"]
    assert same[key] == "unchanged"
    assert diff_profiles(make(), with_ctx(key, "x"))["attribution"][key] == "unknown"
    assert diff_profiles(with_ctx(key, "x"), make())["attribution"][key] == "unknown"
    assert diff_profiles(make(), make())["attribution"][key] == "unknown"


def test_attribution_mapper_still_uses_pipeline_version() -> None:
    attribution = diff_profiles(make(pipeline_version="1"), make(pipeline_version="2"))["attribution"]
    assert attribution["mapper"] == "changed"
    assert attribution["ontology"] == "unchanged"


@pytest.mark.parametrize("key", ["source_system", "tenant"])
def test_changed_source_system_or_tenant_warns_but_stays_comparable(key: str) -> None:
    result = check_comparable(with_ctx(key, "x"), with_ctx(key, "y"))
    assert result["comparable"] is True
    assert result["reasons"] == []
    assert any(key in w for w in result["warnings"])
    assert not any(key in w for w in check_comparable(with_ctx(key, "x"), with_ctx(key, "x"))["warnings"])


def test_time_window_difference_is_a_warning_only() -> None:
    before = make(time_window={"start": "2026-01-01", "end": "2026-01-31"})
    after = make(time_window={"start": "2026-01-01", "end": "2026-03-31"})
    result = check_comparable(before, after)
    assert result["comparable"] is True
    assert result["reasons"] == []
    assert "time window differs" in result["warnings"]
    assert "time window differs" not in check_comparable(before, copy.deepcopy(before))["warnings"]
    assert "time window differs" not in check_comparable(make(), make())["warnings"]


def test_diff_surfaces_new_warnings() -> None:
    result = diff_profiles(make(tenant="x"), make(tenant="y"))
    assert result["comparable"] is True
    assert any("tenant" in w for w in result["warnings"])


def test_distribution_limit_difference_is_a_warning() -> None:
    before = make()
    after = make()
    before["context"]["distribution_limit"] = 10
    after["context"]["distribution_limit"] = 3
    result = diff_profiles(before, after)
    assert result["comparable"] is True
    assert any("distribution limit differs" in warning for warning in result["warnings"])


# ------------------------------------------------------------- term history


def series() -> list[Profile]:
    return [
        make(terms=[term("C"), term("p", "property"), term("only0")]),
        make(terms=[term("C"), term("p", "property")]),
        make(terms=[term("C", count=0), term("p", "property")]),  # explicit zero: a gap
        make(terms=[term("C"), term("p", "property"), term("late")]),
    ]


def test_term_history_basic_shape() -> None:
    history = regression_report(series())["term_history"]
    assert list(history) == sorted(history)
    assert set(history) == {"C", "p", "only0", "late"}
    assert history["C"] == {
        "kind": "class",
        "first_seen_index": 0,
        "last_seen_index": 3,
        "observed_in": 3,
        "gaps": [2],
        "excluded_in": [],
    }
    assert history["p"] == {
        "kind": "property",
        "first_seen_index": 0,
        "last_seen_index": 3,
        "observed_in": 4,
        "gaps": [],
        "excluded_in": [],
    }
    assert history["late"]["first_seen_index"] == 3
    assert history["late"]["gaps"] == []


def test_term_absent_from_profile_counts_as_gap_only_before_last_seen() -> None:
    history = regression_report(series())["term_history"]
    assert history["only0"] == {
        "kind": "class",
        "first_seen_index": 0,
        "last_seen_index": 0,
        "observed_in": 1,
        "gaps": [],
        "excluded_in": [],  # absence after last_seen is not a gap
    }
    profiles = [make(terms=[term("t")]), make(terms=[]), make(terms=[term("t")])]
    assert regression_report(profiles)["term_history"]["t"]["gaps"] == [1]


def test_terms_became_unused_and_reappeared() -> None:
    report = regression_report(series())
    assert report["terms_became_unused"] == ["only0"]
    assert report["terms_reappeared"] == ["C"]


def test_term_never_asserted_is_not_in_history() -> None:
    report = regression_report([make(terms=[term("z", count=0)]), make(terms=[term("z", count=0)])])
    assert report["term_history"] == {}
    assert report["terms_became_unused"] == []
    assert report["terms_reappeared"] == []


def test_single_profile_series() -> None:
    report = regression_report([make(terms=[term("C")])])
    assert report["term_history"]["C"] == {
        "kind": "class",
        "first_seen_index": 0,
        "last_seen_index": 0,
        "observed_in": 1,
        "gaps": [],
        "excluded_in": [],
    }
    assert report["terms_became_unused"] == []
    assert report["terms_reappeared"] == []


def test_empty_series_has_empty_history() -> None:
    report = regression_report([])
    assert report["term_history"] == {}
    assert report["terms_became_unused"] == []
    assert report["terms_reappeared"] == []


def test_term_history_not_evaluable_without_terms_listing() -> None:
    report = regression_report([make(terms=[term("C")]), make()])  # second profile has no "terms"
    history = report["term_history"]
    assert history["status"] == "not_evaluable"
    assert isinstance(history["reason"], str)
    assert history["reason"]
    assert report["terms_became_unused"] == history
    assert report["terms_reappeared"] == history


def test_term_history_indices_are_input_positions_across_gaps_in_comparability() -> None:
    profiles = [
        make(terms=[term("C")]),
        make(terms=[term("C")], schema_version="2"),  # non-comparable boundary
        make(terms=[term("C")], schema_version="2"),
    ]
    report = regression_report(profiles)
    assert report["non_comparable_pairs"]
    assert report["term_history"]["C"]["last_seen_index"] == 2
    assert report["term_history"]["C"]["observed_in"] == 3


def test_freshness_and_staleness_stay_not_evaluable() -> None:
    report = regression_report(series())
    for pair in report["pairs"]:
        freshness = pair["churn"]["freshness"]
        assert freshness["status"] == "not_evaluable"
        assert freshness["reason"]
        stale = pair["churn"]["stale_data_rate"]
        assert stale["status"] == "not_evaluable"
        assert isinstance(stale["reason"], str)
        assert stale["reason"]


def test_regression_report_unmutated_deterministic_json_no_score() -> None:
    profiles = series()
    snapshot = copy.deepcopy(profiles)
    first = regression_report(profiles)
    assert profiles == snapshot
    assert json.dumps(first, sort_keys=True) == json.dumps(regression_report(profiles), sort_keys=True)
    assert {"pairs", "segments", "series", "change_points", "non_comparable_pairs"} <= set(first)
    assert "score" not in json.dumps(first).lower()
