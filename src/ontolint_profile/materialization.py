"""Evidence that the input already holds triples a reasoner derived from the ontology's hierarchy.

This is **evidence, never detection**. A graph cannot prove that no reasoner wrote into it, and nothing here changes
``context.input_inference`` or ``context.data_status``: those stay what the caller declared. The numbers answer one
question: *how closed is the data under the ontology's hierarchy?*

* Subclass: of the entities that have an asserted type with a proper superclass, the share whose asserted types
  already include every one of those superclasses (a forward-chained store types an ``Employee`` as ``Person`` too).
* Subproperty: of the assertions whose predicate has a proper superproperty, the share for which the same
  subject and object are also asserted under every superproperty.

A share near 1 on a non-trivial hierarchy is what materialization looks like. A share near 0 is what asserted data
looks like. Neither is proof: a careful author who types every entity with its whole class chain produces a high share
without any reasoner, and a partial reasoner produces a middle one. Rates are ``None`` when nothing is eligible, i.e.
when the ontology has no hierarchy that the data touches.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from rdflib import RDF, Graph, URIRef
from rdflib.term import Node

from .reasoning import superclasses, superproperties

# A contradiction with a declaration of ``none`` is only worth a warning when the evidence is both strong and not a
# handful of entities. Arbitrary but fixed, and written down here so a reader can disagree with them.
WARN_SHARE = 0.9
WARN_MIN_ELIGIBLE = 10


def _share(closed: int, eligible: int) -> float | None:
    return closed / eligible if eligible else None


def _subclass(ontology: Graph, data: Graph) -> dict[str, Any]:
    ancestors = superclasses(ontology)
    types: dict[Node, set[URIRef]] = defaultdict(set)
    for subject, _, cls in data.triples((None, RDF.type, None)):
        if isinstance(cls, URIRef):
            types[subject].add(cls)
    eligible = closed = 0
    for held in types.values():
        required = {parent for cls in held for parent in ancestors.get(cls, ()) if parent != cls}
        if not required:
            continue
        eligible += 1
        closed += required <= held
    return {"eligible_entity_count": eligible, "closed_entity_count": closed, "closed_share": _share(closed, eligible)}


def _subproperty(ontology: Graph, data: Graph) -> dict[str, Any]:
    ancestors = superproperties(ontology)
    eligible = closed = 0
    for subject, predicate, obj in data:
        if not isinstance(predicate, URIRef):
            continue
        required = {parent for parent in ancestors.get(predicate, ()) if parent != predicate}
        if not required:
            continue
        eligible += 1
        closed += all((subject, parent, obj) in data for parent in required)
    return {
        "eligible_assertion_count": eligible,
        "closed_assertion_count": closed,
        "closed_share": _share(closed, eligible),
    }


def materialization_evidence(ontology: Graph, data: Graph) -> dict[str, Any]:
    """How closed the data is under ``rdfs:subClassOf`` and ``rdfs:subPropertyOf`` (see the module docstring)."""
    return {"subclass": _subclass(ontology, data), "subproperty": _subproperty(ontology, data)}


def contradictions(input_inference: str, evidence: Mapping[str, Any] | None) -> list[str]:
    """Messages for evidence that points at materialization while the input is declared as holding none.

    Only a declaration of ``none`` can be contradicted: ``materialized`` and ``unknown`` already say the numbers
    may include inferences. The declaration itself is never altered.
    """
    if input_inference != "none" or not evidence:
        return []
    messages: list[str] = []
    for side, noun, eligible_key, closed_key in (
        ("subclass", "entities", "eligible_entity_count", "closed_entity_count"),
        ("subproperty", "assertions", "eligible_assertion_count", "closed_assertion_count"),
    ):
        stats = evidence[side]
        share = stats["closed_share"]
        if share is not None and share >= WARN_SHARE and stats[eligible_key] >= WARN_MIN_ELIGIBLE:
            relation = "subClassOf" if side == "subclass" else "subPropertyOf"
            messages.append(
                f"input inference is declared none, but {stats[closed_key]} of {stats[eligible_key]} {noun} "
                f"are already closed under rdfs:{relation} ({share:.0%}): the data may hold materialized triples"
            )
    return messages
