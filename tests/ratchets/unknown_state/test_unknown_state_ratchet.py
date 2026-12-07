"""The unknown state ratchet: a read that failed must not return the empty value a successful read returns."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ratchets import run_ratchets
from scripts.ratchets import unknown_state_ratchet as usr
from src.no_window import NO_WINDOW
from tests._git_repo import git, write

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "ratchets" / "unknown_state_ratchet.py"

FLEET = "[unknown_state_ratchet]\nenabled = true\n"

SWALLOWED_SCAN = '''\
import subprocess


def listeners():
    try:
        out = subprocess.check_output(["netstat", "-ano"], text=True)
    except OSError:
        return []
    return [line for line in out.splitlines() if "LISTENING" in line]
'''

# A read that worked and found nothing: the empty return is the real result.
REAL_EMPTY = '''\
import subprocess


def listeners():
    try:
        out = subprocess.check_output(["netstat", "-ano"], text=True)
    except OSError:
        return None
    rows = [line for line in out.splitlines() if "LISTENING" in line]
    if not rows:
        return []
    return rows
'''


def hit_keys(text: str, path: str = "src/scan.py") -> list[str]:
    hits, _ = usr.scan_source(path, text)
    return [key for key, _, _ in hits]


# ------------------------------------------------------------------ rules

def test_flags_an_empty_collection_returned_from_an_except_branch() -> None:
    assert hit_keys(SWALLOWED_SCAN) == ["except-empty: src/scan.py::listeners"]


def test_does_not_flag_the_empty_result_of_a_successful_read() -> None:
    assert hit_keys(REAL_EMPTY) == []


@pytest.mark.parametrize("value", ["[]", "{}", "()", '""', "b''", "0", "0.0", "set()", "dict()",
                                   "list()", "tuple()", "frozenset()", "([], 0)"])
def test_every_empty_value_counts(value: str) -> None:
    src = f"def f():\n    try:\n        return g()\n    except ValueError:\n        return {value}\n"
    assert hit_keys(src) == ["except-empty: src/scan.py::f"]


@pytest.mark.parametrize("value", ["None", "False", "[0]", "{'a': 1}", "set(x)", "1", "'unknown'", "Unknown()"])
def test_unknown_states_and_non_empty_values_pass(value: str) -> None:
    src = f"def f():\n    try:\n        return g()\n    except ValueError:\n        return {value}\n"
    assert hit_keys(src) == []


@pytest.mark.parametrize("test, branch", [
    ("proc.returncode != 0", "body"),
    ("proc.returncode", "body"),
    ("0 != proc.returncode", "body"),
    ("proc.returncode > 0", "body"),
    ("proc.returncode != 0 or not proc.stdout", "body"),
    ("proc.returncode == 0", "orelse"),
])
def test_flags_an_empty_return_on_a_non_zero_exit(test: str, branch: str) -> None:
    body, orelse = ("return []", "return parse(proc.stdout)")
    if branch == "orelse":
        body, orelse = orelse, body
    src = (f"def f():\n    proc = run()\n    if {test}:\n        {body}\n    else:\n        {orelse}\n")
    assert hit_keys(src) == ["exit-empty: src/scan.py::f"]


def test_a_zero_exit_branch_returning_empty_is_the_real_result() -> None:
    src = "def f():\n    proc = run()\n    if proc.returncode == 0:\n        return []\n    return None\n"
    assert hit_keys(src) == []


def test_qualified_names_and_nested_scopes() -> None:
    src = '''\
class Store:
    def tail(self):
        def inner():
            try:
                return read()
            except OSError:
                return []
        try:
            return inner()
        except OSError:
            return None
'''
    assert hit_keys(src) == ["except-empty: src/scan.py::Store.tail.inner"]


def test_return_nested_in_handler_control_flow_counts() -> None:
    src = ("def f():\n    try:\n        return g()\n    except OSError as exc:\n"
           "        if exc.errno:\n            return {}\n        raise\n")
    assert hit_keys(src) == ["except-empty: src/scan.py::f"]


# -------------------------------------------------------------- exemptions

@pytest.mark.parametrize("src", [
    "def f():\n    try:\n        return g()\n    except KeyError:\n"
    "        return []  # except-empty-exempt: a missing key means no entries\n",
    "def f():\n    try:\n        return g()\n    except KeyError:\n"
    "        # except-empty-exempt: a missing key means no entries\n        return []\n",
    "def f():\n    try:\n        return g()\n"
    "    # except-empty-exempt: a missing key means no entries\n    except KeyError:\n        return []\n",
])
def test_a_marker_with_a_reason_exempts_and_is_noted(src: str) -> None:
    hits, notes = usr.scan_source("src/scan.py", src)
    assert hits == []
    assert notes and "a missing key means no entries" in notes[0]


def test_a_marker_for_the_other_rule_does_not_exempt() -> None:
    src = ("def f():\n    try:\n        return g()\n    except KeyError:\n"
           "        return []  # exit-empty-exempt: wrong rule\n")
    assert hit_keys(src) == ["except-empty: src/scan.py::f"]


def test_a_bare_marker_exempts_nothing_and_is_a_hit() -> None:
    src = ("def f():\n    try:\n        return g()\n    except KeyError:\n"
           "        return []  # except-empty-exempt:\n")
    assert sorted(hit_keys(src)) == ["bare-exempt: src/scan.py", "except-empty: src/scan.py::f"]


# --------------------------------------------------------------- the CLI

@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    write(root, ".fleet.toml", FLEET)
    write(root, "src/scan.py", REAL_EMPTY)
    write(root, "tests/test_scan.py", SWALLOWED_SCAN)  # tests are excluded by default
    return root


def run_cli(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), *args], capture_output=True,
                          text=True, encoding="utf-8", creationflags=NO_WINDOW, timeout=120, check=False)


def test_cli_init_check_rise_and_shrink(repo: Path) -> None:
    assert run_cli(repo, "--init").returncode == 0
    assert json.loads((repo / ".ratchets/unknown-state.json").read_text(encoding="utf-8")) == {
        "version": 1, "entries": []}
    assert run_cli(repo).returncode == 0

    write(repo, "src/scan.py", SWALLOWED_SCAN)
    rose = run_cli(repo)
    assert rose.returncode == 1, rose.stdout
    assert "except-empty: src/scan.py::listeners" in rose.stdout
    assert "line 8: return []" in rose.stdout
    assert run_cli(repo, "--update-baseline").returncode == 1

    assert run_cli(repo, "--update-baseline", "--allow-additions").returncode == 0
    assert run_cli(repo).returncode == 0
    write(repo, "src/scan.py", REAL_EMPTY)
    fixed = run_cli(repo)
    assert fixed.returncode == 0 and "--update-baseline" in fixed.stdout
    assert run_cli(repo, "--update-baseline").returncode == 0
    assert "[]" in (repo / ".ratchets/unknown-state.json").read_text(encoding="utf-8")


def test_cli_not_enabled_passes_and_says_so(repo: Path) -> None:
    write(repo, ".fleet.toml", "")
    result = run_cli(repo)
    assert result.returncode == 0 and "not enabled" in result.stdout


def test_cli_unparseable_file_is_not_confirmed(repo: Path) -> None:
    assert run_cli(repo, "--init").returncode == 0
    write(repo, "src/broken.py", "def f(:\n")
    result = run_cli(repo)
    assert result.returncode == 3 and "NOT CONFIRMED" in result.stdout


def test_cli_missing_baseline_fails(repo: Path) -> None:
    result = run_cli(repo)
    assert result.returncode == 1 and "--init" in result.stdout


def test_cli_unknown_key_is_a_config_error(repo: Path) -> None:
    write(repo, ".fleet.toml", FLEET + "rules = []\n")
    assert run_cli(repo).returncode == 2


def test_cli_skips_a_vendored_copy(repo: Path) -> None:
    write(repo, ".fleet.toml", FLEET + '\n[vendored]\nscan = { dest = "src/vendor/scan.py" }\n')
    write(repo, "src/vendor/scan.py", SWALLOWED_SCAN)
    assert run_cli(repo, "--init").returncode == 0
    assert json.loads((repo / ".ratchets/unknown-state.json").read_text(encoding="utf-8"))["entries"] == []


def test_this_repo_adopts_the_ratchet_last_in_the_gate() -> None:
    cfg = usr.parse_config(usr.read_toml(REPO_ROOT))
    assert cfg is not None and (REPO_ROOT / cfg["baseline"]).is_file()
    assert run_ratchets.STAGES[-1] == "unknown_state"
    gate = (REPO_ROOT / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    assert '"scripts/ratchets/unknown_state_ratchet.py"' in gate
