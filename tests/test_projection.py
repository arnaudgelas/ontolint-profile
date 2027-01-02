"""What an adapter for a store that holds no RDF declares (#12)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from ontolint_profile import text_report
from ontolint_profile.adapters import Projection, declared_endpoint
from ontolint_profile.diff import diff_profiles
from tests.catalog_support import projected_profile

PROJECTION = Projection("labeled_property_graph", synthetic_iri_count=7, expanded_list_count=0)


@pytest.mark.parametrize(
    ("given", "declared"),
    [
        ("bolt://alice:s3cret@store.test:7687", "bolt://store.test:7687"),
        ("neo4j+s://alice:s3cret@store.test/people?token=s3cret#s3cret", "neo4j+s://store.test/people"),
        ("neo4j://store.test?policy=s3cret", "neo4j://store.test"),
        ("bolt://alice:s%40cret@[2001:db8::1]:7687/x", "bolt://[2001:db8::1]:7687/x"),
        ("https://s3cret@store.test/db", "https://store.test/db"),
        ("redis://:s3cret@localhost:6379", "redis://localhost:6379"),
    ],
)
def test_the_declared_endpoint_holds_no_secret(given: str, declared: str) -> None:
    assert declared_endpoint(given) == declared


@pytest.mark.parametrize(
    "endpoint",
    [
        "bolt://alice:s3/cret@store.test:7687",
        "bolt://alice:s3#cret@store.test",
        "bolt://alice:12?s3cret@store.test",
        "bolt://alice:12/s3cret@store.test",
        "bolt://s3/cret@store.test",  # a token
        "bolt://s3?cret@localhost",
        "bolt://s3cret/x?y@store.test",
        "bolt://s3#cret@[::1]:7687",
        "store.test:7687/s3cret",
        "//alice:s3cret@store.test",
        "bolt:///s3cret",
        "bolt://[s3cret",
        "",
    ],
)
def test_an_unclear_endpoint_is_refused_without_quoting_it(endpoint: str) -> None:
    with pytest.raises(ValueError, match="endpoint") as caught:
        declared_endpoint(endpoint)
    assert "cret" not in str(caught.value)
    assert caught.value.__context__ is None


def _profile(tmp_path: Path, projection: Projection | None = PROJECTION) -> dict[str, Any]:
    return json.loads(json.dumps(projected_profile(tmp_path, projection).as_dict()))


def test_the_projection_is_in_the_report(tmp_path: Path) -> None:
    assert _profile(tmp_path)["context"]["snapshot"]["projection"] == {
        "source_model": "labeled_property_graph",
        "synthetic_iri_count": 7,
        "skipped_relationship_property_count": None,
        "expanded_list_count": 0,
    }
    assert _profile(tmp_path, None)["context"]["snapshot"]["projection"] is None


def test_the_text_report_tells_a_count_of_zero_from_an_unknown_one(tmp_path: Path) -> None:
    line = (
        "mapped to RDF from labeled_property_graph; nodes with an IRI made from an internal id: 7; "
        "relationship property values left out: not counted; lists written as several triples: 0"
    )
    assert line in text_report(projected_profile(tmp_path, PROJECTION)).splitlines()
    assert "mapped to RDF" not in text_report(projected_profile(tmp_path, None))


def test_a_declaration_without_projection_stays_comparable(tmp_path: Path) -> None:
    after = _profile(tmp_path, None)
    before = _profile(tmp_path, None)
    del before["context"]["snapshot"]["projection"]  # what 0.4.x wrote
    result = diff_profiles(before, after)
    assert result["comparable"]
    assert result == diff_profiles(after, after)
