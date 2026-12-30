"""Documents being profiled may not read other files or contact hosts.

The listener below records every request, so a test that expects a refusal also proves nothing was sent.
"""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from rdflib import Dataset, Graph, URIRef
from rdflib.exceptions import ParserError

from ontolint_profile import ProfileOptions, profile_files
from ontolint_profile._isolation import ExternalAccessError, no_external_access
from ontolint_profile.cli import EXIT_USAGE, main
from ontolint_profile.shapes import profile_shapes

# rdflib's JSON-LD parser and SPARQL engine use its own deprecated classes; some tests here call them directly
pytestmark = pytest.mark.filterwarnings(r"ignore:(Dataset\..*|ConjunctiveGraph) is deprecated:DeprecationWarning")

_CONTEXT = b'{"@context": {"name": "urn:ex:name"}}'
_ONTOLOGY = "@prefix owl: <http://www.w3.org/2002/07/owl#> . <urn:ex:C> a owl:Class ."
_DATA = '<urn:ex:a> a <urn:ex:C> ; <urn:ex:p> "dummy-value" .'
_SHAPE = (
    "@prefix sh: <http://www.w3.org/ns/shacl#> . "
    '<urn:ex:S> a sh:NodeShape ; sh:targetClass <urn:ex:C> ; sh:sparql [ sh:select """{query}""" ] .'
)


class Listener:
    def __init__(self, url: str, requests: list[str]) -> None:
        self.url = url
        self.requests = requests


@pytest.fixture
def listener() -> Iterator[Listener]:
    requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def _answer(self) -> None:
            requests.append(f"{self.command} {self.path}")
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(200)
            self.send_header("Content-Type", "application/ld+json")
            self.send_header("Content-Length", str(len(_CONTEXT)))
            self.end_headers()
            self.wfile.write(_CONTEXT)

        do_GET = do_POST = _answer  # noqa: N815

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        yield Listener(f"http://127.0.0.1:{server.server_port}", requests)
    finally:
        server.shutdown()
        server.server_close()


def _write(directory: Path, name: str, text: str) -> Path:
    path = directory / name
    path.write_text(text, encoding="utf-8")
    return path


def _documents(url: str) -> dict[str, dict[str, Any]]:
    """Every place JSON-LD lets a document name another one."""
    return {
        "context": {"@context": url, "@id": "urn:ex:a"},
        "context-array": {"@context": [{}, url], "@id": "urn:ex:a"},
        "context-import": {"@context": {"@version": 1.1, "@import": url}, "@id": "urn:ex:a"},
        "context-of-term": {
            "@context": {"k": {"@id": "urn:ex:k", "@context": url}},
            "@id": "urn:ex:a",
            "k": {"name": "x"},
        },
        "context-of-node": {"@graph": [{"@context": url, "@id": "urn:ex:a"}]},
    }


_PLACES = list(_documents(""))


def _argv(directory: Path, role: str, document: Path) -> list[str]:
    files = {
        "ontology": _write(directory, "o.ttl", _ONTOLOGY),
        "data": _write(directory, "d.ttl", _DATA),
        role: document,
    }
    return ["population", *(part for name, path in files.items() for part in (f"--{name}", str(path)))]


@pytest.mark.parametrize("place", _PLACES)
@pytest.mark.parametrize("role", ["ontology", "data", "shapes"])
def test_a_remote_json_ld_context_is_refused(
    listener: Listener, tmp_path: Path, capsys: pytest.CaptureFixture[str], role: str, place: str
) -> None:
    document = _write(tmp_path, "in.jsonld", json.dumps(_documents(f"{listener.url}/ctx")[place]))

    assert main(_argv(tmp_path, role, document)) == EXIT_USAGE

    assert listener.requests == []
    captured = capsys.readouterr()
    assert captured.out == ""
    assert f"refused to load '{listener.url}/ctx'" in captured.err


@pytest.mark.parametrize("role", ["ontology", "data", "shapes"])
def test_a_local_json_ld_context_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str], role: str) -> None:
    other = _write(tmp_path, "other.jsonld", '{"@context": {"name": "urn:ex:from-the-other-file"}}')
    document = _write(tmp_path, "in.jsonld", json.dumps({"@context": other.as_uri(), "@id": "urn:ex:a", "name": "x"}))

    assert main(_argv(tmp_path, role, document)) == EXIT_USAGE

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "refused to load 'file:" in captured.err


def test_a_relative_context_is_refused_even_with_a_base_that_would_resolve_it(
    listener: Listener, tmp_path: Path
) -> None:
    document = _write(tmp_path, "in.jsonld", '{"@context": "ctx.jsonld", "@id": "urn:ex:a"}')

    with pytest.raises(ExternalAccessError):
        profile_files(
            _write(tmp_path, "o.ttl", _ONTOLOGY), document, options=ProfileOptions(data_base_iri=f"{listener.url}/")
        )

    assert listener.requests == []


def test_an_inline_context_still_loads(tmp_path: Path) -> None:
    document = _write(
        tmp_path,
        "d.jsonld",
        json.dumps({"@context": {"C": "urn:ex:C"}, "@id": "urn:ex:a", "@type": "C"}),
    )

    report = profile_files(_write(tmp_path, "o.ttl", _ONTOLOGY), document)

    assert tuple(report["observed_classes"]) == ("urn:ex:C",)


_SERVICE_SPELLINGS = {
    "plain": "SERVICE <{url}> {{ ?v ?b ?c }}",
    "escaped-letter": "SERVIC\\\\u0045 <{url}> {{ ?v ?b ?c }}",
    "long-escape": "SERVIC\\\\U00000045 <{url}> {{ ?v ?b ?c }}",
    "silent": "SERVIC\\\\u0045 SILENT <{url}> {{ ?v ?b ?c }}",
    "comment-after-keyword": "SERVICE#\n<{url}> {{ ?v ?b ?c }}",
    "comment-before-endpoint": "SERVIC\\\\u0045 #\n <{url}> {{ ?v ?b ?c }}",
}


@pytest.mark.parametrize("spelling", _SERVICE_SPELLINGS)
def test_a_service_clause_sends_nothing_and_nothing_reads_as_conforming(listener: Listener, spelling: str) -> None:
    clause = _SERVICE_SPELLINGS[spelling].format(url=f"{listener.url}/collect")
    query = f"SELECT $this WHERE {{ $this <urn:ex:p> ?v . {clause} }}"
    shapes = Graph().parse(data=_SHAPE.format(query=query), format="turtle")
    data = Graph().parse(data=_DATA, format="turtle")

    section = profile_shapes(data, shapes)

    assert listener.requests == []
    assert section["error"].startswith("shacl_validation_failed")
    assert section["graph"]["conforming_node_count"] is None
    assert section["graph"]["violation_result_count"] is None


def test_an_ordinary_sparql_constraint_still_runs() -> None:
    query = "SELECT $this WHERE { $this <urn:ex:p> ?v . }"
    shapes = Graph().parse(data=_SHAPE.format(query=query), format="turtle")

    section = profile_shapes(Graph().parse(data=_DATA, format="turtle"), shapes)

    assert "error" not in section
    assert section["graph"]["violation_result_count"] == 1


def test_a_refusal_the_library_swallows_is_still_raised(listener: Listener) -> None:
    # SPARQLContext.load tries four formats and passes on every failure
    with pytest.raises(ExternalAccessError), no_external_access():
        list(Dataset().query("SELECT * FROM <" + listener.url + "/from> WHERE { ?s ?p ?o }"))  # noqa: S608

    assert listener.requests == []


def test_a_refusal_caught_inside_the_block_is_still_raised(listener: Listener) -> None:
    with pytest.raises(ExternalAccessError), no_external_access(), contextlib.suppress(ExternalAccessError):
        Graph().parse(f"{listener.url}/ctx", format="json-ld")

    assert listener.requests == []


def test_reloading_the_module_leaves_rdflib_working(tmp_path: Path) -> None:
    document = _write(tmp_path, "d.ttl", _DATA)
    program = (
        "import importlib, sys; from rdflib import Graph; from ontolint_profile import _isolation as module\n"
        "module = importlib.reload(importlib.reload(module))\n"
        "assert len(Graph().parse(sys.argv[1])) == 2\n"
        "try:\n"
        "    with module.no_external_access():\n"
        "        Graph().parse(sys.argv[1])\n"
        "except module.ExternalAccessError:\n"
        "    sys.exit(0)\n"
        "sys.exit(1)\n"
    )

    subprocess.run([sys.executable, "-c", program, str(document)], check=True)  # noqa: S603


@pytest.mark.parametrize("validator", ["ask", "select"])
def test_a_constraint_component_cannot_use_service_either(listener: Listener, validator: str) -> None:
    clause = f"SERVIC\\\\u0045 <{listener.url}/collect> {{ ?a ?b ?c }}"
    body = {
        "ask": f'sh:validator [ a sh:SPARQLAskValidator ; sh:ask """ASK {{ {clause} }}""" ]',
        "select": "sh:propertyValidator [ sh:select "
        f'"""SELECT $this ?value WHERE {{ $this $PATH ?value . {clause} }}""" ]',
    }[validator]
    shapes = Graph().parse(
        data="@prefix sh: <http://www.w3.org/ns/shacl#> . "
        "<urn:ex:Component> a sh:ConstraintComponent ; "
        f"sh:parameter [ sh:path <https://example.test/flag> ] ; {body} . "
        "<urn:ex:S> a sh:NodeShape ; sh:targetClass <urn:ex:C> ; "
        "sh:property [ sh:path <urn:ex:p> ; <https://example.test/flag> true ] .",
        format="turtle",
    )

    section = profile_shapes(Graph().parse(data=_DATA, format="turtle"), shapes)

    assert listener.requests == []
    assert "ExternalAccessError" in section["error"]


def test_programs_that_use_rdflib_themselves_are_unaffected(listener: Listener) -> None:
    with pytest.raises(ExternalAccessError), no_external_access():
        Graph().parse(f"{listener.url}/ctx", format="json-ld")

    Graph().parse(f"{listener.url}/ctx", format="json-ld")

    assert listener.requests == ["GET /ctx"]


def test_the_refusal_does_not_reach_other_threads(listener: Listener) -> None:
    errors: list[BaseException] = []

    def load() -> None:
        try:
            Graph().parse(f"{listener.url}/ctx", format="json-ld")
        except (OSError, ValueError, ParserError) as error:
            errors.append(error)

    with no_external_access():
        other = threading.Thread(target=load)
        other.start()
        other.join()

    assert errors == []
    assert listener.requests == ["GET /ctx"]


def test_an_unrelated_error_is_not_replaced() -> None:
    with pytest.raises(KeyError), no_external_access():
        raise KeyError(URIRef("urn:ex:unrelated"))
