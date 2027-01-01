"""The `hover-state` contract of the design lint ratchet: hover is the grey state token, and only with a mouse.

Hover is the `--state-hover` fill and nothing else, and an open or selected row is `--state-selected`
(the accent tint), also under the pointer. This reads the CSS for the ways an app drifts from that:

  * a `:hover` rule outside `@media (hover: hover) and (pointer: fine)`, which a tap leaves stuck;
  * a hover fill (`background`, or a custom property that ends in `fill` or `bg`) that is not
    `--state-hover`. A selected element may keep its tint and a pressed one takes `--state-pressed`;
  * an open or selected element filled with `--state-hover`.

It answers as an opt-in contract, so `[design_lint_ratchet] switch_on = ["hover-state"]` decides
whether it counts. A `hover-state-exempt: <reason>` comment works as the one of `row-box`.

Vendor-verbatim (manifest key `design_lint_states`), stdlib-only, no import of the ratchet that loads it.
Mechanism and limits: docs/ratchets/web/design-lint-ratchet.md in project-scaffolding.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

RULE = "hover-state"
_PIECE = re.compile(r"([^{};]*)([{};])")
#: Text in which `;`, `{` and `}` are not CSS syntax: a quoted string, an unquoted `url(...)`.
_OPAQUE = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'|url\([^)\"']*\)", re.I)
_FILL = re.compile(r"(background(?:-color)?|--[\w-]*(?:fill|bg))\s*:\s*(.+)", re.S)
#: A custom property set to a state token: judged where it is set, so a rule that only paints with it passes.
_ALIAS = re.compile(r"(--[\w-]*(?:fill|bg))\s*:\s*var\(\s*--state-")
_HEAD = re.compile(r"var\(\s*(--[\w-]+)")
_NO_FILL = re.compile(r"(?:0|none|transparent|inherit|unset|initial|revert)(?:\s*!important)?", re.I)
_HOVER = re.compile(r":hover(?![\w-])")
_HELD = re.compile(r":(?:active|focus(?:-visible|-within)?)(?![\w-])")
_SELECTED = re.compile(r"\.is-(?:open|selected)(?![\w-])|\[aria-(?:selected|pressed|checked)\s*=\s*[\"']?true"
                       r"|\[aria-current(?!\s*=\s*[\"']?false)")
_SCROLLBAR = re.compile(r"::-webkit-scrollbar")
_SELECTED_TOKENS = frozenset({"--state-selected", "--accent-soft"})


@dataclass
class _Block:
    """An open `{`: an at-rule (`selector` is its parent's) or a style rule."""

    selector: str
    line: int
    hover: bool  # only a device that can hover gets in
    mouse: bool  # only a device with a fine pointer gets in


def _split(text: str, at: Callable[[str], bool]) -> list[str]:
    """`text` cut at each character `at` accepts outside parentheses and brackets."""
    parts, depth, start = [], 0, 0
    for i, char in enumerate(text):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif depth == 0 and at(char):
            parts.append(text[start:i])
            start = i + 1
    return [part.strip() for part in [*parts, text[start:]] if part.strip()]


def _without(selector: str, *names: str) -> str:
    """`selector` without each `:name(...)`, whatever is nested in it."""
    for name in names:
        while (start := selector.find(f":{name}(")) >= 0:
            depth, end = 0, start
            for end in range(start, len(selector)):
                depth += {"(": 1, ")": -1}.get(selector[end], 0)
                if depth == 0 and selector[end] == ")":
                    break
            selector = selector[:start] + selector[end + 1:]
    return selector


def _nested(parent: str, selector: str) -> str:
    if not parent:
        return selector
    scope = f":is({parent})" if "," in parent else parent
    return selector.replace("&", scope) if "&" in selector else f"{scope} {selector}"


def _requires(prelude: str, feature: str) -> bool:
    """Whether every branch of an `@media` prelude asks for `feature`."""
    branches = _split(prelude[len("@media"):], lambda char: char == ",")
    return all(feature in re.sub(r"\s+", "", branch.lower()) and not branch.lower().startswith("not ")
               for branch in branches)


def _fill_problem(selector: str, value: str, aliases: frozenset[str]) -> str | None:
    """What is wrong with a fill of `value` on one selector of a list, or None."""
    subject = (_split(_without(selector, "not", "has"), lambda char: char in " >+~") or [""])[-1]
    selected = _SELECTED.search(subject) is not None
    hovered = _HOVER.search(_without(selector, "not")) is not None
    head = _HEAD.match(value)
    token = head.group(1) if head else ""
    if token in aliases:
        return None
    if selected and token == "--state-hover" and not _HELD.search(subject):
        return "open or selected element in the hover fill"
    if not hovered or _SCROLLBAR.search(selector) or _NO_FILL.fullmatch(value) or token == "--state-hover":
        return None
    if (selected and token in _SELECTED_TOKENS) or (_HELD.search(subject) and token == "--state-pressed"):
        return None
    return "hover fill is not --state-hover"


def css_problems(text: str) -> list[tuple[int, int, str]]:
    """(line, line of its rule, problem) for each hover or selected rule that leaves the state tokens."""
    text = _OPAQUE.sub(lambda match: re.sub(r"[;{}]", "_", match.group()), text)
    aliases = frozenset(_ALIAS.findall(text))
    found: list[tuple[int, int, str]] = []
    opened: list[_Block] = []
    for piece in _PIECE.finditer(text):
        raw, end = piece.groups()
        line = text.count("\n", 0, piece.start() + len(raw) - len(raw.lstrip())) + 1
        body = " ".join(raw.split())
        outer = opened[-1] if opened else _Block("", 0, False, False)
        if end == "{":
            if body.startswith("@"):
                media = body.lower().startswith("@media")
                opened.append(_Block(outer.selector, outer.line,
                                     outer.hover or (media and _requires(body, "(hover:hover)")),
                                     outer.mouse or (media and _requires(body, "(pointer:fine)"))))
                continue
            opened.append(_Block(_nested(outer.selector, body), line, outer.hover, outer.mouse))
            if _HOVER.search(_without(body, "not")) and not (outer.hover and outer.mouse):
                found.append((line, line, f"hover without a mouse-only media query on {body}"))
            continue
        fill = _FILL.fullmatch(body)
        if fill and outer.selector:
            problems = {_fill_problem(part, fill.group(2), aliases)
                        for part in _split(outer.selector, lambda char: char == ",")}
            found += [(line, outer.line, f"{problem}, {fill.group(1)}: {fill.group(2)} on {outer.selector}")
                      for problem in sorted(p for p in problems if p)]
        if end == "}" and opened:
            opened.pop()
    return found
