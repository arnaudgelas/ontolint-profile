"""Per-graph profiles carry the dataset's real context, and the provenance comparison is asserted (issue #7).

On ``main`` every ``provenance.graphs.*.profile.context`` was a default context: ``observed_at`` null,
``complete_input``, ``single_graph``, no tenant, no versions. It sat next to real data and read like a qualified
profile.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from rdflib import RDF, RDFS, Dataset, Graph, URIRef
from rdflib.namespace import OWL

from ontolint_profile import ProfileOptions, profile_files
from ontolint_profile.diff import check_comparable
from ontolint_profile.provenance import ManifestError, profile_named_graphs, summarize_manifest
from tests.conftest import EX

FIXED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
G1, G2 = "https://example.test/g/1", "https://example.test/g/2"
ONTOLOGY = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    "<https://example.test/Person> a owl:Class .\n"
    "<https://example.test/Employee> a owl:Class ; rdfs:subClassOf <https://example.test/Person> .\n"
)
TRIG = (
    f"<{G1}> {{ <https://example.test/a> a <https://example.test/Employee> . }}\n"
    f"<{G2}> {{ <https://example.test/b> a <https://example.test/Person> . }}\n"
)


@pytest.fixture
def out(tmp_path: Path) -> dict[str, Any]:
    onto, data = tmp_path / "o.ttl", tmp_path / "d.trig"
    onto.write_text(ONTOLOGY)
    data.write_text(TRIG)
    options = ProfileOptions(
        input_inference="materialized",
        tenant="t1",
        source_system="crm-prod",
        dataset_version="v7",
        source_map={G1: "crm"},
    )
    return profile_files(onto, data, observed_at=FIXED, options=options)


def test_term_selection_applies_to_graphs_and_sources(tmp_path: Path) -> None:
    onto, data = tmp_path / "o.ttl", tmp_path / "d.trig"
    onto.write_text(
        ONTOLOGY
        + "<https://example.test/Retired> a owl:Class ; owl:deprecated true .\n"
        + "<https://example.test/label> a owl:DatatypeProperty .\n"
    )
    data.write_text(TRIG)
    options = ProfileOptions(
        source_map={G1: "crm"},
        abstract_terms=frozenset({str(EX.Person), str(EX.label)}),
        include_deprecated=True,
    )
    profile = profile_files(onto, data, options=options)
    provenance = profile["provenance"]
    graph = provenance["graphs"][G1]["profile"]
    assert list(graph["unused_classes"]) == [str(EX.Retired)]
    assert not graph["unused_properties"]
    source = provenance["sources"]["crm"]
    assert source["unused_property_count"] == 0
    assert provenance["sources"]["unattributed"]["unused_class_count"] == 2


def test_each_graph_profile_carries_the_dataset_context_narrowed_to_the_graph(out: dict[str, Any]) -> None:
    top = out["context"]
    for graph_id, entry in out["provenance"]["graphs"].items():
        ctx = entry["profile"]["context"]
        assert ctx["observed_at"] == top["observed_at"] == FIXED.isoformat()
        for key in (
            "schema_version",
            "profiler_version",
            "reasoning",
            "input_inference",
            "data_status",
            "lexical_validation",
            "completeness",
            "tenant",
        ):
            assert ctx[key] == top[key], key
        assert ctx["source_system"] == "crm-prod"
        assert ctx["input_inference"] == "materialized"  # the declaration holds for every graph of the dataset
        assert ctx["ontology"] == top["ontology"]  # same ontology, same digest
        assert ctx["dataset"]["identifier"] == graph_id
        assert ctx["dataset"]["digest"] is None  # a named graph has no byte stream of its own
        assert ctx["dataset"]["version"] == "v7"
        assert ctx["dataset"]["format"] == top["dataset"]["format"]
        assert ctx["named_graph_scope"] == "single_named_graph"
        assert entry["profile"]["graph"]["named_graph_count"] == 1


def test_a_graph_profile_is_never_comparable_with_the_dataset_profile(out: dict[str, Any]) -> None:
    graph_profile = out["provenance"]["graphs"][G1]["profile"]
    check = check_comparable(out, graph_profile)
    assert check["comparable"] is False
    assert any("named_graph_scope" in reason for reason in check["reasons"])


def test_without_a_parent_context_nothing_is_invented() -> None:
    ds = Dataset()
    ds.graph(URIRef(G1)).add((EX.a, RDF.type, EX.Person))
    ctx = profile_named_graphs(Graph(), ds)["graphs"][G1]["profile"]["context"]
    assert ctx["observed_at"] is None
    assert ctx["dataset"]["digest"] is None
    assert ctx["dataset"]["identifier"] == G1
    assert ctx["named_graph_scope"] == "single_named_graph"


def test_comparison_counts_asserted_types_in_every_mode_while_domain_range_follows_it() -> None:
    ontology = Graph()
    ontology.add((EX.Person, RDF.type, OWL.Class))
    ontology.add((EX.Employee, RDFS.subClassOf, EX.Person))
    ontology.add((EX.name, RDFS.domain, EX.Person))
    ds = Dataset()
    ds.graph(URIRef(G1)).add((EX.a, RDF.type, EX.Employee))
    ds.graph(URIRef(G1)).add((EX.a, EX.name, EX.n))
    asserted = profile_named_graphs(ontology, ds, source_of={G1: "crm"})
    rdfs = profile_named_graphs(ontology, ds, source_of={G1: "crm"}, reasoning="rdfs")
    # Presence of a term is asserted use, as terms[].assertion_count is: Person is never asserted.
    assert str(EX.Person) not in rdfs["comparison"]["classes"]
    assert rdfs["comparison"] == asserted["comparison"]
    # Semantic evaluation follows the mode.
    assert asserted["sources"]["crm"]["domain_range"]["domain"]["incompatible"] == 1
    assert rdfs["sources"]["crm"]["domain_range"]["domain"]["compatible"] == 1


def _manifest(**fields: Any) -> dict[str, Any]:
    return {"sources": [{"name": "s", "records_read": 10, "records_accepted": 8, "records_rejected": 2, **fields}]}


def test_more_partially_mapped_records_than_records_read_is_refused() -> None:
    with pytest.raises(ManifestError, match=r"records_partially_mapped \(11\) exceeds records_read \(10\)"):
        summarize_manifest(_manifest(records_partially_mapped=11))


def test_partially_mapped_records_are_not_required_to_be_accepted() -> None:
    # A pipeline may accept a partly mapped record or reject it: only "read" bounds it.
    summary = summarize_manifest(_manifest(records_partially_mapped=10))
    assert summary["sources"]["s"]["partial_mapping_rate"] == 1.0
    assert summarize_manifest(_manifest(records_partially_mapped=None))["sources"]["s"]["partial_mapping_rate"] is None


@pytest.mark.parametrize("key", ["records_accepted", "records_rejected"])
def test_a_count_over_records_read_is_refused_even_when_a_sibling_count_is_missing(key: str) -> None:
    # Without this bound, acceptance_rate and mapping_coverage_rate exceeded 1 whenever records_rejected was omitted.
    fields = {"name": "s", "records_read": 10, "records_accepted": None, "records_rejected": None, key: 15}
    with pytest.raises(ManifestError, match=rf"{key} \(15\) exceeds records_read \(10\)"):
        summarize_manifest({"sources": [fields]})


def test_a_graph_profile_counts_its_own_relative_iris_against_the_inherited_base(tmp_path: Path) -> None:
    # The graph was parsed with the dataset's base, so its relative IRIs are knowable (they were null before).
    onto, data = tmp_path / "o.ttl", tmp_path / "d.trig"
    onto.write_text(ONTOLOGY)
    data.write_text(
        f"<{G1}> {{ <a> <https://example.test/p> <b> . }}\n"
        f"<{G2}> {{ <https://example.test/c> <https://example.test/p> <https://example.test/d> . }}\n"
    )
    profile = profile_files(onto, data)
    graphs = profile["provenance"]["graphs"]
    assert profile["graph"]["relative_iri_count"] == 2
    assert graphs[G1]["profile"]["graph"]["relative_iri_count"] == 2
    assert graphs[G2]["profile"]["graph"]["relative_iri_count"] == 0
    assert graphs[G1]["profile"]["context"]["dataset"]["base_iri"] == profile["context"]["dataset"]["base_iri"]

    supplied = profile_files(onto, data, options=ProfileOptions(data_base_iri="https://example.test/"))
    assert supplied["provenance"]["graphs"][G1]["profile"]["graph"]["relative_iri_count"] is None
