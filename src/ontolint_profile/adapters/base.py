"""Live adapter contract.

A live adapter turns a remote store into a LOCAL ``rdflib.Graph`` snapshot that the
snapshot profiler consumes, and declares how that snapshot was obtained: a live
query is not automatically equivalent to a snapshot (docs/population-metrics.md,
Phase 5). The declaration describes the acquisition only. It never carries a score
and never claims that the data represents operational query behavior.

Neo4j and other non-SPARQL stores are intentionally NOT bundled. They plug in by
implementing :class:`SnapshotAdapter`. What such an adapter has to declare is in docs/population-metrics.md,
"Adapters for other stores".
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Protocol

from rdflib import Graph

Completeness = Literal["complete", "partial", "sampled", "truncated", "unverified"]
Consistency = Literal["none_guaranteed", "snapshot_isolated"]
Inference = Literal["unknown", "none", "store_inference_enabled"]


class AdapterError(RuntimeError):
    """A live fetch failed. Never raised for a merely partial result that is declared."""


@dataclass(frozen=True)
class Projection:
    """What changed when records that are not RDF were mapped to triples.

    ``source_model`` names what was mapped, for example ``labeled_property_graph``. Each count is ``None`` when the
    adapter did not count, which is not the same as 0.

    * ``synthetic_iri_count``: nodes whose IRI was made from an internal id of the store, and not from a stored IRI.
    * ``skipped_relationship_property_count``: property values of relationships that are in no triple.
    * ``expanded_list_count``: list values written as one triple per distinct item.
    """

    source_model: str
    synthetic_iri_count: int | None = None
    skipped_relationship_property_count: int | None = None
    expanded_list_count: int | None = None


@dataclass(frozen=True)
class SnapshotDeclaration:
    """How a snapshot graph was obtained from a live store.

    ``adapter`` is a short fixed name of the adapter. ``endpoint`` never contains userinfo, query string or fragment;
    its path is kept as given. :func:`declared_endpoint` gives that form for a URL of any scheme (``bolt://``,
    ``neo4j+s://``). Nothing else here may hold a secret either: all of it is written to the report.

    ``pagination`` has the keys ``method`` (``limit_offset``; ``keyset`` when each page starts after the last key of
    the one before; ``stream`` for one result read to its end), ``page_size`` (``None`` for a stream) and
    ``pages_fetched`` (the number of requests). ``sampling`` is ``None`` or has the keys ``method`` and ``limit``;
    ``limit`` as the method counts triples, so a cap on something else needs another name, such as ``node_limit``.
    ``diff`` compares only profiles with equal ``sampling``. ``triples_fetched`` is the size of the graph, after any
    mapping. ``projection`` is ``None`` for a store that holds RDF, and required for any other.

    ``consistency`` is ``none_guaranteed`` for paged reads over a mutable store unless the caller asserts
    ``snapshot_isolated``. ``inference`` is whatever the caller declared. ``completeness`` is ``complete`` only when
    the adapter can show that the whole source was read, ``partial`` when some of it is known to be unread, and
    ``unverified`` when neither can be shown; ``warnings`` say why.
    """

    adapter: str
    endpoint: str
    pagination: dict[str, Any]
    consistency: Consistency
    inference: Inference
    timeout_s: float
    sampling: dict[str, Any] | None
    completeness: Completeness
    named_graph: str | None
    started_at: str
    finished_at: str
    triples_fetched: int
    warnings: list[str] = field(default_factory=list[str])
    projection: Projection | None = None

    def as_dict(self) -> dict[str, Any]:
        """JSON-serializable copy; mutating it does not affect the declaration."""
        return copy.deepcopy(asdict(self))


class SnapshotAdapter(Protocol):
    """Anything that can produce a local snapshot plus its declaration.

    Optional: a class attribute ``exact_lexical_forms = True`` asserts that the adapter parsed what it fetched inside
    :func:`ontolint_profile.xsd.exact_lexical_forms`, so the literals still hold the text the store sent and are judged
    on it (lower-case ``inf``/``nan`` on ``xsd:float`` are then invalid). Nothing detects whether that is true. Without
    it the graph is read as one the caller parsed. The reading used is recorded in ``context.lexical_validation``.

    Optional: a class attribute ``placeholder_base`` names the base IRI the adapter resolved relative IRIs against. IRIs
    that start with it are then counted in ``graph.relative_iri_count``, which is ``None`` (unknown) without it.
    """

    def fetch(self) -> tuple[Graph, SnapshotDeclaration]: ...
