"""Which construct leaves how many nodes without a verdict, and the script that measures it (#207)."""

import sys
from pathlib import Path
from typing import Any

import measure_shacl_coverage as measure
import pytest
from rdflib import Graph

from ontolint_profile.shapes import profile_shapes

_PREFIXES = "@prefix ex: <https://example.test/> . @prefix sh: <http://www.w3.org/ns/shacl#> .\n"
_DATA = "ex:a a ex:C . ex:b a ex:C, ex:D . ex:c a ex:D ."
_JS = 'sh:js [ sh:jsFunctionName "f" ]'


def run(shapes: str, data: str = _DATA) -> dict[str, Any]:
    parsed = [Graph().parse(data=_PREFIXES + text, format="turtle") for text in (data, shapes)]
    return profile_shapes(parsed[0], parsed[1])["graph"]


@pytest.mark.parametrize(
    ("shapes", "expected"),
    [
        ("ex:S sh:targetClass ex:C ; sh:class ex:C .", {}),
        (f"ex:S sh:targetClass ex:C ; {_JS} .", {"js": 2}),
        # a node withheld for two reasons counts under both
        (
            f"ex:S sh:targetClass ex:C ; {_JS} . ex:T sh:targetClass ex:D ; sh:expression false .",
            {"js": 2, "expression": 2},
        ),
        # handed on through any chain of references, under the name of what started it
        (f"ex:S sh:targetClass ex:C ; sh:node ex:M . ex:M sh:node ex:B . ex:B a sh:NodeShape ; {_JS} .", {"js": 2}),
        (f"ex:S sh:targetClass ex:C ; sh:not ex:B . ex:B a sh:NodeShape ; {_JS} .", {"js": 2}),
        ("ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; sh:node ex:S ] .", {"recursion": 2}),
        ("ex:S sh:targetClass ex:C ; sh:minCout 1 .", {"unknown_parameter": 2}),
        ('ex:S sh:targetClass ex:C ; sh:deactivated "false" .', {"deactivated": 2}),
        ('ex:S sh:targetClass ex:C ; sh:node ex:B . ex:B sh:class ex:C ; sh:deactivated "false" .', {"deactivated": 2}),
        # a node that is known to fail has a verdict
        (f"ex:S sh:targetClass ex:C ; {_JS} ; sh:class ex:D .", {"js": 1}),
        (f"ex:S sh:targetClass ex:C ; {_JS} ; sh:class ex:Absent .", {}),
        (
            f'ex:S sh:targetClass ex:C ; {_JS} ; sh:target [ a sh:SPARQLTarget ; sh:select "SELECT ?this {{}}" ] .',
            {"js": 2},
        ),
        # what a custom target selects is unknown, so it withholds no counted node
        ('ex:S sh:targetClass ex:C ; sh:target [ a sh:SPARQLTarget ; sh:select "SELECT ?this {}" ] .', {}),
    ],
)
def test_nodes_without_a_verdict_are_counted_per_construct(shapes: str, expected: dict[str, int]) -> None:
    graph = run(shapes)
    assert graph["unevaluated_by_construct"] == expected
    assert bool(graph["unevaluated_node_count"]) == bool(expected)
    assert all(count <= graph["unevaluated_node_count"] for count in expected.values())
    assert set(expected) <= {c["construct"] for c in graph["skipped_constraints"]}


def test_overlapping_direct_and_negated_causes_are_attributed_by_hand() -> None:
    """Worked out by hand, node by node.

    ex:S targets a, b, c: its own sh:js, and sh:not of ex:B, which has an sh:expression. ex:T targets c, d: only
    sh:node ex:B.
    ex:S also requires a name, which a lacks: a fails for certain. So a has a verdict; b and c are withheld by js and
    by expression; d by expression alone. ex:U targets e and is checked in full.
    """
    data = """ex:a a ex:C . ex:b a ex:C ; ex:name "b" . ex:c a ex:C, ex:D ; ex:name "c" . ex:d a ex:D .
        ex:e a ex:E ."""
    graph = run(
        f"""ex:S sh:targetClass ex:C ; {_JS} ; sh:not ex:B ; sh:property [ sh:path ex:name ; sh:minCount 1 ] .
        ex:T sh:targetClass ex:D ; sh:node ex:B . ex:B a sh:NodeShape ; sh:expression false .
        ex:U sh:targetClass ex:E ; sh:class ex:E .""",
        data,
    )
    assert graph["unevaluated_by_construct"] == {"js": 2, "expression": 3}  # {b, c} and {b, c, d}
    assert graph["unevaluated_node_count"] == 3
    assert (graph["target_node_count"], graph["violating_node_count"], graph["conforming_node_count"]) == (2, 1, 1)


@pytest.mark.parametrize(
    ("shapes", "expected"),
    [
        (f"{_JS} ; sh:minCout 1 .", {"deactivated": 1, "js": 1, "unknown_parameter": 1}),
        # the shape is not run, so what it refers to is not followed
        (f"sh:node ex:B . ex:B a sh:NodeShape ; {_JS} .", {"deactivated": 1}),
    ],
)
def test_an_ill_formed_deactivated_hides_no_other_cause(shapes: str, expected: dict[str, int]) -> None:
    graph = run(f'ex:S sh:targetClass ex:C ; sh:deactivated "false" ; {shapes}', "ex:a a ex:C .")
    assert graph["unevaluated_by_construct"] == expected
    assert graph["unevaluated_node_count"] == 1


def test_a_failed_validation_counts_nothing_per_construct() -> None:
    assert run(f"ex:S sh:targetClass ex:C ; {_JS} ; sh:minCount 1 .")["unevaluated_by_construct"] is None


def test_mutually_dependent_shapes_name_the_same_constructs() -> None:
    shapes = f"ex:S sh:targetClass ex:C ; sh:node ex:T . ex:T sh:targetClass ex:D ; sh:node ex:S ; {_JS} ."
    assert run(shapes)["unevaluated_by_construct"] == {"js": 3, "recursion": 3}


def test_the_synthetic_patterns_lose_what_the_documentation_says() -> None:
    measured = {name: measure.loss(profile_shapes(*pattern)) for name, pattern in measure.synthetic().items()}
    page = (Path(__file__).resolve().parent.parent / "docs" / "shacl-coverage-loss.md").read_text(encoding="utf-8")
    for name, loss in measured.items():
        assert loss is not None
        assert loss.judged + loss.unevaluated == 100
        assert loss.violating == 10  # nothing certain is lost, and nothing is made up
        assert loss.bounds is not None
        assert loss.bounds[0] == 0.1
        assert f"| {name} | {loss.unevaluated}% | {loss.rate:.1%} |" in page


@pytest.mark.parametrize(
    "case",
    [
        ("sh:class ex:C", "true", "agrees"),
        ("sh:class ex:D", "false", "agrees"),
        ("sh:class ex:C", "false", "WRONG: conforming"),
        ("sh:class ex:D", "true", "WRONG: violation"),
        (_JS, "false", "withheld"),
        (_JS, "true", "withheld"),
        # not evaluable, but no node of the data is without a verdict because of it
        (f"sh:class ex:C . ex:T a sh:NodeShape ; {_JS}", "true", "agrees"),
        (f"sh:class ex:C . ex:T a sh:NodeShape ; {_JS}", "false", "WRONG: conforming"),
        (f"sh:class ex:D ; {_JS}", "false", "agrees"),
        ('sh:class ex:C ; sh:target [ a sh:SPARQLTarget ; sh:select "SELECT ?this {}" ]', "true", "targets unknown"),
        ("sh:minCount 1", "true", "failed validation"),
        ("sh:minCount 1", None, "failure, as expected"),
        ("sh:class ex:C", None, "no failure where one is expected"),
    ],
)
def test_a_wrong_verdict_on_a_suite_is_told_from_a_withheld_one(
    case: tuple[str, str | None, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shape, conforms, verdict = case
    result = f"[ sh:conforms {conforms} ]" if conforms else "sht:Failure"
    (tmp_path / "case 1.ttl").write_text(
        f"""{_PREFIXES}@prefix sht: <http://www.w3.org/ns/shacl-test#> .
        @prefix mf: <http://www.w3.org/2001/sw/DataAccess/tests/test-manifest#> .
        ex:a a ex:C . ex:S sh:targetClass ex:C ; {shape} .
        <#t> a sht:Validate ; mf:action [ sht:dataGraph <> ; sht:shapesGraph <> ] ; mf:result {result} .""",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["measure", "--w3c", str(tmp_path)])
    measure.main()
    assert capsys.readouterr().out.splitlines()[-1] == str({verdict: 1})


def test_a_test_that_agrees_still_shows_its_nodes_without_a_verdict(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # ex:a lacks a type and fails; ex:b is without a verdict
    (tmp_path / "case.ttl").write_text(
        f"""{_PREFIXES}@prefix sht: <http://www.w3.org/ns/shacl-test#> .
        @prefix mf: <http://www.w3.org/2001/sw/DataAccess/tests/test-manifest#> .
        ex:a a ex:C . ex:b a ex:C, ex:D . ex:S sh:targetClass ex:C ; sh:class ex:D ; {_JS} .
        <#t> a sht:Validate ; mf:action [ sht:dataGraph <> ; sht:shapesGraph <> ] ;
          mf:result [ sh:conforms false ] .""",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["measure", "--w3c", str(tmp_path)])
    measure.main()
    assert capsys.readouterr().out.splitlines() == [
        "case.ttl: agrees, but 1 nodes without a verdict",
        "nodes without a verdict: 1",
        "{'agrees': 1}",
    ]


def test_a_row_says_what_the_rate_hides(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "s.ttl").write_text(f"{_PREFIXES}ex:S sh:targetClass ex:C ; {_JS} ; sh:class ex:D .", encoding="utf-8")
    (tmp_path / "d.ttl").write_text(_PREFIXES + _DATA, encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["measure", str(tmp_path / "s.ttl"), str(tmp_path / "d.ttl")])
    measure.main()
    assert capsys.readouterr().out == (
        "2 targeted, 1 without a verdict (50.0%); violation rate 100.0% (all targets: 50.0% to 100.0%); "
        "by construct {'js': 1}; shapes not evaluable 1 of 1\n"
    )
