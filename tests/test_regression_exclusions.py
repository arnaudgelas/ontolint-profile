"""A property that one profile of a series left out is unknown there, not gone (#94)."""

from pathlib import Path
from typing import Any

import pytest

from ontolint_profile import ProfileOptions, profile_files
from ontolint_profile.diff import regression_report

EX = "https://e.test/"
P, Q = EX + "p", EX + "q"
PREFIXES = f"@prefix ex: <{EX}> . @prefix owl: <http://www.w3.org/2002/07/owl#> .\n"
FULL = "ex:a a ex:C ; ex:p 1 ; ex:q 2 ."
NONE = ProfileOptions()
BY_PREDICATE = ProfileOptions(excluded_predicates=frozenset({P}))
BY_NAMESPACE = ProfileOptions(excluded_namespaces=frozenset({P}))


def _series(tmp_path: Path, *steps: tuple[str, ProfileOptions], declared: bool) -> dict[str, Any]:
    ontology, data = tmp_path / "o.ttl", tmp_path / "d.ttl"
    ontology.write_text(PREFIXES + ("ex:p a owl:DatatypeProperty ." if declared else ""), encoding="utf-8")
    profiles: list[dict[str, Any]] = []
    for text, options in steps:
        data.write_text(PREFIXES + text, encoding="utf-8")
        profiles.append(profile_files(ontology, data, options=options))
    return regression_report(profiles)


@pytest.mark.parametrize("declared", [True, False])
@pytest.mark.parametrize("excluding", [BY_PREDICATE, BY_NAMESPACE])
class TestExcluded:
    def test_at_the_end_it_did_not_become_unused(
        self, excluding: ProfileOptions, declared: bool, tmp_path: Path
    ) -> None:
        report = _series(tmp_path, (FULL, NONE), (FULL, excluding), declared=declared)
        assert report["terms_became_unused"] == []
        assert report["term_history"][P]["excluded_in"] == [1]
        assert report["term_history"][P]["last_seen_index"] == 0

    def test_in_the_middle_it_is_no_gap(self, excluding: ProfileOptions, declared: bool, tmp_path: Path) -> None:
        report = _series(tmp_path, (FULL, NONE), (FULL, excluding), (FULL, NONE), declared=declared)
        assert report["terms_reappeared"] == []
        history = report["term_history"][P]
        assert (history["gaps"], history["excluded_in"], history["observed_in"]) == ([], [1], 2)

    def test_a_real_gap_beside_it_is_still_one(self, excluding: ProfileOptions, declared: bool, tmp_path: Path) -> None:
        without = "ex:a a ex:C ; ex:q 2 ."
        report = _series(tmp_path, (FULL, NONE), (without, NONE), (FULL, excluding), (FULL, NONE), declared=declared)
        assert report["term_history"][P]["gaps"] == [1]
        assert report["terms_reappeared"] == [P]

    def test_gone_before_the_exclusion_it_became_unused(
        self, excluding: ProfileOptions, declared: bool, tmp_path: Path
    ) -> None:
        without = "ex:a a ex:C ; ex:q 2 ."
        report = _series(tmp_path, (FULL, NONE), (without, NONE), (FULL, excluding), declared=declared)
        assert report["terms_became_unused"] == [P]

    def test_excluded_everywhere_it_has_no_history(
        self, excluding: ProfileOptions, declared: bool, tmp_path: Path
    ) -> None:
        report = _series(tmp_path, (FULL, excluding), (FULL, excluding), declared=declared)
        assert P not in report["term_history"]
        assert report["terms_became_unused"] == []


def test_other_terms_are_judged_as_before(tmp_path: Path) -> None:
    report = _series(tmp_path, (FULL, NONE), ("ex:a ex:p 1 .", BY_PREDICATE), declared=True)
    assert report["terms_became_unused"] == [EX + "C", Q]
    assert report["term_history"][Q]["excluded_in"] == []


def test_a_class_is_never_excluded(tmp_path: Path) -> None:
    # only the predicate of a triple is excluded: a class of that IRI is still counted
    report = _series(tmp_path, ("ex:a a ex:p .", NONE), ("ex:a a ex:C .", BY_PREDICATE), declared=False)
    assert report["terms_became_unused"] == [P]
    assert report["term_history"][P]["excluded_in"] == []


@pytest.mark.parametrize("context", [{}, {"excluded_predicates": None}, {"excluded_namespaces": "x"}])
def test_a_profile_that_does_not_say_what_it_excluded_excluded_nothing(context: dict[str, Any]) -> None:
    seen = {"term": P, "kind": "property", "assertion_count": 1}
    report = regression_report([{"context": context, "terms": [seen]}, {"context": context, "terms": []}])
    assert report["terms_became_unused"] == [P]
