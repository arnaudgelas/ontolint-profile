"""Population profiling for local RDF snapshots.

The functions in this module describe observed data. They intentionally do not
assign a quality score or infer that an unused ontology term is a defect.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from rdflib import Graph, RDF, RDFS, URIRef
from rdflib.namespace import OWL

_PROPERTY_TYPES = frozenset(
    {
        RDF.Property,
        OWL.ObjectProperty,
        OWL.DatatypeProperty,
        OWL.AnnotationProperty,
        OWL.FunctionalProperty,
        OWL.InverseFunctionalProperty,
        OWL.SymmetricProperty,
        OWL.TransitiveProperty,
        OWL.AsymmetricProperty,
        OWL.IrreflexiveProperty,
        OWL.ReflexiveProperty,
    }
)


@dataclass(frozen=True)
class PopulationProfile:
    """A descriptive profile of one ontology and one RDF data snapshot."""

    ontology_triples: int
    data_triples: int
    data_subjects: int
    data_predicates: int
    data_objects: int
    declared_classes: tuple[str, ...]
    declared_properties: tuple[str, ...]
    observed_classes: tuple[str, ...]
    observed_predicates: tuple[str, ...]
    unused_classes: tuple[str, ...]
    unused_properties: tuple[str, ...]
    undeclared_classes: tuple[str, ...]
    undeclared_predicates: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        """Return stable JSON-compatible data."""
        return asdict(self)


def _uris(values: Any) -> set[URIRef]:
    return {value for value in values if isinstance(value, URIRef)}


def _declared_terms(ontology: Graph) -> tuple[set[URIRef], set[URIRef]]:
    classes = _uris(ontology.subjects(RDF.type, OWL.Class)) | _uris(ontology.subjects(RDF.type, RDFS.Class))
    properties: set[URIRef] = set()
    for property_type in _PROPERTY_TYPES:
        properties.update(_uris(ontology.subjects(RDF.type, property_type)))
    properties.update(_uris(ontology.subjects(RDFS.domain)))
    properties.update(_uris(ontology.subjects(RDFS.range)))
    return classes, properties


def _sorted_terms(values: set[URIRef]) -> tuple[str, ...]:
    return tuple(sorted(str(value) for value in values))


def profile_population(ontology: Graph, data: Graph) -> PopulationProfile:
    """Build a descriptive population profile from two parsed RDF graphs."""
    declared_classes, declared_properties = _declared_terms(ontology)
    observed_classes = _uris(data.objects(None, RDF.type))
    observed_predicates = _uris(data.predicates()) - {RDF.type}

    return PopulationProfile(
        ontology_triples=len(ontology),
        data_triples=len(data),
        data_subjects=len({subject for subject in data.subjects()}),
        data_predicates=len(observed_predicates),
        data_objects=len({obj for obj in data.objects()}),
        declared_classes=_sorted_terms(declared_classes),
        declared_properties=_sorted_terms(declared_properties),
        observed_classes=_sorted_terms(observed_classes),
        observed_predicates=_sorted_terms(observed_predicates),
        unused_classes=_sorted_terms(declared_classes - observed_classes),
        unused_properties=_sorted_terms(declared_properties - observed_predicates),
        undeclared_classes=_sorted_terms(observed_classes - declared_classes),
        undeclared_predicates=_sorted_terms(observed_predicates - declared_properties),
    )


def profile_files(ontology_path: Path, data_path: Path, *, format: str = "json") -> dict[str, Any] | str:
    """Load RDF files and return JSON-compatible data or a compact text report."""
    ontology = Graph().parse(ontology_path)
    data = Graph().parse(data_path)
    profile = profile_population(ontology, data)
    if format == "json":
        return profile.as_dict()
    if format == "text":
        return "\n".join(
            [
                f"ontology triples: {profile.ontology_triples}",
                f"data triples: {profile.data_triples}",
                f"data subjects: {profile.data_subjects}",
                f"data predicates: {profile.data_predicates}",
                f"data objects: {profile.data_objects}",
                f"unused classes: {len(profile.unused_classes)}",
                f"unused properties: {len(profile.unused_properties)}",
                f"undeclared classes: {len(profile.undeclared_classes)}",
                f"undeclared predicates: {len(profile.undeclared_predicates)}",
            ]
        )
    raise ValueError(f"unsupported format: {format}")

