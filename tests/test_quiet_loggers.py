"""Overlapping profiles, as two threads run them, leave the libraries' loggers as they found them."""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager

import pytest

from ontolint_profile.population import quiet_rdflib
from ontolint_profile.shapes import _quiet_logging  # pyright: ignore[reportPrivateUsage]

_Quiet = Callable[[], AbstractContextManager[None]]


def _state() -> list[tuple[int, bool, bool]]:
    loggers = [logging.getLogger(name) for name in ("rdflib", "pyshacl")]
    return [(logger.level, logger.disabled, logger.propagate) for logger in loggers]


@pytest.mark.parametrize("first", [quiet_rdflib, _quiet_logging])
@pytest.mark.parametrize("second", [quiet_rdflib, _quiet_logging])
def test_the_one_that_entered_first_may_leave_first(first: _Quiet, second: _Quiet) -> None:
    before = _state()
    one, two = first(), second()
    one.__enter__()
    two.__enter__()
    one.__exit__(None, None, None)
    assert logging.getLogger("rdflib").getEffectiveLevel() >= logging.CRITICAL  # the other is still inside
    two.__exit__(None, None, None)
    assert _state() == before
