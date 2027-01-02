"""Tests for the clean tree ratchet.

Three layers, mirroring `test_port_host_ratchet.py`:

1. **Units**: the porcelain parser, the before/after comparison and the config.
2. **Ratchet behaviour** on throwaway git repos with a tiny smoke script: every
   mode, a write into a tracked file, an untracked file, an ignored file, a
   file already dirty before the run, a server smoke, and "not confirmed"
   (a smoke that fails, dies or never gets ready; git that cannot list).
3. **Self-adoption**: this repo's own declaration, catalogue entry and gate wiring.
"""

from __future__ import annotations

import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from scripts.ratchets import clean_tree_ratchet as ct
from src.no_window import NO_WINDOW
from src.remote_bind import create_self_signed
from tests._git_repo import git, write

REPO_ROOT = Path(__file__).resolve().parents[4]

FINITE = "[clean_tree_ratchet]\nenabled = true\nsmoke = ['{python}', 'smoke.py']\nsettle_s = 0\n"
SERVER = ("[clean_tree_ratchet]\nenabled = true\nsmoke = ['{python}', 'server.py', '{port}', '{data_dir}']\n"
          "ready_path = '/healthz'\nsettle_s = 0\ntimeout_s = 20\n")
# Serves /healthz and writes whatever WRITE names (relative to the repo) on start.
SERVER_PY = """\
import http.server, pathlib, sys
port, data_dir = int(sys.argv[1]), pathlib.Path(sys.argv[2])
(data_dir / "state.db").write_text("ok")
target = pathlib.Path("WRITE")
if target.name != "WRITE":
    target.write_text("boot")
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/healthz" else 404)
        self.end_headers()
    def log_message(self, *a):
        pass
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
"""


# ------------------------------------------------- units

def test_porcelain_lists_each_path_and_a_rename_source() -> None:
    raw = b" M src/a.py\0?? new.txt\0R  b.py\0old_b.py\0D  gone.py\0"
    assert ct.parse_porcelain(raw) == {
        "src/a.py": " M", "new.txt": "??", "b.py": "R ", "old_b.py": "R <", "gone.py": "D "}


def test_written_paths_names_new_changed_and_reverted_entries() -> None:
    before = {"dirty.py": (" M", "h1"), "reverted.py": (" M", "h2"), "same.py": (" M", "h3")}
    after = {"dirty.py": (" M", "h9"), "same.py": (" M", "h3"), "new.log": ("??", "h4")}
    assert ct.written_paths(before, after) == {
        "dirty.py": "M -> M (content changed)", "new.log": "clean -> ??", "reverted.py": "M -> clean"}


def test_placeholders_are_filled() -> None:
    argv = ct.expand(("{python}", "-m", "app", "--port={port}", "{data_dir}"), 8123, "/tmp/d")
    assert argv == [sys.executable, "-m", "app", "--port=8123", "/tmp/d"]


def test_absent_or_disabled_table_is_not_enabled() -> None:
    assert ct.parse_config("") is None
    assert ct.parse_config("[clean_tree_ratchet]\nenabled = false\n") is None


def test_enabled_table_defaults() -> None:
    cfg = ct.parse_config("[clean_tree_ratchet]\nenabled = true\nsmoke = ['x']\n")
    assert cfg == ct.Config(ct.DEFAULT_BASELINE, ("x",), None, ct.DEFAULT_TIMEOUT_S, ct.DEFAULT_SETTLE_S, None)


@pytest.mark.parametrize("body", [
    "enabled = true",                                     # no smoke to run
    "enabled = true\nsmoke = []",
    "enabled = true\nsmoke = 'python app.py'",
    "enabled = true\nsmoke = ['x']\nready_path = 'healthz'",
    "enabled = true\nsmoke = ['x']\nready_path = '/healthz'",  # a server smoke with no {port}
    "enabled = true\nsmoke = ['x']\ntimeout_s = 0",
    "enabled = true\nsmoke = ['x']\nsettle_s = true",
    "enabled = true\nsmoke = ['x']\nsmok = ['y']",
    "enabled = 'yes'",
])
def test_a_malformed_table_is_a_config_error(body: str) -> None:
    with pytest.raises(ct.ConfigError):
        ct.parse_config(f"[clean_tree_ratchet]\n{body}\n")


# ------------------------------------------------- ratchet on a git repo

def run_mode(repo: Path, *, init: bool = False, update: bool = False, allow: bool = False) -> int:
    return ct.run(repo, init=init, update=update, allow_additions=allow)


def smoke(repo: Path, body: str) -> None:
    write(repo, "smoke.py", "import pathlib\n" + body + "\n")


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    write(tmp_path, ".fleet.toml", FINITE)
    write(tmp_path, ".gitignore", "data/\n")
    write(tmp_path, "src/app.py", "VALUE = 1\n")
    smoke(tmp_path, "pass")
    return tmp_path


def test_a_clean_smoke_passes_and_a_tracked_write_rises(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_mode(repo, init=True) == ct.EXIT_PASS
    assert '"paths": []' in (repo / ct.DEFAULT_BASELINE).read_text(encoding="utf-8")
    assert run_mode(repo) == ct.EXIT_PASS
    smoke(repo, "pathlib.Path('src/app.py').write_text('VALUE = 2\\n')")
    capsys.readouterr()
    assert run_mode(repo) == ct.EXIT_RISE
    assert "src/app.py: [tree-write] A -> AM" in capsys.readouterr().out


def test_an_untracked_file_rises_and_an_ignored_one_does_not(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_mode(repo, init=True)
    smoke(repo, "pathlib.Path('data').mkdir(exist_ok=True); pathlib.Path('data/run.log').write_text('x')")
    assert run_mode(repo) == ct.EXIT_PASS
    smoke(repo, "pathlib.Path('src/cache.json').write_text('{}')")
    capsys.readouterr()
    assert run_mode(repo) == ct.EXIT_RISE
    assert "src/cache.json: [tree-write] clean -> ??" in capsys.readouterr().out


def test_work_in_progress_is_not_a_hit_unless_the_smoke_touches_it(repo: Path) -> None:
    run_mode(repo, init=True)
    (repo / "src/app.py").write_text("VALUE = 'editing'\n", encoding="utf-8")
    (repo / "notes.txt").write_text("draft\n", encoding="utf-8")
    assert run_mode(repo) == ct.EXIT_PASS
    smoke(repo, "pathlib.Path('src/app.py').write_text('VALUE = 3\\n')")
    assert run_mode(repo) == ct.EXIT_RISE


def test_a_baselined_path_passes_and_its_fix_hints_the_shrink(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    smoke(repo, "pathlib.Path('src/stamp.txt').write_text('boot')")
    assert run_mode(repo, init=True) == ct.EXIT_PASS
    assert '"src/stamp.txt"' in (repo / ct.DEFAULT_BASELINE).read_text(encoding="utf-8")
    (repo / "src/stamp.txt").unlink()
    assert run_mode(repo) == ct.EXIT_PASS
    smoke(repo, "pass")
    capsys.readouterr()
    assert run_mode(repo) == ct.EXIT_PASS
    assert "1 baselined path(s) were not written" in capsys.readouterr().out
    assert run_mode(repo, update=True) == ct.EXIT_PASS
    assert '"paths": []' in (repo / ct.DEFAULT_BASELINE).read_text(encoding="utf-8")


def test_update_refuses_additions_unless_allowed(repo: Path) -> None:
    run_mode(repo, init=True)
    smoke(repo, "pathlib.Path('src/app.py').write_text('VALUE = 4\\n')")
    assert run_mode(repo, update=True) == ct.EXIT_RISE
    assert run_mode(repo, update=True, allow=True) == ct.EXIT_PASS
    git(repo, "checkout", "--", "src/app.py")
    assert run_mode(repo) == ct.EXIT_PASS


def test_init_never_overwrites_and_a_missing_baseline_fails(repo: Path) -> None:
    assert run_mode(repo) == ct.EXIT_RISE
    run_mode(repo, init=True)
    assert run_mode(repo, init=True) == ct.EXIT_CONFIG


def test_not_enabled_passes_and_refuses_the_baseline_modes(repo: Path) -> None:
    write(repo, ".fleet.toml", "")
    assert run_mode(repo) == ct.EXIT_PASS
    assert run_mode(repo, init=True) == ct.EXIT_CONFIG


# A case that expects an exit code gets a limit no slow interpreter start can reach; only a case that
# must time out gets a short one.
@pytest.mark.parametrize(("body", "timeout_s", "says"), [
    ("raise SystemExit(4)", 60, "the smoke exited 4"),
    ("import time; time.sleep(30)", 1, "did not finish within 1s"),
])
def test_a_smoke_that_fails_is_not_confirmed(
    repo: Path, body: str, timeout_s: int, says: str, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, ".fleet.toml", FINITE.replace("settle_s = 0", f"settle_s = 0\ntimeout_s = {timeout_s}"))
    smoke(repo, body)
    assert run_mode(repo, init=True) == ct.EXIT_NOT_CONFIRMED
    assert says in capsys.readouterr().out
    assert not (repo / ct.DEFAULT_BASELINE).exists(), "--init writes nothing it could not confirm"


def test_a_server_smoke_boots_disposably_and_its_write_is_caught(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, ".fleet.toml", SERVER)
    write(repo, "server.py", SERVER_PY)
    assert run_mode(repo, init=True) == ct.EXIT_PASS
    assert "server ready at /healthz" in capsys.readouterr().out
    write(repo, "server.py", SERVER_PY.replace('"WRITE"', '"src/boot.txt"'))
    assert run_mode(repo) == ct.EXIT_RISE
    assert "src/boot.txt: [tree-write]" in capsys.readouterr().out


@pytest.mark.parametrize(("server", "timeout_s", "says"), [
    ("import sys; sys.exit(7)", 60, "the smoke exited 7 before"),
    ("import time; time.sleep(30)", 1, "did not answer 200 within 1s"),
])
def test_a_server_that_dies_or_never_answers_is_not_confirmed(
    repo: Path, server: str, timeout_s: int, says: str, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, ".fleet.toml", SERVER.replace("timeout_s = 20", f"timeout_s = {timeout_s}"))
    write(repo, "server.py", server + "\n")
    assert run_mode(repo, init=True) == ct.EXIT_NOT_CONFIRMED
    assert says in capsys.readouterr().out


# The same server behind TLS, on the pair the test leaves in the ignored data/ folder.
TLS_SERVER_PY = SERVER_PY.replace(
    'http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()',
    """import ssl
server = http.server.HTTPServer(("127.0.0.1", port), H)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain("data/cert.pem", "data/key.pem")
server.socket = ctx.wrap_socket(server.socket, server_side=True)
server.serve_forever()""")


@pytest.mark.parametrize(("status", "timeout_s", "code", "says"), [
    (200, 20, ct.EXIT_PASS, "server ready at /healthz (https)"),
    (503, 3, ct.EXIT_NOT_CONFIRMED, "did not answer 200 within 3s"),
])
def test_a_server_smoke_on_a_self_signed_https_port_is_probed(
    repo: Path, status: int, timeout_s: int, code: int, says: str, capsys: pytest.CaptureFixture[str]
) -> None:
    create_self_signed(repo / "data", ["127.0.0.1"])
    write(repo, ".fleet.toml", SERVER.replace("timeout_s = 20", f"timeout_s = {timeout_s}"))
    write(repo, "server.py", TLS_SERVER_PY.replace("200 if", f"{status} if"))
    assert run_mode(repo, init=True) == code
    assert says in capsys.readouterr().out


@pytest.fixture()
def scratch_root(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where the smoke's scratch folder lands, so a test can see what was left behind."""
    root = tmp_path_factory.mktemp("scratch")
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


# Holds the smoke's log (its inherited stdout) and a socket the test reads to see it die.
CHILD_PY = """\
import pathlib, socket, time
conn = socket.create_connection(("127.0.0.1", PORT))
pathlib.Path("data/up").write_text("up")
time.sleep(30)
"""
# Starts the child above and returns once it is up, leaving it running.
LEAVE_CHILD = """\
import pathlib, subprocess, sys, time
pathlib.Path("data").mkdir(exist_ok=True)
subprocess.Popen([sys.executable, "child.py"], stdout=sys.stdout, stderr=sys.stderr)
while not pathlib.Path("data/up").exists():
    time.sleep(0.05)
"""
# A server whose child's parent has already exited, so a walk down parent ids cannot reach it.
ORPHANING_SERVER = ("import subprocess, sys\n"
                    "subprocess.run([sys.executable, 'leave.py'], stdout=sys.stdout, check=True)\n") + SERVER_PY


@pytest.mark.parametrize(("toml", "script", "body"), [
    (FINITE, "smoke.py", LEAVE_CHILD),
    (SERVER, "server.py", ORPHANING_SERVER),
], ids=["the-smoke-exited", "the-childs-parent-exited"])
def test_a_child_still_holding_the_log_is_stopped_before_the_scratch_folder_goes(
    repo: Path, scratch_root: Path, capsys: pytest.CaptureFixture[str], toml: str, script: str, body: str
) -> None:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(10)
        write(repo, ".fleet.toml", toml)
        write(repo, "child.py", CHILD_PY.replace("PORT", str(listener.getsockname()[1])))
        write(repo, "leave.py", LEAVE_CHILD)
        write(repo, script, body)
        assert run_mode(repo, init=True) == ct.EXIT_PASS
        conn, _ = listener.accept()
        with conn:
            conn.settimeout(10)
            try:
                assert conn.recv(1) == b""
            except ConnectionResetError:
                pass  # how Windows reports a peer that was terminated
    assert "could not remove" not in capsys.readouterr().out
    assert not list(scratch_root.iterdir())


def test_a_scratch_folder_that_cannot_be_removed_is_named_and_the_check_still_passes(
    repo: Path, scratch_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def held(path: str, *args: object, **kwargs: object) -> None:
        raise PermissionError(13, "used by another process", str(Path(path) / "smoke.log"))

    monkeypatch.setattr(shutil, "rmtree", held)
    assert run_mode(repo, init=True) == ct.EXIT_PASS
    out = capsys.readouterr().out
    left = next(scratch_root.iterdir())
    assert f"could not remove the scratch folder {left}" in out


def test_a_rerun_of_a_red_check_stays_red_until_the_write_is_reverted(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_mode(repo, init=True)
    smoke(repo, "pathlib.Path('src/app.py').write_text('VALUE = 5\\n')")
    assert run_mode(repo) == ct.EXIT_RISE
    capsys.readouterr()
    assert run_mode(repo) == ct.EXIT_RISE, "the same bytes rewritten must not pass the second time"
    assert "left by an earlier smoke and not reverted" in capsys.readouterr().out
    git(repo, "checkout", "--", "src/app.py")
    smoke(repo, "pass")
    assert run_mode(repo) == ct.EXIT_PASS
    assert not list((repo / ".git").glob(ct.STATE_NAME)), "a pass clears the record"


@pytest.mark.parametrize(("var", "value"), [("GIT_DIR", "no-such-git-dir"), ("PATH", "empty")])
def test_git_that_cannot_list_the_tree_is_not_confirmed(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], var: str, value: str
) -> None:
    run_mode(repo, init=True)
    monkeypatch.setenv(var, str(repo / value))
    assert run_mode(repo) == ct.EXIT_NOT_CONFIRMED
    assert "NOT CONFIRMED: git" in capsys.readouterr().out


def test_the_script_runs_standalone(repo: Path) -> None:
    proc = subprocess.run([sys.executable, "-P", str(REPO_ROOT / "scripts" / "ratchets" / "clean_tree_ratchet.py"), "--root",
                           str(repo), "--init"], capture_output=True, text=True, creationflags=NO_WINDOW, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr


# --------------------------------------------------------- self-adoption

def test_the_scaffold_enables_the_stage_with_a_baseline() -> None:
    cfg = ct.load_config(REPO_ROOT)
    assert cfg is not None and (REPO_ROOT / cfg.baseline).is_file()


def test_gate_runs_the_stage_after_the_port_host_ratchet_and_before_mypy() -> None:
    text = (REPO_ROOT / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    before, stage, mypy = (text.index(s) for s in (
        'Invoke-Stage "port host ratchet"', 'Invoke-Stage "clean tree ratchet"', 'Invoke-Stage "mypy'))
    assert before < stage < mypy


def test_every_rule_is_documented() -> None:
    doc = (REPO_ROOT / "docs" / "ratchets" / "machine" / "clean-tree-ratchet.md").read_text(encoding="utf-8")
    for rule in ct.RULES:
        assert f"`{rule}`" in doc and f"`{rule}`" in (ct.__doc__ or ""), rule
