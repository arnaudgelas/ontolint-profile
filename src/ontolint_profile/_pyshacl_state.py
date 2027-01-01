"""Keep what pyshacl changes in the process from reaching other threads and later code.

While it loads a shapes graph, pyshacl turns off ``rdflib.NORMALIZE_LITERALS`` and replaces the function that reads an
``xsd:boolean``. Afterwards it sets both to rdflib's defaults, not to what they were, and not at all if loading fails.
A file that another thread is parsing then loses its exact lexical forms. The other way round, such a parse would decide
how the literals in the queries of a shape are read, because those are built during the validation.

It also keeps each SPARQL validator that has an IRI, and with it the shapes graph, in a cache on a class, under the
``id()`` of the graph. Nothing ever removes them.

The text it writes for a blank node in a message is kept as well, under the ``id()`` of the graph and the label of the
node. Once that graph is freed, another can get its ``id()``; if it has a blank node with the same label, as JSON-LD and
TriX files can, its message would quote the earlier graph.

So a validation holds the lock that parsing holds, for its whole run, and gets caches of its own.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from pyshacl.constraints.sparql.sparql_based_constraint_components import SPARQLConstraintComponentValidator
from pyshacl.rdfutil.stringify import stringify_blank_node
from rdflib import XSD
from rdflib.term import _toPythonMapping  # pyright: ignore[reportPrivateUsage]

from .xsd import normalized_literals


@contextmanager
def private_state() -> Generator[None]:
    """Run a validation with rdflib's default settings, and leave the process as it was."""
    with normalized_literals(True):  # noqa: FBT003
        reads_booleans = _toPythonMapping[XSD.boolean]
        texts: Any = stringify_blank_node  # a function that carries its cache as an attribute
        written = texts.dict_cache
        cache = SPARQLConstraintComponentValidator.validator_cache
        SPARQLConstraintComponentValidator.validator_cache = {}
        texts.dict_cache = {}
        try:
            yield
        finally:
            SPARQLConstraintComponentValidator.validator_cache = cache
            texts.dict_cache = written
            _toPythonMapping[XSD.boolean] = reads_booleans
