"""The `button-padding` contract: a button's padding and minimum height come from the tokens."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.ratchets import design_lint_ratchet as dlr
from scripts.ratchets.web import design_lint_buttons as buttons
from scripts.ratchets.web import design_lint_rows as rows
from src.no_window import NO_WINDOW
from tests._git_repo import git, write

NO_PARTNERS: frozenset[str] = frozenset()


def problems(css: str, partners: frozenset[str] | None = NO_PARTNERS) -> list[str]:
    return [what for _, _, what in buttons.css_problems(css, partners)]


@pytest.mark.parametrize(("css", "says"), [
    (".save-btn { padding: 6px 10px; }", "raw px on a button, padding: 6px 10px on .save-btn"),
    (".bar > button { padding: 0 8px }", "raw px on a button"),
    (".btn-touch:hover { min-height: 44px; }", "raw px on a button, min-height"),
    ("button:not(.toggle) { padding-inline: calc(var(--gap) - 1px); }", "raw px on a button, padding-inline"),
    ("@media (max-width: 600px) { .delete-button { padding: .5px } }", "raw px on a button"),
    (".list .button-ghost { padding: 6px 10px; }", "shared button's padding overridden"),
    (".list .button-ghost { padding: var(--space-sm); }", "shared button's padding overridden"),
    (".a :is(.button-tint, .x) { padding-block: 0; }", "shared button's padding overridden"),
    (".button-tint { min-height: 44px; }", "raw px on a button, min-height"),
    (".list { --button-pad-inline: 4px; }", "button token set again"),
])
def test_a_raw_size_or_an_override_is_named(css: str, says: str) -> None:
    found = problems(css)
    assert len(found) == 1 and says in found[0], found


@pytest.mark.parametrize("css", [
    ".save-btn { padding: var(--button-pad-block, 8px) var(--button-pad-inline, 12px); min-height: var(--button-h); }",
    ".save-btn { padding: 0; min-height: 0px; }",
    ".button-ghost { color: var(--ink); scroll-padding: 4px; }",
    ".button-row, .btn-group { padding: 6px; }",  # holds buttons
    ".button-ghost::before { padding: 4px; }",  # the tap area, not the button
    ".button-ghost .label { padding: 4px; }",
    ".card:has(.button-ghost), .card:not(.button-tint) { padding: 4px; }",
])
def test_tokens_containers_and_other_elements_pass(css: str) -> None:
    assert problems(css) == []


def test_a_class_beside_a_shared_tier_in_markup_is_an_override_too() -> None:
    partners = buttons.partner_classes([
        '<button class="button-ghost check-go">Go</button>',
        "el.className = `button-tint ${tone} late`;",
        "// the button-ghost isn't a tint, so it doesn't fill\n",
    ])
    assert partners == {"check-go", "late"}
    assert len(problems(".check-go { padding: var(--gap); }", partners)) == 1
    assert problems(".other { padding: var(--gap); }", partners) == []


def test_the_publisher_is_judged_on_raw_px_only() -> None:
    assert problems(".button-ghost { padding: var(--button-pad-block, 8px); } :root { --button-h-lg: 48px; }", None) == []
    assert len(problems(".button-ghost { padding: 6px 10px; }", None)) == 1


def test_the_marker_exempts_a_rule_with_a_reason(tmp_path: Path) -> None:
    def found(css: str) -> str:
        (tmp_path / "a.css").write_text(css, encoding="utf-8")
        row = rows.contract_rows(tmp_path, ["a.css"], buttons.RULE, lambda text, _: buttons.css_problems(text, NO_PARTNERS))[0]
        return row["status"]

    rule = ".key-btn {\n  color: red;\n  padding: 6px;\n}\n"
    assert found(rule) == "OPT-IN"
    assert found(f"/* button-padding-exempt: a keyboard key */\n{rule}") == "PASS"
    assert found(f"/* row-box-exempt: another rule */\n{rule}") == "OPT-IN"
    assert found(f"/* button-padding-exempt: */\n{rule}") == "OPT-IN"


@pytest.mark.parametrize(("switch", "code"), [("", 0), ('switch_on = ["button-padding"]\n', 1)])
@pytest.mark.parametrize("added", [".new-btn { padding: 5px; }", ".list .button-ghost { padding: var(--gap); }"])
def test_a_new_finding_fails_the_stage_and_a_baselined_one_does_not(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
        added: str, switch: str, code: int) -> None:
    app = tmp_path / "app"
    app.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=app, check=True, creationflags=NO_WINDOW)
    write(app, ".fleet.toml", f"[design_lint_ratchet]\nenabled = true\n{switch}")
    old = ".old-btn { padding: 6px 10px; }\n"
    write(app, "static/app.css", old)
    write(app, "static/_vendored/controls/button/button.css", ".button-ghost { padding: 6px; }")  # judged at its publisher
    git(app, "add", "-A")
    monkeypatch.setattr(dlr, "ux_surface", lambda tools, root: "web-app")
    monkeypatch.setattr(dlr, "vendored_findings", lambda *_: ([], []))
    monkeypatch.setattr(dlr, "lint", lambda *_: json.loads('[{"id": "icon-set", "status": "PASS", "detail": "fine"}]'))
    tools = dlr.Tools(tmp_path, tmp_path)
    assert dlr.run(app, init=True, tools=tools) == 0
    assert dlr.run(app, tools=tools) == 0
    write(app, "static/app.css", f"{old}{added}\n")
    capsys.readouterr()
    assert dlr.run(app, tools=tools) == code
    assert ("not enabled here: button-padding" in capsys.readouterr().out) is (code == 0)
