from rdflib import RDF, RDFS, Graph, Namespace
from rdflib.namespace import OWL

from ontolint_profile import profile_population

EX = Namespace("https://example.test/")


def test_profile_separates_declared_unused_and_undeclared_terms() -> None:
    ontology = Graph()
    ontology.add((EX.Person, RDF.type, OWL.Class))
    ontology.add((EX.Unused, RDF.type, OWL.Class))
    ontology.add((EX.name, RDF.type, OWL.DatatypeProperty))
    ontology.add((EX.name, RDFS.domain, EX.Person))

    data = Graph()
    data.add((EX.alice, RDF.type, EX.Person))
    data.add((EX.alice, EX.name, EX.AliceName))
    data.add((EX.alice, EX.unknown, EX.value))
    data.add((EX.bob, RDF.type, EX.ExternalClass))

    profile = profile_population(ontology, data)

    assert profile.graph["triples"] == 4
    assert profile.observed_classes == (str(EX.ExternalClass), str(EX.Person))
    assert profile.observed_predicates == (str(EX.name), str(EX.unknown))
    assert profile.unused_classes == (str(EX.Unused),)
    assert profile.unused_properties == ()
    assert profile.undeclared_classes == (str(EX.ExternalClass),)
    assert profile.undeclared_predicates == (str(EX.unknown),)
