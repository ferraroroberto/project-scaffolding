"""The shared scan guard: a scan target that matched no files is `EMPTY_SCAN`, never a pass."""

from __future__ import annotations

import importlib
import re
from pathlib import Path

import pytest

from scripts.ratchets import comment_ratchet, probe_fake_ratchet, run_ratchets
from scripts.ratchets import ratchet_baseline as rb
from tests._git_repo import git, write

RATCHETS = Path(__file__).resolve().parents[4] / "scripts" / "ratchets"
#: Stages that judge named files or a running app, not a set of files: a missing file is their finding already.
NOT_A_SCAN = {"clean_tree", "install_standard", "start_here", "untrack_pull"}
SCANNING = sorted(p.stem.removesuffix("_ratchet") for p in RATCHETS.glob("*_ratchet.py")
                  if p.stem.removesuffix("_ratchet") not in NOT_A_SCAN)
#: A scan target each ratchet's table can declare: (key, a folder or glob that no longer matches anything).
DECLARED = {
    "comment": ("include", "scripts/old/"),
    "dead_code": ("include", "scripts/old/"),
    "docs": ("include", "docs/old/"),
    "doc_refs": ("include", "docs/old/"),
    "conventions": ("print_paths", "scripts/old/"),
    "runtime_write": ("code_folders", "old"),
    "usage_track": ("paths", "app/old/**"),
    "request_budget": ("handler_dirs", "app/old"),
    "windows_only": ("test_paths", "old_tests/**"),
    "probe_fake": ("test_paths", "old_tests/**"),
    "unknown_state": ("include", "old/**/*.py"),
    "instruction": ("skill_dirs", "old/skills"),
}

#: What a table must hold besides `enabled`.
REQUIRED = {
    "conventions": 'rules = ["logging-not-print"]\n',
    "probe_fake": 'probes = ["src/ports.py"]\n',
    "usage_track": 'rules = ["untracked-control"]\n',
}


def fleet(root: Path, name: str, extra: str = "") -> None:
    write(root, ".fleet.toml", f"[{name}_ratchet]\nenabled = true\n{REQUIRED.get(name, '')}{extra}")


def populated(root: Path) -> Path:
    """A repo in which every ratchet finds something to read."""
    git(root, "init", "-q")
    write(root, "README.md", "# App\n")
    write(root, "CLAUDE.md", "# App\n")
    write(root, "docs/guide.md", "# Guide\n")
    write(root, "src/ports.py", "VALUE = 1\n")
    write(root, "app/webapp/static/app.js", "export const value = 1;\n")
    write(root, "tests/test_ports.py", "def test_value() -> None:\n    assert True\n")
    return root


def run(root: Path, name: str, **mode: bool) -> int:
    """The ratchet's own `run`, its exit read whether it returns or ends the run."""
    module = importlib.import_module(f"scripts.ratchets.{name}_ratchet")
    try:
        return int(module.run(root, **{"init": False, "update": False, "allow_additions": False, **mode}))
    except SystemExit as stop:
        return int(stop.code or 0)


@pytest.mark.parametrize("name", SCANNING)
def test_every_scanning_ratchet_asks_the_guard_and_accepts_its_key(name: str) -> None:
    text = (RATCHETS / f"{name}_ratchet.py").read_text(encoding="utf-8")
    assert re.search(rf'ScanGuard\(root, "{name}_ratchet"\)', text), f"{name} scans files without the guard"
    assert "_baseline.MAY_BE_EMPTY" in text, f"{name} refuses the may_be_empty key as unknown"


@pytest.mark.parametrize("name", sorted(DECLARED))
def test_a_declared_target_that_matches_nothing_fails_and_names_it(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key, target = DECLARED[name]
    fleet(populated(tmp_path), name, f'{key} = ["{target}"]\n')
    assert run(tmp_path, name, init=True) == rb.EXIT_EMPTY_SCAN
    out = capsys.readouterr().out
    assert "EMPTY_SCAN" in out and f'"{target}"' in out
    assert not (tmp_path / f".ratchets/{name.replace('_', '-')}.json").exists(), "an empty scan wrote a baseline"


@pytest.mark.parametrize("name", sorted(DECLARED))
def test_a_target_declared_may_be_empty_passes_and_prints_why(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key, target = DECLARED[name]
    fleet(populated(tmp_path), name, f'{key} = ["{target}"]\nmay_be_empty = {{ "{target}" = "arrives with the first tool" }}\n')
    assert run(tmp_path, name, init=True) == 0
    assert "arrives with the first tool" in capsys.readouterr().out


def test_one_empty_target_beside_a_full_one_still_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fleet(populated(tmp_path), "comment", 'include = ["src/", "scripts/old/"]\n')
    assert run(tmp_path, "comment", init=True) == rb.EXIT_EMPTY_SCAN
    out = capsys.readouterr().out
    assert "scanned 1 file(s) (src/: 1, scripts/old/: 0)" in out
    assert 'scan target "scripts/old/" matched no files' in out and 'scan target "src/"' not in out


def test_a_probe_module_that_moved_is_an_empty_scan(tmp_path: Path) -> None:
    write(populated(tmp_path), ".fleet.toml", '[probe_fake_ratchet]\nenabled = true\nprobes = ["src/moved.py"]\n')
    with pytest.raises(SystemExit) as stop:
        probe_fake_ratchet.run(tmp_path, init=True, update=False, allow_additions=False)
    assert stop.value.code == rb.EXIT_EMPTY_SCAN


def test_a_repo_the_ratchet_reads_nothing_in_fails_with_no_target_declared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    git(tmp_path, "init", "-q")
    fleet(tmp_path, "comment")
    write(tmp_path, "notes.txt", "nothing to read\n")
    assert run(tmp_path, "comment", init=True) == rb.EXIT_EMPTY_SCAN
    assert 'the whole scan (".") matched no files' in capsys.readouterr().out
    fleet(tmp_path, "comment", 'may_be_empty = { "." = "no code yet" }\n')
    assert run(tmp_path, "comment", init=True) == 0


def test_a_missing_default_folder_is_not_a_declared_target(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    fleet(tmp_path, "docs")
    write(tmp_path, "README.md", "# App\n")
    assert run(tmp_path, "docs", init=True) == 0


def test_an_empty_scan_never_shrinks_the_baseline(tmp_path: Path) -> None:
    fleet(populated(tmp_path), "comment", 'include = ["src/"]\n')
    kept = '{"version": 1, "entries": [{"key": "src/ports.py", "count": 2}]}\n'
    write(tmp_path, comment_ratchet.DEFAULT_BASELINE, kept)
    git(tmp_path, "rm", "-q", "--cached", "src/ports.py")
    (tmp_path / "src/ports.py").unlink()
    assert run(tmp_path, "comment", update=True) == rb.EXIT_EMPTY_SCAN
    assert (tmp_path / comment_ratchet.DEFAULT_BASELINE).read_text(encoding="utf-8") == kept


@pytest.mark.parametrize(("value", "says"), [
    ('{ "scrpts/" = "typo" }', "names no scan target: scrpts/"),
    ('{ "src/" = " " }', "must map a scan target to the reason"),
    ('["src/"]', "must map a scan target to the reason"),
])
def test_a_malformed_or_stale_may_be_empty_is_a_config_error(
    value: str, says: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fleet(populated(tmp_path), "comment", f'include = ["src/"]\nmay_be_empty = {value}\n')
    assert run(tmp_path, "comment", init=True) == rb.EXIT_CONFIG
    assert says in capsys.readouterr().out


def test_the_runner_names_the_state_and_fails(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    fleet(populated(tmp_path), "comment", 'include = ["scripts/old/"]\n')
    write(tmp_path, comment_ratchet.DEFAULT_BASELINE, '{"version": 1, "entries": []}\n')
    for name in ("comment_ratchet.py", "ratchet_baseline.py"):
        write(tmp_path, f"scripts/{name}", (RATCHETS / name).read_text(encoding="utf-8"))
    assert run_ratchets.run(tmp_path, None, 60) == run_ratchets.EXIT_FAIL
    assert "[EMPTY SCAN] comment ratchet" in capfd.readouterr().out
