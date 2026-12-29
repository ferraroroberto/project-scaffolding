"""Tests for the baseline-and-ratchet static-analysis stage (project-scaffolding#410).

Three layers, mirroring `test_classify_e2e.py` / `test_vendored_catalog.py`:

1. **Pure logic** against captured jscpd / ruff JSON shapes: config parsing, key
   stability when lines shift, the new-versus-baselined diff, every CLI mode
   (the detectors are stubbed here, so these run in milliseconds).
2. **The acceptance criteria, end to end** on throwaway trees with the *real*
   jscpd (pinned, via `npx`) and ruff: a newly introduced duplicate or unused
   import fails and is named, the same findings in the baseline pass, removing
   a baselined hit passes and `--update-baseline` shrinks the file. A missing
   prerequisite is a hard failure, never `pytest.skip` -- a skipped ratchet is
   how a regression ships looking green.
3. **Self-adoption** -- this repo's own declaration and gate wiring.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ratchets import static_ratchet as sr
from src.no_window import NO_WINDOW
from tests._git_repo import git

REPO_ROOT = Path(__file__).resolve().parents[4]
ROOT = REPO_ROOT  # parse_* only use it to relativise absolute paths


# ------------------------------------------------------------------ helpers

def dup(first: str, second: str, fragment: str, start: int = 1) -> dict[str, object]:
    return {
        "firstFile": {"name": first, "start": start},
        "secondFile": {"name": second, "start": 1},
        "fragment": fragment,
        "format": "python",
    }


def ruff_item(code: str, filename: str, message: str, row: int = 1) -> dict[str, object]:
    return {"code": code, "filename": filename, "message": message, "location": {"row": row, "column": 1}}


def finding(key: str, kind: str = "unused", files: tuple[str, ...] = ("a.py",)) -> sr.Finding:
    return sr.Finding(key, kind, files, "detail")


# ------------------------------------------------------------------- config

def test_absent_or_disabled_table_is_not_enabled() -> None:
    assert sr.parse_config('layer = "x"\n') is None
    assert sr.parse_config("[static_ratchet]\nenabled = false\n") is None
    assert sr.parse_config("[static_ratchet]\n") is None  # opting in is explicit


def test_enabled_table_gets_the_documented_defaults() -> None:
    cfg = sr.parse_config("[static_ratchet]\nenabled = true\n")
    assert cfg == sr.Config(".ratchets/static.json", 10, 100, ())


def test_enabled_table_honours_every_key() -> None:
    cfg = sr.parse_config(
        '[static_ratchet]\nenabled = true\nbaseline = "b.json"\nmin_lines = 7\n'
        'min_tokens = 55\nexclude = ["**/_vendored/**"]\nruff_rules = ["S113"]\n'
    )
    assert cfg == sr.Config("b.json", 7, 55, ("**/_vendored/**",), ("S113",))


def test_ruff_rules_default_to_the_curated_set_and_may_be_emptied() -> None:
    cfg = sr.parse_config("[static_ratchet]\nenabled = true\n")
    assert cfg is not None and cfg.ruff_rules == sr.DEFAULT_RULES
    cfg = sr.parse_config("[static_ratchet]\nenabled = true\nruff_rules = []\n")
    assert cfg is not None and cfg.ruff_rules == ()


def test_every_curated_code_is_a_bug_security_or_import_order_code_and_listed_once() -> None:
    assert all(code[0] in "BS" or code == sr.IMPORT_ORDER_RULE for code in sr.DEFAULT_RULES)
    assert sr.IMPORT_ORDER_RULE in sr.DEFAULT_RULES
    assert len(set(sr.DEFAULT_RULES)) == len(sr.DEFAULT_RULES)
    assert sr.TEST_IGNORED_RULES <= set(sr.DEFAULT_RULES)


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("enabled = true\nmin_line = 7\n", id="typo-in-key"),
        pytest.param('enabled = "yes"\n', id="enabled-not-bool"),
        pytest.param("enabled = true\nmin_lines = 0\n", id="zero-lines"),
        pytest.param("enabled = true\nmin_tokens = true\n", id="bool-as-int"),
        pytest.param('enabled = true\nexclude = "x"\n', id="exclude-not-list"),
        pytest.param('enabled = true\nbaseline = ""\n', id="empty-baseline"),
        pytest.param('enabled = true\nruff_rules = "S113"\n', id="rules-not-list"),
        pytest.param('enabled = true\nruff_rules = ["s113"]\n', id="rule-not-a-code"),
    ],
)
def test_malformed_table_fails_loud(body: str) -> None:
    with pytest.raises(sr.ConfigError):
        sr.parse_config("[static_ratchet]\n" + body)


# ---------------------------------------------------------------- globs

@pytest.mark.parametrize(
    ("glob", "path", "expected"),
    [
        ("**/node_modules/**", "node_modules/x.js", True),
        ("**/node_modules/**", "web/node_modules/a/b.js", True),
        ("**/node_modules/**", "web/modules/b.js", False),
        ("**/*.min.js", "a.min.js", True),
        ("**/*.min.js", "static/a.min.js", True),
        ("**/*.min.js", "static/a.js", False),
        ("app/*.py", "app/x.py", True),
        ("app/*.py", "app/sub/x.py", False),
    ],
)
def test_glob_matching(glob: str, path: str, expected: bool) -> None:
    assert sr.is_excluded(path, (glob,)) is expected


# ----------------------------------------------------------------- jscpd keys

FRAGMENT = "def f():\n    x = compute(1)\n    return x"


def test_dup_key_survives_a_line_shift() -> None:
    before = sr.parse_jscpd({"duplicates": [dup("a.py", "b.py", FRAGMENT, start=3)]}, ROOT, ())
    after = sr.parse_jscpd({"duplicates": [dup("a.py", "b.py", FRAGMENT, start=250)]}, ROOT, ())
    assert [f.key for f in before] == [f.key for f in after]
    assert before[0].files == ("a.py", "b.py")


def test_dup_key_ignores_whitespace_but_not_content() -> None:
    base = sr.parse_jscpd({"duplicates": [dup("a.py", "b.py", FRAGMENT)]}, ROOT, ())
    reflowed = sr.parse_jscpd({"duplicates": [dup("a.py", "b.py", FRAGMENT.replace("\n    ", "\n\t\t"))]}, ROOT, ())
    edited = sr.parse_jscpd({"duplicates": [dup("a.py", "b.py", FRAGMENT.replace("compute(1)", "compute(2)"))]}, ROOT, ())
    assert base[0].key == reflowed[0].key
    assert base[0].key != edited[0].key  # strict: editing a clone is a new hit


def test_dup_key_is_the_sorted_pair() -> None:
    forward = sr.parse_jscpd({"duplicates": [dup("a.py", "b.py", FRAGMENT)]}, ROOT, ())
    backward = sr.parse_jscpd({"duplicates": [dup("b.py", "a.py", FRAGMENT)]}, ROOT, ())
    assert forward[0].key.endswith(":a.py|b.py")
    assert backward[0].key.endswith(":a.py|b.py")


def test_repeated_identical_dup_gets_an_ordinal() -> None:
    report = {"duplicates": [dup("a.py", "b.py", FRAGMENT, start=1), dup("a.py", "b.py", FRAGMENT, start=40)]}
    keys = [f.key for f in sr.parse_jscpd(report, ROOT, ())]
    assert len(keys) == 2
    assert keys[1] == keys[0] + "#2"


def test_dup_touching_an_excluded_file_is_dropped() -> None:
    report = {"duplicates": [dup("app/_vendored/x.js", "b.js", FRAGMENT)]}
    assert sr.parse_jscpd(report, ROOT, ("**/_vendored/**",)) == []


@pytest.mark.parametrize("report", [None, [], {}, {"duplicates": "x"}, {"duplicates": [{"firstFile": {}}]}])
def test_malformed_jscpd_report_is_not_confirmed(report: object) -> None:
    with pytest.raises(sr.NotConfirmed):
        sr.parse_jscpd(report, ROOT, ())


# ----------------------------------------------------------------- ruff keys

def test_unused_import_key_names_the_symbol() -> None:
    items = [ruff_item("F401", str(ROOT / "pkg" / "m.py"), "`os` imported but unused", row=3)]
    (f,) = sr.parse_ruff(items, ROOT, ())
    assert f.key == "unused:F401:pkg/m.py:os"
    assert f.files == ("pkg/m.py",)


def test_unused_key_survives_a_line_shift() -> None:
    a = sr.parse_ruff([ruff_item("F841", "m.py", "Local variable `x` is assigned to but never used", row=4)], ROOT, ())
    b = sr.parse_ruff([ruff_item("F841", "m.py", "Local variable `x` is assigned to but never used", row=90)], ROOT, ())
    assert a[0].key == b[0].key


def test_repeated_unused_symbol_in_one_file_gets_ordinals() -> None:
    msg = "Local variable `x` is assigned to but never used"
    keys = [f.key for f in sr.parse_ruff([ruff_item("F841", "m.py", msg, row=r) for r in (9, 2)], ROOT, ())]
    assert keys == ["unused:F841:m.py:x", "unused:F841:m.py:x#2"]


def test_message_without_a_backticked_name_falls_back_to_the_source_line(tmp_path: Path) -> None:
    (tmp_path / "m.py").write_text("import os\n    import sys  \n", encoding="utf-8")
    (f,) = sr.parse_ruff([ruff_item("F401", "m.py", "imported but unused", row=2)], tmp_path, ())
    assert f.key == "unused:F401:m.py:import sys"


def test_unused_in_an_excluded_path_is_dropped() -> None:
    items = [ruff_item("F401", "web/node_modules/m.py", "`os` imported but unused")]
    assert sr.parse_ruff(items, ROOT, sr.BUILTIN_EXCLUDES) == []


def test_bug_or_security_key_is_the_source_line_and_survives_a_line_shift(tmp_path: Path) -> None:
    (tmp_path / "m.py").write_text("x = 1\n    r = requests.get(url)  \n", encoding="utf-8")
    msg = "Probable use of `requests` call without timeout"
    (f,) = sr.parse_ruff([ruff_item("S113", "m.py", msg, row=2)], tmp_path, ())
    assert f.key == "lint:S113:m.py:r = requests.get(url)"
    assert f.kind == "lint"
    (tmp_path / "m.py").write_text("x = 1\n\n\n    r = requests.get(url)  \n", encoding="utf-8")
    (g,) = sr.parse_ruff([ruff_item("S113", "m.py", msg, row=4)], tmp_path, ())
    assert g.key == f.key


def test_import_order_key_is_the_block_head_in_its_own_key_space(tmp_path: Path) -> None:
    (tmp_path / "m.py").write_text('"""doc."""\n\nimport sys\nimport os\n', encoding="utf-8")
    msg = "Import block is un-sorted or un-formatted"
    (f,) = sr.parse_ruff([ruff_item("I001", "m.py", msg, row=3)], tmp_path, ())
    assert f.key == "order:I001:m.py:import sys"
    assert f.kind == "order"
    (tmp_path / "m.py").write_text('"""doc."""\n\n\nimport sys\nimport os\n', encoding="utf-8")
    (g,) = sr.parse_ruff([ruff_item("I001", "m.py", msg, row=4)], tmp_path, ())
    assert g.key == f.key


def test_import_order_is_reported_in_tests_too(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("import sys\nimport os\n", encoding="utf-8")
    items = [ruff_item("I001", "tests/test_a.py", "Import block is un-sorted or un-formatted")]
    assert [f.key for f in sr.parse_ruff(items, tmp_path, ())] == ["order:I001:tests/test_a.py:import sys"]


def test_shell_and_exec_codes_are_not_reported_in_tests_but_bug_codes_are(tmp_path: Path) -> None:
    for name in ("tests/test_a.py", "app/test_b.py", "app/run.py"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("subprocess.run(cmd, shell=True)\n", encoding="utf-8")
    items = [ruff_item("S602", n, "`subprocess` call with `shell=True`") for n in ("tests/test_a.py", "app/test_b.py", "app/run.py")]
    items.append(ruff_item("B017", "tests/test_a.py", "Do not assert blind exception"))
    keys = sorted(f.key for f in sr.parse_ruff(items, tmp_path, ()))
    assert keys == [
        "lint:B017:tests/test_a.py:subprocess.run(cmd, shell=True)",
        "lint:S602:app/run.py:subprocess.run(cmd, shell=True)",
    ]


@pytest.mark.parametrize("items", [None, {}, [{"code": "F401"}]])
def test_malformed_ruff_output_is_not_confirmed(items: object) -> None:
    with pytest.raises(sr.NotConfirmed):
        sr.parse_ruff(items, ROOT, ())


# ------------------------------------------------------- baseline file + diff

def test_baseline_round_trips_sorted_one_entry_per_line(tmp_path: Path) -> None:
    findings = {f.key: f for f in (finding("unused:F401:z.py:b", files=("z.py",)), finding("dup:abc:a.py|b.py", "dup", ("a.py", "b.py")))}
    text = sr.render_baseline(findings, {"jscpd": "x", "ruff": "y"})
    path = tmp_path / "b.json"
    path.write_text(text, encoding="utf-8")
    assert sr.read_baseline(path) == {"dup:abc:a.py|b.py": ("a.py", "b.py"), "unused:F401:z.py:b": ("z.py",)}
    entry_lines = [ln for ln in text.splitlines() if '"key"' in ln]
    assert [json.loads(ln.rstrip(","))["key"] for ln in entry_lines] == ["dup:abc:a.py|b.py", "unused:F401:z.py:b"]


def test_empty_baseline_renders_as_valid_json(tmp_path: Path) -> None:
    path = tmp_path / "b.json"
    path.write_text(sr.render_baseline({}, {"jscpd": "x", "ruff": "y"}), encoding="utf-8")
    assert sr.read_baseline(path) == {}


@pytest.mark.parametrize(
    "text",
    ["not json", "[]", '{"version": 2, "entries": []}', '{"version": 1}', '{"version": 1, "entries": [{"key": 1}]}'],
)
def test_bad_baseline_file_raises_config_error(tmp_path: Path, text: str) -> None:
    path = tmp_path / "b.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(sr.ConfigError):
        sr.read_baseline(path)


def test_diff_splits_new_from_gone() -> None:
    current = {k: finding(k) for k in ("a", "b")}
    new, gone = sr.diff(current, {"b": ("a.py",), "c": ("a.py",)})
    assert [f.key for f in new] == ["a"]
    assert gone == ["c"]


# --------------------------------------------------------- CLI modes (stubbed)

@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A root with the stage enabled; detectors are stubbed via `current`."""
    git(tmp_path, "init", "-q")
    (tmp_path / ".fleet.toml").write_text("[static_ratchet]\nenabled = true\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    monkeypatch.setattr(sr, "tool_versions", lambda: {"jscpd": sr.JSCPD_VERSION, "ruff": "test"})
    return tmp_path


def stub_findings(monkeypatch: pytest.MonkeyPatch, *keys: str) -> None:
    monkeypatch.setattr(sr, "collect", lambda root, cfg: {k: finding(k) for k in keys})


def write_baseline(root: Path, *keys: str) -> Path:
    path = root / sr.DEFAULT_BASELINE
    path.parent.mkdir(exist_ok=True)
    path.write_text(sr.render_baseline({k: finding(k) for k in keys}, {"jscpd": "x", "ruff": "y"}), encoding="utf-8")
    return path


def run_mode(root: Path, *, init: bool = False, update: bool = False, allow: bool = False) -> int:
    return sr.run(root, init=init, update=update, allow_additions=allow)


def test_disabled_stage_exits_zero_and_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / ".fleet.toml").write_text('layer = "x"\n', encoding="utf-8")
    assert run_mode(tmp_path) == sr.EXIT_PASS
    assert "not enabled" in capsys.readouterr().out


def test_init_and_update_on_a_disabled_stage_are_errors(tmp_path: Path) -> None:
    (tmp_path / ".fleet.toml").write_text('layer = "x"\n', encoding="utf-8")
    assert run_mode(tmp_path, init=True) == sr.EXIT_CONFIG
    assert run_mode(tmp_path, update=True) == sr.EXIT_CONFIG


def test_bad_config_exits_two(tmp_path: Path) -> None:
    (tmp_path / ".fleet.toml").write_text("[static_ratchet]\nenabled = true\nbogus = 1\n", encoding="utf-8")
    assert run_mode(tmp_path) == sr.EXIT_CONFIG


def test_missing_baseline_fails_instead_of_passing(repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    stub_findings(monkeypatch)  # a clean tree must still fail without a baseline
    assert run_mode(repo) == sr.EXIT_NEW
    assert "--init" in capsys.readouterr().out


def test_new_finding_fails_and_is_named(repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_baseline(repo, "k1")
    stub_findings(monkeypatch, "k1", "k2")
    assert run_mode(repo) == sr.EXIT_NEW
    assert "1 NEW" in capsys.readouterr().out


def test_baselined_findings_pass(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_baseline(repo, "k1", "k2")
    stub_findings(monkeypatch, "k1", "k2")
    assert run_mode(repo) == sr.EXIT_PASS


def test_gone_baselined_finding_passes_with_a_shrink_hint(repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_baseline(repo, "k1", "k2")
    stub_findings(monkeypatch, "k1")
    assert run_mode(repo) == sr.EXIT_PASS
    assert "--update-baseline" in capsys.readouterr().out


def test_update_baseline_shrinks(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = write_baseline(repo, "k1", "k2")
    stub_findings(monkeypatch, "k1")
    assert run_mode(repo, update=True) == sr.EXIT_PASS
    assert list(sr.read_baseline(path)) == ["k1"]


def test_update_baseline_refuses_additions_and_writes_nothing(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = write_baseline(repo, "k1")
    before = path.read_text(encoding="utf-8")
    stub_findings(monkeypatch, "k1", "k2")
    assert run_mode(repo, update=True) == sr.EXIT_NEW
    assert path.read_text(encoding="utf-8") == before


def test_allow_additions_adds(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = write_baseline(repo, "k1")
    stub_findings(monkeypatch, "k1", "k2")
    assert run_mode(repo, update=True, allow=True) == sr.EXIT_PASS
    assert sorted(sr.read_baseline(path)) == ["k1", "k2"]


def test_init_writes_a_baseline_and_never_overwrites(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stub_findings(monkeypatch, "k1")
    assert run_mode(repo, init=True) == sr.EXIT_PASS
    path = repo / sr.DEFAULT_BASELINE
    assert list(sr.read_baseline(path)) == ["k1"]
    stub_findings(monkeypatch, "k1", "k2")
    assert run_mode(repo, init=True) == sr.EXIT_CONFIG
    assert list(sr.read_baseline(path)) == ["k1"]


def test_unreadable_baseline_exits_two(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / sr.DEFAULT_BASELINE).parent.mkdir(exist_ok=True)
    (repo / sr.DEFAULT_BASELINE).write_text("{oops", encoding="utf-8")
    stub_findings(monkeypatch)
    assert run_mode(repo) == sr.EXIT_CONFIG


@pytest.mark.parametrize("mode", [{}, {"update": True}, {"update": True, "allow": True}])
def test_detector_that_cannot_run_is_its_own_state_in_every_mode(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], mode: dict[str, bool],
) -> None:
    path = write_baseline(repo, "k1")
    before = path.read_text(encoding="utf-8")

    def boom(root: Path, cfg: sr.Config) -> dict[str, sr.Finding]:
        raise sr.NotConfirmed("npx not found")

    monkeypatch.setattr(sr, "collect", boom)
    assert run_mode(repo, **mode) == sr.EXIT_NOT_CONFIRMED
    assert "NOT CONFIRMED" in capsys.readouterr().out
    assert path.read_text(encoding="utf-8") == before  # never rewritten on an unknown


def test_main_rejects_allow_additions_without_update(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        sr.main(["--allow-additions"])
    assert exc.value.code == 2


def test_no_npx_is_not_confirmed(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(sr.NotConfirmed):
        sr.run_jscpd(repo, sr.Config(sr.DEFAULT_BASELINE, 10, 100, ()))


# ------------------------------------------- per-check opt-out (duplicates / ruff)

def test_switches_default_on_and_parse_off() -> None:
    on = sr.parse_config("[static_ratchet]\nenabled = true\n")
    assert on is not None and on.duplicates and on.ruff and on.off_checks() == []
    off = sr.parse_config("[static_ratchet]\nenabled = true\nduplicates = false\n")
    assert off is not None and not off.duplicates and off.ruff and off.off_checks() == ["duplicates"]


@pytest.mark.parametrize("body", ['duplicates = "no"\n', "ruff = 0\n", "duplicates = false\nruff = false\n"])
def test_bad_or_empty_switches_fail_loud(body: str) -> None:
    with pytest.raises(sr.ConfigError):
        sr.parse_config("[static_ratchet]\nenabled = true\n" + body)


def no_npx(monkeypatch: pytest.MonkeyPatch) -> None:
    real_which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None if name == "npx" else real_which(name, *a, **k))


def test_no_npx_without_the_opt_out_is_still_not_confirmed(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    write_baseline(repo)
    no_npx(monkeypatch)
    monkeypatch.setattr(sr, "run_ruff", lambda root, cfg: [])
    assert run_mode(repo) == sr.EXIT_NOT_CONFIRMED
    assert "npx not found" in capsys.readouterr().out


def test_no_npx_with_duplicates_off_reports_off_and_runs_ruff(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    (repo / ".fleet.toml").write_text("[static_ratchet]\nenabled = true\nduplicates = false\n", encoding="utf-8")
    write_baseline(repo)
    no_npx(monkeypatch)
    ran: list[str] = []
    monkeypatch.setattr(sr, "run_ruff", lambda root, cfg: ran.append("ruff") or [])
    assert run_mode(repo) == sr.EXIT_PASS
    out = capsys.readouterr().out
    assert ran == ["ruff"]
    assert "duplicates: OFF" in out and "not clean" in out
    assert "duplicates OFF)" in out  # the pass line names what it did not check


def test_an_off_check_keeps_its_baselined_entries(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    (repo / ".fleet.toml").write_text("[static_ratchet]\nenabled = true\nduplicates = false\n", encoding="utf-8")
    path = write_baseline(repo, "dup:abc:a.py|b.py", "unused:F401:a.py:os", "unused:F401:a.py:sys")
    stub_findings(monkeypatch, "unused:F401:a.py:os")
    assert run_mode(repo) == sr.EXIT_PASS
    assert "1 baselined finding(s) are gone" in capsys.readouterr().out  # sys, never the dup
    assert run_mode(repo, update=True) == sr.EXIT_PASS
    assert set(sr.read_baseline(path)) == {"dup:abc:a.py|b.py", "unused:F401:a.py:os"}


def test_ruff_off_skips_ruff_and_keeps_its_entries(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (repo / ".fleet.toml").write_text("[static_ratchet]\nenabled = true\nruff = false\n", encoding="utf-8")
    path = write_baseline(repo, "lint:S113:a.py:requests.get(u)")
    monkeypatch.setattr(sr, "run_jscpd", lambda root, cfg: [])
    monkeypatch.setattr(sr, "run_ruff", lambda root, cfg: pytest.fail("ruff ran while off"))
    assert run_mode(repo, update=True) == sr.EXIT_PASS
    assert set(sr.read_baseline(path)) == {"lint:S113:a.py:requests.get(u)"}


# ------------------------------------------- acceptance criteria, real tools

def py_block(tag: str, size: int = 14) -> str:
    """A clone-sized, lint-clean Python block (a call per line, nothing unused)."""
    return "".join(f"    out.append(compute_{tag}({i}) + other_value({i}, 'label_{i}'))\n" for i in range(size))


def js_block(size: int = 14) -> str:
    return "".join(f"  out.push(items.map((x) => x * {i}).filter(Boolean));\n" for i in range(size))


def py_module(name: str, block: str, extra: str = "") -> str:
    return f"{extra}\n\ndef {name}(out: list[int]) -> list[int]:\n{block}    return out\n"


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    (tmp_path / ".fleet.toml").write_text("[static_ratchet]\nenabled = true\n", encoding="utf-8")
    (tmp_path / "one.py").write_text(py_module("one", py_block("alpha")), encoding="utf-8")
    (tmp_path / "two.py").write_text(py_module("two", py_block("beta")), encoding="utf-8")
    (tmp_path / "one.js").write_text("function one(out, items) {\n" + js_block() + "}\n", encoding="utf-8")
    return tmp_path


def ratchet(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """The real CLI as the gate runs it: a subprocess, real jscpd + ruff."""
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "ratchets" / "static_ratchet.py"), "--root", str(root), *args],
        capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL, check=False, creationflags=NO_WINDOW,
        env={**os.environ, "PYTHONUTF8": "1"},
    )


def test_real_tool_prerequisites_are_present() -> None:
    """Hard failure, not a skip: without these the ratchet proves nothing."""
    assert shutil.which("npx"), "Node/npx is required by the duplication check (see docs/ratchets/code/static-ratchet.md)"
    out = subprocess.run([sys.executable, "-m", "ruff", "--version"], capture_output=True, text=True, check=False, creationflags=NO_WINDOW)
    assert out.returncode == 0, "ruff must be installed in the venv"


def test_clean_tree_inits_an_empty_baseline_and_passes(tree: Path) -> None:
    assert ratchet(tree, "--init").returncode == 0
    assert sr.read_baseline(tree / sr.DEFAULT_BASELINE) == {}
    result = ratchet(tree)
    assert result.returncode == 0, result.stdout
    assert "PASS" in result.stdout


def test_a_new_python_duplicate_fails_and_names_both_files(tree: Path) -> None:
    assert ratchet(tree, "--init").returncode == 0
    (tree / "three.py").write_text(py_module("three", py_block("alpha")), encoding="utf-8")  # clones one.py
    result = ratchet(tree)
    assert result.returncode == sr.EXIT_NEW, result.stdout
    assert "duplicate block" in result.stdout
    assert "one.py" in result.stdout
    assert "three.py" in result.stdout


def test_a_new_javascript_duplicate_fails_and_names_both_files(tree: Path) -> None:
    assert ratchet(tree, "--init").returncode == 0
    (tree / "two.js").write_text("function two(out, items) {\n" + js_block() + "  return out;\n}\n", encoding="utf-8")
    result = ratchet(tree)
    assert result.returncode == sr.EXIT_NEW, result.stdout
    assert "one.js" in result.stdout
    assert "two.js" in result.stdout


def test_a_new_unused_import_fails_by_name(tree: Path) -> None:
    assert ratchet(tree, "--init").returncode == 0
    (tree / "two.py").write_text(py_module("two", py_block("beta"), extra="import json"), encoding="utf-8")
    result = ratchet(tree)
    assert result.returncode == sr.EXIT_NEW, result.stdout
    assert "F401" in result.stdout
    assert "json" in result.stdout


def test_a_new_unused_variable_fails_by_name(tree: Path) -> None:
    assert ratchet(tree, "--init").returncode == 0
    (tree / "four.py").write_text("def f() -> None:\n    leftover = 1\n", encoding="utf-8")
    result = ratchet(tree)
    assert result.returncode == sr.EXIT_NEW, result.stdout
    assert "F841" in result.stdout
    assert "leftover" in result.stdout


def test_baselined_findings_pass_and_removing_one_shrinks_the_baseline(tree: Path) -> None:
    # Debt that exists when the stage is adopted: a clone pair and an unused import.
    (tree / "three.py").write_text(py_module("three", py_block("alpha"), extra="import json"), encoding="utf-8")
    assert ratchet(tree, "--init").returncode == 0
    baseline = sr.read_baseline(tree / sr.DEFAULT_BASELINE)
    assert any(k.startswith("dup:") for k in baseline)
    assert "unused:F401:three.py:json" in baseline

    passed = ratchet(tree)
    assert passed.returncode == 0, passed.stdout  # baselined debt does not fail the gate

    (tree / "three.py").write_text(py_module("three", py_block("gamma")), encoding="utf-8")  # fix both
    shrunk = ratchet(tree)
    assert shrunk.returncode == 0, shrunk.stdout  # a vanished hit is a hint, not a failure
    assert "--update-baseline" in shrunk.stdout

    assert ratchet(tree, "--update-baseline").returncode == 0
    assert sr.read_baseline(tree / sr.DEFAULT_BASELINE) == {}


def test_editing_a_baselined_clone_reads_as_a_new_hit(tree: Path) -> None:
    (tree / "three.py").write_text(py_module("three", py_block("alpha")), encoding="utf-8")
    assert ratchet(tree, "--init").returncode == 0
    lines = (tree / "three.py").read_text(encoding="utf-8").splitlines(keepends=True)
    lines[3] = "    out.append(compute_alpha(1) + other_value(1, 'edited'))\n"  # still a clone of one.py: 13 of 14 lines
    (tree / "three.py").write_text("".join(lines), encoding="utf-8")
    result = ratchet(tree)
    assert result.returncode == sr.EXIT_NEW, result.stdout  # the strict content key


def test_inserting_code_above_a_baselined_clone_does_not_reflag_it(tree: Path) -> None:
    (tree / "three.py").write_text(py_module("three", py_block("alpha")), encoding="utf-8")
    assert ratchet(tree, "--init").returncode == 0
    original = (tree / "three.py").read_text(encoding="utf-8")
    (tree / "three.py").write_text("# a\n# b\n# c\nVALUE = 1\n\n" + original, encoding="utf-8")
    result = ratchet(tree)
    assert result.returncode == 0, result.stdout


def test_update_baseline_will_not_add_but_allow_additions_does(tree: Path) -> None:
    assert ratchet(tree, "--init").returncode == 0
    (tree / "four.py").write_text("def f() -> None:\n    leftover = 1\n", encoding="utf-8")
    refused = ratchet(tree, "--update-baseline")
    assert refused.returncode == sr.EXIT_NEW
    assert sr.read_baseline(tree / sr.DEFAULT_BASELINE) == {}
    assert ratchet(tree, "--update-baseline", "--allow-additions").returncode == 0
    assert "unused:F841:four.py:leftover" in sr.read_baseline(tree / sr.DEFAULT_BASELINE)


def test_exclude_glob_silences_a_path(tree: Path) -> None:
    (tree / ".fleet.toml").write_text('[static_ratchet]\nenabled = true\nexclude = ["gen/**"]\n', encoding="utf-8")
    assert ratchet(tree, "--init").returncode == 0
    (tree / "gen").mkdir()
    (tree / "gen" / "x.py").write_text("import json\n", encoding="utf-8")
    assert ratchet(tree).returncode == 0


def test_a_vendored_duplicate_is_not_reported_but_a_native_one_still_is(tree: Path) -> None:
    (tree / ".fleet.toml").write_text(
        '[static_ratchet]\nenabled = true\n\n[vendored.copy]\nsrc = "scripts/x.py"\ndest = "three.py"\n',
        encoding="utf-8",
    )
    assert ratchet(tree, "--init").returncode == 0
    (tree / "three.py").write_text(py_module("three", py_block("alpha")), encoding="utf-8")  # clones one.py
    result = ratchet(tree)
    assert result.returncode == 0, result.stdout
    (tree / "four.py").write_text(py_module("four", py_block("alpha")), encoding="utf-8")  # same clone, not vendored
    result = ratchet(tree)
    assert result.returncode == sr.EXIT_NEW, result.stdout
    assert "four.py" in result.stdout
    assert "three.py" not in result.stdout


def test_a_vendored_folder_is_left_out_of_duplicates_and_unused_code(tree: Path) -> None:
    (tree / ".fleet.toml").write_text(
        '[static_ratchet]\nenabled = true\n\n[vendored.pkg]\nsrc = "pkg"\ndest = "vendor/pkg/"\n',
        encoding="utf-8",
    )
    assert ratchet(tree, "--init").returncode == 0
    (tree / "vendor" / "pkg").mkdir(parents=True)
    (tree / "vendor" / "pkg" / "dup.py").write_text(py_module("dup", py_block("alpha"), "import json"), encoding="utf-8")
    result = ratchet(tree)
    assert result.returncode == 0, result.stdout


def test_vendored_dests_extend_the_exclusions_of_the_loaded_config(tmp_path: Path) -> None:
    (tmp_path / ".fleet.toml").write_text(
        '[static_ratchet]\nenabled = true\nexclude = ["gen/**"]\n\n'
        '[vendored.a]\ndest = "scripts\\\\a.py"\n[vendored.b]\ndest = "app/vendor/"\n[vendored.c]\nsrc = "no-dest"\n',
        encoding="utf-8",
    )
    cfg = sr.load_config(tmp_path)
    assert cfg is not None
    assert sr.is_excluded("gen/x.py", cfg.exclude)
    assert sr.is_excluded("scripts/a.py", cfg.exclude)
    assert sr.is_excluded("app/vendor/deep/x.js", cfg.exclude)
    assert not sr.is_excluded("scripts/a.pyc", cfg.exclude)
    assert not sr.is_excluded("app/vendor_other/x.js", cfg.exclude)


def test_an_unreadable_fleet_toml_is_a_config_error_never_a_pass(tmp_path: Path) -> None:
    assert run_mode(tmp_path) == sr.EXIT_CONFIG  # no .fleet.toml at all
    (tmp_path / ".fleet.toml").write_text("[vendored\n", encoding="utf-8")
    assert run_mode(tmp_path) == sr.EXIT_CONFIG


# ------------------------------------------------------------ self-adoption

def test_scaffold_adopts_the_stage_and_commits_a_parseable_baseline() -> None:
    cfg = sr.load_config(REPO_ROOT)
    assert cfg is not None, "the scaffold adopts its own stage first (#410)"
    assert (REPO_ROOT / cfg.baseline).is_file()
    sr.read_baseline(REPO_ROOT / cfg.baseline)


def test_gate_runs_the_stage_between_ruff_and_mypy() -> None:
    text = (REPO_ROOT / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    ruff, stage, mypy = (text.index(s) for s in ('Invoke-Stage "ruff"', 'Invoke-Stage "static ratchet"', 'Invoke-Stage "mypy'))
    assert ruff < stage < mypy
    assert "scripts/ratchets/static_ratchet.py" in text


# ------------------------------------------- bug and security rules, real ruff

def test_a_new_request_without_a_timeout_fails_by_name(tree: Path) -> None:
    assert ratchet(tree, "--init").returncode == 0
    (tree / "client.py").write_text(
        "import requests\n\n\ndef fetch(url: str) -> int:\n    return requests.get(url).status_code\n",
        encoding="utf-8",
    )
    result = ratchet(tree)
    assert result.returncode == sr.EXIT_NEW, result.stdout
    assert "[bug/security] client.py" in result.stdout
    assert "S113" in result.stdout


def test_a_baselined_request_without_a_timeout_passes_and_a_second_one_fails(tree: Path) -> None:
    body = "import requests\n\n\ndef fetch(url: str) -> int:\n    return requests.get(url).status_code\n"
    (tree / "client.py").write_text(body, encoding="utf-8")
    assert ratchet(tree, "--init").returncode == 0
    assert "lint:S113:client.py:return requests.get(url).status_code" in sr.read_baseline(tree / sr.DEFAULT_BASELINE)
    assert ratchet(tree).returncode == 0
    (tree / "client.py").write_text(body + "\n\ndef post(url: str) -> None:\n    requests.post(url)\n", encoding="utf-8")
    result = ratchet(tree)
    assert result.returncode == sr.EXIT_NEW, result.stdout
    assert "requests.post(url)" in result.stdout


def test_an_empty_rule_list_runs_only_the_unused_check(tree: Path) -> None:
    (tree / ".fleet.toml").write_text("[static_ratchet]\nenabled = true\nruff_rules = []\n", encoding="utf-8")
    assert ratchet(tree, "--init").returncode == 0
    (tree / "client.py").write_text("import requests\n\nrequests.get('u')\n", encoding="utf-8")
    assert ratchet(tree).returncode == 0


def test_an_unknown_rule_code_is_not_confirmed_never_a_pass(tree: Path) -> None:
    (tree / ".fleet.toml").write_text('[static_ratchet]\nenabled = true\nruff_rules = ["ZZ999"]\n', encoding="utf-8")
    result = ratchet(tree, "--init")
    assert result.returncode == sr.EXIT_NOT_CONFIRMED, result.stdout


def test_every_curated_code_is_known_to_the_installed_ruff(tmp_path: Path) -> None:
    (tmp_path / "ok.py").write_text("x = 1\n", encoding="utf-8")
    cfg = sr.Config(sr.DEFAULT_BASELINE, 10, 100, ())
    assert sr.run_ruff(tmp_path, cfg) == []  # an unknown code makes ruff exit 2 -> NotConfirmed


# ------------------------------------------------ import order (I001), real ruff

def test_a_new_unsorted_import_block_fails_by_name_and_names_the_fix(
        tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI", "true")
    assert ratchet(tree, "--init").returncode == 0
    (tree / "order.py").write_text("import sys\nimport os\n\nprint(os.name, sys.argv)\n", encoding="utf-8")
    result = ratchet(tree)
    assert result.returncode == sr.EXIT_NEW, result.stdout
    assert "[import order] order.py" in result.stdout
    assert "I001" in result.stdout
    assert "--fix" in result.stdout


def test_stdlib_then_third_party_then_local_passes(tree: Path) -> None:
    assert ratchet(tree, "--init").returncode == 0
    (tree / "ordered.py").write_text(
        "import os\nimport sys\n\nimport requests\n\nimport one\n\n"
        "print(os.name, sys.argv, requests.__name__, one.__name__)\n",
        encoding="utf-8",
    )
    assert ratchet(tree).returncode == 0


def test_a_baselined_unsorted_block_passes_and_a_second_one_fails(
        tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CI", "true")  # a CI run edits nothing, so the finding shows
    body = "import sys\nimport os\n\nprint(os.name, sys.argv)\n"
    (tree / "order.py").write_text(body, encoding="utf-8")
    assert ratchet(tree, "--init").returncode == 0
    assert "order:I001:order.py:import sys" in sr.read_baseline(tree / sr.DEFAULT_BASELINE)
    assert ratchet(tree).returncode == 0
    more = "\n\ndef f() -> None:\n    import json\n    import abc\n    print(json, abc)\n"
    (tree / "order.py").write_text(body + more, encoding="utf-8")
    result = ratchet(tree)
    assert result.returncode == sr.EXIT_NEW, result.stdout
    assert "import json" in result.stdout


# ------------------------------------------- jscpd native crash: retry once, record why

NATIVE_CRASH = 0xC0000005  # a Windows access violation, the crash seen in the gate
CLEAN_REPORT = {"duplicates": []}


def fake_runner(monkeypatch: pytest.MonkeyPatch, *outcomes: tuple[int, str, object]) -> tuple[list[list[str]], sr.Runner]:
    """A `_run` stand-in: each call consumes (exit code, stderr, report-or-None)."""
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: "npx")
    calls: list[list[str]] = []
    queue = list(outcomes)

    def runner(cmd: list[str], cwd: Path, what: str) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        code, stderr, report = queue.pop(0)
        if report is not None:
            out = Path(cmd[cmd.index("--output") + 1])
            (out / "jscpd-report.json").write_text(json.dumps(report), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, code, "", stderr)

    return calls, runner


def jscpd_cfg() -> sr.Config:
    return sr.Config(sr.DEFAULT_BASELINE, 10, 100, ())


def test_native_crash_then_good_run_retries_once_and_passes(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    calls, runner = fake_runner(monkeypatch, (NATIVE_CRASH, "boom", None), (0, "", CLEAN_REPORT))
    assert sr.run_jscpd(repo, jscpd_cfg(), runner) == []
    assert len(calls) == 2
    err = capsys.readouterr().err
    assert str(NATIVE_CRASH) in err and "boom" in err  # the breadcrumb names the code and stderr


def test_findings_exit_is_never_retried(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # jscpd's own non-zero exit (1) with no report is a plain unknown, one attempt only.
    calls, runner = fake_runner(monkeypatch, (1, "threshold exceeded", None), (0, "", CLEAN_REPORT))
    with pytest.raises(sr.NotConfirmed, match="exited 1"):
        sr.run_jscpd(repo, jscpd_cfg(), runner)
    assert len(calls) == 1


def test_a_report_with_findings_is_never_retried(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls, runner = fake_runner(monkeypatch, (0, "", CLEAN_REPORT), (0, "", CLEAN_REPORT))
    sr.run_jscpd(repo, jscpd_cfg(), runner)
    assert len(calls) == 1


def test_two_crashes_are_unknown_with_the_recorded_reason(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls, runner = fake_runner(monkeypatch, (NATIVE_CRASH, "first", None), (-11, "second", None))
    with pytest.raises(sr.NotConfirmed) as exc:
        sr.run_jscpd(repo, jscpd_cfg(), runner)
    assert len(calls) == 2
    assert str(NATIVE_CRASH) in str(exc.value) and "-11" in str(exc.value) and "second" in str(exc.value)


def test_a_long_exclude_list_goes_through_a_config_file_not_the_command_line(
    repo: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `npx` runs through cmd.exe on Windows, which refuses a command line over 8,191 characters.
    excludes = tuple(f"vendor/component_{i:04d}/**" for i in range(1000))
    assert len(",".join(excludes)) > 3 * 8191
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: "npx")
    seen: list[tuple[list[str], list[str]]] = []

    def runner(cmd: list[str], cwd: Path, what: str) -> subprocess.CompletedProcess[str]:
        # Read while the run is live: the config goes away with its temporary folder.
        config = json.loads(Path(cmd[cmd.index("--config") + 1]).read_text(encoding="utf-8"))
        seen.append((cmd, config["ignore"]))
        (Path(cmd[cmd.index("--output") + 1]) / "jscpd-report.json").write_text(
            json.dumps(CLEAN_REPORT), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    assert sr.run_jscpd(repo, sr.Config(sr.DEFAULT_BASELINE, 10, 100, excludes), runner) == []
    cmd, ignored = seen[0]
    assert len(subprocess.list2cmdline(cmd)) < 1000
    assert ignored == list(sr.BUILTIN_EXCLUDES + excludes)


@pytest.mark.parametrize("code,crash", [(0, False), (1, False), (2, False), (-6, True), (134, True),
                                        (139, True), (0xC0000005, True), (0xC0000409, True), (3221225477, True)])
def test_native_crash_codes(code: int, crash: bool) -> None:
    assert sr.is_native_crash(code) is crash
