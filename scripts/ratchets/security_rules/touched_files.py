"""Which files a change touches, what a run therefore reads, and what a new finding does to the gate.

A per-change run is scoped to the change: Semgrep reads the touched files, and a dependency audit runs only
when a dependency file is among them. Every other reader, the secret scan included, reads the whole tree.
A full run reads everything: see `mode`.

Vendor-verbatim, part of the folder component `security_rules`; loaded by `security_ratchet.py`.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Iterable, Sequence
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Protocol, TypeVar

#: `security_ratchet._run(command, folder, tool, environment)`; raises a `RuntimeError` when the tool does not answer.
Run = Callable[[list[str], Path, str, "dict[str, str] | None"], "subprocess.CompletedProcess[str]"]


class _Found(Protocol):
    @property
    def severity(self) -> str: ...
    @property
    def file(self) -> str: ...


F = TypeVar("F", bound=_Found)

#: `full`: read everything, judge as a change does. `daily`: read everything, and every new finding fails.
SCAN_ENV = "FLEET_SECURITY_SCAN"
FULL, DAILY = "full", "daily"
#: The tools that ask an advisory database about dependencies, not about the change's code.
ADVISORY_TOOLS = ("pip-audit", "osv-scanner", "npm-audit")
#: A file name that can change which dependencies are installed.
DEPENDENCY_NAMES = ("requirements*.txt", "requirements*.in", "constraints*.txt", "pyproject.toml", "setup.py", "setup.cfg",
                    "package.json", "npm-shrinkwrap.json", "*.lock", "*-lock.json", "*-lock.yaml", "go.mod", "go.sum",
                    "pom.xml", "*.gradle", "*.csproj", "packages.config")


def mode(tier_is_weekly: bool) -> str:
    """`daily`, `full`, or empty for a run scoped to the change. The weekly tier judges everything, so it is full."""
    asked = os.environ.get(SCAN_ENV, "")
    return asked if asked in (FULL, DAILY) else FULL if tier_is_weekly else ""


def _dependency_file(path: str, requirements: Sequence[str]) -> bool:
    name = PurePosixPath(path).name
    return (path in requirements or PurePosixPath(path).parent.name == "requirements" and name.endswith((".txt", ".in"))
            or any(fnmatchcase(name, pattern) for pattern in DEPENDENCY_NAMES))


def not_started(tools: Iterable[str], scope: set[str] | None, requirements: Sequence[str]) -> list[str]:
    """The listed tools a run scoped to `scope` does not start at all; none when the run is full (`scope` None)."""
    if scope is None:
        return []
    audits = any(_dependency_file(path, requirements) for path in scope)
    return [t for t in tools if (t in ADVISORY_TOOLS and not audits) or (t == "semgrep" and not scope)]


def judged(tool: str, file: str, scope: set[str] | None, skipped: Sequence[str]) -> bool:
    """True when this run would have seen a finding of `tool` in `file`, so its absence means it is gone."""
    return tool not in skipped and (tool != "semgrep" or scope is None or file in scope)


def scope_line(scope: set[str] | None, skipped: Sequence[str], tools: Sequence[str]) -> str:
    """What a run scoped to the change did not read; empty for a full run."""
    if scope is None:
        return ""
    parts = [f"semgrep read only the {len(scope)} file(s) this change touches"] if "semgrep" in tools and scope else []
    if skipped:
        parts.append(f"not run: {', '.join(skipped)}")
    if not parts:
        return ""
    return (f"security ratchet: CHANGED FILES -- {'; '.join(parts)}. The rest is not checked as clean here: "
            "the daily full scan judges it")


def touched_files(root: Path, base_ref: str, run: Run) -> set[str] | None:
    """Files the change touches: the diff from the merge base with `base_ref`, plus new files. None: unknown."""
    def git(*args: str) -> str | None:
        try:
            proc = run(["git", *args], root, "git", {"GIT_OPTIONAL_LOCKS": "0"})
        except RuntimeError:
            return None
        return proc.stdout if proc.returncode == 0 else None

    base = git("merge-base", "HEAD", base_ref)
    # `-z`: git quotes a non-ASCII name otherwise, and a quoted name matches no file to read.
    changed = git("diff", "--name-only", "-z", base.strip()) if base else None
    new = git("ls-files", "--others", "--exclude-standard", "-z")
    return None if changed is None or new is None else {name for name in (changed + new).split("\0") if name.strip()}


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
