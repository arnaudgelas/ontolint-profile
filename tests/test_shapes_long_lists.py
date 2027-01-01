"""An anonymous shape may hold a list of any length (#248)."""

from __future__ import annotations

import pytest
from rdflib import BNode, Graph, Namespace
from rdflib.term import Node

from ontolint_profile.shapes import (
    _canon,  # pyright: ignore[reportPrivateUsage]
    _Labels,  # pyright: ignore[reportPrivateUsage]
    profile_shapes,
)

EX = Namespace("http://example.org/")
PREFIXES = "@prefix ex: <http://example.org/> . @prefix sh: <http://www.w3.org/ns/shacl#> . "


def _ttl(text: str) -> Graph:
    return Graph().parse(data=PREFIXES + text, format="turtle")


@pytest.mark.parametrize("length", [400, 600, 3_000])
def test_a_code_list_in_an_anonymous_shape_is_checked(length: int) -> None:
    codes = " ".join(f"ex:v{i}" for i in range(length))
    shapes = _ttl(f"ex:S a sh:NodeShape ; sh:targetClass ex:A ; sh:property [ sh:path ex:code ; sh:in ( {codes} ) ] .")
    data = _ttl(f"ex:a a ex:A ; ex:code ex:v{length - 1} . ex:b a ex:A ; ex:code ex:v{length} .")
    result = profile_shapes(data, shapes)
    assert [v["focus_node"] for v in result["violations"]] == [str(EX.b)]


def _recursive(g: Graph, node: Node, seen: frozenset[Node] = frozenset()) -> str:
    """The text that the ids of releases up to 0.4.2 are made of."""
    if not isinstance(node, BNode):
        return node.n3()
    if node in seen:
        return "[cycle]"
    seen |= {node}
    return "[" + ";".join(sorted(f"{p.n3()}={_recursive(g, o, seen)}" for p, o in g.predicate_objects(node))) + "]"


@pytest.mark.parametrize(
    "text",
    [
        "ex:a ex:p [] .",
        "ex:a ex:p [ ex:q 1 , 2 ; ex:p [ ex:q ex:b ] , [ ex:q ex:a ] ] .",
        "ex:a ex:p ( 1 ( 2 3 ) ex:b ) .",
        "ex:a ex:p _:x . _:x ex:p _:y , _:z ; ex:q 1 . _:y ex:p _:x . _:z ex:p _:z , _:y .",  # cycles, one on itself
        "ex:a ex:p _:x . _:x ex:p _:y ; ex:q _:y . _:y ex:q 1 .",  # one node reached twice, which is no cycle
    ],
)
def test_the_ids_of_shapes_do_not_change(text: str) -> None:
    graph = _ttl(text)
    nodes = {node for triple in graph for node in triple}
    assert any(isinstance(node, BNode) for node in nodes)
    for node in nodes:
        assert _canon(graph, node) == _recursive(graph, node)


def test_the_id_of_a_shape_with_a_list_is_the_one_of_0_4_2() -> None:
    graph = _ttl("ex:S sh:property [ sh:path ex:code ; sh:in ( ex:v0 ex:v1 ex:v2 ) ] .")
    (shape,) = graph.objects(EX.S)
    assert _Labels(graph)(shape) == "_:a7287e21e357"


def test_lists_that_differ_in_the_last_value_give_different_ids() -> None:
    codes = " ".join(f"ex:v{i}" for i in range(2_000))
    graph = _ttl(f"ex:S sh:in ( {codes} ex:y ) . ex:T sh:in ( {codes} ex:z ) .")
    label = _Labels(graph)
    (one,), (other,) = (list(graph.objects(shape)) for shape in (EX.S, EX.T))
    assert label(one)[:14] != label(other)[:14]
