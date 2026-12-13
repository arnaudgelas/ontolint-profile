"""Population profiling for local RDF snapshots.

The functions in this module describe observed data. They intentionally do not
assign a quality score or infer that an unused ontology term is a defect.

Scope of this snapshot profiler (see docs/population-metrics.md, Phase 1): asserted
triples of the provided graphs only. No reasoning, no import resolution, no
domain/range evaluation. Statuses therefore never include ``observed_invalid``.
"""

from __future__ import annotations

import hashlib
import logging
import typing
from collections import Counter, defaultdict
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, overload

from rdflib import RDF, RDFS, BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL
from rdflib.term import Node
from rdflib.util import guess_format

from ._version import SCHEMA_VERSION, __version__
from .datatypes import profile_literals
from .domain_range import evaluate_domain_range
from .hierarchy import analyze_hierarchy
from .reasoning import Mode, inferred_type_counts, type_index
from .stats import percentile, summarize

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
_XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"


@dataclass(frozen=True)
class InputInfo:
    """Identity of one parsed input. ``digest`` is ``None`` when the bytes are unknown."""

    identifier: str | None = None
    digest: str | None = None
    format: str | None = None


@dataclass(frozen=True)
class ObservationContext:
    """What the caller knows about the observation. Nothing is invented when absent."""

    ontology: InputInfo = field(default_factory=InputInfo)
    dataset: InputInfo = field(default_factory=InputInfo)
    observed_at: datetime | None = None


@dataclass(frozen=True)
class ProfileOptions:
    """Report-shaping options. They never change the measured numbers."""

    include_deprecated: bool = False
    include_terms: bool = True
    reasoning: Mode = "asserted"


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
    context: dict[str, Any] = field(default_factory=dict)
    graph: dict[str, Any] = field(default_factory=dict)
    terms: tuple[dict[str, Any], ...] = ()
    semantic: dict[str, Any] = field(default_factory=dict)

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
    properties.discard(RDF.type)
    return classes, properties


def _sorted_terms(values: set[URIRef]) -> tuple[str, ...]:
    return tuple(sorted(str(value) for value in values))


def _ratio(numerator: int, denominator: int) -> float | None:
    """A rate is undefined (``None``) when its denominator is empty; never 0 or infinity."""
    return numerator / denominator if denominator else None


def _deprecated(ontology: Graph, terms: set[URIRef]) -> set[URIRef]:
    flagged = set()
    for term in terms:
        value = ontology.value(term, OWL.deprecated)
        if isinstance(value, Literal) and value.toPython() is True:
            flagged.add(term)
    return flagged


@dataclass
class _PropertyStats:
    per_subject: Counter[Node] = field(default_factory=Counter)
    objects: set[Node] = field(default_factory=set)
    literals: int = 0
    resources: int = 0
    datatypes: Counter[str] = field(default_factory=Counter)
    languages: Counter[str] = field(default_factory=Counter)

    def add(self, subject: Node, obj: Node) -> None:
        self.per_subject[subject] += 1
        self.objects.add(obj)
        if isinstance(obj, Literal):
            self.literals += 1
            self._add_literal(obj)
        else:
            self.resources += 1

    def _add_literal(self, literal: Literal) -> None:
        if literal.language:
            self.datatypes[str(RDF.langString)] += 1
            self.languages[literal.language] += 1
        else:  # RDF 1.1: a plain literal is xsd:string
            self.datatypes[str(literal.datatype) if literal.datatype else _XSD_STRING] += 1

    @property
    def assertions(self) -> int:
        return self.literals + self.resources


@dataclass
class _Scan:
    triples: int = 0
    uri_objects: int = 0
    literal_objects: int = 0
    blank_objects: int = 0
    self_loops: int = 0
    out_degree: Counter[Node] = field(default_factory=Counter)
    in_degree: Counter[Node] = field(default_factory=Counter)
    objects: set[Node] = field(default_factory=set)
    typed_subjects: set[Node] = field(default_factory=set)
    class_subjects: defaultdict[URIRef, set[Node]] = field(default_factory=lambda: defaultdict(set))
    class_assertions: Counter[URIRef] = field(default_factory=Counter)
    properties: defaultdict[URIRef, _PropertyStats] = field(default_factory=lambda: defaultdict(_PropertyStats))

    def add(self, subject: Node, predicate: Node, obj: Node) -> None:
        self.triples += 1
        self.out_degree[subject] += 1
        self.objects.add(obj)
        self._count_object(subject, obj)
        if predicate == RDF.type:
            self._add_type(subject, obj)
        elif isinstance(predicate, URIRef):
            self.properties[predicate].add(subject, obj)

    def _count_object(self, subject: Node, obj: Node) -> None:
        if isinstance(obj, Literal):
            self.literal_objects += 1
            return
        if isinstance(obj, BNode):
            self.blank_objects += 1
        else:
            self.uri_objects += 1
        self.in_degree[obj] += 1
        if subject == obj:
            self.self_loops += 1

    def _add_type(self, subject: Node, obj: Node) -> None:
        self.typed_subjects.add(subject)
        if isinstance(obj, URIRef):
            self.class_subjects[obj].add(subject)
            self.class_assertions[obj] += 1


def _scan(data: Graph) -> _Scan:
    scan = _Scan()
    for subject, predicate, obj in data:
        scan.add(subject, predicate, obj)
    return scan


def _graph_shape(scan: _Scan) -> dict[str, Any]:
    subjects = len(scan.out_degree)
    typed = len(scan.typed_subjects)
    resource_objects = scan.uri_objects + scan.blank_objects
    out_values = list(scan.out_degree.values())
    threshold = percentile(out_values, 99)
    return {
        "triples": scan.triples,
        "subjects": subjects,
        "predicates": len(scan.properties),
        "objects": len(scan.objects),
        "typed_subjects": typed,
        "untyped_subjects": subjects - typed,
        "typed_entity_rate": _ratio(typed, subjects),
        "untyped_entity_rate": _ratio(subjects - typed, subjects),
        "uri_object_triples": scan.uri_objects,
        "literal_object_triples": scan.literal_objects,
        "blank_object_triples": scan.blank_objects,
        "literal_to_resource_ratio": _ratio(scan.literal_objects, resource_objects),
        "blank_node_object_ratio": _ratio(scan.blank_objects, scan.triples),
        "self_loops": scan.self_loops,
        "out_degree": summarize(out_values),
        "in_degree": summarize(scan.in_degree.values()),
        "out_degree_tail": {
            "hub_threshold": threshold,
            "entities_above_p99": sum(1 for value in out_values if threshold is not None and value > threshold),
        },
    }


def _status(*, declared: bool, observed: bool, excluded: bool) -> str:
    if observed:
        return "observed_valid" if declared else "observed_unknown"
    return "excluded_by_scope" if excluded else "not_observed"


def _class_term(term: URIRef, scan: _Scan, *, declared: bool, deprecated: bool, excluded: bool) -> dict[str, Any]:
    count = scan.class_assertions[term]
    return {
        "term": str(term),
        "kind": "class",
        "declared": declared,
        "deprecated": deprecated,
        "assertion_count": count,
        "distinct_entity_count": len(scan.class_subjects.get(term, ())),
        "inferred_count": 0,
        "status": _status(declared=declared, observed=count > 0, excluded=excluded),
    }


def _property_term(
    term: URIRef, stats: _PropertyStats | None, *, declared: bool, deprecated: bool, excluded: bool
) -> dict[str, Any]:
    stats = stats or _PropertyStats()
    per_subject = list(stats.per_subject.values())
    return {
        "term": str(term),
        "kind": "property",
        "declared": declared,
        "deprecated": deprecated,
        "assertion_count": stats.assertions,
        "distinct_subject_count": len(stats.per_subject),
        "distinct_object_count": len(stats.objects),
        "literal_count": stats.literals,
        "resource_count": stats.resources,
        "inferred_count": 0,
        "values_per_subject": summarize(per_subject),
        "single_value_subject_count": sum(1 for v in per_subject if v == 1),
        "multi_value_subject_count": sum(1 for v in per_subject if v > 1),
        "datatypes": dict(sorted(stats.datatypes.items())),
        "languages": dict(sorted(stats.languages.items())),
        "status": _status(declared=declared, observed=stats.assertions > 0, excluded=excluded),
    }


def _term_inventory(
    scan: _Scan,
    declared: tuple[set[URIRef], set[URIRef]],
    deprecated: set[URIRef],
    include_deprecated: bool,
    inferred: dict[URIRef, int],
) -> tuple[dict[str, Any], ...]:
    declared_classes, declared_properties = declared

    def excluded(term: URIRef) -> bool:
        return term in deprecated and not include_deprecated

    records = [
        {
            **_class_term(
                term,
                scan,
                declared=term in declared_classes,
                deprecated=term in deprecated,
                excluded=excluded(term),
            ),
            "inferred_count": inferred.get(term, 0),
        }
        for term in declared_classes | set(scan.class_assertions) | set(inferred)
    ]
    records += [
        _property_term(
            term,
            scan.properties.get(term),
            declared=term in declared_properties,
            deprecated=term in deprecated,
            excluded=excluded(term),
        )
        for term in declared_properties | set(scan.properties)
    ]
    return tuple(sorted(records, key=lambda r: (r["kind"], r["term"])))


def _context_dict(ontology: Graph, context: ObservationContext, mode: Mode) -> dict[str, Any]:
    observed_at = context.observed_at
    return {
        "schema_version": SCHEMA_VERSION,
        "profiler_version": __version__,
        "observed_at": observed_at.isoformat() if observed_at else None,
        "ontology": asdict(context.ontology),
        "dataset": asdict(context.dataset),
        "reasoning": "none" if mode == "asserted" else mode,
        "data_status": "asserted" if mode == "asserted" else "asserted_and_inferred",
        "imports_followed": False,
        "unresolved_imports": sorted(str(o) for o in _uris(ontology.objects(None, OWL.imports))),
        "named_graph_scope": "single_graph",
        "sample": None,
        "completeness": "complete_input",
        "excluded_predicates": [str(RDF.type)],
    }


@contextmanager
def _quiet_rdflib() -> Generator[None]:
    """rdflib logs a traceback per ill-typed literal; those are counted in the profile instead."""
    logger = logging.getLogger("rdflib")
    previous = logger.level
    logger.setLevel(logging.CRITICAL)
    try:
        yield
    finally:
        logger.setLevel(previous)


def _semantic(ontology: Graph, data: Graph, mode: Mode) -> dict[str, Any]:
    types = type_index(ontology, data, mode=mode)
    with _quiet_rdflib():
        literals = profile_literals(data)
    return {
        "mode": mode,
        "domain_range": evaluate_domain_range(ontology, data, types),
        "literals": literals,
        "hierarchy": analyze_hierarchy(ontology, data, types),
    }


def profile_population(  # noqa: PLR0913
    ontology: Graph,
    data: Graph,
    *,
    context: ObservationContext | None = None,
    include_deprecated: bool = False,
    include_terms: bool = True,
    reasoning: Mode = "asserted",
) -> PopulationProfile:
    """Build a descriptive population profile from two parsed RDF graphs.

    Deprecated terms are excluded from the ``unused_*`` lists unless ``include_deprecated``.
    """
    if reasoning not in ("asserted", "rdfs"):
        raise ValueError(f"unsupported reasoning mode: {reasoning!r}")
    declared_classes, declared_properties = _declared_terms(ontology)
    deprecated = _deprecated(ontology, declared_classes | declared_properties)
    scan = _scan(data)
    observed_classes = set(scan.class_assertions)
    observed_predicates = set(scan.properties)
    skipped = set() if include_deprecated else deprecated

    return PopulationProfile(
        ontology_triples=len(ontology),
        data_triples=len(data),
        data_subjects=len(scan.out_degree),
        data_predicates=len(observed_predicates),
        data_objects=len(scan.objects),
        declared_classes=_sorted_terms(declared_classes),
        declared_properties=_sorted_terms(declared_properties),
        observed_classes=_sorted_terms(observed_classes),
        observed_predicates=_sorted_terms(observed_predicates),
        unused_classes=_sorted_terms(declared_classes - observed_classes - skipped),
        unused_properties=_sorted_terms(declared_properties - observed_predicates - skipped),
        undeclared_classes=_sorted_terms(observed_classes - declared_classes),
        undeclared_predicates=_sorted_terms(observed_predicates - declared_properties),
        context=_context_dict(ontology, context or ObservationContext(), reasoning),
        graph=_graph_shape(scan),
        terms=_term_inventory(
            scan,
            (declared_classes, declared_properties),
            deprecated,
            include_deprecated,
            inferred_type_counts(ontology, data) if reasoning == "rdfs" else {},
        )
        if include_terms
        else (),
        semantic=_semantic(ontology, data, reasoning),
    )


def _load(path: Path) -> tuple[Graph, InputInfo]:
    raw = path.read_bytes()  # parse the exact bytes that are digested
    rdf_format = guess_format(str(path)) or "turtle"
    with _quiet_rdflib():
        graph = Graph().parse(data=raw, format=rdf_format)
    info = InputInfo(identifier=str(path), digest="sha256:" + hashlib.sha256(raw).hexdigest(), format=rdf_format)
    return graph, info


def _semantic_lines(profile: PopulationProfile) -> list[str]:
    lines: list[str] = []
    for side in ("domain", "range"):
        stats = profile.semantic["domain_range"][side]
        lines += [
            f"{side} compatible: {stats['compatible']}",
            f"{side} incompatible: {stats['incompatible']}",
            f"{side} unknown: {stats['unknown']}",
        ]
    lines.append(f"invalid lexical forms: {profile.semantic['literals']['invalid_lexical_form_count']}")
    return lines


def _text_report(profile: PopulationProfile) -> str:
    shape = profile.graph
    rate = shape["typed_entity_rate"]
    return "\n".join(
        [
            f"ontology triples: {profile.ontology_triples}",
            f"data triples: {profile.data_triples}",
            f"data subjects: {profile.data_subjects}",
            f"data predicates: {profile.data_predicates}",
            f"data objects: {profile.data_objects}",
            f"typed entity rate: {'n/a' if rate is None else f'{rate:.3f}'} "
            f"({shape['typed_subjects']}/{shape['subjects']})",
            f"unused classes: {len(profile.unused_classes)}",
            f"unused properties: {len(profile.unused_properties)}",
            f"undeclared classes: {len(profile.undeclared_classes)}",
            f"undeclared predicates: {len(profile.undeclared_predicates)}",
            f"reasoning: {profile.context['reasoning']}; imports followed: {profile.context['imports_followed']}",
            *_semantic_lines(profile),
        ]
    )


@overload
def profile_files(
    ontology_path: Path,
    data_path: Path,
    *,
    format: typing.Literal["json"] = "json",  # noqa: A002
    observed_at: datetime | None = None,
    options: ProfileOptions | None = None,
) -> dict[str, Any]: ...


@overload
def profile_files(
    ontology_path: Path,
    data_path: Path,
    *,
    format: typing.Literal["text"],  # noqa: A002
    observed_at: datetime | None = None,
    options: ProfileOptions | None = None,
) -> str: ...


def profile_files(
    ontology_path: Path,
    data_path: Path,
    *,
    format: typing.Literal["json", "text"] = "json",  # noqa: A002
    observed_at: datetime | None = None,
    options: ProfileOptions | None = None,
) -> dict[str, Any] | str:
    """Load RDF files and return JSON-compatible data or a compact text report."""
    if format not in {"json", "text"}:
        raise ValueError(f"unsupported format: {format}")
    options = options or ProfileOptions()
    ontology, ontology_info = _load(ontology_path)
    data, data_info = _load(data_path)
    context = ObservationContext(ontology_info, data_info, observed_at or datetime.now(UTC))
    profile = profile_population(
        ontology,
        data,
        context=context,
        include_deprecated=options.include_deprecated,
        include_terms=options.include_terms,
        reasoning=options.reasoning,
    )
    return profile.as_dict() if format == "json" else _text_report(profile)
