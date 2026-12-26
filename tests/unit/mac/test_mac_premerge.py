"""`scripts/ci/mac_premerge.py`: the verdict of a pre-merge Mac run, with a fake SSH runner.

The point is the three-way verdict: a pass (a flaky retry included) lets the
merge go, a fail blocks it, and anything the run could not establish (no host,
an unreachable Mac, a Mac still busy after the wait, no result) is unknown, never a pass. Untrusted
values never reach the remote shell unchecked.
"""

from __future__ import annotations

import base64
import os
import re
import shlex
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Sequence
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "ci"))

import mac_premerge as mp  # noqa: E402 -- needs the sys.path line above

SHA = "c" * 40
TABLE = """
[ci.nightly]
python       = "3.14"
requirements = ["requirements.txt"]
samples      = "config"
e2e          = ["tests/e2e", "--e2e-autoboot"]
"""


def _fetch(sha: str | None = SHA, text: str | None = TABLE, error: str = ""):
    calls: list[tuple[str, str]] = []

    def fetch(url: str, work: Path, branch: str):
        calls.append((url, branch))
        return sha, text, error

    fetch.calls = calls  # type: ignore[attr-defined]
    return fetch


class FakeSsh:
    """Records the ssh call and answers with a canned remote result."""

    def __init__(self, stdout: str = "", returncode: int = 0, stderr: str = "", raises: bool = False) -> None:
        self.stdout, self.returncode, self.stderr, self.raises = stdout, returncode, stderr, raises
        self.calls: list[tuple[list[str], str, float]] = []

    def __call__(self, argv: Sequence[str], script: str, timeout: float):
        self.calls.append((list(argv), script, timeout))
        if self.raises:
            return None
        return subprocess.CompletedProcess(list(argv), self.returncode, self.stdout, self.stderr)


def _never_authenticated(url: str, work: Path, ref: str):
    raise AssertionError("a public adopter must never reach the authenticated path")


def _check(ssh: FakeSsh, tests: Sequence[str] = ("tests/e2e/test_nav.py::test_tabs",), **kw):
    defaults = {
        "host": "runner@mac.example.com", "owner": "someone", "fetch": _fetch(),
        "fetch_auth": _never_authenticated,
    }
    defaults.update(kw)
    return mp.check("app-a", "fix/12-nav", tests, ssh=ssh, stamp="20261203T000000Z", **defaults)


def test_a_passing_run_is_pass() -> None:
    ssh = FakeSsh(stdout="noise\nMAC_PREMERGE=pass seconds=42\n", stderr="pytest log\n")
    code, line, log = _check(ssh)
    assert (code, line, log) == (0, "MAC_PREMERGE=pass seconds=42", "pytest log\n")


def test_a_flaky_retry_passes_and_is_reported() -> None:
    code, line, _ = _check(FakeSsh(stdout="MAC_PREMERGE=pass flaky=2 seconds=80\n"))
    assert code == 0 and "flaky=2" in line


def test_a_failing_run_blocks() -> None:
    ssh = FakeSsh(stdout="MAC_PREMERGE=fail seconds=90\n", returncode=1)
    assert _check(ssh)[:2] == (1, "MAC_PREMERGE=fail seconds=90")


@pytest.mark.parametrize(
    ("ssh", "reason"),
    [
        (FakeSsh(returncode=255, stderr="ssh: connect to host refused\n"), "ssh could not connect"),
        (FakeSsh(raises=True), "ran past the time cap"),
        (FakeSsh(stdout="half a log\n", returncode=0), "gave no verdict"),
        (FakeSsh(stdout="MAC_PREMERGE=unknown reason=lock-wait-expired waited=900 (owner=nightly-9-x age=12)\n",
                 returncode=3), "lock-wait-expired"),
    ],
)
def test_anything_unestablished_is_unknown(ssh: FakeSsh, reason: str) -> None:
    code, line, _ = _check(ssh)
    assert code == 3
    assert line.startswith("MAC_PREMERGE=unknown") and reason in line


def test_no_host_is_unknown_without_any_call() -> None:
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass\n")
    code, line, _ = _check(ssh, host=None)
    assert code == 3 and mp.HOST_ENV in line
    assert ssh.calls == []


@pytest.mark.parametrize(
    "kw",
    [
        {"host": "-oProxyCommand=evil"},
        {"owner": None},
        {"fetch": _fetch(sha=None, text=None, error="git fetch failed"),
         "fetch_auth": _fetch(sha=None, text=None, error="git fetch failed")},
        {"fetch": _fetch(text='[ci.nightly]\nskip_reason = "needs the tray"\n')},
        {"fetch": _fetch(text='[ci.nightly]\npython = "3.14"\nrequirements = ["r.txt"]\nunit = ["tests"]\n')},
        {"fetch": _fetch(text=None)},
    ],
)
def test_unusable_inputs_are_unknown_before_ssh(kw: dict) -> None:
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass\n")
    code, line, _ = _check(ssh, **kw)
    assert code == 3 and line.startswith("MAC_PREMERGE=unknown reason=")
    assert ssh.calls == []


@pytest.mark.parametrize("bad", ["tests/e2e/x.py::t;rm -rf ~", "$(id)", "-k", "a`b`"])
def test_a_test_id_outside_the_allowed_characters_is_unknown(bad: str) -> None:
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass\n")
    code, line, _ = _check(ssh, tests=[bad])
    assert code == 3 and "test id" in line
    assert ssh.calls == []


def test_a_bad_branch_is_unknown() -> None:
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass\n")
    for branch in ("../main", "-x", "a b"):
        code, _, _ = mp.check("app-a", branch, [], "h", "someone", ssh=ssh, fetch=_fetch(),
                              fetch_auth=_never_authenticated)
        assert code == 3
    assert ssh.calls == []


def test_parametrized_ids_run_their_function_once() -> None:
    assert mp.node_ids(["t.py::f[a]", "t.py::f[b-c]", "t.py::g"]) == ["t.py::f", "t.py::g"]


def test_the_remote_call_carries_the_branch_commit_and_table() -> None:
    fetch = _fetch()
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass\n")
    _check(ssh, fetch=fetch, tests=["tests/e2e/a.py::t", "tests/e2e/b.py"])
    assert fetch.calls == [("https://github.com/someone/app-a.git", "refs/heads/fix/12-nav")]
    (argv, script, timeout), = ssh.calls
    assert argv[:6] == ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={mp.SSH_CONNECT_TIMEOUT_S}",
                        "runner@mac.example.com"]
    assert argv[6:9] == ["bash", "-s", "--"]
    remote = [shlex.split(a)[0] for a in argv[9:]]
    assert remote == [
        "app-a", "https://github.com/someone/app-a.git", SHA,
        "https://github.com/someone/project-scaffolding.git", "main", "3.14",
        str(mp.DEFAULT_BUDGET_S), str(mp.DEFAULT_INSTALL_CAP_S), "20261203T000000Z",
        "requirements.txt", "tests/e2e --e2e-autoboot", "tests/e2e/a.py::t tests/e2e/b.py", "config",
        str(mp.LOCK_WAIT_S),
    ]
    assert script == mp.REMOTE_SCRIPT.read_text(encoding="utf-8")
    assert timeout == mp.DEFAULT_BUDGET_S + mp.DEFAULT_INSTALL_CAP_S + mp.LOCK_WAIT_S + mp.SSH_SLACK_S


def test_a_pull_request_head_is_fetched_by_its_pull_ref() -> None:
    fetch = _fetch()
    code, _, _ = mp.check("app-a", "pull/34/head", [], "h", "someone", ssh=FakeSsh(stdout="MAC_PREMERGE=pass\n"),
                          fetch=fetch, fetch_auth=_never_authenticated)
    assert code == 0
    assert fetch.calls == [("https://github.com/someone/app-a.git", "refs/pull/34/head")]


def test_no_named_tests_runs_the_whole_suite() -> None:
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass\n")
    _check(ssh, tests=[])
    assert ssh.calls[0][0][9 + 11] == mp.EMPTY_ARG


def test_no_empty_argument_reaches_the_ssh_command_line() -> None:
    """An MSYS ssh (Git Bash) drops a quoted empty argument, so every empty value goes as a word."""
    argv = mp.ssh_argv("h", ["a", "", "b c", ""])
    assert argv[9:] == ["a", mp.EMPTY_ARG, "'b c'", mp.EMPTY_ARG]
    assert "''" not in argv and "" not in argv


def _remote_args(argv: Sequence[str]) -> list[str] | None:
    """Run the Mac script's own argument block on *argv* (as ssh delivers it); None when no bash can."""
    bash = shutil.which("bash")
    if bash is None or sys.platform == "win32" and "system32" in bash.lower():
        return None
    script = mp.REMOTE_SCRIPT.read_text(encoding="utf-8")
    block = re.search(r"^EMPTY_ARG=.*?^BUNDLE=\$\{15:-\}\n", script, re.S | re.M)
    assert block, "the script maps the empty-argument word back before using its arguments"
    names = "REPO ADOPTER_URL SHA SCAFFOLD_URL SCAFFOLD_REF PYVER BUDGET INSTALL_CAP STAMP REQS E2E TESTS SAMPLES LOCK_WAIT BUNDLE"
    show = "\n".join(f'printf "<%s>\\n" "${n}"' for n in names.split())
    done = subprocess.run(
        [bash, "-c", f"set -u\n{block.group(0)}\n{show}", "bash", *argv],
        capture_output=True, text=True, creationflags=mp.NO_WINDOW, timeout=30, check=False,
    )
    assert done.returncode == 0, done.stderr
    return [line[1:-1] for line in done.stdout.splitlines()]


def test_the_mac_script_maps_the_empty_word_back_without_shifting_arguments() -> None:
    sent = ["r", "u", "s", "su", "ref", "3.14", "600", "900", "stamp", "requirements.txt",
            "tests/e2e --e2e-autoboot", "", "", "900"]
    got = _remote_args([mp.EMPTY_ARG if a == "" else a for a in sent])
    if got is None:
        pytest.skip("no bash to run the Mac script's argument block")
    assert got == [*sent, ""], "tests and samples are empty, the bundle word is absent, nothing shifted"


def test_the_empty_word_is_the_same_on_both_halves() -> None:
    script = mp.REMOTE_SCRIPT.read_text(encoding="utf-8")
    assert f"EMPTY_ARG='{mp.EMPTY_ARG}'" in script


def test_the_last_verdict_line_wins() -> None:
    out = "MAC_PREMERGE=pass\nlater output\nMAC_PREMERGE=fail seconds=3\n"
    assert mp.verdict_of(out) == ("fail", "MAC_PREMERGE=fail seconds=3")
    assert mp.verdict_of("MAC_PREMERGE=passing\n") is None


def test_the_remote_script_waits_for_the_lock_and_releases_it() -> None:
    script = mp.REMOTE_SCRIPT.read_text(encoding="utf-8")
    assert "acquire --lock \"$LOCK\" --owner \"$OWNER\" --wait \"$left\"" in script
    assert "waited=$WAITED" in script, "a pass says how long it waited"
    assert mp.LOCK_WAIT_S == 900
    assert "trap cleanup EXIT" in script and "release --lock" in script
    assert "Runner.Worker" in script, "a running nightly job makes the check unknown"
    assert "-mtime +14" in script, "the venv cache and results are pruned after 14 days"


def _worker_probe(tmp_path: Path, ps_output: str) -> str | None:
    """Run the script's own `runner_worker` against a stub `ps`; None when no bash can run it."""
    bash = shutil.which("bash")
    if bash is None or sys.platform == "win32" and "system32" in bash.lower():
        return None
    script = mp.REMOTE_SCRIPT.read_text(encoding="utf-8")
    fn = re.search(r"^runner_worker\(\) \{\n.*?^\}\n", script, re.S | re.M)
    assert fn, "the script defines runner_worker"
    (tmp_path / "ps.out").write_text(ps_output, encoding="utf-8", newline="\n")
    stub = tmp_path / "ps"
    stub.write_text(f"#!/bin/sh\ncat '{(tmp_path / 'ps.out').as_posix()}'\n", encoding="utf-8", newline="\n")
    stub.chmod(0o755)
    # A drive letter's colon would split the PATH entry; Git Bash spells C:/x as /c/x.
    stub_dir = re.sub(r"^([A-Za-z]):", lambda m: "/" + m.group(1).lower(), tmp_path.as_posix())
    done = subprocess.run(
        [bash, "-c", f"PATH='{stub_dir}':$PATH; {fn.group(0)}\nrunner_worker"],
        capture_output=True, text=True, creationflags=mp.NO_WINDOW, timeout=30, check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


LISTENER = "  200   100  31-18:05:55 /srv/actions-runner/bin/Runner.Listener run --startuptype service\n"


def test_an_idle_runner_is_not_busy_however_the_name_appears(tmp_path: Path) -> None:
    """Only a process whose executable is Runner.Worker is a job; a command line that names it is not."""
    ps = LISTENER + (
        "  301   300  00:09 bash -c sleep 4; pgrep -fl Runner.Worker\n"
        "  302   300  00:09 grep Runner.Worker\n"
        "  303     1  12:00 /usr/bin/less /srv/actions-runner/_diag/Runner.Worker.log\n"
    )
    out = _worker_probe(tmp_path, ps)
    if out is None:
        pytest.skip("no bash to run the Mac script's function")
    assert out == ""


def test_a_real_worker_is_busy_and_the_verdict_names_its_pid_and_age(tmp_path: Path) -> None:
    ps = LISTENER + "  400   200  00:12:07 /srv/actions-runner/bin/Runner.Worker spawnclient 1 2\n"
    out = _worker_probe(tmp_path, ps)
    if out is None:
        pytest.skip("no bash to run the Mac script's function")
    assert out == "pid=400 age=00:12:07 parent=listener"


def test_an_orphaned_worker_still_counts_and_is_reported_as_orphaned(tmp_path: Path) -> None:
    ps = "  500     1  2-03:00:00 /srv/actions-runner/bin/Runner.Worker spawnclient 1 2\n"
    out = _worker_probe(tmp_path, ps)
    if out is None:
        pytest.skip("no bash to run the Mac script's function")
    assert out == "pid=500 age=2-03:00:00 parent=other"


def test_the_busy_reason_carries_the_matched_worker() -> None:
    script = mp.REMOTE_SCRIPT.read_text(encoding="utf-8")
    assert 'Runner.Worker $worker"' in script, "the expired wait names the pid and age it matched"
    assert "pgrep -f Runner.Worker" not in script


def test_the_script_reaches_ssh_as_lf_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    """A text-mode pipe on Windows turns every newline into CRLF, which bash on the Mac cannot run."""
    seen: dict[str, object] = {}

    def fake_run(argv, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(argv, 0, b"MAC_PREMERGE=pass\n", b"log\n")

    monkeypatch.setattr(mp.subprocess, "run", fake_run)
    done = mp._ssh(["ssh", "h", "bash", "-s"], "set -u\nverdict() {\n}\n", 5)
    assert seen["input"] == b"set -u\nverdict() {\n}\n"
    assert not seen.get("text") and "encoding" not in seen
    assert done is not None and (done.stdout, done.stderr) == ("MAC_PREMERGE=pass\n", "log\n")


# A lock that frees FREE_AFTER seconds after it is first asked for, so only a long enough --wait gets it.
_FAKE_LOCK = """
fake_lock() {
  local cmd=$2 wait=0
  echo "$cmd" >>"$CALLS"
  [ "$cmd" = acquire ] || return 0
  shift 2
  while [ $# -gt 0 ]; do [ "$1" = --wait ] && wait=$2; shift; done
  if [ "$wait" -ge "$FREE_AFTER" ]; then
    sleep "$FREE_AFTER"; echo "LOCK=acquired owner=me"
  else
    sleep "$wait"; echo "LOCK=held owner=nightly-9-x age=12"
  fi
}
"""


def _take_mac(tmp_path: Path, *, bound: int, free_after: int = 0, worker_looks: int = 0) -> tuple[str, list[str]]:
    """Run the script's own `take_mac` with a fake lock and a runner busy for the first *worker_looks* looks."""
    calls, looks = tmp_path / "calls", tmp_path / "looks"
    calls.touch()
    looks.touch()
    code = (
        _script_functions("verdict", "finish", "take_mac")
        + _FAKE_LOCK
        + f"CALLS='{calls.as_posix()}' LOOKS='{looks.as_posix()}' FREE_AFTER={free_after}\n"
        + 'runner_worker() { echo x >>"$LOOKS"\n'
        + f'  [ "$(wc -l <"$LOOKS")" -gt {worker_looks} ] || echo "pid=4 age=00:01 parent=listener"; }}\n'
        + f"TOOLS=fake_lock MAC_LOCK=unused LOCK=unused OWNER=me STALE=60 POLL=1 WAITED=0 HAVE_LOCK=0 LOCK_WAIT={bound}\n"
        + '(take_mac && echo "GOT waited=$WAITED held=$HAVE_LOCK") || echo "exit=$?"'
    )
    return _bash(code), calls.read_text(encoding="utf-8").split()


def test_a_held_lock_is_waited_for_within_the_bound(tmp_path: Path) -> None:
    out, _ = _take_mac(tmp_path, bound=30, free_after=2)
    got = re.fullmatch(r"GOT waited=(\d+) held=1", out)
    assert got and int(got.group(1)) >= 1, out


def test_a_lock_held_past_the_bound_is_lock_wait_expired(tmp_path: Path) -> None:
    out, _ = _take_mac(tmp_path, bound=2, free_after=30)
    assert re.fullmatch(
        r"MAC_PREMERGE=unknown reason=lock-wait-expired waited=\d+ \(owner=nightly-9-x age=12\)\nexit=3", out,
    ), out


def test_a_nightly_job_is_waited_out_and_the_lock_is_not_held_meanwhile(tmp_path: Path) -> None:
    out, calls = _take_mac(tmp_path, bound=30, worker_looks=2)
    assert out.startswith("GOT waited=") and out.endswith("held=1"), out
    assert calls == ["acquire"]


def test_a_job_that_starts_as_the_lock_is_taken_gets_the_lock_back(tmp_path: Path) -> None:
    calls_file, looks = tmp_path / "calls", tmp_path / "looks"
    code_worker = 1  # idle on the first look, busy on the look after the lock
    calls_file.touch()
    looks.touch()
    out = _bash(
        _script_functions("verdict", "finish", "take_mac")
        + _FAKE_LOCK
        + f"CALLS='{calls_file.as_posix()}' LOOKS='{looks.as_posix()}' FREE_AFTER=0\n"
        + 'runner_worker() { echo x >>"$LOOKS"\n'
        + f'  [ "$(wc -l <"$LOOKS")" -ne {code_worker + 1} ] || echo "pid=4 age=00:01 parent=listener"; }}\n'
        + "TOOLS=fake_lock MAC_LOCK=unused LOCK=unused OWNER=me STALE=60 POLL=1 WAITED=0 HAVE_LOCK=0 LOCK_WAIT=30\n"
        + 'take_mac && echo "held=$HAVE_LOCK"'
    )
    assert out == "held=1"
    assert calls_file.read_text(encoding="utf-8").split() == ["acquire", "release", "acquire"]


def test_a_nightly_job_past_the_bound_is_lock_wait_expired_without_taking_the_lock(tmp_path: Path) -> None:
    out, calls = _take_mac(tmp_path, bound=1, worker_looks=99)
    assert "reason=lock-wait-expired" in out and "Runner.Worker pid=4" in out and out.endswith("exit=3"), out
    assert calls == []


def test_an_unreachable_mac_or_no_host_is_answered_without_a_second_try() -> None:
    ssh = FakeSsh(returncode=mp.SSH_UNREACHABLE, stderr="ssh: connect refused\n")
    assert "lock-wait" not in _check(ssh)[1] and len(ssh.calls) == 1
    silent = FakeSsh()
    assert _check(silent, host=None)[0] == 3 and silent.calls == []


# ---------------------------------------------------------------- a private adopter: PC credentials, bundle to the Mac
BUNDLE = b"# v2 git bundle\n\x00\xff" * 40
SECRET = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0" * 2
# What a credential looks like in a URL, a header or a token: none of it may reach the Mac or a public line.
TOKEN_SHAPED = re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w+|https?://[^/\s@]+@|\bBearer\b|x-access-token", re.I)


def _bundler(data: bytes | None = BUNDLE, why: str = "git bundle failed"):
    calls: list[tuple[Path, str]] = []

    def bundler(work: Path, sha: str):
        calls.append((work, sha))
        return data, ("" if data is not None else why)

    bundler.calls = calls  # type: ignore[attr-defined]
    return bundler


def _private(ssh: FakeSsh, **kw):
    """A private adopter: the anonymous read fails, the PC's own credentials succeed."""
    auth = kw.pop("fetch_auth", _fetch())
    defaults = {"fetch": _fetch(sha=None, text=None, error="git fetch failed"), "fetch_auth": auth,
                "bundler": _bundler()}
    defaults.update(kw)
    return _check(ssh, **defaults)


def test_a_public_adopter_never_reaches_the_authenticated_path() -> None:
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass seconds=1\n")
    bundler = _bundler()
    code, _, _ = _check(ssh, bundler=bundler)
    assert code == 0
    assert bundler.calls == []
    (argv, script, _), = ssh.calls
    assert len(argv) == 9 + 14, "the anonymous path sends fourteen arguments and no bundle word"
    assert script == mp.REMOTE_SCRIPT.read_text(encoding="utf-8")


def test_a_private_adopter_is_read_with_the_pc_credentials_then_bundled() -> None:
    auth, bundler = _fetch(), _bundler()
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass seconds=42\n")
    code, line, _ = _private(ssh, fetch_auth=auth, bundler=bundler)
    assert (code, line) == (0, "MAC_PREMERGE=pass seconds=42")
    assert auth.calls == [("https://github.com/someone/app-a.git", "refs/heads/fix/12-nav")]
    (work, sha), = bundler.calls
    assert sha == SHA and work.name == "auth"


def test_the_bundle_reaches_the_mac_script_and_nothing_else_changes() -> None:
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass\n")
    _private(ssh)
    (argv, script, timeout), = ssh.calls
    assert argv[9 + 14] == "bundle" and len(argv) == 9 + 15
    plain = mp.REMOTE_SCRIPT.read_text(encoding="utf-8")
    encoded = base64.encodebytes(BUNDLE).decode("ascii").rstrip("\n")
    assert script == plain.replace(mp.BUNDLE_SLOT, encoded)
    assert base64.b64decode(encoded) == BUNDLE
    assert mp.BUNDLE_SLOT not in script
    assert timeout == mp.DEFAULT_BUDGET_S + mp.DEFAULT_INSTALL_CAP_S + mp.LOCK_WAIT_S + mp.SSH_SLACK_S + len(BUNDLE) // mp.BUNDLE_BYTES_PER_S


def test_the_mac_script_has_one_quoted_slot_and_no_credential_parameter() -> None:
    script = mp.REMOTE_SCRIPT.read_text(encoding="utf-8")
    assert script.count(mp.BUNDLE_SLOT) == 1
    assert f"<<'PREMERGE_BUNDLE_END'\n{mp.BUNDLE_SLOT}\nPREMERGE_BUNDLE_END\n" in script, "a quoted here-document: nothing expands"
    assert max(int(n) for n in re.findall(r"\$\{(\d+)", script)) == 15, "the script reads arguments 1-15 only"
    assert not re.search(r"[A-Z_]*(TOKEN|PASSW|SECRET|CRED)[A-Z_]*", script), "no variable or argument holds a credential"
    assert not TOKEN_SHAPED.search(script)


@pytest.mark.parametrize(
    ("kw", "reason"),
    [
        ({"fetch_auth": _fetch(sha=None, text=None, error="git fetch failed")},
         "the anonymous fetch failed (git fetch failed) and no authentication is available (git fetch failed)"),
        ({"bundler": _bundler(None, "git bundle failed")}, "could not bundle the branch commit (git bundle failed)"),
    ],
)
def test_a_private_adopter_that_cannot_be_read_or_bundled_is_unknown_before_ssh(kw: dict, reason: str) -> None:
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass\n")
    code, line, _ = _private(ssh, **kw)
    assert code == 3 and reason in line
    assert ssh.calls == []


@pytest.mark.parametrize(
    "ssh",
    [
        FakeSsh(raises=True),
        FakeSsh(returncode=255, stderr="ssh: connect refused\n"),
        FakeSsh(stdout="MAC_PREMERGE=unknown reason=the bundle transfer failed: the Mac could not unpack it\n",
                returncode=3),
    ],
)
def test_a_failed_bundle_transfer_is_its_own_unknown_reason(ssh: FakeSsh) -> None:
    code, line, _ = _private(ssh)
    assert code == 3 and "the bundle transfer failed" in line
    assert "no authentication is available" not in line, "never confused with the unreadable-branch reason"


def test_a_script_without_a_bundle_slot_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mp, "BUNDLE_SLOT", "@@NOT-IN-THE-SCRIPT@@")
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass\n")
    code, line, _ = _private(ssh)
    assert code == 3 and "no slot for the bundle" in line
    assert ssh.calls == []


def test_no_credential_reaches_argv_the_script_the_log_or_the_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "GIT_ASKPASS_TOKEN"):
        monkeypatch.setenv(name, SECRET)
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass seconds=3\n", stderr="pytest log\n")
    code, line, log = _private(ssh)
    assert code == 0
    (argv, script, _), = ssh.calls
    sent = script.replace(base64.encodebytes(BUNDLE).decode("ascii").rstrip("\n"), "")
    for text in (" ".join(argv), sent, line, log):
        assert SECRET not in text and not TOKEN_SHAPED.search(text)
    assert not any("credential" in a.lower() for a in argv), "no credential parameter exists"


def _git_env_of(call: dict) -> tuple[list[str], dict[str, str]]:
    return call["argv"], call["env"]


@pytest.mark.parametrize("authenticated", [False, True])
def test_only_the_retry_keeps_the_credential_helper_and_neither_prompts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, authenticated: bool,
) -> None:
    seen: list[dict] = []

    def fake_run(argv, **kw):
        seen.append({"argv": list(argv), "env": kw["env"]})
        return subprocess.CompletedProcess(argv, 1, "", "")

    # An inherited value would read as one `_git` added.
    monkeypatch.delenv("GCM_INTERACTIVE", raising=False)
    monkeypatch.setattr(mp.nm.subprocess, "run", fake_run)
    fetch = mp.fetch_authenticated if authenticated else mp.nm.fetch_ref
    assert fetch("https://github.com/someone/app-a.git", tmp_path / "w", "refs/heads/x")[0] is None
    argv, env = _git_env_of(seen[0])
    assert ("credential.helper=" in argv) is (not authenticated)
    assert env["GIT_TERMINAL_PROMPT"] == "0", "a missing credential fails at once, never waits for a person"
    assert ("GCM_INTERACTIVE" in env) is authenticated
    assert not any("@" in a for a in argv), "no token in the URL"


def _git(cwd: Path, *args: str, check: bool = True) -> str:
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=check,
                          stdin=subprocess.DEVNULL, creationflags=mp.NO_WINDOW)
    return done.stdout.strip()


def test_a_shallow_fetch_bundles_into_a_checkout_with_the_same_tree(tmp_path: Path) -> None:
    """The probe: a bundle of the shallow commit itself cannot be unpacked; the one-commit snapshot can."""
    src = tmp_path / "src"
    src.mkdir()
    _git(src, "init", "-q")
    parent = ""
    for n in (1, 2, 3):
        (src / f"f{n}.txt").write_text(f"{n}\n", encoding="utf-8")
        _git(src, "add", "-A")
        tree = _git(src, "write-tree")
        parent = _git(src, "-c", "user.name=t", "-c", "user.email=t@localhost", "commit-tree", tree,
                      *(["-p", parent] if parent else []), "-m", f"c{n}")
    _git(src, "update-ref", "refs/heads/main", parent)

    work = tmp_path / "work"
    sha, _, error = mp.nm.fetch_ref(src.as_uri(), work, "refs/heads/main")
    assert (sha, error) == (parent, ""), "a shallow fetch of the local repo works"

    # The bundle of the shallow commit itself is refused by the receiver: the parent is missing.
    _git(work, "update-ref", "refs/premerge/raw", sha)
    _git(work, "bundle", "create", str(tmp_path / "raw.bundle"), "refs/premerge/raw")
    raw_recv = tmp_path / "raw-recv"
    raw_recv.mkdir()
    _git(raw_recv, "init", "-q")
    assert subprocess.run(["git", "-C", str(raw_recv), "fetch", "-q", str(tmp_path / "raw.bundle"), "refs/premerge/raw"],
                          capture_output=True, stdin=subprocess.DEVNULL, creationflags=mp.NO_WINDOW).returncode != 0

    data, error = mp.make_bundle(work, sha)
    assert error == "" and data is not None
    bundle_file = tmp_path / "snapshot.bundle"
    bundle_file.write_bytes(data)
    recv = tmp_path / "recv"
    recv.mkdir()
    _git(recv, "init", "-q")
    _git(recv, "fetch", "-q", str(bundle_file), mp.BUNDLE_REF)
    _git(recv, "checkout", "-q", "FETCH_HEAD")
    assert sorted(p.name for p in recv.iterdir() if p.is_file()) == ["f1.txt", "f2.txt", "f3.txt"]
    assert _git(recv, "rev-parse", "FETCH_HEAD^{tree}") == _git(src, "rev-parse", f"{parent}^{{tree}}")
    assert _git(recv, "rev-list", "--count", "FETCH_HEAD") == "1", "no history, so nothing for the shallow boundary to miss"


def test_a_bundle_over_the_size_cap_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def fake_git(cwd: Path, *args: str, **kw):
        if args[-1] == "pre-merge snapshot":
            return subprocess.CompletedProcess(args, 0, "d" * 40 + "\n", "")
        if args[:2] == ("bundle", "create"):
            (cwd / "snapshot.bundle").write_bytes(b"x" * 10)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(mp.nm, "_git", fake_git)
    monkeypatch.setattr(mp, "MAX_BUNDLE_BYTES", 5)
    data, error = mp.make_bundle(tmp_path, SHA)
    assert data is None and "MiB" in error


def _git_bash() -> str | None:
    """A bash that shares this host's paths: Git's on Windows, where `bash` on PATH may be WSL's."""
    if sys.platform != "win32":
        return shutil.which("bash")
    git = shutil.which("git")
    found = [p / "bin" / "bash.exe" for p in Path(git).parents] if git else []
    return next((str(p) for p in found if p.is_file()), None)


def _script_functions(*names: str) -> str:
    script = mp.REMOTE_SCRIPT.read_text(encoding="utf-8")
    found = [re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", script, re.S | re.M) for name in names]
    assert all(found), f"the script defines {names}"
    return "".join(match.group(0) for match in found if match)


def _bash(code: str, **env: str) -> str:
    bash = _git_bash()
    if bash is None:
        pytest.skip("no bash to run the Mac script's functions")
    done = subprocess.run(
        [bash, "-c", f"set -uo pipefail\n{code}"], capture_output=True, text=True, encoding="utf-8",
        errors="replace", env={**os.environ, **env}, creationflags=mp.NO_WINDOW, timeout=180, check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _wheel(path: Path) -> None:
    info = "tiny-1.0.dist-info"
    path.parent.mkdir(parents=True)
    with zipfile.ZipFile(path, "w") as wheel:
        wheel.writestr(f"{info}/METADATA", "Metadata-Version: 2.1\nName: tiny\nVersion: 1.0\n")
        wheel.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        wheel.writestr(f"{info}/RECORD", "")


# The Mac's interpreter layout (bin/python) on every host: a Windows venv has Scripts/python.exe.
# Called as `$PY -m venv <dir>`, so "$3" is the venv folder.
_MAC_LAYOUT = """#!/bin/bash
'@REAL@' -m venv "$3" || exit
[ -e "$3/bin/python" ] && exit
mkdir -p "$3/bin"
printf '#!/bin/bash\\nexec "%s/Scripts/python.exe" "$@"\\n' "$3" >"$3/bin/python"
chmod +x "$3/bin/python"
"""


def _build_venv(tmp_path: Path, *, wheel: bool) -> str:
    """Run the Mac script's own `build_venv`, with a real venv and pip, on a relative `file:` wheel."""
    work = tmp_path / "mac-premerge.Ab12Cd"
    adopter = work / "adopter"
    adopter.mkdir(parents=True)
    name = "tiny-1.0-py3-none-any.whl"
    (adopter / "requirements.txt").write_text(f"tiny @ file:./wheels/{name}\n", encoding="utf-8")
    if wheel:
        _wheel(adopter / "wheels" / name)
    stub = tmp_path / "interpreter"
    stub.write_text(_MAC_LAYOUT.replace("@REAL@", Path(sys.executable).as_posix()), encoding="utf-8", newline="\n")
    stub.chmod(0o755)
    code = (
        _script_functions("capped", "install_error", "build_venv")
        + f"WORK='{work.as_posix()}' PY='{stub.as_posix()}' VENV='{(tmp_path / 'venv').as_posix()}'\n"
        + "INSTALL_CAP=150 REQS=requirements.txt REASON=''\n"
        + 'build_venv && echo built || echo "$REASON"'
    )
    return _bash(code, PIP_NO_INDEX="1", PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1")


def test_a_relative_file_wheel_installs_from_the_checkout(tmp_path: Path) -> None:
    assert _build_venv(tmp_path, wheel=True) == "built"


def test_a_failed_install_names_the_pip_error_without_the_work_folder(tmp_path: Path) -> None:
    reason = _build_venv(tmp_path, wheel=False)
    assert reason.startswith("installing the requirements failed: ERROR:")
    assert "tiny-1.0-py3-none-any.whl" in reason and "mac-premerge." not in reason


def test_the_install_error_drops_this_macs_folders_and_url_credentials(tmp_path: Path) -> None:
    log = tmp_path / "install.log"
    log.write_text(
        "noise\nERROR: No such file: '/private/var/folders/x/T//mac-premerge.Ab12Cd/adopter/a.whl' `|`\n"
        "ERROR: 401 from https://user:secret@index.example/simple under /srv/home/cache\n",
        encoding="utf-8", newline="\n",
    )
    got = _bash(_script_functions("install_error") + f"HOME=/srv/home\ninstall_error '{log.as_posix()}'")
    assert got == "ERROR: No such file: 'a.whl'  ERROR: 401 from https://index.example/simple under ~/cache"
