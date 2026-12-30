"""The Streamlit profile of the design lint ratchet, on fixture apps with no fleet checkout in reach."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from scripts.ratchets import design_lint_ratchet as dlr
from scripts.ratchets.web import design_lint_streamlit as profile
from tests._git_repo import git, write

TABLE = '[design_lint_ratchet]\nenabled = true\nstreamlit = ["app"]\n'
THEME = '[theme]\nprimaryColor = "#1E88E5"\n'
VIEW = "app/views/board.py"
#: What the app carried before the ratchet: one colour, held by the baseline.
OLD = "import streamlit as st\n\nst.markdown(\"<p style='color:#111111'>x</p>\", unsafe_allow_html=True)\n"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A committed Streamlit app with a baselined colour, on a machine without fleet-config."""
    monkeypatch.setenv("FLEET_ROOT", str(tmp_path / "no-fleet"))
    root = tmp_path / "app"
    root.mkdir()
    git(root, "init", "-q")
    for rel, text in {".fleet.toml": TABLE, "app/.streamlit/config.toml": THEME, VIEW: OLD}.items():
        write(root, rel, text)
    git(root, "add", "-A")
    assert dlr.run(root, init=True) == dlr.EXIT_PASS
    return root


def test_an_unchanged_app_passes_and_a_moved_line_does_not_matter(app: Path) -> None:
    assert dlr.run(app) == dlr.EXIT_PASS
    write(app, VIEW, OLD.replace("\n\n", "\n\n\n# moved down\n"))
    assert dlr.run(app) == dlr.EXIT_PASS


@pytest.mark.parametrize("added", [
    "st.markdown(\"<b style='color:#ABCDEF'>x</b>\", unsafe_allow_html=True)",
    "st.html('<style>.card { background: rgb(1, 2, 3); }</style>')",
    "st.html('<style>.card { font-family: Inter, sans-serif; }</style>')",
])
def test_a_new_hard_coded_colour_or_font_fails(app: Path, added: str, capsys: pytest.CaptureFixture[str]) -> None:
    write(app, VIEW, OLD + added + "\n")
    assert dlr.run(app) == dlr.EXIT_RISE
    assert f": {VIEW}" in capsys.readouterr().out


def test_a_new_style_sheet_fails_before_it_is_staged(app: Path) -> None:
    write(app, "app/styles/light.css", ".stApp { color: #1F2328 !important; }\n")
    assert dlr.run(app) == dlr.EXIT_RISE


def test_a_baselined_colour_swapped_for_another_fails_and_a_fix_shrinks(app: Path) -> None:
    write(app, VIEW, OLD.replace("#111111", "#222222"))
    assert dlr.run(app) == dlr.EXIT_RISE
    write(app, VIEW, OLD.replace("color:#111111", "margin:0"))
    assert dlr.run(app, update=True) == dlr.EXIT_PASS
    assert dlr.read_baseline(app / ".ratchets/design-lint.json") == {}


def _items(source: str, **others: str) -> Counter[tuple[str, str]]:
    """(rule, item) counts of one Python file, read beside the app's `others`."""
    modules = {f"app/{name}.py": text for name, text in others.items()} | {VIEW: source}
    parsed = {path: profile._module(path, text) for path, text in modules.items()}
    by_name = {Path(path).stem: [module] for path, module in parsed.items()}
    return Counter((hit.rule, hit.item) for hit in profile._Reader(parsed[VIEW], by_name).hits())


RED = Counter({(profile.COLOR, "#ff0000"): 1})


@pytest.mark.parametrize("source", [
    'RED = "#FF0000"\ndef render():\n    st.html(f"<b style=\'color:{RED}\'>x</b>")',
    'def render():\n    red = "#ff0000"\n    st.html("<b style=\'color:" + red + "\'>x</b>")',
    'TONE = {"bad": "#ff0000", "good": "#00ff00"}\nst.html(f"<b style=\'color:{TONE[\'bad\']}\'>x</b>")',
    'TONE = {"bad": "#ff0000"}\nst.html(f"<b style=\'color:{TONE.get(state)}\'>x</b>")',
    'st.html("<b style=\'color:{c}\'>x</b>".format(c="#ff0000"))',
    'st.html("<b style=\'color:%s\'>x</b>" % "#ff0000")',
    'from app.palette import RED\nst.html(f"<b style=\'color:{RED}\'>x</b>")',
    'from app import palette\nst.html(f"<b style=\'color:{palette.RED}\'>x</b>")',
    'CSS = "<style>.a { color: #ff0000; }</style>"\nst.markdown(f"{CSS}<p>x</p>", unsafe_allow_html=True)',
    'def css():\n    return ".a { color: #ff0000; }"',
    'st.html(f"<div>{\'\'.join(f\'<b style=color:x fill="#ff0000">{n}</b>\' for n in names)}</div>")',
])
def test_a_colour_is_found_once_however_it_reaches_the_css(source: str) -> None:
    assert _items(source, palette='RED = "#FF0000"') == RED


@pytest.mark.parametrize("source", [
    '"""Use `.a { color: #ff0000; }` here."""',
    'st.color_picker("Tone", "#ff0000")',
    'fig.update_traces(marker_color="#ff0000")',
    'st.write("Colour: red means late, see #123")',
    'st.html(f"<b style=\'color:{st.get_option(\'theme.primaryColor\')}\'>x</b>")',
    'st.html("<style>.a { color: var(--accent); font-family: inherit; background: url(#fade); }</style>")',
    'st.html("<style>/* was #ff0000 */ .a { color: currentColor; }</style>")',
    '# streamlit-color-exempt: printed on paper, never themed\nst.html("<b style=\'color:#ff0000\'>x</b>")',
])
def test_what_follows_the_theme_or_is_not_css_passes(source: str) -> None:
    assert not _items(source)


def test_a_marker_without_a_reason_exempts_nothing() -> None:
    assert _items('# streamlit-color-exempt:\nst.html("<b style=\'color:#ff0000\'>x</b>")') == RED


@pytest.mark.parametrize(("css", "items"), [
    (".a { color: red; }", [(profile.COLOR, "red")]),
    (".a { color: #fff; &:hover { border: 1px solid tan; } }", [(profile.COLOR, "#fff"), (profile.COLOR, "tan")]),
    ("@media print { .a { box-shadow: 0 0 2px rgba(0, 0, 0, .5); } }", [(profile.COLOR, "rgba(0,0,0,.5)")]),
    (".a { color: var(--x, #abc); }", [(profile.COLOR, "#abc")]),
    (".a { font: 700 14px/1.2 'Inter', serif; }", [(profile.FONT, "inter, serif")]),
    ("@import url('https://fonts.googleapis.com/css2?family=Inter');", [(profile.FONT, "fonts.googleapis.com")]),
    ("/* streamlit-color-exempt: ink */\n.a { color: #000; }\n.b { color: #000; }", [(profile.COLOR, "#000")]),
    ("border: 1px solid #abc", [(profile.COLOR, "#abc")]),
    ("#add:hover { margin: 0; }", []),
])
def test_the_literals_of_a_style_sheet(css: str, items: list[tuple[str, str]]) -> None:
    assert sorted((hit.rule, hit.item) for hit in profile.text_hits(css)) == sorted(items)


def test_a_missing_theme_and_a_second_copy_of_a_shared_component_fail(app: Path,
                                                                      capsys: pytest.CaptureFixture[str]) -> None:
    write(app, "app/log_panel.py", "def render_log_panel() -> None: ...\n")
    assert dlr.run(app) == dlr.EXIT_PASS
    write(app, "app/runner.py", "def render_log_panel() -> None: ...\n")
    write(app, "app/.streamlit/config.toml", "[server]\nheadless = true\n")
    assert dlr.run(app) == dlr.EXIT_RISE
    out = capsys.readouterr().out
    assert "streamlit-copy: app/runner.py" in out and "streamlit-theme" in out


def test_another_publishers_files_are_not_the_apps(app: Path) -> None:
    write(app, "app/webapp/static/_vendored/nav/nav.css", ".a { color: #000; }\n")
    assert dlr.run(app) == dlr.EXIT_PASS


def test_a_file_that_does_not_parse_is_not_confirmed(app: Path) -> None:
    write(app, "app/broken.py", "def (:\n")
    assert dlr.run(app) == dlr.EXIT_NOT_CONFIRMED


def test_a_folder_with_no_app_file_is_an_empty_scan(app: Path) -> None:
    write(app, ".fleet.toml", TABLE.replace('"app"', '"app", "pages"'))
    with pytest.raises(SystemExit) as stopped:
        dlr.run(app)
    assert stopped.value.code == 4


@pytest.mark.parametrize("value", ['"app"', '["../app"]', "[1]"])
def test_a_malformed_folder_list_is_refused(app: Path, value: str) -> None:
    write(app, ".fleet.toml", TABLE.replace('["app"]', value))
    assert dlr.run(app) == dlr.EXIT_CONFIG


def test_a_design_spec_that_applies_still_runs_the_web_rules(app: Path) -> None:
    """The profile adds to the web rules: with a `## UX surface` block and no fleet-config, nothing passes."""
    write(app, "CLAUDE.md", "## UX surface\n\n- design spec applies: yes\n")
    assert dlr.run(app) == dlr.EXIT_NOT_CONFIRMED
