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
from collections.abc import Callable, Mapping
from importlib.metadata import EntryPoint, entry_points
from typing import Any, cast, get_args

from rdflib import Graph

from .base import AdapterError, Completeness, Consistency, Inference, SnapshotAdapter, SnapshotDeclaration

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

    def __init__(self, name: str, adapter: SnapshotAdapter) -> None:
        self._name = name
        self._adapter = adapter
        self.exact_lexical_forms = getattr(adapter, "exact_lexical_forms", False)
        self.placeholder_base = getattr(adapter, "placeholder_base", None)

    def fetch(self) -> tuple[Graph, SnapshotDeclaration]:
        fetched: Any = _guarded(self._name, "could not read the store", self._adapter.fetch)
        problem = _guarded(self._name, "returned an unusable result", lambda: _problem(fetched))
        if problem:
            raise AdapterError(f"adapter {self._name!r} returned an unusable result: {problem}")
        return fetched


def _problem(fetched: Any) -> str | None:
    """Why the result of ``fetch()`` breaks the contract. A value of the adapter is not quoted."""
    match fetched:
        case (Graph(), SnapshotDeclaration() as declaration):
            pass
        case _:
            return "fetch() must return a Graph and a SnapshotDeclaration"
    declared = declaration.as_dict()
    for field, allowed in _ALLOWED.items():
        if declared[field] not in get_args(allowed):
            return f"{field} must be one of {', '.join(get_args(allowed))}"
    if _MAY_BE_SECRET.search(declaration.endpoint):
        return "the declared endpoint must have no user name, password, query string or fragment"
    json.dumps(declared)  # the report is JSON
    return None


def _find(name: str) -> EntryPoint:
    if not _NAME.fullmatch(name):
        raise ValueError("--adapter expects the name of an installed adapter (the text given is not shown)")
    installed = entry_points(group=GROUP)
    found = {point.value: point for point in installed if point.name == name}
    if not found:
        names = ", ".join(sorted({point.name for point in installed})) or "none"
        raise ValueError(f"no adapter {name!r} is installed (installed: {names})")
    if len(found) > 1:
        packages = ", ".join(sorted({point.dist.name for point in found.values() if point.dist is not None}))
        raise ValueError(f"several packages register an adapter {name!r}: {packages}")
    return next(iter(found.values()))


def load_adapter(name: str, options: Mapping[str, Any]) -> SnapshotAdapter:
    """The installed adapter ``name``, made with ``options``. No code of any other adapter runs."""
    point = _find(name)
    factory = cast("AdapterFactory", _guarded(name, "could not be loaded", point.load))
    adapter: Any = _guarded(name, "could not be set up", lambda: factory(options))
    if not callable(getattr(adapter, "fetch", None)):
        raise AdapterError(f"adapter {name!r} could not be set up: its factory returned no adapter")
    return _Plugin(name, adapter)
