"""Run a branch's e2e tests on the Mac's WebKit before it merges.

The nightly (``.github/workflows/nightly-mac.yml``) checks what already landed
on ``main``; this checks a pushed branch before it lands, so an iPhone-Safari
failure blocks the merge instead of turning the next night red
(``docs/testing/mac-runner.md``, "Pre-merge check"). The self-hosted runner never runs
on a pull request in this public repo, so this runs from the lane's own
``/issue-finish`` over the existing passwordless SSH instead:

    mac_premerge.py --repo app-launcher --branch fix/12-x --test tests/e2e/test_nav.py::test_tabs
    mac_premerge.py --repo app-launcher --branch fix/12-x          # no --test: the whole e2e suite
    mac_premerge.py --repo app-launcher --branch pull/34/head    # a pull request's head, branch deleted or not

The PC half reads the branch's ``[ci.nightly]`` table from one anonymous shallow
fetch, then sends ``mac_premerge_remote.sh`` to the Mac, which takes the shared
Mac lock (waiting up to ``LOCK_WAIT_S`` for a busy Mac), runs the tests on WebKit with the nightly's settings
in a disposable checkout with a cached venv, and reports. A private adopter's
anonymous fetch fails, so the PC retries with its own git credentials and sends
the tested tree to the Mac as a git bundle inside the script text; no credential
ever leaves the PC. The last line is the verdict:

* ``MAC_PREMERGE=pass`` (exit 0): every test passed, or failed once and passed
  on the retry (``flaky=N``, reported, not blocking); ``waited=N`` is the seconds
  spent waiting for a busy Mac;
* ``MAC_PREMERGE=fail`` (exit 1): a test failed twice; blocks the merge;
* ``MAC_PREMERGE=unknown reason=...`` (exit 3): no host configured, Mac
  unreachable (never waited for), a nightly job or the lock still there after the
  wait (``reason=lock-wait-expired``), the budget ran out, no result, the
  branch unreadable (anonymously and with the PC's credentials), the bundle not
  delivered. Never a pass; recorded in the finish report, not blocking.

The Mac's SSH destination (``user@host``) comes from ``--host`` or the
``MAC_PREMERGE_HOST`` environment variable, never from this repo. Results
(junit, traces, screenshots) stay on the Mac; only the verdict line is meant for
public text. Stdlib only, Python 3.11+.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import os
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import nightly_matrix as nm  # noqa: E402 -- needs the sys.path lines above

from src.no_window import NO_WINDOW  # noqa: E402 -- needs the sys.path lines above

REPO_ROOT = Path(__file__).resolve().parents[2]
REMOTE_SCRIPT = Path(__file__).with_name("mac_premerge_remote.sh")
HOST_ENV = "MAC_PREMERGE_HOST"
# The owner's ~10-minute budget for the tests themselves.
DEFAULT_BUDGET_S = 600
# A cold venv install happens once per requirements change; it gets its own cap
# so a first run's pip install is not charged to the tests.
DEFAULT_INSTALL_CAP_S = 900
# How long the Mac script waits for a busy Mac (a nightly job, or the lock held).
LOCK_WAIT_S = 900
# Clones, lock, WebKit check and SSH setup on top of the caps and the wait.
SSH_SLACK_S = 300
SSH_CONNECT_TIMEOUT_S = 15
SSH_UNREACHABLE = 255
# The Mac script's one marker line: where the base64 bundle goes, as the body of a quoted here-document.
BUNDLE_SLOT = "@@PREMERGE_BUNDLE_BASE64@@"
BUNDLE_ARG = "bundle"
# Stands in for an empty argument on the ssh command line; mac_premerge_remote.sh maps it back.
EMPTY_ARG = "@@EMPTY@@"
# A tree bigger than this is not streamed to the Mac in one script; the check reports unknown.
MAX_BUNDLE_BYTES = 64 * 1024 * 1024
# Allowance for pushing the bundle through ssh, charged on top of the other caps: 256 KiB a second.
BUNDLE_BYTES_PER_S = 256 * 1024
# The ref the snapshot commit lives on inside the throwaway work folder, and so inside the bundle.
BUNDLE_REF = "refs/premerge/tested"

_BRANCH = re.compile(r"^(?!-)(?!.*\.\.)[A-Za-z0-9._/-]{1,200}$")
# `pull/<N>/head` names a pull request's head commit, which GitHub keeps after the branch is deleted.
_PULL = re.compile(r"^pull/\d{1,7}/head$")
_HOST = re.compile(r"^(?!-)[A-Za-z0-9._@-]{1,200}$")
_OWNER = re.compile(r"^[A-Za-z0-9-]{1,100}$")
_ORIGIN = re.compile(r"github\.com[:/]([A-Za-z0-9-]+)/")
_VERDICT = re.compile(r"^MAC_PREMERGE=(pass|fail|unknown)\b.*$")
# A parametrized node id's `[...]` is outside the leg's character set; the
# function's every parameter runs instead, which can only widen the check.
_PARAMS = re.compile(r"\[[^\]]*\]$")

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_UNKNOWN = 3
_EXITS = {"pass": EXIT_PASS, "fail": EXIT_FAIL, "unknown": EXIT_UNKNOWN}

Ssh = Callable[[Sequence[str], str, float], "subprocess.CompletedProcess[str] | None"]
Fetch = Callable[[str, Path, str], tuple[str | None, str | None, str]]
Bundler = Callable[[Path, str], tuple[bytes | None, str]]


def ssh_bytes(argv: Sequence[str], data: bytes, timeout: float) -> subprocess.CompletedProcess[str] | None:
    """Run ssh with *data* on stdin; None when it cannot start or runs past *timeout*."""
    try:
        done = subprocess.run(
            list(argv), input=data, capture_output=True,
            creationflags=NO_WINDOW, timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return subprocess.CompletedProcess(
        done.args, done.returncode,
        done.stdout.decode("utf-8", errors="replace"), done.stderr.decode("utf-8", errors="replace"),
    )


def _ssh(argv: Sequence[str], script: str, timeout: float) -> subprocess.CompletedProcess[str] | None:
    """``ssh_bytes`` for a script: a text-mode pipe on Windows writes CRLF, which bash on the Mac cannot run."""
    return ssh_bytes(argv, script.encode("utf-8"), timeout)


def origin_owner(root: Path = REPO_ROOT) -> str | None:
    """The GitHub owner of this checkout's ``origin``; None when it cannot be read."""
    try:
        done = subprocess.run(
            ["git", "-C", str(root), "remote", "get-url", "origin"], capture_output=True, text=True,
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = _ORIGIN.search(done.stdout) if done.returncode == 0 else None
    return found.group(1) if found else None


def node_ids(raw: Sequence[str]) -> list[str] | None:
    """The node ids as the leg will take them; None when one is outside the allowed characters."""
    ids: list[str] = []
    for value in raw:
        node = _PARAMS.sub("", value.strip())
        if not nm._TOKEN.match(node) or node.startswith("-"):
            return None
        if node not in ids:
            ids.append(node)
    return ids


def ssh_argv(host: str, args: Sequence[str]) -> list[str]:
    """``ssh`` reading the script from stdin; the remote shell sees each argument quoted.

    An empty value goes as ``EMPTY_ARG``: Git for Windows' MSYS ``ssh`` strips the quotes of a
    quoted empty string, so the argument would vanish and shift the ones after it.
    """
    return [
        "ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={SSH_CONNECT_TIMEOUT_S}", host,
        "bash", "-s", "--", *(shlex.quote(a or EMPTY_ARG) for a in args),
    ]


def verdict_of(stdout: str) -> tuple[str, str] | None:
    """``(word, full line)`` of the last ``MAC_PREMERGE=`` line; None when there is none."""
    for line in reversed(stdout.splitlines()):
        found = _VERDICT.match(line.strip())
        if found:
            return found.group(1), found.group(0)
    return None


def fetch_authenticated(url: str, work: Path, ref: str) -> tuple[str | None, str | None, str]:
    """``nm.fetch_ref`` with this PC's own git credentials (never a prompt, never a token in the URL)."""
    return nm.fetch_ref(url, work, ref, authenticated=True)


def make_bundle(work: Path, sha: str) -> tuple[bytes | None, str]:
    """``(bundle bytes, error)`` carrying the tree of *sha*, from the shallow fetch in *work*.

    A bundle of the shallow commit itself cannot be unpacked: the parent its shallow
    boundary hides is not in it, so the Mac's fetch fails. A one-commit orphan made
    from the fetched tree has no parent to miss and checks out the identical tree.
    """
    identity = ("-c", "user.name=premerge", "-c", "user.email=premerge@localhost", "-c", "commit.gpgsign=false")
    made = nm._git(work, *identity, "commit-tree", f"{sha}^{{tree}}", "-m", "pre-merge snapshot")
    snapshot = made.stdout.strip() if made is not None and made.returncode == 0 else ""
    if not nm._SHA.match(snapshot):
        return None, "git commit-tree failed"
    for args in (("update-ref", BUNDLE_REF, snapshot), ("bundle", "create", "snapshot.bundle", BUNDLE_REF)):
        out = nm._git(work, *args)
        if out is None or out.returncode != 0:
            return None, f"git {args[0]} failed"
    try:
        data = (work / "snapshot.bundle").read_bytes()
    except OSError:
        return None, "the bundle file could not be read"
    if len(data) > MAX_BUNDLE_BYTES:
        return None, f"the bundle is over {MAX_BUNDLE_BYTES // (1024 * 1024)} MiB"
    return data, ""


def with_bundle(script: str, bundle: bytes) -> str | None:
    """*script* with *bundle* (base64, wrapped) in place of its slot; None when the script has no single slot."""
    if script.count(BUNDLE_SLOT) != 1:
        return None
    return script.replace(BUNDLE_SLOT, base64.encodebytes(bundle).decode("ascii").rstrip("\n"))


def check(
    repo: str, branch: str, tests: Sequence[str], host: str | None, owner: str | None, *,
    scaffold_ref: str = "main", budget_s: int = DEFAULT_BUDGET_S, install_cap_s: int = DEFAULT_INSTALL_CAP_S,
    ssh: Ssh = _ssh, fetch: Fetch = nm.fetch_ref, fetch_auth: Fetch = fetch_authenticated,
    bundler: Bundler = make_bundle, stamp: str | None = None,
) -> tuple[int, str, str]:
    """``(exit code, verdict line, Mac log)`` of one pre-merge check.

    A public adopter is read anonymously and cloned anonymously on the Mac. Only an
    unreadable anonymous fetch (a private adopter) moves to *fetch_auth* and a bundle.
    """
    def unknown(reason: str, log: str = "") -> tuple[int, str, str]:
        return EXIT_UNKNOWN, f"MAC_PREMERGE=unknown reason={nm.clean_reason(reason)}", log

    if not host:
        return unknown(f"no Mac host configured (--host or {HOST_ENV})")
    if not _HOST.match(host):
        return unknown("the Mac host is outside the allowed characters")
    if not nm._REPO_NAME.match(repo) or not _BRANCH.match(branch) or not _BRANCH.match(scaffold_ref):
        return unknown("repo or branch outside the allowed characters")
    if not owner or not _OWNER.match(owner):
        return unknown("could not tell the GitHub owner from origin (pass --owner)")
    ids = node_ids(tests)
    if ids is None:
        return unknown("a test id is outside the allowed characters")

    url = f"https://github.com/{owner}/{repo}.git"
    bundle: bytes | None = None
    with tempfile.TemporaryDirectory(prefix="mac-premerge-") as tmp:
        ref = f"refs/{branch}" if _PULL.match(branch) else f"refs/heads/{branch}"
        sha, text, error = fetch(url, Path(tmp) / "work", ref)
        if sha is None:
            sha, text, auth_error = fetch_auth(url, Path(tmp) / "auth", ref)
            if sha is None:
                return unknown(
                    f"could not read the pushed branch: the anonymous fetch failed ({error}) and "
                    f"no authentication is available ({auth_error})"
                )
            bundle, why = bundler(Path(tmp) / "auth", sha)
            if bundle is None:
                return unknown(f"could not bundle the branch commit ({why})")
    try:
        table = nm.parse_table(text)
    except ValueError as exc:
        return unknown(f"[ci.nightly] is unusable: {exc}")
    if "skip_reason" in table:
        return unknown(f"the repo opts out of the Mac: {table['skip_reason']}")
    if not table["e2e"]:
        return unknown("[ci.nightly] declares no e2e leg")

    run_stamp = stamp or dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    args = [
        repo, url, sha, f"https://github.com/{owner}/project-scaffolding.git", scaffold_ref,
        table["python"], str(budget_s), str(install_cap_s), run_stamp,
        " ".join(table["requirements"]), " ".join(table["e2e"]), " ".join(ids), table["samples"],
        str(LOCK_WAIT_S),
    ]
    try:
        script = REMOTE_SCRIPT.read_text(encoding="utf-8")
    except OSError:
        return unknown("the Mac-side script is missing from this checkout")
    timeout = budget_s + install_cap_s + LOCK_WAIT_S + SSH_SLACK_S
    if bundle is not None:
        args.append(BUNDLE_ARG)
        bundled = with_bundle(script, bundle)
        if bundled is None:
            return unknown("the Mac-side script has no slot for the bundle")
        script = bundled
        timeout += len(bundle) // BUNDLE_BYTES_PER_S
    done = ssh(ssh_argv(host, args), script, timeout)
    if done is None:
        if bundle is not None:
            return unknown("the bundle transfer failed: ssh could not run or ran past the time cap")
        return unknown("ssh could not run or ran past the time cap")
    log = done.stderr
    found = verdict_of(done.stdout)
    if found is None:
        if done.returncode == SSH_UNREACHABLE:
            if bundle is not None:
                return unknown("the bundle transfer failed: ssh could not connect to the Mac", log)
            return unknown("ssh could not connect to the Mac", log)
        return unknown(f"the Mac gave no verdict (exit {done.returncode})", log)
    word, line = found
    return _EXITS[word], line, log


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", required=True, help="adopter repo name (public: read anonymously; private: read with this PC's git credentials)")
    parser.add_argument("--branch", required=True, help="the pushed branch to test, or pull/<N>/head")
    parser.add_argument("--test", action="append", default=[], help="a test node id; repeat; none = the whole e2e suite")
    parser.add_argument("--host", default=os.environ.get(HOST_ENV), help=f"ssh destination; default ${HOST_ENV}")
    parser.add_argument("--owner", help="GitHub owner; default: the owner of this checkout's origin")
    parser.add_argument("--scaffold-ref", default="main", help="scaffold branch whose scripts the Mac runs")
    parser.add_argument("--budget", type=int, default=DEFAULT_BUDGET_S, help="seconds for the tests")
    parser.add_argument("--install-cap", type=int, default=DEFAULT_INSTALL_CAP_S, help="seconds for a cold venv install")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    code, line, log = check(
        args.repo, args.branch, args.test, args.host, args.owner or origin_owner(),
        scaffold_ref=args.scaffold_ref, budget_s=args.budget, install_cap_s=args.install_cap,
    )
    if log:
        sys.stderr.write(log if log.endswith("\n") else log + "\n")
    print(line, flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
