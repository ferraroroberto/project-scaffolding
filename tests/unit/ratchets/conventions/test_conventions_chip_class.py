"""The `chip-class` rule: an app's own `.chip` beside the vendored toggle chip.

The vendored `chip.css` styles the bare class `.chip`, so a status badge an app drew under that name
takes the toggle's size and press behaviour the moment the stylesheet is linked, and nothing errors.
The rule fails that selector once the repo carries the component, and passes it once renamed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.ratchets import conventions_ratchet as cr
from tests._git_repo import git, write
from tests.unit.helpers._fake_helpers import install_fake_helpers

RULE = "chip-class"
CFG = cr.Config(cr.DEFAULT_BASELINE, (RULE,))
CHIP_CSS = "app/webapp/static/_vendored/controls/chip/chip.css"
# An app's non-interactive status badge as adopters drew it: it shares the toggle chip's class.
BADGE_CSS = '.chip { padding: 2px 8px; }\n.chip[data-tone="danger"] { color: var(--danger-text); }\n'


def hits(src: str, path: str = "app/webapp/static/app.css", cfg: cr.Config = CFG) -> list[str]:
    return [f"{h.rule}:{h.line}" for h in cr.scan_web(src, path, cr.rules_for(path, cfg))]


def run_mode(root: Path, *, init: bool = False) -> int:
    return cr.run(root, init=init, update=False, allow_additions=False)


def test_vendoring_chip_beside_a_local_chip_badge_fails_the_gate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    git(tmp_path, "init", "-q")
    write(tmp_path, ".fleet.toml", f'[conventions_ratchet]\nenabled = true\nrules = ["{RULE}"]\n')
    write(tmp_path, "app/webapp/static/app.css", BADGE_CSS)
    assert run_mode(tmp_path, init=True) == cr.EXIT_PASS
    baseline = (tmp_path / cr.DEFAULT_BASELINE).read_text(encoding="utf-8")
    assert '"entries": []' in baseline, "before chip is vendored, `.chip` is the app's own name"

    write(tmp_path, CHIP_CSS, ".chip { height: var(--control-h); }\n")
    capsys.readouterr()
    assert run_mode(tmp_path) == cr.EXIT_RISE
    out = capsys.readouterr().out
    assert f"app/webapp/static/app.css:1: [{RULE}] `.chip` is the vendored toggle chip's class" in out
    assert f"app/webapp/static/app.css:2: [{RULE}]" in out
    assert ".status-chip" in out
    assert f"{CHIP_CSS}:" not in out, "the component's own stylesheet is never a hit"

    write(tmp_path, "app/webapp/static/app.css", BADGE_CSS.replace(".chip", ".status-chip"))
    assert run_mode(tmp_path) == cr.EXIT_PASS


def test_linking_the_packaged_chip_binds_the_rule_with_no_copy_in_the_tree(
    tmp_path: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = tmp_path_factory.mktemp("site")
    install_fake_helpers(monkeypatch, site, "build_info")
    write(site, "fleet_helpers/web/_vendored/controls/chip/chip.css", ".chip { height: var(--control-h); }\n", track=False)
    git(tmp_path, "init", "-q")
    write(tmp_path, ".fleet.toml", f'[conventions_ratchet]\nenabled = true\nrules = ["{RULE}"]\n')
    write(tmp_path, "requirements.txt", "fleet-helpers @ https://example.invalid/fleet_helpers-1.6.0-py3-none-any.whl\n")
    write(tmp_path, "app/webapp/static/app.css", BADGE_CSS)
    assert run_mode(tmp_path, init=True) == cr.EXIT_PASS
    write(tmp_path, "app/webapp/static/index.html",
          '<link rel="stylesheet" href="/static/_vendored/controls/chip/chip.css">\n')
    assert run_mode(tmp_path) == cr.EXIT_RISE


@pytest.mark.parametrize(
    ("css", "line"),
    [
        pytest.param(".chip{color:red}", 1, id="bare"),
        pytest.param(".chip.ok { color: red; }", 1, id="modifier-class"),
        pytest.param("button.chip:hover { color: red; }", 1, id="element-and-pseudo"),
        pytest.param(".chip .icon { width: 1em; }", 1, id="leads-a-descendant"),
        pytest.param(".pill,\n.chip { color: red; }", 2, id="second-in-a-list"),
        pytest.param("@media (max-width: 600px) {\n  .chip { color: red; }\n}", 2, id="inside-media"),
        pytest.param("a { color: red }\n.chip\n{ color: red }", 2, id="brace-on-the-next-line"),
    ],
)
def test_a_rule_that_styles_the_bare_chip_class_is_a_hit(css: str, line: int) -> None:
    assert hits(css) == [f"{RULE}:{line}"]


@pytest.mark.parametrize(
    "css",
    [
        pytest.param(".status-chip { color: red; }", id="status-chip"),
        pytest.param(".chip-row, .chips, .my-chip { color: red; }", id="longer-names"),
        pytest.param(".usual-chips > .chip { padding-inline: 8px; }", id="placed-under-an-ancestor"),
        pytest.param(".card {\n  .chip { margin: 0; }\n}", id="nested-under-a-rule"),
        pytest.param(".pill:not(.chip) { color: red; }", id="negated"),
        pytest.param('a[data-x=".chip"] { color: red; }', id="attribute-value"),
        pytest.param("/* .chip { } is the toggle */\n.a { color: red; }", id="comment"),
        pytest.param('.a::after { content: ".chip {"; }', id="string"),
        pytest.param("@import url(theme.chip);\n.a { color: red; }", id="at-rule-statement"),
    ],
)
def test_a_rule_that_leaves_the_bare_chip_class_alone_passes(css: str) -> None:
    assert hits(css) == []


def test_exemptions_and_scope() -> None:
    reason = "restyles the toggle's own margin in this one sheet"
    assert hits(f"/* chip-class-exempt: {reason} */\n.pill,\n.chip {{ margin: 0; }}\n") == []
    assert hits(f".chip {{ margin: 0; }} /* chip-class-exempt: {reason} */\n") == []
    assert hits("/* chip-class-exempt */\n.chip { margin: 0; }\n") == [f"{RULE}:2"], "a bare marker exempts nothing"
    assert hits(BADGE_CSS, "app/webapp/static/_vendored/controls/day-row/day-row.css") == []
    assert hits(BADGE_CSS, "app/webapp/static/lib.min.css") == []
    assert hits(BADGE_CSS, "tests/e2e/fixtures/badge.css") == []
    assert hits(BADGE_CSS, "app/webapp/static/index.html") == [], "only a stylesheet is read as CSS"
    markup_rules = cr.Config(cr.DEFAULT_BASELINE, (RULE, "password-input-vendored"))
    assert hits('input[type="password"] { color: red }', cfg=markup_rules) == [], "the markup rules never read CSS"
    assert cr.in_scope("app/webapp/static/app.css", CFG, ())
