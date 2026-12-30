"""The Streamlit profile of the design lint ratchet: what a Streamlit app writes around its theme.

A Streamlit app takes its look from `[theme]` in `.streamlit/config.toml`. This module finds what an app
writes beside it, in the style sheets, HTML files and Python strings of the folders the app names:

  * `streamlit-color: <file>` -- a colour literal in CSS, a `style` attribute or a colour attribute.
  * `streamlit-font: <file>` -- a font family named there, or a style sheet of a font host.
  * `streamlit-theme` -- no `.streamlit/config.toml` of the repo has a `[theme]` table.
  * `streamlit-copy: <file>` -- a function of a shared Streamlit component defined in another module.

A Python string counts by its form, not by the call it reaches, so CSS kept in a constant or returned by
a helper is read like CSS written inside `st.markdown(..., unsafe_allow_html=True)`. A name or a dict entry
written into the string is followed to the literal it holds, in the file or in another file of the app.
Docstrings are not read. A colour passed to a widget or a chart is data, not CSS, and is not judged.

`<rule>-exempt: <reason>` in a comment on the line, or alone on the line above, exempts that line; around a
Python string it exempts the whole string. Without a reason it exempts nothing.

Vendor-verbatim (manifest key `design_lint_streamlit`), stdlib-only, no import of the ratchet that loads it.
Mechanism and limits: docs/ratchets/web/design-lint-ratchet.md in project-scaffolding.
"""

from __future__ import annotations

import ast
import re
import tomllib
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

COLOR, FONT, THEME, COPY = "streamlit-color", "streamlit-font", "streamlit-theme", "streamlit-copy"
SUFFIXES = (".css", ".html", ".py")
#: Folders inside an app that hold another publisher's files.
_NOT_THE_APPS = frozenset({"_vendored", "node_modules", ".venv"})
#: The module of each shared Streamlit component, and the functions it gives an app.
SHARED: dict[str, tuple[str, ...]] = {"log_panel.py": ("stream_to_streamlit", "render_log_panel")}

#: The colours CSS knows by word.
NAMED_COLORS = frozenset("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood
cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray
darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen
darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue
firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew
hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray
lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid
mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen
paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue
saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen
steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen
""".split())
_HEX = re.compile(r"(?<![\w&-])#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\w-])", re.I)
_COLOR_CALL = re.compile(r"(?<![\w-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(([^()]*)\)", re.I)
_WORD = re.compile(r"(?<![\w#.-])[a-z]+(?![\w(-])", re.I)
_NUMBER = re.compile(r"(?<![\w.])-?(?:\d+\.?\d*|\.\d+)")
#: Properties whose value may name a colour by word.
_TAKES_COLOR = re.compile(r"(?:.*-)?color|background|border(?:-[a-z]+)*|outline|fill|stroke|(?:box|text)-shadow", re.I)
_DECLARATION = re.compile(r"(?<![\w-])([a-z-][\w-]*)[\"']?\s*:\s*([^;{}]+)", re.I)
_BLOCK = re.compile(r"\{([^{}]*)\}")
_STYLE_ATTR = re.compile(r"(?<![\w-])style\s*=\s*\\?([\"'])(.*?)(?:\1|\Z)", re.I | re.S)
_COLOR_ATTR = re.compile(r"(?<![\w-])(?:color|bgcolor|fill|stroke|stop-color)\s*=\s*\\?[\"']([^\"']*)", re.I)
_FACE_ATTR = re.compile(r"<font\b[^>]*?\bface\s*=\s*\\?[\"']([^\"']+)", re.I)
#: A string that is only declarations (`color: #fff; margin: 0`), made to be put in a `style`.
_FRAGMENT = re.compile(r"\s*[a-z-][\w-]*\s*:[^;{}<>]+(?:;\s*[a-z-][\w-]*\s*:[^;{}<>]+)*;?\s*\Z", re.I)
#: One declaration with no `;`: held to a CSS-like value, so a sentence (`Colour: late, see <hex>`) is not one.
_LONE = re.compile(r"\s*[a-z-]+\s*:\s*(?:[\w.%-]+\s+){0,2}(?:#[0-9a-fA-F]+|[a-z]+\([^()]*\))\s*\Z")
_FONT_HOST = re.compile(r"fonts\.(?:googleapis|bunny)\.(?:com|net)|use\.typekit\.net", re.I)
_FONT_SHORTHAND = re.compile(r"(?<![\w.])(?:\d*\.)?\d+(?:[a-z]+|%)(?:\s*/\s*[\w.%]+)?\s+(.+)", re.I | re.S)
_COMMENT = re.compile(r"/\*.*?\*/|<!--.*?-->", re.S)
_URL = re.compile(r"url\([^)]*\)", re.I)
_IMPORTANT = re.compile(r"!\s*important", re.I)
_BARE_VAR = re.compile(r"var\(\s*--[\w-]+\s*\)", re.I)
_VAR_FALLBACK = re.compile(r"var\(\s*--[\w-]+\s*,(.*)\)", re.I | re.S)
_FONT_KEYWORDS = frozenset({"", "inherit", "initial", "unset", "revert", "revert-layer"})
_MARKER = re.compile(r"(streamlit-(?:color|font|copy))-exempt:\s*\w")
_MAX_FOLLOW = 6  # names that hold names; deeper chains, or a cycle, end as unknown text


class Unreadable(RuntimeError):
    """A file of the app could not be read or parsed, so what it holds is unknown."""


@dataclass(frozen=True)
class Hit:
    rule: str
    item: str
    line: int


# --------------------------------------------------------------------- css

def _blank(match: re.Match[str]) -> str:
    """The match as spaces of the same length, so every later position still names its line."""
    return re.sub(r"[^\n]", " ", match.group(0))


def _colors(prop: str, value: str) -> Iterator[str]:
    value = _URL.sub(_blank, value)
    yield from (m.group(0).lower() for m in _HEX.finditer(value))
    for call in _COLOR_CALL.finditer(value):
        if len(_NUMBER.findall(call.group(1))) >= 3:  # `rgb(var(--x))` and an unknown interpolation hold none
            yield re.sub(r"\s+", "", call.group(0)).lower()
    if _TAKES_COLOR.fullmatch(prop) and not prop.startswith("--"):
        yield from (w.group(0).lower() for w in _WORD.finditer(value) if w.group(0).lower() in NAMED_COLORS)


def _family(value: str) -> str | None:
    """The family a `font-family` value names itself, or None when it leaves the choice to the theme."""
    text = _BARE_VAR.sub("", _IMPORTANT.sub("", value))
    fallback = _VAR_FALLBACK.search(text)
    text = fallback.group(1) if fallback else text
    text = re.sub(r"\s+", " ", re.sub(r"[\"'\\]", "", text)).strip(" ,").lower()
    return None if text in _FONT_KEYWORDS else text


def _declared(text: str, start: int) -> Iterator[tuple[str, str, int]]:
    """(rule, item, position) of each literal in a run of declarations that begins at `start`."""
    for found in _DECLARATION.finditer(text):
        prop, value, at = found.group(1).lower(), found.group(2), start + found.start(2)
        if prop == "content":
            continue
        yield from ((COLOR, item, at) for item in _colors(prop, value))
        shorthand = _FONT_SHORTHAND.search(value) if prop == "font" else None
        if prop in ("font-family", "fontfamily") or shorthand:
            family = _family(shorthand.group(1) if shorthand else value)
            if family:
                yield FONT, family, at


def _literals(text: str) -> Iterator[tuple[str, str, int]]:
    text = _COMMENT.sub(_blank, text)
    yield from ((FONT, m.group(0).lower(), m.start()) for m in _FONT_HOST.finditer(text))
    for attr in _STYLE_ATTR.finditer(text):
        yield from _declared(attr.group(2), attr.start(2))
    text = _STYLE_ATTR.sub(_blank, text)
    for attr in _COLOR_ATTR.finditer(text):
        yield from ((COLOR, item, attr.start(1)) for item in _colors("color", attr.group(1)))
    for attr in _FACE_ATTR.finditer(text):
        family = _family(attr.group(1))
        if family:
            yield FONT, family, attr.start(1)
    while _BLOCK.search(text):  # innermost first, so the declarations around a nested rule are read too
        for block in _BLOCK.finditer(text):
            yield from _declared(block.group(1), block.start(1))
        text = _BLOCK.sub(_blank, text)
    if _FRAGMENT.match(text) and (";" in text or _LONE.match(text)):
        yield from _declared(text, 0)


def _exempt(lines: list[str], line: int, rule: str) -> bool:
    """A marker with a reason on `line` (1-based), or in a comment alone on the line above."""
    def marked(text: str) -> bool:
        return any(m.group(1) == rule for m in _MARKER.finditer(text))

    above = lines[line - 2].strip() if 2 <= line <= len(lines) + 1 else ""
    return (line <= len(lines) and marked(lines[line - 1])) or (
        above.startswith(("#", "/*", "<!--")) and marked(above))


def text_hits(text: str) -> list[Hit]:
    """The colour and font literals of a style sheet, an HTML file or one rendered string."""
    lines = text.split("\n")
    hits = [Hit(rule, item, text.count("\n", 0, at) + 1) for rule, item, at in _literals(text)]
    return [hit for hit in hits if not _exempt(lines, hit.line, hit.rule)]


# ------------------------------------------------------------------ python

@dataclass
class _Scope:
    """The values each name is given in one function or module."""

    names: dict[str, list[ast.expr]] = field(default_factory=lambda: defaultdict(list))


@dataclass
class _Module:
    path: str
    lines: list[str]
    tree: ast.Module
    scope: _Scope
    imported: dict[str, tuple[str, str]]  # local name -> (module's last name, name in it or "")


_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _own_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """The nodes under `node`, without going into a function defined there."""
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, _FUNCTIONS):
            yield from _own_nodes(child)


def _scope_of(node: ast.AST) -> _Scope:
    scope = _Scope()
    for child in _own_nodes(node):
        if isinstance(child, ast.Assign):
            for target in child.targets:
                if isinstance(target, ast.Name):
                    scope.names[target.id].append(child.value)
        elif isinstance(child, (ast.AnnAssign, ast.NamedExpr)) and isinstance(child.target, ast.Name) and child.value:
            scope.names[child.target.id].append(child.value)
    return scope


def _module(path: str, source: str) -> _Module:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        raise Unreadable(f"{path} does not parse: {exc}") from exc
    imported: dict[str, tuple[str, str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            home = (node.module or "").rpartition(".")[2]
            for alias in node.names:
                imported[alias.asname or alias.name] = (home, alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported[alias.asname or alias.name] = (alias.name.rpartition(".")[2], "")
    return _Module(path, source.splitlines(), tree, _scope_of(tree), imported)


class _Reader:
    """Renders the strings of one module, following names to the literals they hold."""

    def __init__(self, module: _Module, modules: dict[str, list[_Module]]) -> None:
        self._module, self._modules = module, modules

    def hits(self) -> list[Hit]:
        return self._under(self._module.tree, [self._module.scope])

    def _under(self, node: ast.AST, scopes: list[_Scope]) -> list[Hit]:
        found: list[Hit] = []
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Expr) and isinstance(child.value, ast.Constant):
                continue  # a docstring, or a string used as a comment
            if self._is_text(child):
                assert isinstance(child, ast.expr)
                found += self._string(child, node, scopes)
                inner = [n for n in ast.walk(child) if isinstance(n, (ast.FormattedValue, ast.Call))]
                for part in inner:  # a string nested in the interpolation, not in the text around it
                    if isinstance(part, ast.FormattedValue) and not self._is_simple(part.value):
                        found += self._under(part, scopes)
                continue
            found += self._under(child, [*scopes, _scope_of(child)] if isinstance(child, _FUNCTIONS) else scopes)
        return found

    @staticmethod
    def _is_simple(node: ast.expr) -> bool:
        """Read in place by `_render`, so walking it again would count its literals twice."""
        return isinstance(node, (ast.Constant, ast.Name, ast.Attribute, ast.Subscript, ast.IfExp))

    def _is_text(self, node: ast.AST) -> bool:
        if isinstance(node, ast.JoinedStr):
            return True
        if isinstance(node, ast.Constant):
            return isinstance(node.value, str)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
            return self._is_text(node.left) or self._is_text(node.right)
        return self._is_format(node)

    def _is_format(self, node: ast.AST) -> bool:
        return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format"
                and self._is_text(node.func.value))

    def _string(self, node: ast.expr, parent: ast.AST, scopes: list[_Scope]) -> list[Hit]:
        hits = text_hits(self._render(node, scopes, 0))
        start = min(node.lineno, parent.lineno) if isinstance(parent, (ast.stmt, ast.expr)) else node.lineno
        return [Hit(h.rule, h.item, node.lineno) for h in hits
                if not any(_exempt(self._module.lines, line, h.rule) for line in {node.lineno, start})]

    def _render(self, node: ast.expr | None, scopes: list[_Scope], depth: int) -> str:
        """The text of an expression; what cannot be known is a space, and alternatives are written side by side."""
        if node is None or depth > _MAX_FOLLOW:
            return " "
        if isinstance(node, ast.Constant):
            return str(node.value) if isinstance(node.value, (str, int, float)) else " "
        if isinstance(node, ast.JoinedStr):
            return "".join(self._render(part, scopes, depth) for part in node.values)
        if isinstance(node, ast.FormattedValue):
            return self._value(node.value, scopes, depth + 1)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return self._part(node.left, scopes, depth) + self._part(node.right, scopes, depth)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            given = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
            values = iter([self._value(part, scopes, depth + 1) for part in given])
            return re.sub(r"%s", lambda _: next(values, " "), self._render(node.left, scopes, depth))
        if self._is_format(node):
            assert isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            return self._formatted(self._render(node.func.value, scopes, depth), node, scopes, depth)
        return self._value(node, scopes, depth + 1)

    def _part(self, node: ast.expr, scopes: list[_Scope], depth: int) -> str:
        return self._render(node, scopes, depth) if self._is_text(node) else self._value(node, scopes, depth + 1)

    def _formatted(self, text: str, call: ast.Call, scopes: list[_Scope], depth: int) -> str:
        for keyword in call.keywords:
            if keyword.arg:
                text = text.replace("{" + keyword.arg + "}", self._value(keyword.value, scopes, depth + 1))
        for index, arg in enumerate(call.args):
            value = self._value(arg, scopes, depth + 1)
            text = text.replace("{" + str(index) + "}", value).replace("{}", value, 1)
        return text

    def _value(self, node: ast.expr, scopes: list[_Scope], depth: int) -> str:
        """What an interpolated expression can hold. A part that is CSS on its own is counted where it is written."""
        if depth > _MAX_FOLLOW:
            return " "
        held = [self._render(value, inner, depth) for value, inner in self._holds(node, scopes, depth)]
        return " ".join(text for text in dict.fromkeys(held) if not text_hits(text)) or " "

    def _holds(self, node: ast.expr, scopes: list[_Scope], depth: int) -> list[tuple[ast.expr, list[_Scope]]]:
        """The literal expressions `node` can stand for, each with the scopes its own names are read in."""
        if depth > _MAX_FOLLOW:
            return []
        if isinstance(node, (ast.Constant, ast.JoinedStr)):
            return [(node, scopes)]
        if isinstance(node, ast.IfExp):
            return self._holds(node.body, scopes, depth + 1) + self._holds(node.orelse, scopes, depth + 1)
        if isinstance(node, ast.BoolOp):
            return [held for value in node.values for held in self._holds(value, scopes, depth + 1)]
        if isinstance(node, ast.Name):
            return self._named(node.id, scopes, depth)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            return self._from_module(self._module.imported.get(node.value.id), node.attr, depth)
        key: ast.expr | None = None
        if isinstance(node, ast.Subscript):
            source, key, rest = node.value, node.slice, []
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args:
            source, key, rest = node.func.value, node.args[0], node.args[1:]
        else:
            return []
        found = [held for value in rest for held in self._holds(value, scopes, depth + 1)]
        for table, inner in self._tables(source, scopes, depth + 1):
            found += [held for name, value in zip(table.keys, table.values)
                      if not isinstance(key, ast.Constant) or not isinstance(name, ast.Constant) or name.value == key.value
                      for held in self._holds(value, inner, depth + 1)]
        return found

    def _tables(self, node: ast.expr, scopes: list[_Scope], depth: int) -> list[tuple[ast.Dict, list[_Scope]]]:
        if isinstance(node, ast.Dict):
            return [(node, scopes)]
        return [(value, inner) for value, inner in self._sources(node, scopes) if isinstance(value, ast.Dict)]

    def _sources(self, node: ast.expr, scopes: list[_Scope]) -> list[tuple[ast.expr, list[_Scope]]]:
        """The expressions assigned to a name, here or in the module of the app it is imported from."""
        if isinstance(node, ast.Name):
            for index in range(len(scopes) - 1, -1, -1):
                if node.id in scopes[index].names:
                    return [(value, scopes[:index + 1]) for value in scopes[index].names[node.id]]
            home, name = self._module.imported.get(node.id, ("", ""))
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            alias = self._module.imported.get(node.value.id)
            home, name = (alias[1] or alias[0], node.attr) if alias else ("", "")
        else:
            return []
        return [(value, [module.scope]) for module in self._modules.get(home, []) if name
                for value in module.scope.names.get(name, [])]

    def _named(self, name: str, scopes: list[_Scope], depth: int) -> list[tuple[ast.expr, list[_Scope]]]:
        return [held for value, inner in self._sources(ast.Name(name), scopes)
                for held in self._holds(value, inner, depth + 1)]

    def _from_module(self, alias: tuple[str, str] | None, name: str, depth: int) -> list[tuple[ast.expr, list[_Scope]]]:
        if alias is None:
            return []
        return [held for module in self._modules.get(alias[1] or alias[0], [])
                for value in module.scope.names.get(name, [])
                for held in self._holds(value, [module.scope], depth + 1)]


def _copies(module: _Module) -> list[Hit]:
    """Functions a shared component gives, defined outside that component's module."""
    own = PurePosixPath(module.path).name
    names = {name for home, given in SHARED.items() if home != own for name in given}
    return [Hit(COPY, node.name, node.lineno) for node in ast.walk(module.tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names
            and not _exempt(module.lines, node.lineno, COPY)]


# ---------------------------------------------------------------- the app

def under(path: str, target: str) -> bool:
    return path == target or path.startswith(f"{target}/")


def app_files(listed: list[str], targets: list[str]) -> list[str]:
    """The files of the Streamlit app among the repo's, without another publisher's copies."""
    return [path for path in listed if path.lower().endswith(SUFFIXES) and not path.lower().endswith(".min.css")
            and any(under(path, target) for target in targets)
            and _NOT_THE_APPS.isdisjoint(PurePosixPath(path).parts)]


def _read(root: Path, path: str) -> str:
    try:
        return (root / path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise Unreadable(f"cannot read {path}: {exc}") from exc


def has_theme(root: Path, listed: list[str]) -> bool:
    """True when a `.streamlit/config.toml` of the repo sets at least one theme value."""
    for path in listed:
        if PurePosixPath(path).parts[-2:] != (".streamlit", "config.toml") or not (root / path).is_file():
            continue
        try:
            theme = tomllib.loads(_read(root, path)).get("theme")
        except tomllib.TOMLDecodeError as exc:
            raise Unreadable(f"{path} is not valid TOML: {exc}") from exc
        if isinstance(theme, dict) and theme:
            return True
    return False


def findings(root: Path, listed: list[str], files: list[str]) -> list[tuple[str, Counter[str], str]]:
    """(key, items, detail) for each finding; `listed` is every file of the repo, `files` the app's own."""
    present = [path for path in files if (root / path).is_file()]  # tracked but deleted: nothing to judge
    modules = {path: _module(path, _read(root, path)) for path in present if path.lower().endswith(".py")}
    by_name: dict[str, list[_Module]] = defaultdict(list)
    for path, module in modules.items():
        by_name[PurePosixPath(path).stem].append(module)
    out: list[tuple[str, Counter[str], str]] = []
    if not has_theme(root, listed):
        out.append((THEME, Counter({"no theme table": 1}), "no .streamlit/config.toml here has a [theme] table"))
    for path in present:
        hits = (_Reader(modules[path], by_name).hits() + _copies(modules[path]) if path in modules
                else text_hits(_read(root, path)))
        for rule in (COLOR, FONT, COPY):
            mine = sorted((h for h in hits if h.rule == rule), key=lambda h: (h.line, h.item))
            if mine:
                out.append((f"{rule}: {path}", Counter(h.item for h in mine),
                            "; ".join(dict.fromkeys(f"{h.item} at line {h.line}" for h in mine))))
    return out
