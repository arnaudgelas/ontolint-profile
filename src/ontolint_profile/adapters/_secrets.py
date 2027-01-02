"""Endpoint URL, header and failure handling that keeps secrets out of messages.

An endpoint URL can hold a password, a user name that is a token, and an API key in its query string; a header value
is usually a token. So no message here repeats a value it was given, and a failure is described from its type and from
text the standard library or this package wrote, not from whatever an exception happens to quote: ``http.client``
quotes header values and request targets, ``urllib`` quotes redirect targets, and the RDF parsers quote the response,
which a server or a proxy can fill with the request it received. rdflib also logs and warns about the terms of a
response while it parses it: :func:`quiet_response_parsing` stops that.
"""

from __future__ import annotations

import base64
import contextlib
import http.client
import ipaddress
import logging
import re
import threading
import urllib.error
from collections.abc import Generator, Mapping
from http import HTTPStatus
from typing import Any, cast
from urllib.parse import SplitResult, quote, unquote_to_bytes, urljoin, urlsplit, urlunsplit

import rdflib.term
from rdflib.namespace import XSD

_ENCODE_HINT = "if the user name or password contains '@', '/', '?' or '#', percent-encode it (%40, %2F, %3F, %23)"
_NOT_VISIBLE_ASCII = re.compile(r"[^\x21-\x7e]")
_SPACE_OR_CONTROL = re.compile(r"[\x00-\x20\x7f]")
_SENDABLE_HEADER_NAME = re.compile(r"[^:\s][^:\r\n]*")  # the rule of http.client
_HEADER_TOKEN = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
_MEDIA_TYPE = re.compile(r"[a-z0-9.+-]{1,40}/[a-z0-9.+-]{1,60}")
_TUNNEL_REFUSED = re.compile(r"Tunnel connection failed:(?: \d{3}\b)?")
_LATIN_1_END = 0xFF


class _ResponseParsing(threading.local):
    active = False


_response_parsing = _ResponseParsing()


def _not_from_a_response(_record: logging.LogRecord) -> bool:
    return not _response_parsing.active


# ``rdflib.term`` is the only logger the Turtle and N-Triples parsers reach: it quotes an IRI that is not valid, and,
# with a traceback, a literal it cannot convert. The filter does nothing on a thread that is not parsing a response.
logging.getLogger(rdflib.term.__name__).addFilter(_not_from_a_response)


def _boolean_without_warning(lexical: str) -> bool:
    """rdflib's ``xsd:boolean`` converter, which warns with the text of a value that is not one."""
    if _response_parsing.active and lexical.lower() not in ("1", "true", "0", "false"):
        return False  # what rdflib answers after warning
    return rdflib.term._parseBoolean(lexical)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]


@contextlib.contextmanager
def quiet_response_parsing() -> Generator[None]:
    """Parse a response without rdflib repeating any of it in a log record or a warning, on this thread only.

    Nothing is kept for later, and no logger level or warning filter changes: ``warnings.catch_warnings`` is not
    thread-safe, so the one converter that warns is wrapped instead.
    """
    converters = rdflib.term._toPythonMapping  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    # A converter the caller bound instead of rdflib's is left alone. The key is a URIRef, which no str equals.
    if converters.get(XSD.boolean) is rdflib.term._parseBoolean:  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
        converters[XSD.boolean] = _boolean_without_warning
    previous = _response_parsing.active
    _response_parsing.active = True
    try:
        yield
    finally:
        _response_parsing.active = previous


def _split(url: str, *, any_scheme: bool = False) -> tuple[SplitResult, str, int | None]:
    """Split a URL into parts, host and port, or raise a :class:`ValueError` that quotes none of it.

    Only an http(s) URL is accepted, unless ``any_scheme`` is set.
    """
    # Each error is raised outside the ``except`` block: the original, which quotes the URL, is then not even the
    # ``__context__`` of the one a caller sees.
    split: tuple[SplitResult, str | None] | None = None
    try:
        parts = urlsplit(url)
        split = parts, parts.hostname
    except ValueError:
        pass
    if split is None:
        raise ValueError(f"the endpoint is not a valid URL; {_ENCODE_HINT}")
    parts, host = split
    if not host or not (parts.scheme if any_scheme else parts.scheme in ("http", "https")):
        wanted = "a URL with a scheme and a host" if any_scheme else "an http or https URL"
        raise ValueError(f"endpoint must be {wanted}")
    port: int | None = None
    bad_port = False
    try:
        port = parts.port
    except ValueError:
        bad_port = True
    if bad_port:
        raise ValueError(f"the port in the endpoint URL is not a number from 0 to 65535; {_ENCODE_HINT}")
    if _userinfo_may_reach_past_the_host(parts, host):
        raise ValueError(
            "the endpoint URL has a literal '@' after the host name, so where the password ends is unclear; "
            f"{_ENCODE_HINT}, and write an '@' in the path or query string as %40"
        )
    return parts, host, port


def _userinfo_may_reach_past_the_host(parts: SplitResult, host: str) -> bool:
    """Whether an unencoded ``/``, ``?`` or ``#`` in the userinfo may have cut it short.

    ``http://alice:1234/rest@host`` parses as host ``alice``, port 1234 and path ``/rest@host``: the rest of the
    password would be sent to the wrong server and declared as part of the endpoint. An ``@`` in a path is legal, so it
    is refused only where the URL could also be read the other way. ``localhost`` and IP addresses are hosts.
    """
    rest = urlunsplit(("", "", parts.path, parts.query, parts.fragment))
    if "@" not in rest or host == "localhost" or _is_ip_address(host):
        return False
    netloc_has_userinfo = "@" in parts.netloc
    netloc_has_port = ":" in parts.netloc.rpartition("@")[2].rpartition("]")[2]
    return (
        netloc_has_userinfo
        or netloc_has_port
        or ":" in parts.path.partition("@")[0]  # ``http://domain/user:password@host``
        or "@" in parts.fragment
        or (not parts.path and "@" in parts.query)
    )


def _is_ip_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _netloc(host: str, port: int | None) -> str:
    if ":" in host:
        host = f"[{host}]"
    return f"{host}:{port}" if port else host


def parse_endpoint(endpoint: str) -> tuple[str, str, str | None]:
    """Return the URL to declare, the URL to request and the Basic value of the userinfo, if any.

    The declared URL has no userinfo, query string or fragment; the requested one keeps the query string.
    """
    parts, host, port = _split(endpoint)
    if _SPACE_OR_CONTROL.search(host):
        raise ValueError("the host of the endpoint URL must not contain spaces or control characters")
    if _NOT_VISIBLE_ASCII.search(parts.path + parts.query):
        raise ValueError(
            "the path and query string of the endpoint URL must be ASCII without spaces or control characters; "
            "percent-encode the rest (a space is %20)"
        )
    netloc = _netloc(host, port)
    declared = urlunsplit((parts.scheme, netloc, parts.path, "", ""))
    requested = urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))
    return declared, requested, _basic_authorization(parts)


def declared_endpoint(endpoint: str) -> str:
    """``endpoint`` as a :class:`SnapshotDeclaration` may hold it: without userinfo, query string and fragment.

    For a URL of any scheme, such as ``bolt://`` or ``neo4j+s://``. Raises :class:`ValueError`, which quotes nothing of
    the URL, where an ``@`` follows the host: an unencoded ``/``, ``?`` or ``#`` may then have cut a password or token
    short, and the rest of it would be declared as host and path.
    """
    parts, host, port = _split(endpoint, any_scheme=True)
    if "@" in parts.path + parts.query + parts.fragment:
        raise ValueError(
            f"endpoint has a literal '@' after the host name; {_ENCODE_HINT}, and write any other '@' as %40"
        )
    return urlunsplit((parts.scheme, _netloc(host, port), parts.path, "", ""))


def _basic_authorization(parts: SplitResult) -> str | None:
    """``Basic`` credentials from the percent-decoded userinfo, as curl sends them (bytes, not re-encoded)."""
    if parts.username is None:
        return None
    credentials: bytes | None = None
    with contextlib.suppress(UnicodeEncodeError):
        # surrogateescape gives back the bytes of a command-line argument that was not UTF-8.
        credentials = b":".join(
            unquote_to_bytes(value.encode("utf-8", "surrogateescape"))
            for value in (parts.username, parts.password or "")
        )
    if credentials is None:
        raise ValueError("the user name or password in the endpoint URL holds characters that cannot be encoded")
    return f"Basic {base64.b64encode(credentials).decode()}"


def clean_headers(headers: Mapping[Any, Any]) -> dict[str, Any]:
    """Trim surrounding whitespace, which HTTP ignores anyway, and refuse what ``http.client`` would quote back.

    A library caller's ``bytes`` names and values and ``int`` values are accepted, as ``http.client`` accepts them.
    """
    cleaned: dict[str, Any] = {}
    for given_name, given in headers.items():
        name = _header_name(given_name)
        shown = f"the {name} header" if _HEADER_TOKEN.fullmatch(name) else "a header"
        if name.lower() == "authorization":
            shown += " (ONTOLINT_SPARQL_AUTHORIZATION on the command line)"
        value: str | bytes
        # A secret read from a file often ends with a newline.
        if isinstance(given, str):
            value = given.strip(" \t\r\n")
            sendable = all(ord(char) <= _LATIN_1_END and char not in "\r\n\0" for char in value)
        elif isinstance(given, bytes | bytearray | memoryview):
            value = bytes(cast("bytes", given)).strip(b" \t\r\n")
            sendable = not any(byte in b"\r\n\0" for byte in value)
        elif isinstance(given, int):
            value, sendable = str(int(given)), True
        else:
            raise ValueError(f"the value of {shown} must be a str, bytes or int (it is not shown)")
        if not sendable:
            raise ValueError(f"the value of {shown} must be one line of Latin-1 text (it is not shown)")
        cleaned[name] = value
    return cleaned


def _header_name(given: object) -> str:
    name = given.decode("latin-1") if isinstance(given, bytes) else given
    if not isinstance(name, str) or not name.isascii() or not _SENDABLE_HEADER_NAME.fullmatch(name):
        raise ValueError("a header name cannot be sent in an HTTP request (it is not shown)")
    return name


def redirect_target(requested: str, location: str | None) -> str:
    """Where a refused redirect pointed, without userinfo, query string or fragment."""
    if location is None:
        return "an unnamed location"
    split: tuple[SplitResult, str, int | None] | None = None
    with contextlib.suppress(ValueError):
        split = _split(urljoin(requested, location))
    if split is None or not split[1].isprintable():  # the server chose the host, and it goes to a terminal
        return "a location that is not shown (not a plain http or https URL)"
    parts, host, port = split
    path = quote(parts.path, safe="/%:@!$&'()*+,;=-._~")
    return urlunsplit((parts.scheme, _netloc(host, port), path, "", ""))


def _without_proxy_text(detail: str) -> str:
    """``http.client`` ends this message with the proxy's own text, which can echo the proxy password it was sent."""
    refused = _TUNNEL_REFUSED.match(detail)
    return refused.group() if refused else detail


def describe_request_failure(exc: Exception) -> str:
    """``<type>: <detail>`` for a request that failed, quoting nothing that was sent."""
    kind = type(exc).__name__
    if isinstance(exc, urllib.error.HTTPError):
        # The reason phrase is the server's text; the standard one says the same.
        phrase = next((status.phrase for status in HTTPStatus if status == exc.code), "unknown status")
        return f"{kind}: HTTP Error {exc.code}: {phrase}"
    if isinstance(exc, urllib.error.URLError):
        # A socket or TLS error, or a sentence of urllib's or of our redirect handler.
        return f"{kind}: {_without_proxy_text(str(exc.reason))}"
    if isinstance(exc, (OSError, http.client.IncompleteRead)):
        return f"{kind}: {_without_proxy_text(str(exc))}"
    return f"{kind}: details are not shown; check the endpoint URL, the headers, the timeout and the proxy settings"


def describe_parse_failure(exc: Exception, rdf_format: str, content_type: str) -> str:
    """``<type>: <detail>`` for a response that is not RDF, without the excerpt the parser quotes."""
    media_type = content_type.partition(";")[0].strip()
    if not _MEDIA_TYPE.fullmatch(media_type):
        media_type = "missing or unreadable"
    line = getattr(exc, "lines", None)  # rdflib's Turtle errors count the lines before the one at fault
    where = f" at line {line + 1}" if isinstance(line, int) else ""
    return f"{type(exc).__name__}: the response (Content-Type {media_type}) is not valid {rdf_format}{where}"
