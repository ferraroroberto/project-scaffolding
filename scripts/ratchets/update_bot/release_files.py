"""Build a release's files so any machine gets the same bytes, and read the digests its tag records.

A plain build differs between machines although its contents do not: the zip and gzip containers carry the platform, and
compressed bytes depend on the zlib in use. So the containers are written again here, uncompressed, in name order and
with the commit's time. The build backend is the exact version the source's `pyproject.toml` pins, and the caller checks
the source out with `core.autocrlf` off, so a rebuild from the tag has the digest the tag records.

Standard library only. Reference: docs/ratchets/general/ratchets-package.md ("Channel") in project-scaffolding.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import re
import struct
import sys
import tempfile
import time
import tomllib
import zipfile
import zlib
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING or __package__:
    from .forge import StepError, run
else:
    from forge import StepError, run

BUILD_TIMEOUT_S = 300
_STORED_BLOCK = 0xFFFF  # the most bytes one uncompressed deflate block holds
_FIELD = re.compile(r"^(wheel_sha256|sdist_sha256|commit)=([0-9a-f]{40,64})\s*$", re.MULTILINE)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rewrite_wheel(path: Path, epoch: int) -> None:
    """The wheel's members in name order, its metadata last, with one time, one mode and no compression."""
    with zipfile.ZipFile(path) as wheel:
        # security-exempt: the wheel this module has just built, not a file from outside
        members = {info.filename: wheel.read(info) for info in wheel.infolist() if not info.is_dir()}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as wheel:
        for name in sorted(members, key=lambda n: (".dist-info/" in n, n)):
            info = zipfile.ZipInfo(name, time.gmtime(epoch)[:6])
            info.create_system = 3  # Unix, whichever machine builds
            info.external_attr = 0o100644 << 16
            wheel.writestr(info, members[name])


def _rewrite_sdist(path: Path) -> None:
    """The same tar in a gzip container of uncompressed blocks, written by hand: zlib versions split them differently."""
    # security-exempt: the sdist this module has just built, not a file from outside
    data = gzip.decompress(path.read_bytes())
    out = bytearray(b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff")
    for at in range(0, len(data), _STORED_BLOCK):
        block = data[at:at + _STORED_BLOCK]
        out += struct.pack("<BHH", at + _STORED_BLOCK >= len(data), len(block), len(block) ^ 0xFFFF) + block
    path.write_bytes(bytes(out + struct.pack("<II", zlib.crc32(data), len(data) & 0xFFFFFFFF)))  # runtime-write-exempt: a build output in the caller's folder


def build(source: Path, folder: str, dest: Path, *, sdist: bool = False) -> list[Path]:
    """Build the package in `source`/`folder` into the new folder `dest`: its wheel, then its sdist when asked."""
    epoch = int(run(["git", "log", "-1", "--format=%ct"], source, step="read commit time"))
    manifest = tomllib.loads((source / folder / "pyproject.toml").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="build-backend-") as backend:
        run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--target", backend,
             *manifest["build-system"]["requires"]], timeout=BUILD_TIMEOUT_S, step="install build backend")
        env = {**os.environ, "PYTHONPATH": backend, "SOURCE_DATE_EPOCH": str(epoch), "PYTHONUTF8": "1"}
        targets = ["-t", "wheel", *(["-t", "sdist"] if sdist else [])]
        run([sys.executable, "-P", "-m", "hatchling", "build", *targets, "-d", str(dest.resolve())], source / folder,
            env=env, timeout=BUILD_TIMEOUT_S, step="build release")
    wheels, sdists = sorted(dest.glob("*.whl")), sorted(dest.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != int(sdist):
        raise StepError(f"build release: expected one wheel{' and one sdist' if sdist else ''}, "
                        f"got {len(wheels)} and {len(sdists)}")
    _rewrite_wheel(wheels[0], epoch)
    if sdists:
        _rewrite_sdist(sdists[0])
    return wheels + sdists


def record_lines(files: list[Path], commit: str) -> str:
    """The lines a release tag's message ends with: the source commit and each file's SHA-256."""
    named = [(("wheel" if path.suffix == ".whl" else "sdist"), path) for path in files]
    return "".join([f"commit={commit}\n", *(f"{kind}_sha256={sha256(path)}\n" for kind, path in named)])


def tag_record(repo: Path, tag: str) -> dict[str, str]:
    """What the annotated tag records (`commit`, `wheel_sha256`, `sdist_sha256`); empty when it records nothing.

    A record that names another commit than the tag points at is refused.
    """
    kind = run(["git", "cat-file", "-t", f"refs/tags/{tag}"], repo, step="read release tag").strip()
    if kind != "tag":
        return {}
    record = dict(_FIELD.findall(run(["git", "cat-file", "tag", f"refs/tags/{tag}"], repo, step="read release tag")))
    commit = run(["git", "rev-parse", f"refs/tags/{tag}^{{commit}}"], repo, step="read release commit").strip()
    if record and record.get("commit") != commit:
        raise StepError(f"verify release tag: {tag} records another commit than it points at")
    return record
