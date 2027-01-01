"""The `hover-state` contract: hover is the grey state token, only with a mouse, and an open row is the selected tint."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.ratchets import design_lint_ratchet as dlr
from scripts.ratchets.web import design_lint_rows as rows
from scripts.ratchets.web import design_lint_states as states
from src.no_window import NO_WINDOW
from tests._git_repo import git, write

MOUSE = "@media (hover: hover) and (pointer: fine)"


def problems(css: str) -> list[str]:
    return [what for _, _, what in states.css_problems(css)]


@pytest.mark.parametrize("css", [
    ".row:hover { color: red; }",
    "@media (hover: hover) { .row:hover { color: red; } }",  # some phones answer this one
    "@media (hover: hover) and (pointer: fine), (min-width: 900px) { .row:hover { color: red; } }",
    "@media (min-width: 900px) { .row:hover, .row:focus-visible { color: red; } }",
    ".row { color: red; &:hover { color: blue; } }",
])
def test_a_hover_a_tap_can_leave_stuck_is_named(css: str) -> None:
    found = problems(css)
    assert len(found) == 1 and "hover without a mouse-only media query" in found[0], found


@pytest.mark.parametrize("css", [
    "@media (min-width: 900px) { @media (pointer:fine) and (hover:hover) { .row:hover { color: red; } } }",
    f"{MOUSE} {{ .row {{ &:hover {{ color: red; }} }} }}",
    ".row:not(:hover) .verb { color: red; }",
])
def test_a_mouse_only_hover_passes(css: str) -> None:
    assert problems(css) == []


@pytest.mark.parametrize("rule", [
    ".row:hover { background: var(--accent-soft); }",
    ".row:hover { background-color: #eee }",
    ".row:hover { --row-fill: var(--card-2); }",
    ".row:hover > .main { background: color-mix(in srgb, var(--muted) 10%, transparent); }",
    ".row:not(.is-selected):hover { background: var(--state-selected); }",
    ".list.is-open .row:hover { background: var(--accent-soft); }",  # the list is open, not the row
    ".row:hover { background: url(data:image/png;base64,AA==) }",
    ".row.is-open, .row:hover { background: var(--accent-soft); }",
])
def test_a_hover_fill_off_the_state_token_is_named(rule: str) -> None:
    found = problems(f"{MOUSE} {{ {rule} }}")
    assert len(found) == 1 and "hover fill is not --state-hover" in found[0], found


@pytest.mark.parametrize("rule", [
    ".row:hover { background: var(--state-hover, var(--card-2)); color: var(--ink); }",
    ".row:hover { background: none; } .b:hover { background-color: transparent !important; }",
    ".row:hover { --row-fill: var(--state-hover); background: var(--row-fill); }",
    ".row:hover { --row-fill: var(--state-hover); background: var(--row-fill); } .row:active { --row-fill: var(--state-pressed); }",
    ".row.is-selected:hover { background: var(--state-selected); }",
    '.row[aria-current="page"]:hover { background: var(--accent-soft); }',
    ".row:hover:active { background: var(--state-pressed); }",
    "::-webkit-scrollbar-thumb:hover { background: var(--scrollbar-thumb-hover); }",
])
def test_state_tokens_and_kept_tints_pass(rule: str) -> None:
    assert problems(f"{MOUSE} {{ {rule} }}") == []


@pytest.mark.parametrize(("rule", "hits"), [
    (".row.is-open { background: var(--state-hover); }", 1),
    (".row:is(.is-open, .is-selected) { background: var(--state-hover, var(--card-2)); }", 1),
    ('[role=option][aria-selected="true"] { --row-fill: var(--state-hover); }', 1),
    (".row.is-open { background: var(--state-selected, var(--accent-soft)); }", 0),
    (".row.is-open:focus-visible { background: var(--state-hover); }", 0),  # focus wins over the tint
    (".row:not(.is-open) { background: var(--state-hover); }", 0),
    ('[aria-selected="false"], [aria-current="false"] { background: var(--state-hover); }', 0),
])
def test_an_open_row_in_the_hover_grey_is_named(rule: str, hits: int) -> None:
    found = problems(rule)
    assert len(found) == hits and all("in the hover fill" in what for what in found), found


def test_lines_point_at_the_declaration_and_its_rule() -> None:
    css = f"{MOUSE} {{\n  .row:hover {{\n    color: red;\n    background: red;\n  }}\n}}\n"
    assert [(line, rule) for line, rule, _ in states.css_problems(css)] == [(4, 2)]


def test_the_marker_exempts_a_rule_with_a_reason(tmp_path: Path) -> None:
    def status(css: str) -> str:
        (tmp_path / "a.css").write_text(css, encoding="utf-8")
        return rows.contract_rows(tmp_path, ["a.css"], states.RULE, lambda text, _: states.css_problems(text))[0]["status"]

    rule = ".row:hover {\n  color: red;\n  background: red;\n}\n"
    assert status(rule) == "OPT-IN"
    assert status(f"/* hover-state-exempt: a map pin */\n{rule}") == "PASS"
    assert status(f"/* hover-state-exempt: */\n{rule}") == "OPT-IN"


@pytest.mark.parametrize(("switch", "code"), [("", 0), ('switch_on = ["hover-state"]\n', 1)])
def test_a_new_finding_fails_the_stage_and_a_baselined_one_does_not(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
        switch: str, code: int) -> None:
    app = tmp_path / "app"
    app.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=app, check=True, creationflags=NO_WINDOW)
    write(app, ".fleet.toml", f"[design_lint_ratchet]\nenabled = true\n{switch}")
    old = ".old:hover { background: var(--accent-soft); }\n"
    write(app, "static/app.css", old)
    git(app, "add", "-A")
    monkeypatch.setattr(dlr, "ux_surface", lambda tools, root: "web-app")
    monkeypatch.setattr(dlr, "vendored_findings", lambda *_: ([], []))
    monkeypatch.setattr(dlr, "lint", lambda *_: json.loads('[{"id": "icon-set", "status": "PASS", "detail": "fine"}]'))
    tools = dlr.Tools(tmp_path, tmp_path)
    assert dlr.run(app, init=True, tools=tools) == 0
    assert dlr.run(app, tools=tools) == 0
    write(app, "static/app.css", f"{old}{MOUSE} {{ .new:hover {{ background: var(--accent-soft); }} }}\n")
    capsys.readouterr()
    assert dlr.run(app, tools=tools) == code
    assert ("not enabled here: hover-state" in capsys.readouterr().out) is (code == 0)
