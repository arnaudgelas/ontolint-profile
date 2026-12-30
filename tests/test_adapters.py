from __future__ import annotations

import base64
import json
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Literal

import pytest
from rdflib import RDF, BNode, Graph, URIRef
from rdflib.namespace import OWL

from ontolint_profile import profile_population
from ontolint_profile.adapters import (
    AdapterError,
    SnapshotAdapter,
    SparqlAdapter,
    graphdb_repository_url,
    rdf4j_repository_url,
)
from tests.conftest import EX, Fake, FakeState


def _source(state: FakeState) -> set[tuple[URIRef, URIRef, URIRef]]:
    return set(state.triples)


def _triples(g: Graph) -> set[Any]:
    return set(g)


def test_multi_page_complete_fetch(fake: Fake) -> None:
    g, d = SparqlAdapter(endpoint=fake.url, page_size=3).fetch()
    assert _triples(g) == _source(fake.state)
    assert d.completeness == "complete"
    assert d.triples_fetched == 10
    assert d.pagination == {"method": "limit_offset", "page_size": 3, "pages_fetched": 5}
    assert d.consistency == "none_guaranteed"
    assert d.inference == "unknown"
    assert d.sampling is None
    assert d.named_graph is None
    assert d.adapter == "sparql"
    assert "ORDER BY ?s ?p ?o LIMIT 3 OFFSET 0" in fake.state.pages[0]
    assert "OFFSET 9" in fake.state.pages[3]
    assert "LIMIT 1 OFFSET 10" in fake.state.pages[4]  # only an empty page ends the data


def test_exact_multiple_boundary_requests_one_more_page(fake: Fake) -> None:
    g, d = SparqlAdapter(endpoint=fake.url, page_size=5).fetch()
    assert len(g) == 10
    assert d.completeness == "complete"
    assert d.pagination["pages_fetched"] == 3
    assert len(fake.state.pages) == 3


def test_a_short_page_is_not_taken_for_the_last(fake: Fake) -> None:
    _, d = SparqlAdapter(endpoint=fake.url, page_size=100).fetch()
    assert d.pagination["pages_fetched"] == 2
    assert d.completeness == "complete"


def test_max_pages_truncates_with_warning(fake: Fake) -> None:
    g, d = SparqlAdapter(endpoint=fake.url, page_size=3, max_pages=2).fetch()
    assert len(g) == 6
    assert d.completeness == "truncated"
    assert d.pagination["pages_fetched"] == 2
    assert d.warnings
    assert len(fake.state.pages) == 2


def test_limit_sampling(fake: Fake) -> None:
    g, d = SparqlAdapter(endpoint=fake.url, page_size=4, limit=6).fetch()
    assert len(g) == 6
    assert d.completeness == "sampled"
    assert d.sampling is not None
    assert d.sampling["method"] == "limit"
    assert d.sampling["limit"] == 6
    assert "LIMIT 2 OFFSET 4" in fake.state.pages[-1]


def test_limit_not_reached_is_complete(fake: Fake) -> None:
    g, d = SparqlAdapter(endpoint=fake.url, page_size=4, limit=50).fetch()
    assert len(g) == 10
    assert d.completeness == "complete"


def test_named_graph_in_query(fake: Fake) -> None:
    graph_iri = "https://example.test/g1"
    _, d = SparqlAdapter(endpoint=fake.url, named_graph=graph_iri).fetch()
    assert f"GRAPH <{graph_iri}>" in fake.state.queries[0]
    assert d.named_graph == graph_iri


@pytest.mark.parametrize("bad", ["https://x/g> } DROP ALL #", "https://x/a b", "https://x/\ng", ""])
def test_named_graph_injection_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        SparqlAdapter(endpoint="http://localhost/sparql", named_graph=bad)


@pytest.mark.parametrize("url", ["ftp://host/sparql", "file:///etc/passwd", "host/sparql", ""])
def test_non_http_scheme_rejected(url: str) -> None:
    with pytest.raises(ValueError):
        SparqlAdapter(endpoint=url)


@pytest.mark.parametrize("size", [0, -1])
def test_page_size_must_be_positive(size: int) -> None:
    with pytest.raises(ValueError):
        SparqlAdapter(endpoint="http://localhost/sparql", page_size=size)


def test_credentials_never_in_declaration(fake: Fake) -> None:
    url = fake.url.replace("http://", "http://alice:s3cret@") + "?token=abc123"
    g, d = SparqlAdapter(
        endpoint=url,
        headers={"Authorization": "Bearer topsecret", "X-Api-Key": "k-999"},
    ).fetch()
    assert len(g) == 10
    text = json.dumps(d.as_dict())
    for secret in ("alice", "s3cret", "abc123", "topsecret", "k-999", "token"):
        assert secret not in text
    assert d.endpoint == fake.url
    assert fake.state.headers[0]["authorization"] == "Bearer topsecret"


def test_userinfo_sent_as_basic_auth(fake: Fake) -> None:
    url = fake.url.replace("http://", "http://alice:s3cret@")
    SparqlAdapter(endpoint=url).fetch()
    expected = "Basic " + base64.b64encode(b"alice:s3cret").decode()
    assert fake.state.headers[0]["authorization"] == expected


def test_http_500_raises_adapter_error_naming_endpoint(fake: Fake) -> None:
    fake.state.fail_from_page = 1
    url = fake.url.replace("http://", "http://alice:s3cret@")
    with pytest.raises(AdapterError, match=r"page 1") as exc:
        SparqlAdapter(endpoint=url).fetch()
    assert isinstance(exc.value, RuntimeError)
    assert fake.url in str(exc.value)
    assert "s3cret" not in str(exc.value)


def test_mid_stream_failure_raises(fake: Fake) -> None:
    fake.state.fail_from_page = 3
    with pytest.raises(AdapterError, match=r"page 3"):
        SparqlAdapter(endpoint=fake.url, page_size=2).fetch()


def test_mid_stream_failure_allow_partial(fake: Fake) -> None:
    fake.state.fail_from_page = 3
    g, d = SparqlAdapter(endpoint=fake.url, page_size=2, allow_partial=True).fetch()
    assert len(g) == 4
    assert d.completeness == "partial"
    assert d.pagination["pages_fetched"] == 2
    assert any("page 3" in w for w in d.warnings)


def test_allow_partial_still_raises_when_first_page_fails(fake: Fake) -> None:
    fake.state.fail_from_page = 1
    with pytest.raises(AdapterError):
        SparqlAdapter(endpoint=fake.url, allow_partial=True).fetch()


def test_timeout_raises_quickly(fake: Fake) -> None:
    fake.state.sleep_s = 2.0
    start = time.monotonic()
    with pytest.raises(AdapterError, match=r"page 1"):
        SparqlAdapter(endpoint=fake.url, timeout_s=0.2).fetch()
    assert time.monotonic() - start < 1.5


def test_connection_refused_raises() -> None:
    with pytest.raises(AdapterError):
        SparqlAdapter(endpoint="http://127.0.0.1:1/sparql", timeout_s=1.0).fetch()


def test_declaration_deterministic_with_injected_clock(fake: Fake) -> None:
    ticks = iter([datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 1, 0, 0, 5, tzinfo=UTC)])
    _, d1 = SparqlAdapter(endpoint=fake.url, clock=lambda: next(ticks)).fetch()
    ticks2 = iter([datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 1, 0, 0, 5, tzinfo=UTC)])
    _, d2 = SparqlAdapter(endpoint=fake.url, clock=lambda: next(ticks2)).fetch()
    assert d1.started_at == "2026-01-01T00:00:00+00:00"
    assert d1.finished_at == "2026-01-01T00:00:05+00:00"
    assert d1.as_dict() == d2.as_dict()


def test_declared_inference_and_consistency(fake: Fake) -> None:
    infer: Literal["none"] = "none"
    _, d = SparqlAdapter(endpoint=fake.url, inference=infer, consistency="snapshot_isolated").fetch()
    assert d.inference == "none"
    assert d.consistency == "snapshot_isolated"


def test_graph_feeds_profile_and_declaration_is_json(fake: Fake) -> None:
    fake.state.triples = [(EX.a, RDF.type, EX.Person), (EX.b, RDF.type, EX.Person)]
    g, d = SparqlAdapter(endpoint=fake.url, page_size=1).fetch()
    onto = Graph()
    onto.add((EX.Person, RDF.type, OWL.Class))
    profile = profile_population(onto, g)
    assert profile.graph["triples"] == 2
    payload = d.as_dict()
    json.dumps(payload)
    assert "score" not in payload


def test_as_dict_is_a_copy(fake: Fake) -> None:
    _, d = SparqlAdapter(endpoint=fake.url).fetch()
    d.as_dict()["pagination"]["page_size"] = 1
    assert d.pagination["page_size"] == 10_000


def test_satisfies_protocol(fake: Fake) -> None:
    adapter: SnapshotAdapter = SparqlAdapter(endpoint=fake.url)
    g, _ = adapter.fetch()
    assert len(g) == 10


def test_repository_url_helpers() -> None:
    assert rdf4j_repository_url("http://h:8080/rdf4j-server/", "my repo/1") == (
        "http://h:8080/rdf4j-server/repositories/my%20repo%2F1"
    )
    assert graphdb_repository_url("http://h:7200", "r1") == "http://h:7200/repositories/r1"


def _redirect_server(location: str, code: int = 307) -> Iterator[str]:
    class Redirect(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def do_POST(self) -> None:
            # Read the request first: Windows resets a connection closed with unread data, and the client then
            # reports the reset instead of the redirect.
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(code)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/repo"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_redirect_to_another_host_is_refused_and_credentials_do_not_follow(fake: Fake, code: int) -> None:
    for url in _redirect_server(fake.url, code):
        with pytest.raises(AdapterError, match="redirect"):
            SparqlAdapter(endpoint=url, headers={"Authorization": "Bearer secret"}).fetch()
    assert fake.state.queries == []  # the redirect target never received the request


def test_redirect_to_non_http_scheme_is_refused() -> None:
    for url in _redirect_server("ftp://127.0.0.1/x"):
        with pytest.raises(AdapterError, match="redirect"):
            SparqlAdapter(endpoint=url).fetch()


def test_blank_nodes_trigger_an_explicit_warning(fake: Fake) -> None:
    fake.state.triples.append((EX.s99, EX.p, BNode()))  # type: ignore[arg-type]
    _, declaration = SparqlAdapter(endpoint=fake.url, page_size=100).fetch()
    assert any("blank node" in w for w in declaration.warnings)


def test_no_blank_node_warning_when_there_are_none(fake: Fake) -> None:
    _, declaration = SparqlAdapter(endpoint=fake.url, page_size=100).fetch()
    assert not any("blank node" in w for w in declaration.warnings)
