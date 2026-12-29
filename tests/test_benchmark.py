"""The benchmark script still runs, on the data it says it builds (timings are not asserted)."""

import json
import sys
from pathlib import Path

import benchmark
import pytest
import yaml
from rdflib import RDF, BNode, Graph

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", sorted(benchmark.SHAPES))
def test_data_has_exactly_the_requested_distinct_triples(name: str) -> None:
    lines = list(benchmark.triples(benchmark.SHAPES[name], 2000))

    assert len(lines) == 2000
    assert len(Graph().parse(data="\n".join(lines), format="nt")) == 2000
    assert lines == list(benchmark.triples(benchmark.SHAPES[name], 2000))


def test_shapes_differ_in_what_they_claim_to_vary() -> None:
    def graph(name: str) -> Graph:
        return Graph().parse(data="\n".join(benchmark.triples(benchmark.SHAPES[name], 3000)), format="nt")

    def most_linked(data: Graph) -> int:
        targets = [o for _, p, o in data if p != RDF.type]
        return max(targets.count(o) for o in set(targets) if not str(o).startswith(("value", "entity")))

    typed = graph("typed")
    assert len(set(graph("few-classes").objects(None, RDF.type))) == 2
    assert len(set(graph("many-classes").objects(None, RDF.type))) > len(set(typed.objects(None, RDF.type)))
    assert any(isinstance(s, BNode) for s in graph("blank-nodes").subjects())
    assert not any(isinstance(s, BNode) for s in typed.subjects())
    assert most_linked(graph("hubs")) > 5 * most_linked(typed)
    multi = graph("multi-typed")
    assert max(len(list(multi.objects(s, RDF.type))) for s in set(multi.subjects())) == 4


@pytest.mark.parametrize("configuration", sorted(benchmark.CONFIGURATIONS))
def test_every_configuration_runs(configuration: str, tmp_path: Path) -> None:
    inputs = benchmark.write_inputs(tmp_path, "typed", 300)

    measured = benchmark.measure_in_child(configuration, inputs)

    assert measured["cpu"] is not None and measured["cpu"] >= 0
    if sys.platform == "win32":
        assert measured["peak_mib"] is None
    else:  # a unit mistake (bytes against KiB) is off by a factor of 1024
        assert measured["peak_mib"] is not None and 10 < measured["peak_mib"] < 4000


def test_a_failing_run_is_an_error_not_a_timing(tmp_path: Path) -> None:
    inputs = benchmark.write_inputs(tmp_path, "typed", 100)
    inputs["ontology"].write_text("not turtle {", encoding="utf-8")

    with pytest.raises(RuntimeError, match="exited 2"):
        benchmark.run_here(benchmark.cli_arguments("none", inputs))


def test_hot_spots_name_the_profiler_modules(tmp_path: Path) -> None:
    inputs = benchmark.write_inputs(tmp_path, "typed", 500)

    modules = [name for name, _ in benchmark.hot_spots(benchmark.cli_arguments("none", inputs), limit=100)]

    assert "ontolint_profile/population.py" in modules


def test_budget_applies_to_one_shape_and_size() -> None:
    row: dict[str, object] = {
        "shape": benchmark.BUDGET_SHAPE,
        "triples": benchmark.BUDGET_TRIPLES,
        "configuration": "none",
        "cpu": benchmark.BUDGET_SECONDS["none"] + 0.1,
    }

    assert benchmark.over_budget(row)
    assert not benchmark.over_budget(row | {"cpu": benchmark.BUDGET_SECONDS["none"]})
    assert not benchmark.over_budget(row | {"shape": "hubs"})
    assert not benchmark.over_budget(row | {"triples": 10_000})
    assert not benchmark.over_budget(row | {"configuration": "shapes"})


def test_report_is_printed_and_appended_to_the_summary(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    summary = tmp_path / "summary.md"
    summary.write_text("before\n", encoding="utf-8")

    code = benchmark.main(
        ["--sizes", "200", "--shapes", "typed", "--configurations", "none", "--summary", str(summary)]
    )

    assert code == 0
    assert "| typed | 200 | none |" in capsys.readouterr().out
    assert summary.read_text(encoding="utf-8").startswith("before\n| shape |")


@pytest.mark.parametrize("size", ["0", "-5", "many"])
def test_a_size_that_is_not_a_positive_number_is_refused(size: str) -> None:
    with pytest.raises(SystemExit):
        benchmark.main(["--sizes", size])


def test_the_child_prints_one_json_object(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    inputs = benchmark.write_inputs(tmp_path, "typed", 100)

    benchmark.main(["--child", json.dumps(["parse", str(inputs["data"])])])

    assert set(json.loads(capsys.readouterr().out)) == {"wall", "cpu", "peak_mib"}


def test_the_documented_budget_is_the_one_the_script_checks() -> None:
    documented = " ".join((ROOT / "docs" / "population-metrics.md").read_text(encoding="utf-8").split())

    assert f"under {benchmark.BUDGET_SECONDS['none']:.0f} CPU seconds" in documented
    assert f"under {benchmark.BUDGET_SECONDS['identity']:.0f} with `--identity`" in documented


def test_the_benchmark_workflow_reports_and_does_not_gate() -> None:
    workflows = ROOT / ".github" / "workflows"
    benchmark_workflow = yaml.safe_load((workflows / "benchmark.yml").read_text(encoding="utf-8"))
    steps = [step.get("run", "") for job in benchmark_workflow["jobs"].values() for step in job["steps"]]

    assert any("scripts/benchmark.py" in run and "$GITHUB_STEP_SUMMARY" in run for run in steps)
    # Release publishing calls ci.yml, and branch protection requires its job names: neither may depend on timings.
    for name in ("ci.yml", "release.yml"):
        assert "benchmark" not in (workflows / name).read_text(encoding="utf-8").lower()
