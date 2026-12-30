"""Range verdicts for literals whose value is unknown (issue #150).

``incompatible`` needs proof that the value is outside the range and ``compatible`` that it is inside; a literal of a
datatype that is neither an XSD built-in nor an RDF or OWL datatype gives neither, except where the range does not
depend on the value.
"""

from __future__ import annotations

from typing import Any

import pytest
from rdflib import Graph

from ontolint_profile import profile_population
from ontolint_profile.diff import diff_profiles
from ontolint_profile.domain_range import evaluate_domain_range
from ontolint_profile.xsd import exact_lexical_forms, is_lexical_form

PREFIXES = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n"
    "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
    "@prefix e: <https://e.test/> .\n"
)
_XSD = "http://www.w3.org/2001/XMLSchema#"


def _evaluate(ontology: str, triples: str) -> dict[str, Any]:
    with exact_lexical_forms():
        data = Graph().parse(data=PREFIXES + triples, format="turtle")
    graph = Graph().parse(data=PREFIXES + ontology, format="turtle")
    return evaluate_domain_range(graph, data, {}, exact_lexical_forms=True)


def _verdict(ontology: str, literal: str, range_: str) -> str:
    result = _evaluate(f"{ontology} e:p rdfs:range {range_} .", f"e:a e:p {literal} .")["range"]
    (verdict,) = [state for state in ("compatible", "incompatible", "not_evaluable", "unknown") if result[state]]
    return verdict


UNDECLARED = ""
DECLARED = "e:U a rdfs:Datatype ."
SUBSET_OF_STRING = "e:U a rdfs:Datatype ; rdfs:subClassOf xsd:string ."
SUBSET_OF_INTEGER = "e:U a rdfs:Datatype ; rdfs:subClassOf xsd:integer ."
CYCLE = "e:U a rdfs:Datatype ; rdfs:subClassOf e:V . e:V a rdfs:Datatype ; rdfs:subClassOf e:U ."
TWO_SUPERTYPES = "e:U a rdfs:Datatype ; rdfs:subClassOf xsd:string, xsd:integer ."
SUBSET_OF_A_CLASS = "e:U a rdfs:Datatype ; rdfs:subClassOf e:C ."
UNKNOWN_LITERALS = [UNDECLARED, DECLARED, SUBSET_OF_STRING, SUBSET_OF_INTEGER, CYCLE, TWO_SUPERTYPES, SUBSET_OF_A_CLASS]


@pytest.mark.parametrize("ontology", UNKNOWN_LITERALS)
@pytest.mark.parametrize(
    "range_",
    [
        "xsd:integer",
        "xsd:string",
        "xsd:dateTimeStamp",
        "xsd:yearMonthDuration",
        "xsd:anySimpleType",
        "xsd:NMTOKENS",
        "xsd:Integer",
        "owl:real",
        "owl:rational",
        "rdf:PlainLiteral",
        "rdf:XMLLiteral",
    ],
)
def test_an_unknown_value_is_neither_inside_nor_outside_a_datatype(ontology: str, range_: str) -> None:
    assert _verdict(ontology, '"5"^^e:U', range_) == "not_evaluable"


@pytest.mark.parametrize("ontology", UNKNOWN_LITERALS)
@pytest.mark.parametrize("range_", ["rdfs:Literal", "rdfs:Resource"])
def test_every_literal_is_a_literal(ontology: str, range_: str) -> None:
    assert _verdict(ontology, '"5"^^e:U', range_) == "compatible"


@pytest.mark.parametrize("ontology", UNKNOWN_LITERALS)
@pytest.mark.parametrize("range_", ["rdf:langString", "e:C", "owl:Thing"])
def test_an_unknown_datatype_is_still_no_tagged_string_and_no_instance(ontology: str, range_: str) -> None:
    assert _verdict(ontology, '"5"^^e:U', range_) == "incompatible"


@pytest.mark.parametrize("ontology", [DECLARED, SUBSET_OF_STRING])
def test_a_literal_is_compatible_with_its_own_declared_datatype(ontology: str) -> None:
    assert _verdict(ontology, '"5"^^e:U', "e:U") == "compatible"


@pytest.mark.parametrize(
    "datatype",
    ["xsd:Integer", "xsd:precisionDecimal", "xsd:anySimpleType", "xsd:anyAtomicType", "rdf:foo", "owl:foo", "rdfs:x"],
)
def test_a_name_in_a_standard_namespace_that_is_no_datatype_is_unknown(datatype: str) -> None:
    assert _verdict("", f'"5"^^{datatype}', "xsd:integer") == "not_evaluable"
    restriction = "e:D a rdfs:Datatype ; owl:onDatatype xsd:integer ."
    assert _verdict(restriction, f'"5"^^{datatype}', "e:D") == "not_evaluable"


@pytest.mark.parametrize("datatype", ["xsd:NMTOKENS", "xsd:IDREFS", "xsd:ENTITIES", "xsd:QName", "rdf:HTML"])
def test_a_built_in_without_a_value_test_is_still_known(datatype: str) -> None:
    assert _verdict("", f'"a"^^{datatype}', "xsd:integer") == "incompatible"


def test_a_conjunction_of_ranges_keeps_the_provable_violation() -> None:
    assert _verdict("", '"5"^^e:U', "xsd:integer, xsd:string") == "not_evaluable"
    assert _verdict("", '"5"^^e:U', "xsd:integer, rdf:langString") == "incompatible"
    assert _verdict("", '"5"^^e:U', "xsd:integer, e:C") == "incompatible"
    assert _verdict("", '"5"^^e:U', "rdfs:Literal, xsd:integer") == "not_evaluable"
    assert _verdict("", '"5"^^e:U', "[ a rdfs:Datatype ; owl:unionOf ( xsd:integer xsd:string ) ]") == "not_evaluable"
    assert (
        _verdict("", '"5"^^e:U', "[ a rdfs:Datatype ; owl:intersectionOf ( xsd:integer xsd:string ) ]")
        == "not_evaluable"
    )


# Issue #150: the QUDT unit vocabulary types the values of an xsd:string property with its own subset of the strings.
def test_the_qudt_shape_gives_no_violation() -> None:
    ontology = "e:UCUMcs a rdfs:Datatype ; rdfs:subClassOf xsd:string . e:ucumCode rdfs:range xsd:string ."
    result = _evaluate(ontology, 'e:m e:ucumCode "m"^^e:UCUMcs . e:s e:ucumCode "s"^^e:UCUMcs, "s", 1 .')
    stats = result["range"]
    assert (stats["compatible"], stats["incompatible"], stats["not_evaluable"]) == (1, 1, 2)
    assert stats["applicable"] == len(("m", "s", "s", 1))
    assert stats["violation_rate"] == stats["compatible_rate"] == 1 / 4
    assert result["by_property"]["https://e.test/ucumCode"]["range"] == stats
    assert [v["object"] for v in result["violations"]] == ['"1"^^<http://www.w3.org/2001/XMLSchema#integer>']


SUBSET = "e:D a rdfs:Datatype ; rdfs:subClassOf xsd:string ."
THROUGH = "e:D a rdfs:Datatype ; rdfs:subClassOf e:E . e:E a rdfs:Datatype ; rdfs:subClassOf xsd:string ."
LOOP = f"{THROUGH} e:E rdfs:subClassOf e:D ."


@pytest.mark.parametrize("ontology", [SUBSET, THROUGH, LOOP])
def test_a_subset_of_a_built_in_rules_out_only_what_is_outside_it(ontology: str) -> None:
    assert _verdict(ontology, '"abc"', "e:D") == "not_evaluable"
    assert _verdict(ontology, "5", "e:D") == "incompatible"
    assert _verdict(ontology, '"abc"@en', "e:D") == "incompatible"
    assert _verdict(ontology, "e:x", "e:D") == "incompatible"


def test_every_supertype_must_hold() -> None:
    ontology = "e:D a rdfs:Datatype ; rdfs:subClassOf xsd:integer, xsd:nonNegativeInteger ."
    assert _verdict(ontology, "5", "e:D") == "not_evaluable"
    assert _verdict(ontology, "-5", "e:D") == "incompatible"


@pytest.mark.parametrize("supertype", ["rdfs:Literal", "rdfs:Resource", "xsd:anyAtomicType", "e:C", "e:Opaque"])
def test_a_supertype_that_says_nothing_is_not_a_definition(supertype: str) -> None:
    ontology = f"e:D a rdfs:Datatype ; rdfs:subClassOf {supertype} . e:Opaque a rdfs:Datatype ."
    assert _verdict(ontology, '"abc"', "e:D") == "incompatible"


def test_subclasses_between_classes_are_not_datatypes() -> None:
    assert _verdict("e:D a owl:Class ; rdfs:subClassOf xsd:string .", '"abc"', "e:D") == "incompatible"
    assert _verdict("e:D rdfs:subClassOf e:C .", "e:x", "e:D") == "unknown"


@pytest.mark.parametrize(
    "ontology",
    [
        "e:D owl:onDatatype xsd:integer .",
        "e:D a rdfs:Datatype ; owl:onDatatype xsd:integer .",
        "e:D a rdfs:Datatype ; owl:equivalentClass xsd:integer .",
        "e:D owl:equivalentClass xsd:integer .",
        "e:D owl:onDatatype e:E . e:E owl:onDatatype xsd:integer .",
        "e:D a rdfs:Datatype ; owl:onDatatype xsd:int ; rdfs:subClassOf xsd:string .",
    ],
)
@pytest.mark.parametrize("range_", ["e:D", "xsd:integer", "xsd:string", "owl:real", "e:C"])
def test_text_outside_the_lexical_space_of_a_base_has_no_value(ontology: str, range_: str) -> None:
    assert _verdict(ontology, '"abc"^^e:D', range_) == "incompatible"
    assert _verdict(ontology, '"abc"^^e:D', "rdfs:Literal") == "compatible"


@pytest.mark.parametrize(
    ("base", "text", "valid"),
    [
        ("integer", " 5 ", True),
        ("integer", "5.0", False),
        ("integer", "1_000", False),
        ("int", "2147483647", True),
        ("int", "2147483648", False),
        ("unsignedByte", "-1", False),
        ("integer", "9" * 10_000, True),
        ("decimal", "1e3", False),
        ("decimal", ".5", True),
        ("float", "INF", True),
        ("double", "Infinity", False),
        ("boolean", "yes", False),
        ("boolean", " true ", True),
        ("dateTime", "2020-01-01", False),
        ("date", "2020-02-30", False),
        ("NCName", "a b", False),
        ("token", "a  b", True),
        ("string", "", True),
    ],
)
def test_the_text_of_a_restriction_is_checked_against_its_base(base: str, text: str, *, valid: bool) -> None:
    assert is_lexical_form(text, _XSD + base, exact=True) is valid
    ontology = f"e:D a rdfs:Datatype ; owl:onDatatype xsd:{base} ."
    assert _verdict(ontology, f'"{text}"^^e:D', "e:D") == ("compatible" if valid else "incompatible")


def test_a_subset_says_nothing_about_the_text() -> None:
    assert _verdict(SUBSET_OF_INTEGER, '"abc"^^e:U', "e:U") == "compatible"
    assert _verdict(SUBSET_OF_INTEGER, '"abc"^^e:U', "xsd:integer") == "not_evaluable"


def test_the_verdict_reaches_the_profile_and_the_drift() -> None:
    ontology = Graph().parse(data=PREFIXES + "e:p rdfs:range xsd:integer .", format="turtle")
    before, after = (
        profile_population(ontology, Graph().parse(data=PREFIXES + f"e:a e:p 1, {other} .", format="turtle")).as_dict()
        for other in ("2", '"2"^^e:U')
    )
    stats = after["semantic"]["domain_range"]["range"]
    assert (stats["incompatible"], stats["not_evaluable"], stats["violation_rate"]) == (0, 1, 0.0)
    drift = diff_profiles(before, after)["drift"]["domain_range"]["range"]
    assert (drift["violation_rate"]["delta"], drift["compatible_rate"]["delta"]) == (0.0, -0.5)
