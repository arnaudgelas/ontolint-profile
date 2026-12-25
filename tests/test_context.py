"""Observation context: without it a profile is 'an unqualified measurement'."""

import hashlib
from datetime import UTC, datetime
from pathlib import Path

from rdflib import RDF
from rdflib.namespace import OWL

from ontolint_profile import SCHEMA_VERSION, profile_files, profile_population
from tests.conftest import EX, graph

FIXED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
ONTOLOGY = "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n<https://example.test/Person> a owl:Class .\n"
DATA = "<https://example.test/a> a <https://example.test/Person> .\n"


def _write(tmp_path: Path, ontology: str = ONTOLOGY, data: str = DATA) -> tuple[Path, Path]:
    o = tmp_path / "o.ttl"
    d = tmp_path / "d.ttl"
    # Bytes, not text: write_text would turn \n into \r\n on Windows and the digests below hash the exact bytes.
    o.write_bytes(ontology.encode())
    d.write_bytes(data.encode())
    return o, d


def test_file_profile_records_digests_of_file_bytes(tmp_path: Path) -> None:
    o, d = _write(tmp_path)
    ctx = profile_files(o, d, observed_at=FIXED)["context"]
    assert ctx["ontology"]["digest"] == "sha256:" + hashlib.sha256(ONTOLOGY.encode()).hexdigest()
    assert ctx["dataset"]["digest"] == "sha256:" + hashlib.sha256(DATA.encode()).hexdigest()
    assert ctx["ontology"]["identifier"].endswith("o.ttl")
    assert ctx["dataset"]["format"] == "turtle"


def test_digest_changes_when_data_changes(tmp_path: Path) -> None:
    o, d = _write(tmp_path)
    before = profile_files(o, d, observed_at=FIXED)["context"]["dataset"]["digest"]
    d.write_text(DATA + "<https://example.test/b> a <https://example.test/Person> .\n")
    after = profile_files(o, d, observed_at=FIXED)["context"]["dataset"]["digest"]
    assert before != after


def test_context_declares_scope_explicitly(tmp_path: Path) -> None:
    o, d = _write(tmp_path)
    ctx = profile_files(o, d, observed_at=FIXED)["context"]
    assert ctx["schema_version"] == SCHEMA_VERSION
    assert ctx["profiler_version"]
    assert ctx["observed_at"] == "2026-01-02T03:04:05+00:00"
    assert ctx["reasoning"] == "none"
    assert ctx["input_inference"] == "unknown"  # a file cannot say whether a reasoner wrote into it
    assert ctx["data_status"] == "unknown"
    assert ctx["imports_followed"] is False
    assert ctx["named_graph_scope"] == "single_graph"
    assert ctx["sample"] is None
    assert ctx["completeness"] == "complete_input"
    assert ctx["excluded_predicates"] == [str(RDF.type)]


def test_imports_are_declared_but_never_silently_followed(tmp_path: Path) -> None:
    imports = "<https://example.test/onto> <http://www.w3.org/2002/07/owl#imports> <https://unreachable.invalid/x> .\n"
    ontology = ONTOLOGY + imports
    o, d = _write(tmp_path, ontology=ontology)
    profile = profile_files(o, d, observed_at=FIXED)
    assert profile["context"]["imports_followed"] is False
    assert profile["context"]["unresolved_imports"] == ["https://unreachable.invalid/x"]


def test_same_inputs_and_clock_give_identical_output(tmp_path: Path) -> None:
    o, d = _write(tmp_path)
    assert profile_files(o, d, observed_at=FIXED) == profile_files(o, d, observed_at=FIXED)


def test_in_memory_profile_has_context_without_invented_digests() -> None:
    profile = profile_population(graph((EX.C, RDF.type, OWL.Class)), graph((EX.a, RDF.type, EX.C)))
    ctx = profile.as_dict()["context"]
    assert ctx["ontology"]["digest"] is None
    assert ctx["dataset"]["digest"] is None
    assert ctx["observed_at"] is None
    assert ctx["reasoning"] == "none"
