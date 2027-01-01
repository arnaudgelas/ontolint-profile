"""pyshacl changes state of the whole process during a validation: none of it may reach other threads or later code."""

from __future__ import annotations

import gc
import sys
import threading
import warnings
import weakref
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pyshacl
import pytest
import rdflib
from pyshacl.constraints.sparql.sparql_based_constraint_components import SPARQLConstraintComponentValidator
from pyshacl.monkey import rdflib_bool_patch
from pyshacl.rdfutil.stringify import stringify_blank_node
from rdflib import XSD, BNode, Graph, Literal, Namespace
from rdflib.term import _toPythonMapping  # pyright: ignore[reportPrivateUsage]

from ontolint_profile import profile_files, shapes
from ontolint_profile.shapes import profile_shapes
from ontolint_profile.xsd import exact_lexical_forms

EX = Namespace("http://example.org/")
PREFIXES = """@prefix ex: <http://example.org/> . @prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""
SHAPE = "ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:nodeKind sh:IRI ."
# The validator has a name, which is the key pyshacl keeps it under.
NAMED = """ex:K a sh:ConstraintComponent ; sh:parameter [ sh:path ex:max ] ; sh:validator ex:V .
ex:V a sh:SPARQLAskValidator ; sh:ask "ASK { $value a <http://example.org/C> }" .
ex:S a sh:NodeShape ; sh:targetClass ex:C ; ex:max 1 ."""
WAIT = 30


def _graph(text: str) -> Graph:
    return Graph().parse(data=PREFIXES + text, format="turtle")


def _profile(shape: str = SHAPE) -> dict[str, Any]:
    return profile_shapes(_graph("ex:a a ex:C ."), _graph(shape))


@pytest.fixture(params=[True, False])
def switch(request: pytest.FixtureRequest) -> Generator[bool]:
    saved = rdflib.NORMALIZE_LITERALS
    rdflib.NORMALIZE_LITERALS = request.param
    yield request.param
    rdflib.NORMALIZE_LITERALS = saved


def _fails(*_: object, **__: object) -> None:
    rdflib_bool_patch()
    raise RuntimeError("stopped while the shapes graph is loaded")


def test_a_validation_leaves_the_switch_as_it_found_it(switch: bool) -> None:
    assert "error" not in _profile()
    assert rdflib.NORMALIZE_LITERALS is switch


def test_a_failed_validation_leaves_no_trace(switch: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    reads_booleans = _toPythonMapping[XSD.boolean]
    monkeypatch.setattr(shapes, "validate", _fails)
    assert "error" in _profile()
    assert rdflib.NORMALIZE_LITERALS is switch
    assert _toPythonMapping[XSD.boolean] is reads_booleans
    assert Literal("1", datatype=XSD.boolean).value is True


def _meanwhile(action: Any) -> tuple[threading.Thread, threading.Event]:
    started, done = threading.Event(), threading.Event()

    def run() -> None:
        started.set()
        action()
        done.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert started.wait(WAIT)
    return thread, done


def test_a_validation_waits_for_an_exact_parse() -> None:
    with exact_lexical_forms():
        thread, done = _meanwhile(_profile)
        assert not done.wait(0.5)
        assert str(Literal("07", datatype=XSD.integer)) == "07"
    thread.join(WAIT)
    assert done.is_set()


def test_an_exact_parse_waits_for_a_validation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Otherwise the parse would decide how the validation reads the literals in a query.
    data = tmp_path / "d.ttl"
    data.write_text(f'{PREFIXES} ex:a ex:p "07"^^xsd:integer , "7"^^xsd:integer .', encoding="utf-8")
    original: Any = vars(shapes)["validate"]
    seen: list[object] = []

    def slow(*args: Any, **kwargs: Any) -> Any:
        thread, done = _meanwhile(lambda: seen.append(profile_files(data, data)["graph"]["triples"]))
        seen.append(done.wait(0.5))
        seen.append(str(Literal("07", datatype=XSD.integer)))
        threads.append(thread)
        return original(*args, **kwargs)

    threads: list[threading.Thread] = []
    monkeypatch.setattr(shapes, "validate", slow)
    assert "error" not in _profile()
    threads[0].join(WAIT)
    assert seen == [False, "7", 2]


def test_profiles_in_parallel_with_validations_lose_nothing(tmp_path: Path) -> None:
    data = tmp_path / "d.ttl"
    lines = "".join(f'ex:a{i} ex:p "0{i}"^^xsd:integer , "{i}"^^xsd:integer .\n' for i in range(300))
    data.write_text(PREFIXES + lines, encoding="utf-8")
    stop = threading.Event()

    def validate_on() -> None:
        while not stop.is_set():
            _profile()

    threads = [threading.Thread(target=validate_on, daemon=True) for _ in range(2)]
    for thread in threads:
        thread.start()
    try:
        counts = [profile_files(data, data)["graph"]["triples"] for _ in range(8)]
    finally:
        stop.set()
        for thread in threads:
            thread.join(WAIT)
    assert counts == [600] * 8


def test_validations_in_parallel_leave_the_warning_filters_alone() -> None:
    # catch_warnings restores what it found; overlapping in two threads, one finds the filters of the other.
    interval = sys.getswitchinterval()
    threads = [threading.Thread(target=lambda: [_profile(NAMED) for _ in range(10)]) for _ in range(4)]
    with warnings.catch_warnings():
        before = list(warnings.filters)
        sys.setswitchinterval(1e-6)
        try:
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(WAIT)
        finally:
            sys.setswitchinterval(interval)
        assert list(warnings.filters) == before


def test_a_validation_keeps_no_shapes_graph_in_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    original: Any = vars(shapes)["validate"]
    given: list[weakref.ref[Graph]] = []

    def watched(*args: Any, **kwargs: Any) -> Any:
        given.append(weakref.ref(kwargs["shacl_graph"]))
        return original(*args, **kwargs)

    monkeypatch.setattr(shapes, "validate", watched)
    before = dict(SPARQLConstraintComponentValidator.validator_cache)
    for _ in range(3):
        assert _profile(NAMED)["graph"]["conforming_node_count"] == 1
    assert SPARQLConstraintComponentValidator.validator_cache == before
    gc.collect()
    assert [ref() for ref in given] == [None] * 3


def test_what_the_host_program_cached_stays() -> None:
    cache = SPARQLConstraintComponentValidator.validator_cache
    pyshacl.validate(  # pyright: ignore[reportUnknownMemberType]
        _graph("ex:a a ex:C ."), shacl_graph=_graph(NAMED)
    )
    kept = dict(cache)
    assert kept
    _profile(NAMED)
    assert SPARQLConstraintComponentValidator.validator_cache is cache
    assert cache == kept
    cache.clear()


def test_a_message_quotes_the_graph_that_was_validated() -> None:
    # As in JSON-LD: a blank node keeps its label, so two graphs can have one of the same name.
    shapes_graph = _graph("ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:property [ sh:path ex:p ; sh:in ( ex:a ) ] .")
    for number in range(20):
        data = _graph("ex:x a ex:C .")
        data.add((EX.x, EX.p, BNode("b0")))
        data.add((BNode("b0"), EX.v, Literal(f"text {number}")))
        (violation,) = profile_shapes(data, shapes_graph)["violations"]
        assert f'"text {number}"' in violation["message"]
        del data
        gc.collect()


@pytest.mark.parametrize("fails", [False, True])
def test_the_texts_of_the_host_program_stay_and_none_is_added(fails: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    shape = "ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:node [ sh:class ex:D ] ."
    texts: Any = stringify_blank_node
    cache = texts.dict_cache
    host = _graph("ex:a a ex:C ."), _graph(shape)
    pyshacl.validate(host[0], shacl_graph=host[1])  # pyright: ignore[reportUnknownMemberType]
    kept = dict(cache)
    assert kept
    real: Any = shapes.validate  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    written: list[int] = []

    def watched(*args: Any, **kwargs: Any) -> Any:
        assert texts.dict_cache == {}
        result = real(*args, **kwargs)
        written.append(len(texts.dict_cache))
        if fails:
            raise RuntimeError("stopped after the messages are written")
        return result

    monkeypatch.setattr(shapes, "validate", watched)
    assert ("error" in _profile(shape)) is fails
    assert written
    assert all(written)
    assert texts.dict_cache is cache
    assert cache == kept
