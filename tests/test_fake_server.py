"""The SPARQL server of the tests answers as if requests came one at a time, and leaves no thread to the next test."""

import threading
import time
import warnings
from concurrent.futures import ThreadPoolExecutor

import pytest

from ontolint_profile.adapters import AdapterError, SparqlAdapter
from tests.conftest import EX, FakeState, serve

_QUERY = "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }"


def test_requests_at_the_same_time_do_not_disturb_each_other() -> None:
    # warnings.catch_warnings() changes filters of the whole process: two at once restore each other's
    state = FakeState()
    state.triples = [(EX[f"s{i}"], EX.p, EX.o) for i in range(3)]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with ThreadPoolExecutor(8) as pool:
            sizes = [len(graph) for graph in pool.map(state.evaluate, [_QUERY] * 300)]
    assert sizes == [3] * 300


def test_a_request_the_client_gave_up_on_ends_with_the_server() -> None:
    before = set(threading.enumerate())
    state = FakeState()
    state.sleep_s = 0.5
    with serve(state) as fake, pytest.raises(AdapterError):
        SparqlAdapter(endpoint=fake.url, timeout_s=0.05).fetch()
    assert [thread for thread in threading.enumerate() if thread not in before] == []
    asked = len(state.queries)
    time.sleep(0.1)
    assert len(state.queries) == asked
