"""One IRI used as both a class and a property (punning) must keep its two kinds apart in every diff."""

import itertools
from typing import Any

import pytest
from rdflib import Graph

from ontolint_profile import ProfileOptions, profile_population
from ontolint_profile.diff import diff_profiles, regression_report
from tests.test_diff import make, term_record

P = "https://e.test/punned"
# what is observed under the punned IRI: nothing, only as a class, only as a property, both
STATES = {"none": (0, 0), "class": (1, 0), "property": (0, 1), "both": (1, 1)}


def punned(state: str, *, languages: dict[str, int] | None = None) -> dict[str, Any]:
    cls, prop = STATES[state]
    property_record = term_record(P, "property", prop)
    property_record["languages"] = languages or {}
    return make(terms=[term_record(P, "class", cls), property_record])


@pytest.mark.parametrize(("b", "a"), list(itertools.product(STATES, STATES)))
def test_adoption_velocity_counts_each_kind_of_a_punned_iri_on_its_own(b: str, a: str) -> None:
    v = diff_profiles(punned(b), punned(a))["terms"]["adoption_velocity"]
    before, after = sum(STATES[b]), sum(STATES[a])
    assert v == {
        "observed_declared_before": before,
        "observed_declared_after": after,
        "eligible_declared_after": 2,
        "value": (after - before) / 2,
    }


@pytest.mark.parametrize(("b", "a"), list(itertools.product(STATES, STATES)))
def test_term_movement_is_decided_per_kind(b: str, a: str) -> None:
    t = diff_profiles(punned(b), punned(a))["terms"]
    (cb, pb), (ca, pa) = STATES[b], STATES[a]
    # both records are always in the inventory (count 0 when unused), so nothing is new; usage only moves
    became_used = [P] if (ca and not cb) or (pa and not pb) else []
    became_unused = [P] if (cb and not ca) or (pb and not pa) else []
    assert t["new_terms"] == []
    assert t["became_used"] == became_used
    assert t["became_unused"] == became_unused


def test_the_review_reproduction_property_observed_before_class_unused_after() -> None:
    before = make(terms=[term_record(P, "property", 1), term_record(P, "class", 0)])
    after = make(terms=[term_record(P, "property", 0), term_record(P, "class", 0)])
    v = diff_profiles(before, after)["terms"]["adoption_velocity"]
    assert v["observed_declared_before"] == 1
    assert v["observed_declared_after"] == 0
    assert v["value"] == -0.5


def test_a_record_missing_on_one_side_is_new_per_kind() -> None:
    before = make(terms=[term_record(P, "property", 1)])
    after = make(terms=[term_record(P, "property", 1), term_record(P, "class", 3)])
    t = diff_profiles(before, after)["terms"]
    assert t["new_terms"] == [P]  # the class side is new; the property side is not
    assert t["became_unused"] == []
    assert t["adoption_velocity"]["observed_declared_before"] == 1
    assert t["adoption_velocity"]["observed_declared_after"] == 2


def test_growth_reports_the_class_and_the_property_of_a_punned_iri_separately() -> None:
    before = make(terms=[term_record(P, "class", 1), term_record(P, "property", 5)])
    after = make(terms=[term_record(P, "class", 4), term_record(P, "property", 5)])
    growth = diff_profiles(before, after)["growth"]
    assert [e["term"] for e in growth["classes"]] == [P]
    assert growth["classes"][0]["metrics"]["assertion_count"]["delta"] == 3
    assert growth["properties"] == []  # unchanged: must not be hidden or mixed with the class
    flipped = diff_profiles(
        make(terms=[term_record(P, "class", 1), term_record(P, "property", 5)]),
        make(terms=[term_record(P, "class", 1), term_record(P, "property", 9)]),
    )["growth"]
    assert flipped["classes"] == []
    assert flipped["properties"][0]["metrics"]["assertion_count"]["delta"] == 4


def test_language_drift_survives_a_class_record_with_the_same_iri() -> None:
    result = diff_profiles(punned("property", languages={"en": 1}), punned("property", languages={"en": 1, "fr": 2}))
    assert result["drift"]["languages"]["changed"][P]["added"] == ["fr"]


def test_churn_counts_the_class_and_the_property_as_two_terms() -> None:
    c = diff_profiles(punned("property"), punned("class"))["churn"]["terms"]
    assert (c["added"], c["removed"], c["union"], c["churn_rate"]) == (1, 1, 2, 1.0)


def test_term_history_keeps_the_two_kinds_of_a_punned_iri_apart() -> None:
    profiles = [punned("property"), punned("both"), punned("class")]
    report = regression_report(profiles)
    history = report["term_history"]
    assert set(history) == {f"{P} [class]", f"{P} [property]"}
    assert history[f"{P} [class]"]["kind"] == "class"
    assert history[f"{P} [class]"]["first_seen_index"] == 1
    assert history[f"{P} [property]"]["last_seen_index"] == 1
    assert report["terms_became_unused"] == [f"{P} [property]"]


def test_term_history_keys_stay_plain_iris_without_punning() -> None:
    report = regression_report([make(terms=[term_record("A", "class", 1)]), make(terms=[term_record("A", "class", 1)])])
    assert list(report["term_history"]) == ["A"]


def test_end_to_end_a_punned_term_profiled_twice() -> None:
    ontology = Graph().parse(
        data="""@prefix owl: <http://www.w3.org/2002/07/owl#>. @prefix ex: <https://e.test/>.
        ex:punned a owl:Class, owl:ObjectProperty .""",
        format="turtle",
    )
    only_property = Graph().parse(data="@prefix ex: <https://e.test/>. ex:a ex:punned ex:b .", format="turtle")
    only_class = Graph().parse(data="@prefix ex: <https://e.test/>. ex:c a ex:punned .", format="turtle")
    before = profile_population(ontology, only_property).as_dict()
    after = profile_population(ontology, only_class).as_dict()
    v = diff_profiles(before, after)["terms"]["adoption_velocity"]
    assert (v["observed_declared_before"], v["observed_declared_after"], v["value"]) == (1, 1, 0.0)


def _resolved(before: dict[str, Any], after: dict[str, Any]) -> tuple[list[str], list[str]]:
    t = diff_profiles(before, after)["terms"]
    return t["resolved_undeclared_classes"], t["resolved_undeclared_predicates"]


def test_resolved_undeclared_says_which_role_was_resolved() -> None:
    both = make(terms=[], undeclared_classes=[P], undeclared_predicates=[P])
    only_class = make(terms=[], undeclared_classes=[P])
    only_predicate = make(terms=[], undeclared_predicates=[P])
    none_left = make(terms=[])
    # both roles resolved, only the class role, only the predicate role: three different answers
    assert _resolved(both, none_left) == ([P], [P])
    assert _resolved(both, only_predicate) == ([P], [])
    assert _resolved(both, only_class) == ([], [P])
    # a single role undeclared before is resolved in that role only
    assert _resolved(only_class, none_left) == ([P], [])
    assert _resolved(only_predicate, none_left) == ([], [P])
    # nothing resolved, or the other direction (a new finding, not a resolved one)
    assert _resolved(only_predicate, only_predicate) == ([], [])
    assert _resolved(only_predicate, both) == ([], [])
    # a different role in each profile is a resolved finding and a new one, not "unchanged"
    assert _resolved(only_class, only_predicate) == ([P], [])
    t = diff_profiles(only_class, only_predicate)["terms"]
    assert t["new_undeclared_predicates"] == [P]
    assert t["new_undeclared_classes"] == []


def test_the_undeclared_lists_are_symmetric_per_role() -> None:
    before = make(terms=[], undeclared_classes=["C1", P], undeclared_predicates=["p1"])
    after = make(terms=[], undeclared_classes=["C2"], undeclared_predicates=["p2", P])
    t = diff_profiles(before, after)["terms"]
    assert (t["new_undeclared_classes"], t["resolved_undeclared_classes"]) == (["C2"], ["C1", P])
    assert (t["new_undeclared_predicates"], t["resolved_undeclared_predicates"]) == ([P, "p2"], ["p1"])
    assert "resolved_undeclared" not in t


def test_excluding_a_predicate_does_not_hide_the_unused_class_of_the_same_iri() -> None:
    # Excluding a property from the statistics is a scope decision about the property only; "a class is never
    # excluded" (population._TermEnv), so the class of a punned IRI stays in unused_classes.
    ontology = Graph().parse(
        data="""@prefix owl: <http://www.w3.org/2002/07/owl#>. @prefix ex: <https://e.test/>.
        ex:punned a owl:Class, owl:ObjectProperty .""",
        format="turtle",
    )
    data = Graph().parse(data="@prefix ex: <https://e.test/>. ex:a ex:other ex:b .", format="turtle")
    profile = profile_population(ontology, data, options=ProfileOptions(excluded_predicates=frozenset({P})))
    assert profile.unused_classes == (P,)
    assert profile.unused_properties == ()
    records = {r["kind"]: r for r in profile.as_dict()["terms"]}
    assert records["class"]["eligible"] is True
    assert records["property"]["eligible"] is False
