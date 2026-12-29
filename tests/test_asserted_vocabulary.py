"""The word "asserted" means declared free of inferences, or names the reasoning mode. Present in the input is "input".

The input may already hold materialized triples, so a count of what is in it must not be called asserted. The
decision, and the names that stay, are recorded in the "Words: input, asserted, inferred" section of
docs/metric-catalog.md.
"""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

from tests.catalog_support import rich_profile
from tests.test_metric_catalog import path_matches as matches

CATALOG = Path(__file__).resolve().parent.parent / "docs" / "metric-catalog.md"

# The two rows that define the declaration under which the input does hold only asserted triples.
_DECLARATION_ROWS = {"context.input_inference", "context.data_status"}
# The reasoning mode's name: `asserted` in code form, or "asserted mode".
_MODE_NAME = re.compile(r"`asserted`|\basserted[- ]mode\b", re.IGNORECASE)
_WORD = re.compile(r"\basserted\b", re.IGNORECASE)


def _rows() -> list[tuple[str, list[str]]]:
    rows: list[tuple[str, list[str]]] = []
    for line in CATALOG.read_text(encoding="utf-8").splitlines():
        if line.startswith("| `"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            rows.append((cells[0].strip("`"), cells))
    return rows


def flatten_values(value: Any, prefix: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], Any]]:
    """Each leaf of a profile with its key path; a list element is ``[]`` and an empty container is a leaf."""
    if isinstance(value, dict) and value:
        for key, child in cast("dict[Any, Any]", value).items():
            yield from flatten_values(child, (*prefix, str(key)))
    elif isinstance(value, list) and value:
        for child in cast("list[Any]", value):
            yield from flatten_values(child, (*prefix, "[]"))
    else:
        yield prefix, value


def test_no_scope_cell_says_asserted() -> None:
    assert [path for path, cells in _rows() if _WORD.search(cells[3])] == []


def test_rows_say_asserted_only_for_the_declaration_or_the_mode_name() -> None:
    offenders = [
        path
        for path, cells in _rows()
        if path not in _DECLARATION_ROWS and _WORD.search(_MODE_NAME.sub("", " | ".join(cells)))
    ]
    assert offenders == []


def test_values_scoped_to_the_input_do_not_change_with_the_reasoning_mode(tmp_path: Path) -> None:
    """The claim a scope such as *Data, input* makes: the profiler's ``rdfs`` mode does not change these numbers."""
    # ``zed`` is already typed with both classes, so the input is partly materialized.
    extra = "e:zed a e:Employee , e:Person ."
    profiles = [
        list(
            flatten_values(
                json.loads(json.dumps(rich_profile(tmp_path, extra=extra, reasoning=mode, terms_limit=None)))
            )
        )
        for mode in ("asserted", "rdfs")
    ]
    assert dict(profiles[1])["graph", "inferred_triples"], "the sample must be one that reasoning changes"

    scoped = [path for path, cells in _rows() if cells[3].endswith("input") or ", input " in cells[3]]
    assert scoped
    for path in scoped:
        pattern = tuple(path.split("."))
        before, after = ([(key, value) for key, value in p if matches(pattern, key)] for p in profiles)
        assert before, f"{path}: no value in the sample"
        assert before == after, path
