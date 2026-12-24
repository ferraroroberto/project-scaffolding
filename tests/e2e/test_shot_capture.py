"""The screenshot baseline, proven on the scaffold's own component gallery.

`test_gallery_shots` is the capture the pre-ship gate compares: it writes the
gallery at phone and desktop, light and dark, and the gallery's nav mode (the
real phone pill at rest) in light and dark, into the committed baseline folder,
and `scripts/shot_baseline.py --check-tree` then compares those files with
git's copy and restores them.

The other two prove the comparison itself end to end, on real captures in a
throwaway git repo so the scaffold's own baseline is never touched: two
captures of the same commit compare clean (exit 0), and a deliberate visible
change to the page fails (exit 1) and is restored from the index.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page

from scripts import shot_baseline as sb
from tests._git_repo import git
from tests.e2e._cases import cases
from tests.e2e._shot import DESKTOP, PHONE, Variant, capture_screen

REPO_ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.only_browser("chromium")

#: The two corners of the matrix: most pixels (phone, scale 3) and the other theme.
_PROOF_VARIANTS = (Variant(PHONE, "light"), Variant(DESKTOP, "dark"))
#: The floating pill exists only on a coarse pointer at phone width.
_PILL_VARIANTS = (Variant(PHONE, "light"), Variant(PHONE, "dark"))


def _shots_dir() -> Path:
    cfg = sb.load_config(REPO_ROOT)
    assert cfg is not None, "the scaffold enables [shot_baseline] in .fleet.toml"
    return REPO_ROOT / cfg.shots_dir


def _gallery_ready(page: Page, variant: Variant) -> None:
    """The gallery's theme is an explicit `data-theme` toggle, not the media query alone."""
    page.wait_for_selector("body[data-demo-ready='1']")
    page.evaluate("(t) => { document.documentElement.dataset.theme = t; }", variant.theme)


def _pill_at_rest(page: Page, variant: Variant) -> None:
    """`demo.html?nav`: the real phone pill, mounted, its capsule parked on the first tab.

    Headless Chromium can report Reduce Transparency, which drops the pill's
    scroll-edge fade, so the feature is pinned off: the fade is part of the look.
    """
    page.context.new_cdp_session(page).send(
        "Emulation.setEmulatedMedia",
        {"features": [{"name": "prefers-reduced-transparency", "value": "no-preference"}]},
    )
    _gallery_ready(page, variant)
    page.wait_for_selector("body[data-nav-demo-ready='1']")
    page.wait_for_function(
        "() => { const pill = document.querySelector('.tabs .tab-pill');"
        " const on = document.querySelector('.tabs .tab.active');"
        " return pill && on && pill.style.getPropertyValue('--pill-x') === on.offsetLeft + 'px'"
        " && pill.style.getPropertyValue('--pill-w') === on.offsetWidth + 'px'; }"
    )


def _visibly_changed(page: Page, variant: Variant) -> None:
    """The kind of slip a move-only refactor makes: one rule lost, so headings shift."""
    _gallery_ready(page, variant)
    page.add_style_tag(content="h1, h2 { letter-spacing: 2px; }")


def test_gallery_shots(browser: Browser, static_server: str) -> None:
    written = capture_screen(browser, f"{static_server}/_vendored/demo/demo.html", "gallery", _shots_dir(),
                             prepare=_gallery_ready)
    written += capture_screen(browser, f"{static_server}/_vendored/demo/demo.html?nav", "gallery-nav", _shots_dir(),
                              prepare=_pill_at_rest, only=_PILL_VARIANTS)
    assert [p.name for p in written] == [
        "gallery-phone-light.png", "gallery-phone-dark.png",
        "gallery-desktop-light.png", "gallery-desktop-dark.png",
        "gallery-nav-phone-light.png", "gallery-nav-phone-dark.png",
    ]


@pytest.fixture(scope="module")
def baseline_repo(browser: Browser, static_server: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A throwaway repo whose index holds one capture of the gallery as its baseline."""
    root = tmp_path_factory.mktemp("shot-baseline-repo")
    git(root, "init", "-q")
    (root / ".fleet.toml").write_text('[shot_baseline]\nenabled = true\nshots_dir = "shots"\n', encoding="utf-8")
    capture_screen(browser, f"{static_server}/_vendored/demo/demo.html", "gallery", root / "shots",
                   prepare=_gallery_ready, only=_PROOF_VARIANTS)
    git(root, "add", "-f", "shots")
    return root


def _check_two_captures_of_the_same_commit_match(
    browser: Browser, static_server: str, baseline_repo: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    since = time.time()
    capture_screen(browser, f"{static_server}/_vendored/demo/demo.html", "gallery", baseline_repo / "shots",
                   prepare=_gallery_ready, only=_PROOF_VARIANTS)
    assert sb.run(baseline_repo, mode="check-tree", since=since) == sb.EXIT_PASS
    assert "2 of 2 committed shot(s) recaptured, 0 drifted" in capsys.readouterr().out


def _check_a_deliberate_visible_change_is_caught(
    browser: Browser, static_server: str, baseline_repo: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    since = time.time()
    capture_screen(browser, f"{static_server}/_vendored/demo/demo.html", "gallery", baseline_repo / "shots",
                   prepare=_visibly_changed, only=_PROOF_VARIANTS)
    assert sb.run(baseline_repo, mode="check-tree", since=since) == sb.EXIT_DRIFT
    out = capsys.readouterr().out
    assert "DRIFTED: gallery-phone-light.png" in out and "DRIFTED: gallery-desktop-dark.png" in out
    # The run restored the baseline over the drifted capture (`git diff --quiet` raises otherwise).
    git(baseline_repo, "diff", "--quiet", "--", "shots")


def test_shot_baseline_passes_a_rerun_and_catches_a_change(browser: Browser, static_server: str, baseline_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The screenshot baseline passes a recapture of the same commit and catches a deliberate visible change.

    The cases share the module's baseline repo and run in this order: the second
    one drifts the captures and relies on the check restoring the baseline.
    """
    with cases() as c:
        with c.case("two_captures_of_the_same_commit_match"):
            capsys.readouterr()  # each case reads only its own run's report
            _check_two_captures_of_the_same_commit_match(browser=browser, static_server=static_server, baseline_repo=baseline_repo, capsys=capsys)
        with c.case("a_deliberate_visible_change_is_caught"):
            capsys.readouterr()  # each case reads only its own run's report
            _check_a_deliberate_visible_change_is_caught(browser=browser, static_server=static_server, baseline_repo=baseline_repo, capsys=capsys)
