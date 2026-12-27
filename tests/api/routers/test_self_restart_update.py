"""The restart sheet's on-demand update: check where the checkout stands, then pull.

Every test builds a real git checkout cloned from a local bare remote under
``tmp_path`` and moves one side or the other, so each state comes from git
itself rather than from a stub. The routes are driven through FastAPI's
TestClient; nothing here touches this repo's own checkout.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from src import self_restart, self_update
from src.no_window import NO_WINDOW
from src.self_restart import RestartStore, RestartTarget, restart_router, run_spec
from src.self_update import inspect_update, pull_update

ORIGIN = {"origin": "http://testserver"}
APP_TARGET = RestartTarget("app", "Restart app", self_restart.TRAY_RESTART)
# A machine-wide commit hook (an author allowlist) must not gate a throwaway fixture repo.
_NO_HOOKS = Path(tempfile.gettempdir()) / "self-restart-update-no-hooks"


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={_NO_HOOKS}", *args],
        capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW, check=True,
    )
    return done.stdout.strip()


def _commit(repo: Path, name: str, text: str, message: str) -> None:
    (repo / name).write_text(text, encoding="utf-8")
    _git(repo, "add", "--", name)
    _git(repo, "commit", "-q", "-m", message)


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Path, Path]:
    """``(checkout, upstream)``: the app's clone and a second clone that pushes."""
    bare = tmp_path / "remote.git"
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True,
                   timeout=30, creationflags=NO_WINDOW)
    subprocess.run(["git", "clone", "-q", str(bare), str(seed)], check=True, timeout=30,
                   creationflags=NO_WINDOW, capture_output=True)
    _git(seed, "checkout", "-q", "-b", "main")
    _commit(seed, "app.py", "v1\n", "first")
    _git(seed, "push", "-q", "-u", "origin", "main")
    checkout = tmp_path / "checkout"
    subprocess.run(["git", "clone", "-q", str(bare), str(checkout)], check=True, timeout=30,
                   creationflags=NO_WINDOW, capture_output=True)
    return checkout, seed


def _push(upstream: Path, *messages: str) -> None:
    for i, message in enumerate(messages):
        _commit(upstream, "app.py", f"{message} {i}\n", message)
    _git(upstream, "push", "-q", "origin", "main")


def _guard(request: Request) -> None:
    if request.headers.get("authorization") != "Bearer ok":
        raise HTTPException(status_code=401, detail="sign in")


def _client(root: Path, status_dir: Path, *, update: bool = True, start_on_read: bool = False) -> TestClient:
    app = FastAPI()
    app.include_router(restart_router(
        targets=(APP_TARGET,), status_dir=status_dir, guard=_guard, root=root,
        spawn=lambda spec, cwd: None, update=update, start_on_read=start_on_read,
    ))
    return TestClient(app, headers={"authorization": "Bearer ok"})


def test_in_sync_says_up_to_date(pair: tuple[Path, Path]) -> None:
    checkout, _ = pair
    result = inspect_update(checkout, fetch=True)
    assert (result["state"], result["behind"], result["ahead"]) == ("up-to-date", 0, 0)


def test_behind_counts_and_lists_the_new_subjects(pair: tuple[Path, Path]) -> None:
    checkout, upstream = pair
    _push(upstream, "fix the thing", "add the other thing")
    assert inspect_update(checkout, fetch=False)["state"] == "up-to-date"  # nothing fetched yet
    result = inspect_update(checkout, fetch=True)
    assert (result["state"], result["behind"]) == ("behind", 2)
    assert result["subjects"] == ["add the other thing", "fix the thing"]


def test_ahead_and_diverged_are_their_own_states(pair: tuple[Path, Path]) -> None:
    checkout, upstream = pair
    _commit(checkout, "local.py", "x\n", "local only")
    assert inspect_update(checkout, fetch=True)["state"] == "ahead"
    _push(upstream, "remote only")
    result = inspect_update(checkout, fetch=True)
    assert (result["state"], result["behind"], result["ahead"]) == ("diverged", 1, 1)


def test_dirty_and_wrong_branch_are_their_own_states(pair: tuple[Path, Path]) -> None:
    checkout, upstream = pair
    _push(upstream, "new")
    (checkout / "app.py").write_text("edited\n", encoding="utf-8")
    assert inspect_update(checkout, fetch=True)["state"] == "dirty"
    _git(checkout, "checkout", "-q", "--", "app.py")
    (checkout / "notes.txt").write_text("untracked\n", encoding="utf-8")
    assert inspect_update(checkout, fetch=True)["state"] == "behind"  # untracked files do not block
    _git(checkout, "checkout", "-q", "-b", "feature")
    result = inspect_update(checkout, fetch=True)
    assert (result["state"], result["current"]) == ("wrong-branch", "feature")


def test_a_failed_fetch_is_unknown_never_in_sync(pair: tuple[Path, Path], tmp_path: Path) -> None:
    checkout, _ = pair
    _git(checkout, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    result = inspect_update(checkout, fetch=True)
    assert result["state"] == "unknown"
    assert result["reason"].startswith("git fetch failed")


def test_a_fetch_timeout_is_unknown_with_its_reason(pair: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    checkout, _ = pair
    real_run = subprocess.run

    def slow_fetch(argv: list[str], *args: Any, **kwargs: Any) -> Any:
        if "fetch" in argv:
            raise subprocess.TimeoutExpired(argv, kwargs.get("timeout", 0))
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(self_update.subprocess, "run", slow_fetch)
    result = inspect_update(checkout, fetch=True)
    assert result["state"] == "unknown"
    assert "did not finish" in result["reason"]


def test_pull_fast_forwards_and_answers_the_new_sha(pair: tuple[Path, Path]) -> None:
    checkout, upstream = pair
    _push(upstream, "one", "two")
    inspect_update(checkout, fetch=True)
    result = pull_update(checkout)
    assert (result["state"], result["pulled"]) == ("pulled", 2)
    assert result["sha"] == _git(checkout, "rev-parse", "--short", "HEAD")
    assert _git(checkout, "rev-parse", "HEAD") == _git(upstream, "rev-parse", "HEAD")
    assert inspect_update(checkout, fetch=False)["state"] == "up-to-date"


@pytest.mark.parametrize("setup", ["dirty", "ahead", "in-sync", "wrong-branch"])
def test_pull_refuses_anything_but_behind(pair: tuple[Path, Path], setup: str) -> None:
    checkout, upstream = pair
    if setup != "in-sync":
        _push(upstream, "new")
    if setup == "dirty":
        (checkout / "app.py").write_text("edited\n", encoding="utf-8")
    elif setup == "ahead":
        _commit(checkout, "local.py", "x\n", "local only")
    elif setup == "wrong-branch":
        _git(checkout, "checkout", "-q", "-b", "feature")
    inspect_update(checkout, fetch=True)
    head = _git(checkout, "rev-parse", "HEAD")
    result = pull_update(checkout)
    assert result["state"] == "refused"
    assert _git(checkout, "rev-parse", "HEAD") == head
    hint = {"dirty": "`git status`", "ahead": "push them", "wrong-branch": "`git switch main`"}.get(setup)
    if hint is None:
        assert "recovery" not in result  # in sync: there is nothing to do
    else:
        assert hint in result["recovery"]


def test_pull_refuses_while_the_index_is_locked_and_leaves_the_lock(pair: tuple[Path, Path]) -> None:
    checkout, upstream = pair
    _push(upstream, "new")
    inspect_update(checkout, fetch=True)
    lock = checkout / ".git" / "index.lock"
    lock.write_text("", encoding="utf-8")
    result = pull_update(checkout)
    assert result["state"] == "refused"
    assert "locked" in result["reason"]
    assert "never delete the lock file" in result["recovery"]
    assert lock.exists()


_LIVE = b'{"live": true}\r\n\x00\xff'


def _untrack_live_file(pair: tuple[Path, Path], name: str = "docs/map.md") -> Path:
    """Track ``name`` in the checkout, then push a range that untracks it.

    The live copy is clean, as a generated page is: a modified one reads
    ``dirty`` and is never pulled.
    """
    checkout, upstream = pair
    (upstream / name).parent.mkdir(parents=True, exist_ok=True)
    (upstream / name).write_bytes(_LIVE)
    _git(upstream, "add", "--", name)
    _git(upstream, "commit", "-q", "-m", "track page")
    _git(upstream, "push", "-q", "origin", "main")
    inspect_update(checkout, fetch=True)
    assert pull_update(checkout)["state"] == "pulled"
    live = checkout / name
    assert live.read_bytes() == _LIVE
    _git(upstream, "rm", "-q", "--cached", name)
    _commit(upstream, ".gitignore", f"{name}\n", "untrack page")
    _git(upstream, "push", "-q", "origin", "main")
    inspect_update(checkout, fetch=True)
    return live


def test_pull_keeps_a_live_file_it_stops_tracking(pair: tuple[Path, Path]) -> None:
    checkout, upstream = pair
    live = _untrack_live_file(pair)
    stamp = live.stat().st_mtime
    result = pull_update(checkout)
    assert (result["state"], result["restored"]) == ("pulled", ["docs/map.md"])
    assert _git(checkout, "rev-parse", "HEAD") == _git(upstream, "rev-parse", "HEAD")
    assert live.read_bytes() == _LIVE
    assert live.stat().st_mtime == stamp
    assert _git(checkout, "check-ignore", "docs/map.md") == "docs/map.md"
    assert _git(checkout, "status", "--porcelain") == ""
    assert inspect_update(checkout, fetch=False)["state"] == "up-to-date"


def test_pull_keeps_a_live_file_whose_name_git_would_quote(pair: tuple[Path, Path]) -> None:
    checkout, _ = pair
    live = _untrack_live_file(pair, "café map.md")
    result = pull_update(checkout)
    assert (result["state"], result["restored"]) == ("pulled", ["café map.md"])
    assert live.read_bytes() == _LIVE


def test_a_failed_put_back_is_its_own_state_and_keeps_the_copy(
    pair: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkout, upstream = pair
    live = _untrack_live_file(pair)

    real_copy = self_update._copy_file

    def refuse_put_back(source: Path, dest: Path) -> None:
        if dest.is_relative_to(checkout):
            raise OSError("disk full")
        real_copy(source, dest)

    monkeypatch.setattr(self_update, "_copy_file", refuse_put_back)
    result = pull_update(checkout)
    assert result["state"] == "kept-aside"
    assert result["kept_aside"] == ["docs/map.md"] and result["restored"] == []
    assert "docs/map.md" in result["reason"]
    assert result["recovery"] == f"copy docs/map.md from {result['stash']} back into the app's folder"
    assert _git(checkout, "rev-parse", "HEAD") == _git(upstream, "rev-parse", "HEAD")
    assert not live.exists()
    copy = Path(result["stash"]) / "docs" / "map.md"
    assert copy.read_bytes() == _LIVE
    shutil.rmtree(result["stash"])  # the kept-aside copy is the product's to leave; the test removes its folder


def test_a_failed_copy_refuses_and_changes_nothing(pair: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    checkout, _ = pair
    live = _untrack_live_file(pair)
    head = _git(checkout, "rev-parse", "HEAD")

    def refuse(source: Path, dest: Path) -> None:
        raise OSError("no room")

    monkeypatch.setattr(self_update, "_copy_file", refuse)
    result = pull_update(checkout)
    assert result["state"] == "refused"
    assert "could not keep a copy of docs/map.md" in result["reason"]
    assert result["recovery"] == self_update.TERMINAL_PULL
    assert _git(checkout, "rev-parse", "HEAD") == head
    assert live.read_bytes() == _LIVE


def test_the_terminal_pull_fetches_and_keeps_a_live_file(pair: tuple[Path, Path]) -> None:
    checkout, upstream = pair
    live = _untrack_live_file(pair)
    _push(upstream, "after the untrack")
    done = subprocess.run([sys.executable, "-m", "src.self_update", "pull"], cwd=checkout,
                          env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[3])),
                          capture_output=True, text=True, encoding="utf-8", timeout=60,
                          creationflags=NO_WINDOW, check=False)
    assert done.returncode == 0, done.stderr
    answer = json.loads(done.stdout)
    assert (answer["state"], answer["restored"]) == ("pulled", ["docs/map.md"])
    assert _git(checkout, "rev-parse", "HEAD") == _git(upstream, "rev-parse", "HEAD")
    assert live.read_bytes() == _LIVE


def test_the_terminal_pull_names_the_next_step_when_it_cannot_pull(
    pair: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    checkout, upstream = pair
    _push(upstream, "new")
    (checkout / "app.py").write_text("edited\n", encoding="utf-8")
    monkeypatch.chdir(checkout)
    assert self_update.main(["pull"]) == 1
    answer = json.loads(capsys.readouterr().out)
    assert (answer["state"], answer["reason"]) == ("refused", "the checkout is dirty")
    assert "`git status`" in answer["recovery"]


def test_auto_update_names_the_files_it_kept(pair: tuple[Path, Path], tmp_path: Path) -> None:
    checkout, _ = pair
    live = _untrack_live_file(pair)
    status_dir = tmp_path / "status"
    _auto_update(status_dir, True)
    with _client(checkout, status_dir) as client:
        answer = _wait_startup(client)
    assert (answer["pull"]["state"], answer["pull"]["restored"]) == ("pulled", ["docs/map.md"])
    assert live.read_bytes() == _LIVE


def test_pull_lets_an_ordinary_deletion_through(pair: tuple[Path, Path]) -> None:
    checkout, upstream = pair
    _commit(upstream, "old.py", "x\n", "add old")
    _git(upstream, "push", "-q", "origin", "main")
    inspect_update(checkout, fetch=True)
    pull_update(checkout)
    _git(upstream, "rm", "-q", "old.py")
    _git(upstream, "commit", "-q", "-m", "drop old")
    _git(upstream, "push", "-q", "origin", "main")
    inspect_update(checkout, fetch=True)
    assert pull_update(checkout)["state"] == "pulled"
    assert not (checkout / "old.py").exists()


def test_routes_check_then_pull_behind_guard_and_origin(pair: tuple[Path, Path], tmp_path: Path) -> None:
    checkout, upstream = pair
    _push(upstream, "new")
    client = _client(checkout, tmp_path / "status")
    assert client.get("/api/restart").json()["update"] is True
    assert client.post("/api/restart/check", headers={**ORIGIN, "authorization": ""}).status_code == 401
    assert client.post("/api/restart/check").status_code == 403  # no Origin
    assert client.post("/api/restart/pull", headers={"origin": "https://evil.example"}).status_code == 403
    check = client.post("/api/restart/check", headers=ORIGIN).json()
    assert (check["state"], check["behind"]) == ("behind", 1)
    pulled = client.post("/api/restart/pull", headers=ORIGIN).json()
    assert pulled["state"] == "pulled"


def test_pull_is_refused_while_a_restart_runs(pair: tuple[Path, Path], tmp_path: Path) -> None:
    checkout, upstream = pair
    _push(upstream, "new")
    client = _client(checkout, tmp_path / "status")
    client.post("/api/restart/check", headers=ORIGIN)
    assert client.post("/api/restart", json={"target": "app"}, headers=ORIGIN).status_code == 202
    assert RestartStore(tmp_path / "status").current()["state"] == "running"
    result = client.post("/api/restart/pull", headers=ORIGIN).json()
    assert (result["state"], result["reason"]) == ("refused", "a restart is running")


def test_update_off_mounts_no_update_routes(pair: tuple[Path, Path], tmp_path: Path) -> None:
    checkout, _ = pair
    client = _client(checkout, tmp_path / "status", update=False)
    assert client.get("/api/restart").json()["update"] is False
    assert client.post("/api/restart/check", headers=ORIGIN).status_code in (404, 405)


@pytest.mark.parametrize("is_repo", [True, False])
def test_the_run_record_names_the_checkouts_commit(pair: tuple[Path, Path], tmp_path: Path, is_repo: bool) -> None:
    root = pair[0] if is_repo else tmp_path
    status_dir = tmp_path / "status"
    store = RestartStore(status_dir)
    store.write({"id": "r1", "target": "app", "state": "running", "started_ts": time.time(), "timeout_s": 30})
    # The recipe commits, so the record must name the commit as the recipe ended.
    recipe = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
              "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={_NO_HOOKS}",
              "commit", "-q", "--allow-empty", "-m", "moved"] if is_repo else [sys.executable, "-c", "pass"]
    store.write_spec({"id": "r1", "target": "app", "command": recipe, "root": str(root),
                      "timeout_s": 30, "delay_s": 0})
    assert run_spec(store.spec_path) == "ok"
    last = _client(root, status_dir).get("/api/restart").json()["last"]
    # Not a checkout: the commit is unknown, said as null rather than left out.
    assert last["head"] == (_git(root, "rev-parse", "--short", "HEAD") if is_repo else None)



def _wait_startup(client: TestClient, prefix: str = "") -> dict[str, Any]:
    """The startup check's answer once its thread recorded one (bounded)."""
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        answer: dict[str, Any] = client.get(f"{prefix}/api/restart/startup-check").json()
        if answer["state"] != "checking":
            return answer
        time.sleep(0.05)
    raise AssertionError("the startup check never recorded an answer")


def _auto_update(status_dir: Path, on: bool) -> None:
    self_restart.AutoUpdateSetting(status_dir / "settings.json").set(on)


def test_startup_check_runs_once_at_startup_and_never_pulls_by_default(
    pair: tuple[Path, Path], tmp_path: Path,
) -> None:
    checkout, upstream = pair
    _push(upstream, "new")
    head = _git(checkout, "rev-parse", "HEAD")
    with _client(checkout, tmp_path / "status") as client:
        answer = _wait_startup(client)
    assert (answer["state"], answer["behind"], answer["auto_update"], answer["target"]) == ("behind", 1, False, "app")
    assert "pull" not in answer
    assert answer["checked_at"]
    assert _git(checkout, "rev-parse", "HEAD") == head


def test_startup_handler_twice_still_checks_once(
    pair: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=self_restart.__name__)
    checkout, _ = pair
    calls: list[bool] = []
    real = self_restart.inspect_update

    def counted(root: Path, *, fetch: bool) -> dict[str, Any]:
        calls.append(fetch)
        return real(root, fetch=fetch)

    monkeypatch.setattr(self_restart, "inspect_update", counted)
    client = _client(checkout, tmp_path / "status")
    with client:
        assert _wait_startup(client)["state"] == "up-to-date"
    with client:  # a second startup in the same process
        _wait_startup(client)
    assert calls == [True]
    assert "handler never ran" not in caplog.text  # the handler started it, not the read


def test_a_read_starts_the_check_once_when_the_startup_handler_never_ran(
    pair: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    checkout, upstream = pair
    _push(upstream, "new")
    calls: list[bool] = []
    release = threading.Event()
    real = self_restart.inspect_update

    def held(root: Path, *, fetch: bool) -> dict[str, Any]:
        calls.append(fetch)
        release.wait(30)
        return real(root, fetch=fetch)

    monkeypatch.setattr(self_restart, "inspect_update", held)
    caplog.set_level(logging.INFO, logger=self_restart.__name__)
    host = FastAPI()
    # A mounted app's startup handlers never run.
    host.mount("/sub", _client(checkout, tmp_path / "status", start_on_read=True).app)
    with TestClient(host, headers={"authorization": "Bearer ok"}) as client:
        url = "/sub/api/restart/startup-check"
        assert client.get(url, headers={"authorization": ""}).status_code == 401
        assert calls == []  # a refused read starts nothing
        assert client.get(url).json() == {"state": "checking", "target": "app"}
        assert client.get(url).json()["state"] == "checking"
        release.set()
        answer = _wait_startup(client, "/sub")
    assert (answer["state"], answer["behind"]) == ("behind", 1)
    assert calls == [True]
    assert caplog.text.count("handler never ran") == 1


def test_a_read_never_starts_the_check_unless_the_app_opts_in(
    pair: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A copy with its lifespan off (a test or worktree copy) has switched the
    # check off: reading the route must not fetch, nor pull with auto-update on.
    checkout, upstream = pair
    _push(upstream, "new")
    head = _git(checkout, "rev-parse", "HEAD")
    status_dir = tmp_path / "status"
    _auto_update(status_dir, True)
    calls: list[bool] = []
    real = self_restart.inspect_update

    def counted(root: Path, *, fetch: bool) -> dict[str, Any]:
        calls.append(fetch)
        return real(root, fetch=fetch)

    monkeypatch.setattr(self_restart, "inspect_update", counted)
    client = _client(checkout, status_dir)
    for _ in range(2):
        assert client.get("/api/restart/startup-check").json() == {"state": "not-started", "target": "app"}
    time.sleep(0.5)
    assert calls == []
    assert _git(checkout, "rev-parse", "HEAD") == head


def test_auto_update_on_pulls_a_behind_checkout_and_never_restarts(
    pair: tuple[Path, Path], tmp_path: Path,
) -> None:
    checkout, upstream = pair
    _push(upstream, "one", "two")
    status_dir = tmp_path / "status"
    _auto_update(status_dir, True)
    spawned: list[Path] = []
    app = FastAPI()
    app.include_router(restart_router(
        targets=(APP_TARGET,), status_dir=status_dir, guard=_guard, root=checkout,
        spawn=lambda spec, cwd: spawned.append(spec),
    ))
    with TestClient(app, headers={"authorization": "Bearer ok"}) as client:
        answer = _wait_startup(client)
    assert (answer["state"], answer["auto_update"]) == ("behind", True)
    assert (answer["pull"]["state"], answer["pull"]["pulled"]) == ("pulled", 2)
    assert _git(checkout, "rev-parse", "HEAD") == _git(upstream, "rev-parse", "HEAD")
    assert spawned == []
    assert RestartStore(status_dir).read() is None


@pytest.mark.parametrize("setup", ["dirty", "ahead", "diverged", "wrong-branch", "unknown"])
def test_auto_update_never_pulls_anything_but_behind(
    pair: tuple[Path, Path], tmp_path: Path, setup: str,
) -> None:
    checkout, upstream = pair
    if setup in ("dirty", "diverged", "wrong-branch"):
        _push(upstream, "new")
    if setup == "dirty":
        (checkout / "app.py").write_text("edited\n", encoding="utf-8")
    elif setup in ("ahead", "diverged"):
        _commit(checkout, "local.py", "x\n", "local only")
    elif setup == "wrong-branch":
        _git(checkout, "checkout", "-q", "-b", "feature")
    elif setup == "unknown":
        _git(checkout, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    head = _git(checkout, "rev-parse", "HEAD")
    status_dir = tmp_path / "status"
    _auto_update(status_dir, True)
    with _client(checkout, status_dir) as client:
        answer = _wait_startup(client)
    assert answer["state"] == setup
    assert "pull" not in answer
    assert _git(checkout, "rev-parse", "HEAD") == head


def test_auto_update_records_a_refused_pull_as_its_own_state(pair: tuple[Path, Path], tmp_path: Path) -> None:
    checkout, upstream = pair
    _push(upstream, "new")
    (checkout / ".git" / "index.lock").write_text("", encoding="utf-8")
    status_dir = tmp_path / "status"
    _auto_update(status_dir, True)
    with _client(checkout, status_dir) as client:
        answer = _wait_startup(client)
    assert (answer["state"], answer["pull"]["state"]) == ("behind", "refused")
    assert "locked" in answer["pull"]["reason"]


def test_a_crashed_startup_check_reads_unknown(
    pair: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkout, _ = pair

    def boom(root: Path, *, fetch: bool) -> dict[str, Any]:
        raise RuntimeError("no git here")

    monkeypatch.setattr(self_restart, "inspect_update", boom)
    with _client(checkout, tmp_path / "status") as client:
        answer = _wait_startup(client)
    assert answer["state"] == "unknown"
    assert "no git here" in answer["reason"]


def test_auto_update_setting_route_is_off_by_default_and_guarded(pair: tuple[Path, Path], tmp_path: Path) -> None:
    checkout, _ = pair
    status_dir = tmp_path / "status"
    client = _client(checkout, status_dir)
    assert client.get("/api/restart/auto-update").json() == {"enabled": False}
    assert client.get("/api/restart/auto-update", headers={"authorization": ""}).status_code == 401
    assert client.post("/api/restart/auto-update", json={"enabled": True}).status_code == 403  # no Origin
    assert client.post("/api/restart/auto-update", json={"enabled": "yes"}, headers=ORIGIN).status_code == 400
    assert client.post("/api/restart/auto-update", json={"enabled": True}, headers=ORIGIN).json() == {"enabled": True}
    assert client.get("/api/restart/auto-update").json() == {"enabled": True}
    assert self_restart.AutoUpdateSetting(status_dir / "settings.json").get() is True


def test_an_unreadable_setting_reads_off(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert self_restart.AutoUpdateSetting(path).get() is False


def test_an_app_store_and_a_named_startup_target_are_used(pair: tuple[Path, Path], tmp_path: Path) -> None:
    checkout, _ = pair

    class Store:
        value = True

        def get(self) -> bool:
            return self.value

        def set(self, on: bool) -> None:
            self.value = on

    store = Store()
    other = RestartTarget("worker", "Restart worker", ("cmd.exe", "/c", "exit"))
    app = FastAPI()
    app.include_router(restart_router(
        targets=(APP_TARGET, other), status_dir=tmp_path / "status", guard=_guard, root=checkout,
        spawn=lambda spec, cwd: None, auto_update=store, startup_target="worker",
    ))
    client = TestClient(app, headers={"authorization": "Bearer ok"})
    assert client.get("/api/restart/auto-update").json() == {"enabled": True}
    client.post("/api/restart/auto-update", json={"enabled": False}, headers=ORIGIN)
    assert store.value is False
    assert client.get("/api/restart/startup-check").json()["target"] == "worker"
    with pytest.raises(ValueError, match="startup target"):
        restart_router(targets=(APP_TARGET,), status_dir=tmp_path, guard=_guard, startup_target="nope")


def test_a_check_lists_the_packages_the_update_brings(
    pair: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkout, upstream = pair
    client = _client(checkout, tmp_path / "status")

    def check() -> dict[str, Any]:
        answer: dict[str, Any] = client.post("/api/restart/check", headers=ORIGIN).json()
        return answer

    _push(upstream, "no requirements file")
    assert "packages" not in check()  # a borrowed environment: the restart will install nothing
    monkeypatch.setattr(self_restart, "owns_environment", lambda _root: True)
    assert check()["packages"] == []
    _commit(upstream, "requirements.txt", "pytest\nzz-absent==2.0\n", "add a package")
    _git(upstream, "push", "-q", "origin", "main")
    assert check()["packages"] == ["zz-absent 2.0 (new)"]
    _commit(upstream, "requirements.txt", "-r other.txt\n", "a line the check cannot read")
    _git(upstream, "push", "-q", "origin", "main")
    unread = check()
    assert (unread["state"], unread["packages"]) == ("behind", None)
    assert unread["packages_reason"]
