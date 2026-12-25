"""The launched server's output: kept on disk, within the cap."""

from __future__ import annotations

import sys
from pathlib import Path

from src.logfiles.server_log import append_capped, spawn_logged


def test_a_crash_leaves_its_traceback_and_exit_code(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "server.log"
    code = "print('booting'); raise RuntimeError('deliberate crash')"
    process, drain = spawn_logged([sys.executable, "-c", code], log, cwd=tmp_path)
    drain.join(timeout=30)
    assert not drain.is_alive()
    text = log.read_text(encoding="utf-8")
    assert "booting" in text
    assert "Traceback" in text and "RuntimeError: deliberate crash" in text
    assert f"server pid {process.pid} exited with code 1" in text


def test_a_chatty_server_stays_within_the_cap(tmp_path: Path) -> None:
    log = tmp_path / "server.log"
    code = "for i in range(500): print('é' * 40, i)\nprint('x' * 5000)"
    _, drain = spawn_logged([sys.executable, "-c", code], log, max_bytes=2000, backups=2)
    drain.join(timeout=30)
    files = sorted(p.name for p in tmp_path.iterdir())
    assert files == ["server.log", "server.log.1", "server.log.2"]
    assert all((tmp_path / name).stat().st_size <= 2000 for name in files)


def test_a_file_that_cannot_be_renamed_is_emptied(tmp_path: Path, monkeypatch) -> None:
    log = tmp_path / "server.log"
    log.write_bytes(b"a" * 90)

    def held(*_args: object) -> None:
        raise PermissionError("held open by another program")

    monkeypatch.setattr("os.replace", held)
    append_capped(log, b"b" * 20, max_bytes=100)
    assert log.read_bytes() == b"b" * 20
