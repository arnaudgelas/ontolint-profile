"""Keep the documents being profiled from reading files or contacting hosts.

rdflib resolves references it finds *inside* a document: a JSON-LD ``@context`` given as a URL (``http:`` or
``file:``) is fetched while parsing, and a SPARQL ``SERVICE`` clause in a SHACL constraint posts the current bindings,
which are data values, to the named endpoint. pyshacl rejects ``SERVICE`` by matching the query text, which an escaped
spelling such as ``SERVIC\\u0045`` passes. So the refusal is made where rdflib does the access, not on any text:

* ``rdflib.parser._create_input_source_from_location``: every load by file name or URL, which is how JSON-LD contexts
  and SPARQL ``FROM`` reach the file system and the network;
* ``rdflib.plugins.sparql.evaluate.evalServiceQuery``: every federated query.

Both are wrapped once, at import, and refuse only inside :func:`no_external_access` (per thread and per task), so a
program that uses rdflib itself is unaffected. They are private to rdflib: if a release renames one, importing this
module fails, which is preferable to running unprotected.
"""

from __future__ import annotations

import functools
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from rdflib import parser
from rdflib.plugins.sparql import evaluate

# None outside a protected block; inside one, what was refused there.
_REFUSED: ContextVar[list[str] | None] = ContextVar("ontolint_profile_refused", default=None)


class ExternalAccessError(ValueError):
    """A document asked for a file or a host to be accessed."""


def _refuse(refused: list[str], what: str) -> ExternalAccessError:
    refused.append(what)
    return ExternalAccessError(
        f"refused to {what}: input documents may not read other files or contact hosts "
        "(write a JSON-LD @context inline; SHACL queries may not use SERVICE)"
    )


# A reload of this module finds its own wrappers in place: wrap what they wrap, or each would call itself.
_load_location = parser._create_input_source_from_location  # pyright: ignore[reportPrivateUsage]
_load_location = getattr(_load_location, "__wrapped__", _load_location)
_evaluate_service = evaluate.evalServiceQuery  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
_evaluate_service = getattr(_evaluate_service, "__wrapped__", _evaluate_service)  # pyright: ignore[reportUnknownArgumentType]


@functools.wraps(_load_location)
def _guarded_load_location(*args: Any, **kwargs: Any) -> Any:
    refused = _REFUSED.get()
    if refused is not None:
        location = kwargs.get("location", args[-1] if args else None)
        raise _refuse(refused, f"load {str(location)!r}")
    return _load_location(*args, **kwargs)


@functools.wraps(_evaluate_service)
def _guarded_evaluate_service(ctx: Any, part: Any) -> Any:
    refused = _REFUSED.get()
    if refused is not None:
        raise _refuse(refused, "run a SPARQL SERVICE clause")
    return _evaluate_service(ctx, part)  # pyright: ignore[reportUnknownVariableType]


parser._create_input_source_from_location = _guarded_load_location  # pyright: ignore[reportPrivateUsage]
evaluate.evalServiceQuery = _guarded_evaluate_service


@contextmanager
def no_external_access() -> Generator[None]:
    """Refuse file and network access asked for by a document parsed or a query run inside the block.

    Raises :class:`ExternalAccessError` when the block ends if anything was refused, even where the library caught the
    refusal and carried on (``SPARQLContext.load`` does): a result computed without what was asked for is not reported.
    """
    refused: list[str] = []
    token = _REFUSED.set(refused)
    try:
        yield
    except ExternalAccessError:
        raise
    except Exception as exc:
        if refused:
            raise _refuse([], refused[0]) from exc
        raise
    else:
        if refused:
            raise _refuse([], refused[0])
    finally:
        _REFUSED.reset(token)
