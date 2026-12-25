"""Keep a launched server's output: stdout and stderr in one size-capped, rotating file.

A tray or launcher that starts its server with the output discarded cannot say
afterwards why the server died. :func:`spawn_logged` is ``Popen`` with both
streams drained into ``log_path`` by a thread of the launcher, so a traceback,
a native crash message and a plain ``print`` all land on disk::

    self._proc, _ = spawn_logged(cmd, root / "data" / "logs" / "server.log", cwd=root)

The launcher owns the pipe: use it for a server that stops when its launcher
does. A detached child that must outlive the launcher opens its own log instead,
because its writes would fail once the reading end is gone.

The file never exceeds ``max_bytes``; up to ``backups`` older files sit beside
it as ``<name>.1``, ``<name>.2``. Where another program holds the file open and
it cannot be renamed, it is emptied instead, so the cap still holds.
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path

from src.no_window import NO_WINDOW

logger = logging.getLogger(__name__)

DEFAULT_MAX_BYTES = 2_000_000
DEFAULT_BACKUPS = 3
# Longest piece read at once, so output with no newline cannot grow without bound in memory.
_CHUNK = 65536
# One lock for every writer: a respawn's new drain thread can overlap the old child's last lines.
_LOCK = threading.Lock()


def _rotate(path: Path, backups: int) -> None:
    """Shift ``path`` to ``path.1`` and so on; empty it where it cannot be moved."""
    try:
        for index in range(backups - 1, 0, -1):
            older = path.with_name(f"{path.name}.{index}")
            if older.exists():
                os.replace(older, path.with_name(f"{path.name}.{index + 1}"))
        if backups:
            os.replace(path, path.with_name(f"{path.name}.1"))
            return
    except OSError as exc:
        logger.warning(f"⚠️ could not rotate {path.name}, emptying it: {exc}")
    path.write_bytes(b"")  # runtime-write-exempt: the log path the launcher names


def append_capped(path: Path, data: bytes, max_bytes: int = DEFAULT_MAX_BYTES, backups: int = DEFAULT_BACKUPS) -> None:
    """Append ``data``, rotating first so the file stays within ``max_bytes``."""
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)  # runtime-write-exempt: the log path the launcher names
        for start in range(0, len(data), max_bytes):
            piece = data[start:start + max_bytes]
            size = path.stat().st_size if path.exists() else 0
            if size and size + len(piece) > max_bytes:
                _rotate(path, backups)
            with path.open("ab") as handle:  # runtime-write-exempt: the log path the launcher names
                handle.write(piece)


def _drain(process: subprocess.Popen[bytes], path: Path, max_bytes: int, backups: int) -> None:
    """Read the child's output to the end. A write that fails drops that piece and reading goes on:
    a full pipe would stall the server."""
    failed = False

    def write(data: bytes) -> None:
        nonlocal failed
        try:
            append_capped(path, data, max_bytes, backups)
        except OSError as exc:
            if not failed:
                logger.warning(f"⚠️ server output is not being kept in {path.name}: {exc}")
            failed = True

    def marker(text: str) -> None:
        write(f"=== {datetime.now().isoformat(timespec='seconds')} {text} ===\n".encode())

    marker(f"server started, pid {process.pid}")
    stream = process.stdout
    assert stream is not None
    with stream:
        while chunk := stream.readline(_CHUNK):
            write(chunk)
    marker(f"server pid {process.pid} exited with code {process.wait()}")


def spawn_logged(
    command: Sequence[str],
    log_path: Path,
    *,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    creationflags: int = 0,
    max_bytes: int = DEFAULT_MAX_BYTES,
    backups: int = DEFAULT_BACKUPS,
) -> tuple[subprocess.Popen[bytes], threading.Thread]:
    """Start ``command`` with its output kept in ``log_path``.

    Returns the process and the thread draining it, which ends once the child
    (and anything that inherited its output) has closed the pipe. The child runs
    unbuffered, so the lines before a hard kill are not lost in its buffer.
    ``creationflags`` adds to the no-window flag.
    """
    if max_bytes <= 0 or backups < 0:
        raise ValueError(f"❌ max_bytes must be positive and backups not negative: {max_bytes}, {backups}")
    child_env = dict(os.environ if env is None else env)
    child_env.setdefault("PYTHONUNBUFFERED", "1")
    child_env.setdefault("PYTHONIOENCODING", "utf-8:replace")
    process = subprocess.Popen(
        list(command), cwd=cwd, env=child_env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, creationflags=NO_WINDOW | creationflags,
    )
    thread = threading.Thread(
        target=_drain, args=(process, Path(log_path), max_bytes, backups),
        name=f"server-log-{process.pid}", daemon=True,
    )
    thread.start()
    return process, thread
