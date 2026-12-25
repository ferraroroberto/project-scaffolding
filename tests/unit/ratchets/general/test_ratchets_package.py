"""Tests for the fleet-ratchets package contract: the security-baseline label, warn-first, the release record.

The package itself is built and installed by its release step (docs/ratchets/general/ratchets-package.md); these tests hold the
behaviour every installed copy shares with the scripts in scripts/ratchets/.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from scripts.ratchets import personal_data_ratchet as pd
from scripts.ratchets import ratchet_baseline as rb
from scripts.ratchets import security_ratchet as sr
from tests._git_repo import git, write

REPO_ROOT = Path(__file__).resolve().parents[4]
RATCHETS = REPO_ROOT / "scripts" / "ratchets"
AT = "@"

RULE_KEPT = """\
  - id: never-matches
    languages: [python]
    severity: ERROR
    message: a rule that finds nothing here
    pattern: zz_never_called_zz()
"""
RULE_ADDED = """\
  - id: eval-of-anything
    languages: [python]
    severity: ERROR
    message: eval runs whatever string it is given
    pattern: eval(...)
"""


def _commit(root: Path, message: str) -> None:
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", message)


# ------------------------------------------------------- security baseline

def test_a_rule_added_to_the_security_rules_fails_and_names_the_security_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert sr.find_exe("semgrep"), "semgrep is in requirements.txt; install it into this .venv"
    rules = tmp_path / "security_rules" / "injection.yaml"
    rules.parent.mkdir()
    rules.write_text("rules:\n" + RULE_KEPT, encoding="utf-8")
    monkeypatch.setattr(sr, "RULES_DIR", rules.parent)
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "core.hooksPath", str(tmp_path / "no-hooks"))
    write(root, ".fleet.toml", '[security_ratchet]\nenabled = true\ntools = ["semgrep"]\nsemgrep_configs = []\n'
                               'base_ref = "main"\n')
    write(root, "app.py", "def run(text):\n    return eval(text)\n")
    assert sr.run(root, init=True, update=False, allow_additions=False) == sr.EXIT_PASS
    git(root, "add", ".")
    _commit(root, "baseline")
    assert sr.run(root, init=False, update=False, allow_additions=False) == sr.EXIT_PASS
    capsys.readouterr()

    rules.write_text("rules:\n" + RULE_KEPT + RULE_ADDED, encoding="utf-8")
    code = sr.run(root, init=False, update=False, allow_additions=False)
    out = capsys.readouterr().out
    assert code == sr.EXIT_NEW
    assert "app.py:2 semgrep eval-of-anything" in out
    assert "security ratchet: FAIL (security baseline): 1 blocking new finding(s)" in out


def test_every_security_failure_path_prints_the_security_baseline_label() -> None:
    source = (RATCHETS / "security_ratchet.py").read_text(encoding="utf-8")
    failing = [m.start() for m in re.finditer(r"return EXIT_NEW\b", source)]
    assert failing, "the security ratchet has no exit-1 path to check"
    for at in failing:
        assert "FAIL_LABEL" in source[source.rfind("\n    if ", 0, at):at], source[at - 300:at]


# ------------------------------------------------------------- warn-first

@pytest.fixture()
def warn_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setitem(rb.WARN_FIRST, "personal_data_ratchet", ("personal-email",))
    terms = tmp_path / "terms.toml"
    terms.write_text("names = []\nhandles = []\nemails = []\ndomains = []\napps = []\n", encoding="utf-8")
    monkeypatch.setenv(pd.TERMS_ENV, str(terms))
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    write(root, ".fleet.toml", "[personal_data_ratchet]\nenabled = true\nrules = ['personal-email']\n")
    write(root, "src/app.py", f"OWNER = 'jo{AT}corp-mail.io'\n")
    return root


def test_a_new_rule_warns_and_passes_until_switched_on_then_its_baseline_absorbs_what_exists(
    warn_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert pd.run(warn_repo, init=True, update=False, allow_additions=False) == pd.EXIT_PASS
    assert (warn_repo / pd.DEFAULT_BASELINE).read_text(encoding="utf-8").count("personal-email") == 0
    capsys.readouterr()
    assert pd.run(warn_repo, init=False, update=False, allow_additions=False) == pd.EXIT_PASS
    out = capsys.readouterr().out
    assert "WARN (warn-first rule, not failing): 1 hit(s) of `personal-email`" in out and "PASS" in out

    write(warn_repo, ".fleet.toml", "[personal_data_ratchet]\nenabled = true\nrules = ['personal-email']\n"
                                    "switch_on = ['personal-email']\n")
    assert pd.run(warn_repo, init=False, update=False, allow_additions=False) == pd.EXIT_RISE
    assert pd.run(warn_repo, init=False, update=True, allow_additions=True) == pd.EXIT_PASS
    assert pd.run(warn_repo, init=False, update=False, allow_additions=False) == pd.EXIT_PASS
    write(warn_repo, "src/more.py", f"BACKUP = 'al{AT}corp-mail.io'\n")
    assert pd.run(warn_repo, init=False, update=False, allow_additions=False) == pd.EXIT_RISE


def test_switching_on_a_rule_that_is_not_warn_first_is_a_config_error(warn_repo: Path) -> None:
    write(warn_repo, ".fleet.toml", "[personal_data_ratchet]\nenabled = true\nswitch_on = ['user-path']\n")
    assert pd.run(warn_repo, init=False, update=False, allow_additions=False) == pd.EXIT_CONFIG


def test_every_warn_first_table_is_wired_and_security_is_never_warn_first() -> None:
    assert "security_ratchet" not in rb.WARN_FIRST
    assert "warned_rules" not in (RATCHETS / "security_ratchet.py").read_text(encoding="utf-8")
    for table in rb.WARN_FIRST:
        script = RATCHETS / f"{table}.py"
        assert f'warned_rules("{table}"' in script.read_text(encoding="utf-8"), f"{script.name} never reads switch_on"


# ------------------------------------------------------------ the release

def test_the_version_has_a_changelog_entry_naming_its_kind_and_the_pin_line_names_it() -> None:
    version = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    changelog = (REPO_ROOT / "docs" / "ratchets" / "general" / "ratchets-changelog.md").read_text(encoding="utf-8")
    entries = re.findall(r"^## (\d+\.\d+\.\d+) \((major|minor|patch)\)$", changelog, re.M)
    assert entries and entries[0][0] == version, f"top changelog entry {entries[:1]} is not {version}"
    assert len({v for v, _ in entries}) == len(entries), "a version has two entries"
    package = (REPO_ROOT / "docs" / "ratchets" / "general" / "ratchets-package.md").read_text(encoding="utf-8")
    assert f"ratchets-v{version}/fleet_ratchets-{version}-py3-none-any.whl" in package


def test_an_installed_ratchet_serves_the_repo_it_is_run_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / ".fleet.toml").write_text("", encoding="utf-8")
    installed = tmp_path / "env" / "Lib" / "site-packages" / "fleet_ratchets" / "x_ratchet.py"
    monkeypatch.chdir(repo / "src")
    assert rb.repo_root(installed) == repo.resolve()
    assert rb.repo_root(RATCHETS / "x_ratchet.py") == REPO_ROOT
