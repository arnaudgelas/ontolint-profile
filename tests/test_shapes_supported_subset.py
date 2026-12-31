"""Which SHACL constructs give a verdict, and that every other one says so (#205, #203)."""

import re
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from pyshacl import validate  # pyright: ignore[reportUnknownVariableType]  # pyshacl is partly untyped
from pyshacl.helper.sparql_query_helper import SPARQLQueryHelper
from rdflib import Graph, Literal
from rdflib.namespace import RDF, SH

from ontolint_profile._pyshacl_values import every_value_counts
from ontolint_profile.shapes import (
    _OTHER_TERMS,  # pyright: ignore[reportPrivateUsage]
    _PARAMETERS,  # pyright: ignore[reportPrivateUsage]
    profile_shapes,
)

_PREFIXES = "@prefix ex: <https://example.test/> . @prefix sh: <http://www.w3.org/ns/shacl#> .\n"
_DATA = "ex:a a ex:C ; ex:p 1 ."
_CATALOG = Path(__file__).resolve().parent.parent / "docs" / "metric-catalog.md"


def ttl(body: str) -> Graph:
    return Graph().parse(data=_PREFIXES + body, format="turtle")


def run(shapes: str, data: str = _DATA) -> dict[str, Any]:
    return profile_shapes(ttl(data), ttl(shapes))


def nodes(report: dict[str, Any]) -> tuple[int | None, int | None, int | None]:
    """(conforming, violating, unevaluated)"""
    g = report["graph"]
    return g["conforming_node_count"], g["violating_node_count"], g["unevaluated_node_count"]


def skipped(report: dict[str, Any]) -> set[tuple[str, str | None]]:
    return {(c["construct"], c.get("parameter")) for c in report["graph"]["skipped_constraints"]}


@pytest.mark.parametrize(
    ("constraint", "name"),
    [
        ("sh:property [ sh:path ex:q ; sh:minCout 1 ]", "minCout"),
        ("sh:memberShape [ sh:class ex:D ]", "memberShape"),
        ("sh:property [ sh:path ex:p ; sh:singleLine true ]", "singleLine"),
        ("sh:targetWhere [ sh:class ex:D ]", "targetWhere"),
    ],
)
def test_an_unknown_shacl_parameter_is_not_a_pass(constraint: str, name: str) -> None:
    report = run(f"ex:S sh:targetClass ex:C ; {constraint} .")
    assert nodes(report) == (0, 0, 1)
    assert skipped(report) == {("unknown_parameter", name)}
    assert report["shapes"]["https://example.test/S"]["status"] == "not_evaluable"


def test_every_unknown_parameter_of_a_shape_is_named() -> None:
    report = run("ex:S sh:targetClass ex:C ; sh:classs ex:D ; sh:memberShape [ sh:class ex:D ] .")
    listed = [c["parameter"] for c in report["graph"]["skipped_constraints"]]
    assert listed == ["classs", "memberShape"]


def test_a_finding_beside_an_unknown_parameter_still_counts() -> None:
    report = run("ex:S sh:targetClass ex:C ; sh:minCout 1 ; sh:class ex:D .")
    assert nodes(report) == (0, 1, 0)


def test_negating_an_unknown_parameter_makes_up_no_violation() -> None:
    report = run("ex:S sh:targetClass ex:C ; sh:not [ a sh:NodeShape ; sh:clas ex:C ] .")
    assert nodes(report) == (0, 0, 1)
    assert skipped(report) == {("unknown_parameter", "clas"), ("negated_unevaluated_shape", None)}


def test_values_are_not_computed_and_a_finding_on_the_asserted_ones_stays() -> None:
    rule = "sh:property [ sh:path ex:z ; sh:values [ sh:path ex:p ] ; sh:minCount"
    assert nodes(run(f"ex:S sh:targetClass ex:C ; {rule} 0 ] .")) == (0, 0, 1)
    failing = run(f"ex:S sh:targetClass ex:C ; {rule} 1 ] .")
    assert nodes(failing) == (0, 1, 0)
    assert skipped(failing) == {("values", None)}


@pytest.mark.parametrize(
    "shapes",
    [
        """ex:S sh:targetClass ex:C ; sh:severity sh:Info ; sh:message "m" ; sh:deactivated false ;
            sh:property [ sh:path ex:p ; sh:name "n" ; sh:description "d" ; sh:order 1 ; sh:group ex:G ;
                sh:defaultValue 1 ; sh:minCount 1 ; ex:note "ours" ] .""",
        # a component may declare a parameter in the SHACL namespace, and its parameter nodes read as shapes (#185)
        """ex:K a sh:ConstraintComponent ; sh:labelTemplate "l" ;
            sh:parameter [ sh:path sh:own ; sh:optional false ; sh:name "n" ] ;
            sh:validator [ a sh:SPARQLAskValidator ; sh:ask "ASK { FILTER($value = $own) }" ] .
        ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; sh:own 1 ] .""",
        "ex:S sh:targetClass ex:C ; sh:sparql [ sh:select 'SELECT $this WHERE { $this a <urn:no> }' ] .",
    ],
    ids=["annotations", "declared parameter", "sparql"],
)
def test_known_terms_withhold_nothing(shapes: str) -> None:
    report = run(shapes)
    assert nodes(report) == (1, 0, 0)
    assert skipped(report) == set()


def test_a_deactivated_shape_is_not_listed_for_an_unknown_parameter() -> None:
    assert skipped(run("ex:S sh:targetClass ex:C ; sh:deactivated true ; sh:minCout 1 .")) == set()


def test_every_shacl_term_rdflib_knows_is_classified() -> None:
    known = {str(p).removeprefix(str(SH)) for p in _PARAMETERS} | _OTHER_TERMS
    properties = {name for name in SH.__annotations__ if name[0].islower()} - {"this"}
    assert properties <= known


_NAMED = "ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; sh:minCount 1 ] ."


def test_a_requested_entailment_fails_the_validation() -> None:
    regimes = "<http://www.w3.org/ns/entailment/RDFS>, <http://www.w3.org/ns/entailment/OWL-Direct>"
    report = run(f"<urn:g> sh:entailment {regimes} . {_NAMED}")
    assert report["error"].startswith(
        "shacl_validation_failed: sh:entailment <http://www.w3.org/ns/entailment/OWL-Direct>, "
        "<http://www.w3.org/ns/entailment/RDFS> is not supported"
    )
    assert nodes(report) == (None, None, None)
    assert report["violations"] is None
    assert report["shapes"]["https://example.test/S"]["status"] == "not_evaluable"


def test_a_requested_entailment_fails_without_any_shape_and_reads_the_same_each_time() -> None:
    reports = [run("<urn:g> sh:entailment [] .") for _ in range(2)]
    assert nodes(reports[0]) == (None, None, None)
    assert "sh:entailment a blank node is not supported" in reports[0]["error"]
    assert reports[0] == reports[1]


@pytest.mark.parametrize("target", ["sh:targetClas ex:C", "sh:targetWhere [ sh:class ex:C ]"])
def test_a_shape_reached_only_from_an_unknown_target_is_not_evaluable(target: str) -> None:
    report = run(f"ex:S a sh:NodeShape ; {target} ; sh:property ex:P . ex:P sh:path ex:p ; sh:minCount 1 .")
    assert report["shapes"]["https://example.test/P"]["status"] == "not_evaluable"


def test_simple_entailment_asks_for_nothing_more() -> None:
    report = run(f"<urn:g> sh:entailment <http://www.w3.org/ns/entailment/Simple> . {_NAMED}")
    assert "error" not in report
    assert nodes(report) == (1, 0, 0)


def test_a_shape_that_checks_entailment_statements_does_not_ask_for_one() -> None:
    # as SHACL for SHACL does
    report = run(f"ex:E sh:targetObjectsOf sh:entailment ; sh:nodeKind sh:IRI . {_NAMED}")
    assert "error" not in report


def _at_most(validator: str) -> str:
    return f"""ex:K a sh:ConstraintComponent ; sh:parameter [ sh:path ex:max ] ; sh:validator [ {validator} ] .
        ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; ex:max 5 ] ."""


_ASK = 'a sh:SPARQLAskValidator ; sh:ask "ASK { FILTER(!($value > $max)) }"'
_ASK_NOT_BELOW = 'a sh:SPARQLAskValidator ; sh:ask "ASK { FILTER NOT EXISTS { FILTER($value < $max) } }"'
_SAME_AS = 'a sh:SPARQLAskValidator ; sh:ask "ASK { FILTER(sameTerm($value, $max)) }"'


@pytest.mark.parametrize(("validator", "valid"), [(_ASK, True), (_ASK_NOT_BELOW, False)])
@pytest.mark.parametrize("value", ["0", "3"])
def test_zero_is_checked_like_any_other_value(validator: str, valid: bool, value: str) -> None:
    assert nodes(run(_at_most(validator), f"ex:a a ex:C ; ex:p {value} .")) == ((1, 0, 0) if valid else (0, 1, 0))


@pytest.mark.parametrize("value", ["0", "false", '""', "0.0"])
def test_a_falsy_value_is_bound(value: str) -> None:
    shapes = _at_most(_SAME_AS).replace("ex:max 5", f"ex:max {value}")
    assert nodes(run(shapes, f"ex:a a ex:C ; ex:p {value} .")) == (1, 0, 0)


def _select(role: str, text: str) -> str:
    return (
        "ex:K a sh:ConstraintComponent ; sh:parameter [ sh:path ex:max ] ; "
        f'sh:{role} [ a sh:SPARQLSelectValidator ; sh:select "{text}" ] . '
    )


_BELOW = _select("nodeValidator", "SELECT $this WHERE { FILTER($this < $max) }")


@pytest.mark.parametrize("value", ["0", "0.0", "3"])
def test_a_select_validator_reports_a_focus_node_whatever_it_is(value: str) -> None:
    assert nodes(run(f"{_BELOW} ex:S a sh:NodeShape ; sh:targetNode {value} ; ex:max 5 .")) == (0, 1, 0)
    assert nodes(run(f"{_BELOW} ex:S a sh:NodeShape ; sh:targetNode {value} ; ex:max -1 .")) == (1, 0, 0)


@pytest.mark.parametrize("value", ["0", "3"])
def test_negating_a_select_validator_makes_up_no_violation(value: str) -> None:
    negated = f"{_BELOW} ex:S a sh:NodeShape ; sh:targetNode {value} ; sh:not [ a sh:NodeShape ; ex:max 5 ] ."
    assert nodes(run(negated)) == (1, 0, 0)


def test_a_select_validator_reports_each_falsy_value() -> None:
    component = _select("nodeValidator", "SELECT $this WHERE { FILTER(!sameTerm($this, $max)) }")
    shapes = f"{component} ex:S a sh:NodeShape ; sh:targetObjectsOf ex:p ; ex:max 5 ."
    report = run(shapes, 'ex:a ex:p 0, false, "", 3, 5 .')
    assert nodes(report) == (1, 4, 0)
    assert report["graph"]["violation_result_count"] == 4


@pytest.mark.parametrize("value", ["0", "3"])
def test_a_select_validator_is_reached_through_other_shapes(value: str) -> None:
    through = "ex:S sh:targetNode ex:a ; sh:property [ sh:path ex:p ; sh:node ex:N ] . ex:N a sh:NodeShape ; ex:max 5 ."
    assert nodes(run(f"{_BELOW} {through}", f"ex:a ex:p {value} .")) == (0, 1, 0)


@pytest.mark.parametrize("value", ["0", "3"])
def test_a_select_property_validator_reports_a_literal_focus_node(value: str) -> None:
    component = _select("propertyValidator", "SELECT $this WHERE { $this $PATH ?s . FILTER($this < $max) }")
    shape = f"ex:S a sh:PropertyShape ; sh:path [ sh:inversePath ex:p ] ; sh:targetNode {value} ; ex:max 5 ."
    assert nodes(run(f"{component} {shape}", f"ex:a ex:p {value} .")) == (0, 1, 0)


def test_a_row_that_reports_no_failure_is_none() -> None:
    component = _select("nodeValidator", "SELECT ?failure WHERE { BIND(false AS ?failure) }")
    assert nodes(run(f"{component} ex:S a sh:NodeShape ; sh:targetNode 0, 3 ; ex:max 5 .")) == (2, 0, 0)


def test_a_row_is_reported_once_and_pyshacl_keeps_its_own_result() -> None:
    shapes = f"{_BELOW} ex:S a sh:NodeShape ; sh:targetNode 0, 3 ; ex:max 5 ."
    assert run(shapes)["graph"]["violation_result_count"] == 2
    # pyshacl on its own misses 0: once this fails, _pyshacl_values.py is not needed for it
    report = cast("Any", validate(ttl(_DATA), shacl_graph=ttl(shapes)))[1]
    assert len(set(report.subjects(RDF.type, SH.ValidationResult))) == 1


def test_the_wrapper_of_another_library_stays() -> None:
    code = """
import functools
from pyshacl.helper.sparql_query_helper import SPARQLQueryHelper as H
original, calls = H.pre_bind_variables, []
@functools.wraps(original)
def other(self, thisnode, valuenode=None, extravars=None):
    calls.append(thisnode)
    return original(self, thisnode, valuenode=valuenode, extravars=extravars)
H.pre_bind_variables = other
from rdflib import Graph
from ontolint_profile.shapes import profile_shapes
P = "@prefix ex: <https://e.test/> . @prefix sh: <http://www.w3.org/ns/shacl#> . "
S = '[] a sh:ConstraintComponent ; sh:parameter [ sh:path ex:k ] ; sh:validator [ sh:ask "ASK {}" ] . '
S += "ex:S a sh:NodeShape ; sh:targetNode 0 ; ex:k 1 ."
profile_shapes(Graph(), Graph().parse(data=P + S, format="turtle"))
assert calls
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)  # noqa: S603
    assert result.returncode == 0, result.stderr


def test_the_binding_is_ours_only_while_we_validate() -> None:
    def violations() -> int:
        out = cast("Any", validate(ttl("ex:a a ex:C ; ex:p 0 ."), shacl_graph=ttl(_at_most(_ASK))))
        return len(list(out[1].objects(None, SH.result)))

    before = violations()
    run(_at_most(_ASK), "ex:a a ex:C ; ex:p 0 .")
    # 1 is pyshacl's own answer. When this fails, pyshacl binds the value itself and _pyshacl_values.py can go.
    assert (before, violations()) == (1, 1)


def test_another_thread_that_uses_pyshacl_keeps_its_own_behaviour_during_a_profile() -> None:
    seen: list[Any] = []

    def bound() -> bool:
        helper = SPARQLQueryHelper(
            SimpleNamespace(sg=None, path=lambda: None, node=None), None, "ASK { FILTER($value = 0) }"
        )
        return "value" in cast("Any", helper).pre_bind_variables(None, valuenode=Literal(0))[0]

    with every_value_counts():
        thread = threading.Thread(target=lambda: seen.append(bound()))
        thread.start()
        thread.join()
        assert bound()
    assert seen == [False]
    assert not bound()


def test_a_pyshacl_whose_method_changed_is_refused_with_a_reason() -> None:
    code = (
        "from pyshacl.helper.sparql_query_helper import SPARQLQueryHelper as H\n"
        "H.pre_bind_variables = lambda self, focus: None\n"
        "import ontolint_profile.shapes"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)  # noqa: S603
    assert "ImportError: this version of pyshacl is not supported" in result.stderr


def test_reloading_the_correction_does_not_wrap_it_twice() -> None:
    code = (
        "import importlib; from ontolint_profile import _pyshacl_values as m; importlib.reload(m); "
        "from pyshacl.helper.sparql_query_helper import SPARQLQueryHelper as H; "
        "assert not hasattr(H.pre_bind_variables.__wrapped__, '__wrapped__')"
    )
    subprocess.run([sys.executable, "-c", code], check=True)  # noqa: S603


def test_values_that_are_equal_but_not_the_same_term_are_a_choice() -> None:
    report = run(_at_most(_ASK).replace("ex:max 5", "ex:max 5, 5.0"))
    assert nodes(report) == (0, 0, 1)
    assert skipped(report) == {("sparql_choice", None)}


def test_the_catalog_names_every_construct_that_can_be_listed() -> None:
    source = (Path(__file__).resolve().parent.parent / "src" / "ontolint_profile" / "shapes.py").read_text("utf-8")
    constructs = set(re.findall(r'"construct": "(\w+)"', source)) | set(re.findall(r'= "(sparql_\w+)"', source))
    constructs |= {"js", "rule", "expression", "values", "qualifiedValueShape", "target", "recursion", "deactivated"}
    assert {"unknown_parameter", "negated_unevaluated_shape", "sparql_choice"} <= constructs
    (row,) = [r for r in _CATALOG.read_text("utf-8").splitlines() if "`shapes.graph.skipped_constraints.**`" in r]
    assert {c for c in constructs if f"`{c}`" not in row} == set()
