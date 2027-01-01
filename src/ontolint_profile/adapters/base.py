"""Live adapter contract.

A live adapter turns a remote store into a LOCAL ``rdflib.Graph`` snapshot that the
snapshot profiler consumes, and declares how that snapshot was obtained: a live
query is not automatically equivalent to a snapshot (docs/population-metrics.md,
Phase 5). The declaration describes the acquisition only. It never carries a score
and never claims that the data represents operational query behavior.

Neo4j and other non-SPARQL stores are intentionally NOT bundled. They plug in by
implementing :class:`SnapshotAdapter`.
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
class SnapshotDeclaration:
    """How a snapshot graph was obtained from a live store.

    ``endpoint`` never contains userinfo, query string or fragment; its path is kept as given. ``consistency`` is
    ``none_guaranteed`` for paged reads over a mutable store unless the caller asserts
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
