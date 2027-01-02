"""Orchestration: load inputs, profile them, and attach optional sections.

``population`` stays a pure profiler over parsed graphs. This module owns file and
network input, and decides which optional sections (shapes, provenance, manifest, identity) a
report carries. A section that was not requested is ``None``, never an empty dict.
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
import typing
import warnings
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, overload

from rdflib import RDF, Dataset, Graph, Literal, URIRef
from rdflib.exceptions import ParserError
from rdflib.plugins.parsers.ntriples import unquote
from rdflib.util import guess_format

from ._isolation import no_external_access
from ._strings import plain_strings
from .adapters.base import SnapshotAdapter
from .identity import profile_identity
from .materialization import contradictions
from .population import (
    PLACEHOLDER_BASE,
    InputInfo,
    ObservationContext,
    PopulationProfile,
    ProfileOptions,
    effective_exclusions,
    profile_population,
    quiet_rdflib,
)
from .provenance import load_manifest, profile_named_graphs, reconcile_manifest, summarize_manifest
from .reasoning import InputInference
from .shapes import profile_shapes
from .xsd import exact_lexical_forms

_QUAD_FORMATS = frozenset({"trig", "nquads", "trix"})
_LINE_FORMATS = frozenset({"nt", "nquads"})
_MAX_LOCATED = 100
# The adapter's declaration, in the vocabulary of the context: a store that answers with its inferred triples hands
# over materialized data.
_ADAPTER_INFERENCE: dict[str, InputInference] = {
    "none": "none",
    "store_inference_enabled": "materialized",
    "unknown": "unknown",
}


# ``skipped_constraints`` entries under which findings that pyshacl reported are dropped
_WITHHOLDS_RESULTS = ("sparql_function", "sparql_shapes_graph", "sparql_choice", "negated_unevaluated_shape")


def _adapter_inference(declared: str) -> InputInference:
    """The context's input status for an adapter's declaration; a value outside the adapter contract is an error.

    Mapping an unrecognised declaration to ``unknown`` would hide a broken adapter behind an honest-looking label.
    """
    try:
        return _ADAPTER_INFERENCE[declared]
    except KeyError:
        raise ValueError(
            f"adapter declared an unsupported inference {declared!r}; expected one of {tuple(_ADAPTER_INFERENCE)}"
        ) from None


@contextmanager
def _parsing() -> Generator[None]:
    """Parse without rdflib's log tracebacks or its own use of deprecated classes leaking out, or loading anything.

    rdflib's N3, TriG and N-Quads parsers still build ``ConjunctiveGraph``/``Dataset`` internally; nothing of ours is
    deprecated, and a caller running with warnings as errors must not fail on a format they chose.
    """
    with no_external_access(), quiet_rdflib(), exact_lexical_forms(), warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore", message=r"(Dataset\..*|ConjunctiveGraph) is deprecated", category=DeprecationWarning
        )
        # The profile judges the lexical form itself: rdflib warns about " true ", which is valid.
        warnings.filterwarnings("ignore", message="Parsing weird boolean", category=UserWarning)
        yield


@contextmanager
def _parsing_file(info: InputInfo) -> Generator[None]:
    """:func:`_parsing` for one file: whatever stops it is an input error with a note that names the file.

    rdflib's parsers let their own failures out on malformed text (``IndexError``, ``AssertionError``, ``KeyError``,
    ``SAXParseException``, a bare ``Exception``), and no list of them would be complete. Those become a ``ValueError``;
    the errors rdflib means to raise keep their type, for callers who catch it.
    """
    try:
        with _parsing():
            yield
    except MemoryError:
        raise
    except Exception as exc:
        note = f"{info.identifier}: cannot be read as {info.format}"
        if isinstance(exc, (ValueError, SyntaxError, ParserError)):
            exc.add_note(note)
            raise
        error = ValueError(f"{type(exc).__name__}: {exc}")
        error.add_note(note)
        raise error from exc


def _adapter_is_exact(adapter: SnapshotAdapter) -> bool:
    """Whether the adapter parsed what it fetched inside :func:`exact_lexical_forms`: it says so with a class attribute.

    An adapter that does not say is read as a graph the caller parsed: nothing is known about its text.
    """
    return getattr(adapter, "exact_lexical_forms", False) is True


def _read(path: Path, base: str | None) -> tuple[bytes, str, InputInfo]:
    raw = path.read_bytes()  # parse the exact bytes that are digested
    rdf_format = guess_format(str(path)) or "turtle"
    info = InputInfo(
        identifier=str(path),
        digest="sha256:" + hashlib.sha256(raw).hexdigest(),
        format=rdf_format,
        base_iri=base or PLACEHOLDER_BASE,
        base_iri_supplied=base is not None,
    )
    return raw, rdf_format, info


def _statements(graph: Graph) -> Iterator[tuple[object, ...]]:
    """The triples, with the name of their graph for a dataset."""
    yield from graph.quads() if isinstance(graph, Dataset) else graph


def _refuse_swallowed_iris(graph: Graph, raw: bytes, rdf_format: str) -> None:
    """Raise for an IRI without a scheme in N-Triples or N-Quads, where every IRI has to be absolute (#159).

    rdflib's pattern for an IRI lets anything come before the first colon. ``<www.example.org> <http://e.test/g>`` is
    then one IRI, and the graph name is gone. No IRI that was read right has a ``>`` there.
    """
    if rdf_format not in _LINE_FORMATS:
        return
    swallowed: set[str] = set()
    for quad in _statements(graph):
        for term in quad:
            iri = term.datatype if isinstance(term, Literal) else term
            if isinstance(iri, URIRef) and ">" in iri and ">" in iri.partition(":")[0]:
                swallowed.add(str(iri))
    if not swallowed:
        return
    some = sorted(swallowed)[:_MAX_LOCATED]
    for number, line in enumerate(re.split(r"\r\n|\r|\n", raw.decode("utf-8")), start=1):
        text = unquote(line)
        for iri in some:
            if f"<{iri}>" in text:
                raise ValueError(f"line {number}: <{iri.partition('>')[0]}> is not an absolute IRI")
    raise ValueError(f"<{some[0].partition('>')[0]}> is not an absolute IRI")


def _load(path: Path, base: str | None = None) -> tuple[Graph, InputInfo]:
    raw, rdf_format, info = _read(path, base)
    with _parsing_file(info):
        graph = Graph().parse(data=raw, format=rdf_format, publicID=info.base_iri)
        _refuse_swallowed_iris(graph, raw, rdf_format)
    return graph, info


def _load_data(path: Path, base: str | None = None) -> tuple[Graph, Dataset | None, InputInfo]:
    """Parse a data file. Quad formats keep their named graphs; the profile covers their union.

    Always parses against an explicit base, so a relative IRI never depends on the current directory.
    """
    raw, rdf_format, info = _read(path, base)
    if rdf_format not in _QUAD_FORMATS:
        with _parsing_file(info):
            graph = Graph().parse(data=raw, format=rdf_format, publicID=info.base_iri)
            _refuse_swallowed_iris(graph, raw, rdf_format)
            return graph, None, info
    dataset = Dataset()
    with _parsing_file(info):
        dataset.parse(data=raw, format=rdf_format, publicID=info.base_iri)
        _refuse_swallowed_iris(dataset, raw, rdf_format)
    union = Graph()
    for named in dataset.graphs():
        for triple in named:
            union.add(triple)
    return union, dataset, info


def _assemble(
    ontology: tuple[Graph, InputInfo],
    data: tuple[Graph, Dataset | None, InputInfo],
    context: ObservationContext,
    options: ProfileOptions,
    *,
    exact: bool,
) -> PopulationProfile:
    """Profile parsed graphs. ``exact`` says whether the data graph was parsed by this package, with the text kept."""
    options = dataclasses.replace(options, exact_lexical_forms=options.exact_lexical_forms or exact)
    (ontology_graph, _), (data_graph, dataset, _) = ontology, data
    # Each section does this for itself; done once here, none of them has to make a copy.
    ontology_graph, data_graph = plain_strings(ontology_graph), plain_strings(data_graph)
    shapes_graph = None if options.shapes_path is None else _load(options.shapes_path, options.data_base_iri)[0]
    profile = profile_population(ontology_graph, data_graph, context=context, options=options, shapes=shapes_graph)
    scoped = dataclasses.replace(context, exclusions=effective_exclusions(context, options))
    provenance = (
        profile_named_graphs(
            ontology_graph,
            dataset,
            context=scoped,
            options=options,
        )
        if dataset is not None
        else None
    )
    shapes = None if shapes_graph is None else profile_shapes(data_graph, shapes_graph, ontology=ontology_graph)
    manifest = None
    if options.manifest_path is not None:
        summary = summarize_manifest(
            load_manifest(options.manifest_path), distribution_limit=options.distribution_limit
        )
        reconciliation = reconcile_manifest(summary, provenance) if provenance is not None else None
        manifest = {"summary": summary, "reconciliation": reconciliation}
    identity = None
    if options.identity is not None:
        identity = profile_identity(
            data_graph, ontology_graph, config=options.identity, distribution_limit=options.distribution_limit
        )
    terms = _with_sources(profile.terms, provenance)
    return dataclasses.replace(
        profile, terms=terms, provenance=provenance, shapes=shapes, manifest=manifest, identity=identity
    )


def _with_sources(terms: tuple[dict[str, Any], ...], provenance: dict[str, Any] | None) -> tuple[dict[str, Any], ...]:
    """Say which sources observed each term.

    Without attribution, and for a property the exclusions leave out, this stays ``None``: unknown, not empty.
    """
    if provenance is None:
        return terms
    comparison = provenance["comparison"]
    enriched: list[dict[str, Any]] = []
    for term in terms:
        if term["predicate_excluded"]:
            enriched.append(term)
            continue
        table = comparison["classes" if term["kind"] == "class" else "predicates"]
        counts = {
            source: count for source, count in table.get(term["term"], {}).get("assertions", {}).items() if count > 0
        }
        enriched.append({**term, "sources": sorted(counts), "source_assertion_counts": dict(sorted(counts.items()))})
    return tuple(enriched)


def _check_window(window: tuple[datetime | None, datetime | None] | None) -> None:
    if window is None:
        return
    start, end = window
    for bound in (start, end):
        if bound is not None and bound.utcoffset() is None:
            raise ValueError("time window bounds must carry a UTC offset (for example 2026-01-31T00:00:00+00:00)")
    if start is not None and end is not None and end < start:
        raise ValueError("the time window ends before it starts")


def _context(
    ontology: InputInfo,
    data: InputInfo,
    observed_at: datetime | None,
    options: ProfileOptions,
    **extra: Any,
) -> ObservationContext:
    """One place that turns the caller's statements into the observation context."""
    _check_window(options.time_window)
    window = options.time_window if options.time_window and any(options.time_window) else None
    return ObservationContext(
        ontology,
        dataclasses.replace(data, version=options.dataset_version),
        observed_at or datetime.now(UTC),
        source_system=options.source_system,
        tenant=options.tenant,
        pipeline_version=options.pipeline_version,
        time_window=window,
        **extra,
    )


def profile_files_as_profile(
    ontology_path: Path,
    data_path: Path,
    *,
    observed_at: datetime | None = None,
    options: ProfileOptions | None = None,
) -> PopulationProfile:
    """Load RDF files (Turtle, TriG, N-Quads, ...) and return the structured profile."""
    options = options or ProfileOptions()
    ontology = _load(ontology_path, options.ontology_base_iri)
    data = _load_data(data_path, options.data_base_iri)
    dataset = data[1]
    named_graph_count = 1
    if dataset is not None:
        default_id = dataset.default_graph.identifier
        named_graph_count = sum(1 for graph in dataset.graphs() if graph.identifier != default_id and len(graph))
    context = _context(
        ontology[1],
        data[2],
        observed_at,
        options,
        named_graph_scope="named_graphs" if dataset is not None else "single_graph",
        input_inference=options.input_inference or "unknown",
        named_graph_count=named_graph_count,
    )
    return _assemble(ontology, data, context, options, exact=True)


def profile_snapshot(
    ontology_path: Path,
    adapter: SnapshotAdapter,
    *,
    observed_at: datetime | None = None,
    options: ProfileOptions | None = None,
) -> PopulationProfile:
    """Profile a live source through an adapter. The adapter's declaration is part of the context."""
    options = options or ProfileOptions()
    if options.input_inference is not None:
        raise ValueError(
            "input_inference describes a file; for a live store, declare the store's inference on the adapter "
            "(--sparql-inference), which the profile then records"
        )
    ontology = _load(ontology_path, options.ontology_base_iri)
    graph, declaration = adapter.fetch()
    info = InputInfo(
        identifier=declaration.endpoint,
        digest=None,
        format=declaration.adapter,
        base_iri=getattr(adapter, "placeholder_base", None),
    )
    context = _context(
        ontology[1],
        info,
        observed_at,
        options,
        completeness=declaration.completeness,
        sample=declaration.sampling,
        snapshot=declaration.as_dict(),
        input_inference=_adapter_inference(declaration.inference),
    )
    return _assemble(ontology, (graph, None, info), context, options, exact=_adapter_is_exact(adapter))


def _semantic_lines(profile: PopulationProfile) -> list[str]:
    lines: list[str] = []
    for side in ("domain", "range"):
        stats = profile.semantic["domain_range"][side]
        lines += [
            f"{side} compatible: {stats['compatible']}",
            f"{side} incompatible: {stats['incompatible']}",
            f"{side} unknown: {stats['unknown']}",
        ]
    sensitivity = profile.semantic.get("reasoning_sensitivity", {})
    if sensitivity.get("status") == "evaluated":
        for side in ("domain", "range"):
            resolved = sensitivity[side]["resolved_by_subclass_reasoning"]
            if resolved:
                lines.append(
                    f"{side} incompatible resolved by subclass reasoning: {resolved} "
                    f"(of {sensitivity[side]['incompatible_asserted']} without subclass reasoning)"
                )
    lines.append(f"invalid lexical forms: {profile.semantic['literals']['invalid_lexical_form_count']}")
    return lines


def _exclusion_lines(profile: PopulationProfile) -> list[str]:
    predicates = [p for p in profile.context["excluded_predicates"] if p != str(RDF.type)]
    namespaces = profile.context["excluded_namespaces"]
    if not (predicates or namespaces):
        return []
    left_out = profile.graph["excluded_triple_count"]
    return [
        f"left out of the statistics: {left_out} triples ({len(namespaces)} namespaces, {len(predicates)} predicates)"
    ]


def _relative_iri_lines(profile: PopulationProfile) -> list[str]:
    count = profile.graph.get("relative_iri_count")
    if not count:
        return []
    if profile.context.get("snapshot") is not None:  # --base-iri is for files
        base = profile.context["dataset"]["base_iri"]
        return [f"relative IRIs: {count} (sent by the store without a scheme; resolved against {base})"]
    return [f"relative IRIs: {count} (resolved against {PLACEHOLDER_BASE}; pass --base-iri to resolve them for real)"]


def _scheme_lines(profile: PopulationProfile) -> list[str]:
    found = profile.graph["iris_without_scheme"]
    if not found["count"]:
        return []
    return [f"IRIs without a scheme: {found['count']}, kept as written, for example <{found['samples'][0]}>"]


def _materialization_lines(profile: PopulationProfile) -> list[str]:
    evidence = profile.context.get("materialization_evidence")
    if not evidence:
        return []
    lines: list[str] = []
    for side, noun, eligible, closed in (
        ("subclass", "entities", "eligible_entity_count", "closed_entity_count"),
        ("subproperty", "assertions", "eligible_assertion_count", "closed_assertion_count"),
    ):
        stats = evidence[side]
        if stats[eligible]:
            lines.append(
                f"materialization evidence ({side}, not a verdict): {stats[closed]} of {stats[eligible]} {noun} "
                f"already closed ({stats['closed_share']:.0%})"
            )
    lines += [f"warning: {message}" for message in contradictions(profile.context["input_inference"], evidence)]
    return lines


def _snapshot_lines(profile: PopulationProfile) -> list[str]:
    snapshot: dict[str, Any] | None = profile.context.get("snapshot")
    if snapshot is None:
        return []
    return [*_projection_lines(snapshot["projection"]), *(f"warning: {message}" for message in snapshot["warnings"])]


def _projection_lines(projection: dict[str, Any] | None) -> list[str]:
    if projection is None:
        return []
    counts = {
        "nodes with an IRI made from an internal id": projection["synthetic_iri_count"],
        "relationship property values left out": projection["skipped_relationship_property_count"],
        "lists written as several triples": projection["expanded_list_count"],
    }
    found = "; ".join(f"{name}: {'not counted' if count is None else count}" for name, count in counts.items())
    return [f"mapped to RDF from {projection['source_model']}; {found}"]


def text_report(profile: PopulationProfile) -> str:
    """Compact human-readable summary. The JSON profile is the authoritative output."""
    shape = profile.graph
    rate = shape["typed_entity_rate"]
    lines = [
        f"ontology triples: {profile.ontology_triples}",
        f"data triples: {shape['triples']}",
        f"data subjects: {shape['subjects']}",
        f"data predicates: {shape['predicates']}",
        f"data objects: {shape['objects']}",
        f"typed entity rate: {'n/a' if rate is None else f'{rate:.3f}'} "
        f"({shape['typed_subjects']}/{shape['subjects']})",
        f"unused classes: {len(profile.unused_classes)}",
        f"unused properties: {len(profile.unused_properties)}",
        f"undeclared classes: {len(profile.undeclared_classes)}",
        f"undeclared predicates: {len(profile.undeclared_predicates)}",
        f"reasoning: {profile.context['reasoning']}",
        f"input inference (declared, not detected): {profile.context['input_inference']}; "
        f"data status: {profile.context['data_status']}",
        f"lexical validation: {profile.context['lexical_validation']}",
        f"completeness: {profile.context['completeness']}; named graphs: {profile.context['named_graph_scope']}",
        *_snapshot_lines(profile),
        f"unresolved imports: {len(profile.context['unresolved_imports'])}",
        *_materialization_lines(profile),
        *_exclusion_lines(profile),
        *_relative_iri_lines(profile),
        *_scheme_lines(profile),
        *_semantic_lines(profile),
    ]
    if profile.shapes is not None:
        shapes = profile.shapes["graph"]
        result_count = shapes["violation_result_count"]
        lines.append(
            f"shape violations: {'n/a' if result_count is None else result_count} results on "
            f"{'n/a' if shapes['violating_node_count'] is None else shapes['violating_node_count']} "
            f"of {shapes['target_node_count']} target nodes"
            + (f"; {shapes['unevaluated_node_count']} nodes not evaluated" if shapes["unevaluated_node_count"] else "")
            + (" (SHACL validation failed, see shapes.error)" if "error" in profile.shapes else "")
        )
        if shapes["unevaluable_shapes"] and "error" not in profile.shapes:
            skipped = shapes["skipped_constraints"]
            targets = sum(1 for entry in skipped if entry["construct"] == "target")
            withheld = len({entry["shape"] for entry in skipped if entry["construct"] in _WITHHOLDS_RESULTS})
            lines.append(
                f"shapes not fully checked: {len(shapes['unevaluable_shapes'])}"
                + (f" ({targets} with a custom sh:target, whose nodes are not counted)" if targets else "")
                + (f"; results can be withheld for {withheld}" if withheld else "")
                + " (see shapes.graph.skipped_constraints)"
            )
        if shapes["shapes_with_unapplied_rules"]:
            with_rules = len(shapes["shapes_with_unapplied_rules"])
            lines.append(f"shapes whose rules (sh:rule) were not applied: {with_rules} (the data is checked as given)")
        if shapes["excluded_shapes"]:
            lines.append(f"shapes excluded as deactivated: {len(shapes['excluded_shapes'])}")
    return "\n".join(lines)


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
    profile = profile_files_as_profile(ontology_path, data_path, observed_at=observed_at, options=options)
    return profile.as_dict() if format == "json" else text_report(profile)
