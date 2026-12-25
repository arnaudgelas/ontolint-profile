"""Acceptance criteria 9 and 10, enforced: every emitted metric is documented, with a decision it informs.

docs/metric-catalog.md holds one table row per documented metric. A row's *path pattern* says which output keys it
covers: ``*`` is one key (a data name such as an IRI or a source), ``**`` is any number of keys, ``[]`` a list element.
"""

import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.catalog_support import paths_by_output, rich_outputs
from tests.conftest import EX, FakeState, _make_handler

CATALOG = Path(__file__).resolve().parent.parent / "docs" / "metric-catalog.md"
COLUMNS = ("path", "always", "definition", "scope", "interpretation", "does_not_mean", "decision")
PLACEHOLDERS = {"", "-", "n/a", "na", "none", "tbd", "todo", "?", "..."}
MIN_TEXT = 15  # characters: long enough to say something, short enough not to force padding


def _rows() -> list[dict[str, str]]:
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


def _matches(pattern: tuple[str, ...], path: tuple[str, ...]) -> bool:
    if not pattern:
        return not path
    head, rest = pattern[0], pattern[1:]
    if head == "**":
        return any(_matches(rest, path[i:]) for i in range(len(path) + 1))
    return bool(path) and head in {"*", path[0]} and _matches(rest, path[1:])


@pytest.fixture(scope="module")
def observed(tmp_path_factory: pytest.TempPathFactory) -> dict[str, set[tuple[str, ...]]]:
    state = FakeState()
    state.triples = [(EX[f"s{i:02d}"], EX.p, EX[f"o{i:02d}"]) for i in range(10)]
    server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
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
    yield _rows()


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
        if not any(_matches(pattern, path) for pattern in patterns)
    )
    assert not undocumented, f"{len(undocumented)} emitted keys have no catalog row, for example:\n" + "\n".join(
        undocumented[:25]
    )


def test_no_row_documents_something_that_is_never_emitted(
    rows: list[dict[str, str]], observed: dict[str, set[tuple[str, ...]]]
) -> None:
    every = {path for paths in observed.values() for path in paths}
    stale = [
        row["path"]
        for row in rows
        if row["always"] == "yes" and not any(_matches(tuple(row["path"].split(".")), path) for path in every)
    ]
    assert not stale, f"rows marked 'always' that match nothing the tool emitted: {stale}"


def test_the_matcher_semantics() -> None:
    assert _matches(("a", "*", "c"), ("a", "https://x.test/y", "c"))
    assert not _matches(("a", "*", "c"), ("a", "c"))
    assert _matches(("a", "**"), ("a",))
    assert _matches(("a", "**"), ("a", "b", "c"))
    assert _matches(("**", "mean"), ("x", "y", "mean"))
    assert not _matches(("a", "b"), ("a", "b", "c"))
    assert _matches(("a", "[]", "b"), ("a", "[]", "b"))


def test_the_source_of_truth_documents_its_own_format() -> None:
    text = CATALOG.read_text(encoding="utf-8")
    for needle in ("`**`", "`*`", "`[]`", "Decision"):
        assert needle in text
