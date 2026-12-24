"""A downloaded file is used only when its SHA-256 is the one the code expects.

A tool, a model or an archive fetched at run time is code from someone else's server: the address can start
serving another file without a line changing here. The digest pins the content, so `download_verified` writes
the file under its real name only after the bytes match, and `require_sha256` does the same check on a file
another program fetched. The expected digest is a constant beside the URL, never read from the same server.

A mismatch raises `DigestMismatch` and leaves no file behind; the message shows both digests, so a new
release is a one-line, reviewed change. The fetch goes through `safe_outbound`, so every redirect hop is
checked as well, and its refusals pass through as `OutboundRefused`.

Reference: docs/ratchets/safety/security-ratchet.md ("Safe files"). Vendor-verbatim (manifest key
`safe_download`, with `safe_outbound`). Stdlib only, Python 3.9+.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

from src.safe_outbound import Resolver, fetch

DEFAULT_TIMEOUT_S = 60.0
#: The body is held in memory until its digest matches; fetch a bigger file another way, then `require_sha256`.
DEFAULT_MAX_BYTES = 200 * 1024 * 1024
_CHUNK = 1024 * 1024
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


class DownloadFailed(Exception):
    """The server did not answer 200, so there is nothing to check."""


class DigestMismatch(Exception):
    """The content is not the one the code expects."""


def _expected(sha256: str) -> str:
    text = sha256.strip().lower()
    if not _SHA256.match(text):
        raise ValueError("sha256 must be 64 hex characters")
    return text


def _compare(actual: str, expected: str, what: str) -> None:
    if actual != expected:  # neither digest is a secret
        raise DigestMismatch(f"{what}: expected sha256 {expected}, got {actual}")


def require_sha256(path: str | Path, sha256: str) -> Path:
    """`path`, once its content matches `sha256`; raises `DigestMismatch` otherwise and leaves the file alone."""
    expected = _expected(sha256)
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        while chunk := source.read(_CHUNK):
            digest.update(chunk)
    _compare(digest.hexdigest(), expected, Path(path).name)
    return Path(path)


def download_verified(
    url: str,
    dest: str | Path,
    *,
    sha256: str,
    timeout: float = DEFAULT_TIMEOUT_S,
    max_bytes: int = DEFAULT_MAX_BYTES,
    allow_loopback: bool = False,
    resolver: Resolver | None = None,
) -> Path:
    """Fetch `url` and write it to `dest` only when its content matches `sha256`; returns `dest`.

    A file already at `dest` stays as it was unless the new content matches.
    """
    expected = _expected(sha256)  # a missing digest fails before anything is fetched
    target = Path(dest)
    response = fetch(url, timeout=timeout, max_body=max_bytes, allow_loopback=allow_loopback, resolver=resolver)
    if response.status != 200:
        raise DownloadFailed(f"{target.name}: the server answered {response.status}")
    _compare(hashlib.sha256(response.body).hexdigest(), expected, target.name)
    # runtime-write-exempt: the folder of the destination the caller names
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=f".{target.name}-", dir=target.parent)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(response.body)
        os.replace(name, target)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return target
