"""Datatype and literal quality profiling (docs/population-metrics.md, section 6).

Observation only: these metrics describe the asserted literals of one graph. They do not say
that the ontology picked the right datatype, and they never produce a score. ``rdf:type``
triples are excluded everywhere. Rates are ``None`` when their denominator is zero.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from rdflib import RDF, XSD, Graph, Literal

from .stats import summarize

MAX_SAMPLES = 20
_XSD_STRING = str(XSD.string)
_LANG_STRING = str(RDF.langString)

# Shape-only BCP47 check (case-insensitive): alpha{2,8} or private-use "x-...", followed by
# subtags of 1-8 alphanumerics. This is NOT validation against the IANA registry.
_LANG_SHAPE = re.compile(r"^(?:[a-z]{2,8}|x)(?:-[a-z0-9]{1,8})*$", re.IGNORECASE)


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _datatype(lit: Literal) -> str:
    if lit.language:
        return _LANG_STRING
    return str(lit.datatype) if lit.datatype is not None else _XSD_STRING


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
    }


def profile_literals(data: Graph) -> dict[str, Any]:
    """Profile the asserted literals of ``data``; graph-level metrics, ``by_property`` and drift.

    Invalid means ``Literal.ill_typed is True``. Datatypes rdflib cannot validate are counted
    in ``unevaluable_datatype_count`` and never as invalid. Plain and language-tagged literals
    are string-like and always evaluable. Language tag checks are shape-only, not registry
    validation. ``language_coverage_rate`` = tagged / string-like (denominator reported).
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
    drift: dict[str, Any] = {}
    for p in sorted(by_prop):
        used = sorted({_datatype(lit) for _, _, lit in by_prop[p]})
        mixed = len(used) > 1
        drift[p] = {"mixed_datatypes": mixed, "datatypes": used if mixed else None}
    result["datatype_drift"] = drift
    return result
