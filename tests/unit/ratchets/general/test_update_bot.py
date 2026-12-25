"""Tests for the fleet-ratchets update bot: pin moves, release kinds, the merge rules, and a run end to end.

The end-to-end cases use local repos as the release source and the remote, and stand in for the forge
and the package install, so they run offline; the gate is a real subprocess with a chosen exit code.
"""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ratchets.update_bot import bump as bot
from src.no_window import NO_WINDOW
from tests._git_repo import git, write

PIN = "fleet-ratchets @ https://github.com/o/r/releases/download/ratchets-v{v}/fleet_ratchets-{v}-py3-none-any.whl\n"
CHANGELOG = """\
# fleet-ratchets changelog

## 1.1.0 (minor)

Adds the update bot.

## 1.0.1 (patch)

Fixes a message.

## 1.0.0 (major)

The first release.
"""


def _cfg(**over: object) -> bot.Config:
    base = dict(enabled=True, auto_merge=False, forge="github", remote="origin", base="main",
                requirements="requirements.txt", gate=("{python}", "-c", "pass"), gate_timeout=60, source="src")
    return bot.Config(**{**base, **over})  # type: ignore[arg-type]


def _commit(root: Path, message: str) -> None:
    git(root, "commit", "-q", "--allow-empty", "-m", message)


def _init(root: Path) -> None:
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "core.hooksPath", str(root / "no-hooks"))  # the machine's commit hooks are not under test
    git(root, "config", "user.name", "t")
    git(root, "config", "user.email", "t@example.invalid")


# ---------------------------------------------------------------- pure rules

def test_the_pin_line_moves_tag_and_wheel_name_and_nothing_else() -> None:
    text = "requests>=2\n" + PIN.format(v="1.0.0") + "ruff==0.1.0\n"
    moved = bot.repin(text, "1.0.0", "1.1.0")
    assert moved == "requests>=2\n" + PIN.format(v="1.1.0") + "ruff==0.1.0\n"
    assert bot.pinned(moved) == "1.1.0"


def test_a_requirements_file_without_the_pin_is_refused() -> None:
    with pytest.raises(ValueError):
        bot.pinned("requests>=2\n")


def test_the_kind_comes_from_the_version_and_a_stricter_changelog_wins() -> None:
    assert bot.bump_kind("1.0.0", "1.0.1") == "patch"
    assert bot.bump_kind("1.0.3", "1.1.0") == "minor"
    assert bot.bump_kind("1.4.0", "2.0.0") == "major"
    assert bot.stricter("patch", "major") == "major"
    assert bot.stricter("major", "minor") == "major"


def test_the_changelog_entry_is_read_by_version() -> None:
    assert bot.changelog_entry(CHANGELOG, "1.0.1") == ("patch", "Fixes a message.")
    assert bot.changelog_entry(CHANGELOG, "1.1.0") == ("minor", "Adds the update bot.")
    assert bot.changelog_entry(CHANGELOG, "9.9.9") is None


def test_the_changelog_link_anchors_the_entry_on_github() -> None:
    link = bot.changelog_link("https://github.com/o/r", "1.1.0", "minor")
    assert link == "https://github.com/o/r/blob/ratchets-v1.1.0/docs/ratchets/general/ratchets-changelog.md#110-minor"


def test_a_local_release_source_is_never_named_in_the_public_body() -> None:
    link = bot.changelog_link("C:/Users/you/sandbox", "1.0.1", "patch")
    assert "sandbox" not in link and "a local release source" in link


@pytest.mark.parametrize(("auto", "kind", "entry", "gate", "merges"), [
    (False, "patch", True, "pass", False),   # switch off: nothing merges
    (True, "patch", True, "pass", True),
    (True, "minor", True, "pass", True),
    (True, "major", True, "pass", False),    # a major is always manual
    (True, "patch", True, "fail", False),
    (True, "patch", True, "unknown", False),
    (True, "patch", False, "pass", False),   # no changelog entry
])
def test_only_a_passing_patch_or_minor_merges_and_never_where_switched_off(
    auto: bool, kind: str, entry: bool, gate: str, merges: bool
) -> None:
    assert bot.decide(_cfg(auto_merge=auto), kind, entry, gate)[0] is merges


def test_auto_merge_defaults_to_on_and_bad_values_are_rejected(tmp_path: Path) -> None:
    assert bot.load_config(tmp_path, None).enabled is False
    (tmp_path / ".fleet.toml").write_text('[ratchets_update]\nenabled = true\nforge = "bitbucket"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        bot.load_config(tmp_path, None)
    (tmp_path / ".fleet.toml").write_text('[ratchets_update]\nenabled = true\nauto_merge = "yes"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        bot.load_config(tmp_path, None)
    (tmp_path / ".fleet.toml").write_text("[ratchets_update]\nenabled = true\n", encoding="utf-8")
    cfg = bot.load_config(tmp_path, None)
    assert (cfg.auto_merge, cfg.forge, cfg.gate, cfg.source) == (True, "github", bot.RATCHETS.default_gate, bot.SOURCE)


@pytest.mark.parametrize(("url", "slug"), [
    ("https://github.com/o/r.git", ("github.com", "o/r")),
    ("https://gitlab.com/group/sub/proj.git", ("gitlab.com", "group/sub/proj")),
    ("git@gitlab.example:group/proj.git", ("gitlab.example", "group/proj")),
])
def test_the_forge_project_is_read_from_the_remote(url: str, slug: tuple[str, str]) -> None:
    assert bot.remote_slug(url) == slug


# ---------------------------------------------------------------- end to end

@pytest.fixture
def fleet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """A release source tagged 1.0.0, 1.0.1, 1.1.0 and 2.0.0; a repo pinning 1.0.0 with a bare remote."""
    src = tmp_path / "source"
    _init(src)
    for ver in ("1.0.0", "1.0.1", "1.1.0", "2.0.0"):
        log = CHANGELOG if ver != "2.0.0" else "## 2.0.0 (major)\n\nDrops a stage.\n\n" + CHANGELOG
        write(src, "docs/ratchets/general/ratchets-changelog.md", log)
        _commit(src, f"release {ver}")
        git(src, "tag", f"ratchets-v{ver}")
    git(src, "tag", "ratchets-sandbox")  # not a version: ignored

    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    repo = tmp_path / "repo"
    _init(repo)
    write(repo, "requirements.txt", PIN.format(v="1.0.0"))
    write(repo, ".fleet.toml", '[ratchets_update]\nenabled = true\ngate = ["{python}", "-c", "pass"]\n')
    _commit(repo, "init")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-q", "origin", "main")

    calls: dict[str, list[object]] = {"open": [], "merge": []}
    monkeypatch.setattr(bot, "install_release", lambda src_dir, overlay, package: overlay.mkdir(parents=True))
    monkeypatch.setattr(bot, "venv_python", lambda root: Path(sys.executable))
    monkeypatch.setattr(bot, "forge_open", lambda cfg, root, branch, title, body: calls["open"].append(body) or "url")
    monkeypatch.setattr(bot, "forge_merge", lambda cfg, root, branch: calls["merge"].append(branch) or True)
    return {"src": src, "repo": repo, "remote": remote, "calls": calls}


def _set(repo: Path, table: str, pin: str = "1.0.0") -> None:
    write(repo, ".fleet.toml", "[ratchets_update]\nenabled = true\n" + table)
    write(repo, "requirements.txt", PIN.format(v=pin))
    _commit(repo, "config")
    git(repo, "push", "-q", "origin", "main")


def _git_out(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True,
                          creationflags=NO_WINDOW).stdout


def _branches(remote: Path) -> list[str]:
    return _git_out(remote, "branch", "--format=%(refname:short)").split()


def test_a_bump_that_waits_is_opened_and_left_open(fleet: dict, capsys: pytest.CaptureFixture[str]) -> None:
    repo, calls = fleet["repo"], fleet["calls"]
    _set(repo, 'gate = ["{python}", "-c", "pass"]\n', pin="1.0.1")
    assert bot.main(["--repo", str(repo), "--source", str(fleet["src"])]) == 0
    out = capsys.readouterr().out
    assert "BUMP=opened" in out and "version=2.0.0 kind=major gate=pass" in out
    assert calls["merge"] == []
    assert "ratchets-bump/v2.0.0" in _branches(fleet["remote"])
    assert "Drops a stage." in calls["open"][0]
    assert str(fleet["src"]) not in calls["open"][0]
    assert bot.pinned(_git_out(fleet["remote"], "show", "ratchets-bump/v2.0.0:requirements.txt")) == "2.0.0"
    assert "ratchets-bump/v2.0.0" not in _git_out(repo, "branch")  # the bot's local branch is gone
    assert len(_git_out(repo, "worktree", "list").splitlines()) == 1  # and so is its worktree


def test_the_pin_is_read_from_the_remote_base_not_the_local_checkout(fleet: dict,
                                                                   capsys: pytest.CaptureFixture[str]) -> None:
    _set(fleet["repo"], 'gate = ["{python}", "-c", "pass"]\n', pin="1.1.0")
    git(fleet["repo"], "reset", "-q", "--hard", "HEAD~1")  # the checkout lags the remote, which pins 1.1.0
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    assert "kind=major" in capsys.readouterr().out
    assert bot.pinned(_git_out(fleet["remote"], "show", "ratchets-bump/v2.0.0:requirements.txt")) == "2.0.0"


def test_a_run_leaves_no_scratch_folder_behind(fleet: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(bot.tempfile, "tempdir", str(scratch))
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    assert list(scratch.iterdir()) == []


def test_a_second_run_finds_the_branch_and_opens_nothing(fleet: dict, capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]
    assert bot.main(args) == 0
    assert bot.main(args) == 0
    assert "BUMP=exists" in capsys.readouterr().out
    assert len(fleet["calls"]["open"]) == 1


@pytest.mark.parametrize(("newest", "switch", "merges"), [
    ("1.0.1", "", True),                       # no key: on by default
    ("1.1.0", "", True),
    ("1.1.0", "auto_merge = true\n", True),
    ("1.1.0", "auto_merge = false\n", False),  # the opt-out
])
def test_a_passing_patch_or_minor_merges_unless_the_repo_opts_out(
    fleet: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], newest: str, switch: str,
    merges: bool,
) -> None:
    monkeypatch.setattr(bot, "released", lambda source, package: ["1.0.0", newest])
    _set(fleet["repo"], switch + 'gate = ["{python}", "-c", "pass"]\n')
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    assert ("BUMP=merged" if merges else "BUMP=opened") in capsys.readouterr().out
    assert fleet["calls"]["merge"] == ([f"ratchets-bump/v{newest}"] if merges else [])


def test_a_major_stays_open_by_default(fleet: dict, capsys: pytest.CaptureFixture[str]) -> None:
    _set(fleet["repo"], 'gate = ["{python}", "-c", "pass"]\n', pin="1.1.0")
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    assert "kind=major" in capsys.readouterr().out
    assert fleet["calls"]["merge"] == []


@pytest.mark.parametrize(("code", "state", "exit_code"), [(1, "fail", 1), (3, "unknown", 3)])
def test_a_failing_or_unknown_gate_leaves_the_pr_open_and_reported(
    fleet: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], code: int, state: str,
    exit_code: int,
) -> None:
    monkeypatch.setattr(bot, "released", lambda source, package: ["1.0.0", "1.0.1"])
    _set(fleet["repo"], f'gate = ["{{python}}", "-c", "raise SystemExit({code})"]\n')
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == exit_code
    out = capsys.readouterr().out
    assert "BUMP=opened" in out and f"gate={state}" in out and "merged=no" in out
    assert fleet["calls"]["merge"] == []
    assert f"**Gate:** {state}" in fleet["calls"]["open"][0]


def test_a_merge_the_forge_does_not_confirm_is_unknown(fleet: dict, monkeypatch: pytest.MonkeyPatch,
                                                       capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(bot, "released", lambda source, package: ["1.0.0", "1.0.1"])
    monkeypatch.setattr(bot, "forge_merge", lambda cfg, root, branch: False)
    _set(fleet["repo"], 'auto_merge = true\ngate = ["{python}", "-c", "pass"]\n')
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 3
    assert "merged=unknown" in capsys.readouterr().out


def test_an_up_to_date_or_disabled_repo_does_nothing(fleet: dict, capsys: pytest.CaptureFixture[str]) -> None:
    _set(fleet["repo"], "", pin="2.0.0")
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    write(fleet["repo"], ".fleet.toml", "[ratchets_update]\nenabled = false\n")
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    out = capsys.readouterr().out
    assert "BUMP=none" in out and "BUMP=disabled" in out
    assert fleet["calls"]["open"] == []


def test_a_non_ascii_gate_line_does_not_stop_the_run_on_a_cp1252_stdout(tmp_path: Path,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    gate = ("{python}", "-c", "print(chr(0x274C) + ' red')")

    def check(root: Path, source: str | None, package: bot.Package) -> bot.Outcome:
        state, detail = bot.run_gate(_cfg(gate=gate), root, root, root)
        return bot.Outcome(state, 0, detail)

    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))  # a pipe under a launcher job
    monkeypatch.setattr(bot, "venv_python", lambda root: Path(sys.executable))
    monkeypatch.setattr(bot, "check_repo", check)
    repos = [tmp_path / "first", tmp_path / "second"]
    for repo in repos:
        repo.mkdir()
    assert bot.main([arg for repo in repos for arg in ("--repo", str(repo))]) == 0
    sys.stdout.flush()
    out = raw.getvalue().decode("utf-8")
    assert f"gate| {chr(0x274C)} red" in out
    assert "repo=second" in out
