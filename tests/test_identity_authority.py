"""Authorities are compared and reported normalized (found by auditing the metric catalog)."""

import json

import pytest
from rdflib import Graph

from ontolint_profile.identity import IdentityConfig, profile_identity

PREFIX = "@prefix e: <https://e.test/> .\n"


def _links(turtle: str, **config: frozenset[str]) -> dict[str, object]:
    graph = Graph().parse(data=PREFIX + turtle, format="turtle")
    return profile_identity(graph, config=IdentityConfig(**config) if config else None)["links"]  # type: ignore[no-any-return]


@pytest.mark.parametrize("spelling", ["HTTPS://E.TEST:443/x", "https://E.test/x", "https://e.test:443/x"])
def test_equivalent_spellings_of_the_local_authority_are_local(spelling: str) -> None:
    links = _links(f"e:a e:p <{spelling}> .")
    assert links["external_link_count"] == 0


@pytest.mark.parametrize("spelling", ["HTTPS://E.TEST:443", "https://E.test", "https://e.test:443/"])
def test_a_configured_local_authority_is_normalized_before_comparing(spelling: str) -> None:
    links = _links("e:a e:p <https://e.test/x> , <https://other.test/y> .", local_authorities=frozenset({spelling}))
    assert links["external_link_count"] == 1


def test_external_authorities_are_reported_normalized() -> None:
    links = _links("e:a e:p <HTTP://Other.TEST:80/z> , <http://other.test/w> .")
    assert links["external_authorities"] == [{"authority": "http://other.test", "count": 2}]


def test_the_scheme_still_matters() -> None:
    links = _links("e:a e:p <http://e.test/x> .")  # the data's own authority is https://e.test
    assert links["external_link_count"] == 1


def test_a_non_default_port_is_a_different_authority() -> None:
    links = _links("e:a e:p <https://e.test:8443/x> .")
    assert links["external_link_count"] == 1
    assert links["external_authorities"] == [{"authority": "https://e.test:8443", "count": 1}]


@pytest.mark.parametrize(
    ("iri", "authority"),
    [
        ("https://alice:s3cret@other.test/x", "https://other.test"),
        ("https://:s3cret@other.test/x", "https://other.test"),  # empty user
        ("https://s3cret@other.test/x", "https://other.test"),  # a token and no password
        ("https://al%69ce:s3%40cret@other.test/x", "https://other.test"),  # percent-encoded
        ("https://alice:s3@cret@other.test/x", "https://other.test"),  # a bare "@" in the password
        ("https://alice:s3cret@[2001:DB8::1]:8443/x", "https://[2001:db8::1]:8443"),
        ("ftp://alice:s3cret@other.test/x", "ftp://other.test"),
    ],
)
def test_credentials_inside_an_iri_never_reach_the_report(iri: str, authority: str) -> None:
    graph = Graph().parse(data=PREFIX + f"e:a e:p <{iri}> .", format="turtle")
    result = profile_identity(graph)
    text = json.dumps(result)
    assert "cret" not in text
    assert "alice" not in text
    assert "al%69ce" not in text
    assert result["links"]["external_authorities"] == [{"authority": authority, "count": 1}]


def test_non_hierarchical_iris_keep_their_scheme_only_authority() -> None:
    links = _links("e:a e:p <urn:isbn:0451450523> .")
    assert links["external_authorities"] == [{"authority": "urn:", "count": 1}]


def test_the_authorities_that_counted_as_local_are_reported() -> None:
    links = _links("e:a e:p e:b . <https://second.test/s> e:p e:c .")
    assert links["local_authorities"] == ["https://e.test", "https://second.test"]


def test_configured_local_authorities_are_reported_normalized_and_sorted() -> None:
    links = _links("e:a e:p e:b .", local_authorities=frozenset({"HTTPS://Z.test:443", "https://a.test"}))
    assert links["local_authorities"] == ["https://a.test", "https://z.test"]


def test_the_placeholder_base_is_visible_when_it_decided_what_is_local() -> None:
    graph = Graph().parse(data=PREFIX + "<a> e:p <b> .", format="turtle", publicID="http://base.invalid/")
    assert profile_identity(graph)["links"]["local_authorities"] == ["http://base.invalid"]


def test_no_subjects_means_no_local_authorities() -> None:
    assert profile_identity(Graph())["links"]["local_authorities"] == []
