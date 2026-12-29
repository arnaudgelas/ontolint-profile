"""Core metrics: top-k, term paging, ProfileOptions precedence and global output invariants."""

import json
from typing import Any, cast

import pytest
from rdflib import RDF, BNode, Graph, Literal
from rdflib.namespace import OWL

from ontolint_profile import ProfileOptions, profile_population
from tests.conftest import EX, graph


def _fixture() -> tuple[Graph, Graph]:
    onto = graph(
        (EX.C0, RDF.type, OWL.Class),
        (EX.p0, RDF.type, OWL.ObjectProperty),
        (EX.unused, RDF.type, OWL.Class),
    )
    triples: list[tuple[Any, Any, Any]] = []
    # class counts: C0=3, C1=3, C2=2, C3=1  (tie C0/C1 -> term ascending)
    for cls, n in (("C0", 3), ("C1", 3), ("C2", 2), ("C3", 1)):
        triples += [(EX[f"{cls}_e{i}"], RDF.type, EX[cls]) for i in range(n)]
    # property counts: p0=1, p1=4, p2=4 (tie p1/p2)
    triples += [(EX.s, EX.p0, EX.o)]
    triples += [(EX[f"s{i}"], EX.p1, EX.o) for i in range(4)]
    triples += [(EX[f"s{i}"], EX.p2, Literal(i)) for i in range(4)]
    return onto, graph(*triples)


def _run(onto: Graph, data: Graph, **kwargs: Any) -> dict[str, Any]:
    return profile_population(onto, data, **kwargs).as_dict()


def _keys(items: list[dict[str, Any]]) -> list[tuple[str, int]]:
    return [(i["term"], i["assertion_count"]) for i in items]


# --- top terms ----------------------------------------------------------------------------


def test_top_terms_sort_by_count_desc_then_term_asc() -> None:
    onto, data = _fixture()
    top = _run(onto, data, options=ProfileOptions(top_k=3))["top_terms"]
    assert _keys(top["classes"]) == [(str(EX.C0), 3), (str(EX.C1), 3), (str(EX.C2), 2)]
    assert _keys(top["properties"]) == [(str(EX.p1), 4), (str(EX.p2), 4), (str(EX.p0), 1)]
    assert set(top["classes"][0]) == {"term", "assertion_count"}


def test_top_k_defaults_to_ten() -> None:
    onto = Graph()
    data = graph(*[(EX[f"e{i}"], RDF.type, EX[f"C{i:02d}"]) for i in range(12)])
    top = _run(onto, data)["top_terms"]["classes"]
    assert len(top) == 10
    assert [t["term"] for t in top] == [str(EX[f"C{i:02d}"]) for i in range(10)]


def test_top_terms_survive_omitting_the_term_inventory() -> None:
    onto, data = _fixture()
    full = _run(onto, data)
    slim = _run(onto, data, options=ProfileOptions(include_terms=False))
    assert not slim["terms"]
    assert slim["top_terms"] == full["top_terms"]
    assert slim["top_terms"]["classes"]


def test_top_terms_are_computed_from_the_full_inventory_when_paged() -> None:
    onto, data = _fixture()
    full = _run(onto, data)
    paged = _run(onto, data, options=ProfileOptions(terms_offset=100, terms_limit=1))
    assert paged["top_terms"] == full["top_terms"]


# --- paging -------------------------------------------------------------------------------


def test_unpaged_page_describes_the_whole_inventory() -> None:
    onto, data = _fixture()
    out = _run(onto, data)
    total = len(out["terms"])
    assert total > 0
    assert out["terms_page"] == {"total": total, "offset": 0, "limit": None, "returned": total}


def test_paging_slices_the_stable_ordering() -> None:
    onto, data = _fixture()
    full = _run(onto, data)["terms"]
    paged = _run(onto, data, options=ProfileOptions(terms_offset=2, terms_limit=3))
    assert list(paged["terms"]) == list(full[2:5])
    assert paged["terms_page"] == {"total": len(full), "offset": 2, "limit": 3, "returned": 3}


def test_offset_without_limit_returns_the_rest() -> None:
    onto, data = _fixture()
    full = _run(onto, data)["terms"]
    paged = _run(onto, data, options=ProfileOptions(terms_offset=4))
    assert list(paged["terms"]) == list(full[4:])
    assert paged["terms_page"]["returned"] == len(full) - 4


def test_limit_beyond_the_end_is_clamped_and_offset_beyond_the_end_is_empty() -> None:
    onto, data = _fixture()
    full = _run(onto, data)["terms"]
    clamped = _run(onto, data, options=ProfileOptions(terms_offset=len(full) - 1, terms_limit=50))
    assert clamped["terms_page"]["returned"] == 1
    beyond = _run(onto, data, options=ProfileOptions(terms_offset=len(full) + 5))
    assert not beyond["terms"]
    assert beyond["terms_page"]["returned"] == 0
    assert beyond["terms_page"]["total"] == len(full)


def test_zero_limit_returns_nothing_but_reports_the_total() -> None:
    onto, data = _fixture()
    out = _run(onto, data, options=ProfileOptions(terms_limit=0))
    assert not out["terms"]
    assert out["terms_page"]["returned"] == 0
    assert out["terms_page"]["total"] > 0


def test_pages_concatenate_to_the_full_inventory() -> None:
    onto, data = _fixture()
    full = _run(onto, data)["terms"]
    joined: list[dict[str, Any]] = []
    for offset in range(0, len(full), 3):
        joined += list(_run(onto, data, options=ProfileOptions(terms_offset=offset, terms_limit=3))["terms"])
    assert joined == list(full)


def test_omitted_terms_still_report_the_total_of_the_inventory() -> None:
    onto, data = _fixture()
    total = _run(onto, data)["terms_page"]["total"]
    slim = _run(onto, data, options=ProfileOptions(include_terms=False))["terms_page"]
    assert slim["total"] == total
    assert slim["returned"] == 0


def test_paging_never_changes_aggregates() -> None:
    onto, data = _fixture()
    full = _run(onto, data)
    paged = _run(onto, data, options=ProfileOptions(terms_offset=3, terms_limit=2))
    for key in (
        "graph",
        "adoption",
        "semantic",
        "context",
        "unused_classes",
        "unused_properties",
        "undeclared_classes",
        "undeclared_predicates",
        "observed_classes",
    ):
        assert paged[key] == full[key], key


@pytest.mark.parametrize(("offset", "limit"), [(-1, None), (0, -1), (-3, 2)])
def test_negative_paging_values_are_rejected(offset: int, limit: int | None) -> None:
    onto, data = _fixture()
    with pytest.raises(ValueError, match=r"."):
        profile_population(onto, data, options=ProfileOptions(terms_offset=offset, terms_limit=limit))


# --- options precedence -------------------------------------------------------------------


def test_options_take_precedence_over_legacy_keywords() -> None:
    onto = graph((EX.D, RDF.type, OWL.Class), (EX.D, OWL.deprecated, Literal(True)))
    data = graph((EX.a, RDF.type, EX.C))
    legacy = _run(onto, data, include_deprecated=True)
    assert list(legacy["unused_classes"]) == [str(EX.D)]
    overridden = _run(onto, data, include_deprecated=True, options=ProfileOptions(include_deprecated=False))
    assert not overridden["unused_classes"]
    upgraded = _run(onto, data, include_deprecated=False, options=ProfileOptions(include_deprecated=True))
    assert list(upgraded["unused_classes"]) == [str(EX.D)]


def test_options_include_terms_beats_the_legacy_keyword() -> None:
    onto, data = _fixture()
    assert not _run(onto, data, include_terms=True, options=ProfileOptions(include_terms=False))["terms"]
    assert _run(onto, data, include_terms=False, options=ProfileOptions(include_terms=True))["terms"]


def test_options_reasoning_beats_the_legacy_keyword() -> None:
    onto, data = _fixture()
    assert (
        _run(onto, data, reasoning="rdfs", options=ProfileOptions(reasoning="asserted"))["context"]["reasoning"]
        == "none"
    )
    out = _run(onto, data, reasoning="asserted", options=ProfileOptions(reasoning="rdfs"))
    assert out["context"]["reasoning"] == "rdfs"


def test_legacy_keywords_still_work_alone() -> None:
    onto, data = _fixture()
    assert not _run(onto, data, include_terms=False)["terms"]
    assert _run(onto, data, reasoning="rdfs")["context"]["reasoning"] == "rdfs"


def test_new_options_have_backward_compatible_defaults() -> None:
    options = ProfileOptions()
    assert options.abstract_terms == frozenset()
    assert options.top_k == 10
    assert options.terms_offset == 0
    assert options.terms_limit is None


# --- global invariants --------------------------------------------------------------------


def _walk_keys(value: Any) -> list[str]:
    if isinstance(value, dict):
        table = cast("dict[Any, Any]", value)
        return [str(k) for k in table] + [k for v in table.values() for k in _walk_keys(v)]
    if isinstance(value, list | tuple):
        return [k for v in cast("list[Any]", value) for k in _walk_keys(v)]
    return []


def test_output_never_contains_a_score_key() -> None:
    onto, data = _fixture()
    assert not [k for k in _walk_keys(_run(onto, data)) if "score" in k.lower()]


def test_output_is_json_serialisable_with_the_new_sections() -> None:
    onto, data = _fixture()
    out = _run(onto, data, reasoning="rdfs")
    for key in ("adoption", "top_terms", "terms_page"):
        assert key in out
    json.dumps(out, allow_nan=False)


def test_empty_inputs_produce_valid_json_with_no_zero_rates() -> None:
    out = _run(Graph(), Graph())
    json.dumps(out, allow_nan=False)
    assert not out["terms"]
    assert out["terms_page"] == {"total": 0, "offset": 0, "limit": None, "returned": 0}
    assert out["top_terms"] == {"classes": [], "properties": []}
    assert out["adoption"]["declared_class_entity_rate"] is None


def test_output_is_deterministic_regardless_of_insertion_order() -> None:
    onto, data = _fixture()
    reversed_data = Graph()
    for triple in sorted(data, reverse=True):
        reversed_data.add(triple)
    assert _run(onto, data) == _run(onto, reversed_data)
    assert _run(onto, data) == _run(onto, data)


def test_inputs_are_not_mutated_in_either_mode() -> None:
    onto, data = _fixture()
    data.add((BNode("b1"), EX.p1, EX.o))
    onto_before, data_before = set(onto), set(data)
    for mode in ("asserted", "rdfs"):
        _run(onto, data, reasoning=mode)
    assert set(onto) == onto_before
    assert set(data) == data_before


def test_top_terms_exclude_unobserved_terms() -> None:
    onto, data = _fixture()
    top = _run(onto, data, options=ProfileOptions(top_k=50))["top_terms"]
    assert str(EX.unused) not in [t["term"] for t in top["classes"]]
    assert all(t["assertion_count"] > 0 for t in top["classes"] + top["properties"])
    assert len(top["classes"]) == 4
