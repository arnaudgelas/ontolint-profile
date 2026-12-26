"""Minimal RDFS subclass/subproperty reasoning over local graphs.

Only ``rdfs:subClassOf`` and ``rdfs:subPropertyOf`` between URI nodes are used
(see docs/population-metrics.md, Phase 2). Blank-node restrictions are ignored.
Inputs are never mutated; no triples are materialised.

Cycle choice: closures are strict transitive ancestors. A term lists itself
only when it is reachable from itself through at least one edge (a genuine
cycle, including a ``A subClassOf A`` self-loop); acyclic terms never do.

Unknown versus empty: a subject without any ``rdf:type`` URI object is absent
from :func:`type_index`; absence means unknown, never an empty set.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Literal

from rdflib import RDF, RDFS, Graph, URIRef
from rdflib.namespace import OWL
from rdflib.term import Node

# "asserted" means the profiler adds nothing (``--reasoning none``); the input itself may hold materialized triples.
Mode = Literal["asserted", "rdfs"]
# What the input already holds, as declared by the caller or the adapter: only asserted triples ("none"), triples a
# reasoner materialized into it ("materialized"), or not known ("unknown"). The profiler cannot detect this itself.
InputInference = Literal["none", "materialized", "unknown"]
INPUT_INFERENCE: tuple[InputInference, ...] = ("none", "materialized", "unknown")


def _closure(ontology: Graph, predicate: URIRef) -> dict[URIRef, frozenset[URIRef]]:
    direct: dict[URIRef, set[URIRef]] = defaultdict(set)
    nodes: set[URIRef] = set()
    for s, _, o in ontology.triples((None, predicate, None)):
        if isinstance(s, URIRef) and isinstance(o, URIRef):
            direct[s].add(o)
            nodes.update((s, o))
    result: dict[URIRef, frozenset[URIRef]] = {}
    for node in sorted(nodes):
        seen: set[URIRef] = set()
        stack = sorted(direct.get(node, ()))
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            stack.extend(direct.get(current, ()))
        result[node] = frozenset(seen)
    return result


def superclasses(ontology: Graph) -> dict[URIRef, frozenset[URIRef]]:
    """Strict transitive ``rdfs:subClassOf`` ancestors per URI class."""
    return _closure(ontology, RDFS.subClassOf)


def superproperties(ontology: Graph) -> dict[URIRef, frozenset[URIRef]]:
    """Strict transitive ``rdfs:subPropertyOf`` ancestors per URI property."""
    return _closure(ontology, RDFS.subPropertyOf)


def type_index(ontology: Graph, data: Graph, *, mode: Mode) -> dict[Node, frozenset[URIRef]]:
    """Map each typed subject to its URI classes; untyped subjects are absent.

    Both modes hold exactly the same subjects: the closure only adds classes to subjects that already have a type.
    ``reasoning_sensitivity`` relies on it to report one ``unknown`` count for both modes, so a change that lets
    reasoning type a new subject (``rdfs:domain`` or ``rdfs:range`` entailment, for example) must restore the
    ``unknown_asserted`` and ``unknown_rdfs`` pair (``tests/test_metric_fate.py`` fails then).
    """
    if mode not in ("asserted", "rdfs"):
        raise ValueError(f"unknown mode: {mode!r}")
    asserted: dict[Node, set[URIRef]] = defaultdict(set)
    for s, _, o in data.triples((None, RDF.type, None)):
        if isinstance(o, URIRef):
            asserted[s].add(o)
    ancestors = superclasses(ontology) if mode == "rdfs" else {}
    index: dict[Node, frozenset[URIRef]] = {}
    for subject, classes in asserted.items():
        full = set(classes)
        for cls in classes:
            full |= ancestors.get(cls, frozenset())
        index[subject] = frozenset(full)
    return index


def inferred_type_counts(ontology: Graph, data: Graph) -> dict[URIRef, int]:
    """Per class, count of (subject, class) facts present only via inference."""
    asserted = type_index(ontology, data, mode="asserted")
    inferred = type_index(ontology, data, mode="rdfs")
    counts: dict[URIRef, int] = defaultdict(int)
    for subject, classes in inferred.items():
        for cls in classes - asserted.get(subject, frozenset()):
            counts[cls] += 1
    return dict(sorted(counts.items()))


def unresolved_imports(ontology: Graph) -> list[str]:
    """The ``owl:imports`` targets of the ontology. They are never fetched, so every one is unresolved."""
    return sorted(str(o) for o in ontology.objects(None, OWL.imports) if isinstance(o, URIRef))
