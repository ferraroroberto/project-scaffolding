"""The POSIX launchers run, and stay runnable from a Windows checkout.

Each root launcher is driven by bash against a stub interpreter and a stub `cloudflared`, so a broken
line continuation shows up as the arguments Streamlit really received. Comparing flag names in the
file cannot see it. Every tracked `.sh` must also check out with LF endings: a CRLF copy does not run
on macOS or Linux.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.no_window import NO_WINDOW

REPO_ROOT = Path(__file__).resolve().parents[2]

# Records each call; a held stub stays alive under its own pid, like a serving Streamlit.
STUB_PYTHON = """#!/bin/sh
echo "$*" >> calls.log
echo $$ > streamlit.pid
if [ -n "$STUB_HOLD" ]; then exec sleep "$STUB_HOLD"; fi
"""
STUB_CLOUDFLARED = """#!/bin/sh
if kill -0 "$(cat streamlit.pid)" 2>/dev/null; then echo alive > tunnel.log; else echo exited > tunnel.log; fi
"""


def _run(*argv: str, cwd: Path, **kwargs: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=60, check=False,
        creationflags=NO_WINDOW, **kwargs,
    )


def _bash() -> str:
    if sys.platform != "win32":
        return "bash"
    # A bare "bash" on Windows resolves to the WSL stub in System32, so take Git's own.
    exec_path = _run("git", "--exec-path", cwd=REPO_ROOT).stdout.strip()
    return str(Path(exec_path).parents[2] / "bin" / "bash.exe")


def _stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8", newline="\n")
    path.chmod(0o755)


@pytest.mark.parametrize(
    ("launcher", "extra_args", "tunnel"),
    [
        ("launch_app.sh", "--browser.gatherUsageStats=false", False),
        ("launch_server.sh", "--server.port {port} --server.headless true --browser.gatherUsageStats=false", True),
    ],
)
def test_launcher_starts_streamlit_in_one_call(tmp_path: Path, launcher: str, extra_args: str, tunnel: bool) -> None:
    source = (REPO_ROOT / launcher).read_bytes()
    (tmp_path / launcher).write_bytes(source)
    _stub(tmp_path / ".venv" / "bin" / "python", STUB_PYTHON)
    _stub(tmp_path / "bin" / "cloudflared", STUB_CLOUDFLARED)
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"}
    if tunnel:
        env["STUB_HOLD"] = "10"
    port = next((line[5:].strip().decode() for line in source.splitlines() if line.startswith(b"PORT=")), "")

    run = _run(_bash(), launcher, cwd=tmp_path, env=env)

    output = run.stdout + run.stderr
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines()
    assert calls == [f"-m streamlit run app/app.py {extra_args.format(port=port)}"], output
    assert "command not found" not in output
    if tunnel:
        # The tunnel opens while the backgrounded Streamlit is still serving.
        assert (tmp_path / "tunnel.log").read_text(encoding="utf-8").strip() == "alive", output


def test_every_tracked_shell_script_checks_out_with_lf() -> None:
    scripts = _run("git", "ls-files", "*.sh", cwd=REPO_ROOT).stdout.split()
    assert scripts, "no tracked .sh file; this guard has gone stale"

    attrs = _run("git", "check-attr", "eol", "--", *scripts, cwd=REPO_ROOT).stdout.splitlines()

    assert attrs == [f"{name}: eol: lf" for name in scripts]
    crlf = [name for name in scripts if b"\r\n" in (REPO_ROOT / name).read_bytes()]
    assert not crlf, f"CRLF in the working tree, delete and `git checkout` them: {crlf}"
