"""The shared design tokens: the stylesheets match their source, read well, and match the components."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from scripts.tools import tokens_gen as gen

_VENDORED = Path(__file__).resolve().parents[3] / "app/webapp/static/_vendored"
_COMMENT = re.compile(r"/\*.*?\*/", re.S)


@pytest.fixture
def source() -> dict[str, Any]:
    doc: dict[str, Any] = json.loads(gen.SOURCE.read_text(encoding="utf-8"))
    return copy.deepcopy(doc)


def _rules(css: str) -> str:
    return _COMMENT.sub("", css)


def test_the_stylesheets_are_what_the_source_builds() -> None:
    tokens = gen.load()
    hint = "run scripts/tools/tokens_gen.py"
    assert gen.STYLESHEET.read_text(encoding="utf-8") == gen.render(tokens), hint
    assert gen.WIDE_STYLESHEET.read_text(encoding="utf-8") == gen.render_wide(tokens), hint


def test_every_state_text_reads_on_its_fill_in_both_themes() -> None:
    tokens = gen.load()
    assert gen.problems(tokens) == []
    checked = {(theme, fill) for theme, _, fill, _, _ in gen.ratios(tokens)}
    assert {(t, f"state.{s}") for t in gen.THEMES for s in ("hover", "pressed", "selected")} <= checked


def test_a_faint_text_is_refused(source: dict[str, Any]) -> None:
    """Plain muted text on the dark hover fill is 4.08:1, the case the hover text token exists for."""
    source["state"]["hover-muted"] = {
        "$value": "{color.muted}", "$extensions": {gen.EXTENSION: {"css": "--state-hover-muted"}}}
    assert any("dark: state.hover-muted on state.hover" in line for line in gen.problems(gen.Tokens(source)))


def test_a_mix_whose_stored_value_is_wrong_is_refused(source: dict[str, Any]) -> None:
    source["state"]["selected-muted"]["$value"]["hex"] = "#ffffff"
    assert any(line.startswith("state.selected-muted: $value") for line in gen.problems(gen.Tokens(source)))


def test_a_broken_reference_or_a_repeated_name_is_refused(source: dict[str, Any]) -> None:
    source["state"]["focus"]["$value"] = "{state.gone}"
    with pytest.raises(gen.SourceError, match=r"state\.gone"):
        gen.render(gen.Tokens(source))
    source["state"]["focus"]["$extensions"][gen.EXTENSION]["css"] = "--state-hover"
    with pytest.raises(gen.SourceError, match="already state.hover"):
        gen.Tokens(source)


def test_hover_is_the_owner_approved_grey_and_open_is_the_accent_tint() -> None:
    css = _rules(gen.STYLESHEET.read_text(encoding="utf-8"))
    assert re.findall(r"--state-hover: ([^;]+);", css) == ["#eaeef2", "#21262d"]
    assert re.findall(r"--state-selected: ([^;]+);", css) == ["var(--accent-soft)"]


def test_the_scrollbar_component_draws_with_the_same_values() -> None:
    component = (_VENDORED / "shell/scrollbar/scrollbar.css").read_text(encoding="utf-8").replace(", GrayText", "")
    names = r"(--scrollbar-thumb[\w-]*): ([^;]+);"
    assert dict(re.findall(names, _rules(gen.STYLESHEET.read_text(encoding="utf-8")))) == dict(
        re.findall(names, _rules(component)))


def test_every_floating_layer_of_a_component_is_a_layer_token() -> None:
    """Below 10 a `z-index` only orders parts inside one component."""
    css = gen.STYLESHEET.read_text(encoding="utf-8")
    layers = {int(n) for n in re.findall(r"--layer-[\w-]+: (\d+);", css)}
    strays = [f"{path.name}: {n}" for path in _VENDORED.rglob("*.css")
              for n in re.findall(r"z-index:\s*(\d+)", _rules(path.read_text(encoding="utf-8")))
              if int(n) >= 10 and int(n) not in layers]
    assert strays == []
