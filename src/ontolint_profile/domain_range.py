"""Domain and range conformance of data assertions (docs/population-metrics.md, section 5).

Each data triple whose predicate (``rdf:type`` excluded) has ``rdfs:domain`` /
``rdfs:range`` in the ontology is classified per side as one of:

``compatible``, ``incompatible``, ``unknown`` (node absent from ``types``),
``not_applicable`` (no constraint declared) or ``not_evaluable`` (a constraint is a
blank node, restriction, union or defined datatype that cannot be evaluated here, or
nothing is known about the value of a literal of an unknown datatype).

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
  datatype. Its definition is not interpreted (``_definitions``): where it has one, a literal outside a built-in
  datatype it is restricted from, equivalent to or (``rdfs:subClassOf``) a subset of is ``incompatible`` and any other
  well-formed literal of another datatype is ``not_evaluable``; without one a literal of a known datatype is
  ``incompatible`` (an unknown datatype: see below).
* A datatype is unknown here when it is neither an XSD built-in nor an RDF or OWL datatype named above (a mistyped
  ``xsd:Integer`` is unknown too, as is ``rdfs:Literal`` written as a literal's datatype). Nothing is known about the
  value of its literal: it is ``compatible`` with its own datatype (by name, the text unchecked), ``rdfs:Literal`` and
  ``rdfs:Resource``, ``incompatible`` with a class, with ``rdf:langString`` (unless the ontology defines the datatype,
  gives it a built-in supertype, or leads from it to a datatype of tagged strings) and where a built-in base of it and
  one of the range have disjoint value spaces (``_value_spaces``), and ``not_evaluable`` against every other datatype
  range. ``rdfs:subClassOf`` never makes it ``compatible``: whether the text is a value of that datatype cannot be
  checked.
* The text of a literal whose datatype restricts or is equivalent to an XSD datatype must be in that datatype's lexical
  space, or the literal is ``incompatible`` with every range but ``rdfs:Literal`` and ``rdfs:Resource``.
* Resources never satisfy a datatype range; literals never satisfy a class range and, having no types, are never
  ``unknown``. A range the ontology does not declare a datatype is read as a class range, except that a literal typed
  with that very IRI is ``not_evaluable`` unless the ontology declares it a class.
* Policy, not proof: a well-formed literal of another, known datatype is ``incompatible`` with a declared datatype of
  which nothing else is said, and with a mistyped XSD range.
* Rates use ``applicable`` (compatible + incompatible + unknown + not_evaluable) as
  denominator and are ``None`` when it is zero. ``unknown`` is never merged into
  ``incompatible``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, NamedTuple

from rdflib import RDF, RDFS, XSD, Graph, Literal, URIRef
from rdflib.namespace import OWL
from rdflib.term import Node

from ._blank_labels import BlankLabels
from .xsd import derives_from, is_ill_typed, is_lexical_form, literal_datatype, primitive_of, satisfies_range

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
# A literal of one of these, or of an XSD built-in, has a value known to be or not to be inside another datatype.
_KNOWN_LITERAL_TYPES = frozenset(
    str(t) for t in (RDF.langString, RDF.XMLLiteral, RDF.HTML, RDF.JSON, RDF.PlainLiteral, OWL.real, OWL.rational)
)
# The two XSD datatypes without a lexical mapping of their own, and the three list types, which _PARENT leaves out.
_ABSTRACT = frozenset({_ANY_SIMPLE_TYPE, _XSD + "anyAtomicType"})
_LIST_TYPES = frozenset(_XSD + name for name in ("NMTOKENS", "IDREFS", "ENTITIES"))
_CLASS_TYPES = (OWL.Class, RDFS.Class, OWL.DeprecatedClass)
_BUILT_IN_CLASSES = frozenset({OWL.Thing, OWL.Nothing})
# Names of the value spaces that are not an XSD primitive's. owl:real holds owl:rational, which holds xsd:decimal.
_DECIMAL = _XSD + "decimal"
_STRINGS = _XSD + "string"
_TAGGED = str(RDF.langString)
_LISTS = "list"
# rdf:XMLLiteral, rdf:HTML, rdf:JSON, rdfs:Literal and the abstract XSD types are left out: they prove nothing.
_SPACES = {
    str(OWL.real): frozenset({_DECIMAL}),
    str(OWL.rational): frozenset({_DECIMAL}),
    _TAGGED: frozenset({_TAGGED}),
    str(RDF.PlainLiteral): frozenset({_STRINGS, _TAGGED}),
    **dict.fromkeys(_LIST_TYPES, frozenset({_LISTS})),
}
# Datatypes outside XSD whose value spaces satisfies_range knows, so that they can be the base of a definition.
_OTHER_BASES = frozenset({RDF.langString, RDF.PlainLiteral, OWL.real, OWL.rational})
# Every value belongs to these, or to no XSD datatype at all (a tagged string): as a base they rule nothing out.
_UNIVERSAL = frozenset(URIRef(_XSD + name) for name in ("anySimpleType", "anyAtomicType"))
# Predicates that define the named datatype they are written on.
_DEFINING = (OWL.onDatatype, OWL.datatypeComplementOf, OWL.oneOf, OWL.unionOf, OWL.intersectionOf)
_DATA_RANGE_TYPES = (RDFS.Datatype, OWL.DataRange)


class _Definitions(NamedTuple):
    """What the ontology says about its own datatypes."""

    # Named datatypes with a definition or a built-in supertype, each with the built-in datatypes its values belong to.
    bases: Mapping[URIRef, frozenset[URIRef]] = MappingProxyType({})
    # Those with a definition: a literal typed with one of them may have a value that is known elsewhere.
    own: frozenset[URIRef] = frozenset()
    # Those restricted from or equivalent to XSD datatypes, whose lexical spaces their literals share.
    lexical: Mapping[URIRef, frozenset[URIRef]] = MappingProxyType({})
    # IRIs with an rdfs:subClassOf or owl:equivalentClass path, declared or not, to a datatype of tagged strings.
    tagged: frozenset[Node] = frozenset()
    # IRIs declared to be classes, so that a literal typed with one is still no instance of it.
    classes: frozenset[Node] = _BUILT_IN_CLASSES


_NO_DEFINITIONS = _Definitions()


def _is_datatype(uri: Node) -> bool:
    return str(uri).startswith(_XSD) or uri in _OTHER_DATATYPES


def _has_known_value(datatype: str) -> bool:
    """Whether the value of a literal of ``datatype`` can be placed inside or outside another datatype."""
    if datatype in _KNOWN_LITERAL_TYPES or datatype in _LIST_TYPES:
        return True
    return datatype not in _ABSTRACT and derives_from(datatype, _ANY_SIMPLE_TYPE)


def _value_spaces(datatype: str) -> frozenset[str] | None:
    """The disjoint value spaces that the values of a built-in datatype lie in; ``None`` where nothing is certain."""
    if (spaces := _SPACES.get(datatype)) is not None:
        return spaces
    primitive = primitive_of(datatype)
    return None if primitive is None else frozenset({primitive})


def _disjoint(values: frozenset[URIRef], constraint: URIRef, definitions: _Definitions) -> bool:
    """Whether nothing that is in every one of ``values`` can be in ``constraint``.

    Each of ``values``, and each base of ``constraint``, is a necessary condition, so one disjoint pair proves it.
    """
    targets = definitions.bases.get(constraint, frozenset({constraint}))
    spaces = [_value_spaces(str(value)) for value in values]
    for target in targets:
        other = _value_spaces(str(target))
        if other is not None and any(own is not None and own.isdisjoint(other) for own in spaces):
            return True
    return False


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


def _base_conditions(ontology: Graph, datatype_nodes: set[Node], *, subclasses: bool) -> dict[Node, set[URIRef]]:
    """The known datatypes that every value of each datatype node must belong to, where the ontology says so.

    ``owl:onDatatype`` and ``owl:equivalentClass`` say so about values and lexical forms; ``subclasses`` adds
    ``rdfs:subClassOf``, which speaks of values only.
    """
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
    pairs = list(ontology.subject_objects(OWL.equivalentClass))
    pairs += [(right, left) for left, right in pairs]
    if subclasses:
        pairs += ontology.subject_objects(RDFS.subClassOf)
    for node, other in pairs:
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


def _may_hold_tagged_strings(ontology: Graph) -> frozenset[Node]:
    """The nodes from which ``rdfs:subClassOf`` or equivalence leads to ``rdf:langString`` or ``rdf:PlainLiteral``.

    Unlike the bases, this follows undeclared IRIs too: it is only used to withhold a violation.
    """
    found: set[Node] = set()
    pending: list[Node] = [RDF.langString, RDF.PlainLiteral]
    while pending:
        node = pending.pop()
        below = [*ontology.subjects(RDFS.subClassOf, node), *ontology.subjects(OWL.equivalentClass, node)]
        for other in (*below, *ontology.objects(node, OWL.equivalentClass)):
            if other not in found:
                found.add(other)
                pending.append(other)
    return frozenset(found)


def _definitions(ontology: Graph, datatype_nodes: set[Node]) -> _Definitions:
    """Read the definitions of the ontology's datatypes, without interpreting them.

    Only the base of a restriction (``owl:onDatatype``), equivalence and ``rdfs:subClassOf`` are followed, because they
    give a necessary condition: a value outside a base is outside the datatype. An empty set of bases means that nothing
    can be ruled out. Unions, intersections, complements and enumerations give no condition. A subclass of nothing
    built-in (``rdfs:subClassOf rdfs:Literal``) is not a definition.
    """
    stated = _base_conditions(ontology, datatype_nodes, subclasses=False)
    subsets = _base_conditions(ontology, datatype_nodes, subclasses=True)
    defining = {s for p in _DEFINING for s in ontology.subjects(p)}
    defining.update(n for pair in ontology.subject_objects(OWL.equivalentClass) for n in pair)
    bounded = {n for n in ontology.subjects(RDFS.subClassOf) if subsets.get(n)}

    def named(nodes: set[Node]) -> list[URIRef]:
        return [n for n in nodes & datatype_nodes if isinstance(n, URIRef) and not _is_datatype(n)]

    own = frozenset(named(defining))
    classes = {s for t in _CLASS_TYPES for s in ontology.subjects(RDF.type, t)}
    return _Definitions(
        bases={node: frozenset(subsets.get(node, ())) for node in (*own, *named(bounded))},
        own=own,
        lexical={node: frozenset(b for b in stated.get(node, ()) if str(b).startswith(_XSD)) for node in own},
        tagged=_may_hold_tagged_strings(ontology),
        classes=_BUILT_IN_CLASSES | classes,
    )


def _check_literal(  # noqa: PLR0913
    constraint: URIRef,
    lit: Literal,
    is_range: bool,
    is_datatype: bool,
    *,
    definitions: _Definitions,
    exact: bool,
) -> str:
    if not is_range:
        return "incompatible"
    # In RDFS every literal value is a resource; owl:Thing holds individuals only.
    if constraint in (RDFS.Resource, RDFS.Literal):
        return "compatible"
    datatype = literal_datatype(lit)
    # An ill-typed literal has no value, so no definition can admit it. Nor has text outside the lexical space of an
    # XSD datatype that the literal's own datatype restricts or is equivalent to.
    lexical = definitions.lexical.get(URIRef(datatype), ())
    if is_ill_typed(lit, exact=exact) or not all(is_lexical_form(str(lit), str(b), exact=exact) for b in lexical):
        return "incompatible"
    if not is_datatype:
        return _against_class(constraint, datatype, definitions)
    if satisfies_range(lit, constraint, exact=exact):
        return "compatible"
    return _outside_or_undecided(constraint, lit, definitions, exact=exact)


def _against_class(constraint: URIRef, datatype: str, definitions: _Definitions) -> str:
    """The verdict on a literal of ``datatype`` against a range that is read as a class.

    A literal is never an instance of a class. But an IRI that types this very literal, and that nothing declares a
    class, may be a datatype the ontology does not declare.
    """
    undeclared = datatype == str(constraint) and constraint not in definitions.classes
    return "not_evaluable" if undeclared else "incompatible"


def _outside_or_undecided(constraint: URIRef, lit: Literal, definitions: _Definitions, *, exact: bool) -> str:
    """The verdict on a well-formed literal that the datatype range ``constraint`` is not known to hold."""
    datatype = literal_datatype(lit)
    if not _has_known_value(datatype):
        values = definitions.bases.get(URIRef(datatype), frozenset())
        if _disjoint(values, constraint, definitions):
            return "incompatible"
        # Only a language-tagged literal is an rdf:langString, unless the ontology says more about this datatype.
        name = URIRef(datatype)
        silent = not values and name not in definitions.own and name not in definitions.tagged
        return "incompatible" if constraint == RDF.langString and silent else "not_evaluable"
    bases = definitions.bases.get(constraint)
    if bases is None:
        return "incompatible"
    outside = not all(satisfies_range(lit, base, exact=exact) for base in bases)
    return "incompatible" if outside else "not_evaluable"


def _check_one(  # noqa: PLR0913
    constraint: URIRef,
    node: Node,
    types: Mapping[Node, frozenset[URIRef]],
    is_range: bool,
    datatypes: frozenset[URIRef] = frozenset(),
    *,
    definitions: _Definitions = _NO_DEFINITIONS,
    exact: bool,
) -> str:
    is_datatype = _is_datatype(constraint) or constraint in datatypes or constraint in definitions.bases
    if isinstance(node, Literal):
        return _check_literal(constraint, node, is_range, is_datatype, definitions=definitions, exact=exact)
    if is_range and is_datatype:
        return "incompatible"
    if constraint in _ANY_RESOURCE:
        return "compatible"
    node_types = types.get(node)
    if node_types is None:
        return "unknown"
    return "compatible" if constraint in node_types else "incompatible"


def _render(node: Node, labels: BlankLabels) -> str:
    """URIs as bare strings; literals in N3 form, blank nodes as ``_:`` and a label (unambiguous)."""
    if not isinstance(node, Literal):
        return labels(node)
    if node.ill_typed and node.datatype is not None:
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
    definitions: _Definitions = _NO_DEFINITIONS,
    exact: bool,
) -> str:
    """The state of a node against a non-empty list of constraints."""
    results = {
        _check_one(c, node, types, is_range, datatypes, definitions=definitions, exact=exact)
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

    definitions = _definitions(ontology, datatype_nodes)

    totals = {"domain": _empty(), "range": _empty()}
    per_prop: dict[str, dict[str, dict[str, int]]] = {}
    violations: list[tuple[str, str, str, str]] = []
    labels = BlankLabels(data)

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
                    constraints,
                    node,
                    types,
                    is_range,
                    datatypes,
                    definitions=definitions,
                    exact=exact_lexical_forms,
                )
            totals[side][state] += 1
            props[side][state] += 1
            if state == "incompatible":
                violations.append((side, str(p), _render(s, labels), _render(o, labels)))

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
