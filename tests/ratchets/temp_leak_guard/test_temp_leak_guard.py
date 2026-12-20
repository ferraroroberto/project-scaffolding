"""Tests for the temp leak guard.

The guard runs a command with `TEMP`, `TMP` and `TMPDIR` pointed at a private folder and names the
folders it left there. These tests run real child interpreters that leak on purpose, so the verdicts
are read off the guard's own output and exit code, and the private folder is proven gone afterwards.
"""

from __future__ import annotations

import os
import stat
import sys
import tempfile
from pathlib import Path

import pytest

from scripts.ratchets import temp_leak_guard as tlg

LEAK = "import tempfile; tempfile.mkdtemp(prefix='leaked-fixture-')"
# A fixture shaped like a git object folder: a read-only file Windows refuses to delete.
LEAK_READ_ONLY = (
    "import os, stat, tempfile\n"
    "d = tempfile.mkdtemp(prefix='leaked-git-')\n"
    "os.makedirs(os.path.join(d, 'objects'))\n"
    "f = os.path.join(d, 'objects', 'pack')\n"
    "open(f, 'w').write('x')\n"
    "os.chmod(f, stat.S_IREAD)\n"
)
SHOW_TEMP = "import tempfile; print('TEMPDIR=' + tempfile.gettempdir())"
CLEAN = "pass"


def _repo(tmp_path: Path, table: str) -> Path:
    (tmp_path / ".fleet.toml").write_text(table, encoding="utf-8")
    return tmp_path


def _py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def _enabled(mode: str = "report", extra: str = "") -> str:
    return f'[temp_leak_guard]\nenabled = true\nmode = "{mode}"\n{extra}'


def _run(repo: Path, code: str, capfd: pytest.CaptureFixture[str]) -> tuple[int, str]:
    capfd.readouterr()
    exit_code = tlg.main(["--root", str(repo), "--", *_py(code)])
    return exit_code, capfd.readouterr().out


def _child_temp(out: str) -> Path:
    return Path(next(line for line in out.splitlines() if line.startswith("TEMPDIR=")).removeprefix("TEMPDIR="))


# ------------------------------------------------------------ what counts as a leak

def test_leftover_dirs_names_folders_and_skips_caches_allowed_names_and_files(tmp_path: Path) -> None:
    for name in ("leaked-a", "leaked-b", "pytest-of-someone", "node-compile-cache", "semgrep-mcp", "my-cache-1"):
        (tmp_path / name).mkdir()
    (tmp_path / "stray.txt").write_text("x", encoding="utf-8")
    assert tlg.leftover_dirs(tmp_path, ("my-cache-*",)) == ["leaked-a", "leaked-b"]
    assert tlg.leftover_dirs(tmp_path) == ["leaked-a", "leaked-b", "my-cache-1"]


def test_leftover_dirs_on_an_unlistable_root_raises_instead_of_answering_clean(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        tlg.leftover_dirs(tmp_path / "missing")


def test_remove_tree_deletes_a_read_only_git_style_fixture(tmp_path: Path) -> None:
    victim = tmp_path / "victim"
    (victim / ".git" / "objects").mkdir(parents=True)
    pack = victim / ".git" / "objects" / "pack"
    pack.write_text("x", encoding="utf-8")
    os.chmod(pack, stat.S_IREAD)
    assert tlg.remove_tree(victim) is True
    assert not victim.exists()


# ------------------------------------------------------------ configuration

@pytest.mark.parametrize("text", ["", 'layer = "x"\n', "[temp_leak_guard]\nenabled = false\n"])
def test_a_missing_or_disabled_table_is_off(tmp_path: Path, text: str) -> None:
    assert tlg.load_config(_repo(tmp_path, text)) is None


def test_no_fleet_toml_is_off(tmp_path: Path) -> None:
    assert tlg.load_config(tmp_path) is None


def test_the_default_mode_reports_and_the_table_reads_mode_and_allow(tmp_path: Path) -> None:
    assert tlg.load_config(_repo(tmp_path, "[temp_leak_guard]\nenabled = true\n")) == tlg.Config("report", ())
    cfg = tlg.load_config(_repo(tmp_path, _enabled("enforce", 'allow = ["a-*", "b"]\n')))
    assert cfg == tlg.Config("enforce", ("a-*", "b"))


@pytest.mark.parametrize(
    "table",
    [
        "[temp_leak_guard]\nenabled = true\nmode = 1\n",
        '[temp_leak_guard]\nenabled = true\nmode = "strict"\n',
        "[temp_leak_guard]\nenabled = true\nallow = \"x\"\n",
        '[temp_leak_guard]\nenabled = true\nallow = [""]\n',
        "[temp_leak_guard]\nenabled = true\nextra = 1\n",
        "[temp_leak_guard\n",
    ],
)
def test_a_bad_table_is_a_configuration_error(tmp_path: Path, table: str, capfd: pytest.CaptureFixture[str]) -> None:
    code, out = _run(_repo(tmp_path, table), CLEAN, capfd)
    assert code == tlg.EXIT_CONFIG
    assert "CONFIG ERROR" in out


def test_no_command_is_a_usage_error(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    capfd.readouterr()
    assert tlg.main(["--root", str(_repo(tmp_path, _enabled())), "--"]) == tlg.EXIT_CONFIG
    assert "no command" in capfd.readouterr().out


# ------------------------------------------------------------ the bracket

def test_a_clean_command_passes_and_the_child_saw_a_private_temp_root(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    code, out = _run(_repo(tmp_path, _enabled("enforce")), SHOW_TEMP, capfd)
    assert code == tlg.EXIT_PASS
    assert "temp leak guard: PASS" in out
    seen = _child_temp(out)
    assert seen.name.startswith("gate-tmp-")
    assert not seen.exists(), "the per-run folder is removed"


def test_report_mode_names_the_leak_and_passes(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    code, out = _run(_repo(tmp_path, _enabled("report")), LEAK, capfd)
    assert code == tlg.EXIT_PASS
    assert "REPORT" in out and "leaked-fixture-" in out and "mode = " in out


def test_enforce_mode_fails_naming_the_leaked_folder(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    code, out = _run(_repo(tmp_path, _enabled("enforce")), LEAK, capfd)
    assert code == tlg.EXIT_FAIL
    assert "FAIL" in out and "leaked-fixture-" in out


def test_an_allowed_folder_is_not_a_leak(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    code, out = _run(_repo(tmp_path, _enabled("enforce", 'allow = ["leaked-*"]\n')), LEAK, capfd)
    assert code == tlg.EXIT_PASS
    assert "PASS" in out


def test_the_report_peeks_inside_a_leftover_folder(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    _, out = _run(_repo(tmp_path, _enabled()), LEAK_READ_ONLY, capfd)
    assert "leaked-git-" in out and "objects" in out


def test_a_read_only_leftover_is_still_removed_with_the_root(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    code, out = _run(_repo(tmp_path, _enabled("enforce")), LEAK_READ_ONLY + SHOW_TEMP, capfd)
    assert code == tlg.EXIT_FAIL
    assert not _child_temp(out).exists()
    assert "could not be removed" not in out


def test_a_failing_command_keeps_its_own_code_and_its_leaks_are_still_listed(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(_repo(tmp_path, _enabled("enforce")), LEAK + "; raise SystemExit(5)", capfd)
    assert code == 5
    assert "leaked-fixture-" in out


def test_the_host_temp_folder_gains_nothing(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    host = Path(tempfile.gettempdir())
    before = {p.name for p in host.glob("gate-tmp-*")}
    _run(_repo(tmp_path, _enabled("enforce")), LEAK_READ_ONLY, capfd)
    assert {p.name for p in host.glob("gate-tmp-*")} == before


def test_a_disabled_guard_runs_the_command_unchanged(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    code, out = _run(_repo(tmp_path, ""), SHOW_TEMP, capfd)
    assert code == 0
    assert _child_temp(out) == Path(tempfile.gettempdir())
    assert "temp leak guard" not in out


def test_the_child_output_reaches_the_caller(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    _, out = _run(_repo(tmp_path, _enabled()), "print('hello from the child')", capfd)
    assert "hello from the child" in out


# ------------------------------------------------------------ unknown is not clean

def test_a_per_run_folder_that_cannot_be_made_is_not_confirmed_and_the_command_does_not_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> str:
        raise PermissionError("no write access")

    marker = tmp_path / "ran"
    monkeypatch.setattr(tlg.tempfile, "mkdtemp", refuse)
    code, out = _run(_repo(tmp_path, _enabled()), f"open({str(marker)!r}, 'w').close()", capfd)
    assert code == tlg.EXIT_NOT_CONFIRMED
    assert "NOT CONFIRMED" in out
    assert not marker.exists()


def test_a_root_that_cannot_be_listed_is_not_confirmed_not_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    def unreadable(*_args: object, **_kwargs: object) -> list[str]:
        raise PermissionError("cannot list")

    monkeypatch.setattr(tlg, "leftover_dirs", unreadable)
    code, out = _run(_repo(tmp_path, _enabled()), CLEAN, capfd)
    assert code == tlg.EXIT_NOT_CONFIRMED
    assert "NOT CONFIRMED" in out and "PASS" not in out


def test_a_command_that_cannot_start_is_not_confirmed(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    capfd.readouterr()
    code = tlg.main(["--root", str(_repo(tmp_path, _enabled())), "--", str(tmp_path / "no-such-program")])
    assert code == tlg.EXIT_NOT_CONFIRMED
    assert "could not start" in capfd.readouterr().out


# ------------------------------------------------------------ self-adoption

def test_the_scaffold_adopts_its_own_guard_and_catalogs_it() -> None:
    root = Path(__file__).resolve().parents[3]
    assert tlg.load_config(root) is not None
    from scripts.vendored_catalog import load_catalog

    catalog = load_catalog(root)
    assert catalog["temp_leak_guard"] == {"src": "scripts/ratchets/temp_leak_guard.py"}
    assert catalog["temp_leak_guard_doc"] == {"src": "docs/temp-leak-guard.md"}
    gate = (root / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    assert "$tempGuard -- $py -m pytest --ignore=tests/e2e" in gate
    assert "$tempGuard -- $py -m pytest @e2eArgs" in gate
