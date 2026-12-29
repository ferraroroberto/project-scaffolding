"""A path somebody can change, followed into another function: Semgrep's free version stops at the end of one.

Two sources: a page field (`text_input`, `text_area`), and a setting whose name says path. Only a value that crossed a
function is reported, through a parameter, a return value or a callback handed to a thread or an executor; inside one
function the Semgrep path rules read it. A page field counts where it is read, written, moved or deleted, a setting
where it is written, moved or deleted. What `load_settings()` returns crossed that function, wherever it is defined.

A path stored under a path key of a config object (`config["out_dir"] = ...`) marks the whole object, and is read back
from any entry of it whose name says path. A call that cannot be resolved carries nothing, so these are not seen: a value
kept on an object's attribute or in any other container, a variable a nested function takes from the one around it, and
a function chosen at run time.
Vendor-verbatim, part of the folder component `security_rules`; loaded by `security_ratchet.py`.
"""

from __future__ import annotations

import ast
import re
import warnings
from collections import defaultdict, deque
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import NamedTuple, Protocol

TOOL = "path-flow"
CATEGORY = "paths"
RULE = "cross-helper-path-flow"
RULES = {RULE: "medium"}
_MESSAGE = ("A path from a page field or an editable setting reaches this file operation through another function. Keep it under one "
            "approved root with `safe_paths.path_inside(root, value)`, here or before the call.")

FIELD, SETTING, PARAMETER = "field", "setting", "parameter"
READ, CHANGE, DELETE = "read", "change", "delete"
#: Which operations count for a source.
_COUNTS = {FIELD: {READ, CHANGE, DELETE}, SETTING: {CHANGE, DELETE}}

_FIELDS = {"text_input", "text_area"}
_PATH_NAME = re.compile(r"(?i)^\w*(dir|directory|folder|path|root|file|filename|output|location|dest|destination)$")
_SETTINGS_WORDS = "cfg|config|settings|options|preferences|prefs"
_SETTINGS = re.compile(rf"(?i)^_?(\w+_)?({_SETTINGS_WORDS}|session_state)$")
_LOADER = re.compile(rf"(?i)^_?(load|get|read)_?({_SETTINGS_WORDS})$")
#: The same list as `kept_inside` in paths.yaml: a value one of these returned, or one part of a path, leads nowhere.
_SAFE_CALLS = {"path_inside", "safe_filename", "secure_filename", "basename"}
_SAFE_PARTS = {"name", "stem", "suffix", "suffixes"}
#: Calls whose result is still the path they were given.
_CARRIES = {"Path", "PurePath", "str", "join", "joinpath", "expanduser", "resolve", "absolute", "strip", "rstrip", "lstrip", "fspath",
            "with_suffix", "with_name", "abspath", "realpath", "normpath", "as_posix"}
_METHODS = {"mkdir": CHANGE, "write_text": CHANGE, "write_bytes": CHANGE, "touch": CHANGE, "unlink": DELETE, "rmdir": DELETE,
            "read_text": READ, "read_bytes": READ}
#: Function -> what it does, and to which of its first arguments.
_FUNCTIONS = {
    **{f"os.{name}": (CHANGE, slice(0, 1)) for name in ("makedirs", "mkdir")},
    **{f"os.{name}": (DELETE, slice(0, 1)) for name in ("remove", "unlink", "rmdir", "removedirs")},
    **{name: (CHANGE, slice(0, 2)) for name in ("os.rename", "os.replace", "shutil.move")},
    **{f"shutil.{name}": (CHANGE, slice(1, 2)) for name in ("copy", "copy2", "copyfile", "copytree")},
    "shutil.rmtree": (DELETE, slice(0, 1)),
}
_FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


class Collector(Protocol):
    """What the reader needs from `security_ratchet._Collector`."""
    def not_read(self, path: str) -> None: ...
    def code(self, tool: str, rule: str, path: str, row: int, severity: str, message: str, *, category: str) -> None: ...


class Origin(NamedTuple):
    """Where a value came from: a field, a setting, or the enclosing function's own parameter `name`."""
    kind: str
    crossed: bool = False
    name: str = ""


Origins = frozenset[Origin]
_NONE: Origins = frozenset()


def _dotted(node: ast.AST) -> str:
    """`a.b.c` for a chain of names; empty for anything else."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def _own_nodes(body: list[ast.stmt]) -> Iterator[ast.AST]:
    """Every node of a body, without what a function or class defined in it holds."""
    todo: list[ast.AST] = list(body)
    while todo:
        node = todo.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            todo.extend(ast.iter_child_nodes(node))


def _path_key(key: ast.expr) -> bool:
    return isinstance(key, ast.Constant) and isinstance(key.value, str) and _PATH_NAME.match(key.value) is not None


def _is_setting(holder: ast.expr, key: ast.expr) -> bool:
    """Is `holder[key]` an entry of the settings whose name says path?"""
    return _path_key(key) and _SETTINGS.match(_dotted(holder).rpartition(".")[2]) is not None


def _assigned(target: ast.expr, value: ast.expr) -> Iterator[tuple[str, ast.expr]]:
    if isinstance(target, ast.Name):
        yield target.id, value
    elif isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)) and len(target.elts) == len(value.elts):
        for one, its in zip(target.elts, value.elts):
            yield from _assigned(one, its)


class _Function:
    """One function, or a module's own body, with what the reader needs of it."""

    def __init__(self, module: _Module, node: _FunctionNode | ast.Module, owner: str = "") -> None:
        self.module, self.owner = module, owner
        self.parameters: list[str] = []
        if not isinstance(node, ast.Module):
            self.parameters = [a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)]
        self.nested: dict[str, _Function] = {}
        self.calls: list[ast.Call] = []
        self.returned: list[ast.expr] = []
        self.assigned: list[tuple[str, ast.expr]] = []
        self.stored: list[tuple[str, ast.expr]] = []  # the config object -> what a path key of it was set to
        for child in _own_nodes(node.body):
            if isinstance(child, ast.Call):
                self.calls.append(child)
            elif isinstance(child, ast.Return) and child.value is not None:
                self.returned.append(child.value)
            elif isinstance(child, ast.Assign):
                self.assigned += [pair for target in child.targets for pair in _assigned(target, child.value)]
                self.stored += [(t.value.id, child.value) for t in child.targets
                                if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and _is_setting(t.value, t.slice)]
            elif isinstance(child, (ast.AnnAssign, ast.NamedExpr)) and child.value is not None:
                self.assigned += _assigned(child.target, child.value)
        self.names = {*self.parameters, *(name for name, _ in self.assigned)}
        self.gives: Origins = _NONE  # what it returns
        self.values: dict[str, Origins] = {}
        self.receives: dict[str, set[str]] = defaultdict(set)  # parameter -> the sources that reach it


class _Module:
    def __init__(self, path: str, tree: ast.Module) -> None:
        self.path = path
        self.name = path.removesuffix(".py").replace("/", ".").removesuffix(".__init__")
        self.imports: dict[str, str] = {}
        package = path.removesuffix(".py").split("/")
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                above = package[:-node.level] if node.level else []
                base = ".".join([*above, *([node.module] if node.module else [])])
                self.imports.update({a.asname or a.name: f"{base}.{a.name}" for a in node.names})
            elif isinstance(node, ast.Import):
                self.imports.update({a.asname or a.name.split(".")[0]: a.name if a.asname else a.name.split(".")[0] for a in node.names})


class _Program:
    """Every function of the repo, indexed once by the name a call can reach it under."""

    def __init__(self, trees: Iterable[tuple[str, ast.Module]]) -> None:
        self.functions: list[_Function] = []
        self.by_name: dict[str, _Function] = {}
        for path, tree in trees:
            module = _Module(path, tree)
            self._add(module, tree)
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.by_name[f"{module.name}.{node.name}"] = self._add(module, node)
                elif isinstance(node, ast.ClassDef):
                    for item in node.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            self.by_name[f"{module.name}.{node.name}.{item.name}"] = self._add(module, item, node.name)

    def _add(self, module: _Module, node: _FunctionNode | ast.Module, owner: str = "") -> _Function:
        function = _Function(module, node, owner)
        self.functions.append(function)
        if not isinstance(node, ast.Module):
            for child in _own_nodes(node.body):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    function.nested[child.name] = self._add(module, child, owner)
        return function

    def _full_name(self, function: _Function, node: ast.expr) -> str:
        """The dotted name with its first part replaced by what the module imported under it."""
        first, dot, rest = _dotted(node).partition(".")
        return function.module.imports.get(first, first) + dot + rest

    def called(self, function: _Function, node: ast.expr) -> _Function | None:
        """The function a call reaches: a nested one, else one of this module, else an imported one; None when it cannot tell."""
        name = _dotted(node)
        first, _, rest = name.partition(".")
        if name in function.nested:
            return function.nested[name]
        if first in ("self", "cls") and function.owner:
            return self.by_name.get(f"{function.module.name}.{function.owner}.{rest}")
        if not name or first in function.names:
            return None
        full = self._full_name(function, node)
        # `src/pkg/mod.py` is imported as `pkg.mod` where `src` is the folder of the packages.
        return self.by_name.get(f"{function.module.name}.{name}") or self.by_name.get(full) or self.by_name.get(f"src.{full}")

    def handed_over(self, function: _Function, call: ast.Call) -> tuple[_Function, dict[str, ast.expr]] | None:
        """The function a call runs, itself or on a thread or an executor, and the argument each parameter gets."""
        args, named = list(call.args), {k.arg: k.value for k in call.keywords if k.arg}
        runner: ast.expr | None = call.func
        last = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
        if self.called(function, call.func) is None and last in ("Thread", "Process"):
            runner, listed, pairs = named.get("target"), named.get("args"), named.get("kwargs")
            args = list(listed.elts) if isinstance(listed, (ast.Tuple, ast.List)) else []
            named = {str(k.value): v for k, v in zip(pairs.keys, pairs.values) if isinstance(k, ast.Constant)} if isinstance(pairs, ast.Dict) else {}
        elif self.called(function, call.func) is None and last in ("submit", "to_thread", "run_in_executor"):
            skip = 1 if last == "run_in_executor" else 0
            runner, args = (args[skip], args[skip + 1:]) if len(args) > skip else (None, [])
        target = self.called(function, runner) if runner is not None else None
        if target is None:
            return None
        parameters = target.parameters[1:] if target.parameters[:1] in (["self"], ["cls"]) else target.parameters
        plain = next((i for i, a in enumerate(args) if isinstance(a, ast.Starred)), len(args))
        return target, {**dict(zip(parameters, args[:plain])), **{k: v for k, v in named.items() if k in target.parameters}}

    # ------------------------------------------------------------- one value

    def origins(self, function: _Function, node: ast.expr | None) -> Origins:
        """Where the value of an expression came from."""
        def of(*nodes: ast.expr) -> Origins:
            return _NONE.union(*(self.origins(function, n) for n in nodes))

        if isinstance(node, ast.Name):
            return function.values.get(node.id, _NONE)
        if isinstance(node, ast.Subscript):
            return self._entry(function, node.value, node.slice)
        if isinstance(node, ast.Attribute):
            chain = _dotted(node).split(".")
            root = chain[1] if chain[0] == "self" and len(chain) > 2 else chain[0]
            if _PATH_NAME.match(node.attr):
                own = frozenset({Origin(SETTING)}) if len(chain) > 1 and _SETTINGS.match(root) else _NONE
                return own | self._held(function, node.value)
            return of(node.value) if node.attr == "parent" and node.attr not in _SAFE_PARTS else _NONE
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            return of(node.left, node.right)
        if isinstance(node, ast.JoinedStr):
            return of(*(part.value for part in node.values if isinstance(part, ast.FormattedValue)))
        if isinstance(node, ast.BoolOp):
            return of(*node.values)
        if isinstance(node, ast.IfExp):
            return of(node.body, node.orelse)
        if isinstance(node, (ast.NamedExpr, ast.Await)):
            return of(node.value)
        return self._call_origins(function, node) if isinstance(node, ast.Call) else _NONE

    def _entry(self, function: _Function, holder: ast.expr, key: ast.expr) -> Origins:
        """`holder[key]`: a setting by its name, and what the holder carries where the key says path."""
        own = frozenset({Origin(SETTING)}) if _is_setting(holder, key) else _NONE
        return own | self._held(function, holder) if _path_key(key) else _NONE

    def _held(self, function: _Function, holder: ast.expr) -> Origins:
        """What the object at the start of `a.b["c"]` carries: a loader's settings, or a config object a path was put in."""
        while isinstance(holder, (ast.Attribute, ast.Subscript)):
            holder = holder.value
        return self.origins(function, holder)

    def _call_origins(self, function: _Function, node: ast.Call) -> Origins:
        method = isinstance(node.func, ast.Attribute)
        last = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if last in _SAFE_CALLS:
            return _NONE
        if last in _FIELDS:
            return frozenset({Origin(FIELD)})
        if _LOADER.match(last):
            return frozenset({Origin(SETTING, crossed=True)})
        if isinstance(node.func, ast.Attribute) and last == "get" and node.args:
            return self._entry(function, node.func.value, node.args[0])
        if (handed := self.handed_over(function, node)) is not None:
            target, given = handed
            if self.called(function, node.func) is not target:
                return _NONE  # a thread or a future, not what the function returns
            through = (self.origins(function, given[o.name]) for o in target.gives if o.kind == PARAMETER and o.name in given)
            return frozenset(o._replace(crossed=True) if o.kind != PARAMETER else o
                             for o in _NONE.union(*through, (o for o in target.gives if o.kind != PARAMETER)))
        if last in _CARRIES:
            values = [node.func.value, *node.args] if method and isinstance(node.func, ast.Attribute) else node.args
            return _NONE.union(*(self.origins(function, value) for value in values))
        return _NONE

    # ------------------------------------------------------------ the program

    def _settle(self, function: _Function) -> None:
        """Every variable's origins, until no assignment adds one."""
        function.values = {p: frozenset({Origin(PARAMETER, name=p)}) for p in function.parameters}
        changed = True
        while changed:
            changed = False
            for name, value in (*function.assigned, *function.stored):
                known = function.values.get(name, _NONE)
                if not (found := self.origins(function, value)) <= known:
                    function.values[name] = known | found
                    changed = True

    def _work(self, start: Iterable[_Function], step: str) -> None:
        """Run a step on each function, and again on those it names, until none is left."""
        queue = deque(start)
        waiting = set(queue)
        while queue:
            function = queue.popleft()
            waiting.discard(function)
            for other in getattr(self, step)(function):
                if other not in waiting:
                    waiting.add(other)
                    queue.append(other)

    def _returns(self, function: _Function) -> Iterable[_Function]:
        """What the function returns; its callers are read again when that grew."""
        self._settle(function)
        gives = _NONE.union(*(self.origins(function, value) for value in function.returned))
        if gives <= function.gives:
            return ()
        function.gives |= gives
        return self.callers[function]

    def _passes_on(self, function: _Function) -> Iterable[_Function]:
        """The sources a function's calls hand to other functions; those that got a new one."""
        grown = []
        for target, parameter, origins in self.edges[function]:
            new = self.sources(function, origins) - target.receives[parameter]
            if new:
                target.receives[parameter] |= new
                grown.append(target)
        return grown

    @staticmethod
    def sources(function: _Function, origins: Origins, crossed_only: bool = False) -> set[str]:
        """The fields and settings behind a value, with its parameters replaced by what callers hand over."""
        found = {o.kind for o in origins if o.kind != PARAMETER and (o.crossed or not crossed_only)}
        return found.union(*(function.receives[o.name] for o in origins if o.kind == PARAMETER))

    def hits(self) -> set[tuple[str, int]]:
        """(file, line) of every file operation a followed path reaches."""
        self.callers: dict[_Function, set[_Function]] = defaultdict(set)
        for function in self.functions:
            for call in function.calls:
                if (handed := self.handed_over(function, call)) is not None:
                    self.callers[handed[0]].add(function)
        self._work(self.functions, "_returns")
        self.edges: dict[_Function, list[tuple[_Function, str, Origins]]] = defaultdict(list)
        for function in self.functions:
            for call in function.calls:
                if (handed := self.handed_over(function, call)) is not None:
                    self.edges[function] += [(handed[0], name, found) for name, value in handed[1].items()
                                             if (found := self.origins(function, value))]
        self._work(self.functions, "_passes_on")
        return {(function.module.path, call.lineno) for function in self.functions for call in function.calls
                for does, value in self._operations(function, call)
                if any(does in _COUNTS[s] for s in self.sources(function, self.origins(function, value), crossed_only=True))}

    def _operations(self, function: _Function, call: ast.Call) -> list[tuple[str, ast.expr]]:
        """What a call does to which path."""
        if self.called(function, call.func) is not None:
            return []
        name, args = self._full_name(function, call.func), call.args
        if name in ("open", "io.open"):
            return [(_opened(call, 1), args[0])] if args else []
        if name in _FUNCTIONS:
            does, which = _FUNCTIONS[name]
            return [(does, value) for value in args[which]]
        if not isinstance(call.func, ast.Attribute):
            return []
        path, method = call.func.value, call.func.attr
        if method in _METHODS:
            return [(_METHODS[method], path)]
        if method == "open":
            return [(_opened(call, 0), path)]
        # One argument: `str.replace` takes two.
        return [(CHANGE, path), (CHANGE, args[0])] if method in ("rename", "replace") and len(args) == 1 else []


def _opened(call: ast.Call, position: int) -> str:
    """`change` when the mode writes; no mode, or one built at run time, reads."""
    mode = next((k.value for k in call.keywords if k.arg == "mode"), call.args[position] if len(call.args) > position else None)
    writes = isinstance(mode, ast.Constant) and isinstance(mode.value, str) and set(mode.value) & set("wax+")
    return CHANGE if writes else READ


def scan(root: Path, files: Iterable[str], col: Collector) -> None:
    """Report every line where a followed path is used. A file that does not parse is not read."""
    trees: list[tuple[str, ast.Module]] = []
    for rel in sorted(files):
        if not rel.endswith(".py") or not (root / rel).is_file():
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # an odd escape in somebody's string is not this rule's business
                trees.append((rel, ast.parse((root / rel).read_text(encoding="utf-8-sig"))))
        except (OSError, SyntaxError, ValueError):
            col.not_read(rel)
    for rel, row in sorted(_Program(trees).hits()):
        col.code(TOOL, RULE, rel, row, RULES[RULE], _MESSAGE, category=CATEGORY)
