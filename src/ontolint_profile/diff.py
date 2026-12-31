"""Compare profile dictionaries: comparability gate, growth, term movement, drift, change points.

Operates on plain profile dicts (``PopulationProfile.as_dict()`` or CLI JSON). A numeric change is
never attributed to a cause beyond what the observation context (digests/versions) supports, and
nothing here produces a score.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from statistics import median
from typing import Any, TypeGuard

# ``input_inference`` is implied by ``data_status`` and ``reasoning`` together; it is gated on its own as well so
# that a profile whose fields disagree, or a future status that maps two declarations to one label, is still refused.
_REQUIRED_EQUAL = (
    "reasoning",
    "input_inference",
    "data_status",
    "lexical_validation",
    "completeness",
    "named_graph_scope",
    "excluded_namespaces",
    "excluded_predicates",
)
_MIN_HISTORY = 3
# Profiles made before `context.distribution_limit` existed (0.3.0) all cut their distributions here.
_UNRECORDED_DISTRIBUTION_LIMIT = 10
_NO_ENTITY_SETS = "profiles carry aggregate counts, not entity sets or per-entity timestamps"


def _is_mapping(value: object) -> TypeGuard[Mapping[str, Any]]:
    """``isinstance(value, Mapping)`` for a parsed profile, whose keys are strings."""
    return isinstance(value, Mapping)


def _is_list(value: object) -> TypeGuard[list[Any]]:
    """``isinstance(value, list)`` without claiming anything about the elements."""
    return isinstance(value, list)


def _ctx(profile: Mapping[str, Any]) -> Mapping[str, Any]:
    value = profile.get("context")
    return value if _is_mapping(value) else {}


def _digest(profile: Mapping[str, Any], key: str) -> Any:
    info = _ctx(profile).get(key)
    return info.get("digest") if _is_mapping(info) else None


def _named_graph(context: Mapping[str, Any]) -> Any:
    """The one named graph a profile describes (a per-graph profile, or a live read restricted to a graph), or ``None``.

    The identifier of a whole input is a path or an endpoint, which may differ between runs of the same data.
    """
    if context.get("named_graph_scope") == "single_named_graph":
        return _get(context, "dataset", "identifier")
    return _get(context, "snapshot", "named_graph")


def _same_graph_of_same_bytes(before: Mapping[str, Any], after: Mapping[str, Any]) -> bool:
    """Whether both profiles are of one named graph, read the same way from byte-identical containers.

    This shows only that a graph is unchanged: containers that differ say nothing about one of their graphs.
    """
    contexts = [_ctx(before), _ctx(after)]
    if any(c.get("named_graph_scope") != "single_named_graph" for c in contexts):
        return False
    if any(_get(c, "dataset", "digest") is not None for c in contexts):
        return False  # a profile with a digest of its own is judged by it
    keys = ("container_digest", "identifier", "format", "base_iri")
    b, a = ([_get(c, "dataset", key) for key in keys] for c in contexts)
    return None not in b and b == a


def check_comparable(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    """Decide whether two profiles may be compared; blocking ``reasons`` and non-blocking ``warnings``."""
    reasons: set[str] = set()
    warnings: list[str] = []
    cb, ca = _ctx(before), _ctx(after)
    for name, ctx in (("before", cb), ("after", ca)):
        if not ctx or ctx.get("schema_version") is None:
            reasons.add(f"{name} profile lacks context/schema_version")
    if reasons:
        return {"comparable": False, "reasons": sorted(reasons), "warnings": warnings}
    if cb["schema_version"] != ca["schema_version"]:
        reasons.add(f"schema_version differs: {cb['schema_version']!r} vs {ca['schema_version']!r}")
    for key in _REQUIRED_EQUAL:
        if key not in cb or key not in ca:
            reasons.add(f"context field {key} missing")
        elif cb[key] != ca[key]:
            reasons.add(f"{key} differs: {cb[key]!r} vs {ca[key]!r}")
    _check_term_selection(cb, ca, reasons, warnings)
    if cb.get("sample") != ca.get("sample"):
        reasons.add("sample differs")  # identical samples (even if not None) remain comparable
    warnings.extend(_warnings(before, after))
    return {"comparable": not reasons, "reasons": sorted(reasons), "warnings": warnings}


def _term_selection_reasons(before: object, after: object) -> set[str]:
    """Explain a known policy change without printing an unbounded list of IRIs."""
    reasons: set[str] = set()
    if _is_mapping(before) and _is_mapping(after):
        old_flag, new_flag = before.get("include_deprecated"), after.get("include_deprecated")
        if isinstance(old_flag, bool) and isinstance(new_flag, bool) and old_flag != new_flag:
            reasons.add("term_selection.include_deprecated differs")
        old, new = before.get("abstract_terms"), after.get("abstract_terms")
        if (
            _is_list(old)
            and _is_list(new)
            and old != new
            and all(isinstance(t, str) for terms in (old, new) for t in terms)
        ):
            old_terms, new_terms = set(old), set(new)
            added, removed = len(new_terms - old_terms), len(old_terms - new_terms)
            if added or removed:
                reasons.add(f"term_selection.abstract_terms differs: {added} added, {removed} removed")
    # Keep refusing unequal policies from hand-written or newer profiles.
    return reasons or {"term_selection differs"}


def _check_term_selection(
    before: Mapping[str, Any], after: Mapping[str, Any], reasons: set[str], warnings: list[str]
) -> None:
    """Older profiles cannot distinguish the default policy from a custom one."""
    if "term_selection" in before and "term_selection" in after:
        if before["term_selection"] != after["term_selection"]:
            reasons.update(_term_selection_reasons(before["term_selection"], after["term_selection"]))
    elif "term_selection" in before or "term_selection" in after:
        reasons.add("term_selection missing from one profile")
        warnings.append("term_selection missing from one profile: term eligibility cannot be verified")


def _warnings(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    warnings = _digest_warnings(before, after)
    cb, ca = _ctx(before), _ctx(after)
    graph_before, graph_after = _named_graph(cb), _named_graph(ca)
    if graph_before != graph_after:
        warnings.append(f"named graph identifiers differ: {graph_before!r} vs {graph_after!r}")
    for key in ("source_system", "tenant"):
        if cb.get(key) != ca.get(key):
            warnings.append(f"{key} changed: {cb.get(key)!r} vs {ca.get(key)!r}")
    if cb.get("time_window") != ca.get("time_window"):
        warnings.append("time window differs")
    if cb.get("profiler_version") != ca.get("profiler_version"):
        warnings.append(f"profiler_version changed: {cb.get('profiler_version')!r} vs {ca.get('profiler_version')!r}")
    limit_before = cb.get("distribution_limit", _UNRECORDED_DISTRIBUTION_LIMIT)
    limit_after = ca.get("distribution_limit", _UNRECORDED_DISTRIBUTION_LIMIT)
    if limit_before != limit_after:
        warnings.append(f"distribution limit differs: {limit_before!r} vs {limit_after!r}")
    return warnings


def _digest_warnings(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    warnings: list[str] = []
    for key in ("ontology", "dataset"):
        if key == "dataset" and _same_graph_of_same_bytes(before, after):
            continue
        db, da = _digest(before, key), _digest(after, key)
        if db is None:
            warnings.append(f"{key} digest missing in before: change cannot be attributed")
        if da is None:
            warnings.append(f"{key} digest missing in after: change cannot be attributed")
        if db is not None and da is not None and db != da:
            warnings.append(f"{key} digest changed")
    return warnings


def _change(before: Any, after: Any) -> dict[str, Any]:
    """Before/after/absolute/relative change; each derived value is ``None`` when undefined."""
    numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (before, after))
    delta = after - before if numeric else None
    relative = delta / before if numeric and before else None
    return {"before": before, "after": after, "delta": delta, "relative": relative}


def _rate(before: Any, after: Any) -> dict[str, Any]:
    result = _change(before, after)
    del result["relative"]
    return result


def _get(mapping: Any, *path: str) -> Any:
    for key in path:
        if not _is_mapping(mapping):
            return None
        mapping = mapping.get(key)
    return mapping


def _inventory_complete(profile: Mapping[str, Any]) -> bool:
    """False when the term inventory was paged or omitted, so absence from it proves nothing.

    A profile without a page descriptor (an older or hand-built one) is assumed complete.
    """
    page = profile.get("terms_page")
    if not _is_mapping(page):
        return True
    return page.get("returned") == page.get("total")


def _inventory_gap(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any] | None:
    """A ``not_evaluable`` marker naming the incomplete side(s), or ``None`` when both inventories are complete."""
    sides = [name for name, profile in (("before", before), ("after", after)) if not _inventory_complete(profile)]
    if not sides:
        return None
    return {
        "status": "not_evaluable",
        "reason": f"the terms inventory of the {' and '.join(sides)} profile is incomplete (paged or omitted), "
        "so a term missing from it cannot be told from a term that disappeared",
    }


# A term is identified by its kind and its IRI: RDF allows one IRI to be both a class and a property (punning), and
# the inventory then holds two records for it, which no comparison may merge.
TermKey = tuple[str, str]


def _records(profile: Mapping[str, Any]) -> dict[TermKey, Mapping[str, Any]]:
    return {(str(r.get("kind")), str(r["term"])): r for r in profile.get("terms", ()) if _is_mapping(r) and "term" in r}


def _iris(keys: Iterable[TermKey]) -> list[str]:
    """The sorted IRIs of some term keys; a punned IRI moving as both kinds is listed once."""
    return sorted({term for _, term in keys})


def _count(record: Mapping[str, Any] | None) -> int:
    return int(record.get("assertion_count", 0)) if record else 0


def _observed(records: Mapping[TermKey, Mapping[str, Any]]) -> set[TermKey]:
    return {key for key, r in records.items() if _count(r) > 0}


def _growth(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    graph = {
        key: _change(_get(before, "graph", key), _get(after, "graph", key))
        for key in ("triples", "subjects", "predicates", "objects", "typed_subjects")
    }
    rb, ra = _records(before), _records(after)
    metrics = {
        "class": ("assertion_count", "distinct_entity_count"),
        "property": ("assertion_count", "distinct_subject_count", "distinct_object_count"),
    }
    out: dict[str, Any] = {"classes": [], "properties": []}
    for kind, bucket in (("class", "classes"), ("property", "properties")):
        entries: list[tuple[int, str, dict[str, Any]]] = []
        for term in sorted({t for k, t in (rb | ra) if k == kind}):
            key = (kind, term)
            changes = {
                m: _change(int((rb.get(key) or {}).get(m, 0)), int((ra.get(key) or {}).get(m, 0)))
                for m in metrics[kind]
            }
            changed = {m: c for m, c in changes.items() if c["delta"]}
            if changed:
                magnitude = sum(abs(c["delta"]) for c in changes.values())
                entries.append((magnitude, term, {"term": term, "metrics": changes}))
        out[bucket] = [e for _, _, e in sorted(entries, key=lambda e: (-e[0], e[1]))]
    gap = _inventory_gap(before, after)
    if gap is not None:
        out = {"classes": dict(gap), "properties": dict(gap)}
    return {"graph": graph, **out}


def _undeclared(profile: Mapping[str, Any], field: str) -> set[str]:
    return {str(t) for t in profile.get(field, ())}


def _adoption_velocity(after: Mapping[str, Any], ob: set[TermKey], oa: set[TermKey]) -> dict[str, Any]:
    records = _records(after)
    if any(r.get("declared") and not isinstance(r.get("eligible"), bool) for r in records.values()):
        # Without the flag the eligible set is empty, and an empty set would read as "no declared term to adopt"
        # (a null value) when the truth is that the profile does not say which terms count.
        return {
            "status": "not_evaluable",
            "reason": "the after profile's term records lack the boolean `eligible` flag (an older or hand-built "
            "profile), so the set of declared terms that count towards adoption is unknown",
        }
    # The adoption.* set of the after profile (declared, and not deprecated, abstract or excluded), held fixed on
    # both sides so that the two observed counts and the denominator describe the same terms. A term that left the
    # ontology or became ineligible after the baseline is outside both counts, including its before-side use.
    eligible = {key for key, r in records.items() if r.get("declared") and r.get("eligible")}
    obs_b, obs_a = len(eligible & ob), len(eligible & oa)
    return {
        "observed_declared_before": obs_b,
        "observed_declared_after": obs_a,
        "eligible_declared_after": len(eligible),
        "value": (obs_a - obs_b) / len(eligible) if eligible else None,
    }


def _terms(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    rb, ra = _records(before), _records(after)
    ob, oa = _observed(rb), _observed(ra)
    ub_c, ua_c = _undeclared(before, "undeclared_classes"), _undeclared(after, "undeclared_classes")
    ub_p, ua_p = _undeclared(before, "undeclared_predicates"), _undeclared(after, "undeclared_predicates")
    gap = _inventory_gap(before, after)
    inventory_based: dict[str, Any] = {
        "new_terms": _iris(oa - set(rb)),
        "became_unused": _iris(ob - oa),
        "became_used": _iris(key for key in oa & set(rb) if key not in ob),
        "adoption_velocity": _adoption_velocity(after, ob, oa),
    }
    if gap is not None:
        inventory_based = {key: dict(gap) for key in inventory_based}
    return {
        **inventory_based,
        # Per role: an IRI undeclared as both a class and a predicate is two findings, and each list says which.
        "new_undeclared_classes": sorted(ua_c - ub_c),
        "new_undeclared_predicates": sorted(ua_p - ub_p),
        "resolved_undeclared_classes": sorted(ub_c - ua_c),
        "resolved_undeclared_predicates": sorted(ub_p - ua_p),
    }


def _distribution_drift(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    changed: dict[str, Any] = {}
    for prop in sorted(set(before) | set(after)):
        b: Mapping[str, Any] = before.get(prop) or {}
        a: Mapping[str, Any] = after.get(prop) or {}
        counts = {k: _change(int(b.get(k, 0)), int(a.get(k, 0))) for k in sorted(set(b) | set(a))}
        counts = {k: {"before": c["before"], "after": c["after"], "delta": c["delta"]} for k, c in counts.items()}
        if any(c["delta"] for c in counts.values()):
            changed[prop] = {
                "added": sorted(set(a) - set(b)),
                "removed": sorted(set(b) - set(a)),
                "counts": counts,
            }
    return {"changed": changed}


def _literal_distributions(profile: Mapping[str, Any]) -> dict[str, Mapping[str, Any]] | None:
    by_property = _get(profile, "semantic", "literals", "by_property")
    if not _is_mapping(by_property):
        return None
    return {p: v.get("datatype_distribution", {}) for p, v in by_property.items() if _is_mapping(v)}


_NOT_EVALUABLE: dict[str, Any] = {"status": "not_evaluable"}


def _rates(before: Any, after: Any, names: Sequence[str]) -> dict[str, Any]:
    return {n: _rate(_get(before, n), _get(after, n)) for n in names}


def _provenance_sources(profile: Mapping[str, Any]) -> Mapping[str, Mapping[str, Any]] | None:
    sources = _get(profile, "provenance", "sources")
    if not _is_mapping(sources):
        return None
    return {str(k): v for k, v in sources.items() if _is_mapping(v)}


def _triple_shares(sources: Mapping[str, Mapping[str, Any]]) -> dict[str, float | None]:
    total = sum(int(v.get("triples") or 0) for v in sources.values())
    return {k: (int(v.get("triples") or 0) / total if total else None) for k, v in sources.items()}


def _source_drift(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    sb, sa = _provenance_sources(before), _provenance_sources(after)
    if sb is None or sa is None:
        return {"status": "not_evaluable", "reason": "both profiles need provenance to compare sources"}
    shb, sha = _triple_shares(sb), _triple_shares(sa)
    common = sorted(set(sb) & set(sa))
    share: dict[str, Any] = {}
    for name in sorted(set(sb) | set(sa)):
        change = _rate(shb.get(name), sha.get(name))
        share[name] = change
    return {
        "status": "evaluated",
        "added": sorted(set(sa) - set(sb)),
        "removed": sorted(set(sb) - set(sa)),
        "triple_share": share,
        "undeclared_class_count": {
            n: _rate(int(sb[n].get("undeclared_class_count") or 0), int(sa[n].get("undeclared_class_count") or 0))
            for n in common
        },
        "domain_violation_rate": {
            n: _rate(
                _get(sb[n], "domain_range", "domain", "violation_rate"),
                _get(sa[n], "domain_range", "domain", "violation_rate"),
            )
            for n in common
        },
    }


def _drift(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    db, da = _literal_distributions(before), _literal_distributions(after)
    datatypes = _distribution_drift(db, da) if db is not None and da is not None else dict(_NOT_EVALUABLE)
    langs_b = {t: r.get("languages", {}) for (k, t), r in _records(before).items() if k == "property"}
    langs_a = {t: r.get("languages", {}) for (k, t), r in _records(after).items() if k == "property"}
    gap = _inventory_gap(before, after)
    languages = dict(gap) if gap is not None else _distribution_drift(langs_b, langs_a)
    sb, sa = before.get("semantic"), after.get("semantic")
    both = isinstance(sb, Mapping) and isinstance(sa, Mapping)
    domain_range: dict[str, Any] = dict(_NOT_EVALUABLE)
    literals: dict[str, Any] = dict(_NOT_EVALUABLE)
    if both and _get(sb, "domain_range") and _get(sa, "domain_range"):
        domain_range = {
            side: _rates(
                _get(sb, "domain_range", side),
                _get(sa, "domain_range", side),
                ("violation_rate", "unknown_rate", "compatible_rate"),
            )
            for side in ("domain", "range")
        }
    lb, la = _get(sb, "literals"), _get(sa, "literals")
    if both and lb is not None and la is not None:
        literals = _rates(lb, la, ("invalid_lexical_form_rate",))
        literals["declared_range_conformance"] = _rates(
            _get(lb, "declared_range_conformance"),
            _get(la, "declared_range_conformance"),
            ("conformance_rate", "omission_rate"),
        )
    return {
        "datatypes": datatypes,
        "languages": languages,
        "domain_range": domain_range,
        "literals": literals,
        "sources": _source_drift(before, after),
        "typed_entity_rate": _rate(
            _get(before, "graph", "typed_entity_rate"), _get(after, "graph", "typed_entity_rate")
        ),
    }


def _churn(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    ob, oa = _observed(_records(before)), _observed(_records(after))
    union = ob | oa
    added, removed = len(oa - ob), len(ob - oa)
    unavailable = {"status": "not_evaluable", "reason": _NO_ENTITY_SETS}
    gap = _inventory_gap(before, after)
    return {
        "terms": dict(gap)
        if gap is not None
        else {
            "added": added,
            "removed": removed,
            "union": len(union),
            "churn_rate": (added + removed) / len(union) if union else None,
        },
        "entity_churn": dict(unavailable),
        "update_rate": dict(unavailable),
        "deletion_rate": dict(unavailable),
        "freshness": dict(unavailable),
        "stale_data_rate": dict(unavailable),
    }


def _semantic(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    sb, sa = before.get("semantic"), after.get("semantic")
    if not isinstance(sb, Mapping) or not isinstance(sa, Mapping):
        return dict(_NOT_EVALUABLE)
    graph_rates = ("multi_typing_rate", "generic_type_rate", "hierarchy_coverage_rate", "leaf_typed_entity_rate")
    return {
        "hierarchy": _rates(_get(sb, "hierarchy", "graph"), _get(sa, "hierarchy", "graph"), graph_rates),
        "disjointness": _rates(
            _get(sb, "hierarchy", "disjointness"), _get(sa, "hierarchy", "disjointness"), ("co_occurrence_rate",)
        ),
    }


def _status(before: Any, after: Any) -> str:
    if before is None or after is None:
        return "unknown"
    return "unchanged" if before == after else "changed"


def _attribution(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    cb, ca = _ctx(before), _ctx(after)
    inference = [tuple(c.get(k) for k in ("reasoning", "input_inference", "data_status")) for c in (cb, ca)]
    return {
        "ontology": _status(_digest(before, "ontology"), _digest(after, "ontology")),
        "dataset": "unchanged"
        if _same_graph_of_same_bytes(before, after)
        else _status(_digest(before, "dataset"), _digest(after, "dataset")),
        "source_system": _status(cb.get("source_system"), ca.get("source_system")),
        "tenant": _status(cb.get("tenant"), ca.get("tenant")),
        "mapper": _status(cb.get("pipeline_version"), ca.get("pipeline_version")),
        "inference_config": "unchanged" if inference[0] == inference[1] else "changed",
        "sample": "unchanged" if cb.get("sample") == ca.get("sample") else "changed",
    }


def _gap_warnings(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    gap = _inventory_gap(before, after)
    return [] if gap is None else [f"terms inventory is incomplete: {gap['reason']}"]


def diff_profiles(before: Mapping[str, Any], after: Mapping[str, Any], *, force: bool = False) -> dict[str, Any]:
    """Diff two profiles. Refuses (``changes: None``) when not comparable unless ``force``."""
    check = check_comparable(before, after)
    if not check["comparable"] and not force:
        return {"comparable": False, "reasons": check["reasons"], "changes": None}
    return {
        "comparable": True,
        "forced": not check["comparable"],
        "reasons": check["reasons"],
        "warnings": [*check["warnings"], *_gap_warnings(before, after)],
        "attribution": _attribution(before, after),
        "growth": _growth(before, after),
        "terms": _terms(before, after),
        "drift": _drift(before, after),
        "churn": _churn(before, after),
        "semantic": _semantic(before, after),
    }


def detect_change_points(
    series: Sequence[float | int | None], *, threshold: float = 3.0, window: int = 5
) -> list[dict[str, Any]]:
    """Flag points far from the median of the preceding ``window`` non-None points.

    ``z = 0.6745 * (value - median) / MAD`` (robust z-score). ``None`` entries are skipped and never
    count toward history; at least 3 prior points are required. When MAD is zero (constant or
    majority-constant window; this makes small jitter after a flat run noisy, and a level shift can be
    flagged on consecutive points until the window absorbs it) the mean absolute deviation, scaled by
    1.2533, is the fallback; if that is also zero the window is constant: any differing value is
    flagged with ``z = None`` (undefined, not infinite) and an equal value is never flagged.
    """
    found: list[dict[str, Any]] = []
    history: list[float | int] = []
    for index, value in enumerate(series):
        if value is None:
            continue
        prior = history[-window:]
        history.append(value)
        if len(prior) < _MIN_HISTORY:
            continue
        base = median(prior)
        mad = median(abs(x - base) for x in prior)
        if mad > 0:
            z: float | None = 0.6745 * (value - base) / mad
        else:
            mean_dev = sum(abs(x - base) for x in prior) / len(prior)
            z = (value - base) / (1.2533 * mean_dev) if mean_dev > 0 else None
        flagged = value != base if z is None else math.fabs(z) >= threshold
        if flagged:
            found.append({"index": index, "value": value, "baseline_median": base, "z": z})
    return found


def _texts(value: object) -> tuple[str, ...]:
    return tuple(v for v in value if isinstance(v, str)) if _is_list(value) else ()


def _leaves_out(profile: Mapping[str, Any]) -> Callable[[TermKey], bool]:
    """Whether the profile left a term out of its statistics. Read from the context: an excluded predicate that the
    ontology does not declare has no record that could say so."""
    predicates = frozenset(_texts(_ctx(profile).get("excluded_predicates")))
    namespaces = _texts(_ctx(profile).get("excluded_namespaces"))
    return lambda key: key[0] == "property" and (key[1] in predicates or key[1].startswith(namespaces))


def _term_history(profiles: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if any(
        "terms" not in p or not isinstance(p.get("terms"), Sequence) or not _inventory_complete(p) for p in profiles
    ):
        unavailable = {
            "status": "not_evaluable",
            "reason": "every profile needs a complete terms listing (not paged or omitted)",
        }
        return {
            "term_history": dict(unavailable),
            "terms_became_unused": dict(unavailable),
            "terms_reappeared": dict(unavailable),
        }
    records = [_records(p) for p in profiles]
    seen: dict[TermKey, list[int]] = {}
    for index, recs in enumerate(records):
        for key, record in recs.items():
            if _count(record) > 0:
                seen.setdefault(key, []).append(index)
    # The history is keyed by IRI. An IRI observed as both a class and a property in the series (punning) has one
    # history per kind, keyed "<iri> [class]" and "<iri> [property]", so the two never overwrite each other.
    kinds_of: dict[str, set[str]] = {}
    for kind, term in seen:
        kinds_of.setdefault(term, set()).add(kind)
    left_out = [_leaves_out(p) for p in profiles]
    history: dict[str, Any] = {}
    unused: list[str] = []
    for key in sorted(seen, key=lambda k: (k[1], k[0])):
        kind, term = key
        name = f"{term} [{kind}]" if len(kinds_of[term]) > 1 else term
        indices = seen[key]
        excluded = [i for i, leaves_out in enumerate(left_out) if leaves_out(key)]
        # A profile that left the term out says nothing about it: neither that it was there nor that it was not.
        absent = [i for i in range(len(profiles)) if i not in indices and i not in excluded]
        history[name] = {
            "kind": kind,
            "first_seen_index": indices[0],
            "last_seen_index": indices[-1],
            "observed_in": len(indices),
            "gaps": [i for i in absent if indices[0] < i < indices[-1]],
            "excluded_in": excluded,
        }
        if any(i > indices[-1] for i in absent):
            unused.append(name)
    return {
        "term_history": history,
        "terms_became_unused": unused,
        "terms_reappeared": [t for t, h in history.items() if h["gaps"]],
    }


def regression_report(profiles: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Pairwise diffs of an ordered series, key-metric series and change points per comparable segment."""
    pairs = [diff_profiles(profiles[i], profiles[i + 1]) for i in range(len(profiles) - 1)]
    gaps = [
        {"before_index": i, "after_index": i + 1, "reasons": p["reasons"]}
        for i, p in enumerate(pairs)
        if not p["comparable"]
    ]
    series: dict[str, list[Any]] = {
        "triples": [_get(p, "graph", "triples") for p in profiles],
        "typed_entity_rate": [_get(p, "graph", "typed_entity_rate") for p in profiles],
        "undeclared_classes": [len(p.get("undeclared_classes", ())) for p in profiles],
        "undeclared_predicates": [len(p.get("undeclared_predicates", ())) for p in profiles],
    }
    segments: list[list[int]] = []
    start = 0
    for gap in gaps:
        segments.append([start, gap["before_index"]])
        start = gap["after_index"]
    if profiles:
        segments.append([start, len(profiles) - 1])
    change_points: dict[str, list[dict[str, Any]]] = {}
    for name, values in series.items():
        points: list[dict[str, Any]] = []
        for lo, hi in segments:
            points += [{**p, "index": p["index"] + lo} for p in detect_change_points(values[lo : hi + 1])]
        change_points[name] = points
    return {
        **_term_history(profiles),
        "pairs": pairs,
        "non_comparable_pairs": gaps,
        "segments": segments,
        "series": series,
        "change_points": change_points,
    }
