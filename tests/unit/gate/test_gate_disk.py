"""The gate host's disk: one environment per repo, the free-space floor, and what the cleanup may remove."""

from __future__ import annotations

import json
import os
import sys
import time
from collections import namedtuple
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ci"))

import gate_disk  # noqa: E402 -- needs the sys.path line above
import gate_host_cleanup as cleanup  # noqa: E402 -- needs the sys.path line above

Usage = namedtuple("Usage", "total used free")
NOW = time.time()


def folder(path: Path, *, days_old: float = 0, ready: bool = False) -> Path:
    path.mkdir(parents=True)
    (path / "data.bin").write_bytes(b"x" * 100)
    if ready:
        (path / "ready").write_text("3.14\n", encoding="utf-8")
        os.utime(path / "ready", (NOW - days_old * 86400,) * 2)
    os.utime(path, (NOW - days_old * 86400,) * 2)
    return path


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A host with two copies of one repo's environment, three browsers and old and new temp folders."""
    root = tmp_path / "home"
    folder(root / "mac-premerge-cache/app-a/new", ready=True)
    folder(root / "mac-premerge-cache/app-a/old", days_old=2, ready=True)
    folder(root / "mac-premerge-cache/app-a/half")
    folder(root / "remote-gate-cache/app-b/only", days_old=9, ready=True)
    for revision in (998, 1001, 1002):
        folder(root / f"Library/Caches/ms-playwright/webkit-{revision}")
    folder(root / "Library/Caches/pip")
    folder(root / "models/whisper", days_old=99)
    temp = tmp_path / "temp"
    folder(temp / "playwright-artifacts-aB3xYz", days_old=2)
    folder(temp / "playwright-artifacts-cD4xYz")
    folder(temp / "com.apple.tccd", days_old=9)
    folder(temp / "my-scratch-work", days_old=9)
    folder(temp / "app-a-password-0a1b2c3d", days_old=2)
    folder(temp / "app-a-password-notes", days_old=9)
    monkeypatch.setattr(cleanup.Path, "home", classmethod(lambda cls: root))
    monkeypatch.setattr(cleanup.tempfile, "gettempdir", lambda: str(temp))
    monkeypatch.setattr(cleanup.sys, "platform", "linux")
    monkeypatch.setattr(cleanup.rh, "refuse_if_runner_busy", lambda: None)
    return root


REMOVED = ["app-a-password-0a1b2c3d", "half", "old", "pip", "playwright-artifacts-aB3xYz", "webkit-998"]


def everything(home: Path) -> set[Path]:
    return set(home.parent.rglob("*"))


def test_the_report_names_each_item_and_deletes_nothing(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = everything(home)
    assert cleanup.main([]) == 0
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line.startswith("REMOVE")]
    assert sorted(Path(line.split("GB")[1].split("  (")[0].strip()).name for line in lines) == REMOVED
    assert all(line.endswith(")") and " GB " in line for line in lines), "a size and a reason on every line"
    assert "CLEANUP=report items=6" in out
    assert everything(home) == before


def test_apply_removes_the_list_and_nothing_else(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = {p for p in everything(home) if p.is_dir()}
    assert cleanup.main(["--apply"]) == 0
    assert sorted(p.name for p in before - everything(home)) == REMOVED
    out = capsys.readouterr().out
    assert "CLEANUP=applied removed=6 failed=0" in out and "LOCK=released" in out


def test_apply_refuses_while_the_lock_is_held_or_a_job_runs(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    lock = home / ".mac-ci-lock"
    cleanup.mac_lock.acquire(lock, "nightly-1", 0, 60)
    before = everything(home)
    assert cleanup.main(["--apply"]) == 3
    assert everything(home) == before
    cleanup.mac_lock.release(lock, "nightly-1")

    def busy() -> None:
        raise cleanup.rh.unknown("busy", "a job")

    monkeypatch.setattr(cleanup.rh, "refuse_if_runner_busy", busy)
    before = everything(home)
    assert cleanup.main(["--apply"]) == 3
    assert everything(home) == before, "nothing is removed and the lock is freed"
    assert capsys.readouterr().out.count("CLEANUP=refused") == 2


def test_only_a_runtime_without_use_beside_a_used_one_is_selected() -> None:
    def runtime(name: str, **more: object) -> dict[str, object]:
        return {"identifier": name, "state": "Ready", "deletable": True, "platformIdentifier": "ios", "version": "1",
                "build": "b", "path": f"/r/{name}", "sizeBytes": 5, **more}

    used, idle = runtime("used", lastUsedAt="2026-01-01T00:00:00Z"), runtime("idle")
    assert [i.command[-1] for i in cleanup.unused_runtimes(json.dumps({"a": used, "b": idle}))] == ["idle"]
    assert cleanup.unused_runtimes(json.dumps({"b": idle})) == [], "the only runtime stays"


def test_a_simulator_with_apps_installed_by_hand_is_kept(tmp_path: Path) -> None:
    devices = [{"udid": u, "name": u, "state": s} for u, s in
               (("used", "Shutdown"), ("by-hand", "Shutdown"), ("running", "Booted"), ("never-booted", "Shutdown"))]
    for udid in ("used", "by-hand", "running"):
        (tmp_path / udid / "data" / "private").mkdir(parents=True)
    (tmp_path / "by-hand/data/Containers/Bundle/Application/1/Lab.app").mkdir(parents=True)
    items = cleanup.simulator_data(json.dumps({"devices": {"ios": devices}}), tmp_path)
    assert {i.path.parent.name: i.keep for i in items} == {"used": False, "by-hand": True, "running": True}


@pytest.mark.parametrize(("free", "word", "code"), [(40, "ok", 0), (14, "low", 0), (4, "full", 1)])
def test_the_guard_warns_then_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], free: int, word: str, code: int,
) -> None:
    monkeypatch.setattr(gate_disk.shutil, "disk_usage", lambda path: Usage(100 * gate_disk.GB, 0, free * gate_disk.GB))
    assert gate_disk.main(["guard", "--path", str(tmp_path / "not" / "there")]) == code
    out = capsys.readouterr().out
    assert out.startswith(f"DISK={word} {free}.0% free")
    assert ("gate_host_cleanup.py" in out) is (word != "ok")


def test_free_space_that_cannot_be_read_is_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(path: str) -> None:
        raise PermissionError

    monkeypatch.setattr(gate_disk.shutil, "disk_usage", broken)
    assert gate_disk.main(["guard", "--path", str(tmp_path)]) == 3


def test_keep_only_needs_a_finished_environment_to_keep(tmp_path: Path) -> None:
    old = folder(tmp_path / "app/old", ready=True)
    new = folder(tmp_path / "app/new")
    assert gate_disk.main(["keep-only", "--env", str(new)]) == 3 and old.exists()
    (new / "ready").touch()
    assert gate_disk.main(["keep-only", "--env", str(new)]) == 0
    assert new.exists() and not old.exists()


def test_the_pre_merge_script_guards_the_build_and_prunes_after_it() -> None:
    script = (REPO_ROOT / "scripts/ci/mac_premerge_remote.sh").read_text(encoding="utf-8")
    steps = ['"$GATE_DISK" guard', "  build_venv || finish", 'touch "$VENV/ready"', '"$GATE_DISK" keep-only']
    found = [script.index(step) for step in steps]
    assert found == sorted(found)
