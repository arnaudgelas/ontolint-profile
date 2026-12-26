"""Per-graph, per-source and pooled profiles are computed with the options of the main profile (issue #64)."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from rdflib import Dataset, Graph, URIRef

from ontolint_profile import ProfileOptions, profile_files, provenance
from ontolint_profile.identity import IdentityConfig
from ontolint_profile.population import profile_population

EX = "https://example.test/"
G1, G2, G3 = EX + "g/1", EX + "g/2", EX + "g/3"
# G1 and G3 are one source, G2 another, and the default graph is unattributed.
SOURCES = {G1: "crm", G3: "crm", G2: "erp"}
PREFIXES = f"@prefix ex: <{EX}> .\n@prefix owl: <http://www.w3.org/2002/07/owl#> .\n"
ONTOLOGY = PREFIXES + (
    "ex:Person a owl:Class . ex:Order a owl:Class . ex:Retired a owl:Class ; owl:deprecated true .\n"
    "ex:name a owl:DatatypeProperty . ex:note a owl:DatatypeProperty .\n"
    "ex:fax a owl:DatatypeProperty ; owl:deprecated true .\n"
)
GRAPHS = {
    G1: 'ex:a a ex:Person ; ex:name "a" .',
    G2: 'ex:b a ex:Order ; ex:note "b" .',
    G3: 'ex:c a ex:Order ; ex:name "c" .',
    "default": 'ex:d ex:name "d" .',
}
TRIG = PREFIXES + "".join(
    f"{body}\n" if graph == "default" else f"<{graph}> {{ {body} }}\n" for graph, body in GRAPHS.items()
)
TERMS = {"Person", "Order", "Retired", "name", "note", "fax"}
DEPRECATED = {"Retired", "fax"}
# The declared terms each scope uses. "all" is the main profile.
USED = {
    "all": {"Person", "Order", "name", "note"},
    G1: {"Person", "name"},
    G2: {"Order", "note"},
    G3: {"Order", "name"},
    "default": {"name"},
}
USED_BY_SOURCE = {"crm": USED[G1] | USED[G3], "erp": USED[G2], "unattributed": USED["default"]}


def _write(tmp_path: Path, data: str = TRIG, name: str = "d.trig") -> tuple[Path, Path]:
    ontology, path = tmp_path / "o.ttl", tmp_path / name
    ontology.write_text(ONTOLOGY, encoding="utf-8")
    path.write_text(data, encoding="utf-8")
    return ontology, path


def _dataset() -> Dataset:
    data = Dataset()
    for graph, body in GRAPHS.items():
        target = data.default_graph if graph == "default" else data.graph(URIRef(graph))
        target.parse(data=PREFIXES + body, format="turtle")
    return data


def _unused(profile: dict[str, Any]) -> set[str]:
    return {term.removeprefix(EX) for key in ("unused_classes", "unused_properties") for term in profile[key]}


@pytest.mark.parametrize("include_deprecated", [False, True])
@pytest.mark.parametrize("abstract", [set[str](), {"Person"}, {"note"}, {"Order", "name", "Retired"}])
def test_term_selection_is_the_same_in_every_scope(
    tmp_path: Path, include_deprecated: bool, abstract: set[str]
) -> None:
    ontology, data = _write(tmp_path)
    options = ProfileOptions(
        source_map=SOURCES,
        include_deprecated=include_deprecated,
        abstract_terms=frozenset(EX + term for term in abstract),
    )
    profile = profile_files(ontology, data, options=options)
    result = profile["provenance"]
    eligible = TERMS - abstract - (set[str]() if include_deprecated else DEPRECATED)

    assert _unused(profile) == eligible - USED["all"]
    for graph in GRAPHS:
        assert _unused(result["graphs"][graph]["profile"]) == eligible - USED[graph], graph
    for source, used in USED_BY_SOURCE.items():
        summary = result["sources"][source]
        unused = eligible - used
        assert summary["unused_class_count"] == len({term for term in unused if term[0].isupper()}), source
        assert summary["unused_property_count"] == len({term for term in unused if term[0].islower()}), source


@pytest.mark.parametrize("top_k", [0, 1, 10])
def test_a_graph_profile_equals_the_profile_of_that_graph_alone(tmp_path: Path, top_k: int) -> None:
    options = ProfileOptions(include_deprecated=True, abstract_terms=frozenset({EX + "Person"}), top_k=top_k)
    graphs = profile_files(*_write(tmp_path), options=options)["provenance"]["graphs"]
    for index, (graph, body) in enumerate(GRAPHS.items()):
        alone = profile_files(*_write(tmp_path, PREFIXES + body, f"{index}.ttl"), options=options)
        for key in ("unused_classes", "unused_properties", "adoption", "top_terms"):
            assert graphs[graph]["profile"][key] == alone[key], (graph, key)
        assert all(len(terms) <= top_k for terms in graphs[graph]["profile"]["top_terms"].values())


# Every option is in exactly one of these. A new one fails the test below until it is put in one.
INHERITED = {
    "include_deprecated",
    "reasoning",
    "abstract_terms",
    "top_k",
    "distribution_limit",
    "data_base_iri",
    "ontology_base_iri",
    "source_system",
    "tenant",
    "pipeline_version",
    "dataset_version",
    "time_window",
    "input_inference",
    "excluded_namespaces",
    "excluded_predicates",
    "exact_lexical_forms",
}
RESET = {
    "include_terms": False,
    "terms_offset": 0,
    "terms_limit": None,
    "shapes_path": None,
    "manifest_path": None,
    "identity": None,
    "source_map": None,
}


def test_every_option_is_inherited_or_deliberately_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    window = (datetime(2026, 1, 1, tzinfo=UTC), None)
    options = ProfileOptions(
        include_deprecated=True,
        include_terms=True,
        reasoning="rdfs",
        shapes_path=Path("shapes.ttl"),
        manifest_path=Path("manifest.json"),
        source_map=SOURCES,
        abstract_terms=frozenset({EX + "Person"}),
        top_k=3,
        distribution_limit=4,
        terms_offset=1,
        terms_limit=2,
        data_base_iri=EX,
        ontology_base_iri=EX,
        identity=IdentityConfig(),
        source_system="s",
        tenant="t",
        pipeline_version="p",
        dataset_version="d",
        time_window=window,
        input_inference="materialized",
        excluded_namespaces=frozenset({EX + "ns/"}),
        excluded_predicates=frozenset({EX + "note"}),
        exact_lexical_forms=True,
    )
    names = {field.name for field in dataclasses.fields(ProfileOptions)}
    assert names == INHERITED | set(RESET)
    assert not INHERITED & set(RESET)
    defaults = ProfileOptions()
    # A value equal to the default would not show whether it was inherited.
    assert not [name for name in INHERITED if getattr(options, name) == getattr(defaults, name)]

    seen: list[ProfileOptions] = []

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["options"])
        return profile_population(*args, **kwargs)

    monkeypatch.setattr(provenance, "profile_population", spy)
    data = _dataset()
    result = provenance.profile_named_graphs(Graph(), data, options=options)

    assert len(seen) == len(GRAPHS) + len(USED_BY_SOURCE) + 1  # every graph, every source, the pooled graph
    for received in seen:
        for name in INHERITED:
            assert getattr(received, name) == getattr(options, name), name
        for name, value in RESET.items():
            assert getattr(received, name) == value, name
    # ``source_of`` was not given, so the options' source map attributes the graphs.
    assert set(result["sources"]) == set(USED_BY_SOURCE)


def test_options_exclusions_apply_to_every_statistic_of_a_direct_call() -> None:
    data = _dataset()
    options = ProfileOptions(source_map=SOURCES, excluded_predicates=frozenset({EX + "name"}))
    result = provenance.profile_named_graphs(Graph(), data, options=options)
    assert result["graphs"][G1]["triples"] == 2  # the graph's size, before exclusions
    assert result["graphs"][G1]["profile"]["graph"]["triples"] == 1
    assert result["sources"]["crm"]["triples"] == 2
    assert result["sources"]["crm"]["literals"]["literal_count"] == 0
    assert EX + "name" not in result["comparison"]["predicates"]
