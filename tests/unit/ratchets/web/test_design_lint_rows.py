"""The `row-box` contract: a field in a row is the borderless row control, in markup and in CSS."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.ratchets import design_lint_ratchet as dlr
from scripts.ratchets.web import design_lint_rows as rows
from src.no_window import NO_WINDOW
from tests._git_repo import git, write

GOOD_ROW = ('<label class="settings-row row-control"><span class="settings-row-label">Mode</span>'
            '<select class="settings-row-select"></select></label>')
BOXED = '<div class="row"><span>Mode</span><select class="select-native"></select></div>'


def number(surface: str, glyph: str) -> str:
    return (f'<div data-row-surface="{surface}"><label class="settings-row row-control">'
            f'<input class="settings-row-input" type="text" inputmode="numeric">{glyph}</label></div>')


PENCIL = '<svg><use href="#i-pencil"></use></svg>'


def problems(root: Path, name: str, text: str) -> list[str]:
    (root / name).write_text(text, encoding="utf-8")
    found = rows.contract_rows(root, [name])
    return [] if found[0]["status"] == "PASS" else found[0]["detail"].split("; ")


@pytest.mark.parametrize(("name", "text", "says"), [
    ("a.html", BOXED, "select.select-native in a row that is not a row-control"),
    ("a.js", f"card.innerHTML = `{BOXED}`;\n", "select.select-native in a row that is not a row-control"),
    ("a.html", '<label class="settings-row"><input type="date"></label>', "input in a row that is not a row-control"),
    ("a.html", '<li class="action-row"><p><select></select></p></li>', "select in a row that is not a row-control"),
    ("a.html", '<label class="settings-row row-control"><input class="input-native"></label>',
     "input.input-native in a row-control without a row-control field class"),
    ("a.html", '<label class="settings-row row-control"><input class="settings-row-input" type="number"></label>',
     "is type=number"),
    ("a.html", number("settings", ""), "number row on a settings surface without its pencil"),
    ("a.html", number("edit", PENCIL), "number row on an edit surface with a pencil"),
    ("a.html", number("form", PENCIL), "data-row-surface=form is not settings, edit or read"),
    ("a.css", ".mine .settings-row-select { border: 1px solid var(--line); }", "border on .mine .settings-row-select"),
    ("a.css", ".row-control-input {\n  box-shadow: inset 0 0 0 1px red;\n}", "box-shadow on .row-control-input"),
    ("a.css", ".settings-row-input { background: var(--input-bg) }", "background on .settings-row-input"),
    ("a.css", ".row-control:focus-visible { outline: 2px solid var(--accent); }", "outline on .row-control:focus-visible"),
])
def test_a_boxed_or_ringed_field_in_a_row_is_named(tmp_path: Path, name: str, text: str, says: str) -> None:
    found = problems(tmp_path, name, text)
    assert len(found) == 1 and says in found[0], found


@pytest.mark.parametrize(("name", "text"), [
    ("a.html", GOOD_ROW),
    ("a.html", GOOD_ROW + '<select class="select-native"></select>'),  # outside the row: it stands alone
    ("a.html", '<div class="row"><input type="search"><input type="checkbox"><textarea></textarea></div>'),
    ("a.html", f"<!-- {BOXED} -->"),
    ("a.html", number("settings", PENCIL)),
    ("a.js", number("settings", "${icon('pencil', 'settings-row-chevron')}")),
    ("a.html", number("edit", "")),
    ("a.css", ".settings-row-select { border: 0; background: transparent; box-shadow: none; outline: none; border-radius: 4px }"),
    ("a.css", ".row-control:hover { background: var(--card-2); }"),
    ("a.css", ".settings-row-inputs { border: 1px solid red }"),
])
def test_the_row_control_and_a_field_outside_a_row_pass(tmp_path: Path, name: str, text: str) -> None:
    assert problems(tmp_path, name, text) == []


def test_a_marker_exempts_with_a_reason_only(tmp_path: Path) -> None:
    rule = ".settings-row-input {\n  height: 1px;\n  border: 1px solid red;\n}\n"
    assert problems(tmp_path, "a.css", f"/* two\n * row-box-exempt: a legacy row */\n{rule}") == []
    assert problems(tmp_path, "a.html", f"<!-- row-box-exempt: a third-party form -->\n{BOXED}") == []
    found = problems(tmp_path, "a.css", f"/* row-box-exempt: */\n{rule}")
    assert len(found) == 2 and "marker without a reason" in found[0], found


def test_a_file_that_cannot_be_decoded_is_not_a_pass(tmp_path: Path) -> None:
    (tmp_path / "a.css").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(rows.Unreadable):
        rows.contract_rows(tmp_path, ["a.css"])


@pytest.mark.parametrize(("switch", "code"), [("", 0), ('switch_on = ["row-box"]\n', 1)])
def test_a_new_boxed_select_fails_the_stage_only_where_it_is_switched_on(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], switch: str, code: int) -> None:
    app = tmp_path / "app"
    app.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=app, check=True, creationflags=NO_WINDOW)
    write(app, ".fleet.toml", f"[design_lint_ratchet]\nenabled = true\n{switch}")
    write(app, "static/index.html", GOOD_ROW)
    write(app, "static/_vendored/surfaces/modal/modal.html", BOXED)  # the publisher's file, judged there
    git(app, "add", "-A")
    monkeypatch.setattr(dlr, "ux_surface", lambda tools, root: "web-app")
    monkeypatch.setattr(dlr, "vendored_findings", lambda *_: ([], []))
    monkeypatch.setattr(dlr, "lint", lambda *_: json.loads('[{"id": "icon-set", "status": "PASS", "detail": "fine"}]'))
    tools = dlr.Tools(tmp_path, tmp_path)
    assert dlr.run(app, init=True, tools=tools) == 0
    write(app, "static/index.html", GOOD_ROW + BOXED)
    capsys.readouterr()
    assert dlr.run(app, tools=tools) == code
    said = capsys.readouterr().out
    assert "select.select-native in a row that is not a row-control" in said
    assert ("not enabled here: row-box" in said) is (code == 0)


END_PENCIL = '<svg class="icon settings-row-chevron"><use href="#i-pencil"></use></svg>'


def row(surface: str, body: str, tag: str = "label", classes: str = "settings-row row-control") -> str:
    return f'<div data-row-surface="{surface}"><{tag} class="{classes}">{body}</{tag}></div>'


TEXT = '<input class="row-control-input" type="text">'
NUMBER = '<input class="settings-row-input" type="text" inputmode="numeric">'
PICK = '<select class="settings-row-select"></select>'
DATE = '<input class="row-control-input" type="text">'
SWITCH = '<input type="checkbox" role="switch">'
FACT = '<div class="settings-row"><span class="settings-row-value">2 May</span></div>'


def pencil_found(root: Path, text: str, name: str = "a.html") -> list[str]:
    (root / name).write_text(text, encoding="utf-8")
    found = rows.contract_rows(root, [name], rows.PENCIL_RULE, rows.pencils)
    return [] if found[0]["status"] == "PASS" else found[0]["detail"].split("; ")


def group(surface: str, *content: str) -> str:
    return f'<div class="row-control-group" data-row-surface="{surface}">{"".join(content)}</div>'


@pytest.mark.parametrize(("text", "says"), [
    (row("settings", TEXT), "text row on a settings surface without its pencil"),
    (row("edit", TEXT + END_PENCIL), "a pencil in an edit sheet"),
    (row("edit", PICK + END_PENCIL), "a pencil in an edit sheet"),
    (row("edit", DATE + END_PENCIL, "div", "settings-row row-control row-control-dated"), "a pencil in an edit sheet"),
    (row("edit", SWITCH + END_PENCIL), "a pencil in an edit sheet"),
    (row("edit", "${icon('pencil', 'settings-row-chevron')}"), "a pencil in an edit sheet"),
    (group("edit", f'<label class="settings-row row-control">{TEXT}</label>', FACT),
     "a fixed value in a group of editable rows"),
])
def test_a_wrong_pencil_or_a_mixed_group_is_named(tmp_path: Path, text: str, says: str) -> None:
    found = pencil_found(tmp_path, text)
    assert len(found) == 1 and says in found[0], found


@pytest.mark.parametrize("text", [
    row("settings", TEXT + END_PENCIL),
    row("settings", PICK),
    row("settings", TEXT, "div", "settings-row row-control row-control-dated"),
    row("settings", TEXT, "label", "settings-row row-control row-control-add"),
    row("edit", TEXT),
    row("edit", NUMBER),
    row("edit", '<svg class="icon settings-row-icon"><use href="#i-pencil"></use></svg>' + TEXT),
    row("read", '<span class="settings-row-value">x</span>' + END_PENCIL, "button", "settings-row"),
    group("edit", FACT),
    group("settings", f'<label class="settings-row">{SWITCH}</label>', FACT),
    group("edit", f'<label class="settings-row row-control">{TEXT}</label>') + group("edit", FACT),
])
def test_the_rows_the_pencil_rule_allows_pass(tmp_path: Path, text: str) -> None:
    assert pencil_found(tmp_path, text) == []


def test_a_number_row_pencil_on_a_sheet_is_one_rules_finding(tmp_path: Path) -> None:
    text = row("edit", NUMBER + END_PENCIL)
    assert pencil_found(tmp_path, text) == []
    assert problems(tmp_path, "b.html", text) == ["number row on an edit surface with a pencil at b.html:1"]
