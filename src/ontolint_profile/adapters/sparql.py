"""SPARQL 1.1 protocol adapter (also GraphDB and RDF4J repository endpoints).

Pages ``CONSTRUCT { ?s ?p ?o }`` over ``SELECT DISTINCT`` with ``ORDER BY`` and ``LIMIT``/``OFFSET``
into a local graph. Only stdlib HTTP is used. Caveats recorded in the declaration, not hidden:
LIMIT/OFFSET paging over a mutable store has no consistency guarantee, blank node
labels are not stable across pages, and the store's inference setting is only what the
caller declares.

``complete`` is claimed only when the fetch can show it. ``LIMIT`` and ``OFFSET`` count solutions, so each solution must
be one triple (``DISTINCT``), and the order must tell apart literals that differ only in spelling. A short page is not
the end of the data, because a store may cap its results below the page size: paging goes on until a page is empty, and
what was read is compared with the store's own count of distinct triples. Blank nodes must have arrived in one page, and
without ``named_graph`` the default graph must lack no triple of a named graph. A check the store does not answer leaves
the fetch ``unverified``.
"""

from __future__ import annotations

import functools
import re
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlencode

from rdflib import BNode, Graph, URIRef

from ontolint_profile.population import PLACEHOLDER_BASE
from ontolint_profile.xsd import exact_lexical_forms

from ._secrets import (
    clean_headers,
    describe_parse_failure,
    describe_request_failure,
    parse_endpoint,
    quiet_response_parsing,
    redirect_target,
)
from .base import AdapterError, Completeness, Consistency, Inference, SnapshotDeclaration

# N-Triples first: it quotes every literal, while Turtle may hold a bare 07 or +7, which rdflib reads as 7.
_ACCEPT = "application/n-triples, text/turtle;q=0.9"
_ACCEPT_TURTLE = "text/turtle"
# Literals of equal value ("7", "07") compare equal, and a store may merge solutions that its order cannot tell apart.
# An IRI has no language, and a blank node no text: that error only means "no key" while sorting, but not every engine
# survives it, hence COALESCE.
_ORDER = '?s ?p ?o COALESCE(STR(?o), "") COALESCE(LANG(?o), "") COALESCE(STR(DATATYPE(?o)), "")'
_IRI_FORBIDDEN = re.compile(r'[\s<>"{}|\\^`]')
_PROBE = URIRef("urn:ontolint-profile:probe")
_RESULT = URIRef("urn:ontolint-profile:result")
_NAMED = "GRAPH ?g { ?s ?p ?o }"
_FAR_OFFSET = 2**31 - 1  # past any data, and still a number every store can read
_MAX_STALLS = 3


@dataclass
class _Read:
    """What paging produced. ``stopped`` is ``None`` when it ran to what looks like the end of the data."""

    graph: Graph = field(default_factory=Graph)
    pages: int = 0
    blank_pages: int = 0
    stopped: Completeness | None = None
    saw_empty_page: bool = False
    warnings: list[str] = field(default_factory=list[str])


def _shape(page: Graph) -> Counter[tuple[object, ...]]:
    """The triples of a page with every blank node alike: what stays the same when a page is served twice."""
    return Counter(tuple(None if isinstance(term, BNode) else term for term in triple) for triple in page)


def _weaken(current: Completeness, to: Completeness) -> Completeness:
    """Lower ``complete`` or ``unverified`` to ``to``; a deliberate or failed stop keeps its own label."""
    if current == "complete" or (current == "unverified" and to == "partial"):
        return to
    return current


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: urllib would replay request headers (credentials) to the new target."""

    # urllib's own handler parses the Location before it asks, and quotes it whole when it is not http: replace it.
    def http_error_302(self, req: Any, fp: Any, code: int, msg: str, headers: Any) -> None:
        fp.close()
        target = redirect_target(req.full_url, headers.get("location") or headers.get("uri"))
        raise urllib.error.URLError(f"redirect ({code}) to {target} refused; configure the final endpoint URL")

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


_OPENER = urllib.request.build_opener(_NoRedirect)


def rdf4j_repository_url(base: str, repository: str) -> str:
    """Return the RDF4J ``<base>/repositories/<id>`` endpoint (id URL-quoted)."""
    return f"{base.rstrip('/')}/repositories/{quote(repository, safe='')}"


def graphdb_repository_url(base: str, repository: str) -> str:
    """Return the GraphDB ``<base>/repositories/<id>`` endpoint (id URL-quoted)."""
    return rdf4j_repository_url(base, repository)


class SparqlAdapter:
    """Fetch a SPARQL endpoint into a local snapshot graph with a declaration.

    Every page is parsed inside ``xsd.exact_lexical_forms``, so the literals keep the text the store
    sent and ``profile_snapshot`` judges them on it. ``exact_lexical_forms`` says so; an adapter of your own sets it the
    same way, only if it parses like this, and otherwise its graph is read as one the caller parsed.

    An IRI the store sends without a scheme is resolved against ``placeholder_base``, as in a file.
    """

    exact_lexical_forms = True
    placeholder_base = PLACEHOLDER_BASE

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
        declared, requested, basic = parse_endpoint(endpoint)
        if page_size <= 0:
            raise ValueError("page_size must be positive")
        if max_pages is not None and max_pages <= 0:
            raise ValueError("max_pages must be positive")
        if limit is not None and limit <= 0:
            raise ValueError("limit must be positive")
        if named_graph is not None and (not named_graph or _IRI_FORBIDDEN.search(named_graph)):
            raise ValueError("named_graph must be a plain IRI without whitespace or '<>\"{}|\\^`'")
        self._endpoint = declared
        self._url = requested
        self._headers = clean_headers(headers or {})
        if basic is not None and not any(k.lower() == "authorization" for k in self._headers):
            self._headers["Authorization"] = basic
        self._page_size = page_size
        self._max_pages = max_pages
        self._timeout_s = timeout_s
        self._named_graph = named_graph
        self._limit = limit
        self._inference: Inference = inference
        self._consistency: Consistency = consistency
        self._clock = clock or (lambda: datetime.now(UTC))
        self._allow_partial = allow_partial

    def _pattern(self) -> str:
        if self._named_graph is None:
            return "?s ?p ?o"
        return f"GRAPH <{self._named_graph}> {{ ?s ?p ?o }}"

    def _query(self, size: int, offset: int) -> str:
        # A CONSTRUCT result is a set, but LIMIT and OFFSET count solutions: DISTINCT makes the two agree.
        solutions = f"SELECT DISTINCT ?s ?p ?o WHERE {{ {self._pattern()} }} ORDER BY {_ORDER}"
        return f"CONSTRUCT {{ ?s ?p ?o }} WHERE {{ {solutions} LIMIT {size} OFFSET {offset} }}"

    def _request(self, query: str, what: str, accept: str = _ACCEPT) -> Graph:
        """POST a CONSTRUCT query and parse the response; ``what`` names the request in the error.

        N-Triples that cannot be read are asked for again in Turtle: rdflib takes an IRI without a scheme, or with a
        space, only there.
        """
        body = urlencode({"query": query}).encode()
        request = urllib.request.Request(  # noqa: S310 - scheme validated in __init__
            self._url,
            data=body,
            method="POST",
            headers={
                **self._headers,
                "Accept": accept,
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        failure: str
        try:
            with _OPENER.open(request, timeout=self._timeout_s) as response:
                content_type = str(response.headers.get("Content-Type", "")).lower()
                payload = response.read()
        except Exception as exc:  # noqa: BLE001 - every failure mode is reported uniformly
            if isinstance(exc, urllib.error.HTTPError):
                exc.close()
            failure = describe_request_failure(exc)
        else:
            result = Graph()
            fmt = "nt" if "n-triples" in content_type else "turtle"
            try:
                with exact_lexical_forms(), quiet_response_parsing():
                    result.parse(data=payload, format=fmt, publicID=self.placeholder_base)
            except Exception as exc:  # noqa: BLE001 - as above
                failure = describe_parse_failure(exc, fmt, content_type)
                again = fmt == "nt" and accept != _ACCEPT_TURTLE
            else:
                return result
            if again:
                return self._request(query, what, _ACCEPT_TURTLE)
        # Raised outside the handlers, so that the original, which may quote a secret, is not kept on the error.
        raise AdapterError(f"{self._endpoint}: {what} failed: {failure}")

    def _fetch_page(self, size: int, offset: int, page: int) -> Graph:
        return self._request(self._query(size, offset), f"page {page}")

    def _count(self, solutions: str) -> int | None:
        """How many solutions ``SELECT`` query ``solutions`` has, or ``None`` if the store does not say.

        A count is always one row, so a store that does not evaluate the query cannot pass for one that found nothing.
        """
        counting = f"SELECT (COUNT(*) AS ?n) WHERE {{ {solutions} }}"
        query = f"CONSTRUCT {{ <{_PROBE}> <{_RESULT}> ?n }} WHERE {{ {{ {counting} }} }}"
        try:
            result = self._request(query, "count query")
        except AdapterError:
            return None
        values = [str(value) for value in result.objects(_PROBE, _RESULT)]
        if len(result) != 1 or len(values) != 1 or not (values[0].isascii() and values[0].isdigit()):
            return None
        return int(values[0])

    def _honours_offset(self) -> bool | None:
        """Whether a page far past any data comes back empty; ``None`` when the store does not answer."""
        try:
            return not self._request(self._query(1, _FAR_OFFSET), "offset check")
        except AdapterError:
            return None

    def _read_pages(self, count: Callable[[], int | None]) -> _Read:  # noqa: C901, PLR0911, PLR0912, PLR0915
        """Page until an empty page, the sample limit, ``max_pages``, a failure or a lack of progress."""
        read = _Read()
        graph = read.graph
        honoured: bool | None = None  # asked again while unanswered: one failed request says nothing about the store
        total: int | None = None  # the store's count of distinct triples, asked for only when it matters
        offset = 0  # solutions received, which is not len(graph) when the reader merged or repeated some
        previous: Counter[tuple[object, ...]] | None = None
        was_short = False  # the last page may have ended the data: less than asked for, and no later page as long
        longest = 0
        stalls = 0  # pages in a row that added nothing
        repeats = 0  # pages in a row that looked like the one before
        while True:
            if self._limit is not None and len(graph) >= self._limit:
                read.stopped = "sampled"
                return read
            capped = self._max_pages is not None and read.pages >= self._max_pages
            if capped:
                total = count()
            # Everything counted has arrived: one more row settles whether that is the end.
            confirming = total is not None and len(graph) == total == offset
            # Past max_pages only that one row is asked for, and only when the data may all have fitted.
            if capped and not (confirming or (total is None and was_short)):
                return self._out_of_pages(read)
            size = 1 if confirming or capped else self._page_size
            if self._limit is not None:
                size = min(size, self._limit - len(graph))
            try:
                page = self._fetch_page(size, offset, read.pages + 1)
            except AdapterError as exc:
                # After a short last page or a complete count the data held may be all there is: it is not thrown away.
                if confirming or was_short:
                    read.warnings.append(f"{exc}; so the end of the data could not be confirmed")
                    return read
                if read.pages == 0 or not self._allow_partial:
                    raise
                read.stopped = "partial"
                read.warnings.append(f"{exc}; returning the {len(graph)} triples fetched before the failure")
                return read
            read.pages += 1
            if not page:
                read.saw_empty_page = True
                return read
            if capped:
                return self._out_of_pages(read)
            # A capped store's pages are all short: the next one of the same length shows the data had not ended.
            was_short = len(page) < size and (read.pages == 1 or len(page) < longest)
            longest = max(longest, len(page))
            offset += len(page)
            before = len(graph)
            for triple in page:
                graph.add(triple)
            blank = any(isinstance(term, BNode) for triple in page for term in triple)
            read.blank_pages += blank
            # A sample ends at its limit; only blank nodes, new in every response, could keep it going past the data.
            if self._limit is None or (blank and len(graph) < self._limit):
                total = count()
            shape = _shape(page) if blank else None
            nothing_new = len(graph) == before
            repeated = shape is not None and shape == previous
            past_count = blank and total is not None and offset > total
            previous = shape
            stalls = stalls + 1 if nothing_new else 0
            repeats = repeats + 1 if repeated else 0
            # None of these proves that OFFSET is ignored (a store grows, blank-node pages look alike), so ask.
            if nothing_new or past_count or (repeated and total is None):
                if honoured is None:
                    honoured = self._honours_offset()
                # Short pages that keep repeating, from a store that answers neither question, are the same page.
                same_page = len(page) < size and repeats >= _MAX_STALLS
                unanswered_stop = honoured is None and (nothing_new or (past_count and repeated) or same_page)
                # Whatever the store says of OFFSET: this much more than it counts is not new data.
                far_past = total is not None and offset > 2 * total + _MAX_STALLS * self._page_size
                if honoured is False or unanswered_stop or stalls >= _MAX_STALLS or far_past:
                    read.warnings.append(
                        f"page {read.pages} added nothing new or repeated an earlier one, so paging stopped: the "
                        "endpoint may ignore OFFSET, or distinct triples were merged on reading"
                    )
                    return read

    def _out_of_pages(self, read: _Read) -> _Read:
        read.stopped = "truncated"
        read.warnings.append(f"stopped after max_pages={self._max_pages} without reaching the end of the data")
        return read

    def _compare_with_count(self, read: _Read, total: int | None) -> Completeness:
        """What a read that reached an apparent end can claim."""
        held = len(read.graph)
        if total is None:
            read.warnings.append(
                "the endpoint did not answer the query that counts its distinct triples, so nothing shows that the "
                "whole source was read"
            )
        elif held < total:
            read.warnings.append(
                f"the endpoint counts {total} distinct triples but only {held} were read: paging ended before the "
                "end of the data, or distinct triples were merged on the way. That happens to literals of equal "
                "value that are spelled differently, such as 7 and 07, when the store merges them or sends them as "
                "bare Turtle numerals; another page size does not help then"
            )
            return "partial"
        elif held > total:
            read.warnings.append(
                f"{held} triples were read but the endpoint counts {total} distinct ones: the data changed during "
                "the read, the count is wrong, or blank nodes were read more than once"
            )
        elif read.saw_empty_page or not held:
            return "complete"
        return "unverified"

    def _count_triples(self) -> int | None:
        return self._count(f"SELECT DISTINCT ?s ?p ?o WHERE {{ {self._pattern()} }}")

    def _count_again(self, read: _Read) -> Completeness:
        """Pages are separate requests: count once more, to see a store that changed between them."""
        total = self._count_triples()
        if total == len(read.graph):
            return "complete"
        now = "could not be asked again" if total is None else f"is now {total}"
        read.warnings.append(
            f"the endpoint's count of distinct triples {now} after the last page ({len(read.graph)} were read), "
            "so the store may have changed during the read"
        )
        return "unverified"

    def _check_named_graphs(self, read: _Read) -> Completeness | None:
        """Without ``named_graph`` only the default graph is read: say what the named graphs add to it."""
        named = self._count(f"SELECT ?g WHERE {{ {_NAMED} }} LIMIT 1")
        if named == 0:
            return None
        missing = None
        if named is not None:
            missing = self._count(f"SELECT ?g WHERE {{ {_NAMED} FILTER NOT EXISTS {{ ?s ?p ?o }} }} LIMIT 1")
        if missing is None:
            read.warnings.append(
                "could not check whether named graphs hold triples that are not in the default graph, which is all "
                "that was read; use --sparql-graph to read one named graph"
            )
            return "unverified"
        if missing:
            empty = "the default graph is empty and " if not read.graph else ""
            read.warnings.append(
                f"{empty}named graphs hold triples that are not in the default graph, so they were not read; "
                "use --sparql-graph to read one named graph at a time"
            )
            return "partial"
        read.warnings.append(
            "the endpoint has named graphs whose triples are also in its default graph, which is read as one graph: "
            "graph names are not kept (--sparql-graph reads one named graph)"
        )
        return None

    def fetch(self) -> tuple[Graph, SnapshotDeclaration]:
        """Page the store into a graph; raise :class:`AdapterError` on failure."""
        started = self._clock()
        count = functools.cache(self._count_triples)
        read = self._read_pages(count)
        completeness = read.stopped or self._compare_with_count(read, count())
        data_pages = read.pages - read.saw_empty_page
        if completeness == "complete" and data_pages > 1:
            completeness = self._count_again(read)
        if read.blank_pages > 1:
            total = count() if read.stopped is None else None  # a cut-short read is not worth another query
            above = "the number of triples" if total is None else str(total)
            read.warnings.append(
                f"blank nodes arrived in {read.blank_pages} separate pages and their labels are not stable across "
                f"pages, so blank-node structure may be split or duplicated; a page size of at least {above} reads "
                "them in one response, if the endpoint returns that many at once"
            )
            completeness = _weaken(completeness, "unverified")
        # A read that was cut short stays so labelled whatever the named graphs hold: they are not asked about.
        if self._named_graph is None and read.stopped is None:
            found = self._check_named_graphs(read)
            if found is not None:
                completeness = _weaken(completeness, found)
        return read.graph, self._declaration(read.graph, read.pages, completeness, read.warnings, started)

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
