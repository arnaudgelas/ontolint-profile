"""SPARQL 1.1 protocol adapter (also GraphDB and RDF4J repository endpoints).

Pages ``CONSTRUCT { ?s ?p ?o }`` with ``ORDER BY`` and ``LIMIT``/``OFFSET`` into a local
graph. Only stdlib HTTP is used. Caveats recorded in the declaration, not hidden:
LIMIT/OFFSET paging over a mutable store has no consistency guarantee, blank node
labels are not stable across pages, and the store's inference setting is only what the
caller declares.
"""

from __future__ import annotations

import base64
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

from rdflib import BNode, Graph

from ontolint_profile.xsd import exact_lexical_forms

from .base import AdapterError, Completeness, Consistency, Inference, SnapshotDeclaration

_ACCEPT = "text/turtle, application/n-triples;q=0.9"
_IRI_FORBIDDEN = re.compile(r'[\s<>"{}|\\^`]')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: urllib would replay request headers (credentials) to the new target."""

    def redirect_request(  # noqa: PLR0913, PLR0917
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        raise urllib.error.URLError(f"redirect ({code}) to {_strip(newurl)} refused; configure the final endpoint URL")


_OPENER = urllib.request.build_opener(_NoRedirect)


def rdf4j_repository_url(base: str, repository: str) -> str:
    """Return the RDF4J ``<base>/repositories/<id>`` endpoint (id URL-quoted)."""
    return f"{base.rstrip('/')}/repositories/{quote(repository, safe='')}"


def graphdb_repository_url(base: str, repository: str) -> str:
    """Return the GraphDB ``<base>/repositories/<id>`` endpoint (id URL-quoted)."""
    return rdf4j_repository_url(base, repository)


def _strip(endpoint: str) -> str:
    """Endpoint without userinfo, query string or fragment."""
    parts = urlsplit(endpoint)
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{host}:{parts.port}" if parts.port else host
    return urlunsplit((parts.scheme, netloc, parts.path, "", ""))


def _request_url(endpoint: str) -> str:
    """Endpoint without userinfo, keeping any query string (sent, never declared)."""
    parts = urlsplit(endpoint)
    return urlunsplit((parts.scheme, _strip(endpoint).split("//", 1)[1].split("/", 1)[0], parts.path, parts.query, ""))


class SparqlAdapter:
    """Fetch a SPARQL endpoint into a local snapshot graph with a declaration.

    Every page is parsed inside ``xsd.exact_lexical_forms``, so the literals keep the text the store
    sent and ``profile_snapshot`` judges them on it. ``exact_lexical_forms`` says so; an adapter of your own sets it the
    same way, only if it parses like this, and otherwise its graph is read as one the caller parsed.
    """

    exact_lexical_forms = True

    def __init__(  # noqa: PLR0913
        self,
        *,
        endpoint: str,
        page_size: int = 10_000,
        max_pages: int | None = None,
        timeout_s: float = 30.0,
        named_graph: str | None = None,
        limit: int | None = None,
        inference: Inference = "unknown",
        consistency: Consistency = "none_guaranteed",
        headers: Mapping[str, str] | None = None,
        clock: Callable[[], datetime] | None = None,
        allow_partial: bool = False,
    ) -> None:
        parts = urlsplit(endpoint)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("endpoint must be an http or https URL")
        if page_size <= 0:
            raise ValueError("page_size must be positive")
        if max_pages is not None and max_pages <= 0:
            raise ValueError("max_pages must be positive")
        if limit is not None and limit <= 0:
            raise ValueError("limit must be positive")
        if named_graph is not None and (not named_graph or _IRI_FORBIDDEN.search(named_graph)):
            raise ValueError("named_graph must be a plain IRI without whitespace or '<>\"{}|\\^`'")
        self._endpoint = _strip(endpoint)
        self._url = _request_url(endpoint)
        self._headers = dict(headers or {})
        if parts.username is not None and not any(k.lower() == "authorization" for k in self._headers):
            token = base64.b64encode(f"{parts.username}:{parts.password or ''}".encode()).decode()
            self._headers["Authorization"] = f"Basic {token}"
        self._page_size = page_size
        self._max_pages = max_pages
        self._timeout_s = timeout_s
        self._named_graph = named_graph
        self._limit = limit
        self._inference: Inference = inference
        self._consistency: Consistency = consistency
        self._clock = clock or (lambda: datetime.now(UTC))
        self._allow_partial = allow_partial

    def _query(self, size: int, offset: int) -> str:
        pattern = "?s ?p ?o"
        if self._named_graph is not None:
            pattern = f"GRAPH <{self._named_graph}> {{ {pattern} }}"
        return f"CONSTRUCT {{ ?s ?p ?o }} WHERE {{ {pattern} }} ORDER BY ?s ?p ?o LIMIT {size} OFFSET {offset}"

    def _fetch_page(self, size: int, offset: int, page: int) -> Graph:
        body = urlencode({"query": self._query(size, offset)}).encode()
        request = urllib.request.Request(  # noqa: S310 - scheme validated in __init__
            self._url,
            data=body,
            method="POST",
            headers={
                **self._headers,
                "Accept": _ACCEPT,
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            with _OPENER.open(request, timeout=self._timeout_s) as response:
                content_type = str(response.headers.get("Content-Type", "")).lower()
                payload = response.read()
            result = Graph()
            fmt = "nt" if "n-triples" in content_type else "turtle"
            with exact_lexical_forms():
                result.parse(data=payload, format=fmt)
        except Exception as exc:  # noqa: BLE001 - every failure mode is reported uniformly
            if isinstance(exc, urllib.error.HTTPError):
                exc.close()
            raise AdapterError(f"{self._endpoint}: page {page} failed: {type(exc).__name__}: {exc}") from exc
        return result

    def fetch(self) -> tuple[Graph, SnapshotDeclaration]:
        """Page the store into a graph; raise :class:`AdapterError` on failure."""
        started = self._clock()
        graph = Graph()
        warnings: list[str] = []
        completeness: Completeness = "complete"
        pages = 0
        while True:
            fetched = len(graph)
            if self._max_pages is not None and pages >= self._max_pages:
                completeness = "truncated"
                warnings.append(f"stopped after max_pages={self._max_pages} without reaching the end of the data")
                break
            size = self._page_size if self._limit is None else min(self._page_size, self._limit - fetched)
            try:
                page_graph = self._fetch_page(size, fetched, pages + 1)
            except AdapterError as exc:
                if pages == 0 or not self._allow_partial:
                    raise
                completeness = "partial"
                warnings.append(f"{exc}; returning the {fetched} triples fetched before the failure")
                break
            pages += 1
            for triple in page_graph:
                graph.add(triple)
            if len(page_graph) < size:
                break
            if self._limit is not None and len(graph) >= self._limit:
                completeness = "sampled"
                break
        if any(isinstance(term, BNode) for triple in graph for term in triple):
            warnings.append(
                "blank node labels are not stable across pages; blank-node structure may be split or duplicated"
            )
        return graph, self._declaration(graph, pages, completeness, warnings, started)

    def _declaration(
        self, graph: Graph, pages: int, completeness: Completeness, warnings: list[str], started: datetime
    ) -> SnapshotDeclaration:
        sampling: dict[str, Any] | None = None
        if self._limit is not None:
            sampling = {"method": "limit", "limit": self._limit}
        return SnapshotDeclaration(
            adapter="sparql",
            endpoint=self._endpoint,
            pagination={"method": "limit_offset", "page_size": self._page_size, "pages_fetched": pages},
            consistency=self._consistency,
            inference=self._inference,
            timeout_s=self._timeout_s,
            sampling=sampling,
            completeness=completeness,
            named_graph=self._named_graph,
            started_at=started.isoformat(),
            finished_at=self._clock().isoformat(),
            triples_fetched=len(graph),
            warnings=warnings,
        )
