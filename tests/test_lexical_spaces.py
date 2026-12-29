"""Lexical spaces of the XSD 1.1 datatypes rdflib does not check, or checks wrongly (issue #46).

Each rejected spelling is paired with valid neighbours: a valid value reported as invalid is the worst failure.
The expectations follow XML Schema 1.1 Part 2 (https://www.w3.org/TR/xmlschema11-2/).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest
from rdflib import XSD, Graph, Literal

from ontolint_profile import profile_files, profile_population
from ontolint_profile.xsd import exact_lexical_forms, is_ill_typed, satisfies_range

FIXED = datetime(2026, 1, 1, tzinfo=UTC)
PREFIXES = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n@prefix e: <https://e.test/> .\n"
)
ZONES = ("", "Z", "+00:00", "-00:00", "+05:30", "+13:59", "-13:59", "+14:00", "-14:00")
BAD_ZONES = ("z", "+14:01", "-14:30", "+15:00", "+24:00", "+0200", "+02", "+2:00", "+02:60", "UTC", " Z")

VALID: dict[str, list[str]] = {
    "dateTime": [
        *(f"2020-01-01T00:00:00{zone}" for zone in ZONES),
        "2020-12-31T23:59:59.999999999999",
        "2020-01-01T24:00:00",
        "2020-01-01T24:00:00.000Z",
        "-0044-03-15T12:00:00Z",
        "-2020-01-01T00:00:00",
        "0000-01-01T00:00:00",
        "0000-02-29T00:00:00",
        "-0004-02-29T00:00:00",
        "12020-01-01T00:00:00",
        "2000-02-29T00:00:00",
        "2024-02-29T00:00:00",
        "100000000000000000000400-02-29T00:00:00",
    ],
    "dateTimeStamp": [*(f"2020-01-01T00:00:00{zone}" for zone in ZONES[1:]), "2020-01-01T24:00:00Z"],
    "date": [
        *(f"2020-01-01{zone}" for zone in ZONES),
        "2020-01-31",
        "2020-04-30",
        "2020-02-29",
        "2000-02-29",
        "0000-02-29",
        "-0400-02-29",
        "20420-02-29",
        "2019-02-28",
        "-2020-01-01",
        "10000-01-01",
    ],
    "time": [
        *(f"12:00:00{zone}" for zone in ZONES),
        "00:00:00",
        "23:59:59.5",
        "24:00:00",
        "24:00:00.000000000",
    ],
    "gYear": [*(f"2020{zone}" for zone in ZONES), "0000", "0001", "-0001", "12020", "-12020"],
    "gYearMonth": [*(f"2020-01{zone}" for zone in ZONES), "2020-12", "-2020-01", "12020-01", "0000-01"],
    "gMonth": [*(f"--12{zone}" for zone in ZONES), "--01"],
    "gDay": [*(f"---31{zone}" for zone in ZONES), "---01", "---29"],
    "gMonthDay": [*(f"--12-31{zone}" for zone in ZONES), "--01-01", "--02-29", "--04-30"],
    "duration": [
        "P1Y",
        "P1M",
        "P1D",
        "PT1H",
        "PT1M",
        "PT1S",
        "P1Y2M3DT4H5M6.789S",
        "-P1Y2M3DT4H5M6S",
        "P0D",
        "PT0S",
        "P0Y",
        "P14M",
        "PT36H",
        "P1MT1M",
        "P1DT1M",
        "P1YT1S",
        "P99999999999999999999Y",
    ],
    "yearMonthDuration": ["P1Y", "P1M", "-P1Y2M", "P0M", "P0Y0M", "P14M"],
    "dayTimeDuration": ["P1D", "PT1H", "PT1M", "PT1.5S", "-P1DT2H3M4.5S", "PT0S", "P0D", "P2DT1M", "PT90M"],
    "hexBinary": ["", "0A", "0a0B", "00", "FFffFF"],
    "base64Binary": [
        "",
        "AAAA",
        "Zm9vYmFy",
        "Zm9v YmFy",
        "Z m 9 v",
        "Zm9v\nYmFy",
        "Zm9v  \t\r\n YmFy",
        "AAA=",
        "AA==",
        "AA= =",
        "QQ==",
        "+/8=",
        "Zm9vYg==",
    ],
}

INVALID: dict[str, list[str]] = {
    "dateTime": [
        *(f"2020-01-01T00:00:00{zone}" for zone in BAD_ZONES),
        "2020-01-01 00:00:00",
        "2020-01-01t00:00:00",
        "2020-01-01T00:00",
        "2020-01-01T0:00:00",
        "2020-01-01T00:00:00.",
        "2020-01-01T00:00:00,5",
        "2020-01-01T00:00:60",
        "2020-01-01T00:60:00",
        "2020-01-01T25:00:00",
        "2020-01-01T24:00:01",
        "2020-01-01T24:01:00",
        "2020-01-01T24:00:00.001",
        "20200101T000000",
        "2020-1-01T00:00:00",
        "2019-02-29T00:00:00",
        "1900-02-29T00:00:00",
        "-0001-02-29T00:00:00",
        "2020-04-31T00:00:00",
        "02020-01-01T00:00:00",
        "+2020-01-01T00:00:00",
        "202-01-01T00:00:00",
        "\u0662\u0660\u0662\u0660-01-01T00:00:00",
        "2020-01-01",
        "",
    ],
    "dateTimeStamp": ["2020-01-01T00:00:00", "2020-02-30T00:00:00Z", "2020-01-01", "junk"],
    "date": [
        "20200101",
        "2020-W01-1",
        "2020-001",
        "2020-1-1",
        "2020-00-01",
        "2020-13-01",
        "2020-01-00",
        "2020-01-32",
        "2020-02-30",
        "2019-02-29",
        "1900-02-29",
        "21019-02-29",
        "2020-04-31",
        "2020-06-31",
        "2020-09-31",
        "2020-11-31",
        "2020-01-01T00:00:00",
        "01-01-2020",
        "2020-01-01 Z",
    ],
    "time": ["12:00", "12", "120000", "1:00:00", "24:00:01", "25:00:00", "12:00:00.", "12:00:00+14:01", "T12:00:00"],
    "gYear": ["20", "202", "02020", "+2020", "2020-01", "MMXX", ""],
    "gYearMonth": ["2020-13", "2020-00", "2020-1", "2020", "2020-01-01"],
    "gMonth": ["--13", "--00", "--1", "01", "--01--", "-01"],
    "gDay": ["---32", "---00", "---1", "01", "--01"],
    "gMonthDay": ["--02-30", "--04-31", "--13-01", "--01-32", "--2-1", "02-29", "-02-29"],
    "duration": [
        "",
        "P",
        "PT",
        "P1DT",
        "+P1Y",
        "P-1D",
        "P1.5Y",
        "P1W",
        "P1H",
        "PT1D",
        "P1M2Y",
        "PT1S2M",
        "1D",
        "p1d",
        "PT1,5S",
        "PT.S",
        "PT1.S",
        "PT.5S",
    ],
    "yearMonthDuration": ["P1D", "P0D", "PT1M", "P1Y2D", "P0Y0D", "P1YT", "P"],
    "dayTimeDuration": ["P1Y", "P1M", "P0M", "P1Y0D", "P1DT", "PT"],
    "hexBinary": ["0", "ABC", "0G", "0x0A", "0A 0B", "-0A"],
    "base64Binary": [
        "A",
        "AAA",
        "AAAAA",
        "A===",
        "====",
        "AA",
        "AB==",
        "AAB=",
        "AA=A",
        "AAAA=",
        "=AAA",
        "AAA-",
        "AAA_",
        "!!!!",
        "AA==AAAA",
        # Only XML whitespace is collapsed: a no-break space and a form feed are not in the alphabet.
        "AAAA\u00a0AAAA",
        "AAAA\fAAAA",
    ],
}


def _exact(text: str, datatype: str) -> Literal:
    with exact_lexical_forms():
        return Literal(text, datatype=XSD[datatype])


def _cases(table: dict[str, list[str]]) -> list[tuple[str, str]]:
    return [(datatype, text) for datatype, texts in table.items() for text in texts]


@pytest.mark.parametrize(("datatype", "text"), _cases(VALID))
def test_a_valid_spelling_is_never_reported(datatype: str, text: str) -> None:
    for padded in (text, f" \t\r\n{text} \n"):  # whiteSpace = collapse for all of these
        literal = _exact(padded, datatype)
        assert not is_ill_typed(literal, exact=True)
        assert satisfies_range(literal, XSD[datatype], exact=True)


@pytest.mark.parametrize(("datatype", "text"), _cases(VALID))
def test_a_valid_spelling_stays_valid_after_a_normalizing_parse(datatype: str, text: str) -> None:
    """In a graph the caller parsed, rdflib may have rewritten the text; what it writes must not be reported."""
    try:
        literal = Literal(text, datatype=XSD[datatype])  # normalize=True, rdflib's default
    except ValueError:
        pytest.skip("rdflib cannot build this negative duration when it normalizes")
    assert not is_ill_typed(literal, exact=False)


@pytest.mark.parametrize(("datatype", "text"), _cases(INVALID))
def test_an_invalid_spelling_is_reported(datatype: str, text: str) -> None:
    for padded in (text, f" {text}\n"):
        literal = _exact(padded, datatype)
        assert is_ill_typed(literal, exact=True)
        assert not satisfies_range(literal, XSD[datatype], exact=True)


@pytest.mark.parametrize(
    "literal",
    [
        Literal(timedelta(0), datatype=XSD.yearMonthDuration),  # rdflib writes "P0D"
        Literal("P0M", datatype=XSD.yearMonthDuration),  # rewritten to "P0D" too
        Literal(timedelta(0), datatype=XSD.dayTimeDuration),
        Literal(datetime(5, 1, 1, tzinfo=UTC)),
        Literal(date(2020, 1, 1)),
        Literal(time(1, 2)),
        Literal(b"ab", datatype=XSD.hexBinary),
    ],
)
def test_a_literal_built_from_a_python_value_is_valid_in_a_caller_graph(literal: Literal) -> None:
    assert not is_ill_typed(literal, exact=False)


def test_the_zero_year_month_duration_rdflib_writes_is_reported_where_the_text_was_kept() -> None:
    literal = _exact("P0D", "yearMonthDuration")
    assert is_ill_typed(literal, exact=True)
    assert not is_ill_typed(literal, exact=False)


def _profile(tmp_path: Path, ontology: str, data: str) -> dict[str, Any]:
    (tmp_path / "o.ttl").write_text(PREFIXES + ontology, encoding="utf-8")
    (tmp_path / "d.ttl").write_text(PREFIXES + data, encoding="utf-8")
    return profile_files(tmp_path / "o.ttl", tmp_path / "d.ttl", observed_at=FIXED)


def test_the_report_of_a_file(tmp_path: Path) -> None:
    ontology = "e:d a owl:DatatypeProperty ; rdfs:range xsd:dateTime .\n"
    data = 'e:a e:d "2020-01-01 00:00:00"^^xsd:dateTime, "2020-01-01T24:00:00"^^xsd:dateTime .\n'
    data += 'e:a e:y "-0044"^^xsd:gYear, "20"^^xsd:gYear .\n'
    profile = _profile(tmp_path, ontology, data)
    literals = profile["semantic"]["literals"]
    # xsd:gYear is checked now, so it moved from "unevaluable" to "evaluable".
    assert (literals["evaluable_literal_count"], literals["unevaluable_datatype_count"]) == (4, 0)
    assert literals["invalid_lexical_form_count"] == 2
    assert [s["lexical"] for s in literals["invalid_lexical_form_samples"]] == ["2020-01-01 00:00:00", "20"]
    conformance = literals["declared_range_conformance"]
    assert (conformance["conforming"], conformance["ill_formed"]) == (1, 1)
    range_ = profile["semantic"]["domain_range"]["range"]
    assert (range_["compatible"], range_["incompatible"]) == (1, 1)


def test_the_report_of_a_caller_parsed_graph() -> None:
    data = Graph().parse(
        data=PREFIXES + 'e:a e:d "P0M"^^xsd:yearMonthDuration, "-0044-03-15"^^xsd:date, "12:00:00"^^xsd:time .\n',
        format="turtle",
    )
    literals = profile_population(Graph(), data).as_dict()["semantic"]["literals"]
    assert literals["invalid_lexical_form_count"] == 0
