"""The `row-box` contract of the design lint ratchet: a field inside a row has no box.

A picker, number, text or date field that sits in a list, settings or sheet row is the
borderless row control of project-scaffolding (`controls/row-control`): the row is a
`row-control`, the field carries one of its classes, and the row's hairlines are the only
edges. This reads the HTML and the markup written inside JavaScript strings for a field in
a row drawn another way, and the CSS for a rule that boxes or rings the row control again.
It also holds a number row to its surface (`data-row-surface`): a pencil ends it on a
`settings` surface and is absent on an `edit` one.

It answers in the shape of `design_lint contracts`, as an opt-in contract, so
`[design_lint_ratchet] switch_on = ["row-box"]` decides whether it counts.

A comment `row-box-exempt: <reason>` on the line, or ending on the line above, exempts a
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
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_FIELD_SELECTOR = re.compile(r"\.(?:settings-row-select|settings-row-input|row-control-input)(?![\w-])")
_ROW_FOCUS = re.compile(r"\.(?:settings-row|row-control)(?![\w-])[^,]*:focus")
_BOX = re.compile(r"(?<![\w-])(border(?:-(?!radius|color|collapse|spacing)[\w-]+)?|box-shadow|background(?:-color)?|outline)"
                  r"\s*:\s*([^;}]+)")
_NO_BOX = re.compile(r"(?:0(?:px)?|none|transparent|inherit|unset|initial)(?:\s*!important)?", re.I)
_COMMENTS = {".css": re.compile(r"/\*.*?\*/", re.S), ".html": re.compile(r"<!--.*?-->", re.S)}


class Unreadable(RuntimeError):
    """A file the contract has to judge cannot be read."""


@dataclass
class _Open:
    """An element whose closing tag has not been met."""

    name: str
    classes: frozenset[str]
    surface: str
    start: int
    number: int | None = None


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


def _field_problem(name: str, attrs: dict[str, str], row: _Open) -> str | None:
    """What is wrong with one field in `row`, or None."""
    kind = attrs.get("type", "").lower()
    if name != "select" and (name != "input" or kind not in VALUE_TYPES):
        return None
    what = _describe(name, attrs)
    if CONTROL not in row.classes:
        return f"{what} in a row that is not a row-control"
    if not FIELD_CLASSES & set(attrs.get("class", "").split()):
        return f"{what} in a row-control without a row-control field class"
    if kind == "number":
        return f"{what} is type=number, not text with inputmode"
    return None


def _surface_problem(row: _Open, body: str) -> str | None:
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
    opened: list[_Open] = []

    def line(pos: int) -> int:
        return text.count("\n", 0, pos) + 1

    for match in _TAG.finditer(text):
        name = match.group(2).lower()
        if match.group(1):
            at = next((i for i in range(len(opened) - 1, -1, -1) if opened[i].name == name), None)
            if at is None:
                continue
            for element in opened[at:]:
                if element.number is not None:
                    problem = _surface_problem(element, text[element.start:match.start()])
                    if problem:
                        found.append((line(element.number), problem))
            del opened[at:]
            continue
        attrs = {k.lower(): a or b for k, a, b in _ATTR.findall(match.group(3))}
        surface = attrs.get("data-row-surface", "")
        if surface and "$" not in surface and surface not in SURFACES:
            found.append((line(match.start()), f"data-row-surface={surface} is not settings, edit or read"))
        row = next((e for e in reversed(opened) if e.classes & ROW_CLASSES), None)
        if row is not None:
            problem = _field_problem(name, attrs, row)
            if problem:
                found.append((line(match.start()), problem))
            elif "settings-row-input" in attrs.get("class", "").split():
                row.number = match.start()
        if name not in _VOID and not match.group(3).rstrip().endswith("/"):
            inherited = opened[-1].surface if opened else ""
            opened.append(_Open(name, frozenset(attrs.get("class", "").split()), surface or inherited, match.start()))
    return found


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
