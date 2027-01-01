"""Labels for blank nodes that do not change from one parse of a file to the next.

A parser gives a blank node a new random id each time, so an id in a report differs between two runs on the same input,
and sorting by it changes which samples are shown. Here a blank node is described by what it is linked to, in both
directions and for a fixed number of steps, where an IRI or a literal ends the walk. The label is a hash of that.

Two nodes that look alike for that many steps get the same label. Telling them apart by a number would need an order
between them that the data does not give.

Shapes need different labels. ``whole_surroundings`` gives an order for their numbers that looks at any distance: where
it finds no difference, it does not matter which shape gets which number.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict

from rdflib import BNode, Graph, Literal
from rdflib.term import Node

# Enough for the samples to tell nodes apart; the cost is this many visits to each node near a labelled one, at most.
_STEPS = 4


class BlankLabels:
    """``labels(node)``: ``_:`` and a hash for a blank node of ``graph``, the text of any other node."""

    def __init__(self, graph: Graph) -> None:
        self._graph = graph
        self._seen: dict[tuple[BNode, int], str] = {}

    def __call__(self, node: Node) -> str:
        return f"_:{self._look(node, _STEPS)[:12]}" if isinstance(node, BNode) else str(node)

    def _look(self, node: BNode, steps: int) -> str:
        if steps == 0:
            return ""
        key = (node, steps)
        if key not in self._seen:
            out = [f"> {p} {self._term(o, steps - 1)}" for p, o in self._graph.predicate_objects(node)]
            into = [f"< {p} {self._term(s, steps - 1)}" for s, p in self._graph.subject_predicates(node)]
            self._seen[key] = _hash(sorted(out) + sorted(into))
        return self._seen[key]

    def _term(self, node: Node, steps: int) -> str:
        if isinstance(node, BNode):
            return f"_ {self._look(node, steps)}"
        return _text(node)


def _hash(lines: list[str]) -> str:
    return hashlib.sha1("\n".join(lines).encode("utf-8", "surrogatepass"), usedforsecurity=False).hexdigest()


def _text(node: Node) -> str:
    return repr((str(node), str(node.datatype), node.language)) if isinstance(node, Literal) else f"<{node}>"


_Links = dict[BNode, list[tuple[str, BNode]]]


def whole_surroundings(graph: Graph) -> dict[BNode, str]:
    """For each blank node a hash of everything it is connected to through blank nodes, at any distance.

    Nodes with the same hash are interchangeable, except in some structures where blank nodes form a ring: two rings of
    three equal nodes and one ring of six are not told apart.
    """
    below: _Links = defaultdict(list)
    above: _Links = defaultdict(list)
    own: dict[BNode, list[str]] = defaultdict(list)
    for s, p, o in graph:
        if isinstance(s, BNode) and isinstance(o, BNode):
            below[s].append((f"> {p}", o))
            above[o].append((f"< {p}", s))
        elif isinstance(s, BNode):
            own[s].append(f"> {p} {_text(o)}")
        elif isinstance(o, BNode):
            own[o].append(f"< {p} {_text(s)}")
    colors = {node: _hash(sorted(own[node])) for node in {*own, *below, *above}}
    # The last step alone would do, but would need as many rounds over all nodes as the longest list is long.
    colors = _fold(_fold(colors, below), above)
    return _refine(colors, {node: [*below[node], *above[node]] for node in colors})


def _mix(node: BNode, colors: dict[BNode, str], links: _Links) -> str:
    return _hash([colors[node], *sorted(f"{link} {colors[other]}" for link, other in links.get(node, ()))])


def _fold(colors: dict[BNode, str], links: _Links) -> dict[BNode, str]:
    """Add to each color those of the nodes linked to, which hold those of their own links already.

    One visit to each node. Nodes on a cycle, and those that lead to one, keep their color.
    """
    colors = dict(colors)
    missing = {node: len(links.get(node, ())) for node in colors}
    users: dict[BNode, list[BNode]] = defaultdict(list)
    for node, targets in links.items():
        for _, other in targets:
            users[other].append(node)
    ready = [node for node, count in missing.items() if not count]
    while ready:
        node = ready.pop()
        colors[node] = _mix(node, colors, links)
        for user in users[node]:
            missing[user] -= 1
            if not missing[user]:
                ready.append(user)
    return colors


def _refine(colors: dict[BNode, str], links: _Links) -> dict[BNode, str]:
    """Mix each color with those of the nodes linked to, until that tells no more nodes apart."""
    count = 0
    while len(set(colors.values())) > count:
        count = len(set(colors.values()))
        colors = {node: _mix(node, colors, links) for node in colors}
    return colors
