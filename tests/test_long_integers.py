"""Integer literals are judged on their digits, whatever their number (issue #187).

Python's ``int()`` refuses more than 4,300 digits, so rdflib holds no value for such a literal and calls it ill-typed.
Leading zeros make a literal that long hold any value, including one inside the bounds of ``xsd:byte``.
"""

from __future__ import annotations

import time
from contextlib import AbstractContextManager, nullcontext

import pytest
from rdflib import RDF, RDFS, SH, XSD, Graph, Literal, Namespace, URIRef

from ontolint_profile.datatypes import profile_literals
from ontolint_profile.domain_range import evaluate_domain_range
from ontolint_profile.shapes import profile_shapes
from ontolint_profile.xsd import INT_BOUNDS, exact_lexical_forms, is_ill_typed, satisfies_range

EX = Namespace("http://example.org/")
ZEROS = "0" * 5000
HUGE = "1" * 5000
PARSES = [True, False]  # the text as written (files, the CLI), and a graph the caller parsed


def _parse(exact: bool) -> AbstractContextManager[None]:
    return exact_lexical_forms() if exact else nullcontext()


def _lit(lexical: str, datatype: URIRef, *, exact: bool) -> Literal:
    with _parse(exact):
        return Literal(lexical, datatype=datatype)


def _padded(value: int) -> list[str]:
    """``value`` in more digits than ``int()`` takes, with each sign XSD allows for it."""
    signs = ["-"] if value < 0 else ["", "+"] + (["-"] if value == 0 else [])
    return [f"{sign}{ZEROS}{abs(value)}" for sign in signs]


def _cases() -> list[tuple[str, int, bool]]:
    """Each bound of each integer datatype, and the integer just outside it."""
    cases: list[tuple[str, int, bool]] = []
    for datatype, (low, high) in INT_BOUNDS.items():
        if low is not None:
            cases += [(datatype, low, True), (datatype, low - 1, False)]
        if high is not None:
            cases += [(datatype, high, True), (datatype, high + 1, False)]
    return cases


@pytest.mark.parametrize("exact", PARSES)
@pytest.mark.parametrize(("datatype", "value", "valid"), _cases())
def test_bounds_hold_for_short_and_long_spellings(datatype: str, value: int, valid: bool, exact: bool) -> None:
    for text in [str(value), f" {value} ", *_padded(value)]:
        lit = _lit(text, URIRef(datatype), exact=exact)
        assert is_ill_typed(lit, exact=exact) is not valid, (datatype, value, len(text))
        assert satisfies_range(lit, URIRef(datatype), exact=exact) is valid
        assert satisfies_range(lit, XSD.integer, exact=exact) is valid


@pytest.mark.parametrize("exact", PARSES)
@pytest.mark.parametrize("datatype", list(INT_BOUNDS))
def test_a_huge_value_is_valid_only_where_unbounded_on_its_side(datatype: str, exact: bool) -> None:
    low, high = INT_BOUNDS[datatype]
    for text, valid in ((HUGE, high is None), (f"-{HUGE}", low is None)):
        lit = _lit(text, URIRef(datatype), exact=exact)
        assert is_ill_typed(lit, exact=exact) is not valid
        assert satisfies_range(lit, XSD.decimal, exact=exact) is valid
        assert satisfies_range(lit, XSD.long, exact=exact) is False


@pytest.mark.parametrize("exact", PARSES)
@pytest.mark.parametrize("text", [f"{HUGE}.0", f"{HUGE}e1", f"{HUGE[:2500]}_{HUGE[2500:]}", f"+-{HUGE}", f"{HUGE}x"])
def test_a_long_text_that_is_not_an_integer_is_ill_typed(text: str, exact: bool) -> None:
    lit = _lit(text, XSD.integer, exact=exact)
    assert is_ill_typed(lit, exact=exact)
    assert not satisfies_range(lit, XSD.integer, exact=exact)


@pytest.mark.parametrize(
    ("lexical", "range_", "expected"),
    [
        (f"{ZEROS}5", XSD.byte, True),
        (f"{ZEROS}128", XSD.byte, False),
        (f"{ZEROS}5.000", XSD.byte, True),
        (f"{ZEROS}5.5", XSD.byte, False),
        (f"{HUGE}.0", XSD.integer, True),
        (f"{HUGE}.0", XSD.long, False),
        (f"-{HUGE}", XSD.nonPositiveInteger, True),
        (f"{HUGE}.5", XSD.integer, False),
    ],
)
def test_long_decimals_against_integer_ranges(lexical: str, range_: URIRef, expected: bool) -> None:
    lit = _lit(lexical, XSD.decimal, exact=True)
    assert satisfies_range(lit, range_, exact=True) is expected


def _data(exact: bool) -> Graph:
    triples = (
        (EX.huge, HUGE, XSD.integer),
        (EX.padded, f"{ZEROS}5", XSD.int),
        (EX.over, "9223372036854775808", XSD.long),
        (EX.overUnsigned, "18446744073709551616", XSD.unsignedLong),
    )
    nt = "".join(f'<{s}> <{EX.p}> "{text}"^^<{datatype}> .\n' for s, text, datatype in triples)
    with _parse(exact):
        return Graph().parse(data=nt, format="nt")


@pytest.mark.parametrize("exact", PARSES)
def test_domain_range_and_literal_metrics(exact: bool) -> None:
    ontology = Graph().add((EX.p, RDFS.range, XSD.integer))
    ranges = evaluate_domain_range(ontology, _data(exact), {}, exact_lexical_forms=exact)["range"]
    assert (ranges["compatible"], ranges["incompatible"]) == (2, 2)

    literals = profile_literals(_data(exact), ontology=ontology, exact_lexical_forms=exact)
    out_of_bounds = [str(EX.over), str(EX.overUnsigned)]
    assert sorted(s["subject"] for s in literals["invalid_lexical_form_samples"]) == out_of_bounds
    assert sorted(s["subject"] for s in literals["numeric_range"]["samples"]) == out_of_bounds
    conformance = literals["declared_range_conformance"]
    assert (conformance["conforming"], conformance["ill_formed"]) == (2, 2)


def _violations(lexical: str, datatype: URIRef, constraint: URIRef, parameter: Literal | URIRef) -> int:
    shapes = Graph()
    shapes.add((EX.S, RDF.type, SH.NodeShape))
    shapes.add((EX.S, SH.targetNode, EX.a))
    shapes.add((EX.S, SH.property, EX.P))
    shapes.add((EX.P, SH.path, EX.p))
    shapes.add((EX.P, constraint, parameter))
    data = Graph().add((EX.a, EX.p, _lit(lexical, datatype, exact=True)))
    result = profile_shapes(data, shapes)
    assert "error" not in result
    return result["graph"]["violation_result_count"]


@pytest.mark.parametrize(
    ("lexical", "datatype", "constraint", "parameter", "expected"),
    [
        (HUGE, XSD.integer, SH.datatype, XSD.integer, 0),
        (f"{ZEROS}5", XSD.int, SH.datatype, XSD.int, 0),
        (HUGE, XSD.positiveInteger, SH.datatype, XSD.positiveInteger, 0),
        (HUGE, XSD.long, SH.datatype, XSD.long, 1),
        (HUGE, XSD.integer, SH.minInclusive, Literal(0), 0),
        (HUGE, XSD.integer, SH.maxInclusive, Literal(10), 1),
        (f"-{HUGE}", XSD.integer, SH.maxInclusive, Literal(10), 0),
        (f"-{HUGE}", XSD.integer, SH.minInclusive, Literal(0), 1),
        (f"+{ZEROS}5", XSD.integer, SH.minExclusive, Literal(4), 0),
        (f"+{ZEROS}5", XSD.integer, SH.maxExclusive, Literal(5), 1),
        # a violation that prints the value: pyshacl writes it into the report
        (HUGE, XSD.integer, SH.datatype, XSD.string, 1),
    ],
)
def test_shacl_reads_a_long_integer(
    lexical: str, datatype: URIRef, constraint: URIRef, parameter: Literal | URIRef, expected: int
) -> None:
    assert _violations(lexical, datatype, constraint, parameter) == expected


_PREFIXES = "@prefix ex: <http://example.org/> . @prefix sh: <http://www.w3.org/ns/shacl#> .\n"
_COMPONENT = (
    "ex:K a sh:ConstraintComponent ; sh:parameter [ sh:path ex:max ] ; "
    'sh:validator [ sh:ask "ASK { FILTER($value <= $max) }" ] . '
)


@pytest.mark.parametrize(("lexical", "violations"), [(HUGE, 1), (f"-{HUGE}", 0), (f"{ZEROS}5", 0), (f"{ZEROS}11", 1)])
@pytest.mark.parametrize(
    "shape",
    [
        "ex:S sh:targetNode ex:a ; sh:sparql [ sh:select "
        '"SELECT $this ?value WHERE { $this <http://example.org/p> ?value FILTER(?value > 10) }" ] .',
        _COMPONENT + "ex:S sh:targetNode ex:a ; sh:property [ sh:path ex:p ; ex:max 10 ] .",
    ],
)
def test_a_query_reads_a_long_integer(shape: str, lexical: str, violations: int) -> None:
    data = Graph().add((EX.a, EX.p, _lit(lexical, XSD.integer, exact=True)))
    result = profile_shapes(data, Graph().parse(data=_PREFIXES + shape, format="turtle"))
    assert "error" not in result
    assert result["graph"]["violation_result_count"] == violations


def test_profiling_changes_no_term_of_the_caller_s_graph() -> None:
    literal = _lit(HUGE, XSD.integer, exact=True)
    data = Graph().add((EX.a, EX.p, literal))
    shapes = Graph().parse(data=f"{_PREFIXES}ex:S sh:targetNode ex:a ; sh:nodeKind sh:IRI .", format="turtle")
    profile_shapes(data, shapes)
    assert literal.value is None
    assert [o.value for o in data.objects() if isinstance(o, Literal)] == [None]


def test_an_integer_of_a_million_digits_is_judged_in_time() -> None:
    started = time.process_time()
    assert _violations("9" * 1_000_000, XSD.integer, SH.minInclusive, Literal(0)) == 0
    assert satisfies_range(_lit("9" * 1_000_000, XSD.integer, exact=True), XSD.nonNegativeInteger, exact=True)
    assert time.process_time() - started < 20  # 1 s; quadratic conversion takes minutes


def test_shacl_compares_two_long_integers_exactly() -> None:
    smaller, larger = f"{HUGE}0", f"{HUGE}1"
    shapes = Graph()
    shapes.add((EX.S, RDF.type, SH.NodeShape))
    shapes.add((EX.S, SH.targetNode, EX.a))
    shapes.add((EX.S, SH.property, EX.P))
    shapes.add((EX.P, SH.path, EX.p))
    shapes.add((EX.P, SH.lessThan, EX.q))
    # the last pair is ordered the other way by its text than by its value
    for low, high, expected in ((smaller, larger, 0), (larger, smaller, 1), (f"{ZEROS}10", "9", 1)):
        data = Graph()
        data.add((EX.a, EX.p, _lit(low, XSD.integer, exact=True)))
        data.add((EX.a, EX.q, _lit(high, XSD.integer, exact=True)))
        assert profile_shapes(data, shapes)["graph"]["violation_result_count"] == expected


@pytest.mark.parametrize(
    ("parameters", "violations"),
    [
        # sh:deactivated must be an xsd:boolean: the shape is evaluated, as the profiler reports it
        ([(SH.deactivated, HUGE)], 1),
        ([(SH.deactivated, f"{ZEROS}1")], 1),
        ([(SH.pattern, HUGE)], 1),
    ],
)
def test_a_long_integer_as_a_shapes_parameter_is_read_one_way(
    parameters: list[tuple[URIRef, str]], violations: int
) -> None:
    shapes = Graph()
    shapes.add((EX.S, RDF.type, SH.NodeShape))
    shapes.add((EX.S, SH.targetNode, EX.a))
    shapes.add((EX.S, SH.property, EX.P))
    shapes.add((EX.P, SH.path, EX.p))
    if parameters[0][0] != SH.pattern:
        shapes.add((EX.P, SH.maxCount, Literal(0)))
    for predicate, lexical in parameters:
        shapes.add((EX.P, predicate, _lit(lexical, XSD.integer, exact=True)))
    result = profile_shapes(Graph().add((EX.a, EX.p, Literal(2))), shapes)
    assert "error" not in result
    assert result["graph"]["violation_result_count"] == violations
    assert result["shapes"][str(EX.S)]["status"] == "observed_invalid"


@pytest.mark.parametrize("parameter", [SH.minCount, SH.maxCount, SH.minLength])
def test_a_long_integer_as_a_count_parameter_is_still_refused(parameter: URIRef) -> None:
    shapes = Graph()
    shapes.add((EX.S, RDF.type, SH.NodeShape))
    shapes.add((EX.S, SH.targetNode, EX.a))
    shapes.add((EX.S, SH.property, EX.P))
    shapes.add((EX.P, SH.path, EX.p))
    shapes.add((EX.P, parameter, _lit(HUGE, XSD.integer, exact=True)))
    result = profile_shapes(Graph().add((EX.a, EX.p, Literal(2))), shapes)
    assert "error" in result
    assert result["graph"]["violation_result_count"] is None


@pytest.mark.parametrize(("lexical", "expected"), [("9223372036854775808", 0), (f"{ZEROS}9223372036854775808", 1)])
def test_shacl_datatype_on_an_out_of_range_long_depends_on_its_length(lexical: str, expected: int) -> None:
    """A documented limitation: pyshacl reads rdflib's flag, which checks no bound of ``xsd:long``."""
    assert _violations(lexical, XSD.long, SH.datatype, XSD.long) == expected
