"""`run_ratchets.py --tests` starts a test command named by a path relative to the repo root, with or without `./`.

A command that names no program is a configuration error that says so, never NOT CONFIRMED.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

from scripts.ratchets import run_ratchets

# A `.cmd` on Windows and a `sh` script elsewhere: a real program that lives inside the repo under test.
SCRIPT, BODY = ("ok.cmd", "@exit /b 0\n") if sys.platform == "win32" else ("ok.sh", "#!/bin/sh\nexit 0\n")
GUARD = "[temp_leak_guard]\nenabled = true\n"


def _repo(tmp_path: Path, extra: str = "") -> Path:
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    (root / "bin").mkdir()
    (root / ".fleet.toml").write_text("[static_ratchet]\nenabled = true\n" + extra, encoding="utf-8")
    (root / "scripts" / "static_ratchet.py").write_text("", encoding="utf-8")
    (root / "bin" / SCRIPT).write_text(BODY, encoding="utf-8")
    (root / "bin" / SCRIPT).chmod(0o755)
    if extra:
        shutil.copy(Path(run_ratchets.__file__).with_name("temp_leak_guard.py"), root / "scripts")
    return root


@pytest.mark.parametrize("token", [f"bin/{SCRIPT}", f"./bin/{SCRIPT}"])
def test_a_relative_test_command_starts_from_the_repo_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, token: str
) -> None:
    root = _repo(tmp_path)
    monkeypatch.chdir(tmp_path)  # not the repo: the path is read from the root
    assert run_ratchets.run(root, [token], 60) == run_ratchets.EXIT_PASS


@pytest.mark.parametrize(
    ("token", "extra"),
    [("bin/nope.exe", ""), ("no-such-command-1536", ""), (os.path.abspath("no-such-1536.exe"), ""),
     ("no-such-command-1536", GUARD)],
    ids=["relative", "bare", "absolute", "behind the temp leak guard"],
)
def test_a_missing_test_command_is_named_and_never_not_confirmed(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], token: str, extra: str
) -> None:
    assert run_ratchets.run(_repo(tmp_path, extra), [token], 60) == run_ratchets.EXIT_CONFIG
    out = capfd.readouterr().out
    assert f"test command not found: {token}" in out
    assert "NOT CONFIRMED" not in out
