"""An IRI without a scheme from a store is resolved against the placeholder base, as in a file (#238)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from rdflib import Graph, URIRef

from ontolint_profile import PLACEHOLDER_BASE, ProfileOptions
from ontolint_profile.adapters import SnapshotDeclaration, SparqlAdapter
from ontolint_profile.pipeline import profile_snapshot, text_report
from tests.conftest import Fake


def _ontology(tmp_path: Path) -> Path:
    path = tmp_path / "o.ttl"
    path.write_text("", encoding="utf-8")
    return path


def test_such_iris_are_resolved_and_counted_as_in_a_file(
    fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    fake.state.relative_iri = True
    graph, _ = SparqlAdapter(endpoint=fake.url).fetch()
    assert not [term for triple in graph for term in triple if str(term).startswith("file:")]
    assert [o for o in graph.objects() if str(o).startswith(PLACEHOLDER_BASE)]
    profile = profile_snapshot(_ontology(tmp_path), SparqlAdapter(endpoint=fake.url))
    assert profile.graph["relative_iri_count"] == 1
    assert profile.context["dataset"]["base_iri"] == PLACEHOLDER_BASE
    assert profile.context["dataset"]["base_iri_supplied"] is False
    assert tmp_path.name not in str(profile.as_dict()["graph"]) + str(profile.as_dict()["context"]["dataset"])


def test_the_profile_does_not_depend_on_the_current_folder(
    fake: Fake, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake.state.relative_iri = True
    graphs: list[Graph] = []
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        monkeypatch.chdir(tmp_path / name)
        graphs.append(SparqlAdapter(endpoint=fake.url).fetch()[0])
    assert set(graphs[0]) == set(graphs[1])


def test_the_text_report_does_not_advise_an_option_that_has_no_effect_on_a_store(fake: Fake, tmp_path: Path) -> None:
    fake.state.relative_iri = True
    # the option is for the shapes file here, and is not claimed for the data
    options = ProfileOptions(data_base_iri="http://e.test/")
    text = text_report(profile_snapshot(_ontology(tmp_path), SparqlAdapter(endpoint=fake.url), options=options))
    (line,) = [line for line in text.splitlines() if line.startswith("relative IRIs")]
    assert line == f"relative IRIs: 1 (sent by the store without a scheme; resolved against {PLACEHOLDER_BASE})"


def test_a_store_without_such_iris_has_none(fake: Fake, tmp_path: Path) -> None:
    assert profile_snapshot(_ontology(tmp_path), SparqlAdapter(endpoint=fake.url)).graph["relative_iri_count"] == 0


class _Other:
    """An adapter that says nothing about a base."""

    def __init__(self, fake: Fake) -> None:
        self._inner = SparqlAdapter(endpoint=fake.url)

    def fetch(self) -> tuple[Graph, SnapshotDeclaration]:
        graph, declaration = self._inner.fetch()
        return graph.add(
            (URIRef(PLACEHOLDER_BASE + "x"), URIRef("http://e.test/p"), URIRef("http://e.test/o"))
        ), declaration


def test_for_an_adapter_that_does_not_name_its_base_the_count_is_unknown(fake: Fake, tmp_path: Path) -> None:
    profile = profile_snapshot(_ontology(tmp_path), _Other(fake))
    assert profile.graph["relative_iri_count"] is None
    assert profile.context["dataset"]["base_iri"] is None


def test_an_adapter_can_name_its_base(fake: Fake, tmp_path: Path) -> None:
    adapter: Any = _Other(fake)
    adapter.placeholder_base = PLACEHOLDER_BASE
    assert profile_snapshot(_ontology(tmp_path), adapter).graph["relative_iri_count"] == 1
