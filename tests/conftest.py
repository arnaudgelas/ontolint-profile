import re
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs

import pytest
from rdflib import Graph, Namespace, URIRef

EX = Namespace("https://example.test/")


def graph(*triples: tuple[object, object, object]) -> Graph:
    g = Graph()
    for triple in triples:
        g.add(triple)  # type: ignore[arg-type]
    return g


class FakeState:
    def __init__(self) -> None:
        self.triples: list[tuple[URIRef, URIRef, URIRef]] = []
        self.queries: list[str] = []
        self.headers: list[dict[str, str]] = []
        self.fail_from_request: int | None = None
        self.sleep_s: float = 0.0
        self.raw_body: bytes | None = None  # served as the one and only page, bypassing rdflib on the server side
        self.lock = threading.Lock()


class Fake:
    def __init__(self, state: FakeState, url: str) -> None:
        self.state = state
        self.url = url


def _make_handler(state: FakeState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def do_POST(self) -> None:
            length = int(self.headers["Content-Length"])
            form = parse_qs(self.rfile.read(length).decode())
            query = form["query"][0]
            with state.lock:
                state.queries.append(query)
                state.headers.append({k.lower(): v for k, v in self.headers.items()})
                index = len(state.queries)
            if state.sleep_s:
                time.sleep(state.sleep_s)
            if state.fail_from_request is not None and index >= state.fail_from_request:
                self.send_response(500)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if state.raw_body is not None:
                self.send_response(200)
                self.send_header("Content-Type", "application/n-triples")
                self.send_header("Content-Length", str(len(state.raw_body)))
                self.end_headers()
                self.wfile.write(state.raw_body)
                return
            limit = re.search(r"LIMIT\s+(\d+)", query)
            offset = re.search(r"OFFSET\s+(\d+)", query)
            lo = int(offset.group(1)) if offset else 0
            rows = sorted(state.triples)[lo:]
            if limit:
                rows = rows[: int(limit.group(1))]
            page = Graph()
            for t in rows:
                page.add(t)
            body = page.serialize(format="turtle").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/turtle")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


@pytest.fixture
def fake() -> Iterator[Fake]:
    state = FakeState()
    state.triples = [(EX[f"s{i:02d}"], EX.p, EX[f"o{i:02d}"]) for i in range(10)]
    server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield Fake(state, f"http://127.0.0.1:{server.server_port}/repositories/test")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
