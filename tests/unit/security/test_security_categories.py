"""The security ratchet's honest outcomes: a file no scanner could read, and one report line per category.

A count of zero must mean "looked, found none", so what was not read, not run or has no rule is its own state.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.ratchets import security_ratchet as sr
from scripts.ratchets.security_rules import path_flow, semgrep_scan, streamlit_config
from scripts.ratchets.security_rules import security_categories as cats
from tests._git_repo import init_repo
from tests.unit.ratchets.safety.test_security_ratchet import check, collector, git

BROKEN = "import subprocess\ndef f(:\n    return ((\n"


def repo(tmp_path: Path, table: str) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    (root / ".fleet.toml").write_text(f'[security_ratchet]\nenabled = true\nbase_ref = "main"\n{table}\n', encoding="utf-8")
    (root / "app.py").write_text("import socketserver\n\nsocketserver.TCPServer(('0.0.0.0', 80), None)\n", encoding="utf-8")
    init_repo(root)
    git(root, "config", "core.hooksPath", str(tmp_path / "no-hooks"))
    return root


def line(out: str, category: str) -> str:
    return next(ln.strip() for ln in out.splitlines() if ln.startswith(f"  {category}: "))


@pytest.mark.parametrize("table", ['tools = ["semgrep"]\nsemgrep_configs = []', 'tools = ["ruff"]\nruff_rules = ["S104"]'])
def test_a_file_a_scanner_cannot_parse_is_unknown_never_a_pass(tmp_path: Path, table: str,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    root = repo(tmp_path, table)
    assert check(root, capsys, init=True)[0] == sr.EXIT_PASS
    baseline = (root / ".ratchets" / "security.json").read_bytes()
    (root / "broken.py").write_text(BROKEN, encoding="utf-8")
    code, out = check(root, capsys)
    assert code == sr.EXIT_NOT_CONFIRMED and "1 file(s) NOT READ" in out and "\n  broken.py\n" in out and "PASS" not in out
    assert "NOT CONFIRMED" in line(out, "access")
    assert sr.run(root, init=False, update=True, allow_additions=True) == sr.EXIT_NOT_CONFIRMED
    assert (root / ".ratchets" / "security.json").read_bytes() == baseline
    capsys.readouterr()
    toml = root / ".fleet.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + 'exclude = ["broken.py"]\n', encoding="utf-8")
    assert check(root, capsys)[0] == sr.EXIT_PASS


def test_an_unread_file_does_not_hide_a_finding_elsewhere(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = repo(tmp_path, 'tools = ["ruff"]\nruff_rules = ["S104"]')
    check(root, capsys, init=True)
    (root / "broken.py").write_text(BROKEN, encoding="utf-8")
    (root / "new.py").write_text("import socketserver\n\nsocketserver.TCPServer(('0.0.0.0', 81), None)\n", encoding="utf-8")
    git(root, "add", ".fleet.toml", "app.py")
    git(root, "commit", "-q", "-m", "base")
    code, out = check(root, capsys)
    assert code == sr.EXIT_NEW and "new.py:3 ruff S104" in out and "NOT READ" in out


FINISHED: dict[str, object] = {"skipped_rules": [], "time": {"fixpoint_timeouts": []}}


def stop(path: str) -> dict[str, object]:
    """One entry of `time.fixpoint_timeouts`, as Semgrep 1.189.0 writes it."""
    return {"error_type": "Fixpoint timeout", "severity": "warn",
            "message": f"Fixpoint timeout while performing taint analysis at {path}:144:4 [rules: 1, first: sql-script-content-executed]",
            "location": {"path": path, "start": {"line": 144, "col": 5, "offset": 5582}, "end": {"line": 144, "col": 17, "offset": 5594}}}


def test_a_semgrep_timeout_or_partial_parse_is_not_read_and_a_broken_test_file_is_ignored(tmp_path: Path) -> None:
    col = collector(tmp_path)
    semgrep_scan.parse_semgrep({"results": [], "errors": [
        {"level": "warn", "type": "Timeout", "path": "slow.py"},
        {"level": "warn", "type": ["PartialParsing", []], "path": "web/half.js"},
        {"level": "warn", "type": "Syntax error", "path": "tests/test_broken.py"},
        {"level": "info", "type": "Other", "path": "fine.py"},
        {"level": "warn", "type": "RuleParseError", "message": "a rule was dropped"},
    ], "skipped_rules": [], "time": {"fixpoint_timeouts": [
        stop("src\\web\\nested.py"), stop("tests\\test_nested.py"), {"message": "stopped somewhere"}]}}, col, {}, cats.category_of_cwe)
    assert col.unread == {"slow.py", "web/half.js", "(no file named: a rule was dropped)", "src/web/nested.py",
                          "(no file named: stopped somewhere)"}
    with pytest.raises(sr.NotRun):
        semgrep_scan.parse_semgrep({"results": [], "errors": [{"level": "error", "message": "no rules"}], **FINISHED}, col, {}, cats.category_of_cwe)


def test_a_file_a_rule_stopped_on_is_read_once_more_before_it_counts_as_unread(tmp_path: Path) -> None:
    def hit(row: int) -> dict[str, object]:
        return {"check_id": "a", "path": "slow.py", "start": {"line": row}, "extra": {"severity": "ERROR"}}

    def report(rows: list[int], *stopped: str) -> dict[str, object]:
        return {"results": [hit(r) for r in rows], "errors": [], "skipped_rules": [],
                "time": {"fixpoint_timeouts": [stop(path) for path in stopped]}}

    asked: list[list[str]] = []

    def again(targets: list[str]) -> object:
        asked.append(targets)
        return report([1, 2], "nested.py")

    col = collector(tmp_path)
    semgrep_scan.parse_semgrep(semgrep_scan.reread_stopped(report([1], "slow.py", "slow.py", "nested.py"), again), col, {}, cats.category_of_cwe)
    assert asked == [["--jobs", "1", "nested.py", "slow.py"]] and col.unread == {"nested.py"} and [f.line for f in col.findings()] == [1, 2]
    assert semgrep_scan.reread_stopped(report([1]), again) == report([1]) and len(asked) == 1


def test_a_semgrep_report_that_skipped_a_rule_or_cannot_say_so_is_not_run(tmp_path: Path) -> None:
    report = {"results": [], "errors": [], **FINISHED}
    semgrep_scan.parse_semgrep(report, collector(tmp_path), {}, cats.category_of_cwe)
    failed = {"results": [], "errors": [{"level": "error", "message": "the registry did not answer"}]}
    with pytest.raises(sr.NotRun, match="registry did not answer"):
        semgrep_scan.parse_semgrep(semgrep_scan.reread_stopped(failed, lambda _targets: {}), collector(tmp_path), {}, cats.category_of_cwe)
    with pytest.raises(sr.NotRun, match=r"skipped 1 rule"):
        semgrep_scan.parse_semgrep({**report, "skipped_rules": [{"rule_id": "a"}]}, collector(tmp_path), {}, cats.category_of_cwe)
    for key, partial in {"skipped_rules": {"time": FINISHED["time"]}, "fixpoint_timeouts": {"skipped_rules": [], "time": {}},
                         "`fixpoint_timeouts`": {"skipped_rules": []}}.items():
        with pytest.raises(sr.NotRun, match=f"{key}.*too old"):
            semgrep_scan.parse_semgrep({"results": [], "errors": [], **partial}, collector(tmp_path), {}, cats.category_of_cwe)


def test_a_package_with_no_advisory_lookup_is_named(tmp_path: Path) -> None:
    col = collector(tmp_path)
    sr.parse_pip_audit({"dependencies": [{"name": "local-pkg", "skip_reason": "not on the index"}]}, col, "requirements.txt")
    assert col.skipped == {"local-pkg"} and not col.findings()


# ---------------------------------------------------------------- categories

def test_every_shipped_rule_has_exactly_one_category() -> None:
    custom = cats.custom_rules(sr.RULES_DIR)  # raises on an id in two files or a file named after no category
    assert custom and set(custom.values()) <= set(cats.CATEGORIES)
    assert set(cats.RUFF_CATEGORY) == set(sr.DEFAULT_RUFF_RULES)
    assert set(cats.TOOL_CATEGORY) | {"ruff", "semgrep"} == set(sr.TOOLS)
    assert cats.BUILT_IN_READERS == {r.TOOL: (r.CATEGORY, len(r.RULES)) for r in (streamlit_config, path_flow)}
    assert {*cats.RUFF_CATEGORY.values(), *cats.TOOL_CATEGORY.values(), *cats._CWE_CATEGORY} <= set(cats.CATEGORIES)
    numbers = [n for listed in cats._CWE_CATEGORY.values() for n in listed]
    assert len(numbers) == len(set(numbers)), "a CWE sits in two categories"


def test_a_rule_file_with_a_wrong_name_or_a_repeated_id_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no rule file"):
        cats.custom_rules(tmp_path)
    (tmp_path / "paths.yaml").write_text("rules:\n  - id: a\n", encoding="utf-8")
    (tmp_path / "ssrf.yaml").write_text("rules:\n  - id: a\n", encoding="utf-8")
    with pytest.raises(ValueError, match="defined twice"):
        cats.custom_rules(tmp_path)
    (tmp_path / "misc.yaml").write_text("rules:\n", encoding="utf-8")
    with pytest.raises(ValueError, match="misc.yaml"):
        cats.custom_rules(tmp_path)


def test_the_report_tells_clean_from_not_checked_not_confirmed_and_not_applicable(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = repo(tmp_path, 'tools = ["ruff"]\nruff_rules = ["S104", "S501"]\nnot_applicable = { config = "no settings" }')
    out = check(root, capsys, init=True)[1]
    assert line(out, "access").startswith("access: 1 open, 0 baselined (ruff S104, streamlit-config 5 rules); NOT CHECKED by semgrep")
    code, out = check(root, capsys)
    assert code == sr.EXIT_PASS
    assert line(out, "access").startswith("access: 0 open, 1 baselined")
    assert line(out, "transport").startswith("transport: 0 open, 0 baselined (ruff S501)")
    assert line(out, "secrets") == "secrets: NOT CHECKED: semgrep, gitleaks not listed in tools"
    assert line(out, "formula") == "formula: NOT CHECKED: semgrep not listed in tools"
    assert line(out, "config") == "config: does not apply: no settings"
    assert sum(out.count(f"\n  {c}: ") for c in cats.CATEGORIES) == 13
    assert "scanner versions: ruff " in out and "ruff unknown" not in out


def test_a_category_with_no_rule_says_so_and_every_shipped_category_has_one() -> None:
    bare = cats.category_lines(sr.TOOLS, (), {}, {}, (), {})
    assert "formula: NOT CHECKED: no rule of this ratchet reads it" in bare
    shipped = cats.category_lines((*sr.TOOLS, *cats.BUILT_IN_READERS), sr.DEFAULT_RUFF_RULES, cats.custom_rules(sr.RULES_DIR), {}, (), {})
    assert not [ln for ln in shipped if "NOT CHECKED" in ln]


def test_not_applicable_needs_a_known_category_and_a_reason() -> None:
    for bad in ('{ spreadsheets = "none" }', '{ formula = " " }', '["formula"]'):
        with pytest.raises(sr.ConfigError):
            sr.parse_config(f"[security_ratchet]\nenabled = true\nnot_applicable = {bad}\n")


def test_a_registry_finding_lands_in_the_category_of_its_cwe() -> None:
    assert cats.category_of_cwe({"cwe": ["CWE-89: SQL Injection"]}) == "injection"
    assert cats.category_of_cwe({"cwe": "CWE-353: Missing Integrity Check"}) == "supply-chain"
    assert cats.category_of_cwe({"cwe": ["CWE-9999: unknown"]}) == cats.category_of_cwe(None) == cats.OTHER
