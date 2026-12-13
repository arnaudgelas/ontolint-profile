"""Nearest-rank percentile and distribution summaries (doc: 'Means alone are inadequate')."""

import pytest

from ontolint_profile.stats import percentile, summarize


def test_percentile_nearest_rank() -> None:
    values = list(range(1, 101))
    assert percentile(values, 50) == 50
    assert percentile(values, 95) == 95
    assert percentile(values, 99) == 99
    assert percentile(values, 100) == 100


def test_percentile_is_order_independent_and_returns_observed_value() -> None:
    assert percentile([9, 1, 5], 50) == 5
    assert percentile([7], 99) == 7


def test_percentile_of_empty_is_none_not_zero() -> None:
    assert percentile([], 50) is None


def test_summarize_empty_has_none_not_zero() -> None:
    s = summarize([])
    assert s["count"] == 0
    assert s["mean"] is None
    assert s["median"] is None
    assert s["p95"] is None
    assert s["max"] is None


def test_summarize_exposes_the_tail_that_the_mean_hides() -> None:
    s = summarize([1] * 99 + [1000])
    assert s["mean"] == pytest.approx(10.99)
    assert s["median"] == 1
    assert s["p95"] == 1
    assert s["p99"] == 1
    assert s["max"] == 1000
    assert s["min"] == 1
