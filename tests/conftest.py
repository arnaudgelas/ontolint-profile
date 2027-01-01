import re
import threading
import time
import warnings
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs

import pytest
from rdflib import Dataset, Graph, Literal, Namespace, URIRef

EX = Namespace("https://example.test/")


def graph(*triples: tuple[object, object, object]) -> Graph:
    g = Graph()
    for triple in triples:
        g.add(triple)  # type: ignore[arg-type]
    return g


# Warning filters belong to the whole process and rdflib's SPARQL parser is shared, so queries are answered one by one.
_EVALUATING = threading.Lock()


class FakeState:
    """A store that evaluates the queries it gets, so that what a query means is not assumed by the test."""

    def __init__(self) -> None:
        self.triples: list[tuple[Any, Any, Any]] = []  # the default graph, or part of it when ``union_default``
        self.named: dict[URIRef, list[tuple[Any, Any, Any]]] = {}
        self.union_default = False  # as RDF4J and GraphDB: the default graph holds the named graphs too
        self.result_cap: int | None = None  # rows returned per page at most, whatever the LIMIT
        self.max_offset: int | None = None  # pages at this offset or beyond come back empty
        self.ignore_offset = False
        self.queries: list[str] = []
        self.pages: list[str] = []  # the queries that asked for a page
        self.headers: list[dict[str, str]] = []
        self.fail_from_page: int | None = None
        self.refuse: str | None = None  # answer HTTP 500, with this as a regex on the query
        self.answer_empty: str | None = None  # answer an empty result, likewise
        self.sleep_s: float = 0.0
        self.merges_equal_values = False  # as RDF4J: solutions that compare equal under ORDER BY become one
        self.bare_numerals = False  # as Fuseki: Turtle holds 07 and +7 as they are, which rdflib reads as 7
        self.only_turtle = False  # whatever the client prefers
        self.relative_iri = False  # one object is an IRI without a scheme, which N-Triples does not allow
        self.raw_body: bytes | None = None  # served as the one and only page, bypassing rdflib on the server side
        self.lock = threading.Lock()

    def evaluate(self, query: str) -> Graph:
        dataset = Dataset(default_union=self.union_default)
        for triple in self.triples:
            dataset.default_graph.add(triple)
        for name, triples in self.named.items():
            graph = dataset.graph(name)
            for triple in triples:
                graph.add(triple)
        with _EVALUATING, warnings.catch_warnings():
            # rdflib's own query evaluation uses names that rdflib has deprecated.
            warnings.filterwarnings("ignore", r"Dataset\.\w+ is deprecated", DeprecationWarning)
            result = dataset.query(query).graph
            assert result is not None
            return result

    def respond(self, query: str, headers: dict[str, str]) -> tuple[int, str, bytes]:  # noqa: C901, PLR0911
        """Status, content type and body of the answer to ``query``."""
        page = re.search(r"LIMIT (\d+) OFFSET (\d+)", query)
        with self.lock:
            self.queries.append(query)
            self.headers.append(headers)
            if page:
                self.pages.append(query)
            page_number = len(self.pages)
        if self.sleep_s:
            time.sleep(self.sleep_s)
        failing = page is not None and self.fail_from_page is not None and page_number >= self.fail_from_page
        if failing or (self.refuse is not None and re.search(self.refuse, query)):
            return 500, "text/plain", b"FAKE-SERVER-TEXT"
        if self.answer_empty is not None and re.search(self.answer_empty, query):
            return 200, "text/turtle", b""
        if page is None:
            return self.answer(self.evaluate(query), headers)
        limit, offset = int(page.group(1)), int(page.group(2))
        if self.raw_body is not None:
            return 200, "application/n-triples", self.raw_body if offset == 0 else b""
        if self.max_offset is not None and offset >= self.max_offset:
            return 200, "text/turtle", b""
        if self.result_cap is not None:
            limit = min(limit, self.result_cap)
        if self.ignore_offset:
            offset = 0
        if self.merges_equal_values:
            return self.answer(self.merged(query.replace(page.group(0), ""), limit, offset), headers)
        query = query.replace(page.group(0), f"LIMIT {limit} OFFSET {offset}")
        return self.answer(self.evaluate(query), headers)

    def merged(self, query: str, limit: int, offset: int) -> Graph:
        """A page of the rows left when those that ``ORDER BY`` finds equal are one row."""
        order = query.partition("ORDER BY")[2]
        # the parts of a literal that the order looks at beside its value
        told_apart = [
            part for part in ("STR", "LANG", "DATATYPE") if f"{part}(?o)" in order.replace("STR(DATATYPE", "(DATATYPE")
        ]

        def compared(term: Any) -> object:
            if not isinstance(term, Literal):
                return term
            value: Any = str(term) if term.language or term.value is None else term.value
            number = isinstance(value, int | Decimal) and not isinstance(value, bool)
            parts = {"STR": str(term), "LANG": term.language, "DATATYPE": term.datatype}
            return number, value, *(parts[part] for part in told_apart)

        rows: dict[object, tuple[Any, Any, Any]] = {}
        for s, p, o in self.evaluate(query):
            rows.setdefault((s, p, compared(o)), (s, p, o))
        return graph(*sorted(rows.values(), key=lambda t: [term.n3() for term in t])[offset : offset + limit])

    def answer(self, result: Graph, headers: dict[str, str]) -> tuple[int, str, bytes]:
        """``result`` in the format that comes first in the ``Accept`` header."""
        if self.relative_iri:
            form = "application/n-triples" if "n-triples" in headers.get("accept", "") else "text/turtle"
            return 200, form, result.serialize(format="nt").replace(EX.o00, "o00").encode()
        if headers.get("accept", "").startswith("application/n-triples") and not self.only_turtle:
            return 200, "application/n-triples", result.serialize(format="nt").encode()
        if self.bare_numerals:
            lines = result.serialize(format="nt")
            return 200, "text/turtle", re.sub(r'"([+-]?\d+)"\^\^<[^>]*#integer>', r"\1", lines).encode()
        return 200, "text/turtle", result.serialize(format="turtle").encode()


class Fake:
    def __init__(self, state: FakeState, url: str) -> None:
        self.state = state
        self.url = url


def make_handler(state: FakeState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def do_POST(self) -> None:
            length = int(self.headers["Content-Length"])
            form = parse_qs(self.rfile.read(length).decode())
            headers = {k.lower(): v for k, v in self.headers.items()}
            status, content_type, body = state.respond(form["query"][0], headers)
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = False  # so that closing waits for a request whose client gave up: it would run into the next test


@contextmanager
def serve(state: FakeState) -> Generator[Fake]:
    """Run a SPARQL endpoint that answers from ``state``."""
    server = _Server(("127.0.0.1", 0), make_handler(state))
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield Fake(state, f"http://127.0.0.1:{server.server_port}/repositories/test")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.fixture
def fake() -> Iterator[Fake]:
    state = FakeState()
    state.triples = [(EX[f"s{i:02d}"], EX.p, EX[f"o{i:02d}"]) for i in range(10)]
    with serve(state) as running:
        yield running
