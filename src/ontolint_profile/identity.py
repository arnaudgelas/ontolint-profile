"""Identity and linkage profile of the input data (family 8 of ``docs/population-metrics.md``).

Only the input's triples are examined; ``rdf:type`` triples are excluded from link metrics. No
network access ever happens: broken external links are reported as ``not_evaluable`` because
checking them needs dereferencing URLs. Output is JSON-compatible, sorted and deterministic,
and there is deliberately no aggregate score. Rates are ``None`` when their denominator is 0.

Heuristics
----------
* Local authority: ``scheme://host[:port]`` of IRI subjects, unless ``local_authorities`` is set,
  in which case exactly those authorities are local.
* Nodes: IRIs and blank nodes that are subjects, or objects of non-``rdf:type`` triples whose
  object is an IRI or blank node. A node is isolated when it has no incident non-``rdf:type``
  resource edge, in either direction. A record with only literals and types is isolated (it links to
  nothing and nothing links to it) without being defective, so the rate describes linkage, not quality.
* Link metrics: ``iri_object_triples`` counts non-``rdf:type`` triples whose object is an IRI. A blank
  node has no authority, so it is neither local nor external and is not part of that denominator.
* Status: ``not_evaluable`` (the configuration or ontology the check needs is missing),
  ``not_applicable`` (the ontology declares nothing to check), ``not_observed`` (the data never uses
  what the check is about, so a clean result would say nothing), else ``observed_invalid`` (at least
  one finding) or ``observed_valid`` (none). They are the statuses of ``docs/population-metrics.md``.
* URI normalization: lowercase scheme and host, drop default ports (80 http, 443 https), resolve
  dot-segments, uppercase percent-encoding hex and decode unreserved characters, and treat an
  empty path as ``/``. Trailing slashes and path case are NOT folded (distinct resources), and
  reserved escapes such as ``%2F`` are never decoded.
* Namespace migration: an IRI's local name is its fragment, else its last path segment (must be
  non-empty). IRIs sharing a local name and the same path-part of the namespace, but whose
  ``scheme://host`` differs (http vs https, or an old vs a new host), form a candidate group.
  Same host with a different path is deliberately NOT reported (conservative: such IRIs are
  usually unrelated vocabularies that happen to share a term name).
* Fingerprints: values are NFKC-normalized, casefolded and whitespace-collapsed; the fingerprint
  of an entity is the sorted values per property, over all fingerprint properties.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from rdflib import RDF, BNode, Graph, URIRef
from rdflib.namespace import OWL

from ontolint_profile.stats import DEFAULT_DISTRIBUTION_LIMIT, summarize

from ._blank_labels import BlankLabels
from ._strings import plain_strings

_DEFAULT_PORTS = {"http": "80", "https": "443"}
_URI_RE = re.compile(r"^([^:/?#]+):(?://([^/?#]*))?([^?#]*)(\?[^#]*)?(#.*)?$", re.DOTALL)
_PCT_RE = re.compile(r"%([0-9A-Fa-f]{2})")
_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")


@dataclass(frozen=True)
class IdentityConfig:
    identifier_properties: frozenset[str] = frozenset()
    fingerprint_properties: frozenset[str] = frozenset()
    local_authorities: frozenset[str] = frozenset()
    sample_limit: int = 20


def _split(iri: str) -> tuple[str, str | None, str, str, str] | None:
    m = _URI_RE.match(iri)
    if not m:
        return None
    scheme, auth, path, query, frag = m.groups()
    return scheme, auth, path or "", query or "", frag or ""


def _authority(iri: str) -> str:
    """``scheme://host[:port]``, normalized, and without any credentials the IRI carries.

    Normalizing first means ``HTTPS://E.TEST:443/x`` and ``https://e.test/x`` are the same authority, and dropping
    userinfo keeps ``https://user:password@host/`` from putting the password into a report.
    """
    parts = _split(normalize_iri(iri))
    if parts is None:
        return ""
    scheme, auth, *_ = parts
    return f"{scheme}://{auth.rpartition('@')[2]}" if auth is not None else f"{scheme}:"


def _pct(text: str) -> str:
    def fix(m: re.Match[str]) -> str:
        ch = chr(int(m.group(1), 16))
        return ch if ch in _UNRESERVED else "%" + m.group(1).upper()

    return _PCT_RE.sub(fix, text)


def _dot_segments(path: str) -> str:
    out: list[str] = []
    segments = path.split("/")
    for i, seg in enumerate(segments):
        last = i == len(segments) - 1
        if seg == ".":
            if last:
                out.append("")
        elif seg == "..":
            if len(out) > 1:
                out.pop()
            if last:
                out.append("")
        else:
            out.append(seg)
    return "/".join(out)


def normalize_iri(iri: str) -> str:
    parts = _split(iri)
    if parts is None:
        return iri
    scheme, auth, path, query, frag = parts
    scheme = scheme.lower()
    head = f"{scheme}:"
    if auth is not None:
        userinfo, at, hostport = auth.rpartition("@")
        host, colon, port = hostport.rpartition(":")
        if not colon or not port.isdigit():
            host, colon, port = hostport, "", ""
        if port == _DEFAULT_PORTS.get(scheme) or (colon and not port):
            colon, port = "", ""
        auth = f"{userinfo}{at}{host.lower()}{colon}{port}"
        path = _dot_segments(path) if path.startswith("/") else path
        if not path:
            path = "/"
        head += "//" + auth
    return head + _pct(path) + _pct(query) + _pct(frag)


def _local_split(iri: str) -> tuple[str, str] | None:
    """Return (local_name, namespace) or ``None`` when there is no usable local name."""
    cut = max(iri.rfind("#"), iri.rfind("/"))
    if cut < 0:
        return None
    local = iri[cut + 1 :]
    if not local:
        return None
    return local, iri[: cut + 1]


def _is_res(term: Any) -> bool:
    return isinstance(term, URIRef | BNode)


def _fp(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(unicodedata.normalize("NFKC", folded).split())


def _not_evaluable(reason: str) -> dict[str, Any]:
    return {"status": "not_evaluable", "reason": reason}


def _verdict(findings: int) -> str:
    return "observed_invalid" if findings else "observed_valid"


def _rate(num: int, den: int) -> float | None:
    return num / den if den else None


Triples = list[tuple[Any, Any, Any]]


def _same_as(triples: Triples, data: Graph) -> dict[str, Any]:
    stated = [(s, o) for s, p, o in triples if p == OWL.sameAs]
    same = [(s, o) for s, o in stated if _is_res(o)]  # a literal is no individual, so it has no equivalent
    reciprocal = sum(1 for s, o in same if (o, OWL.sameAs, s) in data)
    return {
        "count": len(same),
        "literal_object_count": len(stated) - len(same),
        "reciprocal_count": reciprocal,
        "reciprocal_rate": _rate(reciprocal, len(same)),
        "self_links": sum(1 for s, o in same if s == o),
    }


def _local_authorities(cfg: IdentityConfig, subjects: set[Any]) -> set[str]:
    if cfg.local_authorities:
        return {_authority(a) for a in cfg.local_authorities}
    return {_authority(str(s)) for s in subjects if isinstance(s, URIRef)}


def _links(iri_obj: Triples, local: set[str], distribution_limit: int) -> dict[str, Any]:
    ext_counts: dict[str, int] = defaultdict(int)
    for _, _, o in iri_obj:
        auth = _authority(str(o))
        if auth not in local:
            ext_counts[auth] += 1
    ext_total = sum(ext_counts.values())
    ranked = sorted(ext_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return {
        "local_authorities": sorted(local),
        "iri_object_triples": len(iri_obj),
        "external_link_count": ext_total,
        "external_link_rate": _rate(ext_total, len(iri_obj)),
        "external_authorities": [{"authority": a, "count": c} for a, c in ranked[:distribution_limit]],
        "external_authorities_other": sum(c for _, c in ranked[distribution_limit:]),
        "external_authorities_truncated": len(ranked) > distribution_limit,
        "broken_external_links": _not_evaluable(
            "checking external links requires dereferencing URLs, which the profiler never does"
        ),
    }


def _nodes(subjects: set[Any], non_type: Triples) -> tuple[set[Any], set[Any]]:
    nodes: set[Any] = {s for s in subjects if _is_res(s)}
    connected: set[Any] = set()
    for s, _, o in non_type:
        if _is_res(o):
            nodes.add(o)
            connected.add(s)
            connected.add(o)
    return nodes, connected


def _dangling(iri_obj: Triples, local: set[str], subjects: set[Any], limit: int) -> dict[str, Any]:
    local_objects = {o for _, _, o in iri_obj if _authority(str(o)) in local}
    dangling = sorted(str(o) for o in local_objects if o not in subjects)
    return {
        "distinct_local_objects": len(local_objects),
        "dangling_count": len(dangling),
        "dangling_rate": _rate(len(dangling), len(local_objects)),
        "samples": dangling[:limit],
    }


def _all_iris(triples: Triples) -> set[str]:
    return {str(t) for triple in triples for t in triple if isinstance(t, URIRef)}


def _uri_normalization(iris: set[str], limit: int) -> dict[str, Any]:
    groups: dict[str, list[str]] = defaultdict(list)
    for iri in iris:
        groups[normalize_iri(iri)].append(iri)
    collisions = sorted((k, sorted(v)) for k, v in groups.items() if len(v) > 1)
    return {
        "collision_group_count": len(collisions),
        "colliding_iri_count": sum(len(v) for _, v in collisions),
        "samples": [{"normalized": k, "iris": v} for k, v in collisions[:limit]],
    }


def _namespace_migration(iris: set[str], limit: int) -> dict[str, Any]:
    mig: dict[tuple[str, str], list[str]] = defaultdict(list)
    for iri in iris:
        split = _local_split(iri)
        parts = _split(iri)
        if split is None or parts is None or parts[1] is None:
            continue
        local_name, namespace = split
        prefix = f"{parts[0].lower()}://{parts[1].lower()}"
        if namespace.lower().startswith(prefix):
            mig[(local_name, namespace[len(prefix) :])].append(iri)
    candidates = sorted(
        (name, sorted(members))
        for (name, _), members in mig.items()
        if len({_authority(m).lower() for m in members}) > 1
    )
    return {
        "candidate_group_count": len(candidates),
        "samples": [{"local_name": n, "iris": m} for n, m in candidates[:limit]],
    }


def _blank_nodes(nodes: set[Any], non_type: Triples) -> dict[str, Any]:
    bnodes = {n for n in nodes if isinstance(n, BNode)}
    in_deg: dict[Any, int] = dict.fromkeys(bnodes, 0)
    per_entity: dict[Any, set[Any]] = defaultdict(set)
    for s, _, o in non_type:
        if isinstance(o, BNode):
            in_deg[o] += 1
            if isinstance(s, URIRef):
                per_entity[s].add(o)
    return {
        "count": len(bnodes),
        "ratio_of_nodes": _rate(len(bnodes), len(nodes)),
        "referenced_more_than_once": sum(1 for d in in_deg.values() if d > 1),
        "in_degree": summarize(in_deg.values()),
        "per_entity": summarize(len(v) for v in per_entity.values()),
    }


def _functional_conflicts(triples: Triples, ontology: Graph | None, limit: int, labels: BlankLabels) -> dict[str, Any]:
    """Subjects with several distinct values for a property the ontology declares ``owl:FunctionalProperty``.

    Configured identifier properties are deliberately not added: an entity can carry several identifiers (a
    former and a current code), and the duplicate check already reports a value shared by several entities.
    """
    if ontology is None:
        return _not_evaluable(
            "no ontology: functional properties are declared there, and identifier properties are not assumed "
            "functional"
        )
    functional = {str(s) for s in ontology.subjects(RDF.type, OWL.FunctionalProperty) if isinstance(s, URIRef)}
    values_by: dict[tuple[str, Any], set[Any]] = defaultdict(set)
    for s, p, o in triples:
        if str(p) in functional:
            values_by[(str(p), s)].add(o)
    conflicts = sorted(
        (prop, labels(subj), sorted(labels(v) for v in vals))
        for (prop, subj), vals in values_by.items()
        if len(vals) > 1
    )
    observed = {prop for prop, _ in values_by}
    counts: dict[str, Any] = {
        "declared_property_count": len(functional),
        "observed_property_count": len(observed),
        "conflicting_subject_count": len(conflicts),
        "samples": [{"property": p, "subject": s, "values": v} for p, s, v in conflicts[:limit]],
    }
    if not functional:
        return {"status": "not_applicable", "reason": "the ontology declares no owl:FunctionalProperty", **counts}
    if not observed:
        return {"status": "not_observed", "reason": "no declared functional property is used in the data", **counts}
    return {"status": _verdict(len(conflicts)), **counts}


def _duplicate_identifiers(triples: Triples, cfg: IdentityConfig, limit: int, labels: BlankLabels) -> dict[str, Any]:
    if not cfg.identifier_properties:
        return _not_evaluable("no identifier_properties configured")
    holders: dict[tuple[str, Any], set[Any]] = defaultdict(set)
    for s, p, o in triples:
        if str(p) in cfg.identifier_properties and _is_res(s):
            holders[(str(p), o)].add(s)
    shared = {key: ents for key, ents in holders.items() if len(ents) > 1}
    involved = set[Any]().union(*shared.values())
    dups = sorted((prop, labels(val), sorted(map(labels, ents))) for (prop, val), ents in shared.items())
    counts: dict[str, Any] = {
        "duplicate_value_count": len(dups),
        "entities_involved": len(involved),
        "samples": [{"property": p, "value": v, "entities": e} for p, v, e in dups[:limit]],
    }
    if not holders:
        return {"status": "not_observed", "reason": "no entity carries a configured identifier property", **counts}
    return {"status": _verdict(len(dups)), **counts}


def _fingerprint_duplicates(triples: Triples, cfg: IdentityConfig, limit: int, labels: BlankLabels) -> dict[str, Any]:
    if not cfg.fingerprint_properties:
        return _not_evaluable("no fingerprint_properties configured")
    props = sorted(cfg.fingerprint_properties)
    vals: dict[Any, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    blank: dict[str, str] = {}  # compared by id, like any two nodes, and shown by label
    for s, p, o in triples:
        if str(p) in cfg.fingerprint_properties and _is_res(s):
            entity = vals[s]  # entity exists even if no usable value follows
            text = _fp(str(o))
            if isinstance(o, BNode):
                blank[text] = labels(o)
            if text:
                entity[str(p)].add(text)
    buckets: dict[tuple[tuple[str, ...], ...], list[Any]] = defaultdict(list)
    without = 0
    for ent, by_prop in vals.items():
        if any(not by_prop.get(p) for p in props):
            without += 1
        else:
            buckets[tuple(tuple(sorted(by_prop[p])) for p in props)].append(ent)
    groups = sorted(
        ([v for part in key for v in sorted(blank.get(v, v) for v in part)], sorted(map(labels, ents)))
        for key, ents in buckets.items()
        if len(ents) > 1
    )
    counts: dict[str, Any] = {
        "group_count": len(groups),
        "entities_involved": sum(len(e) for _, e in groups),
        "entities_with_incomplete_fingerprint": without,
        "samples": [{"fingerprint": f, "entities": e} for f, e in groups[:limit]],
    }
    if not vals:
        return {"status": "not_observed", "reason": "no entity carries a configured fingerprint property", **counts}
    return {"status": _verdict(len(groups)), **counts}


def profile_identity(
    data: Graph,
    ontology: Graph | None = None,
    *,
    config: IdentityConfig | None = None,
    distribution_limit: int = DEFAULT_DISTRIBUTION_LIMIT,
) -> dict[str, Any]:
    if distribution_limit < 0:
        raise ValueError("distribution_limit must not be negative")
    data = plain_strings(data)
    cfg = config or IdentityConfig()
    limit = max(0, cfg.sample_limit)
    triples: Triples = list(data)
    labels = BlankLabels(data)
    non_type = [t for t in triples if t[1] != RDF.type]
    subjects = {s for s, _, _ in triples}
    local = _local_authorities(cfg, subjects)
    iri_obj = [t for t in non_type if isinstance(t[2], URIRef)]
    nodes, connected = _nodes(subjects, non_type)
    isolated_count = len(nodes - connected)
    iris = _all_iris(triples)
    return {
        "same_as": _same_as(triples, data),
        "links": _links(iri_obj, local, distribution_limit),
        "isolated_nodes": {
            "node_count": len(nodes),
            "isolated_count": isolated_count,
            "isolated_rate": _rate(isolated_count, len(nodes)),
        },
        "dangling_references": _dangling(iri_obj, local, subjects, limit),
        "uri_normalization": _uri_normalization(iris, limit),
        "namespace_migration": _namespace_migration(iris, limit),
        "blank_nodes": _blank_nodes(nodes, non_type),
        "functional_conflicts": _functional_conflicts(triples, ontology, limit, labels),
        "duplicate_identifiers": _duplicate_identifiers(triples, cfg, limit, labels),
        "fingerprint_duplicates": _fingerprint_duplicates(triples, cfg, limit, labels),
    }
