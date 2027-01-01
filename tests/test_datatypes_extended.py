import copy
import json
from typing import Any

import pytest
from rdflib import RDF, RDFS, XSD, Graph, Literal, Namespace, URIRef

from ontolint_profile.datatypes import profile_literals

EX = Namespace("https://example.test/")


def _g(*triples: tuple[Any, Any, Any]) -> Graph:
    g = Graph()
    for t in triples:
        g.add(t)
    return g


def _lit(lex: str, dt: URIRef) -> Literal:
    return Literal(lex, datatype=dt)


def _nr(g: Graph, prop: URIRef | None = None) -> dict[str, Any]:
    r = profile_literals(g)
    block = r if prop is None else r["by_property"][str(prop)]
    return block["numeric_range"]  # type: ignore[no-any-return]


# ---------------------------------------------------------------- numeric_range


def test_numeric_range_empty() -> None:
    r = profile_literals(Graph())
    assert r["numeric_range"] == {
        "evaluated_count": 0,
        "violation_count": 0,
        "violation_rate": None,
        "samples": [],
    }
    assert r["timezone_consistency"]["evaluated_count"] == 0
    assert r["normalization_collisions"]["group_count"] == 0
    assert r["declared_range_conformance"] is None


def test_numeric_range_violations() -> None:
    cases = [
        ("-129", XSD.byte),
        ("128", XSD.byte),
        ("-1", XSD.unsignedInt),
        ("0", XSD.positiveInteger),
        ("1", XSD.negativeInteger),
        ("256", XSD.unsignedByte),
        ("1", XSD.nonPositiveInteger),
        ("-1", XSD.nonNegativeInteger),
        ("32768", XSD.short),
        ("2147483648", XSD.int),
        ("9223372036854775808", XSD.long),
    ]
    g = Graph()
    for i, (lex, dt) in enumerate(cases):
        g.add((EX[f"s{i}"], EX.p, _lit(lex, dt)))
    nr = _nr(g)
    assert nr["evaluated_count"] == len(cases)
    assert nr["violation_count"] == len(cases)
    assert nr["violation_rate"] == 1.0


def test_numeric_range_boundaries_are_valid() -> None:
    cases = [
        ("127", XSD.byte),
        ("-128", XSD.byte),
        ("0", XSD.nonNegativeInteger),
        ("0", XSD.nonPositiveInteger),
        ("255", XSD.unsignedByte),
        ("0", XSD.unsignedLong),
        ("18446744073709551615", XSD.unsignedLong),
        ("-9223372036854775808", XSD.long),
        ("1", XSD.positiveInteger),
        ("-1", XSD.negativeInteger),
        ("+127", XSD.byte),
        ("007", XSD.byte),
        ("12345678901234567890123", XSD.integer),
        ("-12345678901234567890123", XSD.integer),
    ]
    g = Graph()
    for i, (lex, dt) in enumerate(cases):
        g.add((EX[f"s{i}"], EX.p, _lit(lex, dt)))
    nr = _nr(g)
    assert nr["evaluated_count"] == len(cases)
    assert nr["violation_count"] == 0
    assert nr["violation_rate"] == 0.0
    assert nr["samples"] == []


def test_numeric_range_beyond_the_int_conversion_limit() -> None:
    digits = "1" * 5000
    g = _g(
        (EX.a, EX.p, _lit(digits, XSD.integer)),
        (EX.b, EX.p, _lit("-" + digits, XSD.long)),
        (EX.c, EX.p, _lit("0" * 5000 + "127", XSD.byte)),
    )
    nr = _nr(g)
    assert nr["evaluated_count"] == 3
    assert nr["violation_count"] == 1
    assert nr["samples"] == [
        {"subject": str(EX.b), "property": str(EX.p), "lexical": "-" + digits, "datatype": str(XSD.long)}
    ]


def test_numeric_range_many_padded_bytes_and_malformed_integers() -> None:
    g = Graph()
    zeros = "0" * 5000
    for i in range(24):
        text = f" \t+{zeros}{116 + i}\n"
        g.add((EX[f"s{i}"], EX.p, Literal(text, datatype=XSD.byte, normalize=False)))
    for i, suffix in enumerate(("1e2", "1 2", "1x")):
        g.add((EX[f"bad{i}"], EX.p, Literal(zeros + suffix, datatype=XSD.byte, normalize=False)))

    report = profile_literals(g)
    for block in (report, report["by_property"][str(EX.p)]):
        nr = block["numeric_range"]
        # The 24 integers straddle the inclusive byte maximum of 127.
        assert nr["evaluated_count"] == 24
        assert nr["violation_count"] == 12
        assert nr["violation_rate"] == 0.5
        assert {s["lexical"] for s in nr["samples"]} == {f" \t+{zeros}{n}\n" for n in range(128, 140)}


def test_numeric_range_ill_formed_not_counted_here() -> None:
    g = _g(
        (EX.a, EX.p, _lit("abc", XSD.byte)),
        (EX.a, EX.p, _lit("1.5", XSD.int)),
        (EX.a, EX.p, _lit("", XSD.long)),
        (EX.a, EX.p, _lit("5", XSD.byte)),
    )
    nr = profile_literals(g)["numeric_range"]
    assert nr["evaluated_count"] == 1  # only "5"^^xsd:byte; the module decides well-formedness itself
    assert nr["violation_count"] == 0


def test_numeric_range_ignores_non_integer_family() -> None:
    g = _g(
        (EX.a, EX.p, Literal("-1.5", datatype=XSD.decimal)),
        (EX.a, EX.p, Literal("1e400", datatype=XSD.double)),
        (EX.a, EX.p, Literal("300")),
        (EX.a, EX.p, _lit("300", EX.custom)),
        (EX.a, EX.p, Literal("300", lang="en")),
    )
    nr = _nr(g)
    assert nr["evaluated_count"] == 0
    assert nr["violation_rate"] is None
    r = profile_literals(g)
    assert r["invalid_lexical_form_count"] == 0
    assert r["unevaluable_datatype_count"] == 1


def test_numeric_range_by_property_and_rate() -> None:
    g = _g(
        (EX.a, EX.age, _lit("-1", XSD.nonNegativeInteger)),
        (EX.b, EX.age, _lit("5", XSD.nonNegativeInteger)),
        (EX.a, EX.name, Literal("x")),
        (EX.a, EX.other, _lit("300", XSD.unsignedByte)),
    )
    r = profile_literals(g)
    age = r["by_property"][str(EX.age)]["numeric_range"]
    assert (age["evaluated_count"], age["violation_count"], age["violation_rate"]) == (2, 1, 0.5)
    name = r["by_property"][str(EX.name)]["numeric_range"]
    assert name["evaluated_count"] == 0 and name["violation_rate"] is None and name["samples"] == []
    assert r["by_property"][str(EX.other)]["numeric_range"]["violation_count"] == 1
    assert r["numeric_range"]["evaluated_count"] == 3
    assert r["numeric_range"]["violation_count"] == 2
    assert r["numeric_range"]["violation_rate"] == 2 / 3


def test_numeric_range_samples_capped_and_sorted() -> None:
    g = Graph()
    for i in range(25):
        g.add((EX[f"s{24 - i:02d}"], EX.p, _lit("300", XSD.unsignedByte)))
    g.add((EX.s00, EX.a, _lit("300", XSD.unsignedByte)))
    nr = _nr(g)
    assert nr["violation_count"] == 26
    assert len(nr["samples"]) == 20
    # property-major order: EX.a sorts before EX.p
    assert nr["samples"][0]["property"] == str(EX.a)
    assert nr["samples"][0]["lexical"] == "300"
    assert nr["samples"][0]["datatype"] == str(XSD.unsignedByte)
    subjects = [s["subject"] for s in nr["samples"][1:]]
    assert subjects == sorted(subjects)
    assert len(_nr(g, EX.p)["samples"]) == 20


# ------------------------------------------------------------ timezone_consistency


def test_timezone_mixed() -> None:
    g = _g(
        (EX.a, EX.t, _lit("2020-01-01T00:00:00Z", XSD.dateTime)),
        (EX.b, EX.t, _lit("2020-01-01T00:00:00+01:00", XSD.dateTime)),
        (EX.c, EX.t, _lit("2020-01-01T00:00:00-05:00", XSD.dateTime)),
        (EX.d, EX.t, _lit("2020-01-01T00:00:00", XSD.dateTime)),
        (EX.e, EX.t, _lit("10:00:00Z", XSD.time)),
        (EX.f, EX.t, _lit("10:00:00", XSD.time)),
    )
    tz = profile_literals(g)["timezone_consistency"]
    assert tz["evaluated_count"] == 6
    assert tz["with_timezone"] == 4
    assert tz["without_timezone"] == 2
    assert tz["consistent"] is False
    assert tz["timezone_rate"] == 4 / 6


def test_timezone_all_with_and_all_without_consistent() -> None:
    with_tz = _g(
        (EX.a, EX.t, _lit("2020-01-01T00:00:00Z", XSD.dateTime)),
        (EX.b, EX.t, _lit("2020-01-01T00:00:00.5-05:00", XSD.dateTime)),
    )
    tz = profile_literals(with_tz)["timezone_consistency"]
    assert tz["consistent"] is True and tz["timezone_rate"] == 1.0
    without = _g(
        (EX.a, EX.t, _lit("2020-01-01T00:00:00", XSD.dateTime)),
        (EX.b, EX.t, _lit("2020-01-02T00:00:00", XSD.dateTime)),
    )
    tz = profile_literals(without)["timezone_consistency"]
    assert tz["consistent"] is True
    assert tz["timezone_rate"] == 0.0
    assert tz["with_timezone"] == 0 and tz["without_timezone"] == 2


def test_timezone_date_hyphens_are_not_offsets() -> None:
    g = _g((EX.a, EX.t, _lit("2020-01-01T00:00:00", XSD.dateTime)))
    tz = profile_literals(g)["timezone_consistency"]
    assert tz["with_timezone"] == 0 and tz["without_timezone"] == 1


def test_timezone_empty_and_other_types_excluded() -> None:
    g = _g(
        (EX.a, EX.t, _lit("2020-01-01", XSD.date)),
        (EX.a, EX.t, Literal("2020-01-01T00:00:00Z")),
        (EX.a, EX.t, _lit("2020-01-01T00:00:00Z", EX.custom)),
    )
    tz = profile_literals(g)["timezone_consistency"]
    assert tz == {
        "evaluated_count": 0,
        "with_timezone": 0,
        "without_timezone": 0,
        "consistent": None,
        "timezone_rate": None,
    }


def test_timezone_ill_formed_excluded() -> None:
    g = _g(
        (EX.a, EX.t, _lit("not-a-dateTimeZ", XSD.dateTime)),
        (EX.a, EX.t, _lit("2020-13-45T99:00:00Z", XSD.dateTime)),
        (EX.b, EX.t, _lit("2020-01-01T00:00:00Z", XSD.dateTime)),
    )
    tz = profile_literals(g)["timezone_consistency"]
    assert tz["evaluated_count"] == 1
    assert tz["with_timezone"] == 1 and tz["consistent"] is True


@pytest.mark.parametrize(
    ("text", "datatype"),
    [
        ("2020-02-30T00:00:00Z", XSD.dateTime),  # no such day
        ("2021-02-29T00:00:00Z", XSD.dateTime),  # not a leap year
        ("2020-04-31T00:00:00Z", XSD.dateTimeStamp),
        ("2020-01-01T00:00:00+14:01", XSD.dateTime),
        ("2020-01-01T00:00:00", XSD.dateTimeStamp),  # a zone is required
        ("24:00:01Z", XSD.time),
        ("\u00a010:00:00Z", XSD.time),  # no white space in XSD
    ],
)
def test_timezone_skips_what_the_lexical_check_rejects(text: str, datatype: URIRef) -> None:
    g = _g(
        (EX.a, EX.t, _lit(text, datatype)),
        (EX.b, EX.t, _lit("2020-01-01T00:00:00Z" if datatype == XSD.dateTimeStamp else "10:00:00", XSD.time)),
        (EX.c, EX.t, _lit("10:00:00", XSD.time)),
    )
    r = profile_literals(g, exact_lexical_forms=True)
    assert r["timezone_consistency"]["consistent"] is True
    assert (
        r["timezone_consistency"]["evaluated_count"] == r["evaluable_literal_count"] - r["invalid_lexical_form_count"]
    )


@pytest.mark.parametrize(
    ("text", "datatype", "zoned"),
    [
        ("24:00:00", XSD.time, False),
        ("2020-02-29T24:00:00-14:00", XSD.dateTime, True),
        ("-12020-01-01T00:00:00.123456789", XSD.dateTime, False),
        ("\n2020-01-01T00:00:00Z ", XSD.dateTime, True),
        ("2020-01-01T00:00:00+00:00", XSD.dateTimeStamp, True),
    ],
)
def test_timezone_of_unusual_valid_forms(text: str, datatype: URIRef, zoned: bool) -> None:
    tz = profile_literals(_g((EX.a, EX.t, _lit(text, datatype))), exact_lexical_forms=True)["timezone_consistency"]
    assert (tz["evaluated_count"], tz["with_timezone"]) == (1, int(zoned))


def test_timezone_datetimestamp_counted() -> None:
    g = _g(
        (EX.a, EX.t, _lit("2020-01-01T00:00:00Z", XSD.dateTimeStamp)),
        (EX.b, EX.t, _lit("2020-01-01T00:00:00+02:00", XSD.dateTimeStamp)),
    )
    tz = profile_literals(g)["timezone_consistency"]
    assert tz["evaluated_count"] == 2 and tz["with_timezone"] == 2


def test_timezone_ill_formed_datetimestamp_excluded() -> None:
    g = _g(
        (EX.a, EX.t, _lit("garbageZ", XSD.dateTimeStamp)),
        (EX.b, EX.t, _lit("2020-01-01T00:00:00", XSD.dateTimeStamp)),
        (EX.c, EX.t, _lit("2020-01-01T00:00:00Z", XSD.dateTimeStamp)),
    )
    tz = profile_literals(g)["timezone_consistency"]
    assert tz["evaluated_count"] == 1  # a dateTimeStamp without a timezone is invalid, and reported as that
    assert tz["with_timezone"] == 1 and tz["without_timezone"] == 0


def test_timezone_by_property() -> None:
    g = _g(
        (EX.a, EX.t1, _lit("2020-01-01T00:00:00Z", XSD.dateTime)),
        (EX.a, EX.t2, _lit("2020-01-01T00:00:00", XSD.dateTime)),
        (EX.a, EX.n, Literal("x")),
    )
    r = profile_literals(g)
    assert r["by_property"][str(EX.t1)]["timezone_consistency"]["consistent"] is True
    assert r["by_property"][str(EX.t2)]["timezone_consistency"]["timezone_rate"] == 0.0
    assert r["by_property"][str(EX.n)]["timezone_consistency"]["consistent"] is None
    assert r["by_property"][str(EX.n)]["timezone_consistency"]["timezone_rate"] is None
    assert r["timezone_consistency"]["consistent"] is False  # graph-level mixes both


# ------------------------------------------------------- normalization_collisions


def test_collisions_case_whitespace_unicode() -> None:
    g = _g(
        (EX.a, EX.p, Literal("Café")),
        (EX.b, EX.p, Literal("Café")),  # decomposed
        (EX.c, EX.p, Literal("CAFÉ")),
        (EX.d, EX.p, Literal("New  York")),
        (EX.e, EX.p, Literal(" new york ")),
        (EX.f, EX.p, Literal("new\tyork")),
        (EX.g, EX.p, Literal("unique")),
        (EX.h, EX.p, Literal("ｆｕｌｌ")),  # fullwidth, NFKC
        (EX.i, EX.p, Literal("full")),
    )
    nc = profile_literals(g)["by_property"][str(EX.p)]["normalization_collisions"]
    assert nc["group_count"] == 3
    assert nc["literal_count_involved"] == 3 + 3 + 2
    by_norm = {s["normalized"]: s["forms"] for s in nc["samples"]}
    assert set(by_norm) == {"café", "new york", "full"}
    assert by_norm["café"] == sorted(["Café", "Café", "CAFÉ"])
    assert by_norm["new york"] == sorted(["New  York", " new york ", "new\tyork"])
    assert all(s["forms"] == sorted(s["forms"]) for s in nc["samples"])
    assert [s["normalized"] for s in nc["samples"]] == sorted(by_norm)


def test_collisions_identical_duplicates_not_collisions() -> None:
    g = _g((EX.a, EX.p, Literal("same")), (EX.b, EX.p, Literal("same")), (EX.c, EX.p, Literal("other")))
    nc = profile_literals(g)["normalization_collisions"]
    assert nc == {"group_count": 0, "literal_count_involved": 0, "samples": []}


def test_collisions_language_tags_group_separately() -> None:
    g = _g(
        (EX.a, EX.p, Literal("Hello", lang="en")),
        (EX.b, EX.p, Literal("hello", lang="en")),
        (EX.c, EX.p, Literal("HELLO", lang="fr")),  # different tag: no collision with en
        (EX.d, EX.p, Literal("hello")),  # plain: separate group
        (EX.e, EX.p, Literal("Bonjour", lang="fr")),
    )
    nc = profile_literals(g)["normalization_collisions"]
    assert nc["group_count"] == 1
    assert nc["literal_count_involved"] == 2
    assert nc["samples"][0]["forms"] == ["Hello", "hello"]


def test_collisions_only_string_like_and_per_property() -> None:
    g = _g(
        (EX.a, EX.p, _lit("1", XSD.integer)),
        (EX.b, EX.p, _lit("01", XSD.integer)),
        (EX.a, EX.p, _lit("A", XSD.date)),
        (EX.b, EX.p, _lit("a", XSD.date)),
        (EX.a, EX.q, Literal("Dup")),
        (EX.a, EX.r, Literal("dup")),
    )
    r = profile_literals(g)
    assert r["by_property"][str(EX.p)]["normalization_collisions"]["group_count"] == 0
    assert r["by_property"][str(EX.q)]["normalization_collisions"]["group_count"] == 0
    assert r["by_property"][str(EX.r)]["normalization_collisions"]["group_count"] == 0
    assert r["normalization_collisions"]["group_count"] == 0  # per-property grouping, summed


def test_collisions_blank_normalization_and_cap() -> None:
    g = Graph()
    g.add((EX.a, EX.p, Literal("")))
    g.add((EX.b, EX.p, Literal("   ")))
    for i in range(25):
        g.add((EX.a, EX.p, Literal(f"Item{i:02d}")))
        g.add((EX.b, EX.p, Literal(f"item{i:02d}")))
    nc = profile_literals(g)["normalization_collisions"]
    assert nc["group_count"] == 26
    assert nc["literal_count_involved"] == 52
    assert len(nc["samples"]) == 20
    norms = [s["normalized"] for s in nc["samples"]]
    assert norms == sorted(norms)
    assert norms[0] == ""


# ----------------------------------------------------- declared_range_conformance


def _onto(*pairs: tuple[URIRef, URIRef]) -> Graph:
    return _g(*[(p, RDFS.range, r) for p, r in pairs])


def test_declared_range_none_without_ontology() -> None:
    g = _g((EX.a, EX.p, Literal("x")))
    r = profile_literals(g)
    assert r["declared_range_conformance"] is None
    assert r["by_property"][str(EX.p)]["declared_range_conformance"] is None


def test_declared_range_conformance_counts() -> None:
    g = _g(
        (EX.a, EX.age, _lit("5", XSD.integer)),
        (EX.b, EX.age, _lit("6", XSD.int)),  # derived from xsd:integer: conforming
        (EX.c, EX.age, Literal("7")),  # plain: omitted
        (EX.d, EX.age, Literal("8", lang="en")),  # tagged: omitted
        (EX.e, EX.age, _lit("abc", XSD.integer)),  # declared datatype, invalid lexical form: ill_formed
        (EX.f, EX.age, _lit("300", XSD.unsignedByte)),  # derived, but out of its own bounds: ill_formed
        (EX.g, EX.age, _lit("9", XSD.decimal)),  # a supertype is not the declared type: other_datatype
        (EX.a, EX.name, Literal("n")),  # plain counts as xsd:string
        (EX.b, EX.name, Literal("n", lang="en")),  # tagged vs xsd:string: other_datatype, not omitted
        (EX.c, EX.name, _lit("1", XSD.integer)),  # other_datatype, not omitted
        (EX.d, EX.name, _lit("t", XSD.token)),  # derived from xsd:string: conforming
        (EX.a, EX.free, Literal("z")),  # no declared range
    )
    onto = _onto((EX.age, XSD.integer), (EX.name, XSD.string))
    r = profile_literals(g, ontology=onto)
    age = r["by_property"][str(EX.age)]["declared_range_conformance"]
    assert age == {
        "declared_range": str(XSD.integer),
        "literal_count": 7,
        "conforming": 2,
        "ill_formed": 2,
        "omitted": 2,
        "other_datatype": 1,
        "nonconforming": 5,
        "conformance_rate": 2 / 7,
        "omission_rate": 2 / 7,
    }
    name = r["by_property"][str(EX.name)]["declared_range_conformance"]
    assert name["declared_range"] == str(XSD.string)
    assert (name["literal_count"], name["conforming"], name["nonconforming"], name["omitted"]) == (4, 2, 2, 0)
    assert (name["ill_formed"], name["other_datatype"]) == (0, 2)
    assert name["conformance_rate"] == 0.5
    assert name["omission_rate"] == 0.0
    assert r["by_property"][str(EX.free)]["declared_range_conformance"] is None
    agg = r["declared_range_conformance"]
    assert agg["properties_evaluated"] == 2
    assert agg["literal_count"] == 11
    assert (agg["conforming"], agg["ill_formed"], agg["omitted"], agg["other_datatype"]) == (4, 2, 2, 3)
    assert agg["nonconforming"] == 7
    assert agg["conformance_rate"] == 4 / 11
    assert agg["omission_rate"] == 2 / 11


def test_declared_range_outcomes_partition_the_literals() -> None:
    g = _g(
        *[
            (EX[f"s{i}"], EX.age, lit)
            for i, lit in enumerate(
                [
                    _lit("1", XSD.integer),
                    _lit("x", XSD.integer),
                    Literal("2"),
                    _lit("3", XSD.double),
                    Literal("4", lang="en"),
                ]
            )
        ]
    )
    for block in (
        profile_literals(g, ontology=_onto((EX.age, XSD.integer)))["declared_range_conformance"],
        profile_literals(g, ontology=_onto((EX.age, XSD.integer)))["by_property"][str(EX.age)][
            "declared_range_conformance"
        ],
    ):
        parts = block["conforming"] + block["ill_formed"] + block["omitted"] + block["other_datatype"]
        assert parts == block["literal_count"] == 5
        assert block["nonconforming"] == block["literal_count"] - block["conforming"]


def test_declared_range_not_evaluated_cases() -> None:
    g = _g(
        (EX.a, EX.multi, Literal("x")),
        (EX.a, EX.cls, Literal("x")),
        (EX.a, EX.lit, Literal("x")),
        (EX.a, EX.none, Literal("x")),
    )
    onto = _onto(
        (EX.multi, XSD.string),
        (EX.multi, XSD.integer),  # two ranges: not exactly one
        (EX.cls, EX.Thing),  # class, not datatype
        (EX.lit, RDFS.Literal),  # not an XSD datatype
    )
    r = profile_literals(g, ontology=onto)
    for p in (EX.multi, EX.cls, EX.lit, EX.none):
        assert r["by_property"][str(p)]["declared_range_conformance"] is None
    agg = r["declared_range_conformance"]
    assert agg["properties_evaluated"] == 0
    assert agg["literal_count"] == 0
    assert agg["conformance_rate"] is None and agg["omission_rate"] is None


def test_declared_range_resources_ignored_and_empty_ontology() -> None:
    g = _g((EX.a, EX.age, EX.b), (EX.a, EX.age, _lit("1", XSD.integer)))
    r = profile_literals(g, ontology=_onto((EX.age, XSD.integer)))
    age = r["by_property"][str(EX.age)]["declared_range_conformance"]
    assert age["literal_count"] == 1 and age["conforming"] == 1
    r2 = profile_literals(g, ontology=Graph())
    assert r2["declared_range_conformance"] is not None
    assert r2["declared_range_conformance"]["properties_evaluated"] == 0
    assert r2["by_property"][str(EX.age)]["declared_range_conformance"] is None
    assert (
        profile_literals(Graph(), ontology=_onto((EX.age, XSD.integer)))["declared_range_conformance"][
            "conformance_rate"
        ]
        is None
    )


def test_declared_range_ill_typed_literal_with_matching_datatype_does_not_conform() -> None:
    g = _g((EX.a, EX.age, _lit("abc", XSD.integer)))
    result = profile_literals(g, ontology=_onto((EX.age, XSD.integer)))
    age = result["by_property"][str(EX.age)]["declared_range_conformance"]
    assert (age["conforming"], age["ill_formed"], age["nonconforming"]) == (0, 1, 1)
    assert result["invalid_lexical_form_count"] == 1  # the same literal, seen by the lexical check


# ----------------------------------------------------------------- global


def test_deterministic_unmutated_json_no_score() -> None:
    g = _g(
        (EX.a, EX.p, _lit("300", XSD.unsignedByte)),
        (EX.a, EX.t, _lit("2020-01-01T00:00:00Z", XSD.dateTime)),
        (EX.a, EX.n, Literal("A")),
        (EX.b, EX.n, Literal("a")),
        (EX.a, RDF.type, EX.C),
    )
    onto = _onto((EX.n, XSD.string))
    before, onto_before = set(g), set(onto)
    r1 = profile_literals(g, ontology=onto)
    r2 = profile_literals(copy.deepcopy(g), ontology=onto)
    assert r1 == r2
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    assert set(g) == before and set(onto) == onto_before
    assert "score" not in r1
    for block in r1["by_property"].values():
        assert "score" not in block
        for key in ("numeric_range", "timezone_consistency", "normalization_collisions", "declared_range_conformance"):
            assert key in block
    assert str(RDF.type) not in r1["by_property"]


def test_ontology_keyword_only() -> None:
    with pytest.raises(TypeError):
        profile_literals(Graph(), Graph())  # type: ignore[misc]
