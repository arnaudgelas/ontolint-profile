"""The same input gives the same profile on every run, blank nodes included (#142)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from rdflib import XSD, BNode, Graph, Literal, Namespace

from ontolint_profile import ProfileOptions, profile_files
from ontolint_profile._blank_labels import BlankLabels
from ontolint_profile.identity import IdentityConfig, profile_identity
from ontolint_profile.shapes import profile_shapes

EX = Namespace("http://example.org/")
PREFIXES = f"""@prefix ex: <{EX}> . @prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <{XSD}> . @prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
"""
ONTOLOGY = "ex:p rdfs:domain ex:C ; rdfs:range ex:D . ex:q a owl:FunctionalProperty ; rdfs:range xsd:integer ."
# Twelve nodes, so that an order by random ids cannot come out the same twice by chance.
DATA = "ex:a a ex:C ; ex:p " + " , ".join(
    f'[ a ex:C ; ex:n "{i}" ; ex:q "x{i}"^^xsd:integer , "y{i}"^^xsd:integer ; ex:key "k{i % 3}" ]' for i in range(12)
)
SHAPES = """
[] a sh:NodeShape ; sh:targetClass ex:C ; sh:property [ sh:path [ sh:inversePath ex:p ] ; sh:minCount 2 ] ,
    [ sh:path [ sh:inversePath ex:p ] ; sh:nodeKind sh:Literal ] , [ sh:path ex:q ; sh:maxCount 1 ] .
ex:S a sh:NodeShape ; sh:targetClass ex:C ; sh:node [ sh:property [ sh:path ex:q ; sh:maxCount 1 ] ] .
"""


def _ttl(text: str) -> Graph:
    return Graph().parse(data=PREFIXES + text, format="turtle")


def _files(tmp_path: Path) -> dict[str, Any]:
    paths = [tmp_path / f"{name}.ttl" for name in ("ontology", "data", "shapes")]
    for path, text in zip(paths, (ONTOLOGY, DATA + " .", SHAPES), strict=True):
        path.write_text(PREFIXES + text, encoding="utf-8")
    keys = frozenset({str(EX.key)})
    identity = IdentityConfig(identifier_properties=keys, fingerprint_properties=keys)
    options = ProfileOptions(shapes_path=paths[2], identity=identity)
    profile = profile_files(paths[0], paths[1], options=options)
    del profile["context"]["observed_at"]
    return profile


def test_a_second_run_gives_the_same_profile(tmp_path: Path) -> None:
    first = _files(tmp_path)
    assert first["semantic"]["domain_range"]["violations"]
    assert first["semantic"]["literals"]["invalid_lexical_form_samples"]
    assert all(first["identity"][k]["samples"] for k in ("functional_conflicts", "duplicate_identifiers"))
    assert first["identity"]["fingerprint_duplicates"]["samples"]
    assert first["shapes"]["violations"]
    for _ in range(3):
        assert _files(tmp_path) == first


def test_one_node_has_one_label_in_every_section(tmp_path: Path) -> None:
    profile = _files(tmp_path)
    samples = profile["semantic"]["literals"]["invalid_lexical_form_samples"]
    invalid = {s["subject"] for s in samples if s["lexical"] == "x0"}
    conflicts = {s["subject"] for s in profile["identity"]["functional_conflicts"]["samples"] if "x0" in s["values"]}
    focus = {v["focus_node"] for v in profile["shapes"]["violations"]}
    objects = {v["object"] for v in profile["semantic"]["domain_range"]["violations"] if v["side"] == "range"}
    assert len(invalid) == 1
    assert invalid == conflicts
    assert invalid <= focus
    assert invalid <= objects


def _label(text: str, prop: str = "p") -> str:
    graph = _ttl(text)
    (node,) = graph.objects(EX.a, EX[prop])
    return BlankLabels(graph)(node)


@pytest.mark.parametrize(
    "other",
    [
        'ex:a ex:p [ ex:n "2" ] .',
        'ex:a ex:p [ ex:n "1"@en ] .',
        "ex:a ex:p [ ex:n 1 ] .",
        'ex:a ex:p [ ex:m "1" ] .',
        "ex:a ex:p [ ex:n <1> ] .",
        'ex:a ex:p [ ex:n "1" , "2" ] .',
        'ex:a ex:p _:x . _:x ex:n "1" . ex:b ex:p _:x .',  # the same content, linked from elsewhere
        'ex:a ex:p _:x . _:x ex:n "1" . _:x ex:q [ ex:q [ ex:n "1" ] ] .',
    ],
)
def test_nodes_that_differ_have_different_labels(other: str) -> None:
    assert _label('ex:a ex:p [ ex:n "1" ] .') != _label(other)


@pytest.mark.parametrize(("links", "told_apart"), [(3, True), (4, False)])
def test_a_label_looks_four_steps_far(links: int, told_apart: bool) -> None:
    near, far = (_label(f'ex:a ex:p {"[ ex:q " * links}[ ex:n "{n}" ]{" ]" * links} .') for n in (1, 2))
    assert (near != far) is told_apart


def test_blank_nodes_among_the_values_of_a_sample_are_labelled() -> None:
    ontology = _ttl("ex:q a owl:FunctionalProperty .")
    data = _ttl('ex:a ex:q [ ex:n "1" ] , [ ex:n "2" ] .')
    (sample,) = profile_identity(data, ontology)["functional_conflicts"]["samples"]
    labels = BlankLabels(data)
    assert sample["values"] == sorted(labels(node) for node in data.objects(EX.a, EX.q))


def test_a_label_does_not_depend_on_order_or_on_the_id() -> None:
    one = _label('ex:a ex:p _:x . _:x ex:n "1" , "2" ; ex:q _:y . _:y ex:q _:x .')
    assert one == _label('_:b ex:q _:a . _:a ex:q _:b ; ex:n "2" , "1" . ex:a ex:p _:a .')
    assert one.startswith("_:") and len(one) == 14


def test_nodes_that_look_alike_share_a_label_and_are_counted_apart() -> None:
    graph = Graph()
    for _ in range(3):
        graph.add((BNode(), EX.key, Literal("k")))
    config = IdentityConfig(identifier_properties=frozenset({str(EX.key)}))
    result = profile_identity(graph, config=config)["duplicate_identifiers"]
    assert result["entities_involved"] == 3
    (sample,) = result["samples"]
    assert len(sample["entities"]) == 3
    assert len(set(sample["entities"])) == 1


def test_a_long_chain_and_a_cycle_end() -> None:
    graph = Graph()
    nodes = [BNode() for _ in range(5000)]
    for node, following in zip(nodes, [*nodes[1:], nodes[0]], strict=True):
        graph.add((node, EX.next, following))
    assert len({BlankLabels(graph)(node) for node in nodes}) == 1


TWINS = """ex:A a sh:NodeShape ; sh:targetClass ex:C ; sh:property [ sh:path ex:n ; sh:minCount 1 ] .
ex:B a sh:NodeShape ; sh:targetNode ex:a ; sh:property [ sh:path ex:n ; sh:minCount 1 ] .
ex:D a sh:NodeShape ; sh:targetClass ex:C ; sh:node [ sh:property [ sh:path ex:n ; sh:minCount 1 ] ] ."""


def test_shapes_with_the_same_content_are_numbered_by_what_refers_to_them() -> None:
    data = _ttl(DATA + " .")
    first = profile_shapes(data, _ttl(TWINS))["shapes"]
    twins = {name: entry for name, entry in first.items() if entry["kind"] == "property"}
    (base,) = {name.partition("-")[0] for name in twins}
    assert sorted(twins) == [base, f"{base}-2", f"{base}-3"]
    assert sorted(entry["target_node_count"] for entry in twins.values()) == [0, 1, 13]
    for _ in range(12):  # each parse gives new ids, so an order by chance would show
        assert profile_shapes(data, _ttl(TWINS))["shapes"] == first


def test_the_id_of_a_shape_is_what_it_was() -> None:
    (shape,) = profile_shapes(_ttl(DATA + " ."), _ttl("[] a sh:NodeShape ; sh:targetClass ex:C ."))["shapes"]
    assert shape == "_:1e18bec89625"


def test_every_copy_of_a_path_has_one_label_and_every_finding_counts() -> None:
    shapes = "ex:S a sh:NodeShape ; sh:targetNode ex:a ; sh:property [ sh:path ( ex:p ex:q ) ; sh:nodeKind sh:IRI ] ."
    result = profile_shapes(_ttl("ex:a ex:p [ ex:q [] , [] , [] ] ."), _ttl(shapes))
    assert result["graph"]["violation_result_count"] == 3
    assert len({v["path"] for v in result["violations"]}) == 1
