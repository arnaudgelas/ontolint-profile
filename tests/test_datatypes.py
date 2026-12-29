import json
from typing import Any, cast

from rdflib import RDF, XSD, Graph, Literal, Namespace, URIRef

from ontolint_profile.datatypes import profile_literals

EX = Namespace("https://example.test/")
RDF_LANGSTRING = str(RDF.langString)


def test_empty_graph() -> None:
    result = profile_literals(Graph())
    assert result["literal_count"] == 0
    assert result["invalid_lexical_form_count"] == 0
    assert result["invalid_lexical_form_rate"] is None
    assert result["language_coverage_rate"] is None
    assert result["empty_string_rate"] is None
    assert result["datatype_distribution"] == {}
    assert result["by_property"] == {}
    assert result["literal_length"]["count"] == 0


def test_ill_typed_integer_is_invalid() -> None:
    g = Graph()
    g.add((EX.a, EX.age, Literal("abc", datatype=XSD.integer)))
    g.add((EX.a, EX.n, Literal(3)))
    r = profile_literals(g)
    assert r["invalid_lexical_form_count"] == 1
    assert r["evaluable_literal_count"] == 2
    assert r["invalid_lexical_form_rate"] == 0.5
    assert r["invalid_lexical_form_samples"] == [
        {"subject": str(EX.a), "property": str(EX.age), "lexical": "abc", "datatype": str(XSD.integer)}
    ]
    assert r["by_property"][str(EX.age)]["invalid_lexical_form_count"] == 1
    assert r["by_property"][str(EX.n)]["invalid_lexical_form_count"] == 0


def test_unknown_datatype_is_unevaluable_not_invalid() -> None:
    g = Graph()
    g.add((EX.a, EX.p, Literal("whatever", datatype=EX.custom)))
    r = profile_literals(g)
    assert r["unevaluable_datatype_count"] == 1
    assert r["invalid_lexical_form_count"] == 0
    assert r["evaluable_literal_count"] == 0
    assert r["invalid_lexical_form_rate"] is None


def test_language_tags() -> None:
    g = Graph()
    g.add((EX.a, EX.p, Literal("hi", lang="en")))
    g.add((EX.a, EX.p, Literal("salut", lang="fr-CA")))
    g.add((EX.a, EX.p, Literal("bad", lang="en")))  # same tag, valid
    g.add((EX.a, EX.p, Literal("plain")))
    g.add((EX.a, EX.q, Literal(5)))
    r = profile_literals(g)
    assert r["language_tagged_count"] == 3
    assert r["language_tag_invalid_count"] == 0
    assert r["string_like_count"] == 4
    assert r["language_coverage_rate"] == 0.75
    assert r["datatype_distribution"][RDF_LANGSTRING] == 3
    assert r["datatype_distribution"][str(XSD.string)] == 1


def test_bad_language_tag_shape() -> None:
    g = Graph()
    # rdflib validates tags at construction; bypass to model bad input
    lit = Literal("x", lang="en")
    object.__setattr__(lit, "_language", "not a tag!")
    g.add((EX.a, EX.p, lit))
    g.add((EX.a, EX.p, Literal("y", lang="EN-us")))
    r = profile_literals(g)
    assert r["language_tag_invalid_count"] == 1


def test_empty_and_whitespace() -> None:
    g = Graph()
    g.add((EX.a, EX.p, Literal("")))
    g.add((EX.a, EX.p, Literal("   ")))
    g.add((EX.a, EX.p, Literal("ok")))
    g.add((EX.a, EX.p, Literal(7)))
    r = profile_literals(g)
    assert r["empty_string_count"] == 1
    assert r["whitespace_only_count"] == 1
    assert r["string_like_count"] == 3
    assert r["empty_string_rate"] == 1 / 3
    assert r["whitespace_only_rate"] == 1 / 3
    assert r["literal_length"]["count"] == 3
    assert r["literal_length"]["max"] == 3


def test_mixed_datatypes_on_one_property() -> None:
    g = Graph()
    g.add((EX.a, EX.p, Literal(1)))
    g.add((EX.a, EX.p, Literal("1")))
    g.add((EX.a, EX.q, Literal(2)))
    g.add((EX.b, EX.q, Literal(3)))
    r = profile_literals(g)
    assert r["datatype_mixing"][str(EX.p)] == {
        "mixed_datatypes": True,
        "datatypes": [str(XSD.integer), str(XSD.string)],
    }
    assert r["datatype_mixing"][str(EX.q)] == {"mixed_datatypes": False, "datatypes": None}
    assert r["by_property"][str(EX.p)]["literal_count"] == 2


def test_rdf_type_excluded_from_by_property_and_object_iris_ignored() -> None:
    g = Graph()
    g.add((EX.a, RDF.type, EX.C))
    g.add((EX.a, EX.link, URIRef("https://example.test/b")))
    g.add((EX.a, RDF.type, Literal("odd")))
    r = profile_literals(g)
    assert str(RDF.type) not in r["by_property"]
    assert r["by_property"] == {}
    assert r["literal_count"] == 0


def test_samples_capped_and_sorted() -> None:
    g = Graph()
    for i in range(30):
        g.add((EX[f"s{i:02d}"], EX.p, Literal("x", datatype=XSD.integer)))
    r = profile_literals(g)
    assert r["invalid_lexical_form_count"] == 30
    samples = r["invalid_lexical_form_samples"]
    assert len(samples) == 20
    assert samples == sorted(samples, key=lambda s: (s["property"], s["subject"], s["lexical"], s["datatype"]))


def test_deterministic_json_and_unmutated() -> None:
    g = Graph()
    g.add((EX.a, EX.p, Literal("abc", datatype=XSD.integer)))
    g.add((EX.a, EX.q, Literal("hi", lang="en")))
    before = set(g)
    r1 = profile_literals(g)
    r2 = profile_literals(g)
    assert set(g) == before
    assert json.dumps(r1, sort_keys=False) == json.dumps(r2, sort_keys=False)
    assert list(r1["by_property"]) == sorted(r1["by_property"])


def test_no_score_key() -> None:
    g = Graph()
    g.add((EX.a, EX.p, Literal("x")))
    r = profile_literals(g)

    def keys(o: object) -> list[str]:
        if isinstance(o, dict):
            table = cast("dict[Any, Any]", o)
            return [str(k) for k in table] + [k for v in table.values() for k in keys(v)]
        if isinstance(o, list):
            return [k for v in cast("list[Any]", o) for k in keys(v)]
        return []

    assert not [k for k in keys(r) if "score" in k.lower()]
