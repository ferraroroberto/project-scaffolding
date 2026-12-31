"""The post-merge check: judge the base branch after a package bump landed on it, and raise what broke.

    python scripts/ratchets/update_bot/post_merge.py --repo <repo> [--repo <repo> ...]
        [--days <n>] [--state-root <folder>] [--no-issue]

The update bot runs it over the same repos at the end of every run, so a scheduled bot needs nothing more. A bump
is read from git, not from the bot: the newest commit of the last `--days` days on the remote's base that raised a
pin, whoever merged it. Each one is checked in a detached worktree of the base's tip, never in the repo's checkout:

- **resolve**: `pip install --dry-run` of the requirements file under the repo's own interpreter, as a real install
  would do it: a new dependency that conflicts, or a Python or platform the release does not support;
- **imports**: every name the repo's tracked Python files import from the package, imported against the release and
  its dependencies, so a script that only runs later (a scheduled job) is judged now;
- **gate**: the repo's update gate with a full security scan, against every release the tip pins. The bot's own
  passing gate counts when the tip's tree is the one it judged.

A failed gate runs once more, then against the release before the bump, which says whether the bump broke it.
A red base gets one open issue labelled `ci-red-main` that names the bump, which the fleet's chief queues for a
lane; when the previous release passes, a pull request that reverts the bump is opened and left open. A release
that broke a repo is recorded, and the bot does not bump that repo to it again. The issue is closed when a later
check passes. The issue names checks, states and commits, never output: the repo may be public.

Prints one `POST-MERGE=<none|pass|red|unknown>` line per bump, and ends with one `RED=` or `UNCONFIRMED=` line
naming the bumps reported for the first time. Exit 0: nothing new. 1: a base newly red, or an alert that could
not be filed. 3: a check newly not established, never a pass. Stdlib-only.
"""

from __future__ import annotations

import argparse
import ast
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

if __package__:
    _sweep = importlib.import_module(".weekly_sweep", __package__)
else:
    _sweep = importlib.import_module("weekly_sweep")  # a script's own folder is first on sys.path
_bot = _sweep._bot
default_state_root = _sweep.default_state_root

RED_LABEL = "ci-red-main"  # the label fleet-config's chief drain queues ahead of its other work
DEFAULT_DAYS = 3  # a daily job sees a bump at least twice before it leaves the window
PASS, FAIL, UNKNOWN = "pass", "fail", "unknown"
#: pip's words for a requirement set that cannot be installed; any other pip failure (network) is unknown.
_UNSOLVABLE = re.compile(r"requires a different python|No matching distribution|ResolutionImpossible|"
                         r"conflicting dependencies|is not a supported wheel", re.IGNORECASE)
_PROBE = """\
import importlib, json, sys
release, extra, wanted = sys.argv[1], sys.argv[2], json.load(sys.stdin)
sys.path.insert(0, release)
sys.path.append(extra)
bad = []
for module, name in wanted:
    try:
        found = importlib.import_module(module)
        if name and not hasattr(found, name):
            importlib.import_module(module + "." + name)
    except BaseException as exc:
        bad.append([module, name, type(exc).__name__])
print("PROBE=" + json.dumps(bad))
"""


@dataclass(frozen=True)
class Bump:
    package: Any  # bump.Package
    old: str
    new: str
    commit: str

    @property
    def name(self) -> str:
        return f"{self.package.name} {self.new}"

    @property
    def title(self) -> str:
        return f"main is red after the bump to {self.name}"


@dataclass(frozen=True)
class Record:
    """What the ledger keeps of one package's last checked bump."""

    old: str
    new: str
    commit: str
    head: str  # the base commit judged
    state: str
    detail: str
    told: bool = False  # an open issue names it


@dataclass(frozen=True)
class Verdict:
    checks: dict[str, str]
    cause: str  # bump | not-bump | unknown | ""

    @property
    def state(self) -> str:
        states = self.checks.values()
        return FAIL if FAIL in states else UNKNOWN if UNKNOWN in states or not self.checks else PASS

    @property
    def detail(self) -> str:
        said = " ".join(f"{name}={state}" for name, state in self.checks.items())
        return f"{said} cause={self.cause}" if self.cause else said


@dataclass(frozen=True)
class Options:
    state_root: Path
    days: int = DEFAULT_DAYS
    file: bool = True


@dataclass(frozen=True)
class Row:
    repo: str
    bump: str  # `<package> <version>`, or the package alone
    state: str  # none | pass | red | unknown
    detail: str
    fresh: bool = False  # said for the first time, so it decides the exit


# ---- the ledger ------------------------------------------------------------------

def ledger_path(state_root: Path, root: Path) -> Path:
    return state_root / "fleet-ratchets" / "post-merge" / f"{root.name}.json"


def read_ledger(path: Path) -> dict[str, Any]:
    """The repo's ledger, empty when nothing was recorded yet. One that cannot be read raises OSError or ValueError:
    read as empty, it would drop a held release."""
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"the post-merge ledger {path.name} is not a table")
    return data


def _record(ledger: Mapping[str, Any], package: str) -> Record | None:
    row = ledger.get(package)
    try:
        return Record(**row) if isinstance(row, dict) else None
    except TypeError:
        return None


def write_ledger(path: Path, ledger: dict[str, Any]) -> None:
    # The path is the job's state root and a checkout's folder name, both named on the command line; no page reaches it.
    fresh = path.with_suffix(".tmp")
    # runtime-write-exempt: the fleet's runtime state folder, never a code folder
    path.parent.mkdir(parents=True, exist_ok=True)  # security-exempt: the state root is the operator's own argument
    # runtime-write-exempt: as above
    fresh.write_text(json.dumps(ledger, indent=1), encoding="utf-8")  # security-exempt: as above, the operator's folder
    # runtime-write-exempt: as above
    os.replace(fresh, path)  # security-exempt: as above, the operator's folder


def broken_releases(state_root: Path, root: Path, package: str) -> frozenset[str]:
    """The releases that broke this repo's base after they merged: the bot does not bump to them again."""
    broke = read_ledger(ledger_path(state_root, root)).get("broke")
    return frozenset(broke.get(package, ())) if isinstance(broke, dict) else frozenset()


# ---- finding the bump --------------------------------------------------------------

def _pin_at(root: Path, commit: str, cfg: Any) -> str | None:
    try:
        return str(_bot.pinned(_bot.run(["git", "show", f"{commit}:{cfg.requirements}"], root, step="read pin"), cfg.package))
    except _bot.StepTimeout:
        raise
    except (_bot.StepError, ValueError):
        return None  # the file or its pin line is not there at this commit


def latest_bump(root: Path, cfg: Any, head: str, days: int) -> Bump | None:
    """The newest commit in the window that moved the pin, when it raised it; a revert or a first pin is no bump."""
    log = _bot.run(["git", "log", "--first-parent", f"--since={days} days ago", "--format=%H", head, "--",
                    cfg.requirements], root, step="read pin history")
    for commit in log.split():
        new, old = _pin_at(root, commit, cfg), _pin_at(root, f"{commit}^", cfg)
        if new == old:
            continue
        if new is None or old is None or _bot.version(new) <= _bot.version(old):
            return None
        return Bump(cfg.package, old, new, commit)
    return None


# ---- the checks --------------------------------------------------------------------

def _call(cmd: list[str], cwd: Path, given: str = "") -> tuple[int | None, str]:
    """(exit, output) of a command; the exit is None when it did not start or did not answer in time."""
    env = {**os.environ, "PYTHONUTF8": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_NO_INPUT": "1"}
    env.pop("PYTHONPATH", None)
    try:
        done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              input=given, timeout=_bot.CALL_TIMEOUT_S, env=env, creationflags=_bot._NO_WINDOW, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, type(exc).__name__
    return done.returncode, done.stdout + done.stderr


def _say(check: str, output: str) -> None:
    for line in output.splitlines()[-_bot.GATE_TAIL_LINES:]:
        print(f"  {check}| {line}", flush=True)


def check_resolve(python: Path, tree: Path, requirements: str) -> str:
    code, output = _call([str(python), "-m", "pip", "install", "--dry-run", "-q", "-r", requirements], tree)
    if code == 0:
        return PASS
    _say("resolve", output)
    return FAIL if code is not None and _UNSOLVABLE.search(output) else UNKNOWN


def imported_names(tree: Path, module: str) -> list[tuple[str, str]]:
    """Each (module, name) the tracked Python files import from the package; the name is empty for `import x.y`."""
    listed = _bot.run(["git", "grep", "-z", "-l", "-F", module, "--", "*.py"], tree, step="find imports", ok=(0, 1))
    found: set[tuple[str, str]] = set()
    for name in filter(None, listed.split("\0")):
        try:
            nodes = list(ast.walk(ast.parse((tree / name).read_text(encoding="utf-8-sig"))))
        except (OSError, ValueError, SyntaxError):
            continue  # the repo's own gate judges a file that does not parse
        for node in nodes:
            if isinstance(node, ast.Import):
                found.update((a.name, "") for a in node.names if a.name.split(".")[0] == module)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").split(".")[0] == module:
                found.update((node.module or "", "" if a.name == "*" else a.name) for a in node.names)
    return sorted(found)


def failed_imports(python: Path, tree: Path, release: Path, extra: Path,
                   wanted: list[tuple[str, str]]) -> list[tuple[str, str]] | None:
    """The wanted imports that do not work against the release; None when the probe gave no answer."""
    code, output = _call([str(python), "-c", _PROBE, str(release), str(extra)], tree, json.dumps(wanted))
    said = next((line for line in reversed(output.splitlines()) if line.startswith("PROBE=")), None)
    if code != 0 or said is None:
        _say("imports", output)
        return None
    bad = json.loads(said.removeprefix("PROBE="))
    for module, name, kind in bad:
        print(f"  imports| {module} {name}: {kind}", flush=True)
    return [(module, name) for module, name, _kind in bad]


class Releases:
    """The releases one repo's checks need, each installed once into a scratch folder."""

    def __init__(self, work: Path) -> None:
        self.work = work

    def _source(self, cfg: Any, ver: str) -> Path:
        source = self.work / f"source-{cfg.package.slug}-{ver}"
        if not source.is_dir():
            _bot.fetch_release(cfg.source, ver, source, cfg.package)
        return source

    def overlay(self, pins: list[tuple[Any, str]]) -> Path:
        """A `site-packages` folder holding each (config, version), as the bot's gate reads one."""
        overlay = self.work / "-".join(f"{cfg.package.slug}{ver}" for cfg, ver in pins) / "site-packages"
        if not overlay.is_dir():
            for cfg, ver in pins:
                _bot.install_release(self._source(cfg, ver), overlay, cfg.package)
        return overlay

    def dependencies(self, python: Path, cfg: Any, ver: str) -> Path | None:
        """A folder holding the release with what it requires; None when pip could not fill it."""
        extra = self.work / f"requires-{cfg.package.slug}-{ver}"
        if not extra.is_dir():
            code, output = _call([str(python), "-m", "pip", "install", "-q", "--target", str(extra),
                                  str(self._source(cfg, ver) / cfg.package.folder)], self.work)
            if code != 0:
                _say("imports", output)
                return None
        return extra


def check_imports(python: Path, tree: Path, cfg: Any, bump: Bump, releases: Releases) -> str:
    """Only a name that worked with the release before the bump counts: a guarded optional import is no break."""
    wanted = imported_names(tree, bump.package.module)

    def failing(ver: str) -> list[tuple[str, str]] | None:
        extra = releases.dependencies(python, cfg, ver)
        return failed_imports(python, tree, releases.overlay([(cfg, ver)]), extra, wanted) if extra else None

    if not wanted:
        return PASS
    now = failing(bump.new)
    if not now:
        return UNKNOWN if now is None else PASS
    before = failing(bump.old)
    if before is None:
        return UNKNOWN
    return FAIL if set(now) - set(before) else PASS


def check_gate(root: Path, tree: Path, cfg: Any, bump: Bump, pins: list[tuple[Any, str]],
               releases: Releases) -> tuple[str, str]:
    """(state, cause) of the gate on the tip; the cause is asked of the release before the bump."""
    if not cfg.enabled and not cfg.package.default_gate:
        print(f"  gate| no [{cfg.package.table}] gate is configured", flush=True)
        return UNKNOWN, ""
    state, _why = _bot.run_gate(cfg, root, tree, releases.overlay(pins))
    if state == FAIL:
        state, _why = _bot.run_gate(cfg, root, tree, releases.overlay(pins))  # one flaky test is not a red base
    if state != FAIL:
        return state, ""
    requirements = tree / cfg.requirements
    text = requirements.read_text(encoding="utf-8")
    before = [(c, bump.old if c.package is bump.package else ver) for c, ver in pins]
    moved = _bot.repin(text, bump.new, bump.old, bump.package)
    try:
        requirements.write_text(moved, encoding="utf-8", newline="\n")  # runtime-write-exempt: the pin, in the temp worktree
        previous, _why = _bot.run_gate(cfg, root, tree, releases.overlay(before))
    except _bot.StepError as exc:
        print(f"  gate| the release before the bump could not be tried: {exc}", flush=True)
        previous = UNKNOWN
    finally:
        requirements.write_text(text, encoding="utf-8", newline="\n")  # runtime-write-exempt: as above
    return FAIL, {PASS: "bump", FAIL: "not-bump"}.get(previous, UNKNOWN)


def judge(root: Path, tree: Path, cfg: Any, bump: Bump, pins: list[tuple[Any, str]], releases: Releases,
          gated: bool) -> Verdict:
    """Every check of one bump; one that cannot be done is unknown and the next still runs."""
    python = _bot.venv_python(root)
    if not python.is_file():
        print("  post-merge| the repo has no .venv to check in", flush=True)
        return Verdict({"gate": UNKNOWN}, "")
    checks, cause = {"resolve": check_resolve(python, tree, cfg.requirements)}, ""
    try:
        checks["imports"] = check_imports(python, tree, cfg, bump, releases)
    except _bot.StepError as exc:
        print(f"  imports| {exc}", flush=True)
        checks["imports"] = UNKNOWN
    try:
        checks["gate"], cause = (PASS, "") if gated else check_gate(root, tree, cfg, bump, pins, releases)
    except _bot.StepError as exc:
        print(f"  gate| {exc}", flush=True)
        checks["gate"] = UNKNOWN
    if checks["imports"] == FAIL:
        cause = "bump"
    elif checks["resolve"] == FAIL and not cause:
        cause = UNKNOWN
    return Verdict(checks, cause)


# ---- acting on a red base ------------------------------------------------------------

def open_revert(root: Path, cfg: Any, bump: Bump, head: str, work: Path) -> str:
    """Open the pull request that reverts the bump, never merged here; what to say about it."""
    branch = f"{bump.package.slug}-bump-revert/v{bump.new}"
    subject = _bot.run(["git", "log", "-1", "--format=%s", bump.commit], root, step="read bump commit")
    if not subject.startswith(f"chore: bump {bump.package.name} to {bump.new}"):
        return "none opened: the pin moved together with other changes"
    if cfg.forge == "none":
        return "none opened: the repo has no forge"
    if _bot.run(["git", "ls-remote", "--heads", cfg.remote, branch], root, step="look for revert branch").strip():
        return f"`{branch}` is already on the remote"
    tree = work / "revert"
    _bot.run(["git", "worktree", "add", "-q", "-b", branch, str(tree), head], root, step="add revert worktree")
    try:
        title = f"revert: {bump.package.name} back to {bump.old}"
        _bot.run(["git", "revert", "--no-commit", bump.commit], tree, step="revert the bump")
        _bot.run(["git", "commit", "-q", "-m", title, "-m",
                  f"{cfg.base} is red with {bump.new}, and the bump is the cause."], tree, step="commit revert")
        _bot.run(["git", "push", "-q", cfg.remote, f"{branch}:{branch}"], tree, step="push revert branch")
        body = (f"Reverts the bump of `{bump.package.name}` from {bump.old} to {bump.new} ({bump.commit[:10]}).\n\n"
                f"After the merge, `{cfg.base}` fails its checks with {bump.new}. Merge this, or fix the repo for "
                f"{bump.new} and close it. The update bot does not bump this repo to that release again.\n\n"
                "Opened by the post-merge check.")
        return str(_bot.forge_open(cfg, root, branch, title, body))
    finally:
        for cleanup in (["git", "worktree", "remove", "--force", str(tree)], ["git", "branch", "-D", branch]):
            try:
                _bot.run(cleanup, root, step="clean up")
            except _bot.StepError as exc:
                print(f"  cleanup| {exc}", flush=True)


def issue_body(cfg: Any, bump: Bump, verdict: Verdict, head: str, revert: str) -> str:
    rows = "\n".join(f"| {name} | {state} |" for name, state in verdict.checks.items())
    cause = {"bump": f"the bump: the failing check passes with {bump.old}.",
             "not-bump": f"probably not the bump: the gate also fails with {bump.old}."}.get(verdict.cause, "not established.")
    link = _bot.changelog_link(cfg.source, bump.new, _bot.bump_kind(bump.old, bump.new), bump.package)
    return (f"`{cfg.base}` at `{head[:10]}` fails its checks after `{bump.package.name}` moved from {bump.old} to "
            f"{bump.new} in {bump.commit}.\n\n| check | state |\n|---|---|\n{rows}\n\n**Cause:** {cause}\n\n"
            f"**Revert:** {revert}\n\n**The release:** {link}\n\nNo workflow run stands behind this issue: the check ran "
            "in the update bot's job, and its output is in that job's log. To reproduce, install the requirements file "
            f"into the repo's `.venv` and run its `[{bump.package.table}]` gate with `FLEET_SECURITY_SCAN=full`. The next "
            f"bot run after a fix checks `{cfg.base}` again and closes this issue when it passes.\n")


def alert(root: Path, cfg: Any, bump: Bump, verdict: Verdict, head: str, work: Path) -> tuple[str, bool]:
    """(what to say, filed) after the revert request and the issue."""
    revert = "none opened: the bump was not shown to be the cause"
    if verdict.cause == "bump":
        try:
            revert = open_revert(root, cfg, bump, head, work)
        except _bot.StepError as exc:
            print(f"  revert| {exc}", flush=True)
            revert = "none opened: the step failed, see the job's log"
    try:
        where = _sweep.file_issue(root, cfg.remote, issue_body(cfg, bump, verdict, head, revert), bump.title, label=RED_LABEL)
    except (ValueError, KeyError, TypeError, _bot.StepError) as exc:
        return f"issue=NOT FILED ({exc}) revert={revert}", False
    return f"issue={where} revert={revert}", True


def close_issue(root: Path, cfg: Any, title: str, note: str) -> str:
    """Close the open issue of that title; what to say about it."""
    _host, slug = _bot.remote_slug(_bot.run(["git", "remote", "get-url", cfg.remote], root, step="read remote").strip())
    found = json.loads(_bot.run(["gh", "issue", "list", "--repo", slug, "--state", "open", "--label", RED_LABEL,
                                 "--limit", "200", "--json", "number,title"], root, step="gh issue list"))
    numbers = [str(row["number"]) for row in found if row["title"] == title]
    for number in numbers:
        _bot.run(["gh", "issue", "close", number, "--repo", slug, "--comment", note], root, step="gh issue close")
    return f"closed #{', #'.join(numbers)}" if numbers else "no open issue to close"


def settle(root: Path, cfg: Any, was: Record | None, now: Record | None, pin: str | None) -> tuple[str, bool]:
    """(what to say, closed) for the issue of an earlier red that is over: the base passes, or its pin moved on."""
    if was is None or not was.told:
        return "", False
    green = next((r for r in (now, was) if r and r.state == PASS), None)
    if green is None and pin == was.new:
        return "", False
    note = (f"The checks pass at {green.head[:10]} with {cfg.package.name} {green.new}." if green else
            f"`{cfg.base}` pins {cfg.package.name} {pin or 'nothing'} now, not {was.new}.")
    try:
        return f" issue={close_issue(root, cfg, Bump(cfg.package, was.old, was.new, was.commit).title, note)}", True
    except (ValueError, KeyError, TypeError, _bot.StepError) as exc:
        return f" issue=not closed ({exc})", False


# ---- one repo ------------------------------------------------------------------------

def _check(root: Path, cfg: Any, bump: Bump, head: str, pins: list[tuple[Any, str]], gated: bool, was: Record | None,
           options: Options, broke: dict[str, list[str]]) -> tuple[Row, Record]:
    """Judge one bump in a scratch worktree and act on the answer."""
    print(f"  post-merge| {root.name}: checking {bump.name} on {head[:10]}", flush=True)
    work = Path(tempfile.mkdtemp(prefix="post-merge-"))
    tree = work / root.name
    try:
        _bot.run(["git", "worktree", "add", "-q", "--detach", str(tree), head], root, step="add worktree")
        try:
            verdict = judge(root, tree, cfg, bump, pins, Releases(work), gated)
        finally:
            _bot.run(["git", "worktree", "remove", "--force", str(tree)], root, step="clean up", ok=(0, 128))
        now = Record(bump.old, bump.new, bump.commit, head, verdict.state, verdict.detail)
        known = was if was and was.commit == bump.commit else None
        same = known is not None and (known.state, known.detail) == (now.state, now.detail)
        if now.state != FAIL:
            row = Row(root.name, bump.name, now.state, now.detail, now.state == UNKNOWN and not same)
            return row, replace(now, told=known is not None and known.told)
        if verdict.cause == "bump" and bump.new not in broke.setdefault(bump.package.name, []):
            broke[bump.package.name].append(bump.new)
        if same and known and known.told:
            return Row(root.name, bump.name, "red", f"{now.detail} issue=already filed"), replace(now, told=True)
        said, filed = alert(root, cfg, bump, verdict, head, work) if options.file else ("issue=none (--no-issue)", False)
        return Row(root.name, bump.name, "red", f"{now.detail} {said}", True), replace(now, told=filed)
    finally:
        _bot.remove_tree(work)


def _unchanged(root: Path, cfg: Any, was: Record | None, pin: str | None) -> Row:
    """The row of a package with nothing new to check: an earlier red or unknown is still said, never a pass."""
    if was and was.state != PASS and was.new == pin:
        return Row(root.name, f"{cfg.package.name} {pin}", "red" if was.state == FAIL else UNKNOWN,
                   f"unchanged since the last check: {was.detail}")
    return Row(root.name, cfg.package.name, "none", "no unchecked bump")


def check_repo(root: Path, options: Options, gated: Mapping[str, str], source: str | None = None) -> list[Row]:
    """Every pinned package of one repo. `gated` maps a tree the bot's gate passed on to the package it judged."""
    path = ledger_path(options.state_root, root)
    ledger, rows = read_ledger(path), []
    broke = ledger.setdefault("broke", {})
    heads: dict[tuple[str, str], str] = {}
    configs = [_bot.load_config(root, source, package) for package in _bot.PACKAGES]
    for cfg in configs:
        if (cfg.remote, cfg.base) not in heads:
            _bot.run(["git", "fetch", "-q", cfg.remote, cfg.base], root, step="fetch base branch")
            heads[cfg.remote, cfg.base] = _bot.run(["git", "rev-parse", "FETCH_HEAD"], root, step="read base").strip()
    pins = [(cfg, pin) for cfg in configs if (pin := _pin_at(root, heads[cfg.remote, cfg.base], cfg))]
    for cfg in configs:
        name, head = cfg.package.name, heads[cfg.remote, cfg.base]
        pin = next((ver for c, ver in pins if c is cfg), None)
        was, now = _record(ledger, name), None
        if pin is None and was is None:
            continue
        bump = latest_bump(root, cfg, head, options.days) if pin else None
        done = was is not None and bump is not None and was.commit == bump.commit and (
            was.state == PASS or was.state == FAIL and was.told and was.head == head)
        if bump is None or done:
            row = _unchanged(root, cfg, was, pin)
        else:
            tree = _bot.run(["git", "rev-parse", f"{head}^{{tree}}"], root, step="read tree").strip()
            row, now = _check(root, cfg, bump, head, pins, gated.get(tree) == name, was, options, broke)
        if options.file:
            said, closed = settle(root, cfg, was, now, pin)
            row = replace(row, detail=row.detail + said)
            kept = now or was
            if kept:
                ledger[name] = asdict(replace(kept, told=False) if closed and kept.state != FAIL else kept)
                write_ledger(path, ledger)
        rows.append(row)
    return rows


def run_all(roots: list[Path], options: Options, gated: Mapping[Path, Mapping[str, str]] | None = None,
            source: str | None = None) -> int:
    """Check every repo, print each row and the closing line, and return the exit."""
    rows: list[Row] = []
    for root in roots:
        try:
            found = check_repo(root, options, (gated or {}).get(root, {}), source)
        except Exception as exc:  # noqa: BLE001 -- one repo must never stop the run
            found = [Row(root.name, "every package", UNKNOWN, f"{type(exc).__name__}: {exc}", True)]
        for row in found:
            print(f"POST-MERGE={row.state} repo={row.repo} bump={row.bump} {row.detail}", flush=True)
        rows += found
    red = [f"{r.repo} {r.bump} ({r.detail})" for r in rows if r.fresh and r.state == "red"]
    unknown = [f"{r.repo} {r.bump} ({r.detail})" for r in rows if r.fresh and r.state == UNKNOWN]
    if unknown:
        print(f"UNCONFIRMED={len(unknown)} merged bump(s) could not be checked: {'; '.join(unknown)}", flush=True)
    if red:
        print(f"RED={len(red)} base branch(es) red after a merged bump: {'; '.join(red)}", flush=True)
    return 1 if red else 3 if unknown else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repo", action="append", type=Path, required=True, help="a repo to check (repeatable)")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help=f"how old a bump may be; default {DEFAULT_DAYS}")
    parser.add_argument("--state-root", type=Path, help="where the ledgers live; default the fleet's runtime state")
    parser.add_argument("--source", help="where releases are tagged (a URL or a local repo)")
    parser.add_argument("--no-issue", action="store_true", help="report only: files, closes, reverts and records nothing")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]  # TextIOWrapper
    options = Options(args.state_root or default_state_root(), args.days, not args.no_issue)
    return run_all([r.resolve() for r in args.repo], options, source=args.source)


if __name__ == "__main__":
    sys.exit(main())
