"""The vendored self-restart server half: routes, records and the detached runner.

The routes are driven through FastAPI's TestClient with a stub spawn, so no
recipe runs; the runner is driven with harmless Python one-liners as recipes.
The Windows-only test starts the real detached runner from a parent process,
kills that parent's tree with ``taskkill /T`` (what ``tray.bat --restart``
does to the webapp) and asserts the runner still records its ending.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import types
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from src import self_restart
from src.no_window import NO_WINDOW
from src.self_restart import RestartStore, RestartTarget, restart_router, run_spec

REPO_ROOT = Path(__file__).resolve().parents[3]
ORIGIN = {"origin": "http://testserver"}
APP_TARGET = RestartTarget("app", "Restart app", self_restart.TRAY_RESTART)


def _guard(request: Request) -> None:
    if request.headers.get("authorization") != "Bearer ok":
        raise HTTPException(status_code=401, detail="sign in")


def _client(tmp_path: Path, spawned: list[Any], *, fail: bool = False,
            targets: tuple[RestartTarget, ...] = (APP_TARGET,)) -> TestClient:
    def spawn(spec_path: Path, root: Path) -> None:
        if fail:
            raise OSError("no cmd.exe")
        spawned.append((spec_path, root))

    app = FastAPI()
    app.include_router(restart_router(
        targets=targets, status_dir=tmp_path, guard=_guard, root=Path("E:/fleet/my-app"), spawn=spawn,
    ))
    return TestClient(app, headers={"authorization": "Bearer ok"})


def test_both_routes_sit_behind_the_apps_guard(tmp_path: Path) -> None:
    spawned: list[Any] = []
    client = _client(tmp_path, spawned)
    assert client.get("/api/restart", headers={"authorization": ""}).status_code == 401
    answer = client.post("/api/restart", json={"target": "app"}, headers={**ORIGIN, "authorization": ""})
    assert answer.status_code == 401
    assert spawned == []


def test_get_lists_the_declared_targets(tmp_path: Path) -> None:
    body = _client(tmp_path, []).get("/api/restart").json()
    assert body == {"targets": [{"id": "app", "label": "Restart app", "warning": ""}], "last": None, "update": True,
                    "pull_steps": []}


def test_a_callable_warning_is_computed_on_every_get(tmp_path: Path) -> None:
    sessions = [2]
    target = RestartTarget(
        "hub", "Restart hub", self_restart.TRAY_RESTART,
        warning=lambda: f"This ends {sessions[0]} live sessions.",
    )
    client = _client(tmp_path, [], targets=(target,))
    first = client.get("/api/restart").json()["targets"][0]["warning"]
    sessions[0] = 5
    second = client.get("/api/restart").json()["targets"][0]["warning"]
    assert (first, second) == ("This ends 2 live sessions.", "This ends 5 live sessions.")


def test_a_failing_warning_check_still_asks_for_the_second_confirmation(tmp_path: Path) -> None:
    def broken() -> str:
        raise RuntimeError("hub unreachable")

    target = RestartTarget("hub", "Restart hub", self_restart.TRAY_RESTART, warning=broken)
    shown = _client(tmp_path, [], targets=(target,)).get("/api/restart").json()["targets"][0]
    assert shown["warning"]


@pytest.mark.parametrize("headers", [{}, {"origin": "https://evil.example"}])
def test_post_refuses_a_missing_or_foreign_origin(tmp_path: Path, headers: dict[str, str]) -> None:
    spawned: list[Any] = []
    answer = _client(tmp_path, spawned).post("/api/restart", json={"target": "app"}, headers=headers)
    assert answer.status_code == 403
    assert spawned == []


@pytest.mark.parametrize("payload", [{"target": "session-host"}, {"command": "tray.bat"}, ["app"]])
def test_post_runs_only_a_declared_target(tmp_path: Path, payload: Any) -> None:
    spawned: list[Any] = []
    answer = _client(tmp_path, spawned).post("/api/restart", json=payload, headers=ORIGIN)
    assert answer.status_code == 400
    assert spawned == []


def test_post_records_the_run_and_spawns_the_declared_command(tmp_path: Path) -> None:
    spawned: list[Any] = []
    client = _client(tmp_path, spawned)
    answer = client.post("/api/restart", json={"target": "app"}, headers=ORIGIN)
    assert answer.status_code == 202
    restart_id = answer.json()["restart_id"]
    spec = json.loads((tmp_path / "spec.json").read_text(encoding="utf-8"))
    assert spec["command"] == list(self_restart.TRAY_RESTART)
    assert spec["root"] == str(Path("E:/fleet/my-app"))
    assert spawned == [(tmp_path / "spec.json", Path("E:/fleet/my-app"))]
    last = client.get("/api/restart").json()["last"]
    assert (last["id"], last["target"], last["state"]) == (restart_id, "app", "running")


def test_a_second_post_while_running_is_refused(tmp_path: Path) -> None:
    spawned: list[Any] = []
    client = _client(tmp_path, spawned)
    first = client.post("/api/restart", json={"target": "app"}, headers=ORIGIN).json()
    second = client.post("/api/restart", json={"target": "app"}, headers=ORIGIN)
    assert second.status_code == 409
    assert second.json()["restart_id"] == first["restart_id"]
    assert len(spawned) == 1


def test_a_running_record_past_its_timeout_reads_unknown_and_frees_the_slot(tmp_path: Path) -> None:
    spawned: list[Any] = []
    client = _client(tmp_path, spawned)
    RestartStore(tmp_path).write({
        "id": "old", "target": "app", "state": "running", "started_ts": time.time() - 1000, "timeout_s": 180,
    })
    assert client.get("/api/restart").json()["last"]["state"] == "unknown"
    assert client.post("/api/restart", json={"target": "app"}, headers=ORIGIN).status_code == 202


def test_a_runner_that_cannot_start_is_an_error_not_a_success(tmp_path: Path) -> None:
    client = _client(tmp_path, [], fail=True)
    answer = client.post("/api/restart", json={"target": "app"}, headers=ORIGIN)
    assert answer.status_code == 500
    assert client.get("/api/restart").json()["last"]["state"] == "error"


@pytest.mark.parametrize("targets", [
    (RestartTarget("App!", "x", ("a",)),),
    (APP_TARGET, APP_TARGET),
    (RestartTarget("app", "x", ()),),
])
def test_bad_target_declarations_fail_at_mount(tmp_path: Path, targets: tuple[RestartTarget, ...]) -> None:
    with pytest.raises(ValueError):
        restart_router(targets=targets, status_dir=tmp_path, guard=_guard)


def _spec(tmp_path: Path, command: list[str], timeout_s: float = 30) -> Path:
    store = RestartStore(tmp_path)
    store.write({"id": "r1", "target": "app", "state": "running", "started_ts": time.time(), "timeout_s": timeout_s})
    store.write_spec({"id": "r1", "target": "app", "command": command, "root": str(tmp_path),
                      "timeout_s": timeout_s, "delay_s": 0})
    return store.spec_path


@pytest.mark.parametrize(("command", "timeout_s", "state", "exit_code"), [
    ([sys.executable, "-c", "print('restarted')"], 30, "ok", 0),
    ([sys.executable, "-c", "print('ERROR: reclaim failed'); raise SystemExit(3)"], 30, "failed", 3),
    ([sys.executable, "-c", "import time; time.sleep(10)"], 0.5, "timeout", None),
    ([str(Path("no-such-dir") / "no-such-recipe.exe")], 30, "error", None),
])
def test_the_runner_records_each_ending_as_its_own_state(
    tmp_path: Path, command: list[str], timeout_s: float, state: str, exit_code: Any,
) -> None:
    assert run_spec(_spec(tmp_path, command, timeout_s)) == state
    record = RestartStore(tmp_path).read()
    assert record is not None
    assert (record["state"], record["exit_code"]) == (state, exit_code)
    assert record["finished_at"]


def test_a_failed_run_shows_its_log_tail(tmp_path: Path) -> None:
    run_spec(_spec(tmp_path, [sys.executable, "-c", "print('ERROR: reclaim failed'); raise SystemExit(3)"]))
    last = _client(tmp_path, []).get("/api/restart").json()["last"]
    assert last["log_tail"] == ["ERROR: reclaim failed"]


def _stub_checkout(tmp_path: Path) -> Path:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / "tray.bat").write_text("@echo off\r\necho restarted %1\r\nexit /b 0\r\n", encoding="ascii")
    return checkout


@pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe's executable search is Windows-only")
@pytest.mark.parametrize(("command", "state"), [
    (self_restart.TRAY_RESTART, "ok"),
    # The control: a bare name is what ``cmd`` cannot find once the working
    # directory is off the executable search path, so it must read ``failed``.
    (("cmd.exe", "/c", "tray.bat", "--restart"), "failed"),
])
def test_the_tray_recipe_starts_when_the_cwd_is_off_the_exe_search_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: tuple[str, ...], state: str,
) -> None:
    checkout = _stub_checkout(tmp_path)
    status = tmp_path / "status"
    spec = _spec(status, list(command))
    RestartStore(status).write_spec({
        "id": "r1", "target": "app", "command": list(command), "root": str(checkout),
        "timeout_s": 30, "delay_s": 0,
    })
    monkeypatch.setenv("NoDefaultCurrentDirectoryInExePath", "1")
    assert run_spec(spec) == state


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_launch_root_outside_a_venv_is_the_app_not_the_installed_package(
    platform: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_src = types.ModuleType("src")
    app_src.__path__ = [str(tmp_path / "app" / "src"), str(tmp_path / "site-packages" / "fleet_helpers" / "modules")]
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "prefix", sys.base_prefix)
    monkeypatch.setitem(sys.modules, "src", app_src)
    assert self_restart.launch_root() == tmp_path / "app"


def test_launch_root_keeps_the_launch_spelling(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "prefix", str(Path("E:/apps/my-app/.venv")))
    monkeypatch.setattr(sys, "base_prefix", str(Path("C:/Python311")))
    assert self_restart.launch_root() == Path(os.path.abspath("E:/apps/my-app"))


@pytest.mark.skipif(sys.platform != "win32", reason="taskkill /T is the Windows tray restart's kill")
def test_the_detached_runner_survives_a_tree_kill_of_its_parent(tmp_path: Path) -> None:
    # The kill waits for the recipe to start, which is when a real restart kills: until then
    # the intermediate `cmd.exe` may still tie the runner to the parent's tree. The recipe
    # then outlives the kill, so a runner inside the tree cannot finish first.
    started = tmp_path / "recipe-started"
    spec = _spec(tmp_path, [
        sys.executable, "-c", f"import pathlib, time; pathlib.Path({str(started)!r}).touch(); time.sleep(5)",
    ])
    parent_code = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from src.self_restart import spawn_detached\n"
        f"spawn_detached(Path({str(spec)!r}), Path({str(REPO_ROOT)!r}))\n"
        "print('spawned', flush=True)\n"
        "time.sleep(60)\n"
    )
    parent = subprocess.Popen(
        [sys.executable, "-c", parent_code], cwd=str(REPO_ROOT), stdout=subprocess.PIPE,
        text=True, creationflags=NO_WINDOW,
    )
    try:
        assert parent.stdout is not None
        assert parent.stdout.readline().strip() == "spawned"
        launch_deadline = time.monotonic() + 30
        while not started.exists() and time.monotonic() < launch_deadline:
            time.sleep(0.05)
        assert started.exists(), "the detached runner never started the recipe"
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(parent.pid)], capture_output=True,
                       timeout=30, creationflags=NO_WINDOW, check=False)
        parent.wait(timeout=30)
        deadline = time.monotonic() + 30
        state = None
        while time.monotonic() < deadline:
            record = RestartStore(tmp_path).read() or {}
            state = record.get("state")
            if state != "running":
                break
            time.sleep(0.25)
        assert state == "ok"
    finally:
        if parent.poll() is None:
            parent.kill()
        if parent.stdout is not None:
            parent.stdout.close()


def test_the_sheet_the_module_names_exists_and_calls_its_routes() -> None:
    """The docstring's client half is a real file, where the channel keeps it."""
    named = re.search(r"``(app/webapp/static/\S+\.js)``", self_restart.__doc__)
    assert named, "the module no longer names its sheet"
    sheet = (REPO_ROOT / named[1]).read_text(encoding="utf-8")
    assert "/api/restart" in sheet


@pytest.mark.parametrize("declared", [True, False])
@pytest.mark.parametrize("path", ["/api/restart", "/api/restart/auto-update"])
def test_an_oversized_body_is_refused_and_starts_nothing(tmp_path: Path, path: str, declared: bool) -> None:
    spawned: list[Any] = []
    client = _client(tmp_path, spawned)
    body = json.dumps({"target": APP_TARGET.id, "enabled": True}).encode() + b" " * self_restart.MAX_BODY_BYTES
    reply = client.post(path, content=body if declared else iter([body]), headers=ORIGIN)
    assert reply.status_code == 413
    assert not spawned
