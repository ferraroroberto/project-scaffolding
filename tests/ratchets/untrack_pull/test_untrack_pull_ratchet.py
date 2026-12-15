"""Tests for the untrack pull ratchet.

Each test builds a throwaway repo whose target branch carries a Pull module and
a feature branch that changes what is tracked, then runs the stage on it. The
headline case replays the real incident: a target whose Pull is the
`src/self_restart.py` from before the keep-aside fix, and a branch that stops
tracking `docs/ux-surface-map.md` while ignoring it. That Pull refuses, so the
branch is blocked; the same branch over today's module passes.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import pytest

from scripts.ratchets import untrack_pull_ratchet as up
from src.no_window import NO_WINDOW

REPO_ROOT = Path(__file__).resolve().parents[3]
ENABLED = "[untrack_pull_ratchet]\nenabled = true\nbase = \"main\"\n"
MAP = "docs/ux-surface-map.md"
# The scaffold commit just before the keep-aside fix: its Pull refuses a live untracked file.
REFUSING_PULL_REV = f"{up.FIRST_KEEPING_RELEASE}^"
# A machine-wide commit hook (an author allowlist) must not gate a throwaway fixture repo.
_NO_HOOKS = Path(tempfile.gettempdir()) / "untrack-pull-test-no-hooks"


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={_NO_HOOKS}", *args],
        capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW, check=True,
    )
    return done.stdout.strip()


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _module_at(rev: str) -> str:
    done = subprocess.run(["git", "-C", str(REPO_ROOT), "show", f"{rev}:src/self_restart.py"],
                          capture_output=True, text=True, encoding="utf-8", timeout=30,
                          creationflags=NO_WINDOW, check=False)
    if done.returncode != 0:
        pytest.fail(f"this checkout lacks {rev} (a shallow clone?); the replay needs the real module: "
                    f"{done.stderr.strip()}")
    return done.stdout


def _repo(tmp_path: Path, module: str | None) -> Path:
    """A repo on `feature`, branched from a `main` that tracks the map and carries `module` as its Pull."""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _write(root, ".fleet.toml", ENABLED)
    _write(root, ".gitignore", "__pycache__/\n")
    _write(root, MAP, "# UX surface map\n\ngenerated\n")
    _write(root, "app.py", "v1\n")
    if module is not None:
        _write(root, "src/self_restart.py", module)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "target")
    _git(root, "checkout", "-q", "-b", "feature")
    return root


def _untrack_map(root: Path) -> None:
    """The incident's change: stop tracking the generated map and ignore it; the file stays on disk."""
    _git(root, "rm", "-q", "--cached", MAP)
    _write(root, ".gitignore", f"__pycache__/\n{MAP}\n")
    _git(root, "add", ".gitignore")
    _git(root, "commit", "-q", "-m", "stop tracking the map")


def test_replays_the_incident_and_blocks_a_pull_that_refuses(tmp_path: Path,
                                                             capsys: pytest.CaptureFixture[str]) -> None:
    root = _repo(tmp_path, _module_at(REFUSING_PULL_REV))
    _untrack_map(root)
    assert up.main(["--root", str(root)]) == up.EXIT_FAIL
    out = capsys.readouterr().out
    assert f"stops tracking {MAP}" in out
    assert "answers `refused`" in out and "would delete live files" in out
    assert f"self_restart at scaffold {up.FIRST_KEEPING_RELEASE} or later" in out
    assert (root / MAP).is_file(), "the check must never touch the repo it reads"


def test_the_same_untrack_passes_over_a_pull_that_keeps_the_file(tmp_path: Path,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    root = _repo(tmp_path, (REPO_ROOT / "src" / "self_restart.py").read_text(encoding="utf-8"))
    # Today's restart module imports its update half; the stage loads that half, the Pull itself.
    _git(root, "checkout", "-q", "main")
    _write(root, "src/self_update.py", (REPO_ROOT / "src" / "self_update.py").read_text(encoding="utf-8"))
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "the update half")
    _git(root, "checkout", "-q", "feature")
    _git(root, "merge", "-q", "--ff-only", "main")
    _untrack_map(root)
    assert up.main(["--root", str(root)]) == up.EXIT_PASS
    assert f"keeps {MAP} through the untrack" in capsys.readouterr().out


def test_an_untrack_only_in_the_work_tree_counts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _repo(tmp_path, _module_at(REFUSING_PULL_REV))
    _git(root, "rm", "-q", "--cached", MAP)
    _write(root, ".gitignore", f"__pycache__/\n{MAP}\n")
    assert up.main(["--root", str(root)]) == up.EXIT_FAIL
    assert "answers `refused`" in capsys.readouterr().out


def test_an_ordinary_delete_is_not_an_untrack(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _repo(tmp_path, _module_at(REFUSING_PULL_REV))
    _git(root, "rm", "-q", MAP)
    _git(root, "commit", "-q", "-m", "drop the map")
    assert up.main(["--root", str(root)]) == up.EXIT_PASS
    assert "stops tracking no ignored file" in capsys.readouterr().out


def test_no_deployed_pull_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _repo(tmp_path, None)
    _untrack_map(root)
    assert up.main(["--root", str(root)]) == up.EXIT_PASS
    assert "no deployed Pull" in capsys.readouterr().out


def test_a_pull_that_cannot_load_is_not_confirmed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _repo(tmp_path, "raise RuntimeError('broken module')\n")
    _untrack_map(root)
    assert up.main(["--root", str(root)]) == up.EXIT_NOT_CONFIRMED
    assert "NOT CONFIRMED: the deployed Pull did not load or answer" in capsys.readouterr().out


def test_a_missing_target_is_not_confirmed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _repo(tmp_path, None)
    assert up.main(["--root", str(root), "--base", "origin/nowhere"]) == up.EXIT_NOT_CONFIRMED
    assert "NOT CONFIRMED" in capsys.readouterr().out


def test_not_enabled_passes_and_unknown_keys_are_refused(tmp_path: Path) -> None:
    root = _repo(tmp_path, None)
    _write(root, ".fleet.toml", "")
    assert up.main(["--root", str(root)]) == up.EXIT_PASS
    _write(root, ".fleet.toml", ENABLED + "baseline = \"x\"\n")
    assert up.main(["--root", str(root)]) == up.EXIT_CONFIG


def test_init_checks_and_writes_nothing(tmp_path: Path) -> None:
    root = _repo(tmp_path, None)
    assert up.main(["--root", str(root), "--init"]) == up.EXIT_PASS
    assert not (root / ".ratchets").exists()


def test_the_gate_runs_the_stage_and_the_script_is_catalogued() -> None:
    from scripts.vendored_catalog import load_catalog

    gate = (REPO_ROOT / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    assert 'Invoke-Stage "untrack pull ratchet"' in gate
    assert load_catalog(REPO_ROOT)["untrack_pull_ratchet"]["src"] == "scripts/ratchets/untrack_pull_ratchet.py"
