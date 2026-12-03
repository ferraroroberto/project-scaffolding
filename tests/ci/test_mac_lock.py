"""`scripts/ci/mac_lock.py`: one holder at a time, a dead holder's lock is broken, a release frees only its own."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "ci"))

import mac_lock  # noqa: E402 -- needs the sys.path line above


class Clock:
    def __init__(self, start: float = 1_000_000.0) -> None:
        self.t = start
        self.slept: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.t += s


def test_first_caller_acquires_and_writes_its_owner(tmp_path: Path) -> None:
    lock = tmp_path / "lock"
    clock = Clock()
    code, line = mac_lock.acquire(lock, "premerge-a", 0, 600, clock.now, clock.sleep)
    assert (code, line) == (0, "LOCK=acquired owner=premerge-a")
    assert mac_lock.read_owner(lock) == ("premerge-a", clock.t)


def test_a_held_lock_without_wait_is_busy_at_once(tmp_path: Path) -> None:
    lock = tmp_path / "lock"
    clock = Clock()
    mac_lock.acquire(lock, "nightly-1-repo", 0, 600, clock.now, clock.sleep)
    clock.t += 30
    code, line = mac_lock.acquire(lock, "premerge-b", 0, 600, clock.now, clock.sleep)
    assert (code, line) == (1, "LOCK=held owner=nightly-1-repo age=30")
    assert clock.slept == []


def test_a_waiter_gets_the_lock_once_it_is_released(tmp_path: Path) -> None:
    lock = tmp_path / "lock"
    clock = Clock()
    mac_lock.acquire(lock, "premerge-a", 0, 3600, clock.now, clock.sleep)

    def sleep_then_release(s: float) -> None:
        clock.sleep(s)
        mac_lock.release(lock, "premerge-a")

    code, line = mac_lock.acquire(lock, "nightly-1-repo", 1800, 3600, clock.now, sleep_then_release)
    assert (code, line) == (0, "LOCK=acquired owner=nightly-1-repo")
    assert clock.slept == [mac_lock.POLL_S]


def test_a_waiter_gives_up_after_its_wait(tmp_path: Path) -> None:
    lock = tmp_path / "lock"
    clock = Clock()
    mac_lock.acquire(lock, "premerge-a", 0, 3600, clock.now, clock.sleep)
    code, line = mac_lock.acquire(lock, "nightly-1-repo", 60, 3600, clock.now, clock.sleep)
    assert code == 1 and line.startswith("LOCK=held owner=premerge-a")
    assert sum(clock.slept) >= 60


def test_a_stale_lock_is_broken(tmp_path: Path) -> None:
    lock = tmp_path / "lock"
    clock = Clock()
    mac_lock.acquire(lock, "premerge-dead", 0, 600, clock.now, clock.sleep)
    clock.t += 601
    code, line = mac_lock.acquire(lock, "nightly-1-repo", 0, 600, clock.now, clock.sleep)
    assert (code, line) == (0, "LOCK=acquired owner=nightly-1-repo")


def test_release_frees_only_its_own_lock(tmp_path: Path) -> None:
    lock = tmp_path / "lock"
    clock = Clock()
    mac_lock.acquire(lock, "premerge-a", 0, 600, clock.now, clock.sleep)
    assert mac_lock.release(lock, "nightly-1-repo") == (1, "LOCK=not-ours owner=premerge-a")
    assert lock.exists()
    assert mac_lock.release(lock, "premerge-a") == (0, "LOCK=released owner=premerge-a")
    assert not lock.exists()
    assert mac_lock.release(lock, "premerge-a")[0] == 1


def test_cli_refuses_an_unsafe_owner_label(tmp_path: Path, capsys) -> None:
    code = mac_lock.main(["acquire", "--lock", str(tmp_path / "lock"), "--owner", "a b;rm", "--stale", "60"])
    assert code == 3
    assert capsys.readouterr().out.startswith("LOCK=unknown")
    assert not (tmp_path / "lock").exists()
