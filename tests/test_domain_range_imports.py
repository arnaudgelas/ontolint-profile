import copy
import json
from typing import Any

import pytest
from rdflib import RDF, RDFS, XSD, BNode, Graph, Literal, URIRef

from ontolint_profile.domain_range import evaluate_domain_range

from .conftest import EX, graph

KEY = "not_evaluable_unresolved_imports"


def _types(**kw: list[URIRef]) -> dict[Any, frozenset[URIRef]]:
    return {EX[k]: frozenset(v) for k, v in kw.items()}


def _blocks(r: dict[str, Any]) -> list[dict[str, Any]]:
    out = [r["domain"], r["range"]]
    for sides in r["by_property"].values():
        out.extend(sides.values())
    return out


def test_default_is_identical_and_key_is_zero() -> None:
    onto = graph((EX.p, RDFS.domain, EX.A))
    data = graph((EX.a, EX.p, EX.x), (EX.a, EX.q, EX.x))
    types = _types(a=[EX.A])
    default = evaluate_domain_range(onto, data, types)
    explicit = evaluate_domain_range(onto, data, types, imports_unresolved=False)
    assert default["import_caveat"] is None
    assert explicit == default
    for block in _blocks(default):
        assert block[KEY] == 0
    assert default["domain"]["not_applicable"] == 1
    assert default["range"]["not_applicable"] == 2


def test_unresolved_imports_reclassifies_not_applicable() -> None:
    onto = graph((EX.p, RDFS.domain, EX.A))
    data = graph((EX.a, EX.p, EX.x), (EX.a, EX.q, EX.x))
    r = evaluate_domain_range(onto, data, _types(a=[EX.A]), imports_unresolved=True)
    d = r["domain"]
    assert d[KEY] == 1  # q has no domain in the provided ontology
    assert d["not_applicable"] == 0
    assert d["compatible"] == 1
    assert d["applicable"] == 1  # unresolved is not applicable-known
    assert d["compatible_rate"] == 1.0
    assert r["range"][KEY] == 2
    assert r["range"]["not_applicable"] == 0
    assert r["range"]["applicable"] == 0
    assert r["range"]["compatible_rate"] is None
    assert r["range"]["violation_rate"] is None
    assert r["by_property"][str(EX.q)]["domain"][KEY] == 1
    assert r["by_property"][str(EX.q)]["range"][KEY] == 1
    assert r["by_property"][str(EX.p)]["domain"][KEY] == 0
    assert r["by_property"][str(EX.p)]["range"][KEY] == 1


def test_import_caveat_shape() -> None:
    r = evaluate_domain_range(Graph(), Graph(), {}, imports_unresolved=True)
    caveat = r["import_caveat"]
    assert caveat["unresolved_imports"] is True
    assert isinstance(caveat["effect"], str) and caveat["effect"].strip()
    assert set(caveat) == {"unresolved_imports", "effect"}


def test_declared_constraints_unchanged_when_unresolved() -> None:
    onto = graph((EX.p, RDFS.domain, EX.A), (EX.p, RDFS.range, EX.B))
    data = graph((EX.a, EX.p, EX.b), (EX.c, EX.p, EX.d), (EX.e, EX.p, EX.f))
    types = _types(a=[EX.A], b=[EX.B], c=[EX.Z], d=[EX.Z])
    base = evaluate_domain_range(onto, data, types)
    r = evaluate_domain_range(onto, data, types, imports_unresolved=True)
    for side in ("domain", "range"):
        assert r[side] == base[side]
        assert r[side][KEY] == 0
    assert r["violations"] == base["violations"]
    assert r["by_property"] == base["by_property"]
    assert r["domain"]["incompatible"] == 1 and r["domain"]["unknown"] == 1


def test_blank_node_constraint_stays_not_evaluable_not_unresolved() -> None:
    onto = Graph()
    onto.add((EX.p, RDFS.domain, BNode()))
    r = evaluate_domain_range(onto, graph((EX.a, EX.p, EX.x)), _types(a=[EX.A]), imports_unresolved=True)
    d = r["domain"]
    assert d["not_evaluable"] == 1
    assert d[KEY] == 0
    assert d["applicable"] == 1
    assert r["range"][KEY] == 1


def test_literal_object_without_range_is_unresolved() -> None:
    onto = graph((EX.p, RDFS.domain, EX.A))
    data = graph((EX.a, EX.p, Literal("x")), (EX.a, EX.p, Literal(1, datatype=XSD.integer)))
    r = evaluate_domain_range(onto, data, _types(a=[EX.A]), imports_unresolved=True)
    assert r["range"][KEY] == 2
    assert r["range"]["incompatible"] == 0
    assert r["violations"] == []


def test_rdf_type_still_excluded_when_unresolved() -> None:
    data = graph((EX.a, RDF.type, EX.A))
    r = evaluate_domain_range(Graph(), data, {}, imports_unresolved=True)
    assert r["by_property"] == {}
    assert r["domain"][KEY] == 0 and r["range"][KEY] == 0


def test_empty_inputs_rates_none_never_zero() -> None:
    r = evaluate_domain_range(Graph(), Graph(), {}, imports_unresolved=True)
    for side in ("domain", "range"):
        assert r[side][KEY] == 0
        assert r[side]["applicable"] == 0
        assert r[side]["compatible_rate"] is None
        assert r[side]["violation_rate"] is None
        assert r[side]["unknown_rate"] is None
    assert r["by_property"] == {}


def test_all_unresolved_gives_none_rates_not_zero() -> None:
    data = graph((EX.a, EX.p, EX.b), (EX.c, EX.q, EX.d))
    r = evaluate_domain_range(Graph(), data, {}, imports_unresolved=True)
    for side in ("domain", "range"):
        assert r[side][KEY] == 2
        assert r[side]["violation_rate"] is None
        assert r[side]["compatible_rate"] is None


def test_inputs_unmutated_deterministic_json_no_score() -> None:
    onto = graph((EX.p, RDFS.domain, EX.A))
    data = graph((EX.a, EX.p, EX.x), (EX.a, EX.q, EX.x), (EX.b, EX.r, Literal("v")))
    types = _types(a=[EX.A])
    onto_before, data_before, types_before = set(onto), set(data), copy.deepcopy(types)
    r1 = evaluate_domain_range(onto, data, types, imports_unresolved=True)
    r2 = evaluate_domain_range(onto, data, types, imports_unresolved=True)
    assert r1 == r2
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    assert set(onto) == onto_before and set(data) == data_before and types == types_before
    assert "score" not in r1
    for block in _blocks(r1):
        assert "score" not in block
    assert list(r1["by_property"]) == sorted(r1["by_property"])


def test_keyword_only() -> None:
    with pytest.raises(TypeError):
        evaluate_domain_range(Graph(), Graph(), {}, True)  # type: ignore[misc]
