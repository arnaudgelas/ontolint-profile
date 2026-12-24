"""Per-source domain/range, literals, datatype drift and manifest mapping coverage (contract phase A)."""

import copy
import json
from typing import Any

import pytest
from rdflib import RDF, RDFS, XSD, Dataset, Graph, Literal, URIRef
from rdflib.namespace import OWL

from ontolint_profile.provenance import profile_named_graphs, summarize_manifest

from .conftest import EX

G1 = URIRef("https://example.test/g/1")
G2 = URIRef("https://example.test/g/2")
G3 = URIRef("https://example.test/g/3")
SOURCES = {str(G1): "alpha", str(G2): "beta"}
INTEGER = str(XSD.integer)
STRING = str(XSD.string)
RATE_KEYS = {"applicable", "compatible", "incompatible", "unknown", "violation_rate", "unknown_rate", "compatible_rate"}


def ontology() -> Graph:
    g = Graph()
    for cls in (EX.Person, EX.Student, EX.BetaClass):
        g.add((cls, RDF.type, OWL.Class))
    g.add((EX.Student, RDFS.subClassOf, EX.Person))
    g.add((EX.name, RDF.type, OWL.DatatypeProperty))
    g.add((EX.name, RDFS.domain, EX.Person))
    g.add((EX.age, RDF.type, OWL.DatatypeProperty))
    return g


def dataset() -> Dataset:
    ds = Dataset()
    alpha = ds.graph(G1)
    alpha.add((EX.a, RDF.type, EX.Person))
    alpha.add((EX.a, EX.name, Literal("Al")))
    alpha.add((EX.n, EX.name, Literal("N")))  # untyped subject: domain unknown
    alpha.add((EX.a, EX.age, Literal("3", datatype=XSD.integer)))
    alpha.add((EX.a, EX.age, Literal("x", datatype=XSD.integer)))  # invalid lexical form
    beta = ds.graph(G2)
    beta.add((EX.b, RDF.type, EX.BetaClass))
    beta.add((EX.b, EX.name, Literal("Bo")))  # domain violation
    beta.add((EX.b, EX.age, Literal("5")))
    other = ds.graph(G3)  # unattributed
    other.add((EX.c, RDF.type, EX.Student))
    other.add((EX.c, EX.name, Literal("C")))
    return ds


def profile(**kwargs: Any) -> dict[str, Any]:
    return profile_named_graphs(ontology(), dataset(), source_of=SOURCES, **kwargs)


# ---------------------------------------------------------- domain / range


def test_source_domain_range_keys_and_counts() -> None:
    sources = profile()["sources"]
    domain = sources["alpha"]["domain_range"]["domain"]
    assert set(domain) >= RATE_KEYS
    assert (domain["applicable"], domain["compatible"], domain["incompatible"], domain["unknown"]) == (2, 1, 0, 1)
    assert domain["violation_rate"] == 0.0
    assert domain["unknown_rate"] == pytest.approx(0.5)
    assert domain["compatible_rate"] == pytest.approx(0.5)


def test_domain_range_is_per_source_not_pooled() -> None:
    sources = profile()["sources"]
    beta = sources["beta"]["domain_range"]["domain"]
    assert (beta["applicable"], beta["incompatible"], beta["violation_rate"]) == (1, 1, 1.0)
    # pooled data would have 3 name triples; no source may see them all
    assert sources["alpha"]["domain_range"]["domain"]["applicable"] == 2
    assert sources["unattributed"]["domain_range"]["domain"]["applicable"] == 1


def test_range_rates_none_when_no_applicable_triples() -> None:
    rng = profile()["sources"]["alpha"]["domain_range"]["range"]
    assert rng["applicable"] == 0
    assert rng["violation_rate"] is None
    assert rng["unknown_rate"] is None
    assert rng["compatible_rate"] is None


def test_domain_range_honours_reasoning_mode() -> None:
    asserted = profile(reasoning="asserted")["sources"]["unattributed"]["domain_range"]["domain"]
    rdfs = profile(reasoning="rdfs")["sources"]["unattributed"]["domain_range"]["domain"]
    assert asserted["incompatible"] == 1
    assert rdfs["incompatible"] == 0
    assert rdfs["compatible"] == 1


# ---------------------------------------------------------------- literals


def test_source_literals_summary() -> None:
    sources = profile()["sources"]
    alpha = sources["alpha"]["literals"]
    assert set(alpha) == {"literal_count", "invalid_lexical_form_count", "invalid_lexical_form_rate"}
    assert alpha["literal_count"] == 4
    assert alpha["invalid_lexical_form_count"] == 1
    assert alpha["invalid_lexical_form_rate"] == pytest.approx(0.25)
    assert sources["beta"]["literals"] == {
        "literal_count": 2,
        "invalid_lexical_form_count": 0,
        "invalid_lexical_form_rate": 0.0,
    }


def test_source_without_literals_has_none_rate() -> None:
    ds = Dataset()
    ds.graph(G1).add((EX.a, RDF.type, EX.Person))
    alpha = profile_named_graphs(ontology(), ds, source_of=SOURCES)["sources"]["alpha"]
    assert alpha["literals"] == {"literal_count": 0, "invalid_lexical_form_count": 0, "invalid_lexical_form_rate": None}


def test_zero_triple_source_is_all_none_never_zero_rates() -> None:
    ds = Dataset()
    ds.graph(G1)  # empty named graph still forms source alpha
    ds.graph(G2).add((EX.b, EX.age, Literal("5")))
    result = profile_named_graphs(ontology(), ds, source_of=SOURCES)
    alpha = result["sources"]["alpha"]
    assert alpha["triples"] == 0
    for side in ("domain", "range"):
        side_metrics = alpha["domain_range"][side]
        assert side_metrics["applicable"] == 0
        assert side_metrics["violation_rate"] is None
        assert side_metrics["unknown_rate"] is None
        assert side_metrics["compatible_rate"] is None
    assert alpha["literals"]["literal_count"] == 0
    assert alpha["literals"]["invalid_lexical_form_rate"] is None
    assert all("alpha" not in by_source for by_source in result["datatype_by_source"].values())


# ------------------------------------------------------ datatype by source


def test_datatype_by_source_counts_and_unattributed() -> None:
    by_source = profile()["datatype_by_source"]
    assert by_source[str(EX.age)] == {"alpha": {INTEGER: 2}, "beta": {STRING: 1}}
    assert by_source[str(EX.name)] == {
        "alpha": {STRING: 2},
        "beta": {STRING: 1},
        "unattributed": {STRING: 1},
    }
    assert str(RDF.type) not in by_source


def test_language_tagged_literals_use_langstring() -> None:
    ds = Dataset()
    ds.graph(G1).add((EX.a, EX.name, Literal("hi", lang="en")))
    by_source = profile_named_graphs(ontology(), ds, source_of=SOURCES)["datatype_by_source"]
    assert by_source[str(EX.name)] == {"alpha": {str(RDF.langString): 1}}


def test_datatype_drift_between_sources() -> None:
    drift = profile()["datatype_disagreement_by_source"]
    assert drift == [{"property": str(EX.age), "sources": {"alpha": [INTEGER], "beta": [STRING]}}]


def test_same_dominant_datatype_is_not_drift_even_with_minority_types() -> None:
    ds = Dataset()
    ds.graph(G1).add((EX.a, EX.age, Literal("1", datatype=XSD.integer)))
    ds.graph(G1).add((EX.b, EX.age, Literal("2", datatype=XSD.integer)))
    ds.graph(G1).add((EX.c, EX.age, Literal("odd")))
    ds.graph(G2).add((EX.d, EX.age, Literal("4", datatype=XSD.integer)))
    result = profile_named_graphs(ontology(), ds, source_of=SOURCES)
    assert result["datatype_disagreement_by_source"] == []


def test_dominant_tie_is_broken_by_datatype_iri() -> None:
    ds = Dataset()
    for source_graph in (G1, G2):
        ds.graph(source_graph).add((EX.a, EX.age, Literal("1", datatype=XSD.integer)))
        ds.graph(source_graph).add((EX.b, EX.age, Literal("s")))
    # both tie 1-1 -> both dominant == xsd:integer (asc IRI) -> no drift
    assert profile_named_graphs(ontology(), ds, source_of=SOURCES)["datatype_disagreement_by_source"] == []
    # beta becomes string-dominant -> drift; alpha still lists its sorted datatypes
    ds.graph(G2).add((EX.c, EX.age, Literal("t")))
    drift = profile_named_graphs(ontology(), ds, source_of=SOURCES)["datatype_disagreement_by_source"]
    assert drift == [{"property": str(EX.age), "sources": {"alpha": [INTEGER, STRING], "beta": [INTEGER, STRING]}}]


def test_source_lacking_property_is_not_flagged() -> None:
    ds = Dataset()
    ds.graph(G1).add((EX.a, EX.age, Literal("1", datatype=XSD.integer)))
    ds.graph(G2).add((EX.b, EX.name, Literal("x")))
    result = profile_named_graphs(ontology(), ds, source_of=SOURCES)
    assert result["datatype_by_source"][str(EX.age)] == {"alpha": {INTEGER: 1}}
    assert result["datatype_disagreement_by_source"] == []


def test_drift_entries_sorted_by_property() -> None:
    ds = Dataset()
    for prop in (EX.zeta, EX.beta, EX.mid):
        ds.graph(G1).add((EX.a, prop, Literal("1", datatype=XSD.integer)))
        ds.graph(G2).add((EX.b, prop, Literal("s")))
    drift = profile_named_graphs(ontology(), ds, source_of=SOURCES)["datatype_disagreement_by_source"]
    props = [d["property"] for d in drift]
    assert props == sorted(props)
    assert len(props) == 3


def test_empty_dataset_new_keys() -> None:
    result = profile_named_graphs(ontology(), Dataset())
    assert result["datatype_by_source"] == {}
    assert result["datatype_disagreement_by_source"] == []


def test_existing_keys_unchanged() -> None:
    result = profile()
    assert {"graph_count", "graphs", "sources", "comparison"} <= set(result)
    alpha = result["sources"]["alpha"]
    assert alpha["triples"] == 5
    assert alpha["graph_ids"] == [str(G1)]
    assert {"typed_entity_rate", "undeclared_class_count", "unused_class_count"} <= set(alpha)


def test_rollup_deterministic_unmutated_json_no_score() -> None:
    onto, ds = ontology(), dataset()
    onto_before, ds_before = set(onto), set(ds.quads())
    first = profile_named_graphs(onto, ds, source_of=SOURCES)
    second = profile_named_graphs(onto, ds, source_of=SOURCES)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert list(first["datatype_by_source"]) == sorted(first["datatype_by_source"])
    assert set(onto) == onto_before
    assert set(ds.quads()) == ds_before
    assert "score" not in json.dumps(first).lower()


# ------------------------------------------------------- manifest coverage


def entry(name: str = "alpha", **overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"name": name, "records_read": 100, "records_accepted": 90, "records_zero_triples": 10}
    base.update(overrides)
    return base


def test_mapping_coverage_rate_per_source_and_pooled() -> None:
    manifest = {
        "sources": [entry("alpha"), entry("beta", records_read=50, records_accepted=50, records_zero_triples=0)]
    }
    summary = summarize_manifest(manifest)
    assert summary["sources"]["alpha"]["mapping_coverage_rate"] == pytest.approx(0.8)
    assert summary["sources"]["beta"]["mapping_coverage_rate"] == pytest.approx(1.0)
    assert summary["pooled"]["mapping_coverage_rate"] == pytest.approx((80 + 50) / 150)


@pytest.mark.parametrize("missing", ["records_read", "records_accepted", "records_zero_triples"])
def test_mapping_coverage_none_when_field_missing(missing: str) -> None:
    raw = entry()
    del raw[missing]
    summary = summarize_manifest({"sources": [raw, entry("beta")]})
    assert summary["sources"]["alpha"]["mapping_coverage_rate"] is None
    assert summary["sources"]["beta"]["mapping_coverage_rate"] == pytest.approx(0.8)
    assert summary["pooled"]["mapping_coverage_rate"] is None  # pooled None if any source lacks the fields


def test_mapping_coverage_none_when_nothing_read_never_zero() -> None:
    summary = summarize_manifest(
        {"sources": [entry(records_read=0, records_accepted=0, records_zero_triples=0)]},
    )
    assert summary["sources"]["alpha"]["mapping_coverage_rate"] is None
    assert summary["pooled"]["mapping_coverage_rate"] is None


def test_mapping_coverage_no_sources_and_existing_keys() -> None:
    assert summarize_manifest({"sources": []})["pooled"]["mapping_coverage_rate"] is None
    manifest = {"sources": [entry()]}
    snapshot = copy.deepcopy(manifest)
    summary = summarize_manifest(manifest)
    assert manifest == snapshot
    assert summary["sources"]["alpha"]["acceptance_rate"] == pytest.approx(0.9)
    assert summary["sources"]["alpha"]["zero_triple_rate"] == pytest.approx(0.1)
    assert json.dumps(summary, sort_keys=True) == json.dumps(summarize_manifest(manifest), sort_keys=True)
    assert "score" not in json.dumps(summary).lower()
