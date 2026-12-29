"""Profile diffing: comparability gate, growth, term movement, drift, change points."""

import copy
import json
import typing
from typing import Any

import pytest
from rdflib import RDF, Graph, Literal
from rdflib.namespace import OWL, XSD

from ontolint_profile import profile_population
from ontolint_profile.diff import check_comparable, detect_change_points, diff_profiles, regression_report
from tests.conftest import EX, graph

Profile = dict[str, Any]


def term_record(
    term: str, kind: str, count: int, *, declared: bool = True, datatypes: dict[str, int] | None = None
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "term": term,
        "kind": kind,
        "declared": declared,
        "eligible": declared,
        "assertion_count": count,
    }
    if kind == "class":
        record["distinct_entity_count"] = count
    else:
        record.update(distinct_subject_count=count, distinct_object_count=count)
        record["datatypes"] = datatypes or {}
        record["languages"] = {}
    return record


def make(
    *,
    triples: int = 10,
    terms: list[dict[str, Any]] | None = None,
    undeclared_classes: list[str] | None = None,
    undeclared_predicates: list[str] | None = None,
    semantic: bool = True,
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
        "graph": {
            "triples": triples,
            "subjects": 5,
            "predicates": 3,
            "objects": 8,
            "typed_subjects": 4,
            "typed_entity_rate": 0.8,
        },
        "terms": terms if terms is not None else [term_record("C", "class", 2), term_record("p", "property", 3)],
        "undeclared_classes": undeclared_classes or [],
        "undeclared_predicates": undeclared_predicates or [],
    }
    if semantic:
        profile["semantic"] = {
            "domain_range": {
                "domain": {"violation_rate": 0.1, "unknown_rate": 0.0, "compatible_rate": 0.9},
                "range": {"violation_rate": 0.2, "unknown_rate": None, "compatible_rate": None},
            },
            "literals": {
                "invalid_lexical_form_rate": 0.0,
                "by_property": {"p": {"datatype_distribution": {"xsd:string": 3}}},
            },
            "hierarchy": {"graph": {"multi_typing_rate": 0.0}, "disjointness": {"co_occurrence_rate": 0.0}},
        }
    return profile


def test_identical_profiles_have_no_changes() -> None:
    result = diff_profiles(make(), make())
    assert result["comparable"] is True
    assert result["forced"] is False
    assert result["growth"]["graph"]["triples"]["delta"] == 0
    assert result["growth"]["classes"] == []
    assert result["growth"]["properties"] == []
    for key in ("new_terms", "became_unused", "became_used", "new_undeclared_classes", "resolved_undeclared_classes"):
        assert result["terms"][key] == []
    assert result["churn"]["terms"]["churn_rate"] == 0.0
    assert result["churn"]["terms"]["added"] == 0
    assert result["drift"]["datatypes"]["changed"] == {}


def test_growth_numbers() -> None:
    before = make(triples=10, terms=[term_record("C", "class", 2), term_record("p", "property", 3)])
    after = make(triples=15, terms=[term_record("C", "class", 7), term_record("p", "property", 3)])
    g = diff_profiles(before, after)["growth"]
    assert g["graph"]["triples"] == {"before": 10, "after": 15, "delta": 5, "relative": 0.5}
    assert [c["term"] for c in g["classes"]] == ["C"]
    assert g["classes"][0]["metrics"]["assertion_count"]["delta"] == 5
    assert g["properties"] == []


def test_relative_growth_none_when_before_zero() -> None:
    g = diff_profiles(make(triples=0), make(triples=4))["growth"]["graph"]["triples"]
    assert g["delta"] == 4
    assert g["relative"] is None


def test_growth_sorted_by_abs_delta_then_term() -> None:
    before = make(terms=[term_record("A", "class", 5), term_record("B", "class", 5), term_record("C", "class", 5)])
    after = make(terms=[term_record("A", "class", 6), term_record("B", "class", 1), term_record("C", "class", 6)])
    assert [c["term"] for c in diff_profiles(before, after)["growth"]["classes"]] == ["B", "A", "C"]


def test_new_unused_and_used_terms() -> None:
    before = make(
        terms=[term_record("A", "class", 2), term_record("B", "class", 0), term_record("p", "property", 1)],
        undeclared_classes=["U1", "U2"],
        undeclared_predicates=["up"],
    )
    after = make(
        terms=[
            term_record("A", "class", 0),
            term_record("B", "class", 3),
            term_record("N", "class", 1),
            term_record("p", "property", 1),
        ],
        undeclared_classes=["U2", "U3"],
        undeclared_predicates=["up", "up2"],
    )
    t = diff_profiles(before, after)["terms"]
    assert t["new_terms"] == ["N"]
    assert t["became_unused"] == ["A"]
    assert t["became_used"] == ["B"]
    assert t["new_undeclared_classes"] == ["U3"]
    assert t["new_undeclared_predicates"] == ["up2"]
    assert t["resolved_undeclared_classes"] == ["U1"]
    assert t["resolved_undeclared_predicates"] == []
    # observed eligible declared terms among the 4 of the after profile: 2 -> 3
    assert t["adoption_velocity"] == {
        "observed_declared_before": 2,
        "observed_declared_after": 3,
        "eligible_declared_after": 4,
        "value": 0.25,
    }


def test_adoption_velocity_uses_the_eligible_set_like_adoption() -> None:
    # Deprecated (declared, not eligible) and undeclared terms are outside the denominator and both counts, so the
    # velocity is the change in `adoption.*.adoption_rate_by_term` over one fixed set.
    def side(a: int, b: int, dep: int, undeclared: int) -> Profile:
        return make(
            terms=[
                term_record("A", "class", a),
                term_record("B", "class", b),
                {**term_record("Dep", "class", dep), "eligible": False},
                term_record("U", "class", undeclared, declared=False),
            ]
        )

    v = diff_profiles(side(0, 0, 5, 5), side(1, 0, 0, 0))["terms"]["adoption_velocity"]
    assert v == {
        "observed_declared_before": 0,
        "observed_declared_after": 1,
        "eligible_declared_after": 2,
        "value": 0.5,
    }
    # a term deprecated in the after profile leaves both counts: it cannot inflate the denominator or the before side
    before = make(terms=[term_record("A", "class", 1), term_record("B", "class", 1)])
    after = make(terms=[term_record("A", "class", 1), {**term_record("B", "class", 0), "eligible": False}])
    assert diff_profiles(before, after)["terms"]["adoption_velocity"] == {
        "observed_declared_before": 1,
        "observed_declared_after": 1,
        "eligible_declared_after": 1,
        "value": 0.0,
    }


def test_adoption_velocity_none_without_eligible_terms() -> None:
    for terms in (
        [term_record("u", "class", 1, declared=False)],
        [{**term_record("d", "class", 1), "eligible": False}],
        [],
    ):
        p = make(terms=terms)
        v = diff_profiles(p, p)["terms"]["adoption_velocity"]
        assert v["value"] is None
        assert v["eligible_declared_after"] == 0


def test_term_churn() -> None:
    before = make(terms=[term_record("A", "class", 1), term_record("B", "class", 1)])
    after = make(terms=[term_record("B", "class", 1), term_record("C", "class", 1)])
    churn = diff_profiles(before, after)["churn"]["terms"]
    assert (churn["added"], churn["removed"], churn["union"]) == (1, 1, 3)
    assert churn["churn_rate"] == pytest.approx(2 / 3)


def test_entity_churn_not_evaluable() -> None:
    churn = diff_profiles(make(), make())["churn"]
    for key in ("entity_churn", "update_rate", "deletion_rate", "freshness"):
        assert churn[key]["status"] == "not_evaluable"
        assert churn[key]["reason"]


@pytest.mark.parametrize(
    ("override", "reason_part"),
    [
        ({"reasoning": "rdfs"}, "reasoning"),
        ({"schema_version": "2"}, "schema_version"),
        ({"data_status": "asserted_and_inferred"}, "data_status"),
        ({"input_inference": "materialized"}, "input_inference"),
        ({"completeness": "partial"}, "completeness"),
        ({"named_graph_scope": "union"}, "named_graph_scope"),
        ({"excluded_namespaces": ["http://e.test/"]}, "excluded_namespaces"),
        ({"excluded_predicates": []}, "excluded_predicates"),
        ({"sample": {"size": 10}}, "sample"),
    ],
)
def test_not_comparable(override: dict[str, Any], reason_part: str) -> None:
    check = check_comparable(make(), make(**override))
    assert check["comparable"] is False
    assert any(reason_part in r for r in check["reasons"])
    assert check["reasons"] == sorted(check["reasons"])
    result = diff_profiles(make(), make(**override))
    assert result == {"comparable": False, "reasons": check["reasons"], "changes": None}


def test_missing_context_not_comparable() -> None:
    bare: Profile = {"graph": {"triples": 1}}
    check = check_comparable(bare, make())
    assert check["comparable"] is False
    assert diff_profiles(make(), bare)["changes"] is None


def test_identical_samples_are_comparable_different_are_not() -> None:
    s = {"size": 10, "method": "random"}
    assert check_comparable(make(sample=s), make(sample=dict(s)))["comparable"] is True
    assert check_comparable(make(sample=s), make(sample={"size": 11, "method": "random"}))["comparable"] is False


def test_force_compares_anyway() -> None:
    result = diff_profiles(make(), make(triples=12, reasoning="rdfs"), force=True)
    assert result["comparable"] is True
    assert result["forced"] is True
    assert result["growth"]["graph"]["triples"]["delta"] == 2
    assert result["attribution"]["inference_config"] == "changed"


def test_warnings_for_digest_and_version_changes() -> None:
    after = make(
        ontology={"digest": "sha256:o2"},
        dataset={"digest": None},
        profiler_version="0.2.0",
    )
    check = check_comparable(make(), after)
    assert check["comparable"] is True
    text = " ".join(check["warnings"])
    assert "ontology digest changed" in text
    assert "profiler_version changed" in text
    assert "dataset digest missing" in text


def test_attribution() -> None:
    a = diff_profiles(make(), make(ontology={"digest": "sha256:o2"}, pipeline_version="2"))["attribution"]
    assert a["ontology"] == "changed"
    assert a["dataset"] == "unchanged"
    assert a["mapper"] == "unknown"  # absent on both sides
    assert a["inference_config"] == "unchanged"
    assert a["sample"] == "unchanged"


def test_attribution_unknown_when_digests_missing() -> None:
    nodig = {"identifier": "x", "digest": None}
    a = diff_profiles(make(ontology=nodig), make(ontology=nodig, dataset=nodig))["attribution"]
    assert a["ontology"] == "unknown"
    assert a["dataset"] == "unknown"


def test_attribution_mapper() -> None:
    a = diff_profiles(make(pipeline_version="1"), make(pipeline_version="2"))["attribution"]
    assert a["mapper"] == "changed"
    assert diff_profiles(make(pipeline_version="1"), make(pipeline_version="1"))["attribution"]["mapper"] == "unchanged"


def test_datatype_drift() -> None:
    before = make()
    after = make()
    after["semantic"]["literals"]["by_property"]["p"]["datatype_distribution"] = {"xsd:string": 1, "xsd:int": 2}
    drift = diff_profiles(before, after)["drift"]["datatypes"]
    change = drift["changed"]["p"]
    assert change["added"] == ["xsd:int"]
    assert change["removed"] == []
    assert change["counts"]["xsd:string"] == {"before": 3, "after": 1, "delta": -2}


def test_language_drift_from_terms() -> None:
    before = make()
    after = make()
    after["terms"][1]["languages"] = {"en": 2}
    langs = diff_profiles(before, after)["drift"]["languages"]
    assert langs["changed"]["p"]["added"] == ["en"]


def test_rate_deltas_none_safe() -> None:
    before = make()
    after = make()
    after["semantic"]["domain_range"]["range"]["unknown_rate"] = 0.5
    after["semantic"]["domain_range"]["domain"]["violation_rate"] = 0.3
    dr = diff_profiles(before, after)["drift"]["domain_range"]
    assert dr["domain"]["violation_rate"]["delta"] == pytest.approx(0.2)
    assert dr["range"]["unknown_rate"] == {"before": None, "after": 0.5, "delta": None}


def test_domain_range_drift_reports_compatible_rate_beside_violation_and_unknown() -> None:
    before = make()
    after = make()
    after["semantic"]["domain_range"]["domain"]["compatible_rate"] = 0.5
    dr = diff_profiles(before, after)["drift"]["domain_range"]
    for side in ("domain", "range"):
        assert set(dr[side]) == {"violation_rate", "unknown_rate", "compatible_rate"}
        for key in dr[side]:
            assert set(dr[side][key]) == {"before", "after", "delta"}
    assert dr["domain"]["compatible_rate"] == {"before": 0.9, "after": 0.5, "delta": pytest.approx(-0.4)}
    # an empty denominator on both sides stays null rather than becoming a delta of zero
    assert dr["range"]["compatible_rate"] == {"before": None, "after": None, "delta": None}


def test_disjointness_drift_is_the_co_occurrence_rate() -> None:
    after = make()
    after["semantic"]["hierarchy"]["disjointness"]["co_occurrence_rate"] = 0.25
    sem = diff_profiles(make(), after)["semantic"]["disjointness"]
    assert sem == {"co_occurrence_rate": {"before": 0.0, "after": 0.25, "delta": 0.25}}


def test_drift_not_evaluable_without_semantic() -> None:
    drift = diff_profiles(make(semantic=False), make())["drift"]
    for key in ("datatypes", "domain_range", "literals"):
        assert drift[key] == {"status": "not_evaluable"}
    assert diff_profiles(make(semantic=False), make(semantic=False))["semantic"] == {"status": "not_evaluable"}


def test_typed_entity_rate_delta() -> None:
    after = make()
    after["graph"]["typed_entity_rate"] = 0.9
    assert diff_profiles(make(), after)["drift"]["typed_entity_rate"]["delta"] == pytest.approx(0.1)


def test_change_points_detects_jump() -> None:
    points = detect_change_points([10, 12, 11, 13, 12, 50, 12])
    assert [p["index"] for p in points] == [5]
    assert points[0]["value"] == 50
    assert points[0]["baseline_median"] == 12
    assert points[0]["z"] > 3


def test_change_points_constant_series() -> None:
    assert detect_change_points([5] * 10) == []
    jump = detect_change_points([5, 5, 5, 5, 9])
    assert [p["index"] for p in jump] == [4]
    assert jump[0]["z"] is None  # zero spread: z undefined, not infinite


def test_change_points_skip_none_and_need_history() -> None:
    assert detect_change_points([1, 1, 100]) == []
    assert detect_change_points([None, 1, None, 1, 100]) == []
    got = detect_change_points([None, 1, None, 1, 1.5, 100])
    assert [p["index"] for p in got] == [5]


def test_change_points_negative_direction_and_threshold() -> None:
    assert [p["index"] for p in detect_change_points([10, 12, 11, 13, 12, -40])] == [5]
    assert detect_change_points([10, 11, 10, 12, 11, 14], threshold=100.0) == []


def test_regression_report_with_gap() -> None:
    profiles = [
        make(triples=10),
        make(triples=11),
        make(triples=12, reasoning="rdfs"),
        make(triples=13, reasoning="rdfs"),
    ]
    report = regression_report(profiles)
    assert len(report["pairs"]) == 3
    assert report["pairs"][0]["comparable"] is True
    assert report["pairs"][1]["comparable"] is False
    assert report["non_comparable_pairs"] == [
        {"before_index": 1, "after_index": 2, "reasons": report["pairs"][1]["reasons"]}
    ]
    assert report["series"]["triples"] == [10, 11, 12, 13]
    assert report["series"]["undeclared_classes"] == [0, 0, 0, 0]
    assert report["segments"] == [[0, 1], [2, 3]]


def test_regression_report_change_points_not_across_gap() -> None:
    triples = [10, 10, 10, 10, 10, 500, 500, 500]
    profiles = [make(triples=t, reasoning="rdfs" if i >= 5 else "none") for i, t in enumerate(triples)]
    report = regression_report(profiles)
    assert report["change_points"]["triples"] == []
    same = [make(triples=t) for t in triples]
    assert regression_report(same)["change_points"]["triples"][0]["index"] == 5


def test_regression_report_short_series() -> None:
    assert regression_report([])["pairs"] == []
    assert regression_report([make()])["series"]["triples"] == [10]


def test_determinism_and_no_mutation_and_no_score() -> None:
    before = make(terms=[term_record("B", "class", 1), term_record("A", "class", 2)], undeclared_classes=["x"])
    after = make(triples=20, terms=[term_record("A", "class", 5), term_record("N", "class", 1)])
    snap = copy.deepcopy((before, after))
    first = diff_profiles(before, after)
    second = diff_profiles(before, after)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert (before, after) == snap
    regression_report([before, after])
    assert (before, after) == snap
    assert "score" not in json.dumps(first).lower()
    assert "score" not in json.dumps(regression_report([before, after])).lower()


def test_real_profiles() -> None:
    ontology = Graph()
    ontology.add((EX.Person, RDF.type, OWL.Class))
    ontology.add((EX.name, RDF.type, OWL.DatatypeProperty))
    one = graph((EX.a, RDF.type, EX.Person), (EX.a, EX.name, Literal("x")))
    two = graph(
        (EX.a, RDF.type, EX.Person),
        (EX.a, EX.name, Literal(3, datatype=XSD.integer)),
        (EX.b, RDF.type, EX.Ghost),
    )
    before = profile_population(ontology, one).as_dict()
    after = profile_population(ontology, two).as_dict()
    result = diff_profiles(before, after)
    assert result["comparable"] is True
    assert result["growth"]["graph"]["triples"]["delta"] == 1
    assert result["terms"]["new_undeclared_classes"] == [str(EX.Ghost)]
    assert str(EX.name) in result["drift"]["datatypes"]["changed"]
    assert result["attribution"]["ontology"] == "unknown"
    json.dumps(result)
    assert typing.get_type_hints(diff_profiles)["force"] is bool


def test_adoption_velocity_is_not_evaluable_without_the_eligibility_flag() -> None:
    # an older or hand-built profile has no "eligible" on its term records: an empty eligible set would read as
    # "no declared term to adopt" (a null value), which is a different statement from "cannot be told"
    before = make(terms=[term_record("A", "class", 1)])
    after = make(terms=[term_record("A", "class", 2), term_record("B", "class", 0)])
    for record in after["terms"]:
        del record["eligible"]
    terms = diff_profiles(before, after)["terms"]
    velocity = terms["adoption_velocity"]
    assert velocity["status"] == "not_evaluable"
    assert "eligible" in velocity["reason"]
    assert "value" not in velocity
    # the other term lists do not depend on the flag
    assert terms["new_terms"] == []
    assert terms["became_used"] == []


def test_adoption_velocity_with_no_declared_term_stays_a_null_value() -> None:
    after = make(terms=[term_record("U", "class", 1, declared=False)])
    velocity = diff_profiles(make(terms=[]), after)["terms"]["adoption_velocity"]
    assert velocity["value"] is None
    assert "status" not in velocity


def test_drift_compares_declared_range_conformance_rates() -> None:
    before = make()
    after = make()
    before["semantic"]["literals"]["declared_range_conformance"] = {
        "conformance_rate": 0.75,
        "omission_rate": 0.0,
    }
    after["semantic"]["literals"]["declared_range_conformance"] = {
        "conformance_rate": 0.5,
        "omission_rate": 0.25,
    }
    drift = diff_profiles(before, after)["drift"]["literals"]
    assert drift["declared_range_conformance"] == {
        "conformance_rate": {"before": 0.75, "after": 0.5, "delta": -0.25},
        "omission_rate": {"before": 0.0, "after": 0.25, "delta": 0.25},
    }
    assert drift["invalid_lexical_form_rate"] == {"before": 0.0, "after": 0.0, "delta": 0.0}

    del before["semantic"]["literals"]["declared_range_conformance"]
    after["semantic"]["literals"]["declared_range_conformance"]["omission_rate"] = None
    drift = diff_profiles(before, after)["drift"]["literals"]["declared_range_conformance"]
    assert drift == {
        "conformance_rate": {"before": None, "after": 0.5, "delta": None},
        "omission_rate": {"before": None, "after": None, "delta": None},
    }
