"""XSD derivation, value-space range satisfaction and their effect on domain/range conformance.

The false violations these tests pin were found by profiling valid data: a Turtle ``3`` is an ``xsd:integer``, and
against a range of ``xsd:decimal`` the profiler reported it as a range violation.
"""

from __future__ import annotations

import pytest
from rdflib import RDF, RDFS, XSD, Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL

from ontolint_profile.domain_range import evaluate_domain_range
from ontolint_profile.reasoning import type_index
from ontolint_profile.xsd import INT_BOUNDS, derives_from, is_ill_typed, literal_datatype, satisfies_range

EX = Namespace("http://example.org/")


def _lit(lexical: str, datatype: URIRef) -> Literal:
    return Literal(lexical, datatype=datatype)


@pytest.mark.parametrize(
    ("child", "base"),
    [
        (XSD.integer, XSD.decimal),
        (XSD.int, XSD.integer),
        (XSD.byte, XSD.decimal),
        (XSD.unsignedByte, XSD.nonNegativeInteger),
        (XSD.positiveInteger, XSD.integer),
        (XSD.negativeInteger, XSD.nonPositiveInteger),
        (XSD.token, XSD.string),
        (XSD.ID, XSD.Name),
        (XSD.language, XSD.normalizedString),
        (XSD.dateTimeStamp, XSD.dateTime),
        (XSD.dayTimeDuration, XSD.duration),
        (XSD.date, URIRef(str(XSD) + "anyAtomicType")),
        (XSD.string, URIRef(str(XSD) + "anySimpleType")),
        (XSD.decimal, XSD.decimal),
    ],
)
def test_derivation_follows_the_xsd_11_hierarchy(child: URIRef, base: URIRef) -> None:
    assert derives_from(str(child), str(base))


@pytest.mark.parametrize(
    ("child", "base"),
    [
        (XSD.decimal, XSD.integer),  # a supertype does not derive from its subtype
        (XSD.int, XSD.unsignedInt),  # siblings
        (XSD.positiveInteger, XSD.unsignedLong),  # positiveInteger is not under unsignedLong
        (XSD.float, XSD.double),  # separate primitives
        (XSD.integer, XSD.double),
        (XSD.dateTime, XSD.date),
        (RDF.langString, XSD.string),  # rdf:langString is not an XSD string
        (XSD.string, RDF.langString),
        (EX.custom, XSD.string),
    ],
)
def test_unrelated_or_upward_types_do_not_derive(child: URIRef, base: URIRef) -> None:
    assert not derives_from(str(child), str(base))


def test_every_bounded_integer_type_derives_from_integer() -> None:
    for name in INT_BOUNDS:
        assert derives_from(name, str(XSD.integer))


def test_literal_datatype_under_rdf_11() -> None:
    assert literal_datatype(Literal("x")) == str(XSD.string)
    assert literal_datatype(Literal("x", lang="en")) == str(RDF.langString)
    assert literal_datatype(Literal(3)) == str(XSD.integer)


def test_ill_typed_is_only_what_is_known_to_be_invalid() -> None:
    assert is_ill_typed(_lit("abc", XSD.integer), exact=True)
    assert is_ill_typed(_lit("300", XSD.unsignedByte), exact=True)  # out of the type's bounds
    assert not is_ill_typed(_lit("7", XSD.integer), exact=True)
    assert not is_ill_typed(_lit("x", EX.unknownDatatype), exact=True)  # unknown is not invalid
    assert not is_ill_typed(Literal("x", lang="en"), exact=True)


@pytest.mark.parametrize(
    ("literal", "range_"),
    [
        (Literal(3), XSD.decimal),  # the false violation found on valid data
        (_lit("5", XSD.int), XSD.integer),
        (_lit("4", XSD.nonNegativeInteger), XSD.integer),
        (_lit("2026-01-01T00:00:00Z", XSD.dateTimeStamp), XSD.dateTime),
        (_lit("t", XSD.token), XSD.string),
        (Literal("plain"), XSD.string),
        (Literal("x", lang="en"), RDF.langString),
        (Literal("anything"), RDFS.Literal),
        (_lit("abc", XSD.integer), RDFS.Literal),  # rdfs:Literal takes every literal
        (Literal(3), XSD.int),  # value-based: 3 is an xsd:int value
        (Literal(0), XSD.nonNegativeInteger),
        (_lit("3.0", XSD.decimal), XSD.integer),  # value 3 is an integer value
        (_lit("-5", XSD.integer), XSD.negativeInteger),
    ],
)
def test_satisfied_ranges(literal: Literal, range_: URIRef) -> None:
    assert satisfies_range(literal, range_, exact=True)


@pytest.mark.parametrize(
    ("literal", "range_"),
    [
        (_lit("abc", XSD.integer), XSD.integer),  # ill-typed: no value at all
        (_lit("300", XSD.unsignedByte), XSD.integer),  # ill-typed even though derived
        (_lit("3.5", XSD.decimal), XSD.integer),
        (Literal(-3), XSD.nonNegativeInteger),
        (Literal(300), XSD.unsignedByte),
        (Literal(0), XSD.positiveInteger),
        (Literal(3), XSD.double),  # float and double value spaces are separate from decimal
        (Literal("3"), XSD.integer),  # a plain string is not a number
        (Literal("x", lang="en"), XSD.string),
        (Literal(" abc"), XSD.token),  # a leading space: not a token value
        (_lit("2026-01-01", XSD.date), XSD.dateTime),
        (_lit("true", XSD.boolean), XSD.integer),
    ],
)
def test_unsatisfied_ranges(literal: Literal, range_: URIRef) -> None:
    assert not satisfies_range(literal, range_, exact=True)


def _evaluate(ontology: Graph, data: Graph) -> dict[str, object]:
    return evaluate_domain_range(ontology, data, type_index(ontology, data, mode="asserted"))


def test_domain_range_no_longer_reports_subtypes_as_violations() -> None:
    ontology = Graph()
    for prop, range_ in ((EX.price, XSD.decimal), (EX.quantity, XSD.integer), (EX.when, XSD.dateTime)):
        ontology.add((prop, RDF.type, OWL.DatatypeProperty))
        ontology.add((prop, RDFS.range, range_))
    data = Graph()
    data.add((EX.x, EX.price, Literal(3)))
    data.add((EX.x, EX.price, _lit("3.5", XSD.decimal)))
    data.add((EX.x, EX.quantity, _lit("4", XSD.nonNegativeInteger)))
    data.add((EX.x, EX.quantity, _lit("5", XSD.int)))
    data.add((EX.x, EX.when, _lit("2026-01-01T00:00:00Z", XSD.dateTimeStamp)))
    result = _evaluate(ontology, data)
    range_side = result["range"]
    assert isinstance(range_side, dict)
    assert range_side["compatible"] == 5
    assert range_side["incompatible"] == 0
    assert result["violations"] == []


def test_domain_range_reports_ill_typed_and_out_of_range_values() -> None:
    ontology = Graph()
    ontology.add((EX.quantity, RDFS.range, XSD.nonNegativeInteger))
    data = Graph()
    data.add((EX.a, EX.quantity, _lit("abc", XSD.nonNegativeInteger)))  # ill-typed
    data.add((EX.b, EX.quantity, Literal(-1)))  # value outside the range
    data.add((EX.c, EX.quantity, Literal(2)))  # an xsd:integer whose value fits
    range_side = _evaluate(ontology, data)["range"]
    assert isinstance(range_side, dict)
    assert (range_side["compatible"], range_side["incompatible"]) == (1, 2)


def test_rdfs_resource_range_accepts_literals_but_owl_thing_does_not() -> None:
    ontology = Graph()
    ontology.add((EX.anything, RDFS.range, RDFS.Resource))
    ontology.add((EX.thing, RDFS.range, OWL.Thing))
    data = Graph()
    data.add((EX.a, EX.anything, Literal("x")))
    data.add((EX.a, EX.thing, Literal("x")))
    by_property = _evaluate(ontology, data)["by_property"]
    assert isinstance(by_property, dict)
    assert by_property[str(EX.anything)]["range"]["compatible"] == 1
    assert by_property[str(EX.thing)]["range"]["incompatible"] == 1


@pytest.mark.parametrize(
    "literal",
    [
        _lit("NaN", XSD.decimal),
        _lit("INF", XSD.decimal),
        _lit("1.5", XSD.integer),
        _lit("", XSD.int),
    ],
)
def test_forms_python_accepts_but_xsd_does_not_are_ill_typed(literal: Literal) -> None:
    assert is_ill_typed(literal, exact=True)
    assert not satisfies_range(literal, XSD.decimal, exact=True)
    assert satisfies_range(literal, RDFS.Literal, exact=True)


@pytest.mark.parametrize(
    "literal", [_lit(" 7 ", XSD.integer), _lit("+.5", XSD.decimal), _lit("-3.", XSD.decimal), _lit("007", XSD.int)]
)
def test_valid_xsd_numeric_forms_are_not_ill_typed(literal: Literal) -> None:
    assert not is_ill_typed(literal, exact=True)


def test_rdf_datatypes_outside_xsd_match_themselves() -> None:
    ontology = Graph()
    ontology.add((EX.markup, RDFS.range, RDF.HTML))
    data = Graph()
    data.add((EX.a, EX.markup, _lit("<b>x</b>", RDF.HTML)))
    data.add((EX.b, EX.markup, Literal("<b>x</b>")))
    range_side = _evaluate(ontology, data)["range"]
    assert isinstance(range_side, dict)
    assert (range_side["compatible"], range_side["incompatible"]) == (1, 1)


def test_a_literal_of_an_ontology_defined_datatype_satisfies_that_range() -> None:
    # A range outside the XSD and RDF namespaces used to be treated as a class, so a literal carrying exactly the
    # declared datatype was reported as a range violation.
    ontology = Graph()
    ontology.add((EX.celsius, RDF.type, RDFS.Datatype))
    ontology.add((EX.temperature, RDFS.range, EX.celsius))
    data = Graph()
    data.add((EX.a, EX.temperature, _lit("21.5", EX.celsius)))
    data.add((EX.b, EX.temperature, _lit("21.5", XSD.decimal)))
    data.add((EX.c, EX.temperature, Literal("21.5")))
    range_side = _evaluate(ontology, data)["range"]
    assert isinstance(range_side, dict)
    assert (range_side["compatible"], range_side["incompatible"]) == (1, 2)


def test_a_literal_never_satisfies_a_class_range() -> None:
    ontology = Graph()
    ontology.add((EX.employer, RDFS.range, EX.Organization))
    data = Graph()
    data.add((EX.a, EX.employer, Literal("ACME")))
    # Changed by #150: the IRI types the literal and nothing declares it a class, so it may be a datatype.
    data.add((EX.b, EX.employer, _lit("ACME", EX.Organization)))
    range_side = _evaluate(ontology, data)["range"]
    assert isinstance(range_side, dict)
    assert (range_side["compatible"], range_side["incompatible"], range_side["not_evaluable"]) == (0, 1, 1)
    ontology.add((EX.Organization, RDF.type, OWL.Class))  # a declared class holds no literal, whatever types it
    range_side = _evaluate(ontology, data)["range"]
    assert isinstance(range_side, dict)
    assert (range_side["compatible"], range_side["incompatible"], range_side["not_evaluable"]) == (0, 2, 0)


def test_a_resource_never_satisfies_an_ontology_defined_datatype_range() -> None:
    ontology = Graph()
    ontology.add((EX.celsius, RDF.type, RDFS.Datatype))
    ontology.add((EX.temperature, RDFS.range, EX.celsius))
    data = Graph()
    data.add((EX.a, EX.temperature, EX.b))
    data.add((EX.b, RDF.type, EX.celsius))  # a resource typed with a datatype is still not a literal value
    range_side = _evaluate(ontology, data)["range"]
    assert isinstance(range_side, dict)
    assert (range_side["compatible"], range_side["incompatible"]) == (0, 1)


def test_forms_rdflib_rewrites_on_parse_cannot_be_seen() -> None:
    # Known limit, pinned so it is not mistaken for a check: a graph the caller parsed with a plain rdflib call is
    # already normalized ("1e3" -> "1000"). Files and store pages are parsed without normalization: see
    # tests/test_lexical_forms.py.
    data = Graph().parse(
        data='<http://e.test/a> <http://e.test/p> "1e3"^^<http://www.w3.org/2001/XMLSchema#decimal> .',
        format="turtle",
    )
    (literal,) = list(data.objects())
    assert isinstance(literal, Literal)
    assert str(literal) == "1000"
    assert not is_ill_typed(literal, exact=True)
