from rdflib import RDF, Graph, Namespace
from rdflib.namespace import OWL, RDFS

from ontolint_profile import profile_population
from ontolint_profile.population import ProfileOptions

EX = Namespace("https://example.test/")


def test_degree_by_class_partitions_untyped_and_repeats_multi_typed_entities() -> None:
    ontology = Graph()
    ontology.add((EX.Person, RDF.type, OWL.Class))
    ontology.add((EX.Employee, RDF.type, OWL.Class))
    ontology.add((EX.Employee, RDFS.subClassOf, EX.Person))
    data = Graph()
    data.add((EX.alice, RDF.type, EX.Employee))
    data.add((EX.alice, RDF.type, EX.Person))
    data.add((EX.alice, EX.name, EX.Alice))
    data.add((EX.bob, RDF.type, EX.Person))
    data.add((EX.bob, EX.name, EX.Bob))
    data.add((EX.untagged, EX.name, EX.Untagged))

    result = profile_population(ontology, data, reasoning="rdfs", options=None).as_dict()["graph"]["degree_by_class"]
    rows = {row["class"]: row for row in result["classes"]}

    assert rows[str(EX.Employee)]["entity_count"] == 1
    assert rows[str(EX.Person)]["entity_count"] == 2
    assert result["untyped"]["entity_count"] == 1
    assert rows[str(EX.Person)]["out_degree"]["count"] == 2
    assert result["truncated"] is False


def test_degree_by_class_is_bounded_by_top_k() -> None:
    ontology = Graph()
    for cls in (EX.A, EX.B, EX.C):
        ontology.add((cls, RDF.type, OWL.Class))
    data = Graph()
    for index, cls in enumerate((EX.A, EX.B, EX.C)):
        data.add((EX[f"s{index}"], RDF.type, cls))

    degree = profile_population(
        ontology, data, options=ProfileOptions(top_k=2)
    ).as_dict()["graph"]["degree_by_class"]
    assert len(degree["classes"]) == 2
    assert degree["truncated"] is True
    assert degree["other"]["entity_count"] == 1
