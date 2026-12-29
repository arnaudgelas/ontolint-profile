"""``diff`` names per-source drift after the quantity, not the change (#47)."""

from typing import Any

from ontolint_profile.diff import diff_profiles, regression_report


def _profile(undeclared: int, rate: float | None) -> dict[str, Any]:
    source = {"triples": 4, "undeclared_class_count": undeclared, "domain_range": {"domain": {"violation_rate": rate}}}
    return {"context": {"schema_version": "4"}, "provenance": {"sources": {"crm": source}}}


def test_the_keys_are_named_after_the_quantity_and_hold_before_after_delta() -> None:
    sources = diff_profiles(_profile(1, 0.5), _profile(3, 0.25), force=True)["drift"]["sources"]
    assert set(sources) == {
        "status",
        "added",
        "removed",
        "triple_share",
        "undeclared_class_count",
        "domain_violation_rate",
    }
    assert sources["undeclared_class_count"] == {"crm": {"before": 1, "after": 3, "delta": 2}}
    assert sources["domain_violation_rate"] == {"crm": {"before": 0.5, "after": 0.25, "delta": -0.25}}


def test_an_unavailable_rate_stays_null_under_the_new_name() -> None:
    sources = diff_profiles(_profile(0, None), _profile(0, 0.25), force=True)["drift"]["sources"]
    assert sources["domain_violation_rate"] == {"crm": {"before": None, "after": 0.25, "delta": None}}


def test_a_source_on_one_side_only_has_no_per_source_entry() -> None:
    after = _profile(2, 0.5)
    after["provenance"]["sources"] = {"erp": after["provenance"]["sources"]["crm"]}
    sources = diff_profiles(_profile(1, 0.5), after, force=True)["drift"]["sources"]
    assert sources["undeclared_class_count"] == {}
    assert sources["domain_violation_rate"] == {}


def test_regression_pairs_use_the_new_names() -> None:
    complete = _profile(1, 0.5)
    complete["context"].update(
        reasoning="none",
        input_inference="unknown",
        data_status="unknown",
        lexical_validation="exact",
        completeness="complete",
        named_graph_scope="named_graphs",
        excluded_namespaces=[],
        excluded_predicates=[],
    )
    pair = regression_report([complete, complete])["pairs"][0]
    assert pair["drift"]["sources"]["undeclared_class_count"] == {"crm": {"before": 1, "after": 1, "delta": 0}}
    assert pair["drift"]["sources"]["domain_violation_rate"] == {"crm": {"before": 0.5, "after": 0.5, "delta": 0.0}}
