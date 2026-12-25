"""Predicates and vocabularies the caller leaves out of the population statistics.

A profile that counts ``rdfs:label`` or a provenance vocabulary next to the properties the ontology is about tells
a reader less than one that does not. The caller says which predicates to leave out, the profile records it
(``context.excluded_predicates`` and ``context.excluded_namespaces``), and every number of the population profile is
computed on the data without those triples. ``graph.excluded_triple_count`` says how many were left out, so the
input is still accounted for.

* A predicate is excluded when its IRI equals an excluded predicate, or **starts with** an excluded namespace (a plain
  string prefix: ``http://www.w3.org/2002/07/owl#`` leaves out the whole ``owl:`` vocabulary).
* Only the predicate of a triple is looked at. A class or a subject in an excluded namespace is still counted.
* ``rdf:type`` can never be excluded: the class statistics, domain and range, and the type index are built from it.
  ``rdf:type`` is already left out of the *property* statistics, which is why it is always listed.
* Shapes and identity are not scoped by exclusions (see ``docs/metric-catalog.md``): a SHACL constraint or an
  ``owl:sameAs`` link is about the data itself, not about which vocabularies the statistics should show.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cached_property
from urllib.parse import urlsplit

from rdflib import RDF, Graph

_FORBIDDEN = re.compile(r'[\s<>"{}|\\^`]')
_RDF_TYPE = str(RDF.type)


def _check_iri(value: str, flag: str) -> str:
    """An absolute IRI with an authority (or a ``urn:``/``file:`` one): a prefixed name such as ``rdfs:label`` is not.

    A prefixed name parses as a scheme and a path, so it would be accepted and silently match nothing.
    """
    parts = urlsplit(value)
    if not parts.scheme or not (parts.netloc or parts.scheme in {"urn", "file"}) or _FORBIDDEN.search(value):
        raise ValueError(
            f"{flag} must be an absolute IRI such as https://example.org/ns#, not a prefixed name; got {value!r}"
        )
    return value


@dataclass(frozen=True)
class Exclusions:
    """The predicates and namespaces left out of the statistics. Empty means nothing is left out."""

    namespaces: frozenset[str] = frozenset()
    predicates: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        for namespace in self.namespaces:
            _check_iri(namespace, "an excluded namespace")
            if _RDF_TYPE.startswith(namespace):
                raise ValueError(
                    f"excluded namespace {namespace!r} contains rdf:type, which the class statistics depend on"
                )
        for predicate in self.predicates:
            _check_iri(predicate, "an excluded predicate")
            if predicate == _RDF_TYPE:
                raise ValueError("rdf:type cannot be excluded: it is already left out of property statistics")

    @property
    def active(self) -> bool:
        return bool(self.namespaces or self.predicates)

    @cached_property
    def _prefixes(self) -> tuple[str, ...]:
        return tuple(self.namespaces)

    def excludes(self, predicate: object) -> bool:
        """Whether a predicate (an IRI or its string) is left out."""
        text = str(predicate)
        return text in self.predicates or text.startswith(self._prefixes)

    def union(self, other: Exclusions) -> Exclusions:
        return Exclusions(self.namespaces | other.namespaces, self.predicates | other.predicates)

    def apply(self, graph: Graph) -> tuple[Graph, int]:
        """The graph without the excluded triples, and how many were left out. Nothing excluded: the same graph."""
        if not self.active:
            return graph, 0
        kept = Graph()
        removed = 0
        for triple in graph:
            if self.excludes(triple[1]):
                removed += 1
            else:
                kept.add(triple)
        return kept, removed

    def context_predicates(self) -> list[str]:
        """Everything left out of property statistics: ``rdf:type`` always, plus the caller's predicates."""
        return sorted({_RDF_TYPE, *self.predicates})

    def context_namespaces(self) -> list[str]:
        return sorted(self.namespaces)
