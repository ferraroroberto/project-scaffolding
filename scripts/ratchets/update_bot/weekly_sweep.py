"""The weekly sweep: judge the checks the per-change gate no longer judges, and file what fails.

    python scripts/ratchets/update_bot/weekly_sweep.py --repo <repo> [--repo <repo> ...]
    python scripts/ratchets/update_bot/weekly_sweep.py --fleet-root <folder>   # every git checkout directly under it
        [--daily] [--state-root <folder>] [--test-value-state <repo>=<folder>] [--log-dir <folder>] [--no-issue]

A check in `ratchet_baseline.WEEKLY` (and the request budget ratchet, whose per-change run reads only the
changed files) is judged here or nowhere. For each repo with one of them enabled, the sweep fetches the
base branch, adds a detached worktree of it in a temporary folder (the repo's own checkout is never
touched), and runs each ratchet there with `FLEET_RATCHET_TIER=weekly`, through the repo's own `.venv`:
the repo's copy of the script where it has one, else its pinned `fleet-ratchets` package. A release
older than the tiers judges everything, which is a superset.

The test value check needs a recorded run: it reads the newest fresh-clone gate of the weekly burst from
`<state root>/<repo>/test-value/` (state root: `FLEET_DATA_ROOT`, else `C:\\sqlite` or
`$XDG_DATA_HOME/sqlite`). No ledger, or no recent run, is NOT CONFIRMED.

A repo with a red or unconfirmed check gets one open issue titled `ISSUE_TITLE`, assigned to the person
running the job; while it is open a later sweep adds a comment to it. The issue names checks, states and
the commit, never a finding: the repo may be public, and the output is in the local log.

`--daily` is the same sweep for the security ratchet alone: its per-change run reads only what a change touches,
so this run reads every file, asks every advisory database and fails on any new finding (`FLEET_SECURITY_SCAN=daily`).
A repo with a finding gets one open issue titled `DAILY_ISSUE_TITLE`; a later run adds a comment only when the
states differ from what the issue already says.

Prints one `SWEEP=<green|filed|unfiled|none|unknown>` line per repo. Exit 0: every red repo has its issue.
1: an issue could not be filed or confirmed. 2: bad arguments. 3: a repo could not be swept and no issue
could say so. Stdlib-only.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any


def _load(name: str, path: Path) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    # security-exempt: the two fixed paths below, beside this file
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path.name} is missing")
    module = sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __package__:
    _baseline = importlib.import_module("..ratchet_baseline", __package__)
    _bot = importlib.import_module(".bump", __package__)
else:
    _baseline = _load("ratchet_baseline", Path(__file__).resolve().parents[1] / "ratchet_baseline.py")
    _bot = _load("update_bot_bump", Path(__file__).with_name("bump.py"))

ISSUE_TITLE = "Weekly ratchet sweep is red"
DAILY_ISSUE_TITLE = "Daily security scan is red"
ISSUE_LABEL = "chore"
#: Judged in the sweep: the weekly tier's ratchets, and the one whose per-change run reads changed files only.
SWEPT = (*(name.removesuffix("_ratchet") for name in _baseline.WEEKLY if name != "test_value_ratchet"),
         "request_budget")
#: The rule the gates ran on a change, and the weekly one. `spawn-budget` and `flake-ledger` were never gated.
TEST_VALUE_RULES = "new-test-value,hermetic"
CHECK_TIMEOUT_S = 1800
PASS, FAIL, UNKNOWN = "pass", "FAIL", "NOT CONFIRMED"
# no-window-exempt: ships in the fleet-ratchets wheel, which cannot import this repo's src/
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def enabled(data: dict[str, Any], daily: bool = False) -> list[str]:
    """The swept checks this `.fleet.toml` enables, test value last; the daily run has the security ratchet alone."""
    return [name for name in (("security",) if daily else (*SWEPT, "test_value"))
            if isinstance(table := data.get(f"{name}_ratchet"), dict) and table.get("enabled") is True]


def check_command(tree: Path, python: Path, name: str) -> list[str]:
    """The repo's own copy of the ratchet where it has one, else its pinned package. A repo without a
    `.venv` runs under the job's interpreter, and without a copy either, the ratchet beside this sweep."""
    interpreter = str(python) if python.is_file() else sys.executable
    for folder in ("scripts", "scripts/ratchets"):
        script = tree / folder / f"{name}_ratchet.py"
        if script.is_file():
            return [interpreter, str(script)]
    if not python.is_file():
        beside = Path(__file__).resolve().parents[1] / f"{name}_ratchet.py"
        return [interpreter, str(beside), "--root", str(tree)]
    return [interpreter, "-m", f"fleet_ratchets.{name}_ratchet"]


def default_state_root() -> Path:
    """Where the fleet keeps runtime state: the order `src/runtime_data.py` uses."""
    explicit = os.environ.get("FLEET_DATA_ROOT")
    if explicit:
        return Path(explicit)
    if sys.platform == "win32":
        return Path(os.environ.get("SystemDrive", "C:") + os.sep) / "sqlite"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "sqlite"


def test_value_args(tree: Path, state: Path, table: dict[str, Any]) -> list[str] | str:
    """The test value ratchet's arguments for the newest fresh-clone run, or why there is none."""
    ledger = state / "gate-unit-ledger.jsonl"
    if not ledger.is_file():
        return "no unit ledger from the weekly burst on this machine"
    label = table.get("hermetic_label", "weekly-hermetic-gate")
    days = table.get("hermetic_max_age_days", 8)
    newest = None
    for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("label") == label and row.get("kind") == "run" and row.get("run_id"):
            newest = row
    if newest is None:
        return f"no `{label}` run in the unit ledger"
    age_s = datetime.now(UTC).timestamp() - ledger.stat().st_mtime
    if isinstance(days, int) and age_s > days * 86400:
        return f"the unit ledger has not been written for over {days} days"
    probe = next((tree / p for p in ("scripts/spawn_probe", "scripts/ledger/spawn_probe") if (tree / p).is_dir()), None)
    args = ["--repo", str(tree), "--rules", TEST_VALUE_RULES, "--ledger", str(ledger), "--run-id",
            str(newest["run_id"]), "--coverage-map", str(state / "test-value-coverage-map.json")]
    return args + (["--probe-dir", str(probe)] if probe else [])


def run_check(cmd: list[str], tree: Path, log: Any, daily: bool = False) -> str:
    """Run one ratchet in the worktree; its output goes to the local log only."""
    env = {**os.environ, "PYTHONUTF8": "1", _baseline.TIER_ENV: _baseline.WEEKLY_TIER}
    env.pop("PYTHONPATH", None)
    if daily:
        env["FLEET_SECURITY_SCAN"] = "daily"
    else:
        env.pop("FLEET_SECURITY_SCAN", None)
    log.write(f"\n$ {' '.join(cmd)}\n")
    try:
        done = subprocess.run(cmd, cwd=tree, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW, timeout=CHECK_TIMEOUT_S, env=env,
                              check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.write(f"{type(exc).__name__}: {exc}\n")
        return UNKNOWN
    log.write(done.stdout + done.stderr + f"exit {done.returncode}\n")
    return PASS if done.returncode == 0 else FAIL if done.returncode in (1, 4) else UNKNOWN


def sweep_tree(root: Path, tree: Path, names: list[str], data: dict[str, Any], state: Path, log: Any,
               daily: bool = False) -> dict[str, str]:
    """Each enabled check's state in the worktree of `root`."""
    python = _bot.venv_python(root)
    results: dict[str, str] = {}
    for name in names:
        cmd = check_command(tree, python, name)
        if name == "test_value":
            if not python.is_file():
                log.write("\ntest_value: the repo has no .venv to run its tests in\n")
                results[name] = UNKNOWN
                continue
            args = test_value_args(tree, state, data["test_value_ratchet"])
            if isinstance(args, str):
                log.write(f"\ntest_value: {args}\n")
                results[name] = UNKNOWN
                continue
            cmd += args
        results[name] = run_check(cmd, tree, log, daily)
    return results


def issue_rows(results: dict[str, str]) -> str:
    return "\n".join(f"| {name.replace('_', ' ')} | {state} |" for name, state in results.items() if state != PASS)


def issue_body(results: dict[str, str], commit: str, log_name: str, today: str, daily: bool = False) -> str:
    rows = issue_rows(results)
    if daily:
        return (f"The daily security scan of {today} at `{commit[:10]}` did not pass.\n\n| check | state |\n|---|---|\n"
                f"{rows}\n\nA change is checked only on what it touches, so nothing else may report this. To reproduce, set "
                "`FLEET_SECURITY_SCAN=daily` and run the security ratchet; the output is in the job's local log "
                f"`{log_name}`. Fix the findings or, after review, raise the baseline; then close this issue. "
                "NOT CONFIRMED means the scan could not run, which is not a pass.\n")
    return (f"The weekly ratchet sweep of {today} at `{commit[:10]}` did not pass.\n\n| check | state |\n|---|---|\n"
            f"{rows}\n\nThese checks are not judged on a change, so nothing else will report them. To reproduce, set "
            f"`{_baseline.TIER_ENV}={_baseline.WEEKLY_TIER}` and run the ratchet; the output is in the job's local "
            f"log `{log_name}`. Fix the findings or, after review, raise the baseline; then close this issue. "
            "NOT CONFIRMED means the check could not run, which is not a pass.\n")


def file_issue(root: Path, remote: str, body: str, title: str = ISSUE_TITLE, told: str = "",
               label: str = ISSUE_LABEL) -> str:
    """Open the repo's sweep issue, or comment on the open one; `StepError` when the forge did not do it. An open
    issue that already holds `told`, in its body or a comment, gets no comment."""
    url = _bot.run(["git", "remote", "get-url", remote], root, step="read remote").strip()
    host, slug = _bot.remote_slug(url)
    if "github" not in host:
        raise _bot.StepError(f"issues are filed on GitHub only, and this remote is on {host}")
    found = json.loads(_bot.run(["gh", "issue", "list", "--repo", slug, "--state", "open", "--limit", "200",
                                 "--json", "number,title,body,comments"], root, step="gh issue list"))
    issue = next((i for i in found if i["title"] == title), None)
    if issue:
        number = str(issue["number"])
        said = [str(issue.get("body", "")), *(str(c.get("body", "")) for c in issue.get("comments") or [])]
        if told and told in said[-1].replace("\r\n", "\n"):
            return f"already open as #{number}"
        _bot.run(["gh", "issue", "comment", number, "--repo", slug, "--body", body], root, step="gh issue comment")
        return f"commented on #{number}"
    create = ["gh", "issue", "create", "--repo", slug, "--title", title, "--body", body,
              "--assignee", "@me", "--label", label]
    try:
        return _bot.run(create, root, step="gh issue create").strip()
    except _bot.StepTimeout:
        raise  # the issue may exist: a second create could file it twice
    except _bot.StepError:
        _bot.run(["gh", "label", "create", label, "--repo", slug], root, step="gh label create", ok=(0, 1))
        return _bot.run(create, root, step="gh issue create").strip()


def base_branch(root: Path, table: dict[str, Any]) -> tuple[str, str]:
    """(remote, base branch): the update table's, else the remote's default branch, else `main`."""
    remote = str(table.get("remote", "origin"))
    if "base" in table:
        return remote, str(table["base"])
    head = _bot.run(["git", "symbolic-ref", "--short", "-q", f"refs/remotes/{remote}/HEAD"], root,
                    step="read default branch", ok=(0, 1)).strip()
    return remote, head.removeprefix(f"{remote}/") or "main"


def sweep_repo(root: Path, state: Path, log_dir: Path, file: bool, daily: bool = False) -> tuple[str, str]:
    """(state, detail) for one repo: none, green, filed, unfiled or unknown."""
    today = datetime.now(UTC).date().isoformat()
    log_path = log_dir / f"{today}-{root.name}{'-security' if daily else ''}.log"
    try:
        own = tomllib.loads((root / ".fleet.toml").read_text(encoding="utf-8-sig"))
        nothing = "the security ratchet is not enabled" if daily else "no weekly check is enabled"
        if not enabled(own, daily):
            return "none", nothing
        remote, base = base_branch(root, own.get("ratchets_update", {}))
        _bot.run(["git", "fetch", "-q", remote, base], root, step="fetch base branch")
        commit = _bot.run(["git", "rev-parse", "FETCH_HEAD"], root, step="read base").strip()
        text = _bot.run(["git", "show", f"{commit}:.fleet.toml"], root, step="read .fleet.toml")
        data = tomllib.loads(text.lstrip("\ufeff"))
    except (OSError, ValueError, _bot.StepError) as exc:
        return "unknown", str(exc)
    names = enabled(data, daily)
    if not names:
        return "none", nothing
    work = Path(tempfile.mkdtemp(prefix="weekly_sweep_"))
    tree = work / root.name
    # runtime-write-exempt: the log folder the caller names, in its runtime state location
    with open(log_path, "w", encoding="utf-8") as log:  # must-use-exempt: a portable stdlib script
        try:
            _bot.run(["git", "worktree", "add", "-q", "--detach", str(tree), commit], root, step="add worktree")
            results = sweep_tree(root, tree, names, data, state, log, daily)
        except _bot.StepError as exc:
            log.write(f"{exc}\n")
            results = dict.fromkeys(names, UNKNOWN)
        finally:
            try:
                _bot.run(["git", "worktree", "remove", "--force", str(tree)], root, step="clean up")
            except _bot.StepError as exc:
                log.write(f"{exc}\n")
            _bot.remove_tree(work)
    said = ", ".join(f"{name}={state_}" for name, state_ in results.items())
    if all(value == PASS for value in results.values()):
        return "green", said
    if not file:
        return "unfiled", f"{said} (--no-issue)"
    try:
        body = issue_body(results, commit, log_path.name, today, daily)
        where = (file_issue(root, remote, body, DAILY_ISSUE_TITLE, told=issue_rows(results)) if daily
                 else file_issue(root, remote, body))
    except (ValueError, _bot.StepError) as exc:
        return "unfiled", f"{said}; {exc}"
    return "filed", f"{said}; {where}"


def checkouts(fleet_root: Path) -> list[Path]:
    """Primary checkouts directly under `fleet_root`: a worktree's `.git` is a file, not a folder."""
    return sorted(p for p in fleet_root.iterdir() if (p / ".git").is_dir() and (p / ".fleet.toml").is_file())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repo", action="append", type=Path, default=[], help="a repo to sweep (repeatable)")
    parser.add_argument("--fleet-root", type=Path, help="sweep every checkout directly under this folder")
    parser.add_argument("--daily", action="store_true", help="the daily full security scan alone")
    parser.add_argument("--state-root", type=Path, help="where the weekly bursts keep their ledgers")
    parser.add_argument("--test-value-state", action="append", default=[], metavar="REPO=FOLDER",
                        help="a repo whose ledger and coverage map are somewhere else")
    parser.add_argument("--log-dir", type=Path, help="default <state root>/fleet-ratchets/weekly-sweep")
    parser.add_argument("--no-issue", action="store_true", help="report only; files nothing and exits 1 on a red")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]  # TextIOWrapper
    repos = [r.resolve() for r in args.repo] + (checkouts(args.fleet_root.resolve()) if args.fleet_root else [])
    if not repos or any("=" not in pair for pair in args.test_value_state):
        print("weekly sweep: give --repo or --fleet-root, and --test-value-state as REPO=FOLDER")
        return 2
    state_root = args.state_root or default_state_root()
    elsewhere = dict(pair.split("=", 1) for pair in args.test_value_state)
    log_dir = args.log_dir or state_root / "fleet-ratchets" / "weekly-sweep"
    # runtime-write-exempt: the log folder is runtime state, never a code folder
    log_dir.mkdir(parents=True, exist_ok=True)
    worst = 0
    for root in dict.fromkeys(repos):
        state = Path(elsewhere.get(root.name, state_root / root.name / "test-value"))
        try:
            outcome, detail = sweep_repo(root, state, log_dir, not args.no_issue, args.daily)
        except Exception as exc:  # one repo's crash must not end the other repos' sweep
            outcome, detail = "unknown", f"{type(exc).__name__}: {exc}"
        print(f"SWEEP={outcome} repo={root.name} {detail}", flush=True)
        worst = max(worst, {"unfiled": 1, "unknown": 3}.get(outcome, 0))
    return worst


if __name__ == "__main__":
    sys.exit(main())
