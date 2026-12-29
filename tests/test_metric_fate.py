"""Issues 2 and 53: the keys that carried no information are gone, and what replaces or outlives them is still there.

Each removal in the schema-3 changelog is pinned twice: the key is absent from every output the tool produces (the
rich samples of the metric catalog test), and the information it carried is still reachable somewhere.
"""

import copy
import random
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from rdflib import RDF, RDFS, Graph, Literal
from rdflib.namespace import OWL, XSD

from ontolint_profile import ProfileOptions, profile_population
from ontolint_profile.diff import _REQUIRED_EQUAL, check_comparable, diff_profiles
from ontolint_profile.domain_range import evaluate_domain_range
from ontolint_profile.pipeline import text_report
from ontolint_profile.reasoning import type_index
from tests.catalog_support import paths_by_output, rich_outputs, rich_profile
from tests.conftest import EX, FakeState, _make_handler, graph
from tests.test_diff import _term, make
from tests.test_metric_catalog import _matches, _rows

REMOVED = (
    "data_triples",
    "data_subjects",
    "data_predicates",
    "data_objects",
    "**.data_triples",
    "**.data_subjects",
    "**.data_predicates",
    "**.data_objects",
    "graph.asserted_triples",
    "**.graph.asserted_triples",
    "graph.untyped_entity_rate",
    "**.graph.untyped_entity_rate",
    "graph.isomorphic_subgraphs.**",
    "**.graph.isomorphic_subgraphs.**",
    "**.imports_followed",
    "**.blank_nodes_retained",
    "**.language_coverage_denominator",
    "semantic.reasoning_sensitivity.basis",
    "semantic.reasoning_sensitivity.*.unknown_asserted",
    "semantic.reasoning_sensitivity.*.unknown_rdfs",
    "attribution.interpretation",
    "churn.terms.jaccard",
    "manifest.reconciliation.*.status",
    "**.manifest.reconciliation.*.status",
    "**.provenance_retained",
)
KEPT = (
    "graph.triples",
    "graph.subjects",
    "graph.predicates",
    "graph.objects",
    "graph.untyped_subjects",
    "graph.typed_entity_rate",
    "graph.inferred_triples",
    "context.excluded_namespaces",
    "context.unresolved_imports.**",
    "context.named_graph_scope",
    "semantic.literals.string_like_count",
    "semantic.literals.language_coverage_rate",
    "semantic.reasoning_sensitivity.domain.unknown",
    "semantic.reasoning_sensitivity.range.unknown",
    "identity.links.broken_external_links.status",
    "ontology_triples",
)
KEPT_DIFF = (
    "churn.terms.churn_rate",
    "churn.terms.union",
    "churn.entity_churn.status",
    "churn.update_rate.status",
    "churn.deletion_rate.status",
    "churn.freshness.status",
    "churn.stale_data_rate.status",
    "attribution.inference_config",
)


@pytest.fixture(scope="module")
def observed(tmp_path_factory: pytest.TempPathFactory) -> dict[str, set[tuple[str, ...]]]:
    state = FakeState()
    state.triples = [(EX[f"s{i:02d}"], EX.p, EX[f"o{i:02d}"]) for i in range(10)]
    server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_port}/repositories/fate"
        return paths_by_output(rich_outputs(tmp_path_factory.mktemp("fate"), endpoint))
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _pattern(text: str) -> tuple[str, ...]:
    return tuple(text.split("."))


def test_no_output_carries_a_removed_key(observed: dict[str, set[tuple[str, ...]]]) -> None:
    found = sorted(
        f"{name}: {'.'.join(path)}"
        for name, paths in observed.items()
        for path in paths
        for removed in REMOVED
        if _matches(_pattern(removed), path)
    )
    assert not found, "\n".join(found[:20])


def test_the_sample_does_exercise_the_places_the_removed_keys_lived(observed: dict[str, set[tuple[str, ...]]]) -> None:
    """Guards the guard: a sample that never emitted a section would make the absence checks vacuous."""
    population = observed["population"]
    wanted = (
        "graph.triples",
        "provenance.graphs.*.profile.graph.triples",
        "provenance.graphs.*.profile.context.reasoning",
        "provenance.graphs.*.profile.context.named_graph_scope",
        "provenance.sources.*.triples",
        "provenance.graphs.*.profile.semantic.literals.string_like_count",
        "semantic.literals.by_property.*.string_like_count",
        "manifest.reconciliation.*.relation",
        "semantic.reasoning_sensitivity.domain.unknown",
    )
    for text in wanted:
        assert any(_matches(_pattern(text), path) for path in population), text
    assert any(_matches(_pattern("attribution.ontology"), path) for path in observed["diff"])


@pytest.mark.parametrize("key", KEPT)
def test_what_stays_is_still_emitted(observed: dict[str, set[tuple[str, ...]]], key: str) -> None:
    assert any(_matches(_pattern(key), path) for path in observed["population"]), key


@pytest.mark.parametrize("key", KEPT_DIFF)
def test_what_stays_in_the_diff_is_still_emitted(observed: dict[str, set[tuple[str, ...]]], key: str) -> None:
    assert any(_matches(_pattern(key), path) for path in observed["diff"]), key


def test_the_catalog_has_no_row_for_a_removed_key() -> None:
    rows = [row["path"] for row in _rows()]
    stale = [row for row in rows for removed in REMOVED if _matches(_pattern(removed), _pattern(row))]
    assert not stale, stale


def test_the_catalog_no_longer_lists_a_removed_key_as_kept() -> None:
    text = (Path(__file__).resolve().parent.parent / "docs" / "metric-catalog.md").read_text(encoding="utf-8")
    section = text.split("## Metrics with no direct decision", 1)[1].split("### Removed in schema 3", 1)[0]
    assert "broken_external_links" in section and "churn.*.status" in section
    for name in (
        "imports_followed",
        "blank_nodes_retained",
        "isomorphic_subgraphs",
        "data_subjects",
        "jaccard",
        "provenance_retained",
    ):
        assert name not in section, name


# -- the python object and the text report --------------------------------------------------------------------------


def _small() -> tuple[Graph, Graph]:
    ontology = graph((EX.C, RDF.type, OWL.Class), (EX.p, RDF.type, OWL.DatatypeProperty))
    data = graph((EX.a, RDF.type, EX.C), (EX.a, EX.p, Literal("x")), (EX.b, EX.q, EX.a))
    return ontology, data


def test_the_profile_object_has_no_data_counters_and_the_graph_block_has_the_numbers() -> None:
    profile = profile_population(*_small())
    assert not any(
        hasattr(profile, name) for name in ("data_triples", "data_subjects", "data_predicates", "data_objects")
    )
    assert profile.graph["triples"] == 3
    assert profile.graph["subjects"] == 2
    assert profile.graph["predicates"] == 2
    assert profile.graph["objects"] == 3


def test_the_text_report_keeps_its_four_size_lines_and_drops_the_constant(tmp_path: Path) -> None:
    report = text_report(profile_population(*_small()))
    for line in ("data triples: 3", "data subjects: 2", "data predicates: 2", "data objects: 3"):
        assert line in report.splitlines()
    assert "imports followed" not in report
    assert "unresolved imports: 0" in report


def test_the_text_report_counts_the_graph_after_exclusions() -> None:
    ontology, data = _small()
    profile = profile_population(ontology, data, options=ProfileOptions(excluded_predicates=frozenset({str(EX.p)})))
    lines = text_report(profile).splitlines()
    assert "data triples: 2" in lines
    assert profile.graph["triples"] == 2


# -- the duplicates were exact: no information left with them --------------------------------------------------------


def test_untyped_rate_is_recoverable_from_the_counts_that_stay() -> None:
    shape = profile_population(*_small()).graph
    assert shape["untyped_subjects"] / shape["subjects"] == pytest.approx(1 - shape["typed_entity_rate"])


def test_term_churn_overlap_is_recoverable_from_the_counts_that_stay() -> None:
    before = make(terms=[_term("A", "class", 1), _term("B", "class", 1)])
    after = make(terms=[_term("B", "class", 1), _term("C", "class", 1)])
    churn = diff_profiles(before, after)["churn"]["terms"]
    assert set(churn) == {"added", "removed", "union", "churn_rate"}
    assert churn["union"] - churn["added"] - churn["removed"] == 1  # terms in both
    assert 1 - churn["churn_rate"] == pytest.approx(1 / 3)


def test_the_language_denominator_is_string_like_count() -> None:
    data = graph(
        (EX.a, EX.p, Literal("x", lang="en")),
        (EX.a, EX.p, Literal("y")),
        (EX.a, EX.p, Literal("1", datatype=XSD.integer)),
    )
    literals = profile_population(Graph(), data).semantic["literals"]
    assert literals["string_like_count"] == 2
    assert literals["language_coverage_rate"] == pytest.approx(1 / 2)
    assert "language_coverage_denominator" not in literals
    assert all("language_coverage_denominator" not in p for p in literals["by_property"].values())


# -- the reasoning-sensitivity pair ------------------------------------------------------------------------------------


def _hierarchy_ontology() -> Graph:
    return graph(
        (EX.Employee, RDFS.subClassOf, EX.Person),
        (EX.p, RDFS.domain, EX.Person),
        (EX.p, RDFS.range, EX.Person),
        (EX.q, RDFS.domain, EX.Employee),
        (EX.q, RDFS.range, XSD.integer),
    )


def test_one_unknown_count_per_side_and_it_is_the_count_both_modes_give() -> None:
    data = graph(
        (EX.ghost, EX.p, EX.nobody),  # untyped on both sides: unknown for domain and range, in both modes
        (EX.emp, RDF.type, EX.Employee),
        (EX.emp, EX.p, EX.emp),  # compatible only once the hierarchy is applied
        (EX.emp, EX.q, Literal(1)),
    )
    result = profile_population(_hierarchy_ontology(), data).semantic["reasoning_sensitivity"]
    assert result["status"] == "evaluated"
    for side in ("domain", "range"):
        assert result[side]["unknown"] == 1
        assert set(result[side]) == {
            "incompatible_asserted",
            "incompatible_rdfs",
            "unknown",
            "resolved_by_subclass_reasoning",
            "resolved_share",
        }
    for mode in ("none", "rdfs"):
        # the figure is the same one the main profile reports, whichever mode was run
        main = profile_population(
            _hierarchy_ontology(), data, options=ProfileOptions(reasoning="rdfs" if mode == "rdfs" else "asserted")
        ).semantic["domain_range"]
        assert main["domain"]["unknown"] == result["domain"]["unknown"]
        assert main["range"]["unknown"] == result["range"]["unknown"]


def _random_case(rng: random.Random) -> tuple[Graph, Graph]:
    classes = [EX[f"C{i}"] for i in range(5)]
    props = [EX[f"p{i}"] for i in range(4)]
    nodes = [EX[f"n{i}"] for i in range(8)]
    ontology = Graph()
    for _ in range(rng.randint(0, 6)):
        ontology.add((rng.choice(classes), RDFS.subClassOf, rng.choice(classes)))
    for prop in props:
        for side in (RDFS.domain, RDFS.range):
            for _ in range(rng.randint(0, 2)):
                ontology.add((prop, side, rng.choice([*classes, XSD.string, RDFS.Resource, OWL.Thing])))
    data = Graph()
    for node in nodes:
        for _ in range(rng.randint(0, 2)):
            data.add((node, RDF.type, rng.choice(classes)))
    for _ in range(rng.randint(1, 25)):
        obj = rng.choice([*nodes, Literal("x"), Literal(3), Literal("z", lang="en")])
        data.add((rng.choice(nodes), rng.choice(props), obj))
    return ontology, data


def test_both_type_indexes_hold_the_same_subjects() -> None:
    """The invariant `unknown` relies on, stated directly: a subject is in the index in both modes or in neither."""
    ontology = _hierarchy_ontology()
    data = graph((EX.a, RDF.type, EX.Employee), (EX.b, RDF.type, EX.Person), (EX.c, EX.p, EX.a))
    asserted = type_index(ontology, data, mode="asserted")
    closed = type_index(ontology, data, mode="rdfs")
    assert set(asserted) == set(closed) == {EX.a, EX.b}
    assert asserted[EX.a] < closed[EX.a]


def test_unknown_never_depends_on_the_reasoning_mode() -> None:
    """The claim that justified dropping one of the pair: asserted and rdfs give the same unknown count, always.

    Reasoning adds classes only to nodes that already have a type, and a node is unknown exactly when it has none.
    """
    rng = random.Random(20260226)  # noqa: S311 - a fixed seed for a reproducible test, not security
    differing = 0
    for _ in range(400):
        ontology, data = _random_case(rng)
        results = [
            evaluate_domain_range(ontology, data, type_index(ontology, data, mode=mode))  # type: ignore[arg-type]
            for mode in ("asserted", "rdfs")
        ]
        for side in ("domain", "range"):
            assert results[0][side]["unknown"] == results[1][side]["unknown"]
            for prop, sides in results[0]["by_property"].items():
                assert sides[side]["unknown"] == results[1]["by_property"][prop][side]["unknown"]
        differing += results[0]["domain"]["incompatible"] != results[1]["domain"]["incompatible"]
    assert differing > 0  # the generator does produce cases where reasoning matters, so the equality is not vacuous


# -- diff --------------------------------------------------------------------------


def test_diff_has_no_import_handling_gate_and_ignores_a_stale_field() -> None:
    assert check_comparable(make(), make())["comparable"] is True
    stale = make(imports_followed=True)  # written by a build that still carried the constant
    assert check_comparable(make(), stale)["comparable"] is True
    assert check_comparable(stale, stale)["comparable"] is True
    result = diff_profiles(make(), stale)
    assert result["attribution"]["inference_config"] == "unchanged"


def test_diff_ignores_a_stale_provenance_flag_and_still_gates_on_the_scope_it_copied() -> None:
    stale = make(provenance_retained=False)  # written by a build that still carried the copy
    result = diff_profiles(make(), stale)
    assert result["comparable"] is True
    assert result["forced"] is False
    reasons = check_comparable(stale, make(named_graph_scope="named_graphs", provenance_retained=True))["reasons"]
    assert [r for r in reasons if "provenance_retained" in r] == []
    assert any(r.startswith("named_graph_scope differs") for r in reasons)


# How `diff` treats every key of `context`. A new key must be placed here, so that adding one (for example the
# outcome of a future import resolver) forces a decision about comparability instead of silently skipping it.
_GATED = {"reasoning", "input_inference", "data_status", "completeness", "named_graph_scope"} | {
    "lexical_validation",
    "excluded_namespaces",
    "excluded_predicates",
    "sample",
    "term_selection",
    "schema_version",
}
_ATTRIBUTED_OR_WARNED = {
    "ontology",
    "dataset",
    "source_system",
    "tenant",
    "pipeline_version",
    "time_window",
    "profiler_version",
    "distribution_limit",
}
_DESCRIPTIVE = {
    "observed_at",
    "snapshot",
    "materialization_evidence",
    "unresolved_imports",
}


def test_every_context_key_has_a_stated_place_in_the_comparability_decision() -> None:
    """`imports_followed` was dropped from the gate because it never varied. A resolver that follows imports must
    add a context field and gate on it: this test fails on any context key nobody classified."""
    context = profile_population(Graph(), Graph()).context
    classified = _GATED | _ATTRIBUTED_OR_WARNED | _DESCRIPTIVE
    assert set(context) == classified
    assert not (_GATED & _ATTRIBUTED_OR_WARNED or _GATED & _DESCRIPTIVE or _ATTRIBUTED_OR_WARNED & _DESCRIPTIVE)
    # Term selection has a separate gate for older profiles that did not record it.
    for key in _GATED - {"schema_version", "sample", "term_selection"}:
        assert key in _REQUIRED_EQUAL


def test_attribution_is_still_exactly_its_seven_fields() -> None:
    attribution = diff_profiles(make(), make())["attribution"]
    assert set(attribution) == {
        "ontology",
        "dataset",
        "source_system",
        "tenant",
        "mapper",
        "inference_config",
        "sample",
    }


@pytest.mark.parametrize("field", ["reasoning", "input_inference", "data_status"])
def test_inference_config_still_changes_with_what_remains_in_it(field: str) -> None:
    overrides: dict[str, Any] = {
        field: {"reasoning": "rdfs", "input_inference": "materialized", "data_status": "unknown"}[field]
    }
    result = diff_profiles(make(), make(**overrides), force=True)
    assert result["attribution"]["inference_config"] == "changed"


# -- manifest reconciliation --------------------------------------------------------------------------


def test_reconciliation_keeps_relation_which_says_more_than_the_dropped_status(tmp_path: Path) -> None:
    rows = rich_profile(tmp_path)["manifest"]["reconciliation"]
    assert rows
    for row in rows.values():
        assert set(row) == {
            "manifest_triples",
            "observed_triples",
            "delta",
            "relation",
            "cross_graph_duplicate_triple_count",
        }
        assert row["relation"] in {"matches", "delta_nonzero", "unknown"}


def test_a_profile_is_not_changed_by_a_second_run(tmp_path: Path) -> None:
    """Determinism survives the removals (the stability suite covers serialisations; this covers repetition)."""
    first = rich_profile(tmp_path)
    assert copy.deepcopy(first) == rich_profile(tmp_path)
