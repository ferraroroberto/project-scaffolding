"""Unit tests for the diff-proportionate e2e classifier (project-scaffolding#180).

Two jobs:

1. Prove the *mechanism* — first-match-wins rule ordering, the STATIC/FULL/NONE
   tier maths across a mixed diff, and above all the **fail-safe**: an empty
   diff, an unmatched path, a missing/empty/invalid `[e2e]` table all route to
   the full suite. Uncertainty must never narrow coverage.
2. Act as the **anti-drift guard** for this repo's own declaration — load the
   real `.fleet.toml` `[e2e]` block and assert representative paths land in the
   tier their rule intends, so a later edit that silently under-routes a real
   surface fails here.
"""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest

from scripts import classify_e2e
from scripts.classify_e2e import (
    Category,
    E2EConfig,
    Rule,
    Surface,
    changed_selectors,
    classify,
    load_config,
    load_surfaces,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
REAL_FLEET_TOML = REPO_ROOT / ".fleet.toml"


# --------------------------------------------------------------- fail-safe core

def _cfg(*rules: Rule, **kw: object) -> E2EConfig:
    """A 'declared' config from explicit rules for mechanism tests."""
    return E2EConfig(rules=list(rules), source="declared", **kw)  # type: ignore[arg-type]


def test_missing_table_routes_full() -> None:
    cfg = E2EConfig(rules=[], source="missing")
    r = classify(["app/webapp/static/x.svg"], cfg)
    assert r.tier == "full"
    assert "fail-safe" in r.reasons[0]


def test_empty_table_routes_full() -> None:
    cfg = E2EConfig(rules=[], source="empty")
    assert classify(["src/foo.py"], cfg).tier == "full"


def test_invalid_toml_routes_full() -> None:
    cfg = E2EConfig(rules=[], source="invalid")
    assert classify(["docs/x.md"], cfg).tier == "full"


def test_empty_diff_routes_full() -> None:
    cfg = _cfg(Rule(tier=Category.NONE, prefix="src/"))
    r = classify([], cfg)
    assert r.tier == "full"
    assert "empty-diff" in r.reasons[0]


def test_unmatched_path_is_fail_safe_full() -> None:
    # A path matching no declared rule must escalate to full, not fall to skip.
    cfg = _cfg(Rule(tier=Category.NONE, prefix="src/"))
    r = classify(["totally/unknown/thing.xyz"], cfg)
    assert r.tier == "full"
    assert any("unclassified" in reason for reason in r.reasons)
    # `.ignore` steers search tools only, so it needs no rule; a declared rule still wins.
    assert classify([".ignore"], cfg).tier == "skip"
    assert classify([".ignore"], _cfg(Rule(tier=Category.FULL, path=".ignore"))).tier == "full"


# --------------------------------------------------------------- tier maths

def test_static_only_routes_static() -> None:
    cfg = _cfg(
        Rule(tier=Category.STATIC, prefix="static/", extensions=("svg",)),
        static_pytest_target="tests/e2e/test_smoke.py",
        static_browsers=("chromium",),
    )
    r = classify(["static/a.svg"], cfg)
    assert r.tier == "static"
    assert r.pytest_target == "tests/e2e/test_smoke.py"
    assert r.browsers == ["chromium"]


def test_none_only_routes_skip() -> None:
    cfg = _cfg(Rule(tier=Category.NONE, prefix="src/", extensions=("py",)))
    r = classify(["src/a.py"], cfg)
    assert r.tier == "skip"
    assert r.pytest_target == ""


def test_mixed_static_and_full_takes_full() -> None:
    cfg = _cfg(
        Rule(tier=Category.STATIC, prefix="static/", extensions=("svg",)),
        Rule(tier=Category.FULL, prefix="app/"),
    )
    assert classify(["static/a.svg", "app/x.py"], cfg).tier == "full"


def test_mixed_none_and_static_takes_static() -> None:
    cfg = _cfg(
        Rule(tier=Category.STATIC, prefix="static/", extensions=("svg",)),
        Rule(tier=Category.NONE, prefix="src/"),
    )
    assert classify(["static/a.svg", "src/x.py"], cfg).tier == "static"


def test_first_match_wins() -> None:
    # The more-specific STATIC rule is declared first, so an html under the
    # vendored dir is STATIC even though a later FULL rule also prefix-matches.
    cfg = _cfg(
        Rule(tier=Category.STATIC, prefix="app/static/_vendored/", extensions=("html",)),
        Rule(tier=Category.FULL, prefix="app/static/"),
    )
    assert classify(["app/static/_vendored/shell/nav.html"], cfg).tier == "static"
    # ...but a .css under the same vendored dir misses the html-only STATIC rule
    # and falls through to the FULL prefix rule.
    assert classify(["app/static/_vendored/shell/nav.css"], cfg).tier == "full"


def test_bare_rule_matches_nothing() -> None:
    # A rule with neither prefix/path/extensions must not match everything.
    cfg = _cfg(Rule(tier=Category.NONE))
    # 'src/a.py' matches no real rule -> fail-safe full, not skip.
    assert classify(["src/a.py"], cfg).tier == "full"


def test_backslash_paths_normalized() -> None:
    cfg = _cfg(Rule(tier=Category.NONE, prefix="src/", extensions=("py",)))
    assert classify(["src\\a.py"], cfg).tier == "skip"


# ------------------------------------------------ anti-drift guard (real .fleet.toml)

def test_real_fleet_toml_declares_usable_e2e_table() -> None:
    cfg = load_config(REAL_FLEET_TOML)
    assert cfg.source == "declared", (
        "this repo's .fleet.toml must declare a usable [e2e] table"
    )
    assert cfg.rules, "at least one [[e2e.rule]] must be declared"


def test_real_rules_route_representative_paths() -> None:
    """Representative paths land in the tier their rule intends.

    Fails loudly if a future edit to the .fleet.toml [e2e] block silently
    under-routes a real e2e surface (the anti-drift requirement in #180).
    """
    cfg = load_config(REAL_FLEET_TOML)

    def tier(*paths: str) -> str:
        return classify(list(paths), cfg).tier

    # Real browser surface -> full. A vendored component's .css/.js is a
    # full-tier path its declared surface narrows (#258) -- never skip/static.
    assert tier("app/webapp/static/_vendored/surfaces/card/card.css") == "surface"
    assert tier("app/webapp/static/_vendored/shell/nav/nav-tabs.js") == "surface"
    assert tier("app/app.py") == "full"
    assert tier("app/views/welcome.py") == "full"
    assert tier("app/styles/light.css") == "full"
    assert tier("app/tray/single_instance.py") == "full"
    # An edited test module no surface owns runs only itself (#289); a shared helper runs all.
    assert tier("tests/e2e/test_smoke.py") == "surface"
    assert tier("tests/e2e/conftest.py") == "full"
    assert tier("tests/_streamlit_lifecycle.py") == "full"
    assert tier("tests/_port_probe.py") == "full"
    assert tier("tests/conftest.py") == "full"
    assert tier("tests/host/_synthetic_host.py") == "full"
    assert tier("tests/_git_repo.py") == "full"
    # The suite's boot and tray helpers import the no-window flag.
    assert tier("src/no_window.py") == "full"
    # ...and the port probe answers from the listener scan.
    assert tier("src/ports_scan.py") == "full"
    # The tray lifecycle e2e drives tray.bat, which starts the helper through this.
    assert tier("src/ps_script.py") == "full"
    # ...and runs the vendored helper when no shared copy is installed.
    assert tier("scripts/tray_lifecycle.ps1") == "full"
    # Only the unit ratchet tests import it, so no browser test can break on it.
    assert tier("tests/_ratchet_not_confirmed.py") == "skip"
    # A vendored README is prose, even beside a surface's own files.
    assert tier("app/webapp/static/_vendored/README.md") == "skip"
    assert tier("app/webapp/static/_vendored/shell/nav/README.md") == "skip"

    # Inert static assets -> static.
    assert tier("app/webapp/static/icons/foo.svg") == "static"
    assert tier("app/webapp/static/_vendored/shell/nav/nav-tabs.html") == "static"

    # Backend / tooling / docs -> skip.
    assert tier("src/pipeline/example.py") == "skip"
    assert tier("tests/unit/core/test_config.py") == "skip"
    assert tier("docs/testing/e2e-routing.md") == "skip"
    assert tier("README.md") == "skip"
    assert tier("scripts/classify_e2e.py") == "skip"
    assert tier(".fleet.toml", "pyproject.toml") == "skip"
    # The static-ratchet baseline is data for a gate script, not a browser surface (#410).
    assert tier(".ratchets/static.json") == "skip"
    assert tier(".ratchets/comment.json") == "skip"
    assert tier(".ratchets/docs.json") == "skip"
    assert tier(".ratchets/structure.json") == "skip"
    assert tier(".ratchets/instruction.json") == "skip"
    assert tier(".ratchets/doc-refs.json") == "skip"
    assert tier(".ratchets/dead-code.json") == "skip"
    assert tier(".ratchets/conventions.json") == "skip"
    assert tier(".ratchets/usage-track.json") == "skip"
    # A fixture adopter's dotfile has no extension to match, so its folder is declared inert.
    assert tier("tests/fixtures/verify_skill/repo/.fleet.toml") == "skip"
    assert tier("scripts/tools/verify_skill_templates.py") == "skip"

    # Mixed real diff (static asset + backend) -> static; add a page -> full.
    assert tier("app/webapp/static/icons/foo.svg", "src/x.py") == "static"
    assert tier("app/webapp/static/icons/foo.svg", "app/app.py") == "full"


# ------------------------------------------------ surface tier (#258)

def _surf(name: str, targets: tuple[str, ...], *, prefixes: tuple[str, ...] = (),
          paths: tuple[str, ...] = ()) -> Surface:
    return Surface(name=name, pytest_targets=targets, prefixes=prefixes, paths=paths)


_SURFACE_RULES = (
    Rule(tier=Category.STATIC, prefix="app/static/", extensions=("svg",)),
    Rule(tier=Category.FULL, prefix="app/"),
    Rule(tier=Category.FULL, prefix="tests/e2e/"),
    Rule(tier=Category.NONE, prefix="docs/"),
    Rule(tier=Category.NONE, path=".fleet.toml"),
    Rule(tier=Category.NONE, prefix="scripts/"),
)


def _surface_cfg(*surfaces: Surface, note: str = "") -> E2EConfig:
    return _cfg(
        *_SURFACE_RULES,
        static_pytest_target="tests/e2e/test_smoke.py",
        surfaces=list(surfaces),
        surfaces_note=note,
    )


_BOARD = _surf("board", ("tests/e2e/test_board.py",),
               prefixes=("app/board/", "app/static/board/"), paths=("tests/e2e/test_board.py",))
_JOBS = _surf("jobs", ("tests/e2e/test_jobs.py", "tests/e2e/test_jobs_agenda.py"),
              prefixes=("app/jobs/",))


def test_single_surface_diff_routes_surface() -> None:
    r = classify(["app/board/board.js", "tests/e2e/test_board.py", "docs/x.md"],
                 _surface_cfg(_BOARD, _JOBS))
    assert r.tier == "surface"
    assert r.surface == "board"
    assert r.pytest_target == "tests/e2e/test_board.py"
    assert r.browsers == []  # suite-default browsers, exactly like full


def test_surface_target_list_is_space_separated() -> None:
    r = classify(["app/jobs/jobs.css"], _surface_cfg(_BOARD, _JOBS))
    assert r.tier == "surface"
    assert r.pytest_target == "tests/e2e/test_jobs.py tests/e2e/test_jobs_agenda.py"


def test_static_path_riding_a_surface_adds_the_smoke_target() -> None:
    r = classify(["app/board/board.js", "app/static/board/icon.svg"], _surface_cfg(_BOARD))
    assert r.tier == "surface"
    assert r.pytest_target == "tests/e2e/test_board.py tests/e2e/test_smoke.py"


def test_static_path_outside_the_surface_keeps_whole_full() -> None:
    # "Inert" markup can be the page another harness drives, so a static path
    # the winning surface does not own must not ride along on a smoke run.
    r = classify(["app/board/board.js", "app/static/icon.svg"], _surface_cfg(_BOARD))
    assert r.tier == "full"
    assert r.pytest_target == "tests/e2e"


def test_no_surfaces_declared_keeps_whole_full() -> None:
    r = classify(["app/board/board.js"], _surface_cfg())
    assert r.tier == "full"
    assert r.pytest_target == "tests/e2e"


def test_unclassified_path_keeps_whole_full_even_inside_a_surface() -> None:
    # `legacy/` matches no rule, yet a surface claims it: unclassified must win.
    legacy = _surf("legacy", ("tests/e2e/test_board.py",), prefixes=("legacy/",))
    r = classify(["legacy/thing.xyz"], _surface_cfg(legacy))
    assert r.tier == "full"
    assert r.pytest_target == "tests/e2e"


def test_full_path_outside_every_surface_keeps_whole_full() -> None:
    r = classify(["app/board/board.js", "app/shared/styles.css"], _surface_cfg(_BOARD))
    assert r.tier == "full"
    assert r.pytest_target == "tests/e2e"


def test_multi_surface_diff_keeps_whole_full() -> None:
    r = classify(["app/board/board.js", "app/jobs/jobs.css"], _surface_cfg(_BOARD, _JOBS))
    assert r.tier == "full"
    assert r.pytest_target == "tests/e2e"


def test_path_in_two_surfaces_keeps_whole_full() -> None:
    overlap = _surf("board-too", ("tests/e2e/test_other.py",), prefixes=("app/board/",))
    r = classify(["app/board/board.js"], _surface_cfg(_BOARD, overlap))
    assert r.tier == "full"
    assert r.pytest_target == "tests/e2e"


def test_diff_editing_the_routing_sources_keeps_whole_full() -> None:
    for source in (".fleet.toml", "scripts/classify_e2e.py"):
        r = classify(["app/board/board.js", source], _surface_cfg(_BOARD))
        assert r.tier == "full", source
        assert r.pytest_target == "tests/e2e", source


def test_dotdot_path_keeps_whole_full() -> None:
    r = classify(["app/board/../shared/styles.css"], _surface_cfg(_BOARD))
    assert r.tier == "full"


def test_empty_diff_keeps_whole_full_with_surfaces() -> None:
    r = classify([], _surface_cfg(_BOARD))
    assert r.tier == "full"
    assert r.pytest_target == "tests/e2e"


def test_missing_table_keeps_whole_full_with_surfaces() -> None:
    cfg = E2EConfig(rules=[], source="missing", surfaces=[_BOARD])
    assert classify(["app/board/board.js"], cfg).tier == "full"


def test_none_only_diff_still_skips_with_surfaces() -> None:
    assert classify(["docs/x.md"], _surface_cfg(_BOARD)).tier == "skip"


def test_disabled_surfaces_note_is_surfaced_in_full_reasons() -> None:
    r = classify(["app/board/board.js"], _surface_cfg(note="surfaces disabled: because"))
    assert r.tier == "full"
    assert "surfaces disabled: because" in r.reasons


def _write_targets(root: Path, *names: str) -> None:
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("", encoding="utf-8")


def test_load_surfaces_absent_is_no_surfaces_and_no_note(tmp_path: Path) -> None:
    assert load_surfaces(None, tmp_path) == ([], "")


def test_load_surfaces_rejects_targets_outside_the_suite(tmp_path: Path) -> None:
    _write_targets(tmp_path, "tests/e2e/test_board.py", "tests/test_unit.py", "outside/t.py")
    outside = str((tmp_path / "outside" / "t.py").resolve())
    for target in ("../outside/t.py", "tests/e2e/../../outside/t.py", outside, "tests", "tests/test_unit.py"):
        surfaces, note = load_surfaces(
            [{"name": "board", "prefixes": ["app/board/"], "pytest_targets": ["tests/e2e/test_board.py", target]}],
            tmp_path,
        )
        assert surfaces == [], target
        assert "surfaces disabled" in note, target


def test_load_surfaces_parses_a_valid_entry(tmp_path: Path) -> None:
    _write_targets(tmp_path, "tests/e2e/test_board.py")
    surfaces, note = load_surfaces(
        [{"name": "board", "prefixes": ["app/board/"], "pytest_targets": ["tests/e2e/test_board.py"]}],
        tmp_path,
    )
    assert note == ""
    assert [s.name for s in surfaces] == ["board"]


def test_load_surfaces_missing_target_disables_every_surface(tmp_path: Path) -> None:
    _write_targets(tmp_path, "tests/e2e/test_board.py")
    surfaces, note = load_surfaces(
        [
            {"name": "board", "prefixes": ["app/board/"], "pytest_targets": ["tests/e2e/test_board.py"]},
            {"name": "jobs", "prefixes": ["app/jobs/"], "pytest_targets": ["tests/e2e/test_gone.py"]},
        ],
        tmp_path,
    )
    assert surfaces == []
    assert "does not exist" in note


def test_load_surfaces_malformed_entries_disable_every_surface(tmp_path: Path) -> None:
    _write_targets(tmp_path, "tests/e2e/t.py")
    good = {"name": "ok", "prefixes": ["app/ok/"], "pytest_targets": ["tests/e2e/t.py"]}
    malformed = [
        "not a table",
        {"prefixes": ["app/x/"], "pytest_targets": ["tests/e2e/t.py"]},                 # no name
        {"name": "x", "prefixes": ["app/x/"]},                                 # no targets
        {"name": "x", "prefixes": ["app/x/"], "pytest_targets": []},           # empty targets
        {"name": "x", "prefixes": ["app/x/"], "pytest_targets": "tests/e2e/t.py"},       # not a list
        {"name": "x", "pytest_targets": ["tests/e2e/t.py"]},                             # no matcher
        {"name": "x", "prefixes": [""], "pytest_targets": ["tests/e2e/t.py"]},           # empty prefix
        {"name": "x", "prefixes": ["app/x/"], "pytest_targets": ["a b.py"]},   # whitespace
        {"name": "ok", "prefixes": ["app/y/"], "pytest_targets": ["tests/e2e/t.py"]},    # duplicate name
        {"name": " ", "prefixes": ["app/x/"], "pytest_targets": ["tests/e2e/t.py"]},     # blank name
        {"name": "x\nE2E_TIER=skip", "prefixes": ["app/x/"], "pytest_targets": ["tests/e2e/t.py"]},  # forged line
        {"name": "x", "prefixes": "app/x/", "paths": ["a"], "pytest_targets": ["tests/e2e/t.py"]},  # str prefixes
        {"name": "x", "prefixes": ["app/x/"], "paths": "a", "pytest_targets": ["tests/e2e/t.py"]},  # str paths
        {"name": "x", "prefixes": ["app/board"], "pytest_targets": ["tests/e2e/t.py"]},  # no dir boundary
    ]
    for bad in malformed:
        surfaces, note = load_surfaces([good, bad], tmp_path)
        assert surfaces == [], bad
        assert "surfaces disabled" in note, bad
    assert load_surfaces({"name": "x"}, tmp_path)[0] == []  # not a list at all


def test_load_config_reads_surfaces_relative_to_the_toml(tmp_path: Path) -> None:
    _write_targets(tmp_path, "tests/e2e/test_board.py")
    toml = tmp_path / ".fleet.toml"
    toml.write_text(
        '[e2e]\n'
        '[[e2e.rule]]\ntier = "full"\nprefix = "app/"\n'
        '[[e2e.surface]]\nname = "board"\nprefixes = ["app/board/"]\n'
        'pytest_targets = ["tests/e2e/test_board.py"]\n',
        encoding="utf-8",
    )
    cfg = load_config(toml)
    assert [s.name for s in cfg.surfaces] == ["board"]
    assert classify(["app/board/x.js"], cfg).tier == "surface"


# The row-menu harness's placement case loads row-menu.js and the real pill by
# URL, so both surfaces that own those files run it (#393). The shot capture
# holds the pill-at-rest screenshots, so a nav edit recaptures them.
_NAV_TARGETS = (
    "tests/e2e/test_nav_offset.py tests/e2e/test_shot_capture.py tests/e2e/test_vendored_base.py "
    "tests/e2e/test_vendored_nav.py tests/e2e/test_vendored_row_menu.py")
_COMPONENTS_TARGETS = (
    "tests/e2e/components/test_page_foot.py tests/e2e/test_vendored_base.py "
    "tests/e2e/test_vendored_components.py "
    "tests/e2e/test_vendored_home_head.py tests/e2e/test_vendored_nav.py "
    "tests/e2e/test_vendored_rec_wave.py tests/e2e/test_vendored_row_menu.py")


_GEOMETRY_TARGETS = (
    "tests/e2e/test_geometry_helper.py tests/e2e/components/test_page_foot.py "
    "tests/e2e/test_harness_helpers.py tests/e2e/test_vendored_components.py "
    "tests/e2e/test_vendored_home_head.py tests/e2e/test_vendored_nav.py "
    "tests/e2e/test_vendored_row_menu.py")


def test_real_surfaces_route_representative_paths() -> None:
    """This repo's declared surfaces narrow what they own and nothing shared (#258)."""
    cfg = load_config(REAL_FLEET_TOML)
    assert cfg.surfaces_note == "", cfg.surfaces_note
    assert {s.name for s in cfg.surfaces} == {"nav", "components", "geometry", "layout-lint", "usage-log", "sign-in",
                                             "security-settings", "poll", "shot-baseline"}

    def route(*paths: str) -> tuple[str, str]:
        r = classify(list(paths), cfg)
        return r.tier, r.pytest_target

    assert route("app/webapp/static/_vendored/shell/nav/nav-tabs.css") == (
        "surface", _NAV_TARGETS)
    # The slide checks are the nav harness's own helper.
    assert route("tests/e2e/_nav_slide_checks.py") == ("surface", _NAV_TARGETS)
    assert route("app/webapp/static/_vendored/surfaces/card/card.css") == (
        "surface",
        _COMPONENTS_TARGETS)
    # base.css sits under the nav too (the nav harness mounts on the gallery).
    assert route("app/webapp/static/_vendored/shell/base/base.css") == (
        "surface",
        _COMPONENTS_TARGETS)
    # Every component on the page reads the tokens.
    assert route("app/webapp/static/_vendored/shell/tokens/tokens.css") == ("surface", _COMPONENTS_TARGETS)
    # A new gallery component owns a prefix and its own harness.
    assert route("app/webapp/static/_vendored/surfaces/code-listing/code-listing.css") == (
        "surface", _COMPONENTS_TARGETS)
    assert route("app/webapp/static/_vendored/surfaces/settings-group/settings-group.css") == ("surface", _COMPONENTS_TARGETS)
    assert route("app/webapp/static/_vendored/controls/chip/chip.css") == ("surface", _COMPONENTS_TARGETS)
    assert route("app/webapp/static/_vendored/controls/reference-link/reference-link.css") == ("surface", _COMPONENTS_TARGETS)
    assert route("app/webapp/static/_vendored/controls/row-control/row-control.css") == ("surface", _COMPONENTS_TARGETS)
    assert route("tests/e2e/components/_action_row_parts_checks.py") == ("surface", _COMPONENTS_TARGETS)
    assert route("app/webapp/static/_vendored/controls/note-field/note-field.js") == ("surface", _COMPONENTS_TARGETS)
    # The Set password sheet runs its own harness, not the whole gallery.
    assert route("app/webapp/static/_vendored/access/security-settings/x.js")[1] == "tests/e2e/components/test_security_settings.py"
    assert route("app/webapp/static/_vendored/controls/option-list/option-list.css") == ("surface", _COMPONENTS_TARGETS)
    assert route("app/webapp/static/_vendored/surfaces/detail-pane/detail-pane.js") == ("surface", _COMPONENTS_TARGETS)
    # A row-menu-only diff reaches the placement harness (#393).
    assert route("app/webapp/static/_vendored/controls/row-menu/row-menu.js") == (
        "surface", _COMPONENTS_TARGETS)
    assert route("app/webapp/static/_vendored/controls/action-row/action-row.css") == (
        "surface",
        _COMPONENTS_TARGETS)
    # The text-size boot snippet is behaviour, not an inert fragment (#276).
    assert route("app/webapp/static/_vendored/shell/text-size/text-size-boot.html") == (
        "surface",
        _COMPONENTS_TARGETS)
    # The nav harness imports the helper too (#348), so it runs on a helper edit.
    assert route("tests/e2e/_geometry.py") == ("surface", _GEOMETRY_TARGETS)
    # The layout lint: the helper, its proof and its fixture page run only that proof.
    assert route("tests/e2e/_layout_lint.py") == ("surface", "tests/e2e/test_harness_helpers.py")
    assert route("tests/e2e/fixtures/layout/sheet.html") == ("surface", "tests/e2e/test_harness_helpers.py")
    # The usage log (#349): the client, its router under src/ (a full rule ahead
    # of src/ -> none) and its harness all run only that harness.
    assert route("app/webapp/static/_vendored/data/usage-log/usage-log.js") == (
        "surface", "tests/e2e/test_vendored_usage_log.py")
    # The sign-in sheet: its files and its harness run only that harness.
    assert route("app/webapp/static/_vendored/access/sign-in/sign-in.js",
                 "app/webapp/static/_vendored/access/sign-in/sign-in.css") == (
        "surface", "tests/e2e/test_vendored_sign_in.py")
    assert route("tests/e2e/test_vendored_sign_in.py") == ("surface", "tests/e2e/test_vendored_sign_in.py")
    assert route("src/usage_log.py") ==("surface", "tests/e2e/test_vendored_usage_log.py")
    assert route("src/usage_log.py", "tests/api/routers/test_usage_log.py") == (
        "surface", "tests/e2e/test_vendored_usage_log.py")

    # The HTTP/2 launch module is a server process proven by its own unit file, so a
    # rule ahead of the app/webapp/ prefix keeps it out of the browser suite.
    assert route("app/webapp/serve.py", "tests/api/serving/test_serve.py", "tests/fixtures/serve_app.py")[0] == "skip"
    assert route("app/webapp/server.py")[0] == "full"

    # The screenshot baseline: the comparison (a full rule ahead of scripts/ ->
    # none), its proof and a re-baselined PNG all run only that proof.
    assert route("scripts/shot_baseline.py") == ("surface", "tests/e2e/test_shot_capture.py")
    assert route("tests/e2e/shots/gallery-phone-light.png") == ("surface", "tests/e2e/test_shot_capture.py")
    # conftest imports the capture helper's launch args, so it is shared.
    assert route("tests/e2e/_shot.py") == ("full", "tests/e2e")

    # Shared infrastructure belongs to no surface -> whole suite.
    assert route("tests/e2e/conftest.py") == ("full", "tests/e2e")
    # conftest imports the capture hook's collection filter (#408), so it is shared.
    assert route("tests/e2e/_surface.py") == ("full", "tests/e2e")
    assert route("tests/e2e/_color_assertions.py") == ("full", "tests/e2e")
    # The nav-graft helper is imported by three harnesses across two surfaces (#394).
    assert route("tests/e2e/_nav_graft.py") == ("full", "tests/e2e")
    assert route("app/webapp/static/_vendored/demo/demo.html") == ("full", "tests/e2e")
    assert route("app/webapp/static/_vendored/shell/icons/icons-sprite.html") == ("full", "tests/e2e")
    # A shared static path riding along with a surface change keeps the whole suite.
    assert route("app/webapp/static/_vendored/shell/nav/nav-tabs.css",
                 "app/webapp/static/_vendored/shell/icons/icons-sprite.html") == ("full", "tests/e2e")
    assert route("app/webapp/static/_vendored/shell/icons/icons.js") == ("full", "tests/e2e")
    assert route("app/app.py") == ("full", "tests/e2e")
    # Two surfaces in one diff -> whole suite.
    assert route("app/webapp/static/_vendored/shell/nav/nav-tabs.css",
                 "app/webapp/static/_vendored/surfaces/card/card.css") == ("full", "tests/e2e")


def test_the_poll_surface_runs_only_the_poll_harness() -> None:
    """The poll helper and its request-budget probe are proven by one harness."""
    cfg = load_config(REAL_FLEET_TOML)
    result = classify(["app/webapp/static/_vendored/data/poll/poll.js", "tests/e2e/budget/_request_budget.py"], cfg)
    assert (result.tier, result.pytest_target) == ("surface", "tests/e2e/budget/test_vendored_poll.py")
    # The WebKit stage reruns that same test, so editing the stage routes to it.
    stage = classify(["scripts/tools/webkit_budget_check.py"], cfg)
    assert (stage.tier, stage.pytest_target) == ("surface", "tests/e2e/budget/test_vendored_poll.py")


def test_real_surface_helpers_are_only_imported_by_their_own_targets() -> None:
    """A surface-owned `tests/e2e/_*.py` helper must not be imported outside it.

    Otherwise editing the helper would narrow to a surface that does not run
    every test the edit can break.
    """
    cfg = load_config(REAL_FLEET_TOML)
    suite = REPO_ROOT / "tests" / "e2e"

    def imported_names(source: Path) -> set[str]:
        names: set[str] = set()
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names.update(part for alias in node.names for part in alias.name.split("."))
            elif isinstance(node, ast.ImportFrom):
                names.update((node.module or "").split("."))
                names.update(alias.name for alias in node.names)
        return names

    all_py = list(suite.rglob("*.py"))

    def importing_tests(helper: Path) -> set[str]:
        """The modules that import *helper*, with a helper importer replaced by its own."""
        found: set[str] = set()
        seen = {helper}
        pending = [helper]
        while pending:
            current = pending.pop()
            for f in all_py:
                if f in seen or current.stem not in imported_names(f):
                    continue
                seen.add(f)
                if f.name.startswith("_") and f.name != "conftest.py":
                    pending.append(f)
                else:
                    found.add(f"tests/e2e/{f.relative_to(suite).as_posix()}")
        return found

    for surface in cfg.surfaces:
        owned = {
            f for f in all_py
            if surface.matches(f"tests/e2e/{f.relative_to(suite).as_posix()}")
            and f.name.startswith("_")
        }
        for helper in owned:
            importers = importing_tests(helper)
            assert importers <= set(surface.pytest_targets), (surface.name, helper.name, importers)


def test_real_surface_harnesses_run_on_every_surface_they_load_files_from() -> None:
    """A browser harness that loads a surface's vendored files by URL is in its targets.

    The helper-import guard above only sees Python imports; a harness reaches
    `_vendored/<dir>/` through `/_vendored/<dir>/...` URLs or a `"_vendored" /
    "<dir>"` path, so a harness added after a surface was declared would drop
    out of that surface's narrowed run without it (#393).
    """
    cfg = load_config(REAL_FLEET_TOML)
    suite = REPO_ROOT / "tests" / "e2e"
    ref = re.compile(r"""_vendored/(\w+/[\w-]+)/|["']_vendored["']\s*/\s*["'](\w+)["']\s*/\s*["']([\w-]+)["']""")
    for harness in sorted(suite.glob("test_*.py")):
        rel = f"tests/e2e/{harness.name}"
        dirs = {url or f"{grp}/{name}" for url, grp, name in ref.findall(harness.read_text(encoding="utf-8"))}
        for surface in cfg.surfaces:
            owned = {d for d in dirs if surface.matches(f"app/webapp/static/_vendored/{d}/x")}
            if owned:
                assert rel in surface.pytest_targets, (surface.name, rel, sorted(owned))


# ------------------------------------------ shared stylesheets (#289)

_SHEET = "app/shared/styles.css"
_BASE_CSS = """/* tokens */
:root {
  --accent: #0969da;
}

#tabBoard .board-card {
  padding: 8px;
}

.jobs-row, .jobs-row:hover {
  color: red;
}

@media (pointer: coarse) {
  .board-card { padding: 12px; }
}
"""


def _edit(old: str, new: str) -> str:
    assert _BASE_CSS.count(old) == 1, old
    return _BASE_CSS.replace(old, new)


def test_changed_selectors_names_the_rule_a_declaration_edit_touches() -> None:
    new = _edit("padding: 8px;", "padding: 10px;")
    assert changed_selectors(_BASE_CSS, new) == {"#tabBoard .board-card"}


def test_changed_selectors_splits_a_selector_list() -> None:
    new = _edit("color: red;", "color: blue;")
    assert changed_selectors(_BASE_CSS, new) == {".jobs-row", ".jobs-row:hover"}


def test_changed_selectors_names_an_added_and_a_removed_rule() -> None:
    added = _BASE_CSS + "\n.board-chip {\n  gap: 4px;\n}\n"
    assert changed_selectors(_BASE_CSS, added) == {".board-chip"}
    assert changed_selectors(added, _BASE_CSS) == {".board-chip"}


def test_changed_selectors_ignores_comment_and_blank_lines() -> None:
    new = _edit("/* tokens */", "/* design tokens */\n")
    assert changed_selectors(_BASE_CSS, new) == set()


def test_changed_selectors_brace_inside_a_string_is_not_a_block() -> None:
    new = _edit("padding: 8px;", 'padding: 8px;\n  content: "{";')
    assert changed_selectors(_BASE_CSS, new) == {"#tabBoard .board-card"}


def test_changed_selectors_fail_safe_cases_are_none() -> None:
    cases = {
        "a token in :root": _edit("--accent: #0969da;", "--accent: #0550ae;"),
        "a custom property in a rule": _edit("padding: 8px;", "--pad: 8px;"),
        "a rule inside @media": _edit("padding: 12px;", "padding: 14px;"),
        "an @media prelude": _edit("(pointer: coarse)", "(pointer: fine)"),
        "an @import": "@import url(x.css);\n" + _BASE_CSS,
        "an @font-face": _BASE_CSS + "@font-face {\n  font-family: X;\n}\n",
        "a nested rule": _edit("padding: 8px;", "padding: 8px;\n  & .x { gap: 0; }"),
        "an unbalanced sheet": _BASE_CSS + ".board-x {\n",
    }
    for why, new in cases.items():
        assert changed_selectors(_BASE_CSS, new) is None, why
    assert changed_selectors(None, _BASE_CSS) is None
    assert changed_selectors(_BASE_CSS, None) is None


_SHEET_BOARD = Surface(name="board", pytest_targets=("tests/e2e/test_board.py",),
                       prefixes=("app/board/",), selectors=("#tabBoard", ".board-"))
_SHEET_JOBS = Surface(name="jobs", pytest_targets=("tests/e2e/test_jobs.py",),
                      prefixes=("app/jobs/",), selectors=(".jobs-",))


def _sheet_cfg(*surfaces: Surface, root: Path | None = None) -> E2EConfig:
    kw: dict = {"repo_root": root} if root else {}
    return _cfg(*_SURFACE_RULES, static_pytest_target="tests/e2e/test_smoke.py",
                surfaces=list(surfaces), shared_stylesheets=(_SHEET,), **kw)


def test_sheet_rules_owned_by_one_surface_narrow_to_it() -> None:
    r = classify([_SHEET], _sheet_cfg(_SHEET_BOARD, _SHEET_JOBS),
                 {_SHEET: {"#tabBoard .board-card", ".board-chip"}})
    assert (r.tier, r.surface, r.pytest_target) == ("surface", "board", "tests/e2e/test_board.py")
    r = classify([_SHEET, "app/board/board.js"], _sheet_cfg(_SHEET_BOARD, _SHEET_JOBS),
                 {_SHEET: {".board-chip"}})
    assert (r.tier, r.surface) == ("surface", "board")


def test_sheet_fail_safes_keep_the_whole_suite() -> None:
    cfg = _sheet_cfg(_SHEET_BOARD, _SHEET_JOBS)
    cases = {
        "no diff text for the sheet": ([_SHEET], {}),
        "an unsafe change": ([_SHEET], {_SHEET: None}),
        "only comments changed": ([_SHEET], {_SHEET: set()}),
        "an unmapped selector": ([_SHEET], {_SHEET: {".board-card", "body"}}),
        "rules of two surfaces": ([_SHEET], {_SHEET: {".board-card", ".jobs-row"}}),
        "the sheet's surface differs": ([_SHEET, "app/jobs/j.js"], {_SHEET: {".board-card"}}),
    }
    for why, (paths, sheets) in cases.items():
        r = classify(paths, cfg, sheets)
        assert (r.tier, r.pytest_target) == ("full", "tests/e2e"), why
    both = Surface(name="also", pytest_targets=("tests/e2e/test_other.py",),
                   prefixes=("app/other/",), selectors=(".board-card",))
    r = classify([_SHEET], _sheet_cfg(_SHEET_BOARD, both), {_SHEET: {".board-card"}})
    assert r.tier == "full", "a selector two surfaces claim"


def test_undeclared_sheet_ignores_selector_data() -> None:
    cfg = _cfg(*_SURFACE_RULES, surfaces=[_SHEET_BOARD])
    assert classify([_SHEET], cfg, {_SHEET: {".board-card"}}).tier == "full"


def test_load_config_reads_shared_stylesheets_and_selectors(tmp_path: Path) -> None:
    _write_targets(tmp_path, "tests/e2e/test_board.py")
    toml = tmp_path / ".fleet.toml"
    toml.write_text(
        '[e2e]\nshared_stylesheets = ["app/shared/styles.css"]\n'
        '[[e2e.rule]]\ntier = "full"\nprefix = "app/"\n'
        '[[e2e.surface]]\nname = "board"\npytest_targets = ["tests/e2e/test_board.py"]\n'
        'prefixes = ["app/board/"]\nselectors = ["#tabBoard", ".board-"]\n',
        encoding="utf-8")
    cfg = load_config(toml)
    assert cfg.shared_stylesheets == ("app/shared/styles.css",)
    assert cfg.surfaces[0].selectors == ("#tabBoard", ".board-")
    assert cfg.repo_root == tmp_path
    toml.write_text(toml.read_text(encoding="utf-8").replace('".board-"]', '":root"]'),
                    encoding="utf-8")
    assert load_config(toml).surfaces == [], "a :root selector prefix disables every surface"


# ------------------------------------------ self-only e2e modules (#289)

def _suite(tmp_path: Path, **files: str) -> Path:
    for name, body in files.items():
        (tmp_path / "tests" / "e2e" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "tests" / "e2e" / name).write_text(body, encoding="utf-8")
    return tmp_path


def test_an_edited_test_module_outside_every_surface_runs_only_itself(tmp_path: Path) -> None:
    root = _suite(tmp_path, **{"test_a.py": "import pytest\n", "test_b_test.py": ""})
    cfg = _sheet_cfg(_SHEET_BOARD, root=root)
    r = classify(["tests/e2e/test_a.py"], cfg)
    assert (r.tier, r.surface, r.pytest_target) == ("surface", "self", "tests/e2e/test_a.py")
    assert r.browsers == []  # every projection, like full
    r = classify(["tests/e2e/test_a.py", "tests/e2e/test_b_test.py", "docs/x.md"], cfg)
    assert r.pytest_target == "tests/e2e/test_a.py tests/e2e/test_b_test.py"


def test_a_self_only_module_rides_along_with_one_surface(tmp_path: Path) -> None:
    root = _suite(tmp_path, **{"test_a.py": ""})
    r = classify(["app/board/board.js", "tests/e2e/test_a.py"], _sheet_cfg(_SHEET_BOARD, root=root))
    assert (r.tier, r.surface) == ("surface", "board")
    assert r.pytest_target == "tests/e2e/test_board.py tests/e2e/test_a.py"


def test_shared_or_imported_or_deleted_modules_keep_the_whole_suite(tmp_path: Path) -> None:
    root = _suite(tmp_path, **{
        "conftest.py": "", "_helper.py": "", "test_a.py": "",
        "test_base.py": "", "test_child.py": "from test_base import thing\n",
    })
    cfg = _sheet_cfg(_SHEET_BOARD, root=root)
    for path in ("tests/e2e/conftest.py", "tests/e2e/_helper.py", "tests/e2e/test_base.py",
                 "tests/e2e/test_gone.py"):
        r = classify([path], cfg)
        assert (r.tier, r.pytest_target) == ("full", "tests/e2e"), path
    r = classify(["tests/e2e/test_a.py", "app/unowned/x.js"], cfg)
    assert r.tier == "full", "a module does not excuse a path outside every surface"


# ------------------------------------------------- the static-site table in the doc

def test_the_documented_static_site_table_routes_on_the_build_output(tmp_path: Path) -> None:
    """docs/testing/e2e-routing.md's built-static-site block parses and routes as its prose says."""
    doc = (REPO_ROOT / "docs" / "testing" / "e2e-routing.md").read_text(encoding="utf-8")
    section = doc.split("### A built static site's table", 1)[1]
    block = re.search(r"```toml\n(.*?)```", section, re.S)
    assert block is not None, "the static-site section lost its TOML block"
    fleet_toml = tmp_path / ".fleet.toml"
    fleet_toml.write_text(block.group(1), encoding="utf-8")
    cfg = load_config(fleet_toml)
    assert cfg.source == "declared"

    def tier(*paths: str) -> str:
        return classify(list(paths), cfg).tier
    assert tier("site/img/photo-1a2b3c4d-800.webp", "site/fonts/body.woff2") == "static"
    assert tier("site/about.html") == "full"
    assert tier("site/css/site.css") == "full"
    assert tier("site/_redirects") == "full"
    assert tier("content/about.md", "scripts/build.py", "docs/layout.md") == "skip"
    assert tier("content/about.md", "site/about.html") == "full", "the rebuilt page decides, not the source"
    assert tier("tests/e2e/test_layout.py") == "full"
    assert tier("scripts/verify-before-ship.ps1") == "full"


# ------------------------------------------------------- vendored-copy lint fit

def test_classifier_fits_the_strictest_adopter_line_length() -> None:
    """No line over 100 columns (project-scaffolding#262).

    This file is vendored byte-verbatim, so it can't be reformatted downstream.
    One adopter lints its whole tree at ``line-length = 100`` with ``E``
    selected; a longer line here fails that adopter's gate on re-vendor.
    """
    source = REPO_ROOT / "scripts" / "classify_e2e.py"
    long_lines = [
        (number, len(line))
        for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1)
        if len(line) > 100
    ]
    assert long_lines == []


def test_a_wedged_git_call_is_bounded_and_reads_as_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """A hung git must not hang the gate: it times out and the diff is unknown, which routes to full."""
    seen: list[object] = []

    def wedged(*args: object, **kwargs: object) -> object:
        seen.append(kwargs.get("timeout"))
        raise subprocess.TimeoutExpired(cmd="git", timeout=1)

    monkeypatch.setattr(classify_e2e.subprocess, "run", wedged)
    assert classify_e2e._run_git(["status"]) == []
    assert classify_e2e._git_text(["show", "HEAD:x"]) is None
    assert seen == [classify_e2e._GIT_TIMEOUT_S] * 2


def test_every_git_spawn_runs_with_optional_locks_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """A read-only git must not take the optional index.lock, or a gate beside another git strands it."""
    envs: list[dict[str, str]] = []

    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        env = kwargs.get("env")
        assert isinstance(env, dict)
        envs.append(env)
        return subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")

    monkeypatch.setattr(classify_e2e.subprocess, "run", fake_run)
    classify_e2e._run_git(["diff", "--name-only", "HEAD"])
    classify_e2e._git_text(["show", "HEAD:x"])
    assert [e.get("GIT_OPTIONAL_LOCKS") for e in envs] == ["0", "0"]


def test_classifier_spawns_git_only_through_the_two_env_pinning_helpers() -> None:
    """A third raw subprocess call would bypass the env pin above, so the module may hold only two."""
    tree = ast.parse((REPO_ROOT / "scripts" / "classify_e2e.py").read_text(encoding="utf-8"))
    spawners = sorted(
        func.name
        for func in ast.walk(tree)
        if isinstance(func, ast.FunctionDef)
        for node in ast.walk(func)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "subprocess"
        and node.func.attr in {"run", "Popen", "call", "check_call", "check_output"}
    )
    assert spawners == ["_git_text", "_run_git"]


def test_the_recorder_runs_no_browser_suite() -> None:
    """The recorder is plain JS proven under Node, so editing it or its probe needs no browser."""
    cfg = load_config(REAL_FLEET_TOML)
    for paths in (
        ["app/webapp/static/_vendored/controls/recorder/recorder.js"],
        ["app/webapp/static/_vendored/controls/recorder/recorder.js", "tests/unit/widgets/test_recorder.py"],
    ):
        assert classify(paths, cfg).tier == "skip", paths
    probe = classify(["tests/unit/widgets/_recorder_probe.mjs"], cfg)
    assert probe.tier == "skip"
