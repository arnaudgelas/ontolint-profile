"""``sh:deactivated`` (SHACL 1.0, section 2.1.5): a deactivated shape is not evaluated and must not look conforming."""

from pathlib import Path
from typing import Any

import pytest
from rdflib import Graph

from ontolint_profile.pipeline import ProfileOptions, profile_files
from ontolint_profile.shapes import profile_shapes

_PREFIXES = """
@prefix ex: <https://example.test/> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""
_EX = "https://example.test/"
_DATA = "ex:a a ex:C ; ex:p 1 ; ex:ref ex:b . ex:b a ex:D ."
_UNEVALUATED = {"conforming_node_count": None, "violating_node_count": None, "violation_rate": None}


def ttl(body: str) -> Graph:
    g = Graph()
    g.parse(data=_PREFIXES + body, format="turtle")
    return g


def run(shapes: str, data: str = _DATA) -> dict[str, Any]:
    return profile_shapes(ttl(data), ttl(shapes))


def entry(report: dict[str, Any], name: str) -> dict[str, Any]:
    return report["shapes"][_EX + name]


def property_entries(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for k, e in report["shapes"].items() if k.startswith("_:") and e["kind"] == "property"]


def assert_excluded(e: dict[str, Any]) -> None:
    assert e["status"] == "excluded_by_scope"
    assert e["nested"] is False
    assert {k: e[k] for k in _UNEVALUATED} == _UNEVALUATED
    assert e["violation_result_count"] == 0
    assert e["missing_property_rate"] is None


def assert_identities(graph: dict[str, Any]) -> None:
    assert graph["conforming_node_count"] + graph["violating_node_count"] == graph["target_node_count"]
    assert graph["node_shape_count"] + graph["property_shape_count"] == graph["shape_count"]


def test_deactivated_shape_and_its_property_shape_are_not_reported_as_conforming() -> None:
    r = run(
        "ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:deactivated true ;"
        " sh:property [ sh:path ex:p ; sh:datatype xsd:string ] ."
    )
    s = entry(r, "S")
    assert_excluded(s)
    assert s["deactivated"] is True
    assert s["target_node_count"] == 1
    (prop,) = property_entries(r)
    assert_excluded(prop)
    assert prop["deactivated"] is False
    assert prop["target_node_count"] == 0
    g = r["graph"]
    assert (g["shape_count"], g["shapes_with_targets"], g["shape_coverage_rate"]) == (0, 0, None)
    assert (g["target_node_count"], g["conforming_node_count"], g["violation_rate"]) == (0, 0, None)
    assert g["shapes_without_targets"] == []
    assert len(g["excluded_shapes"]) == 2
    assert_identities(g)


def test_only_the_active_shapes_make_up_the_graph_numbers() -> None:
    r = run(
        "ex:On sh:targetClass ex:C ; sh:class ex:Z . ex:Off sh:targetClass ex:D ; sh:deactivated true ; sh:class ex:Z ."
    )
    g = r["graph"]
    assert entry(r, "On")["status"] == "observed_invalid"
    assert_excluded(entry(r, "Off"))
    assert (g["shape_count"], g["target_node_count"], g["violating_node_count"]) == (1, 1, 1)
    assert g["violation_rate"] == 1.0
    assert g["shape_coverage_rate"] == 1.0
    assert g["excluded_shapes"] == [_EX + "Off"]
    assert_identities(g)


def test_a_node_targeted_by_an_active_and_a_deactivated_shape_still_counts() -> None:
    r = run("ex:On sh:targetClass ex:C ; sh:class ex:C . ex:Off sh:targetClass ex:C ; sh:deactivated true .")
    assert (r["graph"]["target_node_count"], r["graph"]["conforming_node_count"]) == (1, 1)


def test_deactivated_property_shape_is_excluded_and_its_parent_is_not() -> None:
    r = run(
        "ex:S sh:targetClass ex:C ; sh:property ex:P . ex:P sh:path ex:missing ; sh:minCount 1 ; sh:deactivated true ."
    )
    assert entry(r, "S")["status"] == "observed_valid"
    assert_excluded(entry(r, "P"))
    assert entry(r, "P")["deactivated"] is True
    assert entry(r, "P")["target_node_count"] == 1
    assert r["graph"]["shape_count"] == 1


def test_property_shape_with_its_own_target_stays_active_under_a_deactivated_parent() -> None:
    r = run(
        "ex:S sh:targetClass ex:C ; sh:deactivated true ; sh:property ex:P ."
        " ex:P sh:path ex:missing ; sh:minCount 1 ; sh:targetNode ex:b ."
    )
    p = entry(r, "P")
    assert (p["status"], p["target_node_count"], p["violating_node_count"]) == ("observed_invalid", 1, 1)
    assert_excluded(entry(r, "S"))
    assert entry(r, "S")["violation_result_count"] == 0
    assert (r["graph"]["target_node_count"], r["graph"]["violating_node_count"]) == (1, 1)


def test_property_shape_shared_with_an_active_parent_is_active() -> None:
    r = run(
        "ex:On sh:targetClass ex:C ; sh:property ex:P . ex:Off sh:targetClass ex:D ; sh:deactivated true ;"
        " sh:property ex:P . ex:P sh:path ex:missing ; sh:minCount 1 ."
    )
    assert (entry(r, "P")["status"], entry(r, "P")["target_node_count"]) == ("observed_invalid", 1)
    assert entry(r, "On")["violation_result_count"] == 1
    assert_excluded(entry(r, "Off"))
    assert r["graph"]["target_node_count"] == 1


@pytest.mark.parametrize(
    ("reference", "status"),
    [
        ("sh:node ex:I", "observed_valid"),
        ("sh:and ( ex:I )", "observed_valid"),
        ("sh:or ( ex:I [ sh:class ex:Z ] )", "observed_valid"),
        ("sh:xone ( ex:I [ sh:class ex:Z ] )", "observed_valid"),
        ("sh:xone ( ex:I [ sh:class ex:C ] )", "observed_invalid"),
        ("sh:not ex:I", "observed_invalid"),
        ("sh:property [ sh:path ex:ref ; sh:qualifiedValueShape ex:I ; sh:qualifiedMaxCount 0 ]", "observed_invalid"),
        ("sh:property [ sh:path ex:ref ; sh:qualifiedValueShape ex:I ; sh:qualifiedMinCount 1 ]", "observed_valid"),
    ],
)
def test_every_node_conforms_to_a_deactivated_shape_used_by_an_active_one(reference: str, status: str) -> None:
    r = run(f"ex:S sh:targetClass ex:C ; {reference} . ex:I sh:class ex:Z ; sh:deactivated true .")
    assert entry(r, "S")["status"] == status
    assert_excluded(entry(r, "I"))
    assert _EX + "I" not in r["graph"]["nested_shapes"]
    assert r["graph"]["excluded_shapes"] == [_EX + "I"]
    assert_identities(r["graph"])


@pytest.mark.parametrize(
    "reference",
    ["sh:node ex:I", "sh:not ex:I", "sh:and ( ex:I )", "sh:or ( ex:I )", "sh:xone ( ex:I )", "sh:property ex:I"],
)
def test_shapes_reached_only_through_a_deactivated_shape_are_excluded(reference: str) -> None:
    r = run(f"ex:S sh:targetClass ex:C ; sh:deactivated true ; {reference} . ex:I sh:node ex:J . ex:J sh:class ex:Z .")
    assert_excluded(entry(r, "I"))
    assert_excluded(entry(r, "J"))
    assert r["graph"]["nested_shapes"] == []
    assert r["graph"]["shapes_without_targets"] == []


def test_a_shape_also_reached_from_an_active_shape_stays_nested() -> None:
    r = run(
        "ex:On sh:targetClass ex:C ; sh:node ex:I . ex:Off sh:targetClass ex:C ; sh:deactivated true ; sh:node ex:I ."
        " ex:I sh:class ex:C ."
    )
    assert (entry(r, "I")["status"], entry(r, "I")["nested"]) == ("not_applicable", True)


def test_property_shape_of_a_nested_and_a_deactivated_shape_is_nested() -> None:
    r = run(
        "ex:On sh:targetClass ex:C ; sh:node ex:N . ex:N sh:property ex:P ."
        " ex:Off sh:deactivated true ; sh:property ex:P . ex:P sh:path ex:p ; sh:minCount 1 ."
    )
    assert (entry(r, "P")["status"], entry(r, "P")["nested"]) == ("not_applicable", True)


def test_reference_cycle_behind_a_deactivated_shape_is_excluded() -> None:
    r = run("ex:S sh:targetClass ex:C ; sh:deactivated true ; sh:node ex:I . ex:I sh:node ex:J . ex:J sh:node ex:I .")
    assert_excluded(entry(r, "I"))
    assert_excluded(entry(r, "J"))


def test_sibling_of_a_disjoint_qualified_shape_is_still_used() -> None:
    qualified = "sh:qualifiedValueShapesDisjoint true ; sh:qualifiedMinCount 1"
    r = run(
        "ex:S sh:targetClass ex:C ; sh:property ex:A, ex:B ."
        f" ex:A sh:path ex:ref ; sh:qualifiedValueShape ex:QA ; {qualified} ."
        f" ex:B sh:path ex:ref ; sh:qualifiedValueShape ex:QB ; {qualified} ; sh:deactivated true ."
        " ex:QA sh:class ex:D . ex:QB sh:class ex:D ."
    )
    # pyshacl consults the sibling's value shape even though the sibling property shape is deactivated
    assert entry(r, "A")["status"] == "observed_invalid"
    assert entry(r, "QB")["status"] == "not_applicable"


@pytest.mark.parametrize("value", ["true", '"1"^^xsd:boolean'])
def test_boolean_true_deactivates(value: str) -> None:
    r = run(f"ex:S sh:targetClass ex:C ; sh:class ex:Z ; sh:deactivated {value} .")
    assert_excluded(entry(r, "S"))


@pytest.mark.parametrize("value", ["false", '"0"^^xsd:boolean'])
def test_boolean_false_does_not(value: str) -> None:
    r = run(f"ex:S sh:targetClass ex:C ; sh:class ex:Z ; sh:deactivated {value} .")
    assert (entry(r, "S")["status"], entry(r, "S")["deactivated"]) == ("observed_invalid", False)
    assert r["graph"]["excluded_shapes"] == []


@pytest.mark.filterwarnings("ignore::UserWarning")
@pytest.mark.parametrize("value", ['"false"', '"true"', '"false"@en', "1", '"TRUE"^^xsd:boolean'])
def test_ill_formed_value_that_pyshacl_skips_is_not_evaluable(value: str) -> None:
    # pyshacl applies Python truthiness, so even the string "false" silently switches the shape off
    r = run(
        f"ex:S sh:targetClass ex:C ; sh:class ex:Z ; sh:deactivated {value} ; sh:property ex:P ."
        " ex:P sh:path ex:missing ; sh:minCount 1 ."
    )
    s, p = entry(r, "S"), entry(r, "P")
    assert (s["status"], p["status"], s["deactivated"]) == ("not_evaluable", "not_evaluable", False)
    assert s["conforming_node_count"] is None
    assert r["graph"]["skipped_constraints"] == [{"shape": _EX + "S", "construct": "deactivated"}]
    assert (r["graph"]["target_node_count"], r["graph"]["conforming_node_count"]) == (0, 0)
    assert r["graph"]["excluded_shapes"] == []


@pytest.mark.filterwarnings("ignore::UserWarning")
@pytest.mark.parametrize("value", ["0", '""', '"yes"^^xsd:boolean'])
def test_ill_formed_value_that_pyshacl_ignores_leaves_the_shape_evaluated(value: str) -> None:
    r = run(f"ex:S sh:targetClass ex:C ; sh:class ex:Z ; sh:deactivated {value} .")
    assert entry(r, "S")["status"] == "observed_invalid"


@pytest.mark.parametrize("value", ["ex:yes", "true, false"])
def test_value_pyshacl_rejects_fails_validation(value: str) -> None:
    r = run(f"ex:S sh:targetClass ex:C ; sh:deactivated {value} .")
    assert r["error"].startswith("shacl_validation_failed")
    assert entry(r, "S")["status"] == "not_evaluable"


def test_deactivated_sparql_shape_is_excluded_not_unevaluable() -> None:
    r = run('ex:S sh:targetClass ex:C ; sh:deactivated true ; sh:sparql [ sh:select "garbage" ] .')
    assert_excluded(entry(r, "S"))
    assert r["graph"]["unevaluable_shapes"] == []
    assert r["graph"]["skipped_constraints"] == []


def test_deactivated_shape_stays_excluded_when_validation_fails() -> None:
    r = run("ex:Off sh:targetClass ex:C ; sh:deactivated true . ex:Bad sh:targetClass ex:C ; sh:deactivated ex:x .")
    assert "error" in r
    assert_excluded(entry(r, "Off"))
    assert entry(r, "Bad")["status"] == "not_evaluable"


def test_text_report_names_excluded_shapes(tmp_path: Path) -> None:
    ontology, data, shapes = (tmp_path / n for n in ("o.ttl", "d.ttl", "s.ttl"))
    ontology.write_text(_PREFIXES, encoding="utf-8")
    data.write_text(_PREFIXES + _DATA, encoding="utf-8")
    shapes.write_text(_PREFIXES + "ex:S sh:targetClass ex:C ; sh:deactivated true .", encoding="utf-8")
    text = profile_files(ontology, data, format="text", options=ProfileOptions(shapes_path=shapes))
    assert "shapes excluded as deactivated: 1" in text
    shapes.write_text(_PREFIXES + "ex:S sh:targetClass ex:C .", encoding="utf-8")
    text = profile_files(ontology, data, format="text", options=ProfileOptions(shapes_path=shapes))
    assert "excluded as deactivated" not in text


@pytest.mark.parametrize("value", ["true", '"false"'])
def test_an_active_property_shape_does_not_inherit_targets_from_a_skipped_parent(value: str) -> None:
    # ex:P is evaluated only through ex:Live, which matches nothing: ex:Off's target is never checked against it
    r = run(
        f"ex:Off sh:targetClass ex:C ; sh:deactivated {value} ; sh:property ex:P ."
        " ex:Live sh:targetClass ex:Nothing ; sh:property ex:P . ex:P sh:path ex:missing ; sh:minCount 1 ."
    )
    assert (entry(r, "P")["status"], entry(r, "P")["target_node_count"]) == ("not_observed", 0)
    assert r["graph"]["target_node_count"] == 0
