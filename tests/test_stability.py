"""Acceptance criterion 8: a profile must not depend on how the same graph was serialized."""

import copy
import json
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from rdflib import RDF, RDFS, BNode, Graph, Literal, Namespace
from rdflib.namespace import OWL, XSD

from ontolint_profile import ProfileOptions, profile_files

EX = Namespace("https://example.test/")
FIXED = datetime(2026, 1, 1, tzinfo=UTC)
# Keys that legitimately describe the input rather than the graph, or that list samples which may name blank nodes.
INPUT_DESCRIBING = {"identifier", "digest", "format", "observed_at"}
ATTRIBUTION = {"sources", "source_assertion_counts"}
SAMPLE_LISTS = {"violations", "samples", "invalid_lexical_form_samples", "sample"}


def _ontology() -> Graph:
    g = Graph()
    for cls in (EX.Person, EX.Employee, EX.Org, EX.Unused):
        g.add((cls, RDF.type, OWL.Class))
    g.add((EX.Employee, RDFS.subClassOf, EX.Person))
    g.add((EX.name, RDF.type, OWL.DatatypeProperty))
    g.add((EX.name, RDFS.domain, EX.Person))
    g.add((EX.name, RDFS.range, XSD.string))
    g.add((EX.age, RDF.type, OWL.DatatypeProperty))
    g.add((EX.age, RDFS.range, XSD.integer))
    g.add((EX.worksFor, RDF.type, OWL.ObjectProperty))
    g.add((EX.worksFor, RDFS.domain, EX.Employee))
    g.add((EX.worksFor, RDFS.range, EX.Org))
    g.add((EX.old, RDF.type, OWL.Class))
    g.add((EX.old, OWL.deprecated, Literal(True)))
    return g


def _data() -> Graph:
    g = Graph()
    g.add((EX.alice, RDF.type, EX.Employee))
    g.add((EX.alice, EX.name, Literal("Alice")))
    g.add((EX.alice, EX.name, Literal("Alice", lang="en")))
    g.add((EX.alice, EX.age, Literal(30)))
    g.add((EX.alice, EX.worksFor, EX.acme))
    g.add((EX.bob, RDF.type, EX.Person))
    g.add((EX.bob, EX.name, Literal("Bob")))
    g.add((EX.bob, EX.age, Literal("abc", datatype=XSD.integer)))  # ill-typed on purpose
    g.add((EX.bob, EX.worksFor, EX.acme))  # Person is not an Employee: a domain violation
    g.add((EX.acme, RDF.type, EX.Org))
    g.add((EX.carol, EX.name, Literal("Carol")))  # untyped
    g.add((EX.dave, EX.unknown, EX.thing))  # undeclared predicate
    box = BNode()
    g.add((EX.alice, EX.address, box))
    g.add((box, EX.city, Literal("Paris")))
    g.add((box, EX.zip, Literal("75001")))
    # Typed and untyped blank nodes at both ends, and a multi-typed entity, for the class-by-class sections.
    office = BNode()
    g.add((office, RDF.type, EX.Org))
    g.add((office, RDF.type, EX.Unused))
    g.add((EX.bob, EX.address, office))
    g.add((office, EX.near, box))
    g.add((box, EX.near, BNode()))
    return g


def _normalise(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _normalise(v)
            for k, v in cast("dict[Any, Any]", value).items()
            if k not in INPUT_DESCRIBING | SAMPLE_LISTS
        }
    if isinstance(value, (list, tuple)):
        return [_normalise(v) for v in cast("list[Any]", value)]
    return value


def _profile(tmp_path: Path, data: Graph, fmt: str, suffix: str, *, name: str = "d") -> dict[str, Any]:
    ontology_path = tmp_path / "o.ttl"
    ontology_path.write_text(_ontology().serialize(format="turtle"))
    data_path = tmp_path / f"{name}{suffix}"
    data_path.write_text(data.serialize(format=fmt))
    return _normalise(
        profile_files(ontology_path, data_path, observed_at=FIXED, options=ProfileOptions(reasoning="rdfs"))
    )


@pytest.fixture
def reference(tmp_path: Path) -> dict[str, Any]:
    return _profile(tmp_path, _data(), "turtle", ".ttl")


@pytest.mark.parametrize(("fmt", "suffix"), [("nt", ".nt"), ("xml", ".rdf"), ("turtle", ".ttl"), ("n3", ".n3")])
def test_serialization_format_does_not_change_the_profile(
    tmp_path: Path, reference: dict[str, Any], fmt: str, suffix: str
) -> None:
    assert _profile(tmp_path, _data(), fmt, suffix, name="other") == reference


def test_triple_order_does_not_change_the_profile(tmp_path: Path, reference: dict[str, Any]) -> None:
    triples = sorted(_data())
    random.Random(7).shuffle(triples)  # noqa: S311 - a seeded shuffle for reproducibility, not security
    shuffled = Graph()
    for triple in triples:
        shuffled.add(triple)
    assert _profile(tmp_path, shuffled, "nt", ".nt", name="shuffled") == reference


def test_blank_node_labels_do_not_change_the_profile(tmp_path: Path, reference: dict[str, Any]) -> None:
    relabelled = Graph()
    mapping: dict[BNode, BNode] = {}
    for s, p, o in _data():
        s2 = mapping.setdefault(s, BNode("zz" + str(len(mapping)))) if isinstance(s, BNode) else s
        o2 = mapping.setdefault(o, BNode("zz" + str(len(mapping)))) if isinstance(o, BNode) else o
        relabelled.add((s2, p, o2))
    assert _profile(tmp_path, relabelled, "turtle", ".ttl", name="relabelled") == reference


def test_repeated_runs_are_identical(tmp_path: Path) -> None:
    runs = [_profile(tmp_path, _data(), "turtle", ".ttl") for _ in range(3)]
    assert runs[0] == runs[1] == runs[2]


def test_ontology_serialization_does_not_change_the_profile(tmp_path: Path, reference: dict[str, Any]) -> None:
    (tmp_path / "o2.rdf").write_text(_ontology().serialize(format="xml"))
    (tmp_path / "d2.ttl").write_text(_data().serialize(format="turtle"))
    other = _normalise(
        profile_files(
            tmp_path / "o2.rdf", tmp_path / "d2.ttl", observed_at=FIXED, options=ProfileOptions(reasoning="rdfs")
        )
    )
    assert other == reference


def test_quad_serialization_keeps_the_union_profile(tmp_path: Path, reference: dict[str, Any]) -> None:
    (tmp_path / "o.ttl").write_text(_ontology().serialize(format="turtle"))
    trig = tmp_path / "d.trig"
    trig.write_text(_data().serialize(format="turtle").replace("\n\n", "\n"))
    # the same triples wrapped in a single named graph must give the same graph-level numbers
    body = _data().serialize(format="turtle")
    prefixes = "\n".join(line for line in body.splitlines() if line.startswith("@prefix"))
    rest = "\n".join(line for line in body.splitlines() if not line.startswith("@prefix"))
    trig.write_text(f"{prefixes}\n<https://g.test/one> {{\n{rest}\n}}\n")
    quad = _normalise(
        profile_files(tmp_path / "o.ttl", trig, observed_at=FIXED, options=ProfileOptions(reasoning="rdfs"))
    )
    # Attribution is the one thing a quad file adds on purpose: set it aside, compare everything else.
    quad["terms"] = [{k: v for k, v in t.items() if k not in ATTRIBUTION} for t in quad["terms"]]
    expected_terms = [{k: v for k, v in t.items() if k not in ATTRIBUTION} for t in reference["terms"]]
    assert quad["terms"] == expected_terms
    for section in ("semantic", "unused_classes", "undeclared_predicates", "adoption", "top_terms"):
        assert quad[section] == copy.deepcopy(reference[section]), section
    graph = {k: v for k, v in quad["graph"].items() if k != "named_graph_count"}
    assert graph == {k: v for k, v in reference["graph"].items() if k != "named_graph_count"}


def test_profile_is_json_stable(tmp_path: Path) -> None:
    first = json.dumps(_profile(tmp_path, _data(), "turtle", ".ttl"), sort_keys=True)
    second = json.dumps(_profile(tmp_path, _data(), "nt", ".nt", name="x"), sort_keys=True)
    assert first == second
