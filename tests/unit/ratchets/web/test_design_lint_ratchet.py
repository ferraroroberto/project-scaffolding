"""The design lint ratchet: contract findings and in-app edits of vendored files fail the gate."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from scripts.ratchets import design_lint_ratchet as dlr
from src.no_window import NO_WINDOW
from tests._git_repo import git, write
from tests.unit.helpers._fake_helpers import install_fake_helpers

REPO_ROOT = Path(__file__).resolve().parents[4]
FLEET = "[design_lint_ratchet]\nenabled = true\n"
REF = "app/webapp/static/_vendored"
NAV = f"{REF}/shell/nav/nav-tabs.js"
SPRITE = f"{REF}/shell/icons/icons-sprite.html"

# A stand-in for fleet-config's skills/_lib: it answers from files the test writes, so the
# ratchet's own judgment is tested on any machine. A lens with no file written for it goes to
# the real `design_lint`, whose answer the vendored verdicts are tested against.
FAKE = {
    "ux_surface.py": 'import pathlib, sys\nprint((pathlib.Path(sys.argv[2]) / "ux.txt").read_text())\n',
    "design_lint/__init__.py": "",
    "design_lint/__main__.py": (
        "import os, pathlib, subprocess, sys\n"
        'canned = pathlib.Path(sys.argv[2]) / f"lint-{sys.argv[1]}.json"\n'
        "if canned.is_file():\n"
        "    print(canned.read_text())\n"
        "else:\n"
        '    run = subprocess.run([sys.executable, os.environ["REAL_DESIGN_LINT"], *sys.argv[1:]], capture_output=True,\n'
        '                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))\n'
        "    sys.stdout.buffer.write(run.stdout)\n"
        "    sys.stderr.buffer.write(run.stderr)\n"
        "    sys.exit(run.returncode)\n"),
}


def _real_tools() -> dlr.Tools | None:
    try:
        tools = dlr.find_tools()
    except dlr.NotConfirmed:
        return None
    return tools if (tools.scaffold / REF).is_dir() else None


REAL = _real_tools()
needs_real_lint = pytest.mark.skipif(REAL is None, reason="fleet-config or the scaffold checkout is not on this machine")


def row(check: str, status: str, detail: str, evidence: str | None = None) -> dict[str, object]:
    return {"id": check, "status": status, "detail": detail, "evidence": evidence}


def stray(*values: str) -> str:
    listed = "; ".join(f"{v} at app/styles/board.css:{40 + i}" for i, v in enumerate(values))
    return f"lifecycle data-state mixes non-canonical values (design.md Async data & feedback): {listed}"


def repo(path: Path) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q")
    git(path, "config", "user.email", "t@example.com")
    git(path, "config", "user.name", "t")
    git(path, "config", "core.autocrlf", "false")
    git(path, "config", "core.hooksPath", str(path.parent / "no-hooks"))  # the machine's commit hooks are not under test
    return path


def commit(root: Path, files: dict[str, str], message: str = "c") -> None:
    for rel, text in files.items():
        write(root, rel, text)
    git(root, "commit", "-q", "-m", message)


def tracked(root: Path) -> str:
    return subprocess.run(["git", "ls-files", "--stage"], cwd=root, check=True, capture_output=True, text=True,
                          encoding="utf-8", creationflags=NO_WINDOW).stdout


class Fixture:
    """A scaffold with two committed versions of nav, and an app that copied the newer one."""

    def __init__(self, base: Path) -> None:
        self.lib = base / "lib"
        for rel, text in FAKE.items():
            (self.lib / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.lib / rel).write_text(text, encoding="utf-8")
        self.scaffold = repo(base / "scaffold")
        commit(self.scaffold, {NAV: "// v1\n", SPRITE: '<symbol id="a">one</symbol>\n'})
        commit(self.scaffold, {NAV: "// v2\n", SPRITE: '<symbol id="a">two</symbol>\n<symbol id="b">b</symbol>\n'})
        self.app = repo(base / "app")
        commit(self.app, {".fleet.toml": FLEET, NAV: "// v2\n", "app/webapp/static/app.js": "// app\n"})
        self.applies("yes")
        self.contracts(row("focus-visible-ring", "PASS", "fine"))

    def applies(self, answer: str) -> None:
        (self.app / "ux.txt").write_text(f"SPEC_APPLIES={answer}\nSPEC_KIND=web-app\n", encoding="utf-8")

    def contracts(self, *rows: dict[str, object]) -> None:
        (self.app / "lint-contracts.json").write_text(json.dumps(list(rows)), encoding="utf-8")

    def canned_vendored(self, files: dict[str, str], states: dict[str, object] | None) -> None:
        """A vendored answer written by hand, for what the real lint cannot be made to say."""
        entry: dict[str, object] = {"status": "FORKED", "files": files}
        if states is not None:
            entry["copy_state"] = states
        (self.app / "lint-vendored.json").write_text(json.dumps({"components": {"nav": entry}}), encoding="utf-8")

    def run(self, **mode: bool) -> int:
        return dlr.run(self.app, tools=dlr.Tools(self.lib, self.scaffold), **mode)


@pytest.fixture
def fx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    if REAL is not None:
        monkeypatch.setenv("REAL_DESIGN_LINT", str(REAL.lib / "design_lint"))
    fixture = Fixture(tmp_path)
    if REAL is None:  # nothing to ask: every vendored copy matches
        fixture.canned_vendored({}, {})
    return fixture


# --------------------------------------------------------------- contracts

def test_a_new_non_canonical_state_value_fails(fx: Fixture) -> None:
    fx.contracts(row("async-lifecycle", "WARN", stray("done")))
    assert fx.run(init=True) == 0
    assert fx.run() == 0
    fx.contracts(row("async-lifecycle", "WARN", stray("done", "running")))
    assert fx.run() == 1


def test_a_new_check_and_a_worse_status_fail(fx: Fixture) -> None:
    fx.contracts(row("icon-set", "WARN", "emoji beside the sprite"))
    assert fx.run(init=True) == 0
    fx.contracts(row("icon-set", "WARN", "emoji beside the sprite"), row("focus-visible-ring", "WARN", "no ring"))
    assert fx.run() == 1
    fx.contracts(row("icon-set", "FAIL", "emoji beside the sprite"))
    assert fx.run() == 1


def test_a_fix_passes_and_the_baseline_only_shrinks(fx: Fixture) -> None:
    fx.contracts(row("async-lifecycle", "WARN", stray("done", "running")), row("icon-set", "FAIL", "emoji"))
    assert fx.run(init=True) == 0
    fx.contracts(row("async-lifecycle", "WARN", stray("running")))
    assert fx.run() == 0
    assert fx.run(update=True) == 0
    fx.contracts(row("async-lifecycle", "WARN", stray("done", "running")))
    assert fx.run() == 1
    assert fx.run(update=True) == 1
    assert fx.run(update=True, allow_additions=True) == 0
    assert fx.run() == 0


@pytest.mark.parametrize("before, after, rose", [
    ("23 arrow/shape character(s) drawn as icons: a.html:1, b.html:2",
     "22 arrow/shape character(s) drawn as icons: b.html:2, c.html:9", False),
    ("23 arrow/shape character(s) drawn as icons: a.html:1",
     "24 arrow/shape character(s) drawn as icons: a.html:1", True),
    ("icon px sizes outside the steps (16, 20): 18pxx3, 22pxx1", "icon px sizes outside the steps (16, 20): 18pxx2", False),
    ("icon px sizes outside the steps (16, 20): 18pxx3", "icon px sizes outside the steps (16, 20): 18pxx4", True),
    ("undefined: card --x | not in the README token table (fix upstream in project-scaffolding): nav reads --a",
     "undefined: card --x | not in the README token table (fix upstream in project-scaffolding): nav reads --b", False),
    ("undefined: card --x", "undefined: card --x, --y", True),
    ("x at a.css:4", "x at a.css:90", False),
])
def test_items_compare_by_what_a_fix_can_only_shrink(before: str, after: str, rose: bool) -> None:
    assert bool(dlr.contract_items("WARN", after) - dlr.contract_items("WARN", before)) is rose


def test_spec_defects_and_stale_exceptions_are_printed_not_counted() -> None:
    found, notes = dlr.contract_findings(
        [row("spec-contrast", "FAIL", "low"), row("accepted-exception", "WARN", "stale", ".fleet.toml")])
    assert found == [] and len(notes) == 2


def test_findings_on_different_files_are_separate_and_lines_are_ignored() -> None:
    found, _ = dlr.contract_findings(
        [row("modal-top-anchor", "FAIL", "off", "a.html:3"), row("modal-top-anchor", "FAIL", "off", "b.html:7")])
    assert [f.key for f in found] == ["contract: modal-top-anchor @ a.html", "contract: modal-top-anchor @ b.html"]


def opt_in(path: str, *strays: str) -> dict[str, object]:
    listed = "; ".join(f"{s} (light) at {path}:{7 + i}" for i, s in enumerate(strays))
    return {**row("palette-role", dlr.OPT_IN, f"colour variables off the palette: {listed}", f"{path}:7"),
            "raised_status": "WARN"}


def switch_on(fx: Fixture, names: str = '["palette-role"]') -> None:
    (fx.app / ".fleet.toml").write_text(f"{FLEET}switch_on = {names}\n", encoding="utf-8")


def test_an_opt_in_contract_not_switched_on_is_printed_and_changes_nothing(
        fx: Fixture, capsys: pytest.CaptureFixture[str]) -> None:
    assert fx.run(init=True) == 0
    fx.contracts(row("focus-visible-ring", "PASS", "fine"), opt_in("a.css", "--x: #d97757"))
    assert fx.run() == 0
    assert "not enabled here: palette-role: colour variables off the palette: --x: #d97757" in capsys.readouterr().out
    assert fx.run(update=True, allow_additions=True) == 0
    assert "palette-role" not in (fx.app / ".ratchets" / "design-lint.json").read_text(encoding="utf-8")


def test_a_switched_on_contract_fails_a_stray_swapped_for_another(fx: Fixture) -> None:
    switch_on(fx)
    fx.contracts(opt_in("a.css", "--x: #d97757"), opt_in("b.css", "--y: #123456", "--z: #654321"))
    assert fx.run() == 1  # no baseline yet
    assert fx.run(init=True) == 0
    assert fx.run() == 0
    fx.contracts(opt_in("a.css", "--x: #d97757", "--w: #abcdef"), opt_in("b.css", "--y: #123456"))
    assert fx.run() == 1  # one more in a.css, one fewer in b.css
    fx.contracts(opt_in("a.css", "--x: #d97757"), opt_in("b.css", "--y: #123456", "--w: #abcdef"))
    assert fx.run() == 1  # swapped inside one file
    fx.contracts(opt_in("b.css", "--z: #654321"))
    assert fx.run() == 0


def test_a_switch_on_the_lint_does_not_know_or_a_malformed_one_is_refused(
        fx: Fixture, capsys: pytest.CaptureFixture[str]) -> None:
    assert fx.run(init=True) == 0
    switch_on(fx)
    assert fx.run() == 3  # the lint reports no such contract
    assert "switch_on names palette-role" in capsys.readouterr().out
    fx.contracts(row("palette-role", "PASS", "fine"))
    assert fx.run() == 0
    fx.contracts(row("palette-role", dlr.OPT_IN, "no raised status"))
    assert fx.run() == 3
    switch_on(fx, '"palette-role"')
    assert fx.run() == 2


# ---------------------------------------------------------------- vendored

@needs_real_lint
def test_an_in_app_edit_of_a_vendored_file_fails(fx: Fixture) -> None:
    assert fx.run(init=True) == 0
    commit(fx.app, {NAV: "// v2\n// local tweak\n"})
    assert fx.run() == 1


@needs_real_lint
def test_a_further_edit_of_a_baselined_copy_fails(fx: Fixture) -> None:
    commit(fx.app, {NAV: "// forked\n"})
    assert fx.run(init=True) == 0
    assert fx.run() == 0
    commit(fx.app, {NAV: "// forked again\n"})
    assert fx.run() == 1


@needs_real_lint
def test_a_copy_that_is_only_behind_the_scaffold_never_blocks(fx: Fixture, capsys: pytest.CaptureFixture[str]) -> None:
    assert fx.run(init=True) == 0
    (fx.app / NAV).write_bytes(b"// v1\r\n")
    assert fx.run() == 0
    assert "behind project-scaffolding" in capsys.readouterr().out


@needs_real_lint
def test_a_deleted_file_fails_and_a_never_copied_one_does_not(fx: Fixture) -> None:
    assert fx.run(init=True) == 0
    commit(fx.scaffold, {f"{REF}/nav/added-upstream.css": "a {}\n"})
    assert fx.run() == 0
    (fx.app / NAV).unlink()
    assert fx.run() == 1


@needs_real_lint
def test_a_trimmed_older_sprite_is_behind_and_an_edited_symbol_is_not(fx: Fixture) -> None:
    assert fx.run(init=True) == 0
    commit(fx.app, {SPRITE: '<symbol id="a">one</symbol>\n'})
    assert fx.run() == 0
    commit(fx.app, {SPRITE: '<symbol id="a">mine</symbol>\n'})
    assert fx.run() == 1


@needs_real_lint
def test_a_declared_fork_is_reported_not_counted(fx: Fixture, capsys: pytest.CaptureFixture[str]) -> None:
    assert fx.run(init=True) == 0
    (fx.app / ".fleet.toml").write_text(
        FLEET + f'[vendored_forks]\nnav = {{ src = "{REF}/shell/nav", reason = "extra tab", upstream = "o/r#1" }}\n',
        encoding="utf-8")
    commit(fx.app, {NAV: "// forked\n"})
    assert fx.run() == 0
    assert "declared fork: nav/nav-tabs.js" in capsys.readouterr().out


@pytest.mark.parametrize("states, said", [
    (None, "no copy_state"),
    ({}, "no copy_state for nav/nav-tabs.js"),
    ({"nav-tabs.js": {"ref": NAV, "state": "unconfirmed", "why": "shallow clone"}}, "shallow clone"),
    ({"nav-tabs.js": {"ref": NAV, "state": "new-word"}}, "unusable copy_state"),
])
def test_a_differing_copy_the_lint_cannot_place_is_not_confirmed(
        fx: Fixture, capsys: pytest.CaptureFixture[str], states: dict[str, object] | None, said: str) -> None:
    fx.canned_vendored({}, {})
    assert fx.run(init=True) == 0
    fx.canned_vendored({"nav-tabs.js": "FORKED"}, states)
    assert fx.run() == 3
    assert said in capsys.readouterr().out


# ------------------------------------------------------------- what is linted

# A lint that records which files git lists to it, which is how the real one picks its files.
LISTING_LINT = (
    "import pathlib, subprocess, sys\n"
    "app = pathlib.Path(sys.argv[2])\n"
    'listed = subprocess.run(["git", "-C", str(app), "ls-files"], capture_output=True, check=True,\n'
    '                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout\n'
    '(app / "lint-saw.txt").write_bytes(listed)\n'
    'print((app / f"lint-{sys.argv[1]}.json").read_text())\n')


def test_the_lint_sees_a_file_not_yet_staged_and_the_real_index_is_untouched(fx: Fixture) -> None:
    (fx.lib / "design_lint" / "__main__.py").write_text(LISTING_LINT, encoding="utf-8")
    fx.canned_vendored({}, {})
    write(fx.app, ".gitignore", "scratch.css\n")
    write(fx.app, "scratch.css", "", track=False)
    write(fx.app, "app/webapp/static/new.css", "", track=False)
    staged_before = tracked(fx.app)
    assert fx.run(init=True) == 0
    saw = (fx.app / "lint-saw.txt").read_text(encoding="utf-8").splitlines()
    assert "app/webapp/static/new.css" in saw
    assert "scratch.css" not in saw
    assert tracked(fx.app) == staged_before


# ------------------------------------------------------------------ states

def test_a_lint_that_cannot_answer_is_not_confirmed(fx: Fixture) -> None:
    assert fx.run(init=True) == 0
    (fx.app / "lint-contracts.json").write_text("Traceback", encoding="utf-8")
    assert fx.run() == 3
    fx.contracts(row("focus-visible-ring", "PASS", "fine"))
    (fx.app / "lint-vendored.json").write_text('{"error": "scaffold _vendored not found"}', encoding="utf-8")
    assert fx.run() == 3
    fx.canned_vendored({}, {})
    assert fx.run() == 0
    (fx.app / "ux.txt").write_text("nothing useful", encoding="utf-8")
    assert fx.run() == 3


def test_where_the_design_spec_does_not_apply_it_passes_without_a_baseline(fx: Fixture) -> None:
    fx.applies("no")
    assert fx.run() == 0
    assert not (fx.app / ".ratchets").exists()


def test_not_enabled_passes_and_a_missing_baseline_fails(fx: Fixture) -> None:
    assert fx.run() == 1
    (fx.app / ".fleet.toml").write_text("", encoding="utf-8")
    assert fx.run() == 0
    assert fx.run(init=True) == 2


def test_a_fleet_root_without_fleet_config_is_exit_3(fx: Fixture, monkeypatch: pytest.MonkeyPatch,
                                                     tmp_path: Path) -> None:
    monkeypatch.setenv("FLEET_ROOT", str(tmp_path / "empty"))
    assert dlr.run(fx.app) == 3


def _fleet_home(base: Path, monkeypatch: pytest.MonkeyPatch, config: Path, root: Path) -> None:
    """A scratch `~/.fleet` naming `config` and `root`, so no real answer leaks in."""
    home = base / "fleet-home"
    home.mkdir()
    (home / "fleet.toml").write_text(
        f"version = 1\nconfig_home = '{config.as_posix()}'\nfleet_root = '{root.as_posix()}'\n", encoding="utf-8")
    monkeypatch.setenv("FLEET_HOME", str(home))
    monkeypatch.delenv("FLEET_ROOT", raising=False)
    monkeypatch.delenv("FLEET_CONFIG_HOME", raising=False)


def test_the_tools_come_from_the_vendored_resolver(fx: Fixture, monkeypatch: pytest.MonkeyPatch,
                                                   tmp_path: Path) -> None:
    config = tmp_path / "any-config-name"
    shutil.copytree(fx.lib, config / "skills" / "_lib")
    root = tmp_path / "root"
    (root / "project-scaffolding").mkdir(parents=True)
    _fleet_home(tmp_path, monkeypatch, config, root)
    (fx.app / "src").mkdir()
    shutil.copy(REPO_ROOT / "src" / "fleet_paths.py", fx.app / "src" / "fleet_paths.py")
    assert dlr.find_tools(fx.app) == dlr.Tools(config / "skills" / "_lib", root / "project-scaffolding")


def test_an_app_without_the_resolver_keeps_the_fleet_root_fallback(fx: Fixture, monkeypatch: pytest.MonkeyPatch,
                                                                   tmp_path: Path) -> None:
    config = tmp_path / "any-config-name"
    shutil.copytree(fx.lib, config / "skills" / "_lib")
    _fleet_home(tmp_path, monkeypatch, config, tmp_path)
    monkeypatch.setenv("FLEET_ROOT", str(tmp_path / "empty"))
    with pytest.raises(dlr.NotConfirmed, match="not found"):
        dlr.find_tools(fx.app)


# --------------------------------------------------- the real design lint

@needs_real_lint
def test_seeded_state_value_and_vendored_edit_each_fail_the_gate(tmp_path: Path) -> None:
    assert REAL is not None
    app = repo(tmp_path / "app")
    static = "app/webapp/static"
    commit(app, {
        ".fleet.toml": FLEET,
        "CLAUDE.md": "## UX surface\n- design spec applies: yes\n- paths:\n  - app/webapp/static/**\n",
        f"{static}/index.html": '<!doctype html><div role="status" data-state="ready"></div>\n',
        f"{static}/app.css": '[data-state="loading"] { opacity: 1; }\n',
    })
    shutil.copytree(REPO_ROOT / REF / "shell" / "nav", app / REF / "shell" / "nav")
    git(app, "add", "-A")
    gate = [sys.executable, str(REPO_ROOT / "scripts" / "ratchets" / "design_lint_ratchet.py"), "--root", str(app)]

    def check(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([*gate, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              creationflags=NO_WINDOW, check=False, timeout=300)

    # The reference is the fleet's scaffold checkout; its history on every ref covers a worktree branch's nav.
    first = check("--init")
    assert first.returncode == 0, first.stdout
    assert check().returncode == 0

    css = app / static / "app.css"
    clean_css = css.read_text(encoding="utf-8")
    css.write_text(clean_css + '[data-state="running"] { opacity: 1; }\n', encoding="utf-8")
    seeded = check()
    assert seeded.returncode == 1 and "contract: async-lifecycle" in seeded.stdout, seeded.stdout
    css.write_text(clean_css, encoding="utf-8")

    nav = app / NAV
    nav.write_text(nav.read_text(encoding="utf-8") + "// edited in the app\n", encoding="utf-8")
    seeded = check()
    assert seeded.returncode == 1 and "vendored: nav/nav-tabs.js" in seeded.stdout, seeded.stdout


def test_components_served_from_the_package_are_judged_where_a_copy_would_sit(
    fx: Fixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The lint answers PASS only when it finds the nav, the app's own file and the app's `.fleet.toml`."""
    site = tmp_path / "site"
    install_fake_helpers(monkeypatch, site, "build_info")
    write(site, "fleet_helpers/web/_vendored/shell/nav/nav-tabs.js", "// packaged\n", track=False)
    (fx.lib / "design_lint" / "__main__.py").write_text(
        "import json, pathlib, sys\n"
        "root = pathlib.Path(sys.argv[2])\n"
        "if sys.argv[1] == 'vendored':\n"
        "    print(json.dumps({'components': {}}))\n"
        "else:\n"
        f"    nav = root / '{NAV}'\n"
        "    seen = nav.is_file() and 'packaged' in nav.read_text() and (root / '.fleet.toml').is_file()\n"
        "    print(json.dumps([{'id': 'nav-contract', 'status': 'PASS' if seen else 'FAIL', 'detail': 'no nav'}]))\n",
        encoding="utf-8")
    write(fx.app, "requirements.txt", "fleet-helpers @ https://example.invalid/fleet_helpers-1.6.0-py3-none-any.whl\n")
    git(fx.app, "rm", "-q", NAV)
    assert fx.run(init=True) == dlr.EXIT_PASS
    (fx.app / ".ratchets" / "design-lint.json").write_text(dlr.render_baseline({}), encoding="utf-8")
    assert fx.run() == dlr.EXIT_RISE, "no page loads the nav, so the app has none"
    write(fx.app, "app/webapp/static/app.js", "import '/static/_vendored/shell/nav/nav-tabs.js';\n")
    capsys.readouterr()
    assert fx.run() == dlr.EXIT_PASS
    assert "1 component file(s) of the installed fleet-helpers" in capsys.readouterr().out
    assert not (fx.app / NAV).exists()


@pytest.mark.parametrize("page, loads", [
    ('<link rel="stylesheet" href="/static/{}nav-tabs.css">', True),
    ('<script type="module">import "./{}nav-tabs.js";</script>', True),
    ('<main>{{% include "{}nav-tabs.html" %}}</main>', True),
    ('<a href="https://example.invalid/blob/main/static/{}nav-tabs.js">the source</a>', False),
    ("<p>It lives in {}nav-tabs.js.</p>", False),
    ('<pre><code>&lt;script src="/static/{}nav-tabs.js"&gt;</code></pre>', False),
    ("<!-- pasted from {}nav-tabs.html -->", False),
], ids=["stylesheet", "inline-script", "include", "link", "prose", "code-sample", "comment"])
def test_a_page_uses_a_packaged_component_only_when_its_markup_loads_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, page: str, loads: bool
) -> None:
    install_fake_helpers(monkeypatch, tmp_path / "site", "build_info")
    write(tmp_path / "site", "fleet_helpers/web/_vendored/shell/nav/nav-tabs.js", "// packaged\n", track=False)
    write(tmp_path, "requirements.txt", "fleet-helpers==1.6.0\n", track=False)
    write(tmp_path, "site/article.html", page.format("_vendored/shell/nav/"), track=False)
    assert bool(dlr._baseline.packaged_components(tmp_path, ["site/article.html"])) is loads


@needs_real_lint
@pytest.mark.parametrize("sibling_icon, code", [("same", 0), ("other", 1), (None, 1)],
                         ids=["identical", "differs", "sibling-missing"])
def test_a_sibling_exception_is_judged_on_the_checkout_of_an_app_with_packaged_components(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sibling_icon: str | None, code: int
) -> None:
    assert REAL is not None
    install_fake_helpers(monkeypatch, tmp_path / "site", "build_info")
    write(tmp_path / "site", "fleet_helpers/web/_vendored/shell/nav/nav-tabs.js", "// packaged\n", track=False)
    if sibling_icon is not None:
        commit(repo(tmp_path / "upstream"), {"icon.txt": sibling_icon})
    app = repo(tmp_path / "app")
    static = "app/webapp/static"
    commit(app, {
        ".fleet.toml": FLEET,
        "CLAUDE.md": f"## UX surface\n- design spec applies: yes\n- paths:\n  - {static}/**\n",
        "requirements.txt": "fleet-helpers @ https://example.invalid/fleet_helpers-1.6.0-py3-none-any.whl\n",
        "icon.txt": "same",
        f"{static}/app.js": "import '/static/_vendored/shell/nav/nav-tabs.js';\n",
        f"{static}/index.html": '<!doctype html><div role="status" data-state="ready"></div>\n',
        f"{static}/app.css": '[data-state="loading"] { opacity: 1; }\n[data-state="running"] { opacity: 1; }\n',
    })
    raised = next(r for r in dlr.lint(REAL, app, "contracts", "web-app", {}) if r["id"] == "async-lifecycle")
    entry = {"check": raised["id"], "detail": raised["detail"], "reason": "a copy of upstream's",
             "identical_to": "../upstream", "paths": ["icon.txt"]}
    if raised.get("evidence"):
        entry["target"] = re.sub(r":\d+$", "", raised["evidence"])
    lines = "".join(f"{key} = {json.dumps(value)}\n" for key, value in entry.items())
    # Every other finding of this bare page goes in the baseline; only the accepted one is under test.
    baseline = app / ".ratchets" / "design-lint.json"
    assert dlr.run(app, init=True, tools=REAL) == 0
    entries = dlr.read_baseline(baseline)
    del entries[next(key for key in entries if key.startswith("contract: async-lifecycle"))]
    baseline.write_text(dlr.render_baseline(entries), encoding="utf-8")
    write(app, ".fleet.toml", f"{FLEET}[[design.accepted]]\n{lines}")
    assert dlr.run(app, tools=REAL) == code


@needs_real_lint
def test_an_off_palette_variable_moved_between_files_fails_where_the_contract_is_on(tmp_path: Path) -> None:
    assert REAL is not None
    app = repo(tmp_path / "app")
    static = "app/webapp/static"
    stray, clean = ":root { --x: #d97757; }\n", ":root { --x: var(--accent); }\n"
    commit(app, {
        ".fleet.toml": FLEET + 'switch_on = ["palette-role"]\n',
        "CLAUDE.md": f"## UX surface\n- design spec applies: yes\n- paths:\n  - {static}/**\n",
        f"{static}/index.html": "<!doctype html>\n",
        f"{static}/a.css": stray,
        f"{static}/b.css": clean,
    })
    shutil.copytree(REPO_ROOT / REF / "shell" / "nav", app / REF / "shell" / "nav")
    git(app, "add", "-A")
    assert dlr.run(app, init=True, tools=REAL) == 0
    assert dlr.run(app, tools=REAL) == 0
    write(app, f"{static}/a.css", clean)
    write(app, f"{static}/b.css", stray)
    assert dlr.run(app, tools=REAL) == 1
    write(app, f"{static}/b.css", stray.replace("; }", "; /* palette-role-exempt: a brand mark */ }"))
    assert dlr.run(app, tools=REAL) == 0


PUBLISHER = f'{FLEET}publishes = "{REF}"\nswitch_on = ["shadow-layer", "tint-mix", "radius-role"]\n'
CHIP_DIR = f"{REF}/controls/chip"
CHIP = f"{CHIP_DIR}/chip.css"
SEEDS = {
    "shadow-layer": ".chip { box-shadow: 0 2px 8px rgba(0, 0, 0, 0.3); }\n",
    "tint-mix": ".chip { background: color-mix(in srgb, var(--accent) 12%, transparent); }\n",
    "radius-role": ".chip { border-radius: 8px; }\n",
}


def test_a_publisher_without_the_lints_own_count_is_not_confirmed(
        fx: Fixture, capsys: pytest.CaptureFixture[str]) -> None:
    (fx.app / ".fleet.toml").write_text(f'{FLEET}publishes = "{REF}"\n', encoding="utf-8")
    fx.applies("no")  # a publisher serves no app, and the stage runs all the same
    assert fx.run(init=True) == 3
    assert "judged no component" in capsys.readouterr().out
    fx.contracts(row(dlr.PUBLISHED, "PASS", "judged 1 CSS"), row("icon-set", "WARN", "emoji"))
    assert fx.run(init=True) == 0
    assert "judged 1 CSS" in capsys.readouterr().out
    fx.contracts(row(dlr.PUBLISHED, "PASS", "judged 1 CSS"), row("icon-set", "FAIL", "emoji"))
    assert fx.run() == 1


def test_a_publisher_folder_with_no_component_files_fails(fx: Fixture, capsys: pytest.CaptureFixture[str]) -> None:
    (fx.app / ".fleet.toml").write_text(f'{FLEET}publishes = "app/moved/_vendored"\n', encoding="utf-8")
    fx.contracts(row(dlr.PUBLISHED, "PASS", "judged 0 CSS"))
    with pytest.raises(SystemExit) as stop:
        fx.run(init=True)
    assert stop.value.code == 4
    assert "EMPTY_SCAN" in capsys.readouterr().out


@pytest.mark.parametrize("folder", ['""', '"../other"', '"/app"', '"C:/app"', '["app"]', "true"])
def test_a_publisher_folder_outside_the_repo_is_refused(fx: Fixture, folder: str) -> None:
    (fx.app / ".fleet.toml").write_text(f"{FLEET}publishes = {folder}\n", encoding="utf-8")
    assert fx.run() == 2


@needs_real_lint
@pytest.mark.parametrize("contract", sorted(SEEDS))
def test_a_seeded_component_value_fails_the_publisher_and_not_an_app(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], contract: str) -> None:
    assert REAL is not None
    publisher, app = repo(tmp_path / "publisher"), repo(tmp_path / "app")
    surface = "## UX surface\n- design spec applies: {}\n- paths:\n  - app/webapp/static/**\n"
    commit(publisher, {".fleet.toml": PUBLISHER, "CLAUDE.md": surface.format("no")})
    commit(app, {".fleet.toml": PUBLISHER.replace(f'publishes = "{REF}"\n', ""), "CLAUDE.md": surface.format("yes"),
                 "app/webapp/static/index.html": "<!doctype html>\n"})
    for root in (publisher, app):
        shutil.copytree(REPO_ROOT / CHIP_DIR, root / CHIP_DIR)
    assert dlr.run(publisher, init=True, tools=REAL) == 0
    assert dlr.run(app, init=True, tools=REAL) == 0

    for root in (publisher, app):
        chip = root / CHIP
        chip.write_text(chip.read_text(encoding="utf-8") + SEEDS[contract], encoding="utf-8")
    capsys.readouterr()
    assert dlr.run(publisher, tools=REAL) == 1
    assert f"contract: {contract} @ {CHIP}" in capsys.readouterr().out
    assert dlr.run(app, tools=REAL) == 1  # the edited copy is the vendored rule's finding, not the contract's
    said = capsys.readouterr().out
    assert "vendored: chip/chip.css" in said and f"contract: {contract}" not in said


@needs_real_lint
def test_a_colour_literal_in_a_component_script_fails_the_publisher(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert REAL is not None
    publisher = repo(tmp_path / "publisher")
    commit(publisher, {".fleet.toml": f'{FLEET}publishes = "{REF}"\nswitch_on = ["js-color-literal"]\n'})
    shutil.copytree(REPO_ROOT / CHIP_DIR, publisher / CHIP_DIR)
    assert dlr.run(publisher, init=True, tools=REAL) == 0
    write(publisher, f"{CHIP_DIR}/chip-ink.js", "ctx.fillStyle = '#d97757';\n")
    capsys.readouterr()
    assert dlr.run(publisher, tools=REAL) == 1
    assert f"contract: js-color-literal @ {CHIP_DIR}/chip-ink.js" in capsys.readouterr().out


def test_this_repo_holds_its_own_components_with_an_empty_baseline() -> None:
    data = dlr.read_toml(REPO_ROOT)
    assert dlr.published_folder(data) == REF
    assert {"palette-role", *SEEDS, "decorative-gradient", "accent-stripe", "padded-counter",
            "js-color-literal"} <= dlr.switched_on(data)
    held = dlr.read_baseline(REPO_ROOT / str(dlr.parse_config(data)))
    assert not [key for key in held if not key.startswith("streamlit-")]  # the starter app's own debt is another profile


@needs_real_lint
def test_a_newly_vendored_unstaged_component_reads_the_tokens_it_declares(tmp_path: Path) -> None:
    app = repo(tmp_path / "app")
    static = "app/webapp/static"
    component = f"{REF}/controls/select-native"
    tokens = ("--control-h", "--hit-min", "--font-label", "--radius-md", "--input-bg", "--control-border",
              "--ink", "--muted")
    commit(app, {
        ".fleet.toml": FLEET + f'[vendored]\nselect-native = {{ src = "{component}", dest = "{component}" }}\n',
        "CLAUDE.md": f"## UX surface\n- design spec applies: yes\n- paths:\n  - {static}/**\n",
        f"{static}/index.html": "<!doctype html>\n",
        f"{static}/app.css": ":root { " + " ".join(f"{name}: 8px;" for name in tokens) + " }\n",
    })
    shutil.copytree(REPO_ROOT / component, app / component)  # as a re-vendor leaves it, before `git add`

    first = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "ratchets" / "design_lint_ratchet.py"), "--root", str(app),
         "--init"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, check=False,
        timeout=300)

    assert first.returncode == 0, first.stdout
    baseline = (app / ".ratchets" / "design-lint.json").read_text(encoding="utf-8")
    assert "--native-inset" not in baseline, baseline


def test_the_gate_script_and_the_runner_carry_the_stage() -> None:
    gate = (REPO_ROOT / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    assert 'Invoke-Stage "design lint ratchet"' in gate
    from scripts.ratchets import run_ratchets

    assert "design_lint" in run_ratchets.STAGES


def test_the_baseline_renders_sorted_and_reads_back(tmp_path: Path) -> None:
    entries = {"vendored: nav/x": Counter({"content ab": 1}), "contract: a": Counter({"b": 2, "a": 1})}
    path = tmp_path / "b.json"
    path.write_text(dlr.render_baseline(entries), encoding="utf-8")
    assert dlr.read_baseline(path) == entries
    assert path.read_text(encoding="utf-8").index("contract: a") < path.read_text(encoding="utf-8").index("vendored:")
