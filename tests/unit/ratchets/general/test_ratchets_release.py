"""Tests for the fleet-ratchets release step: the label rule, the changelog kind, and a run end to end.

The end-to-end cases build a candidate checkout and adopter repos with bare remotes under a temporary
fleet root, so they run offline; the package install is stood in for by a marker module the adopter
gates import, which proves the gate ran against the candidate, and each gate is a real subprocess.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ratchets.update_bot import bump as bot
from scripts.ratchets.update_bot import release_files
from scripts.tools import ratchets_release as rel
from src.no_window import NO_WINDOW
from tests._git_repo import git, init_repo, write

PIN = "fleet-ratchets @ https://example.invalid/o/r/releases/download/ratchets-v1.0.0/fleet_ratchets-1.0.0-py3-none-any.whl\n"
PASS_GATE = '["{python}", "-c", "import candidate_marker"]'
FAIL_GATE = '["{python}", "-c", "import candidate_marker, sys; sys.exit(1)"]'
# Red against the candidate only: the release the repo pins has no `candidate_only` module.
BROKEN_GATE = ('["{python}", "-c", "import importlib.util as u, sys; '
               'sys.exit(1 if u.find_spec(\'candidate_only\') else 0)"]')
CHANGELOG = "# fleet-ratchets changelog\n\n## Unreleased (minor)\n\nAdds a thing.\n\n## 1.0.0 (major)\n\nFirst.\n"


def _init(root: Path) -> None:
    root.mkdir(parents=True)
    init_repo(root)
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
    assert "1 adopter gate(s) failed" in v.reason and "waits for the owner" in v.reason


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


def test_a_repo_already_red_is_named_but_does_not_block() -> None:
    v = rel.decide([_r("a", "pass"), _r("b", rel.PRE_EXISTING)], "minor")
    assert (v.label, v.ready, v.exit) == ("minor", True, 0)
    assert "1 already red" in v.reason


def test_only_already_red_repos_vouch_for_nothing() -> None:
    v = rel.decide([_r("a", rel.PRE_EXISTING)], "minor")
    assert (v.label, v.ready, v.exit) == ("unknown", False, 3)


# ---------------------------------------------------------------- end to end

def _adopter(fleet: Path, name: str, gate: str) -> Path:
    remote = fleet / f"{name}.git"
    init_repo(remote, bare=True)
    repo = fleet / name
    _init(repo)
    write(repo, ".fleet.toml", f"[ratchets_update]\nenabled = true\ngate = {gate}\n")
    write(repo, "requirements.txt", PIN)
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-q", "origin", "main")
    return repo


@pytest.fixture
def release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """A candidate at 1.1.0 (Unreleased minor) with the adopters `good` and `bad` on a temporary fleet root."""
    cand = tmp_path / "candidate"
    _init(cand)
    write(cand, "pyproject.toml", '[project]\nname = "fleet-ratchets"\nversion = "1.1.0"\n')
    write(cand, "docs/ratchets/general/ratchets-changelog.md", CHANGELOG)
    git(cand, "commit", "-q", "-m", "candidate")
    fleet = tmp_path / "fleet"
    fleet.mkdir()
    _adopter(fleet, "good", PASS_GATE)
    _adopter(fleet, "bad", PASS_GATE)

    def install(src: Path, overlay: Path, package: object) -> None:
        overlay.mkdir(parents=True)
        (overlay / "candidate_marker.py").write_text("", encoding="utf-8")
        if src == cand:
            (overlay / "candidate_only.py").write_text("", encoding="utf-8")

    def build(source: Path, folder: str, dest: Path, *, sdist: bool = False) -> list[Path]:
        dest.mkdir()
        files = [dest / "x.whl", dest / "x.tar.gz"]
        for path in files:
            path.write_bytes(path.name.encode())
        return files

    monkeypatch.setattr(release_files, "build", build)
    monkeypatch.setattr(bot, "install_release", install)
    monkeypatch.setattr(bot, "fetch_release", lambda source, ver, dest, package: None)
    monkeypatch.setattr(rel, "SLOT_RUNNER", tmp_path / "no-runner")  # the machine's gate queue is not under test
    monkeypatch.setattr(bot, "venv_python", lambda root: Path(sys.executable))
    return {"cand": cand, "fleet": fleet, "record": tmp_path / "out" / "record.md"}


def _main(r: dict[str, Path], *extra: str) -> int:
    return rel.main(["--candidate", str(r["cand"]), "--fleet-root", str(r["fleet"]),
                     "--record", str(r["record"]), *extra])


def _table(r: dict[str, Path]) -> str:
    return r["record"].with_name("record.adopters.md").read_text(encoding="utf-8")


def _tags(cand: Path) -> list[str]:
    return _git_out(cand, "tag", "-l").split()


def test_a_clean_candidate_with_every_gate_green_is_ready_and_tagged(release: dict, capsys: pytest.CaptureFixture[str]) -> None:
    assert _main(release, "--tag") == 0
    out = capsys.readouterr().out
    assert "RELEASE=ready label=minor version=1.1.0" in out
    record = release["record"].read_text(encoding="utf-8")
    assert "| good | pass |" in _table(release) and "| bad | pass |" in _table(release) and "Label: **minor**" in record
    assert _tags(release["cand"]) == ["ratchets-v1.1.0"]
    assert "passed 2, failed 0" in _git_out(release["cand"], "tag", "-l", "-n99", "ratchets-v1.1.0")
    recorded = release_files.tag_record(release["cand"], "ratchets-v1.1.0")
    assert recorded["commit"] == _git_out(release["cand"], "rev-parse", "HEAD").strip()
    assert (recorded["wheel_sha256"], recorded["sdist_sha256"]) == tuple(
        hashlib.sha256(name).hexdigest() for name in (b"x.whl", b"x.tar.gz"))
    for name in ("good", "bad"):  # the detached worktree is gone and the adopter's own checkout untouched
        assert len(_git_out(release["fleet"] / name, "worktree", "list").splitlines()) == 1
        assert _git_out(release["fleet"] / name, "status", "--porcelain") == ""


def test_a_release_whose_files_do_not_build_is_not_tagged(release: dict, monkeypatch: pytest.MonkeyPatch,
                                                          capsys: pytest.CaptureFixture[str]) -> None:
    def broken(*args: object, **kwargs: object) -> list[Path]:
        raise bot.StepError("build release: exit 1")

    monkeypatch.setattr(release_files, "build", broken)
    assert _main(release, "--tag", "--publish") == 1
    out = capsys.readouterr().out
    assert "TAG=held" in out and "PUBLISH=held" in out and _tags(release["cand"]) == []


def test_publish_alone_gates_nothing_and_uses_the_tag_that_exists(release: dict, tmp_path: Path,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    house = tmp_path / "house"
    write(release["cand"], ".fleet.toml", "[release]\nremotes = []\n")
    git(release["cand"], "commit", "-q", "-m", "publish to a folder")
    assert _main(release, "--publish", "--folder", str(house)) == 2  # no tag yet
    assert _main(release, "--tag") == 0
    capsys.readouterr()
    assert _main(release, "--publish", "--folder", str(house)) == 0
    out = capsys.readouterr().out
    assert "PUBLISH=published channel=folder 1" in out and "ADOPTERS=" not in out
    assert sorted(p.name for p in house.iterdir()) == ["x.tar.gz", "x.whl"]


def _set_gate(repo: Path, gate: str) -> None:
    write(repo, ".fleet.toml", f"[ratchets_update]\nenabled = true\ngate = {gate}\n")
    git(repo, "commit", "-q", "-m", "gate")
    git(repo, "push", "-q", "origin", "main")


def test_a_candidate_that_breaks_one_adopter_nobody_listed_is_refused_as_a_minor(
        release: dict, capsys: pytest.CaptureFixture[str]) -> None:
    _set_gate(release["fleet"] / "bad", BROKEN_GATE)
    assert _main(release, "--tag") == 1
    out = capsys.readouterr().out
    assert "RELEASE=hold label=major" in out and "TAG=held" in out
    record = release["record"].read_text(encoding="utf-8")
    assert "| bad | fail |" in _table(release) and "| good | pass |" in _table(release) and "Label: **major**" in record
    assert "passes on the release it pins" in _table(release)
    assert _tags(release["cand"]) == []


def test_an_adopter_red_on_its_own_base_is_reported_apart_and_the_release_goes_ahead(release: dict) -> None:
    _set_gate(release["fleet"] / "bad", FAIL_GATE)
    assert _main(release, "--tag") == 0
    assert "| bad | pre-existing red |" in _table(release)
    assert _tags(release["cand"]) == ["ratchets-v1.1.0"]
    assert len(_git_out(release["fleet"] / "bad", "worktree", "list").splitlines()) == 1


def test_a_failure_whose_pinned_release_cannot_be_checked_still_blocks(release: dict,
                                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    def gone(source: str, ver: str, dest: Path, package: object) -> None:
        raise bot.StepError("fetch release tag: exit 128")

    monkeypatch.setattr(bot, "fetch_release", gone)
    _set_gate(release["fleet"] / "bad", FAIL_GATE)
    assert _main(release, "--tag") == 1
    assert "| bad | fail |" in _table(release)


@pytest.mark.parametrize(("second", "exit_code", "row"), [
    ("pass", 0, "| bad | pass |"), ("fail", 1, "| bad | fail |"), ("unknown", 1, "| bad | fail |")])
def test_only_a_failure_that_repeats_counts_and_a_flake_is_named(
        release: dict, monkeypatch: pytest.MonkeyPatch, second: str, exit_code: int, row: str) -> None:
    answers = {"good": "pass", "bad": "fail", "bad-pinned": "pass", "bad-again": second}
    monkeypatch.setattr(bot, "run_gate", lambda cfg, root, tree, overlay: (answers[tree.name], "exit 9"))
    assert _main(release) == exit_code
    table = _table(release)
    assert row in table and ("flaky: the first was exit 9" in table) is (second == "pass")


def test_adopters_are_the_repos_that_pin_the_package(release: dict) -> None:
    fleet = release["fleet"]
    for name in ("no-pin", "pin-only", "unreadable"):
        _init(fleet / name)
    (fleet / "pin-only" / "requirements-dev.txt").write_text(PIN, encoding="utf-8")
    _init(fleet / "index-pin")
    (fleet / "index-pin" / "requirements.txt").write_text("fleet-ratchets==1.0.0\n", encoding="utf-8")
    (fleet / "unreadable" / ".fleet.toml").write_text("[ratchets_update\n", encoding="utf-8")
    git(fleet / "good", "worktree", "add", "-q", "--detach", str(fleet / "good-wt-1"))
    assert rel.find_adopters(fleet, bot.RATCHETS) == ["bad", "good", "index-pin", "pin-only", "unreadable"]
    with pytest.raises(ValueError):
        rel.find_adopters(fleet / "no-pin", bot.RATCHETS)


def test_an_adopter_is_found_and_gated_by_its_base_branch_not_its_checkout(release: dict) -> None:
    repo = release["fleet"] / "good"
    git(repo, "checkout", "-q", "-b", "cut-before-the-pin")
    git(repo, "rm", "-q", ".fleet.toml", "requirements.txt")
    git(repo, "commit", "-q", "-m", "as it was")
    assert rel.find_adopters(release["fleet"], bot.RATCHETS) == ["bad", "good"]
    assert _main(release) == 0
    assert "| good | pass |" in _table(release)
    (release["fleet"] / "good.git").rename(release["fleet"] / "moved.git")  # unreadable base, nothing local to go on
    assert rel.find_adopters(release["fleet"], bot.RATCHETS) == ["bad", "good"]


@pytest.mark.parametrize(("code", "state"), [(0, "pass"), (1, "fail"), (3, "unknown"), (124, "unknown"), (127, "unknown")])
def test_the_gate_queues_through_the_slot_runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int, state: str) -> None:
    runner = tmp_path / "gate_evidence.py"
    runner.write_text(f"import sys\nassert sys.argv[1] == 'run' and '--' in sys.argv\nsys.exit({code})\n", encoding="utf-8")
    monkeypatch.setattr(rel, "SLOT_RUNNER", runner)
    monkeypatch.setattr(bot, "venv_python", lambda root: Path(sys.executable))
    cfg = bot.parse_config({}, None)
    got, detail = rel.run_slotted_gate(cfg, tmp_path, tmp_path, tmp_path / "overlay")
    assert got == state and rel._PUBLIC_DETAIL.match(detail)


def test_an_unreachable_adopter_is_unknown_and_stops_the_tag(release: dict, capsys: pytest.CaptureFixture[str]) -> None:
    (release["fleet"] / "bad.git").rename(release["fleet"] / "moved.git")  # its remote is gone
    assert _main(release, "--tag") == 3
    out = capsys.readouterr().out
    assert "RELEASE=hold label=unknown" in out
    assert "| bad | unknown |" in _table(release)
    assert _tags(release["cand"]) == []


def test_an_unreadable_or_excluded_adopter_is_unknown(release: dict, tmp_path: Path) -> None:
    _init(release["fleet"] / "broken")
    (release["fleet"] / "broken" / ".fleet.toml").write_text("[ratchets_update\n", encoding="utf-8")
    assert _main(release, "--exclude", "bad") == 3
    record, table = release["record"].read_text(encoding="utf-8"), _table(release)
    assert "| bad | unknown | 0s | not run: excluded by the operator |" in table
    assert "| broken | unknown |" in table and str(tmp_path) not in table + record
    assert "Adopters gated: 2 (passed 1, failed 0, already red 0, unconfirmed 1); skipped: 1" in record


def test_a_dirty_candidate_passes_but_is_not_tagged(release: dict, capsys: pytest.CaptureFixture[str]) -> None:
    write(release["cand"], "scratch.txt", "x", track=False)
    assert _main(release, "--tag") == 1
    assert "TAG=held the candidate tree has uncommitted changes" in capsys.readouterr().out
    assert _tags(release["cand"]) == []


def test_a_gate_detail_that_could_name_a_path_is_not_recorded(release: dict, monkeypatch: pytest.MonkeyPatch,
                                                                tmp_path: Path) -> None:
    monkeypatch.setattr(bot, "run_gate", lambda cfg, root, tree, overlay: ("unknown", f"could not start: {tmp_path}"))
    assert _main(release) == 3
    table = _table(release)
    assert "the gate could not start" in table and str(tmp_path) not in table


def test_an_exclude_that_is_no_adopter_is_a_configuration_error(release: dict) -> None:
    assert _main(release, "--exclude", "nope") == 2


def test_the_tag_message_holds_counts_and_digests_and_names_no_adopter(release: dict,
                                                                       capsys: pytest.CaptureFixture[str]) -> None:
    fleet = release["fleet"]
    _adopter(fleet, "invented-lighthouse", PASS_GATE)
    _set_gate(_adopter(fleet, "invented-orchard", PASS_GATE), FAIL_GATE)  # already red: the verdict's reason covers it
    assert _main(release, "--tag") == 0
    message = _git_out(release["cand"], "cat-file", "tag", "ratchets-v1.1.0")
    record = release["record"].read_text(encoding="utf-8")
    for public in (message, record):  # a hand-made tag takes the record file, so it is public text too
        assert not [name for name in ("invented-lighthouse", "invented-orchard") if name in public]
        assert "Adopters gated: 4 (passed 3, failed 0, already red 1, unconfirmed 0); skipped: 0" in public
        assert "wheel_sha256=" in public and "sdist_sha256=" in public
    table = release["record"].with_name("record.adopters.md").read_text(encoding="utf-8")
    assert "| invented-orchard | pre-existing red |" in table and "| invented-lighthouse | pass |" in table
    assert "| invented-orchard | pre-existing red |" in capsys.readouterr().out
