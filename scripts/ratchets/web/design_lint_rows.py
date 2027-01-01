"""The `row-box` contract of the design lint ratchet: a field inside a row has no box.

A picker, number, text or date field that sits in a list, settings or sheet row is the
borderless row control of project-scaffolding (`controls/row-control`): the row is a
`row-control`, the field carries one of its classes, and the row's hairlines are the only
edges. This reads the HTML and the markup written inside JavaScript strings for a field in
a row drawn another way, and the CSS for a rule that boxes or rings the row control again.
It also holds a number row to its surface (`data-row-surface`): a pencil ends it on a
`settings` surface and is absent on an `edit` one.

A second contract, `row-pencil`, holds the pencil and the editable group: a text row ends in a pencil
on a `settings` surface, an edit sheet has no pencil at all, and one group of a sheet never mixes
rows that take a value with fixed ones.

It answers in the shape of `design_lint contracts`, as opt-in contracts, so
`[design_lint_ratchet] switch_on` decides whether each counts.

A comment `<rule>-exempt: <reason>` on the line, or ending on the line above, exempts a
field, a declaration or, above a selector, the whole CSS rule.

Vendor-verbatim (manifest key `design_lint_rows`), stdlib-only, no import of the ratchet that loads it.
Mechanism and limits: docs/ratchets/web/design-lint-ratchet.md in project-scaffolding.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RULE = "row-box"
PENCIL_RULE = "row-pencil"
#: An element of one of these classes is a row. `row` is the modal sheet's label and value row.
ROW_CLASSES = frozenset({"settings-row", "row-control", "action-row", "row"})
CONTROL = "row-control"
#: The classes the row control draws without a box.
FIELD_CLASSES = frozenset({"settings-row-select", "settings-row-input", "row-control-input", "row-control-date"})
#: The `<input>` types that hold a typed or picked value. Search fields keep their capsule.
VALUE_TYPES = frozenset({"", "text", "number", "date", "time", "datetime-local", "month", "week", "email", "tel",
                         "url", "password"})
SURFACES = frozenset({"settings", "edit", "read"})
_VOID = frozenset({"area", "br", "col", "hr", "img", "input", "link", "meta", "source", "wbr"})

_TAG = re.compile(r"<(/?)([a-zA-Z][\w-]*)([^<>]*)>")
_ATTR = re.compile(r"""([\w-]+)\s*=\s*(?:\\?"([^"\\]*)\\?"|\\?'([^'\\]*)\\?')""")
_PENCIL = re.compile(r"""#i-pencil\b|\bicon\(\s*['"]pencil['"]""")
#: A pencil drawn as the row's trailing glyph: the class and the symbol on one element, or the icon call.
_END_PENCIL = re.compile(
    r"""<svg\b[^<>]*\bsettings-row-chevron\b[^<>]*>\s*<use\b[^<>]*#i-pencil\b"""
    r"""|\bicon\(\s*['"]pencil['"]\s*,\s*['"]settings-row-chevron""")
#: An element of one of these classes is a group of rows.
GROUP_CLASSES = frozenset({"row-control-group", "settings-group"})
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_FIELD_SELECTOR = re.compile(r"\.(?:settings-row-select|settings-row-input|row-control-input)(?![\w-])")
_ROW_FOCUS = re.compile(r"\.(?:settings-row|row-control)(?![\w-])[^,]*:focus")
_BOX = re.compile(r"(?<![\w-])(border(?:-(?!radius|color|collapse|spacing)[\w-]+)?|box-shadow|background(?:-color)?|outline)"
                  r"\s*:\s*([^;}]+)")
_NO_BOX = re.compile(r"(?:0(?:px)?|none|transparent|inherit|unset|initial)(?:\s*!important)?", re.I)
_COMMENTS = {".css": re.compile(r"/\*.*?\*/", re.S), ".html": re.compile(r"<!--.*?-->", re.S)}


class Unreadable(RuntimeError):
    """A file the contract has to judge cannot be read."""


@dataclass(eq=False)
class _Element:
    """One element of the markup: where it opens, and where it closes if it does."""

    name: str
    attrs: dict[str, str]
    surface: str
    parent: _Element | None
    start: int
    end: int | None = None

    @property
    def classes(self) -> frozenset[str]:
        return frozenset(self.attrs.get("class", "").split())

    def closest(self, classes: frozenset[str]) -> _Element | None:
        """This element or the nearest one around it that has one of `classes`."""
        element: _Element | None = self
        while element is not None and not element.classes & classes:
            element = element.parent
        return element


def _blank(match: re.Match[str]) -> str:
    return re.sub(r"[^\n]", " ", match.group())


def _exempt_lines(text: str, rule: str) -> tuple[set[int], list[int]]:
    """(lines a marker with a reason covers, lines of markers that give none)."""
    covered: set[int] = set()
    bare: list[int] = []
    for match in re.finditer(rf"{rule}-exempt:[ \t]*([^\s*\-<][^\n]*)?", text):
        line = text.count("\n", 0, match.start()) + 1
        if not match.group(1):
            bare.append(line)
            continue
        ends = [text.find(end, match.start()) for end in ("*/", "-->")]
        close = min((e for e in ends if e >= 0), default=match.end())
        covered |= {line, text.count("\n", 0, close) + 2}
    return covered, bare


def _describe(name: str, attrs: dict[str, str]) -> str:
    classes = ".".join(attrs.get("class", "").split())
    return name + (f".{classes}" if classes else "")


def _elements(text: str) -> list[_Element]:
    """Every element of the markup in `text`, in the order they open."""
    found: list[_Element] = []
    opened: list[_Element] = []
    for match in _TAG.finditer(text):
        name = match.group(2).lower()
        if match.group(1):
            at = next((i for i in range(len(opened) - 1, -1, -1) if opened[i].name == name), None)
            if at is not None:
                for element in opened[at:]:
                    element.end = match.start()
                del opened[at:]
            continue
        attrs = {k.lower(): a or b for k, a, b in _ATTR.findall(match.group(3))}
        parent = opened[-1] if opened else None
        surface = attrs.get("data-row-surface", "") or (parent.surface if parent else "")
        found.append(_Element(name, attrs, surface, parent, match.start()))
        if name not in _VOID and not match.group(3).rstrip().endswith("/"):
            opened.append(found[-1])
    return found


def _line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _field_problem(element: _Element, row: _Element) -> str | None:
    """What is wrong with one field in `row`, or None."""
    kind = element.attrs.get("type", "").lower()
    if element.name != "select" and (element.name != "input" or kind not in VALUE_TYPES):
        return None
    what = _describe(element.name, element.attrs)
    if CONTROL not in row.classes:
        return f"{what} in a row that is not a row-control"
    if not FIELD_CLASSES & element.classes:
        return f"{what} in a row-control without a row-control field class"
    if kind == "number":
        return f"{what} is type=number, not text with inputmode"
    return None


def _surface_problem(row: _Element, body: str) -> str | None:
    """What a finished number row has wrong for the surface it stands on, or None."""
    pencil = _PENCIL.search(body) is not None
    if row.surface == "settings" and not pencil:
        return "number row on a settings surface without its pencil"
    if row.surface == "edit" and pencil:
        return "number row on an edit surface with a pencil"
    return None


def markup_problems(text: str) -> list[tuple[int, str]]:
    """(line, problem) for each field of the markup in `text` that is boxed in its row."""
    found: list[tuple[int, str]] = []
    numbers: list[_Element] = []
    for element in _elements(text):
        surface = element.attrs.get("data-row-surface", "")
        if surface and "$" not in surface and surface not in SURFACES:
            found.append((_line(text, element.start), f"data-row-surface={surface} is not settings, edit or read"))
        row = element.parent.closest(ROW_CLASSES) if element.parent else None
        if row is None:
            continue
        problem = _field_problem(element, row)
        if problem:
            found.append((_line(text, element.start), problem))
        elif "settings-row-input" in element.classes and row not in numbers:
            numbers.append(row)
    for row in numbers:
        if row.end is not None:
            problem = _surface_problem(row, text[row.start:row.end])
            if problem:
                found.append((_line(text, row.start), problem))
    return sorted(found)


def _takes_a_value(element: _Element) -> bool:
    """True for a field a person can change: typed, picked or switched."""
    if element.attrs.get("role") == "switch":
        return True
    if element.name not in {"input", "select", "textarea"}:
        return False
    return element.attrs.get("type", "").lower() not in {"hidden", "button", "submit", "reset", "search"}


def _pencil_problem(row: _Element, content: list[_Element], body: str) -> str | None:
    """What a finished row has wrong about its pencil, or None."""
    pencil = _END_PENCIL.search(body) is not None
    # A number row's pencil on a sheet is `row-box`'s finding already.
    if row.surface == "edit" and pencil and not any("settings-row-input" in e.classes for e in content):
        return "a pencil in an edit sheet"
    if row.surface != "settings" or pencil or row.classes & {"row-control-add", "row-control-dated"}:
        return None
    if any("row-control-input" in e.classes and e.name == "input" for e in content):
        return "text row on a settings surface without its pencil"
    return None


def _is_fixed(row: _Element, content: list[_Element]) -> bool:
    """True for a row that only shows a value: nothing on it can be tapped or changed."""
    return (row.name not in {"label", "button", "a"}
            and any("settings-row-value" in e.classes for e in content)
            and not any(e.name in {"button", "a"} for e in content))


def pencil_problems(text: str) -> list[tuple[int, str]]:
    """(line, problem) for each row with the wrong pencil, and each mixed group of an edit sheet."""
    elements = _elements(text)
    inside: dict[_Element, list[_Element]] = {}
    for element in elements:
        outer = element.parent
        while outer is not None:
            inside.setdefault(outer, []).append(element)
            outer = outer.parent
    found: list[tuple[int, str]] = []
    editable: set[_Element] = set()
    fixed: dict[_Element, _Element] = {}
    for row in elements:
        if "settings-row" not in row.classes or row.end is None:
            continue
        content = inside.get(row, [])
        problem = _pencil_problem(row, content, text[row.start:row.end])
        if problem:
            found.append((_line(text, row.start), problem))
        group = row.parent.closest(GROUP_CLASSES) if row.parent else None
        if group is None or row.surface != "edit":
            continue
        if any(_takes_a_value(e) for e in content):
            editable.add(group)
        elif _is_fixed(row, content):
            fixed.setdefault(group, row)
    found += [(_line(text, row.start), "a fixed value in a group of editable rows")
              for group, row in fixed.items() if group in editable]
    return sorted(found)


def css_problems(text: str) -> list[tuple[int, int, str]]:
    """(line, line of its rule, problem) for each declaration that boxes or rings a row field again."""
    found: list[tuple[int, int, str]] = []
    for rule in _RULE.finditer(text):
        selector = " ".join(rule.group(1).split())
        field, focus = _FIELD_SELECTOR.search(selector), _ROW_FOCUS.search(selector)
        if not field and not focus:
            continue
        lead = len(rule.group(1)) - len(rule.group(1).lstrip())
        rule_line = text.count("\n", 0, rule.start() + lead) + 1
        for match in _BOX.finditer(rule.group(2)):
            prop, value = match.group(1), " ".join(match.group(2).split())
            if _NO_BOX.fullmatch(value) or (not field and prop != "outline"):
                continue
            line = text.count("\n", 0, rule.start(2) + match.start()) + 1
            found.append((line, rule_line, f"{prop} on {selector}"))
    return found


def _boxes(code: str, suffix: str) -> list[tuple[int, int, str]]:
    """The `row-box` problems of one file, each with its line and the line of the rule it stands in."""
    return css_problems(code) if suffix == ".css" else [(line, line, what) for line, what in markup_problems(code)]


def pencils(code: str, suffix: str) -> list[tuple[int, int, str]]:
    """The `row-pencil` problems of one file of markup; a style sheet has none."""
    return [] if suffix == ".css" else [(line, line, what) for line, what in pencil_problems(code)]


def read_ui(root: Path, name: str) -> str | None:
    """The text of `name`; None when it is tracked but deleted in the working tree."""
    path = root / name
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise Unreadable(f"cannot read {name}: {exc}") from exc


def contract_rows(root: Path, files: Iterable[str], rule: str = RULE,
                  find: Callable[[str, str], list[tuple[int, int, str]]] = _boxes) -> list[dict[str, Any]]:
    """The rows of `rule` for `files` (paths under `root`): one opt-in finding per file, else one pass.

    `find` gets a file's text without its comments, and its suffix, and returns (line, line of its
    rule, problem); a `<rule>-exempt: <reason>` comment on or above either line covers the problem.
    """
    rows: list[dict[str, Any]] = []
    judged = 0
    for name in sorted(files):
        text = read_ui(root, name)
        if text is None:
            continue
        judged += 1
        suffix = Path(name).suffix.lower()
        covered, bare = _exempt_lines(text, rule)
        comments = _COMMENTS.get(suffix)
        found = find(comments.sub(_blank, text) if comments else text, suffix)
        problems = sorted([(line, what) for line, rule_line, what in found if not {line, rule_line} & covered]
                          + [(line, f"a {rule}-exempt marker without a reason") for line in bare])
        if problems:
            rows.append({"id": rule, "status": "OPT-IN", "raised_status": "FAIL", "evidence": f"{name}:{problems[0][0]}",
                         "detail": "; ".join(f"{what} at {Path(name).name}:{line}" for line, what in problems)})
    return rows or [{"id": rule, "status": "PASS", "detail": f"{judged} file(s) read, no finding", "evidence": None}]
