import copy
import json

from rdflib import RDF, RDFS, XSD, BNode, Graph, Literal, URIRef
from rdflib.term import Node

from ontolint_profile.domain_range import evaluate_domain_range

from .conftest import EX, graph


def _types(**kw: list[URIRef]) -> dict[Node, frozenset[URIRef]]:
    return {EX[k]: frozenset(v) for k, v in kw.items()}


def test_compatible_and_incompatible_domain() -> None:
    onto = graph((EX.p, RDFS.domain, EX.A))
    data = graph((EX.a, EX.p, EX.x), (EX.b, EX.p, EX.x))
    r = evaluate_domain_range(onto, data, _types(a=[EX.A], b=[EX.B]))
    d = r["domain"]
    assert (d["compatible"], d["incompatible"], d["unknown"]) == (1, 1, 0)
    assert d["applicable"] == 2
    assert d["violation_rate"] == 0.5
    assert r["violations"] == [{"subject": str(EX.b), "predicate": str(EX.p), "object": str(EX.x), "side": "domain"}]
    assert r["violations_truncated"] is False
    assert r["range"]["not_applicable"] == 2
    assert r["range"]["applicable"] == 0
    assert r["range"]["violation_rate"] is None


def test_untyped_subject_is_unknown_not_invalid() -> None:
    onto = graph((EX.p, RDFS.domain, EX.A))
    r = evaluate_domain_range(onto, graph((EX.a, EX.p, EX.x)), {})
    d = r["domain"]
    assert d["unknown"] == 1 and d["incompatible"] == 0
    assert d["unknown_rate"] == 1.0 and d["violation_rate"] == 0.0
    assert r["violations"] == []


def test_no_constraint_not_applicable_excluded_from_denominator() -> None:
    onto = graph((EX.p, RDFS.domain, EX.A))
    data = graph((EX.a, EX.p, EX.x), (EX.a, EX.q, EX.x))
    r = evaluate_domain_range(onto, data, _types(a=[EX.A]))
    assert r["domain"]["not_applicable"] == 1
    assert r["domain"]["applicable"] == 1
    assert r["domain"]["compatible_rate"] == 1.0
    assert EX.q.__str__() in r["by_property"]


def test_empty_data_rates_none() -> None:
    r = evaluate_domain_range(Graph(), Graph(), {})
    for side in ("domain", "range"):
        assert r[side]["applicable"] == 0
        assert r[side]["compatible_rate"] is None
        assert r[side]["violation_rate"] is None
        assert r[side]["unknown_rate"] is None
    assert r["by_property"] == {} and r["violations"] == []


def test_blank_node_domain_not_evaluable() -> None:
    onto = Graph()
    onto.add((EX.p, RDFS.domain, BNode()))
    r = evaluate_domain_range(onto, graph((EX.a, EX.p, EX.x)), _types(a=[EX.A]))
    assert r["domain"]["not_evaluable"] == 1
    assert r["domain"]["applicable"] == 1
    assert r["domain"]["incompatible"] == 0


def test_datatype_range_hit_and_miss() -> None:
    onto = graph((EX.p, RDFS.range, XSD.integer))
    data = graph(
        (EX.a, EX.p, Literal(1)),
        (EX.a, EX.p, Literal("x")),
        (EX.a, EX.p, EX.res),
    )
    r = evaluate_domain_range(onto, data, {})
    assert r["range"]["compatible"] == 1
    assert r["range"]["incompatible"] == 2
    assert r["range"]["unknown"] == 0


def test_plain_lang_and_rdfs_literal() -> None:
    onto = graph(
        (EX.s, RDFS.range, XSD.string),
        (EX.l, RDFS.range, RDF.langString),
        (EX.any, RDFS.range, RDFS.Literal),
    )
    data = graph(
        (EX.a, EX.s, Literal("plain")),
        (EX.a, EX.s, Literal("hi", lang="en")),
        (EX.a, EX.l, Literal("hi", lang="en")),
        (EX.a, EX.any, Literal(3)),
        (EX.a, EX.any, EX.res),
    )
    r = evaluate_domain_range(onto, data, {})["range"]
    assert r["compatible"] == 3
    assert r["incompatible"] == 2


def test_literal_against_class_range_incompatible_not_unknown() -> None:
    onto = graph((EX.p, RDFS.range, EX.A))
    data = graph((EX.a, EX.p, Literal("x")), (EX.a, EX.p, EX.untyped), (EX.a, EX.p, EX.t))
    r = evaluate_domain_range(onto, data, _types(t=[EX.A]))["range"]
    assert (r["incompatible"], r["unknown"], r["compatible"]) == (1, 1, 1)


def test_conjunction_of_two_domains() -> None:
    onto = graph((EX.p, RDFS.domain, EX.A), (EX.p, RDFS.domain, EX.B))
    data = graph((EX.both, EX.p, EX.x), (EX.one, EX.p, EX.x), (EX.none, EX.p, EX.x))
    types = _types(both=[EX.A, EX.B], one=[EX.A])
    types[EX.none] = frozenset()
    d = evaluate_domain_range(onto, data, types)["domain"]
    assert d["compatible"] == 1
    assert d["incompatible"] == 2


def test_rdf_type_triples_excluded() -> None:
    onto = graph((RDF.type, RDFS.domain, EX.A), (RDF.type, RDFS.range, EX.B))
    r = evaluate_domain_range(onto, graph((EX.a, RDF.type, EX.C)), {})
    assert r["domain"]["applicable"] == 0
    assert r["range"]["not_applicable"] == 0
    assert r["by_property"] == {}


def test_by_property_and_truncation() -> None:
    onto = graph((EX.p, RDFS.domain, EX.A))
    data = Graph()
    for i in range(150):
        data.add((EX[f"s{i:03d}"], EX.p, EX.x))
    r = evaluate_domain_range(onto, data, {EX[f"s{i:03d}"]: frozenset() for i in range(150)})
    assert r["by_property"][str(EX.p)]["domain"]["incompatible"] == 150
    assert len(r["violations"]) == 100
    assert r["violations_truncated"] is True
    subjects = [v["subject"] for v in r["violations"]]
    assert subjects == sorted(subjects)


def test_deterministic_json_and_inputs_unmutated() -> None:
    onto = graph((EX.p, RDFS.domain, EX.A), (EX.p, RDFS.range, EX.B))
    data = graph((EX.a, EX.p, EX.b), (EX.c, EX.p, Literal("v")))
    types = _types(a=[EX.A], b=[EX.C])
    onto_before, data_before = set(onto), set(data)
    types_before = copy.copy(types)
    r1 = evaluate_domain_range(onto, data, types)
    r2 = evaluate_domain_range(onto, data, types)
    assert json.dumps(r1, sort_keys=False) == json.dumps(r2, sort_keys=False)
    assert set(onto) == onto_before and set(data) == data_before
    assert types == types_before
