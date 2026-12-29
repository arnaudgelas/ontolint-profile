"""`graph.edge_signatures` (#22): who points at whom, as a joint distribution rather than two marginal ones."""

from __future__ import annotations

import heapq
import random
import tracemalloc
from collections.abc import Callable, Iterable
from types import SimpleNamespace
from typing import Any

import pytest
from rdflib import OWL, RDF, RDFS, XSD, BNode, Graph, Literal, Namespace, URIRef
from rdflib.term import Node

from ontolint_profile import _population_extras, profile_population
from ontolint_profile.population import ProfileOptions

EX = Namespace("https://example.test/")

Row = tuple[str, str | None, str, str, str | None, str | None, int]


def _graph(*triples: tuple[Any, Any, Any]) -> Graph:
    graph = Graph()
    for triple in triples:
        graph.add(triple)
    return graph


ONTOLOGY = _graph(
    (EX.Person, RDF.type, OWL.Class),
    (EX.Employee, RDF.type, OWL.Class),
    (EX.Employee, RDFS.subClassOf, EX.Person),
)


def _section(data: Graph, limit: int = 10, **options: Any) -> dict[str, Any]:
    profile = profile_population(ONTOLOGY, data, options=ProfileOptions(distribution_limit=limit, **options))
    return profile.as_dict()["graph"]["edge_signatures"]


def _short(iri: str | None) -> str | None:
    return None if iri is None else iri.removeprefix(str(EX)).removeprefix(str(XSD)).removeprefix(str(RDF))


def _rows(section: dict[str, Any]) -> list[Row]:
    keys = ("source_kind", "source_class", "predicate", "target_kind", "target_class", "target_datatype")
    return [
        (*(row[k] if k.endswith("kind") else _short(row[k]) for k in keys), row["count"])  # type: ignore[misc]
        for row in section["signatures"]
    ]


def _cls(source: str, predicate: str, target: str, count: int) -> Row:
    return ("class", source, predicate, "class", target, None, count)


def test_a_single_class_pair() -> None:
    data = _graph(
        (EX.a, RDF.type, EX.Employee),
        (EX.b, RDF.type, EX.Employee),
        (EX.o, RDF.type, EX.Org),
        (EX.a, EX.worksFor, EX.o),
        (EX.b, EX.worksFor, EX.o),
    )
    assert _section(data) == {
        "signatures": [
            {
                "source_kind": "class",
                "source_class": str(EX.Employee),
                "predicate": str(EX.worksFor),
                "target_kind": "class",
                "target_class": str(EX.Org),
                "target_datatype": None,
                "count": 2,
            }
        ],
        "other": 0,
        "distinct_signature_count": 1,
        "truncated": False,
    }


@pytest.mark.parametrize("crossed", [False, True])
def test_the_pairing_that_the_marginal_distributions_lose(crossed: bool) -> None:
    person_target, robot_target = (EX.m, EX.o) if crossed else (EX.o, EX.m)
    data = _graph(
        (EX.a, RDF.type, EX.Person),
        (EX.r, RDF.type, EX.Robot),
        (EX.o, RDF.type, EX.Org),
        (EX.m, RDF.type, EX.Machine),
        (EX.a, EX.worksFor, person_target),
        (EX.r, EX.worksFor, robot_target),
    )
    pairs = {(row[1], row[4]) for row in _rows(_section(data))}
    expected = {("Person", "Org"), ("Robot", "Machine")}
    assert pairs == ({("Person", "Machine"), ("Robot", "Org")} if crossed else expected)


def test_a_multi_typed_end_counts_once_for_every_class_pair() -> None:
    data = _graph(
        (EX.a, RDF.type, EX.A),
        (EX.a, RDF.type, EX.B),
        (EX.o, RDF.type, EX.C),
        (EX.o, RDF.type, EX.D),
        (EX.a, EX.p, EX.o),
    )
    section = _section(data)
    assert _rows(section) == [_cls(s, "p", t, 1) for s in ("A", "B") for t in ("C", "D")]
    assert section["distinct_signature_count"] == 4  # four signatures from one assertion


def test_untyped_and_blank_node_ends() -> None:
    untyped_blank, typed_blank = BNode(), BNode()
    data = _graph(
        (EX.loose, EX.p, EX.sink),
        (EX.loose, EX.p, untyped_blank),
        (EX.loose, EX.p, typed_blank),
        (typed_blank, RDF.type, EX.Address),
        (untyped_blank, EX.q, EX.sink),  # an untyped blank source is `untyped`
        (typed_blank, EX.q, EX.sink),
        # A type that is not an IRI class types nothing, on either end.
        (EX.anon, RDF.type, BNode()),
        (EX.anon, EX.r, EX.anon),
    )
    assert _rows(_section(data)) == [
        ("class", "Address", "q", "untyped", None, None, 1),
        ("untyped", None, "p", "blank_node", None, None, 1),
        ("untyped", None, "p", "class", "Address", None, 1),
        ("untyped", None, "p", "untyped", None, None, 1),
        ("untyped", None, "q", "untyped", None, None, 1),
        ("untyped", None, "r", "untyped", None, None, 1),
    ]


def test_literals_are_told_apart_by_datatype() -> None:
    data = _graph(
        (EX.a, RDF.type, EX.A),
        (EX.a, EX.p, Literal("plain")),
        (EX.a, EX.p, Literal("explicit", datatype=XSD.string)),
        (EX.a, EX.p, Literal("bonjour", lang="fr")),
        (EX.a, EX.p, Literal("hello", lang="en")),
        (EX.a, EX.p, Literal("5", datatype=XSD.integer)),
        (EX.a, EX.p, Literal("five", datatype=XSD.integer)),  # ill-typed: still the declared datatype
        (EX.a, EX.p, Literal("x", datatype=EX.custom)),
    )
    assert _rows(_section(data)) == [
        ("class", "A", "p", "literal", None, "langString", 2),
        ("class", "A", "p", "literal", None, "integer", 2),
        ("class", "A", "p", "literal", None, "string", 2),
        ("class", "A", "p", "literal", None, "custom", 1),
    ]


def test_type_edges_are_not_signatures() -> None:
    assert _section(_graph((EX.a, RDF.type, EX.A)))["signatures"] == []


def test_an_empty_graph() -> None:
    assert _section(Graph()) == {"signatures": [], "other": 0, "distinct_signature_count": 0, "truncated": False}


@pytest.mark.parametrize("limit", [0, 1, 2, 3, 4])
def test_the_cap_keeps_the_largest_then_orders_by_iri(limit: int) -> None:
    data = _graph(
        (EX.a, EX.z, Literal("1")),
        (EX.a, EX.z, Literal("2")),
        (EX.a, EX.z, Literal("3")),
        (EX.a, EX.c, EX.o),
        (EX.a, EX.b, EX.o),
    )
    section = _section(data, limit=limit)
    ordered = ["z", "b", "c"]
    counts = [3, 1, 1]
    assert [row[2] for row in _rows(section)] == ordered[:limit]
    assert section["other"] == sum(counts[limit:])
    assert section["distinct_signature_count"] == 3
    assert section["truncated"] is (limit < 3)


def test_the_reasoning_mode_decides_the_classes() -> None:
    data = _graph((EX.a, RDF.type, EX.Employee), (EX.b, RDF.type, EX.Employee), (EX.a, EX.knows, EX.b))
    assert _rows(_section(data)) == [_cls("Employee", "knows", "Employee", 1)]
    assert _rows(_section(data, reasoning="rdfs")) == [
        _cls(s, "knows", t, 1) for s in ("Employee", "Person") for t in ("Employee", "Person")
    ]


def test_excluded_predicates_leave_no_signature() -> None:
    data = _graph((EX.a, EX.p, EX.b), (EX.a, EX.note, Literal("n")))
    section = _section(data, excluded_predicates=frozenset({str(EX.note)}))
    assert [row[2] for row in _rows(section)] == ["p"]
    assert section["distinct_signature_count"] == 1


def test_a_predicate_that_is_not_an_iri_is_ignored() -> None:
    data = Graph()
    data.add((EX.a, BNode(), URIRef(EX.b)))  # only a caller can build this
    assert _section(data)["signatures"] == []


def test_counts_add_up_to_the_assertions_when_every_end_has_one_class() -> None:
    data = _graph(*((EX[f"s{i}"], EX[f"p{i % 3}"], Literal(i)) for i in range(30)), (EX.s0, RDF.type, EX.A))
    section = _section(data, limit=2)
    assert sum(row["count"] for row in section["signatures"]) + section["other"] == 30


@pytest.mark.parametrize("seed", range(5))
def test_ties_across_groups_are_cut_in_signature_order(seed: int) -> None:
    """Signatures are counted group by group and pre-filtered; the cut must not depend on which group came first."""
    pairs = [(source, predicate) for source in ("A", "B", "C") for predicate in ("p", "q", "r")]
    random.Random(seed).shuffle(pairs)  # noqa: S311 - a seeded shuffle for reproducibility, not security
    data = _graph(
        *((EX[f"s{source}"], RDF.type, EX[source]) for source in "ABC"),
        *((EX[f"s{source}"], EX[predicate], Literal("x")) for source, predicate in pairs),
        (EX.sC, EX.r, Literal("y")),  # one signature of count 2, so the others all tie below it
    )
    ordered = [("C", "r"), *sorted(pair for pair in pairs if pair != ("C", "r"))]
    for limit in range(len(ordered) + 2):
        assert [(row[1], row[2]) for row in _rows(_section(data, limit=limit))] == ordered[:limit]


def test_a_literal_subject_is_an_untyped_source() -> None:
    data = _graph((Literal("n3 allows this"), EX.p, EX.o))
    assert _rows(_section(data)) == [("untyped", None, "p", "untyped", None, None, 1)]


@pytest.mark.parametrize("limit", [1, 10, 100, 10**9])
def test_the_work_to_keep_the_best_rows_does_not_grow_with_pairs_times_limit(
    monkeypatch: pytest.MonkeyPatch, limit: int
) -> None:
    """Cutting the kept rows after every (source, predicate) pair is quadratic in the rows when the limit is large."""
    handled = 0

    def nsmallest(n: int, rows: Iterable[Any], key: Callable[[Any], Any] | None = None) -> list[Any]:
        nonlocal handled
        rows = list(rows)
        handled += len(rows)
        return heapq.nsmallest(n, rows, key=key)

    monkeypatch.setattr(_population_extras, "heapq", SimpleNamespace(nsmallest=nsmallest))
    signatures = 500
    data = _graph(*((EX[f"s{i}"], EX[f"p{i:03}"], EX.o) for i in range(signatures)))
    section = _section(data, limit=limit)
    assert [row[2] for row in _rows(section)] == [f"p{i:03}" for i in range(min(limit, signatures))]
    assert handled <= 3 * signatures


def test_memory_does_not_grow_with_subject_classes_times_predicates() -> None:
    """One node of 300 classes using 300 predicates has 90,000 signatures from 600 triples."""
    size = 300
    data = _graph(
        *((EX.s, RDF.type, EX[f"C{i:03}"]) for i in range(size)),
        *((EX.s, EX[f"p{i:03}"], Literal("x")) for i in range(size)),
    )
    types: dict[Node, frozenset[URIRef]] = {EX.s: frozenset(EX[f"C{i:03}"] for i in range(size))}
    tracemalloc.start()
    try:
        section = _population_extras.edge_signatures(data, types, 1)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert section["distinct_signature_count"] == size * size
    assert peak < 3_000_000  # about 20 MB when every (source, predicate) pair was held at once
