"""Lexical forms rdflib would rewrite while parsing must reach the profiler as written (issue #39).

``"1e3"^^xsd:decimal`` is not in the lexical space of ``xsd:decimal``, but rdflib turns it into ``"1000"`` on parse, so
before this the invalid original was reported clean.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import rdflib
from rdflib import XSD, Graph, Literal

from ontolint_profile import ProfileOptions, datatypes, profile_files, profile_population, profile_snapshot
from ontolint_profile._blank_labels import BlankLabels
from ontolint_profile.adapters.base import SnapshotDeclaration
from ontolint_profile.adapters.sparql import SparqlAdapter
from ontolint_profile.cli import main
from ontolint_profile.domain_range import _render  # pyright: ignore[reportPrivateUsage]
from ontolint_profile.pipeline import _load, _load_data  # pyright: ignore[reportPrivateUsage]
from ontolint_profile.provenance import profile_named_graphs
from ontolint_profile.xsd import exact_lexical_forms, is_ill_typed, satisfies_range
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
    assert _render(Literal('a"b', datatype=XSD.integer), BlankLabels(Graph())) == f'"a\\"b"^^<{xsd}integer>'
    assert _render(Literal("e5", datatype=XSD.double), BlankLabels(Graph())) == f'"e5"^^<{xsd}double>'
    assert _render(Literal("5", datatype=XSD.integer), BlankLabels(Graph())) == Literal("5", datatype=XSD.integer).n3()


# Lower-case "inf" and "nan" are what rdflib WRITES for INF, NaN and an overflowing "1e400" when it normalizes a graph
# the caller parsed. They are not XSD spellings, so on a parse this package did itself, where the text is the author's
# own, they are invalid. Provenance decides: ``exact`` is true only where the package kept the original text.
LOWER = ("inf", "-inf", "nan")
FLOAT_DATA = "".join(f'e:a e:f "{v}"^^xsd:{t} .\n' for t in ("float", "double") for v in LOWER)
FLOAT_ONTOLOGY = PREFIXES + "e:A a owl:Class .\ne:f a owl:DatatypeProperty ; rdfs:range xsd:double .\n"
XSD_NT = "<http://www.w3.org/2001/XMLSchema#"
LOWER_NT = "".join(NT.format("a", f'"{v}"^^{XSD_NT}{t}>') for t in ("float", "double") for v in LOWER)
WRONG = sorted(LOWER * 2)


def _wrong(literals: dict[str, Any]) -> list[str]:
    assert literals["invalid_lexical_form_count"] == len(WRONG)
    return sorted(s["lexical"] for s in literals["invalid_lexical_form_samples"])


@pytest.mark.parametrize("name", ["d.ttl", "d.nt"])
def test_lower_case_inf_and_nan_in_a_file_are_counted_invalid(tmp_path: Path, name: str) -> None:
    (tmp_path / "o.ttl").write_text(FLOAT_ONTOLOGY, encoding="utf-8")
    body = PREFIXES + "e:a a e:A .\n" + FLOAT_DATA if name.endswith("ttl") else LOWER_NT
    (tmp_path / name).write_text(body, encoding="utf-8")
    profile = profile_files(tmp_path / "o.ttl", tmp_path / name, observed_at=FIXED)
    assert _wrong(profile["semantic"]["literals"]) == WRONG
    if name.endswith("ttl"):  # the range is declared on e:f, and only the three xsd:double ones carry its datatype
        by_property = profile["semantic"]["literals"]["by_property"]["https://e.test/f"]
        assert by_property["declared_range_conformance"]["ill_formed"] == len(LOWER)


def test_the_xsd_spellings_of_the_same_values_are_clean_in_a_file(tmp_path: Path) -> None:
    data = PREFIXES + "".join(f'e:a e:f "{v}"^^xsd:double .\n' for v in ("INF", "-INF", "NaN", "1e400"))
    assert _profile(tmp_path, FLOAT_ONTOLOGY, data)["semantic"]["literals"]["invalid_lexical_form_count"] == 0


@pytest.mark.parametrize("name", ["d.trig", "d.nq"])
def test_lower_case_inf_and_nan_in_named_graphs_are_counted_invalid(tmp_path: Path, name: str) -> None:
    (tmp_path / "o.ttl").write_text(FLOAT_ONTOLOGY, encoding="utf-8")
    if name == "d.trig":
        body = PREFIXES + "e:g1 { " + FLOAT_DATA.replace("\n", " ") + '}\ne:g2 { e:b e:f "inf"^^xsd:double . }\n'
    else:
        body = "".join(line.rstrip(" .\n") + " <https://e.test/g1> .\n" for line in LOWER_NT.splitlines())
        body += NT.format("b", f'"inf"^^{XSD_NT}double>').rstrip(" .\n") + " <https://e.test/g2> .\n"
    (tmp_path / name).write_text(body, encoding="utf-8")
    profile = profile_files(tmp_path / "o.ttl", tmp_path / name, observed_at=FIXED)
    literals = profile["semantic"]["literals"]
    assert literals["invalid_lexical_form_count"] == len(WRONG) + 1
    graphs = profile["provenance"]["graphs"]
    # each per-graph profile and each per-source summary is judged on the text as written, too
    assert graphs["https://e.test/g1"]["profile"]["semantic"]["literals"]["invalid_lexical_form_count"] == len(WRONG)
    assert graphs["https://e.test/g2"]["profile"]["semantic"]["literals"]["invalid_lexical_form_count"] == 1
    assert profile["provenance"]["sources"]["unattributed"]["literals"]["invalid_lexical_form_count"] == len(WRONG) + 1


def test_lower_case_inf_and_nan_in_a_sparql_page_are_counted_invalid(tmp_path: Path, fake: Fake) -> None:
    fake.state.raw_body = LOWER_NT.encode()
    (tmp_path / "o.ttl").write_text(FLOAT_ONTOLOGY, encoding="utf-8")
    profile = profile_snapshot(tmp_path / "o.ttl", SparqlAdapter(endpoint=fake.url), observed_at=FIXED).as_dict()
    assert _wrong(profile["semantic"]["literals"]) == WRONG


def test_the_cli_counts_lower_case_inf_and_nan_invalid_for_a_file_and_for_a_store(
    tmp_path: Path, fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "o.ttl").write_text(FLOAT_ONTOLOGY, encoding="utf-8")
    (tmp_path / "d.ttl").write_text(PREFIXES + "e:a a e:A .\n" + FLOAT_DATA, encoding="utf-8")
    fake.state.raw_body = LOWER_NT.encode()
    for source in (["--data", str(tmp_path / "d.ttl")], ["--sparql", fake.url]):
        assert main(["population", "--ontology", str(tmp_path / "o.ttl"), *source, "--no-terms"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert _wrong(out["semantic"]["literals"]) == WRONG


def test_lower_case_inf_and_nan_in_the_ontology_do_not_change_what_the_data_is_judged_on(tmp_path: Path) -> None:
    onto = FLOAT_ONTOLOGY + 'e:x e:note "inf"^^xsd:double .\n'
    assert _wrong(_profile(tmp_path, onto, PREFIXES + "e:a a e:A .\n" + FLOAT_DATA)["semantic"]["literals"]) == WRONG


def _caller_graph() -> tuple[Graph, Graph]:
    ontology = Graph().parse(data=FLOAT_ONTOLOGY, format="turtle")
    # What rdflib itself writes for INF, -INF, NaN and an overflowing 1e400 when it normalizes.
    data = Graph().parse(
        data=PREFIXES
        + 'e:a a e:A ; e:f "INF"^^xsd:double, "-INF"^^xsd:double, "NaN"^^xsd:double, "1e400"^^xsd:double .\n',
        format="turtle",
    )
    assert {str(o) for _, p, o in data if str(p).endswith("/f")} == {"inf", "-inf", "nan"}
    return ontology, data


def test_a_graph_the_caller_parsed_keeps_the_lenient_reading() -> None:
    # Documented limit: the original text is gone, and rdflib's own spelling of INF/NaN must not be called invalid.
    ontology, data = _caller_graph()
    assert profile_population(ontology, data).as_dict()["semantic"]["literals"]["invalid_lexical_form_count"] == 0
    options = ProfileOptions(exact_lexical_forms=False)
    assert (
        profile_population(ontology, data, options=options).as_dict()["semantic"]["literals"][
            "invalid_lexical_form_count"
        ]
        == 0
    )


def test_a_caller_who_parsed_exactly_can_ask_for_the_strict_reading() -> None:
    ontology = Graph().parse(data=FLOAT_ONTOLOGY, format="turtle")
    with exact_lexical_forms():
        data = Graph().parse(data=PREFIXES + "e:a a e:A .\n" + FLOAT_DATA, format="turtle")
    options = ProfileOptions(exact_lexical_forms=True)
    literals = profile_population(ontology, data, options=options).as_dict()["semantic"]["literals"]
    assert _wrong(literals) == WRONG


def test_named_graph_profiling_is_lenient_by_default_and_strict_on_request(tmp_path: Path) -> None:
    (tmp_path / "d.trig").write_text(PREFIXES + "e:g { " + FLOAT_DATA.replace("\n", " ") + "}\n", encoding="utf-8")
    _, dataset, _ = _load_data(tmp_path / "d.trig")  # parsed by the package, so the text is kept
    assert dataset is not None
    ontology = Graph().parse(data=FLOAT_ONTOLOGY, format="turtle")
    lenient = profile_named_graphs(ontology, dataset)
    strict = profile_named_graphs(ontology, dataset, exact_lexical_forms=True)
    assert lenient["sources"]["unattributed"]["literals"]["invalid_lexical_form_count"] == 0
    assert strict["sources"]["unattributed"]["literals"]["invalid_lexical_form_count"] == len(WRONG)


def test_every_package_owned_parse_reaches_the_lexical_check_as_exact(
    tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing the package parsed may be judged leniently: record every call of the lexical check."""
    seen: list[bool] = []
    real = datatypes.is_ill_typed

    def spy(lit: Literal, *, exact: bool) -> bool:
        seen.append(exact)
        return real(lit, exact=exact)

    monkeypatch.setattr(datatypes, "is_ill_typed", spy)
    (tmp_path / "o.ttl").write_text(FLOAT_ONTOLOGY, encoding="utf-8")
    flat = tmp_path / "d.ttl"
    flat.write_text(PREFIXES + "e:a a e:A .\n" + FLOAT_DATA, encoding="utf-8")
    quads = tmp_path / "d.trig"
    quads.write_text(PREFIXES + 'e:g { e:a a e:A . e:a e:f "inf"^^xsd:double . }\n', encoding="utf-8")
    fake.state.raw_body = LOWER_NT.encode()
    for data in (flat, quads):
        profile_files(tmp_path / "o.ttl", data, observed_at=FIXED)
        assert seen
        assert all(seen)
        seen.clear()
    profile_snapshot(tmp_path / "o.ttl", SparqlAdapter(endpoint=fake.url), observed_at=FIXED)
    assert seen
    assert all(seen)


def test_the_lexical_check_has_no_default_so_a_new_call_site_must_choose() -> None:
    with pytest.raises(TypeError):
        is_ill_typed(Literal("inf", datatype=XSD.double))  # type: ignore[call-arg]


def test_the_two_readings_of_the_float_check() -> None:
    for lexical in LOWER:
        literal = Literal(lexical, datatype=XSD.double, normalize=False)
        assert not is_ill_typed(literal, exact=False)
        assert is_ill_typed(literal, exact=True)
    for lexical in ("INF", "-INF", "+INF", "NaN", "1e400"):
        assert not is_ill_typed(Literal(lexical, datatype=XSD.double, normalize=False), exact=True)
    assert is_ill_typed(Literal("Infinity", datatype=XSD.double, normalize=False), exact=False)


class _CallerParsedAdapter:
    """An adapter of someone else: its graph was parsed or built elsewhere, so nothing is known about its text."""

    def __init__(self, inner: SparqlAdapter) -> None:
        self._inner = inner

    def fetch(self) -> tuple[Graph, SnapshotDeclaration]:
        return self._inner.fetch()


class _ExactAdapter(_CallerParsedAdapter):
    exact_lexical_forms = True


def test_a_custom_adapter_is_read_as_caller_parsed_unless_it_says_it_kept_the_text(tmp_path: Path, fake: Fake) -> None:
    fake.state.raw_body = LOWER_NT.encode()
    (tmp_path / "o.ttl").write_text(FLOAT_ONTOLOGY, encoding="utf-8")
    inner = SparqlAdapter(endpoint=fake.url)
    unknown = profile_snapshot(tmp_path / "o.ttl", _CallerParsedAdapter(inner), observed_at=FIXED).as_dict()
    assert unknown["semantic"]["literals"]["invalid_lexical_form_count"] == 0
    exact = profile_snapshot(tmp_path / "o.ttl", _ExactAdapter(inner), observed_at=FIXED).as_dict()
    assert _wrong(exact["semantic"]["literals"]) == WRONG


def test_the_range_check_reads_the_same_way_as_the_lexical_check(tmp_path: Path) -> None:
    # A lower-case "inf" is not in the lexical space of xsd:double, so its value cannot satisfy rdfs:range xsd:double.
    onto = FLOAT_ONTOLOGY + "e:f rdfs:domain e:A .\n"
    data = PREFIXES + "e:a a e:A ; e:f " + ", ".join(f'"{v}"^^xsd:double' for v in (*LOWER, "INF", "NaN")) + " .\n"
    exact = _profile(tmp_path, onto, data)["semantic"]["domain_range"]["range"]
    assert (exact["compatible"], exact["incompatible"]) == (2, 3)
    ontology = Graph().parse(data=onto, format="turtle")
    caller = Graph().parse(data=data, format="turtle")  # normalized: INF and NaN are "inf" and "nan" here
    lenient = profile_population(ontology, caller).as_dict()["semantic"]["domain_range"]["range"]
    assert (lenient["compatible"], lenient["incompatible"]) == (3, 0)  # the five literals collapse into three terms


@pytest.mark.filterwarnings("ignore:Parsing weird boolean:UserWarning")
@pytest.mark.parametrize("text", ["yes", "abc", "2", "", "TRUE", " true "])
def test_a_boolean_rdflib_rewrote_in_the_callers_graph_is_still_ill_typed(text: str) -> None:
    lit = Literal(text, datatype=XSD.boolean)
    assert str(lit) in ("true", "false")  # the original is gone: only rdflib's flag remembers it
    assert is_ill_typed(lit, exact=False)


@pytest.mark.filterwarnings("ignore:Parsing weird boolean:UserWarning")
@pytest.mark.parametrize(
    ("text", "ill_typed"),
    [
        *((t, False) for t in ("true", "0", " true ", "\tfalse\r\n", " 1 ")),
        *((t, True) for t in ("", "  ", "yes", "TRUE", " TRUE ", "tr ue", "\u00a0true", "\x0ctrue")),
    ],
)
def test_only_xml_whitespace_is_collapsed_around_a_boolean(text: str, ill_typed: bool) -> None:
    with exact_lexical_forms():
        lit = Literal(text, datatype=XSD.boolean)
    assert is_ill_typed(lit, exact=True) is ill_typed
    assert satisfies_range(lit, XSD.boolean, exact=True) is not ill_typed


@pytest.mark.filterwarnings("ignore:Parsing weird boolean:UserWarning")
def test_a_normalizing_parse_by_the_caller_keeps_invalid_booleans_countable() -> None:
    # The same dependency on rdflib's flag as above, through its parser. The padded "true" is valid XSD but is still
    # counted: rdflib stored "false" for it, as for "yes".
    text = 'e:a e:p "true"^^xsd:boolean ; e:q "yes"^^xsd:boolean ; e:r " true "^^xsd:boolean .'
    data = Graph().parse(data=PREFIXES + text, format="turtle")
    literals = profile_population(Graph(), data).as_dict()["semantic"]["literals"]
    assert literals["invalid_lexical_form_count"] == 2


@pytest.mark.parametrize(
    ("datatype", "valid", "invalid"),
    [
        ("date", "2020-01-01", "2020-02-31"),
        ("time", "10:00:00", "25:00:00"),
        ("dateTime", "2020-01-01T10:00:00", "2020-01-01T25:00:00"),
        ("duration", "P1D", "not-a-duration"),
        ("dayTimeDuration", "P1D", "P0Y"),
        ("dayTimeDuration", "PT2M", "P2M"),
        ("yearMonthDuration", "P1Y", "P1Y2D"),
        ("hexBinary", "0A", "0G"),
    ],
)
@pytest.mark.parametrize("exact", [False, True])
def test_xml_whitespace_does_not_make_a_valid_literal_invalid(
    datatype: str, valid: str, invalid: str, *, exact: bool
) -> None:
    uri = XSD[datatype]
    good = Literal(f"\t {valid} \r\n", datatype=uri, normalize=not exact)
    bad = Literal(f"\t {invalid} \r\n", datatype=uri, normalize=not exact)
    assert not is_ill_typed(good, exact=exact)
    assert satisfies_range(good, uri, exact=exact)
    assert is_ill_typed(bad, exact=exact)
    assert not satisfies_range(bad, uri, exact=exact)


@pytest.mark.parametrize(
    ("datatype", "valid", "invalid"),
    [
        ("dayTimeDuration", "-P1DT2H3M4.5S", "P1Y0D"),
        ("dayTimeDuration", "PT0S", "P0M"),
        ("dayTimeDuration", "P0D", "P1DT"),
        ("dayTimeDuration", "-PT0S", "PT"),
        ("dayTimeDuration", "PT01.050S", "PT1.5M"),
        ("dayTimeDuration", "PT90M", "PT1M2H"),
        ("dayTimeDuration", "P2DT1M", "PT1S2M"),
        ("dayTimeDuration", "PT1H", "P1D2H"),
        ("dayTimeDuration", "PT1M", "+PT1S"),
        ("yearMonthDuration", "-P1Y2M", "P1Y0D"),
        ("yearMonthDuration", "P0M", "PT0S"),
        ("yearMonthDuration", "-P0Y0M", "P"),
        ("yearMonthDuration", "P14M", "P1M2Y"),
        ("yearMonthDuration", "P01Y02M", "P1.5M"),
        ("yearMonthDuration", "P1Y0M", "+P1M"),
    ],
)
@pytest.mark.parametrize("exact", [False, True])
def test_padded_restricted_duration_grammar_boundaries(datatype: str, valid: str, invalid: str, *, exact: bool) -> None:
    # rdflib accepts some of the invalid forms as general durations; the subtype's grammar must reject them.
    uri = XSD[datatype]
    for spelling, ill_typed in ((valid, False), (invalid, True)):
        literal = Literal(f"\t {spelling} \r\n", datatype=uri, normalize=not exact)
        assert is_ill_typed(literal, exact=exact) is ill_typed
        assert satisfies_range(literal, uri, exact=exact) is not ill_typed


@pytest.mark.parametrize(
    ("datatype", "valid", "invalid"),
    [
        ("date", "2020-01-01", "2020-02-31"),
        ("time", "10:00:00", "25:00:00"),
        ("dateTime", "2020-01-01T10:00:00", "2020-01-01T25:00:00"),
        ("duration", "P1Y2DT3H", "not-a-duration"),
        ("dayTimeDuration", "-P1DT2H3M4.5S", "P0M"),
        ("yearMonthDuration", "P1Y2M", "P1Y0D"),
        ("hexBinary", "0A", "0G"),
    ],
)
@pytest.mark.parametrize("exact", [False, True])
def test_padded_literal_output_fields(tmp_path: Path, datatype: str, valid: str, invalid: str, *, exact: bool) -> None:
    ontology = PREFIXES + f"e:d a owl:DatatypeProperty ; rdfs:range xsd:{datatype} .\n"
    data = PREFIXES + f'e:a e:d " {valid} "^^xsd:{datatype}, " {invalid} "^^xsd:{datatype} .\n'
    if exact:
        profile = _profile(tmp_path, ontology, data)
    else:
        profile = profile_population(
            Graph().parse(data=ontology, format="turtle"),
            Graph().parse(data=data, format="turtle"),
        ).as_dict()
    assert profile["context"]["lexical_validation"] == ("exact" if exact else "lenient")
    semantic = profile["semantic"]
    literals = semantic["literals"]
    prop = "https://e.test/d"
    for block in (literals, literals["by_property"][prop]):
        assert block["literal_count"] == block["evaluable_literal_count"] == 2
        assert block["invalid_lexical_form_count"] == 1
        assert block["invalid_lexical_form_rate"] == 0.5
        assert block["invalid_lexical_form_samples"] == [
            {"subject": "https://e.test/a", "property": prop, "lexical": f" {invalid} ", "datatype": str(XSD[datatype])}
        ]
        conformance = block["declared_range_conformance"]
        assert (conformance["ill_formed"], conformance["conforming"], conformance["nonconforming"]) == (1, 1, 1)
        assert conformance["conformance_rate"] == 0.5
        assert conformance["omitted"] == conformance["other_datatype"] == conformance["omission_rate"] == 0
    domain_range = semantic["domain_range"]
    for range_ in (domain_range["range"], domain_range["by_property"][prop]["range"]):
        assert (range_["applicable"], range_["compatible"], range_["incompatible"]) == (2, 1, 1)
        assert range_["compatible_rate"] == range_["violation_rate"] == 0.5
    assert len(domain_range["violations"]) == 1
    violation = domain_range["violations"][0]
    assert violation["side"] == "range"
    assert f'" {invalid} "' in violation["object"]
