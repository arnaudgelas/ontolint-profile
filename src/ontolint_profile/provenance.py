"""Source attribution, named-graph profiling and pipeline manifests.

See docs/population-metrics.md (Phase 3 and section 9).

Two independent evidence streams live here and are never mixed:

* Graph observations: :func:`profile_named_graphs` profiles each named graph with the
  per-graph profiler and aggregates the graphs of one source as a union. A graph is
  attributed only through the caller's ``source_of`` mapping; otherwise its source is
  ``unattributed``. Attribution is never guessed. Absence of a term in a source is an
  observation, never an invalidity.
* Pipeline telemetry: :func:`load_manifest` and :func:`summarize_manifest` read a manifest
  written by the pipeline. Records read/accepted/rejected, rejection reasons, retries and
  similar metrics come ONLY from that telemetry and are NEVER inferred from the graph.
  A missing manifest field stays ``None``; it is never replaced by 0. Rates are ``None``
  when the denominator is 0 or an input is missing.

:func:`reconcile_manifest` only relates the two streams. A triple-count delta is an
observation (``relation``), not an error; statuses stay within the document's model and
never include ``observed_invalid``. No quality score is produced anywhere.
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from rdflib import RDF, BNode, Dataset, Graph, URIRef
from rdflib.term import Node

from ._strings import plain_strings
from .datatypes import profile_literals
from .domain_range import evaluate_domain_range
from .population import (
    InputInfo,
    ObservationContext,
    ProfileOptions,
    build_profile,
    effective_exclusions,
    has_scheme,
)
from .reasoning import Mode, type_index, unresolved_imports
from .stats import DEFAULT_DISTRIBUTION_LIMIT

UNATTRIBUTED = "unattributed"
DEFAULT_GRAPH_ID = "default"

_COUNT_FIELDS = (
    "records_read",
    "records_accepted",
    "records_rejected",
    "records_partially_mapped",
    "records_zero_triples",
    "triples_generated",
    "validation_failures_before_insert",
    "validation_failures_after_insert",
    "duplicates_suppressed",
    "inserts",
    "upserts",
    "updates",
    "deletes",
    "retries",
    "failed_batches",
    "late_arriving_records",
)
_NUMBER_FIELDS = ("latency_ms_p95", "throughput_per_s")
_VERSION_FIELDS = ("pipeline_version", "mapping_version", "schema_version")
_SOURCE_KEYS = {"name", "rejection_reasons", "extra", *_COUNT_FIELDS, *_NUMBER_FIELDS}
_TOP_KEYS = {"sources", "extra", *_VERSION_FIELDS}


class ManifestError(ValueError):
    """A pipeline manifest is malformed or internally inconsistent."""


# ---------------------------------------------------------------- named graphs


def _ratio(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator else None


def _copy(graph: Graph) -> Graph:
    plain = Graph()
    for triple in graph:
        plain.add(triple)
    return plain


def _graph_id(identifier: Node) -> str:
    """The id of a named graph: a function of its name alone, and different for any two names.

    An IRI with ``:`` and a blank node label without one are written as they are. Anything else could be read as
    another graph's id, so it is marked: ``<iri>`` for an IRI without ``:`` (or one starting like a mark),
    ``_:label`` for a blank node. ``default`` is left to the default graph. Only TriX, or a caller's own dataset,
    names graphs so.
    """
    name = str(identifier)
    if isinstance(identifier, BNode):
        plain = name != DEFAULT_GRAPH_ID and ":" not in name and not name.startswith("<")
        return name if plain else f"_:{name}"
    plain = ":" in name and not name.startswith(("<", "_:"))
    return name if plain else f"<{name}>"


def _graph_entries(data: Dataset) -> dict[str, Graph]:
    entries: dict[str, Graph] = {}
    default_id = data.default_graph.identifier
    for graph in data.graphs():
        if graph.identifier != default_id:
            entries[_graph_id(graph.identifier)] = graph
        elif len(graph):  # an empty default graph is not an observation
            entries[DEFAULT_GRAPH_ID] = graph
    return dict(sorted(entries.items()))


def _public_profile(
    ontology: Graph, data: Graph, options: ProfileOptions, context: ObservationContext
) -> dict[str, Any]:
    profile = build_profile(ontology, data, context=context, options=options, coverage=False).as_dict()
    profile.pop("terms", None)
    return profile


def _scoped_options(options: ProfileOptions) -> ProfileOptions:
    """The caller's options for a profile of one part of the dataset (a graph, a source union, the pooled graphs).

    Everything is inherited, so an option added to :class:`ProfileOptions` later reaches these profiles too. Only what
    describes the report of the whole dataset is reset: its term records and their page, and the optional sections.
    """
    return dataclasses.replace(
        options,
        include_terms=False,
        terms_offset=0,
        terms_limit=None,
        shapes_path=None,
        manifest_path=None,
        identity=None,
        source_map=None,
    )


def _graph_context(parent: ObservationContext, graph_id: str) -> ObservationContext:
    """The observation context of one named graph: the dataset's, narrowed to that graph.

    Everything the caller stated about the observation (time, completeness, reasoning-relevant declarations, source
    system, tenant, versions) holds for each of its graphs. The graph has no byte stream of its own, so its digest is
    ``None``; ``container_digest`` refers to the dataset's. Its identifier is the graph id, and its scope says that it
    is one named graph of a dataset. ``format``, ``version`` and the base IRI stay the dataset's: the container the
    graph was parsed from, not the graph itself.
    """
    dataset = InputInfo(
        identifier=graph_id,
        digest=None,
        format=parent.dataset.format,
        version=parent.dataset.version,
        base_iri=parent.dataset.base_iri,
        base_iri_supplied=parent.dataset.base_iri_supplied,
        container_digest=parent.dataset.digest,
    )
    return dataclasses.replace(parent, dataset=dataset, named_graph_scope="single_named_graph", named_graph_count=1)


def _source_summary(profile: dict[str, Any], graph_ids: list[str]) -> dict[str, Any]:
    shape = profile["graph"]
    return {
        "graph_ids": graph_ids,
        "triples": shape["triples"],
        "excluded_triple_count": shape["excluded_triple_count"],
        "subjects": shape["subjects"],
        "typed_subjects": shape["typed_subjects"],
        "typed_entity_rate": shape["typed_entity_rate"],
        "observed_class_count": len(profile["observed_classes"]),
        "observed_predicate_count": len(profile["observed_predicates"]),
        "undeclared_class_count": len(profile["undeclared_classes"]),
        "undeclared_predicate_count": len(profile["undeclared_predicates"]),
        "unused_class_count": len(profile["unused_classes"]),
        "unused_property_count": len(profile["unused_properties"]),
    }


_RATE_KEYS = (
    "applicable",
    "compatible",
    "incompatible",
    "unknown",
    "violation_rate",
    "unknown_rate",
    "compatible_rate",
    "not_applicable",
    "not_evaluable",
    "not_evaluable_unresolved_imports",
)


def _source_domain_range(ontology: Graph, union: Graph, reasoning: Mode, *, exact: bool) -> dict[str, Any]:
    result = evaluate_domain_range(
        ontology,
        union,
        type_index(ontology, union, mode=reasoning),
        imports_unresolved=bool(unresolved_imports(ontology)),
        exact_lexical_forms=exact,
    )
    return {side: {key: result[side][key] for key in _RATE_KEYS} for side in ("domain", "range")}


def _source_literals(literals: Mapping[str, Any]) -> dict[str, Any]:
    return {key: literals[key] for key in ("literal_count", "invalid_lexical_form_count", "invalid_lexical_form_rate")}


def _dominant(counts: Mapping[str, int]) -> str:
    return min(counts, key=lambda datatype: (-counts[datatype], datatype))


def _datatype_disagreement(by_source: Mapping[str, Mapping[str, Mapping[str, int]]]) -> list[dict[str, Any]]:
    drift: list[dict[str, Any]] = []
    for prop, per_source in by_source.items():
        if len({_dominant(counts) for counts in per_source.values()}) > 1:
            drift.append({"property": prop, "sources": {s: sorted(per_source[s]) for s in sorted(per_source)}})
    return drift


def _assertion_counts(graph: Graph) -> tuple[Counter[str], Counter[str]]:
    classes: Counter[str] = Counter()
    predicates: Counter[str] = Counter()
    for _, predicate, obj in graph:
        if predicate == RDF.type:
            if isinstance(obj, URIRef):
                classes[str(obj)] += 1
        else:
            predicates[str(predicate)] += 1
    return classes, predicates


def _term_comparison(per_source: dict[str, Counter[str]], sources: list[str]) -> dict[str, Any]:
    terms = sorted({term for counts in per_source.values() for term in counts})
    result: dict[str, Any] = {}
    for term in terms:
        present = [s for s in sources if per_source[s][term] > 0]
        result[term] = {
            "assertions": {s: per_source[s][term] for s in present},
            "only_in": present if len(present) == 1 else [],
            "missing_from": [s for s in sources if s not in present],
        }
    return result


def profile_named_graphs(  # noqa: PLR0913
    ontology: Graph,
    data: Dataset,
    *,
    source_of: Mapping[str, str] | None = None,
    reasoning: Mode = "asserted",
    context: ObservationContext | None = None,
    exact_lexical_forms: bool = False,
    options: ProfileOptions | None = None,
) -> dict[str, Any]:
    """Profile every graph of ``data`` and compare the sources that produced them.

    ``source_of`` maps a graph id (the graph URI as a string, or ``default``; other
    names are written as :func:`_graph_id` says) to a source
    name. Unmapped graphs belong to ``unattributed``. Per-source numbers are computed from
    the union of that source's graphs alone, never from the pooled dataset.

    ``context`` is the dataset's observation context; each per-graph profile carries it,
    narrowed to its graph (see :func:`_graph_context`), so the declared ``input_inference``
    and the resulting ``data_status`` are the dataset's. Without it, the per-graph context
    holds only what is known: no time, no digest, input inference ``unknown``.

    The context's exclusions apply to every per-graph, per-source and pooled statistic, as they do to the main
    profile: ``graphs.*.triples`` and ``sources.*.excluded_triple_count`` say how much was left out. Per-source
    counts are over the **union** of the source's graphs, so a triple repeated in two of its graphs counts once, in
    ``triples`` or in ``excluded_triple_count``. ``cross_graph_duplicate_triple_count`` is the number of further
    copies the union dropped, over all triples, excluded ones included. A repeat inside one graph is never seen
    (the parsed graph holds one copy), so it is not in this count.

    Reasoning follows the main profile's rule: presence and counts of terms (``comparison``,
    ``observed_*`` and ``unused_*`` counts, ``typed_*``) count the input in every mode, as
    ``terms[].assertion_count`` is; only semantic evaluations (``domain_range``) follow
    ``reasoning``. ``comparison.*.*.only_in`` names the single source asserting a term;
    with one source it is that source for every term.

    ``exact_lexical_forms`` is true when ``data`` was parsed inside ``xsd.exact_lexical_forms`` (see
    :class:`ProfileOptions`); the default is for a dataset the caller parsed.

    ``options`` are the options of the main profile: every per-graph, per-source and pooled profile is computed with
    them (abstract and deprecated terms, ``top_k``, ...; see :func:`_scoped_options`). As in ``profile_population``,
    ``options`` takes precedence over the ``reasoning`` and ``exact_lexical_forms`` keywords. ``source_of``, when
    given, takes precedence over ``options.source_map``, and the options' exclusions are added to the context's.
    The per-graph profiles have no ``graph.class_property_coverage``.
    """
    options_source_map = options.source_map if options else None
    options = _scoped_options(options or ProfileOptions(reasoning=reasoning, exact_lexical_forms=exact_lexical_forms))
    reasoning, exact_lexical_forms = options.reasoning, options.exact_lexical_forms
    mapping = dict((options_source_map if source_of is None else source_of) or {})
    ontology = plain_strings(ontology)
    entries = {graph_id: plain_strings(graph) for graph_id, graph in _graph_entries(data).items()}
    by_source: dict[str, list[str]] = {}
    graphs: dict[str, Any] = {}
    parent = context or ObservationContext()
    # One set of exclusions for the profiles and for the statistics computed here (triples, domain/range, literals).
    excluded = effective_exclusions(parent, options)
    parent = dataclasses.replace(parent, exclusions=excluded)
    scoped = ObservationContext(exclusions=excluded)
    for graph_id, graph in entries.items():
        source = mapping.get(graph_id, UNATTRIBUTED)
        by_source.setdefault(source, []).append(graph_id)
        graphs[graph_id] = {
            "source": source,
            "triples": len(graph),
            "profile": _public_profile(ontology, _copy(graph), options, _graph_context(parent, graph_id)),
        }

    sources: dict[str, Any] = {}
    class_counts: dict[str, Counter[str]] = {}
    predicate_counts: dict[str, Counter[str]] = {}
    pooled = Graph()
    datatypes: dict[str, dict[str, dict[str, int]]] = {}
    for source in sorted(by_source):
        ids = by_source[source]
        union = Graph()
        for graph_id in ids:
            for triple in entries[graph_id]:
                union.add(triple)
                pooled.add(triple)
        sources[source] = _source_summary(_public_profile(ontology, union, options, scoped), ids)
        # Counted before the exclusions, like the graphs' own ``triples``: they never change a reconciliation.
        sources[source]["cross_graph_duplicate_triple_count"] = sum(len(entries[g]) for g in ids) - len(union)
        profiled, _ = excluded.apply(union)
        sources[source]["domain_range"] = _source_domain_range(ontology, profiled, reasoning, exact=exact_lexical_forms)
        literals = profile_literals(profiled, exact_lexical_forms=exact_lexical_forms)
        sources[source]["literals"] = _source_literals(literals)
        for prop, metrics in literals["by_property"].items():
            datatypes.setdefault(prop, {})[source] = dict(metrics["datatype_distribution"])
        class_counts[source], predicate_counts[source] = _assertion_counts(profiled)

    names = sorted(sources)
    pooled_rate = _public_profile(ontology, pooled, options, scoped)["graph"]["typed_entity_rate"] if entries else None
    rates = {
        name: {
            "rate": sources[name]["typed_entity_rate"],
            "delta": None
            if sources[name]["typed_entity_rate"] is None or pooled_rate is None
            else sources[name]["typed_entity_rate"] - pooled_rate,
        }
        for name in names
    }
    return {
        "graph_count": len(entries),
        "unmatched_source_map_graphs": sorted(mapping.keys() - entries.keys()),
        "graph_names_without_scheme": sorted(
            str(graph.identifier)
            for graph in _graph_entries(data).values()
            if isinstance(graph.identifier, URIRef) and not has_scheme(graph.identifier)
        ),
        "graphs": graphs,
        "sources": sources,
        "datatype_by_source": dict(sorted(datatypes.items())),
        "datatype_disagreement_by_source": _datatype_disagreement(dict(sorted(datatypes.items()))),
        "comparison": {
            "classes": _term_comparison(class_counts, names),
            "predicates": _term_comparison(predicate_counts, names),
            "typed_entity_rate": {"pooled": pooled_rate, "per_source": rates},
        },
    }


# ------------------------------------------------------------------- manifest


def _count(value: object, label: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ManifestError(f"{label} must be an integer, got {type(value).__name__}")
    if value < 0:
        raise ManifestError(f"{label} must not be negative, got {value}")
    return value


def _number(value: object, label: str) -> float | int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ManifestError(f"{label} must be a number, got {type(value).__name__}")
    if not math.isfinite(value) or value < 0:
        raise ManifestError(f"{label} must be a finite non-negative number, got {value}")
    return value


def _reasons(value: object, label: str) -> dict[str, int] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ManifestError(f"{label} must be an object, got {type(value).__name__}")
    result: dict[str, int] = {}
    for reason, count in cast("Mapping[object, object]", value).items():
        if not isinstance(reason, str):
            raise ManifestError(f"{label} keys must be strings")
        checked = _count(count, f"{label}[{reason!r}]")
        if checked is None:
            raise ManifestError(f"{label}[{reason!r}] must be an integer, got NoneType")
        result[reason] = checked
    return dict(sorted(result.items()))


def _extra(raw: Mapping[str, Any], known: set[str], label: str) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    nested = raw.get("extra")
    if nested is not None:
        if not isinstance(nested, Mapping):
            raise ManifestError(f"{label}.extra must be an object")
        extra.update(cast("Mapping[str, Any]", nested))
    extra.update({key: value for key, value in raw.items() if key not in known})
    return dict(sorted(extra.items()))


def _source(raw: object, index: int) -> dict[str, Any]:
    label = f"sources[{index}]"
    if not isinstance(raw, Mapping):
        raise ManifestError(f"{label} must be an object, got {type(raw).__name__}")
    entry = cast("Mapping[str, Any]", raw)
    name = entry.get("name")
    if not isinstance(name, str) or not name:
        raise ManifestError(f"{label}.name must be a non-empty string")
    label = f"sources[{name}]"
    result: dict[str, Any] = {"name": name}
    for key in _COUNT_FIELDS:
        result[key] = _count(entry.get(key), f"{label}.{key}")
    for key in _NUMBER_FIELDS:
        result[key] = _number(entry.get(key), f"{label}.{key}")
    result["rejection_reasons"] = _reasons(entry.get("rejection_reasons"), f"{label}.rejection_reasons")
    read, accepted, rejected = (result[k] for k in ("records_read", "records_accepted", "records_rejected"))
    if None not in (read, accepted, rejected) and accepted + rejected > read:
        raise ManifestError(
            f"{label}.records_accepted + records_rejected ({accepted} + {rejected}) exceeds records_read ({read})"
        )
    # Each rate over records_read must stay within [0, 1] even when a sibling count is missing.
    for key in ("records_accepted", "records_rejected", "records_partially_mapped"):
        part = result[key]
        if None not in (read, part) and part > read:
            raise ManifestError(
                f"{label}.{key} ({part}) exceeds records_read ({read}); they must be a subset of the records read"
            )
    zero = result["records_zero_triples"]
    if None not in (accepted, zero) and zero > accepted:
        raise ManifestError(
            f"{label}.records_zero_triples ({zero}) exceeds records_accepted ({accepted}); "
            "records that produced no triples must be a subset of the accepted ones"
        )
    result["extra"] = _extra(entry, _SOURCE_KEYS, label)
    return result


def _validate(manifest: Mapping[str, Any]) -> dict[str, Any]:
    raw_sources = manifest.get("sources")
    if not isinstance(raw_sources, list):
        raise ManifestError("sources must be a list")
    result: dict[str, Any] = {}
    for key in _VERSION_FIELDS:
        value = manifest.get(key)
        if value is not None and not isinstance(value, str):
            raise ManifestError(f"{key} must be a string, got {type(value).__name__}")
        result[key] = value
    sources = [_source(raw, i) for i, raw in enumerate(cast("list[object]", raw_sources))]
    names = [s["name"] for s in sources]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise ManifestError(f"duplicate source name(s): {', '.join(duplicates)}")
    result["sources"] = sources
    result["extra"] = _extra(manifest, _TOP_KEYS, "manifest")
    return result


def load_manifest(path: Path) -> dict[str, Any]:
    """Read and strictly validate a pipeline manifest; unknown keys move under ``extra``."""
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ManifestError(f"manifest is not valid JSON: {error}") from error
    if not isinstance(raw, dict):
        raise ManifestError("manifest must be a JSON object")
    return _validate(cast("Mapping[str, Any]", raw))


def _top_reasons(reasons: Mapping[str, int] | None, limit: int) -> dict[str, Any]:
    ranked = sorted((reasons or {}).items(), key=lambda item: (-item[1], item[0]))
    return {
        "top_rejection_reasons": [{"reason": reason, "count": count} for reason, count in ranked[:limit]],
        "top_rejection_reasons_other": sum(count for _, count in ranked[limit:]),
        "top_rejection_reasons_truncated": len(ranked) > limit,
    }


def _rates(entry: dict[str, Any]) -> dict[str, Any]:
    def rate(numerator: str, denominator: str) -> float | None:
        top, bottom = entry[numerator], entry[denominator]
        return None if top is None or bottom is None else _ratio(top, bottom)

    return {
        "acceptance_rate": rate("records_accepted", "records_read"),
        "rejection_rate": rate("records_rejected", "records_read"),
        "partial_mapping_rate": rate("records_partially_mapped", "records_read"),
        "zero_triple_rate": rate("records_zero_triples", "records_read"),
        "triples_per_accepted_record": rate("triples_generated", "records_accepted"),
    }


def _coverage(entry: Mapping[str, Any]) -> float | None:
    """Share of records read that were accepted and produced at least one triple."""
    read, accepted, zero = (entry[k] for k in ("records_read", "records_accepted", "records_zero_triples"))
    return None if None in (read, accepted, zero) else _ratio(accepted - zero, read)


def _pooled(sources: list[dict[str, Any]], distribution_limit: int) -> dict[str, Any]:
    pooled: dict[str, Any] = {}
    for key in _COUNT_FIELDS:
        values = [s[key] for s in sources]
        pooled[key] = sum(values) if values and None not in values else None
    reasons: Counter[str] = Counter()
    for entry in sources:
        reasons.update(entry["rejection_reasons"] or {})
    return {
        **pooled,
        **_rates(pooled),
        "mapping_coverage_rate": _coverage(pooled),
        **_top_reasons(reasons, distribution_limit),
    }


def summarize_manifest(
    manifest: Mapping[str, Any], *, distribution_limit: int = DEFAULT_DISTRIBUTION_LIMIT
) -> dict[str, Any]:
    """Validate ``manifest`` and derive per-source and pooled rates from telemetry only."""
    if distribution_limit < 0:
        raise ValueError("distribution_limit must not be negative")
    checked = _validate(manifest)
    sources: dict[str, Any] = {}
    for entry in checked["sources"]:
        summary = {k: v for k, v in entry.items() if k not in ("name", "rejection_reasons")}
        summary.update(_rates(entry))
        summary["mapping_coverage_rate"] = _coverage(entry)
        summary.update(_top_reasons(entry["rejection_reasons"], distribution_limit))
        sources[entry["name"]] = dict(sorted(summary.items()))
    return {
        **{key: checked[key] for key in _VERSION_FIELDS},
        "sources": dict(sorted(sources.items())),
        "pooled": _pooled(checked["sources"], distribution_limit),
        "extra": checked["extra"],
    }


# ------------------------------------------------------------------ reconcile


def reconcile_manifest(summary: Mapping[str, Any], named_graph_profile: Mapping[str, Any]) -> dict[str, Any]:
    """Relate manifest ``triples_generated`` to observed triples per source.

    ``delta`` is observed minus manifest. ``relation`` is ``matches``, ``delta_nonzero`` or
    ``unknown`` (either side missing). The graph alone cannot say why counts differ
    (deduplication, graph merging, late data), so a delta is never reported as invalid.
    """
    manifest_sources: Mapping[str, Any] = summary.get("sources", {})
    observed_sources: Mapping[str, Any] = named_graph_profile.get("sources", {})
    result: dict[str, Any] = {}
    for name in sorted(set(manifest_sources) | set(observed_sources)):
        expected = manifest_sources.get(name, {}).get("triples_generated")
        read = observed_sources.get(name, {})
        # What the pipeline wrote is compared with what was read, so triples a caller left out of the statistics
        # still count: leaving a predicate out of the profile must not make a manifest look wrong.
        observed = None if "triples" not in read else read["triples"] + read.get("excluded_triple_count", 0)
        if expected is None or observed is None:
            delta, relation = None, "unknown"
        else:
            delta = observed - expected
            relation = "matches" if delta == 0 else "delta_nonzero"
        result[name] = {
            "manifest_triples": expected,
            "observed_triples": observed,
            "delta": delta,
            "relation": relation,
            "cross_graph_duplicate_triple_count": read.get("cross_graph_duplicate_triple_count"),
        }
    return result
