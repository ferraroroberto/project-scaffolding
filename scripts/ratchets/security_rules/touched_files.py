"""Which files a change touches, and what a new finding does to the gate because of it.

Vendor-verbatim, part of the folder component `security_rules`; loaded by `security_ratchet.py`.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Protocol, TypeVar

#: `security_ratchet._run(command, folder, tool, environment)`; raises a `RuntimeError` when the tool does not answer.
Run = Callable[[list[str], Path, str, "dict[str, str] | None"], "subprocess.CompletedProcess[str]"]


class _Found(Protocol):
    @property
    def severity(self) -> str: ...
    @property
    def file(self) -> str: ...


F = TypeVar("F", bound=_Found)


def touched_files(root: Path, base_ref: str, run: Run) -> set[str] | None:
    """Files the change touches: the diff from the merge base with `base_ref`, plus new files. None: unknown."""
    def git(*args: str) -> str | None:
        try:
            proc = run(["git", *args], root, "git", {"GIT_OPTIONAL_LOCKS": "0"})
        except RuntimeError:
            return None
        return proc.stdout if proc.returncode == 0 else None

    base = git("merge-base", "HEAD", base_ref)
    changed = git("diff", "--name-only", base.strip()) if base else None
    new = git("ls-files", "--others", "--exclude-standard")
    return None if changed is None or new is None else {ln.strip() for ln in (changed + new).splitlines() if ln.strip()}


def classify(  # noqa: UP047 -- a bracketed type parameter needs Python 3.12, and an adopter may run 3.11
    new: Iterable[F], touched: set[str] | None, strict: bool = False,
) -> tuple[list[F], list[F], list[F]]:
    """(blocking, listed, unjudged): High or a touched file blocks, under `strict` every one; unknown touch is unjudged."""
    blocking, listed, unjudged = [], [], []
    for f in new:
        if strict or f.severity == "high" or (touched is not None and f.file in touched):
            blocking.append(f)
        elif touched is None:
            unjudged.append(f)
        else:
            listed.append(f)
    return blocking, listed, unjudged
