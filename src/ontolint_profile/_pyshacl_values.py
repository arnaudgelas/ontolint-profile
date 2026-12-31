"""Bind ``$value`` in the validator of a custom constraint component when the value is ``0``, ``false`` or ``""``.

pyshacl binds it only ``if valuenode:``, and rdflib gives a literal the truth value of what it stands for. The query
then ran with ``$value`` unbound and could answer anything: false passes and false violations (#203). The binding is
added where pyshacl makes it, only inside :func:`every_value_bound` (per thread and per task), so a program that uses
pyshacl itself is unaffected. The method is private to pyshacl: ``tests/test_shapes_dependency_contract.py`` says when
the correction is no longer needed.
"""

from __future__ import annotations

import functools
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, cast

from pyshacl.helper.sparql_query_helper import SPARQLQueryHelper

_ACTIVE: ContextVar[bool] = ContextVar("ontolint_profile_every_value_bound", default=False)

# A reload of this module finds its own wrapper in place: wrap what it wraps.
_original: Any = cast("Any", SPARQLQueryHelper).pre_bind_variables
_pre_bind: Any = getattr(_original, "__wrapped__", _original)


@functools.wraps(_pre_bind)
def _binding_every_value(self: Any, thisnode: Any, valuenode: Any = None, extravars: Any = None) -> Any:
    bindings, text = _pre_bind(self, thisnode, valuenode=valuenode, extravars=extravars)
    if _ACTIVE.get() and valuenode is not None and self.bind_value_regex.search(self.select_text):
        bindings["value"] = valuenode
    return bindings, text


cast("Any", SPARQLQueryHelper).pre_bind_variables = _binding_every_value


@contextmanager
def every_value_bound() -> Generator[None]:
    """Give a validator query run inside the block its ``$value``, whatever the value is."""
    token = _ACTIVE.set(True)
    try:
        yield
    finally:
        _ACTIVE.reset(token)
