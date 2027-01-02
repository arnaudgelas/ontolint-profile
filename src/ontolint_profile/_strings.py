"""One form for ``"x"`` and ``"x"^^xsd:string``, which are the same term in RDF 1.1 (#87).

rdflib keeps them as two terms. A graph with both then holds one statement twice, and whatever compares terms (counts of
distinct values, identity checks, ``sh:in``, ``sh:hasValue``) depends on how a file was written. Every graph is given
the plain form where it enters this package.

A SPARQL query in a shapes graph can spell the datatype out as well. rdflib compares terms in a triple pattern, in
``IN`` and in ``sameTerm``, so such a query would no longer find the data, and it is given the plain form too.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping

from rdflib import OWL, RDF, SH, XSD, Graph, Literal
from rdflib.term import Node

_STRING = XSD.string  # looked up once: this is compared for every literal
_QUERIES = (SH.select, SH.ask)
_PREFIX = re.compile(r"\bPREFIX\s+([^\s:<]*):\s*<([^<>]*)>", re.IGNORECASE)
# What may hold a quotation mark without starting a text comes first: a comment, an IRI, an escape in a name.
_TOKEN = re.compile(
    r"""
    \#[^\r\n]* | <[^<>"{}|^`\\\x00-\x20]*> | \\.
    | (?P<text> \"{3}(?:[^"\\]|\\.|"(?!""))*\"{3} | '{3}(?:[^'\\]|\\.|'(?!''))*'{3}
              | "(?:[^"\\\r\n]|\\.)*" | '(?:[^'\\\r\n]|\\.)*' )
      (?: \s*\^\^\s* (?: <(?P<iri>[^<>]*)> | (?P<prefix>[^\s:'"^<>(){},;]*):string(?![\w%\\:-]|\.+[\w%\\:-]) ) )?
    """,
    re.VERBOSE | re.DOTALL,
)


def _is_typed(term: Node) -> bool:
    return isinstance(term, Literal) and term.datatype == _STRING


def _plain(term: Node) -> Node:
    return Literal(str(term)) if _is_typed(term) else term


def plain_strings(graph: Graph) -> Graph:
    """``graph``, or a copy with each ``"x"^^xsd:string`` replaced by ``"x"`` if it has any."""
    if not any(_is_typed(o) for _, _, o in graph):
        return graph
    out = Graph()
    for s, p, o in graph:
        out.add((s, p, _plain(o)))
    return out


def plain_strings_in_query(query: str, prefixes: Mapping[str, str]) -> str:
    """``query`` without the datatype of each text typed ``xsd:string``; its own ``PREFIX`` lines win over ``prefixes``.

    A query that is not well-formed is changed as far as it can be read, and is refused later as it would have been.
    """
    namespaces = {**prefixes, **dict(_PREFIX.findall(query))}

    def plain(match: re.Match[str]) -> str:
        text, iri, prefix = match["text"], match["iri"], match["prefix"]
        if text is None or (iri is None and prefix is None):
            return match[0]
        datatype = iri if prefix is None else f"{namespaces.get(prefix, '')}string"
        return text if datatype == str(_STRING) else match[0]

    return _TOKEN.sub(plain, query)


def query_prefixes(shapes: Graph, holder: Node) -> dict[str, str]:
    """The prefixes that pyshacl puts before the query of ``holder``, which depend on its ``sh:prefixes``.

    A prefix with several namespaces among them is left out: pyshacl then takes any of them.
    """
    ontologies = set(shapes.subjects(RDF.type, OWL.Ontology))
    general = {node for ontology in ontologies for node in shapes.objects(ontology, SH.declare)}
    declared: dict[str, set[str]] = defaultdict(set)
    for source in shapes.objects(holder, SH.prefixes):
        own = set(shapes.objects(source, SH.declare))
        for node in own if own and source in ontologies else own | general:
            for prefix in shapes.objects(node, SH.prefix):
                declared[str(prefix)].update(str(namespace) for namespace in shapes.objects(node, SH.namespace))
    declared.setdefault("xsd", {str(XSD)})  # rdflib knows it in every query
    return {prefix: next(iter(namespaces)) for prefix, namespaces in declared.items() if len(namespaces) == 1}


def plain_strings_in_shapes(shapes: Graph) -> Graph:
    """:func:`plain_strings`, for the queries of ``shapes`` as well."""
    shapes = plain_strings(shapes)
    changed: dict[tuple[Node, Node, Node], Node] = {}
    for predicate in _QUERIES:
        for holder, query in shapes.subject_objects(predicate):
            if not isinstance(query, Literal) or "string" not in query:
                continue
            text = plain_strings_in_query(str(query), query_prefixes(shapes, holder))
            if text != str(query):
                changed[holder, predicate, query] = Literal(text, lang=query.language, datatype=query.datatype)
    if not changed:
        return shapes
    out = Graph()
    for triple in shapes:
        out.add((triple[0], triple[1], changed.get(triple, triple[2])))
    return out
