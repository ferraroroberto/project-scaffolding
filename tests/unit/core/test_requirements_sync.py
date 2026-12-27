"""Which requirement lines count as met, and what a changed pin does at a restart.

The last tests run the real restart runner in a throwaway environment that has
pip and nothing else, against wheels built here: no network, and no package of
this repo's own environment is touched.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest

from src import self_update as update
from src.no_window import NO_WINDOW
from src.self_update import sync_requirements

REPO_ROOT = Path(__file__).resolve().parents[3]
BUILD = "py3-none-any.whl"


def _dist(site: Path, name: str, version: str, *requires: str) -> None:
    info = site / f"{name}-{version}.dist-info"
    info.mkdir(parents=True)
    lines = [f"Name: {name}", f"Version: {version}", *(f"Requires-Dist: {r}" for r in requires)]
    (info / "METADATA").write_text("Metadata-Version: 2.1\n" + "\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "site"
    folder.mkdir()
    monkeypatch.syspath_prepend(str(folder))
    monkeypatch.setattr(update, "owns_environment", lambda _root: True)
    return folder


def _requirements(tmp_path: Path, *lines: str) -> Path:
    path = tmp_path / "requirements.txt"
    path.write_text("# a comment\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_only_missing_or_wrong_lines_are_named_for_install(site: Path) -> None:
    _dist(site, "zz_pinned", "1.0")
    _dist(site, "zz_extra", "1.0", 'zz_absent; extra == "more"')
    text = "\n".join([
        "# a comment", "",
        "zz_pinned==1.0  # why",
        "zz_pinned>=2",
        f"zz_pinned @ https://example.invalid/zz_pinned-1.0-{BUILD}",
        f"zz_pinned @ https://example.invalid/zz_pinned-1.1-{BUILD}",
        "zz_absent",
        "zz_absent==3.1",
        'zz_absent; sys_platform == "nowhere"',
        "zz_extra",
        "zz_extra[more]",
    ])
    assert update.packages_to_install(text) == [
        "zz_pinned 1.0 → >=2", "zz_pinned 1.0 → 1.1", "zz_absent (new)", "zz_absent 3.1 (new)", "zz_extra 1.0",
    ]


def test_a_changed_pin_is_installed_and_checked_again(site: Path, tmp_path: Path) -> None:
    _dist(site, "zz_pinned", "1.0")
    asked: list[list[str]] = []
    told: list[list[str]] = []

    def install(lines: list[str]) -> tuple[int, str]:
        asked.append(lines)
        (site / "zz_pinned-1.0.dist-info").rename(tmp_path / "gone")
        _dist(site, "zz_pinned", "2.0")
        return 0, ""

    path = _requirements(tmp_path, "zz_pinned==2.0", "pytest")
    result = sync_requirements(path, install, told.append)
    assert (result.state, result.packages) == (update.SYNC_INSTALLED, ("zz_pinned 1.0 → 2.0",))
    assert (asked, told) == ([["zz_pinned==2.0"]], [["zz_pinned 1.0 → 2.0"]])
    assert sync_requirements(path, install, told.append).state == update.SYNC_OK
    assert len(asked) == len(told) == 1


def _raise(exc: Exception) -> Any:
    raise exc


@pytest.mark.parametrize(("install", "reason"), [
    (lambda lines: (1, "Collecting x\nERROR: No matching distribution found for x\n[notice] y"),
     "No matching distribution found for x"),
    (lambda lines: (2, ""), "pip exited 2"),
    (lambda lines: (0, ""), "pip reported success but these are still not met: zz_absent"),
    (lambda lines: _raise(subprocess.TimeoutExpired("pip", 1)), f"pip did not finish within {update.INSTALL_TIMEOUT_S}s"),
    (lambda lines: _raise(OSError("no python")), "the install could not run (OSError: no python)"),
])
def test_a_failed_install_is_reported_never_raised(site: Path, tmp_path: Path, install: Any, reason: str) -> None:
    result = sync_requirements(_requirements(tmp_path, "zz_absent"), install)
    assert (result.state, result.reason) == (update.SYNC_FAILED, reason)


@pytest.mark.parametrize(("error", "package"), [
    ("ERROR: No matching distribution found for zz-absent-more==1", "zz_absent_more 1 (new)"),
    ("ERROR: Could not install requirement zz.absent from https://example.invalid", "zz_absent (new)"),
    ("Collecting zz_absent\nerror: metadata-generation-failed", ""),
])
def test_a_failure_names_the_one_package_pip_blames(site: Path, tmp_path: Path, error: str, package: str) -> None:
    result = sync_requirements(_requirements(tmp_path, "zz_absent", "zz_absent_more==1"), lambda _lines: (1, error))
    assert (result.state, result.package) == (update.SYNC_FAILED, package)
    assert result.reason == error.split(":", 1)[1].strip()


@pytest.mark.parametrize(("code", "state"), [(0, update.SYNC_INSTALLED), (1, update.SYNC_FAILED)])
def test_lines_that_cannot_be_compared_send_the_whole_file_to_pip(
    site: Path, tmp_path: Path, code: int, state: str,
) -> None:
    asked: list[list[str]] = []
    path = _requirements(tmp_path, "-r other.txt")
    result = sync_requirements(path, lambda lines: (asked.append(lines) or code, ""))
    assert (result.state, asked) == (state, [["-r", str(path)]])


@pytest.mark.parametrize(("state", "ending"), [(update.SYNC_INSTALLED, "pulled"), (update.SYNC_FAILED, "failed")])
def test_a_terminal_pull_installs_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], state: Any, ending: str,
) -> None:
    monkeypatch.setattr(update, "inspect_update", lambda _root, fetch: {"state": "behind"})
    monkeypatch.setattr(update, "pull_update", lambda _root: {"state": "pulled", "installed": []})
    monkeypatch.setattr(update, "sync_requirements",
                        lambda _path: update.SyncResult(state, "", ("zz_a 1 (new)",), "boom", "zz_a 1 (new)"))
    assert update.terminal_pull(tmp_path) == (0 if ending == "pulled" else 1)
    answer = json.loads(capsys.readouterr().out)
    assert answer["state"] == ending
    assert ending == "pulled" or ("zz_a 1 (new): boom" in answer["reason"] and answer["recovery"])


def test_another_checkouts_environment_is_left_alone(tmp_path: Path) -> None:
    def install(_lines: list[str]) -> tuple[int, str]:
        pytest.fail("installed into an environment that is not this checkout's")

    assert sync_requirements(_requirements(tmp_path, "zz_absent"), install).state == update.SYNC_SKIPPED


def _wheel(folder: Path, version: str) -> str:
    path = folder / f"zz_synced-{version}-{BUILD}"
    info = f"zz_synced-{version}.dist-info"
    files = {
        "zz_synced.py": f"VERSION = {version!r}\n",
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: zz-synced\nVersion: {version}\n",
        f"{info}/WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    record = "".join(
        f"{name},sha256={base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).decode().rstrip('=')},"
        f"{len(text.encode())}\n" for name, text in files.items()
    )
    with zipfile.ZipFile(path, "w") as wheel:
        for name, text in {**files, f"{info}/RECORD": f"{record}{info}/RECORD,,\n"}.items():
            wheel.writestr(name, text)
    return f"zz-synced @ {path.as_uri()}\n"


@pytest.fixture(scope="module")
def python(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The interpreter of a throwaway checkout's own ``.venv``: pip, and no ``packaging``."""
    root = tmp_path_factory.mktemp("synced") / "checkout"
    subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")], check=True, timeout=120,
                   creationflags=NO_WINDOW)
    return root / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def _restart(python: Path, root: Path, status: Path) -> dict[str, Any]:
    """One run of the real runner for ``root``; its recipe records the version the app would start on."""
    status.mkdir()
    recipe = "import importlib.util as u; print('app starts on', u.find_spec('zz_synced') and __import__('zz_synced').VERSION)"
    (status / "last.json").write_text(json.dumps(
        {"id": "r1", "state": "running", "started_ts": time.time(), "timeout_s": 60}), encoding="utf-8")
    (status / "spec.json").write_text(json.dumps(
        {"id": "r1", "target": "app", "command": [str(python), "-c", recipe], "root": str(root),
         "timeout_s": 60, "delay_s": 0}), encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(REPO_ROOT), PYTHONUTF8="1")
    subprocess.run([str(python), "-m", "src.self_restart", "run", str(status / "spec.json")], cwd=root, env=env,
                   timeout=120, creationflags=NO_WINDOW, check=False)
    record: dict[str, Any] = json.loads((status / "last.json").read_text(encoding="utf-8"))
    record["log"] = (status / "last.log").read_text(encoding="utf-8")
    return record


def test_a_restart_installs_a_moved_pin_and_a_failed_install_refuses_it(python: Path, tmp_path: Path) -> None:
    root = python.parents[2]
    for version, change in (("1.0", "zz-synced 1.0 (new)"), ("2.0", "zz-synced 1.0 → 2.0")):
        (root / "requirements.txt").write_text(_wheel(tmp_path, version), encoding="utf-8")
        run = _restart(python, root, tmp_path / f"to-{version}")
        assert (run["state"], run["install"]["state"], run["install"]["packages"]) == (
            "ok", "installed", [change]), run
        assert [(s["state"], s["text"]) for s in run["steps"]] == [("done", f"Installed {change}")]
        assert f"app starts on {version}" in run["log"]
        assert run["timeout_s"] == 60  # the install's longer window is handed back to the recipe
    (root / "requirements.txt").write_text(
        f"zz-synced @ {(tmp_path / f'zz_synced-3.0-{BUILD}').as_uri()}\n", encoding="utf-8")
    run = _restart(python, root, tmp_path / "to-missing")
    # The recipe never ran: whatever serves the app now goes on serving it.
    assert (run["state"], run["exit_code"], run["install"]["state"]) == ("failed", None, "failed"), run
    assert "app starts on" not in run["log"] and "package install failed" in run["log"]
    (step,) = run["steps"]
    assert (step["state"], step["package"]) == ("failed", "zz-synced 2.0 → 3.0")
    assert step["reason"] == run["install"]["reason"] and "zz_synced-3.0" in step["reason"]
    assert "pip install -r requirements.txt" in step["recovery"]


def test_a_restart_of_a_linked_worktree_installs_nothing(python: Path, tmp_path: Path) -> None:
    worktree = tmp_path / "checkout-wt"
    worktree.mkdir()
    (worktree / "requirements.txt").write_text(_wheel(tmp_path, "9.0"), encoding="utf-8")
    run = _restart(python, worktree, tmp_path / "status")
    assert (run["state"], run["install"]["state"]) == ("ok", "skipped")
    assert run["steps"][0]["state"] == "done" and "another checkout" in run["steps"][0]["text"]


def test_a_restart_with_nothing_changed_never_starts_pip(site: Path, tmp_path: Path) -> None:
    _dist(site, "zz_pinned", "1.0")

    def install(_lines: list[str]) -> tuple[int, str]:
        pytest.fail("pip ran with nothing to install")

    assert sync_requirements(_requirements(tmp_path, "zz_pinned==1.0"), install).state == update.SYNC_OK
