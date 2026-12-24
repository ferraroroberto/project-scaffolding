"""A download reaches its real name only when its digest is the expected one."""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from src.safe_files.safe_download import DigestMismatch, DownloadFailed, download_verified, require_sha256
from src.safe_outbound import OutboundRefused

BODY = b"synthetic tool, version 1"
GOOD = hashlib.sha256(BODY).hexdigest()
BAD = hashlib.sha256(b"another file").hexdigest()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 -- the name http.server calls
        self.send_response(200 if self.path == "/tool.bin" else 404)
        self.send_header("Content-Length", str(len(BODY)))
        self.end_headers()
        self.wfile.write(BODY)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 -- the base class's name
        pass


@pytest.fixture
def server() -> Iterator[str]:
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=10)


def test_a_matching_download_is_written(server: str, tmp_path: Path) -> None:
    dest = tmp_path / "tools" / "tool.bin"
    assert download_verified(f"{server}/tool.bin", dest, sha256=GOOD.upper(), allow_loopback=True) == dest
    assert dest.read_bytes() == BODY and [p.name for p in dest.parent.iterdir()] == ["tool.bin"]


def test_a_mismatch_an_error_page_and_a_bad_digest_write_nothing(server: str, tmp_path: Path) -> None:
    dest = tmp_path / "tool.bin"
    dest.write_bytes(b"the old one")
    with pytest.raises(DigestMismatch, match=GOOD):
        download_verified(f"{server}/tool.bin", dest, sha256=BAD, allow_loopback=True)
    with pytest.raises(DownloadFailed, match="404"):
        download_verified(f"{server}/gone", dest, sha256=GOOD, allow_loopback=True)
    for digest in ("", GOOD[:-1], GOOD + "0"):
        with pytest.raises(ValueError, match="64 hex"):
            download_verified(f"{server}/tool.bin", dest, sha256=digest, allow_loopback=True)
    with pytest.raises(OutboundRefused):
        download_verified(f"{server}/tool.bin", dest, sha256=GOOD)
    assert dest.read_bytes() == b"the old one" and [p.name for p in tmp_path.iterdir()] == ["tool.bin"]


def test_a_file_fetched_another_way_is_checked_in_place(tmp_path: Path) -> None:
    path = tmp_path / "model.bin"
    path.write_bytes(BODY)
    assert require_sha256(path, GOOD) == path
    with pytest.raises(DigestMismatch, match="model.bin"):
        require_sha256(path, BAD)
