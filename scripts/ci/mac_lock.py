"""The one lock that keeps the Mac's WebKit runs from overlapping.

The nightly's per-adopter job (``.github/workflows/nightly-mac.yml``) and the
pre-merge check (``scripts/ci/mac_premerge.py``) both drive WebKit on the same
Mac, which is also a speech-to-text host. GitHub's ``concurrency`` group
serialises nightly runs only, so both sides take this lock as well
(``docs/testing/mac-runner.md``, "Pre-merge check"), and so does the remote gate
(``docs/testing/remote-gate-hosts.md``), on every host it uses:

* ``acquire --lock DIR --owner LABEL --wait S --stale S`` creates *DIR* with
  ``mkdir`` (atomic: exactly one caller wins) and writes its owner file. A held
  lock is waited on for up to *--wait* seconds (``0`` = give up at once); a lock
  older than *--stale* seconds belongs to a holder that died, and is broken.
* ``release --lock DIR --owner LABEL`` removes *DIR* only when *LABEL* holds it,
  so a late release never frees someone else's lock.

Each call ends on one ``LOCK=`` line: exit 0 ``acquired``/``released``, exit 1
``held`` (by another owner after the wait) or ``not-ours``, exit 3 ``unknown``
when the lock folder cannot be read or written. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.safe_files import runtime_files  # noqa: E402 -- needs the sys.path line above

OWNER_FILE = "owner"
POLL_S = 10
_LABEL = re.compile(r"^[A-Za-z0-9._:-]{1,120}$")

EXIT_OK = 0
EXIT_BUSY = 1
EXIT_UNKNOWN = 3


def read_owner(lock: Path) -> tuple[str, float] | None:
    """``(label, created epoch)`` of a held lock; None when the owner file is missing or unreadable."""
    try:
        label, created = (lock / OWNER_FILE).read_text(encoding="utf-8").split()[:2]
        return label, float(created)
    except (OSError, ValueError):
        return None


def _break(lock: Path) -> None:
    (lock / OWNER_FILE).unlink(missing_ok=True)
    lock.rmdir()


def acquire(
    lock: Path, owner: str, wait_s: float, stale_s: float,
    now: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
) -> tuple[int, str]:
    """``(exit code, LOCK line)`` of one acquire attempt, waiting up to *wait_s* for a held lock."""
    deadline = now() + wait_s
    while True:
        try:
            lock.mkdir(parents=False)  # runtime-write-exempt: the atomic mkdir is the lock, at a caller-named path
        except FileExistsError:
            held = read_owner(lock)
            # A folder with no readable owner file is a holder that died between mkdir and write.
            age = now() - (held[1] if held else lock.stat().st_mtime)
            if age > stale_s:
                try:
                    _break(lock)
                except OSError as exc:
                    return EXIT_UNKNOWN, f"LOCK=unknown reason=could not break a stale lock ({exc.__class__.__name__})"
                continue
            if now() >= deadline:
                return EXIT_BUSY, f"LOCK=held owner={held[0] if held else 'unknown'} age={int(age)}"
            sleep(POLL_S)
            continue
        except OSError as exc:
            return EXIT_UNKNOWN, f"LOCK=unknown reason=could not create the lock ({exc.__class__.__name__})"
        try:
            runtime_files.save_text(lock / OWNER_FILE, f"{owner} {now():.0f}\n")
        except OSError as exc:
            return EXIT_UNKNOWN, f"LOCK=unknown reason=could not write the owner file ({exc.__class__.__name__})"
        return EXIT_OK, f"LOCK=acquired owner={owner}"


def release(lock: Path, owner: str) -> tuple[int, str]:
    """``(exit code, LOCK line)``: free *lock* only when *owner* holds it."""
    if not lock.exists():
        return EXIT_BUSY, "LOCK=not-ours reason=no lock is held"
    held = read_owner(lock)
    if held is None or held[0] != owner:
        return EXIT_BUSY, f"LOCK=not-ours owner={held[0] if held else 'unknown'}"
    try:
        _break(lock)
    except OSError as exc:
        return EXIT_UNKNOWN, f"LOCK=unknown reason=could not remove the lock ({exc.__class__.__name__})"
    return EXIT_OK, f"LOCK=released owner={owner}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    get = sub.add_parser("acquire")
    get.add_argument("--lock", required=True, type=Path)
    get.add_argument("--owner", required=True)
    get.add_argument("--wait", type=float, default=0.0)
    get.add_argument("--stale", type=float, required=True)
    put = sub.add_parser("release")
    put.add_argument("--lock", required=True, type=Path)
    put.add_argument("--owner", required=True)
    args = parser.parse_args(argv)
    if not _LABEL.match(args.owner):
        print("LOCK=unknown reason=owner label outside the allowed characters")
        return EXIT_UNKNOWN
    if args.cmd == "acquire":
        code, line = acquire(args.lock, args.owner, args.wait, args.stale)
    else:
        code, line = release(args.lock, args.owner)
    print(line, flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
