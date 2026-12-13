from rdflib import Graph, Namespace

EX = Namespace("https://example.test/")


def graph(*triples: tuple[object, object, object]) -> Graph:
    g = Graph()
    for triple in triples:
        g.add(triple)  # type: ignore[arg-type]
    return g
