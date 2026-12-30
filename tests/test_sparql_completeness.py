"""``--sparql`` says ``complete`` only when it can show it (#158, #160, #161)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from rdflib import BNode, Literal, URIRef

from ontolint_profile.adapters import AdapterError, SnapshotDeclaration, SparqlAdapter
from ontolint_profile.cli import main
from tests.conftest import EX, Fake

G1, G2 = URIRef("https://example.test/g1"), URIRef("https://example.test/g2")
TEN = [(EX[f"s{i:02d}"], EX.p, EX[f"o{i:02d}"]) for i in range(10)]
# Three records, each an IRI that points at a blank node with one value.
NODES = [BNode() for _ in range(3)]
RECORDS = [(EX[f"r{i}"], EX.has, node) for i, node in enumerate(NODES)]
VALUES = [(node, EX.value, Literal(i)) for i, node in enumerate(NODES)]


def _fetch(fake: Fake, **options: Any) -> tuple[set[Any], SnapshotDeclaration]:
    graph, declaration = SparqlAdapter(endpoint=fake.url, **options).fetch()
    return set(graph), declaration


def _said(declaration: SnapshotDeclaration) -> str:
    return "\n".join(declaration.warnings)


# -- paging (#158) -----------------------------------------------------------------------------------------------


def test_triples_repeated_across_named_graphs_do_not_cut_the_read_short(fake: Fake) -> None:
    fake.state.union_default = True
    fake.state.triples = []
    fake.state.named = {G1: TEN, G2: TEN}
    triples, declaration = _fetch(fake, page_size=4)
    assert triples == set(TEN)
    assert declaration.completeness == "complete"


@pytest.mark.parametrize("cap", [1, 3, 10])
def test_a_store_that_caps_results_below_the_page_size_is_read_to_the_end(fake: Fake, cap: int) -> None:
    fake.state.result_cap = cap
    triples, declaration = _fetch(fake, page_size=100)
    assert triples == set(TEN)
    assert declaration.completeness == "complete"


def test_a_cap_and_a_limit_still_give_a_sample(fake: Fake) -> None:
    fake.state.result_cap = 3
    triples, declaration = _fetch(fake, page_size=100, limit=7)
    assert len(triples) == 7
    assert declaration.completeness == "sampled"


def test_a_store_that_ignores_offset_is_given_up_on(fake: Fake) -> None:
    fake.state.ignore_offset = True
    triples, declaration = _fetch(fake, page_size=4)
    assert len(triples) == 4
    assert len(fake.state.pages) == 2
    assert declaration.completeness == "partial"
    assert "OFFSET" in _said(declaration)


@pytest.mark.parametrize("count_answered", [True, False])
def test_ignored_offset_ends_although_blank_nodes_look_new_each_time(fake: Fake, count_answered: bool) -> None:
    fake.state.triples = [*RECORDS, *VALUES]
    fake.state.ignore_offset = True
    if not count_answered:
        fake.state.refuse = "COUNT.*DISTINCT"
    _, declaration = _fetch(fake, page_size=4, max_pages=50)
    assert len(fake.state.pages) < 5
    assert declaration.completeness in {"partial", "unverified"}
    assert "OFFSET" in _said(declaration)


def test_rows_the_store_will_not_page_to_are_reported_missing(fake: Fake) -> None:
    fake.state.max_offset = 8
    triples, declaration = _fetch(fake, page_size=4)
    assert len(triples) == 8
    assert declaration.completeness == "partial"
    assert "counts 10 distinct triples but only 8" in _said(declaration)


@pytest.mark.parametrize("how", ["refuse", "answer_empty"])
def test_without_a_count_nothing_is_called_complete(fake: Fake, how: str) -> None:
    setattr(fake.state, how, "COUNT.*DISTINCT")
    triples, declaration = _fetch(fake, page_size=4)
    assert triples == set(TEN)
    assert declaration.completeness == "unverified"
    assert "count" in _said(declaration)
    assert "FAKE" not in _said(declaration)


@pytest.mark.parametrize("answer", ['"ten"', '"-1"', '"1", "2"'])
def test_an_unreadable_count_is_no_count(fake: Fake, monkeypatch: pytest.MonkeyPatch, answer: str) -> None:
    real = fake.state.evaluate

    def evaluate(query: str) -> Any:
        result = real(query)
        if "COUNT" in query and "DISTINCT" in query:
            result.parse(data=f"<urn:ontolint-profile:probe> <urn:ontolint-profile:result> {answer} .", format="turtle")
        return result

    monkeypatch.setattr(fake.state, "evaluate", evaluate)
    _, declaration = _fetch(fake, page_size=4)
    assert declaration.completeness == "unverified"


def test_more_triples_than_the_store_counts_is_not_complete(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    real = fake.state.evaluate

    def stale_count(query: str) -> Any:
        if "COUNT" in query and "DISTINCT" in query:
            query = query.replace("?s ?p ?o }", "?s ?p ?o FILTER(?s != <https://example.test/s00>) }")
        return real(query)

    monkeypatch.setattr(fake.state, "evaluate", stale_count)
    triples, declaration = _fetch(fake, page_size=4)
    assert triples == set(TEN)
    assert declaration.completeness == "unverified"
    assert "10 triples were read but the endpoint counts 9" in _said(declaration)


@pytest.mark.parametrize("max_pages", [None, 50])
def test_a_count_that_is_too_low_does_not_stop_the_read(
    fake: Fake, monkeypatch: pytest.MonkeyPatch, max_pages: int | None
) -> None:
    real = fake.state.evaluate

    def old_count(query: str) -> Any:
        if "COUNT" in query and "DISTINCT" in query:  # as if the store grew after it counted
            query = query.replace("?s ?p ?o }", "?s ?p ?o FILTER(?s < <https://example.test/s03>) }")
        return real(query)

    monkeypatch.setattr(fake.state, "evaluate", old_count)
    triples, declaration = _fetch(fake, page_size=3, max_pages=max_pages)
    assert triples == set(TEN)
    assert declaration.completeness == "unverified"
    assert len(fake.state.pages) < 8  # pages of the usual size, not one row at a time


def test_a_failure_of_the_last_request_keeps_what_was_counted(fake: Fake) -> None:
    fake.state.refuse = "OFFSET 10$|OFFSET 10 }"
    triples, declaration = _fetch(fake, page_size=5)
    assert triples == set(TEN)
    assert declaration.completeness == "unverified"
    assert "could not be confirmed" in _said(declaration)


def test_a_failure_before_the_counted_end_still_raises(fake: Fake) -> None:
    fake.state.refuse = "OFFSET 5"
    with pytest.raises(AdapterError, match="page 2"):
        _fetch(fake, page_size=5)


def test_max_pages_that_just_holds_the_data_is_complete(fake: Fake) -> None:
    triples, declaration = _fetch(fake, page_size=5, max_pages=2)
    assert triples == set(TEN)
    assert declaration.completeness == "complete"


def test_an_empty_store_is_complete(fake: Fake) -> None:
    fake.state.triples = []
    triples, declaration = _fetch(fake)
    assert not triples
    assert declaration.completeness == "complete"
    assert declaration.warnings == []


# -- named graphs (#160) -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("default", [[], TEN[:2]])
def test_named_graph_triples_outside_the_default_graph_are_reported(fake: Fake, default: list[Any]) -> None:
    fake.state.triples = default
    fake.state.named = {G1: TEN}
    triples, declaration = _fetch(fake)
    assert triples == set(default)
    assert declaration.completeness == "partial"
    assert "named graphs hold triples that are not in the default graph" in _said(declaration)
    assert ("default graph is empty" in _said(declaration)) is (not default)


@pytest.mark.parametrize("union", [True, False])
def test_named_graphs_read_through_the_default_graph_are_mentioned(fake: Fake, union: bool) -> None:
    fake.state.union_default = union
    fake.state.triples = [] if union else TEN  # separate default graph holding a copy of everything
    fake.state.named = {G1: [*TEN[:5], *RECORDS, *VALUES], G2: TEN[5:]}
    if not union:
        fake.state.triples = [*TEN, *RECORDS, *VALUES]
    triples, declaration = _fetch(fake)
    assert len(triples) == 16
    assert declaration.completeness == "complete"
    assert "graph names are not kept" in _said(declaration)


@pytest.mark.parametrize("probe", [r"GRAPH \?g \{ \?s \?p \?o \} \} LIMIT", "NOT EXISTS"])
@pytest.mark.parametrize("how", ["refuse", "answer_empty"])
def test_an_unanswered_named_graph_check_is_not_complete(fake: Fake, probe: str, how: str) -> None:
    fake.state.named = {G1: TEN}
    setattr(fake.state, how, probe)
    _, declaration = _fetch(fake)
    assert declaration.completeness == "unverified"
    assert "could not check" in _said(declaration)
    assert "FAKE" not in _said(declaration)


def test_a_slow_named_graph_check_is_not_complete(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    real = fake.state.evaluate

    def slow(query: str) -> Any:
        if "GRAPH ?g" in query:
            time.sleep(0.6)
        return real(query)

    monkeypatch.setattr(fake.state, "evaluate", slow)
    _, declaration = _fetch(fake, timeout_s=0.3)
    assert declaration.completeness == "unverified"


def test_one_named_graph_is_read_without_the_named_graph_check(fake: Fake) -> None:
    fake.state.named = {G1: TEN[:4], G2: TEN}
    triples, declaration = _fetch(fake, named_graph=str(G1))
    assert triples == set(TEN[:4])
    assert declaration.completeness == "complete"
    assert declaration.warnings == []
    assert not any("GRAPH ?g" in query for query in fake.state.queries)


def test_a_sample_stays_a_sample_when_named_graphs_are_left_out(fake: Fake) -> None:
    fake.state.named = {G1: [(EX.other, EX.p, EX.o)]}
    _, declaration = _fetch(fake, limit=4)
    assert declaration.completeness == "sampled"
    assert "not in the default graph" in _said(declaration)


# -- blank nodes (#161) ------------------------------------------------------------------------------------------


def test_blank_nodes_on_several_pages_are_not_complete(fake: Fake) -> None:
    fake.state.triples = [*RECORDS, *VALUES]
    triples, declaration = _fetch(fake, page_size=4)
    assert len({term for triple in triples for term in triple if isinstance(term, BNode)}) > 3  # they were split
    assert declaration.completeness == "unverified"
    assert "page size of at least 6" in _said(declaration)


def test_blank_nodes_in_one_response_keep_their_structure(fake: Fake) -> None:
    fake.state.triples = [*RECORDS, *VALUES]
    triples, declaration = _fetch(fake, page_size=6)
    assert len({term for triple in triples for term in triple if isinstance(term, BNode)}) == 3
    assert declaration.completeness == "complete"
    assert declaration.warnings == []


def test_blank_nodes_on_one_page_of_many_are_complete(fake: Fake) -> None:
    node = BNode()
    fake.state.triples = [*TEN, (node, EX.p, EX.o)]  # blank nodes sort first
    _, declaration = _fetch(fake, page_size=4)
    assert declaration.pagination["pages_fetched"] > 2
    assert declaration.completeness == "complete"


# -- what the user sees ------------------------------------------------------------------------------------------


def test_the_text_report_shows_the_warnings(fake: Fake, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fake.state.triples = []
    fake.state.named = {G1: TEN}
    ontology = tmp_path / "o.ttl"
    ontology.write_text("")
    args = ["population", "--ontology", str(ontology), "--sparql", fake.url, "--format", "text"]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "completeness: partial" in out
    assert "warning: the default graph is empty" in out
