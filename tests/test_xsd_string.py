"""``"x"`` and ``"x"^^xsd:string`` are one term in RDF 1.1, and rdflib keeps them apart (#87)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from rdflib import SH, XSD, Dataset, Graph, Literal, Namespace
from rdflib.compare import isomorphic

from ontolint_profile import ProfileOptions, profile_files, profile_population
from ontolint_profile._strings import plain_strings, plain_strings_in_query, plain_strings_in_shapes, query_prefixes
from ontolint_profile.identity import IdentityConfig, profile_identity
from ontolint_profile.provenance import profile_named_graphs
from ontolint_profile.shapes import profile_shapes

E = Namespace("http://e.test/")
PREFIXES = """@prefix e: <http://e.test/> . @prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> . @prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
"""
ONTOLOGY = """e:p a owl:DatatypeProperty , owl:FunctionalProperty ; rdfs:range xsd:string .
e:id a owl:DatatypeProperty . e:C a owl:Class ."""
DATA = """e:a a e:C ; e:p "x" , "x"^^xsd:string ; e:id "k" .
e:b a e:C ; e:p "x"^^xsd:string ; e:id "k"^^xsd:string ."""
SHAPES = """e:S a sh:NodeShape ; sh:targetClass e:C ;
    sh:property [ sh:path e:p ; sh:maxCount 1 ; sh:in ( "x" ) ; sh:datatype xsd:string ] ,
        [ sh:path e:id ; sh:hasValue "k" ] ."""
IDENTITY = IdentityConfig(identifier_properties=frozenset({str(E.id)}))


def _ttl(text: str) -> Graph:
    return Graph().parse(data=PREFIXES + text, format="turtle")


def _plain(text: str) -> str:
    return text.replace('"^^xsd:string', '"')


def _typed(text: str) -> str:
    return _plain(text).replace('" ', '"^^xsd:string ')


def _profile(tmp_path: Path, data: str, shapes: str = SHAPES, ontology: str = ONTOLOGY) -> dict[str, Any]:
    paths = [tmp_path / name for name in ("ontology.ttl", "data.ttl", "shapes.ttl")]
    for path, text in zip(paths, (ontology, data, shapes), strict=True):
        path.write_text(PREFIXES + text, encoding="utf-8")
    profile = profile_files(paths[0], paths[1], options=ProfileOptions(shapes_path=paths[2], identity=IDENTITY))
    del profile["context"]
    return profile


def test_the_example_of_the_issue(tmp_path: Path) -> None:
    profile = _profile(tmp_path, DATA)
    assert profile["graph"]["triples"] == 6
    assert profile["identity"]["functional_conflicts"]["status"] == "observed_valid"
    assert profile["identity"]["duplicate_identifiers"]["duplicate_value_count"] == 1
    (term,) = (t for t in profile["terms"] if t["term"] == str(E.p))
    assert term["distinct_object_count"] == 1
    assert term["values_per_subject"]["max"] == 1
    assert profile["shapes"]["violations"] == []
    assert profile["shapes"]["graph"]["conforming_node_count"] == 2


@pytest.mark.parametrize("data", [_plain(DATA), _typed(DATA)])
@pytest.mark.parametrize("shapes", [SHAPES, _typed(SHAPES)])
def test_every_mix_of_spellings_gives_one_profile(tmp_path: Path, data: str, shapes: str) -> None:
    expected, found = _profile(tmp_path, DATA), _profile(tmp_path, data, shapes)
    # the id of an anonymous shape is a hash of what the author wrote, so it keeps the spelling
    for profile in (expected, found):
        for section in ("shapes", "graph"):
            if shapes != SHAPES:
                del profile["shapes"][section]
    assert found == expected


@pytest.mark.parametrize("mapped", ["e:p", "e:id"])
def test_named_graphs_are_compared_as_rdf_terms(tmp_path: Path, mapped: str) -> None:
    path, ontology = tmp_path / "data.trig", tmp_path / "ontology.ttl"
    ontology.write_text(PREFIXES + ONTOLOGY, encoding="utf-8")
    text = f'e:g1 {{ e:a {mapped} "x" }} e:g2 {{ e:a {mapped} "x"^^xsd:string }}'
    path.write_text(PREFIXES + text, encoding="utf-8")
    profile = profile_files(ontology, path)
    assert profile["graph"]["triples"] == 1
    (source,) = profile["provenance"]["sources"].values()
    assert source["cross_graph_duplicate_triple_count"] == 1

    dataset = Dataset()
    for name, value in ((E.g1, Literal("x")), (E.g2, Literal("x", datatype=XSD.string))):
        dataset.graph(name).add((E.a, E.p, value))
    (source,) = profile_named_graphs(_ttl(ONTOLOGY), dataset)["sources"].values()
    assert source["cross_graph_duplicate_triple_count"] == 1
    assert set(dataset.graph(E.g2)) == {(E.a, E.p, Literal("x", datatype=XSD.string))}  # the caller's stays


def test_graphs_of_the_caller_are_read_alike_and_not_changed() -> None:
    data, ontology, shapes = _ttl(DATA), _ttl(ONTOLOGY), _ttl(_typed(SHAPES))
    before = [set(graph) for graph in (data, ontology, shapes)]
    assert profile_population(ontology, data).graph["triples"] == 6
    assert profile_identity(data, ontology, config=IDENTITY)["functional_conflicts"]["status"] == "observed_valid"
    assert profile_shapes(data, shapes)["violations"] == []
    assert [set(graph) for graph in (data, ontology, shapes)] == before


def test_only_xsd_string_is_changed() -> None:
    kept = _ttl('e:a e:p "x" , "x"@en , "x"^^xsd:token , "x"^^e:string , "1"^^xsd:integer , e:b .')
    assert plain_strings(kept) is kept
    text = "a \t\n b "
    graph = Graph()
    graph.add((E.a, E.p, Literal(text, datatype=XSD.string)))
    ((_, _, found),) = plain_strings(graph)
    assert found == Literal(text)


CONSTRAINT = """e:S a sh:NodeShape ; sh:targetNode e:a , e:b ; sh:sparql [ sh:prefixes e:o ; sh:select '''%s''' ] .
e:o sh:declare [ sh:prefix "e" ; sh:namespace "http://e.test/"^^xsd:anyURI ] ,
    [ sh:prefix "x" ; sh:namespace "http://www.w3.org/2001/XMLSchema#"^^xsd:anyURI ] ."""


@pytest.mark.parametrize("literal", ['"x"', '"x"^^x:string', '"x"^^<http://www.w3.org/2001/XMLSchema#string>'])
@pytest.mark.parametrize(
    "pattern",
    [
        "$this e:p LITERAL",
        "$this e:p ?v FILTER(?v = LITERAL)",
        "$this e:p ?v FILTER(?v IN (LITERAL))",
        "$this e:p ?v FILTER(sameTerm(?v, LITERAL))",
    ],
)
def test_a_query_finds_both_spellings(literal: str, pattern: str) -> None:
    query = f"SELECT $this WHERE {{ {pattern.replace('LITERAL', literal)} }}"
    shapes = _ttl(CONSTRAINT % query)
    data = _ttl('e:a e:p "x" . e:b e:p "x"^^xsd:string .')
    result = profile_shapes(data, shapes)
    assert "error" not in result
    assert [v["focus_node"] for v in result["violations"]] == [str(E.a), str(E.b)]


XSD_STRING = "<http://www.w3.org/2001/XMLSchema#string>"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (f'ASK {{ ?s ?p "x"^^{XSD_STRING} }}', 'ASK { ?s ?p "x" }'),
        ("ASK { ?s ?p 'x' ^^ xsd:string }", "ASK { ?s ?p 'x' }"),
        ('PREFIX q: <http://www.w3.org/2001/XMLSchema#> ASK { ?s ?p """a"b"""^^q:string, 1 }', None),
        # what must stay
        ("PREFIX xsd: <http://e.test/> ASK { ?s ?p 'x'^^xsd:string }", "same"),
        ("ASK { ?s ?p 'x'^^other:string }", "same"),
        ("ASK { ?s ?p 'x'^^xsd:stringy , 'x'^^xsd:string-er , 'x'^^xsd:token }", "same"),
        (r"""ASK { ?s ?p '\''^^xsd:token , "'a'^^xsd:string" , '''b"'^^xsd:string''' }""", "same"),  # inside a text
        ("ASK { ?s ?p ?o # 'x'^^xsd:string\n}", "same"),  # inside a comment
        (r"""ASK { ?s e:it\'s "'^^xsd:string" }""", "same"),  # an escape in a name starts no text
        ("ASK { ?s <http://e.test/#'x'^^xsd:string> 'y'^^xsd:token }", "same"),
        ("ASK { FILTER(1 < 2 && ?o = 'x'^^xsd:string && 3 > 2) }", "ASK { FILTER(1 < 2 && ?o = 'x' && 3 > 2) }"),
    ],
)
def test_only_the_datatype_of_a_literal_is_removed_from_a_query(query: str, expected: str | None) -> None:
    if expected is None:
        expected = query.replace('"""^^q:string', '"""')
    assert plain_strings_in_query(query, {"xsd": str(XSD)}) == (query if expected == "same" else expected)


XS = 'sh:declare [ sh:prefix "xs" ; sh:namespace "http://www.w3.org/2001/XMLSchema#"^^xsd:anyURI ]'
OTHER = 'sh:declare [ sh:prefix "xs" ; sh:namespace "http://other.test/"^^xsd:anyURI ]'


@pytest.mark.parametrize(
    ("declared", "found"),
    [
        (f"e:o {XS} .", True),
        (f"e:o {OTHER} .", False),
        (f"e:o {XS} . e:o2 {OTHER} .", True),  # the query does not use e:o2 (#256)
        (f"e:o {OTHER} . e:o2 {XS} .", False),
        (f"e:o a owl:Ontology ; {XS} . e:o2 a owl:Ontology ; {OTHER} .", True),  # an ontology has its own only
        (f"e:o2 a owl:Ontology ; {XS} .", True),  # without any of its own, those of every ontology
        (f"e:o a owl:Ontology . e:o2 a owl:Ontology ; {XS} .", True),
        (f"e:o2 {XS} .", None),
    ],
)
def test_a_prefix_means_what_it_means_in_the_query(declared: str, found: bool | None) -> None:
    """Checked against what pyshacl does: the query looks for the value by its datatype and by its text."""
    shapes = _ttl(f"""e:S a sh:NodeShape ; sh:targetNode e:a , e:b ; sh:sparql [ sh:prefixes e:o ;
        sh:select '''SELECT $this WHERE {{ $this <http://e.test/p> "x"^^xs:string }}''' ] . {declared}""")
    data = _ttl('e:a <http://e.test/p> "x" . e:b <http://e.test/p> "x"^^xsd:string .')
    result = profile_shapes(data, shapes)
    assert ("error" in result) is (found is None)  # the query has a prefix that nothing declares
    if found is not None:
        assert len(result["violations"]) == (2 if found else 0)


def test_each_query_has_its_own_prefixes() -> None:
    shapes = _ttl(
        f"e:q1 sh:prefixes e:o . e:q2 sh:prefixes e:o2 . e:o {XS} . e:o2 {OTHER} . e:q3 sh:prefixes e:o , e:o2 ."
    )
    assert query_prefixes(shapes, E.q1)["xs"] == str(XSD)
    assert query_prefixes(shapes, E.q2)["xs"] == "http://other.test/"
    assert "xs" not in query_prefixes(shapes, E.q3)  # pyshacl takes any of the two


@pytest.mark.parametrize(
    ("declared", "found"),
    [
        ("", True),  # rdflib knows xsd: in every query
        ('e:o sh:declare [ sh:prefix "xsd" ; sh:namespace "http://e.test/" ] .', False),
        (
            """e:o sh:declare [ sh:prefix "xsd" ; sh:namespace "http://www.w3.org/2001/XMLSchema#" ] ,
            [ sh:prefix "xsd" ; sh:namespace "http://e.test/" ] .""",
            False,
        ),  # pyshacl takes any of the two
    ],
)
def test_the_prefix_xsd_can_be_declared(declared: str, found: bool) -> None:
    shape = """e:S sh:sparql [ sh:prefixes e:o ; sh:select 'SELECT $this { $this ?p "x"^^xsd:string }' ] . """
    (query,) = plain_strings_in_shapes(_ttl(shape + declared)).objects(None, SH.select)
    assert ("xsd:string" not in str(query)) is found


def test_an_ask_validator_finds_both_spellings() -> None:
    shapes = _ttl("""e:K a sh:ConstraintComponent ; sh:parameter [ sh:path e:max ] ;
        sh:validator [ a sh:SPARQLAskValidator ; sh:ask 'ASK { FILTER(sameTerm($value, "x"^^xsd:string)) }' ] .
        e:S a sh:NodeShape ; sh:targetNode e:a , e:b ; sh:property [ sh:path e:p ; e:max 1 ] .""")
    data = _ttl('e:a e:p "x" . e:b e:p "x"^^xsd:string .')
    assert profile_shapes(data, shapes)["graph"]["conforming_node_count"] == 2


def test_the_ontology_counts_a_statement_once() -> None:
    ontology = _ttl('e:C a owl:Class ; rdfs:label "c" , "c"^^xsd:string .')
    assert profile_population(ontology, _ttl(DATA)).ontology_triples == 2
    dataset = Dataset()
    dataset.graph(E.g).add((E.a, E.p, E.b))
    (graph,) = profile_named_graphs(ontology, dataset)["graphs"].values()
    assert graph["profile"]["ontology_triples"] == 2


def test_the_ids_of_anonymous_shapes_do_not_change() -> None:
    data = _ttl(DATA)
    typed = set(profile_shapes(data, _ttl(_typed(SHAPES)))["shapes"])
    # what 0.4.3 gives
    assert typed == {"_:012c954d5de0", "_:b90cb3240909", "http://e.test/S"}


def test_a_copy_has_the_same_blank_nodes() -> None:
    graph = _ttl('e:a e:p [ e:q "x"^^xsd:string ] .')
    assert isomorphic(plain_strings(graph), _ttl('e:a e:p [ e:q "x" ] .'))
    assert {s for s, _, _ in graph} == {s for s, _, _ in plain_strings(graph)}
