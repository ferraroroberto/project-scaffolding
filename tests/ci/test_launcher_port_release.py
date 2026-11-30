"""A held port is found whatever language `netstat` prints its state column in.

Windows translates that column (`ESCUCHANDO`, `ABHÖREN`, `EN ÉCOUTE`), so a check that reads the
word reports a held port as free. Both places that ask are driven here: the release check at the
end of `launch_server.bat` and the `tests/_port_probe.py` helper the lifecycle harnesses use.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.no_window import NO_WINDOW
from tests._port_probe import listening_pids

REPO_ROOT = Path(__file__).resolve().parents[2]

_HEADER = "\nActive Connections\n\n  Proto  Local Address          Foreign Address        State           PID\n"
HELD = {
    "english-ipv4": "  TCP    0.0.0.0:8501           0.0.0.0:0              LISTENING       4242\n",
    "spanish-ipv4": "  TCP    127.0.0.1:8501         0.0.0.0:0              ESCUCHANDO      4242\n",
    "german-ipv6": "  TCP    [::]:8501              [::]:0                 ABHÖREN         4242\n",
    "french-ipv4": "  TCP    0.0.0.0:8501           0.0.0.0:0              EN ÉCOUTE       4242\n",
}
#: Rows that name the port without anything listening on it.
FREE = (
    "  TCP    0.0.0.0:18501          0.0.0.0:0              ABHÖREN         11\n"
    "  TCP    127.0.0.1:8501         127.0.0.1:50000        WARTEND         0\n"
    "  TCP    127.0.0.1:50000        127.0.0.1:8501         HERGESTELLT     12\n"
    "  UDP    0.0.0.0:8501           *:*                                    13\n"
)


def _release_check() -> str:
    """The lines of `launch_server.bat` from its `netstat` call to the end of the verdict."""
    lines = (REPO_ROOT / "launch_server.bat").read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("netstat "))
    end = lines.index(")", start)
    return "\n".join(lines[start : end + 1])


@pytest.mark.windows_only
@pytest.mark.parametrize(
    ("rows", "held"),
    [*((row + FREE, True) for row in HELD.values()), (FREE, False)],
    ids=[*HELD, "nothing-listening"],
)
def test_launch_server_bat_reports_whether_the_port_is_still_held(tmp_path: Path, rows: str, held: bool) -> None:
    (tmp_path / "table.txt").write_text(_HEADER + rows, encoding="cp850")
    (tmp_path / "netstat.cmd").write_text('@type "%~dp0table.txt"\n', encoding="ascii")
    script = tmp_path / "check.bat"
    script.write_text(f"@echo off\nset PORT=8501\nset STREAMLIT_PID=4242\n{_release_check()}\n", encoding="utf-8")

    run = subprocess.run(
        [os.environ["COMSPEC"], "/d", "/c", str(script)],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        errors="replace",
        timeout=30,
        check=False,
        creationflags=NO_WINDOW,
    )

    assert ("STILL held" in run.stdout, "released" in run.stdout) == (held, not held), run.stdout + run.stderr


def _fake_commands(monkeypatch: pytest.MonkeyPatch, platform: str, replies: dict[str, tuple[int, str]]) -> None:
    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        code, out = replies[argv[0]]
        return subprocess.CompletedProcess(argv, code, stdout=out, stderr="")

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(subprocess, "run", run)


@pytest.mark.parametrize("row", HELD.values(), ids=HELD)
def test_port_probe_finds_the_holder_on_a_translated_windows_netstat(
    monkeypatch: pytest.MonkeyPatch, row: str
) -> None:
    _fake_commands(monkeypatch, "win32", {"netstat": (0, _HEADER + row + FREE)})
    assert listening_pids(8501) == ["4242"]


def test_port_probe_finds_the_holder_on_macos(monkeypatch: pytest.MonkeyPatch) -> None:
    table = "Proto Recv-Q Send-Q  Local Address          Foreign Address        (state)\n"
    row = "tcp4       0      0  127.0.0.1.8501         *.*                    LISTEN\n"
    owners = "p4242\nf5\nn127.0.0.1:8501\n"
    # `lsof -ti` prints bare pids; `lsof -F pn` prints the tagged lines.
    _fake_commands(monkeypatch, "darwin", {"netstat": (0, table + row), "lsof": (0, owners)})
    assert listening_pids(8501) == ["4242"]


def test_port_probe_does_not_report_an_unreadable_scan_as_a_free_port(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_commands(monkeypatch, "win32", {"netstat": (1, "")})
    with pytest.raises(RuntimeError, match="8501"):
        listening_pids(8501)
