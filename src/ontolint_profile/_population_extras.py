"""Pure helpers for the core population metrics.

Everything here is a function of already-parsed graphs and never mutates them.
Every pass is near-linear in the number of triples.
"""

from __future__ import annotations

import heapq
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from itertools import chain
from typing import Any

from rdflib import RDF, RDFS, XSD, BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL
from rdflib.term import Node

from .exclusions import Exclusions
from .reasoning import superclasses
from .stats import DEFAULT_DISTRIBUTION_LIMIT, summarize

NEVER_OBSERVED_CAP = 100
# Rows and columns of the coverage matrix: its entries grow with their product, so --distribution-limit cannot raise it.
COVERAGE_AXIS_CAP = 100


def ratio(numerator: int, denominator: int) -> float | None:
    """A rate is undefined (``None``) when its denominator is empty; never 0."""
    return numerator / denominator if denominator else None


def ontology_version(ontology: Graph) -> str | None:
    """``owl:versionIRI`` of the ontology, else ``owl:versionInfo``; the smallest string if several."""
    nodes = set(ontology.subjects(RDF.type, OWL.Ontology))
    iris = sorted(str(o) for n in nodes for o in ontology.objects(n, OWL.versionIRI) if isinstance(o, URIRef))
    if iris:
        return iris[0]
    infos = sorted(str(o) for n in nodes for o in ontology.objects(n, OWL.versionInfo) if isinstance(o, Literal))
    return infos[0] if infos else None


def connected_components(data: Graph) -> dict[str, Any]:
    """Weakly connected components over IRI/blank nodes joined by non-``rdf:type`` resource triples.

    Nodes are subjects and resource objects of non-type triples. A subject with only type or literal
    triples is a singleton; classes reached only as ``rdf:type`` objects are not nodes.
    """
    parent: dict[Node, Node] = {}

    def find(node: Node) -> Node:
        root = node
        while parent[root] != root:
            root = parent[root]
        while parent[node] != root:
            parent[node], node = root, parent[node]
        return root

    for subject, predicate, obj in data:
        parent.setdefault(subject, subject)
        if predicate == RDF.type or isinstance(obj, Literal):
            continue
        parent.setdefault(obj, obj)
        a, b = find(subject), find(obj)
        if a != b:
            parent[a] = b
    sizes = Counter(find(node) for node in parent)
    values = list(sizes.values())
    return {
        "count": len(values),
        "largest_size": max(values) if values else None,
        "size_distribution": summarize(values),
    }


def datatype_of(literal: Literal) -> str:
    """The datatype a literal is counted under: ``rdf:langString`` when language-tagged, ``xsd:string`` when plain."""
    if literal.language:
        return str(RDF.langString)
    return str(literal.datatype or XSD.string)  # RDF 1.1: a plain literal is xsd:string


def namespace_of(iri: str) -> str:
    """The IRI up to and including the last ``#`` or ``/``; the whole IRI when it has neither."""
    cut = max(iri.rfind("#"), iri.rfind("/"))
    return iri[: cut + 1] if cut >= 0 else iri


def _top(counter: Counter[str], key: str, limit: int) -> tuple[list[dict[str, Any]], int]:
    ranked = sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    return [{key: k, "count": c} for k, c in ranked[:limit]], sum(c for _, c in ranked[limit:])


def type_distribution(
    nodes: Iterable[Node],
    types: Mapping[Node, frozenset[URIRef]],
    *,
    count_literals: bool,
    limit: int = DEFAULT_DISTRIBUTION_LIMIT,
) -> dict[str, Any]:
    """Per-assertion type distribution; a multi-typed node adds one count to each of its classes."""
    classes: Counter[str] = Counter()
    untyped = literal = 0
    for node in nodes:
        if isinstance(node, Literal):
            literal += 1
        elif not types.get(node):
            untyped += 1
        else:
            classes.update(str(c) for c in types[node])
    top, other = _top(classes, "class", limit)
    result: dict[str, Any] = {
        "classes": top,
        "untyped": untyped,
        "other": other,
        "truncated": len(classes) > limit,
    }
    if count_literals:
        result["literal"] = literal
    return result


class PropertyAnalyzer:
    """Per-property metrics that need the type index, the ontology axioms or reciprocal lookups."""

    def __init__(
        self,
        ontology: Graph,
        data: Graph,
        types: Mapping[Node, frozenset[URIRef]],
        distribution_limit: int = DEFAULT_DISTRIBUTION_LIMIT,
        *,
        exclusions: Exclusions,
    ) -> None:
        self._ontology = ontology
        self._data = data
        self._types = types
        self._distribution_limit = distribution_limit
        self._exclusions = exclusions
        self._pairs: defaultdict[URIRef, list[tuple[Node, Node]]] = defaultdict(list)
        for subject, predicate, obj in data:
            if predicate != RDF.type and isinstance(predicate, URIRef):
                self._pairs[predicate].append((subject, obj))
        self._members: defaultdict[URIRef, set[Node]] = defaultdict(set)
        for subject, classes in types.items():
            for cls in classes:
                self._members[cls].add(subject)

    def analyze(self, term: URIRef, subjects_with_values: Iterable[Node]) -> dict[str, Any]:
        pairs = self._pairs.get(term, [])
        return {
            **self._zero_value(term, subjects_with_values),
            "object_uniqueness_rate": ratio(len({o for _, o in pairs}), len(pairs)),
            **self._namespaces(pairs),
            **self._self_loops(pairs),
            "subject_types": type_distribution(
                (s for s, _ in pairs), self._types, count_literals=False, limit=self._distribution_limit
            ),
            "object_types": type_distribution(
                (o for _, o in pairs), self._types, count_literals=True, limit=self._distribution_limit
            ),
            "inverse": self._inverse(term, pairs),
        }

    def _zero_value(self, term: URIRef, valued: Iterable[Node]) -> dict[str, Any]:
        domains = list(self._ontology.objects(term, RDFS.domain))
        result: dict[str, Any] = {
            "zero_value_applicability": "not_applicable",
            "domain_subject_count": None,
            "zero_value_subject_count": None,
            "zero_value_rate": None,
        }
        if not domains or self._exclusions.excludes(term):
            return result
        if len(domains) != 1 or not isinstance(domains[0], URIRef):
            result["zero_value_applicability"] = "not_evaluable"
            return result
        members = self._members.get(domains[0], set())
        zero = len(members.difference(valued))
        result.update(
            zero_value_applicability="applicable",
            domain_subject_count=len(members),
            zero_value_subject_count=zero,
            zero_value_rate=ratio(zero, len(members)),
        )
        return result

    def _namespaces(self, pairs: list[tuple[Node, Node]]) -> dict[str, Any]:
        counts = Counter(namespace_of(str(o)) for _, o in pairs if isinstance(o, URIRef))
        top, other = _top(counts, "namespace", self._distribution_limit)
        return {
            "object_namespaces": top,
            "object_namespaces_other": other,
            "object_namespaces_truncated": len(counts) > self._distribution_limit,
        }

    @staticmethod
    def _self_loops(pairs: list[tuple[Node, Node]]) -> dict[str, Any]:
        resources = sum(1 for _, o in pairs if not isinstance(o, Literal))
        loops = sum(1 for s, o in pairs if s == o and not isinstance(o, Literal))
        return {"self_loop_count": loops, "self_loop_rate": ratio(loops, resources)}

    def _inverse(self, term: URIRef, pairs: list[tuple[Node, Node]]) -> dict[str, Any] | None:
        inverses = {o for o in self._ontology.objects(term, OWL.inverseOf) if isinstance(o, URIRef)}
        inverses |= {s for s in self._ontology.subjects(OWL.inverseOf, term) if isinstance(s, URIRef)}
        if (term, RDF.type, OWL.SymmetricProperty) in self._ontology:
            inverses.add(term)
        if not inverses:
            return None
        inverse_of = sorted(str(i) for i in inverses)
        if self._exclusions.excludes(term) or any(self._exclusions.excludes(inv) for inv in inverses):
            return {
                "inverse_of": inverse_of,
                "inverse_assertion_count": None,
                "reciprocal_count": None,
                "reciprocal_rate": None,
            }
        reciprocal = sum(
            1 for s, o in pairs if not isinstance(o, Literal) and any((o, inv, s) in self._data for inv in inverses)
        )
        return {
            "inverse_of": inverse_of,
            "inverse_assertion_count": sum(len(self._pairs.get(i, ())) for i in inverses),
            "reciprocal_count": reciprocal,
            "reciprocal_rate": ratio(reciprocal, len(pairs)),
        }


def _kind_adoption(records: list[dict[str, Any]], *, include_deprecated: bool) -> dict[str, Any]:
    declared = [r for r in records if r["declared"]]
    eligible = [r for r in declared if r["eligible"]]
    observed = [r for r in eligible if r["assertion_count"] > 0]
    never = sorted(r["term"] for r in eligible if r["assertion_count"] == 0)
    total = sum(r["assertion_count"] for r in records)
    declared_volume = sum(r["assertion_count"] for r in declared)
    return {
        "eligible_declared": len(eligible),
        "observed_declared": len(observed),
        "adoption_rate_by_term": ratio(len(observed), len(eligible)),
        "adoption_rate_by_volume": ratio(declared_volume, total),
        "never_observed": {
            "count": len(never),
            "terms": never[:NEVER_OBSERVED_CAP],
            "truncated": len(never) > NEVER_OBSERVED_CAP,
        },
        "observed_only_in_metadata": sum(1 for r in eligible if r["observed_only_in_metadata"]),
        "excluded_deprecated": 0 if include_deprecated else sum(1 for r in declared if r["deprecated"]),
        "excluded_abstract": sum(1 for r in declared if r["abstract"]),
        "excluded_by_scope": sum(1 for r in declared if r["predicate_excluded"]),
    }


def adoption(records: Iterable[dict[str, Any]], *, include_deprecated: bool) -> dict[str, Any]:
    """Vocabulary adoption from the full term inventory (never from a page of it)."""
    everything = list(records)
    return {
        key: _kind_adoption([r for r in everything if r["kind"] == kind], include_deprecated=include_deprecated)
        for kind, key in (("class", "classes"), ("property", "properties"))
    }


def top_terms(records: Iterable[dict[str, Any]], top_k: int) -> dict[str, list[dict[str, Any]]]:
    """Top-k observed terms per kind by assertion count desc, then term asc."""
    out: dict[str, list[dict[str, Any]]] = {}
    everything = list(records)
    for kind, key in (("class", "classes"), ("property", "properties")):
        observed = [r for r in everything if r["kind"] == kind and r["assertion_count"] > 0]
        observed.sort(key=lambda r: (-r["assertion_count"], r["term"]))
        out[key] = [{"term": r["term"], "assertion_count": r["assertion_count"]} for r in observed[:top_k]]
    return out


def degree_by_class(
    data: Graph,
    out_degree: Mapping[Node, int],
    in_degree: Mapping[Node, int],
    types: Mapping[Node, frozenset[URIRef]],
    limit: int,
) -> dict[str, Any]:
    """Out- and in-degree summaries of the nodes of each class, of the untyped nodes and of the other classes.

    The nodes are every subject and every IRI or blank node an edge other than ``rdf:type`` points to, so a node that
    is only pointed at is counted, with out-degree 0. A class IRI that only ``rdf:type`` points to is not a node.
    Degrees count every triple, as ``graph.out_degree`` and ``graph.in_degree`` do. A node with several classes is in
    each of their rows; ``other`` holds, once, each typed node that no listed row holds.
    """
    nodes = set(out_degree)
    nodes.update(o for _, p, o in data if p != RDF.type and not isinstance(o, Literal))
    members: defaultdict[str, set[Node]] = defaultdict(set)
    untyped: set[Node] = set()
    for node in nodes:
        classes = types.get(node)
        if not classes:
            untyped.add(node)
            continue
        for cls in classes:
            members[str(cls)].add(node)
    ranked = sorted(members.items(), key=lambda item: (-len(item[1]), item[0]))
    listed: set[Node] = set[Node]().union(*(group for _, group in ranked[:limit]))

    def summaries(group: set[Node]) -> dict[str, Any]:
        return {
            "out_degree": summarize(out_degree.get(node, 0) for node in group),
            "in_degree": summarize(in_degree.get(node, 0) for node in group),
        }

    return {
        "classes": [{"class": cls, **summaries(group)} for cls, group in ranked[:limit]],
        "untyped": summaries(untyped),
        "other": summaries(nodes - untyped - listed),
        "truncated": len(ranked) > limit,
    }


# (kind, class IRI or "", datatype IRI or "") of one end of an edge. "" sorts first and is reported as null.
_End = tuple[str, str, str]


def _ends(node: Node, types: Mapping[Node, frozenset[URIRef]]) -> tuple[_End, ...]:
    """What one end of an edge counts as: each of its classes, else its literal datatype, else untyped."""
    if isinstance(node, Literal):
        return (("literal", "", datatype_of(node)),)
    classes = types.get(node)
    if classes:
        return tuple(("class", str(cls), "") for cls in classes)
    return (("blank_node" if isinstance(node, BNode) else "untyped", "", ""),)


_Ends = tuple[_End, ...]
# (predicate, what the subject counts as, what the object counts as) -> number of triples
_Grouped = Counter[tuple[str, _Ends, _Ends]]


def _grouped_edges(data: Graph, types: Mapping[Node, frozenset[URIRef]]) -> _Grouped:
    """Edges per (predicate, what the subject counts as, what the object counts as): class pairs not yet expanded."""
    ends: dict[Node, _Ends] = {}

    def ends_of(node: Node) -> _Ends:
        found = ends.get(node)
        if found is None:
            found = ends[node] = _ends(node, types)
        return found

    grouped: _Grouped = Counter()
    for subject, predicate, obj in data:
        if predicate == RDF.type or not isinstance(predicate, URIRef):
            continue
        sources = ends_of(subject)
        # A blank source is untyped. So is a literal one, which N3 allows: a source has no kind of its own for it.
        if sources[0][0] != "class":
            sources = (("untyped", "", ""),)
        grouped[str(predicate), sources, ends_of(obj)] += 1
    return grouped


def _target_counts(entries: list[tuple[tuple[int, ...], int]]) -> Counter[int]:
    """Assertions per target over one (source, predicate) pair's groups."""
    # Most groups hold a single triple; counting those together is done in C.
    counts = Counter(chain.from_iterable(targets for targets, count in entries if count == 1))
    for targets, count in entries:
        if count != 1:
            for target in targets:
                counts[target] += count
    return counts


def _top_signatures(grouped: _Grouped, limit: int) -> tuple[list[tuple[_End, str, _End, int]], int, int]:
    """The ``limit`` largest signatures, the number of distinct ones and the sum of all their counts.

    One (source, predicate) pair is counted at a time, so only its targets and fewer than ``2 * limit`` candidate rows
    are held between pairs. The candidates are cut back to ``limit`` only once they have doubled: cutting after every
    pair would cost the pairs times ``limit``, quadratic in the rows when the limit is large. Ends are replaced by their
    rank in sorted order, which keeps the order of ties and makes them cheap to compare.
    """
    order = sorted({end for _, sources, targets in grouped for end in chain(sources, targets)})
    rank = {end: index for index, end in enumerate(order)}
    predicates: defaultdict[str, list[tuple[_Ends, tuple[tuple[int, ...], int]]]] = defaultdict(list)
    for (iri, sources, targets), count in grouped.items():
        predicates[iri].append((sources, (tuple(rank[end] for end in targets), count)))

    best: list[tuple[int, tuple[int, str, int]]] = []  # (-count, signature)
    cut: tuple[int, tuple[int, str, int]] | None = None  # the last row kept by the latest cut
    distinct = assertions = 0
    for iri, groups in predicates.items():
        # Split by source one predicate at a time: for all predicates at once this is as large as sources x predicates.
        by_source: defaultdict[int, list[tuple[tuple[int, ...], int]]] = defaultdict(list)
        for sources, entry in groups:  # one entry object, shared by every source
            for end in sources:
                by_source[rank[end]].append(entry)
        for source, entries in by_source.items():
            counts = _target_counts(entries)
            distinct += len(counts)
            assertions += sum(counts.values())
            # Once ``limit`` rows have been kept, a signature below the last of them cannot enter the list, nor one
            # with its count that sorts later.
            floor = 0
            if cut is not None:
                worst, (worst_source, worst_iri, _) = cut
                floor = -worst + ((source, iri) > (worst_source, worst_iri))
            best.extend((-count, (source, iri, target)) for target, count in counts.items() if count >= floor)
            if len(best) >= 2 * limit:
                best = heapq.nsmallest(limit, best)
                cut = best[-1] if best else None
    top = heapq.nsmallest(limit, best)
    return [(order[s], iri, order[t], -count) for count, (s, iri, t) in top], distinct, assertions


def edge_signatures(data: Graph, types: Mapping[Node, frozenset[URIRef]], limit: int) -> dict[str, Any]:
    """Assertions per (source class, predicate, target class), ``rdf:type`` edges left out.

    A source is a class or ``untyped`` (blank nodes included); a target is a class, ``literal`` with its datatype,
    ``blank_node`` (a blank node with no IRI class) or ``untyped``. A multi-typed end counts once for each class, so
    counts can sum to more than the assertions.

    The signatures can outnumber the triples by far (classes of the subject times classes of the object, on every
    triple), so they are never all held at once. Time is linear in the triples plus, for each distinct (type set,
    predicate, type set), the product of the two set sizes, then sorting of the candidate rows. Memory is that of the
    distinct groups, of one predicate's groups repeated per subject class, and of the rows kept.
    """
    top, distinct, assertions = _top_signatures(_grouped_edges(data, types), limit)
    return {
        "signatures": [
            {
                "source_kind": source_kind,
                "source_class": source_class or None,
                "predicate": predicate,
                "target_kind": target_kind,
                "target_class": target_class or None,
                "target_datatype": datatype or None,
                "count": count,
            }
            for (source_kind, source_class, _), predicate, (target_kind, target_class, datatype), count in top
        ],
        "other": assertions - sum(count for *_, count in top),
        "distinct_signature_count": distinct,
        "truncated": distinct > len(top),
    }


def predicates_by_subject(data: Graph) -> dict[Node, set[URIRef]]:
    """The distinct predicates, ``rdf:type`` left out, of every subject (an empty set for one that only has types)."""
    used: dict[Node, set[URIRef]] = {}
    for subject, predicate, _ in data:
        found = used.setdefault(subject, set())
        if predicate != RDF.type and isinstance(predicate, URIRef):
            found.add(predicate)
    return used


def _ranked_classes(types: Mapping[Node, frozenset[URIRef]]) -> list[tuple[URIRef, set[Node]]]:
    """Classes with their instances, most instances first, then by IRI."""
    members: defaultdict[URIRef, set[Node]] = defaultdict(set)
    for node, classes in types.items():
        for cls in classes:
            members[cls].add(node)
    return sorted(members.items(), key=lambda item: (-len(item[1]), str(item[0])))


def predicates_per_entity(
    used: Mapping[Node, set[URIRef]], types: Mapping[Node, frozenset[URIRef]], limit: int
) -> dict[str, Any]:
    """How many distinct predicates a subject uses: all, per class, untyped, and typed ones in no listed class."""
    ranked = _ranked_classes(types)
    listed: set[Node] = set(chain.from_iterable(group for _, group in ranked[:limit]))

    def summary(nodes: Iterable[Node]) -> dict[str, Any]:
        return summarize(len(used[node]) for node in nodes)

    return {
        "all": summary(used),
        "classes": [{"class": str(cls), "predicates": summary(group)} for cls, group in ranked[:limit]],
        "untyped": summary(node for node in used if node not in types),
        "other": summary(node for node in types if node not in listed),
        "truncated": len(ranked) > limit,
    }


class DeclaredProperties:
    """Which properties the model attaches to a class, by ``rdfs:domain`` or by a shape targeting the class.

    Both are inherited from superclasses (``rdfs:subClassOf``), in every reasoning mode: this is what the model says,
    not what the data's types entail. ``owl:Thing`` and ``rdfs:Resource`` stand for every class.
    """

    def __init__(
        self,
        ontology: Graph,
        shape_properties: Mapping[URIRef, set[URIRef]],
        *,
        listable: Callable[[URIRef], bool],
        imports_unresolved: bool,
    ) -> None:
        """``listable`` says whether a property nothing uses may still be offered as a column."""
        self._ancestors = superclasses(ontology)
        self._by_class: defaultdict[URIRef, set[URIRef]] = defaultdict(set)
        self._domains: set[Node] = set()
        self._unreadable: set[Node] = set()
        for prop, domain in ontology.subject_objects(RDFS.domain):
            self._domains.add(prop)
            if isinstance(domain, URIRef) and isinstance(prop, URIRef):
                self._by_class[domain].add(prop)
            else:
                self._unreadable.add(prop)
        for cls, props in shape_properties.items():
            self._by_class[cls] |= props
        self._listable = listable
        self._imports_unresolved = imports_unresolved
        self._offered: dict[URIRef, set[URIRef]] = {}

    # Nothing is kept per class a caller asks about: a set of everything each class inherits grows with classes times
    # properties (``owl:Thing`` and root classes reach all of them), for as long as the named graphs are profiled.

    def _sources(self, cls: URIRef) -> Iterable[URIRef]:
        """The classes whose declarations hold for ``cls``."""
        return chain((cls, OWL.Thing, RDFS.Resource), self._ancestors.get(cls, frozenset()))

    def named(self, cls: URIRef, among: set[URIRef]) -> set[URIRef]:
        """Which of ``among`` the model declares for a class, listable or not."""
        found: set[URIRef] = set()
        for source in self._sources(cls):
            props = self._by_class.get(source)
            if props:
                found |= props & among
        return found

    def candidates(self, classes: Iterable[URIRef]) -> set[URIRef]:
        """Declared properties of any of the classes that may be listed even when no instance has them."""
        found: set[URIRef] = set()
        for source in set(chain.from_iterable(map(self._sources, classes))) & self._by_class.keys():
            offered = self._offered.get(source)
            if offered is None:  # per declaring class, so no larger than the model itself
                offered = self._offered[source] = {prop for prop in self._by_class[source] if self._listable(prop)}
            found |= offered
        return found

    def declared(self, prop: URIRef, named: set[URIRef]) -> bool | None:
        """``declared`` of a (class, property) pair, ``named`` being what :meth:`named` found for the class.

        ``None`` for an unmatched pair whose property has an anonymous domain, or no domain and unresolved imports.
        ``False`` is about what was provided: an unresolved import could still declare the pair.
        """
        if prop in named:
            return True
        if prop in self._unreadable or (self._imports_unresolved and prop not in self._domains):
            return None
        return False


def class_property_coverage(
    used: Mapping[Node, set[URIRef]],
    types: Mapping[Node, frozenset[URIRef]],
    model: DeclaredProperties,
    limit: int,
) -> dict[str, Any]:
    """For the largest classes and their most common properties, how many instances have each property.

    Rows are the ``limit`` classes with the most instances. Columns are the ``limit`` properties that most instances of
    those classes have, among the ones observed on them or declared for them. ``limit`` counts as at most
    ``COVERAGE_AXIS_CAP`` here, so there are never more than its square entries. A pair has an entry when an instance
    has the property or the model declares it; a listed pair with no entry is therefore 0 instances, and not known to be
    declared.
    Memory and time are linear in the triples for the ranking, plus at most ``limit`` classes times their instances'
    predicates and declarations. Only the pairs that get an entry are visited, never every row against every column.
    """
    limit = min(limit, COVERAGE_AXIS_CAP)
    ranked = _ranked_classes(types)
    rows = ranked[:limit]
    holders: Counter[URIRef] = Counter()
    for node in set(chain.from_iterable(group for _, group in rows)):
        holders.update(used[node])
    candidates = set(holders) | model.candidates(cls for cls, _ in rows)
    columns = sorted(candidates, key=lambda prop: (-holders[prop], str(prop)))[:limit]
    column_order = {prop: index for index, prop in enumerate(columns)}
    wanted = set(columns)

    pairs: list[dict[str, Any]] = []
    for cls, group in rows:
        having: Counter[URIRef] = Counter()
        for node in group:
            having.update(used[node] & wanted)
        named = model.named(cls, wanted)
        for prop in sorted(having.keys() | named, key=column_order.__getitem__):
            pairs.append(
                {
                    "class": str(cls),
                    "property": str(prop),
                    "entities_with": having[prop],
                    "entities_total": len(group),
                    "rate": ratio(having[prop], len(group)),
                    "declared": model.declared(prop, named),
                }
            )
    return {
        "classes": [{"class": str(cls), "entities_total": len(group)} for cls, group in rows],
        "properties": [str(prop) for prop in columns],
        "pairs": pairs,
        "class_count": len(ranked),
        "property_count": len(candidates),
        "classes_truncated": len(ranked) > len(rows),
        "properties_truncated": len(candidates) > len(columns),
        "axis_limit": limit,
    }
