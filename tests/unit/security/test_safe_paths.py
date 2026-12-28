"""A name a caller chose never leaves its folder, and an archive that tries to is refused before it writes anything."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tarfile
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from src.no_window import NO_WINDOW
from src.safe_files.safe_paths import PathRefused, extract_archive, path_inside, safe_filename


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "root"
    folder.mkdir()
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "secret.txt").write_text("outside", encoding="utf-8")
    return folder


def link_folder(link: Path, target: Path) -> None:
    """A folder link: a junction on Windows, which needs no privilege, a symbolic link elsewhere."""
    if sys.platform == "win32":
        subprocess.run([os.environ["COMSPEC"], "/c", "mklink", "/J", str(link), str(target)], check=True,
                       capture_output=True, creationflags=NO_WINDOW)
    else:
        link.symlink_to(target, target_is_directory=True)


def make_zip(path: Path, members: dict[str, bytes], mode: int = 0) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = mode << 16
            archive.writestr(info, data)
    return path


def make_tar(path: Path, members: dict[str, bytes], kind: bytes = tarfile.REGTYPE, target: str = "") -> Path:
    with tarfile.open(path, "w:gz") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.type, info.linkname, info.size = kind, target, len(data)
            archive.addfile(info, io.BytesIO(data))
    return path


@pytest.mark.parametrize("name", ["a.txt", "sub/a.txt", "sub\\a.txt", "./a.txt", "..a", "a..b", ".hidden", "console.txt"])
def test_an_ordinary_name_stays_inside(root: Path, name: str) -> None:
    path = path_inside(root, name)
    assert root.resolve() in path.parents and path.name == name.replace("\\", "/").rpartition("/")[2]


@pytest.mark.parametrize(("name", "reason"), [
    ("../outside/secret.txt", "traversal"), ("a/../../outside/secret.txt", "traversal"), ("..\\outside", "traversal"),
    (".. /outside", "traversal"), ("...", "traversal"),
    ("/etc/hosts", "absolute_path"), ("\\\\host\\share\\x", "absolute_path"),
    ("C:/x", "drive_or_stream"), ("C:x", "drive_or_stream"), ("a.txt:hidden", "drive_or_stream"),
    ("", "is_root"), (".", "is_root"), ("a\0b", "bad_name"), ("NUL", "bad_name"), ("com1.txt", "bad_name"), ("a.txt.", "bad_name"),
])
def test_a_name_that_could_leave_is_refused_with_its_reason(root: Path, name: str, reason: str) -> None:
    with pytest.raises(PathRefused) as refused:
        path_inside(root, name)
    assert refused.value.reason == reason


def test_a_link_is_followed_inside_the_root_and_refused_when_it_leads_out(root: Path) -> None:
    (root / "real").mkdir()
    link_folder(root / "in", root / "real")
    link_folder(root / "out", root.parent / "outside")
    link_folder(root / "self", root)
    assert path_inside(root, "in/a.txt") == (root / "real" / "a.txt").resolve()
    for name, reason in (("out/secret.txt", "outside_root"), ("out", "outside_root"), ("self", "is_root")):
        with pytest.raises(PathRefused) as refused:
            path_inside(root, name)
        assert refused.value.reason == reason


@pytest.mark.parametrize("make", [make_zip, make_tar])
def test_an_archive_unpacks_below_the_root(root: Path, make: Callable[..., Path]) -> None:
    archive = make(root.parent / "ok.bin", {"a.txt": b"one", "sub/b.txt": b"two"})
    assert extract_archive(archive, root) == [(root / "a.txt").resolve(), (root / "sub" / "b.txt").resolve()]
    assert (root / "a.txt").read_bytes() == b"one" and (root / "sub" / "b.txt").read_bytes() == b"two"


def test_the_root_entry_tar_writes_is_not_an_escape(root: Path) -> None:
    (root.parent / "tree").mkdir()
    (root.parent / "tree" / "a.txt").write_bytes(b"one")
    with tarfile.open(root.parent / "tree.tar", "w") as archive:
        archive.add(root.parent / "tree", arcname=".")
    extract_archive(root.parent / "tree.tar", root)
    assert (root / "a.txt").read_bytes() == b"one"


@pytest.mark.parametrize("make", [make_zip, make_tar])
@pytest.mark.parametrize("bad", ["../escaped.txt", "/escaped.txt", "C:/escaped.txt", "sub/../../escaped.txt"])
def test_one_bad_member_refuses_the_whole_archive_before_a_write(root: Path, make: Callable[..., Path], bad: str) -> None:
    archive = make(root.parent / "bad.bin", {"first.txt": b"one", bad: b"two"})
    with pytest.raises(PathRefused):
        extract_archive(archive, root)
    assert not list(root.iterdir()) and not (root.parent / "escaped.txt").exists()


def test_link_members_are_refused(root: Path) -> None:
    archives = [make_zip(root.parent / "link.zip", {"link": b"../outside"}, mode=0o120777),
                make_tar(root.parent / "sym.tgz", {"link": b""}, tarfile.SYMTYPE, "../outside"),
                make_tar(root.parent / "hard.tgz", {"link": b""}, tarfile.LNKTYPE, "../outside/secret.txt")]
    for archive in archives:
        with pytest.raises(PathRefused) as refused:
            extract_archive(archive, root)
        assert refused.value.reason == "link_or_device"
    assert not list(root.iterdir())


def test_a_member_never_writes_through_a_link_already_there(root: Path) -> None:
    link_folder(root / "out", root.parent / "outside")
    with pytest.raises(PathRefused):
        extract_archive(make_zip(root.parent / "a.zip", {"out/secret.txt": b"replaced"}), root)
    assert (root.parent / "outside" / "secret.txt").read_text(encoding="utf-8") == "outside"


def test_size_and_count_are_capped_and_another_file_is_no_archive(root: Path) -> None:
    archive = make_zip(root.parent / "big.zip", {"a": b"x" * 600, "b": b"x" * 600})
    (root.parent / "note.txt").write_text("not an archive", encoding="utf-8")
    for source, limits, reason in ((archive, {"max_bytes": 1000}, "too_large"), (archive, {"max_members": 1}, "too_many_members"),
                                   (root.parent / "note.txt", {}, "not_an_archive")):
        with pytest.raises(PathRefused) as refused:
            extract_archive(source, root, **limits)
        assert refused.value.reason == reason
    assert not list(root.iterdir())


@pytest.mark.parametrize(("value", "name"), [
    ("https://example.com/files/report%20Q1.pdf", "report_Q1.pdf"),
    ("https://example.com/files/", "files"),
    ("..%2F..%2Fetc%2Fpasswd", "passwd"),
    ("..\\..\\boot.ini", "boot.ini"),
    ("Sales: north/south", "south"),
    ("a:stream.txt", "a_stream.txt"),
    ("..", "file"), ("", "file"), ("/", "file"), ("%2e%2e", "file"), ("NUL.txt", "file"),
    ("x" * 300, "x" * 255),
])
def test_a_url_or_title_becomes_one_plain_file_name(root: Path, value: str, name: str) -> None:
    assert safe_filename(value) == name
    assert path_inside(root, safe_filename(value)).parent == root.resolve()
