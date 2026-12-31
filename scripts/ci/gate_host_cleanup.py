"""Frees disk space on a gate host by removing caches that rebuild or download themselves.

Runs on the host, under its own ``python3`` (standard library only, Python 3.9 compatible), from a
disposable clone (docs/testing/remote-gate-hosts.md, "Disk space").

Without options it only reports: one ``REMOVE`` line per item (size, path, why it is rebuildable), one
``KEEP`` line per item left for the owner, and the free space. ``--apply`` takes the host's CI lock,
confirms that no nightly job runs, makes the list again and removes exactly what it prints.

What it can select is the closed list in ``find_items``; everything else on the host is out of reach.
A simulator with an app or a home-screen web app installed is never selected: that was put there by hand.

The last line is ``CLEANUP=report|applied|partial|refused ...``: exit 0 for the first two, 1 when an
item could not be removed, 3 when the lock, the runner's state or the simulators could not be confirmed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import gate_disk  # noqa: E402 -- needs the sys.path lines above
import mac_lock  # noqa: E402 -- needs the sys.path lines above
import remote_gate_host as rh  # noqa: E402 -- needs the sys.path lines above

from src.no_window import NO_WINDOW  # noqa: E402 -- needs the sys.path lines above

ENV_CACHES = ("mac-premerge-cache", "remote-gate-cache")
KEEP_BROWSERS = 2
TEMP_AGE_S = 86400
# What the fleet's test suites, Playwright and pip call their temp folders: a purpose only a test has, then
# the random tail `mkdtemp` adds. A name outside this list is somebody else's and stays.
TEMP_NAMES = re.compile(
    r"^([a-z][a-z0-9_-]*-(password|usage|synthetic|e2e-data|test-data|hook-stub|jobs-stub|jobs-novenv)-[a-z0-9_]{8}"
    r"|playwright-artifacts-\w+|playwright_chromiumdev_profile-\w+"
    r"|pip-(unpack|metadata|install|build-tracker|ephem-wheel-cache)-[a-z0-9_]{8})$"
)
SIMCTL_CAP_S = 300
DU_CAP_S = 120
# Few enough to leave the host's speech-to-text service its disk and cores.
SIZE_WORKERS = 4


class Unconfirmed(Exception):
    """A fact the cleanup depends on could not be established."""


@dataclass
class Item:
    path: Path
    why: str
    size: int = 0
    # A simctl command that removes the item; empty: delete the folder.
    command: tuple[str, ...] = ()
    keep: bool = False


def tree_size(path: Path) -> int:
    """Bytes on disk under *path*, links not followed."""
    if os.name != "nt":
        # `du` walks a tree several times faster than Python; the walk below stands in when it cannot answer.
        try:
            done = subprocess.run(["du", "-sk", str(path)], capture_output=True, text=True, errors="replace",
                                  stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=DU_CAP_S, check=False)
            return int(done.stdout.split()[0]) * 1024
        except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
            pass
    total = 0
    for folder, _dirs, files in os.walk(str(path)):
        for name in files:
            try:
                info = os.lstat(os.path.join(folder, name))
            except OSError:
                continue
            total += getattr(info, "st_blocks", 0) * 512 or info.st_size
    return total


def _folders(parent: Path) -> list[Path]:
    return sorted(p for p in parent.iterdir() if p.is_dir() and not p.is_symlink()) if parent.is_dir() else []


def old_environments(home: Path) -> list[Item]:
    """Every cached environment except each repo's newest finished one, in both caches."""
    def used(env: Path) -> float:
        return max(env.stat().st_mtime, (env / "ready").stat().st_mtime)

    items = []
    for cache in ENV_CACHES:
        for repo in _folders(home / cache):
            envs = _folders(repo)
            finished = [e for e in envs if (e / "ready").is_file()]
            newest = max(finished, key=used) if finished else None
            for env in envs:
                if env != newest:
                    why = "older environment, rebuilt from the repo's requirements" if env in finished else "half-built environment"
                    items.append(Item(env, why))
    return items


def old_browsers(cache: Path) -> list[Item]:
    """Playwright browser folders beyond the newest ``KEEP_BROWSERS`` revisions of each browser."""
    families: dict[str, list[tuple[int, Path]]] = {}
    for folder in _folders(cache):
        match = re.match(r"^([a-z_]+)-(\d+)$", folder.name)
        if match:
            families.setdefault(match[1], []).append((int(match[2]), folder))
    return [
        Item(folder, "old Playwright browser, downloaded again by `playwright install` when a run needs it")
        for revisions in families.values() for _number, folder in sorted(revisions, reverse=True)[KEEP_BROWSERS:]
    ]


def temp_leftovers(temp: Path, now: float) -> list[Item]:
    """Test, Playwright and pip temp folders untouched for a day."""
    found = [p for p in _folders(temp) if TEMP_NAMES.match(p.name)]
    for root in temp.glob("pytest-of-*"):
        found += [p for p in _folders(root) if re.match(r"^pytest-\d+$", p.name)]
    return [Item(p, "temp folder a finished test or install run left behind")
            for p in found if now - p.stat().st_mtime > TEMP_AGE_S]


def simctl(*args: str) -> str:
    try:
        done = subprocess.run(
            ["xcrun", "simctl", *args], capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW, timeout=SIMCTL_CAP_S, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Unconfirmed(f"simctl {args[0]}: {exc.__class__.__name__}") from None
    if done.returncode != 0:
        raise Unconfirmed(f"simctl {args[0]} exited {done.returncode}: {done.stderr.strip()[-160:]}")
    return done.stdout


def unused_runtimes(listing: str) -> list[Item]:
    """Simulator runtimes with no recorded use, where another ready runtime of the platform has one."""
    # state-literal-exempt: simctl's own word in its JSON answer
    runtimes = [r for r in json.loads(listing).values() if r.get("state") == "Ready"]
    used = {r["platformIdentifier"] for r in runtimes if r.get("lastUsedAt")}
    return [
        Item(Path(r["path"]), f"simulator runtime {r['version']} ({r['build']}) with no recorded use, downloaded again by Xcode",
             int(r.get("sizeBytes", 0)), ("runtime", "delete", r["identifier"]))
        for r in runtimes
        if not r.get("lastUsedAt") and r.get("deletable") and r["platformIdentifier"] in used
    ]


def simulator_data(listing: str, folder: Path) -> list[Item]:
    """The data of each shut-down simulator that has been used; the simulator itself stays."""
    items = []
    for devices in json.loads(listing)["devices"].values():
        for device in devices:
            data = folder / device["udid"] / "data"
            # A simulator nobody booted has no Library/Caches of its own worth erasing.
            if not (data / "private").is_dir():
                continue
            item = Item(data, f"data of the simulator {device['name']}, recreated at its next boot",
                        command=("erase", device["udid"]))
            by_hand = [*data.glob("Containers/Bundle/Application/*/*.app"), *data.glob("Library/WebClips/*")]
            if by_hand:
                item.keep, item.why = True, f"simulator {device['name']} holds {len(by_hand)} apps installed by hand"
            elif device.get("state") != "Shutdown":
                item.keep, item.why = True, f"simulator {device['name']} is running"
            items.append(item)
    return items


def find_items(home: Path, temp: Path, now: float) -> list[Item]:
    """Everything this script may remove or reports as kept, sizes filled in."""
    items = old_environments(home)
    items += old_browsers(home / "Library" / "Caches" / "ms-playwright")
    items += old_browsers(home / ".cache" / "ms-playwright")
    for pip_cache in (home / "Library" / "Caches" / "pip", home / ".cache" / "pip"):
        if pip_cache.is_dir():
            items.append(Item(pip_cache, "pip download cache, downloaded again on the next install"))
    items += temp_leftovers(temp, now)
    if sys.platform == "darwin":
        items += unused_runtimes(simctl("runtime", "list", "-j"))
        devices = home / "Library" / "Developer" / "CoreSimulator" / "Devices"
        items += simulator_data(simctl("list", "devices", "-j"), devices)
    with ThreadPoolExecutor(SIZE_WORKERS) as pool:
        for item, size in zip(items, pool.map(lambda i: i.size or tree_size(i.path), items)):
            item.size = size
    return items


def remove(item: Item) -> str:
    """Remove *item*; the reason it is still there, or an empty string."""
    if item.command:
        try:
            simctl(*item.command)
        except Unconfirmed as exc:
            # security-exempt: a line on this command's own terminal, no server answers with it
            return str(exc)
        return ""
    shutil.rmtree(str(item.path), ignore_errors=True)
    return "could not be deleted whole" if item.path.exists() else ""


def gigabytes(size: int) -> str:
    return f"{size / gate_disk.GB:.2f} GB"


def report(items: list[Item], home: Path) -> int:
    """Print the list, largest first; returns the bytes the REMOVE lines add up to."""
    for item in sorted(items, key=lambda i: -i.size):
        print(f"{'KEEP  ' if item.keep else 'REMOVE'} {gigabytes(item.size):>9}  {item.path}  ({item.why})")
    print(f"DISK {gate_disk.state(home)[1]}")
    return sum(item.size for item in items if not item.keep)


def apply(home: Path, temp: Path) -> int:
    """Take the lock, confirm the runner is idle, then list and remove."""
    lock, owner = home / ".mac-ci-lock", f"cleanup-{int(time.time())}"
    code, line = mac_lock.acquire(lock, owner, 0, rh.LOCK_STALE_S)
    if code != mac_lock.EXIT_OK:
        print(f"CLEANUP=refused reason={line}")
        return 3
    try:
        rh.refuse_if_runner_busy()
        items = find_items(home, temp, time.time())
        report(items, home)
        chosen = [item for item in items if not item.keep]
        failed = 0
        for item in chosen:
            why = remove(item)
            if why:
                failed += 1
                print(f"FAILED {item.path}: {why}")
        print(f"DISK {gate_disk.state(home)[1]}")
        print(f"CLEANUP={'partial' if failed else 'applied'} removed={len(chosen) - failed} failed={failed}")
        return 1 if failed else 0
    except rh.Stop as stop:
        print(f"CLEANUP=refused reason={stop.reason} {stop.detail}")
        return 3
    finally:
        print(mac_lock.release(lock, owner)[1])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="remove what the report lists (default: report only)")
    args = parser.parse_args(argv)
    home, temp = Path.home(), Path(tempfile.gettempdir())
    try:
        if args.apply:
            return apply(home, temp)
        items = find_items(home, temp, time.time())
        total = report(items, home)
        print(f"CLEANUP=report items={sum(not i.keep for i in items)} would_free={gigabytes(total)}")
        return 0
    except Unconfirmed as exc:
        print(f"CLEANUP=refused reason={exc}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
