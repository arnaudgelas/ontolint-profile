"""No message, warning, traceback or report repeats a secret of the endpoint configuration.

Every secret here is made up and starts with ``FAKE`` (or is checked for by name).
"""

from __future__ import annotations

import base64
import http.client
import json
import threading
import traceback
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from ontolint_profile.adapters import AdapterError, SparqlAdapter
from ontolint_profile.cli import main
from tests.conftest import Fake


def _everything_said(error: BaseException) -> str:
    """The message, the repr, and whatever is still chained to the error, which a logged traceback would print.

    Not the traceback's frames: they quote the source lines of these tests, secrets included.
    """
    said = [*traceback.format_exception_only(error), repr(error)]
    for attached in (error.__cause__, error.__context__):
        if attached is not None:
            said += [repr(attached), str(attached), repr(getattr(attached, "__dict__", {}))]
    return "\n".join(said)


@contextmanager
def _server(
    status: int, *, headers: dict[str, str] | None = None, body: bytes = b"", reason: str | None = None
) -> Generator[str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def do_POST(self) -> None:
            # Read the request first: Windows resets a connection closed with unread data.
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(status, reason)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield f"127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


# A '/', '?' or '#' that should have been percent-encoded ends the authority early.
@pytest.mark.parametrize(
    "url",
    [
        "http://alice:FAKE/PASS@127.0.0.1:9/q",
        "http://alice:FAKE#PASS@127.0.0.1:9/q",
        "http://alice:FAKE?PASS@127.0.0.1:9/q",
        "http://alice:1234/FAKE@host/q",
        "http://alice:1234?FAKE@host/q",
        "http://alice:1234#FAKE@host/q",
        "http://alice:/FAKE@host/q",
        "http://alice:12/ab?FAKE@host:80/q",
        "http://domain/alice:FAKE@host/q",
        "http://al?ice:FAKE@host/q",
        "http://FAKE#token@host/q",
        "http://alice:pa@ss/FAKE@host/q",
        "http://alice:FAKE\u2100@host/q",  # urlsplit quotes a netloc that changes under NFKC
        "http://alice:FAKE[1]@host/q",
        "http://alice:99999999/x@FAKE/q",
        "ftp://alice:FAKE@host/q",
        "alice:FAKE@host:80/q",
    ],
)
def test_malformed_endpoint_is_refused_without_quoting_it(url: str) -> None:
    with pytest.raises(ValueError) as caught:  # noqa: PT011 - the message is checked for what it must not say
        SparqlAdapter(endpoint=url)
    for secret in ("FAKE", "PASS", "alice"):
        assert secret not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_refusal_says_how_to_encode() -> None:
    with pytest.raises(ValueError, match="%2F"):
        SparqlAdapter(endpoint="http://alice:1234/FAKE@host/q")


@pytest.mark.parametrize(
    ("url", "declared"),
    [
        ("https://example.org/users/@me", "https://example.org/users/@me"),
        ("https://example.org/q?user=a@b.example", "https://example.org/q"),
        ("http://localhost:7200/repositories/a@b", "http://localhost:7200/repositories/a@b"),
        ("http://127.0.0.1:7200/a@b", "http://127.0.0.1:7200/a@b"),
        ("http://[::1]:7200/a@b?x=y@z", "http://[::1]:7200/a@b"),
        ("http://alice:@[2001:db8::1]/q", "http://[2001:db8::1]/q"),
        ("http://alice:pa%2Fss%40@host.example:80/a%40b", "http://host.example:80/a%40b"),
        ("http://alice:p@ss@host.example:80/q", "http://host.example:80/q"),
        ("http://alice:pa ss@host.example/q?apikey=FAKE%20KEY", "http://host.example/q"),
        ("http://host.example:80/a%40b?mail=a%40b", "http://host.example:80/a%40b"),
        ("http://host.example/q;jsessionid=1", "http://host.example/q;jsessionid=1"),
    ],
)
def test_legitimate_endpoints_are_still_accepted(url: str, declared: str) -> None:
    assert SparqlAdapter(endpoint=url)._endpoint == declared  # pyright: ignore[reportPrivateUsage]


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:9/q?apikey=FAKE KEY",
        "http://127.0.0.1:9/q?apikey=FAKE\x7f",
        "http://127.0.0.1:9/q?apikey=FAKEé",
        "http://127.0.0.1:9/FAKE path",
        "http://FAKE host/q",
    ],
)
def test_unsendable_url_is_refused_without_quoting_it(url: str) -> None:
    with pytest.raises(ValueError, match=r"spaces") as caught:
        SparqlAdapter(endpoint=url)
    assert "FAKE" not in str(caught.value)


@pytest.mark.parametrize(
    ("userinfo", "credentials"),
    [
        ("us%65r:p%40ss", b"user:p@ss"),
        ("u:%2F%3F%23%25", b"u:/?#%"),
        ("u:100%", b"u:100%"),
        ("u:%C3%A9", "u:é".encode()),
        ("u:é", "u:é".encode()),
        ("u:%E9", b"u:\xe9"),  # bytes are sent as written, not forced into UTF-8
        ("u:\udce9", b"u:\xe9"),  # a command-line byte that was not UTF-8
        ("token", b"token:"),
        (":pw", b":pw"),
    ],
)
def test_userinfo_is_percent_decoded(fake: Fake, userinfo: str, credentials: bytes) -> None:
    SparqlAdapter(endpoint=fake.url.replace("http://", f"http://{userinfo}@")).fetch()
    assert fake.state.headers[0]["authorization"] == "Basic " + base64.b64encode(credentials).decode()


def test_unencodable_userinfo_is_not_quoted() -> None:
    with pytest.raises(ValueError, match="cannot be encoded") as caught:
        SparqlAdapter(endpoint="http://u:FAKE\ud800@host/q")
    assert "FAKE" not in str(caught.value)
    assert caught.value.__context__ is None


@pytest.mark.parametrize("value", ["Bearer FAKE\r", "Bearer FAKE\r\n", "Bearer FAKE\n", " Bearer FAKE \t"])
def test_surrounding_whitespace_of_a_header_is_trimmed(fake: Fake, value: str) -> None:
    SparqlAdapter(endpoint=fake.url, headers={"Authorization": value}).fetch()
    assert fake.state.headers[0]["authorization"] == "Bearer FAKE"


@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": "Bearer FAKE\r\nX-Other: 1"},
        {"Authorization": "Bearer FAKE\nTOKEN"},
        {"X-Api-Key": "FAKE\0"},
        {"X-Api-Key": "FAKE\u2603"},
        {"Authorization: Bearer FAKE": "x"},
    ],
)
def test_unsendable_header_is_refused_without_quoting_it(headers: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="header") as caught:
        SparqlAdapter(endpoint="http://127.0.0.1:9/q", headers=headers)
    assert "FAKE" not in str(caught.value)
    assert caught.value.__context__ is None


def test_failed_request_keeps_no_secret_on_the_error() -> None:
    with _server(401, reason="Bad key FAKE-reason") as host:
        adapter = SparqlAdapter(endpoint=f"http://u:FAKEPW@{host}/q?apikey=FAKEKEY")
        with pytest.raises(AdapterError, match="HTTP Error 401: Unauthorized") as caught:
            adapter.fetch()
    assert "FAKE" not in _everything_said(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        ("text/html", b"<html>you sent FAKEKEY</html>"),
        ("text/turtle", b"@prefix : <x:> .\n:a :b FAKEKEY ."),
        ("application/n-triples", b"you sent FAKEKEY\n"),
        ("FAKEKEY", b"<html>"),
    ],
)
def test_response_that_echoes_the_request_is_not_quoted(content_type: str, body: bytes) -> None:
    with (
        _server(200, headers={"Content-Type": content_type}, body=body) as host,
        pytest.raises(AdapterError, match=r"page 1 failed: \w+: the response") as caught,
    ):
        SparqlAdapter(endpoint=f"http://{host}/q?apikey=FAKEKEY").fetch()
    assert "FAKEKEY" not in _everything_said(caught.value)


def test_status_line_that_echoes_the_request_is_not_quoted(monkeypatch: pytest.MonkeyPatch) -> None:
    def bad_status(*args: Any, **kwargs: Any) -> None:
        raise http.client.BadStatusLine("POST /q?apikey=FAKEKEY")

    monkeypatch.setattr(http.client.HTTPConnection, "getresponse", bad_status)
    with _server(200) as host, pytest.raises(AdapterError, match="BadStatusLine") as caught:
        SparqlAdapter(endpoint=f"http://{host}/q").fetch()
    assert "FAKEKEY" not in _everything_said(caught.value)


@pytest.mark.parametrize(
    ("location", "shown"),
    [
        ("/login?session=FAKE#FAKE", "/login refused"),
        ("http://u:FAKE@other.example/login?t=FAKE", "http://other.example/login refused"),
        ("myapp://callback?code=FAKE", "not shown"),
        ("http://u:FAKE@[bad/", "not shown"),
        ("http://u:1234/FAKE@other.example/", "not shown"),
        ("http://u:FAKE/x@other.example/", "not shown"),
        ("/a\x1b[31m", "/a%1B%5B31m refused"),
        ("http://a\x1bb/", "not shown"),
    ],
)
def test_redirect_target_is_shown_without_secrets(location: str, shown: str) -> None:
    with (
        _server(302, headers={"Location": location}) as host,
        pytest.raises(AdapterError, match=r"redirect \(302\)") as caught,
    ):
        SparqlAdapter(endpoint=f"http://{host}/q").fetch()
    assert shown in str(caught.value)
    assert "FAKE" not in _everything_said(caught.value)
    assert "\x1b" not in str(caught.value)


def test_redirect_without_location() -> None:
    with _server(307) as host, pytest.raises(AdapterError, match="unnamed location"):
        SparqlAdapter(endpoint=f"http://{host}/q").fetch()


def test_partial_warning_holds_no_secret(fake: Fake) -> None:
    fake.state.fail_from_request = 2
    url = fake.url.replace("http://", "http://u:FAKEPW@") + "?apikey=FAKEKEY"
    _, declaration = SparqlAdapter(endpoint=url, page_size=3, allow_partial=True).fetch()
    assert declaration.completeness == "partial"
    assert "FAKE" not in json.dumps(declaration.as_dict())


def _cli(tmp_path: Path, endpoint: str) -> list[str]:
    ontology = tmp_path / "o.ttl"
    ontology.write_text("")
    return ["population", "--ontology", str(ontology), "--sparql", endpoint]


@pytest.mark.parametrize(
    "url",
    [
        "http://alice:FAKE/PASS@127.0.0.1:9/q",
        "http://alice:1234/FAKE@127.0.0.1:9/q",
        "http://127.0.0.1:9/q?apikey=FAKE KEY",
    ],
)
def test_cli_error_holds_no_secret(tmp_path: Path, capsys: pytest.CaptureFixture[str], url: str) -> None:
    assert main(_cli(tmp_path, url)) == 2
    output = capsys.readouterr()
    assert output.err.startswith("error: ")
    assert "FAKE" not in output.out + output.err


@pytest.mark.parametrize("ending", ["\r", "\n", "\r\n"])
def test_cli_accepts_a_token_with_a_trailing_newline(
    tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], ending: str
) -> None:
    monkeypatch.setenv("ONTOLINT_SPARQL_AUTHORIZATION", "Bearer FAKE" + ending)
    assert main(_cli(tmp_path, fake.url)) == 0
    assert fake.state.headers[0]["authorization"] == "Bearer FAKE"
    output = capsys.readouterr()
    assert "FAKE" not in output.out + output.err


def test_cli_blank_token_is_unset(tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ONTOLINT_SPARQL_AUTHORIZATION", "\n")
    assert main(_cli(tmp_path, fake.url.replace("http://", "http://u:pw@"))) == 0
    assert fake.state.headers[0]["authorization"].startswith("Basic ")


@pytest.mark.parametrize(
    "arguments",
    [
        ["--sparql-endpoint", "http://u:FAKE@host/q"],
        ["--sparql-endpoint", "http://u:FA KE@host/q?apikey=FAKE"],
        ["--sparq-l=http://host/q?apikey=FAKE"],
        ["--sparq-l", "u:FAKE@host:80/q"],
        ["--sparql-limit", "http://u:FAKE@host/q"],
        ["--sparql-inference", "http://u:FAKE@host/q"],
        ["--sparql-=http://u:FAKE@host/q"],
    ],
)
def test_usage_error_does_not_quote_an_endpoint(capsys: pytest.CaptureFixture[str], arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["population", "--ontology", "o.ttl", *arguments])
    assert caught.value.code == 2
    error = capsys.readouterr().err
    assert "FA" not in error.split("error:")[1]
    assert "not shown" in error
