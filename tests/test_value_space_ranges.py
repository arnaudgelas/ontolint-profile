"""Value-space tests of datatype ranges outside the decimal family (issue #38).

Value spaces follow XML Schema 1.1 Part 2: the string datatypes derive from ``string``, ``dateTimeStamp`` from
``dateTime`` and the two duration subtypes from ``duration``; primitive datatypes are disjoint.
"""

from __future__ import annotations

from typing import Any

import pytest
from rdflib import XSD, Graph, Literal

from ontolint_profile.domain_range import evaluate_domain_range
from ontolint_profile.xsd import exact_lexical_forms, satisfies_range

PREFIXES = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n@prefix e: <https://e.test/> .\n"
)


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
