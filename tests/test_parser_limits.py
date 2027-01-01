"""What rdflib's parsers change although the text is to be kept (#163, #176, #237).

These tests pin limits, not wishes. If one fails after an update of rdflib, the limit is gone: remove it from "What the
parsers still change" in docs/population-metrics.md.
"""

from pathlib import Path

import pytest
from rdflib import XSD, Graph

from ontolint_profile import profile_files
from ontolint_profile.xsd import exact_lexical_forms


def _read(obj: str, rdf_format: str = "turtle") -> list[str]:
    with exact_lexical_forms():
        graph = Graph().parse(data=f"<urn:s> <urn:p> {obj} .\n".encode(), format=rdf_format)
    return sorted(str(o) for o in graph.objects())


@pytest.mark.parametrize(
    ("written", "read"), [("07", "7"), ("+7", "7"), ("-07", "-7"), ("01.5", "1.5"), ("+1.5", "1.5"), (".5", "0.5")]
)
def test_an_unquoted_number_loses_its_sign_and_leading_zeros(written: str, read: str) -> None:
    assert _read(written) == [read]


@pytest.mark.parametrize("written", ["7", "-7", "1.00", "1e3", "1E3", "1.0e3", "true"])
def test_other_unquoted_values_are_kept(written: str) -> None:
    assert _read(written) == [written]


@pytest.mark.parametrize("newline", ["\r\n", "\r"])
@pytest.mark.parametrize("quotes", ['"""', "'''"])
def test_a_line_break_in_a_long_literal_becomes_a_line_feed(newline: str, quotes: str) -> None:
    assert _read(f"{quotes}a{newline}b{quotes}") == ["a\nb"]


@pytest.mark.parametrize("space", ["\u00a0", "\u3000"])
@pytest.mark.parametrize("rdf_format", ["turtle", "nt"])
def test_a_token_loses_outer_spaces_that_xml_does_not_know(space: str, rdf_format: str) -> None:
    assert _read(f'"{space}a{space}b{space}"^^<{XSD.token}>', rdf_format) == [f"a{space}b"]
    assert _read(f'"{space}a{space}"^^<{XSD.string}>', rdf_format) == [f"{space}a{space}"]


@pytest.mark.parametrize("rdf_format", ["turtle", "nt"])
def test_the_advised_forms_keep_the_text(rdf_format: str) -> None:
    numbers = " , ".join(f'"{n}"^^<{XSD.integer}>' for n in ("07", "+7", "7"))
    assert _read(numbers) == ["+7", "07", "7"]
    assert _read(f'"07"^^<{XSD.integer}>', rdf_format) == ["07"]
    assert _read(r'"a\r\nb"', rdf_format) == ["a\r\nb"]


@pytest.mark.parametrize(("suffix", "text"), [("ttl", "{}"), ("trig", "<urn:g> {{ {} }}")])
def test_the_profile_of_a_file_counts_such_numbers_once(suffix: str, text: str, tmp_path: Path) -> None:
    ontology, data = tmp_path / "o.ttl", tmp_path / f"d.{suffix}"
    ontology.write_text("", encoding="utf-8")
    data.write_text(text.format("<urn:s> <urn:p> 07 , +7 , 7 ."), encoding="utf-8")
    assert profile_files(ontology, data)["graph"]["triples"] == 1
