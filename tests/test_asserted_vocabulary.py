"""The word "asserted" means declared free of inferences, or names the reasoning mode. Present in the input is "input".

The input may already hold materialized triples, so a count of what is in it must not be called asserted. The
decision, and the names that stay, are recorded in the "Words: input, asserted, inferred" section of
docs/metric-catalog.md.
"""

import re
from pathlib import Path

CATALOG = Path(__file__).resolve().parent.parent / "docs" / "metric-catalog.md"

# The two rows that define the declaration under which the input does hold only asserted triples.
_DECLARATION_ROWS = {"context.input_inference", "context.data_status"}
# The reasoning mode's name: `asserted` in code form, or "asserted mode".
_MODE_NAME = re.compile(r"`asserted`|\basserted[- ]mode\b", re.IGNORECASE)
_WORD = re.compile(r"\basserted\b", re.IGNORECASE)


def _rows() -> list[tuple[str, list[str]]]:
    rows = []
    for line in CATALOG.read_text(encoding="utf-8").splitlines():
        if line.startswith("| `"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            rows.append((cells[0].strip("`"), cells))
    return rows


def test_no_scope_cell_says_asserted() -> None:
    assert [path for path, cells in _rows() if _WORD.search(cells[3])] == []


def test_rows_say_asserted_only_for_the_declaration_or_the_mode_name() -> None:
    offenders = [
        path
        for path, cells in _rows()
        if path not in _DECLARATION_ROWS and _WORD.search(_MODE_NAME.sub("", " | ".join(cells)))
    ]
    assert offenders == []
