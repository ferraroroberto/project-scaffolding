"""`run_ratchets.py --tests` runs the test command behind the temp leak guard when it is enabled.

A guard that is enabled but whose script is missing must not fall back to an unguarded run: that
would report a leak-free run no one measured.
"""

from __future__ import annotations

import sys
from pathlib import Path

from scripts.ratchets import run_ratchets

TESTS = ["python", "-m", "pytest", "-q"]


def _repo(tmp_path: Path, toml: str, script_in: str | None) -> Path:
    (tmp_path / ".fleet.toml").write_text(toml, encoding="utf-8")
    if script_in is not None:
        (tmp_path / script_in).mkdir(parents=True, exist_ok=True)
        (tmp_path / script_in / "temp_leak_guard.py").write_text("", encoding="utf-8")
    return tmp_path


def test_tests_run_unchanged_when_the_guard_is_off(tmp_path: Path) -> None:
    assert run_ratchets.guarded_tests(_repo(tmp_path, "", None), TESTS) == TESTS
    off = _repo(tmp_path, "[temp_leak_guard]\nenabled = false\n", "scripts")
    assert run_ratchets.guarded_tests(off, TESTS) == TESTS


def test_tests_are_wrapped_in_the_guard_from_either_script_folder(tmp_path: Path) -> None:
    for folder in ("scripts", "scripts/ratchets"):
        root = tmp_path / folder.replace("/", "-")
        root.mkdir()
        command = run_ratchets.guarded_tests(_repo(root, "[temp_leak_guard]\nenabled = true\n", folder), TESTS)
        assert command is not None
        assert command[0] == sys.executable
        assert Path(command[1]) == root / folder / "temp_leak_guard.py"
        assert command[2:] == ["--root", str(root), "--", *TESTS]


def test_an_enabled_guard_without_its_script_is_not_confirmed_never_an_unguarded_run(tmp_path: Path) -> None:
    root = _repo(tmp_path, "[temp_leak_guard]\nenabled = true\n", None)
    assert run_ratchets.guarded_tests(root, TESTS) is None
