"""What the UX surface ratchet asks git: the files of the tree, and whether a change touches the generated page.

Stdlib-only; `ux_surface_ratchet.py` loads it as a sibling and reports a
`GitError` as not confirmed. Rules: docs/ratchets/web/ux-surface-ratchet.md.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

GIT_TIMEOUT_S = 120
#: The ref a change is measured from when deciding whether it touches a committed page.
BASE_REF = "origin/main"

# Vendor-verbatim module: derives the flag locally (the shared `src/no_window.py`
# would not resolve in a consumer tree), the documented exception.
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class GitError(RuntimeError):
    """git could not start, timed out or could not list the tree."""


def _git(root: Path, args: list[str]) -> subprocess.CompletedProcess[bytes]:
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")  # a read-only sweep must not leave index locks
    try:
        return subprocess.run(
            ["git", *args], cwd=root, capture_output=True, env=env, stdin=subprocess.DEVNULL,
            creationflags=_NO_WINDOW, timeout=GIT_TIMEOUT_S, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"git {args[0]} timed out after {GIT_TIMEOUT_S}s") from exc
    except OSError as exc:
        raise GitError(f"git could not start: {exc}") from exc


def tracked_files(root: Path) -> list[str]:
    """Repo-relative, forward-slash paths of every tracked or untracked-but-not-ignored file."""
    args = ["ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    proc = _git(root, args)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise GitError(f"git {' '.join(args)} exited {proc.returncode}: {detail[-1] if detail else '(no output)'}")
    return sorted(p for p in proc.stdout.decode("utf-8", "replace").split("\0") if p)


def page_touched(root: Path, page: str) -> bool | None:
    """Does the change add or edit `page`? None when there is no merge base to measure it from."""
    others = _git(root, ["ls-files", "--others", "--exclude-standard", "--", page])
    if others.returncode != 0:
        return None
    if others.stdout.strip():
        return True
    base = _git(root, ["merge-base", "HEAD", BASE_REF])
    if base.returncode != 0:
        return None
    changed = _git(root, ["diff", "--name-only", base.stdout.decode("ascii", "replace").strip(), "--", page])
    return bool(changed.stdout.strip()) if changed.returncode == 0 else None
