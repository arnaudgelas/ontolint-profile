"""Endpoint URL, header and failure handling that keeps secrets out of messages.

An endpoint URL can hold a password, a user name that is a token, and an API key in its query string; a header value
is usually a token. So no message here repeats a value it was given, and a failure is described from its type and from
text the standard library or this package wrote, not from whatever an exception happens to quote: ``http.client``
quotes header values and request targets, ``urllib`` quotes redirect targets, and the RDF parsers quote the response,
which a server or a proxy can fill with the request it received.
"""

from __future__ import annotations

import base64
import contextlib
import http.client
import ipaddress
import re
import urllib.error
from collections.abc import Mapping
from http import HTTPStatus
from urllib.parse import SplitResult, quote, unquote_to_bytes, urljoin, urlsplit, urlunsplit

_ENCODE_HINT = "if the user name or password contains '@', '/', '?' or '#', percent-encode it (%40, %2F, %3F, %23)"
_NOT_VISIBLE_ASCII = re.compile(r"[^\x21-\x7e]")
_SPACE_OR_CONTROL = re.compile(r"[\x00-\x20\x7f]")
_HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
_MEDIA_TYPE = re.compile(r"[a-z0-9.+-]{1,40}/[a-z0-9.+-]{1,60}")
_LATIN_1_END = 0xFF


def _split(url: str) -> tuple[SplitResult, str, int | None]:
    """Split an http(s) URL into parts, host and port, or raise a :class:`ValueError` that quotes none of it."""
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
    if parts.scheme not in ("http", "https") or not host:
        raise ValueError("endpoint must be an http or https URL")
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


def clean_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Trim surrounding whitespace, which HTTP ignores anyway, and refuse what ``http.client`` would quote back."""
    cleaned: dict[str, str] = {}
    for name, given in headers.items():
        if not _HEADER_NAME.fullmatch(name):
            raise ValueError("a header name is not a valid HTTP token (it is not shown)")
        value = given.strip(" \t\r\n")  # a secret read from a file often ends with a newline
        if any(char in "\r\n\0" or ord(char) > _LATIN_1_END for char in value):
            source = " (ONTOLINT_SPARQL_AUTHORIZATION on the command line)" if name.lower() == "authorization" else ""
            raise ValueError(
                f"the value of the {name} header{source} must be one line of Latin-1 text (it is not shown)"
            )
        cleaned[name] = value
    return cleaned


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


def describe_request_failure(exc: Exception) -> str:
    """``<type>: <detail>`` for a request that failed, quoting nothing that was sent."""
    kind = type(exc).__name__
    if isinstance(exc, urllib.error.HTTPError):
        # The reason phrase is the server's text; the standard one says the same.
        phrase = next((status.phrase for status in HTTPStatus if status == exc.code), "unknown status")
        return f"{kind}: HTTP Error {exc.code}: {phrase}"
    if isinstance(exc, urllib.error.URLError):
        # A socket or TLS error, or a sentence of urllib's or of our redirect handler.
        return f"{kind}: {exc.reason}"
    if isinstance(exc, (OSError, http.client.IncompleteRead)):
        return f"{kind}: {exc}"
    return f"{kind}: details are not shown; check the endpoint URL, the headers, the timeout and the proxy settings"


def describe_parse_failure(exc: Exception, rdf_format: str, content_type: str) -> str:
    """``<type>: <detail>`` for a response that is not RDF, without the excerpt the parser quotes."""
    media_type = content_type.partition(";")[0].strip()
    if not _MEDIA_TYPE.fullmatch(media_type):
        media_type = "missing or unreadable"
    line = getattr(exc, "lines", None)  # rdflib's Turtle errors count the lines before the one at fault
    where = f" at line {line + 1}" if isinstance(line, int) else ""
    return f"{type(exc).__name__}: the response (Content-Type {media_type}) is not valid {rdf_format}{where}"
