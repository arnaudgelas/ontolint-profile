"""Nested shapes are not "shapes without targets", and result counts are not node counts (issue #5).

Found while profiling: a node shape with ``sh:or ( [ sh:path ex:price ; ... ] [ sh:path ex:count ; ... ] )`` reported
its two alternatives as ``not_observed`` and listed them in ``shapes_without_targets``, halving
``shape_coverage_rate``. Both alternatives are evaluated on every target of the node shape. A shapes owner reading
the list as "inactive shapes" would delete working constraints.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from ontolint_profile import ProfileOptions, profile_files
from ontolint_profile.shapes import profile_shapes
from tests.test_shapes import SHAPES_NS, ttl

_DATA = "ex:a a ex:Product ; ex:price 3 . ex:b a ex:Product ; ex:count 2 . ex:c a ex:Product ."


def _nested_labels(result: dict[str, object]) -> list[str]:
    graph = result["graph"]
    assert isinstance(graph, dict)
    return cast("list[str]", graph["nested_shapes"])


def test_shapes_inside_sh_or_are_nested_not_unobserved() -> None:
    shapes = ttl(
        """
        ex:ProductShape a sh:NodeShape ; sh:targetClass ex:Product ;
            sh:or ( [ sh:path ex:price ; sh:minCount 1 ] [ sh:path ex:count ; sh:minCount 1 ] ) ;
            sh:property [ sh:path ex:name ; sh:maxCount 1 ] .
        """
    )
    r = profile_shapes(ttl(_DATA), shapes)
    g = r["graph"]
    assert len(g["nested_shapes"]) == 2
    assert g["shapes_without_targets"] == []
    assert (g["shape_count"], g["node_shape_count"], g["property_shape_count"]) == (2, 1, 1)
    assert g["shape_coverage_rate"] == 1.0
    for label in g["nested_shapes"]:
        entry = r["shapes"][label]
        assert (entry["status"], entry["nested"], entry["kind"]) == ("not_applicable", True, "property")
        assert entry["conforming_node_count"] is None and entry["violating_node_count"] is None
        assert entry["violation_rate"] is None
    # ex:c has neither price nor count: the sh:or fails on the node shape, which is where the result belongs.
    product = r["shapes"][SHAPES_NS + "ProductShape"]
    assert (product["status"], product["violating_node_count"], product["nested"]) == ("observed_invalid", 1, False)


@pytest.mark.parametrize(
    "constraint",
    [
        "sh:node ex:Inner",
        "sh:not ex:Inner",
        "sh:and ( ex:Inner )",
        "sh:xone ( ex:Inner )",
        "sh:property [ sh:path ex:price ; sh:qualifiedValueShape ex:Inner ; sh:qualifiedMinCount 0 ]",
    ],
)
def test_every_shape_expecting_parameter_nests_an_untargeted_shape(constraint: str) -> None:
    shapes = ttl(
        f"""
        ex:Outer a sh:NodeShape ; sh:targetClass ex:Product ; {constraint} .
        ex:Inner a sh:NodeShape ; sh:property [ sh:path ex:name ; sh:maxCount 1 ] .
        """
    )
    r = profile_shapes(ttl(_DATA), shapes)
    nested = _nested_labels(r)
    assert SHAPES_NS + "Inner" in nested
    assert len(nested) == 2  # its property shape is nested with it
    assert r["graph"]["shapes_without_targets"] == []
    assert r["shapes"][SHAPES_NS + "Inner"]["status"] == "not_applicable"


def test_a_referenced_shape_with_its_own_targets_is_not_nested() -> None:
    shapes = ttl(
        """
        ex:Outer a sh:NodeShape ; sh:targetClass ex:Product ; sh:node ex:Inner .
        ex:Inner a sh:NodeShape ; sh:targetNode ex:a ; sh:property [ sh:path ex:name ; sh:maxCount 1 ] .
        """
    )
    r = profile_shapes(ttl(_DATA), shapes)
    assert _nested_labels(r) == []
    inner = r["shapes"][SHAPES_NS + "Inner"]
    assert (inner["nested"], inner["status"], inner["target_node_count"]) == (False, "observed_valid", 1)


def test_an_unreferenced_untargeted_shape_is_still_reported_without_targets() -> None:
    shapes = ttl(
        """
        ex:Live a sh:NodeShape ; sh:targetClass ex:Product ; sh:property [ sh:path ex:price ; sh:maxCount 1 ] .
        ex:Dead a sh:NodeShape ; sh:targetClass ex:Nothing ; sh:property [ sh:path ex:name ; sh:maxCount 1 ] .
        """
    )
    r = profile_shapes(ttl(_DATA), shapes)
    g = r["graph"]
    assert g["nested_shapes"] == []
    assert SHAPES_NS + "Dead" in g["shapes_without_targets"]
    assert len(g["shapes_without_targets"]) == 2  # Dead and its property shape
    assert (g["shape_count"], g["shapes_with_targets"], g["shape_coverage_rate"]) == (4, 2, 0.5)
    assert r["shapes"][SHAPES_NS + "Dead"]["status"] == "not_observed"


def test_result_and_node_counts_are_kept_apart_and_add_up() -> None:
    shapes = ttl(
        """
        ex:PersonShape a sh:NodeShape ; sh:targetClass ex:Person ;
            sh:property [ sh:path ex:name ; sh:minCount 1 ] ;
            sh:property [ sh:path ex:age ; sh:minCount 1 ] ;
            sh:property [ sh:path ex:email ; sh:minCount 1 ] .
        """
    )
    data = ttl('ex:a a ex:Person . ex:b a ex:Person ; ex:name "B" ; ex:age 3 ; ex:email "b@x" .')
    g = profile_shapes(data, shapes)["graph"]
    assert g["violation_result_count"] == 3  # three missing properties on one node
    assert g["violating_node_count"] == 1
    assert g["target_node_count"] == 2
    assert g["violation_rate"] * g["target_node_count"] == g["violating_node_count"]
    assert g["violating_node_count"] + g["conforming_node_count"] == g["target_node_count"]
    assert (g["node_shape_count"], g["property_shape_count"]) == (1, 3)
    assert g["node_shape_count"] + g["property_shape_count"] == g["shape_count"]
    assert "violation_count" not in g


def test_failed_validation_leaves_node_counts_unknown() -> None:
    shapes = ttl('ex:S a sh:NodeShape ; sh:targetClass ex:Product ; sh:property [ sh:minCount "many" ] .')
    r = profile_shapes(ttl(_DATA), shapes)
    assert r["error"].startswith("shacl_validation_failed")
    g = r["graph"]
    assert g["violating_node_count"] is None
    assert g["conforming_node_count"] is None
    for entry in r["shapes"].values():
        assert entry["violating_node_count"] is None


def test_a_cyclic_rdf_list_degrades_instead_of_raising() -> None:
    shapes = ttl(
        """
        ex:S a sh:NodeShape ; sh:targetClass ex:Product ; sh:or ex:L .
        ex:L rdf:first ex:X ; rdf:rest ex:L .
        """
    )
    r = profile_shapes(ttl(_DATA), shapes)  # must not raise
    assert r["error"].startswith("shacl_validation_failed")


def test_a_referenced_shape_with_a_declared_but_unmatched_target_is_not_hidden() -> None:
    shapes = ttl(
        """
        ex:Outer a sh:NodeShape ; sh:targetClass ex:Product ; sh:node ex:Inner .
        ex:Inner a sh:NodeShape ; sh:targetClass ex:Nothing ; sh:property [ sh:path ex:name ; sh:maxCount 1 ] .
        """
    )
    r = profile_shapes(ttl(_DATA), shapes)
    assert _nested_labels(r) == []
    assert SHAPES_NS + "Inner" in r["graph"]["shapes_without_targets"]
    assert r["shapes"][SHAPES_NS + "Inner"]["status"] == "not_observed"


def test_results_pyshacl_nests_under_sh_detail_are_not_counted_twice() -> None:
    shapes = ttl(
        """
        ex:S a sh:NodeShape ; sh:targetNode ex:a ; sh:property [ sh:path ex:p ; sh:node ex:B ] .
        ex:B a sh:NodeShape ; sh:property [ sh:path ex:q ; sh:datatype xsd:string ] .
        """
    )
    r = profile_shapes(ttl("ex:a ex:p ex:b . ex:b ex:q 5 ."), shapes)
    g = r["graph"]
    assert g["violation_result_count"] == 1  # one sh:result in the report; its sh:detail is not a second finding
    assert [v["focus_node"] for v in r["violations"]] == [SHAPES_NS + "a"]
    assert all(e["violation_result_count"] == 0 for e in r["shapes"].values() if e["nested"])


def test_the_text_report_says_n_a_when_validation_failed(tmp_path: Path) -> None:
    onto, data, shapes = tmp_path / "o.ttl", tmp_path / "d.ttl", tmp_path / "s.ttl"
    onto.write_text("")
    data.write_text("<https://example.test/a> a <https://example.test/Product> .\n")
    shapes.write_text(
        "@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
        '<https://example.test/S> sh:targetClass <https://example.test/Product> ; sh:property [ sh:minCount "x" ] .\n'
    )
    text = profile_files(onto, data, format="text", options=ProfileOptions(shapes_path=shapes))
    assert "shape violations: n/a results on n/a of 1 target nodes (SHACL validation failed, see shapes.error)" in text


# Shapes that carry no type, no target and no sh:path, and are used only through another shape. SHACL 1.0, section
# 2.1, makes them shapes: they are values of a shape-expecting parameter, or subjects of a constraint parameter.
_DIRECT_CONSTRAINTS = [
    "sh:class ex:Employee",
    "sh:datatype xsd:string",
    "sh:nodeKind sh:IRI",
    "sh:in ( ex:b )",
    "sh:hasValue ex:b",
    'sh:pattern "^x"',
]
_REFERENCES = [
    "sh:node ex:Inner",
    "sh:not ex:Inner",
    "sh:and ( ex:Inner )",
    "sh:or ( ex:Inner )",
    "sh:xone ( ex:Inner )",
    "sh:qualifiedValueShape ex:Inner ; sh:qualifiedMinCount 0",
]


@pytest.mark.parametrize("constraint", _DIRECT_CONSTRAINTS)
@pytest.mark.parametrize("reference", _REFERENCES)
def test_an_untyped_shape_with_only_a_direct_constraint_is_found_and_nested(reference: str, constraint: str) -> None:
    shapes = ttl(
        f"""
        ex:Outer a sh:NodeShape ; sh:targetNode ex:a ; sh:property [ sh:path ex:p ; {reference} ] .
        ex:Inner {constraint} .
        """
    )
    r = profile_shapes(ttl("ex:a ex:p ex:b ."), shapes)
    assert "error" not in r
    g = r["graph"]
    assert g["nested_shapes"] == [SHAPES_NS + "Inner"]
    assert g["shapes_without_targets"] == []
    assert (g["shape_count"], g["shape_coverage_rate"]) == (2, 1.0)
    inner = r["shapes"][SHAPES_NS + "Inner"]
    assert (inner["status"], inner["nested"], inner["kind"]) == ("not_applicable", True, "node")


def test_the_untyped_nested_shape_from_the_review_is_reported_and_its_failure_lands_on_the_outer_shape() -> None:
    shapes = ttl(
        """
        ex:Outer a sh:NodeShape ; sh:targetNode ex:a ; sh:property [ sh:path ex:p ; sh:node ex:Inner ] .
        ex:Inner sh:class ex:Employee .
        """
    )
    r = profile_shapes(ttl("ex:a ex:p ex:b ."), shapes)
    g = r["graph"]
    assert g["nested_shapes"] == [SHAPES_NS + "Inner"]
    assert (g["violation_result_count"], g["violating_node_count"], g["target_node_count"]) == (1, 1, 1)
    assert r["shapes"][SHAPES_NS + "Outer"]["status"] == "observed_invalid"
    assert r["shapes"][SHAPES_NS + "Inner"]["violation_result_count"] == 0


def test_untyped_shapes_nested_several_levels_deep_are_all_found() -> None:
    shapes = ttl(
        """
        ex:Outer a sh:NodeShape ; sh:targetClass ex:Product ; sh:node ex:A .
        ex:A sh:or ( ex:B ex:C ) .
        ex:B sh:not ex:D .
        ex:C sh:property [ sh:path ex:name ; sh:qualifiedValueShape ex:E ; sh:qualifiedMaxCount 1 ] .
        ex:D sh:class ex:Nothing .
        ex:E sh:datatype xsd:string .
        """
    )
    r = profile_shapes(ttl(_DATA), shapes)
    g = r["graph"]
    names = {SHAPES_NS + n for n in "ABCDE"}
    assert names <= set(g["nested_shapes"])
    assert len(g["nested_shapes"]) == 6  # A..E and C's property shape
    assert g["shapes_without_targets"] == []
    assert (g["shape_count"], g["shape_coverage_rate"]) == (1, 1.0)


def test_a_property_shape_of_an_untyped_nested_shape_is_nested_with_it() -> None:
    shapes = ttl(
        """
        ex:Outer a sh:NodeShape ; sh:targetClass ex:Product ; sh:node ex:Inner .
        ex:Inner sh:property [ sh:path ex:name ; sh:maxCount 1 ] .
        """
    )
    r = profile_shapes(ttl(_DATA), shapes)
    g = r["graph"]
    assert len(g["nested_shapes"]) == 2
    assert SHAPES_NS + "Inner" in g["nested_shapes"]
    assert all(r["shapes"][k]["status"] == "not_applicable" for k in g["nested_shapes"])


def test_shapes_that_reference_each_other_in_a_cycle_are_found_and_nested() -> None:
    shapes = ttl(
        """
        ex:Outer a sh:NodeShape ; sh:targetClass ex:Product ; sh:or ( ex:A [ sh:path ex:price ; sh:minCount 1 ] ) .
        ex:A sh:node ex:B ; sh:class ex:Product .
        ex:B sh:node ex:A .
        """
    )
    r = profile_shapes(ttl(_DATA), shapes)  # must terminate whatever pyshacl makes of the cycle
    g = r["graph"]
    assert {SHAPES_NS + "A", SHAPES_NS + "B"} <= set(g["nested_shapes"])
    assert g["shapes_without_targets"] == []


def test_an_untyped_unreferenced_shape_with_a_constraint_is_a_shape_without_targets() -> None:
    shapes = ttl(
        """
        ex:Live a sh:NodeShape ; sh:targetClass ex:Product .
        ex:Orphan sh:datatype xsd:string .
        """
    )
    r = profile_shapes(ttl(_DATA), shapes)
    g = r["graph"]
    assert g["nested_shapes"] == []
    assert g["shapes_without_targets"] == [SHAPES_NS + "Orphan"]
    assert r["shapes"][SHAPES_NS + "Orphan"]["status"] == "not_observed"


def test_a_literal_in_a_shape_expecting_position_is_not_a_shape() -> None:
    shapes = ttl(
        'ex:Outer a sh:NodeShape ; sh:targetClass ex:Product ; sh:and ( ex:Inner "oops" ) .'
        " ex:Inner sh:class ex:Product ."
    )
    r = profile_shapes(ttl(_DATA), shapes)
    assert all(not k.startswith("oops") for k in r["shapes"])
    assert set(r["shapes"]) == {SHAPES_NS + "Outer", SHAPES_NS + "Inner"}
