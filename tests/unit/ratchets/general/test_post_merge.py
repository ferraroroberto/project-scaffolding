"""Tests for the post-merge check: a bump that breaks the base after its merge is named, filed, reverted and held.

The end-to-end case is a throwaway repo with a bare remote: the bot bumps it, a fake forge merges beside another
change, and the gate is a real subprocess that only the two together fail. `gh` is a fake that keeps its issues.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ratchets.update_bot import bump as bot
from scripts.ratchets.update_bot import post_merge
from src.no_window import NO_WINDOW
from tests._git_repo import git, init_repo, write

PIN = "fleet-ratchets @ https://github.com/o/r/releases/download/ratchets-v{v}/fleet_ratchets-{v}-py3-none-any.whl\n"
#: Red only with release 1.1.0 and the file another merge brings: neither change's own gate sees it.
GATE = """\
import pathlib, sys
bumped = "ratchets-v1.1.0" in pathlib.Path("requirements.txt").read_text()
sys.exit(1 if pathlib.Path("always_red").exists() or bumped and pathlib.Path("old_api_user").exists() else 0)
"""
TITLE = "main is red after the bump to fleet-ratchets 1.1.0"


def _repo(root: Path) -> None:
    root.mkdir()
    init_repo(root)
    git(root, "config", "core.hooksPath", str(root / "no-hooks"))
    git(root, "config", "user.name", "t")
    git(root, "config", "user.email", "t@example.invalid")


def _out(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True,
                          creationflags=NO_WINDOW).stdout


class Fleet:
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.source, self.repo, self.remote = tmp_path / "source", tmp_path / "repo", tmp_path / "remote.git"
        self.state = tmp_path / "state"
        self.beside = "old_api_user"  # the file the fake forge's other merge brings
        self.issues: dict[int, dict[str, object]] = {}
        self.requests: list[tuple[str, str]] = []
        _repo(self.source)
        for ver in ("1.0.0", "1.1.0"):
            write(self.source, "docs/ratchets/general/ratchets-changelog.md", f"## {ver} (minor)\n\nReason.\n")
            git(self.source, "commit", "-q", "--allow-empty", "-m", ver)
            git(self.source, "tag", f"ratchets-v{ver}")
        init_repo(self.remote, bare=True)
        _repo(self.repo)
        write(self.repo, "requirements.txt", PIN.format(v="1.0.0"))
        write(self.repo, "gate.py", GATE)
        write(self.repo, ".fleet.toml", '[ratchets_update]\nenabled = true\ngate = ["{python}", "gate.py"]\n')
        git(self.repo, "commit", "-q", "-m", "init")
        git(self.repo, "remote", "add", "origin", str(self.remote))
        git(self.repo, "push", "-q", "origin", "main")
        monkeypatch.setenv("FLEET_DATA_ROOT", str(self.state))
        monkeypatch.setattr(bot, "install_release", lambda src, overlay, package: overlay.mkdir(parents=True))
        monkeypatch.setattr(bot, "venv_python", lambda root: Path(sys.executable))
        monkeypatch.setattr(bot, "open_bumps", lambda cfg, root: [])
        monkeypatch.setattr(bot, "forge_open", self._open)
        monkeypatch.setattr(bot, "forge_merge", self._merge)
        monkeypatch.setattr(post_merge, "check_resolve", lambda python, tree, requirements: "pass")
        self.real_run = bot.run
        monkeypatch.setattr(bot, "run", self._run)

    def _open(self, cfg: bot.Config, root: Path, branch: str, title: str, body: str) -> str:
        self.requests.append((branch, body))
        return f"https://github.com/o/repo/pull/{len(self.requests)}"

    def _merge(self, cfg: bot.Config, root: Path, branch: str) -> bool:
        self.land(branch, beside=self.beside)
        return True

    def land(self, branch: str, beside: str = "") -> None:
        """Squash `branch` onto the remote's main as the forge does, after another change that adds `beside`."""
        git(self.repo, "fetch", "-q", "origin", "main", branch)
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "reset", "-q", "--hard", "origin/main")
        if beside:
            write(self.repo, beside, "x\n")
            git(self.repo, "commit", "-q", "-m", "another change")
        git(self.repo, "merge", "-q", "--squash", f"origin/{branch}")
        subject = _out(self.repo, "log", "-1", "--format=%s", f"origin/{branch}").strip()
        git(self.repo, "commit", "-q", "-m", f"{subject} (#1)")
        git(self.repo, "push", "-q", "origin", "main", f":{branch}")

    def _run(self, cmd: list[str], *args: object, **kwargs: object) -> str:
        if cmd[:4] == ["git", "remote", "get-url", "origin"]:
            return "https://github.com/o/repo.git\n"
        if cmd[0] != "gh":
            return self.real_run(cmd, *args, **kwargs)  # type: ignore[arg-type]
        if cmd[1:3] == ["issue", "list"]:
            return json.dumps([row for row in self.issues.values() if row["open"]])
        if cmd[1:3] == ["issue", "create"]:
            number = len(self.issues) + 1
            self.issues[number] = {"number": number, "title": cmd[cmd.index("--title") + 1], "open": True,
                                   "body": cmd[cmd.index("--body") + 1], "label": cmd[cmd.index("--label") + 1]}
            return f"https://github.com/o/repo/issues/{number}\n"
        assert cmd[1:3] == ["issue", "close"], cmd
        self.issues[int(cmd[3])]["open"] = False
        return ""

    def bot_run(self) -> int:
        return bot.main(["--repo", str(self.repo), "--source", str(self.source)])


@pytest.fixture
def fleet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fleet:
    return Fleet(tmp_path, monkeypatch)


def test_a_bump_that_breaks_the_base_is_named_filed_reverted_and_held(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    assert fleet.bot_run() == 1  # a failed job is what the chief's mailbox carries
    out = capsys.readouterr().out
    assert "BUMP=merged" in out and "gate=pass" in out  # the bump's own check saw nothing
    last = out.strip().splitlines()[-1]
    assert last.startswith("RED=1 ") and "repo fleet-ratchets 1.1.0" in last and "cause=bump" in last
    issue = fleet.issues[1]
    assert (issue["title"], issue["label"]) == (TITLE, "ci-red-main")
    assert "from 1.0.0 to 1.1.0" in str(issue["body"]) and "| gate | fail |" in str(issue["body"])
    assert str(fleet.repo) not in str(issue["body"]) and str(fleet.source) not in str(issue["body"])
    revert = "ratchets-bump-revert/v1.1.0"
    assert [branch for branch, _body in fleet.requests] == ["ratchets-bump/v1.1.0", revert]
    assert bot.pinned(_out(fleet.remote, "show", f"{revert}:requirements.txt")) == "1.0.0"
    assert bot.pinned(_out(fleet.remote, "show", "main:requirements.txt")) == "1.1.0"  # opened, never merged here
    assert _out(fleet.repo, "branch", "--format=%(refname:short)").split() == ["main"]

    assert fleet.bot_run() == 0  # the same red is not raised twice
    assert "POST-MERGE=red" in capsys.readouterr().out
    assert len(fleet.issues) == 1

    fleet.land(revert)
    assert fleet.bot_run() == 0
    out = capsys.readouterr().out
    assert "BUMP=held" in out and "HELD=1" in out  # without the hold it would bump, merge and break it again
    assert fleet.issues[1]["open"] is False


def test_a_fix_on_the_base_closes_the_issue(fleet: Fleet, capsys: pytest.CaptureFixture[str]) -> None:
    assert fleet.bot_run() == 1
    git(fleet.repo, "rm", "-q", "old_api_user")
    git(fleet.repo, "commit", "-q", "-m", "fix")
    git(fleet.repo, "push", "-q", "origin", "main")
    assert fleet.bot_run() == 0
    assert "POST-MERGE=pass" in capsys.readouterr().out
    assert fleet.issues[1]["open"] is False


def test_a_base_red_without_the_bump_is_raised_and_not_blamed_on_it(fleet: Fleet) -> None:
    fleet.beside = "always_red"
    assert fleet.bot_run() == 1
    assert "probably not the bump" in str(fleet.issues[1]["body"])
    assert [branch for branch, _body in fleet.requests] == ["ratchets-bump/v1.1.0"]  # nothing to revert
    assert post_merge.broken_releases(fleet.state, fleet.repo, "fleet-ratchets") == frozenset()


def test_the_bots_own_gate_counts_only_for_the_tree_it_judged(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> None:
    runs: list[str] = []
    gate = bot.run_gate
    monkeypatch.setattr(bot, "run_gate", lambda cfg, root, tree, overlay: runs.append("") or gate(cfg, root, tree, overlay))
    fleet.beside = ""
    assert fleet.bot_run() == 0
    assert len(runs) == 1  # the merged tree is the gated one
    assert fleet.issues == {}


def test_a_check_that_gives_no_answer_is_raised_once_and_is_never_a_pass(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fleet.beside = ""
    monkeypatch.setattr(post_merge, "check_resolve", lambda python, tree, requirements: "unknown")
    assert fleet.bot_run() == 3
    assert "UNCONFIRMED=1" in capsys.readouterr().out and fleet.issues == {}
    assert fleet.bot_run() == 0
    assert "POST-MERGE=unknown" in capsys.readouterr().out


def test_an_issue_that_cannot_be_filed_still_fails_the_job_and_is_tried_again(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(*args: object, **kwargs: object) -> str:
        raise bot.StepError("gh issue create: exit 1")

    file_issue = post_merge._sweep.file_issue
    monkeypatch.setattr(post_merge._sweep, "file_issue", refuse)
    assert fleet.bot_run() == 1
    assert "issue=NOT FILED" in capsys.readouterr().out
    monkeypatch.setattr(post_merge._sweep, "file_issue", file_issue)
    assert fleet.bot_run() == 1
    assert fleet.issues[1]["title"] == TITLE


def test_an_unreadable_record_bumps_nothing_and_is_unknown(fleet: Fleet, capsys: pytest.CaptureFixture[str]) -> None:
    path = post_merge.ledger_path(fleet.state, fleet.repo)
    write(path.parent, path.name, "{", track=False)
    assert fleet.bot_run() == 3
    assert "BUMP=unknown" in capsys.readouterr().out and fleet.requests == []


def test_an_import_the_new_release_dropped_fails_and_one_that_never_worked_does_not(tmp_path: Path) -> None:
    tree = tmp_path / "tree"
    _repo(tree)
    write(tree, "job.py", "def run():\n    from fleet_helpers.http import get, gone\n")
    write(tree, "optional.py", "try:\n    import fleet_helpers.never\nexcept ImportError:\n    pass\n")
    for ver, names in (("old", "get = gone = 1\n"), ("new", "get = 1\n")):
        write(tmp_path, f"{ver}/fleet_helpers/__init__.py", "", track=False)
        write(tmp_path, f"{ver}/fleet_helpers/http.py", names, track=False)
    wanted = post_merge.imported_names(tree, "fleet_helpers")
    assert wanted == [("fleet_helpers.http", "get"), ("fleet_helpers.http", "gone"), ("fleet_helpers.never", "")]

    class Releases:
        def dependencies(self, python: Path, cfg: object, ver: str) -> Path:
            return tmp_path / "extra"

        def overlay(self, pins: list[tuple[object, str]]) -> Path:
            return tmp_path / pins[0][1]

    def imports(old: str, new: str) -> str:
        change = post_merge.Bump(bot.HELPERS, old, new, "c")
        return post_merge.check_imports(Path(sys.executable), tree, None, change, Releases())  # type: ignore[arg-type]

    assert imports("old", "new") == "fail"
    assert imports("old", "old") == "pass"  # only the import that never worked is left


@pytest.mark.parametrize(("answer", "state"), [
    ((0, ""), "pass"),
    ((1, "ERROR: Package 'x' requires a different Python: 3.9 not in '>=3.11'"), "fail"),
    ((1, "ERROR: ResolutionImpossible: for help visit"), "fail"),
    ((1, "ERROR: Could not install packages due to an OSError: connection reset"), "unknown"),
    ((None, "TimeoutExpired"), "unknown"),
])
def test_only_pips_own_refusal_is_a_failed_resolve(answer: tuple[int | None, str], state: str, tmp_path: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(post_merge, "_call", lambda cmd, cwd: answer)
    assert post_merge.check_resolve(Path(sys.executable), tmp_path, "requirements.txt") == state


def test_the_bump_gate_scans_the_whole_tree_for_security(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bot, "venv_python", lambda root: Path(sys.executable))
    cfg = bot.Config(True, "none", "origin", "main", "requirements.txt", ("{python}",), 60, "src")
    call = bot.gate_call(cfg, tmp_path, tmp_path)
    assert call is not None and call[1]["FLEET_SECURITY_SCAN"] == "full"
