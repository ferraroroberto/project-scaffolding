"""Run a checkout's gate on another machine and report one verdict.

    remote_gate.py --host mac --repo-dir <checkout>     # the checkout's declared gate
    remote_gate.py --host mac --smoke                   # is this host set up?

The checkout's whole content (committed or not, ignored files left out) is hashed
the way fleet-config's ``gate_evidence.py`` hashes it, and exactly that tree is sent
as a git bundle over the existing passwordless SSH. Nothing has to be pushed first,
no credential leaves the PC, and the objects made for it live in a temp folder, not
in the checkout's repository. ``remote_gate_host.py`` does the work on the host.

A repo opts in with a ``[ci.remote_gate]`` table in its ``.fleet.toml``; one without
it is never sent. The output is one ``REMOTE_GATE_SKIP=<kind> <id> <reason>`` line for
everything the host did not run, then the verdict:

    REMOTE_GATE=pass|fail|unknown reason=<code> host=<alias> tree=<hash> skipped=<n|unknown> seconds=<n> [detail=...]

Exit 0 pass, 1 fail, 3 unknown. Unknown is never a pass: a busy or unreachable host,
a tree that is not the one sent, a stage that exited 3 ("not confirmed") and a run
past its time all end there, so the caller can fall back to the local gate.

Where an alias points is machine-local: ``--destination``, else the
``REMOTE_GATE_HOSTS`` environment variable (``alias=user@host;alias2=...``), else
``MAC_PREMERGE_HOST`` for the alias ``mac``. Setup of a host, the table and the
reason codes: ``docs/testing/remote-gate-hosts.md``. Stdlib only, Python 3.11+.
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import mac_premerge as mp  # noqa: E402 -- needs the sys.path lines above
import nightly_matrix as nm  # noqa: E402 -- needs the sys.path lines above
import remote_gate_host as rh  # noqa: E402 -- needs the sys.path lines above

from src.no_window import NO_WINDOW  # noqa: E402 -- needs the sys.path lines above
from src.safe_files import runtime_files  # noqa: E402 -- needs the sys.path lines above

HOSTS_ENV = "REMOTE_GATE_HOSTS"
MAC_ALIAS = "mac"
# What the host half imports, streamed on every run so the host never holds an old copy.
HOST_FILES = (
    "scripts/ci/remote_gate_host.py", "scripts/ci/remote_gate_skips.py", "scripts/ci/mac_lock.py",
    "scripts/ci/gate_disk.py", "src/no_window.py", "src/safe_files/runtime_files.py",
)
# Read on the host by its login shell, so it holds no single quote. The code comes first and the bundle
# stays unread on stdin until the host half has taken the lock.
BOOTSTRAP = (
    "import io,runpy,sys,tempfile,zipfile;"
    "i=sys.stdin.buffer;n=int(i.readline());"
    "d=tempfile.mkdtemp(prefix=\"remote-gate.\");"
    "zipfile.ZipFile(io.BytesIO(i.read(n))).extractall(d);"
    "runpy.run_path(d+\"/scripts/ci/remote_gate_host.py\",run_name=\"__main__\")"
)
KEYS = {"python", "requirements", "commands", "samples", "browsers", "not_run", "timeout_s"}
BROWSERS = ("chromium", "webkit", "firefox")
DEFAULT_TIMEOUT_S = 1200
# Leaves room for a cold install inside the time a host may be held.
MAX_TIMEOUT_S = 1500
INSTALL_CAP_S = 600
# ssh setup and the bundle's way over, on top of the time the host itself allows.
SSH_SLACK_S = 120
MAX_DETAIL_CHARS = 300
# Name and version of what a venv holds, minus anything installed from a path or URL: the host cannot fetch those.
PINS_CODE = ("import importlib.metadata as m\n"
             "for d in m.distributions():\n"
             "    if not d.read_text('direct_url.json'): print(d.metadata['Name'] + '==' + d.version)")
EXITS = {"pass": 0, "fail": 1, "unknown": 3}

_ALIAS = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_REASON = re.compile(r"^[a-z-]{1,40}$")
_PIN = re.compile(r"^[A-Za-z0-9._-]+==[A-Za-z0-9.!_-]+$")
_BRANCH = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")

Ssh = Callable[[Sequence[str], bytes, float], "subprocess.CompletedProcess[str] | None"]


@dataclass
class Verdict:
    word: str
    reason: str
    detail: str = ""
    host: str = "none"
    tree: str = "none"
    seconds: int = 0
    # What the host did not run: (stage|skipped|deselected, name, reason).
    skips: list[tuple[str, str, str]] = field(default_factory=list)
    # False: no pytest run reported, so which tests were skipped is not known.
    tests_reported: bool = False
    log: str = field(default="", repr=False)

    def lines(self) -> list[str]:
        out = [clean(f"REMOTE_GATE_SKIP={kind} {node} {reason}") for kind, node, reason in self.skips]
        count = str(len(self.skips)) if self.tests_reported else "unknown"
        line = (f"REMOTE_GATE={self.word} reason={self.reason} host={self.host} tree={self.tree} "
                f"skipped={count} seconds={self.seconds}")
        return [*out, line + (f" detail={clean(self.detail)}" if self.detail else "")]


class Refused(Exception):
    """The gate cannot be sent; ``args`` are the reason code and the detail."""


def clean(text: str) -> str:
    """One printable line, without a control character a host could use to forge another."""
    return re.sub(r"[^\x20-\x7e]", " ", text).strip()[:MAX_DETAIL_CHARS]


# ------------------------------------------------------------------ the table and the host
def _strings(table: dict[str, Any], key: str) -> list[str]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ValueError(f"`{key}` must be a list of strings")
    return value


def parse_table(text: str) -> dict[str, Any] | None:
    """The validated ``[ci.remote_gate]`` table; None when the repo has none, ValueError when unusable."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise ValueError(".fleet.toml does not parse") from None
    ci = data.get("ci")
    table = ci.get("remote_gate") if isinstance(ci, dict) else None
    if table is None:
        return None
    if not isinstance(table, dict):
        raise ValueError("[ci.remote_gate] is not a table")
    odd = sorted(set(table) - KEYS)
    if odd:
        raise ValueError(f"unknown keys: {', '.join(odd)}")
    python, samples = table.get("python"), table.get("samples", "")
    if not isinstance(python, str) or not nm._PYTHON.match(python):
        raise ValueError("`python` must be a version string like \"3.14\"")
    commands = table.get("commands")
    if (not isinstance(commands, list) or not commands or not all(
            isinstance(c, list) and c and all(isinstance(a, str) and a for a in c) for c in commands)):
        raise ValueError("`commands` must be a non-empty list of argument lists")
    browsers = _strings(table, "browsers")
    if set(browsers) - set(BROWSERS):
        raise ValueError(f"`browsers` must come from {', '.join(BROWSERS)}")
    if not isinstance(samples, str):
        raise ValueError("`samples` must be a folder path")
    timeout = table.get("timeout_s", DEFAULT_TIMEOUT_S)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 0 < timeout <= MAX_TIMEOUT_S:
        raise ValueError(f"`timeout_s` must be a whole number up to {MAX_TIMEOUT_S}")
    return {"python": python, "requirements": _strings(table, "requirements"), "commands": commands,
            "samples": samples, "browsers": browsers, "not_run": _strings(table, "not_run"), "timeout_s": timeout}


def destination_of(alias: str, given: str | None, env: dict[str, str]) -> str | None:
    """Where *alias* points on this PC; None when nothing says."""
    if given:
        return given
    for pair in env.get(HOSTS_ENV, "").split(";"):
        name, _, target = pair.partition("=")
        if name.strip() == alias and target.strip():
            return target.strip()
    return env.get(mp.HOST_ENV) or None if alias == MAC_ALIAS else None


# ------------------------------------------------------------------ the tree
class Snapshot:
    """The checkout's content as a bundle, built in *scratch* so the checkout's repository gains nothing."""

    def __init__(self, repo: Path, scratch: Path) -> None:
        self.repo, self.scratch, self.store = repo, scratch, scratch / "store"
        self.tree = self.base = ""
        self.main = "main"

    def git(self, cwd: Path, *args: str, env: dict[str, str] | None = None) -> str:
        out = nm._git(cwd, *args, extra_env=env)
        if out is None or out.returncode != 0:
            why = "did not run" if out is None else out.stderr.strip()[-160:]
            raise Refused("tree-unreadable", f"git {args[0]}: {why}")
        return out.stdout.strip()

    def take(self) -> None:
        """Hash the whole working tree through a copy of the index, as gate_evidence.py does."""
        runtime_files.make_dirs(self.store)
        self.git(self.store, "init", "-q", "--bare")
        objects = self.git(self.repo, "rev-parse", "--path-format=absolute", "--git-path", "objects")
        runtime_files.save_text(self.store / "objects" / "info" / "alternates", objects + "\n", newline="\n")
        index = Path(self.git(self.repo, "rev-parse", "--path-format=absolute", "--git-path", "index"))
        copy = self.scratch / "index"
        if index.exists():
            # copy2 keeps the index's own mtime, by which git decides that an entry must be read again.
            shutil.copy2(index, copy)  # runtime-write-exempt: the temp folder of this run
        env = {"GIT_INDEX_FILE": str(copy), "GIT_OBJECT_DIRECTORY": str(self.store / "objects")}
        self.git(self.repo, "add", "-A", env=env)
        self.tree = self.git(self.repo, "write-tree", env=env)

    def find_base(self) -> None:
        """The merge base with origin's default branch; a repo without one is sent as a single commit."""
        head = nm._git(self.repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
        if head is not None and head.returncode == 0:
            self.main = head.stdout.strip().removeprefix("origin/")
        found = nm._git(self.repo, "merge-base", "HEAD", f"refs/remotes/origin/{self.main}")
        if found is not None and found.returncode == 0 and _BRANCH.match(self.main):
            self.base = found.stdout.strip()

    def bundle(self) -> bytes:
        """At most two commits: the merge base's tree without its history, and on it the tested tree."""
        identity = ("-c", "user.name=gate", "-c", "user.email=gate@localhost", "-c", "commit.gpgsign=false")
        refs: list[str] = []
        parent: list[str] = []
        if self.base:
            base = self.git(self.store, *identity, "commit-tree", f"{self.base}^{{tree}}", "-m", "merge base")
            self.git(self.store, "update-ref", rh.BASE_REF, base)
            refs, parent = [rh.BASE_REF], ["-p", base]
        head = self.git(self.store, *identity, "commit-tree", self.tree, *parent, "-m", "gate snapshot")
        self.git(self.store, "update-ref", rh.HEAD_REF, head)
        path = self.scratch / "gate.bundle"
        self.git(self.store, "bundle", "create", str(path), *refs, rh.HEAD_REF)
        data = path.read_bytes()
        if len(data) > mp.MAX_BUNDLE_BYTES:
            raise Refused("tree-too-big", f"the bundle is over {mp.MAX_BUNDLE_BYTES // (1024 * 1024)} MiB")
        return data


def local_pins(repo: Path) -> list[str]:
    """``name==version`` of the checkout's own ``.venv``, so the host judges with the tools the local gate uses.

    Empty when the checkout has no venv: the host then installs what the requirement files allow.
    """
    python = next((p for p in (repo / ".venv/Scripts/python.exe", repo / ".venv/bin/python") if p.is_file()), None)
    if python is None:
        return []
    try:
        done = subprocess.run([str(python), "-c", PINS_CODE], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              creationflags=NO_WINDOW, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refused("pins-unreadable", f"the checkout's .venv does not run ({exc.__class__.__name__})") from None
    if done.returncode != 0:
        raise Refused("pins-unreadable", f"the checkout's .venv does not run (exit {done.returncode})")
    return sorted({line for line in done.stdout.split() if _PIN.match(line)})


def payload(request: dict[str, Any], bundle: bytes) -> bytes:
    """What goes over stdin: the code zip's length, the zip (request included), the bundle."""
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as code:
        for name in HOST_FILES:
            code.writestr(name, (mp.REPO_ROOT / name).read_bytes())
        code.writestr("request.json", json.dumps(request))
    head = packed.getvalue()
    return b"%d\n" % len(head) + head + bundle


def ssh_argv(destination: str) -> list[str]:
    # The keepalive ends the wait on a host that goes to sleep or drops off the network mid-run.
    return ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={mp.SSH_CONNECT_TIMEOUT_S}",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4",
            destination, "python3", "-c", shlex.quote(BOOTSTRAP)]


# ------------------------------------------------------------------ the verdict
def read_result(stdout: str, tree: str, not_run: Sequence[str]) -> Verdict | None:
    """The host's result line as a verdict; None when there is none or it is not the agreed shape."""
    found = [line for line in stdout.splitlines() if line.startswith(rh.RESULT_MARK)]
    if len(found) != 1:
        return None
    try:
        data = json.loads(found[0][len(rh.RESULT_MARK):])
        word, reason, rows = data["word"], data["reason"], data["skips"]
        skips = None if rows is None else [(str(r["kind"]), str(r["id"]), str(r["reason"])) for r in rows]
        verdict = Verdict(word, reason, str(data["detail"]), seconds=int(data["seconds"]), log=str(data["log_tail"]))
        echoed = data["tree"]
    except (ValueError, KeyError, TypeError):
        return None
    if word not in EXITS or not isinstance(reason, str) or not _REASON.match(reason):
        return None
    if echoed != tree:
        return Verdict("unknown", "tree-mismatch", "the host answered for another tree")
    if word != "unknown":
        # The declared stages are listed even when no pytest run reported.
        verdict.skips = [*(("stage", name, "") for name in not_run), *(skips or [])]
        verdict.tests_reported = skips is not None
    return verdict


def gate(repo: Path, name: str, alias: str, destination: str | None, *, log_lines: int = 0,
         ssh: Ssh = mp.ssh_bytes, stamp: str | None = None) -> Verdict:
    """Send *repo*'s working tree to *alias* and return the verdict on its declared gate."""
    host = alias if _ALIAS.match(alias) else "none"

    def unknown(reason: str, detail: str, tree: str = "none") -> Verdict:
        return Verdict("unknown", reason, detail, host=host, tree=tree)

    if host == "none":
        return unknown("bad-host", "an alias is letters, digits, - and _")
    if not destination:
        return unknown("no-host", f"nothing on this PC says where {alias} is (--destination or {HOSTS_ENV})")
    if not mp._HOST.match(destination):
        return unknown("bad-host", "the destination is outside the allowed characters")
    if not nm._REPO_NAME.match(name):
        return unknown("bad-repo", "the repo name is outside the allowed characters")
    with tempfile.TemporaryDirectory(prefix="remote-gate-", ignore_cleanup_errors=True) as tmp:
        snap = Snapshot(repo, Path(tmp))
        try:
            snap.take()
            listed = snap.git(snap.store, "ls-tree", "--name-only", snap.tree, ".fleet.toml")
            text = snap.git(snap.store, "show", f"{snap.tree}:.fleet.toml") if listed else ""
            table = parse_table(text)
            if table is None:
                return unknown("not-adopted", "no [ci.remote_gate] table", snap.tree)
            snap.find_base()
            bundle = snap.bundle()
            pins = local_pins(repo)
        except Refused as refusal:
            return unknown(refusal.args[0], refusal.args[1], snap.tree or "none")
        except ValueError as exc:
            return unknown("bad-table", f"[ci.remote_gate]: {exc}", snap.tree)
    request = {
        **table, "repo": name, "tree": snap.tree, "main": snap.main, "base": bool(snap.base), "bundle_bytes": len(bundle),
        "pins": pins,
        "stamp": stamp or dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ"),
        "install_cap_s": INSTALL_CAP_S, "log_lines": log_lines,
    }
    wait = rh.HOLD_CAP_S + SSH_SLACK_S + len(bundle) // mp.BUNDLE_BYTES_PER_S
    done = ssh(ssh_argv(destination), payload(request, bundle), wait)
    if done is None:
        return unknown("ssh-failed", "ssh could not run or ran past the time cap", snap.tree)
    verdict = read_result(done.stdout, snap.tree, table["not_run"])
    if verdict is None and done.returncode == mp.SSH_UNREACHABLE:
        return unknown("unreachable", "ssh could not connect, or lost the connection", snap.tree)
    if verdict is None:
        return unknown("no-verdict", f"the host gave no result (exit {done.returncode})", snap.tree)
    verdict.host, verdict.tree = host, snap.tree
    return verdict


# ------------------------------------------------------------------ the smoke test
SMOKE_TOML = """[ci.remote_gate]
python       = "{python}"
requirements = ["requirements.txt"]
commands     = [["git", "--version"], ["python", "-m", "pytest", "-q"]]
"""
SMOKE_TEST = """import pytest


def test_runs():
    assert True


def test_skips():
    pytest.skip("the smoke test skips one on purpose")
"""


def smoke(alias: str, destination: str | None, python: str, *, log_lines: int = 0, ssh: Ssh = mp.ssh_bytes) -> Verdict:
    """Gate a two-test throwaway repo on *alias*: SSH, Python, the lock, a venv install and the skip list at once."""
    with tempfile.TemporaryDirectory(prefix="remote-gate-smoke-", ignore_cleanup_errors=True) as tmp:
        repo = Path(tmp)
        for name, text in ((".fleet.toml", SMOKE_TOML.format(python=python)), ("requirements.txt", "pytest>=8.0.0\n"),
                           (".gitignore", "__pycache__/\n.pytest_cache/\n"), ("test_smoke.py", SMOKE_TEST)):
            runtime_files.save_text(repo / name, text, newline="\n")
        nm._git(repo, "init", "-q")
        verdict = gate(repo, "smoke", alias, destination, log_lines=log_lines, ssh=ssh)
    if verdict.word == "pass" and [kind for kind, _, _ in verdict.skips] !=["skipped"]:
        return Verdict("unknown", "skips-missing", "the host did not report the one skipped test",
                       host=verdict.host, tree=verdict.tree, seconds=verdict.seconds)
    return verdict


def repo_name(repo: Path) -> str:
    """The repo's name from its ``origin``, else its folder: a worktree's folder carries a suffix."""
    out = nm._git(repo, "remote", "get-url", "origin")
    url = out.stdout.strip() if out is not None and out.returncode == 0 else ""
    return re.split(r"[/:\\]", url.removesuffix("/").removesuffix(".git"))[-1] or repo.resolve().name


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--host", default=MAC_ALIAS, help="the host's alias, the only name of it that is printed")
    parser.add_argument("--destination", help=f"its ssh destination; default: the alias in ${HOSTS_ENV}")
    parser.add_argument("--repo-dir", type=Path, default=Path.cwd(), help="the checkout to gate; default: this folder")
    parser.add_argument("--smoke", action="store_true", help="check the host with a throwaway repo instead")
    parser.add_argument("--python", default="3.14", help="the Python version --smoke asks for")
    parser.add_argument("--log-lines", type=int, default=0,
                        help="print this many last lines of the host's log to stderr when the run is not a pass")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    destination = destination_of(args.host, args.destination, dict(os.environ))
    if args.smoke:
        verdict = smoke(args.host, destination, args.python, log_lines=args.log_lines)
    else:
        verdict = gate(args.repo_dir, repo_name(args.repo_dir), args.host, destination, log_lines=args.log_lines)
    if verdict.log:
        print(verdict.log, file=sys.stderr)
    print("\n".join(verdict.lines()), flush=True)
    return EXITS[verdict.word]


if __name__ == "__main__":
    sys.exit(main())
