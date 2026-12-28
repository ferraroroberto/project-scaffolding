"""A path a caller named, and the members of an archive, kept inside one approved folder.

A file name from a request, an upload or an archive can climb out of the folder it is meant for: `../`, an
absolute path, a drive letter, or a link that already sits in the folder. `path_inside` is the one door for
such a name, and `extract_archive` unpacks a zip or tar file through it. `safe_filename` turns the last part of
a URL, or a title, into one plain file name:

- every part is checked as text first, with `/` and `\\` both read as separators on every system, so a name
  made on Windows is refused on Linux too;
- the path is then resolved, links and junctions included, and must still sit below the root;
- the root itself is refused, so a recursive delete of an empty name cannot take the whole folder.

An archive is checked whole before its first file is written: a member that is a link, a device or outside
the root refuses all of it. The number of members and the unpacked size are capped.

The check and the use are two steps. A root another user can write to could be changed between them, so the
root must be a folder only the app writes.

Every refusal raises `PathRefused` with its own `reason`. Reference: docs/ratchets/safety/security-ratchet.md
("Safe files"). Vendor-verbatim (manifest key `safe_paths`). Stdlib only, Python 3.9+.
"""

from __future__ import annotations

import re
import stat
import tarfile
import zipfile
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import IO, NamedTuple, Optional, Union
from urllib.parse import unquote

PathLike = Union[str, Path]  # noqa: UP007 -- evaluated at import, and 3.9 has no `X | Y` there

DEFAULT_MAX_MEMBERS = 10_000
DEFAULT_MAX_BYTES = 1024 * 1024 * 1024
_CHUNK = 1024 * 1024
#: The longest file name the common file systems take.
_MAX_NAME = 255
#: Names Windows opens as a device whatever folder they are in, with or without an extension.
_DEVICE = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|com[0-9]|lpt[0-9])\s*(?:\..*)?\Z", re.IGNORECASE)


class PathRefused(ValueError):
    """The name does not stay inside the root; `reason` names the condition."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def _parts(name: str) -> list[str]:
    """The parts of a relative name; raises `PathRefused` on one that could leave the root."""
    text = name.replace("\\", "/")
    if text.startswith("/"):
        raise PathRefused("absolute_path", repr(name))
    parts = [part for part in text.split("/") if part not in ("", ".")]
    for part in parts:
        if any(ord(char) < 32 for char in part):
            raise PathRefused("bad_name", repr(name))
        if ":" in part:  # a drive letter, or an alternate data stream of another file
            raise PathRefused("drive_or_stream", repr(name))
        if not part.strip(". "):  # `..`, and spellings such as `.. ` that Windows trims to it
            raise PathRefused("traversal", repr(name))
        if part[-1] in ". " or _DEVICE.match(part):  # Windows opens another file than the one named
            raise PathRefused("bad_name", repr(name))
    return parts


def path_inside(root: PathLike, name: PathLike) -> Path:
    """The resolved path of `name` below `root`; raises `PathRefused` when it is not strictly inside it.

    The path does not have to exist. A link inside the root is followed, and refused when it leads out.
    """
    parts = _parts(str(name))
    if not parts:
        raise PathRefused("is_root", "the name is empty or names the root itself")
    base = Path(root).resolve()
    path = base.joinpath(*parts).resolve()
    if path == base:
        raise PathRefused("is_root", repr(str(name)))
    if base not in path.parents:
        raise PathRefused("outside_root", f"{str(name)!r} leads out through a link")
    return path


def safe_filename(value: PathLike) -> str:
    """One plain file name made from the last part of a URL, a path or a title; `file` when nothing usable is left.

    Percent escapes are decoded once, then only letters, digits, `_`, `-` and `.` are kept. The name is never `.`,
    `..` or a Windows device. Two values can give the same name: add an id of your own where that matters.
    """
    text = unquote(str(value).replace("\\", "/")).replace("\\", "/").rstrip("/")
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", text.rpartition("/")[2])[:_MAX_NAME].strip(" .")
    return "file" if not name or _DEVICE.match(name) else name


class _Member(NamedTuple):
    name: str
    is_dir: bool
    size: int
    open: Callable[[], Optional[IO[bytes]]]  # noqa: UP045 -- evaluated at import on 3.9


def _zip_members(archive: zipfile.ZipFile) -> Iterator[_Member]:
    for info in archive.infolist():
        kind = stat.S_IFMT(info.external_attr >> 16)
        if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise PathRefused("link_or_device", repr(info.filename))
        yield _Member(info.filename, info.is_dir(), info.file_size, partial(archive.open, info))


def _tar_members(archive: tarfile.TarFile) -> Iterator[_Member]:
    for info in archive:
        if not (info.isreg() or info.isdir()):
            raise PathRefused("link_or_device", repr(info.name))
        yield _Member(info.name, info.isdir(), info.size, partial(archive.extractfile, info))


def _copy(source: IO[bytes], target: Path, budget: int) -> int:
    """Write one member; returns the bytes left of `budget`, counted as read rather than as declared."""
    # runtime-write-exempt: below the root the caller names, checked by path_inside
    target.parent.mkdir(parents=True, exist_ok=True)
    # runtime-write-exempt: the same checked member path
    with target.open("wb") as out:
        while chunk := source.read(_CHUNK):
            budget -= len(chunk)
            if budget < 0:
                raise PathRefused("too_large", "the members unpack to more than they declare")
            out.write(chunk)
    return budget


def _checked(members: Iterator[_Member], root: Path, max_members: int, max_bytes: int) -> list[tuple[_Member, Path]]:
    out: list[tuple[_Member, Path]] = []
    total = 0
    for member in members:
        if member.is_dir and not _parts(member.name):  # `./`, the root as tar writes it
            continue
        total += member.size
        if len(out) >= max_members:
            raise PathRefused("too_many_members", f"more than {max_members}")
        if total > max_bytes:
            raise PathRefused("too_large", f"more than {max_bytes} bytes unpacked")
        out.append((member, path_inside(root, member.name)))
    return out


def _unpack(members: Iterator[_Member], root: Path, max_members: int, max_bytes: int) -> list[Path]:
    written: list[Path] = []
    budget = max_bytes
    for member, target in _checked(members, root, max_members, max_bytes):  # all of them, before the first write
        if member.is_dir:
            # runtime-write-exempt: the same checked member path
            target.mkdir(parents=True, exist_ok=True)
            continue
        source = member.open()
        assert source is not None  # only a link or a device has no content, and both are refused
        with source:
            budget = _copy(source, target, budget)
        written.append(target)
    return written


def extract_archive(
    archive: PathLike,
    root: PathLike,
    *,
    max_members: int = DEFAULT_MAX_MEMBERS,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> list[Path]:
    """Unpack a zip or tar file below `root` and return the files written.

    Nothing is written when a member is refused. A file already there is replaced. File modes and times in
    the archive are not kept. An archive that is neither zip nor tar raises `PathRefused("not_an_archive")`.
    """
    # Zip first: a zip that stores a tar file uncompressed also looks like a tar file.
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as zipped:
            return _unpack(_zip_members(zipped), Path(root), max_members, max_bytes)
    if tarfile.is_tarfile(archive):
        with tarfile.open(archive) as tarred:
            return _unpack(_tar_members(tarred), Path(root), max_members, max_bytes)
    raise PathRefused("not_an_archive", Path(archive).name)
