"""What was not fully checked never reads as conforming, and never yields a failure of its own (issue #75)."""

import json
import re
import warnings
from pathlib import Path
from typing import Any

import pytest
from rdflib import Graph

from ontolint_profile.pipeline import ProfileOptions, profile_files
from ontolint_profile.shapes import (
    _Coverage,  # pyright: ignore[reportPrivateUsage]
    _find_shapes,  # pyright: ignore[reportPrivateUsage]
    profile_shapes,
)

_PREFIXES = """
@prefix ex: <https://example.test/> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
"""
_EX = "https://example.test/"
_JS = 'sh:js [ sh:jsFunctionName "f" ]'
_UNRUN = [_JS, "sh:rule [ a sh:TripleRule ]", "sh:expression false"]
_NODE_COUNTS = (
    "conforming_node_count",
    "violating_node_count",
    "violation_rate",
    "missing_property_node_count",
    "invalid_value_node_count",
    "excess_value_node_count",
)


def ttl(body: str) -> Graph:
    g = Graph()
    g.parse(data=_PREFIXES + body, format="turtle")
    return g


def run(shapes: str, data: str = "ex:a a ex:C .") -> dict[str, Any]:
    return profile_shapes(ttl(data), ttl(shapes))


def shape(report: dict[str, Any], name: str) -> dict[str, Any]:
    return report["shapes"][_EX + name]


def population(report: dict[str, Any]) -> tuple[Any, ...]:
    """Graph level: (targets, conforming, violating, unevaluated, violation rate, results)."""
    g = report["graph"]
    keys = ("target_node_count", "conforming_node_count", "violating_node_count", "unevaluated_node_count")
    return (*(g[k] for k in keys), g["violation_rate"], g["violation_result_count"])


@pytest.mark.parametrize("constraint", _UNRUN)
def test_a_node_of_a_shape_that_is_not_run_is_unevaluated(constraint: str) -> None:
    r = run(f"ex:S sh:targetClass ex:C ; {constraint} .")
    s = shape(r, "S")
    assert s["status"] == "not_evaluable"
    assert s["target_node_count"] == 1
    for key in (*_NODE_COUNTS, "violation_result_count", "severity_distribution"):
        assert s[key] is None, key
    assert population(r) == (0, 0, 0, 1, None, 0)
    assert r["graph"]["unevaluable_shapes"] == [_EX + "S"]


def test_a_node_conforms_only_if_every_shape_targeting_it_was_checked_in_full() -> None:
    r = run(f"ex:S sh:targetClass ex:C ; {_JS} . ex:T sh:targetClass ex:C ; sh:class ex:C .")
    assert shape(r, "T")["status"] == "observed_valid"  # what ex:T says about its own targets stands
    assert population(r) == (0, 0, 0, 1, None, 0)


def test_a_certain_violation_counts_even_on_a_node_partly_checked() -> None:
    # ex:a fails a constraint that did run, ex:b passes all that ran, ex:c is checked in full
    r = run(
        f"ex:S sh:targetNode ex:a, ex:b ; sh:property [ sh:path ex:p ; sh:minCount 1 ], [ sh:path ex:q ; {_JS} ] . "
        "ex:T sh:targetNode ex:c ; sh:class ex:C .",
        "ex:a ex:q 1 . ex:b ex:p 1 ; ex:q 1 . ex:c a ex:C .",
    )
    assert shape(r, "S")["status"] == "not_evaluable"
    assert population(r) == (2, 1, 1, 1, 0.5, 1)
    assert (r["graph"]["missing_property_node_count"], r["graph"]["missing_property_rate"]) == (1, 0.5)


@pytest.mark.parametrize("parameter", ["sh:qualifiedMinCount 1", "sh:qualifiedMaxCount 0"])
def test_a_qualified_value_shape_on_a_node_shape_is_not_run(parameter: str) -> None:
    # pyshacl ignores the constraint there, with a warning, and reports the node as conforming
    r = run(f"ex:S sh:targetClass ex:C ; sh:qualifiedValueShape [ sh:class ex:D ] ; {parameter} .")
    assert shape(r, "S")["status"] == "not_evaluable"
    assert population(r) == (0, 0, 0, 1, None, 0)
    assert r["graph"]["skipped_constraints"] == [{"shape": _EX + "S", "construct": "qualifiedValueShape"}]


def test_findings_of_a_partly_run_shape_are_reported_but_give_no_node_numbers() -> None:
    r = run(f"ex:S sh:targetClass ex:C ; {_JS} ; sh:class ex:Z .")
    s = shape(r, "S")
    assert (s["status"], s["violation_result_count"]) == ("not_evaluable", 1)
    assert s["severity_distribution"] == {"Info": 0, "Violation": 1, "Warning": 0}
    for key in _NODE_COUNTS:
        assert s[key] is None, key
    assert population(r) == (1, 0, 1, 0, 1.0, 1)
    assert len(r["violations"]) == 1


@pytest.mark.parametrize(
    "reference",
    [
        "sh:property [ sh:path ex:q ; sh:node ex:I ]",
        "sh:node ex:I",
        "sh:and ( ex:I )",
        "sh:or ( ex:I )",
    ],
)
def test_a_shape_that_depends_on_an_unrun_shape_is_not_conforming(reference: str) -> None:
    r = run(f"ex:S sh:targetClass ex:C ; {reference} . ex:I {_JS} .", "ex:a a ex:C ; ex:q ex:v .")
    assert shape(r, "S")["status"] == "not_evaluable"
    assert population(r) == (0, 0, 0, 1, None, 0)
    assert r["graph"]["skipped_constraints"] == [{"shape": _EX + "I", "construct": "js"}]


@pytest.mark.parametrize(
    "reference",
    [
        "sh:not ex:I",
        "sh:xone ( ex:I [ sh:class ex:C ] )",
        "sh:property [ sh:path ex:q ; sh:qualifiedValueShape ex:I ; sh:qualifiedMaxCount 0 ]",
        "sh:node [ sh:not ex:I ]",
    ],
)
def test_no_failure_is_invented_by_negating_a_shape_that_was_not_run(reference: str) -> None:
    # pyshacl takes ex:I to conform, so the negation "fails"; nothing established that
    r = run(f"ex:S sh:targetClass ex:C ; {reference} . ex:I {_JS} .", "ex:a a ex:C ; ex:q ex:v .")
    assert (shape(r, "S")["status"], shape(r, "S")["violation_result_count"]) == ("not_evaluable", None)
    assert population(r) == (0, 0, 0, 1, None, 0)
    assert r["violations"] == []
    constructs = {d["construct"] for d in r["graph"]["skipped_constraints"]}
    assert constructs == {"js", "negated_unevaluated_shape"}


def test_a_failure_that_stands_on_its_own_survives() -> None:
    r = run(
        f"ex:S sh:targetClass ex:C ; sh:not ex:I ; sh:class ex:Z . ex:I {_JS} . "
        "ex:T sh:targetClass ex:C ; sh:not [ sh:class ex:C ] ."
    )
    assert [v["component"] for v in r["violations"] if v["shape"] == _EX + "S"] == ["ClassConstraintComponent"]
    assert shape(r, "T")["status"] == "observed_invalid"  # an ordinary sh:not is untouched
    assert population(r) == (1, 0, 1, 0, 1.0, 2)


@pytest.mark.parametrize(
    "shapes",
    [
        f"sh:not [ {_JS} ], [ sh:class ex:C ]",
        f"sh:xone ( [ sh:class ex:C ] [ sh:nodeKind sh:IRI ] [ {_JS} ] )",
    ],
)
def test_a_certain_failure_of_a_negating_component_is_removed_with_the_doubtful_ones(shapes: str) -> None:
    # a documented limit: the profiler does not tell these results apart, so the node is unevaluated, never conforming
    r = run(f"ex:S sh:targetClass ex:C ; {shapes} .")
    assert population(r) == (0, 0, 0, 1, None, 0)


def test_a_double_negation_is_a_pass_that_was_not_established() -> None:
    r = run(f"ex:S sh:targetClass ex:C ; sh:not [ sh:not ex:I ] . ex:I {_JS} .")
    assert (shape(r, "S")["status"], population(r)) == ("not_evaluable", (0, 0, 0, 1, None, 0))


def test_an_ill_formed_deactivated_value_reaches_the_shapes_that_use_it() -> None:
    shapes = (
        'ex:S sh:targetClass ex:C ; sh:property ex:P . ex:P sh:path ex:q ; sh:minCount 1 ; sh:deactivated "false" .'
    )
    r = run(shapes)
    assert shape(r, "S")["status"] == "not_evaluable"
    p = shape(r, "P")
    assert (p["violation_result_count"], p["severity_distribution"], p["missing_property_node_count"]) == (
        None,
        None,
        None,
    )
    assert population(r) == (0, 0, 0, 1, None, 0)


def test_a_properly_deactivated_dependency_leaves_the_shape_evaluated() -> None:
    r = run(f"ex:S sh:targetClass ex:C ; sh:node ex:I . ex:I sh:deactivated true ; {_JS} .")
    assert shape(r, "S")["status"] == "observed_valid"
    assert population(r) == (1, 1, 0, 0, 0.0, 0)


@pytest.mark.filterwarnings("ignore::pyshacl.errors.ShapeRecursionWarning")
def test_a_recursive_shape_is_not_reported_as_conforming() -> None:
    # pyshacl backs out after a few levels: the missing ex:ok five steps down is not found
    shapes = (
        "ex:S sh:targetNode ex:n0 ; sh:property ex:Next . "
        "ex:Next sh:path ex:next ; sh:property ex:Next, ex:Has . ex:Has sh:path ex:ok ; sh:minCount 1 ."
    )
    data = " ".join(f"ex:n{i} ex:next ex:n{i + 1} ." + ("" if i == 5 else f" ex:n{i} ex:ok 1 .") for i in range(8))
    r = run(shapes, data)
    assert shape(r, "S")["status"] == "not_evaluable"
    assert population(r)[:5] == (0, 0, 0, 1, None)
    assert {"shape": _EX + "Next", "construct": "recursion"} in r["graph"]["skipped_constraints"]


def test_a_custom_target_leaves_the_nodes_of_the_other_targets_checked() -> None:
    r = run("ex:S sh:targetClass ex:C ; sh:target [ a sh:SPARQLTarget ] ; sh:class ex:C .")
    s = shape(r, "S")
    assert (s["status"], s["conforming_node_count"]) == ("not_evaluable", None)
    assert population(r) == (1, 1, 0, 0, 0.0, 0)


def test_the_results_of_sparql_constraints_count_like_any_other() -> None:
    r = run('ex:S sh:targetClass ex:C ; sh:sparql [ sh:select "SELECT $this WHERE { $this a ?c }" ] .')
    s = shape(r, "S")
    assert (s["status"], s["violation_result_count"], s["violation_rate"]) == ("observed_invalid", 1, 1.0)
    assert population(r) == (1, 0, 1, 0, 1.0, 1)


def test_the_text_summary_says_how_many_nodes_were_not_evaluated(tmp_path: Any) -> None:
    for name, body in (("o", ""), ("d", "ex:a a ex:C ."), ("s", f"ex:S sh:targetClass ex:C ; {_JS} .")):
        (tmp_path / f"{name}.ttl").write_text(_PREFIXES + body, encoding="utf-8")
    text = profile_files(
        tmp_path / "o.ttl", tmp_path / "d.ttl", format="text", options=ProfileOptions(shapes_path=tmp_path / "s.ttl")
    )
    assert "0 results on 0 of 0 target nodes; 1 nodes not evaluated" in text


def test_a_failed_validation_still_reports_every_discovered_target() -> None:
    r = profile_shapes(
        ttl("ex:a a ex:C ."),
        ttl('ex:S sh:targetClass ex:C ; sh:js [ sh:jsFunctionName "f" ] . ex:T sh:targetClass ex:C ; sh:pattern "(" .'),
    )
    assert "error" in r
    assert (r["graph"]["target_node_count"], r["graph"]["unevaluated_node_count"]) == (1, None)


@pytest.mark.parametrize("kind", ["SPARQLFunction", "JSFunction"])
def test_a_sparql_constraint_that_may_call_an_unregistered_function_is_not_conforming(kind: str) -> None:
    # pyshacl runs the query without the function: the filter errors, so it selects nothing
    r = profile_shapes(
        ttl("ex:a a ex:C ; ex:p 1 ."),
        ttl(
            f"ex:f a sh:{kind} . ex:S sh:targetClass ex:C ; sh:sparql [ sh:select "
            '"SELECT $this WHERE { $this ?p ?v . FILTER(!<https://example.test/f>(?v)) }" ] .'
        ),
    )
    graph = r["graph"]
    assert (graph["conforming_node_count"], graph["unevaluated_node_count"]) == (0, 1)
    assert [c["construct"] for c in graph["skipped_constraints"]] == ["sparql_function"]
    assert r["shapes"]["https://example.test/S"]["status"] == "not_evaluable"


_CHAIN = (
    "ex:S sh:targetNode ex:n0 ; sh:property ex:P . ex:P sh:path ex:p ; sh:property ex:P, ex:M . "
    "ex:M sh:path ex:ok ; sh:minCount 1 ."
)


def test_a_shape_below_a_recursive_one_does_not_report_unchecked_nodes_as_conforming() -> None:
    # pyshacl stops long before ex:n20, the only node without ex:ok, reaches ex:M
    data = " ".join(f"ex:n{i} ex:p ex:n{i + 1} ; ex:ok 1 ." for i in range(20))
    r = run(_CHAIN, data)
    assert (shape(r, "M")["status"], shape(r, "M")["conforming_node_count"]) == ("not_evaluable", None)


def test_the_callers_warning_filters_do_not_turn_recursion_into_a_failed_validation() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        r = run(_CHAIN, " ".join(f"ex:n{i} ex:p ex:n{i + 1} ." for i in range(20)))
    assert "error" not in r
    assert r["graph"]["unevaluated_node_count"] is not None


def _disjoint(path: str, values: str) -> str:
    return (
        f"[ sh:path ex:{path} ; sh:qualifiedValueShape {values} ; sh:qualifiedMinCount 1 ; "
        "sh:qualifiedValueShapesDisjoint true ]"
    )


def test_a_value_shape_shared_by_two_disjoint_property_shapes_is_not_its_own_sibling() -> None:
    # pyshacl leaves a value shape out of its own siblings, so both missing values are certain failures
    r = run(
        f"ex:S sh:targetClass ex:C ; sh:property {_disjoint('p', 'ex:V')}, {_disjoint('q', 'ex:V')} . "
        f"ex:V sh:class ex:D ; {_JS} ."
    )
    assert population(r) == (1, 0, 1, 0, 1.0, 2)


def test_a_disjoint_sibling_that_was_not_run_withholds_only_the_failures_it_could_cause() -> None:
    # for ex:q the unrun ex:V is its own value shape and not a sibling; for ex:p's ex:W it is one
    r = run(
        f"ex:S sh:targetClass ex:C ; sh:property {_disjoint('p', 'ex:V, ex:W')}, {_disjoint('q', 'ex:V')} . "
        f"ex:V {_JS} . ex:W sh:class ex:D ."
    )
    assert population(r) == (1, 0, 1, 0, 1.0, 1)


_FUNCTION = "ex:f a sh:SPARQLFunction . "
_F = "<https://example.test/f>"


@pytest.mark.parametrize(
    ("validator", "query"),
    [
        ("sh:nodeValidator [ sh:select", f"SELECT $this WHERE {{ FILTER(!{_F}($max)) }}"),
        ("sh:validator [ sh:ask", f"ASK {{ FILTER({_F}($value)) }}"),
    ],
)
def test_a_constraint_component_that_calls_an_unregistered_function_has_no_verdict(validator: str, query: str) -> None:
    r = run(
        _FUNCTION + "ex:Comp a sh:ConstraintComponent ; sh:parameter [ sh:path ex:max ] ; "
        f'{validator} "{query}" ] . ex:S sh:targetClass ex:C ; ex:max 1 .'
    )
    assert population(r) == (0, 0, 0, 1, None, 0)
    assert shape(r, "S")["status"] == "not_evaluable"
    assert [c["construct"] for c in r["graph"]["skipped_constraints"]] == ["sparql_function"]


def test_a_violation_made_up_by_a_function_that_did_not_run_is_not_counted() -> None:
    query = f"SELECT $this WHERE {{ $this ?p ?o . FILTER NOT EXISTS {{ $this ?q ?v . FILTER({_F}(?v)) }} }}"
    r = run(_FUNCTION + f'ex:S sh:targetClass ex:C ; sh:sparql [ sh:select "{query}" ] .')
    assert population(r) == (0, 0, 0, 1, None, 0)


def test_a_query_that_calls_no_declared_function_keeps_its_results() -> None:
    r = run(_FUNCTION + 'ex:S sh:targetClass ex:C ; sh:sparql [ sh:select "SELECT $this WHERE { $this ?p ?o }" ] .')
    assert population(r) == (1, 0, 1, 0, 1.0, 1)
    assert shape(r, "S")["status"] == "observed_invalid"


def _function_shapes(constraints: str) -> str:
    return _FUNCTION + f"ex:S sh:targetClass ex:C ; {constraints} ."


_KEPT = 'sh:sparql [ sh:select "SELECT $this WHERE { $this ?p ?o }" ]'


def test_only_the_results_of_the_constraint_that_calls_the_function_are_dropped() -> None:
    r = run(_function_shapes(f'{_KEPT}, [ sh:select "SELECT $this WHERE {{ FILTER({_F}(1)) }}" ]'))
    assert population(r) == (1, 0, 1, 0, 1.0, 1)
    assert (shape(r, "S")["status"], shape(r, "S")["violation_result_count"]) == ("not_evaluable", 1)


def test_a_deactivated_constraint_that_calls_a_function_withholds_nothing() -> None:
    off = f'sh:sparql [ sh:deactivated true ; sh:select "SELECT $this WHERE {{ FILTER({_F}(1)) }}" ]'
    r = run(_function_shapes(f"{_KEPT} ; {off}"))
    assert (shape(r, "S")["status"], population(r)) == ("observed_invalid", (1, 0, 1, 0, 1.0, 1))


@pytest.mark.parametrize(
    "where",
    [
        '{ $this ?p ?o FILTER(?o != \\"Error: (none)\\") }',
        "{ $this ?p ?o } # TODO: (later)",
        "{ $this ?p ?o FILTER(xsd:string(?o) != '') }",
    ],
)
def test_text_that_only_looks_like_a_call_keeps_the_results(where: str) -> None:
    declared = "ex:to_string a sh:SPARQLFunction . ex:none a sh:SPARQLFunction . "
    r = run(declared + f'ex:S sh:targetClass ex:C ; sh:sparql [ sh:select "SELECT $this WHERE {where}" ] .')
    assert population(r) == (1, 0, 1, 0, 1.0, 1)


@pytest.mark.parametrize(
    "condition",
    [
        "?o<ex:limit()",  # no space: not an IRI, a comparison with a call
        "ex:limit ()",
        "<https://example.test/undeclared>(?o)",  # no declaration makes it run either (#177)
        "xsd:date(?o) = ?o",  # a cast rdflib does not have
    ],
)
def test_a_call_that_rdflib_cannot_make_is_found_however_it_is_written(condition: str) -> None:
    query = f"SELECT $this WHERE {{ $this ?p ?o . FILTER NOT EXISTS {{ FILTER({condition}) }} }}"
    r = run(
        'ex:P sh:declare [ sh:prefix "ex" ; sh:namespace "https://example.test/" ] . '
        f'ex:S sh:targetClass ex:C ; sh:sparql [ sh:prefixes ex:P ; sh:select "{query}" ] .'
    )
    assert population(r) == (0, 0, 0, 1, None, 0)
    assert [c["construct"] for c in r["graph"]["skipped_constraints"]] == ["sparql_function"]


def test_a_path_written_into_a_query_is_parsed_with_it() -> None:
    r = run(
        "ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; "
        'sh:sparql [ sh:select "SELECT $this ?value WHERE { $this $PATH* ?value }" ] ] .',
        "ex:a a ex:C ; ex:p 1 .",
    )
    assert r["graph"]["skipped_constraints"] == []
    assert r["graph"]["violating_node_count"] == 1


_COMPONENT = (
    _FUNCTION + "ex:Comp a sh:ConstraintComponent ; sh:parameter [ sh:path ex:flag ] ; "
    f'sh:nodeValidator [ sh:select "SELECT $this WHERE {{ FILTER({_F}($this)) }}" ] ; '
    'sh:propertyValidator [ sh:select "SELECT $this ?value WHERE { $this $PATH ?value }" ] . '
)


def test_a_validator_pyshacl_does_not_select_withholds_nothing() -> None:
    r = run(
        _COMPONENT + "ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; ex:flag true ] .",
        "ex:a a ex:C ; ex:p 1 .",
    )
    assert (population(r), r["graph"]["skipped_constraints"]) == ((1, 0, 1, 0, 1.0, 1), [])


def test_the_validator_pyshacl_selects_is_the_one_looked_at() -> None:
    r = run(_COMPONENT + "ex:S sh:targetClass ex:C ; ex:flag true .")
    assert population(r) == (0, 0, 0, 1, None, 0)


def test_a_component_named_like_a_core_one_does_not_take_its_results_with_it() -> None:
    component = (
        _FUNCTION + "<https://example.test/x#MinCountConstraintComponent> a sh:ConstraintComponent ; "
        f'sh:parameter [ sh:path ex:flag ] ; sh:validator [ sh:ask "ASK {{ FILTER({_F}($value)) }}" ] . '
    )
    r = run(component + "ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; ex:flag true ; sh:minCount 2 ] .")
    assert [v["component"] for v in r["violations"]] == ["MinCountConstraintComponent"]
    assert r["graph"]["violating_node_count"] == 1


@pytest.mark.parametrize("value", ['"false"', '"true"', "1"])
def test_only_a_boolean_true_makes_qualified_value_shapes_disjoint(value: str) -> None:
    # pyshacl ignores any other value, so the unrun sibling cannot have caused the missing value
    r = run(
        "ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; sh:qualifiedValueShape [ sh:class ex:D ] ; "
        f"sh:qualifiedMinCount 1 ; sh:qualifiedValueShapesDisjoint {value} ], "
        f"[ sh:path ex:q ; sh:qualifiedValueShape [ {_JS} ] ; sh:qualifiedMinCount 0 ] ."
    )
    assert population(r) == (1, 0, 1, 0, 1.0, 1)


def test_a_shape_handed_nodes_by_a_custom_target_is_not_fully_checked() -> None:
    r = run(
        "ex:S sh:targetNode ex:a ; sh:target [ a sh:SPARQLTarget ] ; sh:property ex:P . "
        "ex:P sh:path ex:p ; sh:minCount 1 .",
        "ex:a ex:p 1 .",
    )
    assert (shape(r, "P")["status"], shape(r, "P")["conforming_node_count"]) == ("not_evaluable", None)
    assert population(r) == (1, 1, 0, 0, 0.0, 0)  # ex:a itself was checked


def test_a_large_family_of_disjoint_siblings_is_read_once_per_parent(monkeypatch: pytest.MonkeyPatch) -> None:
    # reading every sibling again for each of them made the lookups grow with the square of the family (#75)
    family = 100
    properties = ", ".join(
        f"[ sh:path ex:p{i} ; sh:qualifiedValueShape [ sh:class ex:C ] ; sh:qualifiedMinCount 0 ; "
        "sh:qualifiedValueShapesDisjoint true ]"
        for i in range(family)
    )
    shapes = ttl(f"ex:S sh:targetClass ex:C ; {_JS} ; sh:property {properties} .")
    lookups = 0
    objects = shapes.objects

    def counted(*args: Any, **kwargs: Any) -> Any:
        nonlocal lookups
        lookups += 1
        return objects(*args, **kwargs)

    monkeypatch.setattr(shapes, "objects", counted)
    _Coverage(shapes, dict.fromkeys(_find_shapes(shapes), "on"))
    assert lookups < 40 * family


_PASSES, _FAILS = "ASK { $value a <https://example.test/C> }", "ASK { $value a <urn:absent> }"


def _ask_component(*queries: str, extra: str = "") -> str:
    validators = ", ".join(
        f'[ a sh:SPARQLAskValidator ; sh:message "{n}" ; sh:ask "{query}" ]' for n, query in enumerate(queries)
    )
    return (
        f"ex:Component a sh:ConstraintComponent ; sh:parameter [ sh:path ex:flag ] {extra} ; "
        f"sh:validator {validators} . "
    )


def test_validators_that_differ_leave_no_verdict_and_no_result() -> None:
    # pyshacl takes any one of them, differently from run to run (#191)
    r = run(_ask_component(_PASSES, _FAILS) + "ex:S sh:targetClass ex:C ; ex:flag 1 .")
    assert (shape(r, "S")["status"], population(r)) == ("not_evaluable", (0, 0, 0, 1, None, 0))
    assert r["graph"]["skipped_constraints"] == [{"shape": _EX + "S", "construct": "sparql_choice"}]


def test_validators_that_differ_only_in_their_messages_are_trusted() -> None:
    r = run(_ask_component(_FAILS, _FAILS) + "ex:S sh:targetClass ex:C ; ex:flag 1 .")
    assert (population(r), r["graph"]["skipped_constraints"]) == ((1, 0, 1, 0, 1.0, 1), [])


def test_several_values_of_one_parameter_leave_no_verdict() -> None:
    # SHACL makes each value its own constraint, but pyshacl checks one of them only, so a failing one can be missed
    component = _ask_component("ASK { $value a $flag }")
    r = run(component + "ex:S sh:targetClass ex:C ; ex:flag ex:C, ex:D .")
    assert (shape(r, "S")["status"], population(r)) == ("not_evaluable", (0, 0, 0, 1, None, 0))


def test_parameters_of_one_local_name_share_a_binding_and_leave_no_verdict() -> None:
    component = _ask_component(
        "ASK { FILTER($flag = 1) }", extra=", [ sh:path <https://other.test/flag> ; sh:optional true ]"
    )
    r = run(component + "ex:S sh:targetClass ex:C ; ex:flag 1 ; <https://other.test/flag> 2 .")
    assert (shape(r, "S")["status"], population(r)) == ("not_evaluable", (0, 0, 0, 1, None, 0))


def test_a_choice_under_negation_invents_no_violation() -> None:
    r = run(_ask_component(_PASSES, _FAILS) + "ex:S sh:targetClass ex:C ; sh:not [ ex:flag 1 ] .")
    assert population(r) == (0, 0, 0, 1, None, 0)


def test_no_query_is_trusted_when_calls_can_no_longer_be_found(monkeypatch: pytest.MonkeyPatch) -> None:
    # a release of rdflib that parses otherwise must not make every query look runnable
    monkeypatch.setattr("ontolint_profile.shapes._detects_calls", lambda: False)
    r = run('ex:S sh:targetClass ex:C ; sh:sparql [ sh:select "SELECT $this WHERE { }" ] .')
    assert shape(r, "S")["status"] == "not_evaluable"


def test_the_text_report_says_that_shapes_were_not_fully_checked(tmp_path: Path) -> None:
    # a custom target selects no node the profiler knows, so no node count would show that anything was left out
    onto, data, shapes = tmp_path / "o.ttl", tmp_path / "d.ttl", tmp_path / "s.ttl"
    onto.write_text("")
    data.write_text("<https://example.test/a> a <https://example.test/C> .\n")
    shapes.write_text(_PREFIXES + "ex:S sh:target [ a sh:SPARQLTarget ] ; sh:class ex:D .\n")
    text = profile_files(onto, data, format="text", options=ProfileOptions(shapes_path=shapes))
    expected = "shapes not fully checked: 1 (1 with a custom sh:target, whose nodes are not counted)"
    assert expected + " (see shapes.graph.skipped_constraints)" in text
    shapes.write_text(_PREFIXES + "ex:S sh:targetClass ex:C ; sh:not [ sh:js [] ] .\n")
    text = profile_files(onto, data, format="text", options=ProfileOptions(shapes_path=shapes))
    assert "results can be withheld for 1 (see shapes.graph.skipped_constraints)" in text
    shapes.write_text(_PREFIXES + "ex:S sh:targetClass ex:C ; sh:class ex:C .\n")
    text = profile_files(onto, data, format="text", options=ProfileOptions(shapes_path=shapes))
    assert "not fully checked" not in text


def _is_a(name: str, *paths: str) -> str:
    """A component that holds where the node has the class its parameter names; all parameters are called ``kind``."""
    parameters = ", ".join(f"[ sh:path {path} ]" for path in paths)
    validator = 'sh:validator [ sh:ask "ASK { $value a $kind }" ]'
    return f"ex:{name} a sh:ConstraintComponent ; sh:parameter {parameters} ; {validator} . "


_A = "@prefix a: <https://a.test/> . @prefix b: <https://b.test/> . "


@pytest.mark.parametrize(("first", "second"), [("ex:C", "ex:D"), ("ex:D", "ex:C")])
def test_components_whose_parameters_share_a_local_name_are_each_run(first: str, second: str) -> None:
    # pyshacl binds names per component, so there is no choice here and the failing one must be reported
    shapes = _A + _is_a("A", "a:kind") + _is_a("B", "b:kind")
    r = run(shapes + f"ex:S sh:targetClass ex:C ; a:kind {first} ; b:kind {second} .")
    assert (population(r), r["graph"]["skipped_constraints"]) == ((1, 0, 1, 0, 1.0, 1), [])


def test_components_whose_parameters_share_a_local_name_are_each_run_under_negation() -> None:
    shapes = _A + _is_a("A", "a:kind") + _is_a("B", "b:kind")
    r = run(shapes + "ex:S sh:targetClass ex:C ; sh:not [ a:kind ex:C ; b:kind ex:D ] .")
    assert (population(r), r["graph"]["skipped_constraints"]) == ((1, 1, 0, 0, 0.0, 0), [])


def test_a_choice_in_one_component_takes_nothing_from_another_that_shares_its_parameter() -> None:
    # ex:A has two values for the name "kind" and no verdict; ex:B has one, b:kind, which the node fails
    shapes = _A + _is_a("A", "a:kind", "b:kind") + _is_a("B", "b:kind")
    r = run(shapes + "ex:S sh:targetClass ex:C ; a:kind ex:C ; b:kind ex:D .")
    assert population(r) == (1, 0, 1, 0, 1.0, 1)
    assert r["graph"]["skipped_constraints"] == [{"shape": _EX + "S", "construct": "sparql_choice"}]


@pytest.mark.parametrize("parameter", ["ex:flag", "<http://www.w3.org/2000/01/rdf-schema#seeAlso>"])
def test_a_negation_is_listed_whatever_pyshacl_picked(parameter: str) -> None:
    # neither validator passes, so there is no result to drop here; with another pick there could be one
    validators = '[ sh:ask "ASK { $value a <urn:absent> }" ], [ sh:ask "ASK { $value a <urn:other> }" ]'
    component = f"ex:K a sh:ConstraintComponent ; sh:parameter [ sh:path {parameter} ] ; sh:validator {validators} . "
    r = run(component + f"ex:S sh:targetClass ex:C ; sh:not [ {parameter} ex:T, ex:U ] .")
    assert population(r) == (0, 0, 0, 1, None, 0)
    listed = [s for s in r["graph"]["skipped_constraints"] if s["construct"] == "negated_unevaluated_shape"]
    assert listed == [{"shape": _EX + "S", "construct": "negated_unevaluated_shape"}]


def test_a_parent_of_an_untrusted_property_shape_negates_nothing() -> None:
    r = run(
        "ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; "
        'sh:sparql [ sh:select "SELECT $this WHERE { FILTER(<urn:f>($this)) }" ] ] .'
    )
    assert [s["construct"] for s in r["graph"]["skipped_constraints"]] == ["sparql_function"]


def test_a_shape_that_is_not_run_at_all_is_not_listed_as_negating() -> None:
    r = run(
        f"ex:S sh:targetClass ex:C ; sh:deactivated true ; sh:property ex:P . ex:P sh:path ex:p ; sh:not [ {_JS} ] ."
    )
    assert [s for s in r["graph"]["skipped_constraints"] if s["construct"] == "negated_unevaluated_shape"] == []


def test_the_migration_example_in_the_catalog_is_what_the_profiler_reports() -> None:
    catalog = (Path(__file__).parents[1] / "docs" / "metric-catalog.md").read_text(encoding="utf-8")
    before, after = (json.loads(block) for block in re.findall(r"```json\n(\{\"target_node_count.*?)\n```", catalog))
    r = run(
        f"ex:S sh:targetClass ex:C ; {_JS} . ex:T sh:targetClass ex:D ; sh:class ex:D .", "ex:a a ex:C . ex:b a ex:D ."
    )
    assert {key: r["graph"][key] for key in after} == after
    assert before["target_node_count"] == after["target_node_count"] + after["unevaluated_node_count"]
