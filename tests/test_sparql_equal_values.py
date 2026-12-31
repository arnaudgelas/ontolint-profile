"""Literals of equal value that are spelled differently are different triples, also when read from a store (#211)."""

from __future__ import annotations

import re
from typing import Any

import pytest
from rdflib import XSD, Graph, Literal, URIRef

from ontolint_profile.adapters import AdapterError, SnapshotDeclaration, SparqlAdapter
from tests.conftest import EX, Fake

SPELLINGS = [
    *(Literal(text, datatype=XSD.integer, normalize=False) for text in ("7", "07", "+7")),
    Literal("7", datatype=XSD.decimal, normalize=False),  # differs from an integer only in the datatype
    Literal("7.0", datatype=XSD.decimal, normalize=False),
    Literal("7.00", datatype=XSD.decimal, normalize=False),
    Literal("true", datatype=XSD.boolean, normalize=False),
    Literal("1", datatype=XSD.boolean, normalize=False),
    Literal("7"),
    Literal("7", lang="en"),
    Literal("7", lang="fr"),
]
TRIPLES = [(EX.s, EX.p, value) for value in SPELLINGS]


def _fetch(fake: Fake, **options: Any) -> tuple[Graph, SnapshotDeclaration]:
    return SparqlAdapter(endpoint=fake.url, **options).fetch()


def _spelled(graph: Graph) -> set[tuple[str, URIRef | None, str | None]]:
    return {(str(o), o.datatype, o.language) for o in graph.objects() if isinstance(o, Literal)}


EVERY = {(str(v), v.datatype, v.language) for v in SPELLINGS}


@pytest.mark.parametrize("page_size", [1, 3, 100])
def test_a_store_that_merges_values_its_order_cannot_tell_apart_is_read_whole(fake: Fake, page_size: int) -> None:
    # as RDF4J: rows that compare equal under ORDER BY are one row
    fake.state.triples = TRIPLES
    fake.state.merges_equal_values = True
    graph, declaration = _fetch(fake, page_size=page_size)
    assert _spelled(graph) == EVERY
    assert (len(graph), declaration.completeness) == (len(EVERY), "complete")


def test_a_store_that_writes_bare_numerals_in_turtle_is_asked_for_n_triples(fake: Fake) -> None:
    # as Fuseki: rdflib reads a bare 07 or +7 as 7
    fake.state.triples = TRIPLES
    fake.state.bare_numerals = True
    graph, declaration = _fetch(fake)
    assert _spelled(graph) == EVERY
    assert declaration.completeness == "complete"
    accepted = fake.state.headers[0]["accept"]
    assert re.match(r"application/n-triples\s*(,|$)", accepted)
    assert "text/turtle;q=" in accepted


def test_a_store_that_only_writes_turtle_is_still_read(fake: Fake) -> None:
    fake.state.only_turtle = True
    graph, declaration = _fetch(fake, page_size=4)
    assert (len(graph), declaration.completeness) == (10, "complete")


def test_the_warning_names_this_cause_when_values_are_lost_anyway(fake: Fake) -> None:
    fake.state.triples = TRIPLES
    fake.state.only_turtle = fake.state.bare_numerals = True
    graph, declaration = _fetch(fake)
    assert len(graph) < len(EVERY)
    assert declaration.completeness == "partial"
    assert any("spelled differently" in warning for warning in declaration.warnings)


def test_a_response_that_is_not_n_triples_is_asked_for_in_turtle(fake: Fake) -> None:
    # Turtle resolves an IRI without a scheme; one of them must not cost the whole read
    fake.state.relative_iri = True
    graph, declaration = _fetch(fake, page_size=4)
    assert (len(graph), declaration.completeness) == (10, "complete")
    assert {headers["accept"] for headers in fake.state.headers} >= {"text/turtle"}


def test_a_response_that_is_neither_is_an_error(fake: Fake) -> None:
    fake.state.raw_body = b"<html>"
    with pytest.raises(AdapterError, match="page 1 failed"):
        _fetch(fake)
