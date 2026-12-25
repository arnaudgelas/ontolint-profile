"""SHACL shape profiling (docs/population-metrics.md, section 7 and the status model).

``profile_shapes`` validates a data graph against a shapes graph with pyshacl (no
inference, no imports, no advanced features) and reports, per shape and for the whole
graph, target/conforming/violating node counts, severity and constraint-component
distributions, and shapes that are unobserved or unevaluable. No score is produced.

Semantics:

* Shapes are found as SHACL 1.0, section 2.1, defines them (see ``_find_shapes``): typed shapes, subjects of a target
  or of a core constraint parameter, values of ``sh:property``, ``sh:node``, ``sh:not``, ``sh:qualifiedValueShape``
  and members of ``sh:and`` / ``sh:or`` / ``sh:xone`` lists. An untyped node with only ``sh:class`` is a shape.
* Targets are resolved here (not taken from pyshacl) so shapes with zero targets can be
  reported: ``sh:targetClass`` (closed under ``rdfs:subClassOf`` from data plus the
  optional ontology), implicit class targets (shape that is also ``rdfs:Class`` /
  ``owl:Class``), ``sh:targetNode``, ``sh:targetSubjectsOf``, ``sh:targetObjectsOf``.
  A property shape reached through ``sh:property`` inherits its parents' targets.
* Status: ``observed_valid`` / ``observed_invalid`` need at least one target. A shape
  with zero targets is ``not_observed`` (never "conforming"). Shapes using SPARQL,
  custom targets, rules or JavaScript, or any shape when pyshacl raises, are
  ``not_evaluable``.
* Violations are attributed to ``sh:sourceShape``. Results whose source shape is not a
  shape found in the graph (e.g. nested) still count at graph level.
* Violating nodes are counted only when they are target nodes.
* Units: ``violation_result_count`` counts SHACL validation results (one per violated
  constraint, focus node and value); ``violating_node_count`` counts distinct target nodes with
  at least one result, and ``violation_rate`` is ``violating_node_count / target_node_count``.
* Nested shapes: a shape reached only as the value of ``sh:node``, ``sh:not``,
  ``sh:qualifiedValueShape`` or a member of ``sh:and`` / ``sh:or`` / ``sh:xone`` (or as a
  ``sh:property`` of such a shape), and declaring no target of its own, is evaluated by pyshacl as
  part of the shape that references it; its focus nodes are that shape's focus or value nodes,
  and its results are reported on the referencing shape. It is ``nested``, its status is
  ``not_applicable``, and it is left out of ``shape_count``, of the coverage rate and of
  ``shapes_without_targets``, because "no target" would wrongly suggest an inactive shape.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections import Counter, defaultdict
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from pyshacl import validate
from rdflib import RDF, RDFS, Graph, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, SH
from rdflib.term import BNode, Node

MAX_VIOLATIONS = 100
_SEVERITIES = ("Info", "Violation", "Warning")
_TARGET_PREDS = (SH.targetClass, SH.targetNode, SH.targetSubjectsOf, SH.targetObjectsOf)
_UNEVALUABLE_PREDS = (SH.sparql, SH.target, SH.rule, SH.js)
_UNEVALUABLE_TARGETS = (SH.target,)
_MISSING = frozenset({"MinCountConstraintComponent", "QualifiedMinCountConstraintComponent"})
_EXCESS = frozenset({"MaxCountConstraintComponent", "QualifiedMaxCountConstraintComponent"})
_INVALID = frozenset(
    {
        "DatatypeConstraintComponent",
        "ClassConstraintComponent",
        "NodeKindConstraintComponent",
        "InConstraintComponent",
        "HasValueConstraintComponent",
        "PatternConstraintComponent",
        "LanguageInConstraintComponent",
        "MinLengthConstraintComponent",
        "MaxLengthConstraintComponent",
        "MinInclusiveConstraintComponent",
        "MaxInclusiveConstraintComponent",
        "MinExclusiveConstraintComponent",
        "MaxExclusiveConstraintComponent",
    }
)
_LOGGERS = ("pyshacl", "rdflib")
_SHAPE_VALUED = (SH.node, SH.qualifiedValueShape)
_SHAPE_LISTS = (SH["and"], SH["or"], SH.xone)
# Parameters of the SHACL Core constraint components (SHACL 1.0, section 4) and sh:sparql (section 5): a subject of
# any of them is a shape. Shape-expecting parameters are covered by _SHAPE_VALUED, _SHAPE_LISTS and sh:property.
_PARAMETERS = tuple(
    SH[name]
    for name in (
        "class", "datatype", "nodeKind", "minCount", "maxCount", "minExclusive", "minInclusive", "maxExclusive",
        "maxInclusive", "minLength", "maxLength", "pattern", "flags", "languageIn", "uniqueLang", "equals", "disjoint",
        "lessThan", "lessThanOrEquals", "not", "and", "or", "xone", "node", "property", "qualifiedValueShape",
        "qualifiedMinCount", "qualifiedMaxCount", "qualifiedValueShapesDisjoint", "closed", "ignoredProperties",
        "hasValue", "in", "sparql",
    )
)  # fmt: skip


@contextmanager
def _quiet_logging() -> Generator[None]:
    saved = []
    for name in _LOGGERS:
        log = logging.getLogger(name)
        saved.append((log, log.level, log.disabled, log.propagate))
        log.setLevel(logging.CRITICAL + 1)
        log.disabled = True
        log.propagate = False
    try:
        yield
    finally:
        for log, level, disabled, propagate in saved:
            log.setLevel(level)
            log.disabled = disabled
            log.propagate = propagate


def _copy(g: Graph | None) -> Graph:
    out = Graph()
    if g is not None:
        for triple in g:
            out.add(triple)
    return out


def _canon(g: Graph, node: Node, seen: frozenset[Node] = frozenset()) -> str:
    """Blank-node-independent description of ``node`` (cycle-guarded)."""
    if not isinstance(node, BNode):
        return node.n3()
    if node in seen:
        return "[cycle]"
    seen = seen | {node}
    parts = sorted(f"{p.n3()}={_canon(g, o, seen)}" for p, o in g.predicate_objects(node))
    return "[" + ";".join(parts) + "]"


class _Labels:
    """Stable string ids for nodes: URI string, or ``_:`` + content hash for blank nodes."""

    def __init__(self, g: Graph) -> None:
        self._g = g
        self._cache: dict[Node, str] = {}
        self._used: Counter[str] = Counter()

    def __call__(self, node: Node) -> str:
        if not isinstance(node, BNode):
            return str(node)
        if node not in self._cache:
            base = "_:" + hashlib.sha1(_canon(self._g, node).encode(), usedforsecurity=False).hexdigest()[:12]
            self._used[base] += 1
            n = self._used[base]
            self._cache[node] = base if n == 1 else f"{base}-{n}"
        return self._cache[node]


def _is_shape_node(node: Node) -> bool:
    return isinstance(node, (URIRef, BNode))


def _find_shapes(shapes: Graph) -> set[Node]:
    """Shapes as SHACL 1.0, section 2.1, defines them.

    A node is a shape when it is typed ``sh:NodeShape`` or ``sh:PropertyShape``, is the subject of a target triple or
    of a triple whose predicate is a core constraint parameter (or ``sh:path``), or is the value of a shape-expecting
    parameter (``sh:property``, ``sh:node``, ``sh:not``, ``sh:qualifiedValueShape``) or a member of the list value of
    ``sh:and``, ``sh:or`` or ``sh:xone``. The last two clauses matter for a shape used only through another shape and
    carrying only a direct constraint (``ex:Inner sh:class ex:Employee``): no type, no target, no ``sh:path``.
    """
    found: set[Node] = set()
    for t in (SH.NodeShape, SH.PropertyShape):
        found.update(shapes.subjects(RDF.type, t))
    for p in (*_TARGET_PREDS, *_UNEVALUABLE_TARGETS, *_PARAMETERS, SH.path):
        found.update(shapes.subjects(p, None))
    found.update(shapes.objects(None, SH.property))
    found |= _referenced(shapes)
    return {s for s in found if _is_shape_node(s)}


def _subclass_closure(graphs: list[Graph], cls: Node) -> set[Node]:
    out: set[Node] = {cls}
    stack = [cls]
    while stack:
        cur = stack.pop()
        for g in graphs:
            for sub in g.subjects(RDFS.subClassOf, cur):
                if sub not in out:
                    out.add(sub)
                    stack.append(sub)
    return out


def _own_targets(shapes: Graph, data: Graph, ontology: Graph, shape: Node) -> set[Node]:
    targets: set[Node] = set()
    classes = set(shapes.objects(shape, SH.targetClass))
    if any((shape, RDF.type, c) in shapes for c in (RDFS.Class, OWL.Class)):
        classes.add(shape)
    for cls in classes:
        for sub in _subclass_closure([data, ontology], cls):
            targets.update(data.subjects(RDF.type, sub))
    targets.update(shapes.objects(shape, SH.targetNode))
    for p in shapes.objects(shape, SH.targetSubjectsOf):
        targets.update(data.subjects(p, None))
    for p in shapes.objects(shape, SH.targetObjectsOf):
        targets.update(data.objects(None, p))
    return targets


def _all_targets(shapes: Graph, data: Graph, ontology: Graph, shape_nodes: set[Node]) -> dict[Node, set[Node]]:
    own = {s: _own_targets(shapes, data, ontology, s) for s in shape_nodes}
    memo: dict[Node, set[Node]] = {}

    def resolve(s: Node, stack: frozenset[Node]) -> set[Node]:
        if s in memo:
            return memo[s]
        out = set(own.get(s, ()))
        for parent in shapes.subjects(SH.property, s):
            if parent not in stack:
                out |= resolve(parent, stack | {s})
        if not stack:
            memo[s] = out
        return out

    return {s: resolve(s, frozenset()) for s in shape_nodes}


def _list_members(shapes: Graph, head: Node) -> list[Node]:
    """Members of an RDF list.

    A cyclic ``rdf:rest`` chain makes rdflib raise ``ValueError``; the list then yields no members here, so shape
    discovery stays total, and pyshacl's own failure on the same list turns into ``shacl_validation_failed`` (every
    shape ``not_evaluable``). Only that exception is caught: any other one is a bug and must surface.
    """
    try:
        return list(Collection(shapes, head))  # pyright: ignore[reportArgumentType]
    except ValueError:
        return []


def _referenced(shapes: Graph) -> set[Node]:
    """Shapes used as the value of a shape-expecting parameter (``sh:node``, ``sh:not``, logical lists, ...)."""
    found: set[Node] = set()
    for predicate in (*_SHAPE_VALUED, SH["not"]):
        found.update(shapes.objects(None, predicate))
    for predicate in _SHAPE_LISTS:
        for head in shapes.objects(None, predicate):
            found.update(_list_members(shapes, head))
    return {s for s in found if _is_shape_node(s)}


def _declares_target(shapes: Graph, shape: Node) -> bool:
    """Whether the shape names a target itself (whether or not any data node matches it)."""
    if any((shape, p, None) in shapes for p in (*_TARGET_PREDS, *_UNEVALUABLE_TARGETS)):
        return True
    return any((shape, RDF.type, c) in shapes for c in (RDFS.Class, OWL.Class))


def _nested(shapes: Graph, shape_nodes: set[Node]) -> set[Node]:
    """Shapes evaluated only through a referencing shape (see the module docstring).

    A shape is nested when it declares no target of its own, and either it is referenced by a shape-expecting
    parameter or it is a ``sh:property`` of shapes, and every shape that holds it through ``sh:property`` is nested
    too. A shape with a declared target that matches no data is never nested: it stays in ``shapes_without_targets``.
    """
    referenced = _referenced(shapes) & shape_nodes
    candidates = {s for s in shape_nodes if not _declares_target(shapes, s)}
    nested: set[Node] = set()
    changed = True
    while changed:
        changed = False
        for shape in sorted(candidates - nested, key=str):
            parents = set(shapes.subjects(SH.property, shape))
            if (parents or shape in referenced) and parents <= nested:
                nested.add(shape)
                changed = True
    return nested


def _severity(node: Node | None) -> str:
    name = str(node).rsplit("#", 1)[-1] if node is not None else "Violation"
    return name if name in _SEVERITIES else "Violation"


def _component(node: Node | None) -> str:
    return str(node).rsplit("#", 1)[-1] if node is not None else "Unknown"


def _read_results(report: Graph, label: _Labels, report_label: _Labels) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    # Only the report's own sh:result values: pyshacl also types the results it nests under sh:detail as
    # sh:ValidationResult, and counting those would count one finding twice.
    for res in sorted(set(report.objects(None, SH.result)), key=str):
        path = report.value(res, SH.resultPath)
        msg = report.value(res, SH.resultMessage)
        focus = report.value(res, SH.focusNode)
        source = report.value(res, SH.sourceShape)
        row: dict[str, Any] = {
            "shape": label(source) if source is not None else None,
            "focus_node": report_label(focus) if focus is not None else None,
            "path": report_label(path) if path is not None else None,
            "component": _component(report.value(res, SH.sourceConstraintComponent)),
            "severity": _severity(report.value(res, SH.resultSeverity)),
            "_focus": focus,
        }
        if msg is not None:
            row["message"] = str(msg)
        results.append(row)
    return results


def _ancestors(shapes: Graph, shape: Node) -> set[Node]:
    out: set[Node] = set()
    stack = [shape]
    while stack:
        for parent in shapes.subjects(SH.property, stack.pop()):
            if parent not in out:
                out.add(parent)
                stack.append(parent)
    return out


def _attribute(
    shapes: Graph, label: _Labels, results: list[dict[str, Any]], shape_nodes: set[Node]
) -> dict[str, list[dict[str, Any]]]:
    """Group results by source shape and roll them up to ancestor node shapes (via sh:property)."""
    ancestors = {label(s): [label(a) for a in _ancestors(shapes, s)] for s in shape_nodes}
    by_shape: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in results:
        for sid in (r["shape"], *ancestors.get(r["shape"], [])):
            by_shape[sid].append(r)
    return by_shape


def _run_pyshacl(data: Graph, shapes: Graph, ontology: Graph | None) -> tuple[Graph | None, str | None]:
    try:
        with _quiet_logging():
            _, report, _ = validate(
                _copy(data),
                shacl_graph=_copy(shapes),
                ont_graph=_copy(ontology) if ontology is not None and len(ontology) else None,
                inference="none",
                inplace=False,
                advanced=False,
                js=False,
                iterate_rules=False,
                meta_shacl=False,
                do_owl_imports=False,
                debug=False,
            )
    except Exception as exc:  # noqa: BLE001 - pyshacl raises many types on malformed shapes
        first = str(exc).splitlines()[0] if str(exc) else ""
        first = re.sub(r"'n[0-9a-f]{16,}'", "'<blank node>'", first)
        return None, f"shacl_validation_failed: {type(exc).__name__}: {first}"
    if not isinstance(report, Graph):
        return None, "shacl_validation_failed: no report graph"
    return report, None


def _empty_graph_summary() -> dict[str, Any]:
    return {
        "shape_count": 0,
        "node_shape_count": 0,
        "property_shape_count": 0,
        "shapes_with_targets": 0,
        "shape_coverage_rate": None,
        "target_node_count": 0,
        "conforming_node_count": 0,
        "violation_result_count": 0,
        "violating_node_count": 0,
        "violation_rate": None,
        "severity_distribution": dict.fromkeys(_SEVERITIES, 0),
        "constraint_component_distribution": {},
        "missing_property_count": 0,
        "invalid_value_count": 0,
        "excess_value_count": 0,
        **_bucket_stats([], set(), evaluated=False),
        "shapes_without_targets": [],
        "nested_shapes": [],
        "unevaluable_shapes": [],
        "skipped_constraints": [],
    }


_BUCKETS = (("missing_property", _MISSING), ("invalid_value", _INVALID), ("excess_value", _EXCESS))


def _bucket_stats(results: list[dict[str, Any]], targets: set[Node], *, evaluated: bool) -> dict[str, Any]:
    """Distinct target focus nodes with >= 1 violation per bucket, and their share of the targets."""
    out: dict[str, Any] = {}
    for name, components in _BUCKETS:
        nodes = {r["_focus"] for r in results if r["component"] in components and r["_focus"] in targets}
        out[f"{name}_node_count"] = len(nodes)
        out[f"{name}_rate"] = len(nodes) / len(targets) if targets and evaluated else None
    return out


def _sort_key(v: dict[str, Any]) -> tuple[str, ...]:
    return tuple(str(v.get(k) or "") for k in ("shape", "focus_node", "path", "component", "severity", "message"))


def _shape_entry(  # noqa: PLR0913
    targets: set[Node],
    results: list[dict[str, Any]],
    *,
    kind: str,
    nested: bool,
    unevaluable: bool,
    failed: bool,
) -> dict[str, Any]:
    violating = {r["_focus"] for r in results if r["_focus"] in targets}
    sev = Counter(r["severity"] for r in results)
    if unevaluable or failed:
        status = "not_evaluable"
    elif nested:
        status = "not_applicable"
    elif not targets:
        status = "not_observed"
    elif results:
        status = "observed_invalid"
    else:
        status = "observed_valid"
    evaluated = status not in ("not_evaluable", "not_applicable")
    return {
        "kind": kind,
        "nested": nested,
        "target_node_count": len(targets),
        "conforming_node_count": len(targets) - len(violating) if evaluated else None,
        "violation_result_count": len(results),
        "violating_node_count": len(violating) if evaluated else None,
        "violation_rate": len(violating) / len(targets) if targets and evaluated else None,
        "severity_distribution": {s: sev.get(s, 0) for s in _SEVERITIES},
        "status": status,
        **_bucket_stats(results, targets, evaluated=evaluated),
    }


def _graph_summary(
    entries: dict[str, dict[str, Any]], results: list[dict[str, Any]], targets: set[Node], *, failed: bool
) -> dict[str, Any]:
    """Graph-level numbers. Shape counts leave nested shapes out; result and node counts are kept apart."""
    own = {k: e for k, e in entries.items() if not e["nested"]}
    violating = {r["_focus"] for r in results if r["_focus"] in targets}
    comp = Counter(r["component"] for r in results)
    sev = Counter(r["severity"] for r in results)
    with_targets = sum(1 for e in own.values() if e["target_node_count"] > 0)
    return {
        "shape_count": len(own),
        "node_shape_count": sum(1 for e in own.values() if e["kind"] == "node"),
        "property_shape_count": sum(1 for e in own.values() if e["kind"] == "property"),
        "shapes_with_targets": with_targets,
        "shape_coverage_rate": with_targets / len(own) if own else None,
        "target_node_count": len(targets),
        "conforming_node_count": None if failed else len(targets) - len(violating),
        "violation_result_count": len(results),
        "violating_node_count": None if failed else len(violating),
        "violation_rate": len(violating) / len(targets) if targets and not failed else None,
        "severity_distribution": {s: sev.get(s, 0) for s in _SEVERITIES},
        "constraint_component_distribution": dict(sorted(comp.items())),
        "missing_property_count": sum(n for c, n in comp.items() if c in _MISSING),
        "invalid_value_count": sum(n for c, n in comp.items() if c in _INVALID),
        "excess_value_count": sum(n for c, n in comp.items() if c in _EXCESS),
        "shapes_without_targets": sorted(k for k, e in own.items() if e["target_node_count"] == 0),
        "nested_shapes": sorted(k for k, e in entries.items() if e["nested"]),
        "unevaluable_shapes": sorted(k for k, e in entries.items() if e["status"] == "not_evaluable"),
        **_bucket_stats(results, targets, evaluated=not failed),
    }


def profile_shapes(data: Graph, shapes: Graph, *, ontology: Graph | None = None) -> dict[str, Any]:
    """Profile SHACL ``shapes`` against ``data``; inputs are never mutated."""
    shape_nodes = _find_shapes(shapes)
    if not shape_nodes:
        return {"shapes": {}, "graph": _empty_graph_summary(), "violations": [], "violations_truncated": False}

    label = _Labels(shapes)
    ont = ontology if ontology is not None else Graph()
    targets = _all_targets(shapes, data, ont, shape_nodes)
    report, error = _run_pyshacl(data, shapes, ontology)

    results: list[dict[str, Any]] = []
    if report is not None:
        results = _read_results(report, label, _Labels(report))
        # pyshacl may re-mint blank nodes: map result focus nodes back by label
    by_shape = _attribute(shapes, label, results, shape_nodes)

    skipped: list[dict[str, str]] = []
    unevaluable: set[str] = set()
    for s in shape_nodes:
        for p in _UNEVALUABLE_PREDS:
            if (s, p, None) in shapes:
                skipped.append({"shape": label(s), "construct": _component(p)})
                unevaluable.add(label(s))

    nested = _nested(shapes, shape_nodes)
    entries = {
        label(s): _shape_entry(
            targets[s],
            by_shape.get(label(s), []),
            kind="property" if (s, SH.path, None) in shapes else "node",
            nested=s in nested,
            unevaluable=label(s) in unevaluable,
            failed=error is not None,
        )
        for s in shape_nodes
    }
    ordered = dict(sorted(entries.items()))
    all_targets: set[Node] = set().union(*targets.values())
    graph_summary = {
        **_graph_summary(ordered, results, all_targets, failed=error is not None),
        "skipped_constraints": sorted(skipped, key=lambda d: (d["shape"], d["construct"])),
    }

    samples = sorted(({k: v for k, v in r.items() if k != "_focus"} for r in results), key=_sort_key)
    out: dict[str, Any] = {
        "shapes": ordered,
        "graph": graph_summary,
        "violations": samples[:MAX_VIOLATIONS],
        "violations_truncated": len(samples) > MAX_VIOLATIONS,
    }
    if error is not None:
        out["error"] = error
    return out


__all__ = ["MAX_VIOLATIONS", "profile_shapes"]
