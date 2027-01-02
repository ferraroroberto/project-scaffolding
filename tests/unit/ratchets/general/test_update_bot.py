"""Tests for the fleet-ratchets update bot: pin moves, release kinds, the merge rules, and a run end to end.

The end-to-end cases use local repos as the release source and the remote, and stand in for the forge
and the package install, so they run offline; the gate is a real subprocess with a chosen exit code.
"""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import tomllib
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from scripts.ratchets.update_bot import bump as bot
from scripts.ratchets.update_bot import forge as forges
from scripts.ratchets.update_bot import release_files
from src.no_window import NO_WINDOW
from tests._git_repo import git, init_repo, write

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
    base = dict(enabled=True, forge="github", remote="origin", base="main",
                requirements="requirements.txt", gate=("{python}", "-c", "pass"), gate_timeout=60, source="src")
    return bot.Config(**{**base, **over})  # type: ignore[arg-type]


def _commit(root: Path, message: str) -> None:
    git(root, "commit", "-q", "--allow-empty", "-m", message)


def _init(root: Path) -> None:
    root.mkdir()
    init_repo(root)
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


@pytest.mark.parametrize("source", ["https://user:secret@gitlab.example/g/p.git", "git@gitlab.example:g/p.git",
                                    "ssh://git@gitlab.example:2222/g/p"])
def test_the_changelog_link_reads_on_gitlab_and_never_carries_a_credential(source: str) -> None:
    link = bot.changelog_link(source, "1.1.0", "minor")
    assert link == "https://gitlab.example/g/p/-/blob/ratchets-v1.1.0/docs/ratchets/general/ratchets-changelog.md#110-minor"


def test_a_local_release_source_is_never_named_in_the_public_body() -> None:
    link = bot.changelog_link("C:/Users/you/sandbox", "1.0.1", "patch")
    assert "sandbox" not in link and "a local release source" in link


@pytest.mark.parametrize(("gate", "entry", "merges"), [
    ("pass", True, True),
    ("pass", False, False),
    ("fail", True, False),
    ("unknown", True, False),
    ("", True, False),
])
def test_only_a_passing_gate_with_a_changelog_entry_merges(gate: str, entry: bool, merges: bool) -> None:
    assert bot.merge_decision(gate, entry)[0] is merges


def test_defaults_are_read_and_bad_values_are_rejected(tmp_path: Path) -> None:
    load = lambda: bot.parse_config(bot.checkout_tables(tmp_path), None)  # noqa: E731
    assert load().enabled is False
    for bad in ('enabled = true\nforge = "bitbucket"\n', 'enabled = "yes"\n'):
        (tmp_path / ".fleet.toml").write_text("[ratchets_update]\n" + bad, encoding="utf-8")
        with pytest.raises(ValueError):
            load()
    (tmp_path / ".fleet.toml").write_text("[ratchets_update]\nenabled = true\n", encoding="utf-8")
    cfg = load()
    assert (cfg.forge, cfg.gate, cfg.source) == ("", bot.RATCHETS.default_gate, "")  # both are derived, never assumed


@pytest.mark.parametrize(("line", "url"), [
    ("fleet-ratchets @ git+https://gitlab.example/g/sub/p.git@ratchets-v1.0.0", "https://gitlab.example/g/sub/p.git"),
    ("fleet-helpers @ git+ssh://git@git.example/g/p@helpers-v1.0.0#subdirectory=config/helpers_package", "ssh://git@git.example/g/p"),
    ("fleet-ratchets @ https://github.com/o/r/releases/download/ratchets-v1.0.0/x.whl", "https://github.com/o/r"),
    ("fleet-ratchets @ https://gitlab.example/g/p/-/releases/ratchets-v1.0.0/downloads/x.whl", "https://gitlab.example/g/p"),
    ("fleet-ratchets @ file:./wheels/x.whl", ""),
    ("fleet-ratchets==1.0.0", ""),
])
def test_a_pin_names_the_repository_it_installs_from(line: str, url: str) -> None:
    assert bot.pin_url(line) == url


def test_every_pin_shape_is_read_and_moved() -> None:
    for line in ("fleet-ratchets @ git+https://gitlab.example/g/p.git@ratchets-v{}\n", "fleet-ratchets=={}\n",
                 "fleet_ratchets == {} ; python_version > '3'\n", "fleet-ratchets @ file:./w/fleet_ratchets-{}-py3-none-any.whl\n"):
        assert bot.pinned(line.format("1.0.0")) == "1.0.0"
        assert bot.repin("a==1.0.0\n" + line.format("1.0.0"), "1.0.0", "1.1.0") == "a==1.0.0\n" + line.format("1.1.0")
    assert not bot.is_pinned("fleet-ratchets>=1.0.0\nfleet-ratchets==1.0.*\n")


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
    init_repo(remote, bare=True)
    repo = tmp_path / "repo"
    _init(repo)
    write(repo, "requirements.txt", PIN.format(v="1.0.0"))
    write(repo, ".fleet.toml", '[ratchets_update]\nenabled = true\ngate = ["{python}", "-c", "pass"]\n')
    _commit(repo, "init")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-q", "origin", "main")

    monkeypatch.setenv("FLEET_DATA_ROOT", str(tmp_path / "state"))
    monkeypatch.setattr(bot.post_merge(), "run_all", lambda *args: 0)  # judged in test_post_merge.py
    calls: dict[str, list[object]] = {"open": [], "merge": [], "close": []}
    monkeypatch.setattr(bot, "install_release", lambda src_dir, overlay, package: overlay.mkdir(parents=True))
    monkeypatch.setattr(bot, "venv_python", lambda root: Path(sys.executable))
    monkeypatch.setenv("FLEET_HOME", str(tmp_path / "no-machine-config"))
    monkeypatch.setattr(bot, "forge_of", lambda cfg, root: forges.Forge("github", root, "origin"))
    monkeypatch.setattr(bot, "forge_open", lambda cfg, root, branch, title, body: calls["open"].append(body) or "url")
    monkeypatch.setattr(bot, "forge_merge", lambda cfg, root, branch: calls["merge"].append(branch) or True)
    monkeypatch.setattr(bot, "open_bumps", lambda cfg, root: [])
    monkeypatch.setattr(bot, "forge_close", lambda cfg, root, pr, pin: calls["close"].append(pr.number) or True)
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


def test_a_failing_major_is_opened_and_left_open(fleet: dict, capsys: pytest.CaptureFixture[str]) -> None:
    repo, calls = fleet["repo"], fleet["calls"]
    _set(repo, 'gate = ["{python}", "-c", "raise SystemExit(1)"]\n', pin="1.0.1")
    assert bot.main(["--repo", str(repo), "--source", str(fleet["src"])]) == 0
    out = capsys.readouterr().out
    assert "BUMP=opened" in out and "version=2.0.0 kind=major gate=fail" in out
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


@pytest.mark.parametrize("stale", ["", "[ratchets_update]\nenabled = false\n"])
def test_a_checkout_on_an_old_branch_reads_the_base_branchs_settings(
    fleet: dict, capsys: pytest.CaptureFixture[str], stale: str,
) -> None:
    git(fleet["repo"], "checkout", "-q", "-b", "cut-before-the-bot")
    write(fleet["repo"], ".fleet.toml", stale)
    _commit(fleet["repo"], "the settings as they were")
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    assert "BUMP=merged" in capsys.readouterr().out


def test_a_base_branch_that_cannot_be_read_is_unknown_and_never_disabled(
    fleet: dict, capsys: pytest.CaptureFixture[str]
) -> None:
    write(fleet["repo"], ".fleet.toml", "[ratchets_update]\nenabled = false\n")
    fleet["remote"].rename(fleet["remote"].with_name("moved.git"))
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 3
    out = capsys.readouterr().out
    assert "BUMP=unknown repo=repo package=fleet-ratchets" in out and "disabled" not in out


def test_the_base_is_the_remotes_default_branch_unless_its_table_names_another(fleet: dict) -> None:
    repo, remote = fleet["repo"], fleet["remote"]
    git(repo, "push", "-q", "origin", "main:trunk")
    git(remote, "symbolic-ref", "HEAD", "refs/heads/trunk")
    assert bot.load_config(repo, None)[0].base == "trunk"
    git(repo, "checkout", "-q", "-b", "named")
    write(repo, ".fleet.toml", '[ratchets_update]\nenabled = true\nbase = "main"\n')
    _commit(repo, "name the base")
    git(repo, "push", "-q", "origin", "named:trunk")
    assert bot.load_config(repo, None)[0].base == "main"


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


@pytest.mark.parametrize("newest", ["1.0.1", "1.1.0", "2.0.0"])
@pytest.mark.parametrize("leftover", ["", "auto_merge = false\n"])
def test_every_passing_kind_merges_and_a_leftover_auto_merge_is_only_warned_about(
    fleet: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], newest: str, leftover: str,
) -> None:
    monkeypatch.setattr(bot, "released", lambda source, package: ["1.0.0", newest])
    _set(fleet["repo"], leftover + 'gate = ["{python}", "-c", "pass"]\n' + "[helpers_update]\n" + leftover)
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    out = capsys.readouterr().out
    assert "BUMP=merged" in out
    assert out.count("is retired and ignored") == (1 if leftover else 0)
    assert fleet["calls"]["merge"] == [f"ratchets-bump/v{newest}"]


def test_a_release_with_no_changelog_entry_stays_open(fleet: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bot, "changelog_entry", lambda text, ver: None)
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    assert (len(fleet["calls"]["open"]), fleet["calls"]["merge"]) == (1, [])


def test_bump_requests_the_pin_has_reached_are_closed_and_newer_ones_kept(
    fleet: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _set(fleet["repo"], "", pin="1.1.0")
    monkeypatch.setattr(bot, "released", lambda source, package: ["1.1.0"])
    monkeypatch.setattr(bot, "open_bumps", lambda cfg, root: [
        bot.StalePr(n, f"ratchets-bump/v{v}") for n, v in ((7, "1.0.1"), (8, "1.1.0"), (9, "2.0.0"))])
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    assert fleet["calls"]["close"] == [7, 8]
    assert "stale=#7 closed stale=#8 closed" in capsys.readouterr().out


def test_an_unconfirmed_close_is_unknown_and_does_not_stop_the_bump(
    fleet: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(bot, "open_bumps", lambda cfg, root: [bot.StalePr(7, "ratchets-bump/v1.0.0")])
    monkeypatch.setattr(bot, "forge_close", lambda cfg, root, pr, pin: False)
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 3
    out = capsys.readouterr().out
    assert "BUMP=merged" in out and "stale=#7 unknown" in out


def test_only_the_bots_own_branches_are_read_as_bump_requests(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    rows = [{"number": n, "headRefName": h, "isCrossRepository": x} for n, h, x in (
        (1, "ratchets-bump/v1.0.1", False), (2, "ratchets-bump/v1.0.1", True), (3, "helpers-bump/v1.0.1", False),
        (4, "ratchets-bump/v1.0.1-mine", False), (5, "feat/x", False))]
    monkeypatch.setattr(bot, "run", lambda cmd, *a, **k: json.dumps(rows) if cmd[0] == "gh" else "https://github.com/o/r")
    assert bot.open_bumps(_cfg(), tmp_path) == [bot.StalePr(1, "ratchets-bump/v1.0.1")]


@pytest.mark.parametrize(("state", "closed"), [("CLOSED", True), ("OPEN", False), ("MERGED", False)])
def test_a_close_counts_only_once_the_forge_reads_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, state: str, closed: bool
) -> None:
    seen: list[list[str]] = []

    def run(cmd: list[str], *a: object, **k: object) -> str:
        seen.append(cmd)
        return "https://github.com/o/r" if "get-url" in cmd else json.dumps({"state": state})

    monkeypatch.setattr(bot, "run", run)
    assert bot.forge_close(_cfg(), tmp_path, bot.StalePr(7, "ratchets-bump/v1.0.1"), "1.1.0") is closed
    assert any("--delete" in cmd for cmd in seen) is closed  # the branch goes only after a confirmed close


@pytest.mark.parametrize(("raised", "state", "exit_code"), [
    (RuntimeError("boom"), "failed", 1),
    (bot.StepError("push: exit 1"), "failed", 1),
    (bot.StepTimeout("push: no answer in 300 s"), "unknown", 3),
])
def test_a_repo_that_raises_mid_gate_does_not_stop_the_next_one(
    fleet: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    raised: Exception, state: str, exit_code: int,
) -> None:
    second = tmp_path / "second"
    git(tmp_path, "clone", "-q", str(fleet["remote"]), str(second))
    git(second, "config", "core.hooksPath", str(second / "no-hooks"))
    git(second, "config", "user.name", "t")
    git(second, "config", "user.email", "t@example.invalid")
    gate = bot.run_gate

    def run_gate(cfg: bot.Config, root: Path, tree: Path, overlay: Path) -> tuple[str, str]:
        if root.name == "repo":
            raise raised
        return gate(cfg, root, tree, overlay)

    monkeypatch.setattr(bot, "run_gate", run_gate)
    if isinstance(raised, bot.StepError):  # a step error inside the gate reads as an unknown gate; raise it at the push
        monkeypatch.setattr(bot, "bump", _raise_for_first(bot.bump, raised))
    assert bot.main(["--repo", str(fleet["repo"]), "--repo", str(second), "--source", str(fleet["src"])]) == exit_code
    report = capsys.readouterr().out.partition("REPORT 2 result(s)")[2]
    assert f"repo | fleet-ratchets | 1.0.0 -> 2.0.0 | {state} | " in report and str(raised) in report
    assert "second | fleet-ratchets | 1.0.0 -> 2.0.0 | merged | " in report


def _raise_for_first(real: Callable[..., bot.Outcome], raised: Exception) -> Callable[..., bot.Outcome]:
    def bump(root: Path, *args: object) -> bot.Outcome:
        if root.name == "repo":
            raise raised
        return real(root, *args)
    return bump


def test_a_repo_whose_config_cannot_be_decoded_does_not_stop_the_next_one(
    fleet: dict, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = tmp_path / "broken"
    _init(broken)
    (broken / ".fleet.toml").write_bytes(b"\xff\xfe")
    git(broken, "add", ".fleet.toml")
    _commit(broken, "undecodable")
    init_repo(tmp_path / "broken.git", bare=True)
    git(broken, "remote", "add", "origin", str(tmp_path / "broken.git"))
    git(broken, "push", "-q", "origin", "main")
    assert bot.main(["--repo", str(broken), "--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 2
    out = capsys.readouterr().out
    assert "BUMP=error repo=broken" in out and "BUMP=merged repo=repo" in out


@pytest.mark.parametrize(("code", "state"), [(1, "fail"), (3, "unknown")])
def test_a_failing_or_unknown_gate_is_held_and_reported_and_does_not_fail_the_job(
    fleet: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], code: int, state: str,
) -> None:
    monkeypatch.setattr(bot, "released", lambda source, package: ["1.0.0", "1.0.1"])
    _set(fleet["repo"], f'gate = ["{{python}}", "-c", "raise SystemExit({code})"]\n')
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    out = capsys.readouterr().out
    assert "BUMP=opened" in out and f"gate={state}" in out and "merged=no" in out
    assert f"HELD=1 bump(s) left open for a person: repo fleet-ratchets 1.0.1 gate={state}" in out
    assert fleet["calls"]["merge"] == []
    assert f"**Gate:** {state}" in fleet["calls"]["open"][0]


def test_the_callers_pythonpath_never_reaches_the_gate(fleet: dict, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "callers_module.py").write_text("", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    probe = "import importlib.util as u; raise SystemExit(1 if u.find_spec('callers_module') else 0)"
    cfg = _cfg(gate=("{python}", "-c", probe))
    assert bot.run_gate(cfg, fleet["repo"], fleet["repo"], tmp_path / "overlay") == ("pass", "exit 0")


def test_a_merge_the_forge_does_not_confirm_is_unknown(fleet: dict, monkeypatch: pytest.MonkeyPatch,
                                                       capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(bot, "released", lambda source, package: ["1.0.0", "1.0.1"])
    monkeypatch.setattr(bot, "forge_merge", lambda cfg, root, branch: False)
    _set(fleet["repo"], 'gate = ["{python}", "-c", "pass"]\n')
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 3
    assert "merged=unknown" in capsys.readouterr().out


def test_an_up_to_date_or_disabled_repo_does_nothing(fleet: dict, capsys: pytest.CaptureFixture[str]) -> None:
    _set(fleet["repo"], "", pin="2.0.0")
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    write(fleet["repo"], ".fleet.toml", "[ratchets_update]\nenabled = false\n")
    _commit(fleet["repo"], "switch the bot off")
    git(fleet["repo"], "push", "-q", "origin", "main")
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 0
    out = capsys.readouterr().out
    assert "BUMP=none" in out and "BUMP=disabled" in out
    assert fleet["calls"]["open"] == []


def test_a_non_ascii_gate_line_does_not_stop_the_run_on_a_cp1252_stdout(tmp_path: Path,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    gate = ("{python}", "-c", "print(chr(0x274C) + ' red')")

    def check(root: Path, source: str | None, package: bot.Package, broke: frozenset[str]) -> bot.Outcome:
        state, detail = bot.run_gate(_cfg(gate=gate), root, root, root)
        return bot.Outcome(state, 0, detail)

    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))  # a pipe under a launcher job
    monkeypatch.setattr(bot, "venv_python", lambda root: Path(sys.executable))
    monkeypatch.setattr(bot, "check_repo", check)
    monkeypatch.setattr(bot.post_merge(), "run_all", lambda *args: 0)
    monkeypatch.setenv("FLEET_DATA_ROOT", str(tmp_path / "state"))
    repos = [tmp_path / "first", tmp_path / "second"]
    for repo in repos:
        repo.mkdir()
    assert bot.main([arg for repo in repos for arg in ("--repo", str(repo))]) == 0
    sys.stdout.flush()
    out = raw.getvalue().decode("utf-8")
    assert f"gate| {chr(0x274C)} red" in out
    assert "repo=second" in out


# ---------------------------------------------------------------- where releases come from

GITLAB = "https://gitlab.example.invalid/group/scaffold.git"


def _serve(monkeypatch: pytest.MonkeyPatch, url: str, folder: Path) -> None:
    """Make git answer for `url` from a local repo, as if that host were reachable."""
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{folder.as_posix()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", url)


def test_with_no_source_key_the_bump_comes_from_the_pins_own_url(
    fleet: dict, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _serve(monkeypatch, GITLAB, fleet["src"])
    write(fleet["repo"], "requirements.txt", f"fleet-ratchets @ git+{GITLAB}@ratchets-v1.0.0\n")
    _commit(fleet["repo"], "pin by git")
    git(fleet["repo"], "push", "-q", "origin", "main")
    assert bot.main(["--repo", str(fleet["repo"])]) == 0
    assert "BUMP=merged" in capsys.readouterr().out
    moved = _git_out(fleet["remote"], "show", "ratchets-bump/v2.0.0:requirements.txt")
    assert moved == f"fleet-ratchets @ git+{GITLAB}@ratchets-v2.0.0\n"


def test_a_source_with_no_release_tag_is_unknown_and_never_up_to_date(
    fleet: dict, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    untagged = tmp_path / "untagged.git"
    init_repo(untagged, bare=True)
    git(fleet["src"], "push", "-q", str(untagged), "main")
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(untagged)]) == 3
    out = capsys.readouterr().out
    assert "BUMP=unknown" in out and "ratchets-v*" in out


def test_the_source_order_is_table_then_pin_then_machine_then_an_error(
    fleet: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, wheel = fleet["repo"], "fleet-ratchets @ file:./w/fleet_ratchets-1.0.0-py3-none-any.whl\n"

    def source() -> str:
        git(repo, "push", "-q", "origin", "main")
        cfg, head = bot.load_config(repo, None)
        return bot.with_source(cfg, repo, head).source

    assert source() == "https://github.com/o/r"  # the release URL in the pin line
    write(repo, "requirements.txt", wheel)
    write(repo, "requirements-dev.txt", f"fleet-helpers @ git+{GITLAB}@helpers-v1.0.0\n")
    _commit(repo, "commit the wheel")
    assert source() == GITLAB  # both packages are released from one repository
    git(repo, "rm", "-q", "requirements-dev.txt")
    _commit(repo, "one package")
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "fleet.toml").write_text('scaffold_source = "/clones/scaffold"\n', encoding="utf-8")
    monkeypatch.setenv("FLEET_HOME", str(tmp_path / "home"))
    assert source() == "/clones/scaffold"
    write(repo, ".fleet.toml", '[ratchets_update]\nenabled = true\nsource = "/named"\n')
    _commit(repo, "name the source")
    assert source() == "/named"
    monkeypatch.setenv("FLEET_HOME", str(tmp_path / "gone"))
    write(repo, ".fleet.toml", "[ratchets_update]\nenabled = true\n")
    _commit(repo, "name no source")
    git(repo, "push", "-q", "origin", "main")
    assert bot.main(["--repo", str(repo)]) == 2
    assert "no package source configured" in capsys.readouterr().out


def test_a_bundle_file_serves_as_the_source(fleet: dict, tmp_path: Path) -> None:
    bundle = tmp_path / "scaffold.bundle"
    git(fleet["src"], "bundle", "create", "-q", str(bundle), "--all")
    assert bot.released(str(bundle)) == ["1.0.0", "1.0.1", "1.1.0", "2.0.0"]
    assert bot.fetch_release(str(bundle), "1.1.0", tmp_path / "out") == ("minor", "Adds the update bot.")


# ---------------------------------------------------------------- wheels held to the tag's digest

OLD_WHEEL, NEW_WHEEL = b"old wheel bytes\x00", b"new wheel bytes\x00"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _wheel(version: str) -> str:
    return f"assets/wheels/fleet_ratchets-{version}-py3-none-any.whl"


def _release(src: Path, digest: str) -> None:
    """Tag 2.1.0 on the source with a record, as the release step does; no record when `digest` is empty."""
    write(src, "docs/ratchets/general/ratchets-changelog.md", "## 2.1.0 (minor)\n\nMore.\n\n" + CHANGELOG)
    _commit(src, "release 2.1.0")
    record = f"commit={_git_out(src, 'rev-parse', 'HEAD').strip()}\nwheel_sha256={digest}" if digest else "by hand"
    git(src, "tag", "-a", "ratchets-v2.1.0", "-m", record)


@pytest.fixture
def committed(fleet: dict, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """The fleet repo pinning a committed 1.0.0 wheel; the build of any tag gives `NEW_WHEEL`."""
    repo = fleet["repo"]
    (repo / "assets/wheels").mkdir(parents=True)
    (repo / _wheel("1.0.0")).write_bytes(OLD_WHEEL)
    write(repo, "requirements.txt", f"fleet-ratchets @ file:./{_wheel('1.0.0')}\n")
    write(repo, "test_wheel.py", f'SHA256 = "{_sha(OLD_WHEEL)}"\n')
    git(repo, "add", "-A")
    _commit(repo, "vendor the wheel")
    git(repo, "push", "-q", "origin", "main")

    def build(source: Path, folder: str, dest: Path, *, sdist: bool = False) -> list[Path]:
        dest.mkdir()
        (dest / "built.whl").write_bytes(NEW_WHEEL)
        return [dest / "built.whl"]

    monkeypatch.setattr(release_files, "build", build)
    return fleet


def test_a_committed_wheel_is_replaced_in_the_one_bump_commit(committed: dict) -> None:
    _release(committed["src"], _sha(NEW_WHEEL))
    assert bot.main(["--repo", str(committed["repo"]), "--source", str(committed["src"])]) == 0
    remote, branch = committed["remote"], "ratchets-bump/v2.1.0"
    assert bot.pinned(_git_out(remote, "show", f"{branch}:requirements.txt")) == "2.1.0"
    changed = _git_out(remote, "diff", "--name-status", "--no-renames", "main", branch).split()
    assert changed == ["D", _wheel("1.0.0"), "A", _wheel("2.1.0"), "M", "requirements.txt", "M", "test_wheel.py"]
    assert _git_out(remote, "rev-list", "--count", f"main..{branch}").strip() == "1"
    assert _git_out(remote, "show", f"{branch}:{_wheel('2.1.0')}") == NEW_WHEEL.decode()
    assert _sha(NEW_WHEEL) in _git_out(remote, "show", f"{branch}:test_wheel.py")


@pytest.mark.parametrize(("digest", "state", "code"), [("0" * 64, "failed", 1), ("", "unknown", 3)],
                         ids=["other bytes", "no digest in the tag"])
def test_an_unverified_wheel_opens_nothing_and_is_never_a_pass(
    committed: dict, capsys: pytest.CaptureFixture[str], digest: str, state: str, code: int
) -> None:
    _release(committed["src"], digest)
    assert bot.main(["--repo", str(committed["repo"]), "--source", str(committed["src"])]) == code
    assert f"BUMP={state}" in capsys.readouterr().out
    assert committed["calls"]["open"] == []
    assert _branches(committed["remote"]) == ["main"]


def _wheelhouse(folder: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """A folder pip resolves `fleet-ratchets==2.1.0` from, as a machine's pip configuration would; the wheel's digest."""
    folder.mkdir()
    path = folder / "fleet_ratchets-2.1.0-py3-none-any.whl"
    info = "fleet_ratchets-2.1.0.dist-info"
    with zipfile.ZipFile(path, "w") as wheel:
        wheel.writestr(f"{info}/METADATA", "Metadata-Version: 2.1\nName: fleet-ratchets\nVersion: 2.1.0\n")
        wheel.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        wheel.writestr(f"{info}/RECORD", "")
    monkeypatch.setenv("PIP_NO_INDEX", "1")
    monkeypatch.setenv("PIP_FIND_LINKS", str(folder))
    return _sha(path.read_bytes())


@pytest.mark.parametrize("recorded", ["", f'wheel_sha256 = "{"a" * 64}"\n'], ids=["first digest", "digest moved"])
def test_an_index_pin_moves_with_the_digest_of_the_wheel_the_index_serves(
    fleet: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recorded: str
) -> None:
    digest, repo = _wheelhouse(tmp_path / "house", monkeypatch), fleet["repo"]
    _release(fleet["src"], digest)
    write(repo, ".fleet.toml", f"[ratchets_update]  # the bot\n{recorded}enabled = true\ngate = ['{{python}}', '-c', 'pass']\n")
    write(repo, "requirements.txt", "fleet-ratchets==1.0.0\n")
    _commit(repo, "pin by version")
    git(repo, "push", "-q", "origin", "main")
    assert bot.main(["--repo", str(repo), "--source", str(fleet["src"])]) == 0
    branch = "ratchets-bump/v2.1.0"
    assert _git_out(fleet["remote"], "show", f"{branch}:requirements.txt") == "fleet-ratchets==2.1.0\n"
    table = tomllib.loads(_git_out(fleet["remote"], "show", f"{branch}:.fleet.toml"))["ratchets_update"]
    assert (table["wheel_sha256"], table["enabled"]) == (digest, True)


def test_an_index_serving_other_bytes_fails_the_bump(
    fleet: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _wheelhouse(tmp_path / "house", monkeypatch)
    _release(fleet["src"], "0" * 64)
    write(fleet["repo"], "requirements.txt", "fleet-ratchets==1.0.0\n")
    _commit(fleet["repo"], "pin by version")
    git(fleet["repo"], "push", "-q", "origin", "main")
    assert bot.main(["--repo", str(fleet["repo"]), "--source", str(fleet["src"])]) == 1
    assert "BUMP=failed" in capsys.readouterr().out and _branches(fleet["remote"]) == ["main"]
