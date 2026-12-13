from rdflib import RDF, RDFS, BNode, Graph, URIRef
from rdflib.term import Node

from ontolint_profile.reasoning import (
    inferred_type_counts,
    superclasses,
    superproperties,
    type_index,
)

from .conftest import EX, graph


def sub(a: Node, b: object) -> tuple[object, object, object]:
    return (a, RDFS.subClassOf, b)


def test_superclasses_multi_level_chain() -> None:
    onto = graph(sub(EX.A, EX.B), sub(EX.B, EX.C), sub(EX.C, EX.D))
    result = superclasses(onto)
    assert result[EX.A] == {EX.B, EX.C, EX.D}
    assert result[EX.B] == {EX.C, EX.D}
    assert result[EX.D] == frozenset()


def test_superclasses_diamond() -> None:
    onto = graph(sub(EX.A, EX.B), sub(EX.A, EX.C), sub(EX.B, EX.D), sub(EX.C, EX.D))
    assert superclasses(onto)[EX.A] == {EX.B, EX.C, EX.D}


def test_superclasses_cycle_lists_members_including_self() -> None:
    onto = graph(sub(EX.A, EX.B), sub(EX.B, EX.C), sub(EX.C, EX.A), sub(EX.C, EX.D))
    result = superclasses(onto)
    # Genuinely cyclic: a class reachable from itself lists itself.
    assert result[EX.A] == {EX.A, EX.B, EX.C, EX.D}
    assert result[EX.B] == {EX.A, EX.B, EX.C, EX.D}
    # Not in the cycle: never lists itself.
    assert result[EX.D] == frozenset()


def test_superclasses_acyclic_never_lists_self() -> None:
    result = superclasses(graph(sub(EX.A, EX.B)))
    assert EX.A not in result[EX.A]


def test_superclasses_ignores_blank_nodes() -> None:
    restriction = BNode()
    onto = graph(sub(EX.A, restriction), sub(restriction, EX.B), sub(EX.A, EX.C))
    result = superclasses(onto)
    assert result[EX.A] == {EX.C}
    assert all(isinstance(k, URIRef) for k in result)


def test_superproperties_chain_and_cycle() -> None:
    onto = graph(
        (EX.p, RDFS.subPropertyOf, EX.q),
        (EX.q, RDFS.subPropertyOf, EX.r),
        (EX.x, RDFS.subPropertyOf, EX.y),
        (EX.y, RDFS.subPropertyOf, EX.x),
    )
    result = superproperties(onto)
    assert result[EX.p] == {EX.q, EX.r}
    assert result[EX.x] == {EX.x, EX.y}


def test_type_index_asserted_ignores_subclass_axioms() -> None:
    onto = graph(sub(EX.A, EX.B))
    data = graph((EX.s, RDF.type, EX.A))
    assert type_index(onto, data, mode="asserted") == {EX.s: {EX.A}}


def test_type_index_rdfs_adds_superclasses() -> None:
    onto = graph(sub(EX.A, EX.B), sub(EX.B, EX.C))
    data = graph((EX.s, RDF.type, EX.A))
    assert type_index(onto, data, mode="rdfs") == {EX.s: {EX.A, EX.B, EX.C}}


def test_type_index_untyped_subjects_absent_and_bnode_types_skipped() -> None:
    data = graph((EX.s, EX.p, EX.o), (EX.t, RDF.type, BNode()))
    assert type_index(Graph(), data, mode="asserted") == {}
    assert EX.s not in type_index(Graph(), data, mode="rdfs")


def test_type_index_blank_node_subject_supported() -> None:
    b = BNode()
    data = graph((b, RDF.type, EX.A))
    assert type_index(Graph(), data, mode="asserted") == {b: {EX.A}}


def test_inferred_counts_exclude_asserted_facts() -> None:
    onto = graph(sub(EX.A, EX.B), sub(EX.B, EX.C))
    data = graph(
        (EX.s1, RDF.type, EX.A),
        (EX.s2, RDF.type, EX.A),
        (EX.s2, RDF.type, EX.B),  # already asserted
    )
    assert inferred_type_counts(onto, data) == {EX.B: 1, EX.C: 2}


def test_inferred_counts_empty_without_axioms() -> None:
    assert inferred_type_counts(Graph(), graph((EX.s, RDF.type, EX.A))) == {}


def test_deterministic_and_inputs_unmutated() -> None:
    onto = graph(sub(EX.A, EX.B), sub(EX.B, EX.A))
    data = graph((EX.s, RDF.type, EX.A))
    before = (set(onto), set(data))
    first = (superclasses(onto), type_index(onto, data, mode="rdfs"), inferred_type_counts(onto, data))
    second = (superclasses(onto), type_index(onto, data, mode="rdfs"), inferred_type_counts(onto, data))
    assert first == second
    assert list(first[0]) == list(second[0])
    assert (set(onto), set(data)) == before
