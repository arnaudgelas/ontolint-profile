"""`graph.predicates_per_entity` and `graph.class_property_coverage` (#24)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from rdflib import OWL, RDF, RDFS, XSD, BNode, Dataset, Graph, Literal, Namespace, URIRef

from ontolint_profile import population, profile_files, profile_population
from ontolint_profile import shapes as shapes_module
from ontolint_profile._population_extras import DeclaredProperties
from ontolint_profile.cli import main
from ontolint_profile.exclusions import Exclusions
from ontolint_profile.population import ProfileOptions
from ontolint_profile.provenance import profile_named_graphs

EX = Namespace("https://example.test/")
PREFIXES = (
    "@prefix ex: <https://example.test/> .\n@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
)


def _graph(*triples: tuple[Any, Any, Any]) -> Graph:
    graph = Graph()
    for triple in triples:
        graph.add(triple)
    return graph


def _ttl(text: str) -> Graph:
    return Graph().parse(data=PREFIXES + text, format="turtle")


ONTOLOGY = _ttl("""
ex:Person a owl:Class . ex:Employee a owl:Class ; rdfs:subClassOf ex:Person .
ex:name a owl:DatatypeProperty ; rdfs:domain ex:Person .
ex:badge a owl:DatatypeProperty ; rdfs:domain ex:Employee .
""")


def _profile(data: Graph, ontology: Graph = ONTOLOGY, shapes: Graph | None = None, **options: Any) -> dict[str, Any]:
    return profile_population(ontology, data, shapes=shapes, options=ProfileOptions(**options)).as_dict()


def _coverage(data: Graph, ontology: Graph = ONTOLOGY, shapes: Graph | None = None, **options: Any) -> dict[str, Any]:
    return _profile(data, ontology, shapes, **options)["graph"]["class_property_coverage"]


def _breadth(data: Graph, **options: Any) -> dict[str, Any]:
    return _profile(data, **options)["graph"]["predicates_per_entity"]


def _short(iri: str) -> str:
    return iri.removeprefix(str(EX))


Cell = tuple[int, int, float, bool | None]


def _cells(section: dict[str, Any]) -> dict[tuple[str, str], Cell]:
    return {
        (_short(p["class"]), _short(p["property"])): (p["entities_with"], p["entities_total"], p["rate"], p["declared"])
        for p in section["pairs"]
    }


PEOPLE = _ttl("""
ex:a a ex:Person ; ex:name "A" ; ex:nick "a", "aa" .
ex:b a ex:Person ; ex:name "B" .
ex:c a ex:Person .
""")


def test_all_some_and_no_instances_have_a_property() -> None:
    ontology = ONTOLOGY + _ttl("ex:unused a owl:DatatypeProperty ; rdfs:domain ex:Person .")
    data = PEOPLE + _ttl('ex:a ex:id "1" . ex:b ex:id "2" . ex:c ex:id "3" .')
    section = _coverage(data, ontology)
    assert section["classes"] == [{"class": str(EX.Person), "entities_total": 3}]
    assert [_short(p) for p in section["properties"]] == ["id", "name", "nick", "unused"]
    assert _cells(section) == {
        ("Person", "id"): (3, 3, 1.0, False),
        ("Person", "name"): (2, 3, 2 / 3, True),
        ("Person", "nick"): (1, 3, 1 / 3, False),  # observed although the model never attaches it to the class
        ("Person", "unused"): (0, 3, 0.0, True),  # declared although nothing has it
    }
    assert (section["class_count"], section["property_count"]) == (1, 4)
    assert section["classes_truncated"] is section["properties_truncated"] is False


def test_a_pair_neither_observed_nor_declared_has_no_row() -> None:
    data = _ttl('ex:a a ex:Person ; ex:x "1" . ex:o a ex:Org ; ex:y "2" .')
    section = _coverage(data, Graph())
    assert [_short(p) for p in section["properties"]] == ["x", "y"]
    assert set(_cells(section)) == {("Org", "y"), ("Person", "x")}


def test_an_entity_counts_once_however_many_values_it_has() -> None:
    assert _cells(_coverage(PEOPLE))["Person", "nick"][:2] == (1, 3)


def test_multi_typed_entities_count_in_every_class() -> None:
    data = _ttl('ex:a a ex:Person, ex:Robot ; ex:name "A" . ex:b a ex:Person .')
    assert _cells(_coverage(data)) == {
        ("Person", "name"): (1, 2, 0.5, True),
        ("Robot", "name"): (1, 1, 1.0, False),
    }


def test_untyped_entities_have_no_row_and_offer_no_column() -> None:
    data = PEOPLE + _ttl('ex:loose ex:only "x" ; ex:name "L" .')
    section = _coverage(data)
    assert "only" not in [_short(p) for p in section["properties"]]
    assert _cells(section)["Person", "name"][:2] == (2, 3)
    assert _breadth(data)["untyped"]["max"] == 2


def test_the_reasoning_mode_decides_the_instances() -> None:
    data = _ttl('ex:e a ex:Employee ; ex:badge "7" . ex:p a ex:Person .')
    assert _cells(_coverage(data)) == {
        ("Employee", "badge"): (1, 1, 1.0, True),
        ("Employee", "name"): (0, 1, 0.0, True),  # the domain of a superclass is declared for the subclass
        ("Person", "name"): (0, 1, 0.0, True),
    }
    assert _cells(_coverage(data, reasoning="rdfs")) == {
        ("Person", "badge"): (1, 2, 0.5, False),  # badge is declared for Employee only, not for every Person
        ("Person", "name"): (0, 2, 0.0, True),
        ("Employee", "badge"): (1, 1, 1.0, True),
        ("Employee", "name"): (0, 1, 0.0, True),
    }


def test_a_thing_domain_is_declared_for_every_class() -> None:
    ontology = _ttl("ex:p rdfs:domain owl:Thing .")
    assert _cells(_coverage(_ttl("ex:a a ex:Person ."), ontology)) == {("Person", "p"): (0, 1, 0.0, True)}


@pytest.mark.parametrize(
    ("ontology", "declared"),
    [
        ("", False),
        ("ex:p rdfs:domain ex:Org .", False),
        ("ex:p rdfs:domain [ a owl:Class ] .", None),  # an anonymous domain is not read, so it cannot be ruled out
        ("ex:p rdfs:domain [ a owl:Class ], ex:Person .", True),
        ("<https://example.test/o> owl:imports <https://example.test/other> .", None),  # the import may declare it
        ("<https://example.test/o> owl:imports <https://example.test/other> . ex:p rdfs:domain ex:Org .", False),
    ],
)
def test_declared_is_unknown_when_the_model_cannot_say(ontology: str, declared: bool | None) -> None:
    assert _cells(_coverage(_ttl('ex:a a ex:Person ; ex:p "1" .'), _ttl(ontology)))["Person", "p"][3] is declared


def test_an_unknown_pair_nothing_has_gets_no_row() -> None:
    ontology = _ttl("ex:p rdfs:domain [ a owl:Class ] .")
    data = _ttl('ex:a a ex:Person . ex:o a ex:Org ; ex:p "1" .')
    assert set(_cells(_coverage(data, ontology))) == {("Org", "p")}


@pytest.mark.parametrize(
    ("shape", "declared"),
    [
        ("ex:S a sh:NodeShape ; sh:targetClass ex:Person ; sh:property [ sh:path ex:p ] .", True),
        ("ex:Person a sh:NodeShape, owl:Class ; sh:property [ sh:path ex:p ] .", True),
        ("ex:S sh:targetClass ex:Person ; sh:path ex:p .", True),
        ("ex:S sh:targetClass ex:Person ; sh:node [ sh:property [ sh:path ex:p ] ] .", True),
        ("ex:S sh:targetClass ex:Person ; sh:or ( [ sh:property [ sh:path ex:p ] ] ) .", True),
        ("ex:S sh:targetClass ex:Person ; sh:and ( ex:T ) . ex:T sh:property [ sh:path ex:p ] ; sh:node ex:S .", True),
        ("ex:S sh:targetClass ex:Org ; sh:property [ sh:path ex:p ] .", False),
        ("ex:S sh:targetClass ex:Person ; sh:property [ sh:path ex:p ; sh:maxCount 0 ] .", False),  # forbids it
        ("ex:S sh:targetClass ex:Person ; sh:property [ sh:path ex:p ; sh:maxCount 1 ] .", True),
        ("ex:S sh:targetClass ex:Person ; sh:not [ sh:property [ sh:path ex:p ] ] .", False),
        ("ex:S sh:targetClass ex:Person ; sh:deactivated true ; sh:property [ sh:path ex:p ] .", False),
        ("ex:S sh:targetClass ex:Person ; sh:property [ sh:path ex:p ; sh:deactivated true ] .", False),
        ("ex:S sh:targetClass ex:Person ; sh:property [ sh:path [ sh:inversePath ex:p ] ] .", False),
        # What a property shape says of its values says nothing about the focus node.
        ("ex:S sh:targetClass ex:Person ; sh:property [ sh:path ex:q ; sh:node [ sh:property [ sh:path ex:p ] ] ] .",
         False),
    ],
)  # fmt: skip
def test_what_a_shape_names(shape: str, declared: bool) -> None:
    data = _ttl('ex:a a ex:Person ; ex:p "1" .')
    assert _cells(_coverage(data, Graph(), _ttl(shape)))["Person", "p"][3] is declared


def test_a_shape_on_a_superclass_declares_the_property_for_the_subclass() -> None:
    shapes = _ttl("ex:S sh:targetClass ex:Person ; sh:property [ sh:path ex:p ] .")
    assert _cells(_coverage(_ttl("ex:a a ex:Employee ."), shapes=shapes))["Employee", "p"] == (0, 1, 0.0, True)


def test_an_excluded_predicate_is_neither_observed_nor_declared() -> None:
    options: dict[str, Any] = {"excluded_predicates": frozenset({str(EX.name)})}
    data = _ttl('ex:a a ex:Person ; ex:name "A" ; ex:nick "a" .')
    assert [_short(p) for p in _coverage(data, **options)["properties"]] == ["nick"]
    assert _breadth(data, **options)["all"]["max"] == 1


def test_a_deprecated_or_abstract_property_nothing_has_gets_no_column() -> None:
    ontology = _ttl("ex:old rdfs:domain ex:Person ; owl:deprecated true . ex:abs rdfs:domain ex:Person .")
    data = _ttl("ex:a a ex:Person .")
    options: dict[str, Any] = {"abstract_terms": frozenset({str(EX["abs"])})}
    assert _coverage(data, ontology, **options)["properties"] == []
    assert _coverage(data, ontology, include_deprecated=True, **options)["properties"] == [str(EX.old)]
    used = _ttl('ex:a a ex:Person ; ex:old "1" .')  # observed data is never hidden
    assert _cells(_coverage(used, ontology, **options))["Person", "old"] == (1, 1, 1.0, True)


@pytest.mark.parametrize("limit", [0, 1, 2, 3, 4])
def test_the_cap_applies_to_classes_and_properties(limit: int) -> None:
    data = _ttl("""
    ex:a a ex:Big ; ex:common 1 ; ex:mid 1 ; ex:rare 1 . ex:b a ex:Big ; ex:common 1 ; ex:mid 1 .
    ex:c a ex:Big ; ex:common 1 . ex:d a ex:Mid . ex:e a ex:Mid . ex:f a ex:Aaa ; ex:hidden 1 .
    """)
    section = _coverage(data, Graph(), distribution_limit=limit)
    assert [_short(c["class"]) for c in section["classes"]] == ["Big", "Mid", "Aaa"][:limit]
    assert section["class_count"] == 3
    assert section["classes_truncated"] is (limit < 3)
    # Columns are chosen among the listed classes: `hidden` is only a candidate once Aaa has a row.
    candidates = ["common", "mid", "hidden", "rare"] if limit >= 3 else ["common", "mid", "rare"]
    if limit == 0:
        candidates = []
    assert [_short(p) for p in section["properties"]] == candidates[:limit]
    assert section["property_count"] == len(candidates)
    assert section["properties_truncated"] is (len(candidates) > limit)
    assert section["axis_limit"] == limit
    assert len(section["pairs"]) <= limit * limit


@pytest.mark.parametrize("limit", [99, 100, 101, 100_000])
def test_the_matrix_stays_bounded_however_large_the_limit(limit: int) -> None:
    """Declared pairs need no instance, so without a bound a raised limit multiplies the report (#199)."""
    data = _graph(*((EX[f"s{i}"], RDF.type, EX[f"C{i:03}"]) for i in range(101)))
    universal = _graph(*((EX[f"p{i:03}"], RDFS.domain, OWL.Thing) for i in range(101)))
    graph = _profile(data, universal, distribution_limit=limit)["graph"]
    section = graph["class_property_coverage"]
    listed = min(limit, 100)
    assert section["axis_limit"] == listed
    assert len(section["classes"]) == len(section["properties"]) == listed
    assert len(section["pairs"]) == listed * listed
    assert (section["class_count"], section["property_count"]) == (101, 101)
    assert section["classes_truncated"] is section["properties_truncated"] is True
    # Only the matrix is bounded: the lists that grow linearly still follow the limit.
    assert len(graph["predicates_per_entity"]["classes"]) == min(limit, 101)


def test_pairs_follow_the_order_of_the_rows_and_the_columns() -> None:
    data = _ttl("ex:a a ex:Person ; ex:z 1 ; ex:b 1 . ex:c a ex:Person ; ex:z 1 . ex:d a ex:Org ; ex:z 1 ; ex:b 1 .")
    section = _coverage(data, Graph())
    assert [_short(p) for p in section["properties"]] == ["z", "b"]  # by holders, against the order of the names
    assert [(_short(p["class"]), _short(p["property"])) for p in section["pairs"]] == [
        ("Person", "z"),
        ("Person", "b"),
        ("Org", "z"),
        ("Org", "b"),
    ]


@pytest.mark.parametrize(("limit", "truncated"), [(1, True), (2, False), (3, False)])
def test_predicates_per_entity_says_when_a_class_has_no_row(limit: int, truncated: bool) -> None:
    data = _ttl("ex:a a ex:Person . ex:b a ex:Org .")
    assert _breadth(data, distribution_limit=limit)["truncated"] is truncated


def test_rdf_type_is_no_column_although_the_model_declares_it() -> None:
    ontology = Graph().parse(data=PREFIXES + "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n"
                             "rdf:type rdfs:domain rdfs:Resource .", format="turtle")  # fmt: skip
    section = _coverage(_ttl("ex:a a ex:Person ."), ontology)
    assert (section["properties"], section["pairs"], section["property_count"]) == ([], [], 0)


def test_a_boolean_max_count_is_not_a_count_of_zero() -> None:
    """``False == 0`` in Python. SHACL rejects the shape, which forbids nothing."""
    shapes = _ttl("ex:S sh:targetClass ex:Person ; sh:property [ sh:path ex:p ; sh:maxCount false ] .")
    data = _ttl('ex:a a ex:Person ; ex:p "1" .')
    assert _cells(_coverage(data, Graph(), shapes))["Person", "p"][3] is True


def test_the_example_in_the_catalog_is_what_the_profile_says() -> None:
    catalog = (Path(__file__).parents[1] / "docs" / "metric-catalog.md").read_text(encoding="utf-8")
    example = json.loads(catalog.split("### Reading `class_property_coverage`")[1].split("```json")[1].split("```")[0])
    ontology = _ttl("""
    ex:name rdfs:domain ex:Person . ex:email rdfs:domain ex:Person . ex:owner rdfs:domain [ a owl:Class ] .
    """)
    data = _ttl("""
    ex:a a ex:Person ; ex:name "A" ; ex:nick "al" . ex:b a ex:Person ; ex:name "B" ; ex:owner ex:o .
    ex:o a ex:Org ; ex:nick "Acme" .
    """)
    assert json.loads(json.dumps(_coverage(data, ontology)).replace(str(EX), "ex:")) == example


@pytest.mark.parametrize("root", ["owl:Thing", "ex:Root"])
def test_nothing_the_model_keeps_grows_with_the_classes_asked_about(root: str) -> None:
    """A union per class of all it inherits held classes x properties entries while the named graphs were profiled."""
    classes = "".join(f"ex:C{i} rdfs:subClassOf ex:Root . " for i in range(20))
    ontology = _ttl(classes + "".join(f"ex:p{i} rdfs:domain {root} . " for i in range(20)))
    model = population.declared_model(ontology, ProfileOptions(), Exclusions(), None)
    for i in range(20):
        assert len(model.candidates([EX[f"C{i}"]])) == 20
        assert model.named(EX[f"C{i}"], {EX.p0, EX.other}) == {EX.p0}
    kept = model._offered  # pyright: ignore[reportPrivateUsage]  # the only thing filled after construction
    assert sum(map(len, kept.values())) == 20


def test_the_three_class_sections_list_the_same_classes() -> None:
    data = _graph(*((EX[f"s{i}"], RDF.type, EX[f"C{i % 4}"]) for i in range(11)))
    graph = _profile(data, distribution_limit=3)["graph"]
    names = [
        [row["class"] for row in graph[key]["classes"]]
        for key in ("degree_by_class", "predicates_per_entity", "class_property_coverage")
    ]
    assert names[0] == names[1] == names[2]


def test_an_empty_graph() -> None:
    assert _coverage(Graph()) == {
        "classes": [], "properties": [], "pairs": [], "class_count": 0, "property_count": 0,
        "classes_truncated": False, "properties_truncated": False, "axis_limit": 10,
    }  # fmt: skip
    breadth = _breadth(Graph())
    assert breadth["classes"] == []
    for part in ("all", "untyped", "other"):
        assert breadth[part]["count"] == 0
        assert breadth[part]["mean"] is None


def test_a_declared_class_with_no_instance_has_no_row() -> None:
    assert _coverage(_ttl('ex:loose ex:name "x" .'))["classes"] == []


def test_distinct_predicates_per_subject() -> None:
    data = PEOPLE + _graph(
        (EX.blank_owner, EX.address, BNode()),
        (EX.wide, RDF.type, EX.Org),
        *((EX.wide, EX[f"p{i}"], Literal(i, datatype=XSD.integer)) for i in range(5)),
    )
    section = _breadth(data)
    assert section["all"]["count"] == 5  # a, b, c, blank_owner, wide: subjects only, the blank object is not one
    assert (section["all"]["min"], section["all"]["max"]) == (0, 5)
    rows = {_short(row["class"]): row["predicates"] for row in section["classes"]}
    assert rows["Person"] == {"count": 3, "min": 0, "mean": 1.0, "median": 1, "p95": 2, "p99": 2, "max": 2}
    assert rows["Org"]["max"] == 5  # rdf:type is not counted, and two values of a predicate count once
    assert section["untyped"]["count"] == 1
    assert section["other"]["count"] == 0
    assert section["truncated"] is False


def test_other_holds_each_unlisted_typed_subject_once() -> None:
    data = _ttl("ex:a a ex:A, ex:B, ex:C . ex:z a ex:A . ex:d a ex:D, ex:E .")
    section = _breadth(data, distribution_limit=1)
    assert [_short(row["class"]) for row in section["classes"]] == ["A"]
    assert section["other"]["count"] == 1
    assert section["truncated"] is True


def test_a_single_declared_domain_agrees_with_the_zero_value_rate() -> None:
    data = PEOPLE + _ttl('ex:e a ex:Employee ; ex:badge "1" . ex:f a ex:Employee .')
    for reasoning in ("asserted", "rdfs"):
        profile = _profile(data, reasoning=reasoning)
        cells = _cells(profile["graph"]["class_property_coverage"])
        for name, domain in (("name", "Person"), ("badge", "Employee")):
            term = next(t for t in profile["terms"] if t["term"] == str(EX[name]))
            with_value, total, rate, declared = cells[domain, name]
            assert declared is True
            assert total == term["domain_subject_count"]
            assert total - with_value == term["zero_value_subject_count"]
            assert rate == pytest.approx(1 - term["zero_value_rate"])


def test_blank_node_instances_count() -> None:
    data = _ttl('[] a ex:Person ; ex:name "x" . [] a ex:Person .')
    assert _cells(_coverage(data))["Person", "name"][:2] == (1, 2)


def test_the_command_line_shapes_reach_the_main_and_the_per_graph_profiles(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "o.ttl").write_text(PREFIXES, encoding="utf-8")
    (tmp_path / "d.trig").write_text(PREFIXES + 'ex:g { ex:a a ex:Person ; ex:p "1" . }', encoding="utf-8")
    shapes = "ex:S sh:targetClass ex:Person ; sh:property [ sh:path ex:p ], [ sh:path ex:q ] ."
    (tmp_path / "s.ttl").write_text(PREFIXES + shapes, encoding="utf-8")
    arguments = ["population", "--ontology", str(tmp_path / "o.ttl"), "--data", str(tmp_path / "d.trig"), "--no-terms"]
    assert main([*arguments, "--shapes", str(tmp_path / "s.ttl")]) == 0
    result = json.loads(capsys.readouterr().out)
    expected = {("Person", "p"): (1, 1, 1.0, True), ("Person", "q"): (0, 1, 0.0, True)}
    assert _cells(result["graph"]["class_property_coverage"]) == expected
    per_graph = result["provenance"]["graphs"][str(EX.g)]["profile"]["graph"]["class_property_coverage"]
    assert _cells(per_graph) == expected


def test_a_thing_and_a_resource_domain_reach_every_class() -> None:
    ontology = _ttl("ex:t rdfs:domain owl:Thing . ex:r rdfs:domain rdfs:Resource .")
    assert _cells(_coverage(_ttl("ex:a a ex:Person ."), ontology)) == {
        ("Person", "r"): (0, 1, 0.0, True),
        ("Person", "t"): (0, 1, 0.0, True),
    }


def test_a_deprecated_property_known_only_from_a_shape_gets_no_column() -> None:
    ontology = _ttl("ex:old owl:deprecated true .")
    shapes = _ttl("ex:S sh:targetClass ex:Person ; sh:property [ sh:path ex:old ] .")
    data = _ttl("ex:a a ex:Person .")
    assert _coverage(data, ontology, shapes)["properties"] == []
    assert _coverage(data, ontology, shapes, include_deprecated=True)["properties"] == [str(EX.old)]
    used = _ttl('ex:a a ex:Person ; ex:old "1" .')
    assert _cells(_coverage(used, ontology, shapes))["Person", "old"] == (1, 1, 1.0, True)


@pytest.mark.parametrize("graphs", [1, 7])
def test_the_shapes_are_read_once_however_many_named_graphs_there_are(
    graphs: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads: list[Graph] = []
    real = population.properties_by_target_class

    def counting(shapes: Graph) -> dict[URIRef, set[URIRef]]:
        reads.append(shapes)
        return real(shapes)

    monkeypatch.setattr(population, "properties_by_target_class", counting)
    dataset = Dataset()
    for index in range(graphs):
        dataset.graph(EX[f"g{index}"]).add((EX[f"a{index}"], RDF.type, EX.Person))
    shapes = _ttl("ex:S sh:targetClass ex:Person ; sh:property [ sh:path ex:p ] .")
    result = profile_named_graphs(Graph(), dataset, shapes=shapes)
    assert len(reads) == 1
    for entry in result["graphs"].values():
        assert _cells(entry["profile"]["graph"]["class_property_coverage"]) == {("Person", "p"): (0, 1, 0.0, True)}


def test_only_the_pairs_listed_are_visited(monkeypatch: pytest.MonkeyPatch) -> None:
    """With a large limit, visiting every row against every column is quadratic although the matrix is sparse."""
    asked = 0
    real = DeclaredProperties.declared

    def counting(self: DeclaredProperties, prop: URIRef, named: set[URIRef]) -> bool | None:
        nonlocal asked
        asked += 1
        return real(self, prop, named)

    monkeypatch.setattr(DeclaredProperties, "declared", counting)
    data = _graph(
        *(t for i in range(50) for t in ((EX[f"s{i}"], RDF.type, EX[f"C{i}"]), (EX[f"s{i}"], EX[f"p{i}"], EX.o)))
    )
    section = _coverage(data, Graph(), distribution_limit=1000)
    assert len(section["properties"]) == 50
    assert asked == len(section["pairs"]) == 50


@pytest.mark.filterwarnings("ignore:Serializing weird numerical:UserWarning")  # rdflib, labelling the ill-formed shape
@pytest.mark.parametrize("count", ['"sNaN"^^xsd:decimal', '"-sNaN1"^^xsd:decimal', '"NaN"^^xsd:decimal'])
def test_a_malformed_max_count_does_not_stop_the_profile(count: str, tmp_path: Path) -> None:
    """A signalling NaN raises on comparison. The ill-formed shape belongs in the ``shapes`` section's ``error``."""
    text = PREFIXES + "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
    (tmp_path / "o.ttl").write_text(PREFIXES, encoding="utf-8")
    (tmp_path / "d.ttl").write_text(PREFIXES + 'ex:a a ex:Person ; ex:p "1" .', encoding="utf-8")
    shape = f"ex:S sh:targetClass ex:Person ; sh:property [ sh:path ex:p ; sh:maxCount {count} ] ."
    (tmp_path / "s.ttl").write_text(text + shape, encoding="utf-8")
    options = ProfileOptions(shapes_path=tmp_path / "s.ttl")
    profile = profile_files(tmp_path / "o.ttl", tmp_path / "d.ttl", options=options)
    assert _cells(profile["graph"]["class_property_coverage"])["Person", "p"] == (1, 1, 1.0, True)
    assert profile["shapes"]["error"].startswith("shacl_validation_failed")


def test_a_shape_shared_by_many_targeted_shapes_is_read_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A walk from every targeted shape reads a chain of ``sh:node`` shapes quadratically often."""
    read: list[object] = []
    real = shapes_module._deactivation  # pyright: ignore[reportPrivateUsage]

    def counting(shapes: Graph, shape: Any) -> str:
        read.append(shape)
        return real(shapes, shape)

    monkeypatch.setattr(shapes_module, "_deactivation", counting)
    text = "".join(
        f"ex:S{i} sh:targetClass ex:C{i % 2} ; sh:node ex:S{i + 1} ; sh:property [ sh:path ex:p{i} ] . "
        for i in range(30)
    )
    named = shapes_module.properties_by_target_class(_ttl(text))
    assert named == {EX.C0: {EX[f"p{i}"] for i in range(30)}, EX.C1: {EX[f"p{i}"] for i in range(1, 30)}}
    assert len(read) == len(set(read))
