"""The before and after of output schema 4 for SHACL reports, and what the migration guide says about it (#206)."""

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from rdflib import Graph

from ontolint_profile import SCHEMA_VERSION
from ontolint_profile.shapes import profile_shapes

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "shacl-schema-4"
GUIDE = (ROOT / "docs" / "migrating-to-schema-4.md").read_text(encoding="utf-8")
CASES = sorted(p.name for p in FIXTURES.iterdir() if p.is_dir())


def _saved(case: str, schema: str) -> dict[str, Any]:
    return json.loads((FIXTURES / case / f"schema-{schema}.json").read_text(encoding="utf-8"))


def _restricted(now: Any, published: Any) -> Any:
    """``now`` without the keys that are new since: adding a key is compatible, anything else is not."""
    if isinstance(now, dict) and isinstance(published, dict):
        new, old = cast("dict[str, Any]", now), cast("dict[str, Any]", published)
        return {key: _restricted(value, old[key]) for key, value in new.items() if key in old}
    return cast("Any", now)


def _shown(graph: dict[str, Any]) -> str:
    def text(key: str) -> str:
        value = graph.get(key, "-")
        return "null" if value is None else str(value)

    counts = " / ".join(text(f"{state}_node_count") for state in ("conforming", "violating", "unevaluated"))
    rate = graph["violation_rate"]
    return f"{counts}, {'null' if rate is None else round(rate, 2)}"


@pytest.mark.parametrize("case", CASES)
def test_the_profiler_still_writes_the_published_report(case: str) -> None:
    assert SCHEMA_VERSION == "4"  # a new schema version needs fixtures and a guide of its own
    folder = FIXTURES / case
    now = profile_shapes(Graph().parse(folder / "data.ttl"), Graph().parse(folder / "shapes.ttl"))
    published = _saved(case, "4")
    assert _restricted(json.loads(json.dumps(now)), published) == published


# Worked out by hand from the inputs: (conforming, violating, unevaluated), results, status of the targeted shape.
_BY_HAND: dict[str, tuple[tuple[int | None, ...], int | None, str]] = {
    "fully-checked": ((2, 1, 0), 1, "observed_invalid"),  # ex:c has no name
    "unrun-constraint": ((1, 1, 2), 1, "observed_invalid"),  # ex:b has no name; ex:c and ex:d are only scripted
    "nothing-checked": ((0, 0, 2), 0, "not_evaluable"),
    "recursion": ((0, 0, 2), 0, "not_evaluable"),
    "partly-checked-and-failing": (
        (0, 1, 1),
        1,
        "not_evaluable",
    ),  # ex:d has no name: certain, whatever the script says
    "nested-path": ((1, 1, 0), 1, "observed_invalid"),  # the line of ex:b has no price
    "failed-validation": ((None, None, None), None, "not_evaluable"),
}
_TARGETED = {
    "fully-checked": "Person",
    "unrun-constraint": "Checked",
    "nothing-checked": "Scripted",
    "recursion": "Node",
    "partly-checked-and-failing": "Scripted",
    "nested-path": "Order",
    "failed-validation": "Broken",
}


@pytest.mark.parametrize("case", CASES)
def test_the_published_reports_say_what_the_inputs_mean(case: str) -> None:
    report = _saved(case, "4")
    graph = report["graph"]
    found = tuple(graph[f"{state}_node_count"] for state in ("conforming", "violating", "unevaluated"))
    status = report["shapes"][f"https://example.test/{_TARGETED[case]}"]["status"]
    assert (found, graph["violation_result_count"], status) == _BY_HAND[case]


def test_a_failed_validation_has_no_number_that_was_read_from_a_report() -> None:
    report = _saved("failed-validation", "4")
    read = ("severity_distribution", "constraint_component_distribution", "missing_property_count", "violation_rate")
    assert {report["graph"][key] for key in read} == {None}
    assert report["violations"] is None
    assert report["violations_truncated"] is None
    assert _saved("failed-validation", "3")["violations"] == []


def test_the_inputs_and_the_old_reports_are_the_ones_that_were_generated() -> None:
    lines = (FIXTURES / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    listed = {name: digest for digest, name in (line.split("  ") for line in lines)}
    files = [*FIXTURES.glob("*/*.ttl"), *FIXTURES.glob("*/schema-3.json")]
    # read as text: a checkout on Windows can have other line endings
    assert listed == {
        f.relative_to(FIXTURES).as_posix(): hashlib.sha256(f.read_text(encoding="utf-8").encode()).hexdigest()
        for f in files
    }


@pytest.mark.parametrize("case", CASES)
def test_the_published_reports_keep_the_contract(case: str) -> None:
    report = _saved(case, "4")
    graph = report["graph"]
    if "error" in report:
        assert graph["target_node_count"] > 0
        assert {graph[f"{s}_node_count"] for s in ("conforming", "violating", "unevaluated")} == {None}
        assert graph["violation_rate"] is None
        return
    judged = graph["conforming_node_count"] + graph["violating_node_count"]
    assert graph["target_node_count"] == judged
    assert graph["violation_rate"] == (graph["violating_node_count"] / judged if judged else None)


def test_the_guide_shows_the_numbers_of_every_fixture() -> None:
    rows = re.findall(r"^\| `([\w-]+)` \| (.+?) \| (.+?) \| .+ \|$", GUIDE, flags=re.MULTILINE)
    assert {case: (old, new) for case, old, new in rows} == {
        case: (_shown(_saved(case, "3")["graph"]), _shown(_saved(case, "4")["graph"])) for case in CASES
    }


def _health() -> Callable[[dict[str, Any]], dict[str, Any]]:
    (code,) = re.findall(r"^```python\n(.*?)^```", GUIDE, flags=re.MULTILINE | re.DOTALL)
    scope: dict[str, Any] = {}
    exec(code, scope)  # noqa: S102 - the example of our own guide
    return cast("Callable[[dict[str, Any]], dict[str, Any]]", scope["shacl_health"])


@pytest.mark.parametrize(
    ("case", "state", "share"),
    [
        ("fully-checked", "violations", 1.0),
        ("unrun-constraint", "violations", 0.5),
        ("nothing-checked", "incomplete", 0.0),
        ("recursion", "incomplete", 0.0),
        ("partly-checked-and-failing", "violations", 0.5),
        ("nested-path", "violations", 1.0),
        ("failed-validation", "failed", None),
    ],
)
def test_the_example_reader_takes_no_unchecked_node_for_a_pass(case: str, state: str, share: float | None) -> None:
    health = _health()
    new = health({"context": {"schema_version": "4"}, "shapes": _saved(case, "4")})
    old = health({"context": {"schema_version": "3"}, "shapes": _saved(case, "3")})
    assert (new["state"], new.get("judged_share")) == (state, share)
    assert old["state"] == ("failed" if case == "failed-validation" else "unknown")


def test_the_example_reader_knows_a_clean_and_an_empty_report() -> None:
    health = _health()

    def of(data: str) -> dict[str, Any]:
        prefixes = "@prefix ex: <https://example.test/> . @prefix sh: <http://www.w3.org/ns/shacl#> .\n"
        shapes = Graph().parse(data=prefixes + "ex:S sh:targetClass ex:C ; sh:class ex:C .", format="turtle")
        report = profile_shapes(Graph().parse(data=prefixes + data, format="turtle"), shapes)
        return health({"context": {"schema_version": SCHEMA_VERSION}, "shapes": report})

    assert of("ex:a a ex:C .") == {"state": "conforming", "violation_rate": 0.0, "judged_share": 1.0}
    assert of("ex:a a ex:D .") == {"state": "no targets", "violation_rate": None, "judged_share": None}
    assert health({"context": {"schema_version": "4"}, "shapes": None}) == {"state": "not requested"}
    with pytest.raises(ValueError, match="migration notes"):
        health({"context": {"schema_version": "5"}, "shapes": _saved("fully-checked", "4")})
