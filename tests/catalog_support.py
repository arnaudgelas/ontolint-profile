"""Builds a deliberately rich set of outputs and flattens their key paths, for the metric catalog check.

A *path* is a tuple of keys. Dictionary keys that name data (IRIs, sources, properties) are real keys in the output,
so a catalog pattern matches them with ``*``; list elements are written ``[]``.
"""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from rdflib import Graph

from ontolint_profile import ProfileOptions, profile_files, profile_snapshot
from ontolint_profile.adapters import Projection, SnapshotDeclaration, SparqlAdapter
from ontolint_profile.diff import diff_profiles, regression_report
from ontolint_profile.identity import IdentityConfig
from ontolint_profile.population import PopulationProfile

PREFIXES = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
    "@prefix e: <https://e.test/> .\n"
)
ONTOLOGY = (
    PREFIXES
    + """
<https://e.test/onto> owl:imports <https://e.test/imported> .
e:Person a owl:Class . e:Employee a owl:Class ; rdfs:subClassOf e:Person .
e:Org a owl:Class . e:Unused a owl:Class . e:Abstract a owl:Class .
e:Old a owl:Class ; owl:deprecated true . e:Cat a owl:Class . e:Dog a owl:Class ; owl:disjointWith e:Cat .
e:name a owl:DatatypeProperty ; rdfs:domain e:Person ; rdfs:range xsd:string .
e:age a owl:DatatypeProperty ; rdfs:range xsd:integer .
e:level a owl:DatatypeProperty ; rdfs:range xsd:unsignedByte .
e:seen a owl:DatatypeProperty .
e:note a owl:AnnotationProperty .
e:worksFor a owl:ObjectProperty ; rdfs:domain e:Employee ; rdfs:range e:Org .
e:parentOf a owl:ObjectProperty ; owl:inverseOf e:childOf .
e:knows a owl:SymmetricProperty .
e:ident a owl:DatatypeProperty , owl:FunctionalProperty .
e:ghostProp a owl:ObjectProperty ; rdfs:domain e:Person .
"""
)
G_CRM, G_REG = "https://g.test/crm", "https://g.test/registry"
CRM = """
e:alice a e:Employee , e:Dog , e:Cat ; e:name "Alice" , "alice " ; e:age 30 ; e:worksFor e:acme ;
    e:ident "A-1" , "A-2" ; e:knows e:bob ; e:parentOf e:carol ; e:seen "2026-01-01T10:00:00Z"^^xsd:dateTime ;
    e:level "300"^^xsd:unsignedByte ; owl:sameAs e:alice2 , <https://other.test/alice> ; e:note "n" ;
    e:link <https://e.test/a/b/../c> , <HTTP://E.test:80/a/c> , <https://e.test/gone> ; e:address [ e:city "Paris" ] .
e:acme a e:Org .
e:alice2 owl:sameAs e:alice ; e:name "Alice" .
e:bob a e:Person ; e:name "Bob" ; e:age "abc"^^xsd:integer ; e:knows e:alice ;
    e:seen "2026-01-01T10:00:00"^^xsd:dateTime .
"""
REG = """
e:carol a e:Person , e:Old ; e:name "Carol" ; e:age "7" ; e:childOf e:alice ; e:worksFor e:acme ; e:ident "C-1" .
e:dave e:unknownProp e:acme ; e:name "Alice" , "paris" .
e:erin a e:Person ; e:name "Alice" ; e:ident "A-1" .
"""
TRIG = f"{PREFIXES}\n<{G_CRM}> {{ {CRM} }}\n<{G_REG}> {{ {REG} }}\n"
SHAPES = (
    PREFIXES
    + """
e:PersonShape a sh:NodeShape ; sh:targetClass e:Person ;
    sh:property [ sh:path e:name ; sh:minCount 1 ; sh:maxCount 1 ] ;
    sh:property [ sh:path e:age ; sh:datatype xsd:integer ] .
e:GhostShape a sh:NodeShape ; sh:targetClass e:Nope ; sh:property [ sh:path e:name ; sh:minCount 1 ] .
e:SparqlShape a sh:NodeShape ; sh:targetClass e:Org ; sh:sparql [ sh:select "SELECT $this WHERE { }" ] .
e:ScriptShape a sh:NodeShape ; sh:targetClass e:Org ; sh:js [ sh:jsFunctionName "f" ] .
"""
)
MANIFEST = {
    "pipeline_version": "pipe-7",
    "mapping_version": "m-3",
    "sources": [
        {
            "name": "crm", "records_read": 10, "records_accepted": 8, "records_rejected": 2, "records_zero_triples": 1,
            "records_partially_mapped": 1, "triples_generated": 30, "rejection_reasons": {"bad id": 1, "no name": 1},
        },
        {"name": "registry", "records_read": 5, "records_accepted": 5, "records_rejected": 0, "triples_generated": 12},
    ],
}  # fmt: skip
FIXED = datetime(2026, 1, 1, tzinfo=UTC)
SOURCE_MAP = {G_CRM: "crm", G_REG: "registry"}
IDENTITY = IdentityConfig(
    identifier_properties=frozenset({"https://e.test/ident"}),
    fingerprint_properties=frozenset({"https://e.test/name"}),
    local_authorities=frozenset({"https://e.test"}),
)


def _options(tmp: Path, **overrides: Any) -> ProfileOptions:
    values: dict[str, Any] = {
        "reasoning": "rdfs",
        "source_map": SOURCE_MAP,
        "shapes_path": tmp / "shapes.ttl",
        "manifest_path": tmp / "manifest.json",
        "abstract_terms": frozenset({"https://e.test/Abstract"}),
        "identity": IDENTITY,
        "source_system": "crm-export",
        "tenant": "acme",
        "pipeline_version": "pipe-7",
        "dataset_version": "2026.1",
        "time_window": (FIXED, datetime(2026, 1, 31, tzinfo=UTC)),
        "top_k": 3,
        "terms_limit": 40,
    }
    values.update(overrides)
    return ProfileOptions(**values)


def _write(tmp: Path, data: str) -> Path:
    (tmp / "o.ttl").write_text(ONTOLOGY)
    (tmp / "shapes.ttl").write_text(SHAPES)
    (tmp / "manifest.json").write_text(json.dumps(MANIFEST))
    path = tmp / "d.trig"
    path.write_text(data)
    return path


def rich_profile(tmp: Path, *, extra: str = "", **overrides: Any) -> dict[str, Any]:
    data = _write(tmp, TRIG.replace(f"<{G_REG}> {{", f"<{G_REG}> {{ {extra}"))
    return profile_files(tmp / "o.ttl", data, observed_at=FIXED, options=_options(tmp, **overrides))


def snapshot_profile(tmp: Path, endpoint: str) -> dict[str, Any]:
    (tmp / "o.ttl").write_text(ONTOLOGY)
    adapter = SparqlAdapter(endpoint=endpoint, page_size=4, limit=9)
    return profile_snapshot(tmp / "o.ttl", adapter, observed_at=FIXED).as_dict()


class ProjectingAdapter:
    """An adapter for a store that holds no RDF, as another package would write it."""

    def __init__(self, projection: Projection | None) -> None:
        self.projection = projection

    def fetch(self) -> tuple[Graph, SnapshotDeclaration]:
        graph = Graph().parse(data=PREFIXES + 'e:n1 a e:Person ; e:name "A" , "B" .', format="turtle")
        declaration = SnapshotDeclaration(
            adapter="opencypher",
            endpoint="bolt://store.test:7687/people",
            pagination={"method": "stream", "page_size": None, "pages_fetched": 2},
            consistency="snapshot_isolated",
            inference="none",
            timeout_s=5.0,
            sampling=None,
            completeness="complete",
            named_graph=None,
            started_at=FIXED.isoformat(),
            finished_at=FIXED.isoformat(),
            triples_fetched=len(graph),
            projection=self.projection,
        )
        return graph, declaration


def projected_profile(tmp: Path, projection: Projection | None) -> PopulationProfile:
    (tmp / "o.ttl").write_text(ONTOLOGY)
    return profile_snapshot(tmp / "o.ttl", ProjectingAdapter(projection), observed_at=FIXED)


def flat_profile(tmp: Path) -> dict[str, Any]:
    """A plain Turtle run with no hierarchy and no optional section: the paths the rich sample never takes."""
    (tmp / "flat-o.ttl").write_text(PREFIXES + "e:Person a owl:Class . e:name a owl:DatatypeProperty .")
    (tmp / "flat-d.ttl").write_text(PREFIXES + 'e:a a e:Person ; e:name "A" .')
    (tmp / "flat-m.json").write_text(json.dumps(MANIFEST))
    options = ProfileOptions(identity=IdentityConfig(), manifest_path=tmp / "flat-m.json")
    return profile_files(tmp / "flat-o.ttl", tmp / "flat-d.ttl", observed_at=FIXED, options=options)


def broken_shapes_profile(tmp: Path) -> dict[str, Any]:
    """A shapes graph pyshacl rejects, so validation fails."""
    data = _write(tmp, TRIG)
    (tmp / "broken.ttl").write_text(
        PREFIXES + 'e:S a sh:NodeShape ; sh:targetClass e:Person ; sh:property [ sh:path e:name ; sh:minCount "x" ] .'
    )
    return profile_files(tmp / "o.ttl", data, observed_at=FIXED, options=_options(tmp, shapes_path=tmp / "broken.ttl"))


def rich_outputs(tmp: Path, endpoint: str) -> dict[str, Any]:
    """Every kind of output the tool produces, keyed by the command it comes from."""
    before = rich_profile(tmp)
    after = rich_profile(
        tmp,
        extra="e:frank a e:Person ; e:name 'Frank' ; e:newProp e:acme .",
        pipeline_version="pipe-8",
        dataset_version="2026.2",
    )
    asserted = rich_profile(tmp, reasoning="asserted")
    refused = diff_profiles(copy.deepcopy(before), copy.deepcopy(asserted))
    paged = rich_profile(tmp, terms_limit=2)
    flat = flat_profile(tmp)
    return {
        "population": before,
        "population_live": snapshot_profile(tmp, endpoint),
        "population_projected": projected_profile(tmp, Projection("labeled_property_graph", 1, 2, 3)).as_dict(),
        "diff": diff_profiles(copy.deepcopy(before), copy.deepcopy(after)),
        "diff_refused": refused,
        "regression": regression_report([copy.deepcopy(p) for p in (before, after, asserted)]),
        "population_flat": flat,
        "population_broken_shapes": broken_shapes_profile(tmp),
        "diff_paged": diff_profiles(copy.deepcopy(before), copy.deepcopy(paged)),
        "diff_without_provenance": diff_profiles(copy.deepcopy(flat), copy.deepcopy(flat)),
        "diff_without_semantic": diff_profiles({"context": flat["context"]}, {"context": flat["context"]}),
        "regression_paged": regression_report([copy.deepcopy(p) for p in (before, paged)]),
    }


def flatten(value: Any, prefix: tuple[str, ...] = ()) -> set[tuple[str, ...]]:
    """Leaf key paths. An empty container is itself a leaf, so that an empty list still has to be documented."""
    if isinstance(value, dict) and value:
        return {
            path for key, child in cast("dict[Any, Any]", value).items() for path in flatten(child, (*prefix, str(key)))
        }
    if isinstance(value, (list, tuple)) and value:
        return {path for child in cast("list[Any]", value) for path in flatten(child, (*prefix, "[]"))}
    return {prefix}


def paths_by_output(outputs: dict[str, Any]) -> dict[str, set[tuple[str, ...]]]:
    return {name: flatten(json.loads(json.dumps(value, default=str))) for name, value in outputs.items()}
