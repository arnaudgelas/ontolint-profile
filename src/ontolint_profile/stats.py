"""Distribution summaries. Means alone are inadequate, so tails are always reported."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

# How many entries a capped distribution keeps unless the caller says otherwise.
DEFAULT_DISTRIBUTION_LIMIT = 10


def percentile(values: Iterable[int | float], p: float) -> int | float | None:
    """Nearest-rank percentile: always an observed value; ``None`` for empty input."""
    ordered = sorted(values)
    if not ordered:
        return None
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def summarize(values: Iterable[int | float]) -> dict[str, Any]:
    """Count, min, mean, median, p95, p99 and max. Undefined statistics are ``None``, never 0."""
    data = sorted(values)
    if not data:
        return {"count": 0, "min": None, "mean": None, "median": None, "p95": None, "p99": None, "max": None}
    return {
        "count": len(data),
        "min": data[0],
        "mean": sum(data) / len(data),
        "median": percentile(data, 50),
        "p95": percentile(data, 95),
        "p99": percentile(data, 99),
        "max": data[-1],
    }
