"""Datatype and literal quality profiling (docs/population-metrics.md, section 6).

Observation only: these metrics describe the asserted literals of one graph. They do not say
that the ontology picked the right datatype, and they never produce a score. ``rdf:type``
triples are excluded everywhere. Rates are ``None`` when their denominator is zero.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from typing import Any

from rdflib import RDF, RDFS, XSD, Graph, Literal, URIRef
from rdflib.term import Node

from .stats import summarize

MAX_SAMPLES = 20
_XSD_STRING = str(XSD.string)
_LANG_STRING = str(RDF.langString)

# Shape-only BCP47 check (case-insensitive): alpha{2,8} or private-use "x-...", followed by
# subtags of 1-8 alphanumerics. This is NOT validation against the IANA registry.
_LANG_SHAPE = re.compile(r"^(?:[a-z]{2,8}|x)(?:-[a-z0-9]{1,8})*$", re.IGNORECASE)


_XSD_NS = str(XSD)
_INT_RE = re.compile(r"^[+-]?[0-9]+$")
_U64 = 2**64 - 1
# Value-space bounds (inclusive, None = unbounded) of the XSD integer family.
_INT_BOUNDS: dict[str, tuple[int | None, int | None]] = {
    _XSD_NS + name: bounds
    for name, bounds in {
        "integer": (None, None),
        "byte": (-(2**7), 2**7 - 1),
        "short": (-(2**15), 2**15 - 1),
        "int": (-(2**31), 2**31 - 1),
        "long": (-(2**63), 2**63 - 1),
        "unsignedByte": (0, 2**8 - 1),
        "unsignedShort": (0, 2**16 - 1),
        "unsignedInt": (0, 2**32 - 1),
        "unsignedLong": (0, _U64),
        "positiveInteger": (1, None),
        "negativeInteger": (None, -1),
        "nonPositiveInteger": (None, 0),
        "nonNegativeInteger": (0, None),
    }.items()
}
_TZ_TYPES = frozenset(_XSD_NS + n for n in ("dateTime", "dateTimeStamp", "time"))
_TIME = r"(?:(?P<h>[0-9]{2}):(?P<mi>[0-9]{2}):(?P<s>[0-9]{2})(?:\.[0-9]+)?)"
_TZ = r"(?P<tz>Z|[+-][0-9]{2}:[0-9]{2})?"
_DATETIME_RE = re.compile(r"^-?[0-9]{4,}-(?P<mo>[0-9]{2})-(?P<d>[0-9]{2})T" + _TIME + _TZ + "$")
_TIME_RE = re.compile("^" + _TIME + _TZ + "$")
_MAX_MINUTE, _MAX_HOUR, _MAX_MONTH, _MAX_DAY, _MAX_TZ_HOUR = 59, 24, 12, 31, 14
_MIN_COLLISION_FORMS = 2
_WS = re.compile(r"\s+")


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _datatype(lit: Literal) -> str:
    if lit.language:
        return _LANG_STRING
    return str(lit.datatype) if lit.datatype is not None else _XSD_STRING


def _numeric_range(items: list[tuple[str, str, Literal]]) -> dict[str, Any]:
    evaluated = 0
    samples: list[dict[str, str]] = []
    for subject, prop, lit in items:
        bounds = _INT_BOUNDS.get(_datatype(lit)) if lit.language is None else None
        lexical = _WS.sub(" ", str(lit).strip())
        if bounds is None or not _INT_RE.match(lexical):
            continue
        evaluated += 1
        value = int(lexical)
        low, high = bounds
        if (low is not None and value < low) or (high is not None and value > high):
            samples.append({"subject": subject, "property": prop, "lexical": str(lit), "datatype": _datatype(lit)})
    samples.sort(key=lambda s: (s["property"], s["subject"], s["lexical"], s["datatype"]))
    return {
        "evaluated_count": evaluated,
        "violation_count": len(samples),
        "violation_rate": _rate(len(samples), evaluated),
        "samples": samples[:MAX_SAMPLES],
    }


def _timezone_state(lit: Literal) -> bool | None:
    """True/False = well-formed with/without timezone; None = not evaluated."""
    dt = _datatype(lit)
    if dt not in _TZ_TYPES or lit.language:
        return None
    text = _WS.sub(" ", str(lit).strip())
    m = (_TIME_RE if dt.endswith("#time") else _DATETIME_RE).match(text)
    if m is None:
        return None
    parts = m.groupdict()
    h, mi, sec = int(parts["h"]), int(parts["mi"]), int(parts["s"])
    if mi > _MAX_MINUTE or sec > _MAX_MINUTE or h > _MAX_HOUR or (h == _MAX_HOUR and (mi or sec)):
        return None
    if "mo" in parts and not (1 <= int(parts["mo"]) <= _MAX_MONTH and 1 <= int(parts["d"]) <= _MAX_DAY):
        return None
    tz = parts["tz"]
    if tz is not None and tz != "Z" and (int(tz[1:3]) > _MAX_TZ_HOUR or int(tz[4:6]) > _MAX_MINUTE):
        return None
    return tz is not None


def _timezone_consistency(items: list[tuple[str, str, Literal]]) -> dict[str, Any]:
    states = [s for s in (_timezone_state(lit) for _, _, lit in items) if s is not None]
    with_tz = sum(states)
    return {
        "evaluated_count": len(states),
        "with_timezone": with_tz,
        "without_timezone": len(states) - with_tz,
        "consistent": (with_tz in (0, len(states))) if states else None,
        "timezone_rate": _rate(with_tz, len(states)),
    }


def _normalize(text: str) -> str:
    return _WS.sub(" ", unicodedata.normalize("NFKC", text).casefold().strip())


def _normalization_collisions(items: list[tuple[str, str, Literal]]) -> dict[str, Any]:
    """Group string-like literals by (property, language, normalized form); >= 2 distinct forms collide."""
    groups: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for _, prop, lit in items:
        if _datatype(lit) in (_XSD_STRING, _LANG_STRING):
            groups[(prop, (lit.language or "").lower(), _normalize(str(lit)))].append(str(lit))
    colliding = sorted((k, v) for k, v in groups.items() if len(set(v)) >= _MIN_COLLISION_FORMS)
    return {
        "group_count": len(colliding),
        "literal_count_involved": sum(len(v) for _, v in colliding),
        "samples": [
            {"normalized": k[2], "forms": sorted(set(v))}
            for k, v in sorted(colliding, key=lambda kv: (kv[0][2], kv[0][1], kv[0][0]))[:MAX_SAMPLES]
        ],
    }


def _is_plain_or_tagged(lit: Literal) -> bool:
    return lit.language is not None or lit.datatype is None


def _range_block(declared: str, lits: list[Literal]) -> dict[str, Any]:
    conforming = sum(1 for lit in lits if _datatype(lit) == declared)
    omitted = sum(1 for lit in lits if declared != _XSD_STRING and _is_plain_or_tagged(lit))
    return _range_counts(declared, len(lits), conforming, omitted)


def _range_counts(declared: str | None, total: int, conforming: int, omitted: int) -> dict[str, Any]:
    out: dict[str, Any] = {} if declared is None else {"declared_range": declared}
    out.update(
        {
            "literal_count": total,
            "conforming": conforming,
            "nonconforming": total - conforming,
            "omitted": omitted,
            "conformance_rate": _rate(conforming, total),
            "omission_rate": _rate(omitted, total),
        }
    )
    return out


def _declared_ranges(ontology: Graph) -> dict[str, str]:
    """Property -> declared range, only where it is exactly one XSD datatype."""
    ranges: dict[str, set[Node]] = defaultdict(set)
    for p, o in ontology.subject_objects(RDFS.range):
        ranges[str(p)].add(o)
    return {
        p: str(next(iter(objs)))
        for p, objs in ranges.items()
        if len(objs) == 1 and isinstance(next(iter(objs)), URIRef) and str(next(iter(objs))).startswith(_XSD_NS)
    }


def _metrics(items: list[tuple[str, str, Literal]]) -> dict[str, Any]:
    distribution: dict[str, int] = defaultdict(int)
    evaluable = invalid = unevaluable = 0
    samples: list[dict[str, str]] = []
    tagged = bad_tags = string_like = empty = blank = 0
    lengths: list[int] = []
    for subject, prop, lit in items:
        dt = _datatype(lit)
        distribution[dt] += 1
        is_string = dt in (_XSD_STRING, _LANG_STRING)
        if is_string:
            string_like += 1
            text = str(lit)
            lengths.append(len(text))
            if text == "":
                empty += 1
            elif text.strip() == "":
                blank += 1
            if lit.language:
                tagged += 1
                if not _LANG_SHAPE.match(lit.language):
                    bad_tags += 1
            evaluable += 1  # any string is a valid lexical form
            continue
        # rdflib quirk: ill_typed is None both for unknown datatypes and for many well-typed
        # literals (e.g. "3"^^xsd:integer), so a parsed value also proves evaluability.
        if lit.ill_typed is None and lit.value is None:
            unevaluable += 1
            continue
        evaluable += 1
        if lit.ill_typed:
            invalid += 1
            samples.append({"subject": subject, "property": prop, "lexical": str(lit), "datatype": dt})
    samples.sort(key=lambda s: (s["property"], s["subject"], s["lexical"], s["datatype"]))
    return {
        "literal_count": len(items),
        "datatype_distribution": dict(sorted(distribution.items())),
        "evaluable_literal_count": evaluable,
        "unevaluable_datatype_count": unevaluable,
        "invalid_lexical_form_count": invalid,
        "invalid_lexical_form_rate": _rate(invalid, evaluable),
        "invalid_lexical_form_samples": samples[:MAX_SAMPLES],
        "string_like_count": string_like,
        "language_tagged_count": tagged,
        "language_tag_invalid_count": bad_tags,
        "language_coverage_denominator": string_like,
        "language_coverage_rate": _rate(tagged, string_like),
        "empty_string_count": empty,
        "empty_string_rate": _rate(empty, string_like),
        "whitespace_only_count": blank,
        "whitespace_only_rate": _rate(blank, string_like),
        "literal_length": summarize(lengths),
        "numeric_range": _numeric_range(items),
        "timezone_consistency": _timezone_consistency(items),
        "normalization_collisions": _normalization_collisions(items),
        "declared_range_conformance": None,
    }


def profile_literals(data: Graph, *, ontology: Graph | None = None) -> dict[str, Any]:
    """Profile the asserted literals of ``data``; graph-level metrics, ``by_property`` and drift.

    Invalid means ``Literal.ill_typed is True``. Datatypes rdflib cannot validate are counted
    in ``unevaluable_datatype_count`` and never as invalid. Plain and language-tagged literals
    are string-like and always evaluable. Language tag checks are shape-only, not registry
    validation. ``language_coverage_rate`` = tagged / string-like (denominator reported).

    Additive metrics: ``numeric_range`` (XSD integer-family value-space violations, lexical
    form checked here, not via rdflib), ``timezone_consistency`` (lexical, dateTime /
    dateTimeStamp / time), ``normalization_collisions`` (per property and language tag) and,
    when ``ontology`` is given, ``declared_range_conformance`` for properties whose single
    ``rdfs:range`` is an XSD datatype (exact datatype match, no subtype derivation; ``None``
    otherwise).
    """
    items: list[tuple[str, str, Literal]] = []
    for subj, pred, obj in data:
        if isinstance(obj, Literal) and pred != RDF.type:
            items.append((str(subj), str(pred), obj))
    by_prop: dict[str, list[tuple[str, str, Literal]]] = defaultdict(list)
    for item in items:
        by_prop[item[1]].append(item)

    result = _metrics(items)
    result["by_property"] = {p: _metrics(by_prop[p]) for p in sorted(by_prop)}
    if ontology is not None:
        declared = _declared_ranges(ontology)
        agg = [0, 0, 0, 0]  # properties, literals, conforming, omitted
        for p in sorted(by_prop):
            if p in declared:
                block = _range_block(declared[p], [lit for _, _, lit in by_prop[p]])
                result["by_property"][p]["declared_range_conformance"] = block
                agg[0] += 1
                agg[1] += block["literal_count"]
                agg[2] += block["conforming"]
                agg[3] += block["omitted"]
        result["declared_range_conformance"] = {
            "properties_evaluated": agg[0],
            **_range_counts(None, agg[1], agg[2], agg[3]),
        }
    drift: dict[str, Any] = {}
    for p in sorted(by_prop):
        used = sorted({_datatype(lit) for _, _, lit in by_prop[p]})
        mixed = len(used) > 1
        drift[p] = {"mixed_datatypes": mixed, "datatypes": used if mixed else None}
    result["datatype_drift"] = drift
    return result
