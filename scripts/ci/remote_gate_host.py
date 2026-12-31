"""The host half of the remote gate, sent and started by ``scripts/ci/remote_gate.py``.

It runs on a gate host (a Mac, a Linux box) under that machine's own ``python3``,
so it is standard library only and stays Python 3.9 compatible. The PC streams a
zip of the few modules it needs, then a git bundle of the tested tree; nothing is
installed on the host beforehand and no credential reaches it
(``docs/testing/remote-gate-hosts.md``).

Order matters: the lock is taken before the bundle is read, so a busy host answers
in seconds. The lock is the one the Mac nightly and the pre-merge check use
(``mac_lock.py``) and is never waited for. Everything done while holding it fits in
``HOLD_CAP_S``, below the age at which the nightly breaks a lock as stale.

The gate's output goes to a log on the host. Standard output carries one line,
``RESULT_MARK`` plus JSON, which the PC turns into the verdict.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, BinaryIO

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import gate_disk  # noqa: E402 -- needs the sys.path lines above
import mac_lock  # noqa: E402 -- needs the sys.path lines above

from src.no_window import NO_WINDOW  # noqa: E402 -- needs the sys.path lines above
from src.safe_files import runtime_files  # noqa: E402 -- needs the sys.path lines above

RESULT_MARK = "REMOTE_GATE_RESULT="
# The nightly breaks a lock older than 2400 s (nightly-mac.yml); a gate must be off the host before that.
HOLD_CAP_S = 2280
# As in mac_premerge_remote.sh: the longest holder is a nightly job, capped at 90 minutes.
LOCK_STALE_S = 6000
KEEP_DAYS = 14
GIT_CAP_S = 120
HEAD_REF = "refs/gate/head"
BASE_REF = "refs/gate/base"
# The fleet's gate contract: a stage that could not establish its answer exits 3.
NOT_CONFIRMED_EXIT = 3
SKIPS_ENV = "REMOTE_GATE_SKIPS_FILE"
SKIPS_MODULE = "remote_gate_skips"
BIN = "Scripts" if os.name == "nt" else "bin"
EXTRA_PATH = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin")
PYTHON_GLOBS = (
    # user-path-exempt: the fixed folder setup-python installs into on macOS
    ("/Users/runner/hostedtoolcache/Python", "{v}.*/*/bin/python3"),
    ("/opt/hostedtoolcache/Python", "{v}.*/*/bin/python3"),
    ("~/.local/share/uv/python", "cpython-{v}.*/bin/python3"),
)


class Stop(Exception):
    """The run ends here with *word* (pass, fail or unknown), a reason code and a detail."""

    def __init__(self, word: str, reason: str, detail: str = "") -> None:
        super().__init__(reason)
        self.word, self.reason, self.detail = word, reason, detail


def unknown(reason: str, detail: str = "") -> Stop:
    return Stop("unknown", reason, detail)


# ------------------------------------------------------------------ processes
def host_path(home: Path) -> str:
    """This session's PATH plus the usual install prefixes: a non-interactive ssh session lacks them."""
    parts = os.environ.get("PATH", "").split(os.pathsep)
    for extra in EXTRA_PATH:
        folder = str(home / extra[2:]) if extra.startswith("~/") else extra
        if folder not in parts and os.path.isdir(folder):
            parts.append(folder)
    return os.pathsep.join(parts)


def _end_group(proc: subprocess.Popen[bytes]) -> None:
    """End whatever the command left running: its whole process group on POSIX, the process elsewhere."""
    if os.name == "nt":
        if proc.poll() is None:
            proc.kill()
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        time.sleep(0.5)


def run_logged(argv: Sequence[str], cwd: Path, env: dict[str, str], log: Path, cap_s: float) -> int | None:
    """The exit code of *argv*, its output appended to *log*; None when it ran past *cap_s*."""
    program = shutil.which(argv[0], path=env.get("PATH")) or argv[0]
    with open(log, "ab") as out:  # runtime-write-exempt: the gate log under the host user's home
        out.write(("\n$ " + " ".join(argv) + "\n").encode("utf-8"))
        out.flush()
        try:
            proc = subprocess.Popen(
                [program, *argv[1:]], cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=out,
                stderr=subprocess.STDOUT, start_new_session=os.name != "nt", creationflags=NO_WINDOW,
            )
        except OSError as exc:
            raise unknown("command-not-started", f"{argv[0]}: {exc.__class__.__name__}") from None
        try:
            return proc.wait(timeout=max(cap_s, 1))
        except subprocess.TimeoutExpired:
            return None
        finally:
            _end_group(proc)
            proc.wait()


def git(cwd: Path, *args: str) -> str:
    """The output of one git command in *cwd*; a failure ends the run as unknown."""
    try:
        done = subprocess.run(
            ["git", "-C", str(cwd), *args], capture_output=True, text=True, errors="replace",
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"},
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=GIT_CAP_S, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise unknown("git-failed", f"git {args[0]}: {exc.__class__.__name__}") from None
    if done.returncode != 0:
        raise unknown("git-failed", f"git {args[0]}: {done.stderr.strip()[-160:]}")
    return done.stdout.strip()


# ------------------------------------------------------------------ the host's state
def runner_worker(ps_output: str) -> str | None:
    """``pid=N age=E`` of a running Actions job, from ``ps -axo pid=,etime=,command=``; None when idle.

    A job is a process whose executable is ``Runner.Worker``; a command line that only
    mentions the name is not one.
    """
    for line in ps_output.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and re.search(r"(^|/)Runner\.Worker$", parts[2].split()[0]):
            return f"pid={parts[0]} age={parts[1]}"
    return None


def refuse_if_runner_busy() -> None:
    if os.name == "nt":
        return
    try:
        done = subprocess.run(
            ["ps", "-axo", "pid=,etime=,command="], capture_output=True, text=True, errors="replace",
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=20, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise unknown("runner-state-unknown", f"ps: {exc.__class__.__name__}") from None
    if done.returncode != 0:
        raise unknown("runner-state-unknown", f"ps exited {done.returncode}")
    worker = runner_worker(done.stdout)
    if worker:
        raise unknown("busy", f"the nightly runner is running a job ({worker})")


def python_candidates(version: str, home: Path) -> list[str]:
    """Interpreters that may be *version*, newest patch first within each folder."""
    found: list[str] = []
    for root, pattern in PYTHON_GLOBS:
        base = home / root[2:] if root.startswith("~/") else Path(root)
        hits = [p for p in base.glob(pattern.format(v=version)) if p.exists()]
        found += [str(p) for p in sorted(hits, key=lambda p: [int(n) for n in re.findall(r"\d+", str(p))], reverse=True)]
    on_path = shutil.which(f"python{version}", path=host_path(home))
    return [*found, *([on_path] if on_path else []), sys.executable]


def find_python(version: str, home: Path) -> tuple[str, str]:
    """``(interpreter, full version)`` for *version* ("3.14"), confirmed by running it."""
    for candidate in python_candidates(version, home):
        try:
            done = subprocess.run(
                [candidate, "-c", "import platform; print(platform.python_version())"], capture_output=True, text=True,
                stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=30, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        full = done.stdout.strip()
        if done.returncode == 0 and full.startswith(version + "."):
            return candidate, full
    raise unknown("no-python", f"Python {version} is not installed on the host")


def prune(root: Path, marker: str = "") -> None:
    """Delete ``<root>/<repo>/<entry>`` folders older than ``KEEP_DAYS`` (by *marker*'s age when named)."""
    oldest = time.time() - KEEP_DAYS * 86400
    for entry in root.glob("*/*"):
        probe = entry / marker if marker else entry
        try:
            if probe.stat().st_mtime < oldest:
                shutil.rmtree(entry, ignore_errors=True)
        except OSError:
            continue


# ------------------------------------------------------------------ the run
class Gate:
    """One gate run in *work*, a disposable folder."""

    def __init__(self, request: dict[str, Any], work: Path, home: Path) -> None:
        self.req, self.work, self.home = request, work, home
        self.checkout = work / "checkout"
        self.results = home / "remote-gate-results" / request["repo"] / request["stamp"]
        self.log = self.results / "gate.log"
        self.skips_file = work / "skips.jsonl"
        self.deadline = time.monotonic() + HOLD_CAP_S
        self.venv = Path()
        self.env: dict[str, str] = {}

    def cap(self, seconds: float) -> float:
        """*seconds*, cut to what is left of the time this run may hold the lock."""
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise unknown("timeout", f"the host was held for {HOLD_CAP_S}s")
        return min(seconds, left)

    def unpack(self, stream: BinaryIO) -> None:
        """Check the bundle out and prove it is the tree the PC named."""
        bundle = self.work / "gate.bundle"
        left = int(self.req["bundle_bytes"])
        with open(bundle, "wb") as out:  # runtime-write-exempt: the host's disposable work folder
            while left:
                chunk = stream.read(min(left, 1024 * 1024))
                if not chunk:
                    raise unknown("transfer-failed", "the tree did not arrive whole")
                out.write(chunk)
                left -= len(chunk)
        self.checkout.mkdir()  # runtime-write-exempt: the host's disposable work folder
        git(self.checkout, "init", "-q")
        # The bundle carries LF content; a host-wide autocrlf must not rewrite it.
        git(self.checkout, "config", "core.autocrlf", "false")
        git(self.checkout, "fetch", "-q", str(bundle), "+refs/gate/*:refs/gate/*")
        if self.req["base"]:
            # The merge base stands in for the default branch, so a diff against it lists the change's own files.
            main = self.req["main"]
            for ref in (f"refs/heads/{main}", f"refs/remotes/origin/{main}"):
                git(self.checkout, "update-ref", ref, BASE_REF)
            git(self.checkout, "symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{main}")
        git(self.checkout, "checkout", "-q", "-B", "remote-gate", HEAD_REF)
        with open(self.checkout / ".git" / "info" / "exclude", "a", encoding="utf-8") as out:  # runtime-write-exempt: the host's disposable work folder
            out.write("/.venv\n")
        found = self.tree()
        if found != self.req["tree"]:
            raise unknown("tree-mismatch", f"the host checked out {found[:12]}")

    def tree(self) -> str:
        """The tree of the checkout's whole content, ignored files left out."""
        git(self.checkout, "add", "-A")
        return git(self.checkout, "write-tree")

    def build_venv(self) -> None:
        """Reuse the venv cached for this interpreter, these requirement files and these pins, or build it."""
        python, full = find_python(self.req["python"], self.home)
        digest = hashlib.sha256(full.encode("ascii"))
        for name in self.req["requirements"]:
            path = self.checkout / name
            if not path.is_file():
                raise unknown("install-failed", f"requirements file {name} is missing")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
        # Constraints only: a pin installs nothing by itself, so the PC's Windows-only packages are harmless here.
        pins = self.work / "pins.txt"
        runtime_files.save_text(pins, "".join(f"{pin}\n" for pin in self.req["pins"]))
        digest.update(pins.read_bytes())
        cache = self.home / "remote-gate-cache"
        runtime_files.make_dirs(cache)
        prune(cache, "ready")
        self.venv = cache / self.req["repo"] / digest.hexdigest()[:16]
        venv_python = str(self.venv / BIN / "python")
        env = {**os.environ, "PATH": host_path(self.home), "PIP_DISABLE_PIP_VERSION_CHECK": "1"}
        if not (self.venv / "ready").is_file():
            word, detail = gate_disk.state(cache)
            if word in ("full", "unknown"):
                raise unknown("disk-full" if word == "full" else "disk-unknown", detail)
            # A venv without `ready` is half-built, from a run that was cut short.
            shutil.rmtree(self.venv, ignore_errors=True)
            wanted = [arg for name in self.req["requirements"] for arg in ("-r", name)]
            steps = [[python, "-m", "venv", *([] if wanted else ["--without-pip"]), str(self.venv)]]
            if wanted:
                steps.append([venv_python, "-m", "pip", "install", "-q", "-c", str(pins), *wanted])
            for step in steps:
                self.install(step, env)
            runtime_files.save_text(self.venv / "ready", full + "\n")
            # Only now: a build that failed leaves the older environment usable.
            gate_disk.keep_only(self.venv)
        for browser in self.req["browsers"]:
            self.install([venv_python, "-m", "playwright", "install", browser], env)
        self.add_skip_reporter(venv_python)

    def install(self, step: list[str], env: dict[str, str]) -> None:
        code = run_logged(step, self.checkout, env, self.log, self.cap(self.req["install_cap_s"]))
        if code == 0:
            return
        if code is None:
            raise unknown("install-failed", f"ran past {self.req['install_cap_s']}s")
        errors = [line for line in self.tail(40).splitlines() if line.startswith("ERROR:")]
        raise unknown("install-failed", " ".join(errors[-2:]) or f"exit {code}")

    def add_skip_reporter(self, venv_python: str) -> None:
        """Register the skip reporter as a pytest plugin of the venv; it is inert without ``SKIPS_ENV``.

        An entry point, not ``PYTEST_ADDOPTS``: a test that starts a pytest of its own
        under another interpreter would inherit the option and fail to import it.
        """
        try:
            done = subprocess.run(
                [venv_python, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"], capture_output=True,
                text=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=60, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise unknown("install-failed", f"the cached venv does not run ({exc.__class__.__name__})") from None
        site = Path(done.stdout.strip())
        if done.returncode != 0 or not site.is_dir():
            raise unknown("install-failed", "the cached venv does not run")
        runtime_files.copy_file(HERE / f"{SKIPS_MODULE}.py", site / f"{SKIPS_MODULE}.py")
        info = site / f"{SKIPS_MODULE}-1.0.dist-info"
        runtime_files.make_dirs(info)
        runtime_files.save_text(info / "METADATA", "Metadata-Version: 2.1\nName: remote-gate-skips\nVersion: 1.0\n")
        runtime_files.save_text(info / "entry_points.txt", f"[pytest11]\n{SKIPS_MODULE} = {SKIPS_MODULE}\n")

    def prepare_env(self) -> None:
        bin_dir = self.venv / BIN
        if os.name != "nt":
            # Gates name `.venv/bin/python`; the link gives them the cached one.
            os.symlink(str(self.venv), str(self.checkout / ".venv"))
            bin_dir = self.checkout / ".venv" / BIN
        tmp = self.work / "tmp"
        tmp.mkdir()  # runtime-write-exempt: the host's disposable work folder
        self.env = {
            **os.environ, "PATH": str(bin_dir) + os.pathsep + host_path(self.home), "VIRTUAL_ENV": str(bin_dir.parent),
            "TMPDIR": str(tmp), "FLEET_DATA_ROOT": str(self.work / "fleet-data"), SKIPS_ENV: str(self.skips_file),
            "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "GIT_TERMINAL_PROMPT": "0",
        }
        for sample in sorted((self.checkout / self.req["samples"]).glob("*.sample.*")) if self.req["samples"] else []:
            twin = sample.with_name(sample.name.replace(".sample.", ".", 1))
            if not twin.exists():
                shutil.copyfile(sample, twin)  # runtime-write-exempt: the host's disposable work folder

    def commands(self) -> None:
        """Run the declared commands in order; the first that is not green ends the run."""
        end = time.monotonic() + self.req["timeout_s"]
        total = len(self.req["commands"])
        for number, argv in enumerate(self.req["commands"], 1):
            name = f"command {number} of {total} ({' '.join(argv)[:120]})"
            left = end - time.monotonic()
            code = run_logged(argv, self.checkout, self.env, self.log, self.cap(left)) if left > 0 else None
            if code is None:
                raise unknown("timeout", f"{name} ran past the time budget")
            if code == NOT_CONFIRMED_EXIT:
                raise unknown("not-confirmed", f"{name} exited 3")
            if code != 0:
                raise Stop("fail", "gate-failed", f"{name} exited {code}")
        found = self.tree()
        if found != self.req["tree"]:
            raise unknown("tree-changed", "the gate changed the files it was testing")

    def run(self, stream: BinaryIO) -> Stop:
        try:
            self.unpack(stream)
            self.build_venv()
            self.prepare_env()
            self.commands()
        except Stop as stop:
            return stop
        except OSError as exc:
            return unknown("host-error", f"{exc.__class__.__name__}: {exc.strerror}")
        return Stop("pass", "ok")

    # -------------------------------------------------------------- reporting
    def scrub(self, text: str) -> str:
        """*text* without this host's folders: it goes into lines that may be made public."""
        for folder, instead in ((self.checkout, "."), (self.work, "<work>"), (self.home, "~")):
            for spelling in (os.path.realpath(str(folder)), str(folder)):
                text = text.replace(spelling, instead)
        return re.sub(r"://[^/@\s]*@", "://", text)

    def tail(self, lines: int) -> str:
        try:
            return "\n".join(self.log.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
        except OSError as exc:
            return f"(the log could not be read: {exc.__class__.__name__})"

    def skips(self) -> list[dict[str, str]] | None:
        """The tests no pytest pass ran, skipped or left out; None when no pytest run reported."""
        try:
            rows = [json.loads(line) for line in self.skips_file.read_text(encoding="utf-8").splitlines()]
        except (OSError, ValueError):
            return None
        kept: dict[tuple[str, str], dict[str, str]] = {}
        ran = {row["id"] for row in rows if row["kind"] == "ran"}
        for row in rows:
            if row["kind"] not in ("session", "ran") and row["id"] not in ran:
                kept[row["kind"], row["id"]] = {**row, "reason": self.scrub(row["reason"])}
        # A test one pass skipped and another left out is listed once, with why it was skipped.
        return [row for (kind, node), row in kept.items() if kind != "deselected" or ("skipped", node) not in kept]


def serve(request: dict[str, Any], stream: BinaryIO, work: Path, home: Path) -> dict[str, Any]:
    """The result of one request: the lock first, then the gate, the lock freed on every path."""
    started = time.monotonic()
    result: dict[str, Any] = {"tree": request["tree"], "skips": None, "log_tail": ""}
    lock, owner = home / ".mac-ci-lock", f"gate-{request['repo']}-{request['stamp']}"[:120]
    try:
        refuse_if_runner_busy()
        code, line = mac_lock.acquire(lock, owner, 0, LOCK_STALE_S)
        if code != mac_lock.EXIT_OK:
            raise unknown("busy" if code == mac_lock.EXIT_BUSY else "lock-unknown", line)
        try:
            # The runner may have picked up a job between the first look and the lock.
            refuse_if_runner_busy()
            gate = Gate(request, work, home)
            runtime_files.make_dirs(gate.results)
            prune(home / "remote-gate-results")
            stop = gate.run(stream)
            stop.detail = gate.scrub(stop.detail)
            result["skips"] = gate.skips()
            if request["log_lines"] and stop.word != "pass":
                result["log_tail"] = gate.scrub(gate.tail(request["log_lines"]))
        finally:
            code, line = mac_lock.release(lock, owner)
            if code != mac_lock.EXIT_OK:
                print(f"remote gate: {line}", file=sys.stderr)
    except Stop as early:
        stop = early
    except OSError as exc:
        stop = unknown("host-error", exc.__class__.__name__)
    return {**result, "word": stop.word, "reason": stop.reason, "detail": stop.detail,
            "seconds": int(time.monotonic() - started)}


def _ended(signum: int, _frame: object) -> None:
    raise SystemExit(128 + signum)


def main() -> int:
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            # Turned into an exit so that the lock is freed when the session goes away.
            signal.signal(getattr(signal, name), _ended)
    work = HERE.parents[1]
    os.chdir(str(Path.home()))
    try:
        request = json.loads((work / "request.json").read_text(encoding="utf-8"))
        print(RESULT_MARK + json.dumps(serve(request, sys.stdin.buffer, work, Path.home())), flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
