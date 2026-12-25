"""Lexical forms rdflib would rewrite while parsing must reach the profiler as written (issue #39).

``"1e3"^^xsd:decimal`` is not in the lexical space of ``xsd:decimal``, but rdflib turns it into ``"1000"`` on parse, so
before this the invalid original was reported clean.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import rdflib
from rdflib import XSD, Graph, Literal

from ontolint_profile import profile_files
from ontolint_profile.adapters.sparql import SparqlAdapter
from ontolint_profile.domain_range import _render
from ontolint_profile.pipeline import _load
from ontolint_profile.xsd import exact_lexical_forms, is_ill_typed
from tests.conftest import Fake

FIXED = datetime(2026, 1, 1, tzinfo=UTC)
PREFIXES = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n@prefix e: <https://e.test/> .\n"
)
ONTOLOGY = PREFIXES + "e:A a owl:Class .\ne:d a owl:DatatypeProperty ; rdfs:range xsd:decimal .\n"
ONTOLOGY_INT = PREFIXES + "e:A a owl:Class .\ne:i a owl:DatatypeProperty ; rdfs:range xsd:integer .\n"
# The three forms of the issue, each unreadable as written, plus "TRUE", which rdflib also lower-cases.
INVALID = (
    'e:a e:d "1e3"^^xsd:decimal .\n',
    'e:b e:i "1_000"^^xsd:integer .\n',
    'e:c e:i "\u0661\u0662"^^xsd:integer .\n',
)
NT = "<https://e.test/{}> <https://e.test/p> {} .\n"


def _profile(tmp_path: Path, onto: str, data: str) -> dict[str, Any]:
    # UTF-8 explicitly: the Arabic-Indic digits cannot be encoded in the Windows default code page.
    (tmp_path / "o.ttl").write_text(onto, encoding="utf-8")
    (tmp_path / "d.ttl").write_text(data, encoding="utf-8")
    return profile_files(tmp_path / "o.ttl", tmp_path / "d.ttl", observed_at=FIXED)


@pytest.mark.parametrize(
    ("onto", "line", "lexical"),
    [
        (ONTOLOGY, INVALID[0], "1e3"),
        (ONTOLOGY_INT, INVALID[1], "1_000"),
        (ONTOLOGY_INT, INVALID[2], "\u0661\u0662"),
    ],
)
def test_a_form_rdflib_would_rewrite_is_counted_invalid_from_turtle(
    tmp_path: Path, onto: str, line: str, lexical: str
) -> None:
    literals = _profile(tmp_path, onto, PREFIXES + "e:a a e:A .\n" + line)["semantic"]["literals"]
    assert literals["invalid_lexical_form_count"] == 1
    assert [s["lexical"] for s in literals["invalid_lexical_form_samples"]] == [lexical]
    conformance = next(iter(literals["by_property"].values()))["declared_range_conformance"]
    assert (conformance["ill_formed"], conformance["conforming"]) == (1, 0)


def test_a_boolean_spelling_rdflib_lower_cases_is_counted_invalid(tmp_path: Path) -> None:
    data = PREFIXES + 'e:a e:b "TRUE"^^xsd:boolean, "true"^^xsd:boolean, "1"^^xsd:boolean, "0"^^xsd:boolean .\n'
    literals = _profile(tmp_path, ONTOLOGY, data)["semantic"]["literals"]
    assert [s["lexical"] for s in literals["invalid_lexical_form_samples"]] == ["TRUE"]


def test_the_valid_spellings_of_the_same_values_stay_clean(tmp_path: Path) -> None:
    data = PREFIXES + 'e:a e:d "1000"^^xsd:decimal, "+1.50"^^xsd:decimal, ".5"^^xsd:decimal, " 7 "^^xsd:decimal .\n'
    data += 'e:b e:i "007"^^xsd:integer, "-3"^^xsd:integer .\n'
    literals = _profile(tmp_path, ONTOLOGY + "e:i a owl:DatatypeProperty ; rdfs:range xsd:integer .\n", data)[
        "semantic"
    ]["literals"]
    assert literals["invalid_lexical_form_count"] == 0
    assert literals["evaluable_literal_count"] == literals["literal_count"] == 6


def test_distinct_spellings_of_one_value_are_distinct_triples(tmp_path: Path) -> None:
    # Closer to RDF: "01" and "1" are different literals. They used to be merged into one triple.
    data = PREFIXES + 'e:a e:i "01"^^xsd:integer, "1"^^xsd:integer .\n'
    assert _profile(tmp_path, ONTOLOGY_INT, data)["graph"]["triples"] == 2


def test_the_ontology_is_parsed_the_same_way(tmp_path: Path) -> None:
    (tmp_path / "o.ttl").write_text(PREFIXES + 'e:x e:note "1e3"^^xsd:decimal .\n')
    graph, _ = _load(tmp_path / "o.ttl")
    (literal,) = list(graph.objects())
    assert isinstance(literal, Literal)
    assert str(literal) == "1e3"


def test_sparql_pages_keep_the_lexical_form_too(fake: Fake) -> None:
    xsd = "<http://www.w3.org/2001/XMLSchema#"
    fake.state.raw_body = (NT.format("a", f'"1e3"^^{xsd}decimal>') + NT.format("b", f'"1_000"^^{xsd}integer>')).encode()
    graph, _ = SparqlAdapter(endpoint=fake.url).fetch()
    assert sorted(str(o) for o in graph.objects()) == ["1_000", "1e3"]


def test_graphs_parsed_by_the_caller_are_still_normalized() -> None:
    # The documented limit: only parses done by this package keep the original text.
    graph = Graph().parse(data=PREFIXES + 'e:a e:d "1e3"^^xsd:decimal .\n', format="turtle")
    (literal,) = list(graph.objects())
    assert str(literal) == "1000"


@pytest.mark.parametrize("previous", [True, False])
def test_the_global_flag_is_restored(previous: bool) -> None:
    saved = rdflib.NORMALIZE_LITERALS
    rdflib.NORMALIZE_LITERALS = previous
    try:
        with exact_lexical_forms():
            assert rdflib.NORMALIZE_LITERALS is False
        assert rdflib.NORMALIZE_LITERALS is previous
    finally:
        rdflib.NORMALIZE_LITERALS = saved


def test_the_global_flag_is_restored_when_parsing_fails(tmp_path: Path) -> None:
    (tmp_path / "bad.ttl").write_text("this is not turtle {{{")
    saved = rdflib.NORMALIZE_LITERALS
    with pytest.raises(Exception):  # noqa: B017, PT011 - any rdflib parse error
        _load(tmp_path / "bad.ttl")
    assert rdflib.NORMALIZE_LITERALS is saved


def test_concurrent_parses_leave_the_flag_as_they_found_it(tmp_path: Path) -> None:
    (tmp_path / "d.ttl").write_text(PREFIXES + 'e:a e:d "1e3"^^xsd:decimal .\n')
    saved = rdflib.NORMALIZE_LITERALS
    seen: list[str] = []

    def work() -> None:
        for _ in range(20):
            graph, _ = _load(tmp_path / "d.ttl")
            seen.extend(str(o) for o in graph.objects())

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert rdflib.NORMALIZE_LITERALS is saved
    assert seen == ["1e3"] * 80


@pytest.mark.parametrize("datatype", ["xsd:double", "xsd:float"])
def test_float_spellings_python_accepts_but_xsd_does_not_are_counted_invalid(tmp_path: Path, datatype: str) -> None:
    bad = ["1_0", "Infinity", "Inf", "-Infinity", "0x1p3", "1e", "e5", "NAN"]
    good = ["1e3", "1E-3", ".5", "5.", "-0", "+1.5e+2", "INF", "-INF", "+INF", "NaN", " 2 ", "1e400"]
    lines = "".join(f'e:a e:f "{v}"^^{datatype} .\n' for v in bad + good)
    onto = PREFIXES + f"e:A a owl:Class .\ne:f a owl:DatatypeProperty ; rdfs:range {datatype} .\n"
    literals = _profile(tmp_path, onto, PREFIXES + "e:a a e:A .\n" + lines)["semantic"]["literals"]
    assert sorted(s["lexical"] for s in literals["invalid_lexical_form_samples"]) == sorted(bad)
    assert literals["invalid_lexical_form_count"] == len(bad)


def test_an_ill_typed_literal_renders_like_rdflib_would_without_its_cast_warning() -> None:
    xsd = str(XSD)
    assert _render(Literal('a"b', datatype=XSD.integer)) == f'"a\\"b"^^<{xsd}integer>'
    assert _render(Literal("e5", datatype=XSD.double)) == f'"e5"^^<{xsd}double>'
    assert _render(Literal("5", datatype=XSD.integer)) == Literal("5", datatype=XSD.integer).n3()


def test_float_spellings_rdflib_writes_for_normalized_graphs_are_not_flagged() -> None:
    # A graph the caller parsed is normalized: INF, NaN and an overflowing "1e400" read "inf" and "nan" there.
    for lexical in ("inf", "-inf", "nan"):
        assert not is_ill_typed(Literal(lexical, datatype=XSD.double))
    assert is_ill_typed(Literal("Infinity", datatype=XSD.double, normalize=False))
