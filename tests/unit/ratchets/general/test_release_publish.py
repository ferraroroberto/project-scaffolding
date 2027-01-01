"""Tests for the release files and the publish step: real tags and bare remotes, a fake `gh` and `glab` on PATH.

The build itself is stood in for by files of fixed bytes, except where a test is about the containers it writes.
"""

from __future__ import annotations

import gzip
import subprocess
import zipfile
from pathlib import Path

import pytest

from scripts.ratchets.update_bot import bump as bot
from scripts.ratchets.update_bot import release_files
from scripts.tools import release_publish
from src.no_window import NO_WINDOW
from tests._git_repo import git, init_repo, write
from tests.unit.ratchets.general._fake_forge import FakeForge, install

TAG = "ratchets-v1.1.0"
WHEEL, SDIST = "fleet_ratchets-1.1.0-py3-none-any.whl", "fleet_ratchets-1.1.0.tar.gz"


def _out(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True,
                          creationflags=NO_WINDOW).stdout.strip()


def _build(source: Path, folder: str, dest: Path, *, sdist: bool = False) -> list[Path]:
    dest.mkdir(parents=True)
    (dest / WHEEL).write_bytes(b"wheel " + (source / "code.py").read_bytes())
    (dest / SDIST).write_bytes(b"sdist")
    return [dest / WHEEL, *([dest / SDIST] if sdist else [])]


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A scaffold clone holding a tagged release, with a GitHub and a GitLab remote that are local bare repos."""
    root = tmp_path / "scaffold"
    root.mkdir()
    init_repo(root)
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("core.hooksPath", str(root / "none"))):
        git(root, "config", key, value)
    write(root, "code.py", "x = 1\n")
    git(root, "commit", "-q", "-m", "release")
    monkeypatch.setattr(release_files, "build", _build)
    files = _build(root, ".", tmp_path / "first", sdist=True)
    record = tmp_path / "record.md"
    record.write_text("# release record\n\n" + release_files.record_lines(files, _out(root, "rev-parse", "HEAD")), encoding="utf-8")
    git(root, "tag", "-a", TAG, "-F", str(record))
    for name, url in (("origin", "https://github.com/o/r.git"), ("lab", "https://gitlab.example.invalid/group/sub/proj.git")):
        init_repo(tmp_path / f"{name}.git", bare=True)
        git(root, "remote", "add", name, url)
        git(root, "config", f"url.{(tmp_path / f'{name}.git').as_posix()}.insteadOf", url)
    # `git remote get-url` answers with the replaced address; the forge is read from the one that was configured.
    real = bot.run
    monkeypatch.setattr(bot, "run", lambda cmd, cwd=None, **kw: real(
        ["git", "config", f"remote.{cmd[3]}.url"] if cmd[:3] == ["git", "remote", "get-url"] else cmd, cwd, **kw))
    return root


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeForge:
    return install(tmp_path / "bin", monkeypatch)


def test_one_command_gives_every_channel_the_tag_and_the_recorded_bytes(
        repo: Path, fake: FakeForge, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    house = tmp_path / "wheelhouse"
    assert release_publish.publish(repo, bot.RATCHETS, "1.1.0", ["origin", "lab"], [house]) == 0
    assert capsys.readouterr().out.count("PUBLISH=published") == 3
    for name in ("origin", "lab"):
        assert _out(tmp_path / f"{name}.git", "rev-parse", TAG) == _out(repo, "rev-parse", TAG)
    recorded = release_files.tag_record(repo, TAG)
    assert release_files.sha256(house / WHEEL) == recorded["wheel_sha256"]
    assert all(fake.read()["files"][forge][WHEEL][1] == recorded["wheel_sha256"] for forge in ("gh", "glab"))

    fake.write(calls=[])
    assert release_publish.publish(repo, bot.RATCHETS, "1.1.0", ["origin", "lab"], [house]) == 0
    assert not [c for c in fake.read()["calls"] if "upload" in c or "POST" in c]  # what is there and right is not sent again


def test_an_upload_the_forge_does_not_report_back_is_unknown(repo: Path, fake: FakeForge,
                                                             capsys: pytest.CaptureFixture[str]) -> None:
    fake.write(corrupt=True)
    assert release_publish.publish(repo, bot.RATCHETS, "1.1.0", ["origin", "lab"], []) == 3
    assert capsys.readouterr().out.count("PUBLISH=unknown") == 2


def test_each_gitlab_upload_sends_the_digest_of_its_file(repo: Path, fake: FakeForge) -> None:
    release_publish.publish(repo, bot.RATCHETS, "1.1.0", ["lab"], [])
    recorded = release_files.tag_record(repo, TAG)
    sent = {}
    for call in (c for c in fake.read()["calls"] if "POST" in c):
        form = dict(arg.split("=", 1) for arg in call if "=" in arg)
        sent[Path(form["content"]).name] = form.get("sha256_digest")
    assert sent == {WHEEL: recorded["wheel_sha256"], SDIST: recorded["sdist_sha256"]}


def test_a_mirror_that_stored_no_digest_is_told_apart_from_one_with_another(
        repo: Path, fake: FakeForge, capsys: pytest.CaptureFixture[str]) -> None:
    fake.write(drop_digest=True)
    assert release_publish.publish(repo, bot.RATCHETS, "1.1.0", ["lab"], []) == 3
    out = capsys.readouterr().out
    assert "PUBLISH=unknown" in out and f"gitlab stored no digest for {WHEEL}, {SDIST}" in out
    fake.write(drop_digest=False, corrupt=True)
    assert release_publish.publish(repo, bot.RATCHETS, "1.1.0", ["lab"], []) == 3
    out = capsys.readouterr().out
    assert "PUBLISH=unknown" in out and "stored no digest" not in out and f"gitlab does not report {WHEEL}, {SDIST}" in out


def test_a_remote_holding_another_tag_of_that_name_is_unknown(repo: Path, fake: FakeForge, tmp_path: Path) -> None:
    git(repo, "push", "-q", "origin", f"HEAD:refs/tags/{TAG}")
    assert release_publish.publish(repo, bot.RATCHETS, "1.1.0", ["origin"], []) == 3
    assert fake.read()["files"]["gh"] == {}


def test_a_folder_with_other_bytes_is_unknown_and_kept(repo: Path, fake: FakeForge, tmp_path: Path) -> None:
    (tmp_path / WHEEL).write_bytes(b"something else")
    assert release_publish.publish(repo, bot.RATCHETS, "1.1.0", [], [tmp_path]) == 3
    assert (tmp_path / WHEEL).read_bytes() == b"something else"


def test_a_dry_run_verifies_the_files_and_writes_nowhere(repo: Path, fake: FakeForge, tmp_path: Path,
                                                        capsys: pytest.CaptureFixture[str]) -> None:
    assert release_publish.publish(repo, bot.RATCHETS, "1.1.0", ["origin"], [tmp_path / "house"], dry_run=True) == 0
    assert capsys.readouterr().out.count("PUBLISH=dry-run") == 2
    assert _out(tmp_path / "origin.git", "tag") == "" and not (tmp_path / "house").exists() and fake.verbs() == []


def test_files_that_do_not_match_the_tag_go_nowhere(repo: Path, fake: FakeForge, tmp_path: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    def other(source: Path, folder: str, dest: Path, *, sdist: bool = False) -> list[Path]:
        files = _build(source, folder, dest, sdist=sdist)
        files[0].write_bytes(b"other")
        return files

    monkeypatch.setattr(release_files, "build", other)
    assert release_publish.publish(repo, bot.RATCHETS, "1.1.0", ["origin"], []) == 1
    assert _out(tmp_path / "origin.git", "tag") == ""


def test_a_tag_with_no_digest_is_not_published(repo: Path) -> None:
    git(repo, "tag", "ratchets-v1.0.0")
    git(repo, "tag", "-a", "ratchets-v1.0.1", "-m", "by hand")
    for ver in ("1.0.0", "1.0.1"):
        assert release_publish.publish(repo, bot.RATCHETS, ver, [], []) == 2


def test_a_record_naming_another_commit_is_refused(repo: Path) -> None:
    git(repo, "tag", "-a", "ratchets-v1.2.0", "-m", f"commit={'0' * 40}\nwheel_sha256={'0' * 64}")
    with pytest.raises(bot.StepError, match="another commit"):
        release_files.tag_record(repo, "ratchets-v1.2.0")


def test_the_remotes_come_from_the_release_table(tmp_path: Path) -> None:
    assert release_publish.configured_remotes(tmp_path) == ["origin"]
    (tmp_path / ".fleet.toml").write_text('[release]\nremotes = ["origin", "lab"]\n', encoding="utf-8")
    assert release_publish.configured_remotes(tmp_path) == ["origin", "lab"]
    (tmp_path / ".fleet.toml").write_text('[release]\nremotes = "origin"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        release_publish.configured_remotes(tmp_path)


def test_the_containers_do_not_depend_on_the_machine_that_wrote_them(tmp_path: Path) -> None:
    """The same members written as Windows and as Unix do, at two compression levels, end as the same bytes."""
    wheels, sdists = [], []
    for system, level in ((0, 1), (3, 9)):
        wheels.append(tmp_path / f"{system}.whl")
        with zipfile.ZipFile(wheels[-1], "w", zipfile.ZIP_DEFLATED, compresslevel=level) as wheel:
            for name in sorted(("p/b.py", "p-1.dist-info/RECORD", "p/a.py"), reverse=bool(system)):
                info = zipfile.ZipInfo(name)
                info.create_system, info.external_attr = system, (0o100755 if system else 0o100666) << 16
                wheel.writestr(info, name * 500, zipfile.ZIP_DEFLATED)
        release_files._rewrite_wheel(wheels[-1], 1_700_000_000)
        sdists.append(tmp_path / f"{system}.tar.gz")
        sdists[-1].write_bytes(gzip.compress(b"tar bytes" * 20_000, level))
        release_files._rewrite_sdist(sdists[-1])
    assert wheels[0].read_bytes() == wheels[1].read_bytes() and sdists[0].read_bytes() == sdists[1].read_bytes()
    assert gzip.decompress(sdists[0].read_bytes()) == b"tar bytes" * 20_000
    with zipfile.ZipFile(wheels[0]) as wheel:
        assert wheel.testzip() is None and wheel.namelist() == ["p/a.py", "p/b.py", "p-1.dist-info/RECORD"]
