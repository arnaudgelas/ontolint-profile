import copy
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from rdflib import RDF, Dataset, Graph, URIRef
from rdflib.namespace import OWL

from ontolint_profile.provenance import (
    ManifestError,
    load_manifest,
    profile_named_graphs,
    reconcile_manifest,
    summarize_manifest,
)

from .conftest import EX

G1 = URIRef("https://example.test/g/1")
G2 = URIRef("https://example.test/g/2")
G3 = URIRef("https://example.test/g/3")
SOURCES = {str(G1): "alpha", str(G2): "beta"}


def ontology() -> Graph:
    g = Graph()
    g.add((EX.Person, RDF.type, OWL.Class))
    g.add((EX.Unused, RDF.type, OWL.Class))
    g.add((EX.name, RDF.type, OWL.DatatypeProperty))
    return g


def dataset() -> Dataset:
    ds = Dataset()
    ds.graph(G1).add((EX.a, RDF.type, EX.Person))
    ds.graph(G1).add((EX.a, EX.name, EX.n))
    ds.graph(G1).add((EX.a, EX.alphaOnly, EX.v))
    ds.graph(G1).add((EX.x, EX.name, EX.n2))  # untyped subject
    ds.graph(G2).add((EX.b, RDF.type, EX.BetaClass))
    ds.graph(G2).add((EX.b, EX.betaOnly, EX.v))
    ds.graph(G3).add((EX.c, RDF.type, EX.Person))
    ds.default_graph.add((EX.d, EX.name, EX.n3))
    return ds


def test_per_graph_and_source_attribution() -> None:
    result = profile_named_graphs(ontology(), dataset(), source_of=SOURCES)
    assert result["graph_count"] == 4
    graphs = result["graphs"]
    assert set(graphs) == {str(G1), str(G2), str(G3), "default"}
    assert graphs[str(G1)]["source"] == "alpha"
    assert graphs[str(G3)]["source"] == "unattributed"
    assert graphs["default"]["source"] == "unattributed"
    assert graphs[str(G1)]["triples"] == 4
    assert "terms" not in graphs[str(G1)]["profile"]
    assert result["sources"]["unattributed"]["graph_ids"] == ["default", str(G3)]


def test_sources_have_different_undeclared_terms() -> None:
    sources = profile_named_graphs(ontology(), dataset(), source_of=SOURCES)["sources"]
    assert sources["alpha"]["undeclared_predicate_count"] == 1
    assert sources["alpha"]["undeclared_class_count"] == 0
    assert sources["beta"]["undeclared_class_count"] == 1
    assert sources["beta"]["undeclared_predicate_count"] == 1
    assert sources["alpha"]["unused_class_count"] == 1
    assert sources["alpha"]["triples"] == 4
    assert sources["alpha"]["subjects"] == 2


def test_per_source_rate_differs_from_pooled() -> None:
    result = profile_named_graphs(ontology(), dataset(), source_of=SOURCES)
    rate = result["comparison"]["typed_entity_rate"]
    assert result["sources"]["alpha"]["typed_entity_rate"] == 0.5
    assert result["sources"]["beta"]["typed_entity_rate"] == 1.0
    assert rate["pooled"] == pytest.approx(3 / 5)
    assert rate["per_source"]["alpha"]["rate"] == 0.5
    assert rate["per_source"]["alpha"]["delta"] == pytest.approx(0.5 - 3 / 5)
    assert rate["per_source"]["beta"]["delta"] == pytest.approx(1 - 3 / 5)


def test_comparison_only_in_and_missing_from() -> None:
    comparison = profile_named_graphs(ontology(), dataset(), source_of=SOURCES)["comparison"]
    beta_class = comparison["classes"][str(EX.BetaClass)]
    assert beta_class["assertions"] == {"beta": 1}
    assert beta_class["only_in"] == ["beta"]
    assert beta_class["missing_from"] == ["alpha", "unattributed"]
    person = comparison["classes"][str(EX.Person)]
    assert person["assertions"] == {"alpha": 1, "unattributed": 1}
    assert person["only_in"] == []
    assert person["missing_from"] == ["beta"]
    name = comparison["predicates"][str(EX.name)]
    assert name["assertions"] == {"alpha": 2, "unattributed": 1}
    assert str(RDF.type) not in comparison["predicates"]


def test_rates_none_when_no_subjects() -> None:
    ds = Dataset()
    ds.graph(G1)  # an empty named graph
    result = profile_named_graphs(ontology(), ds, source_of=SOURCES)
    assert result["graph_count"] == 1
    assert result["sources"]["alpha"]["typed_entity_rate"] is None
    rate = result["comparison"]["typed_entity_rate"]
    assert rate["pooled"] is None
    assert rate["per_source"]["alpha"] == {"rate": None, "delta": None}


def test_empty_dataset() -> None:
    result = profile_named_graphs(ontology(), Dataset())
    assert result["graph_count"] == 0
    assert result["graphs"] == {}
    assert result["sources"] == {}
    assert result["comparison"]["classes"] == {}
    assert result["comparison"]["typed_entity_rate"]["pooled"] is None


def test_deterministic_unmutated_and_no_score() -> None:
    onto, ds = ontology(), dataset()
    onto_before, ds_before = set(onto), set(ds.quads())
    first = profile_named_graphs(onto, ds, source_of=SOURCES)
    second = profile_named_graphs(onto, ds, source_of=SOURCES)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert set(onto) == onto_before
    assert set(ds.quads()) == ds_before
    assert "score" not in json.dumps(first).lower()


def test_rdfs_reasoning_option_is_accepted() -> None:
    result = profile_named_graphs(ontology(), dataset(), source_of=SOURCES, reasoning="rdfs")
    assert result["graphs"][str(G1)]["profile"]["context"]["reasoning"] == "rdfs"


# ---- manifest ----


def source(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": "alpha",
        "records_read": 100,
        "records_accepted": 80,
        "records_rejected": 20,
        "records_partially_mapped": 10,
        "records_zero_triples": 5,
        "triples_generated": 400,
        "rejection_reasons": {"bad_date": 5, "missing_id": 5, "alpha": 10},
    }
    base.update(overrides)
    return base


def manifest(*sources: Mapping[str, Any], **top: Any) -> dict[str, Any]:
    return {"pipeline_version": "1.2", "mapping_version": "m3", "schema_version": "s1", "sources": list(sources), **top}


def test_summary_rates_and_reason_order() -> None:
    summary = summarize_manifest(manifest(source()))
    alpha = summary["sources"]["alpha"]
    assert alpha["acceptance_rate"] == 0.8
    assert alpha["rejection_rate"] == 0.2
    assert alpha["partial_mapping_rate"] == 0.1
    assert alpha["zero_triple_rate"] == 0.05
    assert alpha["triples_per_accepted_record"] == 5.0
    assert alpha["top_rejection_reasons"] == [
        {"reason": "alpha", "count": 10},
        {"reason": "bad_date", "count": 5},
        {"reason": "missing_id", "count": 5},
    ]
    assert summary["pipeline_version"] == "1.2"
    assert "score" not in json.dumps(summary).lower()


def test_missing_fields_stay_none_not_zero() -> None:
    summary = summarize_manifest(manifest({"name": "bare"}))
    bare = summary["sources"]["bare"]
    for key in (
        "records_read",
        "retries",
        "triples_generated",
        "acceptance_rate",
        "rejection_rate",
        "partial_mapping_rate",
        "zero_triple_rate",
        "triples_per_accepted_record",
        "latency_ms_p95",
    ):
        assert bare[key] is None, key
    assert bare["top_rejection_reasons"] == []
    assert summary["pooled"]["records_read"] is None
    assert summary["pooled"]["acceptance_rate"] is None


def test_zero_denominators_give_none() -> None:
    empty = {
        "records_read": 0,
        "records_accepted": 0,
        "records_rejected": 0,
        "records_partially_mapped": 0,
        "records_zero_triples": 0,
        "triples_generated": 0,
    }  # a source that read nothing produced nothing: the fixture's other counts would be impossible
    summary = summarize_manifest(manifest(source(**empty)))
    alpha = summary["sources"]["alpha"]
    assert alpha["acceptance_rate"] is None
    assert alpha["triples_per_accepted_record"] is None
    assert alpha["records_read"] == 0


def test_pooled_total() -> None:
    other = source(name="beta", records_read=100, records_accepted=100, records_rejected=0, triples_generated=100)
    del other["rejection_reasons"]["bad_date"]
    pooled = summarize_manifest(manifest(source(), other))["pooled"]
    assert pooled["records_read"] == 200
    assert pooled["acceptance_rate"] == 0.9
    assert pooled["triples_generated"] == 500
    assert pooled["top_rejection_reasons"][0] == {"reason": "alpha", "count": 20}


def test_pooled_none_if_any_source_missing_field() -> None:
    pooled = summarize_manifest(manifest(source(), {"name": "bare"}))["pooled"]
    assert pooled["records_read"] is None
    assert pooled["triples_generated"] is None


def test_unknown_keys_kept_under_extra() -> None:
    summary = summarize_manifest(manifest(source(custom=7), run_id="r1"))
    assert summary["sources"]["alpha"]["extra"] == {"custom": 7}
    assert summary["extra"] == {"run_id": "r1"}


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (source(records_read="100"), "records_read"),
        (source(records_read=True), "records_read"),
        (source(records_read=1.5), "records_read"),
        (source(retries=-1), "retries"),
        (source(latency_ms_p95=-0.1), "latency_ms_p95"),
        (source(name=""), "name"),
        (source(name=3), "name"),
        (source(rejection_reasons=[]), "rejection_reasons"),
        (source(rejection_reasons={"x": -1}), "rejection_reasons"),
        (source(rejection_reasons={"x": "1"}), "rejection_reasons"),
        (source(records_accepted=90, records_rejected=20), "records_accepted"),
    ],
)
def test_invalid_manifest_sources(bad: dict[str, Any], message: str) -> None:
    with pytest.raises(ManifestError, match=message):
        summarize_manifest(manifest(bad))


def test_invalid_manifest_shapes() -> None:
    with pytest.raises(ManifestError, match="sources"):
        summarize_manifest({"sources": "x"})
    with pytest.raises(ManifestError, match="sources"):
        summarize_manifest({})
    with pytest.raises(ManifestError, match="pipeline_version"):
        summarize_manifest(manifest(source(), pipeline_version=3))
    with pytest.raises(ManifestError, match="duplicate"):
        summarize_manifest(manifest(source(), source()))
    assert issubclass(ManifestError, ValueError)


def test_load_manifest(tmp_path: Path) -> None:
    path = tmp_path / "m.json"
    path.write_text(json.dumps(manifest(source())), encoding="utf-8")
    loaded = load_manifest(path)
    assert loaded["sources"][0]["records_read"] == 100
    assert summarize_manifest(loaded)["sources"]["alpha"]["acceptance_rate"] == 0.8
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ManifestError, match="JSON"):
        load_manifest(path)
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ManifestError, match="object"):
        load_manifest(path)


def test_summarize_does_not_mutate_input() -> None:
    raw = manifest(source(custom=1))
    before = copy.deepcopy(raw)
    first = summarize_manifest(raw)
    assert raw == before
    assert first == summarize_manifest(raw)


# ---- reconcile ----


def test_reconcile_match_mismatch_missing() -> None:
    profile = profile_named_graphs(ontology(), dataset(), source_of=SOURCES)
    summary = summarize_manifest(
        manifest(
            source(name="alpha", triples_generated=4),
            source(name="beta", triples_generated=5),
            {"name": "gamma"},
        )
    )
    result = reconcile_manifest(summary, profile)
    assert result["alpha"] == {
        "manifest_triples": 4,
        "observed_triples": 4,
        "delta": 0,
        "relation": "matches",
        "status": "observed_valid",
    }
    assert result["beta"]["delta"] == -3
    assert result["beta"]["relation"] == "delta_nonzero"
    assert result["beta"]["status"] == "observed_unknown"
    assert result["gamma"] == {
        "manifest_triples": None,
        "observed_triples": None,
        "delta": None,
        "relation": "unknown",
        "status": "observed_unknown",
    }
    assert result["unattributed"]["manifest_triples"] is None
    assert result["unattributed"]["observed_triples"] == 2
    assert result["unattributed"]["relation"] == "unknown"
    assert "observed_invalid" not in json.dumps(result)
