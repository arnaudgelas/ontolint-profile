import copy
import json
import subprocess
import sys
import textwrap
from typing import Any

import pytest
from rdflib import Graph

from ontolint_profile.shapes import profile_shapes

_PREFIXES = """
@prefix ex: <https://example.test/> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
"""
SHAPES_NS = "https://example.test/"


def ttl(body: str) -> Graph:
    g = Graph()
    g.parse(data=_PREFIXES + textwrap.dedent(body), format="turtle")
    return g


def _failed_validation(*_args: object, **_kwargs: object) -> tuple[bool, str, str]:
    """``pyshacl.validate`` as it answers when validation itself fails."""
    return False, "failure", "text"


_PERSON_SHAPE = """
ex:PersonShape a sh:NodeShape ;
    sh:targetClass ex:Person ;
    sh:property [ sh:path ex:name ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:string ] .
"""


def test_conforming() -> None:
    data = ttl('ex:a a ex:Person ; ex:name "A" . ex:b a ex:Person ; ex:name "B" .')
    r = profile_shapes(data, ttl(_PERSON_SHAPE))
    s = r["shapes"][SHAPES_NS + "PersonShape"]
    assert s["target_node_count"] == 2
    assert s["conforming_node_count"] == 2
    assert s["violation_result_count"] == 0
    assert s["violation_rate"] == 0.0
    assert s["status"] == "observed_valid"
    g = r["graph"]
    assert g["shape_count"] >= 1
    assert g["violation_rate"] == 0.0
    assert r["violations"] == []
    assert r["violations_truncated"] is False
    assert "score" not in r["graph"]
    assert "quality" not in r["graph"]


def test_violations_min_datatype_max() -> None:
    data = ttl(
        """
        ex:a a ex:Person .
        ex:b a ex:Person ; ex:name 42 .
        ex:c a ex:Person ; ex:name "x", "y" .
        ex:d a ex:Person ; ex:name "ok" .
        """
    )
    r = profile_shapes(data, ttl(_PERSON_SHAPE))
    g = r["graph"]
    assert g["target_node_count"] == 4
    assert g["violation_result_count"] == 3
    assert g["conforming_node_count"] == 1
    assert g["violation_rate"] == 0.75
    assert g["missing_property_count"] == 1
    assert g["invalid_value_count"] == 1
    assert g["excess_value_count"] == 1
    assert g["severity_distribution"] == {"Info": 0, "Violation": 3, "Warning": 0}
    comps = g["constraint_component_distribution"]
    assert comps["MinCountConstraintComponent"] == 1
    assert comps["DatatypeConstraintComponent"] == 1
    assert comps["MaxCountConstraintComponent"] == 1
    s = r["shapes"][SHAPES_NS + "PersonShape"]
    assert s["status"] == "observed_invalid"
    assert s["violating_node_count"] == 3
    assert s["conforming_node_count"] == 1
    assert [v["focus_node"] for v in r["violations"]] == [SHAPES_NS + "a", SHAPES_NS + "b", SHAPES_NS + "c"]
    assert {v["component"] for v in r["violations"]} == {
        "MinCountConstraintComponent",
        "DatatypeConstraintComponent",
        "MaxCountConstraintComponent",
    }
    assert all(v["path"] == SHAPES_NS + "name" for v in r["violations"])


def test_zero_target_shape_is_not_observed() -> None:
    shapes = ttl(
        _PERSON_SHAPE
        + """
        ex:CarShape a sh:NodeShape ; sh:targetClass ex:Car ;
            sh:property [ sh:path ex:wheels ; sh:minCount 1 ] .
        """
    )
    data = ttl('ex:a a ex:Person ; ex:name "A" .')
    r = profile_shapes(data, shapes)
    car = r["shapes"][SHAPES_NS + "CarShape"]
    assert car["status"] == "not_observed"
    assert car["target_node_count"] == 0
    assert car["violation_rate"] is None
    g = r["graph"]
    assert SHAPES_NS + "CarShape" in g["shapes_without_targets"]
    assert g["shapes_with_targets"] < g["shape_count"]
    assert g["shape_coverage_rate"] is not None
    assert g["shape_coverage_rate"] < 1.0
    assert g["shapes_without_targets"] == sorted(g["shapes_without_targets"])


def test_target_class_includes_subclass_instances() -> None:
    data = ttl("ex:a a ex:Student . ex:b a ex:Person ; ex:name 'B' .")
    ontology = ttl("ex:Student rdfs:subClassOf ex:Person .")
    r = profile_shapes(data, ttl(_PERSON_SHAPE), ontology=ontology)
    s = r["shapes"][SHAPES_NS + "PersonShape"]
    assert s["target_node_count"] == 2
    assert s["violating_node_count"] == 1
    # subclass declared in data itself
    data2 = ttl("ex:a a ex:Student . ex:Student rdfs:subClassOf ex:Person .")
    r2 = profile_shapes(data2, ttl(_PERSON_SHAPE))
    assert r2["shapes"][SHAPES_NS + "PersonShape"]["target_node_count"] == 1


def test_implicit_class_target_and_other_targets() -> None:
    shapes = ttl(
        """
        ex:Person a sh:NodeShape, rdfs:Class ; sh:property [ sh:path ex:name ; sh:minCount 1 ] .
        ex:NodeS a sh:NodeShape ; sh:targetNode ex:z ; sh:property [ sh:path ex:name ; sh:minCount 1 ] .
        ex:SubjS a sh:NodeShape ; sh:targetSubjectsOf ex:knows ; sh:closed false .
        ex:ObjS a sh:NodeShape ; sh:targetObjectsOf ex:knows ; sh:closed false .
        """
    )
    data = ttl("ex:a a ex:Person . ex:z ex:q 1 . ex:a ex:knows ex:b, ex:z .")
    r = profile_shapes(data, shapes)
    sh = r["shapes"]
    assert sh[SHAPES_NS + "Person"]["target_node_count"] == 1
    assert sh[SHAPES_NS + "NodeS"]["target_node_count"] == 1
    assert sh[SHAPES_NS + "SubjS"]["target_node_count"] == 1
    assert sh[SHAPES_NS + "ObjS"]["target_node_count"] == 2
    assert sh[SHAPES_NS + "NodeS"]["status"] == "observed_invalid"


def test_warning_severity() -> None:
    shapes = ttl(
        """
        ex:S a sh:NodeShape ; sh:targetClass ex:Person ;
            sh:property [ sh:path ex:name ; sh:minCount 1 ; sh:severity sh:Warning ] .
        """
    )
    r = profile_shapes(ttl("ex:a a ex:Person ."), shapes)
    s = r["shapes"][SHAPES_NS + "S"]
    assert s["severity_distribution"] == {"Info": 0, "Violation": 0, "Warning": 1}
    assert s["status"] == "observed_invalid"
    assert r["violations"][0]["severity"] == "Warning"
    assert r["graph"]["severity_distribution"]["Warning"] == 1


def test_empty_shapes() -> None:
    r = profile_shapes(ttl("ex:a a ex:Person ."), Graph())
    g = r["graph"]
    assert g["shape_count"] == 0
    assert g["shape_coverage_rate"] is None
    assert g["violation_rate"] is None
    assert g["target_node_count"] == 0
    assert g["violation_result_count"] == 0
    assert r["shapes"] == {}
    assert r["violations"] == []


def test_empty_data() -> None:
    r = profile_shapes(Graph(), ttl(_PERSON_SHAPE))
    assert r["shapes"][SHAPES_NS + "PersonShape"]["status"] == "not_observed"
    assert r["graph"]["violation_rate"] is None
    assert r["graph"]["shapes_with_targets"] == 0
    assert r["graph"]["shape_coverage_rate"] == 0.0


def test_blank_node_property_shapes() -> None:
    data = ttl("ex:a a ex:Person .")
    r = profile_shapes(data, ttl(_PERSON_SHAPE))
    bn = [k for k in r["shapes"] if k.startswith("_:")]
    assert len(bn) == 1
    p = r["shapes"][bn[0]]
    assert p["target_node_count"] == 1
    assert p["violation_result_count"] == 1
    assert p["status"] == "observed_invalid"
    assert r["violations"][0]["shape"] == bn[0]
    # same label on re-parse (fresh blank node ids)
    r2 = profile_shapes(data, ttl(_PERSON_SHAPE))
    assert [k for k in r2["shapes"] if k.startswith("_:")] == bn


def test_a_sparql_constraint_is_evaluated() -> None:
    shapes = ttl(
        """
        ex:S a sh:NodeShape ; sh:targetClass ex:Person ;
            sh:sparql [ sh:select "SELECT $this WHERE { $this a ?t }" ] .
        """
    )
    r = profile_shapes(ttl("ex:a a ex:Person ."), shapes)
    e = r["shapes"][SHAPES_NS + "S"]
    assert (e["status"], e["violation_result_count"], e["violating_node_count"]) == ("observed_invalid", 1, 1)
    assert r["graph"]["unevaluable_shapes"] == []
    assert r["graph"]["skipped_constraints"] == []


def test_malformed_shapes_no_exception() -> None:
    shapes = ttl(
        """
        ex:S a sh:NodeShape ; sh:targetClass ex:Person ;
            sh:property [ sh:minCount "many" ] .
        """
    )
    r = profile_shapes(ttl("ex:a a ex:Person ."), shapes)
    json.dumps(r)
    assert r["error"].startswith("shacl_validation_failed")
    assert {v["status"] for v in r["shapes"].values()} == {"not_evaluable"}
    for metrics in [r["graph"], *r["shapes"].values()]:
        for key in (
            "violation_rate",
            "violation_result_count",
            "conforming_node_count",
            "violating_node_count",
            "severity_distribution",
            "missing_property_node_count",
            "invalid_value_node_count",
            "excess_value_node_count",
        ):
            assert metrics[key] is None, key
    for key in (
        "constraint_component_distribution",
        "missing_property_count",
        "invalid_value_count",
        "excess_value_count",
    ):
        assert r["graph"][key] is None, key
    assert "n" + "0" * 16 not in r["error"]


def test_determinism_json_and_no_mutation() -> None:
    data = ttl('ex:a a ex:Person . ex:b a ex:Person ; ex:name "x", "y" .')
    shapes = ttl(_PERSON_SHAPE)
    ontology = ttl("ex:Student rdfs:subClassOf ex:Person .")
    before = [set(g) for g in (data, shapes, ontology)]
    r1 = profile_shapes(data, shapes, ontology=ontology)
    r2 = profile_shapes(copy.deepcopy(data), copy.deepcopy(shapes), ontology=ontology)
    assert [set(g) for g in (data, shapes, ontology)] == before
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    assert json.dumps(r1) == json.dumps(r2)


def test_violation_sample_truncated() -> None:
    lines = "\n".join(f"ex:n{i:03d} a ex:Person ." for i in range(120))
    r: dict[str, Any] = profile_shapes(ttl(lines), ttl(_PERSON_SHAPE))
    assert r["graph"]["violation_result_count"] == 120
    assert len(r["violations"]) == 100
    assert r["violations_truncated"] is True


def test_stderr_clean() -> None:
    code = textwrap.dedent(
        f"""
        from rdflib import Graph
        from ontolint_profile.shapes import profile_shapes
        pre = {_PREFIXES!r}
        bad_ttl = 'ex:S a sh:NodeShape ; sh:targetClass ex:P ; sh:property [ sh:minCount "many" ] .'
        bad = Graph().parse(data=pre + bad_ttl, format="turtle")
        ok = Graph().parse(data=pre + 'ex:a a ex:P .', format="turtle")
        profile_shapes(ok, bad)
        profile_shapes(ok, ok)
        """
    )
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)  # noqa: S603
    assert p.returncode == 0, p.stderr
    assert p.stderr == ""


def test_a_failed_validation_keeps_the_zeros_of_a_shape_that_was_never_to_be_checked() -> None:
    shapes = (
        'ex:S sh:targetClass ex:Person ; sh:property [ sh:path ex:p ; sh:minCount "x" ] .\n'
        "ex:Off sh:targetClass ex:Person ; sh:deactivated true ; sh:class ex:Company ."
    )
    r = profile_shapes(ttl("ex:a a ex:Person ."), ttl(shapes))
    assert r["error"].startswith("shacl_validation_failed")
    assert r["shapes"][SHAPES_NS + "Off"] == {
        "kind": "node",
        "nested": False,
        "deactivated": True,
        "target_node_count": 1,
        "conforming_node_count": None,
        "violation_result_count": 0,
        "violating_node_count": None,
        "violation_rate": None,
        "severity_distribution": {"Info": 0, "Violation": 0, "Warning": 0},
        "status": "excluded_by_scope",
        "missing_property_node_count": 0,
        "missing_property_rate": None,
        "invalid_value_node_count": 0,
        "invalid_value_rate": None,
        "excess_value_node_count": 0,
        "excess_value_rate": None,
    }


# Every key read from the validation report. The two tests below also list every key that stays, so a new field
# has to be put on one side or the other.
_BUCKET_KEYS = {
    f"{b}_{s}" for b in ("missing_property", "invalid_value", "excess_value") for s in ("node_count", "rate")
}
_ENTRY_UNKNOWN = _BUCKET_KEYS | {
    "conforming_node_count",
    "violation_result_count",
    "violating_node_count",
    "violation_rate",
    "severity_distribution",
}
_GRAPH_UNKNOWN = _ENTRY_UNKNOWN | {
    "constraint_component_distribution",
    "missing_property_count",
    "invalid_value_count",
    "excess_value_count",
    "unevaluated_node_count",
    "unevaluated_by_construct",
}


@pytest.mark.parametrize("no_report_graph", [False, True], ids=["raises", "no_report_graph"])
def test_after_a_failed_validation_nothing_claims_knowledge_of_the_report(
    monkeypatch: pytest.MonkeyPatch, *, no_report_graph: bool
) -> None:
    if no_report_graph:
        monkeypatch.setattr("ontolint_profile.shapes.validate", _failed_validation)
    constraint = "sh:minCount 1" if no_report_graph else 'sh:minCount "x"'
    shapes = f"ex:S sh:targetClass ex:Person ; sh:property [ sh:path ex:p ; {constraint} ] ."
    r = profile_shapes(ttl("ex:a a ex:Person ."), ttl(shapes))

    assert set(r) == {"error", "shapes", "graph", "violations", "violations_truncated"}
    assert r["violations"] is None
    assert r["violations_truncated"] is None

    graph = r["graph"]
    assert {k for k, v in graph.items() if v is None} == _GRAPH_UNKNOWN
    assert set(graph) - _GRAPH_UNKNOWN == {
        "shape_count",
        "node_shape_count",
        "property_shape_count",
        "shapes_with_targets",
        "shape_coverage_rate",
        "target_node_count",
        "shapes_without_targets",
        "shapes_with_unknown_targets",
        "nested_shapes",
        "excluded_shapes",
        "unevaluable_shapes",
        "skipped_constraints",
        "shapes_with_unapplied_rules",
    }
    for entry in r["shapes"].values():
        assert {k for k, v in entry.items() if v is None} == _ENTRY_UNKNOWN
        assert set(entry) - _ENTRY_UNKNOWN == {"kind", "nested", "deactivated", "target_node_count", "status"}
        assert (entry["status"], entry["target_node_count"]) == ("not_evaluable", 1)
    assert sorted(graph["unevaluable_shapes"]) == sorted(r["shapes"])


def test_a_validation_that_returns_no_report_graph_has_null_findings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ontolint_profile.shapes.validate", _failed_validation)
    r = profile_shapes(ttl("ex:a a ex:Person ."), ttl("ex:S sh:targetClass ex:Person ; sh:class ex:Company ."))
    assert r["error"] == "shacl_validation_failed: no report graph"
    assert r["graph"]["violation_result_count"] is None
    assert r["shapes"][SHAPES_NS + "S"]["severity_distribution"] is None
