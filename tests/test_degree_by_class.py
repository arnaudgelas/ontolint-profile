"""`graph.degree_by_class` (#23)."""

from __future__ import annotations

from typing import Any

from rdflib import OWL, RDF, RDFS, BNode, Graph, Literal, Namespace

from ontolint_profile import profile_population
from ontolint_profile.population import ProfileOptions

EX = Namespace("https://example.test/")


def _graph(*triples: tuple[Any, Any, Any]) -> Graph:
    graph = Graph()
    for triple in triples:
        graph.add(triple)
    return graph


ONTOLOGY = _graph(
    (EX.Person, RDF.type, OWL.Class),
    (EX.Employee, RDF.type, OWL.Class),
    (EX.Unused, RDF.type, OWL.Class),
    (EX.Employee, RDFS.subClassOf, EX.Person),
)


def _profile(data: Graph, limit: int = 10, **kwargs: Any) -> dict[str, Any]:
    return profile_population(ONTOLOGY, data, options=ProfileOptions(distribution_limit=limit, **kwargs)).as_dict()


def _degrees(data: Graph, limit: int = 10, **kwargs: Any) -> dict[str, Any]:
    return _profile(data, limit, **kwargs)["graph"]["degree_by_class"]


def _rows(section: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["class"]: row for row in section["classes"]}


def test_a_hub_class_is_told_apart_from_the_others() -> None:
    data = _graph(
        (EX.doc, RDF.type, EX.Document),
        *((EX.doc, EX.cites, EX[f"p{i}"]) for i in range(20)),
        *((EX[f"p{i}"], RDF.type, EX.Person) for i in range(20)),
    )
    rows = _rows(_degrees(data))
    assert rows[str(EX.Document)]["out_degree"]["max"] == 21
    assert rows[str(EX.Person)]["out_degree"]["max"] == 1
    assert rows[str(EX.Person)]["in_degree"] == {
        "count": 20, "min": 1, "mean": 1.0, "median": 1, "p95": 1, "p99": 1, "max": 1,
    }  # fmt: skip


def test_a_node_that_is_only_pointed_at_is_counted_and_a_class_iri_is_not() -> None:
    blank = BNode()
    data = _graph((EX.a, RDF.type, EX.Person), (EX.a, EX.p, EX.sink), (EX.a, EX.p, blank), (EX.a, EX.p, Literal("x")))
    section = _degrees(data)
    assert section["untyped"]["out_degree"] == {**section["untyped"]["out_degree"], "count": 2, "max": 0}
    assert section["untyped"]["in_degree"]["min"] == 1
    assert _rows(section)[str(EX.Person)]["out_degree"]["count"] == 1


def test_a_declared_class_with_no_node_has_no_row() -> None:
    section = _degrees(_graph((EX.a, RDF.type, EX.Person)))
    assert [row["class"] for row in section["classes"]] == [str(EX.Person)]  # not EX.Employee or EX.Unused


def test_single_typed_rows_partition_the_nodes_and_add_up_to_the_graph() -> None:
    data = _graph(
        (EX.a, RDF.type, EX.Person),
        (EX.b, RDF.type, EX.Other),
        (EX.a, EX.p, EX.b),
        (EX.b, EX.p, EX.sink),
        (EX.loose, EX.p, EX.a),
    )
    graph = _profile(data)["graph"]
    section = graph["degree_by_class"]
    groups = [*section["classes"], section["untyped"], section["other"]]
    assert sum(g["out_degree"]["count"] for g in groups) == 4  # a, b, sink, loose
    assert sum(g["out_degree"]["count"] * (g["out_degree"]["mean"] or 0) for g in groups) == graph["triples"]
    # Every incoming edge of the graph except those into class IRIs that only `rdf:type` points to.
    assert sum(g["in_degree"]["count"] * (g["in_degree"]["mean"] or 0) for g in groups) == 3


def test_other_counts_each_node_once_and_never_a_listed_one() -> None:
    data = _graph(
        (EX.a, RDF.type, EX.A),
        (EX.a, RDF.type, EX.B),
        (EX.a, RDF.type, EX.C),
        (EX.z, RDF.type, EX.A),
        (EX.d, RDF.type, EX.D),
        (EX.d, RDF.type, EX.E),
    )
    section = _degrees(data, limit=1)
    assert [row["class"] for row in section["classes"]] == [str(EX.A)]
    assert section["other"]["out_degree"]["count"] == 1  # `d` once; `a` is listed under A
    assert section["truncated"] is True


def test_truncated_reports_omitted_classes_even_when_no_node_is_left_over() -> None:
    data = _graph((EX.a, RDF.type, EX.A), (EX.a, RDF.type, EX.B))
    section = _degrees(data, limit=1)
    assert section["truncated"] is True
    assert section["other"]["out_degree"]["count"] == 0


def test_the_limit_orders_by_size_then_iri() -> None:
    data = _graph(
        (EX.a, RDF.type, EX.Z),
        (EX.b, RDF.type, EX.Z),
        (EX.c, RDF.type, EX.Y),
        (EX.d, RDF.type, EX.X),
    )
    assert [row["class"] for row in _degrees(data)["classes"]] == [str(EX.Z), str(EX.X), str(EX.Y)]
    assert [row["class"] for row in _degrees(data, limit=2)["classes"]] == [str(EX.Z), str(EX.X)]
    empty = _degrees(data, limit=0)
    assert empty["classes"] == []
    assert empty["other"]["out_degree"]["count"] == 4


def test_a_small_hub_class_beyond_the_limit_shows_in_other() -> None:
    """Rows are ranked by node count (#23), so the limit can cut a hub class; its degrees must not be lost."""
    data = _graph(
        (EX.a, RDF.type, EX.Person),
        (EX.b, RDF.type, EX.Person),
        (EX.doc, RDF.type, EX.Document),
        *((EX.doc, EX.cites, Literal(i)) for i in range(20)),
    )
    section = _degrees(data, limit=1)
    assert [row["class"] for row in section["classes"]] == [str(EX.Person)]
    assert section["classes"][0]["out_degree"]["max"] == 1
    assert section["other"]["out_degree"]["max"] == 21


def test_classes_follow_the_reasoning_mode() -> None:
    data = _graph((EX.a, RDF.type, EX.Employee))
    assert list(_rows(_degrees(data))) == [str(EX.Employee)]
    assert list(_rows(_degrees(data, reasoning="rdfs"))) == [str(EX.Employee), str(EX.Person)]


def test_an_excluded_predicate_adds_neither_edges_nor_nodes() -> None:
    data = _graph((EX.a, RDF.type, EX.Person), (EX.a, EX.note, EX.elsewhere))
    section = _degrees(data, excluded_predicates=frozenset({str(EX.note)}))
    assert section["untyped"]["out_degree"]["count"] == 0
    assert _rows(section)[str(EX.Person)]["out_degree"]["max"] == 1


def test_an_empty_graph_has_no_rows_and_null_statistics() -> None:
    section = _degrees(Graph())
    assert section["classes"] == []
    assert section["truncated"] is False
    assert section["untyped"]["out_degree"]["max"] is None
