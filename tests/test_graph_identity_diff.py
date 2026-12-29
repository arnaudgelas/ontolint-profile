"""Which graph a per-graph profile describes, and whether its bytes changed, across two runs (#35).

A named graph has no digest of its own. Its container's digest can show that it is unchanged, never that it changed.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from rdflib import Dataset, Graph, URIRef

from ontolint_profile import ProfileOptions, profile_files
from ontolint_profile.diff import check_comparable, diff_profiles, regression_report
from ontolint_profile.provenance import profile_named_graphs

A, B = "https://g.test/A", "https://g.test/B"
PREFIX = "@prefix e: <https://e.test/> .\n"
TRIG = f"{PREFIX}<{A}> {{ e:a e:p <o> . }}\n<{B}> {{ e:b e:p e:o . }}\n"
MORE = TRIG + f"<{B}> {{ e:c e:p e:o . }}\n"


def _profile(tmp_path: Path, trig: str, name: str = "d.trig", **options: Any) -> dict[str, Any]:
    (tmp_path / "o.ttl").write_text(PREFIX, encoding="utf-8")
    (tmp_path / name).write_text(trig, encoding="utf-8")
    profile = profile_files(tmp_path / "o.ttl", tmp_path / name, options=ProfileOptions(**options))
    return json.loads(json.dumps(profile))  # diff reads saved JSON


def _graph(profile: dict[str, Any], graph_id: str = A) -> dict[str, Any]:
    return profile["provenance"]["graphs"][graph_id]["profile"]


def _missing(result: dict[str, Any]) -> list[str]:
    return [w for w in result["warnings"] if w.startswith("dataset digest")]


def _named(result: dict[str, Any]) -> list[str]:
    return [w for w in result["warnings"] if w.startswith("named graph identifiers differ")]


BOTH_MISSING = [
    "dataset digest missing in before: change cannot be attributed",
    "dataset digest missing in after: change cannot be attributed",
]


def test_a_graph_profile_refers_to_the_digest_of_its_container_and_keeps_its_own_null(tmp_path: Path) -> None:
    profile = _profile(tmp_path, TRIG)
    digest = "sha256:" + hashlib.sha256((tmp_path / "d.trig").read_bytes()).hexdigest()
    dataset = _graph(profile)["context"]["dataset"]
    assert (dataset["digest"], dataset["container_digest"]) == (None, digest)
    assert "container_digest" not in profile["context"]["dataset"]
    assert "container_digest" not in profile["context"]["ontology"]
    assert "container_digest" not in _graph(profile)["context"]["ontology"]


def test_the_same_graph_of_the_same_bytes_is_unchanged(tmp_path: Path) -> None:
    before = _graph(_profile(tmp_path, TRIG))
    after = _graph(_profile(tmp_path, TRIG))
    result = diff_profiles(before, after)
    assert result["attribution"]["dataset"] == "unchanged"
    assert not _missing(result)
    assert not _named(result)


def test_when_the_container_changed_nothing_is_claimed_about_a_graph(tmp_path: Path) -> None:
    # Only graph B changed, but the profile of graph A cannot know that.
    result = diff_profiles(_graph(_profile(tmp_path, TRIG)), _graph(_profile(tmp_path, MORE)))
    assert result["attribution"]["dataset"] == "unknown"
    assert _missing(result) == BOTH_MISSING
    assert not _named(result)


def test_two_graphs_of_the_same_bytes_are_warned_and_not_called_unchanged(tmp_path: Path) -> None:
    profile = _profile(tmp_path, TRIG)
    result = diff_profiles(_graph(profile, A), _graph(profile, B))
    assert result["comparable"] is True  # a warning, not a refusal
    assert _named(result) == [f"named graph identifiers differ: {A!r} vs {B!r}"]
    assert result["attribution"]["dataset"] == "unknown"
    assert _missing(result) == BOTH_MISSING


def test_the_same_bytes_read_against_another_base_are_not_called_unchanged(tmp_path: Path) -> None:
    before = _graph(_profile(tmp_path, TRIG, data_base_iri="https://one.test/"))
    after = _graph(_profile(tmp_path, TRIG, data_base_iri="https://two.test/"))
    result = diff_profiles(before, after)
    assert result["attribution"]["dataset"] == "unknown"
    assert _missing(result) == BOTH_MISSING


@pytest.mark.parametrize("key", ["container_digest", "identifier", "format", "base_iri"])
def test_each_condition_of_unchanged_is_needed(tmp_path: Path, key: str) -> None:
    before = _graph(_profile(tmp_path, TRIG))
    after = _graph(_profile(tmp_path, TRIG))
    after["context"]["dataset"][key] = "other"
    assert diff_profiles(before, after)["attribution"]["dataset"] == "unknown"
    del before["context"]["dataset"][key], after["context"]["dataset"][key]
    assert diff_profiles(before, after)["attribution"]["dataset"] == "unknown"


@pytest.mark.parametrize("old_side", ["before", "after", "both"])
def test_a_graph_profile_saved_without_the_reference_behaves_as_before(tmp_path: Path, old_side: str) -> None:
    pair = {side: _graph(_profile(tmp_path, TRIG)) for side in ("before", "after")}
    for side, profile in pair.items():
        if old_side in (side, "both"):
            del profile["context"]["dataset"]["container_digest"]
    result = diff_profiles(pair["before"], pair["after"])
    assert result["attribution"]["dataset"] == "unknown"
    assert _missing(result) == BOTH_MISSING


def test_a_blank_graph_name_is_new_on_every_parse_so_its_identity_is_not_claimed(tmp_path: Path) -> None:
    trig = f"{PREFIX}_:g {{ e:a e:p e:o . }}\n"
    pair = [next(iter(_profile(tmp_path, trig)["provenance"]["graphs"].values()))["profile"] for _ in range(2)]
    result = diff_profiles(*pair)
    assert result["attribution"]["dataset"] == "unknown"
    assert len(_named(result)) == 1


def test_whole_files_with_different_names_are_not_warned_about_identity(tmp_path: Path) -> None:
    # Dated snapshot names differ on every run; only the digest speaks for whole files.
    ttl = f"{PREFIX}e:a e:p e:o .\n"
    before = _profile(tmp_path, ttl, "data-2026-01.ttl")
    after = _profile(tmp_path, ttl, "data-2026-02.ttl")
    result = diff_profiles(before, after)
    assert result["warnings"] == []
    assert result["attribution"]["dataset"] == "unchanged"


@pytest.mark.parametrize(("first", "second"), [(A, B), (A, None)])
def test_two_live_profiles_of_different_named_graphs_are_warned(tmp_path: Path, first: str, second: str | None) -> None:
    profile = _profile(tmp_path, f"{PREFIX}e:a e:p e:o .\n", "d.ttl")
    pair = []
    for name in (first, second):
        context = {**profile["context"], "snapshot": {"named_graph": name}}
        pair.append({**profile, "context": context})
    assert check_comparable(*pair)["warnings"] == [f"named graph identifiers differ: {first!r} vs {name!r}"]
    assert check_comparable(pair[0], pair[0])["warnings"] == []


def test_a_series_that_switches_graph_says_so_on_that_pair(tmp_path: Path) -> None:
    profile = _profile(tmp_path, TRIG)
    report = regression_report([_graph(profile, A), _graph(profile, A), _graph(profile, B)])
    assert [bool(_named(pair)) for pair in report["pairs"]] == [False, True]


def test_only_a_per_graph_profile_is_called_unchanged_by_its_container(tmp_path: Path) -> None:
    # A caller can set InputInfo.container_digest on any profile; for a whole input it proves nothing.
    profile = _profile(tmp_path, f"{PREFIX}e:a e:p e:o .\n", "d.ttl")
    profile["context"]["dataset"].update(digest=None, container_digest="sha256:0")
    assert diff_profiles(profile, profile)["attribution"]["dataset"] == "unknown"


def test_a_graph_profile_and_a_whole_one_are_never_called_unchanged(tmp_path: Path) -> None:
    whole = _profile(tmp_path, f"<{A}> {{ <urn:a> <urn:p> <urn:b> }}")
    part = _graph(whole)
    whole["context"]["dataset"].update(digest=None, identifier=A, container_digest="sha256:x")
    part["context"]["dataset"]["container_digest"] = "sha256:x"
    assert diff_profiles(part, whole, force=True)["attribution"]["dataset"] != "unchanged"


def test_a_profile_with_its_own_digest_is_judged_by_that_digest(tmp_path: Path) -> None:
    before = _graph(_profile(tmp_path, f"<{A}> {{ <urn:a> <urn:p> <urn:b> }}"))
    after = json.loads(json.dumps(before))
    before["context"]["dataset"]["digest"], after["context"]["dataset"]["digest"] = "sha256:1", "sha256:2"
    assert diff_profiles(before, after)["attribution"]["dataset"] == "changed"


def test_a_graph_profile_carries_the_term_selection_so_that_gate_applies_to_it(tmp_path: Path) -> None:
    before = _graph(_profile(tmp_path, TRIG))
    after = _graph(_profile(tmp_path, TRIG, abstract_terms=frozenset({"https://e.test/C"})))
    refused = diff_profiles(before, after)
    assert refused["comparable"] is False
    assert refused["reasons"] == ["term_selection.abstract_terms differs: 1 added, 0 removed"]
    # The gate is about term eligibility; the bytes the graph was read from are still the same.
    assert diff_profiles(before, after, force=True)["attribution"]["dataset"] == "unchanged"


def test_an_unnamed_trix_graph_is_new_on_every_parse_so_it_is_not_called_unchanged(tmp_path: Path) -> None:
    trix = (
        '<TriX xmlns="http://www.w3.org/2004/03/trix/trix-1/"><graph><triple>'
        "<uri>urn:a</uri><uri>urn:p</uri><uri>urn:b</uri></triple></graph></TriX>"
    )
    pair = [_profile(tmp_path, trix, "d.trix")["provenance"]["graphs"] for _ in range(2)]
    first, second = (next(iter(graphs.values()))["profile"] for graphs in pair)
    result = diff_profiles(first, second)
    assert result["attribution"]["dataset"] == "unknown"
    assert len(_named(result)) == 1


def test_graphs_whose_names_are_spelled_alike_are_all_profiled_and_told_apart(tmp_path: Path) -> None:
    # TriX allows a blank graph id that spells a graph IRI. Keeping one of them, as the store ordered them, made the
    # same bytes give different numbers under one id, which diff would have called unchanged.
    def graph(name: str, *subjects: str) -> str:
        triples = "".join(f"<triple><uri>{s}</uri><uri>urn:p</uri><uri>urn:o</uri></triple>" for s in subjects)
        return f"<graph>{name}{triples}</graph>"

    trix = (
        '<TriX xmlns="http://www.w3.org/2004/03/trix/trix-1/">'
        + graph("<id>urn:g</id>", "urn:a")
        + graph("<uri>urn:g</uri>", "urn:b", "urn:c")
        + graph("<id>default</id>", "urn:d")
        + "</TriX>"
    )
    profile = _profile(tmp_path, trix, "d.trix")
    graphs = profile["provenance"]["graphs"]
    assert {key: entry["triples"] for key, entry in graphs.items()} == {"urn:g": 2, "_:urn:g": 1, "_:default": 1}
    assert profile["provenance"]["graph_count"] == 3
    result = diff_profiles(graphs["urn:g"]["profile"], graphs["_:urn:g"]["profile"])
    assert result["attribution"]["dataset"] == "unknown"
    assert len(_named(result)) == 1


def test_a_graph_called_default_does_not_replace_the_default_graph() -> None:
    data = Dataset()
    data.default_graph.add((URIRef("urn:a"), URIRef("urn:p"), URIRef("urn:o")))
    named = data.graph(URIRef("default"))
    named.add((URIRef("urn:b"), URIRef("urn:p"), URIRef("urn:o")))
    named.add((URIRef("urn:c"), URIRef("urn:p"), URIRef("urn:o")))
    graphs = profile_named_graphs(Graph(), data)["graphs"]
    assert {key: entry["triples"] for key, entry in graphs.items()} == {"default": 1, "<default>": 2}
