"""Class records report subclass instances in every mode (``terms.[].inherited_entity_count``).

Without it, the default (asserted) profile of a graph with one Person and two Employees says ``Person: 1``; the
reader has to know to re-run with ``--reasoning rdfs``. The same trap made asserted-mode domain checks report 43%
violations on real data (see ``semantic.reasoning_sensitivity``).
"""

from __future__ import annotations

from typing import Any

import pytest
from rdflib import RDF, RDFS, Graph
from rdflib.namespace import OWL

from ontolint_profile import profile_population
from ontolint_profile.reasoning import Mode
from tests.conftest import EX, graph


def _ontology(*extra: tuple[object, object, object]) -> Graph:
    return graph(
        (EX.Person, RDF.type, OWL.Class),
        (EX.Employee, RDF.type, OWL.Class),
        (EX.Manager, RDF.type, OWL.Class),
        (EX.Org, RDF.type, OWL.Class),
        (EX.Employee, RDFS.subClassOf, EX.Person),
        (EX.Manager, RDFS.subClassOf, EX.Employee),
        *extra,
    )


def _data() -> Graph:
    return graph(
        (EX.p, RDF.type, EX.Person),
        (EX.e, RDF.type, EX.Employee),
        (EX.m, RDF.type, EX.Manager),
        (EX.both, RDF.type, EX.Manager),
        (EX.both, RDF.type, EX.Employee),  # in a class and its subclass: one entity, counted once
        (EX.o, RDF.type, EX.Org),
    )


def _classes(ontology: Graph, data: Graph, mode: Mode = "asserted") -> dict[str, dict[str, Any]]:
    terms = profile_population(ontology, data, reasoning=mode).terms
    return {t["term"]: t for t in terms if t["kind"] == "class"}


@pytest.mark.parametrize("mode", ["asserted", "rdfs"])
def test_three_level_hierarchy(mode: Mode) -> None:
    classes = _classes(_ontology(), _data(), mode)
    direct = {name: classes[str(EX[name])]["distinct_entity_count"] for name in ("Person", "Employee", "Manager")}
    inherited = {name: classes[str(EX[name])]["inherited_entity_count"] for name in ("Person", "Employee", "Manager")}
    assert direct == {"Person": 1, "Employee": 2, "Manager": 2}
    assert inherited == {"Person": 4, "Employee": 3, "Manager": 2}  # "both" is counted once under Employee
    assert classes[str(EX.Org)]["inherited_entity_count"] == 1  # no hierarchy: inherited equals direct


def test_both_modes_report_the_same_direct_and_inherited_numbers() -> None:
    keys = ("assertion_count", "distinct_entity_count", "inherited_entity_count")
    asserted, rdfs = _classes(_ontology(), _data(), "asserted"), _classes(_ontology(), _data(), "rdfs")
    for term in asserted:
        assert {k: asserted[term][k] for k in keys} == {k: rdfs[term][k] for k in keys}


def test_under_rdfs_inherited_is_direct_plus_inferred() -> None:
    for record in _classes(_ontology(), _data(), "rdfs").values():
        assert record["inherited_entity_count"] == record["distinct_entity_count"] + record["inferred_count"]


def test_an_unobserved_class_with_observed_subclasses() -> None:
    data = graph((EX.e, RDF.type, EX.Employee), (EX.m, RDF.type, EX.Manager))
    profile = profile_population(_ontology(), data)
    person = next(t for t in profile.terms if t["term"] == str(EX.Person))
    assert (person["distinct_entity_count"], person["inherited_entity_count"]) == (0, 2)
    # Adoption stays on direct use, as documented: the class is still listed as never instantiated directly.
    assert person["status"] == "not_observed"
    assert str(EX.Person) in profile.unused_classes


def test_a_subclass_cycle_terminates_and_counts_each_entity_once() -> None:
    ontology = _ontology((EX.A, RDF.type, OWL.Class), (EX.B, RDF.type, OWL.Class))
    ontology.add((EX.A, RDFS.subClassOf, EX.B))
    ontology.add((EX.B, RDFS.subClassOf, EX.A))
    data = graph((EX.x, RDF.type, EX.A), (EX.y, RDF.type, EX.B), (EX.z, RDF.type, EX.A), (EX.z, RDF.type, EX.B))
    classes = _classes(ontology, data)
    assert classes[str(EX.A)]["inherited_entity_count"] == 3
    assert classes[str(EX.B)]["inherited_entity_count"] == 3


def test_the_hierarchy_comes_from_the_ontology_only() -> None:
    data = graph((EX.e, RDF.type, EX.Employee), (EX.Employee, RDFS.subClassOf, EX.Org))  # data-side axiom ignored
    classes = _classes(_ontology(), data)
    assert classes[str(EX.Org)]["inherited_entity_count"] == 0
    assert classes[str(EX.Person)]["inherited_entity_count"] == 1


def test_untyped_and_non_iri_types_are_not_counted() -> None:
    data = graph((EX.u, EX.p, EX.v), (EX.e, RDF.type, EX.Employee))
    classes = _classes(_ontology(), data)
    assert sum(r["inherited_entity_count"] for r in classes.values()) == 2  # Employee and Person, for one entity
    assert classes[str(EX.Manager)]["inherited_entity_count"] == 0


def test_empty_data() -> None:
    for record in _classes(_ontology(), Graph()).values():
        assert record["inherited_entity_count"] == 0


def test_property_records_do_not_carry_the_key() -> None:
    ontology = _ontology((EX.worksFor, RDF.type, OWL.ObjectProperty))
    terms = profile_population(ontology, graph((EX.e, EX.worksFor, EX.o))).terms
    assert all("inherited_entity_count" not in t for t in terms if t["kind"] == "property")
