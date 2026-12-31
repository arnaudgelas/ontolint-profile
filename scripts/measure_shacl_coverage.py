"""How much of the data gets no SHACL verdict, and because of which constructs (#207).

    uv run python scripts/measure_shacl_coverage.py SHAPES DATA [DATA ...]
    uv run python scripts/measure_shacl_coverage.py --synthetic
    uv run python scripts/measure_shacl_coverage.py --w3c path/to/data-shapes-test-suite/tests

The first form prints one row for a shapes graph and data. The second does so for small patterns, each with 100 targeted
nodes of which 10 fail a core constraint. The third runs the W3C SHACL test suite, compares each
verdict with the one the suite expects, and prints what was withheld. Neither is part of the package. The SPARQL in a
shapes graph is executed on the data: read downloaded shapes first.
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlparse
from urllib.request import url2pathname

from rdflib import RDF, Graph, Literal, Namespace, URIRef
from rdflib.namespace import SH

from ontolint_profile.shapes import profile_shapes

MF = Namespace("http://www.w3.org/2001/sw/DataAccess/tests/test-manifest#")
SHT = Namespace("http://www.w3.org/ns/shacl-test#")


class Loss(NamedTuple):
    """What a report leaves without a verdict, and what that can hide."""

    judged: int
    unevaluated: int
    violating: int
    by_construct: dict[str, int]

    @property
    def share(self) -> float | None:
        """Unevaluated nodes / targeted nodes."""
        found = self.judged + self.unevaluated
        return self.unevaluated / found if found else None

    @property
    def rate(self) -> float | None:
        """The reported violation rate, over the nodes with a verdict."""
        return self.violating / self.judged if self.judged else None

    @property
    def bounds(self) -> tuple[float, float] | None:
        """The rate if every unevaluated node conformed, which is what schema 3 assumed, and if every one failed."""
        found = self.judged + self.unevaluated
        return (self.violating / found, (self.violating + self.unevaluated) / found) if found else None


def loss(report: dict[str, Any]) -> Loss | None:
    """``None`` when validation failed, so that nothing was judged."""
    if "error" in report:
        return None
    graph = report["graph"]
    return Loss(
        graph["target_node_count"],
        graph["unevaluated_node_count"],
        graph["violating_node_count"],
        graph["unevaluated_by_construct"],
    )


def row(report: dict[str, Any]) -> str:
    """One line for a report."""
    found = loss(report)
    if found is None:
        return report["error"]
    share, rate, bounds = found.share, found.rate, found.bounds
    return (
        f"{found.judged + found.unevaluated} targeted, {found.unevaluated} without a verdict"
        f" ({'n/a' if share is None else f'{share:.1%}'}); violation rate {'n/a' if rate is None else f'{rate:.1%}'}"
        f" (all targets: {'n/a' if bounds is None else f'{bounds[0]:.1%} to {bounds[1]:.1%}'});"
        f" by construct {found.by_construct or 'none'};"
        f" shapes not evaluable {len(report['graph']['unevaluable_shapes'])} of {len(report['shapes'])}"
    )


_PREFIXES = "@prefix ex: <https://example.test/> . @prefix sh: <http://www.w3.org/ns/shacl#> .\n"
_JS = 'sh:js [ sh:jsFunctionName "f" ]'
_CORE = "sh:property [ sh:path ex:name ; sh:minCount 1 ]"


def synthetic() -> dict[str, tuple[Graph, Graph]]:
    """(data, shapes) for each pattern: 100 nodes in 10 classes, every tenth node without the required name."""
    nodes = "".join(
        f"ex:n{i} a ex:C{i // 10} ; ex:next ex:n{(i + 1) % 100} {'' if i % 10 == 0 else f'; ex:name {i}'} .\n"
        for i in range(100)
    )
    each = "".join(f"ex:S{c} sh:targetClass ex:C{c} ; {_CORE} BESIDE .\n" for c in range(10))
    base = f"ex:Base a sh:NodeShape ; {_JS} .\n"
    recursive = "ex:R a sh:NodeShape ; sh:property [ sh:path ex:next ; sh:node ex:R ] .\n"
    patterns = {
        "core only": each.replace("BESIDE", ""),
        "one shape of ten with sh:js": each.replace("BESIDE", f"; {_JS}", 1).replace("BESIDE", ""),
        "ten shapes sharing one base with sh:js": base + each.replace("BESIDE", "; sh:node ex:Base"),
        "one shape of ten using a recursive one": recursive
        + each.replace("BESIDE", "; sh:node ex:R", 1).replace("BESIDE", ""),
        "ten shapes using one recursive shape": recursive + each.replace("BESIDE", "; sh:node ex:R"),
        "ten shapes negating one base with sh:js": base + each.replace("BESIDE", "; sh:not ex:Base"),
    }
    data = Graph().parse(data=_PREFIXES + nodes, format="turtle")
    return {name: (data, Graph().parse(data=_PREFIXES + text, format="turtle")) for name, text in patterns.items()}


def _local(iri: Any) -> Path:
    return Path(url2pathname(urlparse(str(iri)).path))


def w3c_cases(root: Path) -> Iterator[tuple[Path, Graph, Graph, bool | None]]:
    """(file, data, shapes, whether the data conforms, ``None`` for an expected failure) for each validation test."""
    for path in sorted(root.rglob("*.ttl")):
        graph = Graph().parse(path, publicID=path.as_uri())
        for test in sorted(graph.subjects(RDF.type, SHT.Validate), key=str):
            action = graph.value(test, MF.action)
            data = _local(graph.value(action, SHT.dataGraph))
            shapes = _local(graph.value(action, SHT.shapesGraph))
            expected = graph.value(test, MF.result)
            conforms = graph.value(expected, SH.conforms) if not isinstance(expected, URIRef) else None
            yield (
                path,
                Graph().parse(data, publicID=data.as_uri()),
                Graph().parse(shapes, publicID=shapes.as_uri()),
                bool(conforms.value) if isinstance(conforms, Literal) else None,
            )


def verdict(report: dict[str, Any], conforms: bool | None) -> str:
    """How a report compares with what the suite expects.

    A verdict is withheld where a node has none. A shape that was not checked in full and has no such node, because it
    targets nothing or all its nodes are known to fail, withholds nothing.
    """
    if "error" in report:
        return "failure, as expected" if conforms is None else "failed validation"
    graph = report["graph"]
    if conforms is None:
        return "no failure where one is expected"
    if graph["violation_result_count"]:
        return "agrees" if not conforms else "WRONG: violation"
    if graph["unevaluated_node_count"]:
        return "withheld"
    if any(entry["construct"] == "target" for entry in graph["skipped_constraints"]):
        return "targets unknown"  # a custom sh:target selects nodes that are in no count
    return "agrees" if conforms else "WRONG: conforming"


def main() -> None:
    """Command line entry point."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--w3c", type=Path, help="folder of the W3C SHACL test suite")
    parser.add_argument("--synthetic", action="store_true", help="measure the synthetic patterns")
    parser.add_argument("files", nargs="*", type=Path, metavar="FILE", help="a shapes graph, then the data")
    args = parser.parse_args()
    if args.synthetic:
        for name, (data, shapes) in synthetic().items():
            print(f"{name}: {row(profile_shapes(data, shapes))}")
        return
    if args.w3c is None and len(args.files) < 2:  # noqa: PLR2004
        parser.error("give a shapes graph and at least one data file, --synthetic or --w3c")
    if args.w3c is None:
        data = Graph()
        for path in args.files[1:]:
            data.parse(path)
        print(row(profile_shapes(data, Graph().parse(args.files[0]))))
        return
    tally: Counter[str] = Counter()
    without = 0
    for path, data, shapes, conforms in w3c_cases(args.w3c):
        report = profile_shapes(data, shapes)
        outcome = verdict(report, conforms)
        tally[outcome] += 1
        # a test can agree through one node while another has no verdict
        missing = report["graph"]["unevaluated_node_count"] or 0
        without += missing
        if missing and outcome != "withheld":
            print(f"{path.relative_to(args.w3c)}: {outcome}, but {missing} nodes without a verdict")
        if outcome not in {"agrees", "failure, as expected"}:
            constructs = sorted({c["construct"] for c in report["graph"]["skipped_constraints"]})
            print(f"{path.relative_to(args.w3c)}: {outcome} {report.get('error') or constructs}")
    print(f"nodes without a verdict: {without}")
    print(dict(tally))


if __name__ == "__main__":
    main()
