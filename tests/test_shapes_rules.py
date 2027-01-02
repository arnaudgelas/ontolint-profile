"""``sh:rule`` adds triples and checks none, so it withholds no verdict on the triples as given (#213)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from rdflib import Graph

from ontolint_profile import ProfileOptions, profile_files_as_profile, text_report
from ontolint_profile.shapes import profile_shapes

PREFIXES = "@prefix ex: <https://example.test/> . @prefix sh: <http://www.w3.org/ns/shacl#> .\n"
RULE = "sh:rule [ a sh:TripleRule ; sh:subject sh:this ; sh:predicate ex:q ; sh:object 1 ]"
DATA = "ex:a a ex:C ; ex:p 1 . ex:b a ex:C ."
S = "https://example.test/S"


def run(shapes: str) -> dict[str, Any]:
    parsed = [Graph().parse(data=PREFIXES + text, format="turtle") for text in (DATA, shapes)]
    return profile_shapes(parsed[0], parsed[1])


def without_rules(report: dict[str, Any]) -> dict[str, Any]:
    del report["graph"]["shapes_with_unapplied_rules"]
    return report


@pytest.mark.parametrize(
    "shapes",
    [
        "ex:S a sh:NodeShape ; sh:targetClass ex:C {rule} .",
        "ex:S a sh:NodeShape ; sh:targetClass ex:C {rule} ; sh:property ex:P . ex:P sh:path ex:p ; sh:minCount 1 .",
        "ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:property ex:P . ex:P sh:path ex:p ; sh:minCount 1 {rule} .",
        "ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:node ex:B . ex:B a sh:NodeShape {rule} .",
        "ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:not ex:B . ex:B a sh:NodeShape {rule} .",
        'ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:js [ sh:jsFunctionName "f" ] {rule} .',
    ],
)
def test_the_report_is_the_one_without_the_rule(shapes: str) -> None:
    with_rule, without = run(shapes.replace("{rule}", f"; {RULE}")), run(shapes.replace("{rule}", ""))
    assert len(with_rule["graph"]["shapes_with_unapplied_rules"]) == 1
    assert without["graph"]["shapes_with_unapplied_rules"] == []
    assert without_rules(with_rule) == without_rules(without)


def test_a_failing_node_and_a_conforming_one_both_have_a_verdict() -> None:
    graph = run(f"ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; sh:minCount 1 ] ; {RULE} .")["graph"]
    assert (graph["conforming_node_count"], graph["violating_node_count"], graph["violation_rate"]) == (1, 1, 0.5)
    assert (graph["unevaluated_node_count"], graph["skipped_constraints"]) == (0, [])
    assert graph["shapes_with_unapplied_rules"] == [S]


@pytest.mark.parametrize(
    "shapes",
    [
        f"ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:deactivated true ; {RULE} .",
        "ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:rule [ a sh:TripleRule ; sh:deactivated true ] .",
    ],
)
def test_a_rule_that_would_not_run_anyway_is_not_listed(shapes: str) -> None:
    assert run(shapes)["graph"]["shapes_with_unapplied_rules"] == []


def test_a_shape_that_could_not_be_run_is_listed_for_its_rules_too() -> None:
    graph = run(f"ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:deactivated 'false' ; {RULE} .")["graph"]
    assert graph["unevaluated_by_construct"] == {"deactivated": 2}
    assert graph["shapes_with_unapplied_rules"] == [S]


def test_a_shapes_graph_that_demands_its_rules_is_still_refused() -> None:
    """``sh:entailment sh:Rules`` is how a shapes graph says that the verdict needs them (SHACL-AF)."""
    report = run(f"ex:S sh:targetClass ex:C ; {RULE} . ex:graph sh:entailment sh:Rules .")
    assert "sh:entailment" in report["error"]
    assert report["graph"]["violation_rate"] is None
    assert report["graph"]["shapes_with_unapplied_rules"] == [S]  # read from the shapes graph, not from a result


def test_the_text_report_says_that_rules_were_not_applied(tmp_path: Path) -> None:
    paths = [tmp_path / name for name in ("o.ttl", "d.ttl", "s.ttl")]
    line = "shapes whose rules (sh:rule) were not applied: 1 (the data is checked as given)"
    for rule, expected in ((f"; {RULE}", [line]), ("", [])):
        for path, text in zip(paths, ("", DATA, f"ex:S sh:targetClass ex:C {rule} ."), strict=True):
            path.write_text(PREFIXES + text, encoding="utf-8")
        report = text_report(profile_files_as_profile(paths[0], paths[1], options=ProfileOptions(shapes_path=paths[2])))
        assert [found for found in report.splitlines() if "sh:rule" in found] == expected
