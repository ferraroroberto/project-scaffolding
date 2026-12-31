"""Tests for the test-value ratchet (`scripts/test_value_ratchet.py`).

Each rule is driven through the script's own `main()` against a throwaway git repo, a fake unit ledger
and fake reports:

  spawn-budget    a unit above its entry fails, a unit at or below passes, a unit with no entry fails;
  flake-ledger    a pass and a fail on one tree is an open flake; more open flakes than the baseline fail;
                  `flake_clear_runs` passes in a row close it, or one pass after a commit with a
                  `Flake-Fixed: <unit>` trailer; a fail after that fix reopens it; one open past the age cap fails;
  new-test-value  a unit missing from the merge base's baseline is new; an exempt marker (on a function,
                  or in a test file's header), or a red record on another tree, passes it; a red record on
                  this very tree does not; with neither, a missing or stale coverage map is exit 3 with its
                  own message, a unique covered line passes and no unique line fails;
  sole kill       with no unique line, a mutant of a touched line that only the new unit fails on passes it, run in
                  a temporary copy that leaves the checkout byte-identical; a kill it shares does not; the cap and
                  the timeout are keys; a step that cannot finish or cannot attribute lines is exit 3;
  hermetic        red in the fresh clone and green in the primary fails, a baselined one passes, no recent
                  clone run is exit 3;
  --run-id        the recorded run stands in for the live reports; an unknown run id is exit 3;
  --update-baseline  shrinks entries, adds a unit only with --allow-additions.

No report of the run or no ledger is exit 3, never a pass.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from scripts.ratchets import test_value_ratchet as tvr
from scripts.ratchets.test_value import test_value_mutants as tvm
from tests._git_repo import git, init_repo, write

NOW = datetime.now(UTC)
CONFIG = """[test_value_ratchet]
enabled = true
base_ref = "main"
unit_runner = ["fake_runner.py"]
flake_clear_runs = 2
"""
# Stands in for the gate's unit runner: reports covered lines for the units FLEET_GATE_ONLY names.
FAKE_RUNNER = """import json, os
lines = {"_new_unit_check": [["src/app.py", 2, "return 2"]], "_dull_unit_check": [["src/app.py", 1, "return 1"],
                              ["scripts/spawn_probe/sitecustomize.py", 1, "_hits.clear()"]]}
with open(os.environ["FLEET_GATE_COVERAGE_REPORT"], "a", encoding="utf-8") as fh:
    for unit in os.environ["FLEET_GATE_ONLY"].split(","):
        fh.write(json.dumps({"unit": unit, "lines": lines.get(unit, [])}) + "\\n")
"""


def stamp(days_ago: float = 0, minutes: int = 0) -> str:
    return (NOW - timedelta(days=days_ago) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def unit_row(unit: str, status: str, tree: str, utc: str, label: str = "gate", spawns: int = 0) -> dict[str, Any]:
    return {"kind": "unit", "run_id": f"{tree}-{utc}", "label": label, "wtree": tree, "unit": unit,
            "status": status, "seconds": 1.0, "spawns": spawns, "utc": utc}


def set_baseline(repo: Path, **fields: Any) -> None:
    data: dict[str, Any] = {"units": {}, "flake_count": 0, "flake_max_age_days": 14, "hermetic": []}
    data.update(fields)
    (repo / ".ratchets").mkdir(exist_ok=True)
    (repo / ".ratchets/test-value.json").write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """`main` holds a baseline with `_old_unit_check`; the checked-out `feature` branch adds units."""
    root = tmp_path / "repo"
    root.mkdir()
    init_repo(root)
    git(root, "config", "user.email", "t@example.invalid")
    git(root, "config", "user.name", "t")
    git(root, "config", "core.hooksPath", str(tmp_path / "no-hooks"))  # the machine's commit hooks are not under test
    write(root, ".fleet.toml", CONFIG)
    set_baseline(root, units={"_old_unit_check": 5})
    git(root, "add", ".ratchets/test-value.json")
    write(root, "fake_runner.py", FAKE_RUNNER)
    write(root, "src/app.py", "def a():\n    return 1\n    return 2\n")
    write(root, "tests/t.py", "def _old_unit_check():\n    pass\n")
    write(root, "scripts/spawn_probe/sitecustomize.py", "_hits.clear()\n")  # an adopter tracks the probe
    git(root, "commit", "-q", "-m", "base")
    git(root, "checkout", "-q", "-b", "feature")
    write(root, "tests/t.py",
          "def _old_unit_check():\n    pass\n\n"
          "# test-value-exempt: a doc scanner, it covers no source\n"
          "def _marked_unit_check():\n    pass\n\n"
          "def _new_unit_check():\n    pass\n\n"
          "def _dull_unit_check():\n    pass\n")
    write(root, "tests/test_marked_file.py", '"""A file unit.\n\ntest-value-exempt: renders text only\n"""\nimport os\n')
    write(root, "tests/test_late_marker.py", "import os\n# test-value-exempt: below the header, so not a marker\n")
    git(root, "commit", "-q", "-m", "feature")
    return root


def run(repo: Path, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = tvr.main(["--repo", str(repo), *args])
    return code, out.getvalue()


def test_spawn_budget(repo: Path, tmp_path: Path) -> None:
    units, spawns = tmp_path / "units.jsonl", tmp_path / "spawns.jsonl"
    base = ["--rules", "spawn-budget", "--units-report", str(units), "--spawns-report", str(spawns)]
    write_jsonl(units, [{"unit": "_old_unit_check", "status": "pass"}])
    write_jsonl(spawns, [{"unit": "_old_unit_check"}] * 5)
    assert run(repo, *base)[0] == 0
    write_jsonl(spawns, [{"unit": "_old_unit_check"}] * 6)
    code, out = run(repo, *base)
    assert code == 1 and "_old_unit_check: 6 spawns, above its baseline of 5" in out
    write_jsonl(units, [{"unit": "_old_unit_check"}, {"unit": "_brand_new"}])
    write_jsonl(spawns, [])
    code, out = run(repo, *base)
    assert code == 1 and "_brand_new: 0 spawns and no baseline entry" in out


def test_flake_ledger(repo: Path, tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    flags = ["--rules", "flake-ledger", "--ledger", str(ledger)]
    flaky = [unit_row("u", "fail", "t1", stamp(2)), unit_row("u", "pass", "t1", stamp(2, 5))]
    write_jsonl(ledger, flaky)
    code, out = run(repo, *flags)
    assert code == 1 and "u: open flake since" in out and "1 open flakes, above the baseline of 0" in out
    write_jsonl(ledger, flaky + [unit_row("u", "fail", "t2", stamp(2, 6), label="weekly-hermetic-gate")])
    set_baseline(repo, flake_count=1)
    assert run(repo, *flags)[0] == 0, "another label's rows do not count"
    write_jsonl(ledger, flaky + [unit_row("u", "pass", "t2", stamp(1)), unit_row("u", "pass", "t3", stamp(0.5))])
    set_baseline(repo, flake_count=0)
    code, out = run(repo, *flags)
    assert code == 0 and "no open flake" in out
    write_jsonl(ledger, flaky + [unit_row("u", "pass", "t2", stamp(1)), unit_row("u", "fail", "t3", stamp(0.9)),
                                 unit_row("u", "pass", "t4", stamp(0.5))])
    assert run(repo, *flags)[0] == 1, "a fail between the passes restarts the count"
    write_jsonl(ledger, [unit_row("u", "fail", "t1", stamp(20)), unit_row("u", "pass", "t1", stamp(20, 5))])
    set_baseline(repo, flake_count=1, flake_max_age_days=14)
    code, out = run(repo, *flags)
    assert code == 1 and "past the 14-day cap" in out
    code, out = run(repo, "--rules", "flake-ledger", "--ledger", str(tmp_path / "absent.jsonl"))
    assert code == 3 and "the unit ledger is missing" in out


def test_flake_ledger_fix_route(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = tmp_path / "ledger.jsonl"
    flags = ["--rules", "flake-ledger", "--ledger", str(ledger)]
    flaky = [unit_row("u", "fail", "t1", stamp(2)), unit_row("u", "pass", "t1", stamp(2, 5))]

    def fix_commit(unit: str, days_ago: float) -> None:
        monkeypatch.setenv("GIT_COMMITTER_DATE", stamp(days_ago))
        git(repo, "commit", "-q", "--allow-empty", "-m", f"fix: {unit}", "-m", f"Flake-Fixed: {unit}")

    write_jsonl(ledger, flaky + [unit_row("u", "pass", "t2", stamp(1))])
    assert run(repo, *flags)[0] == 1, "no fix marker: one pass does not close it, flake_clear_runs is 2"
    fix_commit("other_unit", 1.5)
    assert run(repo, *flags)[0] == 1, "a marker naming another unit does not close it"
    fix_commit("u", 1.5)
    code, out = run(repo, *flags)
    assert code == 0 and "no open flake" in out, "a marked fix and one pass after it close the flake"
    write_jsonl(ledger, flaky + [unit_row("u", "pass", "t2", stamp(1.8))])
    assert run(repo, *flags)[0] == 1, "a pass from before the fix commit proves nothing about the fix"
    write_jsonl(ledger, flaky)
    assert run(repo, *flags)[0] == 1, "the marker alone, with no pass after it, leaves it open"
    closed = flaky + [unit_row("u", "pass", "t2", stamp(1))]
    write_jsonl(ledger, closed + [unit_row("u", "fail", "t3", stamp(0.5))])
    code, out = run(repo, *flags)
    assert code == 1 and "u: open flake since" in out, "a fail after the fix reopens the flake"
    write_jsonl(ledger, closed + [unit_row("u", "fail", "t3", stamp(0.5)), unit_row("u", "pass", "t4", stamp(0.4))])
    assert run(repo, *flags)[0] == 1, "one pass does not re-close it: the fix was voided, not renewed"
    fix_commit("u", 0.3)
    write_jsonl(ledger, closed + [unit_row("u", "fail", "t3", stamp(0.5)), unit_row("u", "pass", "t4", stamp(0.2))])
    assert run(repo, *flags)[0] == 0, "naming the fix again and passing once closes it"
    write_jsonl(ledger, flaky + [unit_row("u", "fail", "t2", stamp(1.7)), unit_row("u", "pass", "t3", stamp(1.6))])
    assert run(repo, *flags)[0] == 1, "a fail after the marker's commit time but before the pass voids it"


def test_flake_ledger_skips_its_own_host_unit(repo: Path, tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    flags = ["--rules", "flake-ledger", "--ledger", str(ledger)]
    write(repo, ".fleet.toml", CONFIG + 'host_unit = "_host_check"\n')
    host = [unit_row("_host_check", "fail", "t1", stamp(2)), unit_row("_host_check", "pass", "t1", stamp(2, 5))]
    write_jsonl(ledger, host)
    code, out = run(repo, *flags)
    assert code == 0 and "_host_check: host unit, not counted" in out, "the host unit's own flake cannot hold it red"
    other = [unit_row("u", "fail", "t1", stamp(2)), unit_row("u", "pass", "t1", stamp(2, 5))]
    write_jsonl(ledger, host + other)
    code, out = run(repo, *flags)
    assert code == 1 and "u: open flake since" in out and "1 open flakes, above the baseline of 0" in out
    cfg = tvr.load_config(repo)
    assert cfg is not None
    ledger_rows = host + [{"kind": "run", "run_id": "r", "label": "gate"}]
    new, _ = tvr.update_baseline(None, ledger_rows, cfg, allow_additions=True)
    assert new["flake_count"] == 0, "the baseline does not record the host unit's flake"


def test_new_test_value(repo: Path, tmp_path: Path) -> None:
    ledger, units, cov = tmp_path / "ledger.jsonl", tmp_path / "units.jsonl", tmp_path / "map.json"
    write_jsonl(ledger, [unit_row("_new_unit_check", "fail", "older-tree", stamp(1))])
    write_jsonl(units, [{"unit": u} for u in ("_old_unit_check", "_marked_unit_check", "_new_unit_check",
                                              "tests/test_marked_file.py")])
    ntv = ["--rules", "new-test-value", "--ledger", str(ledger), "--units-report", str(units), "--tree", "this-tree",
           "--coverage-map", str(cov)]
    code, out = run(repo, *ntv)
    assert code == 0, out
    assert "_marked_unit_check: test-value-exempt marker" in out
    assert "tests/test_marked_file.py: test-value-exempt marker" in out
    assert "_new_unit_check: seen red before the fix" in out and "_old_unit_check" not in out
    write_jsonl(ledger, [unit_row("_new_unit_check", "fail", "this-tree", stamp(1))])
    code, out = run(repo, *ntv)
    assert code == 3 and "the coverage map does not exist yet" in out, "red on this very tree is no evidence"
    cov.write_text(json.dumps({"built_utc": stamp(9), "lines": []}), encoding="utf-8")
    code, out = run(repo, *ntv)
    assert code == 3 and "the coverage map is stale" in out
    cov.write_text(json.dumps({"built_utc": stamp(1), "lines": [tvr.line_key("src/app.py", "return 1")]}),
                   encoding="utf-8")
    code, out = run(repo, *ntv)
    assert code == 0 and "_new_unit_check: covers 1 line(s) no other unit covers" in out
    write_jsonl(units, [{"unit": "_dull_unit_check"}, {"unit": "tests/test_late_marker.py"}])
    code, out = run(repo, *ntv)
    assert code == 1 and "_dull_unit_check: NEW unit with no red-before-fix record" in out, "the probe's lines are no value"
    assert "tests/test_late_marker.py: NEW unit" in out, "a marker below the file's header does not count"
    code, out = run(repo, "--rules", "new-test-value", "--ledger", str(ledger), "--tree", "this-tree")
    assert code == 3 and "no live unit report" in out


def test_run_id_reads_the_recorded_run(repo: Path, tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    rows = [dict(unit_row("_old_unit_check", "pass", "this-tree", stamp(0), spawns=6), run_id="r1")]
    write_jsonl(ledger, rows)
    code, out = run(repo, "--rules", "spawn-budget", "--ledger", str(ledger), "--run-id", "r1")
    assert code == 1 and "_old_unit_check: 6 spawns, above its baseline of 5" in out
    rows[0]["spawns"] = 5
    write_jsonl(ledger, rows)
    assert run(repo, "--rules", "spawn-budget", "--ledger", str(ledger), "--run-id", "r1")[0] == 0
    code, out = run(repo, "--rules", "spawn-budget", "--ledger", str(ledger), "--run-id", "missing")
    assert code == 3 and "the ledger holds no unit of run missing" in out


def test_hermetic(repo: Path, tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    rows = [unit_row("h", "pass", "t1", stamp(1)), unit_row("h", "fail", "t1", stamp(0.5), label="weekly-hermetic-gate"),
            {"kind": "run", "run_id": "t1-" + stamp(0.5), "label": "weekly-hermetic-gate", "utc": stamp(0.5)}]
    write_jsonl(ledger, rows)
    code, out = run(repo, "--rules", "hermetic", "--ledger", str(ledger))
    assert code == 1 and "h: red in a fresh clone, green in the primary checkout" in out
    set_baseline(repo, hermetic=["h"])
    code, out = run(repo, "--rules", "hermetic", "--ledger", str(ledger))
    assert code == 0 and "(baselined)" in out
    write_jsonl(ledger, rows[:1])
    code, out = run(repo, "--rules", "hermetic", "--ledger", str(ledger))
    assert code == 3 and "no `weekly-hermetic-gate` run" in out


def test_update_baseline(repo: Path, tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    set_baseline(repo, units={"a": 9, "b": 2})
    write_jsonl(ledger, [unit_row("a", "pass", "t1", stamp(1), spawns=4), unit_row("b", "pass", "t1", stamp(1), spawns=7),
                         unit_row("c", "pass", "t1", stamp(1), spawns=3),
                         {"kind": "run", "run_id": "t1-" + stamp(1), "label": "gate", "utc": stamp(1)}])
    run(repo, "--update-baseline", "--ledger", str(ledger))
    got = json.loads((repo / ".ratchets/test-value.json").read_text(encoding="utf-8"))["units"]
    assert got == {"a": 4, "b": 2}, "shrinks an entry, never raises one, adds nothing"
    run(repo, "--update-baseline", "--allow-additions", "--ledger", str(ledger))
    got = json.loads((repo / ".ratchets/test-value.json").read_text(encoding="utf-8"))["units"]
    assert got == {"a": 4, "b": 2, "c": 3}


def test_update_baseline_drops_a_unit_no_run_reports(repo: Path, tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    set_baseline(repo, units={"a": 9, "gone": 2})
    write_jsonl(ledger, [unit_row("a", "pass", "t1", stamp(1), spawns=4),
                         {"kind": "run", "run_id": "t1-" + stamp(1), "label": "gate", "utc": stamp(1)}])
    code, out = run(repo, "--update-baseline", "--ledger", str(ledger))
    got = json.loads((repo / ".ratchets/test-value.json").read_text(encoding="utf-8"))["units"]
    assert got == {"a": 4}, "a deleted unit leaves the baseline, so re-creating it is a new unit again"
    assert code == 0 and "dropped gone" in out


def test_off_by_default_and_bad_config(tmp_path: Path) -> None:
    assert run(tmp_path, "--ledger", str(tmp_path / "l.jsonl"))[0] == 0, "no .fleet.toml: not enabled, exit 0"
    (tmp_path / ".fleet.toml").write_text("[test_value_ratchet]\nenabled = true\nbogus = 1\n", encoding="utf-8")
    code, out = run(tmp_path)
    assert code == 2 and "unknown key 'bogus'" in out
    (tmp_path / ".fleet.toml").write_text("[test_value_ratchet]\nenabled = true\n", encoding="utf-8")
    code, out = run(tmp_path)
    assert code == 1 and "is missing" in out, "an enabled ratchet with no baseline fails"


# ---------------------------------------------------------------- sole kill

GRADE = """def grade(x):
    spare = 1
    return x >= 5
"""
GRADE_LINES = {2: "spare = 1", 3: "return x >= 5"}
# Runs the functions of tests/t.py that FLEET_GATE_ONLY names. A coverage run reports both body lines of
# src/grade.py for each; any other run logs its folder and units, then reports each function's status.
GRADE_RUNNER = """import json, os, runpy, sys, time
sys.path.insert(0, os.getcwd())
units = runpy.run_path("tests/t.py")
only = [u for u in os.environ["FLEET_GATE_ONLY"].split(",") if u in units]
if "FLEET_GATE_COVERAGE_REPORT" in os.environ:
    with open(os.environ["FLEET_GATE_COVERAGE_REPORT"], "a", encoding="utf-8") as fh:
        for unit in only:
            lines = [["src/grade.py", 2, "spare = 1"], ["src/grade.py", 3, "return x >= 5"]]
            fh.write(json.dumps({"unit": unit, "lines": lines}) + "\\n")
    sys.exit(0)
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"cwd": os.getcwd(), "units": only}) + "\\n")
open("written_by_the_run", "w").close()
time.sleep(float(os.environ.get("FAKE_SLEEP", "0")))
code = 0
with open(os.environ["FLEET_GATE_UNIT_REPORT"], "a", encoding="utf-8") as fh:
    for unit in only:
        try:
            units[unit]()
            status = "pass"
        except AssertionError:
            status, code = "fail", 1
        fh.write(json.dumps({"unit": unit, "status": status}) + "\\n")
sys.exit(code)
"""
OLD_UNITS = """from src.grade import grade


def _old_unit_check():
    assert grade(9) is True and grade(1) is False
"""
GRADE_UNITS = OLD_UNITS + """

def _sharp_unit_check():
    assert grade(5) is True


def _dull_unit_check():
    assert grade(9) is True
"""
GRADE_CONFIG = CONFIG.replace('"main"', '"before"') + "mutant_timeout_s = 120\n"


@pytest.fixture
def graded(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """`repo` with a diff that edits a source file and adds units, and a coverage map that has the edited lines,
    covered by `_old_unit_check`, which the diff leaves alone; returns the arguments of a new-test-value run with `_sharp_unit_check` new in it."""
    write(repo, ".fleet.toml", GRADE_CONFIG)
    write(repo, "fake_runner.py", GRADE_RUNNER)
    write(repo, "src/grade.py", "def grade(x):\n    return x > 5\n")
    write(repo, "tests/t.py", OLD_UNITS)
    git(repo, "commit", "-q", "-m", "before")
    git(repo, "branch", "before")
    write(repo, "src/grade.py", GRADE)
    write(repo, "tests/t.py", GRADE_UNITS)
    git(repo, "commit", "-q", "-m", "grade")
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "runs.jsonl"))
    keys = [tvr.line_key("src/grade.py", text) for text in GRADE_LINES.values()]
    (tmp_path / "map.json").write_text(json.dumps({
        "version": 2, "built_utc": stamp(1), "lines": keys, "units": {"_old_unit_check": 2},
        "covering": {key: [0] for key in keys}}), encoding="utf-8")
    write_jsonl(tmp_path / "ledger.jsonl", [])
    new_units(tmp_path, "_sharp_unit_check")
    return ["--rules", "new-test-value", "--ledger", str(tmp_path / "ledger.jsonl"), "--units-report",
            str(tmp_path / "units.jsonl"), "--tree", "this-tree", "--coverage-map", str(tmp_path / "map.json")]


def new_units(tmp_path: Path, *units: str) -> None:
    write_jsonl(tmp_path / "units.jsonl", [{"unit": u} for u in ("_old_unit_check", *units)])


def mutant_runs(tmp_path: Path) -> list[dict[str, Any]]:
    log = tmp_path / "runs.jsonl"
    return tvr.read_jsonl(log) if log.exists() else []


def snapshot(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha1(p.read_bytes()).hexdigest() if p.is_file() else "dir"
            for p in root.rglob("*") if "__pycache__" not in p.parts}


def test_sole_kill_is_evidence(repo: Path, graded: list[str], tmp_path: Path) -> None:
    before = snapshot(repo)
    code, out = run(repo, *graded)
    assert code == 0, out
    assert "_sharp_unit_check: the only unit that kills the mutant src/grade.py:3 `5` -> `6`" in out
    assert snapshot(repo) == before, "the checkout under test is byte-identical after a run"
    runs = mutant_runs(tmp_path)
    assert runs and all(Path(r["cwd"]) != repo and not Path(r["cwd"]).exists() for r in runs), "the copy is gone"
    assert all("_old_unit_check" in r["units"] for r in runs), "the covering unit, which the diff leaves alone, runs too"


def test_a_shared_kill_or_no_kill_still_fails(repo: Path, graded: list[str], tmp_path: Path) -> None:
    new_units(tmp_path, "_dull_unit_check", "_sharp_unit_check")
    code, out = run(repo, *graded)
    assert code == 1 and "_dull_unit_check: NEW unit with no red-before-fix record" in out
    assert "_sharp_unit_check: the only unit that kills" in out, "another unit's fail does not take its evidence"
    write(repo, "tests/t.py", GRADE_UNITS + "\n\n# test-value-exempt: a twin, new in the diff too\n"
                              "def _twin_unit_check():\n    assert grade(5) is True\n")
    new_units(tmp_path, "_sharp_unit_check", "_twin_unit_check")
    runs = len(mutant_runs(tmp_path))
    code, out = run(repo, *graded)
    assert code == 1 and "_sharp_unit_check: NEW unit" in out, "a unit the map predates kills the same mutant"
    assert len(mutant_runs(tmp_path)) > runs + 1, "the verdict comes from mutant runs"


def test_a_survivor_never_fails_a_unit_with_other_evidence(repo: Path, graded: list[str], tmp_path: Path) -> None:
    new_units(tmp_path, "_dull_unit_check")
    write_jsonl(tmp_path / "ledger.jsonl", [unit_row("_dull_unit_check", "fail", "older-tree", stamp(1))])
    code, out = run(repo, *graded)
    assert code == 0 and "_dull_unit_check: seen red before the fix" in out
    assert not mutant_runs(tmp_path), "a unit with other evidence never reaches the mutants"
    new_units(tmp_path, "_dull_unit_check", "_sharp_unit_check")
    code, out = run(repo, *graded)
    assert code == 0 and "_dull_unit_check: seen red" in out and "_sharp_unit_check: the only unit that kills" in out
    survivors = [m for m in tvm.mutants_of("src/grade.py", GRADE.encode(), {2}) if m.new == b"2"]
    assert survivors, "the mutant of `spare = 1`, which nothing kills, is in the set"


def test_mutant_cap_is_a_key(repo: Path, graded: list[str], tmp_path: Path) -> None:
    write(repo, ".fleet.toml", GRADE_CONFIG + "mutant_cap = 1\n")
    code, out = run(repo, *graded)
    assert code == 1 and "no sole mutant kill" in out, "the one mutant the cap allows survives"
    assert len(mutant_runs(tmp_path)) == 2, "the unmutated run and one mutant"
    write(repo, ".fleet.toml", GRADE_CONFIG + "mutant_cap = 0\n")
    assert run(repo, *graded)[0] == 1 and len(mutant_runs(tmp_path)) == 2, "0 turns the evidence off"


def test_a_mutant_step_that_cannot_finish_is_not_confirmed(repo: Path, graded: list[str], tmp_path: Path,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_SLEEP", "120")
    write(repo, ".fleet.toml", GRADE_CONFIG.replace("120", "4"))
    before = snapshot(repo)
    code, out = run(repo, *graded)
    assert code == 3 and "a sole kill could not be confirmed: the mutant step took over 4s" in out, out
    assert snapshot(repo) == before, "byte-identical after a run that times out"
    assert all(not Path(r["cwd"]).exists() for r in mutant_runs(tmp_path)), "the timed-out copy is gone"


def test_a_mutant_that_hangs_is_stopped_alone(repo: Path, graded: list[str], tmp_path: Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tvm, "RUN_FLOOR_S", 2.0)
    monkeypatch.setattr(tvm, "SLOW_FACTOR", 0)
    write(repo, "src/grade.py", GRADE.replace("    return", "    while spare != 1:\n        pass\n    return"))
    write(repo, "fake_runner.py", GRADE_RUNNER.replace('3, "return', '5, "return'))
    new_units(tmp_path, "_dull_unit_check", "_sharp_unit_check")
    code, out = run(repo, *graded)
    assert code == 3 and "`1` -> `2`: a run took over 2s" in out, "a hang is not a kill, and not a survivor either"
    assert "_sharp_unit_check: the only unit that kills" in out, "the mutants after the hang still ran"


def test_unattributed_or_red_rivals_are_not_confirmed(repo: Path, graded: list[str], tmp_path: Path) -> None:
    path = tmp_path / "map.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({k: v for k, v in data.items() if k != "covering"}), encoding="utf-8")
    code, out = run(repo, *graded)
    assert code == 3 and "does not say which units cover each line" in out and not mutant_runs(tmp_path)
    path.write_text(json.dumps(data), encoding="utf-8")
    write(repo, "tests/t.py", GRADE_UNITS.replace("grade(1) is False", "grade(1) is True"))
    code, out = run(repo, *graded)
    assert code == 3 and "_old_unit_check is already red in the unmutated copy" in out


def test_the_host_unit_is_never_run_against_a_mutant(repo: Path, graded: list[str], tmp_path: Path) -> None:
    write(repo, ".fleet.toml", GRADE_CONFIG + 'host_unit = "_sharp_unit_check"\n')
    new_units(tmp_path, "_dull_unit_check", "_sharp_unit_check")
    code, out = run(repo, *graded)
    assert code == 1 and "_sharp_unit_check: NEW unit" in out
    assert mutant_runs(tmp_path) and all("_sharp_unit_check" not in r["units"] for r in mutant_runs(tmp_path))


def test_mutants_are_small_flips_inside_function_bodies() -> None:
    source = ("LIMIT = 3\n\n\ndef f(a, b=1):\n    if a < LIMIT and b is not None:\n        return -a\n"
              "    é = f'{a == 1}'; flag = True\n    return (a  not  in b)\n\n\ndef g():\n    return None\n")
    data = source.encode()
    found = tvm.mutants_of("f.py", data, set(range(1, 99)))
    assert [(m.line, m.old.decode(), m.new.decode()) for m in found] == [
        (5, "<", ">="), (5, "and", "or"), (5, "is not", "is"), (6, "-a", "None"), (7, "True", "False"),
        (8, "a  not  in b", "None"), (8, "not  in", "in")]
    assert all(m.apply(data).count(b"\n") == data.count(b"\n") for m in found)
    assert tvm.mutants_of("f.py", data, {1, 4, 12}) == [], "no module-level line, default or bare None is mutated"
    assert tvm.mutants_of("f.py", b"def f(:\n", {1}) == []
