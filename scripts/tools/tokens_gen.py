"""Build the fleet's shared `tokens.css` and `tokens-p3.css` from its Design Tokens source, and check its contrast.

    python -m scripts.tools.tokens_gen            write both stylesheets
    python -m scripts.tools.tokens_gen --check    fail if one is stale (writes nothing)

The source is `design-source.json` beside the stylesheet, in the Design Tokens format
(2025.10). It has three tiers: `base` (the raw palette, never emitted), the
meaning tokens, and `component`. That format has no themes or colour mixes, so
each token's `$extensions["fleet.tokens"]` adds them:

  css      the custom property it becomes; required outside `base`
  dark     its value in the dark theme, when that differs
  mix      {of, with, percent}: emitted as `color-mix()`, so it follows an app's
           own colour; `$value` holds the light result for other tools
  p3       {light, dark}: the wide-gamut twin, written to `tokens-p3.css`
  exempt   the reason a mix is allowed a strength of its own (design lint)

Exit codes: 0 done, 1 stale stylesheet or a failed contrast pair, 2 invalid source.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

_log = logging.getLogger("tokens_gen")

TOKENS_DIR = Path(__file__).resolve().parents[2] / "app/webapp/static/_vendored/shell/tokens"
SOURCE = TOKENS_DIR / "design-source.json"
STYLESHEET = TOKENS_DIR / "tokens.css"
WIDE_STYLESHEET = TOKENS_DIR / "tokens-p3.css"
EXTENSION = "fleet.tokens"
THEMES = ("light", "dark")
AA_TEXT = 4.5

RGBA = tuple[float, float, float, float]

#: (text, fill): the text must hold AA on the fill, laid over the card and over the page.
CONTRAST_PAIRS = (
    ("color.ink", "color.card"),
    ("color.muted", "color.card"),
    ("color.ink", "state.hover"),
    ("state.hover-muted", "state.hover"),
    ("color.accent-text", "state.hover"),
    ("color.danger-text", "state.hover"),
    ("color.ink", "state.pressed"),
    ("state.pressed-muted", "state.pressed"),
    ("color.accent-text", "state.pressed"),
    ("color.danger-text", "state.pressed"),
    ("color.ink", "state.selected"),
    ("state.selected-text", "state.selected"),
    ("state.selected-muted", "state.selected"),
    ("color.accent-fg", "color.accent-fill"),
)

HEADER = """/* Fleet design tokens: every shared colour, size, state, motion and layer value.
 *
 * GENERATED from design-source.json by scripts/tools/tokens_gen.py. Do not edit.
 *
 * VENDORED VERBATIM from project-scaffolding. Link it before every other
 * stylesheet: an app's own `:root` value then wins, so linking it changes
 * nothing the app already defines.
 */
"""

#: A file of its own, so a page that must draw the same bytes on every screen leaves it out.
WIDE_HEADER = """/* Fleet design tokens, wide gamut: the same colours for a P3 screen.
 *
 * GENERATED from design-source.json by scripts/tools/tokens_gen.py. Do not edit.
 *
 * VENDORED VERBATIM from project-scaffolding. Optional: link it right after
 * tokens.css.
 */
"""


class SourceError(ValueError):
    """The token source is not usable; the message names the token."""


class Tokens:
    """The source file, flattened to `group.name` -> token."""

    def __init__(self, doc: dict[str, Any]) -> None:
        self.by_path = dict(_leaves(doc))
        names: dict[str, str] = {}
        for path in self.emitted():
            css = self.ext(path).get("css")
            if not css:
                raise SourceError(f"{path}: no css name in $extensions")
            if css in names:
                raise SourceError(f"{path}: {css} is already {names[css]}")
            names[css] = path

    def emitted(self) -> list[str]:
        """Every token that becomes a custom property: all but the base tier."""
        return [path for path in self.by_path if not path.startswith("base.")]

    def ext(self, path: str) -> dict[str, Any]:
        """The token's fleet extension, empty when it has none."""
        extension: dict[str, Any] = self.token(path).get("$extensions", {}).get(EXTENSION, {})
        return extension

    def token(self, path: str) -> dict[str, Any]:
        """The token at `path`; an unknown one is a broken reference."""
        if path not in self.by_path:
            raise SourceError(f"no token named {path}")
        return self.by_path[path]

    def value(self, path: str, theme: str) -> Any:
        """The token's raw value in one theme."""
        token = self.token(path)
        return self.ext(path).get("dark", token["$value"]) if theme == "dark" else token["$value"]

    def rgba(self, path: str, theme: str) -> RGBA:
        """The token's colour in one theme, with references and mixes worked out."""
        mix = self.ext(path).get("mix")
        if mix:
            of, share = self.rgba(mix["of"], theme), mix["percent"] / 100
            if mix["with"] == "transparent":
                return of[0], of[1], of[2], of[3] * share
            return _blend(of, self.rgba(mix["with"], theme), share)
        value = self.value(path, theme)
        return self.rgba(value[1:-1], theme) if isinstance(value, str) else _parse_color(value)


def _leaves(node: dict[str, Any], prefix: str = "", kind: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
    """Every token under `node`, with the `$type` its group hands down."""
    kind = node.get("$type", kind)
    if "$value" in node:
        yield prefix, {**node, "$type": kind}
        return
    for key, child in node.items():
        if not key.startswith("$"):
            yield from _leaves(child, f"{prefix}.{key}" if prefix else key, kind)


def _parse_color(value: dict[str, Any]) -> RGBA:
    code = value["hex"]
    red, green, blue = (int(code[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return red, green, blue, float(value.get("alpha", 1))


def _blend(top: RGBA, under: RGBA, share: float) -> RGBA:
    """`share` of `top` mixed into an opaque `under`."""
    red, green, blue = (a * share + b * (1 - share) for a, b in zip(top[:3], under[:3], strict=True))
    return red, green, blue, 1.0


def _number(value: float) -> str:
    return f"{value:g}"


def _measure(value: dict[str, Any]) -> str:
    amount = _number(value["value"])
    return "0" if amount == "0" and value["unit"] == "px" else amount + str(value["unit"])


def _shadow(value: Any) -> str:
    layers = value if isinstance(value, list) else [value]
    parts = []
    for layer in layers:
        lengths = [_measure(layer[key]) for key in ("offsetX", "offsetY", "blur", "spread")]
        if lengths[-1] == "0":
            lengths.pop()
        parts.append(" ".join([*lengths, _literal("color", layer["color"])]))
    return ", ".join(parts)


def _literal(kind: str, value: Any) -> str:
    """One value of a Design Tokens type, as CSS."""
    if kind == "color":
        red, green, blue, alpha = _parse_color(value)
        if alpha == 1:
            return str(value["hex"])
        return f"rgba({round(red * 255)}, {round(green * 255)}, {round(blue * 255)}, {_number(alpha)})"
    if kind in ("dimension", "duration"):
        return _measure(value)
    if kind == "number":
        return _number(value)
    if kind == "cubicBezier":
        return f"cubic-bezier({', '.join(_number(n) for n in value)})"
    if kind == "fontFamily":
        return ", ".join(f'"{name}"' if " " in name else name for name in value)
    if kind == "shadow":
        return _shadow(value)
    raise SourceError(f"no CSS form for the type {kind!r}")


def _is_reference(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("{") and value.endswith("}")


def _css(tokens: Tokens, kind: str, value: Any) -> str:
    """A value as CSS: a reference to an emitted token is a `var()`, one to the base tier its literal."""
    if not _is_reference(value):
        return _literal(kind, value)
    path = value[1:-1]
    if path.startswith("base."):
        return _literal(kind, tokens.token(path)["$value"])
    return f"var({_name(tokens, path)})"


def _name(tokens: Tokens, path: str) -> str:
    return str(tokens.ext(path)["css"])


def _declaration(tokens: Tokens, path: str, theme: str) -> str:
    token, ext = tokens.token(path), tokens.ext(path)
    if "mix" in ext:
        mix = ext["mix"]
        other = "transparent" if mix["with"] == "transparent" else f"var({_name(tokens, mix['with'])})"
        text = f"color-mix(in srgb, var({_name(tokens, mix['of'])}) {mix['percent']}%, {other})"
    elif token["$type"] == "border":
        value = token["$value"]
        text = f"{_measure(value['width'])} {value['style']} {_css(tokens, 'color', value['color'])}"
    else:
        text = _css(tokens, token["$type"], tokens.value(path, theme))
    reason = f" /* tint-mix-exempt: {ext['exempt']} */" if "exempt" in ext else ""
    return f"{ext['css']}: {text};{reason}"


def _block(selector: str, lines: list[str], indent: str = "") -> str:
    body = "\n".join(f"{indent}  {line}" for line in lines)
    return f"{indent}{selector} {{\n{body}\n{indent}}}"


def render(tokens: Tokens) -> str:
    """`tokens.css`.

    A token made of others is written once: `data-theme` sits on the root element, so its `var()` reads
    the theme's own value there.
    """
    emitted = tokens.emitted()
    dark = [path for path in emitted if "dark" in tokens.ext(path)]
    timed = [path for path in emitted if tokens.token(path)["$type"] == "duration"]

    parts = [
        HEADER.rstrip(),
        _block(":root", [_declaration(tokens, path, "light") for path in emitted]),
        _block('[data-theme="dark"]', [_declaration(tokens, path, "dark") for path in dark]),
        "/* A transition timed by a token ends at once for someone who asked for less motion. */\n"
        "@media (prefers-reduced-motion: reduce) {\n"
        + _block(":root", [f"{_name(tokens, path)}: 0.01ms;" for path in timed], "  ") + "\n}",
    ]
    return "\n\n".join(parts) + "\n"


def render_wide(tokens: Tokens) -> str:
    """`tokens-p3.css`."""
    wide = [path for path in tokens.emitted() if "p3" in tokens.ext(path)]
    blocks = [_block(selector, [f"{_name(tokens, path)}: {tokens.ext(path)['p3'][theme]};" for path in wide], "  ")
              for selector, theme in ((":root", "light"), ('[data-theme="dark"]', "dark"))]
    return WIDE_HEADER + "\n@media (color-gamut: p3) {\n" + "\n".join(blocks) + "\n}\n"


def _luminance(color: RGBA) -> float:
    red, green, blue = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in color[:3])
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: RGBA, second: RGBA) -> float:
    """The WCAG contrast ratio of two opaque colours."""
    low, high = sorted((_luminance(first), _luminance(second)))
    return (high + 0.05) / (low + 0.05)


def ratios(tokens: Tokens) -> Iterator[tuple[str, str, str, str, float]]:
    """(theme, text, fill, ground, ratio) for every checked pair."""
    for theme in THEMES:
        for text, fill in CONTRAST_PAIRS:
            for ground in ("color.card", "color.bg"):
                color = tokens.rgba(fill, theme)
                painted = _blend(color, tokens.rgba(ground, theme), color[3])
                yield theme, text, fill, ground, contrast(tokens.rgba(text, theme), painted)


def problems(tokens: Tokens) -> list[str]:
    """Every pair under AA, and every mix whose stored `$value` is not what the mix gives."""
    found = [f"{theme}: {text} on {fill} over {ground} is {ratio:.2f}:1, under {AA_TEXT}:1"
             for theme, text, fill, ground, ratio in ratios(tokens) if ratio < AA_TEXT]
    for path in tokens.emitted():
        if "mix" not in tokens.ext(path):
            continue
        want, stored = tokens.rgba(path, "light"), _parse_color(tokens.token(path)["$value"])
        if any(abs(a - b) > 1 / 255 for a, b in zip(want, stored, strict=True)):
            found.append(f"{path}: $value is not its mix; it should be about {tuple(round(v, 4) for v in want)}")
    return found


def load(source: Path = SOURCE) -> Tokens:
    """The token source, read and checked for names and references."""
    try:
        return Tokens(json.loads(source.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError) as exc:
        raise SourceError(f"{source}: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    """Write or check the stylesheet."""
    parser = argparse.ArgumentParser(description="Build the token stylesheets from design-source.json.")
    parser.add_argument("--check", action="store_true", help="fail if a stylesheet is stale, write nothing")
    args = parser.parse_args(argv)
    try:
        tokens = load()
        sheets = {STYLESHEET: render(tokens), WIDE_STYLESHEET: render_wide(tokens)}
        found = problems(tokens)
    except (SourceError, KeyError, TypeError) as exc:
        _log.error("❌ invalid token source: %s", exc)
        return 2
    for path, css in sheets.items():
        if not args.check:
            path.write_text(css, encoding="utf-8", newline="\n")
            _log.info("✅ wrote %s", path.name)
        elif not path.is_file() or path.read_text(encoding="utf-8") != css:
            found.append(f"{path.name} is stale: run python -m scripts.tools.tokens_gen")
    for line in found:
        _log.error("❌ %s", line)
    return 1 if found else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sys.exit(main())
