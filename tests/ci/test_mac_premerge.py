"""`scripts/ci/mac_premerge.py`: the verdict of a pre-merge Mac run, with a fake SSH runner.

The point is the three-way verdict: a pass (a flaky retry included) lets the
merge go, a fail blocks it, and anything the run could not establish (no host,
an unreachable Mac, a busy Mac, no result) is unknown, never a pass. Untrusted
values never reach the remote shell unchecked.
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "ci"))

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


def _check(ssh: FakeSsh, tests: Sequence[str] = ("tests/e2e/test_nav.py::test_tabs",), **kw):
    defaults = {"host": "runner@mac.example.com", "owner": "someone", "fetch": _fetch()}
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
        (FakeSsh(stdout="MAC_PREMERGE=unknown reason=the Mac is busy (owner=nightly-9-x age=12)\n", returncode=3),
         "the Mac is busy"),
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
        {"fetch": _fetch(sha=None, text=None, error="git fetch failed")},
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
        code, _, _ = mp.check("app-a", branch, [], "h", "someone", ssh=ssh, fetch=_fetch())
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
    remote = [shlex.split(a)[0] if a != "''" else "" for a in argv[9:]]
    assert remote == [
        "app-a", "https://github.com/someone/app-a.git", SHA,
        "https://github.com/someone/project-scaffolding.git", "main", "3.14",
        str(mp.DEFAULT_BUDGET_S), str(mp.DEFAULT_INSTALL_CAP_S), "20261203T000000Z",
        "requirements.txt", "tests/e2e --e2e-autoboot", "tests/e2e/a.py::t tests/e2e/b.py", "config",
    ]
    assert script == mp.REMOTE_SCRIPT.read_text(encoding="utf-8")
    assert timeout == mp.DEFAULT_BUDGET_S + mp.DEFAULT_INSTALL_CAP_S + mp.SSH_SLACK_S


def test_a_pull_request_head_is_fetched_by_its_pull_ref() -> None:
    fetch = _fetch()
    code, _, _ = mp.check("app-a", "pull/34/head", [], "h", "someone", ssh=FakeSsh(stdout="MAC_PREMERGE=pass\n"),
                          fetch=fetch)
    assert code == 0
    assert fetch.calls == [("https://github.com/someone/app-a.git", "refs/pull/34/head")]


def test_no_named_tests_runs_the_whole_suite() -> None:
    ssh = FakeSsh(stdout="MAC_PREMERGE=pass\n")
    _check(ssh, tests=[])
    assert ssh.calls[0][0][9 + 11] == "''"


def test_the_last_verdict_line_wins() -> None:
    out = "MAC_PREMERGE=pass\nlater output\nMAC_PREMERGE=fail seconds=3\n"
    assert mp.verdict_of(out) == ("fail", "MAC_PREMERGE=fail seconds=3")
    assert mp.verdict_of("MAC_PREMERGE=passing\n") is None


def test_the_remote_script_never_waits_for_the_lock_and_releases_it() -> None:
    script = mp.REMOTE_SCRIPT.read_text(encoding="utf-8")
    assert "acquire --lock \"$LOCK\" --owner \"$OWNER\" --wait 0" in script
    assert "trap cleanup EXIT" in script and "release --lock" in script
    assert "Runner.Worker" in script, "a running nightly job makes the check unknown"
    assert "-mtime +14" in script, "the venv cache and results are pruned after 14 days"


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
