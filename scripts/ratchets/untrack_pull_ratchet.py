"""Gate check: a branch that stops tracking a live file must be pullable by the Pull already deployed.

An app's in-page Pull (`pull_update`, in `src/self_update.py`; in
`src/self_restart.py` before the two were split) is the code that
brings every later fix to a machine. A branch that stops tracking a file the
target's ignore rules ignore (`git rm --cached` plus a `.gitignore` line, the
untrack of a generated or machine-local file) reaches each machine through the
Pull that machine runs *now*, not the one in the branch. If that Pull refuses
the untrack, no copy can update itself any more, and the fix that would let it
can only arrive through the Pull that refuses it.

So the rule (docs/ratchets/safety/untrack-pull-ratchet.md) is two releases: first ship, and
land everywhere, a Pull that handles the untrack; only then merge the untrack.
This stage enforces it on the branch:

  1. the paths the branch removes (committed, staged or deleted in the work
     tree) since its merge base with the target, kept when the branch's own
     ignore rules ignore them -- an untrack, not an ordinary delete;
  2. the deployed Pull: the first of `src/self_update.py` and
     `src/self_restart.py` (or the declared `module`) present at that merge
     base. None there means no in-app Pull to replay, and the stage passes;
  3. a replay in a throwaway folder: an origin holding those paths and their
     `.gitignore` files as the target has them, a clean live clone of it, then
     an origin commit that untracks them as the branch does. The deployed
     module's own `pull_update` runs against the live clone, in a child
     process under a timeout.

It passes only when that Pull answers `pulled` and every live file is still on
disk with its bytes. Any other answer fails and names the first release to
ship. A replay that cannot run is NOT CONFIRMED, which the gate counts as a
failure: unknown is blocked.

No baseline: an untrack is a one-off event in a diff, so there is nothing to
grandfather. `--init` and `--update-baseline` (which `adopt_ratchets.py` runs)
check the same way and write nothing.

Opt-in, per adopter, in its own `.fleet.toml`:

    [untrack_pull_ratchet]
    enabled = true
    module  = "src/self_update.py"    # optional; default: the first of the two above
    base    = "origin/main"           # default: origin's default branch

Exit codes: 0 pass or not enabled; 1 the deployed Pull would not keep a live
file this branch untracks; 2 bad configuration or arguments; 3 NOT CONFIRMED
(`git` unusable, no merge base, the replay could not be built, or the deployed
module did not load, answer or finish in time) -- the gate fails on it.

Vendor-verbatim (manifest key `untrack_pull_ratchet`), stdlib-only.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

LABEL = "untrack pull ratchet"
#: The one rule: the deployed Pull cannot carry this branch's untrack.
RULES: tuple[str, ...] = ("untrack-not-pullable",)
EXIT_PASS, EXIT_FAIL, EXIT_CONFIG, EXIT_NOT_CONFIRMED = 0, 1, 2, 3
#: Where a vendored Pull lives: its own module now, inside the restart module in older copies.
DEFAULT_MODULES = ("src/self_update.py", "src/self_restart.py")
#: The first scaffold commit whose `pull_update` keeps a live file the update
#: untracks and puts it back; a deployed Pull older than it refuses the untrack.
FIRST_KEEPING_RELEASE = "dcfcefa"
_GIT_TIMEOUT_S = 60
#: The deployed Pull runs a handful of local git calls; a minute is generous.
_REPLAY_TIMEOUT_S = 120
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_CONFIG_KEYS = {"enabled", "module", "base"}

#: Runs in the child: load the deployed module by path, run its Pull once, print the answer as JSON.
_REPLAY = """
import importlib.util, json, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("deployed_pull", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
answer = module.pull_update(Path(sys.argv[2]))
print(json.dumps(answer, default=str))
"""


class ConfigError(Exception):
    pass


class NotConfirmed(Exception):
    pass


def repo_root(script: Path) -> Path:
    """The nearest folder above the script holding `.fleet.toml`, else two levels up.

    Run from the installed package, the working folder or the nearest one above it holding `.fleet.toml`.
    """
    here = script.resolve()
    if "site-packages" in here.parts:
        cwd = Path.cwd().resolve()
        return next((p for p in (cwd, *cwd.parents) if (p / ".fleet.toml").is_file()), cwd)
    return next((p for p in here.parents if (p / ".fleet.toml").is_file()), here.parent.parent)


@dataclass(frozen=True)
class Settings:
    modules: tuple[str, ...]
    base: str | None


def read_settings(root: Path) -> Settings | None:
    """What `[untrack_pull_ratchet]` says, or None when it is not enabled."""
    path = root / ".fleet.toml"
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc
    table = data.get("untrack_pull_ratchet")
    if not isinstance(table, dict) or table.get("enabled") is not True:
        return None
    unknown = sorted(set(table) - _CONFIG_KEYS)
    if unknown:
        raise ConfigError(f"[untrack_pull_ratchet] has unknown key(s): {', '.join(unknown)}")
    module, base = table.get("module"), table.get("base")
    if module is not None and (not isinstance(module, str) or not module.strip()):
        raise ConfigError("[untrack_pull_ratchet] module must be a repo path, e.g. \"src/self_update.py\"")
    if base is not None and (not isinstance(base, str) or not base.strip()):
        raise ConfigError("[untrack_pull_ratchet] base must be a git ref, e.g. \"origin/main\"")
    return Settings((module.strip(),) if module else DEFAULT_MODULES, base.strip() if base else None)


def git(cwd: Path, *args: str, ok_codes: tuple[int, ...] = (0,), stdin: bytes | None = None) -> bytes:
    """One bounded git call with no prompt, no optional locks and no hooks; NotConfirmed on any other exit."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    hooks = Path(tempfile.gettempdir()) / "untrack-pull-ratchet-no-hooks"
    cmd = ["git", "-C", str(cwd), "-c", "core.quotePath=false", "-c", f"core.hooksPath={hooks}",
           "-c", "user.name=untrack-pull-ratchet", "-c", "user.email=ratchet@example.invalid",
           "-c", "commit.gpgsign=false", *args]
    try:
        done = subprocess.run(cmd, input=stdin, capture_output=True, timeout=_GIT_TIMEOUT_S, env=env,
                              creationflags=_NO_WINDOW, check=False,
                              stdin=None if stdin is not None else subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        raise NotConfirmed(f"git {args[0]} did not finish within {_GIT_TIMEOUT_S}s") from exc
    except OSError as exc:
        raise NotConfirmed(f"git could not start: {exc}") from exc
    if done.returncode not in ok_codes:
        detail = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise NotConfirmed(f"git {' '.join(args[:2])} failed: {detail[-1] if detail else f'exit {done.returncode}'}")
    return done.stdout


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", "replace").strip()


def default_base(root: Path) -> str:
    """`origin/<default branch>` from `origin/HEAD`, else `origin/main`."""
    head = git(root, "symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD", ok_codes=(0, 1))
    name = _text(head)
    return name if name.startswith("origin/") else "origin/main"


def blob(root: Path, rev: str, path: str) -> bytes | None:
    """The bytes of `path` at `rev`, or None when it is not there."""
    exists = subprocess.run(["git", "-C", str(root), "cat-file", "-e", f"{rev}:{path}"], capture_output=True,
                            timeout=_GIT_TIMEOUT_S, creationflags=_NO_WINDOW, check=False,
                            stdin=subprocess.DEVNULL)
    if exists.returncode != 0:
        return None
    return git(root, "cat-file", "blob", f"{rev}:{path}")


def untracked_paths(root: Path, merge_base: str) -> list[str]:
    """Paths tracked at the merge base that the branch removes and its own ignore rules ignore."""
    removed = git(root, "diff", "--name-only", "-z", "--no-renames", "--diff-filter=D", merge_base)
    paths = [p for p in removed.decode("utf-8").split("\0") if p]
    if not paths:
        return []
    # --no-index: a path deleted only in the work tree is still in the index, and still counts.
    ignored = git(root, "check-ignore", "-z", "--no-index", "--stdin", stdin="\0".join(paths).encode("utf-8"),
                  ok_codes=(0, 1))
    hits = {p for p in ignored.decode("utf-8").split("\0") if p}
    return sorted(p for p in paths if p in hits)


def ignore_files(paths: list[str]) -> list[str]:
    """Every `.gitignore` that can rule on these paths: the root one and one per parent folder."""
    found: set[str] = {".gitignore"}
    for path in paths:
        for parent in PurePosixPath(path).parents:
            if str(parent) != ".":
                found.add(f"{parent}/.gitignore")
    return sorted(found)


def _write(base: Path, rel: str, data: bytes) -> None:
    target = base / rel
    # runtime-write-exempt: the throwaway replay folder in the system temp folder
    target.parent.mkdir(parents=True, exist_ok=True)
    # runtime-write-exempt: the throwaway replay folder in the system temp folder
    target.write_bytes(data)


def build_replay(scratch: Path, root: Path, merge_base: str, paths: list[str]) -> tuple[Path, dict[str, bytes]]:
    """A live clone one commit behind an origin that untracks `paths` as the branch does.

    Returns the live checkout and the bytes each live file holds before the Pull, read from the
    clone itself: a checkout may convert line endings, and the Pull must keep the file as it is.
    """
    origin, live = scratch / "origin", scratch / "live"
    git(scratch, "init", "-q", str(origin))
    git(origin, "symbolic-ref", "HEAD", "refs/heads/main")  # `init -b` needs Git 2.28
    rules = ignore_files(paths)
    tracked: list[str] = []
    for rel in paths:
        data = blob(root, merge_base, rel)
        if data is not None:
            tracked.append(rel)
            _write(origin, rel, data)
    for rel in rules:
        data = blob(root, merge_base, rel)
        if data is not None:
            _write(origin, rel, data)
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "--allow-empty", "-m", "target: the files are tracked")
    git(scratch, "clone", "-q", str(origin), str(live))
    try:
        before = {rel: (live / rel).read_bytes() for rel in tracked}
    except OSError as exc:
        raise NotConfirmed(f"the replay clone lacks a live file: {exc}") from exc
    for rel in tracked:
        # runtime-write-exempt: the throwaway replay origin in the system temp folder
        (origin / rel).unlink()
    for rel in rules:
        branch_rules = root / rel
        if branch_rules.is_file():
            _write(origin, rel, branch_rules.read_bytes())
        else:
            # runtime-write-exempt: the throwaway replay origin in the system temp folder
            (origin / rel).unlink(missing_ok=True)
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "branch: stop tracking the files")
    git(live, "fetch", "-q", "origin")
    return live, before


def run_deployed(module: Path, live: Path) -> dict[str, Any]:
    """The deployed Pull's answer against the replay, run in a child process."""
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    try:
        done = subprocess.run([sys.executable, "-c", _REPLAY, str(module), str(live)], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=_REPLAY_TIMEOUT_S,
                              env=env, creationflags=_NO_WINDOW, check=False, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        raise NotConfirmed(f"the deployed Pull did not answer within {_REPLAY_TIMEOUT_S}s") from exc
    except OSError as exc:
        raise NotConfirmed(f"the deployed Pull could not start: {exc}") from exc
    lines = [line for line in done.stdout.splitlines() if line.strip()]
    if done.returncode != 0 or not lines:
        err = [line for line in done.stderr.splitlines() if line.strip()]
        raise NotConfirmed(f"the deployed Pull did not load or answer: {err[-1] if err else f'exit {done.returncode}'}")
    try:
        answer = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        raise NotConfirmed(f"the deployed Pull answered something that is not JSON: {lines[-1][:200]!r}") from exc
    if not isinstance(answer, dict):
        raise NotConfirmed(f"the deployed Pull answered {answer!r}, not an object")
    return answer


def lost_files(live: Path, before: dict[str, bytes]) -> list[str]:
    """The live files the Pull did not leave on disk with their bytes."""
    lost = []
    for rel, data in before.items():
        path = live / rel
        try:
            same = path.is_file() and path.read_bytes() == data
        except OSError:
            same = False
        if not same:
            lost.append(rel)
    return lost


def run(root: Path, base_override: str | None) -> int:
    try:
        settings = read_settings(root)
    except ConfigError as exc:
        print(f"{LABEL}: CONFIG ERROR: {exc}")
        return EXIT_CONFIG
    if settings is None:
        print(f"{LABEL}: not enabled (no [untrack_pull_ratchet] enabled = true in .fleet.toml)")
        return EXIT_PASS
    try:
        base = base_override or settings.base or default_base(root)
        merge_base = _text(git(root, "merge-base", "HEAD", base))
        paths = untracked_paths(root, merge_base)
        if not paths:
            print(f"{LABEL}: PASS (the branch stops tracking no ignored file since {base})")
            return EXIT_PASS
        found = next(((m, b) for m in settings.modules if (b := blob(root, merge_base, m)) is not None), None)
        if found is None:
            print(f"{LABEL}: PASS (no deployed Pull: none of {', '.join(settings.modules)} is on {base}; "
                  f"untracks {', '.join(paths)})")
            return EXIT_PASS
        module_path, source = found
        with tempfile.TemporaryDirectory(prefix="untrack-pull-") as tmp:
            scratch = Path(tmp)
            module = scratch / "deployed_pull.py"
            # runtime-write-exempt: the throwaway replay folder in the system temp folder
            module.write_bytes(source)
            live, before = build_replay(scratch, root, merge_base, paths)
            answer = run_deployed(module, live)
            lost = lost_files(live, before)
    except NotConfirmed as exc:
        print(f"{LABEL}: NOT CONFIRMED: {exc}")
        print("  (the untrack could not be replayed against the deployed Pull, so it counts as blocked)")
        return EXIT_NOT_CONFIRMED
    state = answer.get("state")
    if state == "pulled" and not lost:
        print(f"{LABEL}: PASS (the deployed Pull on {base} keeps {', '.join(before) or 'nothing'} "
              "through the untrack)")
        return EXIT_PASS
    said = f"answers `{state}`" + (f": {answer['reason']}" if answer.get("reason") else "")
    if state == "pulled":
        said = f"pulls but loses {', '.join(lost)}"
    print(f"{LABEL}: FAIL [{RULES[0]}]: this branch stops tracking {', '.join(paths)}, and the Pull deployed on {base} "
          f"({module_path} at {merge_base[:7]}) {said}.")
    print("  Every copy still running that Pull would be stuck on this update. Ship first a release whose Pull "
          f"keeps an untracked live file (re-vendor self_restart at scaffold {FIRST_KEEPING_RELEASE} or later; it "
          "requires self_update), "
          "land it on every machine, then merge the untrack (docs/ratchets/safety/untrack-pull-ratchet.md).")
    return EXIT_FAIL


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=repo_root(Path(__file__)), help="repo root (default: this repo)")
    parser.add_argument("--base", help="the target ref (default: [untrack_pull_ratchet] base, else origin's default)")
    # Accepted so `adopt_ratchets.py` and a family-wide re-baseline run it like any ratchet; there is no baseline.
    parser.add_argument("--init", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--update-baseline", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--allow-additions", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.init or args.update_baseline:
        print(f"{LABEL}: no baseline to write -- an untrack is a one-off event; checking the branch")
    return run(args.root.resolve(), args.base)


if __name__ == "__main__":
    # Reports name files; a cp1252 console would otherwise crash after the verdict.
    for _stream in (sys.stdout, sys.stderr):
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # real console streams are TextIOWrapper
    sys.exit(main())
