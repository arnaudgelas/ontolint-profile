"""Materialization evidence: advisory numbers that never decide anything (issue #36)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from rdflib import Graph

from ontolint_profile import ProfileOptions, profile_files
from ontolint_profile.cli import main
from ontolint_profile.materialization import WARN_MIN_ELIGIBLE, contradictions, materialization_evidence

FIXED = datetime(2026, 1, 1, tzinfo=UTC)
PREFIXES = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    "@prefix e: <https://e.test/> .\n"
)
HIERARCHY = (
    PREFIXES
    + "e:Person a owl:Class . e:Employee a owl:Class ; rdfs:subClassOf e:Person .\n"
    + "e:Manager a owl:Class ; rdfs:subClassOf e:Employee .\n"
    + "e:knows a owl:ObjectProperty . e:friendOf a owl:ObjectProperty ; rdfs:subPropertyOf e:knows .\n"
)
FLAT = PREFIXES + "e:Person a owl:Class . e:Employee a owl:Class . e:knows a owl:ObjectProperty .\n"


def _evidence(ontology: str, data: str) -> dict[str, Any]:
    return materialization_evidence(
        Graph().parse(data=ontology, format="turtle"), Graph().parse(data=PREFIXES + data, format="turtle")
    )


def test_closed_data_scores_one() -> None:
    data = "".join(f"e:m{i} a e:Manager, e:Employee, e:Person .\n" for i in range(4))
    assert _evidence(HIERARCHY, data)["subclass"] == {
        "eligible_entity_count": 4,
        "closed_entity_count": 4,
        "closed_share": 1.0,
    }


def test_open_data_scores_zero() -> None:
    data = "e:a a e:Manager .\ne:b a e:Employee .\ne:c a e:Manager, e:Employee .\n"  # none holds Person
    assert _evidence(HIERARCHY, data)["subclass"] == {
        "eligible_entity_count": 3,
        "closed_entity_count": 0,
        "closed_share": 0.0,
    }


def test_a_partly_closed_chain_is_open() -> None:
    # Manager and Person without Employee: the middle of the chain is missing.
    data = "e:a a e:Manager, e:Person .\ne:b a e:Manager, e:Employee, e:Person .\n"
    stats = _evidence(HIERARCHY, data)["subclass"]
    assert (stats["eligible_entity_count"], stats["closed_entity_count"], stats["closed_share"]) == (2, 1, 0.5)


def test_entities_that_cannot_show_closure_are_not_in_the_denominator() -> None:
    # Person has no superclass, so a lone Person says nothing; an untyped entity and a blank-node type neither.
    data = "e:a a e:Person .\ne:b e:knows e:a .\ne:c a [] .\ne:d a e:Employee, e:Person .\n"
    stats = _evidence(HIERARCHY, data)["subclass"]
    assert (stats["eligible_entity_count"], stats["closed_entity_count"]) == (1, 1)


def test_no_hierarchy_gives_null_not_zero() -> None:
    evidence = _evidence(FLAT, "e:a a e:Person, e:Employee .\ne:a e:knows e:a .\n")
    assert evidence["subclass"] == {"eligible_entity_count": 0, "closed_entity_count": 0, "closed_share": None}
    assert evidence["subproperty"] == {"eligible_assertion_count": 0, "closed_assertion_count": 0, "closed_share": None}


def test_a_hierarchy_the_data_does_not_touch_gives_null() -> None:
    assert _evidence(HIERARCHY, "e:a a e:Person .\n")["subclass"]["closed_share"] is None


def test_a_subclass_cycle_does_not_make_an_entity_unclosable() -> None:
    cyclic = PREFIXES + "e:A rdfs:subClassOf e:B . e:B rdfs:subClassOf e:A .\n"
    stats = _evidence(cyclic, "e:x a e:A, e:B .\ne:y a e:A .\n")["subclass"]
    assert (stats["eligible_entity_count"], stats["closed_entity_count"]) == (2, 1)


def test_subproperty_closure_needs_the_same_subject_and_object() -> None:
    data = "e:a e:friendOf e:b ; e:knows e:b .\ne:c e:friendOf e:d ; e:knows e:a .\ne:e e:friendOf e:f .\n"
    stats = _evidence(HIERARCHY, data)["subproperty"]
    assert (stats["eligible_assertion_count"], stats["closed_assertion_count"]) == (3, 1)
    assert stats["closed_share"] == pytest.approx(1 / 3)


def _profile(tmp_path: Path, data: str, **options: Any) -> dict[str, Any]:
    (tmp_path / "o.ttl").write_text(HIERARCHY)
    (tmp_path / "d.ttl").write_text(PREFIXES + data)
    return profile_files(tmp_path / "o.ttl", tmp_path / "d.ttl", observed_at=FIXED, options=ProfileOptions(**options))


CLOSED = "".join(f"e:m{i} a e:Manager, e:Employee, e:Person .\n" for i in range(WARN_MIN_ELIGIBLE))
OPEN = "".join(f"e:m{i} a e:Manager .\n" for i in range(WARN_MIN_ELIGIBLE))


@pytest.mark.parametrize("declared", ["none", "materialized", "unknown"])
@pytest.mark.parametrize("data", [CLOSED, OPEN])
def test_the_evidence_never_changes_the_declaration_or_the_status(tmp_path: Path, declared: str, data: str) -> None:
    context = _profile(tmp_path, data, input_inference=declared)["context"]  # type: ignore[arg-type]
    assert context["input_inference"] == declared
    assert context["data_status"] == {"none": "asserted"}.get(declared, declared)


def test_the_profile_carries_the_evidence_in_the_context(tmp_path: Path) -> None:
    evidence = _profile(tmp_path, CLOSED)["context"]["materialization_evidence"]
    assert evidence["subclass"]["closed_share"] == 1.0
    assert evidence["subproperty"]["closed_share"] is None


def test_the_evidence_does_not_depend_on_the_reasoning_mode(tmp_path: Path) -> None:
    asserted = _profile(tmp_path, OPEN)["context"]["materialization_evidence"]
    rdfs = _profile(tmp_path, OPEN, reasoning="rdfs")["context"]["materialization_evidence"]
    assert asserted == rdfs
    assert asserted["subclass"]["closed_share"] == 0.0  # closure applied by the profiler is not in the input


def _report(tmp_path: Path, data: str, declared: str) -> str:
    (tmp_path / "o.ttl").write_text(HIERARCHY)
    (tmp_path / "d.ttl").write_text(PREFIXES + data)
    return profile_files(
        tmp_path / "o.ttl",
        tmp_path / "d.ttl",
        observed_at=FIXED,
        format="text",
        options=ProfileOptions(input_inference=declared),  # type: ignore[arg-type]
    )


def test_the_report_warns_when_none_is_declared_and_the_data_looks_closed(tmp_path: Path) -> None:
    report = _report(tmp_path, CLOSED, "none")
    assert "materialization evidence (subclass, not a verdict): 10 of 10 entities already closed (100%)" in report
    assert "warning: input inference is declared none, but 10 of 10 entities" in report


@pytest.mark.parametrize("declared", ["materialized", "unknown"])
def test_the_report_does_not_warn_when_the_declaration_already_allows_inferences(tmp_path: Path, declared: str) -> None:
    report = _report(tmp_path, CLOSED, declared)
    assert "materialization evidence" in report
    assert "warning" not in report


def test_the_report_does_not_warn_on_open_data(tmp_path: Path) -> None:
    report = _report(tmp_path, OPEN, "none")
    assert "0 of 10 entities already closed (0%)" in report
    assert "warning" not in report


def test_a_handful_of_closed_entities_is_not_enough_to_warn(tmp_path: Path) -> None:
    few = "".join(f"e:m{i} a e:Manager, e:Employee, e:Person .\n" for i in range(WARN_MIN_ELIGIBLE - 1))
    assert "warning" not in _report(tmp_path, few, "none")


def test_the_report_says_nothing_without_a_hierarchy_in_play(tmp_path: Path) -> None:
    assert "materialization evidence" not in _report(tmp_path, "e:a a e:Person .\n", "none")


def test_contradictions_only_concern_a_declaration_of_none() -> None:
    evidence = {
        "subclass": {"eligible_entity_count": 50, "closed_entity_count": 50, "closed_share": 1.0},
        "subproperty": {"eligible_assertion_count": 0, "closed_assertion_count": 0, "closed_share": None},
    }
    assert len(contradictions("none", evidence)) == 1
    assert contradictions("unknown", evidence) == contradictions("materialized", evidence) == []
    assert contradictions("none", None) == []


def test_the_cli_text_report_warns_on_a_contradiction_with_input_inference_none(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "o.ttl").write_text(HIERARCHY)
    (tmp_path / "d.ttl").write_text(PREFIXES + CLOSED)
    argv = ["population", "--ontology", str(tmp_path / "o.ttl"), "--data", str(tmp_path / "d.ttl"), "--format", "text"]
    assert main([*argv, "--input-inference", "none"]) == 0
    assert "warning: input inference is declared none" in capsys.readouterr().out
    assert main([*argv, "--input-inference", "unknown"]) == 0
    assert "warning" not in capsys.readouterr().out
