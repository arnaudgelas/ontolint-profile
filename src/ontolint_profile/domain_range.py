"""Domain and range conformance of data assertions (docs/population-metrics.md, section 5).

Each data triple whose predicate (``rdf:type`` excluded) has ``rdfs:domain`` /
``rdfs:range`` in the ontology is classified per side as one of:

``compatible``, ``incompatible``, ``unknown`` (node absent from ``types``),
``not_applicable`` (no constraint declared) or ``not_evaluable`` (a constraint is a
blank node, restriction, union or defined datatype that cannot be evaluated here).

Semantics:

* Multiple domains/ranges form a conjunction (RDFS). Precedence over constraints:
  any definite violation => ``incompatible``; else any unevaluable constraint =>
  ``not_evaluable``; else untyped node => ``unknown``; else ``compatible``.
* Type sets are used as given: callers choose input-only or RDFS-closed. This
  module only tests membership and never reasons.
* ``rdfs:Resource`` is satisfied by any resource; ``owl:Thing`` likewise.
* Datatype ranges (XSD namespace, ``rdf:langString``, ``rdfs:Literal``) follow
  :func:`ontolint_profile.xsd.satisfies_range`: the literal's value must be in the
  range's value space. A datatype derived from the range satisfies it (an
  ``xsd:integer`` literal satisfies ``xsd:decimal``), an integral value inside an
  integer range's bounds satisfies it (``"3"^^xsd:integer`` satisfies ``xsd:int``),
  and an ill-typed literal satisfies none. Plain literal = ``xsd:string``,
  language-tagged = ``rdf:langString``. ``rdfs:Literal`` and ``rdfs:Resource`` accept
  any literal (``owl:Thing`` does not). A range the ontology declares ``a rdfs:Datatype`` outside those namespaces
  is satisfied by a literal of exactly that datatype. Its definition (facets, ``owl:equivalentClass``) is not
  interpreted, so where it has one, a well-formed literal of another datatype is ``not_evaluable``; without one it is
  ``incompatible``. Resources never satisfy a datatype range; literals never satisfy a class range and, having no
  types, are never ``unknown``.
* Rates use ``applicable`` (compatible + incompatible + unknown + not_evaluable) as
  denominator and are ``None`` when it is zero. ``unknown`` is never merged into
  ``incompatible``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from rdflib import RDF, RDFS, XSD, Graph, Literal, URIRef
from rdflib.namespace import OWL
from rdflib.term import Node

from .xsd import is_ill_typed, satisfies_range

MAX_VIOLATIONS = 100
_STATES = (
    "compatible",
    "incompatible",
    "unknown",
    "not_applicable",
    "not_evaluable",
    "not_evaluable_unresolved_imports",
)
_UNRESOLVED = "not_evaluable_unresolved_imports"
_CAVEAT_EFFECT = (
    "owl:imports were not followed: results cover only the constraints declared in the provided ontology; "
    "assertions whose predicate has no declared domain/range there are not evaluable."
)
_XSD = str(XSD)
_ANY_RESOURCE = frozenset({RDFS.Resource, OWL.Thing})


def _is_datatype(uri: URIRef) -> bool:
    return str(uri).startswith(_XSD) or uri in (RDF.langString, RDF.XMLLiteral, RDF.HTML, RDF.JSON, RDFS.Literal)


def _defined_datatypes(ontology: Graph, declared: frozenset[URIRef]) -> frozenset[URIRef]:
    """Datatypes the ontology defines in terms of something else, a definition this module does not interpret.

    A name is such a datatype when it has ``owl:onDatatype`` or ``owl:datatypeComplementOf``, or is equivalent to one
    that does, to a declared or built-in datatype, or (being declared a datatype itself) to anything at all.
    """
    direct = {s for p in (OWL.onDatatype, OWL.datatypeComplementOf) for s in ontology.subjects(p)}
    data_ranges = direct | set(ontology.subjects(RDF.type, RDFS.Datatype))  # blank data ranges included
    defined = {node for node in direct if isinstance(node, URIRef)}
    for left, right in ontology.subject_objects(OWL.equivalentClass):
        for name, other in ((left, right), (right, left)):
            known = other in data_ranges or (isinstance(other, URIRef) and _is_datatype(other))
            if isinstance(name, URIRef) and not _is_datatype(name) and (known or name in declared):
                defined.add(name)
    return frozenset(defined)


def _check_literal(  # noqa: PLR0913
    constraint: URIRef, lit: Literal, is_range: bool, is_datatype: bool, *, is_defined: bool, exact: bool
) -> str:
    if not is_range:
        return "incompatible"
    # In RDFS every literal value is a resource; owl:Thing holds individuals only.
    if constraint == RDFS.Resource or (is_datatype and satisfies_range(lit, constraint, exact=exact)):
        return "compatible"
    # An ill-typed literal has no value, so no definition can admit it.
    return "not_evaluable" if is_defined and not is_ill_typed(lit, exact=exact) else "incompatible"


def _check_one(  # noqa: PLR0913
    constraint: URIRef,
    node: Node,
    types: Mapping[Node, frozenset[URIRef]],
    is_range: bool,
    datatypes: frozenset[URIRef] = frozenset(),
    *,
    defined: frozenset[URIRef] = frozenset(),
    exact: bool,
) -> str:
    is_datatype = _is_datatype(constraint) or constraint in datatypes or constraint in defined
    if isinstance(node, Literal):
        return _check_literal(constraint, node, is_range, is_datatype, is_defined=constraint in defined, exact=exact)
    if is_range and is_datatype:
        return "incompatible"
    if constraint in _ANY_RESOURCE:
        return "compatible"
    node_types = types.get(node)
    if node_types is None:
        return "unknown"
    return "compatible" if constraint in node_types else "incompatible"


def _render(node: Node) -> str:
    """URIs as bare strings; literals and blank nodes in N3 form (unambiguous)."""
    if isinstance(node, URIRef):
        return str(node)
    if isinstance(node, Literal) and node.ill_typed and node.datatype is not None:
        # rdflib's n3() warns when it cannot cast an ill-typed xsd:float or xsd:double; the form is the same without it.
        return f"{Literal(str(node)).n3()}^^<{node.datatype}>"
    return node.n3()


def _classify(  # noqa: PLR0913
    constraints: list[Node],
    node: Node,
    types: Mapping[Node, frozenset[URIRef]],
    is_range: bool,
    datatypes: frozenset[URIRef] = frozenset(),
    *,
    defined: frozenset[URIRef] = frozenset(),
    exact: bool,
) -> str:
    """The state of a node against a non-empty list of constraints."""
    results = {
        _check_one(c, node, types, is_range, datatypes, defined=defined, exact=exact)
        if isinstance(c, URIRef)
        else "not_evaluable"
        for c in constraints
    }
    for state in ("incompatible", "not_evaluable", "unknown"):
        if state in results:
            return state
    return "compatible"


def _empty() -> dict[str, int]:
    return dict.fromkeys(_STATES, 0)


def _finalize(counts: Mapping[str, int]) -> dict[str, Any]:
    out: dict[str, Any] = {s: counts[s] for s in _STATES}
    applicable = sum(counts[s] for s in ("compatible", "incompatible", "unknown", "not_evaluable"))
    out["applicable"] = applicable

    def rate(n: int) -> float | None:
        return n / applicable if applicable else None

    out["compatible_rate"] = rate(counts["compatible"])
    out["violation_rate"] = rate(counts["incompatible"])
    out["unknown_rate"] = rate(counts["unknown"])
    return dict(sorted(out.items()))


def evaluate_domain_range(
    ontology: Graph,
    data: Graph,
    types: Mapping[Node, frozenset[URIRef]],
    *,
    imports_unresolved: bool = False,
    exact_lexical_forms: bool = False,
) -> dict[str, Any]:
    """Evaluate rdfs:domain / rdfs:range conformance of ``data`` against ``ontology``.

    With ``imports_unresolved`` an assertion whose predicate has no declared constraint is
    counted as ``not_evaluable_unresolved_imports`` (excluded from ``applicable``) instead of
    ``not_applicable``, and ``import_caveat`` explains the limited coverage.

    ``exact_lexical_forms`` is true when ``data`` was parsed inside :func:`ontolint_profile.xsd.exact_lexical_forms`, so
    a literal's text is the author's own and lower-case ``inf``/``nan`` are not valid ``xsd:float`` spellings; the
    default reads a graph the caller parsed, where rdflib wrote those spellings itself.
    """
    domains: dict[Node, list[Node]] = defaultdict(list)
    ranges: dict[Node, list[Node]] = defaultdict(list)
    for p, o in ontology.subject_objects(RDFS.domain):
        domains[p].append(o)
    for p, o in ontology.subject_objects(RDFS.range):
        ranges[p].append(o)
    datatypes = frozenset(d for d in ontology.subjects(RDF.type, RDFS.Datatype) if isinstance(d, URIRef))

    defined = _defined_datatypes(ontology, datatypes)

    totals = {"domain": _empty(), "range": _empty()}
    per_prop: dict[str, dict[str, dict[str, int]]] = {}
    violations: list[tuple[str, str, str, str]] = []

    for s, p, o in data:
        if p == RDF.type:
            continue
        props = per_prop.setdefault(str(p), {"domain": _empty(), "range": _empty()})
        for side, node, table in (("domain", s, domains), ("range", o, ranges)):
            constraints = table.get(p, [])
            if not constraints:
                state = _UNRESOLVED if imports_unresolved else "not_applicable"
            else:
                is_range = side == "range"
                state = _classify(
                    constraints, node, types, is_range, datatypes, defined=defined, exact=exact_lexical_forms
                )
            totals[side][state] += 1
            props[side][state] += 1
            if state == "incompatible":
                violations.append((side, str(p), _render(s), _render(o)))

    violations.sort()
    shown = violations[:MAX_VIOLATIONS]
    return {
        "domain": _finalize(totals["domain"]),
        "range": _finalize(totals["range"]),
        "by_property": {
            prop: {side: _finalize(c) for side, c in sides.items()} for prop, sides in sorted(per_prop.items())
        },
        "violations": [{"subject": s, "predicate": p, "object": o, "side": side} for side, p, s, o in shown],
        "violations_truncated": len(violations) > MAX_VIOLATIONS,
        "import_caveat": {"unresolved_imports": True, "effect": _CAVEAT_EFFECT} if imports_unresolved else None,
    }
