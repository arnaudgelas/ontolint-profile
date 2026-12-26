"""Class hierarchy, typing and disjointness observations for a local snapshot.

Descriptive only: no score is produced. The caller supplies ``types`` (entity ->
URI classes), choosing asserted-only or RDFS-closed typing; this module is
mode-neutral. An entity absent from ``types`` is untyped and excluded from every
denominator.

Disjointness co-occurrence is evaluated on the supplied types only. With
asserted-only types it is therefore a lower bound: violations that would appear
after subclass closure are not seen.

Semantic choices: ``rdfs:subClassOf`` self-loops are ignored; a class is
``in_cycle`` when it can reach itself through proper parents; classes whose
every path to a root passes through a cycle get depth ``None``. Subclass counts
consider every URI subject of ``rdfs:subClassOf``.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from typing import Any

from rdflib import RDF, RDFS, Graph, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL
from rdflib.term import Node

from .stats import summarize

DEFAULT_GENERIC_TYPES: frozenset[URIRef] = frozenset({OWL.Thing, RDFS.Resource})
_SAMPLE_LIMIT = 100


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _disjoint_axioms(ontology: Graph) -> tuple[int, int, set[frozenset[URIRef]]]:
    """Return (axiom_count, not_evaluable_axioms, URI pairs)."""
    axioms = 0
    not_evaluable = 0
    pairs: set[frozenset[URIRef]] = set()
    for a, b in set(ontology.subject_objects(OWL.disjointWith)):
        axioms += 1
        if isinstance(a, URIRef) and isinstance(b, URIRef):
            if a != b:
                pairs.add(frozenset((a, b)))
        else:
            not_evaluable += 1
    for axiom in sorted(set(ontology.subjects(RDF.type, OWL.AllDisjointClasses)), key=str):
        axioms += 1
        members: list[Node] = []
        for head in ontology.objects(axiom, OWL.members):
            members.extend(Collection(ontology, head))  # type: ignore[arg-type]
        uris = sorted({m for m in members if isinstance(m, URIRef)})
        if len(uris) != len(members):
            not_evaluable += 1
        for i, a in enumerate(uris):
            for b in uris[i + 1 :]:
                pairs.add(frozenset((a, b)))
    return axioms, not_evaluable, pairs


def _reaches_self(cls: URIRef, parents: Mapping[URIRef, set[URIRef]]) -> bool:
    seen: set[URIRef] = set()
    stack = list(parents.get(cls, ()))
    while stack:
        node = stack.pop()
        if node == cls:
            return True
        if node not in seen:
            seen.add(node)
            stack.extend(parents.get(node, ()))
    return False


def _hierarchy(
    ontology: Graph, declared: set[URIRef]
) -> tuple[dict[URIRef, set[URIRef]], dict[URIRef, int | None], dict[URIRef, bool]]:
    """Return (children, depths, in_cycle) for every URI in the subclass graph."""
    parents: dict[URIRef, set[URIRef]] = defaultdict(set)
    children: dict[URIRef, set[URIRef]] = defaultdict(set)
    for sub, sup in ontology.subject_objects(RDFS.subClassOf):
        if isinstance(sub, URIRef) and isinstance(sup, URIRef) and sub != sup:
            parents[sub].add(sup)
            children[sup].add(sub)

    cyclic = {c: _reaches_self(c, parents) for c in set(parents) | declared}
    depths: dict[URIRef, int | None] = {}

    def depth(cls: URIRef) -> int | None:
        if cls not in depths:
            ps = parents.get(cls)
            if cyclic.get(cls):
                depths[cls] = None
            elif not ps:
                depths[cls] = 0
            else:
                # A non-cyclic class is unreachable from its ancestors, so this terminates.
                known = [d for d in (depth(p) for p in sorted(ps)) if d is not None]
                depths[cls] = 1 + max(known) if known else None
        return depths[cls]

    for c in declared:
        depth(c)
    return children, depths, cyclic


def _violations(type_sets: Mapping[Node, frozenset[URIRef]], pairs: set[frozenset[URIRef]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for entity, ts in type_sets.items():
        hit = sorted({c for p in pairs if p <= ts for c in p}, key=str)
        if hit:
            out.append({"entity": str(entity), "classes": [str(c) for c in hit]})
    return sorted(out, key=lambda v: v["entity"])


def analyze_hierarchy(
    ontology: Graph,
    data: Graph,  # noqa: ARG001 - reserved: typing is supplied via ``types``
    types: Mapping[Node, frozenset[URIRef]],
    *,
    generic_types: frozenset[URIRef] = DEFAULT_GENERIC_TYPES,
) -> dict[str, Any]:
    declared = {c for t in (OWL.Class, RDFS.Class) for c in ontology.subjects(RDF.type, t) if isinstance(c, URIRef)}
    children, depths, cyclic = _hierarchy(ontology, declared)
    type_sets = {e: frozenset(ts) for e, ts in types.items()}
    instance_counts: Counter[URIRef] = Counter(c for ts in type_sets.values() for c in ts)

    leaves = {c for c in declared if not children.get(c)}
    class_rows: dict[str, Any] = {
        str(cls): {
            "depth": depths[cls],
            "in_cycle": cyclic[cls],
            "is_leaf": cls in leaves,
            "direct_subclass_count": len(children.get(cls, ())),
            "instance_entity_count": instance_counts.get(cls, 0),
        }
        for cls in sorted(declared, key=str)
    }

    typed = len(type_sets)
    multi = sum(1 for ts in type_sets.values() if len(ts) > 1)
    generic = sum(1 for ts in type_sets.values() if ts & generic_types)
    covered = sum(1 for ts in type_sets.values() if ts & declared)
    leaf_typed = sum(1 for ts in type_sets.values() if ts & leaves)

    axioms, not_evaluable, pairs = _disjoint_axioms(ontology)
    violations = _violations(type_sets, pairs)

    return {
        "classes": class_rows,
        "graph": {
            "typed_entities": typed,
            "classes_per_entity": summarize(len(ts) for ts in type_sets.values()),
            "multi_typed_entity_count": multi,
            "multi_typing_rate": _rate(multi, typed),
            "generic_type_entity_count": generic,
            "generic_type_rate": _rate(generic, typed),
            "hierarchy_coverage_rate": _rate(covered, typed),
            "leaf_typed_entity_rate": _rate(leaf_typed, typed),
        },
        "disjointness": {
            "axiom_count": axioms,
            "not_evaluable_axioms": not_evaluable,
            "co_occurrence_entity_count": len(violations),
            "co_occurrence_rate": _rate(len(violations), typed),
            "sample": violations[:_SAMPLE_LIMIT],
            "truncated": len(violations) > _SAMPLE_LIMIT,
        },
    }
