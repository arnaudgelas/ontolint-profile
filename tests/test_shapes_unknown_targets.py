"""Shapes whose targets the profiler cannot resolve: they apply to something, it just does not know to what."""

from __future__ import annotations

from typing import Any

import pytest
from rdflib import Graph

from ontolint_profile.shapes import profile_shapes

EX = "http://example.org/"
PREFIXES = f"@prefix ex: <{EX}> . @prefix sh: <http://www.w3.org/ns/shacl#> .\n"
DATA = "ex:a a ex:C ; ex:p 1 . ex:b a ex:C ."
CUSTOM = 'sh:target [ a sh:SPARQLTarget ; sh:select "SELECT ?this WHERE { ?this a <http://example.org/C> }" ]'
KNOWN = "ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:nodeKind sh:IRI . "
IDLE = "ex:I a sh:NodeShape ; sh:targetClass ex:Nothing ; sh:nodeKind sh:IRI . "


def _graph(shapes: str) -> dict[str, Any]:
    graph = Graph().parse(data=PREFIXES + DATA, format="turtle")
    return profile_shapes(graph, Graph().parse(data=PREFIXES + shapes, format="turtle"))["graph"]


@pytest.mark.parametrize("target", [CUSTOM, "sh:target ex:T", "sh:targetClas ex:C", "sh:targetWhere ex:W"])
def test_a_shape_with_only_such_a_target_is_not_one_without_targets(target: str) -> None:
    graph = _graph(f"ex:U a sh:NodeShape ; {target} ; sh:class ex:D . {KNOWN}{IDLE}")
    assert graph["shapes_with_unknown_targets"] == [f"{EX}U"]
    assert graph["shapes_without_targets"] == [f"{EX}I"]
    assert graph["unevaluable_shapes"] == [f"{EX}U"]


def test_coverage_is_a_lower_bound() -> None:
    graph = _graph(f"ex:U a sh:NodeShape ; {CUSTOM} ; sh:class ex:D . {KNOWN}{IDLE}")
    assert (graph["shape_count"], graph["shapes_with_targets"]) == (3, 1)
    assert graph["shape_coverage_rate"] == pytest.approx(1 / 3)


def test_a_shape_with_a_known_target_as_well_is_covered_and_listed() -> None:
    graph = _graph(f"ex:U a sh:NodeShape ; sh:targetClass ex:C ; {CUSTOM} ; sh:nodeKind sh:IRI .")
    assert graph["shapes_with_unknown_targets"] == [f"{EX}U"]
    assert (graph["shapes_without_targets"], graph["shape_coverage_rate"]) == ([], 1.0)


def test_the_property_shapes_of_such_a_shape_get_their_nodes_from_it() -> None:
    graph = _graph(f"ex:U a sh:NodeShape ; {CUSTOM} ; sh:property ex:P . ex:P sh:path ex:p ; sh:minCount 1 .")
    assert graph["shapes_with_unknown_targets"] == [f"{EX}P", f"{EX}U"]
    assert graph["shapes_without_targets"] == []


def test_a_deactivated_shape_is_in_no_list() -> None:
    graph = _graph(f"ex:U a sh:NodeShape ; {CUSTOM} ; sh:class ex:D ; sh:deactivated true . {KNOWN}")
    assert (graph["shapes_with_unknown_targets"], graph["excluded_shapes"]) == ([], [f"{EX}U"])


def test_nodes_keep_their_verdict_from_the_shapes_known_to_target_them() -> None:
    # Any node could be a target of ex:U. Withholding every verdict for that would leave no number at all.
    graph = _graph(f"ex:U a sh:NodeShape ; {CUSTOM} ; sh:class ex:D . {KNOWN}")
    assert (graph["conforming_node_count"], graph["unevaluated_node_count"]) == (2, 0)
    assert graph["shapes_with_unknown_targets"]


@pytest.mark.parametrize("shapes", ["", KNOWN + IDLE])
def test_the_list_is_there_when_it_is_empty(shapes: str) -> None:
    assert _graph(shapes)["shapes_with_unknown_targets"] == []
