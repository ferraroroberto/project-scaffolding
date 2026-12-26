"""The `launcher-tmp-ignored` rule: the repo's own `.gitignore` must ignore `.launcher-tmp/`.

App Launcher saves pasted images and uploads there, inside the session's project folder. A global
ignore on one computer hides them on that computer only; every other clone lists them as untracked.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.ratchets import conventions_ratchet as cr
from tests._git_repo import git, write

RULE = "launcher-tmp-ignored"
REPO_ROOT = Path(__file__).resolve().parents[4]


def repo(root: Path, gitignore: str | None, rules: tuple[str, ...] = (RULE,)) -> Path:
    root.mkdir(exist_ok=True)
    git(root, "init", "-q")
    listed = ", ".join(f'"{rule}"' for rule in rules)
    write(root, ".fleet.toml", f"[conventions_ratchet]\nenabled = true\nrules = [{listed}]\n")
    write(root, "src/app.py", "VALUE = 1\n")
    if gitignore is not None:
        write(root, ".gitignore", gitignore)
    return root


def check(root: Path) -> int:
    """The gate's own call against an empty baseline."""
    write(root, cr.DEFAULT_BASELINE, '{"version": 1, "entries": []}\n')
    return cr.run(root, init=False, update=False, allow_additions=False)


def global_ignore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str) -> None:
    """Give the ratchet's `git` a machine-wide excludes file holding `line`."""
    write(tmp_path, "machine/ignore", f"{line}\n", track=False)
    excludes = (tmp_path / "machine" / "ignore").as_posix()
    write(tmp_path, "machine/config", f'[core]\n\texcludesFile = "{excludes}"\n', track=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "machine" / "config"))


def test_the_scaffold_gitignore_passes(tmp_path: Path) -> None:
    assert check(repo(tmp_path, (REPO_ROOT / ".gitignore").read_text(encoding="utf-8"))) == cr.EXIT_PASS


@pytest.mark.parametrize(
    "gitignore",
    [
        pytest.param(None, id="no-gitignore"),
        pytest.param("*.log\n", id="no-line"),
        pytest.param(".launcher-tmp/\n!.launcher-tmp/\n", id="negated-again"),
        pytest.param("sub/.launcher-tmp/\n", id="only-a-subfolder"),
    ],
)
def test_a_gitignore_that_leaves_the_folder_open_fails_by_name(
    tmp_path: Path, gitignore: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check(repo(tmp_path, gitignore)) == cr.EXIT_RISE
    assert f".gitignore:1: [{RULE}]" in capsys.readouterr().out


@pytest.mark.parametrize("line", [".launcher-tmp/", ".launcher-tmp", "/.launcher-tmp/", ".launcher-tmp/*"])
def test_every_spelling_that_ignores_the_folder_passes(tmp_path: Path, line: str) -> None:
    assert check(repo(tmp_path, f"{line}\n")) == cr.EXIT_PASS


def test_a_global_ignore_does_not_count(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    global_ignore(tmp_path, monkeypatch, ".launcher-tmp/")
    assert check(repo(tmp_path / "app", "*.log\n")) == cr.EXIT_RISE


def test_a_global_ignore_does_not_hide_the_repo_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A global folder match would be reported ahead of the repo's own pattern for the files inside it.
    global_ignore(tmp_path, monkeypatch, ".launcher-tmp/")
    assert check(repo(tmp_path / "app", ".launcher-tmp/*\n")) == cr.EXIT_PASS


def test_a_clone_local_exclude_does_not_count(tmp_path: Path) -> None:
    root = repo(tmp_path, "*.log\n")
    write(root, ".git/info/exclude", ".launcher-tmp/\n", track=False)
    assert check(root) == cr.EXIT_RISE


def test_both_gitignore_rules_report_on_the_one_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert check(repo(tmp_path, "*.log\n", ("env-ignored", RULE))) == cr.EXIT_RISE
    out = capsys.readouterr().out
    assert "[env-ignored]" in out and f"[{RULE}]" in out


def test_a_git_that_cannot_answer_is_not_confirmed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = repo(tmp_path, ".launcher-tmp/\n")
    real = cr._git

    def broken(where: Path, args: list[str]):  # noqa: ANN202 -- mirrors cr._git
        return real(where, ["check-ignore", "--no-such-flag"] if "check-ignore" in args else args)

    monkeypatch.setattr(cr, "_git", broken)
    assert check(root) == cr.EXIT_NOT_CONFIRMED
