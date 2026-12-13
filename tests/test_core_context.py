"""Core metrics: observation context fields (versions, source, tenant, window, retention)."""

from datetime import UTC, datetime
from typing import Any

from rdflib import RDF, Graph, Literal
from rdflib.namespace import OWL

from ontolint_profile import InputInfo, ObservationContext, profile_population
from tests.conftest import EX, graph

ONTO_NODE = EX["onto"]


def _ctx(ontology: Graph | None = None, context: ObservationContext | None = None) -> dict[str, Any]:
    profile = profile_population(ontology or Graph(), graph((EX.a, RDF.type, EX.C)), context=context)
    return profile.as_dict()["context"]


def test_nothing_is_invented_when_the_caller_supplies_nothing() -> None:
    ctx = _ctx()
    assert ctx["ontology"]["version"] is None
    assert ctx["dataset"]["version"] is None
    assert ctx["source_system"] is None
    assert ctx["tenant"] is None
    assert ctx["pipeline_version"] is None
    assert ctx["time_window"] is None


def test_retention_flags_default_to_the_honest_values() -> None:
    ctx = _ctx()
    assert ctx["blank_nodes_retained"] is True
    assert ctx["provenance_retained"] is False
    assert ctx["excluded_namespaces"] == []


def test_provenance_is_retained_only_for_named_graph_scope() -> None:
    named = _ctx(context=ObservationContext(named_graph_scope="named_graphs"))
    single = _ctx(context=ObservationContext(named_graph_scope="single_graph"))
    assert named["provenance_retained"] is True
    assert single["provenance_retained"] is False


def test_caller_supplied_identity_fields_are_reported_verbatim() -> None:
    ctx = _ctx(
        context=ObservationContext(
            dataset=InputInfo(identifier="d.ttl", version="2026-03"),
            source_system="crm",
            tenant="acme",
            pipeline_version="p-1.4",
        )
    )
    assert ctx["dataset"]["version"] == "2026-03"
    assert ctx["dataset"]["identifier"] == "d.ttl"
    assert ctx["source_system"] == "crm"
    assert ctx["tenant"] == "acme"
    assert ctx["pipeline_version"] == "p-1.4"


def test_time_window_is_serialised_as_iso_strings() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    end = datetime(2026, 2, 1, 12, 30, tzinfo=UTC)
    ctx = _ctx(context=ObservationContext(time_window=(start, end)))
    assert ctx["time_window"] == {"start": start.isoformat(), "end": end.isoformat()}


def test_open_ended_time_window_keeps_the_missing_bound_as_none() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    ctx = _ctx(context=ObservationContext(time_window=(start, None)))
    assert ctx["time_window"] == {"start": start.isoformat(), "end": None}


def test_named_graph_count_is_carried_into_the_graph_section() -> None:
    profile = profile_population(Graph(), graph((EX.a, EX.p, EX.b)), context=ObservationContext(named_graph_count=3))
    assert profile.as_dict()["graph"]["named_graph_count"] == 3
    default = profile_population(Graph(), graph((EX.a, EX.p, EX.b))).as_dict()
    assert default["graph"]["named_graph_count"] == 1


def test_ontology_version_prefers_version_iri() -> None:
    onto = graph(
        (ONTO_NODE, RDF.type, OWL.Ontology),
        (ONTO_NODE, OWL.versionIRI, EX["onto/1.2"]),
        (ONTO_NODE, OWL.versionInfo, Literal("v-info")),
    )
    assert _ctx(onto)["ontology"]["version"] == str(EX["onto/1.2"])


def test_ontology_version_falls_back_to_version_info() -> None:
    onto = graph((ONTO_NODE, RDF.type, OWL.Ontology), (ONTO_NODE, OWL.versionInfo, Literal("1.2.3")))
    assert _ctx(onto)["ontology"]["version"] == "1.2.3"


def test_ontology_without_version_reports_none() -> None:
    onto = graph((ONTO_NODE, RDF.type, OWL.Ontology))
    assert _ctx(onto)["ontology"]["version"] is None


def test_ambiguous_ontology_version_is_deterministic_whatever_the_insertion_order() -> None:
    triples = [(ONTO_NODE, RDF.type, OWL.Ontology)] + [(ONTO_NODE, OWL.versionIRI, EX[f"v{i}"]) for i in (3, 1, 2)]
    forward = _ctx(graph(*triples))["ontology"]["version"]
    backward = _ctx(graph(*reversed(triples)))["ontology"]["version"]
    assert forward == backward
    assert forward in {str(EX["v1"]), str(EX["v2"]), str(EX["v3"])}


def test_caller_supplied_ontology_version_wins_over_the_graph() -> None:
    onto = graph((ONTO_NODE, RDF.type, OWL.Ontology), (ONTO_NODE, OWL.versionInfo, Literal("graph")))
    ctx = _ctx(onto, ObservationContext(ontology=InputInfo(version="caller")))
    assert ctx["ontology"]["version"] == "caller"


def test_several_version_iris_resolve_to_the_smallest_string() -> None:
    onto = graph(
        (ONTO_NODE, RDF.type, OWL.Ontology),
        (ONTO_NODE, OWL.versionIRI, EX["v2"]),
        (ONTO_NODE, OWL.versionIRI, EX["v1"]),
    )
    assert _ctx(onto)["ontology"]["version"] == str(EX["v1"])


def test_explicitly_empty_time_window_is_reported_as_none() -> None:
    assert _ctx(context=ObservationContext(time_window=(None, None)))["time_window"] is None
