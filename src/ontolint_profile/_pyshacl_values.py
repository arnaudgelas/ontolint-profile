"""Make custom constraint components right about the values ``0``, ``false`` and ``""``.

rdflib gives a literal the truth value of what it stands for, and pyshacl tests terms for truth in two places (#203):

* it binds ``$value`` only ``if valuenode:``, so the query ran with ``$value`` unbound and could answer anything;
* it keeps a row of a ``sh:select`` validator only ``if path or value or this:``, so a failure of the focus node ``0``
  was dropped when the query returns nothing else.

Both gave false passes and, under ``sh:not``, false violations. They are corrected where pyshacl makes them, only inside
:func:`every_value_counts` (per thread and per task), so a program that uses pyshacl itself is unaffected, also while a
profile runs in another thread. That is why the methods are wrapped once, at import: replacing them for the length of
each profile would change them for every other thread in that time.

The methods are private to pyshacl. Importing this module fails if their arguments change, and
``tests/test_shapes_supported_subset.py`` says when pyshacl is right about every value itself and this module can go.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, cast

from pyshacl.constraints.sparql.sparql_based_constraint_components import SelectConstraintValidator
from pyshacl.helper.sparql_query_helper import SPARQLQueryHelper

_ACTIVE: ContextVar[bool] = ContextVar("ontolint_profile_every_value_counts", default=False)
_OURS = "_ontolint_profile_replaces"


def _method(owner: Any, name: str, parameters: list[str]) -> Any:
    """The method to wrap. After a reload of this module that is what its own earlier wrapper replaced."""
    found = getattr(owner, name)
    found = getattr(found, _OURS, found)
    if list(inspect.signature(found).parameters) != parameters:
        raise ImportError(
            f"this version of pyshacl is not supported: {owner.__name__}.{name} takes other arguments; "
            "install a version that ontolint-profile requires"
        )
    return found


def _replace(owner: Any, name: str, original: Any, wrapper: Callable[..., Any]) -> None:
    setattr(wrapper, _OURS, original)
    setattr(owner, name, wrapper)


_pre_bind: Any = _method(SPARQLQueryHelper, "pre_bind_variables", ["self", "thisnode", "valuenode", "extravars"])
_select: Any = _method(
    SelectConstraintValidator,
    "validate",
    ["self", "executor", "focus", "value_nodes", "target_graph", "query_helper", "new_bind_vals"],
)


@functools.wraps(_pre_bind)
def _binding_every_value(self: Any, thisnode: Any, valuenode: Any = None, extravars: Any = None) -> Any:
    bindings, text = _pre_bind(self, thisnode, valuenode=valuenode, extravars=extravars)
    if _ACTIVE.get() and valuenode is not None and self.bind_value_regex.search(self.select_text):
        bindings["value"] = valuenode
    return bindings, text


class _Kept:
    """A query result that remembers the rows whose terms are all bound to false values."""

    def __init__(self, graph: Any) -> None:
        self._graph = graph
        self.dropped: list[tuple[Any, Any, Any]] = []

    def query(self, *args: Any, **kwargs: Any) -> Any:
        result = self._graph.query(*args, **kwargs)
        for row in result:
            found = row.asdict()
            terms = (found.get("this"), found.get("path"), found.get("value"))
            if any(term is not None for term in terms) and not any(terms):
                self.dropped.append(terms)
        return result


@functools.wraps(_select)
def _keeping_every_row(
    self: Any, executor: Any, focus: Any, value_nodes: Any, target_graph: Any, *args: Any, **kwargs: Any
) -> Any:
    if not _ACTIVE.get():
        return _select(self, executor, focus, value_nodes, target_graph, *args, **kwargs)
    violations: set[Any] = set()
    for value in value_nodes:
        graph = _Kept(target_graph)
        violations |= _select(self, executor, focus, [value], graph, *args, **kwargs)
        violations |= {(value, terms) for terms in graph.dropped}
    return violations


_replace(cast("Any", SPARQLQueryHelper), "pre_bind_variables", _pre_bind, _binding_every_value)
_replace(cast("Any", SelectConstraintValidator), "validate", _select, _keeping_every_row)


@contextmanager
def every_value_counts() -> Generator[None]:
    """Let custom components check every value inside the block, whatever it is."""
    token = _ACTIVE.set(True)
    try:
        yield
    finally:
        _ACTIVE.reset(token)
