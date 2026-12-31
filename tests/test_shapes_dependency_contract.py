"""What ``shapes.py`` assumes of pyshacl and rdflib (#75).

pyshacl reports whatever it did not run as conforming, and the profiler reconstructs from the shapes graph what that
was. These tests observe the libraries themselves: one that fails after an upgrade means the reconstruction has to be
read again, not that the test should be adjusted to pass.
"""

import tomllib
import warnings
from pathlib import Path
from typing import Any, cast

import pytest
from pyshacl import validate  # pyright: ignore[reportUnknownVariableType]  # pyshacl is partly untyped
from pyshacl.constraints import ALL_CONSTRAINT_PARAMETERS
from pyshacl.errors import ShapeRecursionWarning
from rdflib import RDF, XSD, Graph, URIRef
from rdflib.namespace import SH
from rdflib.plugins.sparql.operators import _CUSTOM_FUNCTIONS  # pyright: ignore[reportPrivateUsage]

from ontolint_profile.shapes import (
    _PARAMETERS,  # pyright: ignore[reportPrivateUsage]
    _called_functions,  # pyright: ignore[reportPrivateUsage]
    _detects_calls,  # pyright: ignore[reportPrivateUsage]
    profile_shapes,
)

ROOT = Path(__file__).resolve().parent.parent

_PREFIXES = """
@prefix ex: <https://example.test/> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
"""
_F = "<urn:f>"


def ttl(body: str) -> Graph:
    return Graph().parse(data=_PREFIXES + body, format="turtle")


def report(shapes: Graph, data: str = "ex:a a ex:C ; ex:p 1 .") -> Graph:
    """pyshacl as ``shapes.py`` runs it."""
    out = cast("Any", validate(ttl(data), shacl_graph=shapes, inference="none", advanced=False, js=False))
    return cast("Graph", out[1])


def results(graph: Graph) -> list[Any]:
    return list(graph.objects(None, SH.result))


@pytest.mark.parametrize(
    "constraint",
    [
        'sh:js [ sh:jsFunctionName "f" ]',
        "sh:rule [ a sh:TripleRule ]",
        "sh:expression false",
        "sh:qualifiedValueShape [ sh:class ex:D ] ; sh:qualifiedMinCount 1",
        "sh:deactivated 'false' ; sh:class ex:D",
    ],
)
def test_pyshacl_still_takes_these_to_conform_without_running_them(constraint: str) -> None:
    assert results(report(ttl(f"ex:S sh:targetClass ex:C ; {constraint} ."))) == []


def test_pyshacl_still_ignores_a_custom_target() -> None:
    target = 'sh:target [ a sh:SPARQLTarget ; sh:select "SELECT ?this WHERE { ?this a <https://example.test/C> }" ]'
    assert results(report(ttl(f"ex:S {target} ; sh:class ex:D ."))) == []


def _component(validators: str) -> str:
    return f"ex:Comp a sh:ConstraintComponent ; sh:parameter [ sh:path ex:flag ] ; {validators} . "


_FAILING_ASK = '[ a sh:SPARQLAskValidator ; sh:ask "ASK { $value a <urn:absent> }" ]'
_PASSING_SELECT = '[ a sh:SPARQLSelectValidator ; sh:select "SELECT $this WHERE { $this a <urn:absent> }" ]'


@pytest.mark.parametrize(
    ("role", "shape"),
    [
        ("sh:nodeValidator", "ex:S sh:targetClass ex:C ; ex:flag 1 ."),
        ("sh:propertyValidator", "ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; ex:flag 1 ] ."),
    ],
)
def test_pyshacl_still_takes_the_validator_of_the_shape_kind_over_the_generic_one(role: str, shape: str) -> None:
    component = _component(f"sh:validator {_FAILING_ASK} ; {role} {_PASSING_SELECT}")
    assert results(report(ttl(component + shape))) == []


def test_pyshacl_still_falls_back_to_the_generic_validator() -> None:
    component = _component(f"sh:validator {_FAILING_ASK}")
    assert len(results(report(ttl(component + "ex:S sh:targetClass ex:C ; ex:flag 1 .")))) == 1


@pytest.mark.parametrize(
    "shapes",
    [
        _component(
            f"sh:validator {_FAILING_ASK}, [ a sh:SPARQLAskValidator ; sh:ask 'ASK {{ $value a <urn:other> }}' ]"
        )
        + "ex:S sh:targetClass ex:C ; ex:flag 1 .",
        _component(f"sh:validator {_FAILING_ASK}") + "ex:S sh:targetClass ex:C ; ex:flag 1, 2 .",
    ],
    ids=["two validators", "two parameter values"],
)
def test_pyshacl_still_takes_only_one_of_several_validators_or_values(shapes: str) -> None:
    assert len(results(report(ttl(shapes)))) == 1


def test_results_still_name_their_shape_component_and_query_by_the_shapes_graph_nodes() -> None:
    # what attributes a result to the query that made it, blank nodes included
    shapes = ttl(
        'ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; sh:sparql [ sh:select "SELECT $this {}" ] ] .'
    )
    found = report(shapes)
    (result,) = results(found)
    assert found.value(result, SH.sourceShape) == next(shapes.objects(None, SH.property))
    assert found.value(result, SH.sourceConstraint) == next(shapes.objects(None, SH.sparql))
    assert found.value(result, SH.sourceConstraintComponent) == SH.SPARQLConstraintComponent
    assert found.value(result, RDF.type) == SH.ValidationResult


def test_pyshacl_still_warns_when_it_backs_out_of_a_recursive_shape_and_takes_the_rest_to_conform() -> None:
    shapes = ttl("ex:S sh:targetNode ex:n0 ; sh:property [ sh:path ex:next ; sh:node ex:S ] ; sh:class ex:C .")
    chain = " ".join(f"ex:n{i} a ex:C ; ex:next ex:n{i + 1} ." for i in range(20))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        found = report(shapes, chain)  # ex:n20 is not an ex:C
    assert any(issubclass(w.category, ShapeRecursionWarning) for w in caught)
    assert results(found) == []


def test_rdflib_registers_the_casts_it_can_call() -> None:
    casts = ("string", "dateTime", "float", "double", "decimal", "integer", "boolean")
    assert {XSD[name] for name in casts} <= set(_CUSTOM_FUNCTIONS)
    assert XSD.date not in _CUSTOM_FUNCTIONS
    assert URIRef("urn:f") not in _CUSTOM_FUNCTIONS


@pytest.mark.parametrize(
    "query",
    [
        f"SELECT * {{ ?s ?p ?o FILTER({_F}(?o)) }}",
        f"SELECT * {{ ?s ?p ?o BIND({_F}(?o) AS ?x) }}",
        f"SELECT ({_F}(?o) AS ?x) {{ ?s ?p ?o }}",
        f"SELECT * {{ ?s ?p ?o FILTER NOT EXISTS {{ FILTER({_F}(?o)) }} }}",
        f"SELECT * {{ {{ SELECT ?s {{ ?s ?p ?o FILTER(1 = {_F}(?o)) }} }} }}",
        f"SELECT ?s {{ ?s ?p ?o }} GROUP BY ?s HAVING ({_F}(SAMPLE(?o)))",
        f"SELECT ?s {{ ?s ?p ?o }} ORDER BY {_F}(?o)",
        f"ASK {{ FILTER(COALESCE({_F}(), true)) }}",
    ],
)
def test_the_parse_finds_a_call_wherever_it_stands(query: str) -> None:
    assert _called_functions(query, {}) == {URIRef("urn:f")}
    assert _detects_calls()


def test_the_parse_takes_neither_text_nor_a_bare_iri_for_a_call() -> None:
    assert _called_functions(f'SELECT * {{ ?s {_F} "{_F}(1)" }} # {_F}(1)', {}) == set()


def test_the_documented_range_is_the_one_the_package_requires() -> None:
    required = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    documented = (ROOT / "docs" / "population-metrics.md").read_text(encoding="utf-8")
    ours = [d for d in required if d.startswith(("pyshacl", "rdflib"))]
    assert len(ours) == 2
    for requirement in ours:
        assert "<" in requirement  # a new minor release of either is not trusted before the tests ran on it
        assert f"`{requirement}`" in documented


def test_pyshacl_checks_the_parameters_the_profiler_takes_for_constraints_and_no_other() -> None:
    # "flags" belongs to sh:pattern, and pyshacl does not list it
    assert {str(p) for p in ALL_CONSTRAINT_PARAMETERS} == {str(p) for p in _PARAMETERS} - {str(SH.flags)}


_DECLARED = """
ex: sh:declare [ sh:prefix "d" ; sh:namespace "https://example.test/" ] .
"""


def _sparql(select: str, prefixes: str = "") -> str:
    constraint = f'[ {prefixes} sh:select "SELECT $this WHERE {{ {select} }}" ]'
    return f"ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; sh:sparql {constraint} ] ."


def test_pyshacl_still_binds_the_declared_prefixes_of_a_query() -> None:
    assert len(results(report(ttl(_DECLARED + _sparql("$this a d:C", "sh:prefixes ex: ;"))))) == 1


def test_a_prefix_that_is_not_declared_is_still_unknown_to_a_query() -> None:
    # neither the prefixes of the shapes file nor sh:declare without sh:prefixes reach it: the profiler parses alike
    with pytest.raises(Exception, match="Unknown namespace prefix"):
        report(ttl(_DECLARED + _sparql("$this a d:C")))


@pytest.mark.parametrize(("path", "found"), [("ex:p", 1), ("ex:absent", 0), ("[ sh:inversePath ex:p ]", 0)])
def test_pyshacl_still_writes_the_path_of_the_shape_into_a_query(path: str, found: int) -> None:
    shapes = _sparql("$this $PATH ?v").replace("sh:path ex:p", f"sh:path {path}")
    assert len(results(report(ttl(shapes)))) == found


def test_a_function_the_shapes_graph_declares_is_still_not_registered() -> None:
    function = """ex:f a sh:SPARQLFunction ; sh:parameter [ sh:path ex:v ] ; sh:returnType ex:T ;
        sh:select "SELECT ?v WHERE { }" . """
    before = set(_CUSTOM_FUNCTIONS)
    assert results(report(ttl(function + _sparql("FILTER(<https://example.test/f>(1))")))) == []
    assert set(_CUSTOM_FUNCTIONS) == before


def test_what_was_and_was_not_evaluated_adds_up_over_every_mechanism() -> None:
    """One target per mechanism: a library change that turns an unrun check into a pass moves these numbers."""
    data = " ".join(f"ex:n{i} a ex:C{i} ; ex:p ex:n{i} ." for i in range(9))
    shapes = f"""
        ex:S0 sh:targetClass ex:C0 ; sh:class ex:C0 .
        ex:S1 sh:targetClass ex:C1 ; sh:class ex:Absent .
        ex:S2 sh:targetClass ex:C2 ; sh:js [ sh:jsFunctionName "f" ] .
        ex:S3 sh:targetClass ex:C3 ; sh:property [ sh:path ex:p ; sh:node ex:S3 ] .
        ex:S4 sh:targetClass ex:C4 ; sh:not [ sh:rule [ a sh:TripleRule ] ] .
        ex:S5 sh:targetClass ex:C5 ; sh:sparql [ sh:select "SELECT $this WHERE {{ FILTER(<urn:f>(1)) }}" ] .
        ex:S6 sh:targetClass ex:C6 ; ex:flag 1, 2 .
        ex:S7 sh:targetClass ex:C7 ; sh:sparql [ sh:select "SELECT $this WHERE {{ $this a <urn:absent> }}" ] .
        ex:S8 sh:targetClass ex:C8 ; sh:js [ sh:jsFunctionName "f" ] ; sh:class ex:Absent .
        {_component(f"sh:validator {_FAILING_ASK}")}
    """
    graph = profile_shapes(ttl(data), ttl(shapes))["graph"]
    counts = {k: graph[k] for k in ("conforming_node_count", "violating_node_count", "unevaluated_node_count")}
    assert counts == {"conforming_node_count": 2, "violating_node_count": 2, "unevaluated_node_count": 5}
    assert graph["target_node_count"] == 4
    assert {c["construct"] for c in graph["skipped_constraints"]} == {
        "js", "recursion", "rule", "sparql_function", "sparql_choice", "negated_unevaluated_shape",
    }  # fmt: skip
