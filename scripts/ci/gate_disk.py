"""Keeps a gate host's disk from filling: the free-space guard and the one-environment-per-repo rule.

Used by the remote gate (``remote_gate_host.py``), the pre-merge check
(``mac_premerge_remote.sh``) and the cleanup (``gate_host_cleanup.py``), on the host's own
``python3``: standard library only, Python 3.9 compatible.

* ``guard --path DIR`` prints one ``DISK=`` line. ``ok`` and ``low`` exit 0, ``full`` exits 1 and
  ``unknown`` exits 3; a caller builds no environment on the last two.
* ``keep-only --env DIR`` deletes every other environment of the same repo (``DIR``'s siblings).

The levels are the local LLM hub's own ``disk_free_percent`` levels, so the hub's health check warns
about the same host at the same point (docs/testing/remote-gate-hosts.md, "Disk space").
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

WARN_PERCENT = 15.0
FLOOR_PERCENT = 5.0
GB = 1024 ** 3

EXITS = {"ok": 0, "low": 0, "full": 1, "unknown": 3}


def state(path: Path) -> tuple[str, str]:
    """``(ok|low|full|unknown, detail)`` for the volume that holds *path* or its nearest existing parent."""
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(str(probe))
    except OSError as exc:
        return "unknown", f"free disk space could not be read ({exc.__class__.__name__})"
    if not usage.total:
        return "unknown", "free disk space could not be read (the volume reports no size)"
    percent = 100.0 * usage.free / usage.total
    detail = f"{percent:.1f}% free, {usage.free / GB:.1f} GB"
    if percent < FLOOR_PERCENT:
        return "full", f"{detail}, below the {FLOOR_PERCENT:g}% floor for a new environment: run gate_host_cleanup.py"
    if percent < WARN_PERCENT:
        return "low", f"{detail}, below {WARN_PERCENT:g}%: run gate_host_cleanup.py"
    return "ok", detail


def keep_only(env: Path) -> list[str]:
    """Delete the other environments in *env*'s repo folder; returns the names that are gone."""
    removed = []
    for other in sorted(env.parent.iterdir()):
        if other.name != env.name and other.is_dir() and not other.is_symlink():
            shutil.rmtree(str(other), ignore_errors=True)
            if not other.exists():
                removed.append(other.name)
    return removed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("guard").add_argument("--path", required=True, type=Path)
    sub.add_parser("keep-only").add_argument("--env", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.cmd == "guard":
        word, detail = state(args.path)
        print(f"DISK={word} {detail}", flush=True)
        return EXITS[word]
    if not (args.env / "ready").is_file():
        print("KEEP_ONLY=refused reason=the environment to keep is not a finished one", flush=True)
        return 3
    print(f"KEEP_ONLY=done removed={len(keep_only(args.env))}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
