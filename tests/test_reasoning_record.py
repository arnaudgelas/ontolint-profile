"""``context.reasoning`` is the one record of the reasoning regime; ``semantic.mode`` repeated it (#61)."""

from typing import Any

import pytest
from rdflib import RDF, Dataset, Graph, Namespace, URIRef

from ontolint_profile import profile_population
from ontolint_profile.diff import diff_profiles
from ontolint_profile.population import Mode
from ontolint_profile.provenance import profile_named_graphs

PREFIXES = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> . @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> . "
    "@prefix e: <https://e.test/> . "
)
ONTOLOGY = PREFIXES + "e:Agent a owl:Class . e:Person a owl:Class ; rdfs:subClassOf e:Agent ."
E = Namespace("https://e.test/")

# the library's mode name -> the value context.reasoning records
MODES: list[tuple[Mode, str]] = [("asserted", "none"), ("rdfs", "rdfs")]


def _ontology() -> Graph:
    return Graph().parse(data=ONTOLOGY, format="turtle")


def _profile(mode: Mode) -> dict[str, Any]:
    data = Graph().parse(data=PREFIXES + "e:a a e:Person .", format="turtle")
    return profile_population(_ontology(), data, reasoning=mode).as_dict()


@pytest.mark.parametrize(("mode", "recorded"), MODES)
def test_the_regime_is_recorded_once_in_the_context(mode: Mode, recorded: str) -> None:
    profile = _profile(mode)
    assert profile["context"]["reasoning"] == recorded
    assert "mode" not in profile["semantic"]


@pytest.mark.parametrize(("mode", "recorded"), MODES)
def test_each_named_graph_profile_records_the_regime_in_its_context(mode: Mode, recorded: str) -> None:
    data = Dataset()
    data.graph(URIRef("https://g.test/a")).add((E.a, RDF.type, E.Person))
    data.graph(URIRef("https://g.test/b")).add((E.b, RDF.type, E.Agent))
    graphs = profile_named_graphs(_ontology(), data, reasoning=mode)["graphs"]
    assert len(graphs) == 2
    for entry in graphs.values():
        assert entry["profile"]["context"]["reasoning"] == recorded
        assert "mode" not in entry["profile"]["semantic"]


def test_a_forced_diff_across_regimes_still_names_both() -> None:
    before, after = _profile("asserted"), _profile("rdfs")
    refused = diff_profiles(before, after)
    assert refused["comparable"] is False
    assert "reasoning differs: 'none' vs 'rdfs'" in refused["reasons"]
    forced = diff_profiles(before, after, force=True)
    assert "reasoning differs: 'none' vs 'rdfs'" in forced["reasons"]
    assert forced["attribution"]["inference_config"] == "changed"
    assert set(forced["semantic"]) == {"hierarchy", "disjointness"}


def test_a_schema_3_profile_that_still_holds_semantic_mode_can_be_forced() -> None:
    old = _profile("asserted")
    old["context"]["schema_version"] = "3"
    old["semantic"]["mode"] = "asserted"
    new = _profile("asserted")
    assert diff_profiles(old, new)["comparable"] is False
    forced = diff_profiles(old, new, force=True)
    assert forced["forced"] is True
    assert "mode" not in forced["semantic"]
    assert forced["semantic"]["hierarchy"]["multi_typing_rate"]["delta"] == 0.0
