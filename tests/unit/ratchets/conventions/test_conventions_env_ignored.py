"""The `env-ignored` rule: secrets live in `.env`, so the repo's own `.gitignore` must ignore it.

A `.gitignore` without the line shows a stray `.env` as an ordinary untracked file, one `git add -A`
away from a commit. The scaffold's own file is held here too: repos cloned from it inherit its lines.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts.ratchets import conventions_ratchet as cr
from src.no_window import NO_WINDOW
from tests._git_repo import git, write

RULE = "env-ignored"
REPO_ROOT = Path(__file__).resolve().parents[4]


def repo(root: Path, gitignore: str | None) -> Path:
    git(root, "init", "-q")
    write(root, ".fleet.toml", f'[conventions_ratchet]\nenabled = true\nrules = ["{RULE}"]\n')
    write(root, "src/app.py", "VALUE = 1\n")
    if gitignore is not None:
        write(root, ".gitignore", gitignore)
    return root


def check(root: Path) -> int:
    """The gate's own call against an empty baseline."""
    write(root, cr.DEFAULT_BASELINE, '{"version": 1, "entries": []}\n')
    return cr.run(root, init=False, update=False, allow_additions=False)


def test_the_scaffold_gitignore_ignores_env_files_and_keeps_the_sample_tracked(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    write(tmp_path, ".gitignore", (REPO_ROOT / ".gitignore").read_text(encoding="utf-8"))
    for name in (".env", ".env.local", "app/.env", ".env.example", "app/.env.example"):
        write(tmp_path, name, "KEY=\n", track=False)
    # `core.excludesFile` points nowhere, so only the copied file decides.
    listed = subprocess.run(
        ["git", "-c", f"core.excludesFile={tmp_path / 'none'}", "ls-files", "--others", "--exclude-standard"],
        cwd=tmp_path, check=True, capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW,
    ).stdout.splitlines()
    assert sorted(p for p in listed if ".env" in p) == [".env.example", "app/.env.example"]


@pytest.mark.parametrize(
    "gitignore",
    [
        pytest.param(None, id="no-gitignore"),
        pytest.param("*.log\n", id="no-line"),
        pytest.param(".env.local\n.env.*\n", id="only-the-variants"),
        pytest.param(".env\n!.env\n", id="negated-again"),
        pytest.param("app/.env\n", id="only-a-subfolder"),
    ],
)
def test_a_gitignore_that_leaves_env_open_fails_by_name(
    tmp_path: Path, gitignore: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check(repo(tmp_path, gitignore)) == cr.EXIT_RISE
    assert f".gitignore:1: [{RULE}]" in capsys.readouterr().out


@pytest.mark.parametrize("line", [".env", "/.env", ".env*", "*.env"])
def test_every_spelling_that_ignores_env_passes(tmp_path: Path, line: str) -> None:
    assert check(repo(tmp_path, f"{line}\n")) == cr.EXIT_PASS


def test_a_machine_local_ignore_does_not_count(tmp_path: Path) -> None:
    root = repo(tmp_path, "*.log\n")
    write(root, ".git/info/exclude", ".env\n", track=False)
    assert check(root) == cr.EXIT_RISE


def test_a_committed_env_file_fails_even_with_the_line(tmp_path: Path) -> None:
    root = repo(tmp_path, ".env\n")
    write(root, ".env", "KEY=\n", track=False)
    git(root, "add", "-f", ".env")
    assert check(root) == cr.EXIT_RISE


def test_a_git_that_cannot_answer_is_not_confirmed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = repo(tmp_path, ".env\n")
    real = cr._git

    def broken(where: Path, args: list[str]):  # noqa: ANN202 -- mirrors cr._git
        return real(where, ["check-ignore", "--no-such-flag"] if args[0] == "check-ignore" else args)

    monkeypatch.setattr(cr, "_git", broken)
    assert check(root) == cr.EXIT_NOT_CONFIRMED
