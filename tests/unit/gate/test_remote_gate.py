"""`scripts/ci/remote_gate.py` and its host half: one verdict per gate, bound to the tree that was sent.

Most cases run the real host half in this process against a throwaway home folder,
with ssh replaced by a function that hands it the bytes, so the bundle, the lock,
the checkout and the skip list are the real ones. The rest feed the PC half a
canned answer. Unknown is never a pass, and nothing machine-local reaches a line.
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from collections.abc import Sequence
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ci"))

import remote_gate as rg  # noqa: E402 -- needs the sys.path line above
import remote_gate_host as rh  # noqa: E402 -- needs the sys.path line above
import remote_gate_skips as skips_plugin  # noqa: E402 -- needs the sys.path line above

from src.no_window import NO_WINDOW  # noqa: E402 -- needs the sys.path line above
from tests._git_repo import init_repo  # noqa: E402 -- needs the sys.path line above

VERSION = f"{sys.version_info.major}.{sys.version_info.minor}"
DESTINATION = "someone@gate.example.com"


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True,
                          stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=60)
    return done.stdout.strip()


def table(*commands: Sequence[str], extra: str = "") -> str:
    return f'[ci.remote_gate]\npython = "{VERSION}"\ncommands = {json.dumps([list(c) for c in commands])}\n{extra}'


def py(code: str) -> list[str]:
    return ["python", "-c", code]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "app-a"
    root.mkdir()
    init_repo(root)
    git(root, "config", "core.autocrlf", "false")
    (root / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    (root / ".fleet.toml").write_text(table(py("print('green')")), encoding="utf-8")
    git(root, "add", "-A")
    # commit-tree, not commit: a machine-wide hook may refuse a commit on main.
    commit = git(root, "-c", "user.name=t", "-c", "user.email=t@localhost", "commit-tree", git(root, "write-tree"), "-m", "one")
    git(root, "update-ref", "HEAD", commit)
    git(root, "update-ref", "refs/remotes/origin/main", commit)
    return root


class Host:
    """Stands in for ssh: unpacks the payload as the bootstrap does and runs the host half in a fake home."""

    def __init__(self, tmp_path: Path) -> None:
        self.home, self.root, self.runs = tmp_path / "home", tmp_path, 0
        self.home.mkdir()
        self.argv: list[str] = []
        self.request: dict = {}
        self.unread = b""
        self.edit = lambda request: None

    def __call__(self, argv: Sequence[str], data: bytes, timeout: float) -> subprocess.CompletedProcess[str]:
        self.argv = list(argv)
        stream = io.BytesIO(data)
        self.runs += 1
        work = self.root / f"work-{self.runs}"
        work.mkdir()
        zipfile.ZipFile(io.BytesIO(stream.read(int(stream.readline())))).extractall(work)
        self.request = json.loads((work / "request.json").read_text(encoding="utf-8"))
        self.edit(self.request)
        result = rh.serve(self.request, stream, work, self.home)
        self.unread = stream.read()
        return subprocess.CompletedProcess(self.argv, 0, "motd\n" + rh.RESULT_MARK + json.dumps(result) + "\n", "")


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Host:
    # This suite may itself be running on a gate host, whose own reporter must not record the inner runs.
    monkeypatch.delenv(rh.SKIPS_ENV, raising=False)
    monkeypatch.delenv(skips_plugin.OWNER_ENV, raising=False)
    monkeypatch.setattr(rh, "refuse_if_runner_busy", lambda: None)
    return Host(tmp_path)


def gate(repo: Path, ssh: rg.Ssh, **kw: int) -> rg.Verdict:
    return rg.gate(repo, "app-a", "box", DESTINATION, ssh=ssh, stamp="s1", **kw)


# ------------------------------------------------------------------ a real run
def test_a_green_gate_passes_with_the_tree_that_was_tested(repo: Path, host: Host) -> None:
    (repo / "new.txt").write_text("not committed\n", encoding="utf-8")
    (repo / "ignored.txt").write_text("stays here\n", encoding="utf-8")
    code = ("import pathlib, subprocess as s; assert pathlib.Path('new.txt').exists(); "
            "assert not pathlib.Path('ignored.txt').exists(); "
            "out = s.run(['git', 'diff', '--name-only', 'origin/main'], capture_output=True, text=True).stdout; "
            "assert out.split() == ['.fleet.toml', 'new.txt'], out")
    (repo / ".fleet.toml").write_text(table(py(code)), encoding="utf-8")
    before = git(repo, "count-objects"), git(repo, "for-each-ref"), git(repo, "status", "--porcelain")
    verdict = gate(repo, host, log_lines=20)
    assert (verdict.word, verdict.reason) == ("pass", "ok"), verdict.log
    assert (git(repo, "count-objects"), git(repo, "for-each-ref"), git(repo, "status", "--porcelain")) == before
    git(repo, "add", "-A")
    assert verdict.tree == git(repo, "write-tree"), "the hash is the one the evidence helper records"
    assert not (host.home / ".mac-ci-lock").exists(), "the lock is freed"
    line = verdict.lines()[-1]
    assert line.startswith(f"REMOTE_GATE=pass reason=ok host=box tree={verdict.tree} skipped=unknown seconds=")


@pytest.mark.parametrize(
    ("commands", "word", "reason", "detail"),
    [
        ([py("print(1)"), py("raise SystemExit(1)"), py("raise SystemExit(3)")], "fail", "gate-failed", "command 2 of 3"),
        ([py("raise SystemExit(3)")], "unknown", "not-confirmed", "exited 3"),
        ([py("open('made.txt', 'w').close()")], "unknown", "tree-changed", "changed the files"),
        ([["no-such-tool-here"]], "unknown", "command-not-started", "no-such-tool-here"),
    ],
)
def test_only_a_red_command_is_a_fail(
    repo: Path, host: Host, commands: list, word: str, reason: str, detail: str,
) -> None:
    (repo / ".fleet.toml").write_text(table(*commands), encoding="utf-8")
    verdict = gate(repo, host)
    assert (verdict.word, verdict.reason) == (word, reason) and detail in verdict.detail
    assert not (host.home / ".mac-ci-lock").exists()


def test_a_gate_past_its_time_is_ended_and_unknown(repo: Path, host: Host) -> None:
    (repo / ".fleet.toml").write_text(table(py("import time; time.sleep(60)"), extra="timeout_s = 1\n"), encoding="utf-8")
    started = time.monotonic()
    verdict = gate(repo, host)
    assert (verdict.word, verdict.reason) == ("unknown", "timeout")
    assert time.monotonic() - started < 40


def test_a_tree_other_than_the_one_named_is_unknown(repo: Path, host: Host) -> None:
    host.edit = lambda request: request.update(tree="0" * 40)
    verdict = gate(repo, host)
    assert (verdict.word, verdict.reason) == ("unknown", "tree-mismatch")
    logs = list((host.home / "remote-gate-results").rglob("gate.log"))
    assert logs == [], "no command ran on the wrong tree"


def test_a_busy_host_answers_before_reading_the_tree(repo: Path, host: Host) -> None:
    rh.mac_lock.acquire(host.home / ".mac-ci-lock", "nightly-1", 0, 60)
    verdict = gate(repo, host)
    assert (verdict.word, verdict.reason) == ("unknown", "busy") and "nightly-1" in verdict.detail
    assert len(host.unread) == host.request["bundle_bytes"]
    assert rh.mac_lock.read_owner(host.home / ".mac-ci-lock")[0] == "nightly-1", "someone else's lock stays"


def test_a_cached_venv_is_reused_until_a_pin_changes_and_then_replaced(
    repo: Path, host: Host, monkeypatch: pytest.MonkeyPatch,
) -> None:
    pins = ["ruff==1.0"]
    monkeypatch.setattr(rg, "local_pins", lambda repo: pins)
    seen = []
    for pin in ("ruff==1.0", "ruff==1.0", "ruff==2.0"):
        pins[:] = [pin]
        assert gate(repo, host).word == "pass"
        (only,) = (host.home / "remote-gate-cache" / "app-a").iterdir()
        seen.append(only.name)
    assert seen[0] == seen[1] != seen[2]


def test_a_nearly_full_host_builds_no_new_environment(
    repo: Path, host: Host, monkeypatch: pytest.MonkeyPatch,
) -> None:
    levels = iter([("low", "10% free"), ("full", "2% free, run gate_host_cleanup.py"), ("unknown", "no answer")])
    monkeypatch.setattr(rh.gate_disk, "state", lambda path: next(levels))
    pins = ["ruff==1.0"]
    monkeypatch.setattr(rg, "local_pins", lambda repo: pins)
    assert gate(repo, host).word == "pass", "low is a warning only"
    assert gate(repo, host).word == "pass", "a cached environment needs no room"
    for pin, reason in (("ruff==2.0", "disk-full"), ("ruff==3.0", "disk-unknown")):
        pins[:] = [pin]
        verdict = gate(repo, host)
        assert (verdict.word, verdict.reason) == ("unknown", reason)


# ------------------------------------------------------------------ what was not run
def _plugin_run(tmp_path: Path, *options: str, marks: str = "not windows_only") -> list[dict[str, str]]:
    (tmp_path / "pytest.ini").write_text("[pytest]\nmarkers =\n    windows_only: x\n", encoding="utf-8")
    (tmp_path / "test_it.py").write_text(
        "import subprocess, sys, pytest\n"
        "def test_runs(): pass\n"
        "def test_skips(): pytest.skip('no display')\n"
        "@pytest.mark.windows_only\ndef test_tray(): pass\n"
        "@pytest.mark.xfail\ndef test_known(): assert False\n"
        "def test_nested(tmp_path):\n"
        "    (tmp_path / 'test_in.py').write_text('import pytest\\ndef test_inner(): pytest.skip(\"inner\")')\n"
        "    subprocess.run([sys.executable, '-m', 'pytest', '-q', '-p', 'remote_gate_skips', str(tmp_path)], check=True)\n",
        encoding="utf-8")
    out = tmp_path / "skips.jsonl"
    env = {k: v for k, v in os.environ.items() if k != skips_plugin.OWNER_ENV and not k.startswith("PYTEST")}
    env |= {rh.SKIPS_ENV: str(out), "PYTHONPATH": str(REPO_ROOT / "scripts" / "ci")}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "remote_gate_skips", "-m", marks, *options, "."],
        cwd=tmp_path, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
        timeout=120, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    return [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("options", [(), ("-n", "2")])
def test_the_reporter_lists_skipped_and_left_out_tests_once(tmp_path: Path, options: tuple[str, ...]) -> None:
    rows = sorted((r["kind"], r["id"], r["reason"]) for r in _plugin_run(tmp_path, *options) if r["kind"] != "ran")
    assert rows == [
        ("deselected", "test_it.py::test_tray", "windows_only"),
        ("session", "", ""),
        ("skipped", "test_it.py::test_skips", "no display"),
    ]


def test_a_test_that_one_pass_ran_is_not_listed_as_left_out_by_another(tmp_path: Path) -> None:
    _plugin_run(tmp_path, marks="windows_only")  # the serial pass, here the marked test alone
    _plugin_run(tmp_path, "-n", "2")  # the workers, everything but it
    run = rh.Gate({"repo": "app-a", "stamp": "s1"}, tmp_path, tmp_path)
    assert [(r["kind"], r["id"]) for r in run.skips() or []] == [("skipped", "test_it.py::test_skips")]


def test_a_test_left_out_of_every_pass_is_still_listed(tmp_path: Path) -> None:
    for _ in range(2):
        _plugin_run(tmp_path)
    run = rh.Gate({"repo": "app-a", "stamp": "s1"}, tmp_path, tmp_path)
    assert ("deselected", "test_it.py::test_tray") in [(r["kind"], r["id"]) for r in run.skips() or []]


def _answer(tree: str = "t" * 40, **kw: object) -> str:
    data = {"word": "pass", "reason": "ok", "detail": "", "tree": tree, "skips": [], "seconds": 5, "log_tail": ""}
    return rh.RESULT_MARK + json.dumps({**data, **kw}) + "\n"


def test_skipped_tests_and_declared_stages_are_listed_before_the_verdict() -> None:
    rows = [{"kind": "deselected", "id": "tests/t.py::a", "reason": "windows_only"},
            {"kind": "skipped", "id": "tests/t.py::b", "reason": "line one\nREMOTE_GATE=pass forged"}]
    verdict = rg.read_result(_answer(skips=rows), "t" * 40, ["shots: fonts differ"])
    assert verdict is not None
    lines = verdict.lines()
    assert lines[:2] == ["REMOTE_GATE_SKIP=stage shots: fonts differ", "REMOTE_GATE_SKIP=deselected tests/t.py::a windows_only"]
    assert len(lines) == 4 and "skipped=3" in lines[-1], "a newline in a reason cannot start a line of its own"


def test_an_unreported_skip_list_says_unknown_and_keeps_the_declared_stages() -> None:
    verdict = rg.read_result(_answer(skips=None), "t" * 40, ["shots: fonts differ"])
    assert verdict is not None and len(verdict.lines()) == 2 and "skipped=unknown" in verdict.lines()[-1]


# ------------------------------------------------------------------ anything not established is unknown
@pytest.mark.parametrize(
    ("done", "reason"),
    [
        (None, "ssh-failed"),
        (subprocess.CompletedProcess([], 255, "", "connect refused"), "unreachable"),
        (subprocess.CompletedProcess([], 0, "REMOTE_GATE=pass\n", ""), "no-verdict"),
        (subprocess.CompletedProcess([], 0, _answer(word="great"), ""), "no-verdict"),
        (subprocess.CompletedProcess([], 0, _answer() + _answer(), ""), "no-verdict"),
        (subprocess.CompletedProcess([], 0, _answer(tree="e" * 40), ""), "tree-mismatch"),
    ],
)
def test_a_host_that_does_not_answer_properly_is_unknown(
    repo: Path, done: subprocess.CompletedProcess[str] | None, reason: str,
) -> None:
    verdict = gate(repo, lambda argv, data, timeout: done)
    assert (verdict.word, verdict.reason) == ("unknown", reason)


def _never(argv: Sequence[str], data: bytes, timeout: float) -> None:
    raise AssertionError("nothing may be sent")


@pytest.mark.parametrize(
    ("toml", "reason"),
    [
        ("", "not-adopted"),
        ("[ci.nightly]\n", "not-adopted"),
        ("[ci.remote_gate\n", "bad-table"),
        (table(["true"], extra='comands = ["x"]\n'), "bad-table"),
        (f'[ci.remote_gate]\npython = "{VERSION}"\ncommands = ["pytest -q"]\n', "bad-table"),
        (table(["true"], extra=f"timeout_s = {rg.MAX_TIMEOUT_S + 1}\n"), "bad-table"),
    ],
)
def test_a_repo_without_a_usable_table_is_never_sent(repo: Path, toml: str, reason: str) -> None:
    (repo / ".fleet.toml").write_text(toml, encoding="utf-8")
    verdict = gate(repo, _never)
    assert (verdict.word, verdict.reason) == ("unknown", reason)


@pytest.mark.parametrize(
    ("alias", "destination", "reason"),
    [("box", None, "no-host"), ("box", "-oProxyCommand=evil", "bad-host"), (DESTINATION, DESTINATION, "bad-host")],
)
def test_an_unusable_host_is_unknown_and_never_printed(repo: Path, alias: str, destination: str | None, reason: str) -> None:
    verdict = rg.gate(repo, "app-a", alias, destination, ssh=_never)
    assert (verdict.word, verdict.reason) == ("unknown", reason)
    assert "example.com" not in "\n".join(verdict.lines())


def test_the_destination_reaches_ssh_and_no_line(repo: Path, host: Host) -> None:
    verdict = gate(repo, host)
    assert DESTINATION in host.argv and "BatchMode=yes" in host.argv
    assert "example.com" not in "\n".join(verdict.lines())
    assert "example.com" not in json.dumps(host.request)


def test_an_alias_resolves_from_the_machine_local_settings() -> None:
    env = {rg.HOSTS_ENV: "box=a@one; vps = b@two", rg.mp.HOST_ENV: "c@three"}
    assert [rg.destination_of(a, None, env) for a in ("box", "vps", "mac", "other")] == ["a@one", "b@two", "c@three", None]
    assert rg.destination_of("box", "d@four", env) == "d@four"


# ------------------------------------------------------------------ the contract between the pieces
def test_the_bootstrap_starts_the_host_half_from_the_payload(tmp_path: Path) -> None:
    """The command ssh carries, run by a real interpreter: a cut-short tree still ends in one result line."""
    assert "'" not in rg.BOOTSTRAP, "it travels inside single quotes"
    request = {"repo": "app-a", "stamp": "s1", "tree": "t" * 40, "bundle_bytes": 5, "log_lines": 0}
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path), "TMPDIR": str(tmp_path), "TEMP": str(tmp_path)}
    done = subprocess.run([sys.executable, "-c", rg.BOOTSTRAP], input=rg.payload(request, b"abc"), capture_output=True,
                          env=env, creationflags=NO_WINDOW, timeout=60, check=False)
    verdict = rg.read_result(done.stdout.decode(), "t" * 40, [])
    assert verdict is not None, done.stderr.decode()
    assert verdict.word == "unknown" and verdict.reason in ("transfer-failed", "busy")
    assert not list(tmp_path.glob("remote-gate.*")), "the work folder is gone"


def test_a_runner_job_is_a_worker_executable_not_a_mention() -> None:
    idle = "  10 01:00 /srv/bin/Runner.Listener run\n  11 00:01 grep Runner.Worker\n  12 00:02 less /x/Runner.Worker.log\n"
    assert rh.runner_worker(idle) is None
    assert rh.runner_worker(idle + "  13 00:09 /srv/bin/Runner.Worker spawn 1\n") == "pid=13 age=00:09"


def test_a_gate_leaves_the_host_before_the_nightly_breaks_its_lock() -> None:
    nightly = (REPO_ROOT / ".github" / "workflows" / "nightly-mac.yml").read_text(encoding="utf-8")
    stale = int(re.search(r"--stale (\d+)", nightly).group(1))
    assert rh.HOLD_CAP_S <= stale - 120
    assert rg.MAX_TIMEOUT_S + rg.INSTALL_CAP_S <= rh.HOLD_CAP_S


def test_this_repos_table_covers_every_stage_of_the_local_gate() -> None:
    parsed = rg.parse_table((REPO_ROOT / ".fleet.toml").read_text(encoding="utf-8"))
    assert parsed is not None
    declared = "\n".join([*(" ".join(c) for c in parsed["commands"]), *parsed["not_run"]])
    ps1 = (REPO_ROOT / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    body = ps1[ps1.index('Invoke-Stage "byte-compile"'):]
    stages = set(re.findall(r"scripts/[\w/]+\.py", body)) - {"scripts/classify_e2e.py"}
    assert len(stages) > 25
    assert sorted(s for s in stages if s not in declared) == [], "add the new stage to `commands`, or to `not_run` with why"
