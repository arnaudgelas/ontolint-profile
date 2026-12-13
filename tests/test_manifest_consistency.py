"""mapping_coverage_rate assumes zero-triple records are a subset of the accepted ones; the manifest must prove it."""

from typing import Any

import pytest

from ontolint_profile.provenance import ManifestError, summarize_manifest


def _manifest(**fields: Any) -> dict[str, Any]:
    return {"sources": [{"name": "s", "records_read": 10, "records_accepted": 8, "records_rejected": 2, **fields}]}


def test_more_zero_triple_records_than_accepted_ones_is_refused() -> None:
    with pytest.raises(ManifestError, match=r"records_zero_triples.*records_accepted"):
        summarize_manifest(_manifest(records_zero_triples=9))


def test_the_message_names_the_source_and_the_numbers() -> None:
    with pytest.raises(ManifestError, match=r"sources\[s\].*9.*8"):
        summarize_manifest(_manifest(records_zero_triples=9))


def test_equal_is_allowed_and_gives_zero_coverage() -> None:
    assert summarize_manifest(_manifest(records_zero_triples=8))["sources"]["s"]["mapping_coverage_rate"] == 0.0


@pytest.mark.parametrize("zero", [0, 1, 5, 8])
def test_coverage_is_never_negative_for_an_accepted_manifest(zero: int) -> None:
    rate = summarize_manifest(_manifest(records_zero_triples=zero))["sources"]["s"]["mapping_coverage_rate"]
    assert 0.0 <= rate <= 1.0


def test_missing_fields_are_still_just_unknown() -> None:
    assert summarize_manifest(_manifest())["sources"]["s"]["mapping_coverage_rate"] is None
    assert summarize_manifest(_manifest(records_accepted=None))["sources"]["s"]["mapping_coverage_rate"] is None


def test_the_check_applies_to_every_source() -> None:
    manifest = {
        "sources": [
            {"name": "ok", "records_read": 5, "records_accepted": 5, "records_zero_triples": 1},
            {"name": "bad", "records_read": 5, "records_accepted": 2, "records_zero_triples": 3},
        ]
    }
    with pytest.raises(ManifestError, match=r"sources\[bad\]"):
        summarize_manifest(manifest)
