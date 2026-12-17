"""Tests for the conventions ratchet.

Three layers, mirroring `test_dead_code_ratchet.py`:

1. **Rules** on fixture sources: each rule fails by name on a seeded violation
   and passes on the compliant form, plus the scoping each rule relies on
   (test modules, platform branches, CLI modules, helpers, exempt markers).
2. **Ratchet behaviour** on throwaway git repos: every mode, and the "not
   confirmed" exit for anything that cannot be read through. A missing
   prerequisite is a hard failure, never `pytest.skip`.
3. **Self-adoption** -- this repo's own declaration and gate wiring.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ratchets import conventions_ratchet as cr
from src.no_window import NO_WINDOW
from tests._git_repo import git, write
from tests._ratchet_not_confirmed import (
    GIT_FAILURES,
    assert_unlistable_git_not_confirmed,
    assert_unreadable_file_not_confirmed,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
# Every rule but `subprocess-timeout`, whose own tests below enable it alone: the other rules' fixtures spawn
# without a `timeout=` and should stay about the rule they exercise.
ALL = cr.Config(cr.DEFAULT_BASELINE, tuple(r for r in cr.RULES if r != "subprocess-timeout"), (),
                cr.DEFAULT_PRINT_PATHS, ("src/secret_compare.py",), ("src/git_run.py",))
TIMEOUT = cr.Config(cr.DEFAULT_BASELINE, ("subprocess-timeout",))


def hits(src: str, path: str = "src/a.py", cfg: cr.Config = ALL) -> list[str]:
    """`rule:line` of every hit in one in-memory module."""
    return [f"{h.rule}:{h.line}" for h in cr.scan_source(src, path, cr.rules_for(path, cfg))]


# ------------------------------------------------------------------- config

def test_absent_or_disabled_table_is_not_enabled() -> None:
    assert cr.parse_config('layer = "x"\n') is None
    assert cr.parse_config("[conventions_ratchet]\nenabled = false\n") is None
    assert cr.parse_config("[conventions_ratchet]\n") is None  # opting in is explicit


def test_enabled_table_keeps_rule_order_and_defaults() -> None:
    cfg = cr.parse_config('[conventions_ratchet]\nenabled = true\nrules = ["no-drive-path", "no-window"]\n')
    assert cfg == cr.Config(cr.DEFAULT_BASELINE, ("no-window", "no-drive-path"))


def test_enabled_table_honours_every_key() -> None:
    cfg = cr.parse_config(
        '[conventions_ratchet]\nenabled = true\nbaseline = "b.json"\nrules = ["secret-compare", "git-wrapper"]\n'
        'exclude = ["src/gen/**"]\nprint_paths = ["lib/"]\nsecret_helpers = ["src/s.py"]\ngit_wrappers = ["src/g.py"]\n'
    )
    assert cfg == cr.Config("b.json", ("secret-compare", "git-wrapper"), ("src/gen/**",), ("lib/",),
                            ("src/s.py",), ("src/g.py",))


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("enabled = true\nrules = ['no-window']\nrule = []\n", id="typo-in-key"),
        pytest.param('enabled = "yes"\nrules = ["no-window"]\n', id="enabled-not-bool"),
        pytest.param("enabled = true\n", id="no-rules"),
        pytest.param("enabled = true\nrules = []\n", id="empty-rules"),
        pytest.param("enabled = true\nrules = ['no-windows']\n", id="unknown-rule"),
        pytest.param("enabled = true\nrules = ['secret-compare']\n", id="secret-compare-without-helper"),
        pytest.param("enabled = true\nrules = ['git-wrapper']\n", id="git-wrapper-without-wrapper"),
        pytest.param("enabled = true\nrules = ['no-window']\nbaseline = ''\n", id="empty-baseline"),
        pytest.param("enabled = true\nrules = ['no-window']\nexclude = 'x'\n", id="exclude-not-a-list"),
    ],
)
def test_malformed_table_fails_loud(body: str) -> None:
    with pytest.raises(cr.ConfigError):
        cr.parse_config("[conventions_ratchet]\n" + body)


# -------------------------------------------------------------------- rules

@pytest.mark.parametrize(
    ("rule", "bad", "good"),
    [
        pytest.param("no-window", "import subprocess\nsubprocess.run(['x'])\n",
                     "import subprocess\nsubprocess.run(['x'], creationflags=NO_WINDOW)\n", id="no-window"),
        pytest.param("logging-not-print", "print('hello')\n", "import logging\nlogging.info('hello')\n",
                     id="logging-not-print"),
        pytest.param("no-drive-path", "ROOT = 'E:/data/app'\n", "ROOT = os.environ['APP_ROOT']\n",
                     id="no-drive-path"),
        pytest.param("secret-compare", "import hmac\nok = hmac.compare_digest(a, b)\n",
                     "from src.secret_compare import equal\nok = equal(a, b)\n", id="secret-compare"),
        pytest.param("git-wrapper", "import subprocess\nsubprocess.run(['git', 'status'], creationflags=0)\n",
                     "from src.git_run import run_git\nrun_git(['status'])\n", id="git-wrapper"),
        pytest.param("no-pwsh-stub", "CMD = 'pwsh -File scripts/gate.ps1'\n",
                     "CMD = 'C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe -File scripts/gate.ps1'\n",
                     id="no-pwsh-stub"),
        pytest.param("no-constant-getter", "def get_block_size(path): return 512\n",
                     "def get_block_size(path): return os.stat(path).st_blksize\n", id="no-constant-getter"),
    ],
)
def test_each_rule_fails_by_name_on_a_violation_and_passes_the_compliant_form(rule: str, bad: str, good: str) -> None:
    assert hits(bad) == [f"{rule}:{len(bad.splitlines())}"]  # each seeded violation is on its last line
    assert hits(good) == []


def test_a_constant_getter_is_found_on_every_return_path_and_in_a_method() -> None:
    src = ("class Disk:\n"
           "    def get_block_size(self, path):\n"
           "        try:\n"
           "            if local():\n"
           "                return 512\n"
           "        except OSError:\n"
           "            pass\n"
           "        return 512\n")
    assert hits(src) == ["no-constant-getter:2"]


@pytest.mark.parametrize(
    "src",
    [
        pytest.param("def get_default():\n    return 1\n", id="parameterless"),
        pytest.param("class A:\n    def get_kind(self):\n        return 'a'\n", id="self-only"),
        pytest.param("def get_flag(path):\n    if path:\n        return 1\n    return 0\n", id="reads-its-argument"),
        pytest.param("def get_size(path):\n    return NAMED\n", id="returns-a-name"),
        pytest.param("def get_size(path):\n    log(path)\n", id="returns-nothing"),
        pytest.param("def size(path):\n    return 512\n", id="not-a-getter"),
        pytest.param("# no-constant-getter-exempt: a signature the framework fixes\n"
                     "def get_size(path):\n    return 512\n", id="reasoned-marker"),
    ],
)
def test_a_getter_that_reads_its_input_or_takes_none_passes(src: str) -> None:
    assert hits(src) == []


def test_test_modules_are_not_held_to_no_constant_getter() -> None:
    assert hits("def get_size(path):\n    return 512\n", path="tests/test_a.py") == []


def test_a_disabled_rule_reports_nothing() -> None:
    only_window = cr.Config(cr.DEFAULT_BASELINE, ("no-window",))
    assert hits("print('x')\nP = 'C:/x/y'\n", cfg=only_window) == []


@pytest.mark.parametrize(
    "src",
    [
        pytest.param("import subprocess as sp\nsp.Popen(['x'])\n", id="module-alias"),
        pytest.param("from subprocess import check_output\ncheck_output(['x'])\n", id="from-import"),
        pytest.param("import asyncio\nasync def f():\n    await asyncio.create_subprocess_exec('x')\n",
                     id="asyncio"),
    ],
)
def test_no_window_follows_import_aliases(src: str) -> None:
    assert [h.split(":")[0] for h in hits(src)] == ["no-window"]


def test_no_window_trusts_a_kwargs_splat_rather_than_guess() -> None:
    assert hits("import subprocess\nsubprocess.run(['x'], **opts)\n") == []


@pytest.mark.parametrize(
    "src",
    [
        pytest.param("if sys.platform == 'darwin':\n    subprocess.run(['open', p])\n", id="darwin-branch"),
        pytest.param("if sys.platform == 'win32':\n    os.startfile(p)\nelse:\n    subprocess.run(['xdg-open', p])\n",
                     id="else-of-windows"),
        pytest.param("if os.name != 'nt':\n    subprocess.run(['kill', p])\n", id="not-nt"),
        pytest.param("if platform.system() == 'Linux':\n    subprocess.run(['x'])\n", id="platform-system"),
        pytest.param("def f():\n    if sys.platform == 'win32':\n        return 1\n    subprocess.run(['xclip'])\n",
                     id="after-windows-early-return"),
    ],
)
def test_no_window_skips_branches_that_never_run_on_windows(src: str) -> None:
    assert hits("import os, sys, platform, subprocess\n" + src) == []


def test_no_window_still_reports_a_branch_that_may_run_on_windows() -> None:
    src = "import sys, subprocess\nif sys.platform != 'darwin':\n    subprocess.run(['x'])\n"
    assert hits(src) == ["no-window:3"]


def test_test_modules_are_held_to_no_window_only() -> None:
    src = "import subprocess, hmac\nsubprocess.run(['git', 'x'])\nP = 'C:/x/y'\nhmac.compare_digest(a, b)\n"
    for path in ("tests/test_x.py", "tests/_helpers.py", "src/pkg/tests/check.py", "conftest.py", "src/x_test.py"):
        assert hits(src, path) == ["no-window:2"], path


@pytest.mark.parametrize(
    "src",
    [
        pytest.param("import argparse\nprint('x')\n", id="argparse"),
        pytest.param("import click\nprint('x')\n", id="click"),
        pytest.param("def main():\n    print('x')\n\nif __name__ == '__main__':\n    main()\n", id="main-guard"),
        pytest.param("print('x', file=fh)\n", id="writes-to-a-file"),
        pytest.param("from rich import print\nprint('x')\n", id="print-shadowed"),
    ],
)
def test_logging_not_print_leaves_command_line_modules_and_file_writes_alone(src: str) -> None:
    assert hits(src) == []


def test_logging_not_print_covers_only_print_paths_and_not_cli_files() -> None:
    assert hits("print('x')\n", "scripts/tool.py") == []
    assert hits("print('x')\n", "src/cli.py") == []
    assert hits("print('x')\n", "app/cli/run.py") == []
    assert hits("print('x')\n", "src/__main__.py") == []
    assert hits("print('x', file=sys.stderr)\n", "app/views/home.py") == ["logging-not-print:1"]


@pytest.mark.parametrize(
    "literal",
    ["C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe", r"C:\\Program Files\\Git\\bin\\git.exe",
     "C:/ProgramData/pip/pip.ini", "C:\\", "D:/", "C:", "http://host/c:/x", "see E:/x"],
)
def test_no_drive_path_allows_system_folders_drive_roots_and_non_leading_drives(literal: str) -> None:
    assert hits(f"P = {literal!r}\n") == []


def test_no_drive_path_ignores_docstrings_but_not_f_strings() -> None:
    assert hits('"""Writes to E:/data by default."""\n') == []
    assert hits("P = f'D:/out/{name}'\n") == ["no-drive-path:1"]


def test_helpers_and_wrappers_may_do_what_everyone_else_may_not() -> None:
    assert hits("import hmac\nhmac.compare_digest(a, b)\n", "src/secret_compare.py") == []
    assert hits("import subprocess\nsubprocess.run(['git', 'x'], creationflags=0)\n", "src/git_run.py") == []
    assert hits("from secrets import compare_digest\ncompare_digest(a, b)\n") == ["secret-compare:2"]
    assert hits("import subprocess\nsubprocess.run('git status', creationflags=0)\n") == ["git-wrapper:2"]
    assert hits("import subprocess\nsubprocess.run([r'C:\\\\Tools\\\\git.exe', 'x'], creationflags=0)\n") == [
        "git-wrapper:2", "no-drive-path:2"]


def test_an_exempt_marker_needs_the_rule_and_a_reason() -> None:
    call = "subprocess.run(['x'])"
    assert hits(f"import subprocess\n{call}  # no-window-exempt: deliberately visible console\n") == []
    assert hits(f"import subprocess\n# no-window-exempt: POSIX-only helper,\n# called from the mac installer\n{call}\n") == []
    assert hits(f"import subprocess\n{call}  # no-window-exempt\n") == ["no-window:2"], "a bare marker exempts nothing"
    assert hits(f"import subprocess\n{call}  # git-wrapper-exempt: wrong rule\n") == ["no-window:2"]


def test_a_file_that_does_not_parse_is_not_confirmed() -> None:
    with pytest.raises(cr.NotConfirmed, match="does not parse"):
        cr.scan_source(b"def broken(:\n", "src/a.py", frozenset(cr.RULES))


# -------------------------------------------------------- subprocess-timeout

def timeout_hits(src: str, path: str = "src/a.py") -> list[str]:
    return hits(src, path, TIMEOUT)


@pytest.mark.parametrize("call", ["run", "call", "check_call", "check_output"])
def test_a_blocking_subprocess_call_without_a_timeout_fails_and_with_one_passes(call: str) -> None:
    assert timeout_hits(f"import subprocess\nsubprocess.{call}(['x'])\n") == ["subprocess-timeout:2"]
    assert timeout_hits(f"import subprocess\nsubprocess.{call}(['x'], timeout=30)\n") == []


def test_a_kwargs_splat_may_carry_the_timeout_so_it_is_a_miss_not_a_hit() -> None:
    assert timeout_hits("import subprocess\nsubprocess.run(['x'], **opts)\n") == []


def test_popen_and_the_async_spawns_are_never_a_subprocess_timeout_hit() -> None:
    src = ("import asyncio, subprocess\nsubprocess.Popen(['x'])\n"
           "async def f():\n    await asyncio.create_subprocess_exec('x')\n"
           "    await asyncio.create_subprocess_shell('x')\n")
    assert timeout_hits(src) == []


@pytest.mark.parametrize(
    "src",
    [
        pytest.param("import subprocess as sp\nsp.run(['x'])\n", id="module-alias"),
        pytest.param("from subprocess import check_output\ncheck_output(['x'])\n", id="from-import"),
        pytest.param("from subprocess import run as go\ngo(['x'])\n", id="from-import-alias"),
    ],
)
def test_subprocess_timeout_follows_import_aliases(src: str) -> None:
    assert [h.split(":")[0] for h in timeout_hits(src)] == ["subprocess-timeout"]


def test_a_subprocess_timeout_exempt_marker_needs_the_rule_and_a_reason() -> None:
    call = "subprocess.run(['x'])"
    assert timeout_hits(f"import subprocess\n{call}  # subprocess-timeout-exempt: foreground runner\n") == []
    assert timeout_hits(f"import subprocess\n# subprocess-timeout-exempt: blocks for the child's life\n{call}\n") == []
    assert timeout_hits(f"import subprocess\n{call}  # subprocess-timeout-exempt\n") == ["subprocess-timeout:2"]
    assert timeout_hits(f"import subprocess\n{call}  # no-window-exempt: wrong rule\n") == ["subprocess-timeout:2"]


def test_subprocess_timeout_is_opt_in_and_test_modules_are_not_held_to_it() -> None:
    src = "import subprocess\nsubprocess.run(['x'])\n"
    assert hits(src, cfg=cr.Config(cr.DEFAULT_BASELINE, ("no-window",))) == ["no-window:2"]
    for path in ("tests/test_x.py", "conftest.py", "src/x_test.py"):
        assert timeout_hits(src, path) == [], path


def test_subprocess_timeout_is_independent_of_no_window() -> None:
    both = cr.Config(cr.DEFAULT_BASELINE, ("no-window", "subprocess-timeout"))
    src = "import subprocess\nsubprocess.run(['x'], creationflags=0)\nsubprocess.run(['x'], timeout=5)\n"
    assert hits(src, cfg=both) == ["subprocess-timeout:2", "no-window:3"]


# ------------------------------------------------------- password-input-vendored

_BESPOKE_MODAL = """<div id="loginOverlay" class="login-overlay" hidden>
  <form id="loginForm" class="login-card">
    <h2>Sign in</h2>
    <input id="loginPassword" type="password" autocomplete="current-password">
    <button type="submit">Unlock</button>
  </form>
</div>
"""


def web_hits(src: str, path: str = "app/webapp/static/index.html", cfg: cr.Config = ALL) -> list[str]:
    """`rule:line` of every hit in one in-memory web file."""
    return [f"{h.rule}:{h.line}" for h in cr.scan_web(src, path, cr.rules_for(path, cfg))]


def test_a_bespoke_password_modal_fails() -> None:
    assert web_hits(_BESPOKE_MODAL) == ["password-input-vendored:4"]


@pytest.mark.parametrize(
    "line",
    [
        pytest.param("<input type='password'>", id="single-quoted"),
        pytest.param("<input TYPE=password name=p>", id="unquoted"),
        pytest.param("el.type = 'password';", id="js-property"),
        pytest.param("h('input', { type: \"password\" })", id="js-object"),
        pytest.param("el.setAttribute('type', 'password');", id="set-attribute"),
        pytest.param("const t = `<input type=\"password\">`;", id="template-markup"),
    ],
)
def test_every_spelling_of_a_password_input_is_a_hit(line: str) -> None:
    assert web_hits(line, "app/webapp/static/js/login.js") == ["password-input-vendored:1"]


@pytest.mark.parametrize(
    "line",
    [
        pytest.param("<input type=\"password-hint\">", id="longer-word"),
        pytest.param("<input type=\"text\" placeholder=\"password\">", id="placeholder"),
        pytest.param("const label = 'Password';", id="plain-word"),
    ],
)
def test_a_line_that_only_mentions_passwords_is_not_a_hit(line: str) -> None:
    assert web_hits(line) == []


def test_the_vendored_component_tests_and_python_are_not_held_to_the_rule() -> None:
    assert web_hits(_BESPOKE_MODAL, "app/webapp/static/_vendored/sign-in/sign-in.js") == []
    assert web_hits(_BESPOKE_MODAL, "_vendored/sign-in/sign-in.js") == []
    assert web_hits(_BESPOKE_MODAL, "app/webapp/static/_vendored/security-settings/security-settings.js") == []
    assert web_hits(_BESPOKE_MODAL, "static/_vendored/security-settings/x.html") == []
    assert web_hits(_BESPOKE_MODAL, "tests/e2e/fixtures/login.html") == []
    assert web_hits(_BESPOKE_MODAL, "app/webapp/static/_vendored/sign-in-old/x.html") == [
        "password-input-vendored:4"], "only the components' own folders are exempt"
    assert web_hits(_BESPOKE_MODAL, "app/webapp/static/_vendored/security/x.html") == ["password-input-vendored:4"]
    assert hits('HTML = \'<input type="password">\'\n') == [], "the rule reads web files, not Python"
    assert cr.in_scope("app/webapp/static/index.html", ALL, ())
    assert not cr.in_scope("docs/sign-in.txt", ALL, ())


def test_the_web_rule_is_opt_in_and_the_python_rules_never_read_web_files() -> None:
    python_only = cr.Config(cr.DEFAULT_BASELINE, ("no-window", "no-drive-path"))
    assert web_hits(_BESPOKE_MODAL, cfg=python_only) == []
    assert web_hits("const ROOT = 'E:/data/app';\n", "app/webapp/static/app.js") == []


def test_a_web_exempt_marker_needs_the_rule_and_a_reason() -> None:
    field = '<input type="password" name="pc-password">'
    reason = "types into the remote PC's page, not this app's own sign-in"
    assert web_hits(f"<!-- password-input-vendored-exempt: {reason} -->\n{field}\n") == []
    assert web_hits(f"// password-input-vendored-exempt: {reason}\nel.type = 'password';\n", "a/b.js") == []
    assert web_hits(f"/*\n * password-input-vendored-exempt: {reason}\n */\nel.type = 'password';\n", "a/b.js") == []
    assert web_hits(f"{field} <!-- password-input-vendored-exempt: {reason} -->\n") == []
    assert web_hits(f"<!-- password-input-vendored-exempt -->\n{field}\n") == [
        "password-input-vendored:2"], "a bare marker exempts nothing"
    assert web_hits(f"<!-- no-window-exempt: wrong rule -->\n{field}\n") == ["password-input-vendored:2"]
    assert web_hits(f"<!-- password-input-vendored-exempt: {reason} -->\n<p>gap</p>\n{field}\n") == [
        "password-input-vendored:3"], "the marker covers only the line right below its comment block"
    with pytest.raises(cr.NotConfirmed, match="does not parse"):
        cr.scan_source(b"x = 'caf\xe9'\n", "src/latin.py", frozenset())


# ------------------------------------------------------------- nav-standalone-head

_NAV_LINK = '<link rel="stylesheet" href="/static/_vendored/nav/nav-tabs.css?v=1">'
_STANDALONE_HEAD = (
    '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=auto">\n'
    '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">\n'
)
_COVER_HEAD = (
    '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
    '<meta name="apple-mobile-web-app-status-bar-style" content="default">\n'
)


def test_a_nav_page_with_the_standalone_head_passes() -> None:
    assert web_hits(f"<head>\n{_STANDALONE_HEAD}{_NAV_LINK}\n</head>\n") == []


def test_a_nav_page_with_the_cover_head_fails_on_both_metas() -> None:
    assert web_hits(f"<head>\n{_COVER_HEAD}{_NAV_LINK}\n</head>\n") == [
        "nav-standalone-head:2", "nav-standalone-head:3"]


def test_a_nav_page_missing_the_metas_fails_at_the_stylesheet() -> None:
    assert web_hits(f"<head>\n{_NAV_LINK}\n</head>\n") == ["nav-standalone-head:2", "nav-standalone-head:2"]


def test_the_head_is_owed_only_by_a_page_that_links_the_nav() -> None:
    assert web_hits(f"<head>\n{_COVER_HEAD}</head>\n") == []
    nav_off = cr.Config(cr.DEFAULT_BASELINE, ("password-input-vendored",))
    assert web_hits(f"<head>\n{_COVER_HEAD}{_NAV_LINK}\n</head>\n", cfg=nav_off) == []


def test_a_multi_line_meta_and_spacing_are_read() -> None:
    head = ('<meta name="viewport"\n      content="width=device-width, viewport-fit = auto">\n'
            "<meta content='black-translucent' name='apple-mobile-web-app-status-bar-style'>\n")
    assert web_hits(f"{head}{_NAV_LINK}\n") == [], "spacing around = and attribute order do not matter"
    wrapped = '<meta name="viewport"\n      content="width=device-width, viewport-fit=cover">\n'
    status = '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">\n'
    assert web_hits(f"{wrapped}{status}{_NAV_LINK}\n") == ["nav-standalone-head:1"]


def test_a_nav_head_exempt_marker_needs_a_reason() -> None:
    reason = "a browser-only debug page, never installed"
    page = f"<!-- nav-standalone-head-exempt: {reason} -->\n{_COVER_HEAD}{_NAV_LINK}\n"
    assert web_hits(page) == ["nav-standalone-head:3"], "the marker covers only the line right below it"
    bare = f"<!-- nav-standalone-head-exempt -->\n{_COVER_HEAD}{_NAV_LINK}\n"
    assert web_hits(bare) == ["nav-standalone-head:2", "nav-standalone-head:3"]


# ------------------------------------------------------------- login-lockout

_ROUTER = "from fastapi import APIRouter\n\nrouter = APIRouter()\n"
_GUARDED_BODY = (
    "    wait = request.app.state.login_lockout.retry_after(request.client.host)\n"
    "    if wait > 0:\n        raise HTTPException(429, headers=retry_after_header(wait))\n"
)


def login_hits(src: str, path: str = "app/webapp/routers/auth.py") -> list[str]:
    return [f"{h.rule}:{h.line}" for h in cr.scan_source(src, path, cr.rules_for(path, ALL))]


def test_a_login_route_in_a_module_without_the_lockout_fails() -> None:
    src = _ROUTER + "\n@router.post('/api/login')\nasync def login(request):\n    return {}\n"
    found = cr.scan_source(src, "app/a.py", cr.rules_for("app/a.py", ALL))
    assert [(h.rule, h.line) for h in found] == [("login-lockout", 5)]
    assert "does not import login_lockout" in found[0].message


def test_a_login_route_that_imports_the_lockout_but_never_checks_it_fails() -> None:
    src = ("from src.login_lockout import LoginLockout\n" + _ROUTER
           + "\n@router.post('/api/login')\nasync def login(request):\n    return {}\n")
    found = cr.scan_source(src, "app/a.py", cr.rules_for("app/a.py", ALL))
    assert [(h.rule, h.line) for h in found] == [("login-lockout", 6)]
    assert "never calls retry_after()" in found[0].message


@pytest.mark.parametrize(
    "imports",
    [
        pytest.param("from src.login_lockout import LoginLockout, retry_after_header\n", id="from-module"),
        pytest.param("import src.login_lockout as ll\n", id="module-alias"),
        pytest.param("from src import login_lockout\n", id="from-package"),
        pytest.param("from app.webapp.login_lockout import retry_after_header\n", id="other-dest"),
    ],
)
def test_a_guarded_login_route_passes(imports: str) -> None:
    src = imports + _ROUTER + "\n@router.post('/api/login')\nasync def login(request):\n" + _GUARDED_BODY
    assert login_hits(src) == []


@pytest.mark.parametrize(
    "decorator",
    [
        pytest.param("@router.post('/api/login')", id="api"),
        pytest.param("@admin.post('/admin/api/login')", id="admin-sub-app"),
        pytest.param("@app.post(path='/login/')", id="path-keyword-trailing-slash"),
        pytest.param("@router.post('/api/login', status_code=200)", id="extra-kwargs"),
    ],
)
def test_every_spelling_of_a_login_post_route_is_seen(decorator: str) -> None:
    src = _ROUTER + f"\n{decorator}\ndef login(request):\n    return {{}}\n"
    assert login_hits(src) == ["login-lockout:5"]


@pytest.mark.parametrize(
    "decorator",
    [
        pytest.param("@router.get('/api/login')", id="get"),
        pytest.param("@router.post('/api/logout')", id="logout"),
        pytest.param("@router.post('/api/login/status')", id="login-sub-path"),
        pytest.param("@router.post('/api/user-login-hint')", id="longer-word"),
        pytest.param("@router.post(LOGIN_PATH)", id="computed-path"),
    ],
)
def test_routes_that_take_no_password_are_not_hits(decorator: str) -> None:
    src = _ROUTER + f"\n{decorator}\ndef handler(request):\n    return {{}}\n"
    assert login_hits(src) == []


def test_a_login_exempt_marker_needs_a_reason_and_tests_are_not_held_to_the_rule() -> None:
    route = "@router.post('/api/login')\nasync def login(request):\n    return {}\n"
    reason = "# login-lockout-exempt: the hub's lock-out sits in its auth middleware\n"
    assert login_hits(_ROUTER + reason + route) == []
    assert login_hits(_ROUTER + "# login-lockout-exempt\n" + route) == ["login-lockout:5"]
    assert login_hits(_ROUTER + route, "tests/test_auth.py") == []


def test_the_login_rule_is_opt_in() -> None:
    src = _ROUTER + "\n@router.post('/api/login')\nasync def login(request):\n    return {}\n"
    only_window = cr.Config(cr.DEFAULT_BASELINE, ("no-window",))
    assert cr.scan_source(src, "app/a.py", cr.rules_for("app/a.py", only_window)) == []


# -------------------------------------------------------------- no-pwsh-stub

_ABS_PS = "C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"


def text_hits(src: str, path: str = "README.md", cfg: cr.Config = ALL) -> list[str]:
    """`rule:line` of every hit in one in-memory text (non-Python) file."""
    return [f"{h.rule}:{h.line}" for h in cr.scan_text(src, path, cr.rules_for(path, cfg))]


@pytest.mark.parametrize(
    ("path", "src"),
    [
        pytest.param("README.md", "Run `pwsh -File scripts/verify-before-ship.ps1` before shipping.\n", id="md-file"),
        pytest.param("docs/verification.md", "pwsh -NoProfile -Command ./gate.ps1\n", id="md-noprofile"),
        pytest.param("scripts/run.ps1", "& pwsh -Command Get-Date\n", id="ps1-call-operator"),
        pytest.param("tray.bat", "start /b pwsh.exe -File x.ps1\n", id="bat-exe"),
        pytest.param("tray.cmd", "PWSH -File x.ps1\n", id="cmd-upper-case"),
        pytest.param(".fleet.toml", '[verify]\nboot = "pwsh -File scripts/boot.ps1"\n', id="toml-value"),
        pytest.param("claude.json", '{"command": "pwsh -File hook.ps1"}\n', id="json-value"),
        pytest.param(".github/workflows/ci.yml", "      - run: pwsh -File gate.ps1\n", id="yml-run"),
        pytest.param("ci.yaml", "run: pwsh --version\n", id="yaml-long-switch"),
        pytest.param("README.md", 'cmd = ["pwsh", "-File", "x.ps1"]\n', id="argv-list"),
        pytest.param("README.md", "args = ['pwsh.exe' , '-NoProfile']\n", id="argv-list-exe"),
        pytest.param("README.md", 'run(("pwsh", "-File", "x.ps1"))\n', id="argv-tuple"),
    ],
)
def test_pwsh_as_a_command_is_a_hit_in_every_text_format(path: str, src: str) -> None:
    assert text_hits(src, path)[-1].startswith("no-pwsh-stub:")
    assert len(text_hits(src, path)) == 1


@pytest.mark.parametrize(
    "line",
    [
        pytest.param(f"& {_ABS_PS} -File x.ps1", id="absolute-windows-powershell"),
        pytest.param('"C:/Program Files/PowerShell/7/pwsh.exe" -File x.ps1', id="absolute-real-install"),
        pytest.param("/usr/local/bin/pwsh -File x.ps1", id="absolute-posix"),
        pytest.param("      shell: pwsh", id="actions-shell-key"),
        pytest.param("Never use the 0-byte `pwsh` stub.", id="prose-without-a-switch"),
        pytest.param("shutil.which('pwsh')", id="lookup"),
        pytest.param("my-pwsh -File x", id="longer-name"),
        pytest.param("pwshell -File x", id="longer-word"),
        pytest.param('NESTED_SHELLS = {"bash", "sh", "pwsh", "cmd"}', id="shell-name-set"),
        pytest.param('names = ["bash", "pwsh", "cmd"]', id="shell-name-list"),
    ],
)
def test_the_absolute_path_and_prose_that_only_names_the_stub_are_not_hits(line: str) -> None:
    assert text_hits(line + "\n") == []


def test_pwsh_in_a_python_string_or_comment_is_a_hit_and_other_rules_still_run() -> None:
    src = "import subprocess\n# restart: pwsh -File x.ps1\nsubprocess.run(['pwsh', '-File', 'x.ps1'])\n"
    assert hits(src) == ["no-pwsh-stub:2", "no-pwsh-stub:3", "no-window:3"]


def test_a_pwsh_exempt_marker_needs_a_reason_on_the_line_or_the_line_above() -> None:
    reason = "names the stub to forbid it"
    bad = "Never run `pwsh -File x.ps1`."
    assert text_hits(f"{bad} <!-- no-pwsh-stub-exempt: {reason} -->\n") == []
    assert text_hits(f"<!-- no-pwsh-stub-exempt: {reason} -->\n{bad}\n") == []
    assert text_hits(f"# no-pwsh-stub-exempt: {reason}\nx = 'pwsh -File a'\n", "run.ps1") == []
    assert text_hits(f"<!-- no-pwsh-stub-exempt -->\n{bad}\n") == ["no-pwsh-stub:2"], "a bare marker exempts nothing"
    assert text_hits(f"<!-- no-window-exempt: {reason} -->\n{bad}\n") == ["no-pwsh-stub:2"], "wrong rule"
    assert text_hits(f"<!-- no-pwsh-stub-exempt: {reason} -->\n\n{bad}\n") == ["no-pwsh-stub:3"], "a gap ends it"
    assert text_hits(f"{bad}\n{bad} <!-- no-pwsh-stub-exempt: {reason} -->\n") == ["no-pwsh-stub:1"]
    assert text_hits(f"{bad} <!-- no-pwsh-stub-exempt: {reason} -->\n{bad}\n") == [
        "no-pwsh-stub:2"], "a marker covers its own hit, not the next hit"


def test_the_pwsh_rule_is_opt_in_and_test_folders_and_other_text_are_not_held_to_it() -> None:
    other = cr.Config(cr.DEFAULT_BASELINE, ("no-window",))
    assert text_hits("pwsh -File x\n", cfg=other) == []
    assert not cr.in_scope("README.md", other, ()), "text files are read only when a text rule is on"
    assert cr.in_scope("README.md", ALL, ())
    assert cr.in_scope("scripts/run.bat", ALL, ())
    assert not cr.in_scope("notes.txt", ALL, ())
    assert text_hits("pwsh -File x\n", "tests/e2e/fixtures/gate.md") == []
    assert hits("X = 'pwsh -File x'\n", "tests/test_x.py") == []
    assert not cr.in_scope("docs/vendor/README.md", ALL, ("docs/vendor",)), "a vendored copy's debt is its source's"


def test_a_baseline_file_is_never_read_for_pwsh() -> None:
    assert not cr.in_scope(".dead-code-ratchet-baseline.json", ALL, ())
    assert not cr.in_scope(".conventions-ratchet-baseline.json", ALL, ())
    assert not cr.in_scope(".ratchets/dead-code.json", ALL, ())
    assert not cr.in_scope("state/custom-baseline-name.json", cr.Config("state/custom-baseline-name.json", cr.RULES), ())


# ------------------------------------------------------- ratchet on a git repo

@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A throwaway git repo with two rules on and one baselined drive path."""
    git(tmp_path, "init", "-q")
    (tmp_path / ".fleet.toml").write_text(
        '[conventions_ratchet]\nenabled = true\nrules = ["no-window", "no-drive-path"]\n', encoding="utf-8"
    )
    write(tmp_path, "src/a.py", "ROOT = 'E:/old/data'\n")
    return tmp_path


def run_mode(root: Path, *, init: bool = False, update: bool = False, allow: bool = False) -> int:
    return cr.run(root, init=init, update=update, allow_additions=allow)


def baseline_text(root: Path) -> str:
    return (root / cr.DEFAULT_BASELINE).read_text(encoding="utf-8")


def test_init_records_real_counts_and_never_overwrites(repo: Path) -> None:
    assert run_mode(repo, init=True) == cr.EXIT_PASS
    assert '{"key": "src/a.py", "counts": {"no-drive-path": 1}}' in baseline_text(repo)
    assert run_mode(repo, init=True) == cr.EXIT_CONFIG


def test_unchanged_tree_passes(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_mode(repo, init=True)
    assert run_mode(repo) == cr.EXIT_PASS
    assert "PASS (1 baselined hit(s) in 1 file(s), none new; rules: no-window, no-drive-path, static-mount)" in capsys.readouterr().out


def test_a_new_violation_fails_by_rule_file_and_line(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_mode(repo, init=True)
    write(repo, "src/b.py", "import subprocess\n\nsubprocess.Popen(['tool'])\n")
    capsys.readouterr()
    assert run_mode(repo) == cr.EXIT_RISE
    out = capsys.readouterr().out
    assert "src/b.py: [no-window] 1 hit(s), baseline 0:" in out
    assert "src/b.py:3: [no-window] `subprocess.Popen(...)` passes no creationflags=" in out


def test_a_second_violation_of_a_baselined_rule_in_the_same_file_fails(repo: Path) -> None:
    run_mode(repo, init=True)
    write(repo, "src/a.py", "ROOT = 'E:/old/data'\nOUT = 'E:/old/out'\n")
    assert run_mode(repo) == cr.EXIT_RISE


def test_a_fixed_violation_passes_with_a_shrink_hint(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_mode(repo, init=True)
    write(repo, "src/a.py", "import os\nROOT = os.environ['ROOT']\n")
    assert run_mode(repo) == cr.EXIT_PASS
    assert "1 baselined hit(s) are gone" in capsys.readouterr().out


def test_update_baseline_shrinks_only(repo: Path) -> None:
    run_mode(repo, init=True)
    write(repo, "src/a.py", "ROOT = None\n")
    assert run_mode(repo, update=True) == cr.EXIT_PASS
    assert '"entries": []' in baseline_text(repo)
    write(repo, "src/b.py", "P = 'D:/x/y'\n")
    assert run_mode(repo, update=True) == cr.EXIT_RISE
    assert "src/b.py" not in baseline_text(repo), "a refused update writes nothing"


def test_allow_additions_adds_to_the_baseline(repo: Path) -> None:
    run_mode(repo, init=True)
    write(repo, "src/b.py", "P = 'D:/x/y'\n")
    assert run_mode(repo, update=True, allow=True) == cr.EXIT_PASS
    assert '{"key": "src/b.py", "counts": {"no-drive-path": 1}}' in baseline_text(repo)
    assert run_mode(repo) == cr.EXIT_PASS


def test_missing_baseline_fails_instead_of_passing(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_mode(repo) == cr.EXIT_RISE
    assert "baseline .ratchets/conventions.json is missing" in capsys.readouterr().out


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        '{"version": 9, "entries": []}',
        '{"version": 1, "entries": [{"key": "a"}]}',
        '{"version": 1, "entries": [{"key": "a", "counts": {"no-such-rule": 1}}]}',
        '{"version": 1, "entries": [{"key": "a", "counts": {"no-window": 0}}]}',
    ],
)
def test_unreadable_baseline_exits_two(repo: Path, text: str) -> None:
    (repo / cr.DEFAULT_BASELINE).parent.mkdir(exist_ok=True)
    (repo / cr.DEFAULT_BASELINE).write_text(text, encoding="utf-8")
    assert run_mode(repo) == cr.EXIT_CONFIG


def test_disabled_or_absent_stage_exits_zero_and_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / ".fleet.toml").write_text('layer = "x"\n', encoding="utf-8")
    assert run_mode(tmp_path) == cr.EXIT_PASS
    assert "not enabled" in capsys.readouterr().out
    assert run_mode(tmp_path, init=True) == cr.EXIT_CONFIG


def test_excluded_and_vendored_files_are_not_scanned(repo: Path) -> None:
    run_mode(repo, init=True)
    write(repo, "src/vend/x.py", "P = 'D:/x/y'\n")
    write(repo, "src/gen/y.py", "P = 'D:/x/y'\n")
    (repo / ".fleet.toml").write_text(
        '[conventions_ratchet]\nenabled = true\nrules = ["no-drive-path"]\nexclude = ["src/gen/**"]\n'
        '[vendored]\nx = { dest = "src/vend/" }\n',
        encoding="utf-8",
    )
    assert run_mode(repo) == cr.EXIT_PASS


def test_a_bespoke_password_modal_fails_the_gate_beyond_its_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    git(tmp_path, "init", "-q")
    (tmp_path / ".fleet.toml").write_text(
        '[conventions_ratchet]\nenabled = true\nrules = ["password-input-vendored"]\n', encoding="utf-8"
    )
    write(tmp_path, "app/webapp/static/index.html", _BESPOKE_MODAL)
    write(tmp_path, "app/webapp/static/_vendored/sign-in/sign-in.js", "el.type = 'password';\n")
    assert run_mode(tmp_path, init=True) == cr.EXIT_PASS
    assert baseline_text(tmp_path).count('"password-input-vendored": 1') == 1, "today's app is baselined, the component is not"
    assert run_mode(tmp_path) == cr.EXIT_PASS

    write(tmp_path, "app/webapp/static/settings.html", _BESPOKE_MODAL)
    capsys.readouterr()
    assert run_mode(tmp_path) == cr.EXIT_RISE
    assert ("app/webapp/static/settings.html:4: [password-input-vendored] password input outside the vendored "
            "password components (_vendored/sign-in/, _vendored/security-settings/)") in capsys.readouterr().out


def test_no_baseline_is_ever_read_as_evidence(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_mode(repo, init=True)
    git(repo, "add", "-f", cr.DEFAULT_BASELINE)
    write(repo, ".dead-code-ratchet-baseline.json", '{"note": "E:/old/data subprocess.run([\'x\'])"}\n')
    write(repo, "notes.txt", "C:/Users/sample\n")
    capsys.readouterr()
    assert run_mode(repo) == cr.EXIT_PASS
    assert "PASS (1 baselined hit(s) in 1 file(s), none new" in capsys.readouterr().out
    assert run_mode(repo, update=True) == cr.EXIT_PASS
    assert '{"key": "src/a.py", "counts": {"no-drive-path": 1}}' in baseline_text(repo)


def test_a_pwsh_command_in_a_new_text_file_fails_the_gate_beyond_its_baseline(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    git(tmp_path, "init", "-q")
    write(tmp_path, ".fleet.toml", '[conventions_ratchet]\nenabled = true\nrules = ["no-pwsh-stub"]\n')
    write(tmp_path, "README.md", f"Gate: `{_ABS_PS} -File scripts/gate.ps1`\n")
    assert run_mode(tmp_path, init=True) == cr.EXIT_PASS
    assert run_mode(tmp_path) == cr.EXIT_PASS
    write(tmp_path, "docs/verification.md", "Gate: `pwsh -File scripts/gate.ps1`\n")
    write(tmp_path, "tests/fixture.md", "pwsh -File x\n")
    capsys.readouterr()
    assert run_mode(tmp_path) == cr.EXIT_RISE
    out = capsys.readouterr().out
    assert "docs/verification.md:1: [no-pwsh-stub] `pwsh` is a 0-byte stub" in out
    assert "tests/fixture.md" not in out
    assert run_mode(tmp_path, update=True, allow=True) == cr.EXIT_PASS
    assert '{"key": "docs/verification.md", "counts": {"no-pwsh-stub": 1}}' in baseline_text(tmp_path)
    assert "README.md" not in baseline_text(tmp_path), "the compliant form is never baselined"
    assert run_mode(tmp_path) == cr.EXIT_PASS


# ------------------------------------------------------- not confirmed

@pytest.mark.parametrize(
    ("body", "says"),
    [
        pytest.param(b"def broken(:\n", "does not parse (line 1)", id="syntax"),
        pytest.param(b"x = 'caf\xe9'\n", "does not parse", id="not-utf8"),
    ],
)
def test_a_module_that_does_not_parse_is_not_confirmed_in_every_mode(
    repo: Path, body: bytes, says: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert_unreadable_file_not_confirmed(
        cr, run_mode, repo, "src/bad.py", body, says, capsys
    )


@pytest.mark.parametrize(("var", "value", "says"), GIT_FAILURES)
def test_git_that_cannot_list_the_tree_is_not_confirmed(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], var: str, value: str, says: str
) -> None:
    assert_unlistable_git_not_confirmed(
        cr, run_mode, repo, monkeypatch, capsys, var, value, says
    )


def test_a_ratchet_vendored_without_its_readers_is_not_confirmed(tmp_path: Path) -> None:
    alone = tmp_path / "scripts" / "conventions_ratchet.py"
    alone.parent.mkdir()
    shutil.copyfile(REPO_ROOT / "scripts" / "ratchets" / "conventions_ratchet.py", alone)
    done = subprocess.run([sys.executable, "-P", str(alone)], capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONUTF8": "1"}, creationflags=NO_WINDOW, timeout=60, check=False)
    assert done.returncode == cr.EXIT_NOT_CONFIRMED
    assert "conventions_readers.py is missing beside this script" in done.stdout
    for sibling in ("conventions_readers.py", "conventions_state.py", "ratchet_baseline.py"):
        shutil.copyfile(REPO_ROOT / "scripts" / "ratchets" / sibling, alone.with_name(sibling))
    again = subprocess.run([sys.executable, "-P", str(alone), "--root", str(tmp_path)], capture_output=True, text=True,
                           encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"}, creationflags=NO_WINDOW,
                           timeout=60, check=False)
    assert again.returncode == cr.EXIT_CONFIG  # it ran: there is no .fleet.toml to read


def test_main_rejects_allow_additions_without_update(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cr.main(["--allow-additions"])
    assert exc.value.code == 2
    assert "--allow-additions" in capsys.readouterr().err


# ------------------------------------------------------------ self-adoption

def test_scaffold_adopts_the_stage_and_commits_a_parseable_baseline() -> None:
    cfg, _ = cr.load_config(REPO_ROOT)
    assert cfg is not None, "the scaffold adopts its own stage first"
    assert (REPO_ROOT / cfg.baseline).is_file()
    cr.read_baseline(REPO_ROOT / cfg.baseline)


def test_scaffold_holds_itself_to_the_pooled_http_must_use_entry() -> None:
    cfg, _ = cr.load_config(REPO_ROOT)
    assert cfg is not None
    assert "must-use" in cfg.rules
    assert any("requests.get" in e.calls and e.helper == ("src/pooled_http.py",) for e in cfg.must_use)


def test_gate_runs_the_stage_after_the_dead_code_ratchet_and_before_mypy() -> None:
    text = (REPO_ROOT / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    before, stage, mypy = (
        text.index(s) for s in ('Invoke-Stage "dead code ratchet"', 'Invoke-Stage "conventions ratchet"',
                                'Invoke-Stage "mypy')
    )
    assert before < stage < mypy
    assert "scripts/ratchets/conventions_ratchet.py" in text


def test_the_script_is_catalogued_so_it_is_mypy_gated_and_drift_checked() -> None:
    from scripts.vendored_catalog import load_catalog

    catalog = load_catalog(REPO_ROOT)
    assert catalog["conventions_ratchet"] == {"src": "scripts/ratchets/conventions_ratchet.py"}
    assert catalog["conventions_readers"] == {"src": "scripts/ratchets/conventions_readers.py"}
    assert catalog["conventions_state"] == {"src": "scripts/ratchets/conventions_state.py"}
    assert catalog["conventions_hub"] == {"src": "scripts/ratchets/conventions_hub.py"}


def test_every_rule_is_documented_with_the_line_it_enforces() -> None:
    doc = (REPO_ROOT / "docs" / "conventions-ratchet.md").read_text(encoding="utf-8")
    for rule in cr.RULES:
        assert f"### `{rule}`" in doc, f"docs/conventions-ratchet.md has no section for {rule}"


def test_an_untracked_file_with_a_violation_fails(repo: Path) -> None:
    run_mode(repo, init=True)
    write(repo, "src/b.py", "import subprocess\n\nsubprocess.Popen(['tool'])\n", track=False)
    assert run_mode(repo) == cr.EXIT_RISE


def test_an_ignored_file_is_still_skipped(repo: Path) -> None:
    run_mode(repo, init=True)
    write(repo, ".gitignore", "src/ignored.py\n")
    write(repo, "src/ignored.py", "import subprocess\n\nsubprocess.Popen(['tool'])\n", track=False)
    assert run_mode(repo) == cr.EXIT_PASS


def test_the_module_docstring_names_every_exemption_the_scanner_applies() -> None:
    """The docstring is the spec an adopter reads in their vendored copy."""
    spec = " ".join((cr.__doc__ or "").split())
    for module in cr._CLI_MODULES:
        assert f"`{module}`" in spec, f"docstring omits the CLI module {module}"
    for folder in ("Windows", "Program Files", "Program Files (x86)", "ProgramData"):
        assert f"`?:\\{folder}`" in spec, f"docstring omits the system folder {folder}"
        assert cr._SYSTEM_DRIVE.match(f"C:/{folder}/x"), f"the scanner does not exempt {folder}"
