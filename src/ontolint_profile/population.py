"""Population profiling for local RDF snapshots.

The functions in this module describe observed data. They intentionally do not
assign a quality score or infer that an unused ontology term is a defect.

Scope of this snapshot profiler (see docs/population-metrics.md, Phase 1): the input's
triples of the provided graphs only. No reasoning, no import resolution, no
domain/range evaluation. Statuses therefore never include ``observed_invalid``.
"""

from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from rdflib import RDF, RDFS, BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL
from rdflib.term import Node

from . import _population_extras as extras
from ._quiet import quiet_loggers
from ._strings import plain_strings
from ._version import SCHEMA_VERSION, __version__
from .datatypes import MAX_SAMPLES, profile_literals
from .domain_range import evaluate_domain_range
from .exclusions import Exclusions
from .hierarchy import analyze_hierarchy
from .identity import IdentityConfig
from .materialization import materialization_evidence
from .reasoning import INPUT_INFERENCE, InputInference, Mode, inferred_type_counts, type_index, unresolved_imports
from .shapes import properties_by_target_class
from .stats import DEFAULT_DISTRIBUTION_LIMIT, percentile, summarize
from .xsd import boolean_value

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


# Relative IRIs must resolve the same way on every machine and from every directory. With no base, rdflib would
# resolve them against the current directory as file:// URIs, which varies by run and leaks local paths. RFC 6761
# reserves .invalid: it can never name a real host, so this placeholder is recognisable and never dereferenceable.
PLACEHOLDER_BASE = "http://base.invalid/"
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")


@dataclass(frozen=True)
class InputInfo:
    """Identity of one parsed input. ``digest`` is ``None`` when the bytes are unknown."""

    identifier: str | None = None
    digest: str | None = None
    format: str | None = None
    version: str | None = None
    base_iri: str | None = None
    base_iri_supplied: bool = False
    container_digest: str | None = field(default=None, kw_only=True)
    """For one named graph of a dataset: the digest of the bytes the dataset was parsed from. ``digest`` stays
    ``None``, the graph has none. It is left out of the output when ``None``."""


@dataclass(frozen=True)
class ObservationContext:
    """What the caller knows about the observation. Nothing is invented when absent."""

    ontology: InputInfo = field(default_factory=InputInfo)
    dataset: InputInfo = field(default_factory=InputInfo)
    observed_at: datetime | None = None
    named_graph_scope: str = "single_graph"
    completeness: str = "complete_input"
    sample: dict[str, Any] | None = None
    snapshot: dict[str, Any] | None = None
    source_system: str | None = field(default=None, kw_only=True)
    tenant: str | None = field(default=None, kw_only=True)
    pipeline_version: str | None = field(default=None, kw_only=True)
    time_window: tuple[datetime | None, datetime | None] | None = field(default=None, kw_only=True)
    named_graph_count: int = field(default=1, kw_only=True)
    input_inference: InputInference = field(default="unknown", kw_only=True)
    exclusions: Exclusions = field(default_factory=Exclusions, kw_only=True)


@dataclass(frozen=True)
class ProfileOptions:
    """Options of one run: how to shape the report, and (``reasoning``, exclusions) which scope to measure."""

    include_deprecated: bool = False
    include_terms: bool = True
    reasoning: Mode = "asserted"
    shapes_path: Path | None = None
    manifest_path: Path | None = None
    source_map: Mapping[str, str] | None = None
    abstract_terms: frozenset[str] = frozenset()
    top_k: int = 10
    terms_offset: int = 0
    terms_limit: int | None = None
    data_base_iri: str | None = None
    ontology_base_iri: str | None = None
    identity: IdentityConfig | None = None
    source_system: str | None = None
    tenant: str | None = None
    pipeline_version: str | None = None
    dataset_version: str | None = None
    time_window: tuple[datetime | None, datetime | None] | None = None
    input_inference: InputInference | None = None
    excluded_namespaces: frozenset[str] = frozenset()
    excluded_predicates: frozenset[str] = frozenset()
    exact_lexical_forms: bool = False
    """True when ``data`` was parsed inside ``xsd.exact_lexical_forms``, so each literal still holds
    the text its author wrote and is judged on it: lower-case ``inf``/``nan`` are then invalid ``xsd:float`` and
    ``xsd:double`` spellings. The default, False, is for a graph the caller parsed: rdflib already rewrote ``INF``,
    ``NaN`` and ``1e400`` to ``inf``/``nan`` there, so those spellings are accepted. ``profile_files`` and
    ``profile_snapshot`` set it themselves for what they parse."""
    distribution_limit: int = DEFAULT_DISTRIBUTION_LIMIT
    """How many entries each capped distribution keeps. Added after 0.3.0, so it comes last: callers that pass
    options by position keep their meaning."""


@dataclass(frozen=True)
class PopulationProfile:
    """A descriptive profile of one ontology and one RDF data snapshot."""

    ontology_triples: int
    declared_classes: tuple[str, ...]
    declared_properties: tuple[str, ...]
    observed_classes: tuple[str, ...]
    observed_predicates: tuple[str, ...]
    unused_classes: tuple[str, ...]
    unused_properties: tuple[str, ...]
    undeclared_classes: tuple[str, ...]
    undeclared_predicates: tuple[str, ...]
    context: dict[str, Any] = field(default_factory=dict[str, Any])
    graph: dict[str, Any] = field(default_factory=dict[str, Any])
    terms: tuple[dict[str, Any], ...] = ()
    semantic: dict[str, Any] = field(default_factory=dict[str, Any])
    shapes: dict[str, Any] | None = None
    provenance: dict[str, Any] | None = None
    manifest: dict[str, Any] | None = None
    adoption: dict[str, Any] = field(default_factory=dict[str, Any])
    top_terms: dict[str, Any] = field(default_factory=dict[str, Any])
    terms_page: dict[str, Any] = field(default_factory=dict[str, Any])
    identity: dict[str, Any] | None = None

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
    flagged: set[URIRef] = set()
    for term in terms:
        values = [v for v in ontology.objects(term, OWL.deprecated) if isinstance(v, Literal)]
        if any(v.toPython() is True or boolean_value(v) for v in values):
            flagged.add(term)
    return flagged


@dataclass
class _PropertyStats:
    per_subject: Counter[Node] = field(default_factory=Counter[Node])
    objects: set[Node] = field(default_factory=set[Node])
    literals: int = 0
    resources: int = 0
    datatypes: Counter[str] = field(default_factory=Counter[str])
    languages: Counter[str] = field(default_factory=Counter[str])

    def add(self, subject: Node, obj: Node) -> None:
        self.per_subject[subject] += 1
        self.objects.add(obj)
        if isinstance(obj, Literal):
            self.literals += 1
            self._add_literal(obj)
        else:
            self.resources += 1

    def _add_literal(self, literal: Literal) -> None:
        self.datatypes[extras.datatype_of(literal)] += 1
        if literal.language:
            self.languages[literal.language] += 1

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
    out_degree: Counter[Node] = field(default_factory=Counter[Node])
    in_degree: Counter[Node] = field(default_factory=Counter[Node])
    objects: set[Node] = field(default_factory=set[Node])
    typed_subjects: set[Node] = field(default_factory=set[Node])
    class_subjects: defaultdict[URIRef, set[Node]] = field(default_factory=lambda: defaultdict(set))
    class_assertions: Counter[URIRef] = field(default_factory=Counter[URIRef])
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
        # Only an IRI class makes a subject typed: it is the only type the type index, the class records and the
        # hierarchy block can use, so every typed count and rate agrees on who is typed.
        if isinstance(obj, URIRef):
            self.typed_subjects.add(subject)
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
            "entities_above_hub_threshold": sum(
                1 for value in out_values if threshold is not None and value > threshold
            ),
        },
    }


def _status(*, declared: bool, observed: bool, excluded: bool) -> str:
    if observed:
        return "observed_valid" if declared else "observed_unknown"
    return "excluded_by_scope" if excluded else "not_observed"


@dataclass(frozen=True)
class _TermEnv:
    scan: _Scan
    ontology: Graph
    declared_classes: set[URIRef]
    declared_properties: set[URIRef]
    deprecated: set[URIRef]
    abstract: set[URIRef]
    include_deprecated: bool
    inferred: dict[URIRef, int]
    inherited: Counter[URIRef]
    analyzer: extras.PropertyAnalyzer
    exclusions: Exclusions

    def excluded(self, term: URIRef) -> bool:
        return term in self.abstract or (term in self.deprecated and not self.include_deprecated)

    def predicate_excluded(self, term: URIRef, *, is_property: bool) -> bool:
        """A property the caller left out of the statistics. A class is never one, whatever its namespace."""
        return is_property and self.exclusions.excludes(term)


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


def _term_meta(term: URIRef, env: _TermEnv, *, declared: bool, count: int, is_property: bool) -> dict[str, Any]:
    types = {t for t in env.ontology.objects(term, RDF.type) if isinstance(t, URIRef)}
    in_data = term in env.scan.out_degree or term in env.scan.objects
    predicate_excluded = env.predicate_excluded(term, is_property=is_property)
    return {
        "eligible": not env.excluded(term) and not predicate_excluded,
        "abstract": term in env.abstract,
        "predicate_excluded": predicate_excluded,
        "annotation_only": is_property and (types & _PROPERTY_TYPES) == {OWL.AnnotationProperty},
        "declared_types": sorted(str(t) for t in types),
        "sources": None,
        "source_assertion_counts": None,
        # A left-out property has no counted assertions by construction, so its mentions say nothing about its use.
        "observed_only_in_metadata": declared and count == 0 and in_data and not predicate_excluded,
    }


def _class_record(term: URIRef, env: _TermEnv) -> dict[str, Any]:
    declared = term in env.declared_classes
    record = _class_term(
        term, env.scan, declared=declared, deprecated=term in env.deprecated, excluded=env.excluded(term)
    )
    record["inferred_count"] = env.inferred.get(term, 0)
    return {
        **record,
        "inherited_entity_count": env.inherited.get(term, 0),
        "usage_rate": extras.ratio(record["distinct_entity_count"], len(env.scan.typed_subjects)),
        "usage_denominator": "typed_subjects",
        **_term_meta(term, env, declared=declared, count=record["assertion_count"], is_property=False),
    }


def _property_record(term: URIRef, env: _TermEnv) -> dict[str, Any]:
    declared = term in env.declared_properties
    stats = env.scan.properties.get(term)
    predicate_excluded = env.predicate_excluded(term, is_property=True)
    record = _property_term(
        term,
        stats,
        declared=declared,
        deprecated=term in env.deprecated,
        excluded=env.excluded(term) or predicate_excluded,
    )
    usage = None if predicate_excluded else extras.ratio(record["distinct_subject_count"], len(env.scan.out_degree))
    return {
        **record,
        "usage_rate": usage,
        "usage_denominator": "subjects",
        **_term_meta(term, env, declared=declared, count=record["assertion_count"], is_property=True),
        **env.analyzer.analyze(term, stats.per_subject if stats else ()),
    }


def _term_inventory(env: _TermEnv) -> tuple[dict[str, Any], ...]:
    records = [
        _class_record(term, env) for term in env.declared_classes | set(env.scan.class_assertions) | set(env.inferred)
    ]
    records += [_property_record(term, env) for term in env.declared_properties | set(env.scan.properties)]
    return tuple(sorted(records, key=lambda r: (r["kind"], r["term"])))


def _input_dict(info: InputInfo) -> dict[str, Any]:
    values = asdict(info)
    if info.container_digest is None:  # only a part of a parsed container has one
        del values["container_digest"]
    return values


def _context_dict(
    ontology: Graph,
    data: Graph,
    context: ObservationContext,
    mode: Mode,
    options: ProfileOptions,
) -> dict[str, Any]:
    observed_at = context.observed_at
    return {
        "schema_version": SCHEMA_VERSION,
        "profiler_version": __version__,
        "observed_at": observed_at.isoformat() if observed_at else None,
        "ontology": {
            **_input_dict(context.ontology),
            "version": context.ontology.version or extras.ontology_version(ontology),
        },
        "dataset": _input_dict(context.dataset),
        "reasoning": "none" if mode == "asserted" else mode,
        "input_inference": context.input_inference,
        "data_status": data_status(context.input_inference, mode),
        "lexical_validation": "exact" if options.exact_lexical_forms else "lenient",
        "distribution_limit": options.distribution_limit,
        "term_selection": {
            "abstract_terms": sorted(options.abstract_terms),
            "include_deprecated": options.include_deprecated,
        },
        "materialization_evidence": materialization_evidence(ontology, data),
        "unresolved_imports": unresolved_imports(ontology),
        "named_graph_scope": context.named_graph_scope,
        "sample": context.sample,
        "completeness": context.completeness,
        "snapshot": context.snapshot,
        "excluded_predicates": context.exclusions.context_predicates(),
        "source_system": context.source_system,
        "tenant": context.tenant,
        "pipeline_version": context.pipeline_version,
        "time_window": _time_window(context.time_window),
        "excluded_namespaces": context.exclusions.context_namespaces(),
    }


_INPUT_STATUS: dict[str, str] = {"none": "asserted", "materialized": "materialized", "unknown": "unknown"}


def _check_input_inference(value: object) -> None:
    if value not in INPUT_INFERENCE:
        raise ValueError(f"unsupported input inference: {value!r}; expected one of {INPUT_INFERENCE}")


def data_status(input_inference: InputInference, mode: Mode) -> str:
    """What the counted triples are: the input's status, plus ``_and_inferred`` when the profiler adds RDFS closure.

    ``asserted`` is reported only when the caller or the adapter declared that the input holds no inferred triples.
    An undeclared input is ``unknown``, never ``asserted``: inferred data must not be reported as asserted.
    """
    _check_input_inference(input_inference)
    status = _INPUT_STATUS[input_inference]
    return status if mode == "asserted" else f"{status}_and_inferred"


def _time_window(window: tuple[datetime | None, datetime | None] | None) -> dict[str, str | None] | None:
    if window is None or window == (None, None):
        return None
    start, end = window
    return {"start": start.isoformat() if start else None, "end": end.isoformat() if end else None}


@contextmanager
def quiet_rdflib() -> Generator[None]:
    """rdflib logs a traceback per ill-typed literal; those are counted in the profile instead."""
    with quiet_loggers(("rdflib",), logging.CRITICAL):
        yield


def _has_hierarchy(ontology: Graph) -> bool:
    return any(
        isinstance(s, URIRef) and isinstance(o, URIRef) for s, _, o in ontology.triples((None, RDFS.subClassOf, None))
    )


def _sensitivity_side(asserted: dict[str, Any], inferred: dict[str, Any]) -> dict[str, Any]:
    before, after = asserted["incompatible"], inferred["incompatible"]
    resolved = (
        before - after
    )  # reasoning only adds types, so an incompatible result can only be resolved, never created
    return {
        "incompatible_asserted": before,
        "incompatible_rdfs": after,
        "unknown": asserted["unknown"],  # the same in both modes: see _reasoning_sensitivity
        "resolved_by_subclass_reasoning": resolved,
        "resolved_share": resolved / before if before else None,
    }


def _reasoning_sensitivity(ontology: Graph, data: Graph, *, exact: bool) -> dict[str, Any]:
    """How many 'incompatible' results depend on not having applied ``rdfs:subClassOf``.

    Found on real data: a node typed ``foaf:Person`` using a property whose domain is ``foaf:Agent`` is not a
    violation, but asserted mode cannot see the hierarchy. Reported whichever mode was run, so a reader never has
    to guess how much of a violation rate is an artifact of the reasoning regime.

    Domain and range are evaluated twice, with the input's types and with the closure. ``unknown`` is reported once per
    side: a node is unknown exactly when it has no type, the closure adds classes only to nodes that already have
    one, so both evaluations always agree (``tests/test_metric_fate.py`` checks it on random graphs).
    """
    if not _has_hierarchy(ontology):
        return {
            "status": "not_applicable",
            "reason": "the ontology declares no rdfs:subClassOf axiom between named classes, "
            "so subclass reasoning cannot change any result",
        }
    unresolved = bool(unresolved_imports(ontology))
    asserted, inferred = (
        evaluate_domain_range(
            ontology,
            data,
            type_index(ontology, data, mode=mode),
            imports_unresolved=unresolved,
            exact_lexical_forms=exact,
        )
        for mode in ("asserted", "rdfs")
    )
    return {
        "status": "evaluated",
        "domain": _sensitivity_side(asserted["domain"], inferred["domain"]),
        "range": _sensitivity_side(asserted["range"], inferred["range"]),
    }


def _semantic(ontology: Graph, data: Graph, mode: Mode, *, exact: bool) -> dict[str, Any]:
    types = type_index(ontology, data, mode=mode)
    with quiet_rdflib():
        literals = profile_literals(data, ontology=ontology, exact_lexical_forms=exact)
    return {
        "domain_range": evaluate_domain_range(
            ontology, data, types, imports_unresolved=bool(unresolved_imports(ontology)), exact_lexical_forms=exact
        ),
        "literals": literals,
        "hierarchy": analyze_hierarchy(ontology, data, types),
        "reasoning_sensitivity": _reasoning_sensitivity(ontology, data, exact=exact),
    }


def _resolve_options(
    options: ProfileOptions | None, *, include_deprecated: bool, include_terms: bool, reasoning: Mode
) -> ProfileOptions:
    """``options`` wins over the legacy keywords, which stay for compatibility."""
    resolved = options or ProfileOptions(
        include_deprecated=include_deprecated, include_terms=include_terms, reasoning=reasoning
    )
    if resolved.reasoning not in ("asserted", "rdfs"):
        raise ValueError(f"unsupported reasoning mode: {resolved.reasoning!r}")
    if resolved.terms_offset < 0 or (resolved.terms_limit is not None and resolved.terms_limit < 0):
        raise ValueError("terms_offset and terms_limit must not be negative")
    if resolved.top_k < 0:
        raise ValueError("top_k must not be negative")
    if resolved.input_inference is not None:
        _check_input_inference(resolved.input_inference)
    if resolved.distribution_limit < 0:
        raise ValueError("distribution_limit must not be negative")
    return resolved


def effective_exclusions(context: ObservationContext, options: ProfileOptions) -> Exclusions:
    """What is left out: the context's exclusions and the options', both. Declaring one twice is harmless."""
    return context.exclusions.union(Exclusions(options.excluded_namespaces, options.excluded_predicates))


def _declare_input_inference(context: ObservationContext, declared: InputInference | None) -> ObservationContext:
    """Apply ``ProfileOptions.input_inference`` to the context; two different declarations are an error."""
    _check_input_inference(context.input_inference)
    if declared is None or declared == context.input_inference:
        return context
    if context.input_inference != "unknown":
        raise ValueError(
            f"input inference declared twice: {context.input_inference!r} in the context "
            f"and {declared!r} in the options"
        )
    return replace(context, input_inference=declared)


def _relative_iri_count(data: Graph, context: ObservationContext) -> int | None:
    """IRIs that were relative in the source and resolved against the placeholder base.

    ``None`` when the caller supplied a base (they were resolved before they could be counted) or when the base is
    unknown, which is "not knowable", not zero.
    """
    base = context.dataset.base_iri
    if base is None or context.dataset.base_iri_supplied:
        return None
    return len({term for triple in data for term in triple if isinstance(term, URIRef) and str(term).startswith(base)})


def has_scheme(iri: URIRef) -> bool:
    """Whether ``iri`` starts with a scheme (RFC 3986, section 3.1), as every absolute IRI does."""
    return _SCHEME.match(iri) is not None


def _iris_without_scheme(data: Graph) -> dict[str, Any]:
    """IRIs that are not absolute, datatypes included. N-Triples and N-Quads forbid them; rdflib lets some through."""
    terms = {term.datatype if isinstance(term, Literal) else term for triple in data for term in triple}
    found = sorted(str(iri) for iri in terms if isinstance(iri, URIRef) and not has_scheme(iri))
    return {"count": len(found), "samples": found[:MAX_SAMPLES]}


def _graph_extras(
    data: Graph, context: ObservationContext, inferred: dict[URIRef, int], excluded_triples: int
) -> dict[str, Any]:
    return {
        "named_graph_count": context.named_graph_count,
        "excluded_triple_count": excluded_triples,
        "relative_iri_count": _relative_iri_count(data, context),
        "iris_without_scheme": _iris_without_scheme(data),
        "inferred_triples": sum(inferred.values()),
        "connected_components": extras.connected_components(data),
    }


def _inherited_entity_counts(ontology: Graph, data: Graph) -> Counter[URIRef]:
    """Per class, distinct entities the input types as the class or any subclass (``rdfs:subClassOf`` closure).

    Computed the same way in every reasoning mode, so a reader sees subclass instances without choosing one.
    """
    return Counter(cls for classes in type_index(ontology, data, mode="rdfs").values() for cls in classes)


def _declared_class_entity_rate(scan: _Scan, declared_classes: set[URIRef]) -> float | None:
    entities: set[Node] = set()
    for cls in declared_classes:
        entities |= scan.class_subjects.get(cls, set())
    return extras.ratio(len(entities), len(scan.typed_subjects))


def declared_model(
    ontology: Graph, options: ProfileOptions, exclusions: Exclusions, shapes: Graph | None
) -> extras.DeclaredProperties:
    """What the model declares per class, for ``graph.class_property_coverage``.

    It depends on the ontology, the shapes and the scope options, never on the data.
    """
    classes, properties = _declared_terms(ontology)
    named = {} if shapes is None else properties_by_target_class(shapes)
    # A shape may name a property the ontology only deprecates, without declaring it.
    deprecated = _deprecated(ontology, classes | properties | set().union(*named.values()))
    hidden = {URIRef(term) for term in options.abstract_terms}
    if not options.include_deprecated:
        hidden |= deprecated
    return extras.DeclaredProperties(
        ontology,
        named,
        listable=lambda term: term != RDF.type and not exclusions.excludes(term) and term not in hidden,
        imports_unresolved=bool(unresolved_imports(ontology)),
    )


def profile_population(  # noqa: PLR0913
    ontology: Graph,
    data: Graph,
    *,
    context: ObservationContext | None = None,
    include_deprecated: bool = False,
    include_terms: bool = True,
    reasoning: Mode = "asserted",
    options: ProfileOptions | None = None,
    shapes: Graph | None = None,
) -> PopulationProfile:
    """Build a descriptive population profile from two parsed RDF graphs.

    Deprecated and abstract terms are excluded from the ``unused_*`` lists (deprecated ones unless
    ``include_deprecated``). ``options``, when given, takes precedence over the legacy keywords.

    Type distributions (``subject_types``/``object_types``) count assertions: a multi-typed node adds
    one count to every class of its type set, so class counts may sum to more than the assertions.
    ``inferred_triples`` is the number of (subject, class) type facts present only via the
    ``rdfs:subClassOf`` closure (0 in asserted mode).

    ``shapes`` is the parsed shapes graph, if any: it only says which properties are declared for a class in
    ``graph.class_property_coverage``. The ``shapes`` section is not computed here, and ``options.shapes_path`` is not
    read.
    """
    return build_profile(
        plain_strings(ontology),
        plain_strings(data),
        context=context,
        include_deprecated=include_deprecated,
        include_terms=include_terms,
        reasoning=reasoning,
        options=options,
        coverage=True,
        shapes=shapes,
    )


def build_profile(  # noqa: PLR0913
    ontology: Graph,
    data: Graph,
    *,
    context: ObservationContext | None,
    options: ProfileOptions | None,
    coverage: bool,
    shapes: Graph | None = None,
    include_deprecated: bool = False,
    include_terms: bool = True,
    reasoning: Mode = "asserted",
) -> PopulationProfile:
    """:func:`profile_population`; without ``coverage`` there is no ``graph.class_property_coverage``.

    The profiles of the parts of a dataset go without: the matrix lists declared pairs that no instance has, so each
    named graph would repeat much of the model.
    """
    opts = _resolve_options(
        options, include_deprecated=include_deprecated, include_terms=include_terms, reasoning=reasoning
    )
    mode = opts.reasoning
    ctx = _declare_input_inference(context or ObservationContext(), opts.input_inference)
    ctx = replace(ctx, exclusions=effective_exclusions(ctx, opts))
    full_data = data
    data, excluded_triples = ctx.exclusions.apply(data)
    declared_classes, declared_properties = _declared_terms(ontology)
    deprecated = _deprecated(ontology, declared_classes | declared_properties)
    abstract = {URIRef(term) for term in opts.abstract_terms}
    scan = _scan(data)
    observed_classes = set(scan.class_assertions)
    observed_predicates = set(scan.properties)
    skipped_classes = (set[URIRef]() if opts.include_deprecated else deprecated) | abstract
    # Excluding a predicate is a scope decision about the property only; the class of a punned IRI stays listed.
    skipped_properties = skipped_classes | {term for term in declared_properties if ctx.exclusions.excludes(term)}
    inferred = inferred_type_counts(ontology, data) if mode == "rdfs" else {}
    types = type_index(ontology, data, mode=mode)
    env = _TermEnv(
        scan=scan,
        ontology=ontology,
        declared_classes=declared_classes,
        declared_properties=declared_properties,
        deprecated=deprecated,
        abstract=abstract,
        include_deprecated=opts.include_deprecated,
        inferred=inferred,
        inherited=_inherited_entity_counts(ontology, data),
        analyzer=extras.PropertyAnalyzer(ontology, data, types, opts.distribution_limit, exclusions=ctx.exclusions),
        exclusions=ctx.exclusions,
    )
    inventory = _term_inventory(env)
    used = extras.predicates_by_subject(data)
    matrix: dict[str, Any] = {}
    if coverage:
        model = declared_model(ontology, opts, ctx.exclusions, shapes)
        matrix["class_property_coverage"] = extras.class_property_coverage(used, types, model, opts.distribution_limit)
    limit = opts.terms_limit
    page = inventory[opts.terms_offset : None if limit is None else opts.terms_offset + limit]

    return PopulationProfile(
        ontology_triples=len(ontology),
        declared_classes=_sorted_terms(declared_classes),
        declared_properties=_sorted_terms(declared_properties),
        observed_classes=_sorted_terms(observed_classes),
        observed_predicates=_sorted_terms(observed_predicates),
        unused_classes=_sorted_terms(declared_classes - observed_classes - skipped_classes),
        unused_properties=_sorted_terms(declared_properties - observed_predicates - skipped_properties),
        undeclared_classes=_sorted_terms(observed_classes - declared_classes),
        undeclared_predicates=_sorted_terms(observed_predicates - declared_properties),
        context=_context_dict(ontology, full_data, ctx, mode, opts),
        graph={
            **_graph_shape(scan),
            "degree_by_class": extras.degree_by_class(
                data, scan.out_degree, scan.in_degree, types, opts.distribution_limit
            ),
            "edge_signatures": extras.edge_signatures(data, types, opts.distribution_limit),
            "predicates_per_entity": extras.predicates_per_entity(used, types, opts.distribution_limit),
            **matrix,
            **_graph_extras(data, ctx, inferred, excluded_triples),
        },
        terms=page if opts.include_terms else (),
        semantic=_semantic(ontology, data, mode, exact=opts.exact_lexical_forms),
        adoption={
            **extras.adoption(inventory, include_deprecated=opts.include_deprecated),
            "declared_class_entity_rate": _declared_class_entity_rate(scan, declared_classes),
        },
        top_terms=extras.top_terms(inventory, opts.top_k),
        terms_page={
            "total": len(inventory),
            "offset": opts.terms_offset,
            "limit": limit,
            "returned": len(page) if opts.include_terms else 0,
        },
    )
