"""Every ``status`` the profiler can emit is in the status model of docs/population-metrics.md (#50).

The values are read from the source, not from sample outputs, so a state no fixture reaches is checked too. A
literal ``"status"`` key or ``status=`` keyword written in a way :class:`_Reader` cannot follow fails the test. A
key that is computed (from a variable holding data, say) is not seen.
"""

import ast
import re
from collections.abc import Iterator
from pathlib import Path
from typing import NoReturn

import pytest

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "src" / "ontolint_profile"
DOCUMENT = ROOT / "docs" / "population-metrics.md"

Function = ast.FunctionDef | ast.AsyncFunctionDef
KEY = "status"


class _Reader:
    """Follows every ``status`` one module writes.

    The rule is closed: the string ``"status"`` may only be a dict-literal key, the key of a plain or annotated
    assignment, or be read; a followed name may only be bound by ``=``, an annotated ``=`` or ``:=``; and a followed
    function must be the only one of its name. Everything else is an ``AssertionError``.
    """

    def __init__(self, source: str, module: str) -> None:
        self.tree = ast.parse(source)
        self.module = module
        self.parents = {child: node for node in ast.walk(self.tree) for child in ast.iter_child_nodes(node)}
        self.functions: dict[str, list[Function]] = {}
        for node in ast.walk(self.tree):
            if isinstance(node, Function):
                self.functions.setdefault(node.name, []).append(node)

    def emitted(self) -> dict[str, set[str]]:
        """Status value -> the ``module.function`` places that emit it."""
        found: dict[str, set[str]] = {}
        for node in ast.walk(self.tree):
            for expression in self._written(node):
                function = self._enclosing(expression)
                place = f"{self.module}.{function.name if function else ''}"
                for value in self._values(expression, function, frozenset()):
                    found.setdefault(value, set()).add(place)
        return found

    def _enclosing(self, node: ast.AST) -> Function | None:
        while node in self.parents:
            node = self.parents[node]
            if isinstance(node, Function):
                return node
        return None

    def _written(self, node: ast.AST) -> Iterator[ast.expr]:
        """The expression ``node`` puts under a ``status`` key, if it is one of the ways of doing so."""
        if isinstance(node, ast.keyword) and node.arg == KEY:
            yield node.value
        elif isinstance(node, ast.AnnAssign | ast.Assign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            # A class field called ``status`` would be written out by ``dataclasses.asdict``.
            if isinstance(self.parents[node], ast.ClassDef) and any(getattr(t, "id", None) == KEY for t in targets):
                self._reject(node)
        elif isinstance(node, ast.Constant) and node.value == KEY:
            yield from self._written_by_key(node)

    def _written_by_key(self, key: ast.Constant) -> Iterator[ast.expr]:
        parent = self.parents[key]
        if isinstance(parent, ast.Dict) and key in parent.keys:
            yield parent.values[parent.keys.index(key)]
        elif isinstance(parent, ast.Subscript) and parent.slice is key:
            statement = self.parents[parent]
            if isinstance(parent.ctx, ast.Load):
                return
            value = _assigned(statement, parent)
            if value is not None:
                yield value
            else:
                self._reject(statement)
        elif not (
            isinstance(parent, ast.Call) and isinstance(parent.func, ast.Attribute) and parent.func.attr == "get"
        ):
            self._reject(parent)

    def _reject(self, node: ast.AST) -> NoReturn:
        line = getattr(node, "lineno", "?")
        raise AssertionError(f"{self.module} line {line}: cannot tell which status this is: {ast.unparse(node)}")

    def _values(self, node: ast.expr, function: Function | None, seen: frozenset[str]) -> set[str]:
        """The strings ``node`` can evaluate to."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return {node.value}
        if isinstance(node, ast.IfExp):
            return self._values(node.body, function, seen) | self._values(node.orelse, function, seen)
        if isinstance(node, ast.Name) and function is not None and node.id not in seen:
            assigned = self._bound(node, function)
            return set[str]().union(*(self._values(value, function, seen | {node.id}) for value in assigned))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id not in seen:
            candidates = self.functions.get(node.func.id, [])
            if len(candidates) == 1 and not candidates[0].decorator_list:
                called = candidates[0]
                returned = [
                    r.value
                    for r in ast.walk(called)
                    if isinstance(r, ast.Return) and r.value is not None and self._enclosing(r) is called
                ]
                if returned:
                    return set[str]().union(*(self._values(value, called, seen | {node.func.id}) for value in returned))
        self._reject(node)

    def _bound(self, name: ast.Name, function: Function) -> list[ast.expr]:
        """The right-hand sides of every binding of ``name`` in ``function``; any other kind of binding is rejected."""
        values: list[ast.expr] = []
        for node in ast.walk(function):
            if isinstance(node, ast.Name) and node.id == name.id and not isinstance(node.ctx, ast.Load):
                parent = self.parents[node]
                value = _assigned(parent, node)
                if value is not None:
                    values.append(value)
                elif not (
                    isinstance(parent, ast.AnnAssign) and parent.value is None
                ):  # a bare declaration binds nothing
                    self._reject(parent)
            elif _binds_without_a_name_node(node, name.id):
                self._reject(node)
        if not values:
            self._reject(name)
        return values


def _assigned(statement: ast.AST, target: ast.AST) -> ast.expr | None:
    """The right-hand side ``statement`` binds to ``target`` as a whole: ``=``, annotated ``=`` or ``:=``."""
    if isinstance(statement, ast.Assign) and target in statement.targets:
        return statement.value
    if isinstance(statement, ast.AnnAssign | ast.NamedExpr) and statement.target is target:
        return statement.value
    return None


def _binds_without_a_name_node(node: ast.AST, name: str) -> bool:
    """Parameters, imports, ``except ... as``, ``match`` captures, ``global``/``nonlocal`` and nested definitions."""
    if isinstance(node, ast.arg):
        return node.arg == name
    if isinstance(node, ast.alias):
        return (node.asname or node.name) == name
    if isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar | ast.ClassDef):
        return node.name == name
    if isinstance(node, ast.MatchMapping):
        return node.rest == name
    if isinstance(node, ast.Global | ast.Nonlocal):
        return name in node.names
    return isinstance(node, Function) and node.name == name


def _emitted(source: str, module: str) -> dict[str, set[str]]:
    return _Reader(source, module).emitted()


def _all_emitted() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in sorted(SOURCE.rglob("*.py")):
        for value, places in _emitted(path.read_text(encoding="utf-8"), path.stem).items():
            found.setdefault(value, set()).update(places)
    return found


def _documented() -> set[str]:
    section = DOCUMENT.read_text(encoding="utf-8").split("\n## Status model\n")[1].split("\n## ")[0]
    return set(re.findall(r"^- `([a-z_]+)`", section, flags=re.MULTILINE))


def test_the_model_lists_exactly_the_statuses_the_code_can_emit() -> None:
    assert set(_all_emitted()) == _documented()


def test_evaluated_marks_only_the_blocks_that_report_a_comparison() -> None:
    assert _all_emitted()["evaluated"] == {"population._reasoning_sensitivity", "diff._source_drift"}


def _function(*body: str, parameters: str = "x") -> str:
    return "\n".join([f"def f({parameters}):", *(f"    {line}" for line in body)])


@pytest.mark.parametrize(
    "source",
    [
        _function('return {"status": "surprise"}'),
        _function('status = "surprise" if x else "evaluated"', 'return {"status": status}'),
        _function('status: str = "surprise"', 'return {"status": status}'),
        _function("status: str", 'status = "surprise"', 'return {"status": status}'),
        _function('if (status := "surprise"):', '    return {"status": status}'),
        'def g():\n    return "surprise"\ndef f():\n    return {"status": g()}',
        _function('x["status"] = "surprise"'),
        _function('x["status"]: str = "surprise"'),
        _function('return dict(status="surprise")'),
        _function('x.update(status="surprise")'),
        _function('x.update({"status": "surprise"})'),
    ],
)
def test_the_reader_follows_each_of_these_ways_of_writing_a_status(source: str) -> None:
    assert "surprise" in _emitted(source, "m")


@pytest.mark.parametrize(
    "source",
    [
        _function('return {"status": x}'),
        _function('return {"status": f"observed_{x}"}'),
        _function('return {"status": x}', parameters='x="surprise"'),
        _function("if x:", '    x = "evaluated"', 'return {"status": x}', parameters='x="surprise"'),
        _function('status, _ = "surprise", 1', 'return {"status": status}'),
        _function('status = "observed_"', "status += x", 'return {"status": status}'),
        _function('status = "evaluated"', "for status in x:", "    pass", 'return {"status": status}'),
        _function('status = "evaluated"', "with x as status:", "    pass", 'return {"status": status}'),
        _function('status = "evaluated"', "match x:", "    case status:", "        pass", 'return {"status": status}'),
        _function("status = other = x", 'return {"status": status}'),
        'STATUS = "surprise"\ndef f():\n    return {"status": STATUS}',
        _function('x.setdefault("status", "surprise")'),
        _function('x.update([("status", "surprise")])'),
        _function('x["status"] += "surprise"'),
        _function('x["status"], y = "surprise", 1'),
        'KEY = "status"\ndef f():\n    return {KEY: "surprise"}',
        'class C:\n    status: str = "surprise"',
        'def g():\n    return "a"\ndef g():\n    return "b"\ndef f():\n    return {"status": g()}',
        'def f():\n    return {"status": f()}',
    ],
)
def test_the_reader_rejects_a_status_it_cannot_follow(source: str) -> None:
    with pytest.raises(AssertionError, match="cannot tell which status"):
        _emitted(source, "m")
