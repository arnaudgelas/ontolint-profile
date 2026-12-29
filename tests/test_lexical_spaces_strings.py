"""String-derived datatypes are checked, and datatypes with nothing to check are not counted as checked (issue #69).

The expectations follow XML Schema 1.1 Part 2 (sections 3.3.17 and 3.4) and the name productions of XML.
"""

from __future__ import annotations

from typing import Any

import pytest
from rdflib import XSD, Graph, Literal, Namespace

from ontolint_profile.datatypes import profile_literals
from ontolint_profile.xsd import exact_lexical_forms, is_ill_typed, satisfies_range

E = Namespace("https://e.test/")

VALID = {
    "language": ["en", "EN", "en-GB", "zh-Hans-CN", "x-private", "i-klingon", "abcdefgh-12345678", "de-CH-1901"],
    "NMTOKEN": ["a", "1", "-a", ".a", ":a", "a:b", "a.b-c_d", "\u00e9t\u00e9", "\u65e5\u672c", "a\u00b7", "\u0300"],
    "Name": ["a", "_a", ":a", "a:b", "a1", "a-b.c", "\u00c9tat", "\u65e5\u672c", "\U00010000", "a\u0300", "a\u203f"],
    "NCName": ["a", "_", "a1", "a-b.c", "\u00e9", "\u65e5\u672c"],
    "ID": ["a", "_1"],
    "IDREF": ["a", "_1"],
    "ENTITY": ["a", "_1"],
}
INVALID = {
    "language": ["", "!!", "en_GB", "en-", "-en", "en--GB", "abcdefghi", "en-123456789", "1en", "en GB", "fr\u00e9"],
    "NMTOKEN": ["", "a b", "!!", "a,b", "a/b", "a\u00d7", "\u037e", "a@b"],
    "Name": ["", "1a", "-a", ".a", "a b", "!!", "\u00b7a", "\u0300a", "\u00d7", "a\u2000"],
    "NCName": ["", "a:b", ":a", "1a", "a b"],
    "ID": ["a:b", "1"],
    "IDREF": ["a:b", "1"],
    "ENTITY": ["a:b", "1"],
}
NOTHING_TO_CHECK = ("anyURI", "normalizedString", "token")


def _cases(table: dict[str, list[str]]) -> list[tuple[str, str]]:
    return [(datatype, text) for datatype, texts in table.items() for text in texts]


@pytest.mark.parametrize(("datatype", "text"), _cases(VALID))
def test_a_valid_value_is_never_reported(datatype: str, text: str) -> None:
    for padded in (text, f" \t{text}\r\n"):  # whiteSpace = collapse
        with exact_lexical_forms():
            exact = Literal(padded, datatype=XSD[datatype])
        for literal, is_exact in ((exact, True), (Literal(padded, datatype=XSD[datatype]), False)):
            assert not is_ill_typed(literal, exact=is_exact)
            assert satisfies_range(literal, XSD[datatype], exact=is_exact)


@pytest.mark.parametrize(("datatype", "text"), _cases(INVALID))
def test_an_invalid_value_is_reported(datatype: str, text: str) -> None:
    with exact_lexical_forms():
        literal = Literal(text, datatype=XSD[datatype])
    assert is_ill_typed(literal, exact=True)
    assert not satisfies_range(literal, XSD[datatype], exact=True)
    assert not satisfies_range(literal, XSD.string, exact=True)  # an ill-typed literal has no value


def _literals(*items: tuple[str, str]) -> dict[str, Any]:
    graph = Graph()
    with exact_lexical_forms():
        for index, (datatype, text) in enumerate(items):
            graph.add((E[f"s{index}"], E.p, Literal(text, datatype=XSD[datatype])))
    return profile_literals(graph, exact_lexical_forms=True)


@pytest.mark.parametrize("datatype", NOTHING_TO_CHECK)
def test_a_datatype_with_nothing_to_check_is_not_counted_as_evaluated(datatype: str) -> None:
    result = _literals((datatype, "%%% x"), (datatype, "https://e.test/a"), ("integer", "x"))
    assert (result["evaluable_literal_count"], result["unevaluable_datatype_count"]) == (1, 2)
    assert (result["invalid_lexical_form_count"], result["invalid_lexical_form_rate"]) == (1, 1.0)


def test_checked_datatypes_are_evaluable_and_strings_stay_so() -> None:
    result = _literals(*((datatype, "a") for datatype in VALID), ("string", "%%% x"), ("language", "!!"))
    assert result["unevaluable_datatype_count"] == 0
    assert result["evaluable_literal_count"] == len(VALID) + 2
    assert [s["lexical"] for s in result["invalid_lexical_form_samples"]] == ["!!"]
