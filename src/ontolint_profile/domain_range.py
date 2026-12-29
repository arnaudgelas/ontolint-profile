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
  any literal (``owl:Thing`` does not). ``owl:real``, ``owl:rational`` and ``rdf:PlainLiteral`` are datatypes too.
* A range the ontology declares ``a rdfs:Datatype`` (or ``owl:DataRange``) is satisfied by a literal of exactly that
  datatype. Its definition is not interpreted (``_defined_datatypes``): where it has one, a literal outside a built-in
  datatype it is restricted from or equivalent to is ``incompatible`` and any other well-formed literal of another
  datatype is ``not_evaluable``; without one it is ``incompatible``. Resources never satisfy a datatype range; literals
  never satisfy a class range and, having no types, are never ``unknown``.
* Rates use ``applicable`` (compatible + incompatible + unknown + not_evaluable) as
  denominator and are ``None`` when it is zero. ``unknown`` is never merged into
  ``incompatible``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from rdflib import RDF, RDFS, XSD, Graph, Literal, URIRef
from rdflib.namespace import OWL
from rdflib.term import Node

from .xsd import derives_from, is_ill_typed, literal_datatype, satisfies_range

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
_ANY_SIMPLE_TYPE = _XSD + "anySimpleType"
# Datatypes of the OWL 2 datatype map and of RDF that are outside the XSD namespace.
_OTHER_DATATYPES = frozenset(
    {RDF.langString, RDF.XMLLiteral, RDF.HTML, RDF.JSON, RDF.PlainLiteral, RDFS.Literal, OWL.real, OWL.rational}
)
# A literal of one of these, or of an XSD datatype, has a value known to be or not to be inside another datatype.
_KNOWN_LITERAL_TYPES = frozenset(
    str(t) for t in (RDF.langString, RDF.XMLLiteral, RDF.HTML, RDF.JSON, RDF.PlainLiteral, OWL.real, OWL.rational)
)
# Datatypes outside XSD whose value spaces satisfies_range knows, so that they can be the base of a definition.
_OTHER_BASES = frozenset({RDF.langString, RDF.PlainLiteral, OWL.real, OWL.rational})
# Every value belongs to these, or to no XSD datatype at all (a tagged string): as a base they rule nothing out.
_UNIVERSAL = frozenset(URIRef(_XSD + name) for name in ("anySimpleType", "anyAtomicType"))
# Predicates that define the named datatype they are written on.
_DEFINING = (OWL.onDatatype, OWL.datatypeComplementOf, OWL.oneOf, OWL.unionOf, OWL.intersectionOf)
_DATA_RANGE_TYPES = (RDFS.Datatype, OWL.DataRange)
_OWL_AND_PLAIN = frozenset({RDF.PlainLiteral, OWL.real, OWL.rational})


def _is_datatype(uri: Node) -> bool:
    return str(uri).startswith(_XSD) or uri in _OTHER_DATATYPES


def _datatype_nodes(ontology: Graph) -> set[Node]:
    """Every node that stands for a datatype, blank data ranges included.

    Those typed ``rdfs:Datatype`` or ``owl:DataRange``, those with ``owl:onDatatype`` or ``owl:datatypeComplementOf``,
    built-in datatypes, and whatever is ``owl:equivalentClass`` to one of these, however long the chain.
    """
    found: set[Node] = {s for t in _DATA_RANGE_TYPES for s in ontology.subjects(RDF.type, t)}
    found.update(s for p in (OWL.onDatatype, OWL.datatypeComplementOf) for s in ontology.subjects(p))
    equivalent: dict[Node, set[Node]] = defaultdict(set)
    for left, right in ontology.subject_objects(OWL.equivalentClass):
        equivalent[left].add(right)
        equivalent[right].add(left)
    found.update(node for node in equivalent if _is_datatype(node))
    pending = list(found)
    while pending:
        for node in equivalent.get(pending.pop(), ()):
            if node not in found:
                found.add(node)
                pending.append(node)
    return found


def _base_conditions(ontology: Graph, datatype_nodes: set[Node]) -> dict[Node, set[URIRef]]:
    """The known datatypes that every value of each datatype node must belong to, where the ontology says so."""
    bases: dict[Node, set[URIRef]] = defaultdict(set)
    # inherits[a] holds the nodes whose conditions are also conditions of a.
    inherits: dict[Node, set[Node]] = defaultdict(set)

    def require(node: Node, other: Node) -> None:
        if other in _UNIVERSAL:
            return
        if isinstance(other, URIRef) and (other in _OTHER_BASES or derives_from(str(other), _ANY_SIMPLE_TYPE)):
            bases[node].add(other)  # a built-in; a mistyped XSD IRI rules nothing out
        elif not _is_datatype(other):  # nothing is concluded from rdfs:Literal, rdf:XMLLiteral and the like
            inherits[node].add(other)

    for node in set(ontology.subjects(OWL.onDatatype)):
        declared = list(ontology.objects(node, OWL.onDatatype))
        if len(declared) == 1:  # several are malformed
            require(node, declared[0])
    for left, right in ontology.subject_objects(OWL.equivalentClass):
        for node, other in ((left, right), (right, left)):
            if node in datatype_nodes and not _is_datatype(node):
                require(node, other)
    _propagate(bases, inherits)
    return bases


def _propagate(bases: dict[Node, set[URIRef]], inherits: Mapping[Node, set[Node]]) -> None:
    """Carry the conditions along ``inherits`` to a fixpoint.

    A worklist over the reverse edges: a node is revisited only when one it inherits from grew. The sets only grow and
    hold built-in datatypes only, so cycles end.
    """
    heirs: dict[Node, list[Node]] = defaultdict(list)
    for node, others in inherits.items():
        for other in others:
            heirs[other].append(node)
    pending = [node for node, conditions in bases.items() if conditions]
    while pending:
        node = pending.pop()
        for heir in heirs.get(node, ()):
            if not bases[node] <= bases[heir]:
                bases[heir] |= bases[node]
                pending.append(heir)


def _defined_datatypes(ontology: Graph, datatype_nodes: set[Node]) -> dict[URIRef, frozenset[URIRef]]:
    """Named datatypes the ontology defines, each with the built-in datatypes every one of its values must belong to.

    The definitions are not interpreted. Only the base of a restriction (``owl:onDatatype``) and equivalence are
    followed, because they give a necessary condition: a value outside a base is outside the datatype. An empty set
    means that nothing can be ruled out. Unions, intersections, complements and enumerations give no condition.
    """
    bases = _base_conditions(ontology, datatype_nodes)
    defining = {s for p in _DEFINING for s in ontology.subjects(p)}
    defining.update(n for pair in ontology.subject_objects(OWL.equivalentClass) for n in pair)
    return {
        node: frozenset(bases.get(node, ()))
        for node in defining & datatype_nodes
        if isinstance(node, URIRef) and not _is_datatype(node)
    }


def _check_literal(  # noqa: PLR0913
    constraint: URIRef,
    lit: Literal,
    is_range: bool,
    is_datatype: bool,
    *,
    defined: Mapping[URIRef, frozenset[URIRef]],
    exact: bool,
) -> str:
    if not is_range:
        return "incompatible"
    # In RDFS every literal value is a resource; owl:Thing holds individuals only.
    if constraint == RDFS.Resource or (is_datatype and satisfies_range(lit, constraint, exact=exact)):
        return "compatible"
    # A literal is never an instance of a class; an ill-typed one has no value, so no definition can admit it.
    if not is_datatype or is_ill_typed(lit, exact=exact):
        return "incompatible"
    datatype = literal_datatype(lit)
    if URIRef(datatype) in defined:
        return "not_evaluable"  # its own definition may put the value inside the range
    bases = defined.get(constraint)
    known = datatype.startswith(_XSD) or datatype in _KNOWN_LITERAL_TYPES
    if bases is not None:
        outside = known and not all(satisfies_range(lit, base, exact=exact) for base in bases)
        return "incompatible" if outside else "not_evaluable"
    # OWL 2 and RDF ranges: what their value space holds is decided by satisfies_range, except for unknown datatypes.
    return "not_evaluable" if constraint in _OWL_AND_PLAIN and not known else "incompatible"


def _check_one(  # noqa: PLR0913
    constraint: URIRef,
    node: Node,
    types: Mapping[Node, frozenset[URIRef]],
    is_range: bool,
    datatypes: frozenset[URIRef] = frozenset(),
    *,
    defined: Mapping[URIRef, frozenset[URIRef]] = MappingProxyType({}),
    exact: bool,
) -> str:
    is_datatype = _is_datatype(constraint) or constraint in datatypes or constraint in defined
    if isinstance(node, Literal):
        return _check_literal(constraint, node, is_range, is_datatype, defined=defined, exact=exact)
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
    defined: Mapping[URIRef, frozenset[URIRef]] = MappingProxyType({}),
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
    datatype_nodes = _datatype_nodes(ontology)
    datatypes = frozenset(d for d in datatype_nodes if isinstance(d, URIRef))

    defined = _defined_datatypes(ontology, datatype_nodes)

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
