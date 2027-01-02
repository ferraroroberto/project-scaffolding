"""The shared-package release step (`--package ratchets`, the default, or `helpers`): run every adopter's gate against a candidate before it is tagged.

What breaks a consuming repo is a stricter rule, a new required file, a moved path or a changed output,
and only that repo's own checks reveal it; so before `ratchets-v<version>` is tagged, every repo under the
fleet root whose remote base pins the package, or has its update table switched on, runs its gate against the candidate.
There is no hand-kept list: the pins are the list. For each adopter it:

1. reads the adopter's `[ratchets_update]` table (its gate and timeout; a repo with no table runs the
   default `{python} -m fleet_ratchets.run_ratchets`), exactly as the update bot will on the bump;
2. fetches the adopter's remote base and adds a detached worktree of it in a temporary folder, so the
   adopter's own checkout, branch and running services are never touched;
3. runs the gate there with the repo's own `.venv`, the candidate package installed into a temporary
   folder first on `PYTHONPATH`. Exit 0 is pass, 3 or a timeout is unknown, anything else is fail; an
   adopter that is unreadable, unreachable or has no `.venv` is unknown;
4. when that failed, runs the same gate in a second worktree against the release the repo pins today. If that
   fails too the repo is a `pre-existing red`: reported, and not held against the candidate. If it passes, the
   gate runs against the candidate once more, and only a second failure counts: one flaky test among all the
   adopters would otherwise hold every release. A pass on the second run says so in the record.

`--jobs` gates run at once, each queued for one of the machine's gate slots through fleet-config's
`gate_evidence.py` where it is installed. They stay on this machine: a gate host runs a repo's committed gate
with its pinned packages, so its pass would say nothing about the candidate.

The label comes from the results alone: any failure makes the release a major, which waits for the
owner; any unknown result holds the release for the owner too, never a pass; when every other gate passes the
label is the kind the changelog states (`## <version> (<kind>)`, else `## Unreleased (<kind>)`), and a
major still waits for the owner. The release record (a Markdown file, also the tag's message) is public text:
counts of the adopter results, never a repo's name, and, for a clean candidate, the commit and the SHA-256 of
each built file, which is what a bump on any host checks a wheel against. The per-repo result and time name
private repos, so they stay on this machine: printed, and written beside the record as `<record>.adopters.md`.
`--tag` creates the annotated tag only when the release is ready and the candidate tree is clean.

`--publish` hands a tagged release to its channels (`release_publish.py`): alone it gates nothing and publishes the
tag that exists; with `--tag` it runs only once the tag was made.

Prints one `RELEASE=<ready|hold> label=<kind|unknown>` line, and one `PUBLISH=` line per channel. Exit: 0 every gate
passed; 1 a gate failed or a step did; 2 bad configuration; 3 a result could not be established.

Run from a project-scaffolding checkout: `python scripts/tools/ratchets_release.py [--candidate <checkout>]
[--fleet-root <folder>] [--exclude <repo>] [--jobs <n>] [--record <file>] [--tag] [--publish]`. Reference: docs/ratchets/general/ratchets-package.md
("Release step").
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

SCAFFOLD_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCAFFOLD_ROOT))  # a script's own dir is sys.path[0], not the repo root

from scripts.ratchets.update_bot import bump as bot  # noqa: E402 -- needs the sys.path line above
from scripts.ratchets.update_bot import release_files  # noqa: E402 -- needs the sys.path line above
from scripts.tools import release_publish  # noqa: E402 -- needs the sys.path line above
from src.fleet_root import FleetRootError, fleet_root  # noqa: E402 -- needs the sys.path line above
from src.no_window import NO_WINDOW  # noqa: E402 -- needs the sys.path line above

PRE_EXISTING = "pre-existing red"
EXCLUDED = "not run: excluded by the operator"
#: Keeps the gate slots full without a queue so long that a waiting gate gives up on its slot.
DEFAULT_JOBS = 4
#: fleet-config's runner: it queues a gate for a slot and ends one that passes its ceiling with exit 124.
SLOT_RUNNER = Path.home() / ".claude" / "skills" / "_lib" / "gate_evidence.py"
TIMED_OUT_EXIT = 124
NOT_STARTED_EXIT = 127
#: On top of the gate's own ceiling: the runner's longest wait for a slot (45 minutes) and its bookkeeping.
SLOT_WAIT_S = 3600
_UNRELEASED = re.compile(r"^## Unreleased \((major|minor|patch)\)\s*$", re.MULTILINE)
_PROJECT_VERSION = re.compile(r'^version\s*=\s*"(\d+\.\d+\.\d+)"', re.MULTILINE)
# The per-repo table's detail column carries only these shapes: never a local path.
_PUBLIC_DETAIL = re.compile(r"^(exit -?\d+|the gate passed its \d+ s timeout|the repo has no \.venv to run the gate in)$")
_PRINT_LOCK = threading.Lock()


def _say(*lines: str) -> None:
    """Print whole lines: gates finish on several threads, and a bare print can interleave."""
    with _PRINT_LOCK:
        print("\n".join(lines), flush=True)


@dataclass(frozen=True)
class Result:
    repo: str
    state: str  # pass | fail | pre-existing red | unknown
    seconds: float
    detail: str


@dataclass(frozen=True)
class Verdict:
    label: str  # patch | minor | major | unknown
    ready: bool
    reason: str
    exit: int


def is_adopter(repo: Path, package: bot.Package) -> bool:
    """Does the remote base pin the package, or have its update table switched on? The checkout's branch is not asked.

    A base or a config nobody can read counts. A repo with no remote has only its checkout to answer.
    """
    try:
        if not bot.run(["git", "remote"], repo, step="list remotes").strip():
            return _checkout_adopts(repo, package)
        cfg, head = bot.load_config(repo, None, package)
        if cfg.enabled:
            return True
        names = bot.run(["git", "ls-tree", "--name-only", head], repo, step="list base files").splitlines()
        return any(bot.is_pinned(bot.run(["git", "show", f"{head}:{name}"], repo, step="read pin lines"), package)
                   for name in names if fnmatch(name, "requirements*.txt"))
    except (ValueError, OSError, bot.StepError):
        return True  # the check reports it unknown; leaving it out would read as "nothing to break here"


def _checkout_adopts(repo: Path, package: bot.Package) -> bool:
    if bot.parse_config(bot.checkout_tables(repo), None, package).enabled:
        return True
    return any(bot.is_pinned(f.read_text(encoding="utf-8", errors="replace"), package)
               for f in repo.glob("requirements*.txt"))


def find_adopters(root: Path, package: bot.Package) -> list[str]:
    """Every adopter checkout under the fleet root, linked worktrees left out; ValueError when there is none."""
    found = [p.name for p in sorted(root.iterdir()) if (p / ".git").is_dir() and is_adopter(p, package)]
    if not found:
        raise ValueError(f"no repo under the fleet root pins {package.name}")
    return found


def candidate_version(root: Path, package: bot.Package = bot.RATCHETS) -> str:
    """The version the candidate's `pyproject.toml` declares; ValueError when there is none."""
    m = _PROJECT_VERSION.search((root / package.folder / "pyproject.toml").read_text(encoding="utf-8"))
    if not m:
        raise ValueError("pyproject.toml declares no X.Y.Z version")
    return m[1]


def stated_kind(changelog: str, ver: str) -> tuple[str, str] | None:
    """(kind, heading) the changelog states for `ver`: its own entry, else the Unreleased one; None when neither."""
    entry = bot.changelog_entry(changelog, ver)
    if entry:
        return entry[0], f"## {ver} ({entry[0]})"
    m = _UNRELEASED.search(changelog)
    return (m[1], m[0].strip()) if m else None


def decide(results: list[Result], stated: str | None) -> Verdict:
    """The label and whether the tag may be made, from the gate results alone and the changelog's kind.

    The reason goes into the tag message, so it counts repos and names none.
    """
    failed = [r.repo for r in results if r.state == "fail"]
    red = [r.repo for r in results if r.state == PRE_EXISTING]
    unknown = [r.repo for r in results if r.state not in ("pass", "fail", PRE_EXISTING)]
    aside = f"; {len(red)} already red on their own base, not counted" if red else ""
    if failed:
        return Verdict("major", False, f"{len(failed)} adopter gate(s) failed: a release "
                       f"that breaks an adopter is a major and waits for the owner{aside}", 1)
    if unknown:
        return Verdict("unknown", False, f"{len(unknown)} adopter result(s) could not be established"
                       f": the release waits for the owner{aside}", 3)
    if not any(r.state == "pass" for r in results):
        return Verdict("unknown", False, f"no adopter gate passed, so nothing vouches for the candidate{aside}", 3)
    if stated is None:
        return Verdict("unknown", False, "no adopter gate broke, but the changelog states no kind for this "
                       f"version: the release waits for its entry{aside}", 3)
    if stated == "major":
        return Verdict("major", False, "no adopter gate broke; the changelog states a major, which waits "
                       f"for the owner{aside}", 0)
    return Verdict(stated, True, f"no adopter gate broke; the changelog states a {stated}{aside}", 0)


def run_slotted_gate(cfg: bot.Config, path: Path, tree: Path, overlay: Path) -> tuple[str, str]:
    """`bot.run_gate`'s answer, with the gate queued for one of the machine's gate slots first."""
    call = bot.gate_call(cfg, path, overlay)
    if call is None or not SLOT_RUNNER.is_file():
        return bot.run_gate(cfg, path, tree, overlay)
    cmd = [sys.executable, str(SLOT_RUNNER), "run", "--label", "release", "--repo", str(tree),
           "--timeout-s", str(cfg.gate_timeout), "--", *call[0]]
    timed_out = "unknown", f"the gate passed its {cfg.gate_timeout} s timeout"
    try:
        res = subprocess.run(cmd, cwd=tree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                             errors="replace", timeout=cfg.gate_timeout + SLOT_WAIT_S, env=call[1],
                             stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, check=False)
    except subprocess.TimeoutExpired:
        return timed_out
    except OSError as exc:
        return "unknown", f"the gate could not start: {exc}"
    if res.returncode != 0:
        _say(*(f"  {path.name}| {line}" for line in res.stdout.splitlines()[-bot.GATE_TAIL_LINES:]))
    if res.returncode == TIMED_OUT_EXIT:
        return timed_out
    state = {0: "pass", 3: "unknown", NOT_STARTED_EXIT: "unknown"}.get(res.returncode, "fail")
    return state, f"exit {res.returncode}"


class PinnedReleases:
    """Installs of the releases adopters pin today, each fetched once however many repos pin it."""

    def __init__(self, work: Path, package: bot.Package) -> None:
        self._work, self._package, self._lock = work, package, threading.Lock()
        self._done: dict[str, Path] = {}

    def overlay(self, cfg: bot.Config, tree: Path) -> Path:
        """The install of the version `tree` pins; StepError or ValueError when it cannot be had."""
        ver = bot.pinned((tree / cfg.requirements).read_text(encoding="utf-8"), self._package)
        with self._lock:
            if ver not in self._done:
                base = Path(tempfile.mkdtemp(prefix=f"pinned-{ver}-", dir=self._work))
                bot.fetch_release(bot.with_source(cfg, tree).source, ver, base / "source", self._package)
                bot.install_release(base / "source", base / "site-packages", self._package)
                self._done[ver] = base / "site-packages"
            return self._done[ver]


def gate_on(cfg: bot.Config, path: Path, head: str, tree: Path, overlay: Path | PinnedReleases) -> tuple[str, str]:
    """(state, detail) of the repo's gate in a new detached worktree of `head`, removed again afterwards."""
    try:
        bot.run(["git", "worktree", "add", "-q", "--detach", str(tree), head], path, step="add worktree")
    except bot.StepError:
        return "unknown", "unreachable: add worktree did not complete"
    try:
        folder = overlay.overlay(cfg, tree) if isinstance(overlay, PinnedReleases) else overlay
        state, detail = run_slotted_gate(cfg, path, tree, folder)
        return state, detail if _PUBLIC_DETAIL.match(detail) else "the gate could not start"
    except (bot.StepError, ValueError, OSError):
        return "unknown", "the release it pins did not install"
    finally:
        try:
            bot.run(["git", "worktree", "remove", "--force", str(tree)], path, step="remove worktree")
        except bot.StepError as exc:
            _say(f"  cleanup| {exc}")


def check_adopter(repo: str, path: Path, overlay: Path, pins: PinnedReleases, work: Path,
                  package: bot.Package = bot.RATCHETS) -> Result:
    """Gate one adopter's remote base against the candidate and, when that fails, against the release it pins."""
    start = time.monotonic()

    def done(state: str, detail: str) -> Result:
        _say(f"  {repo}: {state} ({detail})")
        return Result(repo, state, time.monotonic() - start, detail)

    try:
        cfg, head = bot.load_config(path, None, package)
    except (ValueError, OSError) as exc:  # a TOML or an encoding error is a ValueError
        return done("unknown", f"its [{package.table}] table is unusable: {type(exc).__name__}")
    except bot.StepError:
        return done("unknown", "unreachable: the base branch could not be read")
    if package is not bot.RATCHETS and not cfg.enabled:
        return done("unknown", f"it has no enabled [{package.table}] table, so no gate exercises the candidate")
    _say(f"  {repo}: gate on {cfg.base}@{head[:12]}")
    state, detail = gate_on(cfg, path, head, work / repo, overlay)
    if state != "fail":
        return done(state, detail)
    before, why = gate_on(cfg, path, head, work / f"{repo}-pinned", pins)
    if before == "fail":
        return done(PRE_EXISTING, f"{detail}; also fails on the release it pins ({why})")
    if before == "pass":
        again, second = gate_on(cfg, path, head, work / f"{repo}-again", overlay)
        if again == "pass":  # a break fails both times; one test that trips on a busy machine does not
            return done("pass", f"{second} on a second run; flaky: the first was {detail}")
        return done("fail", f"{detail}, then {second}; passes on the release it pins")
    return done("fail", f"{detail}; the release it pins could not be checked ({why})")


def duration(seconds: float) -> str:
    whole = round(seconds)
    return f"{whole // 60}m {whole % 60:02d}s" if whole >= 60 else f"{whole}s"


def record_text(ver: str, commit: str, clean: bool, stated: tuple[str, str] | None, results: list[Result],
                verdict: Verdict, package: bot.Package = bot.RATCHETS) -> str:
    """The release record: candidate, changelog kind, adopter counts and verdict. Public text: no paths, no repos."""
    said = f"{stated[0]} (`{stated[1]}`)" if stated else "no kind (no entry for this version and no Unreleased entry)"
    tree = "clean" if clean else "with uncommitted changes, so it cannot be tagged"
    tag = "may be created" if verdict.ready else "held for the owner"
    skipped = sum(r.detail == EXCLUDED for r in results)
    states = Counter(r.state for r in results if r.detail != EXCLUDED)
    return (f"# {package.name} {ver} release record\n\n"
            f"- Candidate: commit {commit[:12]}, tree {tree}\n"
            f"- Changelog states: {said}\n"
            f"- Adopters gated: {states.total()} (passed {states['pass']}, failed {states['fail']}, "
            f"already red {states[PRE_EXISTING]}, unconfirmed {states['unknown']}); skipped: {skipped}\n"
            f"- Label: **{verdict.label}**\n"
            f"- Tag `{package.tag_prefix}{ver}`: {tag}: {verdict.reason}\n")


def adopters_table(results: list[Result]) -> str:
    """One row per adopter. It names private repos, so it is for this machine only and never for the tag."""
    rows = "\n".join(f"| {r.repo} | {r.state} | {duration(r.seconds)} | {r.detail} |" for r in results)
    return f"| Repo | Gate | Time | Detail |\n|---|---|---|---|\n{rows}\n"


def run_adopters(candidate: Path, adopters: list[str], root: Path, excluded: set[str],
                 package: bot.Package = bot.RATCHETS, jobs: int = DEFAULT_JOBS) -> list[Result]:
    """Install the candidate once, then gate every adopter against it, `jobs` at a time; results in list order."""
    work = Path(tempfile.mkdtemp(prefix=f"{package.slug}-release-"))
    try:
        overlay = work / "overlay" / "site-packages"
        try:
            bot.install_release(candidate, overlay, package)
        except bot.StepError:
            return [Result(a, "unknown", 0.0, "the candidate did not install") for a in adopters]
        pins = PinnedReleases(work, package)

        def check(repo: str) -> Result:
            if repo in excluded:
                return Result(repo, "unknown", 0.0, EXCLUDED)
            try:
                return check_adopter(repo, root / repo, overlay, pins, work, package)
            except Exception as exc:  # noqa: BLE001 -- one repo must never lose the results of the others
                return Result(repo, "unknown", 0.0, f"the check stopped: {type(exc).__name__}")

        with ThreadPoolExecutor(max_workers=jobs) as pool:
            return list(pool.map(check, adopters))
    finally:
        bot.remove_tree(work)


def built_lines(candidate: Path, commit: str, package: bot.Package) -> str:
    """The record's closing lines: the commit and the digests of the files built from it."""
    work = Path(tempfile.mkdtemp(prefix=f"{package.slug}-files-"))
    try:
        bot.checkout(str(candidate), "HEAD", work / "source")
        files = release_files.build(work / "source", package.folder, work / "dist", sdist=package.sdist)
        return release_files.record_lines(files, commit)
    finally:
        bot.remove_tree(work)


def tag(candidate: Path, ver: str, record: Path, package: bot.Package = bot.RATCHETS) -> None:
    """The annotated release tag, its message the record; local until `--publish` pushes it."""
    bot.run(["git", "tag", "-a", f"{package.tag_prefix}{ver}", "-F", str(record)], candidate, step="create tag")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--package", choices=[p.slug for p in bot.PACKAGES], default="ratchets",
                    help="which package to release (default: ratchets)")
    ap.add_argument("--candidate", type=Path, default=SCAFFOLD_ROOT,
                    help="the project-scaffolding checkout to release (default: this one)")
    ap.add_argument("--fleet-root", type=Path, help="the folder holding the adopter checkouts (default: the fleet root)")
    ap.add_argument("--exclude", action="append", default=[], metavar="REPO",
                    help="an adopter not to run (repeatable); it is reported unknown, never a pass")
    ap.add_argument("--jobs", type=int, default=DEFAULT_JOBS, help=f"gates in flight at once (default: {DEFAULT_JOBS})")
    ap.add_argument("--record", type=Path, help="where to write the release record (default: a temporary file)")
    ap.add_argument("--tag", action="store_true", help="create the annotated release tag when the release is ready")
    ap.add_argument("--publish", action="store_true", help="push the tag and upload the release files to every channel")
    ap.add_argument("--remote", action="append", metavar="NAME",
                    help="a git remote to publish to (repeatable); default: `[release] remotes` in .fleet.toml, else origin")
    ap.add_argument("--folder", action="append", type=Path, default=[], help="a wheelhouse folder to publish to (repeatable)")
    ap.add_argument("--dry-run", action="store_true", help="with --publish: build and verify the files, write to no channel")
    args = ap.parse_args(argv)
    # An adopter's release worktree touches no file, so a run scoped to the change would read nothing of the candidate's rules.
    os.environ["FLEET_SECURITY_SCAN"] = "full"
    candidate = args.candidate.resolve()
    package = next(p for p in bot.PACKAGES if p.slug == args.package)
    try:
        if args.jobs < 1:
            raise ValueError("--jobs must be at least 1")
        ver = candidate_version(candidate, package)
        remotes = args.remote or release_publish.configured_remotes(candidate)

        def publish() -> int:
            return release_publish.publish(candidate, package, ver, remotes, args.folder, dry_run=args.dry_run)

        if args.publish and not args.tag:
            return publish()
        root = (args.fleet_root or fleet_root()).resolve()
        adopters = find_adopters(root, package)
        log = candidate / package.changelog
        stated = stated_kind(log.read_text(encoding="utf-8"), ver) if log.is_file() else None
        commit = bot.run(["git", "rev-parse", "HEAD"], candidate, step="read candidate").strip()
        clean = not bot.run(["git", "status", "--porcelain"], candidate, step="read candidate status").strip()
    except (ValueError, OSError, tomllib.TOMLDecodeError, FleetRootError, bot.StepError) as exc:
        print(f"RELEASE=error {exc}", flush=True)
        return 2
    unknown_names = sorted(set(args.exclude) - set(adopters))
    if unknown_names:
        print(f"RELEASE=error --exclude names a repo that is no adopter: {', '.join(unknown_names)}", flush=True)
        return 2

    print(f"ADOPTERS={len(adopters)} {', '.join(adopters)}", flush=True)
    results = run_adopters(candidate, adopters, root, set(args.exclude), package, args.jobs)
    verdict = decide(results, stated[0] if stated else None)
    record = args.record or Path(tempfile.gettempdir()) / f"{package.slug}-release-{ver}.md"
    text, files_error = record_text(ver, commit, clean, stated, results, verdict, package), ""
    if clean:
        try:
            text += "\n" + built_lines(candidate, commit, package)
        except (bot.StepError, OSError, ValueError, KeyError) as exc:
            files_error = str(exc)
    record.parent.mkdir(parents=True, exist_ok=True)  # runtime-write-exempt: the folder of the record the operator names
    record.write_text(text, encoding="utf-8", newline="\n")  # runtime-write-exempt: the release record the operator names
    table, listing = adopters_table(results), record.with_name(f"{record.stem}.adopters.md")
    listing.write_text(table, encoding="utf-8", newline="\n")  # runtime-write-exempt: beside the record the operator names
    print(text, table, sep="\n", flush=True)
    print(f"RECORD={record}", flush=True)
    print(f"ADOPTERS_TABLE={listing} (local: it names repos)", flush=True)
    exit_code = verdict.exit
    if files_error:
        print(f"FILES=error {files_error}", flush=True)
        exit_code = exit_code or 1
    tagged = False
    if args.tag:
        if not verdict.ready:
            print("TAG=held the release is not ready", flush=True)
        elif not clean:
            print("TAG=held the candidate tree has uncommitted changes", flush=True)
            exit_code = 1
        elif files_error:
            print("TAG=held the release files did not build, so the tag would record no digest", flush=True)
        else:
            try:
                tag(candidate, ver, record, package)
                tagged = True
                print(f"TAG=created {package.tag_prefix}{ver} (local until --publish)", flush=True)
            except bot.StepError as exc:
                print(f"TAG=error {exc}", flush=True)
                exit_code = 1
    print(f"RELEASE={'ready' if verdict.ready else 'hold'} label={verdict.label} version={ver}", flush=True)
    if args.publish and not tagged:
        print("PUBLISH=held no tag was made", flush=True)
    elif args.publish:
        exit_code = max(exit_code, publish(), key=bot.EXIT_RANK.__getitem__)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
