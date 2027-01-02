"""Tests for the forge module and what acts through it, against a fake `gh` and `glab` that are real programs on PATH."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.ratchets.update_bot import forge as forges
from scripts.ratchets.update_bot import weekly_sweep
from tests._git_repo import git, init_repo
from tests.unit.ratchets.general._fake_forge import FakeForge, install

GITHUB, GITLAB = "https://github.com/o/r.git", "ssh://git@git.example.invalid:2222/group/sub/proj.git"


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeForge:
    state = install(tmp_path / "bin", monkeypatch)
    state.write(hosts=["git.example.invalid"])
    return state


def _repo(tmp_path: Path, url: str) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    init_repo(root)
    git(root, "remote", "add", "origin", url)
    return root


@pytest.mark.parametrize(("url", "slug"), [
    ("https://github.com/o/r.git", ("github.com", "o/r")),
    ("https://user@gitlab.example.com/group/sub/proj.git", ("gitlab.example.com", "group/sub/proj")),
    ("git@gitlab.example:group/proj.git", ("gitlab.example", "group/proj")),
    ("ssh://git@git.example:2222/group/proj", ("git.example", "group/proj")),
])
def test_the_forge_project_is_read_from_the_remote(url: str, slug: tuple[str, str]) -> None:
    assert forges.remote_slug(url) == slug


def test_the_forge_comes_from_the_host_and_is_never_assumed(fake: FakeForge, tmp_path: Path,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    assert [forges.kind_of(h) for h in ("github.com", "gitlab.com", "gitlab.corp.invalid")] == ["github", "gitlab", "gitlab"]
    assert forges.kind_of("git.example.invalid") == "gitlab"  # glab is logged in to it
    assert forges.kind_of("code.example.invalid") == "none"
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "fleet.toml").write_text('gitlab_hosts = ["code.example.invalid"]\n', encoding="utf-8")
    monkeypatch.setenv("FLEET_HOME", str(tmp_path / "home"))
    assert forges.kind_of("code.example.invalid") == "gitlab"


@pytest.mark.parametrize("url", [GITHUB, GITLAB], ids=["github", "gitlab"])
def test_a_red_sweep_files_then_comments_once_and_the_issue_closes(fake: FakeForge, tmp_path: Path, url: str) -> None:
    root = _repo(tmp_path, url)
    title, red = weekly_sweep.DAILY_ISSUE_TITLE, "| security | FAIL |"

    assert "/issues/1" in weekly_sweep.file_issue(root, "origin", f"first {red}", title, told=red)
    assert weekly_sweep.file_issue(root, "origin", "again", title, told=red) == "already open as #1"
    assert weekly_sweep.file_issue(root, "origin", "worse", title, told="| security | NOT CONFIRMED |") == "commented on #1"

    [issue] = fake.read()["issues"]
    assert (issue["title"], issue["comments"]) == (title, ["worse"])
    forge = forges.connect(root, "origin")
    forge.close_issue(1, "green again")
    assert forge.open_issues(title) == []
    assert fake.read()["issues"][0]["comments"][-1:] == (["worse"] if forge.kind == "github" else ["green again"])


def test_a_gitlab_request_is_opened_listed_merged_and_closed(fake: FakeForge, tmp_path: Path) -> None:
    forge = forges.connect(_repo(tmp_path, GITLAB), "origin")
    assert forge.open_request("ratchets-bump/v1.1.0", "main", "t", "b").endswith("/merge_requests/3")
    assert forge.open_requests("main") == [(3, "ratchets-bump/v1.1.0")]
    assert forge.close_request(3, "superseded") is True
    assert forge.merge_request("ratchets-bump/v1.1.0") is True
    assert fake.read()["host_seen"] == "git.example.invalid"  # every call names the remote's own host


def test_a_host_with_no_forge_files_nothing_and_says_so(fake: FakeForge, tmp_path: Path) -> None:
    root = _repo(tmp_path, "https://code.example.invalid/g/p.git")
    with pytest.raises(forges.NoForge, match="code.example.invalid"):
        weekly_sweep.file_issue(root, "origin", "body")
    assert fake.read()["issues"] == []


@pytest.mark.parametrize("reachable", [True, False])
def test_the_sweep_reads_its_checks_from_the_base_branch_not_the_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reachable: bool,
) -> None:
    remote = tmp_path / "remote.git"
    init_repo(remote, bare=True)
    root = _repo(tmp_path, str(remote))
    (root / ".fleet.toml").write_text("[glossary_ratchet]\nenabled = true\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=none", "commit", "-q", "-m", "x")
    git(root, "push", "-q", "origin", "main")
    (root / ".fleet.toml").write_text("", encoding="utf-8")  # an old branch, from before the check was switched on
    if not reachable:
        remote.rename(tmp_path / "moved.git")
    monkeypatch.setattr(weekly_sweep, "run_check", lambda *args: weekly_sweep.PASS)
    state, _ = weekly_sweep.sweep_repo(root, tmp_path, tmp_path, False)
    assert state == ("green" if reachable else "unknown")


def test_a_red_sweep_with_no_forge_is_unfiled_and_names_the_log(fake: FakeForge, tmp_path: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    remote = tmp_path / "remote.git"
    init_repo(remote, bare=True)
    root = _repo(tmp_path, str(remote))
    (root / ".fleet.toml").write_text("[glossary_ratchet]\nenabled = true\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=none", "commit", "-q", "-m", "x")
    git(root, "push", "-q", "origin", "main")
    monkeypatch.setattr(weekly_sweep, "run_check", lambda *args: weekly_sweep.FAIL)
    state, detail = weekly_sweep.sweep_repo(root, tmp_path, tmp_path, True)
    assert state == "unfiled" and "no forge" in detail
    assert Path(detail.rpartition("; log ")[2]).is_file()
