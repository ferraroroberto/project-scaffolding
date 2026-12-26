"""The names an app's e2e tests give the surfaces they open: every `surface(page, "<name>")` in one Python file.

A state built at run time, a responsive variant or an element switched on by a
class says nothing in its markup, so no reader of the HTML and JS can tell it is
a surface. The test that opens it does: it hands the capture hook
(`tests/e2e/_surface.py`) the surface's name. The UX surface ratchet holds those
names to the map, which is how such a surface is caught without a browser.

A name is read as a pattern, `HOLE` standing for text only known at run time:
a literal, an f-string or a `+` of them, either side of a conditional, a name
bound to one, a loop over a literal table, and any value of a literal dict the
code looks up. A call through a forwarder in the same file (`def show(page,
name): surface(page, name)`, or a `lambda name: surface(page, name)` passed to
a local helper) is read at the call that states the name. What is left is
counted as computed, never read as a match.

Stdlib-only; the ratchet loads it as a sibling. Limits: docs/ratchets/web/ux-surface-ratchet.md.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import TYPE_CHECKING

#: Text of a name only known at run time; no surface id can hold it.
HOLE = "\0"
#: The vendored hook's module and function: `from tests.e2e._surface import surface`.
HOOK_MODULE, HOOK = "_surface", "surface"
#: Patterns kept per call; a table past it is read as computed rather than multiplied out.
_MAX_PATTERNS = 200

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
if TYPE_CHECKING:  # annotations only: a `|` of types fails when an older Python evaluates it
    _Function = ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda
    _Scope = _Function | ast.Module
    _Arg = tuple[int, str]  # a parameter as (position, name)

#: The hook's `name` argument: `surface(page, name)`.
_HOOK_ARG: _Arg = (1, "name")


@dataclass(frozen=True)
class Capture:
    """One call that names a surface: every name it can give, and the lines it spans."""

    names: tuple[str, ...]
    line: int
    end: int


@dataclass(frozen=True)
class _Item:
    """A name bound by a loop: the element of `source`, or its `index`th part when the target unpacks."""

    source: ast.expr
    index: int | None


class _File:
    def __init__(self, tree: ast.Module) -> None:
        self.scopes: dict[ast.AST, _Scope] = {}  # node -> the function or module it sits in
        self.bound: dict[_Scope, dict[str, list[ast.expr | _Item | None]]] = {}  # None: bound to something not followed
        self.functions: dict[str, _Function] = {}
        self.hooks: set[str] = set()
        self.calls: list[ast.Call] = []
        self.forwards: dict[_Function, _Arg] = {}  # a function that hands its own parameter to a capture
        self.passed: dict[tuple[_Scope, str], _Arg] = {}  # a parameter that receives a capturing function
        self.used: set[_Function] = set()  # forwarders some call in this file states a name through
        self._index(tree, tree)

    # ------------------------------------------------------------- bindings

    def _bind(self, scope: _Scope, target: ast.expr, value: ast.expr | None, *, loop: bool = False) -> None:
        names = self.bound.setdefault(scope, {})
        if isinstance(target, ast.Name):
            names.setdefault(target.id, []).append(_Item(value, None) if loop and value is not None else value)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for i, part in enumerate(target.elts):
                if isinstance(part, ast.Name):
                    names.setdefault(part.id, []).append(_Item(value, i) if loop and value is not None else None)

    def _index(self, node: ast.AST, scope: _Scope) -> None:
        self.scopes[node] = scope
        inner = scope
        if isinstance(node, _FUNCTIONS):
            inner = node
            self.bound[node] = {name: [None] for name in _params(node)}
            if not isinstance(node, ast.Lambda):
                self.functions.setdefault(node.name, node)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                self._bind(scope, target, node.value)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            self._bind(scope, node.target, node.value)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            self._bind(scope, node.target, node.iter, loop=True)
        elif isinstance(node, (ast.AugAssign, ast.NamedExpr)):
            self._bind(scope, node.target, None)
        elif isinstance(node, ast.ImportFrom) and (node.module or "").rpartition(".")[2] == HOOK_MODULE:
            self.hooks |= {a.asname or a.name for a in node.names if a.name == HOOK}
        elif isinstance(node, ast.Call):
            self.calls.append(node)
        for child in ast.iter_child_nodes(node):
            self._index(child, inner)

    def _lookup(self, name: ast.Name) -> tuple[_Scope, list[ast.expr | _Item | None]] | None:
        """The innermost scope that binds `name`, with everything bound to it there."""
        scope = self.scopes[name]
        while name.id not in self.bound.get(scope, {}):
            if isinstance(scope, ast.Module):
                return None
            scope = self.scopes[scope]
        return scope, self.bound[scope][name.id]

    # --------------------------------------------------------------- values

    def values(self, node: ast.expr | None, seen: frozenset[int] = frozenset()) -> set[str]:
        """Every text `node` can be, with holes for what is not read; empty for a literal that is no text (`None`)."""
        if node is None or id(node) in seen:
            return {HOLE}
        seen |= {id(node)}
        out: set[str] = {HOLE}
        if isinstance(node, ast.Constant):
            out = {node.value} if isinstance(node.value, str) else set()
        elif isinstance(node, ast.JoinedStr):
            out = {""}
            for part in node.values:
                out = _join(out, self.values(part, seen))
        elif isinstance(node, ast.FormattedValue):
            out = self.values(node.value, seen) if node.conversion == -1 and node.format_spec is None else {HOLE}
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            out = _join(self.values(node.left, seen), self.values(node.right, seen))
        elif isinstance(node, ast.IfExp):
            out = self.values(node.body, seen) | self.values(node.orelse, seen)
        elif isinstance(node, ast.Subscript):
            table = self._literal(node.value)
            if isinstance(table, ast.Dict):
                out = {text for value in table.values for text in self.values(value, seen)}
        elif isinstance(node, ast.Name) and (found := self._lookup(node)) is not None:
            out = {text for bound in found[1] for text in self._bound_values(bound, seen)}
        return out if len(out) <= _MAX_PATTERNS else {HOLE}

    def _bound_values(self, bound: ast.expr | _Item | None, seen: frozenset[int]) -> set[str]:
        if not isinstance(bound, _Item):
            return self.values(bound, seen)
        out: set[str] = set()
        for row in self._rows(bound.source):
            if bound.index is None:
                out |= self.values(row, seen)
            elif isinstance(row, (ast.Tuple, ast.List)) and bound.index < len(row.elts):
                out |= self.values(row.elts[bound.index], seen)
            else:
                out.add(HOLE)
        return out

    def _literal(self, node: ast.expr) -> ast.expr:
        """`node`, or the one expression the name it reads is bound to."""
        if isinstance(node, ast.Name) and (found := self._lookup(node)) is not None and len(found[1]) == 1:
            only = found[1][0]
            return only if isinstance(only, ast.expr) else node
        return node

    def _rows(self, source: ast.expr) -> list[ast.expr | None]:
        """The elements a loop over `source` yields; one unread element when it is not a literal table."""
        view = ""
        if isinstance(source, ast.Call) and isinstance(source.func, ast.Attribute) and not source.args:
            view, source = source.func.attr, source.func.value
        table = self._literal(source)
        if isinstance(table, ast.Dict) and view in ("", "keys", "values", "items"):
            if view == "values":
                return list(table.values)
            if view == "items":
                return [ast.Tuple([k, v], ast.Load()) if k is not None else None
                        for k, v in zip(table.keys, table.values, strict=True)]
            return list(table.keys)
        return list(table.elts) if not view and isinstance(table, (ast.Tuple, ast.List, ast.Set)) else [None]

    # ------------------------------------------------------------- captures

    def _function(self, node: ast.expr) -> _Function | None:
        """The function or lambda of this file `node` stands for."""
        value = self._literal(node)
        if isinstance(value, ast.Lambda):
            return value
        return self.functions.get(value.id) if isinstance(value, ast.Name) and self._lookup(value) is None else None

    def _names_a_surface(self, node: ast.expr) -> tuple[_Arg, _Function | None] | None:
        """When calling `node` captures a surface: the argument that names it, and the forwarder it goes through."""
        if isinstance(node, ast.Name):
            found = self._lookup(node)
            if found is None and node.id in self.hooks:
                return _HOOK_ARG, None
            if found is not None and (found[0], node.id) in self.passed:
                return self.passed[found[0], node.id], None
        function = self._function(node)
        return (self.forwards[function], function) if function in self.forwards else None

    def _own_parameter(self, arg: ast.expr | None) -> tuple[_Function, _Arg] | None:
        """The function whose own parameter `arg` is, and that parameter."""
        found = self._lookup(arg) if isinstance(arg, ast.Name) else None
        if found is None or not isinstance(arg, ast.Name) or not isinstance(found[0], _FUNCTIONS) or found[1] != [None]:
            return None
        params = _params(found[0])
        return (found[0], (params.index(arg.id), arg.id)) if arg.id in params else None

    def _spread(self) -> None:
        """Mark the functions that forward a name, and the parameters a capturing function is passed to."""
        size = -1
        while size != len(self.forwards) + len(self.passed):
            size = len(self.forwards) + len(self.passed)
            for call in self.calls:
                through = self._names_a_surface(call.func)
                own = self._own_parameter(_argument(call, through[0])) if through else None
                if own is not None:
                    self.forwards.setdefault(*own)
                callee = self._function(call.func)
                if callee is None:
                    continue
                params = _params(callee)
                given = [*zip(params, call.args, strict=False),
                         *((k.arg, k.value) for k in call.keywords if k.arg in params)]
                for param, value in given:
                    inner = self._names_a_surface(value)
                    if inner is not None and param is not None:
                        self.passed[callee, param] = inner[0]
                        if inner[1] is not None:
                            self.used.add(inner[1])

    def read(self) -> tuple[list[Capture], int]:
        self._spread()
        found: list[Capture] = []
        computed = 0
        for call in self.calls:
            through = self._names_a_surface(call.func)
            if through is None:
                continue
            if through[1] is not None:
                self.used.add(through[1])
            arg = _argument(call, through[0])
            if self._own_parameter(arg) is not None:
                continue  # read where the name is stated
            names = self.values(arg)
            computed += HOLE in names
            if names - {HOLE}:
                found.append(Capture(tuple(sorted(names - {HOLE})), call.lineno, call.end_lineno or call.lineno))
        return found, computed + len(set(self.forwards) - self.used)


def _params(node: _Function) -> list[str]:
    return [a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)]


def _argument(call: ast.Call, arg: _Arg) -> ast.expr | None:
    by_name = next((k.value for k in call.keywords if k.arg == arg[1]), None)
    if by_name is not None or len(call.args) <= arg[0]:
        return by_name
    return call.args[arg[0]]


def _join(left: set[str], right: set[str]) -> set[str]:
    out = {(a + b).replace(HOLE * 2, HOLE) for a in left for b in right}
    return out if len(out) <= _MAX_PATTERNS else {HOLE}


def read_captures(text: str) -> tuple[list[Capture], int]:
    """(the captures of one Python file, how many more name a surface only at run time). Raises `SyntaxError`."""
    return _File(ast.parse(text)).read()
