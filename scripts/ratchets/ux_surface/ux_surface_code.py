"""The surfaces one HTML or JS file declares: its `data-surface` ids, and the surface roots with none.

HTML is read with `html.parser`, its inline scripts as JS; JS from the token
list the ratchet's tokenizer gives, markup in a string or template included.
The ratchet (`ux_surface_ratchet.py`) owns the scope, the exceptions, the map
and the exit codes. Stdlib-only; it loads this module as a sibling. The rules
and limits: docs/ratchets/web/ux-surface-ratchet.md.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

ATTR = "data-surface"
#: Roles that make an element a surface by its markup; screens and drill-ins are surfaces by declaration only.
SURFACE_ROLES = frozenset({"dialog", "alertdialog", "menu", "tabpanel"})


@dataclass
class Found:
    """One file's raw findings: (line, end line, rule, message) hits and the ids it declares.

    `tokenize` is the usage track ratchet's JS tokenizer and `is_id` the map's id form, handed in by the
    ratchet so this module loads no sibling of its own.
    """

    tokenize: Callable[[str, str, int], tuple[list[Any], dict[int, int]]]
    is_id: Callable[[str], bool]
    hits: list[tuple[int, int, str, str]] = field(default_factory=list)
    sites: list[tuple[str, int, int]] = field(default_factory=list)  # (id, line, end line)

    def hit(self, line: int, rule: str, message: str, end: int | None = None) -> None:
        self.hits.append((line, end if end is not None else line, rule, message))

    def declare(self, value: str, line: int, what: str, end: int | None = None) -> None:
        if self.is_id(value):
            self.sites.append((value, line, end if end is not None else line))
        else:
            self.hit(line, "invalid-surface-id", f"{what} {value!r} is not a constant surface id", end)


def is_surface_root(tag: str, attrs: dict[str, str]) -> bool:
    return tag == "dialog" or "popover" in attrs or attrs.get("role", "").strip().lower() in SURFACE_ROLES


class _Markup(HTMLParser):
    """`data-surface` ids and unmarked surface roots in one HTML document or fragment."""

    def __init__(self, found: Found, line_offset: int, path: str | None) -> None:
        super().__init__(convert_charrefs=True)
        self.found, self.line_base, self.path = found, line_offset, path
        self.script: list[str] | None = None  # chunks of an open inline JS script (documents only)
        self.script_line = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._start(tag, {k: v or "" for k, v in attrs})

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._start(tag, {k: v or "" for k, v in attrs})

    def _start(self, tag: str, attrs: dict[str, str]) -> None:
        line = self.getpos()[0] + self.line_base
        end = line + (self.get_starttag_text() or "").count("\n")
        if ATTR in attrs:
            self.found.declare(attrs[ATTR], line, f"<{tag} {ATTR}>", end)
            if attrs.get("aria-hidden", "").strip().lower() == "true":
                self.found.hit(line, "unmarked-surface", f"<{tag}> carries {ATTR}={attrs[ATTR]!r} but is "
                               'aria-hidden="true", where no walk sees the id', end)
        elif is_surface_root(tag, attrs):
            self.found.hit(line, "unmarked-surface", f"<{tag}> is a surface root with no {ATTR}", end)
        if tag == "script" and self.path is not None and "src" not in attrs \
                and attrs.get("type", "").strip().lower() in ("", "module", "text/javascript", "application/javascript"):
            self.script, self.script_line = [], end

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self.script is not None and self.path is not None:
            scan_js("".join(self.script), self.path, self.script_line, self.found)
            self.script = None

    def handle_data(self, data: str) -> None:
        if self.script is not None:
            self.script.append(data)


def scan_markup(text: str, found: Found, line_offset: int, path: str | None) -> None:
    parser = _Markup(found, line_offset, path)
    parser.feed(text)
    parser.close()


class _Js:
    """The JS forms over one token list: markup in strings, `dataset.surface`, `setAttribute`, `createElement`."""

    def __init__(self, toks: list[Any], closes: dict[int, int], found: Found) -> None:  # the tokenizer's `Tok`
        self.toks, self.closes, self.found = toks, closes, found
        self.consts = self._module_consts()

    def _at(self, i: int, kind: str, text: str | None = None) -> bool:
        if not 0 <= i < len(self.toks):
            return False
        return self.toks[i].kind == kind and (text is None or self.toks[i].text == text)

    def _literal(self, i: int) -> str | None:
        """The string value at `i` when it stands alone as the expression: a literal, or a module constant."""
        if not 0 <= i < len(self.toks):
            return None
        tok = self.toks[i]
        nxt = self.toks[i + 1] if i + 1 < len(self.toks) else None
        if nxt is not None and not (nxt.kind == "punct" and nxt.text in ";,)}]") and nxt.line == tok.line:
            return None  # `'a' + x`, `x.y`, a call: computed
        if tok.kind == "str" or (tok.kind == "tpl" and not tok.holes):
            return str(tok.text)
        if tok.kind == "name":
            return self.consts.get(tok.text)
        return None

    def _module_consts(self) -> dict[str, str]:
        """`const NAME = '<id>'` at module level."""
        out = {}
        for i, tok in enumerate(self.toks):
            if (tok.kind == "name" and tok.text == "const" and tok.block == -1 and self._at(i + 1, "name")
                    and self._at(i + 2, "punct", "=") and i + 3 < len(self.toks)):
                value = self.toks[i + 3]
                after = self.toks[i + 4] if i + 4 < len(self.toks) else None
                closed = after is None or after.line > value.line or (after.kind == "punct" and after.text in ";,")
                if closed and (value.kind == "str" or (value.kind == "tpl" and not value.holes)):
                    out[self.toks[i + 1].text] = value.text
        return out

    def _value(self, at: int, value_at: int, what: str) -> None:
        value = self._literal(value_at)
        line = self.toks[at].line
        if value is None:
            self.found.hit(line, "invalid-surface-id", f"{what} is not a constant surface id")
        else:
            self.found.declare(value, line, what)

    def scan(self) -> None:
        for i, tok in enumerate(self.toks):
            if tok.kind in ("str", "tpl") and "<" in tok.text and re.search(r"<[A-Za-z]", tok.text):
                scan_markup(tok.text, self.found, tok.line - 1, None)
            elif tok.kind == "name" and (self._at(i - 1, "punct", ".") or self._at(i - 1, "op", "?.")):
                self._member(i, tok.text)

    def _member(self, i: int, name: str) -> None:
        if name == "dataset" and self._at(i + 1, "punct", ".") and self._at(i + 2, "name", "surface") \
                and self._at(i + 3, "punct", "="):
            self._value(i, i + 4, "`dataset.surface =` value")
        elif name == "setAttribute" and self._at(i + 1, "punct", "(") and self._at(i + 2, "str", ATTR) \
                and self._at(i + 3, "punct", ","):
            self._value(i, i + 4, f"`setAttribute('{ATTR}', ...)` value")
        elif name == "createElement" and self._at(i + 1, "punct", "(") and self._at(i + 2, "str") \
                and self._at(i + 3, "punct", ")"):
            self._created(i, self.toks[i + 2].text.lower())

    def _bound_name(self, dot: int) -> str | None:
        """`NAME = document.createElement(...)`: NAME, from the `.` before `createElement`."""
        start = dot - 1
        while self._at(start - 1, "punct", ".") and self._at(start - 2, "name"):
            start -= 2
        if self._at(start - 1, "punct", "=") and self._at(start - 2, "name"):
            return str(self.toks[start - 2].text)
        return None

    def _created(self, i: int, tag: str) -> None:
        name = self._bound_name(i - 1)
        attrs = self._attrs_set(name, i) if name else {}
        if ATTR not in attrs and is_surface_root(tag, attrs):
            self.found.hit(self.toks[i].line, "unmarked-surface",
                           f"createElement('{tag}') is a surface root and gets no {ATTR} in its block")

    def _attrs_set(self, name: str, start: int) -> dict[str, str]:
        """Attributes the code sets on `name` after `start`, in the same block (nested blocks included)."""
        block = self.toks[start].block
        end = self.closes.get(block, len(self.toks)) if block >= 0 else len(self.toks)
        attrs: dict[str, str] = {}
        for j in range(start + 1, end):
            if not (self._at(j, "name", name) and self._at(j + 1, "punct", ".") and self._at(j + 2, "name")):
                continue
            member = self.toks[j + 2].text
            if member == "dataset" and self._at(j + 4, "name", "surface") and self._at(j + 5, "punct", "="):
                attrs[ATTR] = ""
            elif member == "setAttribute" and self._at(j + 3, "punct", "(") and self._at(j + 4, "str"):
                attrs[self.toks[j + 4].text.lower()] = self._literal(j + 6) or ""
            elif member in ("role", "popover") and self._at(j + 3, "punct", "="):
                attrs[member] = self._literal(j + 4) or ""
        return attrs


def scan_js(text: str, path: str, line: int, found: Found) -> None:
    toks, closes = found.tokenize(text, path, line)
    _Js(toks, closes, found).scan()
