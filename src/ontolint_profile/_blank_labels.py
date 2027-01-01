"""Labels for blank nodes that do not change from one parse of a file to the next.

A parser gives a blank node a new random id each time, so an id in a report differs between two runs on the same input,
and sorting by it changes which samples are shown. Here a blank node is described by what it is linked to, in both
directions and for a fixed number of steps, where an IRI or a literal ends the walk. The label is a hash of that.

Two nodes that look alike for that many steps get the same label. Telling them apart by a number would need an order
between them that the data does not give.
"""

from __future__ import annotations

import hashlib

from rdflib import BNode, Graph, Literal
from rdflib.term import Node

# Enough for the samples to tell nodes apart; the cost is this many visits to each node near a labelled one, at most.
_STEPS = 4


class BlankLabels:
    """``labels(node)``: ``_:`` and a hash for a blank node of ``graph``, the text of any other node."""

    def __init__(self, graph: Graph, steps: int = _STEPS) -> None:
        self._graph = graph
        self._steps = steps
        self._seen: dict[tuple[BNode, int], str] = {}

    def __call__(self, node: Node) -> str:
        return f"_:{self.look(node)[:12]}" if isinstance(node, BNode) else str(node)

    def look(self, node: BNode) -> str:
        """A hash of the surroundings of ``node``, the same for nodes that look alike."""
        return self._look(node, self._steps)

    def _look(self, node: BNode, steps: int) -> str:
        if steps == 0:
            return ""
        key = (node, steps)
        if key not in self._seen:
            out = [f"> {p} {self._term(o, steps - 1)}" for p, o in self._graph.predicate_objects(node)]
            into = [f"< {p} {self._term(s, steps - 1)}" for s, p in self._graph.subject_predicates(node)]
            text = "\n".join(sorted(out) + sorted(into))
            self._seen[key] = hashlib.sha1(text.encode("utf-8", "surrogatepass"), usedforsecurity=False).hexdigest()
        return self._seen[key]

    def _term(self, node: Node, steps: int) -> str:
        if isinstance(node, BNode):
            return f"_ {self._look(node, steps)}"
        if isinstance(node, Literal):
            return repr((str(node), str(node.datatype), node.language))
        return f"<{node}>"
