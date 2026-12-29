"""Acceptance criteria 9 and 10, enforced: every emitted metric is documented, with a decision it informs.

docs/metric-catalog.md holds one table row per documented metric. A row's *path pattern* says which output keys it
covers: ``*`` is one key (a data name such as an IRI or a source), ``**`` is any number of keys, ``[]`` a list element.
"""

import re
import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.catalog_support import paths_by_output, rich_outputs
from tests.conftest import EX, FakeState, make_handler

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "docs" / "metric-catalog.md"
SOURCE = ROOT / "src" / "ontolint_profile"
COLUMNS = ("path", "always", "definition", "scope", "interpretation", "does_not_mean", "decision")
PLACEHOLDERS = {"", "-", "n/a", "na", "none", "tbd", "todo", "?", "..."}
MIN_TEXT = 15  # characters: long enough to say something, short enough not to force padding
# Who a row's decision is addressed to. A new role is added here on purpose, not by accident.
ACTORS = (
    "Analyst",
    "Data steward",
    "Mapper owner",
    "Ontology owner",
    "Ontology owner or data steward",
    "Operator",
    "Pipeline owner",
    "Platform owner",
    "Release engineer",
    "Release engineer or CI owner",
    "Reviewer",
    "Shapes owner",
)
NO_DECISION = "None directly"
_RATE_NAME = re.compile(r"(^|_)(rate|ratio|share)(_|$)")
_DOTTED = re.compile(r"[a-z_0-9]+(\.([a-z_0-9]+|\*\*|\*|\[\]))+")
_SNAKE = re.compile(r"[a-z][a-z0-9]*(_[a-z0-9]+)+")
_FIELD = re.compile(r"[a-z_][a-z0-9_]*")

# A trailing ``**`` also covers any key added below it later. Two guards:
#
# * a row that only repeats another block (a named graph's profile, a per-property or per-source copy, a diff inside a
#   series) is an *alias*: every key under it must have a row of its own where the block is defined;
# * every other trailing ``**`` row lists here the field names it covers today. A new or removed field fails the test,
#   so its row is read again. Keys that are data (IRIs, sources) are not field names and are not listed.
# alias row -> (data keys between the row's fixed prefix and the repeated keys, where those keys are defined)
ALIASES: dict[str, tuple[int, str]] = {
    "pairs.[].**": (0, ""),
    "provenance.graphs.*.profile.**": (0, ""),
    "provenance.sources.*.domain_range.**": (0, "semantic.domain_range"),
    "semantic.domain_range.by_property.*.**": (0, "semantic.domain_range"),
    "semantic.literals.by_property.**": (1, "semantic.literals"),
}
COVERED_FIELDS: dict[str, str] = {
    "context.sample.**": "limit method",
    "context.term_selection.**": "abstract_terms include_deprecated",
    "context.snapshot.pagination.**": "method page_size pages_fetched",
    "context.snapshot.sampling.**": "limit method",
    "context.time_window.**": "end start",
    "graph.out_degree.**": "count max mean median min p95 p99",
    "graph.in_degree.**": "count max mean median min p95 p99",
    "graph.connected_components.size_distribution.**": "count max mean median min p95 p99",
    "terms_page.**": "limit offset returned total",
    "top_terms.classes.**": "assertion_count term",
    "top_terms.properties.**": "assertion_count term",
    "terms.[].source_assertion_counts.**": "crm registry",
    "terms.[].values_per_subject.**": "count max mean median min p95 p99",
    "terms.[].object_namespaces.**": "count namespace",
    "graph.degree_by_class.**": "class classes count in_degree max mean median min other out_degree p95 p99 "
    "truncated untyped",
    "graph.degree_by_class.other.**": "count in_degree max mean median min out_degree p95 p99",
    "graph.degree_by_class.untyped.**": "count in_degree max mean median min out_degree p95 p99",
    "graph.edge_signatures.signatures.[].**": "count predicate source_class source_kind target_class target_datatype "
    "target_kind",
    "graph.predicates_per_entity.all.**": "count max mean median min p95 p99",
    "graph.predicates_per_entity.classes.**": "class count max mean median min p95 p99 predicates",
    "graph.predicates_per_entity.untyped.**": "count max mean median min p95 p99",
    "graph.predicates_per_entity.other.**": "count max mean median min p95 p99",
    "graph.class_property_coverage.classes.**": "class entities_total",
    "graph.class_property_coverage.pairs.**": "class declared entities_total entities_with property rate",
    "terms.[].subject_types.**": "class classes count other truncated untyped",
    "terms.[].object_types.**": "class classes count literal other truncated untyped",
    "terms.[].inverse.**": "inverse_assertion_count inverse_of reciprocal_count reciprocal_rate",
    "adoption.*.never_observed.**": "count terms truncated",
    "semantic.domain_range.violations.**": "object predicate side subject",
    "semantic.domain_range.import_caveat.**": "effect unresolved_imports",
    "semantic.literals.invalid_lexical_form_samples.**": "datatype lexical property subject",
    "semantic.literals.literal_length.**": "count max mean median min p95 p99",
    "semantic.literals.numeric_range.samples.**": "datatype lexical property subject",
    "semantic.literals.normalization_collisions.samples.**": "forms normalized",
    "semantic.literals.datatype_mixing.**": "datatypes mixed_datatypes",
    "semantic.hierarchy.graph.classes_per_entity.**": "count max mean median min p95 p99",
    "semantic.hierarchy.disjointness.sample.**": "classes entity",
    "shapes.graph.skipped_constraints.**": "construct shape",
    "shapes.violations.**": "component focus_node message path severity shape",
    "identity.links.external_authorities.**": "authority count",
    "identity.links.broken_external_links.**": "reason status",
    "identity.namespace_migration.samples.**": "iris local_name",
    "identity.blank_nodes.in_degree.**": "count max mean median min p95 p99",
    "identity.blank_nodes.per_entity.**": "count max mean median min p95 p99",
    "identity.functional_conflicts.samples.**": "property subject values",
    "identity.duplicate_identifiers.samples.**": "entities property value",
    "identity.fingerprint_duplicates.samples.**": "entities fingerprint",
    "provenance.datatype_by_source.**": "crm registry",
    "provenance.datatype_disagreement_by_source.**": "crm property registry sources",
    "provenance.comparison.*.*.assertions.**": "crm registry",
    "manifest.summary.**.top_rejection_reasons.**": "count reason",
    "growth.graph.**": "after before delta objects predicates relative subjects triples typed_subjects",
    "growth.classes.[].metrics.assertion_count.**": "after before delta relative",
    "growth.classes.[].metrics.distinct_entity_count.**": "after before delta relative",
    "growth.properties.[].metrics.assertion_count.**": "after before delta relative",
    "growth.properties.[].metrics.distinct_subject_count.**": "after before delta relative",
    "growth.properties.[].metrics.distinct_object_count.**": "after before delta relative",
    "terms.new_terms.**": "reason status",
    "terms.became_unused.**": "reason status",
    "terms.became_used.**": "reason status",
    "terms.adoption_velocity.**": "eligible_declared_after observed_declared_after "
    "observed_declared_before reason status value",
    "drift.datatypes.**": "added after before changed counts delta removed status",
    "drift.languages.**": "changed reason status",
    "drift.domain_range.*.violation_rate.**": "after before delta",
    "drift.domain_range.*.compatible_rate.**": "after before delta",
    "drift.domain_range.*.unknown_rate.**": "after before delta",
    "drift.literals.invalid_lexical_form_rate.**": "after before delta",
    "drift.literals.declared_range_conformance.conformance_rate.**": "after before delta",
    "drift.literals.declared_range_conformance.omission_rate.**": "after before delta",
    "drift.typed_entity_rate.**": "after before delta",
    "drift.sources.triple_share.**": "after before crm delta registry",
    "drift.sources.undeclared_class_count.**": "after before crm delta registry",
    "drift.sources.domain_violation_rate.**": "after before crm delta registry",
    "semantic.hierarchy.multi_typing_rate.**": "after before delta",
    "semantic.hierarchy.generic_type_rate.**": "after before delta",
    "semantic.hierarchy.hierarchy_coverage_rate.**": "after before delta",
    "semantic.hierarchy.leaf_typed_entity_rate.**": "after before delta",
    "semantic.disjointness.co_occurrence_rate.**": "after before delta",
    "non_comparable_pairs.**": "after_index before_index reasons",
    "terms_became_unused.**": "reason status",
    "terms_reappeared.**": "reason status",
}  # fmt: skip


# Values the code composes at run time, so no literal in the source spells them.
COMPOSED_VALUES = frozenset({"asserted_and_inferred", "materialized_and_inferred", "unknown_and_inferred"})


def _cells_text(row: dict[str, str]) -> str:
    return " ".join(row[column] for column in ("definition", "interpretation", "does_not_mean", "decision"))


def _normalized(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def _split(path: str) -> tuple[str, ...]:
    return tuple(path.split("."))


def _is_part_of(reference: tuple[str, ...], pattern: tuple[str, ...]) -> bool:
    """Whether a dotted reference names consecutive keys of a row's path pattern."""
    wild = {"*", "**"}
    return any(
        all(a in wild or b in wild or a == b for a, b in zip(reference, pattern[i:], strict=False))
        for i in range(len(pattern) - len(reference) + 1)
    )


def _covered_fields(pattern: tuple[str, ...], path: tuple[str, ...]) -> set[str]:
    """Field names under the trailing ``**`` of ``pattern`` on ``path`` (empty when it does not match)."""
    head = pattern[:-1]
    for cut in range(len(path) + 1):
        if path_matches(head, path[:cut]):
            return {key for key in path[cut:] if _FIELD.fullmatch(key)}
    return set()


def catalog_rows() -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for line in CATALOG.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| `"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        assert len(cells) == len(COLUMNS), f"catalog row has {len(cells)} cells, expected {len(COLUMNS)}: {line[:80]}"
        row: dict[str, str] = dict(zip(COLUMNS, cells, strict=True))  # type: ignore[arg-type]
        row["path"] = row["path"].strip("`")
        rows.append(row)
    return rows


def path_matches(pattern: tuple[str, ...], path: tuple[str, ...]) -> bool:
    if not pattern:
        return not path
    head, rest = pattern[0], pattern[1:]
    if head == "**":
        return any(path_matches(rest, path[i:]) for i in range(len(path) + 1))
    return bool(path) and head in {"*", path[0]} and path_matches(rest, path[1:])


@pytest.fixture(scope="module")
def observed(tmp_path_factory: pytest.TempPathFactory) -> dict[str, set[tuple[str, ...]]]:
    state = FakeState()
    state.triples = [(EX[f"s{i:02d}"], EX.p, EX[f"o{i:02d}"]) for i in range(10)]
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_port}/repositories/catalog"
        return paths_by_output(rich_outputs(tmp_path_factory.mktemp("catalog"), endpoint))
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.fixture(scope="module")
def rows() -> Iterator[list[dict[str, str]]]:
    yield catalog_rows()


def test_the_catalog_exists_and_has_rows(rows: list[dict[str, str]]) -> None:
    assert len(rows) >= 40


def test_every_row_has_every_field_filled_in_with_real_text(rows: list[dict[str, str]]) -> None:
    problems = [
        f"{row['path']}: {column} is {row[column]!r}"
        for row in rows
        for column in ("definition", "scope", "interpretation", "does_not_mean", "decision")
        if row[column].strip().lower() in PLACEHOLDERS or len(row[column]) < (5 if column == "scope" else MIN_TEXT)
    ]
    assert not problems, "\n".join(problems[:20])


def test_always_column_is_a_yes_or_no(rows: list[dict[str, str]]) -> None:
    assert {row["always"] for row in rows} <= {"yes", "no"}


def test_patterns_are_unique(rows: list[dict[str, str]]) -> None:
    patterns = [row["path"] for row in rows]
    assert len(patterns) == len(set(patterns))


def test_a_decision_is_not_a_restatement_of_the_interpretation(rows: list[dict[str, str]]) -> None:
    same = [row["path"] for row in rows if row["decision"].lower() == row["interpretation"].lower()]
    assert not same


def test_every_emitted_metric_is_documented(
    rows: list[dict[str, str]], observed: dict[str, set[tuple[str, ...]]]
) -> None:
    patterns = [tuple(row["path"].split(".")) for row in rows]
    undocumented = sorted(
        f"{name}: {'.'.join(path)}"
        for name, paths in observed.items()
        for path in paths
        if not any(path_matches(pattern, path) for pattern in patterns)
    )
    assert not undocumented, f"{len(undocumented)} emitted keys have no catalog row, for example:\n" + "\n".join(
        undocumented[:25]
    )


def test_no_row_documents_something_that_is_never_emitted(
    rows: list[dict[str, str]], observed: dict[str, set[tuple[str, ...]]]
) -> None:
    every = {path for paths in observed.values() for path in paths}
    stale = [row["path"] for row in rows if not any(path_matches(_split(row["path"]), path) for path in every)]
    assert not stale, f"rows that match nothing the tool emitted: {stale}"


def test_a_rate_row_names_its_denominator_and_its_empty_case(rows: list[dict[str, str]]) -> None:
    problems = [
        row["path"]
        for row in rows
        if _RATE_NAME.search(_split(row["path"])[-1])
        and not ("/" in row["definition"] and "`null`" in row["definition"])
    ]
    assert not problems, f"a rate's definition needs a '/' and says when it is `null`: {problems}"


def test_no_cell_of_a_row_repeats_another(rows: list[dict[str, str]]) -> None:
    columns = ("interpretation", "does_not_mean", "decision")
    problems = [row["path"] for row in rows if len({_normalized(row[c]) for c in columns}) < len(columns)]
    assert not problems, f"interpretation, does-not-mean and decision must each say something: {problems}"


def test_definitions_are_not_copied_between_rows(rows: list[dict[str, str]]) -> None:
    seen: dict[str, list[str]] = {}
    for row in rows:
        seen.setdefault(_normalized(row["definition"]), []).append(row["path"])
    copied = [paths for paths in seen.values() if len(paths) > 1]
    assert not copied, f"rows with the same definition: {copied}"


def test_a_decision_names_who_decides_or_says_there_is_none(rows: list[dict[str, str]]) -> None:
    prefixes = tuple(f"{actor}: " for actor in ACTORS) + (NO_DECISION,)
    problems = [f"{row['path']}: {row['decision'][:60]}" for row in rows if not row["decision"].startswith(prefixes)]
    assert not problems, "\n".join(problems)


def test_rows_without_a_decision_are_listed_in_their_section(rows: list[dict[str, str]]) -> None:
    section = CATALOG.read_text(encoding="utf-8").split("## Metrics with no direct decision")[1].split("\n##")[0]
    listed = [
        path
        for line in section.splitlines()
        if line.startswith("- ")
        for path in re.findall(r"`([^`]+)`", line.split(": ")[0])
    ]
    without = {row["path"] for row in rows if row["decision"].startswith(NO_DECISION)}
    assert len(listed) == len(set(listed))
    assert set(listed) == without


def test_every_key_or_option_a_row_names_exists(rows: list[dict[str, str]]) -> None:
    patterns = [_split(row["path"]) for row in rows]
    source = "\n".join(path.read_text(encoding="utf-8") for path in sorted(SOURCE.rglob("*.py")))
    words = set(re.findall(r"\w+", source)) | COMPOSED_VALUES | {key for pattern in patterns for key in pattern}
    missing: list[str] = []
    for row in rows:
        for token in re.findall(r"`([^`]+)`", _cells_text(row)):
            if token.startswith("--"):
                found = f'"{token.split()[0]}"' in source
            elif _DOTTED.fullmatch(token):
                found = any(_is_part_of(_split(token), pattern) for pattern in patterns)
            elif _SNAKE.fullmatch(token):
                found = token in words
            else:
                continue
            if not found:
                missing.append(f"{row['path']}: `{token}`")
    assert not missing, "\n".join(missing)


def test_keys_under_an_alias_row_are_documented_where_they_are_defined(
    rows: list[dict[str, str]], observed: dict[str, set[tuple[str, ...]]]
) -> None:
    every = {path for paths in observed.values() for path in paths}
    assert set(ALIASES) <= {row["path"] for row in rows}
    for alias, (data_keys, target) in ALIASES.items():
        head = _split(alias)[:-1]
        others = [_split(row["path"]) for row in rows if row["path"] != alias]
        prefix = _split(target) if target else ()
        skip = len(head) + data_keys
        inner = {
            path: (*prefix, *path[skip:])
            for path in every
            if len(path) > skip and path_matches(head, path[: len(head)])
        }
        assert inner, f"{alias} covers nothing"
        # A key of the copy that differs from the original has a row under the copy's own path.
        undocumented = sorted(
            ".".join(path)
            for path, original in inner.items()
            if not any(path_matches(o, path) or path_matches(o, original) for o in others)
        )
        assert not undocumented, f"keys under {alias} with no row of their own: {undocumented[:20]}"


def test_a_new_field_under_a_wildcard_row_forces_a_review(
    rows: list[dict[str, str]], observed: dict[str, set[tuple[str, ...]]]
) -> None:
    every = {path for paths in observed.values() for path in paths}
    actual: dict[str, str] = {}
    for row in rows:
        pattern = _split(row["path"])
        if pattern[-1] != "**" or row["path"] in ALIASES:
            continue
        fields = set[str]().union(*(_covered_fields(pattern, path) for path in every))
        if fields:
            actual[row["path"]] = " ".join(sorted(fields))
    assert actual == COVERED_FIELDS, "read the changed rows again, then update COVERED_FIELDS"


def test_the_matcher_semantics() -> None:
    assert path_matches(("a", "*", "c"), ("a", "https://x.test/y", "c"))
    assert not path_matches(("a", "*", "c"), ("a", "c"))
    assert path_matches(("a", "**"), ("a",))
    assert path_matches(("a", "**"), ("a", "b", "c"))
    assert path_matches(("**", "mean"), ("x", "y", "mean"))
    assert not path_matches(("a", "b"), ("a", "b", "c"))
    assert path_matches(("a", "[]", "b"), ("a", "[]", "b"))


def test_the_source_of_truth_documents_its_own_format() -> None:
    text = CATALOG.read_text(encoding="utf-8")
    for needle in ("`**`", "`*`", "`[]`", "Decision"):
        assert needle in text
