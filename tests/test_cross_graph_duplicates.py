"""A source's extra copies of a triple across its graphs are counted, so a manifest delta can be explained (#45).

The count says only what was read: rdflib keeps one copy of a triple per graph, so a statement repeated inside one
graph is not seen and is never counted.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from rdflib import Dataset

from ontolint_profile import ProfileOptions, profile_files
from ontolint_profile.provenance import profile_named_graphs, reconcile_manifest
from tests.conftest import EX, graph

# rdflib's own TriG and N-Quads parsers use deprecated Dataset attributes.
pytestmark = pytest.mark.filterwarnings("ignore:(Dataset|ConjunctiveGraph).*deprecated:DeprecationWarning")

PREFIX = f"@prefix e: <{EX}> .\n"
G1, G2, G3 = "https://g.test/1", "https://g.test/2", "https://g.test/3"
KEY = "cross_graph_duplicate_triple_count"


def _parse(text: str, fmt: str = "trig", **kwargs: Any) -> Dataset:
    data = Dataset(**kwargs)
    data.parse(data=PREFIX + text if fmt == "trig" else text, format=fmt)
    return data


def _sources(data: Dataset, **source_of: list[str]) -> dict[str, Any]:
    mapping = {g: name for name, graphs in source_of.items() for g in graphs}
    return profile_named_graphs(graph(), data, source_of=mapping)["sources"]


def test_a_triple_in_three_graphs_of_a_source_has_two_extra_copies() -> None:
    data = _parse(f"<{G1}> {{ e:a e:p e:o . e:b e:p e:o }} <{G2}> {{ e:a e:p e:o }} <{G3}> {{ e:a e:p e:o }}")
    source = _sources(data, s=[G1, G2, G3])["s"]
    assert (source["triples"], source[KEY]) == (2, 2)


def test_the_default_graph_is_one_of_the_graphs_of_its_source() -> None:
    for default_union in (False, True):
        data = _parse(f"e:a e:p e:o . <{G1}> {{ e:a e:p e:o . e:b e:p e:o }}", default_union=default_union)
        source = _sources(data, s=["default", G1])["s"]
        assert (source["triples"], source[KEY]) == (2, 1)


def test_a_statement_repeated_inside_one_graph_is_not_seen_so_it_is_not_counted() -> None:
    quad = f"<{EX.a}> <{EX.p}> <{EX.o}> <{G1}> .\n"
    source = _sources(_parse(quad * 3, "nquads"), s=[G1])["s"]
    assert (source["triples"], source[KEY]) == (1, 0)


def test_each_source_is_counted_alone() -> None:
    data = _parse(f"<{G1}> {{ e:a e:p e:o }} <{G2}> {{ e:a e:p e:o }}")
    sources = _sources(data, one=[G1], two=[G2])
    assert [sources[name][KEY] for name in ("one", "two")] == [0, 0]


def test_a_labelled_blank_node_is_one_node_across_graphs_and_an_anonymous_one_is_not() -> None:
    data = _parse(f"<{G1}> {{ _:n e:p e:o . [] e:q e:o }} <{G2}> {{ _:n e:p e:o . [] e:q e:o }}")
    source = _sources(data, s=[G1, G2])["s"]
    assert (source["triples"], source[KEY]) == (3, 1)


def test_two_spellings_of_one_value_are_two_triples(tmp_path: Path) -> None:
    xsd = "http://www.w3.org/2001/XMLSchema#integer"
    profile = _profile(tmp_path, f'<{G1}> {{ e:a e:p "1"^^<{xsd}> }} <{G2}> {{ e:a e:p "01"^^<{xsd}> }}', [])
    source = profile["provenance"]["sources"]["s"]
    assert (source["triples"], source[KEY]) == (2, 0)


def _profile(tmp_path: Path, trig: str, manifest: list[dict[str, Any]], **options: Any) -> dict[str, Any]:
    (tmp_path / "o.ttl").write_text(PREFIX, encoding="utf-8")
    (tmp_path / "d.trig").write_text(PREFIX + trig, encoding="utf-8")
    (tmp_path / "m.json").write_text(json.dumps({"sources": manifest}), encoding="utf-8")
    options.update(source_map={G1: "s", G2: "s"}, manifest_path=tmp_path / "m.json")
    return profile_files(tmp_path / "o.ttl", tmp_path / "d.trig", options=ProfileOptions(**options))


def test_the_count_explains_the_delta_of_a_pipeline_that_counts_every_write(tmp_path: Path) -> None:
    trig = f"<{G1}> {{ e:a e:p e:o . e:a e:q e:o }} <{G2}> {{ e:a e:p e:o . e:a e:q e:o . e:b e:p e:o }}"
    manifest = [{"name": "s", "triples_generated": 5}, {"name": "absent", "triples_generated": 1}]
    plain = _profile(tmp_path, trig, manifest)
    scoped = _profile(tmp_path, trig, manifest, excluded_predicates=frozenset({str(EX.q)}))

    row = plain["manifest"]["reconciliation"]["s"]
    assert row == {"manifest_triples": 5, "observed_triples": 3, "delta": -2, "relation": "delta_nonzero", KEY: 2}
    assert scoped["manifest"]["reconciliation"] == plain["manifest"]["reconciliation"]
    for profile in (plain, scoped):
        source = profile["provenance"]["sources"]["s"]
        read = sum(g["triples"] for g in profile["provenance"]["graphs"].values())
        assert source["triples"] + source["excluded_triple_count"] + source[KEY] == read
    # A source the manifest names but no graph belongs to was not observed: unknown, never zero.
    assert plain["manifest"]["reconciliation"]["absent"][KEY] is None


def test_a_source_the_manifest_does_not_name_still_says_its_count(tmp_path: Path) -> None:
    profile = _profile(tmp_path, f"<{G1}> {{ e:a e:p e:o }} <{G2}> {{ e:a e:p e:o }}", [])
    assert profile["manifest"]["reconciliation"]["s"][KEY] == 1


def test_a_provenance_section_without_the_count_reconciles_with_it_unknown() -> None:
    # reconcile_manifest is public and may be handed a saved, older provenance section.
    rows = reconcile_manifest({"sources": {"s": {"triples_generated": 1}}}, {"sources": {"s": {"triples": 1}}})
    assert (rows["s"]["relation"], rows["s"][KEY]) == ("matches", None)


def test_sources_with_different_triples_are_each_counted_against_their_own_union() -> None:
    other = ("https://e.test/g3", "https://e.test/g4")
    trig = f"<{G1}> {{ e:a e:p e:o }} <{G2}> {{ e:a e:p e:o }} " + " ".join(
        f"<{g}> {{ e:b e:p e:o . e:c e:p e:o }}" for g in other
    )
    sources = _sources(_parse(trig), one=[G1, G2], two=list(other))
    assert [sources[name][KEY] for name in ("one", "two")] == [1, 2]
