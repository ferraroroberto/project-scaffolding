"""The shared-package release step (`--package ratchets`, the default, or `helpers`): run the consumer sample's gates against a candidate before it is tagged.

What breaks a consuming repo is a stricter rule, a new required file, a moved path or a changed output,
and only that repo's own checks reveal it; so before `ratchets-v<version>` is tagged, each repo of the
consumer sample (the `[ratchets_release] consumers` list of this repo's `.fleet.toml`) runs its gate
against the candidate. For each consumer it:

1. reads the consumer's `[ratchets_update]` table (its gate and timeout; a repo with no table runs the
   default `{python} -m fleet_ratchets.run_ratchets`), exactly as the update bot will on the bump;
2. fetches the consumer's remote base and adds a detached worktree of it in a temporary folder, so the
   consumer's own checkout, branch and running services are never touched;
3. runs the gate there with the repo's own `.venv`, the candidate package installed into a temporary
   folder first on `PYTHONPATH`. Exit 0 is pass, 3 or a timeout is unknown, anything else is fail; a
   consumer that is missing, unreachable or has no `.venv` is unknown.

The label comes from the results alone: any failure makes the release a major, which waits for the
owner; any unknown result holds the release for the owner too, never a pass; when every gate passes the
label is the kind the changelog states (`## <version> (<kind>)`, else `## Unreleased (<kind>)`), and a
major still waits for the owner. The release record (a Markdown file, also the tag's message) holds the
per-repo result and time. `--tag` creates the annotated tag only when the release is ready and the
candidate tree is clean; pushing the tag and attaching the wheel stay the maintainer's.

Prints one `RELEASE=<ready|hold> label=<kind|unknown>` line. Exit: 0 every gate passed; 1 a gate failed
or a step did; 2 bad configuration; 3 a result could not be established.

Run from a project-scaffolding checkout: `python scripts/tools/ratchets_release.py [--candidate <checkout>]
[--fleet-root <folder>] [--exclude <repo>] [--record <file>] [--tag]`. Reference: docs/ratchets/general/ratchets-package.md
("Release step").
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

SCAFFOLD_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCAFFOLD_ROOT))  # a script's own dir is sys.path[0], not the repo root

from scripts.ratchets.update_bot import bump as bot  # noqa: E402 -- needs the sys.path line above
from src.fleet_root import FleetRootError, fleet_root  # noqa: E402 -- needs the sys.path line above

TABLE = "ratchets_release"  # one consumer sample serves both packages
_UNRELEASED = re.compile(r"^## Unreleased \((major|minor|patch)\)\s*$", re.MULTILINE)
_PROJECT_VERSION = re.compile(r'^version\s*=\s*"(\d+\.\d+\.\d+)"', re.MULTILINE)
# A gate detail goes into the release record and the tag, which are public text: only these shapes are kept.
_PUBLIC_DETAIL = re.compile(r"^(exit -?\d+|the gate passed its \d+ s timeout|the repo has no \.venv to run the gate in)$")


@dataclass(frozen=True)
class Result:
    repo: str
    state: str  # pass | fail | unknown
    seconds: float
    detail: str


@dataclass(frozen=True)
class Verdict:
    label: str  # patch | minor | major | unknown
    ready: bool
    reason: str
    exit: int


def load_consumers(root: Path) -> list[str]:
    """The consumer sample from `[ratchets_release] consumers`; ValueError when it is missing or malformed."""
    path = root / ".fleet.toml"
    table = tomllib.loads(path.read_text(encoding="utf-8")).get(TABLE, {}) if path.is_file() else {}
    consumers = table.get("consumers")
    if not isinstance(consumers, list) or not consumers or not all(isinstance(c, str) and c for c in consumers):
        raise ValueError(f"[{TABLE}] consumers must be a non-empty list of repo names")
    if len(set(consumers)) != len(consumers):
        raise ValueError(f"[{TABLE}] consumers names a repo twice")
    return consumers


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
    """The label and whether the tag may be made, from pass/fail/unknown alone and the changelog's kind."""
    failed = [r.repo for r in results if r.state == "fail"]
    unknown = [r.repo for r in results if r.state != "pass" and r.state != "fail"]
    if failed:
        return Verdict("major", False, f"{len(failed)} consumer gate(s) failed ({', '.join(failed)}): a release "
                       "that breaks a consumer is a major and waits for the owner", 1)
    if unknown:
        return Verdict("unknown", False, f"{len(unknown)} consumer result(s) could not be established "
                       f"({', '.join(unknown)}): the release waits for the owner", 3)
    if stated is None:
        return Verdict("unknown", False, "every consumer gate passed, but the changelog states no kind for this "
                       "version: the release waits for its entry", 3)
    if stated == "major":
        return Verdict("major", False, "every consumer gate passed; the changelog states a major, which waits "
                       "for the owner", 0)
    return Verdict(stated, True, f"every consumer gate passed; the changelog states a {stated}", 0)


def check_consumer(repo: str, path: Path, overlay: Path, work: Path, package: bot.Package = bot.RATCHETS) -> Result:
    """Run one consumer's gate against the installed candidate in a detached worktree of its remote base."""
    start = time.monotonic()

    def done(state: str, detail: str) -> Result:
        return Result(repo, state, time.monotonic() - start, detail)

    if not (path / ".git").exists():
        return done("unknown", "no checkout of the repo under the fleet root")
    try:
        cfg = bot.load_config(path, None, package)
    except (ValueError, OSError, tomllib.TOMLDecodeError) as exc:
        return done("unknown", f"its [{package.table}] table is unusable: {type(exc).__name__}")
    if package is not bot.RATCHETS and not cfg.enabled:
        return done("unknown", f"it has no enabled [{package.table}] table, so no gate exercises the candidate")
    tree = work / repo
    try:
        bot.run(["git", "fetch", "-q", cfg.remote, cfg.base], path, step="fetch base branch")
        head = bot.run(["git", "rev-parse", "FETCH_HEAD"], path, step="read base").strip()
        bot.run(["git", "worktree", "add", "-q", "--detach", str(tree), head], path, step="add worktree")
    except bot.StepError as exc:
        return done("unknown", f"unreachable: {exc.args[0].split(':', 1)[0]} did not complete")
    try:
        print(f"  {repo}: gate on {cfg.base}@{head[:12]}", flush=True)
        state, detail = bot.run_gate(cfg, path, tree, overlay)
        return done(state, detail if _PUBLIC_DETAIL.match(detail) else "the gate could not start")
    finally:
        try:
            bot.run(["git", "worktree", "remove", "--force", str(tree)], path, step="remove worktree")
        except bot.StepError as exc:
            print(f"  cleanup| {exc}", flush=True)


def duration(seconds: float) -> str:
    whole = round(seconds)
    return f"{whole // 60}m {whole % 60:02d}s" if whole >= 60 else f"{whole}s"


def record_text(ver: str, commit: str, clean: bool, stated: tuple[str, str] | None, results: list[Result],
                verdict: Verdict, package: bot.Package = bot.RATCHETS) -> str:
    """The release record: candidate, changelog kind, per-repo table and verdict. Public text: no paths."""
    rows = "\n".join(f"| {r.repo} | {r.state} | {duration(r.seconds)} | {r.detail} |" for r in results)
    said = f"{stated[0]} (`{stated[1]}`)" if stated else "no kind (no entry for this version and no Unreleased entry)"
    tree = "clean" if clean else "with uncommitted changes, so it cannot be tagged"
    tag = "may be created" if verdict.ready else "held for the owner"
    return (f"# {package.name} {ver} release record\n\n"
            f"- Candidate: commit {commit[:12]}, tree {tree}\n"
            f"- Changelog states: {said}\n"
            f"- Label: **{verdict.label}**\n"
            f"- Tag `{package.tag_prefix}{ver}`: {tag}: {verdict.reason}\n\n"
            "| Repo | Gate | Time | Detail |\n|---|---|---|---|\n"
            f"{rows}\n")


def run_sample(candidate: Path, consumers: list[str], root: Path, excluded: set[str],
               package: bot.Package = bot.RATCHETS) -> list[Result]:
    """Install the candidate once, then gate every consumer in turn against it."""
    work = Path(tempfile.mkdtemp(prefix=f"{package.slug}-release-"))
    try:
        overlay = work / "overlay" / "site-packages"
        try:
            bot.install_release(candidate, overlay, package)
        except bot.StepError:
            return [Result(c, "unknown", 0.0, "the candidate did not install") for c in consumers]
        results = []
        for repo in consumers:
            if repo in excluded:
                results.append(Result(repo, "unknown", 0.0, "not run: excluded by the operator"))
                continue
            results.append(check_consumer(repo, root / repo, overlay, work, package))
        return results
    finally:
        bot.remove_tree(work)


def tag(candidate: Path, ver: str, record: Path, package: bot.Package = bot.RATCHETS) -> None:
    """The annotated release tag, its message the record; local only, the maintainer pushes it."""
    bot.run(["git", "tag", "-a", f"{package.tag_prefix}{ver}", "-F", str(record)], candidate, step="create tag")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--package", choices=[p.slug for p in bot.PACKAGES], default="ratchets",
                    help="which package to release (default: ratchets)")
    ap.add_argument("--candidate", type=Path, default=SCAFFOLD_ROOT,
                    help="the project-scaffolding checkout to release (default: this one)")
    ap.add_argument("--fleet-root", type=Path, help="the folder holding the consumer checkouts (default: the fleet root)")
    ap.add_argument("--exclude", action="append", default=[], metavar="REPO",
                    help="a consumer not to run (repeatable); it is reported unknown, never a pass")
    ap.add_argument("--record", type=Path, help="where to write the release record (default: a temporary file)")
    ap.add_argument("--tag", action="store_true", help="create the annotated release tag when the release is ready")
    args = ap.parse_args(argv)
    candidate = args.candidate.resolve()
    package = next(p for p in bot.PACKAGES if p.slug == args.package)
    try:
        consumers = load_consumers(candidate)
        ver = candidate_version(candidate, package)
        root = (args.fleet_root or fleet_root()).resolve()
        log = candidate / package.changelog
        stated = stated_kind(log.read_text(encoding="utf-8"), ver) if log.is_file() else None
        commit = bot.run(["git", "rev-parse", "HEAD"], candidate, step="read candidate").strip()
        clean = not bot.run(["git", "status", "--porcelain"], candidate, step="read candidate status").strip()
    except (ValueError, OSError, tomllib.TOMLDecodeError, FleetRootError, bot.StepError) as exc:
        print(f"RELEASE=error {exc}", flush=True)
        return 2
    unknown_names = sorted(set(args.exclude) - set(consumers))
    if unknown_names:
        print(f"RELEASE=error --exclude names a repo outside the sample: {', '.join(unknown_names)}", flush=True)
        return 2

    results = run_sample(candidate, consumers, root, set(args.exclude), package)
    verdict = decide(results, stated[0] if stated else None)
    record = args.record or Path(tempfile.gettempdir()) / f"{package.slug}-release-{ver}.md"
    text = record_text(ver, commit, clean, stated, results, verdict, package)
    record.parent.mkdir(parents=True, exist_ok=True)  # runtime-write-exempt: the folder of the record the operator names
    record.write_text(text, encoding="utf-8", newline="\n")  # runtime-write-exempt: the release record the operator names
    print(text, flush=True)
    print(f"RECORD={record}", flush=True)
    exit_code = verdict.exit
    if args.tag:
        if not verdict.ready:
            print("TAG=held the release is not ready", flush=True)
        elif not clean:
            print("TAG=held the candidate tree has uncommitted changes", flush=True)
            exit_code = 1
        else:
            try:
                tag(candidate, ver, record, package)
                print(f"TAG=created {package.tag_prefix}{ver} (local; push it and attach the wheel)", flush=True)
            except bot.StepError as exc:
                print(f"TAG=error {exc}", flush=True)
                exit_code = 1
    print(f"RELEASE={'ready' if verdict.ready else 'hold'} label={verdict.label} version={ver}", flush=True)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
