"""Tests for the fleet-ratchets release step: the label rule, the changelog kind, and a run end to end.

The end-to-end cases build a candidate checkout and adopter repos with bare remotes under a temporary
fleet root, so they run offline; the package install is stood in for by a marker module the consumer
gates import, which proves the gate ran against the candidate, and each gate is a real subprocess.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ratchets.update_bot import bump as bot
from scripts.tools import ratchets_release as rel
from src.no_window import NO_WINDOW
from tests._git_repo import git, write

PASS_GATE = '["{python}", "-c", "import candidate_marker"]'
FAIL_GATE = '["{python}", "-c", "import candidate_marker, sys; sys.exit(1)"]'
CHANGELOG = "# fleet-ratchets changelog\n\n## Unreleased (minor)\n\nAdds a thing.\n\n## 1.0.0 (major)\n\nFirst.\n"


def _init(root: Path) -> None:
    root.mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "core.hooksPath", str(root / "no-hooks"))  # the machine's commit hooks are not under test
    git(root, "config", "user.name", "t")
    git(root, "config", "user.email", "t@example.invalid")


def _git_out(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True,
                          creationflags=NO_WINDOW).stdout


def _r(repo: str, state: str) -> rel.Result:
    return rel.Result(repo, state, 1.0, "exit 0")


# ---------------------------------------------------------------- pure rules

def test_one_failure_makes_the_release_a_major_that_waits() -> None:
    v = rel.decide([_r("a", "pass"), _r("b", "fail"), _r("c", "unknown")], "patch")
    assert (v.label, v.ready, v.exit) == ("major", False, 1)
    assert "b" in v.reason and "waits for the owner" in v.reason


def test_an_unknown_result_holds_the_release_and_is_never_a_pass() -> None:
    v = rel.decide([_r("a", "pass"), _r("b", "unknown")], "minor")
    assert (v.label, v.ready, v.exit) == ("unknown", False, 3)


@pytest.mark.parametrize("kind", ["patch", "minor"])
def test_all_green_permits_the_kind_the_changelog_states(kind: str) -> None:
    v = rel.decide([_r("a", "pass"), _r("b", "pass")], kind)
    assert (v.label, v.ready, v.exit) == (kind, True, 0)


def test_all_green_with_a_stated_major_still_waits_for_the_owner() -> None:
    v = rel.decide([_r("a", "pass")], "major")
    assert (v.label, v.ready) == ("major", False)


def test_all_green_without_a_stated_kind_is_unknown() -> None:
    v = rel.decide([_r("a", "pass")], None)
    assert (v.label, v.ready, v.exit) == ("unknown", False, 3)


def test_the_version_entry_wins_over_unreleased_and_unreleased_is_the_fallback() -> None:
    assert rel.stated_kind(CHANGELOG, "1.1.0") == ("minor", "## Unreleased (minor)")
    assert rel.stated_kind("## 1.1.0 (patch)\n\nx\n\n" + CHANGELOG, "1.1.0") == ("patch", "## 1.1.0 (patch)")
    assert rel.stated_kind("# log\n\n## 1.0.0 (major)\n", "1.1.0") is None


@pytest.mark.parametrize("table", ["", "[ratchets_release]\n", "[ratchets_release]\nconsumers = []\n",
                                   '[ratchets_release]\nconsumers = ["a", "a"]\n'])
def test_a_missing_or_malformed_sample_is_refused(tmp_path: Path, table: str) -> None:
    (tmp_path / ".fleet.toml").write_text(table, encoding="utf-8")
    with pytest.raises(ValueError):
        rel.load_consumers(tmp_path)


def test_this_repo_declares_the_six_repo_sample() -> None:
    assert rel.load_consumers(rel.SCAFFOLD_ROOT) == [
        "app-launcher", "app-launcher-lite", "fleet-config", "task-os", "local-llm-hub", "voice-transcriber"]


# ---------------------------------------------------------------- end to end

def _consumer(fleet: Path, name: str, gate: str) -> Path:
    remote = fleet / f"{name}.git"
    git(fleet, "init", "-q", "--bare", "-b", "main", str(remote))
    repo = fleet / name
    _init(repo)
    write(repo, ".fleet.toml", f"[ratchets_update]\nenabled = true\ngate = {gate}\n")
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-q", "origin", "main")
    return repo


@pytest.fixture
def release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """A candidate at 1.1.0 (Unreleased minor) whose sample is `good` and `bad`, both on a temporary fleet root."""
    cand = tmp_path / "candidate"
    _init(cand)
    write(cand, "pyproject.toml", '[project]\nname = "fleet-ratchets"\nversion = "1.1.0"\n')
    write(cand, "docs/ratchets/general/ratchets-changelog.md", CHANGELOG)
    write(cand, ".fleet.toml", '[ratchets_release]\nconsumers = ["good", "bad"]\n')
    git(cand, "commit", "-q", "-m", "candidate")
    fleet = tmp_path / "fleet"
    fleet.mkdir()
    _consumer(fleet, "good", PASS_GATE)
    _consumer(fleet, "bad", PASS_GATE)

    def install(src: Path, overlay: Path, package: object) -> None:
        overlay.mkdir(parents=True)
        (overlay / "candidate_marker.py").write_text("", encoding="utf-8")

    monkeypatch.setattr(bot, "install_release", install)
    monkeypatch.setattr(bot, "venv_python", lambda root: Path(sys.executable))
    return {"cand": cand, "fleet": fleet, "record": tmp_path / "out" / "record.md"}


def _main(r: dict[str, Path], *extra: str) -> int:
    return rel.main(["--candidate", str(r["cand"]), "--fleet-root", str(r["fleet"]),
                     "--record", str(r["record"]), *extra])


def _tags(cand: Path) -> list[str]:
    return _git_out(cand, "tag", "-l").split()


def test_a_clean_candidate_with_every_gate_green_is_ready_and_tagged(release: dict, capsys: pytest.CaptureFixture[str]) -> None:
    assert _main(release, "--tag") == 0
    out = capsys.readouterr().out
    assert "RELEASE=ready label=minor version=1.1.0" in out
    record = release["record"].read_text(encoding="utf-8")
    assert "| good | pass |" in record and "| bad | pass |" in record and "Label: **minor**" in record
    assert _tags(release["cand"]) == ["ratchets-v1.1.0"]
    assert "| good | pass |" in _git_out(release["cand"], "tag", "-l", "-n99", "ratchets-v1.1.0")
    for name in ("good", "bad"):  # the detached worktree is gone and the consumer's own checkout untouched
        assert len(_git_out(release["fleet"] / name, "worktree", "list").splitlines()) == 1
        assert _git_out(release["fleet"] / name, "status", "--porcelain") == ""


def test_a_failing_candidate_is_labelled_major_and_not_tagged(release: dict, capsys: pytest.CaptureFixture[str]) -> None:
    bad = release["fleet"] / "bad"
    write(bad, ".fleet.toml", f"[ratchets_update]\nenabled = true\ngate = {FAIL_GATE}\n")
    git(bad, "commit", "-q", "-m", "stricter")
    git(bad, "push", "-q", "origin", "main")
    assert _main(release, "--tag") == 1
    out = capsys.readouterr().out
    assert "RELEASE=hold label=major" in out and "TAG=held" in out
    record = release["record"].read_text(encoding="utf-8")
    assert "| bad | fail |" in record and "| good | pass |" in record and "Label: **major**" in record
    assert _tags(release["cand"]) == []


def test_an_unreachable_consumer_is_unknown_and_stops_the_tag(release: dict, capsys: pytest.CaptureFixture[str]) -> None:
    (release["fleet"] / "bad.git").rename(release["fleet"] / "moved.git")  # its remote is gone
    assert _main(release, "--tag") == 3
    out = capsys.readouterr().out
    assert "RELEASE=hold label=unknown" in out
    assert "| bad | unknown |" in release["record"].read_text(encoding="utf-8")
    assert _tags(release["cand"]) == []


def test_a_missing_or_excluded_consumer_is_unknown(release: dict, tmp_path: Path) -> None:
    write(release["cand"], ".fleet.toml", '[ratchets_release]\nconsumers = ["good", "bad", "gone"]\n')
    git(release["cand"], "commit", "-q", "-m", "three")
    assert _main(release, "--exclude", "bad") == 3
    record = release["record"].read_text(encoding="utf-8")
    assert "| bad | unknown | 0s | not run: excluded by the operator |" in record
    assert "| gone | unknown |" in record and str(tmp_path) not in record


def test_a_dirty_candidate_passes_but_is_not_tagged(release: dict, capsys: pytest.CaptureFixture[str]) -> None:
    write(release["cand"], "scratch.txt", "x", track=False)
    assert _main(release, "--tag") == 1
    assert "TAG=held the candidate tree has uncommitted changes" in capsys.readouterr().out
    assert _tags(release["cand"]) == []


def test_a_gate_detail_that_could_name_a_path_is_not_recorded(release: dict, monkeypatch: pytest.MonkeyPatch,
                                                                tmp_path: Path) -> None:
    monkeypatch.setattr(bot, "run_gate", lambda cfg, root, tree, overlay: ("unknown", f"could not start: {tmp_path}"))
    assert _main(release) == 3
    record = release["record"].read_text(encoding="utf-8")
    assert "the gate could not start" in record and str(tmp_path) not in record


def test_an_exclude_outside_the_sample_is_a_configuration_error(release: dict) -> None:
    assert _main(release, "--exclude", "nope") == 2
