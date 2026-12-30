"""Throwaway git repos for the ratchet tests: run git in one, write and track a file."""

from __future__ import annotations

import subprocess
from pathlib import Path

from src.no_window import NO_WINDOW


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, creationflags=NO_WINDOW)


def init_repo(path: Path, *, bare: bool = False) -> None:
    """A new repo at `path` whose first branch is `main`.

    Two steps because `git init -b` needs Git 2.28; `symbolic-ref` works on older versions.
    """
    flags = ["--bare"] if bare else []
    subprocess.run(["git", "init", "-q", *flags, str(path)], check=True, capture_output=True, creationflags=NO_WINDOW)
    git(path, "symbolic-ref", "HEAD", "refs/heads/main")


def write(root: Path, rel: str, text: str, *, track: bool = True) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    if track:
        git(root, "add", "-f", rel)
