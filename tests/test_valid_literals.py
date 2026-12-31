"""Valid literals that rdflib calls ill-typed keep their meaning: padded booleans (#89) and rdf:HTML (#162)."""

from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import Any

import pytest
from rdflib import RDF, XSD, Graph, Literal, Namespace

from ontolint_profile import profile_files
from ontolint_profile.cli import main
from ontolint_profile.datatypes import profile_literals
from ontolint_profile.shapes import profile_shapes
from ontolint_profile.xsd import exact_lexical_forms, is_ill_typed, satisfies_range

EX = Namespace("http://example.org/")
PREFIXES = f"""@prefix ex: <{EX}> . @prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> . @prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
"""
TRUE = [" true ", "\\ttrue", "true\\n", "\\r 1 ", " 1"]
FALSE = [" false ", "0\\t", "\\n0"]
NOT_BOOLEAN = ["yes", " yes ", "TRUE", " True ", "\\u00a0true", "", " "]
HTML = ["a & b (<) c", "<b><i>x</b></i>", "<p>x", "</div>", "&nosuch;", "<", "", "<p>x</p>", "plain"]


def _graph(text: str) -> Graph:
    with exact_lexical_forms(), warnings.catch_warnings():
        warnings.simplefilter("ignore")  # rdflib warns about the booleans
        return Graph().parse(data=PREFIXES + text, format="turtle")


def _shapes(shapes: str, data: str = "ex:a a ex:C .") -> dict[str, Any]:
    return profile_shapes(_graph(data), _graph(shapes))


def _deprecated(tmp_path: Path, value: str) -> bool:
    ontology, data = tmp_path / "o.ttl", tmp_path / "d.ttl"
    ontology.write_text(f"{PREFIXES} ex:C a owl:Class ; owl:deprecated {value} .", encoding="utf-8")
    data.write_text(f"{PREFIXES} ex:a a ex:D .", encoding="utf-8")
    terms = {term["term"]: term for term in profile_files(ontology, data)["terms"]}
    return terms[str(EX.C)]["deprecated"]


@pytest.mark.parametrize("text", [*TRUE, "true", "1"])
def test_a_term_deprecated_with_a_padded_true_is_deprecated(text: str, tmp_path: Path) -> None:
    assert _deprecated(tmp_path, f'"{text}"^^xsd:boolean') is True


@pytest.mark.parametrize("text", [*FALSE, "false", "0", "yes", " yes "])
def test_a_term_with_a_padded_false_or_no_boolean_is_not(text: str, tmp_path: Path) -> None:
    assert _deprecated(tmp_path, f'"{text}"^^xsd:boolean') is False


def test_deprecation_does_not_depend_on_which_of_two_values_is_read(tmp_path: Path) -> None:
    assert _deprecated(tmp_path, '" true "^^xsd:boolean , "false"^^xsd:boolean , "0"^^xsd:boolean') is True


@pytest.mark.parametrize("text", [*TRUE, "true", "1"])
def test_a_shape_deactivated_with_a_padded_true_is_excluded(text: str) -> None:
    shape = 'ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:class ex:D ; sh:deactivated "%s"^^xsd:boolean .'
    report = _shapes(shape % text)
    assert report["graph"]["excluded_shapes"] == [str(EX.S)]
    assert report["graph"]["violation_result_count"] == 0


@pytest.mark.parametrize("text", FALSE)
def test_a_shape_deactivated_with_a_padded_false_is_evaluated(text: str) -> None:
    shape = 'ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:class ex:D ; sh:deactivated "%s"^^xsd:boolean .'
    graph = _shapes(shape % text)["graph"]
    assert (graph["violating_node_count"], graph["skipped_constraints"]) == (1, [])


@pytest.mark.parametrize(("text", "valid"), [*((t, True) for t in TRUE + FALSE), *((t, False) for t in NOT_BOOLEAN)])
def test_shacl_and_the_lexical_check_agree_on_a_boolean(text: str, valid: bool) -> None:
    data = _graph(f'ex:a a ex:C ; ex:p "{text}"^^xsd:boolean .')
    shapes = _graph("ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; sh:datatype xsd:boolean ] .")
    invalid = profile_literals(data, exact_lexical_forms=True)["invalid_lexical_form_count"]
    violations = profile_shapes(data, shapes)["graph"]["violation_result_count"]
    assert (invalid, violations) == ((0, 0) if valid else (1, 1))


@pytest.mark.parametrize(
    ("shape", "data"),
    [
        # each flag, padded, has to change the outcome that its absence gives
        ("sh:closed ' true '^^xsd:boolean ; sh:ignoredProperties ( rdf:type )", "ex:a a ex:C ; ex:p 1 ."),
        ("sh:property [ sh:path ex:p ; sh:uniqueLang ' true '^^xsd:boolean ]", 'ex:a a ex:C ; ex:p "x"@en , "y"@en .'),
    ],
)
def test_other_flags_of_a_shape_are_read_when_padded(shape: str, data: str) -> None:
    graph = _shapes(f"ex:S a sh:NodeShape ; sh:targetClass ex:C ; {shape} .", data)["graph"]
    assert graph["violating_node_count"] == 1


def test_a_padded_boolean_has_its_value_in_a_query() -> None:
    shapes = 'ex:S sh:targetClass ex:C ; sh:sparql [ sh:select "SELECT $this WHERE { $this <%s> ?v FILTER(?v) }" ] .'
    data = 'ex:a a ex:C ; ex:p " true "^^xsd:boolean . ex:b a ex:C ; ex:p " false "^^xsd:boolean .'
    graph = _shapes(shapes % EX.p, data)["graph"]
    assert (graph["violating_node_count"], graph["conforming_node_count"]) == (1, 1)


@pytest.mark.parametrize("text", HTML)
def test_any_string_is_a_valid_html_literal(text: str) -> None:
    # RDF 1.1 Concepts, section 5.2: the lexical space of rdf:HTML is the set of Unicode strings
    literal = Literal(text, datatype=RDF.HTML)
    data = Graph().add((EX.a, EX.p, literal)).add((EX.a, RDF.type, EX.C))
    for exact in (True, False):
        assert is_ill_typed(literal, exact=exact) is False
        assert satisfies_range(literal, RDF.HTML, exact=exact) is True
    quality = profile_literals(data, exact_lexical_forms=True)
    assert (quality["evaluable_literal_count"], quality["invalid_lexical_form_count"]) == (1, 0)
    shapes = _graph("ex:S sh:targetClass ex:C ; sh:property [ sh:path ex:p ; sh:datatype rdf:HTML ] .")
    assert profile_shapes(data, shapes)["graph"]["violation_result_count"] == 0


def test_html_does_not_satisfy_another_range_and_malformed_xml_stays_invalid() -> None:
    assert satisfies_range(Literal("<", datatype=RDF.HTML), XSD.string, exact=True) is False
    assert is_ill_typed(Literal("<b>", datatype=RDF.XMLLiteral), exact=True) is True


def test_the_graphs_of_the_caller_keep_their_literals() -> None:
    data, shapes = (
        _graph('ex:a a ex:C ; ex:p " true "^^xsd:boolean .'),
        _graph("ex:S sh:targetClass ex:C ; sh:minCount 0 ."),
    )
    profile_shapes(data, shapes)
    literal = data.value(EX.a, EX.p)
    assert isinstance(literal, Literal)
    assert (str(literal), literal.value, literal.ill_typed) == (" true ", False, True)


@pytest.mark.parametrize("text", [" true ", "yes"])
def test_a_boolean_leaves_no_warning_on_the_terminal(
    text: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "d.ttl"
    path.write_text(f'{PREFIXES} ex:a a ex:C ; ex:p "{text}"^^xsd:boolean .', encoding="utf-8")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert main(["population", "--ontology", str(path), "--data", str(path), "--shapes", str(path)]) == 0
    assert [str(w.message) for w in caught] == []
    invalid = json.loads(capsys.readouterr().out)["semantic"]["literals"]["invalid_lexical_form_count"]
    assert invalid == (0 if text == " true " else 1)
