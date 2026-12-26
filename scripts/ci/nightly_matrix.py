"""Matrix, selection, test legs and the READY marker for the nightly Mac run.

`.github/workflows/nightly-mac.yml` calls each subcommand on the self-hosted
Mac (docs/testing/mac-runner.md):

* ``build`` reads the adopter list, makes an anonymous, read-only shallow fetch
  of each adopter's ``main``, validates its ``[ci.nightly]`` table and keeps
  only the repos whose ``main`` moved since their last green night (every repo
  on Sunday or with ``--full true``). It writes the matrix as JSON.
* ``leg`` runs one pytest leg (unit or e2e) and re-runs its failures once. A
  pass on the retry is ``flaky`` (the test ids go to the run folder), a second
  failure is ``fail``.
* ``ready`` computes the night's result and its cause from the legs, writes
  ``READY`` by write-then-rename and, on a green night, records the tested SHA
  as the last green one in ``state.json``.
* ``report`` reads every adopter's ``READY`` for the run, writes one summary
  table and decides the run: an adopter's own red is reported, not failed; a
  scaffold-caused failure (its own checks job included) or an unknown fails it.

Adopter code and adopter ``.fleet.toml`` files are untrusted data here: every
value that reaches a command is checked against a conservative character set,
and nothing is executed through a shell. Stdlib only, Python 3.11+ (tomllib).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.no_window import NO_WINDOW  # noqa: E402 -- needs the sys.path line above
from src.safe_files import runtime_files  # noqa: E402 -- needs the sys.path line above

# A shallow fetch of one public repo; well past a slow network, short of a wedge.
GIT_TIMEOUT_S = 180
# One pytest attempt; the job's own 90-minute cap is the outer bound.
LEG_TIMEOUT_S = 60 * 60
MAX_FLEET_TOML_BYTES = 512_000
MAX_REASON_CHARS = 200
SUNDAY = 6

_REPO_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
# A command-line token an adopter may hand to pytest or pip: no space, quote,
# `$`, backtick, `;`, `|`, `&`, `<`, `>` or glob character.
_TOKEN = re.compile(r"^[A-Za-z0-9_./:=,@+-]{1,200}$")
_PYTHON = re.compile(r"^3\.\d{1,2}$")
_MARKER = re.compile(r"^[A-Za-z0-9_ ()]{1,200}$")

KEYS = {"python", "requirements", "samples", "unit", "e2e", "views", "exclude_marker", "skip_reason"}
DEFAULT_EXCLUDE = "not windows_only"
LEG_RESULTS = ("pass", "flaky", "fail", "not-run", "unknown", "no-plugin")
# Why a night is not green: `adopter` is the adopter's own test, reported to it;
# `scaffold` and `unknown` are the run's own failures and turn it red.
CAUSES = ("none", "adopter", "scaffold", "unknown")
SHORT_SHA = 12
# The e2e leg appends pytest-playwright options; pytest rejects them at once when the plugin is absent.
PLUGIN_OPTION = "--browser"
PROBE_TIMEOUT_S = 120


# ------------------------------------------------------------------ git
def _git(
    cwd: Path, *args: str, authenticated: bool = False, extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str] | None:
    """Run git anonymously (no credential helper, no prompt); None on spawn failure or timeout.

    *authenticated* keeps the machine's own credential helper but still never prompts, so a
    private read uses the credentials already configured and a missing one fails at once.
    """
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", **(extra_env or {})}
    if authenticated:
        env["GCM_INTERACTIVE"] = "never"
    helper = [] if authenticated else ["-c", "credential.helper="]
    try:
        return subprocess.run(
            ["git", *helper, "-C", str(cwd), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=GIT_TIMEOUT_S, env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def fetch_main(url: str, work: Path) -> tuple[str | None, str | None, str]:
    """(sha, .fleet.toml text, error) of *url*'s ``main``, read from one shallow fetch."""
    return fetch_ref(url, work, "refs/heads/main")


def fetch_ref(
    url: str, work: Path, ref: str, *, authenticated: bool = False,
) -> tuple[str | None, str | None, str]:
    """(sha, .fleet.toml text, error) of *url*'s *ref* (e.g. ``refs/heads/main``), read from one shallow fetch.

    Reading both from the same fetch means the settings always belong to the
    commit that gets tested. A missing ``.fleet.toml`` gives text None, no error.
    Anonymous unless *authenticated*, which only the pre-merge check's private-adopter
    retry sets; the nightly's selection never does.
    """
    runtime_files.make_dirs(work)
    for args in (("init", "-q"), ("fetch", "-q", "--depth", "1", "--no-tags", url, ref)):
        out = _git(work, *args, authenticated=authenticated)
        if out is None or out.returncode != 0:
            return None, None, f"git {args[0]} failed"
    rev = _git(work, "rev-parse", "FETCH_HEAD")
    sha = rev.stdout.strip() if rev is not None and rev.returncode == 0 else ""
    if not _SHA.match(sha):
        return None, None, "git rev-parse gave no commit"
    shown = _git(work, "show", "FETCH_HEAD:.fleet.toml")
    if shown is None:
        return sha, None, "git show failed"
    return sha, (shown.stdout if shown.returncode == 0 else None), ""


# ------------------------------------------------------------------ table
def _tokens(value: Any, key: str, *, required: bool = False) -> list[str]:
    if value is None:
        if required:
            raise ValueError(f"`{key}` is required")
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"`{key}` must be a list of strings")
    if required and not value:
        raise ValueError(f"`{key}` must not be empty")
    for v in value:
        if not _TOKEN.match(v):
            raise ValueError(f"`{key}` holds a value outside the allowed characters")
    return list(value)


def clean_reason(text: str) -> str:
    """Printable, summary-safe text: no control characters, backticks or table pipes."""
    return re.sub(r"[^\x20-\x7e]|[`|]", "", text).strip()[:MAX_REASON_CHARS]


def parse_table(text: str | None) -> dict[str, Any]:
    """The validated ``[ci.nightly]`` table of a ``.fleet.toml``; raises ValueError when unusable.

    An opt-out returns ``{"skip_reason": ...}`` only.
    """
    if text is None:
        raise ValueError("no .fleet.toml on main")
    if len(text.encode("utf-8")) > MAX_FLEET_TOML_BYTES:
        raise ValueError(".fleet.toml is over the size cap")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise ValueError(".fleet.toml does not parse") from None
    table = data.get("ci", {}).get("nightly") if isinstance(data.get("ci"), dict) else None
    if not isinstance(table, dict):
        raise ValueError("no [ci.nightly] table")
    unknown = sorted(set(table) - KEYS)
    if unknown:
        raise ValueError(f"unknown [ci.nightly] keys: {', '.join(clean_reason(k) for k in unknown)}")
    if "skip_reason" in table:
        reason = table["skip_reason"]
        if not isinstance(reason, str) or not clean_reason(reason):
            raise ValueError("`skip_reason` must be a non-empty string")
        return {"skip_reason": clean_reason(reason)}
    python = table.get("python")
    if not isinstance(python, str) or not _PYTHON.match(python):
        raise ValueError("`python` must be a version string like \"3.14\"")
    samples = table.get("samples", "")
    if not isinstance(samples, str) or (samples and not _TOKEN.match(samples)):
        raise ValueError("`samples` must be a folder path")
    marker = table.get("exclude_marker", DEFAULT_EXCLUDE)
    if not isinstance(marker, str) or not _MARKER.match(marker):
        raise ValueError("`exclude_marker` must be a pytest marker expression")
    entry = {
        "python": python,
        "requirements": _tokens(table.get("requirements"), "requirements", required=True),
        "samples": samples,
        "unit": _tokens(table.get("unit"), "unit"),
        "e2e": _tokens(table.get("e2e"), "e2e"),
        "views": _tokens(table.get("views"), "views"),
        "exclude_marker": marker,
    }
    if not entry["unit"] and not entry["e2e"]:
        raise ValueError("declare at least one of `unit` or `e2e`")
    if entry["views"] and not entry["e2e"]:
        raise ValueError("`views` needs `e2e` (the smoke reuses its WebKit install)")
    return entry


# ------------------------------------------------------------------ selection
def read_adopters(path: Path) -> list[str]:
    """Repo names from the adopter list: one per line, `#` comments and blanks ignored."""
    names: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        name = line.split("#", 1)[0].strip()
        if not name:
            continue
        if not _REPO_NAME.match(name):
            raise ValueError(f"not a repo name: {clean_reason(name)!r}")
        if name not in names:
            names.append(name)
    return names


def last_green(state: Path) -> str | None:
    """The last green SHA in *state*, or None when there is none or the file is unusable."""
    try:
        data = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    sha = data.get("last_green_sha") if isinstance(data, dict) else None
    return sha if isinstance(sha, str) and _SHA.match(sha) else None


def is_full_night(full: bool, today: dt.date) -> bool:
    return full or today.weekday() == SUNDAY


def _matrix_entry(repo: str, sha: str, entry: dict[str, Any], status: str, reason: str) -> dict[str, str]:
    """One flat matrix row: lists joined by spaces (their tokens hold none)."""
    return {
        "repo": repo,
        "sha": sha,
        "status": status,
        "reason": reason,
        "python": entry.get("python", ""),
        "requirements": " ".join(entry.get("requirements", [])),
        "samples": entry.get("samples", ""),
        "unit": " ".join(entry.get("unit", [])),
        "e2e": " ".join(entry.get("e2e", [])),
        "views": " ".join(entry.get("views", [])),
        "exclude_marker": entry.get("exclude_marker", DEFAULT_EXCLUDE),
    }


Fetcher = Callable[[str, Path], tuple[str | None, str | None, str]]


def build(
    adopters: list[str], url_base: str, state_root: Path, work: Path, full: bool, fetch: Fetcher | None = None,
) -> tuple[list[dict[str, str]], list[tuple[str, str, str]]]:
    """(matrix rows, decisions) for one night. A decision is (repo, run|skip|unknown, reason).

    A repo whose ``main`` or table cannot be read is kept as an ``unknown`` row,
    so its run writes a READY that says so instead of silently disappearing.
    """
    rows: list[dict[str, str]] = []
    decisions: list[tuple[str, str, str]] = []
    for repo in adopters:
        sha, text, error = (fetch or fetch_main)(f"{url_base}{repo}.git", work / repo)
        if sha is None:
            reason = f"could not read main: {error}"
            rows.append(_matrix_entry(repo, "", {}, "unknown", reason))
            decisions.append((repo, "unknown", reason))
            continue
        try:
            entry = parse_table(text)
        except ValueError as exc:
            reason = clean_reason(str(exc))
            rows.append(_matrix_entry(repo, sha, {}, "unknown", reason))
            decisions.append((repo, "unknown", reason))
            continue
        if "skip_reason" in entry:
            decisions.append((repo, "skip", f"opted out: {entry['skip_reason']}"))
            continue
        if full:
            reason = "full night"
        elif last_green(state_root / repo / "state.json") == sha:
            decisions.append((repo, "skip", "main unchanged since the last green night"))
            continue
        else:
            reason = "main changed since the last green night"
        rows.append(_matrix_entry(repo, sha, entry, "run", reason))
        decisions.append((repo, "run", reason))
    return rows, decisions


def cmd_build(args: argparse.Namespace) -> int:
    try:
        adopters = read_adopters(Path(args.adopters))
        if not adopters:
            raise ValueError("no repo names (is the NIGHTLY_ADOPTERS variable set?)")
    except (OSError, ValueError) as exc:
        print(f"SELECT=unknown reason=adopter list unusable: {clean_reason(str(exc))}")
        return 3
    today = dt.date.fromisoformat(args.today) if args.today else dt.datetime.now(dt.UTC).date()
    full = is_full_night(args.full == "true", today)
    with tempfile.TemporaryDirectory(prefix="nightly-select-") as tmp:
        rows, decisions = build(adopters, args.url_base, Path(args.state_root).expanduser(), Path(tmp), full)
    matrix = json.dumps({"include": rows}, separators=(",", ":"))
    if args.github_output:
        runtime_files.append_text(args.github_output, f"matrix={matrix}\ncount={len(rows)}\n")
    counts = {k: sum(1 for d in decisions if d[1] == k) for k in ("run", "skip", "unknown")}
    if args.summary_file:
        lines = [f"### Nightly selection ({'full' if full else 'changed repos only'})\n",
                 "| Repo | Decision | Reason |\n|---|---|---|\n"]
        lines += [f"| {repo} | {decision} | {reason} |\n" for repo, decision, reason in decisions]
        if not rows:
            lines.append("\nNothing changed since the last green night: no repo runs tonight.\n")
        lines.append("\n")
        runtime_files.append_text(args.summary_file, "".join(lines))
    full_word = "true" if full else "false"
    print(f"SELECT=ok run={counts['run']} skip={counts['skip']} unknown={counts['unknown']} full={full_word}")
    return 0


# ------------------------------------------------------------------ legs
def failed_ids(junit: Path) -> set[str] | None:
    """Ids (classname::name) of failed or errored testcases; None when the file is missing or unreadable."""
    try:
        # security-exempt: a JUnit report from the pytest this run started; ElementTree fetches no external entities.
        root = ET.parse(junit).getroot()
    except (OSError, ET.ParseError):
        return None
    ids: set[str] = set()
    for case in root.iter("testcase"):
        if case.find("failure") is not None or case.find("error") is not None:
            ids.add(f"{case.get('classname', '')}::{case.get('name', '')}")
    return ids


def _pytest(python: str, cwd: Path, args: list[str]) -> int | None:
    """Exit code of one pytest run (output streams to the log); None on timeout or spawn failure."""
    try:
        return subprocess.run(
            [python, "-m", "pytest", *args], cwd=cwd, stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW, timeout=LEG_TIMEOUT_S, check=False,
        ).returncode
    except (OSError, subprocess.TimeoutExpired):
        return None


def plugin_missing(python: str, cwd: Path) -> bool | None:
    """True when pytest in *cwd* does not know the pytest-playwright options; None when that cannot be told.

    `pytest --help` runs in the adopter checkout so options its own conftest
    registers count as known.
    """
    try:
        done = subprocess.run(
            [python, "-m", "pytest", "--help"], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
            text=True, errors="replace", creationflags=NO_WINDOW, timeout=PROBE_TIMEOUT_S, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    return PLUGIN_OPTION not in done.stdout


def run_leg(
    python: str, cwd: Path, args: list[str], retry_args: list[str], junit: Path, retry_junit: Path, flaky_out: Path,
    runner: Callable[[str, Path, list[str]], int | None] = _pytest,
) -> tuple[str, int, str]:
    """(result, flaky count, reason) of one leg: run, and on failure re-run the failures once.

    Exit 5 (nothing collected) is unknown, not a pass. A failure on the retry is
    fail. A pass on the retry is flaky, and the ids that failed first and passed
    second are written to *flaky_out*.
    """
    first = runner(python, cwd, [*args, "--junitxml", str(junit)])
    if first == 0:
        return "pass", 0, ""
    if first == 5:
        return "unknown", 0, "no tests collected"
    if first is None:
        # A second hour-long attempt would run past the job's cap; a hang is red.
        return "fail", 0, "timed out"
    second = runner(python, cwd, [*args, *retry_args, "--last-failed", "--junitxml", str(retry_junit)])
    if second != 0:
        return "fail", 0, "timed out on retry" if second is None else "failed twice"
    first_ids = failed_ids(junit) or set()
    flaky = sorted(first_ids - (failed_ids(retry_junit) or set()))
    runtime_files.make_dirs(flaky_out.parent)
    runtime_files.save_text(flaky_out, "".join(f"{i}\n" for i in flaky))
    return "flaky", len(flaky), "passed on retry"


def cmd_leg(args: argparse.Namespace) -> int:
    tokens = args.args.split()
    retry_tokens = args.retry_args.split()
    usable = bool(tokens) and all(_TOKEN.match(t) for t in tokens + retry_tokens)
    if not usable or (args.marker and not _MARKER.match(args.marker)):
        print(f"LEG={args.name} result=unknown flaky=0 reason=arguments outside the allowed characters")
        return 3
    if args.marker:
        tokens += ["-m", args.marker]
    if PLUGIN_OPTION in tokens:
        missing = plugin_missing(args.python, Path(args.cwd))
        if missing is None:
            print(f"LEG={args.name} result=unknown flaky=0 reason=could not tell whether pytest-playwright is installed")
            return 3
        if missing:
            print(f"LEG={args.name} result=no-plugin flaky=0 reason=pytest-playwright is not installed, no test ran")
            return 3
    result, count, reason = run_leg(
        args.python, Path(args.cwd), tokens, retry_tokens, Path(args.junit), Path(args.retry_junit), Path(args.flaky_out),
    )
    print(f"LEG={args.name} result={result} flaky={count}" + (f" reason={reason}" if reason else ""))
    return {"pass": 0, "flaky": 0, "fail": 1}.get(result, 3)


# ------------------------------------------------------------------ READY
_STEP_TO_LEG = {"success": "pass", "failure": "fail", "skipped": "not-run", "": "not-run", "cancelled": "unknown"}


def leg_from(leg_output: str, step_outcome: str) -> str:
    """A leg's result: its own `result=` output when it printed one, else from the step outcome."""
    if leg_output in LEG_RESULTS:
        return leg_output
    return _STEP_TO_LEG.get(step_outcome, "unknown")


def night_result(status: str, legs: dict[str, str], declared: set[str]) -> str:
    """green, red or unknown for one repo's night.

    Any failed leg, or a declared leg that never ran (its install or setup
    failed), is red. Otherwise any unknown or no-plugin leg makes the night
    unknown: no test ran, so nothing is established. A flaky
    leg is green: the flake is recorded, not hidden.
    """
    if status != "run":
        return "unknown"
    for name, value in legs.items():
        if value == "fail" or (name in declared and value == "not-run"):
            return "red"
    if any(legs[name] in ("unknown", "no-plugin") for name in declared):
        return "unknown"
    return "green"


def failure_cause(status: str, legs: dict[str, str], declared: set[str], audit: str) -> str:
    """none, adopter, scaffold or unknown: who a night's failure belongs to.

    A refused or unreadable adopter is unknown, and any declared leg that never
    ran (the install or setup before its gate failed) is the scaffold's. A
    declared leg with no established result is unknown. Only then is a failed
    leg the adopter's own. An unknown routing audit counts only on a night with
    no failed leg: after a red leg it follows from that red and goes with it.
    """
    if status != "run":
        return "unknown"
    if any(legs[name] == "not-run" for name in declared):
        return "scaffold"
    if any(legs[name] in ("unknown", "no-plugin") for name in declared):
        return "unknown"
    if any(value == "fail" for value in legs.values()):
        return "adopter"
    if audit == "unknown":
        return "unknown"
    return "none"


def _count_lines(path: Path) -> int:
    try:
        return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    except OSError:
        return 0


def _atomic_write(path: Path, text: str) -> None:
    runtime_files.make_dirs(path.parent)
    tmp = path.with_name(path.name + ".tmp")
    runtime_files.save_text(tmp, text)
    os.replace(tmp, path)


def write_ready(results: Path, fields: dict[str, str]) -> None:
    _atomic_write(results / "READY", "".join(f"{k}={v}\n" for k, v in fields.items()))


def record_green(state: Path, sha: str, run: str) -> None:
    payload = {"last_green_sha": sha, "last_green_run": run, "updated": dt.datetime.now(dt.UTC).isoformat()}
    _atomic_write(state, json.dumps(payload, indent=2) + "\n")


def cmd_ready(args: argparse.Namespace) -> int:
    results = Path(args.results)
    legs = {
        "unit": leg_from(args.unit, args.unit_step),
        "e2e": leg_from(args.e2e, args.e2e_step),
        "smoke": leg_from(args.smoke, args.smoke_step),
    }
    declared = {name for name in args.declared.split(",") if name}
    result = night_result(args.status, legs, declared)
    cause = failure_cause(args.status, legs, declared, args.audit or "not-run")
    flaky = _count_lines(results / "unit-flaky.txt") + _count_lines(results / "e2e-flaky.txt")
    sha = args.sha if _SHA.match(args.sha) else "unknown"
    write_ready(results, {
        "run": args.run, "repo": args.repo, "sha": sha, "result": result,
        "unit": legs["unit"], "e2e": legs["e2e"], "smoke": legs["smoke"],
        "flaky": str(flaky), "audit": args.audit or "not-run", "cause": cause,
    })
    if result == "green" and sha != "unknown":
        record_green(Path(args.state), sha, args.run)
    print(f"NIGHT={result} cause={cause} unit={legs['unit']} e2e={legs['e2e']} smoke={legs['smoke']} flaky={flaky}")
    return 0 if result == "green" else 1


# ------------------------------------------------------------------ report
def read_ready(path: Path) -> dict[str, str] | None:
    """The fields of a READY file; None when it is missing or not key=value lines."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    if not lines or not all("=" in line for line in lines):
        return None
    return {k: clean_reason(v) for k, v in (line.split("=", 1) for line in lines)}


def adopter_outcome(repo: str, run: str, state_root: Path) -> dict[str, str]:
    """One adopter's row for the run: its READY fields, or unknown when it is missing or not this run's."""
    blank = {"repo": repo, "sha": "unknown", "unit": "-", "e2e": "-", "smoke": "-", "cause": "unknown"}
    if not _REPO_NAME.match(repo):
        return {**blank, "repo": clean_reason(repo), "reason": "not a repo name"}
    ready = read_ready(state_root / repo / run / "READY")
    if ready is None:
        return {**blank, "reason": "no READY, the job did not finish"}
    if ready.get("repo") != repo or ready.get("run") != run:
        return {**blank, "reason": "READY belongs to another repo or run"}
    row = {**blank, **{k: ready.get(k, "-") for k in ("sha", "unit", "e2e", "smoke")}, "reason": ""}
    cause = ready.get("cause", "")
    if cause not in CAUSES:
        return {**row, "cause": "unknown", "reason": "READY names no cause"}
    return {**row, "cause": cause}


def run_verdict(scaffold_result: str, select_result: str, outcomes: list[dict[str, str]]) -> tuple[str, str]:
    """(green|red|unknown, reason) for the whole run; an adopter's own red never fails it."""
    if scaffold_result != "success":
        return "red", f"the scaffold's own checks ended {clean_reason(scaffold_result) or 'without a result'}"
    if select_result != "success":
        return "red", f"the selection job ended {clean_reason(select_result) or 'without a result'}"
    if any(o["cause"] == "scaffold" for o in outcomes):
        return "red", "an adopter's setup failed before its gate"
    if any(o["cause"] == "unknown" for o in outcomes):
        return "unknown", "an adopter's result is not established"
    return "green", ""


def matrix_repos(text: str) -> list[str] | None:
    """The repo of each row of the select job's matrix JSON; None when it is not that shape."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    rows = data.get("include") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("repo"), str) for r in rows):
        return None
    return [r["repo"] for r in rows]


def _report_summary(outcomes: list[dict[str, str]], verdict: str, reason: str) -> str:
    lines = ["### Nightly result per adopter\n",
             "| Repo | Commit | Unit | WebKit e2e | iOS smoke | Cause |\n|---|---|---|---|---|---|\n"]
    for o in outcomes:
        cause = o["cause"] + (f": {o['reason']}" if o["reason"] else "")
        lines.append(f"| {o['repo']} | {o['sha'][:SHORT_SHA]} | {o['unit']} | {o['e2e']} | {o['smoke']} | {cause} |\n")
    if not outcomes:
        lines.append("\nNo adopter ran tonight.\n")
    lines.append(f"\nRun: **{verdict}**{': ' + reason if reason else ''}. An adopter's own red is reported "
                 "here and in its READY, not as a failed run.\n\n")
    return "".join(lines)


def cmd_report(args: argparse.Namespace) -> int:
    repos = matrix_repos(args.matrix) if args.select_result == "success" else []
    if repos is None:
        print("NIGHTLY=unknown reason=the matrix is unreadable")
        return 3
    state_root = Path(args.state_root).expanduser()
    outcomes = [adopter_outcome(repo, args.run, state_root) for repo in repos]
    verdict, reason = run_verdict(args.scaffold_result, args.select_result, outcomes)
    if args.summary_file:
        runtime_files.append_text(args.summary_file, _report_summary(outcomes, verdict, reason))
    counts = {c: sum(1 for o in outcomes if o["cause"] == c) for c in CAUSES}
    print(f"NIGHTLY={verdict} adopters={len(outcomes)} adopter_red={counts['adopter']} "
          f"scaffold={counts['scaffold']} unknown={counts['unknown']}" + (f" reason={reason}" if reason else ""))
    return {"green": 0, "red": 1}.get(verdict, 3)


# ------------------------------------------------------------------ cli
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="read the adopters' tables and emit tonight's matrix")
    b.add_argument("--adopters", required=True)
    b.add_argument("--url-base", required=True, help="e.g. https://github.com/<owner>/ (repo name and .git appended)")
    b.add_argument("--state-root", required=True, help="folder holding <repo>/state.json")
    b.add_argument("--full", choices=("true", "false"), default="false")
    b.add_argument("--today", default="", help="YYYY-MM-DD (UTC); default: today")
    b.add_argument("--github-output", default="")
    b.add_argument("--summary-file", default="")
    b.set_defaults(func=cmd_build)

    leg = sub.add_parser("leg", help="run one pytest leg and re-run its failures once")
    leg.add_argument("--name", required=True, choices=("unit", "e2e"))
    leg.add_argument("--python", required=True)
    leg.add_argument("--cwd", required=True)
    leg.add_argument("--args", required=True, help="pytest arguments, space separated")
    leg.add_argument("--retry-args", default="", help="extra arguments for the retry only")
    leg.add_argument("--marker", default="", help="pytest -m expression (e.g. the Windows-only exclusion)")
    leg.add_argument("--junit", required=True)
    leg.add_argument("--retry-junit", required=True)
    leg.add_argument("--flaky-out", required=True)
    leg.set_defaults(func=cmd_leg)

    r = sub.add_parser("ready", help="write READY and record a green night")
    r.add_argument("--results", required=True)
    r.add_argument("--state", required=True)
    r.add_argument("--run", required=True)
    r.add_argument("--repo", required=True)
    r.add_argument("--sha", default="")
    r.add_argument("--status", required=True)
    r.add_argument("--declared", default="", help="legs the adopter declares, comma separated")
    for name in ("unit", "e2e", "smoke"):
        r.add_argument(f"--{name}", default="", help=f"the {name} leg's own result, when it printed one")
        r.add_argument(f"--{name}-step", default="", help=f"the {name} step's outcome")
    r.add_argument("--audit", default="")
    r.set_defaults(func=cmd_ready)

    rp = sub.add_parser("report", help="summarize every adopter's READY and decide the run")
    rp.add_argument("--scaffold-result", required=True, help="the scaffold job's result (success, failure, ...)")
    rp.add_argument("--select-result", required=True, help="the select job's result (success, failure, ...)")
    rp.add_argument("--matrix", default="", help="the select job's matrix JSON")
    rp.add_argument("--state-root", required=True, help="folder holding <repo>/<run id>/READY")
    rp.add_argument("--run", required=True)
    rp.add_argument("--summary-file", default="")
    rp.set_defaults(func=cmd_report)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
