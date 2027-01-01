"""The `button-padding` contract of the design lint ratchet: a button's size comes from the tokens.

The shared button (`controls/button` in project-scaffolding) takes its padding and height from
the `--button-*` tokens. This reads the CSS for the two ways an app drifts from them:

  * a raw px `padding` or `min-height` on a button: a `button` element, or a class with `btn` or
    `button` in its name. A px fallback inside `var()` passes, and so does `0`;
  * any `padding` on a shared tier (`.button-primary`, `.button-tint`, `.button-ghost`,
    `.button-surface`), or on a class the markup puts beside one, and a `--button-*` size token
    given another value. Only an app can do this, so the publisher is not asked.

It answers as an opt-in contract, so `[design_lint_ratchet] switch_on = ["button-padding"]`
decides whether it counts. A `button-padding-exempt: <reason>` comment works as the one of `row-box`.

Vendor-verbatim (manifest key `design_lint_buttons`), stdlib-only, no import of the ratchet that loads it.
Mechanism and limits: docs/ratchets/web/design-lint-ratchet.md in project-scaffolding.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

RULE = "button-padding"
_TIER = re.compile(r"(?<![\w-])button-(?:primary|tint|ghost|surface)(?![\w-])")
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_SIZE = re.compile(r"(?<![\w-])(padding(?:-[a-z-]+)?|min-height|--button-(?:h|pad)[\w-]*)\s*:\s*([^;}]+)")
_VAR = re.compile(r"var\((?:[^()]|\([^()]*\))*\)")
_RAW_PX = re.compile(r"(?<![\w.-])-?(?=[\d.]*[1-9])[\d.]+px", re.I)
#: What a selector asks about other elements or states: `:not(...)`, `:has(...)`, `[attr="a b"]`.
_ASIDE = re.compile(r":(?!is\(|where\()[\w-]+\([^()]*\)|\[[^\]]*\]")
_SUBJECT = re.compile(r"(?:[^\s>+~()]|\([^()]*\))+$")
_PSEUDO_ELEMENT = re.compile(r"::|:(?:before|after)\b")
#: `.icon-btn`, `.btn-touch` and `.delete-button` are buttons; `.button-row` and `.buttons` hold them.
_BUTTON = re.compile(r"(?<![\w.#-])button(?![\w-])"
                     r"|\.(?:[\w-]*-)?(?:btn|button)(?![a-z])(?!-(?:row|group|bar|list|wrap|stack)s?(?![\w-]))")
_QUOTED = re.compile(r"\"([^\"<>\n]*)\"|'([^'<>\n]*)'|`([^`<>\n]*)`")
_INSERTED = re.compile(r"\$\{[^{}]*\}")
_CLASS_NAME = re.compile(r"[a-z][\w-]*")


def partner_classes(texts: Iterable[str]) -> frozenset[str]:
    """The classes that stand beside a shared tier in a class list of the HTML and JavaScript in `texts`."""
    found: set[str] = set()
    for text in texts:
        for match in _QUOTED.finditer(text):
            names = set(_INSERTED.sub(" ", match.group(1) or match.group(2) or match.group(3) or "").split())
            if any(map(_TIER.fullmatch, names)) and all(map(_CLASS_NAME.fullmatch, names)):  # not a sentence
                found |= {name for name in names if not _TIER.fullmatch(name)}
    return frozenset(found)


def _subjects(selector: str) -> list[str]:
    """The element each selector of a list styles, without what it asks about others; pseudo-elements left out."""
    before = ""
    while before != selector:
        before, selector = selector, _ASIDE.sub("", selector)
    subjects = [match.group() for part in re.split(r",(?![^()]*\))", selector)
                if (match := _SUBJECT.search(part.strip()))]
    return [subject for subject in subjects if not _PSEUDO_ELEMENT.search(subject)]


def css_problems(text: str, partners: frozenset[str] | None) -> list[tuple[int, int, str]]:
    """(line, line of its rule, problem) per declaration; `partners` is None for the components' publisher."""
    found: list[tuple[int, int, str]] = []
    for rule in _RULE.finditer(text):
        selector = " ".join(rule.group(1).split())
        subjects = _subjects(selector)
        shared = partners is not None and any(
            _TIER.search(s) or partners & set(re.findall(r"\.([\w-]+)", s)) for s in subjects)
        button = shared or any(_BUTTON.search(s) for s in subjects)
        lead = len(rule.group(1)) - len(rule.group(1).lstrip())
        rule_line = text.count("\n", 0, rule.start() + lead) + 1
        for match in _SIZE.finditer(rule.group(2)):
            prop, value = match.group(1), " ".join(match.group(2).split())
            if prop.startswith("--"):
                problem = "button token set again" if partners is not None else ""
            elif shared and prop.startswith("padding"):
                problem = "shared button's padding overridden"
            else:
                problem = "raw px on a button" if button and _RAW_PX.search(_VAR.sub("", value)) else ""
            if problem:
                line = text.count("\n", 0, rule.start(2) + match.start()) + 1
                found.append((line, rule_line, f"{problem}, {prop}: {value} on {selector}"))
    return found
