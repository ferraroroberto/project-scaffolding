"""The two tiers: what a per-change run leaves to the weekly sweep, and that the sweep files it.

Also the three changes that travel with the tiers: import order fixed in place, the request budget
judging only changed files, and the disabled-rules listing under a gate summary.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest

from scripts.ratchets import dead_code_ratchet, run_ratchets, static_ratchet, test_value_ratchet
from scripts.ratchets import ratchet_baseline as tiers
from scripts.ratchets import request_budget_ratchet as budget
from scripts.ratchets.update_bot import weekly_sweep
from tests._git_repo import git, write


@pytest.fixture
def per_change(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(tiers.TIER_ENV, raising=False)
    monkeypatch.delenv("CI", raising=False)


def repo(tmp_path: Path, fleet: str, files: dict[str, str]) -> Path:
    git(tmp_path, "init", "-q")
    write(tmp_path, ".fleet.toml", fleet)
    for name, text in files.items():
        write(tmp_path, name, text)
    git(tmp_path, "add", "-A")
    return tmp_path


def test_a_weekly_check_is_judged_by_the_sweep_and_said_to_be_unjudged_on_a_change(
        tmp_path: Path, per_change: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    root = repo(tmp_path, "[dead_code_ratchet]\nenabled = true\n",
                {".ratchets/dead-code.json": '{"version": 1, "entries": []}\n', "src/a.py": "def unused():\n    pass\n"})

    assert dead_code_ratchet.main(["--root", str(root)]) == 0
    assert "WEEKLY" in capsys.readouterr().out
    monkeypatch.setenv(tiers.TIER_ENV, tiers.WEEKLY_TIER)
    assert dead_code_ratchet.main(["--root", str(root)]) == 1


def test_import_order_is_fixed_before_the_check_and_left_alone_in_ci(
        tmp_path: Path, per_change: None, monkeypatch: pytest.MonkeyPatch) -> None:
    unsorted = "import sys\nimport os\n\nprint(os, sys)\n"
    root = repo(tmp_path, "[static_ratchet]\nenabled = true\nduplicates = false\n", {"src/a.py": unsorted})
    finding = static_ratchet.Finding("order:I001:src/a.py:x", "order", ("src/a.py",), "I001", 1)

    monkeypatch.setenv("CI", "true")
    assert static_ratchet.fix_import_order(root, [finding]) == []
    monkeypatch.delenv("CI")
    assert static_ratchet.fix_import_order(root, [finding]) == ["src/a.py"]
    assert (root / "src/a.py").read_text(encoding="utf-8").startswith("import os\nimport sys\n")


def test_request_budget_judges_only_the_changed_files(capsys: pytest.CaptureFixture[str]) -> None:
    cfg = budget.parse_config("[request_budget_ratchet]\nenabled = true\n")
    assert cfg is not None
    rule = budget.RULES[0]
    current = {"app/untouched.js": Counter({rule: 1})}
    tree = budget.Tree({"app/untouched.js": [budget.Hit("app/untouched.js", 3, rule, "a poll")]}, [], [])

    assert budget._check(cfg, tree, current, {}, {"app/other.js"}) == 0
    assert budget._check(cfg, tree, current, {}, {"app/untouched.js"}) == 1
    assert budget._check(cfg, tree, current, {}, None) == 1  # git could not say: everything is judged
    capsys.readouterr()


def test_the_listing_names_what_is_off_and_what_is_weekly(tmp_path: Path) -> None:
    repo(tmp_path, '[static_ratchet]\nenabled = true\nduplicates = false\n'
                                   '[personal_data_ratchet]\nenabled = true\nrules = ["user-path"]\n', {})

    off, rules, weekly = run_ratchets.off_lines(tmp_path)

    assert "glossary" in off and "static," not in off
    assert "duplicates" in rules and "personal-email" in rules
    assert "personal_data: user-path" in weekly
    assert run_ratchets.off_lines(tmp_path / "absent")[0].startswith("rules off: UNKNOWN")


def test_the_listing_reads_a_design_lint_switch_on_as_the_lints_own_names(tmp_path: Path) -> None:
    repo(tmp_path, '[design_lint_ratchet]\nenabled = true\nswitch_on = ["palette-role"]\n'
                   '[personal_data_ratchet]\nenabled = true\nswitch_on = ["no-such-rule"]\n', {})

    _off, rules, _weekly = run_ratchets.off_lines(tmp_path)

    assert "design_lint" not in rules
    assert "personal_data: UNKNOWN" in rules


@pytest.mark.parametrize("existing", [None, 7], ids=["opens", "comments"])
def test_a_red_sweep_files_one_issue_and_never_a_second(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: int | None) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], *_args: object, **_kwargs: object) -> str:
        calls.append(cmd)
        if cmd[1:3] == ["remote", "get-url"]:
            return "https://github.com/o/r.git\n"
        if cmd[1:3] == ["issue", "list"]:
            return json.dumps([{"number": existing, "title": weekly_sweep.ISSUE_TITLE}] if existing else [])
        return "https://github.com/o/r/issues/8\n"

    monkeypatch.setattr(weekly_sweep._bot, "run", fake_run)
    body = weekly_sweep.issue_body({"glossary": weekly_sweep.FAIL, "structure": weekly_sweep.PASS},
                                   "a" * 40, "log.txt", "2027-01-03")

    weekly_sweep.file_issue(tmp_path, "origin", body)

    verbs = [c[2] for c in calls if c[:2] == ["gh", "issue"]]
    assert verbs == ["list", "comment" if existing else "create"]
    assert existing or "@me" in calls[-1]
    assert "glossary" in body and "structure" not in body


def test_a_unit_is_not_counted_against_itself_and_a_repo_names_its_own_base(tmp_path: Path) -> None:
    cfg = test_value_ratchet.Config()
    now = datetime.now(UTC)
    write(tmp_path, "map.json", json.dumps({
        "built_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "lines": ["a:1", "a:2"],
        "units": {"old": 1, "new": 2}, "covering": {"a:1": [0, 1], "a:2": [0]}}), track=False)

    assert test_value_ratchet.load_map(tmp_path / "map.json", cfg, now, ("new",))[0] == {"a:1"}
    assert weekly_sweep.base_branch(tmp_path, {"base": "trunk"}) == ("origin", "trunk")
    git(tmp_path, "init", "-q")
    assert weekly_sweep.base_branch(tmp_path, {}) == ("origin", "main")
    assert weekly_sweep.check_command(tmp_path, tmp_path / "absent", "dead_code")[-2:] == ["--root", str(tmp_path)]


def test_a_sweep_without_a_recorded_test_run_is_not_confirmed(tmp_path: Path) -> None:
    assert "no unit ledger" in str(weekly_sweep.test_value_args(tmp_path, tmp_path, {}))
    assert weekly_sweep.enabled({"glossary_ratchet": {"enabled": True}, "test_value_ratchet": {"enabled": True}}) == [
        "glossary", "test_value"]


@pytest.mark.parametrize("states", ["told", "changed"])
def test_the_daily_run_is_security_alone_and_does_not_repeat_itself(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, states: str) -> None:
    calls: list[list[str]] = []
    results = {"security": weekly_sweep.FAIL}
    said = weekly_sweep.issue_body(results, "a" * 40, "log.txt", "2027-01-03", daily=True)

    def fake_run(cmd: list[str], *_args: object, **_kwargs: object) -> str:
        calls.append(cmd)
        if cmd[1:3] == ["remote", "get-url"]:
            return "https://github.com/o/r.git\n"
        return json.dumps([{"number": 7, "title": weekly_sweep.DAILY_ISSUE_TITLE, "body": said, "comments": []}])

    monkeypatch.setattr(weekly_sweep._bot, "run", fake_run)
    now = results if states == "told" else {"security": weekly_sweep.UNKNOWN}

    weekly_sweep.file_issue(tmp_path, "origin", "body", weekly_sweep.DAILY_ISSUE_TITLE, weekly_sweep.issue_rows(now))

    assert [c[2] for c in calls if c[:2] == ["gh", "issue"]] == (["list"] if states == "told" else ["list", "comment"])
    tables = {"security_ratchet": {"enabled": True}, "glossary_ratchet": {"enabled": True}}
    assert weekly_sweep.enabled(tables, daily=True) == ["security"]
