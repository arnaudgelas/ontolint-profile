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
  optional ontology), implicit class targets (shape that is also an ``rdfs:Class`` or
  ``owl:Class``, or an instance of any subclass of these in the shapes graph), ``sh:targetNode``,
  ``sh:targetSubjectsOf``, ``sh:targetObjectsOf``.
* A property shape reached through ``sh:property`` also has the focus nodes its parents hand it (SHACL 1.0, section
  4.7.2): the parent's focus nodes when the parent is a node shape, its value nodes (the values of its ``sh:path``)
  when the parent is a property shape. A shape's ``target_node_count`` counts all of these.
* Status: ``observed_valid`` / ``observed_invalid`` need at least one target. A shape
  with zero targets is ``not_observed`` (never "conforming").
* ``sh:sparql`` constraints (SHACL-SPARQL, section 5) are run by pyshacl, so their shapes are evaluated like any other.
  The SPARQL in a shapes graph is executed on the data.
* ``not_evaluable``: the shape was not fully checked. pyshacl is run without the Advanced Features and JavaScript, so it
  ignores ``sh:js``, ``sh:expression``, ``sh:values``, a ``sh:qualifiedValueShape`` on a node shape and any
  ``sh:`` property it does not know (a misspelling, or a constraint of a later SHACL version); a SPARQL query (of
  ``sh:sparql`` or of the validator a custom constraint component uses on that shape) cannot read ``$shapesGraph``, nor
  call a function rdflib has no implementation for, such as one the shapes graph declares, so the results of that
  constraint on that shape are all dropped, being possibly made up; it backs out of recursive shapes after a few levels,
  so shapes they hand nodes to through ``sh:property`` are not fully checked either; and it skips a shape with an
  ill-formed ``sh:deactivated``. It treats all of these as conforming. Where a custom constraint component leaves
  pyshacl a choice (validators of one role that differ, or several values for one parameter), it takes any one, so what
  it reports can differ from run to run: the results of that component on that shape are dropped too. A shape that
  depends on such a shape (``sh:property``, ``sh:node``, ``sh:not``, ...) is not fully checked either. Where the
  dependency is negated (``sh:not``, ``sh:xone``, ``sh:qualifiedMaxCount``), that pass can turn into a failure that was
  never established. All results of that component of that shape are then dropped, also any that would have held anyway
  (the report does not tell them apart), and the shape is listed in ``skipped_constraints`` as
  ``negated_unevaluated_shape``, whether or not there was a result to drop. A shape with a custom ``sh:target`` is also
  ``not_evaluable``, because which nodes it selects is unknown, and so are the shapes it hands nodes to through
  ``sh:property``; the nodes its other targets select are checked.
* ``sh:rule`` is not applied either, but it adds triples and checks none, so the verdict on the triples as given is
  complete. The shape is evaluated and listed in ``shapes_with_unapplied_rules``. A shapes graph whose verdict needs the
  rules says so with ``sh:entailment sh:Rules`` (SHACL-AF, "The sh:Rules Entailment Regime"), which is refused.
* At graph level a node conforms only if every shape that targets it was checked in full. A node with a finding does
  not conform, however it was checked. The other nodes targeted by a shape that was not checked in full have no verdict:
  they are left out of the node counts and rates, and counted in ``unevaluated_node_count``.
* When validation yields no report (pyshacl raises, or returns no report graph, or the shapes graph asks for an
  entailment regime with ``sh:entailment``, which is not supported), everything read from the report is
  ``None``: counts, rates, distributions, ``violations`` and ``violations_truncated`` (never 0, ``[]`` or ``False``,
  which would say that a report was read), and ``unevaluated_node_count`` with it. Excluded shapes keep their zeros.
  Target and shape counts are discovered here, without pyshacl, and stay: they are not a count of validated nodes.
* Violations are attributed to ``sh:sourceShape``, and to a shape above it (through ``sh:property``) only for the
  focus nodes that shape hands down: a property shape shared by several shapes does not make all of them fail. pyshacl
  reports one copy of a result for each way a focus node is reached, so an ancestor gets the copies of its own
  evaluations only. Results whose source shape is not a shape found in the graph (e.g. nested) still count at graph
  level.
* Violating nodes are a shape's focus nodes that have a result, or that lead through ``sh:property`` paths to a value
  node that has one: a target whose value fails does not conform. At graph level they are target nodes.
* pyshacl validates the data mixed with the ontology's axioms and named individuals, so results are traced through
  that graph. The targets reported are the data's: a result on a node only the ontology types is counted as a
  result, and the node is not in any target count.
* From a recursive shape downwards, evaluations cannot be counted: an ancestor gets every copy, which can over-count.
  A result that cannot be traced at all is attributed to every shape above its source shape, so that none of them
  reads as valid by mistake.
* Units: ``violation_result_count`` counts SHACL validation results (one per violated
  constraint, focus node and value); ``violating_node_count`` counts distinct nodes with at least one
  result (see above), and ``violation_rate`` is ``violating_node_count / target_node_count``.
* Nested shapes: a shape reached only as the value of ``sh:node``, ``sh:not``,
  ``sh:qualifiedValueShape`` or a member of ``sh:and`` / ``sh:or`` / ``sh:xone`` (or as a
  ``sh:property`` of such a shape), and declaring no target of its own, is evaluated by pyshacl as
  part of the shape that references it; its focus nodes are that shape's focus or value nodes,
  and its results are reported on the referencing shape. It is ``nested``, its status is
  ``not_applicable``, and it is left out of ``shape_count``, of the coverage rate and of
  ``shapes_without_targets``, because "no target" would wrongly suggest an inactive shape.
* Deactivated shapes (SHACL 1.0, section 2.1.5): all nodes conform to a shape with ``sh:deactivated true``, so nothing
  is checked by it. It, and every shape pyshacl reaches only through it, is ``excluded_by_scope``, listed in
  ``excluded_shapes`` and left out of the shape counts, the coverage rate and the graph-level node counts; its targets
  are not inherited by its property shapes. A shape that uses it (``sh:node``, ``sh:not``, ...) is evaluated as SHACL
  says, with every node conforming to the deactivated one.
* ``sh:deactivated`` must be an ``xsd:boolean``. pyshacl applies Python truthiness to any literal, so it silently skips
  a shape whose value is the string ``"false"``. Such a shape, and what is reached only through it, is
  ``not_evaluable`` and left out of the graph-level node counts.
"""

from __future__ import annotations

import hashlib
import logging
import re
import sys
import warnings
from collections import Counter, defaultdict
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping
from collections.abc import Collection as Collection_
from contextlib import contextmanager
from functools import cache, partial
from types import SimpleNamespace
from typing import Any, cast

from pyshacl import validate  # pyright: ignore[reportUnknownVariableType]  # pyshacl is partly untyped
from pyshacl.errors import ReportableRuntimeError, ShapeLoadError, ShapeRecursionWarning
from pyshacl.helper.expression_helper import value_nodes_from_path  # pyright: ignore[reportUnknownVariableType]  # pyshacl is partly untyped
from pyshacl.helper.sparql_query_helper import SPARQLQueryHelper
from pyshacl.rdfutil.inoculate import inoculate
from rdflib import RDF, RDFS, XSD, Graph, Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, SH
from rdflib.plugins.sparql.algebra import (
    translatePName,
    translatePrologue,
    traverse,  # pyright: ignore[reportUnknownVariableType]  # rdflib leaves its argument untyped
)
from rdflib.plugins.sparql.operators import _CUSTOM_FUNCTIONS  # pyright: ignore[reportPrivateUsage]  # no public list
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue
from rdflib.term import BNode, Node

from ._blank_labels import BlankLabels, whole_surroundings
from ._isolation import no_external_access
from ._pyshacl_state import private_state
from ._pyshacl_values import every_value_counts
from ._quiet import quiet_loggers
from ._strings import plain_strings, plain_strings_in_shapes
from .xsd import INT_BOUNDS, PROCESS_STATE_LOCK, boolean_value, is_ill_typed

MAX_VIOLATIONS = 100
# Asks for nothing beyond the triples as given, which is how a SPARQL engine without inference reads any graph.
_SIMPLE_ENTAILMENT = "http://www.w3.org/ns/entailment/Simple"
_RECURSION_PASSES = 6  # pyshacl backs out of a recursive shape before this many levels
_SEVERITIES = ("Info", "Violation", "Warning")
_TARGET_PREDS = (SH.targetClass, SH.targetNode, SH.targetSubjectsOf, SH.targetObjectsOf)
_UNRUN_PREDS = (SH.js, SH.expression, URIRef(f"{SH}values"))  # constraints pyshacl ignores as it is run here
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
# The other terms of SHACL 1.0 and the SHACL Advanced Features that are properties. On a shape they add no check of
# their own, or are looked at elsewhere in this module (_UNRUN_PREDS, _UNEVALUABLE_TARGETS).
_OTHER_TERMS = frozenset(
    {
        "alternativePath", "annotationProperty", "annotationValue", "annotationVarName", "ask", "condition", "conforms",
        "construct", "deactivated", "declare", "defaultValue", "description", "detail", "entailment", "expression",
        "filterShape", "focusNode", "group", "intersection", "inversePath", "js", "jsFunctionName", "jsLibrary",
        "jsLibraryURL", "labelTemplate", "message", "name", "namespace", "nodeValidator", "nodes", "object",
        "oneOrMorePath", "optional", "order", "parameter", "path", "predicate", "prefix", "prefixes",
        "propertyValidator", "result", "resultAnnotation", "resultMessage", "resultPath", "resultSeverity",
        "returnType", "rule", "select", "severity", "shapesGraph", "shapesGraphWellFormed", "sourceConstraint",
        "sourceConstraintComponent", "sourceShape", "subject", "suggestedShapesGraph", "target", "targetClass",
        "targetNode", "targetObjectsOf", "targetSubjectsOf", "union", "update", "validator", "value", "values",
        "zeroOrMorePath", "zeroOrOnePath",
    }
)  # fmt: skip


@contextmanager
def _quiet_logging() -> Generator[None]:
    with quiet_loggers(_LOGGERS, logging.CRITICAL + 1, off=True):
        yield


def _copy(g: Graph | None) -> Graph:
    out = Graph()
    if g is not None:
        for triple in g:
            out.add(triple)
    return out


# What the instances of these are for decides what is checked. pyshacl reads the type itself, and for the first and the
# last also its direct subclasses.
_FOLLOWED_CLASSES = (RDFS.Class, OWL.Class, SH.ConstraintComponent, SH.NodeShape, SH.PropertyShape)


def _can_be_stated(shapes: Graph, node: Node, cls: Node) -> bool:
    """Whether pyshacl accepts ``node`` as an instance of ``cls``. It refuses the whole shapes graph for one that is not
    well-formed, also when nothing uses it, so such a node is left as it is."""
    if cls == SH.ConstraintComponent:
        return (node, SH.parameter, None) in shapes
    paths = len(set(shapes.objects(node, SH.path)))
    if cls == SH.NodeShape:
        return not paths
    return cls != SH.PropertyShape or paths == 1


def _with_inherited_types(shapes: Graph) -> Graph:
    """``shapes``, or a copy that states the types of :data:`_FOLLOWED_CLASSES` which follow from ``rdfs:subClassOf``.

    An instance in SHACL is one of any subclass, however many steps down (SHACL 1.0, section 1.1). Stated, the type is
    seen alike by this module and by pyshacl.
    """
    inherited: set[tuple[Node, Node, Node]] = set()
    for cls in _FOLLOWED_CLASSES:
        for subclass in _subclass_closure([shapes], cls) - {cls}:
            instances = set(shapes.subjects(RDF.type, subclass))
            inherited.update((node, RDF.type, cls) for node in instances if _can_be_stated(shapes, node, cls))
    if all(triple in shapes for triple in inherited):
        return shapes
    out = _copy(shapes)
    for triple in inherited:
        out.add(triple)
    return out


def _canon(g: Graph, node: Node) -> str:
    """Blank-node-independent description of ``node`` (cycle-guarded).

    Without recursion: each cell of a list is one level, and Python allows about a thousand.
    """
    if not isinstance(node, BNode):
        return node.n3()
    above: set[Node] = {node}  # the nodes on the way down to the current one
    # for each of them: the node, the text before its description, the links still to describe, and those described
    levels: list[tuple[Node, str, Iterator[tuple[Node, Node]], list[str]]] = [(node, "", g.predicate_objects(node), [])]
    while True:
        current, before, links, parts = levels[-1]
        for p, o in links:
            if isinstance(o, BNode) and o not in above:
                above.add(o)
                levels.append((o, f"{p.n3()}=", g.predicate_objects(o), []))
                break
            parts.append(f"{p.n3()}={'[cycle]' if isinstance(o, BNode) else o.n3()}")
        else:
            levels.pop()
            above.remove(current)
            text = f"{before}[{';'.join(sorted(parts))}]"
            if not levels:
                return text
            levels[-1][3].append(text)


def _blank_id(g: Graph, node: BNode) -> str:
    """``_:`` and a hash of what is written below ``node``."""
    return "_:" + hashlib.sha1(_canon(g, node).encode(), usedforsecurity=False).hexdigest()[:12]


class _Labels:
    """Stable string ids for nodes: URI string, or ``_:`` + content hash for blank nodes.

    Nodes with the same content are numbered: ``-2``, ``-3``. Those in ``nodes`` come first, in an order that depends on
    what surrounds them in the graph at any distance, such as the shape that refers to them, and not on the ids the
    parser made up.
    """

    def __init__(self, g: Graph, nodes: Iterable[Node] = ()) -> None:
        self._g = g
        self._cache: dict[Node, str] = {}
        self._used: Counter[str] = Counter()
        blank = [node for node in nodes if isinstance(node, BNode)]
        if blank:
            surroundings = whole_surroundings(g)
            for node in sorted(blank, key=lambda n: surroundings.get(n, "")):
                self(node)

    def __call__(self, node: Node) -> str:
        if not isinstance(node, BNode):
            return str(node)
        if node not in self._cache:
            base = _blank_id(self._g, node)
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

    What a constraint component or a function declares with ``sh:parameter`` is left out (see ``_declarations``).
    """
    found: set[Node] = set()
    for t in (SH.NodeShape, SH.PropertyShape):
        found.update(shapes.subjects(RDF.type, t))
    for p in (*_TARGET_PREDS, *_UNEVALUABLE_TARGETS, *_PARAMETERS, SH.path):
        found.update(shapes.subjects(p, None))
    found.update(shapes.objects(None, SH.property))
    found |= _referenced(shapes)
    found = {s for s in found if _is_shape_node(s)}
    return found - _declarations(shapes, found)


def _declarations(shapes: Graph, found: set[Node]) -> set[Node]:
    """The members of ``found`` that only describe the parameters of a constraint component or function.

    A ``sh:parameter`` value has a ``sh:path`` and can have constraints, but they are about the values a shape gives the
    parameter: no data is validated against it (SHACL 1.0, section 6.2.1). The same goes for the anonymous or untyped
    shapes it refers to. One that has a target, or that another shape uses, is a shape as well.
    """
    parameters = {p for p in shapes.objects(None, SH.parameter) if p in found and not _declares_target(shapes, p)}
    if not parameters:
        return set()
    refs = _references(shapes, found)
    described = _reach(refs, parameters, lambda _: True)
    in_their_own_right = {
        s
        for s in described - parameters
        if _declares_target(shapes, s)
        or (isinstance(s, URIRef) and any((s, RDF.type, t) in shapes for t in (SH.NodeShape, SH.PropertyShape)))
    }
    return described - _reach(refs, (found - described) | in_their_own_right, lambda _: True)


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


class _ValueNodes:
    """Value nodes of a shape for a focus node (SHACL 1.0, section 2): what its ``sh:property`` shapes are given.

    Paths are evaluated by pyshacl's own function, on the graph pyshacl validates, so the focus nodes here are the
    ones pyshacl used.
    """

    def __init__(self, shapes: Graph, graph: Graph) -> None:
        self._shapes = shapes
        self._graph = graph
        self._cache: dict[tuple[Node, Node], set[Node]] = {}

    def __call__(self, shape: Node, focus: Node) -> set[Node]:
        path = self._shapes.value(shape, SH.path)
        if path is None:
            return {focus}
        if (shape, focus) not in self._cache:
            sg: Any = SimpleNamespace(graph=self._shapes)  # the function reads only the shapes graph from it
            try:
                found: set[Node] = set(cast("set[Node]", value_nodes_from_path(sg, focus, path, self._graph)))
            except (ReportableRuntimeError, ShapeLoadError, StopIteration, ValueError):
                found = set()  # an ill-formed path: pyshacl fails on it too, and reports why
            self._cache[shape, focus] = found
        return self._cache[shape, focus]


def _failure(exc: Exception) -> str:
    first = str(exc).splitlines()[0] if str(exc) else ""
    first = re.sub(r"'n[0-9a-f]{16,}'", "'<blank node>'", first)
    return f"shacl_validation_failed: {type(exc).__name__}: {first}"


def _unsupported_entailment(shapes: Graph) -> str | None:
    """Why validation must fail when the shapes graph asks for inferred triples (SHACL 1.0, section 1.5).

    A processor that does not support a requested regime "MUST signal a failure": results on the triples as given would
    pass for results under that regime. pyshacl ignores the request.
    """
    asked = set(shapes.objects(None, SH.entailment)) - {URIRef(_SIMPLE_ENTAILMENT)}
    # the id of a blank node differs from run to run
    regimes = sorted({"a blank node" if isinstance(regime, BNode) else f"<{regime}>" for regime in asked})
    if not regimes:
        return None
    return (
        f"shacl_validation_failed: sh:entailment {', '.join(regimes)} is not supported; "
        "to validate the triples as given, remove sh:entailment from the shapes graph"
    )


def _validated_graph(data: Graph, ontology: Graph) -> tuple[Graph, str | None]:
    """The data plus the ontology's axioms and named individuals, as pyshacl would mix them for ``ont_graph``.

    Built once and handed to pyshacl, so that what is validated and what results are traced through are one graph,
    blank nodes of the ontology included. An ontology pyshacl cannot mix in (a cyclic RDF list) is an error of this
    section, returned with the data alone.
    """
    if not len(ontology):
        return data, None
    try:
        with _quiet_logging():
            return inoculate(cast("Any", _copy(data)), ontology), None
    except Exception as exc:  # noqa: BLE001 - pyshacl raises many types on a malformed ontology
        return data, _failure(exc)


def _all_targets(
    shapes: Graph,
    own: dict[Node, set[Node]],
    states: dict[Node, str],
    not_run: set[Node],
    values: _ValueNodes,
) -> dict[Node, set[Node]]:
    """Focus nodes per shape: its own targets and what its ``sh:property`` parents hand it.

    A deactivated parent (``off``) hands down nothing. A shape pyshacl runs also inherits nothing from a parent it
    does not run (``not_run``): those nodes were never checked against it.
    """
    off = {s for s, state in states.items() if state == "off"}
    children = {s: [c for c in shapes.objects(s, SH.property) if c in states] for s in states}

    def closure(blocked: set[Node]) -> dict[Node, set[Node]]:
        # A least fixed point, not a walk of the paths to each shape: with recursive shapes such a walk depends on
        # the order shapes are visited in, which changes from run to run.
        found = {s: set(own.get(s, ())) for s in states}
        todo = [(s, f) for s, nodes in found.items() for f in nodes]
        while todo:
            shape, focus = todo.pop()
            if shape in blocked:
                continue
            for child in children[shape]:
                new = values(shape, focus) - found[child]
                found[child] |= new
                todo.extend((child, node) for node in new)
        return found

    declared, checked = closure(off), closure(off | not_run)
    return {s: declared[s] if s in not_run else checked[s] for s in states}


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


def _deactivation(shapes: Graph, shape: Node) -> str:
    """``on`` (pyshacl evaluates the shape), ``off`` (deactivated) or ``invalid`` (skipped for an ill-formed value)."""
    values = set(shapes.objects(shape, SH.deactivated))
    if not values:
        return "on"
    value = next(iter(values))
    if len(values) > 1 or not isinstance(value, Literal):
        return "invalid"
    if value.datatype == XSD.boolean and not value.ill_typed:
        return "off" if value.value else "on"
    # pyshacl tests bool(value.value): whatever it skips must not be reported as evaluated
    return "invalid" if value.value else "on"


def _has_active_rule(shapes: Graph, shape: Node) -> bool:
    return any(_deactivation(shapes, rule) != "off" for rule in shapes.objects(shape, SH.rule))


def _is_disjoint(shapes: Graph, shape: Node) -> bool:
    """``sh:qualifiedValueShapesDisjoint`` as pyshacl reads it: only a boolean true counts, not the string "false"."""
    values = shapes.objects(shape, SH.qualifiedValueShapesDisjoint)
    return any(isinstance(v, Literal) and v.value is True for v in values)


def _value_shapes_beside(shapes: Graph) -> Callable[[Node], set[Node]]:
    """The ``sh:qualifiedValueShape`` values declared under one parent, read once: a parent can have very many."""

    @cache
    def of_parent(parent: Node) -> set[Node]:
        return {v for p in shapes.objects(parent, SH.property) for v in shapes.objects(p, SH.qualifiedValueShape)}

    return of_parent


def _references(shapes: Graph, shape_nodes: set[Node]) -> dict[Node, set[Node]]:
    """The shapes pyshacl consults while it evaluates each shape."""
    beside = _value_shapes_beside(shapes)
    out: dict[Node, set[Node]] = {}
    for shape in shape_nodes:
        refs: set[Node] = set()
        for predicate in (SH.property, *_SHAPE_VALUED, SH["not"]):
            refs.update(shapes.objects(shape, predicate))
        for predicate in _SHAPE_LISTS:
            for head in shapes.objects(shape, predicate):
                refs.update(_list_members(shapes, head))
        # a disjoint qualified shape also consults its siblings' value shapes, even those of deactivated siblings
        # (a shape's own value shapes are among them, and referenced already)
        if _is_disjoint(shapes, shape):
            for parent in shapes.subjects(SH.property, shape):
                refs |= beside(parent)
        out[shape] = refs & shape_nodes
    return out


def _reach(refs: dict[Node, set[Node]], starts: Iterable[Node], expand: Callable[[Node], bool]) -> set[Node]:
    """``starts`` and everything referenced from them, following the references of the nodes ``expand`` accepts."""
    seen = set(starts)
    stack = list(seen)
    while stack:
        current = stack.pop()
        if expand(current):
            new = refs[current] - seen
            seen |= new
            stack.extend(new)
    return seen


def _not_run(shapes: Graph, states: dict[Node, str]) -> tuple[set[Node], set[Node]]:
    """Shapes pyshacl never evaluates, as (excluded because deactivated, not evaluable because ill-formed).

    A shape is live when it is active and either a root (it declares a target, or nothing references it) or referenced
    by a live shape. It is not run when its own state says so, or when it is reached from such a shape and not live.
    """
    refs = _references(shapes, set(states))
    referenced: set[Node] = set[Node]().union(*refs.values())
    roots = [n for n, state in states.items() if state == "on" and (_declares_target(shapes, n) or n not in referenced)]
    live = _reach(refs, roots, lambda n: states[n] == "on")

    def dead_from(state: str) -> set[Node]:
        own = {n for n in states if states[n] == state}
        return own | (_reach(refs, own, lambda n: n in own or n not in live) - live)

    off = {n for n, state in states.items() if state == "off"}
    broken = dead_from("invalid") - off
    return dead_from("off") - broken, broken


# How the verdict of a shape depends on a shape it references: a failure there is a failure here (SAME), a pass there is
# a failure here (FLIP), or either (BOTH).
_SAME, _FLIP, _BOTH = "same", "flip", "both"


def _qualifies_a_node_shape(shapes: Graph, shape: Node) -> bool:
    """``sh:qualifiedValueShape`` without ``sh:path``: pyshacl ignores it there, with no more than a warning."""
    return (shape, SH.qualifiedValueShape, None) in shapes and (shape, SH.path, None) not in shapes


def _unknown_parameters(shapes: Graph, shape_nodes: Iterable[Node]) -> dict[Node, set[str]]:
    """Properties of a shape in the SHACL namespace that neither SHACL 1.0 nor its Advanced Features define.

    A misspelling (``sh:minCout``) or a constraint of a later SHACL version (``sh:memberShape``). pyshacl passes over
    it without a word, so the check its author meant was never made.
    """
    known = {str(p) for p in _PARAMETERS} | {f"{SH}{name}" for name in _OTHER_TERMS}
    known |= {str(path) for _, _, paths in _custom_components(shapes) for path in paths}
    out: dict[Node, set[str]] = {}
    for shape in shape_nodes:
        names = {str(p) for p in shapes.predicates(shape) if str(p).startswith(str(SH))} - known
        if names:
            out[shape] = {name.removeprefix(str(SH)) for name in names}
    return out


def _custom_components(shapes: Graph) -> list[tuple[Node, list[Node], list[Node]]]:
    """SPARQL-based constraint components (SHACL 1.0, section 6), with their mandatory and all parameter paths."""
    found = set(shapes.subjects(RDF.type, SH.ConstraintComponent))
    for subclass in shapes.subjects(RDFS.subClassOf, SH.ConstraintComponent):
        found.update(shapes.subjects(RDF.type, subclass))
    out: list[tuple[Node, list[Node], list[Node]]] = []
    for component in found:
        if str(component).startswith(str(SH)):
            continue
        mandatory: list[Node] = []
        paths: list[Node] = []
        for parameter in shapes.objects(component, SH.parameter):
            optional = any(getattr(v, "value", None) for v in shapes.objects(parameter, SH.optional))
            for path in shapes.objects(parameter, SH.path):
                paths.append(path)
                if not optional:
                    mandatory.append(path)
        out.append((component, mandatory, paths))
    return out


def _validators(shapes: Graph, component: Node, *, property_shape: bool) -> set[Node]:
    """The validators pyshacl may use for ``component`` on such a shape.

    It takes one for the kind of shape (``sh:propertyValidator``, ``sh:nodeValidator``), else a ``sh:validator``; where
    there are several of the kind it takes any one of them.
    """
    of_node = set(shapes.objects(component, SH.nodeValidator))
    of_property = set(shapes.objects(component, SH.propertyValidator))
    specific = of_property if property_shape else of_node
    return specific or set(shapes.objects(component, SH.validator)) - of_node - of_property


def _validator_queries(shapes: Graph, validators: set[Node]) -> list[tuple[Node, Node]]:
    """(validator, query) for the query pyshacl reads from each validator."""
    out: list[tuple[Node, Node]] = []
    for validator in validators:
        types = set(shapes.objects(validator, RDF.type))
        if SH.SPARQLSelectValidator in types:
            predicate = SH.select
        elif SH.SPARQLAskValidator in types or (validator, SH.select, None) not in shapes:
            predicate = SH.ask
        else:
            predicate = SH.select
        out.extend((validator, query) for query in shapes.objects(validator, predicate))
    return out


def _local_name(path: Node) -> str:
    """The name pyshacl binds a parameter's value to."""
    text = str(path)
    hash_at = text.find("#")
    return text[hash_at + 1 :] if hash_at > 0 else text[text.rfind("/") + 1 :]


def _left_to_chance(shapes: Graph, shape: Node, paths: list[Node], validators: set[Node]) -> bool:
    """Whether pyshacl has a choice that can change what a custom component reports on ``shape``.

    It takes any one of the validators of the selected role, and any one of the values the shape gives a parameter
    (parameters with one local name share a binding). Which one it takes changes from run to run (#191). Validators
    that differ only in their messages give the same verdicts.
    """
    bound: dict[str, set[Node]] = defaultdict(set)
    for path in paths:
        bound[_local_name(path)].update(shapes.objects(shape, path))
    if any(len(values) > 1 for values in bound.values()):
        return True
    return len({frozenset((p, o) for p, o in shapes.predicate_objects(v) if p != SH.message) for v in validators}) > 1


def _called_functions(query: str, namespaces: dict[str, Any]) -> set[Node]:
    """The IRIs ``query`` calls as functions, read by rdflib's own parser."""
    called: set[Node] = set()

    def collect(node: object) -> None:
        if isinstance(node, CompValue) and node.name == "Function":
            called.add(cast("Node", node["iri"]))

    parsed: Any = parseQuery(query)
    prologue = translatePrologue(parsed[0], None, namespaces)
    traverse(traverse(parsed[1], visitPost=partial(translatePName, prologue=prologue)), visitPost=collect)
    return called


@cache
def _detects_calls() -> bool:
    """Whether ``_called_functions`` still finds a call.

    A release of rdflib that parses otherwise would find none and make every query look runnable; then none is trusted.
    """
    probe = URIRef("urn:ontolint:probe")
    return _called_functions(f"SELECT * {{ FILTER({probe.n3()}()) }}", {}) == {probe}


def _runs(shapes: Graph, holder: Node, query: str, *, property_shape: bool) -> bool:
    """Whether every function ``query`` calls is one rdflib can call.

    The query is parsed as it is executed: with the ``sh:prefixes`` of ``holder``, read by pyshacl's own code, and the
    prefixes rdflib binds on any graph (those of the data file do not reach the graph pyshacl is given). A call to
    anything else errors in every solution. That can hide a result (``FILTER``) or make one up (``FILTER NOT EXISTS``,
    ``ASK``). A query that cannot be read here counts as not run.
    """
    try:
        owner: Any = SimpleNamespace(sg=SimpleNamespace(graph=shapes))  # all the helper reads of a shape here
        helper = SPARQLQueryHelper(owner, holder, query)
        helper.collect_prefixes()
        if property_shape:  # pyshacl writes the path into the text; any IRI parses the same
            query = helper.bind_path_regex.sub(r"\g<1><urn:path>", query)
        with PROCESS_STATE_LOCK, _quiet_logging(), warnings.catch_warnings():
            warnings.simplefilter("ignore")
            text = helper.apply_prefixes(query)  # pyright: ignore[reportUnknownMemberType]  # untyped
            called = _called_functions(text, dict(Graph().namespaces()))
            return _detects_calls() and all(function in _CUSTOM_FUNCTIONS for function in called)
    except Exception:  # noqa: BLE001 - whatever cannot be read cannot be said to run
        return False


# In place of a query that reads $shapesGraph: nothing to report. The verdict is withheld whatever it answers.
_EMPTY_QUERIES = {SH.select: "SELECT $this WHERE { FILTER(false) }", SH.ask: "ASK { }"}


_SHAPES_GRAPH = re.compile(r"[$?]shapesGraph(?!\w)")


def _reads_shapes_graph(query: Node) -> bool:
    """Whether ``query`` has the variable ``$shapesGraph``, or one that pyshacl takes for it (``$shapesGraphs``).

    pyshacl refuses it, and the whole validation, only after a space, a brace or a parenthesis. Elsewhere, as in
    ``FILTER(?g!=$shapesGraph)``, it runs the query with the variable unbound, which can hide a result or make one up.
    """
    text = str(query)
    return any(p.search(text) for p in (_SHAPES_GRAPH, SPARQLQueryHelper.bind_sg_regex))


def _without_shapes_graph(shapes: Graph) -> Graph:
    """``shapes`` for pyshacl, which has no value for ``$shapesGraph`` (SHACL 1.0, section 5.3.2, makes it optional)."""
    out = _copy(shapes)
    for predicate, empty in _EMPTY_QUERIES.items():
        for holder, query in shapes.subject_objects(predicate):
            if _reads_shapes_graph(query):
                out.remove((holder, predicate, query))
                out.add((holder, predicate, Literal(empty)))
    return out


# (shape, constraint component, sh:sparql constraint or None): what identifies the results of one query on one shape
_Query = tuple[Node, Node, Node | None]


def _query_check(shapes: Graph) -> Callable[[list[tuple[Node, Node]], bool], str | None]:
    """A function that says why pyshacl cannot run some (holder, query) pairs on a kind of shape, if it cannot."""

    @cache
    def runs(holder: Node, query: Node, property_shape: bool) -> bool:  # noqa: FBT001 - a cache key
        return _runs(shapes, holder, str(query), property_shape=property_shape)

    def unrun(queries: list[tuple[Node, Node]], property_shape: bool) -> str | None:  # noqa: FBT001
        if any(_reads_shapes_graph(query) for _, query in queries):
            return "sparql_shapes_graph"
        return None if all(runs(holder, query, property_shape) for holder, query in queries) else "sparql_function"

    return unrun


def _unrun_queries(shapes: Graph, shape_nodes: Iterable[Node]) -> dict[_Query, str]:
    """The queries whose results cannot be trusted, each with the reason listed in ``skipped_constraints``.

    ``sparql_shapes_graph``: it reads ``$shapesGraph``, which pyshacl has no value for. ``sparql_function``: it calls a
    function pyshacl cannot call. ``sparql_choice``: which query runs, or with what value, is left to chance.
    """

    unrun = _query_check(shapes)
    components = _custom_components(shapes)
    out: dict[_Query, str] = {}
    for shape in shape_nodes:
        property_shape = (shape, SH.path, None) in shapes
        for constraint in shapes.objects(shape, SH.sparql):
            off = set(shapes.objects(constraint, SH.deactivated))
            if off and all(isinstance(v, Literal) and v.value is True for v in off):
                continue
            queries = [(constraint, query) for query in shapes.objects(constraint, SH.select)]
            if reason := unrun(queries, property_shape):
                out[shape, SH.SPARQLConstraintComponent, constraint] = reason
        for component, mandatory, paths in components:
            if not all((shape, path, None) in shapes for path in mandatory):
                continue
            validators = _validators(shapes, component, property_shape=property_shape)
            if _left_to_chance(shapes, shape, paths, validators):
                out[shape, component, None] = "sparql_choice"
            elif reason := unrun(_validator_queries(shapes, validators), property_shape):
                out[shape, component, None] = reason
    return out


def _dependencies(shapes: Graph, shape: Node, beside: Callable[[Node], set[Node]]) -> list[tuple[str, Node, str]]:
    """(constraint component that reports it, referenced shape, polarity) for each reference of ``shape``."""
    out = [("PropertyConstraintComponent", t, _SAME) for t in shapes.objects(shape, SH.property)]
    out += [("NodeConstraintComponent", t, _SAME) for t in shapes.objects(shape, SH.node)]
    out += [("NotConstraintComponent", t, _FLIP) for t in shapes.objects(shape, SH["not"])]
    for predicate, component, polarity in (
        (SH["and"], "AndConstraintComponent", _SAME),
        (SH["or"], "OrConstraintComponent", _SAME),
        (SH.xone, "XoneConstraintComponent", _BOTH),
    ):
        out += [
            (component, t, polarity) for head in shapes.objects(shape, predicate) for t in _list_members(shapes, head)
        ]
    return out + _qualified_dependencies(shapes, shape, beside)


def _qualified_dependencies(
    shapes: Graph, shape: Node, beside: Callable[[Node], set[Node]]
) -> list[tuple[str, Node, str]]:
    values = set(shapes.objects(shape, SH.qualifiedValueShape))
    if not values or _qualifies_a_node_shape(shapes, shape):
        return []
    declared: set[Node] = set()  # by the shape and by those that share a parent with it
    if _is_disjoint(shapes, shape):
        for parent in shapes.subjects(SH.property, shape):
            declared |= beside(parent)
    # pyshacl's siblings of a value shape are all of those but itself, also when the shape has several values
    siblings = declared - values if len(values) == 1 else declared
    out: list[tuple[str, Node, str]] = []
    # a value that conforms to a disjoint sibling is not counted, so the sibling works against the count
    for parameter, component, of_value, of_sibling in (
        (SH.qualifiedMinCount, "QualifiedMinCountConstraintComponent", _SAME, _FLIP),
        (SH.qualifiedMaxCount, "QualifiedMaxCountConstraintComponent", _FLIP, _SAME),
    ):
        if (shape, parameter, None) in shapes:
            out += [(component, t, of_value) for t in values]
            out += [(component, t, of_sibling) for t in siblings]
    return out


class _Coverage:
    """Which active shapes pyshacl does not fully check (see the module docstring)."""

    def __init__(self, shapes: Graph, states: dict[Node, str]) -> None:
        active = {s for s, state in states.items() if state != "off"}
        refs = _references(shapes, set(states))
        on = {s for s, state in states.items() if state == "on"}
        self.recursive = _cyclic({s: refs[s] & on for s in on})
        self.queries = _unrun_queries(shapes, active)
        self.unknown = _unknown_parameters(shapes, active)
        self.reasons: dict[Node, set[str]] = defaultdict(set)
        for (shape, _, _), reason in self.queries.items():
            self.reasons[shape].add(reason)
        self.calls = set(self.reasons)
        # may_pass: a node can conform only because something was not run. may_fail: it can fail only because of that.
        self.may_pass = {s for s in active if states[s] == "invalid" or s in self.recursive or s in self.calls}
        self.may_pass |= {s for s in active for p in _UNRUN_PREDS if (s, p, None) in shapes}
        self.may_pass |= {s for s in active if _qualifies_a_node_shape(shapes, s)}
        self.may_pass |= set(self.unknown)
        self.may_fail = set(self.calls)
        # with nothing unrun there is nothing to hand on, and a large sibling family costs its square to list
        beside = _value_shapes_beside(shapes)
        self._deps = {
            s: [d for d in _dependencies(shapes, s, beside) if d[1] in active] if states[s] == "on" else []
            for s in (active if self.may_pass or self.may_fail else ())
        }
        self._propagate()
        self.partial = self.may_pass | self.may_fail
        # looked up once per result: a node shape can have many references and many results
        self._negated = {
            (shape, SH[component])
            for shape, deps in self._deps.items()
            for component, ref, polarity in deps
            if self._unsound_failure(ref, polarity)
        }

    @property
    def negating(self) -> set[Node]:
        """Shapes with a component whose failures cannot be trusted, whether or not there was one to drop.

        Read from the shapes graph, not from the results: where pyshacl picks a validator or a value, which results
        there are changes from run to run. ``sh:property`` is left out because it has no results of its own.
        """
        return {shape for shape, component in self._negated if component != SH.PropertyConstraintComponent}

    def _propagate(self) -> None:
        referrers: dict[Node, list[tuple[Node, str]]] = defaultdict(list)
        for shape, deps in self._deps.items():
            for _, ref, polarity in deps:
                referrers[ref].append((shape, polarity))
        todo = list(self.may_pass | self.may_fail)
        while todo:
            ref = todo.pop()
            for shape, polarity in referrers.get(ref, ()):
                if self._unsound_pass(ref, polarity) and shape not in self.may_pass:
                    self.may_pass.add(shape)
                    todo.append(shape)
                if self._unsound_failure(ref, polarity) and shape not in self.may_fail:
                    self.may_fail.add(shape)
                    todo.append(shape)

    def causes(self, direct: Mapping[Node, set[str]]) -> dict[Node, set[str]]:
        """The constructs because of which each partly checked shape is so: its own and those of what it depends on."""
        out = {s: set(direct.get(s, ())) for s in self.partial}
        referrers: dict[Node, list[Node]] = defaultdict(list)
        for shape, deps in self._deps.items():
            for _, ref, polarity in deps:
                if self._unsound_pass(ref, polarity) or self._unsound_failure(ref, polarity):
                    referrers[ref].append(shape)
        todo = [s for s, found in out.items() if found]
        while todo:
            ref = todo.pop()
            for shape in referrers.get(ref, ()):
                if not out[ref] <= out[shape]:
                    out[shape] |= out[ref]
                    todo.append(shape)
        return out

    def _unsound_pass(self, ref: Node, polarity: str) -> bool:
        return (polarity != _FLIP and ref in self.may_pass) or (polarity != _SAME and ref in self.may_fail)

    def _unsound_failure(self, ref: Node, polarity: str) -> bool:
        return (polarity != _FLIP and ref in self.may_fail) or (polarity != _SAME and ref in self.may_pass)

    def negated(self, result: dict[str, Any]) -> bool:
        """Whether the result is a failure only because something was taken to conform without being run."""
        return (result["_source"], result["_component"]) in self._negated

    def made_up(self, result: dict[str, Any]) -> bool:
        """Whether the result is of a query whose results cannot be trusted."""
        return (result["_source"], result["_component"], result["_constraint"]) in self.queries


def _skipped(
    shapes: Graph, shape_nodes: set[Node], states: dict[Node, str], coverage: _Coverage, label: _Labels
) -> list[dict[str, str]]:
    """Why shapes were not checked in full, one entry per shape and construct."""
    out: list[dict[str, str]] = []
    for s in shape_nodes:
        found = [_component(p) for p in (*_UNRUN_PREDS, *_UNEVALUABLE_TARGETS) if (s, p, None) in shapes]
        if states[s] == "invalid":
            found.append(_component(SH.deactivated))
        found.extend(sorted(coverage.reasons.get(s, ())))
        if _qualifies_a_node_shape(shapes, s):
            found.append(_component(SH.qualifiedValueShape))
        if s in coverage.recursive:
            found.append("recursion")
        out.extend({"shape": label(s), "construct": construct} for construct in found)
        out.extend(
            {"shape": label(s), "construct": "unknown_parameter", "parameter": name}
            for name in coverage.unknown.get(s, ())
        )
    return out


def _unevaluated_by_construct(
    unchecked: set[Node],
    own: Mapping[Node, set[Node]],
    causes: Mapping[Node, set[str]],
) -> dict[str, int]:
    """Nodes without a verdict per construct that withholds it. A node is counted under each of its constructs."""
    nodes: dict[str, set[Node]] = defaultdict(set)
    for shape, constructs in causes.items():
        for construct in constructs:
            nodes[construct] |= own[shape] & unchecked
    return {construct: len(found) for construct, found in sorted(nodes.items()) if found}


def _handed_on(shapes: Graph, starts: set[Node], run: set[Node]) -> set[Node]:
    """``starts`` and the shapes they hand nodes to through ``sh:property``, at any depth.

    From a recursive shape pyshacl backs out before the deeper nodes reach them, and what a custom ``sh:target``
    selects is unknown, so a node without a finding may never have been checked.
    """
    refs = {s: set(shapes.objects(s, SH.property)) & run for s in run}
    return _reach(refs, starts & run, lambda _: True)


def _declares_target(shapes: Graph, shape: Node) -> bool:
    """Whether the shape names a target itself (whether or not any data node matches it)."""
    if any((shape, p, None) in shapes for p in (*_TARGET_PREDS, *_UNEVALUABLE_TARGETS)):
        return True
    return any((shape, RDF.type, c) in shapes for c in (RDFS.Class, OWL.Class))


def _nested(shapes: Graph, shape_nodes: set[Node], excluded: set[Node]) -> set[Node]:
    """Shapes evaluated only through a referencing shape (see the module docstring).

    Excluded shapes evaluate nothing, so they do not count as holders. A shape is nested when it declares no target of
    its own, and either it is referenced by a shape-expecting parameter or it is a ``sh:property`` of shapes, and every
    shape that holds it through ``sh:property`` is nested too. A shape with a declared target that matches no data is
    never nested: it stays in ``shapes_without_targets``.
    """
    referenced = _referenced(shapes) & shape_nodes
    candidates = {s for s in shape_nodes if not _declares_target(shapes, s)}
    nested: set[Node] = set()
    changed = True
    while changed:
        changed = False
        for shape in sorted(candidates - nested, key=str):
            parents = set(shapes.subjects(SH.property, shape)) - excluded
            if (parents or shape in referenced) and parents <= nested:
                nested.add(shape)
                changed = True
    return nested


def _severity(node: Node | None) -> str:
    name = str(node).rsplit("#", 1)[-1] if node is not None else "Violation"
    return name if name in _SEVERITIES else "Violation"


def _component(node: Node | None) -> str:
    return str(node).rsplit("#", 1)[-1] if node is not None else "Unknown"


def _path_label(g: Graph, path: Node) -> str:
    """The IRI of a path, or ``_:`` + content hash: the same for every copy of a path that pyshacl puts in a report."""
    return _blank_id(g, path) if isinstance(path, BNode) else str(path)


def _read_results(report: Graph, label: _Labels, data_label: BlankLabels) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    # Only the report's own sh:result values: pyshacl also types the results it nests under sh:detail as
    # sh:ValidationResult, and counting those would count one finding twice.
    for res in sorted(set(report.objects(None, SH.result)), key=str):
        path = report.value(res, SH.resultPath)
        # a shape can have a message in each of several languages
        messages = sorted(report.objects(res, SH.resultMessage), key=lambda m: (getattr(m, "language", None) or "", m))
        focus = report.value(res, SH.focusNode)
        source = report.value(res, SH.sourceShape)
        value = report.value(res, SH.value)
        row: dict[str, Any] = {
            "shape": label(source) if source is not None else None,
            "focus_node": data_label(focus) if focus is not None else None,
            "path": _path_label(report, path) if path is not None else None,
            "component": _component(report.value(res, SH.sourceConstraintComponent)),
            "severity": _severity(report.value(res, SH.resultSeverity)),
            "_focus": focus,
            "_source": source,
            "_component": report.value(res, SH.sourceConstraintComponent),
            "_constraint": report.value(res, SH.sourceConstraint),
        }
        if messages:
            row["message"] = str(messages[0])
        # equal keys are copies of one finding, reached by different routes (or indistinguishable to a reader)
        row["_key"] = (source, focus, value if isinstance(value, BNode) else str(value), *_sort_key(row))
        results.append(row)
    return results


def _ancestors(shapes: Graph, shape: Node, not_run: set[Node]) -> set[Node]:
    out: set[Node] = set()
    stack = [shape]
    while stack:
        for parent in shapes.subjects(SH.property, stack.pop()):
            if parent not in out and parent not in not_run:
                out.add(parent)
                stack.append(parent)
    out.discard(shape)
    return out


# For one shape: how many times pyshacl evaluates it on each focus node, and the focus nodes the walk started from
# that lead there.
_Reached = dict[Node, tuple[int, set[Node]]]


def _postorder(graph: Mapping[Node, Collection_[Node]], roots: Iterable[Node]) -> list[Node]:
    """``graph``, depth first from ``roots``, each node after those it leads to outside its cycle.

    Without Python recursion, which a long chain of shapes would exhaust.
    """
    order: list[Node] = []
    seen: set[Node] = set()
    for root in roots:
        stack = [(root, iter(graph[root]))] if root not in seen else []
        seen.add(root)
        while stack:
            node, rest = stack[-1]
            child = next(rest, None)
            if child is None:
                stack.pop()
                order.append(node)
            elif child not in seen:
                seen.add(child)
                stack.append((child, iter(graph[child])))
    return order


def _cyclic(graph: Mapping[Node, Collection_[Node]]) -> set[Node]:
    """Nodes on a cycle of ``graph``, whose successors are all keys of it.

    Kosaraju's strongly connected components: linear, where asking each node whether it reaches itself is quadratic.
    """
    back: dict[Node, list[Node]] = {node: [] for node in graph}
    for node, successors in graph.items():
        for successor in successors:
            back[successor].append(node)
    cyclic: set[Node] = set()
    assigned: set[Node] = set()
    for root in reversed(_postorder(graph, graph)):
        if root in assigned:
            continue
        component = [root]
        assigned.add(root)
        for node in component:  # grows while it is read
            new = set(back[node]) - assigned
            assigned.update(new)
            component.extend(new)
        if len(component) > 1 or root in graph[root]:
            cyclic.update(component)
    return cyclic


class _Routes:
    """The ``sh:property`` graph of the shapes pyshacl runs, walked parents first."""

    def __init__(self, shapes: Graph, run: set[Node], own: dict[Node, set[Node]], values: _ValueNodes) -> None:
        self.shapes = shapes
        self.own = own
        self._values = values
        self.children = {s: sorted(set(shapes.objects(s, SH.property)) & run, key=str) for s in run}
        order = _postorder(self.children, sorted(run, key=str))
        self._rank = {s: n for n, s in enumerate(reversed(order))}
        self.recursive = _cyclic(self.children)

    def below(self, starts: Iterable[Node]) -> set[Node]:
        below = set(starts)
        stack = list(below)
        while stack:
            new = set(self.children.get(stack.pop(), ())) - below
            below |= new
            stack.extend(new)
        return below

    def walk(self, starts: dict[Node, _Reached]) -> dict[Node, _Reached]:
        below = self.below(starts)
        reached = {s: {f: (n, set(o)) for f, (n, o) in starts.get(s, {}).items()} for s in below}
        pending = {s: {f: (n, set(o)) for f, (n, o) in starts.get(s, {}).items()} for s in below}
        order = sorted(below, key=lambda s: self._rank.get(s, -1))
        # Parents come first, so one pass is exact outside recursion. A recursive shape feeds itself: what it hands
        # itself is forwarded on the next pass, as far as pyshacl can report a result (it backs out after a few
        # levels). Each contribution is forwarded once.
        recursion = self.below(self.recursive)
        again = [s for s in order if s in recursion] * (_RECURSION_PASSES - 1)
        for shape in order + again:
            for focus, (times, origins) in pending.pop(shape, {}).items():
                for child in self.children.get(shape, ()):
                    for value in self._values(shape, focus):
                        for table in (reached[child], pending.setdefault(child, {})):
                            before, seen = table.get(value) or (0, set())
                            seen |= origins  # in place: a value shared by many nodes must not copy the set each time
                            table[value] = (before + times, seen)
        return reached


def _attribute(
    routes: _Routes, results: list[dict[str, Any]], not_run: set[Node], targets: set[Node]
) -> tuple[dict[Node, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Results per shape, and for the graph, each with the focus nodes (``_nodes``) it makes non-conforming.

    A result belongs to its source shape and to each shape above it (through ``sh:property``) that handed the focus
    node down; an ancestor gets as many copies as its own evaluations produced.
    """
    if not results:
        return {}, []  # nothing to trace: spare the walk, which keeps a set of starting nodes per node reached
    everywhere = routes.walk({s: {t: (1, {t}) for t in routes.own[s]} for s in routes.children})
    copies: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for r in results:
        copies[r["_key"]].append(r)

    # From an evaluated recursive shape downwards, counts of evaluations cannot be relied on: SHACL leaves recursion
    # undefined and pyshacl cuts it off. Everywhere else they are exact.
    inexact = routes.below({s for s in routes.recursive if everywhere.get(s)})
    above: dict[Node, set[Node]] = {}
    under: dict[Node, dict[Node, _Reached]] = {}
    by_shape: dict[Node, list[dict[str, Any]]] = defaultdict(list)
    at_graph: list[dict[str, Any]] = []
    for rows in copies.values():
        source, focus = rows[0]["_source"], rows[0]["_focus"]
        times, origins = everywhere.get(source, {}).get(focus, (0, set()))
        at_graph.extend(_marked(rows, ({focus} | origins) & targets))
        by_shape[source].extend(_marked(rows, {focus}))
        if source not in above:
            above[source] = _ancestors(routes.shapes, source, not_run)
        for ancestor in above[source]:
            if ancestor not in under:
                seed = {f: (n, {f}) for f, (n, _) in everywhere.get(ancestor, {}).items()}
                under[ancestor] = routes.walk({ancestor: seed})
            if not times:  # untraceable: better on every ancestor than reading as valid
                by_shape[ancestor].extend(_marked(rows, {focus}))
                continue
            mine, seen = under[ancestor].get(source, {}).get(focus, (0, set()))
            if not mine:
                continue
            share, rest = divmod(len(rows) * mine, times)
            by_shape[ancestor].extend(_marked(rows if rest or source in inexact else rows[:share], seen))
    return by_shape, at_graph


def _marked(rows: list[dict[str, Any]], nodes: set[Node]) -> list[dict[str, Any]]:
    """``rows`` with ``nodes`` recorded on the first one only: copies share a component, and unions stay linear."""
    return [{**r, "_nodes": nodes if n == 0 else set()} for n, r in enumerate(rows)]


class _Integer(int):
    """An integer literal's value, printed as its lexical form: pyshacl prints values, and ``str()`` of an ``int`` of
    more than 4,300 digits raises."""

    lexical: str

    def __str__(self) -> str:
        return self.lexical

    __repr__ = __str__


def _to_int(digits: str) -> int:
    """``int(digits)`` for any length, without touching Python's digit limit and without its quadratic cost."""
    if len(digits) <= sys.int_info.str_digits_check_threshold:  # never limited
        return int(digits)
    low = len(digits) // 2
    return _to_int(digits[:-low]) * 10**low + _to_int(digits[-low:])


def _with_value(lit: Literal) -> Literal:
    """For a literal rdflib misjudges: ``lit``, or, if it is valid, an equal term that says so and has the value.

    rdflib converts an integer with ``int()``, which refuses more than 4,300 digits; it does not trim a boolean, and
    reads ``" true "`` as false; and it parses HTML strictly. It then calls the literal ill-typed. pyshacl reads that
    value and that flag, so it would report a valid literal and misread a flag of a shape.
    """
    if is_ill_typed(lit, exact=True):  # ``exact`` does not matter for these datatypes
        return lit
    value: object = None  # what rdflib holds for HTML it did not parse
    if str(lit.datatype) in INT_BOUNDS:
        text = str(lit).strip(" \t\n\r")
        magnitude = _to_int(text.lstrip("+-").lstrip("0") or "0")
        value = _Integer(-magnitude if text.startswith("-") else magnitude)
        value.lexical = str(lit)
    elif lit.datatype == XSD.boolean:
        value = boolean_value(lit)
    out = Literal(str(lit), datatype=lit.datatype, normalize=False)
    # rdflib has no public way to give a term a value or a flag.
    out._value = value  # pyright: ignore[reportPrivateUsage]
    out._ill_typed = False  # pyright: ignore[reportPrivateUsage]
    return out


# Datatypes of which rdflib calls some valid literals ill-typed, apart from the integers.
_MISJUDGED = (XSD.boolean, RDF.HTML)


def _is_doubtful(lit: Literal, *, integers: bool) -> bool:
    if lit.datatype in _MISJUDGED:
        return lit.ill_typed is True
    return integers and lit.value is None and str(lit.datatype) in INT_BOUNDS


def _with_values(g: Graph, *, integers: bool = True) -> Graph:
    """A copy of ``g`` with :func:`_with_value` applied to the literals rdflib may misjudge."""
    out = Graph()
    done: dict[Literal, Literal] = {}  # equal integer terms have the same datatype and text
    with PROCESS_STATE_LOCK, _quiet_logging(), warnings.catch_warnings():
        warnings.simplefilter("ignore")  # rdflib logs or warns about each value it cannot convert
        for s, p, o in g:
            if isinstance(o, Literal) and _is_doubtful(o, integers=integers):
                if o not in done:
                    done[o] = _with_value(o)
                out.add((s, p, done[o]))
            else:
                out.add((s, p, o))
    return out


def _run_pyshacl(data: Graph, shapes: Graph) -> tuple[Graph | None, str | None]:
    try:
        with private_state(), _quiet_logging(), no_external_access(), every_value_counts(), warnings.catch_warnings():
            # recursion is reported as not_evaluable; the caller's warning filters must not decide the result
            warnings.simplefilter("ignore", ShapeRecursionWarning)
            report = validate(
                _with_values(data),
                shacl_graph=_without_shapes_graph(shapes),  # the rest as written: the profiler reads these terms too
                inference="none",
                inplace=False,
                advanced=False,
                js=False,
                iterate_rules=False,
                meta_shacl=False,
                do_owl_imports=False,
                debug=False,
            )[1]
    except Exception as exc:  # noqa: BLE001 - pyshacl raises many types on malformed shapes
        return None, _failure(exc)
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
        "unevaluated_node_count": 0,
        "unevaluated_by_construct": {},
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
        "shapes_with_unknown_targets": [],
        "nested_shapes": [],
        "excluded_shapes": [],
        "unevaluable_shapes": [],
        "skipped_constraints": [],
        "shapes_with_unapplied_rules": [],
    }


_BUCKETS = (("missing_property", _MISSING), ("invalid_value", _INVALID), ("excess_value", _EXCESS))


def _nodes_of(results: Iterable[dict[str, Any]]) -> set[Node]:
    return set[Node]().union(*(r["_nodes"] for r in results))


def _bucket_stats(
    results: list[dict[str, Any]], targets: set[Node], *, evaluated: bool, failed: bool = False
) -> dict[str, Any]:
    """Distinct target focus nodes with >= 1 violation per bucket, and their share of the targets."""
    out: dict[str, Any] = {}
    for name, components in _BUCKETS:
        nodes = _nodes_of(r for r in results if r["component"] in components) & targets
        out[f"{name}_node_count"] = None if failed else len(nodes)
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
    deactivated: bool,
    excluded: bool,
    unevaluable: bool,
    failed: bool,
) -> dict[str, Any]:
    violating = _nodes_of(results) & targets
    sev = Counter(r["severity"] for r in results)
    if excluded:
        status = "excluded_by_scope"
    elif unevaluable or failed:
        status = "not_evaluable"
    elif nested:
        status = "not_applicable"
    elif not targets:
        status = "not_observed"
    elif results:
        status = "observed_invalid"
    else:
        status = "observed_valid"
    evaluated = status not in ("not_evaluable", "not_applicable", "excluded_by_scope")
    failed = failed and not excluded
    # Not fully checked: results that were found are facts, but finding none says nothing, and no node count is known.
    unknown = failed or status == "not_evaluable"
    silent = failed or (unknown and not results)
    return {
        "kind": kind,
        "nested": nested,
        "deactivated": deactivated,
        "target_node_count": len(targets),
        "conforming_node_count": len(targets) - len(violating) if evaluated else None,
        "violation_result_count": None if silent else len(results),
        "violating_node_count": len(violating) if evaluated else None,
        "violation_rate": len(violating) / len(targets) if targets and evaluated else None,
        "severity_distribution": None if silent else {s: sev.get(s, 0) for s in _SEVERITIES},
        "status": status,
        **_bucket_stats(results, targets, evaluated=evaluated, failed=unknown),
    }


def _graph_summary(
    entries: dict[str, dict[str, Any]],
    results: list[dict[str, Any]],
    targets: set[Node],
    *,
    unknown_targets: set[str],
    failed: bool,
) -> dict[str, Any]:
    """Graph-level numbers. Shape counts leave nested and excluded shapes out; result and node counts are apart."""
    own = {k: e for k, e in entries.items() if not e["nested"] and e["status"] != "excluded_by_scope"}
    violating = _nodes_of(results) & targets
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
        "violation_result_count": None if failed else len(results),
        "violating_node_count": None if failed else len(violating),
        "violation_rate": len(violating) / len(targets) if targets and not failed else None,
        "severity_distribution": None if failed else {s: sev.get(s, 0) for s in _SEVERITIES},
        "constraint_component_distribution": None if failed else dict(sorted(comp.items())),
        "missing_property_count": None if failed else sum(n for c, n in comp.items() if c in _MISSING),
        "invalid_value_count": None if failed else sum(n for c, n in comp.items() if c in _INVALID),
        "excess_value_count": None if failed else sum(n for c, n in comp.items() if c in _EXCESS),
        "shapes_without_targets": sorted(
            k for k, e in own.items() if e["target_node_count"] == 0 and k not in unknown_targets
        ),
        "shapes_with_unknown_targets": sorted(unknown_targets & own.keys()),
        "nested_shapes": sorted(k for k, e in entries.items() if e["nested"]),
        "excluded_shapes": sorted(k for k, e in entries.items() if e["status"] == "excluded_by_scope"),
        "unevaluable_shapes": sorted(k for k, e in entries.items() if e["status"] == "not_evaluable"),
        **_bucket_stats(results, targets, evaluated=not failed, failed=failed),
    }


def _forbids(shapes: Graph, shape: Node) -> bool:
    # Only an integer is compared, not a boolean, which Python counts as one. A signalling NaN decimal raises on ``==``,
    # and must reach ``profile_shapes``, which reports the ill-formed shape.
    return any(
        isinstance(v, Literal) and type(v.value) is int and v.value == 0 for v in shapes.objects(shape, SH.maxCount)
    )


def _focus_shapes(shapes: Graph, shape: Node) -> list[Node]:
    """Shapes that constrain the same focus node as a node shape, ``sh:not`` left out: it says what must not hold."""
    found = [*shapes.objects(shape, SH.property), *shapes.objects(shape, SH.node)]
    for predicate in _SHAPE_LISTS:
        for head in shapes.objects(shape, predicate):
            found += _list_members(shapes, head)
    return found


def _names(shapes: Graph, shape: Node) -> tuple[set[URIRef], list[Node]]:
    """What one shape adds for its focus nodes: the properties it names, and the shapes to read next."""
    if _deactivation(shapes, shape) != "on":
        return set(), []
    paths = list(shapes.objects(shape, SH.path))
    if not paths:
        return set(), _focus_shapes(shapes, shape)
    if _forbids(shapes, shape):
        return set(), []
    return {p for p in paths if isinstance(p, URIRef)}, []


def properties_by_target_class(shapes: Graph) -> dict[URIRef, set[URIRef]]:
    """The properties that active shapes name for the instances of each class they target.

    Only a plain IRI ``sh:path`` names a property of the focus node; one with ``sh:maxCount 0`` forbids it instead.
    What a property shape says about its values is not followed. Other target kinds name no class.
    """
    shapes = _with_inherited_types(shapes)
    roots: defaultdict[URIRef, list[Node]] = defaultdict(list)
    shapes = _with_values(shapes, integers=False)
    for shape in _find_shapes(shapes):
        classes = set(shapes.objects(shape, SH.targetClass))
        if any((shape, RDF.type, c) in shapes for c in (RDFS.Class, OWL.Class)):
            classes.add(shape)
        for cls in classes:
            if isinstance(cls, URIRef):
                roots[cls].append(shape)
    # One walk per class, not per shape, and each shape is read once: many shapes sharing others stay cheap.
    read: dict[Node, tuple[set[URIRef], list[Node]]] = {}
    named: dict[URIRef, set[URIRef]] = {}
    for cls, stack in roots.items():
        found = named[cls] = set[URIRef]()
        seen: set[Node] = set()
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            if current not in read:
                read[current] = _names(shapes, current)
            properties, following = read[current]
            found |= properties
            stack.extend(following)
    return named


def profile_shapes(data: Graph, shapes: Graph, *, ontology: Graph | None = None) -> dict[str, Any]:
    """Profile SHACL ``shapes`` against ``data``; inputs are never mutated."""
    data = plain_strings(data)
    given, shapes = shapes, _with_inherited_types(plain_strings_in_shapes(shapes))
    shape_nodes = _find_shapes(shapes)
    refused = _unsupported_entailment(shapes)
    if not shape_nodes and not refused:
        return {"shapes": {}, "graph": _empty_graph_summary(), "violations": [], "violations_truncated": False}

    label = _Labels(given, shape_nodes)  # an id is a hash of what the author wrote
    ont = ontology if ontology is not None else Graph()
    shapes = _with_values(shapes, integers=False)  # sh:deactivated and other flags, for this module and for pyshacl
    states = {s: _deactivation(shapes, s) for s in shape_nodes}
    deactivated = {s for s, state in states.items() if state == "off"}
    excluded, broken = _not_run(shapes, states)
    own = {s: _own_targets(shapes, data, ont, s) for s in shape_nodes}
    validated, mix_error = _validated_graph(data, ont)
    # What pyshacl selects, to trace results: it can exceed ``own`` (the data's targets, which are what is reported)
    # where the ontology types a named individual.
    selected = own if validated is data else {s: _own_targets(shapes, validated, Graph(), s) for s in shape_nodes}
    values = _ValueNodes(shapes, validated)
    targets = _all_targets(shapes, own, states, excluded | broken, values)
    refused = mix_error or refused
    report, error = (None, refused) if refused else _run_pyshacl(validated, shapes)

    results: list[dict[str, Any]] = []
    if report is not None:
        results = _read_results(report, label, BlankLabels(validated))
    coverage = _Coverage(shapes, states)
    results = [r for r in results if not coverage.negated(r) and not coverage.made_up(r)]

    run = {s for s in shape_nodes - excluded - broken if states[s] == "on"}
    # Graph-level nodes are declared targets (value nodes are not added). A node has a verdict if every shape that
    # targets it was checked in full, or if a finding already settles that it does not conform.
    targeted: set[Node] = set[Node]().union(*(own[s] for s in run | broken))
    partly: set[Node] = set[Node]().union(*(own[s] for s in (run & coverage.partial) | broken))
    by_shape, at_graph = _attribute(_Routes(shapes, run, selected, values), results, excluded | broken, targeted)
    # without a report no node has a verdict, and the discovered targets are all reported
    checked = targeted if error is not None else (targeted - partly) | _nodes_of(at_graph)
    unchecked = targeted - checked

    skipped = _skipped(shapes, shape_nodes - excluded, states, coverage, label)
    direct: dict[Node, set[str]] = {
        s: {entry["construct"] for entry in _skipped(shapes, {s}, states, coverage, label)} - {_component(SH.target)}
        for s in coverage.partial
    }
    causes = {s: found for s, found in coverage.causes(direct).items() if s in run | broken}
    skipped += [{"shape": label(s), "construct": "negated_unevaluated_shape"} for s in coverage.negating - excluded]
    custom = {s for s in shape_nodes - excluded for p in _UNEVALUABLE_TARGETS if (s, p, None) in shapes}
    # sh:targetClas, or sh:targetWhere of SHACL 1.2: which nodes it selects is as unknown
    unknown = _unknown_parameters(shapes, shape_nodes - excluded)
    custom |= {s for s, names in unknown.items() if any(name.startswith("target") for name in names)}
    unevaluable = coverage.partial | broken | custom | _handed_on(shapes, coverage.recursive | custom, run)

    nested = _nested(shapes, shape_nodes, excluded) - excluded
    entries = {
        label(s): _shape_entry(
            targets[s],
            by_shape.get(s, []),
            kind="property" if (s, SH.path, None) in shapes else "node",
            nested=s in nested,
            deactivated=s in deactivated,
            excluded=s in excluded,
            unevaluable=s in unevaluable,
            failed=error is not None,
        )
        for s in shape_nodes
    }
    ordered = dict(sorted(entries.items()))
    graph_summary = {
        **_graph_summary(
            ordered,
            at_graph,
            checked,
            unknown_targets={label(s) for s in custom | _handed_on(shapes, custom, run)},
            failed=error is not None,
        ),
        "unevaluated_node_count": None if error is not None else len(unchecked),
        "unevaluated_by_construct": None if error is not None else _unevaluated_by_construct(unchecked, own, causes),
        "skipped_constraints": sorted(skipped, key=lambda d: (d["shape"], d["construct"], d.get("parameter", ""))),
        "shapes_with_unapplied_rules": sorted(label(s) for s in shape_nodes - excluded if _has_active_rule(shapes, s)),
    }

    samples = sorted(({k: v for k, v in r.items() if not k.startswith("_")} for r in results), key=_sort_key)
    out: dict[str, Any] = {
        "shapes": ordered,
        "graph": graph_summary,
        "violations": None if error is not None else samples[:MAX_VIOLATIONS],
        "violations_truncated": None if error is not None else len(samples) > MAX_VIOLATIONS,
    }
    if error is not None:
        out["error"] = error
    return out


__all__ = ["MAX_VIOLATIONS", "profile_shapes", "properties_by_target_class"]
