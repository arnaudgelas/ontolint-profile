"""Time and peak memory of `ontolint-profile population` on synthetic graphs.

Not a unit test and not a gate: run it to see what a change costs.

    uv run --locked python scripts/benchmark.py                      # every shape and configuration, 10k and 100k
    uv run --locked python scripts/benchmark.py --shapes typed --hot-spots

Each run is a fresh Python process, so its CPU time and peak resident memory are its own. CPU time is reported beside
wall time because it moves less when the machine is busy. Both clocks start after the imports, so the interpreter's
start-up is not in them. Peak memory is not available on Windows.
"""

from __future__ import annotations

import argparse
import contextlib
import cProfile
import io
import json
import pstats
import random
import subprocess  # noqa: S404 - runs this script again, to measure one run in its own process
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from rdflib import Graph

from ontolint_profile.cli import main as profile_cli

EX = "http://bench.example/"
RDF_TYPE = "<http://www.w3.org/1999/02/22-rdf-syntax-ns#type>"
LABEL = "<http://www.w3.org/2000/01/rdf-schema#label>"
HUB_COUNT = 10
SEED = 20


@dataclass(frozen=True)
class Shape:
    """What the data looks like. Every entity has `types` classes and two literal and two link properties."""

    classes: int = 40
    properties: int = 60
    types: int = 1
    hub_share: float = 0.0
    blank_share: float = 0.0


SHAPES = {
    "typed": Shape(),
    "few-classes": Shape(classes=2),
    "many-classes": Shape(classes=1000, properties=200),
    "multi-typed": Shape(types=4),
    "hubs": Shape(hub_share=0.8),
    "blank-nodes": Shape(blank_share=0.5),
}

# Arguments after `population --ontology O --data D`; `parse` only reads the data with rdflib, as a floor.
CONFIGURATIONS: dict[str, list[str]] = {
    "parse": [],
    "none": ["--reasoning", "none"],
    "rdfs": ["--reasoning", "rdfs"],
    "identity": ["--reasoning", "rdfs", "--identity"],
    "shapes": ["--shapes"],
}

# The documented budget (docs/population-metrics.md): CPU seconds on a GitHub-hosted Ubuntu runner.
BUDGET_TRIPLES = 100_000
BUDGET_SHAPE = "typed"
BUDGET_SECONDS = {"none": 10.0, "rdfs": 10.0, "identity": 12.0}


def ontology_text(shape: Shape) -> str:
    lines = [
        "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
        f"@prefix e: <{EX}> .",
        "e:Thing a owl:Class .",
    ]
    lines += [f"e:C{i} a owl:Class ; rdfs:subClassOf e:Thing ." for i in range(shape.classes)]
    for i in range(shape.properties):
        kind, span = ("Datatype", "xsd:string") if i % 2 == 0 else ("Object", "e:Thing")
        lines.append(f"e:p{i} a owl:{kind}Property ; rdfs:domain e:Thing ; rdfs:range {span} .")
    return "\n".join(lines) + "\n"


def shapes_text(shape: Shape) -> str:
    lines = ["@prefix sh: <http://www.w3.org/ns/shacl#> .", f"@prefix e: <{EX}> ."]
    lines += [
        f"e:S{i} a sh:NodeShape ; sh:targetClass e:C{i} ; "
        f"sh:property [ sh:path e:p{2 * (i % (shape.properties // 2))} ; sh:minCount 1 ] ."
        for i in range(min(shape.classes, 40))
    ]
    return "\n".join(lines) + "\n"


def _entity(shape: Shape, index: int, total: int) -> str:
    blank = int((index + 1) * shape.blank_share) > int(index * shape.blank_share)
    return f"_:n{index % total}" if blank else f"<{EX}n{index % total}>"


def triples(shape: Shape, size: int) -> Iterator[str]:
    """Exactly `size` distinct N-Triples lines, the same on every run."""
    chance = random.Random(SEED)  # noqa: S311 - reproducible test data, not security
    entities = max(HUB_COUNT, size // (shape.types + 5) + 1)
    seen: set[str] = set()
    index = 0
    while len(seen) < size:
        subject = _entity(shape, index, entities)
        lines = [f"{subject} {RDF_TYPE} <{EX}C{(index + t) % shape.classes}> ." for t in range(shape.types)]
        lines.append(f'{subject} {LABEL} "entity {index}" .')
        for slot in range(2):
            literal = 2 * chance.randrange(shape.properties // 2)
            link = 2 * chance.randrange(shape.properties // 2) + 1
            hub = chance.random() < shape.hub_share
            target = _entity(shape, chance.randrange(HUB_COUNT if hub else entities), entities)
            lines.append(f'{subject} <{EX}p{literal}> "value {index}.{slot}" .')
            lines.append(f"{subject} <{EX}p{link}> {target} .")
        for line in lines:
            if line not in seen and len(seen) < size:
                seen.add(line)
                yield line
        index += 1


def write_inputs(directory: Path, name: str, size: int) -> dict[str, Path]:
    shape = SHAPES[name]
    paths = {key: directory / f"{name}-{size}-{key}" for key in ("ontology.ttl", "data.nt", "shapes.ttl")}
    paths["ontology.ttl"].write_text(ontology_text(shape), encoding="utf-8")
    paths["shapes.ttl"].write_text(shapes_text(shape), encoding="utf-8")
    with paths["data.nt"].open("w", encoding="utf-8") as stream:
        stream.writelines(f"{line}\n" for line in triples(shape, size))
    return {key.split(".")[0]: path for key, path in paths.items()}


def cli_arguments(configuration: str, inputs: dict[str, Path]) -> list[str]:
    extra = list(CONFIGURATIONS[configuration])
    if configuration == "shapes":
        extra.append(str(inputs["shapes"]))
    return ["population", "--ontology", str(inputs["ontology"]), "--data", str(inputs["data"]), *extra]


def peak_mib() -> float | None:
    """Peak resident memory of this process.

    Linux keeps `ru_maxrss` across `exec`, so there a child would report at least its parent's peak; `VmHWM` belongs
    to the running program alone. `ru_maxrss` is in bytes on macOS and in KiB on the other Unix systems.
    """
    if sys.platform == "win32":
        return None
    if sys.platform == "linux":
        status = Path("/proc/self/status").read_text(encoding="utf-8", errors="replace")
        return next(int(line.split()[1]) for line in status.splitlines() if line.startswith("VmHWM:")) / 1024
    import resource  # noqa: PLC0415 - does not exist on Windows

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024 if sys.platform == "darwin" else 1024)


def run_here(arguments: Sequence[str]) -> None:
    """Run one configuration in this process, raising when the profiler does not succeed."""
    if not arguments:
        raise ValueError("nothing to run")
    if arguments[0] == "parse":
        Graph().parse(arguments[1], format="nt")
        return
    with contextlib.redirect_stdout(io.StringIO()):
        code = profile_cli(arguments)
    if code != 0:
        raise RuntimeError(f"ontolint-profile exited {code}: {' '.join(arguments)}")


def measure(arguments: Sequence[str]) -> dict[str, float | None]:
    wall, cpu = time.perf_counter(), time.process_time()
    run_here(arguments)
    return {"wall": time.perf_counter() - wall, "cpu": time.process_time() - cpu, "peak_mib": peak_mib()}


def measure_in_child(configuration: str, inputs: dict[str, Path]) -> dict[str, float | None]:
    arguments = ["parse", str(inputs["data"])] if configuration == "parse" else cli_arguments(configuration, inputs)
    child = subprocess.run(  # noqa: S603 - this interpreter and this file, no shell
        [sys.executable, __file__, "--child", json.dumps(arguments)], capture_output=True, text=True, check=False
    )
    if child.returncode != 0:  # the reason is in the captured output, which a CalledProcessError would not show
        raise RuntimeError(f"the {configuration} run exited {child.returncode}:\n{child.stderr}")
    return json.loads(child.stdout.splitlines()[-1])


def hot_spots(arguments: Sequence[str], limit: int = 8) -> list[tuple[str, float]]:
    """CPU time spent inside each module (its own code, not what it calls), largest first."""
    profile = cProfile.Profile()
    profile.runcall(run_here, arguments)
    spent: defaultdict[str, float] = defaultdict(float)
    # `stats` is not in the type stubs: (file, line, function) -> (calls, calls, own time, cumulative, callers)
    timings = cast(
        "dict[tuple[str, int, str], tuple[int, int, float, float, object]]", vars(pstats.Stats(profile))["stats"]
    )
    for (path, _, _), (_, _, own, _, _) in timings.items():
        parts = Path(path).parts
        for package in ("ontolint_profile", "rdflib", "pyshacl"):
            if package in parts:
                spent["/".join(parts[parts.index(package) :])] += own
                break
        else:
            spent["python and other libraries"] += own
    return sorted(spent.items(), key=lambda item: -item[1])[:limit]


def over_budget(row: dict[str, object]) -> bool:
    limit = BUDGET_SECONDS.get(str(row["configuration"]))
    applies = row["shape"] == BUDGET_SHAPE and row["triples"] == BUDGET_TRIPLES and limit is not None
    return applies and float(str(row["cpu"])) > float(str(limit))


def table(rows: Sequence[dict[str, object]]) -> str:
    lines = [
        "| shape | triples | configuration | CPU s | wall s | peak MiB |",
        "|---|---:|---|---:|---:|---:|",
    ]
    for row in rows:
        peak = "n/a" if row["peak_mib"] is None else f"{row['peak_mib']:.0f}"
        lines.append(
            f"| {row['shape']} | {row['triples']} | {row['configuration']} "
            f"| {row['cpu']:.2f} | {row['wall']:.2f} | {peak} |"
        )
    return "\n".join(lines)


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sizes", type=_positive, nargs="+", default=[10_000, BUDGET_TRIPLES], help="triples")
    parser.add_argument("--shapes", choices=sorted(SHAPES), nargs="+", default=list(SHAPES))
    parser.add_argument("--configurations", choices=list(CONFIGURATIONS), nargs="+", default=list(CONFIGURATIONS))
    parser.add_argument("--hot-spots", action="store_true", help="also print CPU time per module (slower)")
    parser.add_argument("--summary", type=Path, help="append the table to this file (GitHub step summary)")
    parser.add_argument("--child", help=argparse.SUPPRESS)
    return parser


def _run(args: argparse.Namespace, directory: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for name in args.shapes:
        for size in args.sizes:
            inputs = write_inputs(directory, name, size)
            for configuration in args.configurations:
                measured = measure_in_child(configuration, inputs)
                rows.append({"shape": name, "triples": size, "configuration": configuration, **measured})
                print(table(rows[-1:]).splitlines()[-1], file=sys.stderr, flush=True)
                if args.hot_spots and configuration != "parse":
                    for module, seconds in hot_spots(cli_arguments(configuration, inputs)):
                        print(f"    {seconds:7.2f} s  {module}", file=sys.stderr)
    return rows


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.child is not None:
        print(json.dumps(measure(json.loads(args.child))))
        return 0
    with tempfile.TemporaryDirectory() as directory:
        rows = _run(args, Path(directory))
    report = table(rows)
    print(report)
    if args.summary is not None:
        with args.summary.open("a", encoding="utf-8") as stream:
            stream.write(report + "\n")
    for row in filter(over_budget, rows):
        print(
            f"::warning title=Performance budget::{row['shape']} {row['triples']} {row['configuration']}: "
            f"{row['cpu']:.2f} s CPU, budget {BUDGET_SECONDS[str(row['configuration'])]:.0f} s"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
