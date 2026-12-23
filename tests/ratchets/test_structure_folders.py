"""Tests for the structure ratchet's folder rules (`scripts/structure_folders.py`).

The counting on path lists, then throwaway git repos: every rule warns and passes until the repo
switches it on, and from then on its baseline absorbs what exists and only shrinks.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from scripts.classify_e2e import classify, load_config
from scripts.ratchets import structure_folders as sf
from scripts.ratchets import structure_ratchet as sr
from tests._git_repo import git, write

ON = "[structure_ratchet]\nenabled = true\n"
ALL_ON = ON + f"switch_on = {sorted(sf.KINDS)}\n"
ASSETS = sf.asset_folders({"tests/fixtures": "any", "docs": "doc"}, ())


def numbered(folder: str, n: int, suffix: str = ".py") -> list[str]:
    return [f"{folder}/m{i}{suffix}" for i in range(n)]


def found(paths: list[str], own: list[str] | None = None, assets: tuple[str, ...] = ASSETS,
          code: tuple[str, ...] = ()) -> dict[str, int]:
    hits = sf.findings(paths, paths if own is None else own, assets, lambda path: path in code)
    return {key: value[0] for key, value in hits.items()}


# ------------------------------------------------------------------ counting

def test_a_branch_folder_holds_seven_loose_files_beside_its_marker_and_entry_files() -> None:
    whole = ["src/__init__.py", "src/__main__.py", "src/README.md", *numbered("src/billing", 3)]
    assert found(whole + numbered("src", 7)) == {}
    assert found(whole + numbered("src", 8)) == {"loose:src": 8}
    assert found(numbered("src", 8)) == {}, "a folder with no subfolder has no loose files"


def test_any_folder_shows_twenty_entries_subfolders_and_the_root_included() -> None:
    assert found(numbered("src", 20)) == {}
    assert found(numbered("src", 21)) == {"entries:src": 21}
    wide = [path for i in range(21) for path in numbered(f"src/d{i}", 3)]
    assert found(wide) == {"entries:src": 21}
    assert found([f"f{i}.md" for i in range(21)]) == {"entries:.": 21}, "the root has no loose rule, only entries"


def test_vendored_files_count_as_entries_and_loose_but_never_in_the_companion_checks() -> None:
    vendored = [*numbered("src", 19), "src/billing_x.py", "src/billing/a.py"]
    assert found(vendored, own=[]) == {"entries:src": 21, "loose:src": 20}
    assert found(vendored) == {"entries:src": 21, "loose:src": 20, "name-claim:src": 1, "thin:src": 1}


@pytest.mark.parametrize("folder", ["data", "assets/icons", "tests/fixtures", "docs/shots"])
def test_an_asset_folder_is_exempt_from_every_rule(folder: str) -> None:
    paths = [*numbered(folder, 30, ".png"), f"{folder}/deep/m1.png"]
    assets = sf.asset_folders({"tests/fixtures": "any"}, ("docs/shots",))
    assert found(paths, assets=assets) == {}
    assert f"entries:{folder}" in found(paths, assets=())


def test_hidden_and_dependency_folders_are_not_shown() -> None:
    paths = [*numbered(".claude/skills", 30), *numbered("web/node_modules/x", 30), "web/a.js"]
    assert found(paths) == {}


@pytest.mark.parametrize(("name", "claimed"), [
    ("board_lane.py", "boards"), ("test_board_lane.py", "boards"), ("boardLane.js", "boards"),
    ("boarding.py", None), ("lane_board.py", None), ("app_board.py", None), ("test.py", None),
])
def test_a_name_claim_is_the_first_word_matching_a_sibling_subfolder(name: str, claimed: str | None) -> None:
    assert sf.claimed_by(name, ["boards", "jobs"]) == claimed


def test_a_two_word_subfolder_claims_a_file_starting_with_both_words() -> None:
    assert sf.claimed_by("live_view_state.py", ["liveview"]) == "liveview"


def test_a_thin_subfolder_counts_everything_below_it() -> None:
    assert found(["src/a/x.py", "src/a/y.py"]) == {"thin:src": 1}
    assert found(["src/a/x.py", "src/a/y.py", "src/a/z.py"]) == {}
    assert found(["src/a/b/x.py", "src/a/b/y.py", "src/a/b/z.py"]) == {}


def test_an_init_only_package_has_code_and_no_other_module_below_it() -> None:
    init = "src/pkg/__init__.py"
    filler = numbered("src/pkg/web", 3, ".css")
    assert found([init, *filler], code=(init,)) == {"init-only:src/pkg": 1}
    assert found([init, *filler]) == {}, "a plain marker holds no code"
    assert found([init, "src/pkg/web/m.py", *filler], code=(init,)) == {}


@pytest.mark.parametrize(("source", "code"), [
    ('"""Doc."""\n', False), ("from .x import y\n__all__ = ['y']\n", False),
    ("def f():\n    return 1\n", True), ("class A:\n    pass\n", True),
])
def test_only_a_function_or_class_is_code(source: str, code: bool) -> None:
    assert sf.defines_code(sr.parse_python(source.encode(), "x")) is code


def test_a_long_warning_list_says_how_many_it_leaves_out() -> None:
    lines = sf.warning_lines({f"loose:d{i}": (i, f"d{i}/ x") for i in range(1, 9)})
    assert len(lines) == sf.WARNED_SHOWN + 1
    assert "d8/" in lines[0] and "and 3 more" in lines[-1]


# ------------------------------------------------------- ratchet on a git repo

@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """8 loose files beside a subfolder, a folder of 21 entries, and an exempt asset folder of 25."""
    git(tmp_path, "init", "-q")
    write(tmp_path, ".fleet.toml", ON)
    tree = [*numbered("src", 8), *numbered("src/billing", 3), *numbered("lib", 21), *numbered("assets", 25, ".svg")]
    for path in tree:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("", encoding="utf-8")
    git(tmp_path, "add", "-A")
    return tmp_path


def run_mode(root: Path, *, init: bool = False, update: bool = False, allow: bool = False) -> int:
    return sr.run(root, init=init, update=update, allow_additions=allow)


def baseline(root: Path) -> dict[str, int]:
    return sr.read_baseline(root / sr.DEFAULT_BASELINE)


def test_the_fixture_tree_warns_exactly_its_two_findings_and_passes(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_mode(repo, init=True) == sr.EXIT_PASS
    assert baseline(repo) == {}, "a warned rule stays out of the baseline"
    capsys.readouterr()
    assert run_mode(repo) == sr.EXIT_PASS
    out = capsys.readouterr().out
    assert [line for line in out.splitlines() if line.startswith("  [warning]")] == [
        "  [warning] [loose files] src/ holds 8 loose files beside its 1 subfolder(s) (limit 7)",
        "  [warning] [folder entries] lib/ shows 21 entries (limit 20)",
    ]
    assert out.count("WARN (warn-first rule, not failing)") == 2


def test_switching_on_absorbs_what_exists_then_only_shrinks(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_mode(repo, init=True)
    write(repo, ".fleet.toml", ALL_ON)
    assert run_mode(repo) == sr.EXIT_RISE
    assert run_mode(repo, update=True, allow=True) == sr.EXIT_PASS
    assert baseline(repo) == {"loose:src": 8, "entries:lib": 21}
    assert run_mode(repo) == sr.EXIT_PASS

    write(repo, "lib/extra.md", "x\n", track=False)
    capsys.readouterr()
    assert run_mode(repo) == sr.EXIT_RISE
    out = capsys.readouterr().out
    assert "[folder entries] lib/ shows 22 entries (limit 20); baseline 21" in out
    assert "docs/repo-standards/repo-layout.md#folder-entries" in out

    for name in ("extra.md", "m0.py", "m1.py"):
        (repo / "lib" / name).unlink()  # deleted and not staged: no longer shown
    assert run_mode(repo) == sr.EXIT_PASS
    assert run_mode(repo, update=True) == sr.EXIT_PASS
    assert baseline(repo) == {"loose:src": 8}


def test_a_vendored_file_counts_toward_the_entries(repo: Path) -> None:
    write(repo, ".fleet.toml", ALL_ON + '[vendored]\nx = { src = "x", dest = "lib/m0.py" }\n')
    assert run_mode(repo, init=True) == sr.EXIT_PASS
    assert baseline(repo)["entries:lib"] == 21


def test_a_declared_asset_folder_is_exempt(repo: Path) -> None:
    write(repo, ".fleet.toml", ALL_ON + 'asset_folders = ["lib/"]\n')
    assert run_mode(repo, init=True) == sr.EXIT_PASS
    assert baseline(repo) == {"loose:src": 8}


@pytest.mark.parametrize("line", ['asset_folders = "lib"', "asset_folders = ['/']", "asset_folders = [1]",
                                  'switch_on = ["size"]'])
def test_malformed_folder_settings_are_config_errors(repo: Path, line: str) -> None:
    write(repo, ".fleet.toml", ON + line + "\n")
    assert run_mode(repo, init=True) == sr.EXIT_CONFIG


# ------------------------------------------------------------- test layout

def test_an_invented_level_a_loose_test_and_a_level_without_domains_are_found() -> None:
    paths = [
        "tests/conftest.py", "tests/test_loose.py", "tests/fixtures/test_sample.py",
        "tests/unit/conftest.py", "tests/unit/test_flat.py", "tests/unit/test_flat_too.py",
        "tests/api/billing/test_ok.py", "tests/e2e/_helper.py",
        "tests/acceptance/a.py", "tests/acceptance/b.py", "tests/acceptance/c.py",
    ]
    hits = {key: n for key, n in found(paths).items() if key.startswith("test-")}
    assert hits == {"test-level:tests/acceptance": 3, "test-domain:tests": 1, "test-domain:tests/unit": 2}


@pytest.mark.parametrize(("name", "is_test"), [
    ("test_a.py", True), ("a_test.py", True), ("a.test.mjs", True), ("a.spec.ts", True), ("A.Tests.ps1", True),
    ("conftest.py", False), ("_git_repo.py", False), ("testing.py", False), ("latest.js", False),
])
def test_a_test_file_is_known_by_its_name(name: str, is_test: bool) -> None:
    assert ("test-domain:tests" in found([f"tests/{name}"])) is is_test


def test_security_tests_split_under_unit_and_api() -> None:
    def hits(paths: list[str]) -> dict[str, int]:
        return {key: n for key, n in found(paths).items() if key.startswith(("security-tests", "thin"))}

    old = ["tests/security/test_a.py", "tests/security/b.py", "tests/security/c.py"]
    assert hits(old) == {"security-tests:tests/security": 3, "security-tests:tests/unit/security": 1,
                         "security-tests:tests/api/security": 1}
    new = ["tests/unit/security/test_a.py", "tests/api/security/README.md", "tests/unit/core/a.py",
           "tests/unit/core/b.py", "tests/unit/core/c.py", "tests/api/core/a.py", "tests/api/core/b.py",
           "tests/api/core/c.py"]
    assert hits(new) == {}
    assert hits(["tests/contract.py", "src/a.py"]) == {}


def test_a_folder_of_only_vendored_files_is_no_level() -> None:
    paths = ["tests/security/_contract.py", "tests/security/b.py", "tests/security/c.py"]
    assert found(paths, own=[]) == {}


def test_the_test_layout_warns_until_switched_on_then_only_shrinks(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(repo, "tests/test_loose.py", "")
    write(repo, "tests/acceptance/test_a.py", "")
    write(repo, "tests/unit/test_flat.py", "")
    assert run_mode(repo, init=True) == sr.EXIT_PASS
    assert baseline(repo) == {}
    capsys.readouterr()
    assert run_mode(repo) == sr.EXIT_PASS
    out = capsys.readouterr().out
    assert "[test level] tests/acceptance/ is not a test level and holds 1 file(s)" in out
    assert "[test domain] tests/unit/ holds 1 test file(s) outside a domain folder" in out

    write(repo, ".fleet.toml", ALL_ON)
    assert run_mode(repo, update=True, allow=True) == sr.EXIT_PASS
    assert baseline(repo)["test-domain:tests"] == 1
    write(repo, "tests/test_new.py", "")
    capsys.readouterr()
    assert run_mode(repo) == sr.EXIT_RISE
    assert "docs/repo-standards/repo-layout.md#test-layout" in capsys.readouterr().out


@pytest.mark.parametrize("doc", ["repo-standards/repo-layout.md", "ratchets/code/structure-ratchet.md"])
def test_the_docs_quote_the_one_level_list(doc: str) -> None:
    text = (Path(__file__).resolve().parents[2] / "docs" / doc).read_text(encoding="utf-8")
    assert ", ".join(f"`{level}`" for level in sf.TEST_LEVELS) in text


def test_the_documented_level_and_domain_table_routes_the_new_paths(tmp_path: Path) -> None:
    """A repo on tests/<level>/<domain>/ (docs/testing/e2e-routing.md's block) keeps the same routing."""
    doc = (Path(__file__).resolve().parents[2] / "docs" / "testing" / "e2e-routing.md").read_text(encoding="utf-8")
    section = doc.split("### Tests at `tests/<level>/<domain>/`", 1)[1]
    block = re.search(r"```toml\n(.*?)```", section, re.S)
    assert block is not None, "the test-layout section lost its TOML block"
    for name in ("board/test_board.py", "smoke/test_smoke.py", "conftest.py"):
        (tmp_path / "tests" / "e2e" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "tests" / "e2e" / name).write_text("", encoding="utf-8")
    fleet_toml = tmp_path / ".fleet.toml"
    fleet_toml.write_text(block.group(1), encoding="utf-8")
    cfg = load_config(fleet_toml)
    assert cfg.source == "declared" and [s.name for s in cfg.surfaces] == ["board"]

    def route(*paths: str) -> tuple[str, str]:
        r = classify(list(paths), cfg)
        return r.tier, r.pytest_target
    assert route("tests/unit/billing/test_total.py", "tests/api/billing/test_post.py")[0] == "skip"
    assert route("tests/e2e/conftest.py") == ("full", "tests/e2e")
    assert route("tests/e2e/board/test_board.py") == ("surface", "tests/e2e/board")
    assert route("tests/e2e/smoke/test_smoke.py") == ("surface", "tests/e2e/smoke/test_smoke.py")
    assert route("app/webapp/static/logo.svg") == ("static", "tests/e2e/smoke/test_smoke.py")


# ------------------------------------------------------- the retired module limit

def test_a_repo_still_configured_for_the_module_limit_passes_and_update_drops_it(repo: Path) -> None:
    write(repo, ".fleet.toml", ON + "max_dir_modules = 5\n")
    target = repo / sr.DEFAULT_BASELINE
    target.parent.mkdir(exist_ok=True)
    target.write_text('{"version": 1, "band": {"files": 0, "functions": 0, "dirs": 3}, '
                      '"entries": [{"key": "dir:lib", "modules": 9}]}', encoding="utf-8")
    assert run_mode(repo) == sr.EXIT_PASS, "21 modules over a recorded 9: the limit no longer exists"
    assert run_mode(repo, update=True) == sr.EXIT_PASS
    text = target.read_text(encoding="utf-8")
    assert "dir" not in text and '"files": 0, "functions": 0}' in text
