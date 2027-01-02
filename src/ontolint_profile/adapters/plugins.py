"""Adapters of other packages, for ``ontolint-profile population --adapter NAME``.

A package registers a factory under the entry-point group ``ontolint_profile.adapters``::

    [project.entry-points."ontolint_profile.adapters"]
    opencypher = "my_package:make_adapter"

The factory takes the options of the command line as one mapping and returns a
:class:`~ontolint_profile.adapters.SnapshotAdapter`. For anything the user should read, such as a missing option or a
store that does not answer, the factory and ``fetch()`` raise :class:`~ontolint_profile.adapters.AdapterError`, and its
text is printed. Any other exception is a defect of the adapter: only its type is printed, because database drivers
quote URLs and passwords in theirs.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping
from importlib.metadata import EntryPoint, entry_points
from typing import Any, cast, get_args

from rdflib import Dataset, Graph
from rdflib.plugins.stores.memory import Memory

from .base import (
    AdapterError,
    Completeness,
    Consistency,
    Inference,
    Projection,
    SnapshotAdapter,
    SnapshotDeclaration,
)

GROUP = "ontolint_profile.adapters"
AdapterFactory = Callable[[Mapping[str, Any]], SnapshotAdapter]
_NAME = re.compile(r"[\w.-]{1,60}")
_MAY_BE_SECRET = re.compile(r"[@?#]")
_ALLOWED = {"completeness": Completeness, "consistency": Consistency, "inference": Inference}


def _guarded[T](name: str, doing: str, call: Callable[[], T]) -> T:
    """What ``call`` returns. An exception becomes an :class:`AdapterError` that says what may be shown of it."""
    # Raised after the ``except`` block, so that the original is not the ``__context__`` of the new one.
    try:
        return call()
    except AdapterError as error:
        reason = str(error)
    except ImportError as error:  # says which module is missing
        reason = f"{type(error).__name__}: {error}"
    except Exception as error:  # noqa: BLE001
        reason = f"{type(error).__name__} (its text is not shown: it may hold a password)"
    raise AdapterError(f"adapter {name!r} {doing}: {reason}")


class _Plugin:
    """An adapter of another package. What it raises and declares is checked before the profiler uses it."""

    def __init__(self, name: str, adapter: Any) -> None:
        """Read what the adapter offers, which can run its code: each of these may be a property."""
        self._name = name
        self._fetch = getattr(adapter, "fetch", None)
        self.exact_lexical_forms = getattr(adapter, "exact_lexical_forms", False)
        self.placeholder_base = getattr(adapter, "placeholder_base", None)
        if not callable(self._fetch):
            raise AdapterError("its factory returned no adapter")
        if not isinstance(self.placeholder_base, str | None):
            raise AdapterError("placeholder_base must be a text or None")

    def fetch(self) -> tuple[Graph, SnapshotDeclaration]:
        fetched: Any = _guarded(self._name, "could not read the store", cast("Callable[[], Any]", self._fetch))
        return _guarded(self._name, "returned an unusable result", lambda: _checked(fetched))


def _checked(fetched: Any) -> tuple[Graph, SnapshotDeclaration]:
    """The result of ``fetch()``, in memory. An error about the contract quotes no value of the adapter."""
    match fetched:
        case (Graph() as graph, SnapshotDeclaration() as declaration) if not isinstance(graph, Dataset):
            pass
        case _:
            raise AdapterError("fetch() must return a Graph and a SnapshotDeclaration")
    declared = declaration.as_dict()
    for field, allowed in _ALLOWED.items():
        if declared[field] not in get_args(allowed):
            raise AdapterError(f"{field} must be one of {', '.join(get_args(allowed))}")
    if _MAY_BE_SECRET.search(declaration.endpoint):
        raise AdapterError("the declared endpoint must have no user name, password, query string or fragment")
    warnings: Any = declaration.warnings
    if not isinstance(warnings, list) or {type(text) for text in cast("Iterable[Any]", warnings)} - {str}:
        raise AdapterError("warnings must be a list of texts")
    projection: Any = declaration.projection
    if not isinstance(projection, Projection | None):
        raise AdapterError("projection must be a Projection or None")
    json.dumps(declared, sort_keys=True)  # as the report is written
    if type(graph.store) is Memory:
        return graph, declaration
    # Another store may still read from a server. What fails there has to fail here, not in the profiler.
    local = Graph()
    for triple in graph:
        local.add(triple)
    return local, declaration


def _find(name: str) -> EntryPoint:
    if not _NAME.fullmatch(name):
        raise ValueError("--adapter expects the name of an installed adapter (the text given is not shown)")
    installed = entry_points(group=GROUP)
    found = [point for point in installed if point.name == name]
    if not found:
        names = ", ".join(sorted({point.name for point in installed})) or "none"
        raise ValueError(f"no adapter {name!r} is installed (installed: {names})")
    if len(found) > 1:
        packages = ", ".join(sorted({point.dist.name for point in found if point.dist is not None}))
        raise ValueError(f"adapter {name!r} is registered more than once, by: {packages}")
    return found[0]


def load_adapter(name: str, options: Mapping[str, Any]) -> SnapshotAdapter:
    """The installed adapter ``name``, made with ``options``. No code of any other adapter runs."""
    point = _find(name)
    factory = cast("AdapterFactory", _guarded(name, "could not be loaded", point.load))
    return _guarded(name, "could not be set up", lambda: _Plugin(name, factory(options)))
