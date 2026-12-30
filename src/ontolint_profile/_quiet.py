"""Silence library loggers for a while, without leaving them silenced when such whiles overlap.

A logger is global to the process. Saving its state on entry and restoring it on exit is wrong as soon as two threads
do it: the one that enters second saves the silenced state, and if it leaves last the logger stays silenced. So the
state is saved when the first holder of a logger enters, and restored when the last one leaves.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field


@dataclass(frozen=True)
class _Request:
    level: int
    off: bool  # also disabled and not propagating


@dataclass
class _Held:
    level: int
    disabled: bool
    propagate: bool
    requests: list[_Request] = field(default_factory=list[_Request])


_lock = threading.Lock()
_held: dict[str, _Held] = {}


def _apply(logger: logging.Logger, held: _Held) -> None:
    off = any(request.off for request in held.requests)
    logger.setLevel(max((request.level for request in held.requests), default=held.level))
    logger.disabled = held.disabled or off
    logger.propagate = held.propagate and not off


@contextmanager
def quiet_loggers(names: tuple[str, ...], level: int, *, off: bool = False) -> Generator[None]:
    """Raise the named loggers to ``level`` inside the block; with ``off``, disable them and stop propagation too."""
    request = _Request(level, off)
    with _lock:
        for name in names:
            logger = logging.getLogger(name)
            held = _held.get(name)
            if held is None:
                held = _held[name] = _Held(logger.level, logger.disabled, logger.propagate)
            held.requests.append(request)
            _apply(logger, held)
    try:
        yield
    finally:
        with _lock:
            for name in names:
                held = _held[name]
                held.requests.remove(request)
                _apply(logging.getLogger(name), held)
                if not held.requests:
                    del _held[name]
