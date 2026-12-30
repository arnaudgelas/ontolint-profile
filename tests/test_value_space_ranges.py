"""Value-space tests of datatype ranges outside the decimal family (issue #38).

Value spaces follow XML Schema 1.1 Part 2: the string datatypes derive from ``string``, ``dateTimeStamp`` from
``dateTime`` and the two duration subtypes from ``duration``; primitive datatypes are disjoint.
"""

from __future__ import annotations

from fractions import Fraction
from time import perf_counter
from typing import Any

import pytest
from rdflib import OWL, XSD, Graph, Literal, URIRef

from ontolint_profile.datatypes import profile_literals
from ontolint_profile.domain_range import evaluate_domain_range
from ontolint_profile.xsd import exact_lexical_forms, is_ill_typed, satisfies_range

PREFIXES = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n@prefix e: <https://e.test/> .\n"
)
OWL2_PREFIXES = "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n"


def _literal(text: str, datatype: str | None) -> Literal:
    with exact_lexical_forms():
        return Literal(text, datatype=XSD[datatype]) if datatype else Literal(text)


@pytest.mark.parametrize(
    ("text", "datatype", "range_"),
    [
        ("abc", None, "normalizedString"),
        ("abc", None, "token"),
        ("", None, "token"),
        ("a b", "string", "token"),
        (" a ", None, "normalizedString"),
        ("en-GB", None, "language"),
        ("1a", None, "NMTOKEN"),
        ("a:b", None, "Name"),
        ("abc", None, "NCName"),
        ("abc", None, "ID"),
        ("abc", "token", "IDREF"),
        ("abc", "Name", "ENTITY"),
        ("abc", "language", "NCName"),
        ("  abc\n", "token", "NCName"),  # the value of a token is collapsed
        ("a\tb", "normalizedString", "token"),  # replaced by a space
        ("2020-01-01T00:00:00Z", "dateTime", "dateTimeStamp"),
        ("2020-01-01T00:00:00-14:00", "dateTime", "dateTimeStamp"),
        ("2020-01-01T24:00:00+01:00", "dateTime", "dateTimeStamp"),
        ("P1Y", "duration", "yearMonthDuration"),
        ("-P1Y2M", "duration", "yearMonthDuration"),
        ("P1Y0DT0H0.0S", "duration", "yearMonthDuration"),
        ("P1DT2H", "duration", "dayTimeDuration"),
        ("P0Y0M1D", "duration", "dayTimeDuration"),
        ("PT0.5S", "duration", "dayTimeDuration"),
        ("P0Y", "duration", "dayTimeDuration"),
        ("PT0S", "duration", "yearMonthDuration"),
        ("PT0S", "dayTimeDuration", "yearMonthDuration"),  # the zero duration is one value
        ("P0M", "yearMonthDuration", "dayTimeDuration"),
    ],
)
def test_a_value_of_the_range_is_compatible(text: str, datatype: str | None, range_: str) -> None:
    assert satisfies_range(_literal(text, datatype), XSD[range_], exact=True)


@pytest.mark.parametrize(
    ("text", "datatype", "range_"),
    [
        ("a\tb", None, "normalizedString"),
        ("a\nb", None, "token"),
        (" abc", None, "token"),
        ("abc ", "string", "token"),
        ("a  b", None, "token"),
        ("a  b", "normalizedString", "token"),
        (" abc ", None, "NCName"),
        ("en_GB", None, "language"),
        ("a b", None, "NMTOKEN"),
        ("1a", None, "Name"),
        ("a:b", None, "NCName"),
        ("!!", "token", "language"),
        ("abc", None, "anyURI"),
        ("abc", "anyURI", "string"),
        ("abc", "anyURI", "token"),
        ("1", "integer", "token"),
        ("abc", None, "dateTimeStamp"),
        ("2020-01-01T00:00:00", "dateTime", "dateTimeStamp"),
        ("2020-01-01T00:00:00Z", None, "dateTimeStamp"),
        ("2020-01-01", "date", "dateTimeStamp"),
        ("P1D", "duration", "yearMonthDuration"),
        ("P1YT0.1S", "duration", "yearMonthDuration"),
        ("P1M", "duration", "dayTimeDuration"),
        ("P1Y1D", "duration", "dayTimeDuration"),
        ("P1Y1D", "duration", "yearMonthDuration"),
        ("P1D", "dayTimeDuration", "yearMonthDuration"),
        ("P1Y", None, "yearMonthDuration"),
        ("P", "duration", "yearMonthDuration"),
        ("1", "float", "decimal"),
    ],
)
def test_a_value_outside_the_range_is_incompatible(text: str, datatype: str | None, range_: str) -> None:
    assert not satisfies_range(_literal(text, datatype), XSD[range_], exact=True)


def test_a_language_tagged_literal_is_not_a_string_value() -> None:
    assert not satisfies_range(Literal("abc", lang="en"), XSD.token, exact=True)


def test_a_caller_parsed_graph_is_tested_the_same_way() -> None:
    assert satisfies_range(Literal(" abc ", datatype=XSD.token), XSD.NCName, exact=False)
    assert satisfies_range(Literal("2020-01-01T00:00:00Z", datatype=XSD.dateTime), XSD.dateTimeStamp, exact=False)
    assert satisfies_range(Literal("P14M", datatype=XSD.duration), XSD.yearMonthDuration, exact=False)


def _range_of(definition: str, literal: str) -> dict[str, Any]:
    ontology = Graph().parse(data=PREFIXES + "e:p rdfs:range e:D .\n" + definition, format="turtle")
    with exact_lexical_forms():
        data = Graph().parse(data=PREFIXES + f"e:a e:p {literal} .\n", format="turtle")
    return evaluate_domain_range(ontology, data, {}, exact_lexical_forms=True)["range"]


FACETS = "[ a rdfs:Datatype ; owl:onDatatype xsd:integer ; owl:withRestrictions ( [ xsd:minInclusive 0 ] ) ]"


@pytest.mark.parametrize(
    "definition",
    [
        f"e:D a rdfs:Datatype ; owl:equivalentClass {FACETS} .",
        f"e:D owl:equivalentClass {FACETS} .",  # not declared, but plainly a datatype
        f"{FACETS} owl:equivalentClass e:D .",
        "e:D a rdfs:Datatype ; owl:onDatatype xsd:integer .",
        "e:D a rdfs:Datatype ; owl:equivalentClass xsd:integer .",
        "e:D owl:equivalentClass xsd:integer .",
        "e:D a rdfs:Datatype ; owl:equivalentClass [ owl:unionOf ( xsd:integer xsd:string ) ] .",
        "e:D owl:equivalentClass e:E . e:E a rdfs:Datatype .",
        "e:D owl:equivalentClass [ a rdfs:Datatype ; owl:oneOf ( 1 2 ) ] .",
    ],
)
def test_a_definition_that_is_not_interpreted_gives_no_violation(definition: str) -> None:
    assert _range_of(definition, '"21"^^xsd:integer')["not_evaluable"] == 1
    assert _range_of(definition, '"21"^^xsd:integer')["incompatible"] == 0
    # What does not depend on the definition is still decided.
    assert _range_of(definition, "e:x")["incompatible"] == 1
    assert _range_of(definition, '"x"^^xsd:integer')["incompatible"] == 1
    assert _range_of(definition, '"21"^^e:D')["compatible"] == 1


def test_a_declared_datatype_without_a_definition_still_reports_another_datatype() -> None:
    assert _range_of("e:D a rdfs:Datatype .", '"21"^^xsd:integer')["incompatible"] == 1


def test_an_equivalence_between_classes_is_not_read_as_a_datatype() -> None:
    result = _range_of("e:D a owl:Class ; owl:equivalentClass e:E .", '"21"^^xsd:integer')
    assert (result["incompatible"], result["not_evaluable"]) == (1, 0)


def _verdict(definition: str, literal: str) -> str:
    result = _range_of(definition, literal)
    (verdict,) = [
        state for state in ("compatible", "incompatible", "not_evaluable", "unknown") if result.get(state) == 1
    ]
    return verdict


def _restriction(base: str) -> str:
    return f"[ a rdfs:Datatype ; owl:onDatatype {base} ; owl:withRestrictions ( [ xsd:minInclusive 0 ] ) ]"


# Ways of saying that e:D restricts xsd:integer. A value of a restriction is a value of its base.
RESTRICTIONS_OF_INTEGER = [
    f"e:D a rdfs:Datatype ; owl:equivalentClass {_restriction('xsd:integer')} .",
    f"e:D owl:equivalentClass {_restriction('xsd:integer')} .",
    f"{_restriction('xsd:integer')} owl:equivalentClass e:D .",
    "e:D a rdfs:Datatype ; owl:onDatatype xsd:integer .",
    "e:D a rdfs:Datatype ; owl:equivalentClass xsd:integer .",
    f"e:D a rdfs:Datatype ; owl:equivalentClass e:E . e:E owl:equivalentClass e:F . e:F owl:equivalentClass "
    f"{_restriction('xsd:integer')} .",
    f"e:D owl:equivalentClass e:E . e:F owl:equivalentClass e:E . e:F owl:equivalentClass "
    f"{_restriction('xsd:integer')} .",
    f"e:D a rdfs:Datatype ; owl:equivalentClass {_restriction('e:E')} . "
    f"e:E a rdfs:Datatype ; owl:equivalentClass {_restriction('xsd:integer')} .",
    # cycles end, and keep the base that is reachable
    f"e:D owl:onDatatype e:E . e:E owl:onDatatype e:D . e:E owl:equivalentClass {_restriction('xsd:integer')} .",
    "e:D a rdfs:Datatype ; owl:equivalentClass e:E . e:E owl:equivalentClass e:D . e:E owl:onDatatype xsd:integer .",
]


@pytest.mark.parametrize("definition", RESTRICTIONS_OF_INTEGER)
@pytest.mark.parametrize("literal", ['"twenty"', '"2020-01-01"^^xsd:date', "true", '"1.5"^^xsd:decimal', '"5"@en'])
def test_a_value_outside_the_base_of_a_restriction_is_a_violation(definition: str, literal: str) -> None:
    assert _verdict(definition, literal) == "incompatible"


@pytest.mark.parametrize("definition", RESTRICTIONS_OF_INTEGER)
@pytest.mark.parametrize("literal", ["21", "-5", '"5.0"^^xsd:decimal', '"7"^^xsd:byte', '"1"^^e:Other'])
def test_a_value_of_the_base_needs_the_facets_and_is_not_decided(definition: str, literal: str) -> None:
    assert _verdict(definition, literal) == "not_evaluable"


@pytest.mark.parametrize(
    ("definition", "literal"),
    [
        # the base is tested by value: a plain "abc" is an xsd:token value
        (f"e:D a rdfs:Datatype ; owl:equivalentClass {_restriction('xsd:token')} .", '"abc"'),
        (f"e:D a rdfs:Datatype ; owl:equivalentClass {_restriction('xsd:decimal')} .", "21"),
        # nothing is known about a base that is not an XSD datatype
        (f"e:D a rdfs:Datatype ; owl:equivalentClass {_restriction('e:Unknown')} .", '"twenty"'),
        (f"e:D a rdfs:Datatype ; owl:equivalentClass {_restriction('xsd:Integer')} .", "21"),  # mistyped
        # two bases on one node are malformed: nothing is concluded from them
        ("e:D a rdfs:Datatype ; owl:onDatatype xsd:integer, xsd:string .", '"twenty"'),
        # a cycle without any base
        ("e:D a rdfs:Datatype ; owl:onDatatype e:E . e:E owl:onDatatype e:D .", '"twenty"'),
    ],
)
def test_no_violation_without_a_base_that_excludes_the_value(definition: str, literal: str) -> None:
    assert _verdict(definition, literal) == "not_evaluable"


@pytest.mark.parametrize("kind", ["rdfs:Datatype", "owl:DataRange"])
@pytest.mark.parametrize(
    "body",
    [
        "owl:oneOf ( 1 2 )",
        "owl:unionOf ( xsd:integer xsd:string )",
        "owl:intersectionOf ( xsd:integer xsd:nonNegativeInteger )",
        "owl:datatypeComplementOf xsd:string",
    ],
)
def test_a_definition_written_on_the_named_datatype_is_not_a_violation(kind: str, body: str) -> None:
    definition = f"e:D a {kind} ; {body} ."
    assert _verdict(definition, "1") == "not_evaluable"
    assert _verdict(definition, "e:x") == "incompatible"


def test_an_owl_data_range_without_a_definition_is_a_datatype() -> None:
    assert _verdict("e:D a owl:DataRange .", '"1"^^e:D') == "compatible"
    assert _verdict("e:D a owl:DataRange .", "1") == "incompatible"


@pytest.mark.parametrize(
    "ontology",
    [
        "e:D owl:onDatatype xsd:integer .",
        "e:D owl:equivalentClass xsd:integer .",
        "e:D a owl:DataRange .",
    ],
)
def test_a_resource_is_not_a_value_of_a_datatype_that_is_not_declared_rdfs_datatype(ontology: str) -> None:
    assert _verdict(ontology, "e:x") == "incompatible"


def test_a_resource_is_not_a_value_of_an_owl_datatype_range() -> None:
    for range_ in ("owl:real", "owl:rational", "rdf:PlainLiteral"):
        graph = Graph().parse(data=f"{PREFIXES}{OWL2_PREFIXES}e:p rdfs:range {range_} .", format="turtle")
        data = Graph().parse(data=f"{PREFIXES}e:s e:p e:x .", format="turtle")
        assert evaluate_domain_range(graph, data, {})["range"]["incompatible"] == 1, range_


def test_a_class_defined_by_a_union_stays_a_class() -> None:
    definition = "e:D a owl:Class ; owl:unionOf ( e:A e:B ) ; owl:equivalentClass e:E ."
    assert _verdict(definition, "1") == "incompatible"
    assert _verdict(definition, "e:x") == "unknown"


@pytest.mark.parametrize(
    ("range_", "literal", "verdict"),
    [
        ("owl:real", "3", "compatible"),
        ("owl:real", '"3.5"^^xsd:decimal', "compatible"),
        ("owl:real", '"1/3"^^owl:rational', "compatible"),
        ("owl:rational", '"7"^^xsd:unsignedByte', "compatible"),
        ("owl:rational", '"1/3"^^owl:rational', "compatible"),
        ("owl:rational", '"x"^^owl:real', "incompatible"),  # owl:real has no lexical forms, so this has no value
        ("owl:real", '"3"^^xsd:float', "incompatible"),  # OWL 2 section 4.2: disjoint from float and double
        ("owl:real", '"3"^^xsd:double', "incompatible"),
        ("owl:real", '"3"', "incompatible"),
        ("owl:real", '"x"^^xsd:integer', "incompatible"),
        ("owl:real", '"3"^^e:Other', "not_evaluable"),
        ("owl:real", "e:x", "incompatible"),
        ("rdf:PlainLiteral", '"abc"', "compatible"),
        ("rdf:PlainLiteral", '"abc"@en', "compatible"),
        ("rdf:PlainLiteral", '"abc"^^xsd:token', "compatible"),
        ("rdf:PlainLiteral", "3", "incompatible"),
        ("rdf:PlainLiteral", '"a"^^xsd:anyURI', "incompatible"),
        ("rdf:PlainLiteral", '"a"^^e:Other', "not_evaluable"),
        ("rdf:PlainLiteral", "e:x", "incompatible"),
    ],
)
def test_the_owl_and_plain_literal_ranges(range_: str, literal: str, verdict: str) -> None:
    ontology = Graph().parse(data=PREFIXES + OWL2_PREFIXES + f"e:p rdfs:range {range_} .", format="turtle")
    with exact_lexical_forms():
        data = Graph().parse(data=PREFIXES + OWL2_PREFIXES + f"e:a e:p {literal} .", format="turtle")
    result = evaluate_domain_range(ontology, data, {}, exact_lexical_forms=True)["range"]
    assert result[verdict] == 1


def _range_verdict(ontology_text: str, literal: str, *, exact: bool = True) -> str:
    ontology = Graph().parse(data=PREFIXES + OWL2_PREFIXES + ontology_text, format="turtle")
    text = PREFIXES + OWL2_PREFIXES + f"e:a e:p {literal} ."
    if exact:
        with exact_lexical_forms():
            data = Graph().parse(data=text, format="turtle")
    else:
        data = Graph().parse(data=text, format="turtle")
    result = evaluate_domain_range(ontology, data, {}, exact_lexical_forms=exact)["range"]
    (verdict,) = [state for state in ("compatible", "incompatible", "not_evaluable", "unknown") if result[state]]
    return verdict


# OWL 2 section 4.1 (owl:real has no lexical forms; owl:rational is numerator "/" denominator, the denominator positive
# and unsigned, no whitespace) and rdf:PlainLiteral section 3 ("text@tag", the tag empty or a language tag).
ILL_FORMED = (
    [
        ("owl:rational", text)
        for text in ["abc", "1.5", "1", "1/0", "1/00", "1/-3", "1/+3", "1 / 3", " 1/3", "1/3 ", "/3", "1/", "1/2/3"]
    ]
    + [("owl:real", text) for text in ["abc", "1", "1.5", ""]]
    + [("rdf:PlainLiteral", text) for text in ["abc", "", "abc@@12", "abc@12", "abc@en ", "abc@ en", "abc@en_GB"]]
)
WELL_FORMED = [("owl:rational", text) for text in ["1/3", "-2/4", "+6/3", "0/7", "1/03", "1" * 5000 + "/1"]] + [
    ("rdf:PlainLiteral", text) for text in ["@", "abc@", "abc@en", "a@b@en-GB", "Padre de familia@es", " x @EN"]
]


@pytest.mark.parametrize(("datatype", "text"), ILL_FORMED)
@pytest.mark.parametrize("exact", [True, False])
def test_an_ill_formed_owl_or_plain_literal_is_in_no_range(datatype: str, text: str, *, exact: bool) -> None:
    literal = f'"{text}"^^{datatype}'
    for range_ in (datatype, "owl:real", "owl:rational", "rdf:PlainLiteral", "xsd:string", "xsd:integer"):
        assert _range_verdict(f"e:p rdfs:range {range_} .", literal, exact=exact) == "incompatible", range_
    assert _range_verdict("e:p rdfs:range rdfs:Literal .", literal, exact=exact) == "compatible"


@pytest.mark.parametrize(("datatype", "text"), WELL_FORMED)
@pytest.mark.parametrize("exact", [True, False])
def test_a_well_formed_owl_or_plain_literal_is_in_its_own_range(datatype: str, text: str, *, exact: bool) -> None:
    assert _range_verdict(f"e:p rdfs:range {datatype} .", f'"{text}"^^{datatype}', exact=exact) == "compatible"


def test_the_literal_quality_counts_check_them_too() -> None:
    with exact_lexical_forms():
        data = Graph().parse(
            data=PREFIXES + OWL2_PREFIXES + 'e:a e:p "1/3"^^owl:rational, "1/0"^^owl:rational, "1"^^owl:real, '
            '"abc@en"^^rdf:PlainLiteral, "abc"^^rdf:PlainLiteral .',
            format="turtle",
        )
    result = profile_literals(data, exact_lexical_forms=True)
    assert (result["evaluable_literal_count"], result["unevaluable_datatype_count"]) == (5, 0)
    assert [s["lexical"] for s in result["invalid_lexical_form_samples"]] == ["1", "1/0", "abc"]


@pytest.mark.parametrize(
    ("literal", "range_", "verdict"),
    [
        ('"3/1"^^owl:rational', "xsd:integer", "compatible"),
        ('"6/2"^^owl:rational', "xsd:unsignedByte", "compatible"),
        ('"-3/1"^^owl:rational', "xsd:nonNegativeInteger", "incompatible"),
        ('"1/2"^^owl:rational', "xsd:decimal", "compatible"),
        ('"3/40"^^owl:rational', "xsd:decimal", "compatible"),
        ('"1/2"^^owl:rational', "xsd:integer", "incompatible"),
        ('"1/3"^^owl:rational', "xsd:decimal", "incompatible"),
        (f'"1/{2**70}"^^owl:rational', "xsd:decimal", "compatible"),
        (f'"1/{5**70}"^^owl:rational', "xsd:decimal", "compatible"),
        (f'"1/{3 * 2**70}"^^owl:rational', "xsd:decimal", "incompatible"),
        ('"3/1"^^owl:rational', "xsd:anyAtomicType", "compatible"),
        ('"3/1"^^owl:rational', "xsd:float", "incompatible"),
        ('"3/1"^^owl:rational', "xsd:string", "incompatible"),
        ('"abc@"^^rdf:PlainLiteral', "xsd:string", "compatible"),
        ('"abc@"^^rdf:PlainLiteral', "xsd:token", "compatible"),
        ('" abc@"^^rdf:PlainLiteral', "xsd:token", "incompatible"),
        ('"abc@en"^^rdf:PlainLiteral', "rdf:langString", "compatible"),
        ('"abc@en"^^rdf:PlainLiteral', "xsd:string", "incompatible"),
        ('"abc@"^^rdf:PlainLiteral', "rdf:langString", "incompatible"),
        ('"3@"^^rdf:PlainLiteral', "xsd:integer", "incompatible"),
        ('"abc@"^^rdf:PlainLiteral', "owl:real", "incompatible"),
    ],
)
def test_owl_and_plain_literals_are_compared_by_value(literal: str, range_: str, verdict: str) -> None:
    assert _range_verdict(f"e:p rdfs:range {range_} .", literal) == verdict


DEFINED = f"e:D a rdfs:Datatype ; owl:equivalentClass {_restriction('xsd:integer')} . "


@pytest.mark.parametrize(
    ("ontology", "literal", "range_"),
    [
        (DEFINED, '"5"^^e:D', "xsd:integer"),
        (DEFINED, '"5"^^e:D', "xsd:decimal"),
        (DEFINED, '"5"^^e:D', "owl:real"),
        (DEFINED, '"5"^^e:D', "e:Other"),
        ("e:D a rdfs:Datatype ; owl:equivalentClass xsd:integer . ", '"5"^^e:D', "xsd:integer"),
        ("e:D a rdfs:Datatype ; owl:onDatatype xsd:int . ", '"5"^^e:D', "xsd:integer"),
        ("e:E a rdfs:Datatype . e:D a rdfs:Datatype ; owl:onDatatype e:E . ", '"1"^^e:D', "e:E"),
        ("e:D a rdfs:Datatype . xsd:integer owl:equivalentClass e:D . ", '"5"^^e:D', "xsd:integer"),
    ],
)
def test_a_literal_of_a_defined_datatype_is_not_called_a_violation(ontology: str, literal: str, range_: str) -> None:
    other = "e:Other a rdfs:Datatype . "
    assert _range_verdict(ontology + other + f"e:p rdfs:range {range_} .", literal) == "not_evaluable"


def test_a_literal_of_a_defined_datatype_is_outside_a_range_that_shares_no_value_with_its_base() -> None:
    # not_evaluable until #150: a restriction of xsd:integer holds integers, and no integer is a string.
    assert _range_verdict(DEFINED + "e:p rdfs:range xsd:string .", '"5"^^e:D') == "incompatible"


def test_defining_an_equivalent_of_a_built_in_does_not_make_the_built_in_uncertain() -> None:
    ontology = "e:D a rdfs:Datatype . xsd:integer owl:equivalentClass e:D . e:p rdfs:range xsd:string ."
    assert _range_verdict(ontology, "5") == "incompatible"


def test_a_literal_of_a_defined_datatype_is_still_not_a_member_of_a_class() -> None:
    assert _range_verdict(DEFINED + "e:p rdfs:range e:C .", '"5"^^e:D') == "incompatible"


@pytest.mark.parametrize(
    ("base", "literal", "verdict"),
    [
        ("owl:real", '"twenty"', "incompatible"),
        ("owl:real", '"1"^^xsd:float', "incompatible"),
        ("owl:real", "21", "not_evaluable"),
        ("owl:real", '"1/3"^^owl:rational', "not_evaluable"),
        ("owl:rational", "true", "incompatible"),
        ("owl:rational", "1.5", "not_evaluable"),
        ("rdf:PlainLiteral", "42", "incompatible"),
        ("rdf:PlainLiteral", '"a"@en', "not_evaluable"),
        ("rdf:PlainLiteral", '"a"', "not_evaluable"),
        ("rdf:langString", "42", "incompatible"),
        ("rdf:langString", '"a"@en', "not_evaluable"),
        ("rdf:langString", '"a@en"^^rdf:PlainLiteral', "not_evaluable"),
        ("xsd:integer", '"1/3"^^owl:rational', "incompatible"),
        ("xsd:integer", '"3/1"^^owl:rational', "not_evaluable"),
        ("xsd:anyAtomicType", '"a"@en', "not_evaluable"),
        ("xsd:anyAtomicType", '"<a/>"^^rdf:XMLLiteral', "not_evaluable"),
        ("xsd:anySimpleType", '"a"@en', "not_evaluable"),
    ],
)
@pytest.mark.parametrize("how", ["owl:onDatatype", "owl:equivalentClass"])
def test_every_datatype_with_a_known_value_space_is_a_base(how: str, base: str, literal: str, verdict: str) -> None:
    ontology = f"e:D a rdfs:Datatype ; {how} {base} . e:p rdfs:range e:D ."
    assert _range_verdict(ontology, literal) == verdict


def test_a_long_chain_of_definitions_carries_the_base_to_its_start() -> None:
    chain = "".join(f"e:D{i} a rdfs:Datatype ; owl:equivalentClass e:D{i + 1} . " for i in range(400))
    ontology = chain + "e:D400 a rdfs:Datatype ; owl:onDatatype xsd:integer . e:p rdfs:range e:D0 ."
    assert _range_verdict(ontology, '"twenty"') == "incompatible"
    assert _range_verdict(ontology, "1") == "not_evaluable"


@pytest.mark.parametrize(("value", "range_"), [(3, OWL.rational), (3, OWL.real), (-7, XSD.integer), (0, XSD.byte)])
def test_a_whole_fraction_built_in_code_is_a_value(value: int, range_: URIRef) -> None:
    # rdflib writes "3", not "3/1", for Fraction(3, 1).
    literal = Literal(Fraction(value))
    assert literal.datatype == OWL.rational
    assert satisfies_range(literal, range_, exact=False)
    assert not satisfies_range(literal, XSD.string, exact=False)
    data = Graph()
    data.add((URIRef("https://e.test/s"), URIRef("https://e.test/p"), literal))
    assert profile_literals(data)["invalid_lexical_form_count"] == 0


@pytest.mark.parametrize("exact", [True, False])
def test_a_whole_number_read_from_a_document_is_still_not_an_owl_rational(*, exact: bool) -> None:
    turtle = '<https://e.test/s> <https://e.test/p> "3"^^<http://www.w3.org/2002/07/owl#rational> .'
    if exact:
        with exact_lexical_forms():
            data = Graph().parse(data=turtle, format="turtle")
    else:
        data = Graph().parse(data=turtle, format="turtle")
    literal = next(iter(data.objects()))
    assert isinstance(literal, Literal)
    assert is_ill_typed(literal, exact=exact)


@pytest.mark.parametrize("sign", ["", "-"])
def test_a_rational_is_placed_as_exact_arithmetic_places_it(sign: str) -> None:
    wrong: list[str] = []
    for top in (0, 1, 3, 7, 127, 128, 255, 256, 1000):
        for bottom in (1, 2, 3, 4, 5, 6, 7, 8, 25, 64, 125, 128, 1024, 3**5, 2**40, 5**30):
            text = f"{sign}{top}/0{bottom}"
            value = Fraction(f"{sign}{top}/{bottom}")
            with exact_lexical_forms():
                literal = Literal(text, datatype=OWL.rational)
            rest = value.denominator
            for prime in (2, 5):
                while rest % prime == 0:
                    rest //= prime
            expected = {
                "decimal": rest == 1,
                "integer": value.denominator == 1,
                "byte": value.denominator == 1 and -128 <= value <= 127,
                "nonNegativeInteger": value.denominator == 1 and value >= 0,
            }
            wrong += [
                f"{text} {name}"
                for name, holds in expected.items()
                if satisfies_range(literal, XSD[name], exact=True) is not holds
            ]
    assert wrong == []


def test_a_rational_of_a_million_digits_is_placed_in_time() -> None:
    with exact_lexical_forms():
        literal = Literal("7" * 1_000_000 + "/" + "3" * 500_000 + "1", datatype=OWL.rational)
    start = perf_counter()
    assert not satisfies_range(literal, XSD.decimal, exact=True)
    assert not satisfies_range(literal, XSD.integer, exact=True)
    # Under a second here; converting to int and taking the gcd takes most of a minute.
    assert perf_counter() - start < 15  # noqa: PLR2004


@pytest.mark.parametrize("text", ["P1YT0.0000001S", "-P60MT00.0000001S", "P1MT0.0000004S"])
def test_a_fraction_below_the_microsecond_is_lost_only_in_a_caller_parsed_graph(text: str) -> None:
    """A documented limit: rdflib's normalization drops the fraction, and the text left is a yearMonthDuration."""
    with exact_lexical_forms():
        written = Literal(text, datatype=XSD.duration)
    assert not satisfies_range(written, XSD.yearMonthDuration, exact=True)
    assert satisfies_range(Literal(text, datatype=XSD.duration), XSD.yearMonthDuration, exact=False)


@pytest.mark.parametrize(
    ("text", "datatype"),
    [
        ("9223372036854775808", "long"),
        ("-9223372036854775809", "long"),
        ("18446744073709551616", "unsignedLong"),
    ],
)
@pytest.mark.parametrize("exact", [True, False])
def test_an_integer_outside_the_bounds_rdflib_misses_is_in_no_range(text: str, datatype: str, exact: bool) -> None:
    literal = _literal(text, datatype)
    assert is_ill_typed(literal, exact=exact)
    for range_ in (XSD[datatype], XSD.integer, XSD.decimal, OWL.real, OWL.rational):
        assert not satisfies_range(literal, range_, exact=exact)
    graph = Graph()
    graph.add((URIRef("urn:s"), URIRef("urn:p"), literal))
    assert profile_literals(graph, exact_lexical_forms=exact)["invalid_lexical_form_count"] == 1


@pytest.mark.parametrize(
    ("text", "datatype"),
    [
        ("-9223372036854775808", "long"),
        ("9223372036854775807", "long"),
        ("18446744073709551615", "unsignedLong"),
    ],
)
def test_the_bounds_themselves_are_values(text: str, datatype: str) -> None:
    assert satisfies_range(_literal(text, datatype), OWL.real, exact=True)
