"""Checks for the action-row's opt-in parts: status mark, swipe actions, whole-row hover.

Each check takes a freshly loaded `demo.html` gallery; `test_vendored_components.py`
runs them as cases. The swipe is driven with synthetic touch pointer events on the
real row; its thresholds are pinned in `tests/unit/widgets/test_row_swipe.py`.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from playwright.sync_api import Page, expect

from tests.e2e._cases import Cases
from tests.e2e._color_assertions import contrast as _contrast
from tests.e2e._color_assertions import set_theme as _set_theme
from tests.e2e._color_assertions import style as _style
from tests.e2e.conftest import load_gallery

_AA = 4.5
_THEMES = {
    "light": {"card": "rgb(255, 255, 255)", "lift": "rgb(234, 238, 242)", "press": "rgb(223, 228, 234)"},
    "dark": {"card": "rgb(22, 27, 34)", "lift": "rgb(33, 38, 45)", "press": "rgb(42, 48, 56)"},
}
_CLEAR = "rgba(0, 0, 0, 0)"
_PHONE = {"width": 390, "height": 844}

# One finger down on the row's text, moved in steps, then released (or left down).
_DRAG_JS = """([id, dx, dy, end, startX]) => {
  const main = document.querySelector(`#${id} .action-row-main`);
  const box = main.getBoundingClientRect();
  const x = startX ?? box.left + box.width / 2, y = box.top + box.height / 2;
  const fire = (type, f) => main.dispatchEvent(new PointerEvent(type, {
    bubbles: true, cancelable: true, isPrimary: true, pointerId: 77, pointerType: 'touch',
    clientX: x + dx * f, clientY: y + dy * f }));
  fire('pointerdown', 0);
  for (const f of [0.25, 0.5, 0.75, 1]) fire('pointermove', f);
  if (end) fire(end, 1);
}"""


def _drag(page: Page, row: str, dx: int, dy: int = 0, end: str | None = "pointerup",
          start_x: int | None = None) -> None:
    page.evaluate(_DRAG_JS, [row, dx, dy, end, start_x])


def _log(page: Page) -> list[str]:
    return page.evaluate("() => window.demoRowParts.log")


def _busy(page: Page) -> bool:
    return page.evaluate("() => window.demoRowParts.busy()")


def _offset(page: Page, row: str) -> str:
    return page.eval_on_selector(f"#{row} .action-row-swipe-surface", "el => el.style.transform")


def check_status_mark_names_and_draws_each_state(gallery: Page) -> None:
    """status mark: words as name and tooltip, a drawing per state, nothing for any other."""
    drawn = set()
    for row, state, words in (
        ("demoPartRunning", "running", "Running"),
        ("demoPartWaiting", "waiting", "Waiting for you"),
        ("demoPartStopping", "stopping", "Stopping"),
        ("demoPartUnknown", "unknown", "Status unknown"),
    ):
        mark = gallery.locator(f"#{row} .action-row-status")
        expect(mark).to_have_attribute("data-status", state)
        expect(mark).to_have_attribute("role", "img")
        expect(mark).to_have_attribute("aria-label", words)
        expect(mark).to_have_attribute("title", words)
        drawn.add(mark.evaluate(
            "el => { const s = getComputedStyle(el, '::before');"
            " return [s.content, s.width, s.backgroundColor, s.borderTopWidth].join('|'); }"))
    assert len(drawn) == 4, drawn
    expect(gallery.locator("#demoPartPlain .action-row-status")).to_have_count(0)
    gallery.emulate_media(reduced_motion="reduce")
    assert gallery.eval_on_selector(
        "#demoPartRunning .action-row-status", "el => getComputedStyle(el, '::before').animationName") == "none"


def _assert_fill(page: Page, row: str, fill: str, card: str, theme: str) -> None:
    """The row paints `fill`, and its secondary text holds AA on it."""
    assert _style(page, row, "backgroundColor") == fill, (theme, row)
    ratio = _contrast(_style(page, f"{row} .action-row-meta", "color"), fill, card)
    assert ratio >= _AA, f"{theme} {row}: muted text {ratio:.2f}:1"


def check_row_hover_lifts_the_whole_row_and_keeps_text_readable(gallery: Page) -> None:
    """row-hover: the hover fill, and one tint for an open and a selected row, on a list and a table."""
    for theme, want in _THEMES.items():
        _set_theme(gallery, theme)
        lift, card = want["lift"], want["card"]
        gallery.mouse.move(0, 0)
        tint = _style(gallery, "#demoPartUnknown", "backgroundColor")
        assert tint not in (_CLEAR, lift), theme
        _assert_fill(gallery, "#demoPartStopping", tint, card, theme)  # open is selected
        _assert_fill(gallery, "#demoPartUnknown", tint, card, theme)
        for row in ("#demoPartRunning", "#demoTableRow"):
            assert _style(gallery, row, "backgroundColor") == _CLEAR, (theme, row)
            gallery.hover(row)
            _assert_fill(gallery, row, lift, card, theme)
        # The sliding surface is opaque, so the lift has to reach it too.
        gallery.hover("#demoPartRunning")
        surface = _style(gallery, "#demoPartRunning .action-row-swipe-surface", "boxShadow")
        assert lift in surface, (theme, surface)
        for row in ("#demoPartUnknown", "#demoPartStopping", "#demoTableSelected"):
            gallery.hover(row)
            _assert_fill(gallery, row, tint, card, theme)
        # A row that opted into nothing does not react.
        gallery.hover("#demoPartPlain")
        assert _style(gallery, "#demoPartPlain", "backgroundColor") == _CLEAR, theme


def check_row_fill_follows_the_card_corner(gallery: Page) -> None:
    """The last row is clipped by its card and no taller than its neighbours."""
    assert _style(gallery, "#demoRowParts", "overflow") == "hidden"
    assert _style(gallery, "#demoActionList", "overflow") == "visible"
    heights = gallery.eval_on_selector_all(
        "#demoRowParts .action-row", "rows => rows.map((r) => r.clientHeight)")
    assert len(set(heights[1:])) == 1, heights


def _key_focus(page: Page, control: str) -> None:
    """Focus `control` as a keyboard does, so `:focus-visible` matches."""
    page.keyboard.press("Shift")
    page.focus(control)
    assert page.eval_on_selector(control, "el => el.matches(':focus-visible')"), control


def check_focus_and_press_fill_the_row_with_no_ring(gallery: Page) -> None:
    """row-hover: keyboard focus is the hover fill and a press one step past it, never a ring."""
    for theme, want in _THEMES.items():
        _set_theme(gallery, theme)
        lift, card = want["lift"], want["card"]
        # A selected row takes the focus fill too: with no ring, its tint would hide the focus.
        for row in ("#demoPartRunning", "#demoPartUnknown"):
            gallery.mouse.move(0, 0)
            main = f"{row} .action-row-main"
            _key_focus(gallery, main)
            _assert_fill(gallery, row, lift, card, theme)
            assert _style(gallery, main, "outlineStyle") == "none", (theme, row)
            assert _style(gallery, main, "backgroundColor") == _CLEAR, (theme, row)
            gallery.hover(main)
            gallery.mouse.down()
            _assert_fill(gallery, row, want["press"], card, theme)
            gallery.mouse.up()
        # A row of another list: its main control fills the row, its other control does not.
        gallery.mouse.move(0, 0)
        _key_focus(gallery, "#demoPlainRow .row-main")
        _assert_fill(gallery, "#demoPlainRow", lift, card, theme)
        _key_focus(gallery, "#demoPlainRow .icon-button")
        assert _style(gallery, "#demoPlainRow", "backgroundColor") == _CLEAR, theme
        gallery.hover("#demoPlainRow .icon-button")
        gallery.mouse.down()
        assert _style(gallery, "#demoPlainRow", "backgroundColor") == lift, theme
        gallery.mouse.up()
        # Without row-hover the text column alone fills, and still draws no ring.
        _key_focus(gallery, "#demoPartPlain .action-row-main")
        assert _style(gallery, "#demoPartPlain .action-row-main", "backgroundColor") == lift, theme
        assert _style(gallery, "#demoPartPlain .action-row-main", "outlineStyle") == "none", theme


def check_swipe_rests_open_commits_and_holds_a_polled_list(gallery: Page) -> None:
    """swipe: partial rests open, full commits, scroll and mouse never swipe, the list is held meanwhile."""
    gallery.set_viewport_size(_PHONE)
    row = "demoPartRunning"
    gallery.locator(f"#{row}").scroll_into_view_if_needed()
    assert not _busy(gallery)

    _drag(gallery, row, 60, end=None)
    assert _busy(gallery), "a row under a finger must hold the rebuild"
    _drag(gallery, row, 60, end="pointercancel")
    assert _offset(gallery, row) == "" and not _busy(gallery)

    _drag(gallery, row, 60)
    assert _offset(gallery, row) == "translateX(88px)"
    assert _busy(gallery), "a row resting open must hold the rebuild"
    pane = gallery.locator(f"#{row} .action-row-swipe-pane[data-side='leading']")
    expect(pane).to_be_visible()
    assert pane.locator("button").bounding_box()["width"] == 88
    pane.locator("button").click()
    assert _log(gallery) == [f"{row}:resume:tap"]
    assert not _busy(gallery)

    # A second row opening closes the first; a tap elsewhere closes that one.
    _drag(gallery, row, -60)
    _drag(gallery, "demoPartLast", 60)
    assert _offset(gallery, row) == "" and _offset(gallery, "demoPartLast") == "translateX(88px)"
    gallery.locator("#demoPartPlain .action-row-title").click()
    assert not _busy(gallery)

    _drag(gallery, row, -300)
    assert _log(gallery)[1:] == ["demoPartPlain:open", f"{row}:stop:swipe"]

    # A vertical drag, one from the screen's edge and one off a disabled action do nothing.
    before = _log(gallery)
    _drag(gallery, row, 10, 80)
    _drag(gallery, row, 300, start_x=10)
    assert _offset(gallery, row) == "" and not _busy(gallery)
    _drag(gallery, "demoPartWaiting", -300)
    assert _offset(gallery, "demoPartWaiting") == "translateX(-88px)"
    off = gallery.locator("#demoPartWaiting .action-row-swipe-pane[data-side='trailing']")
    expect(off).to_have_text("Not now")
    off.locator("button").click()
    assert _log(gallery) == before and not _busy(gallery)
    # Nothing swallowed the next real tap.
    gallery.locator(f"#{row} .action-row-title").click()
    assert _log(gallery) == [*before, f"{row}:open"]


def check_swipe_pane_text_holds_aa(gallery: Page) -> None:
    """swipe: every pane tone, and a disabled one, holds AA on its fill in both themes."""
    for theme, want in _THEMES.items():
        _set_theme(gallery, theme)
        for pane in ("#demoPartRunning [data-tone='accent']", "#demoPartRunning [data-tone='danger']",
                     "#demoPartWaiting .is-disabled"):
            fill = _style(gallery, pane, "backgroundColor")
            ratio = _contrast(_style(gallery, pane, "color"), fill, want["card"])
            assert ratio >= _AA, f"{theme} {pane}: {ratio:.2f}:1"


def check_a_touch_screen_shows_no_hover(page: Page, static_server: str) -> None:
    """row-hover: a tap on a touch screen leaves no lift behind; the open row keeps its tint."""
    load_gallery(page, static_server)
    page.locator("#demoPartPlain").scroll_into_view_if_needed()
    for row in ("#demoTableRow", "#demoPlainRow .row-main"):
        page.tap(row)
        # The press fill outlives the tap by a moment; what must not stay is the hover.
        page.wait_for_function("sel => !document.querySelector(sel).matches(':active')", arg=row)
        assert _style(page, row, "backgroundColor") == _CLEAR, row
    assert _style(page, "#demoPlainRow", "backgroundColor") == _CLEAR
    open_fill = _style(page, "#demoPartStopping", "backgroundColor")
    assert open_fill not in (_CLEAR, _THEMES["light"]["lift"])


def run_action_row_parts_cases(c: Cases, new_gallery: Callable[[], AbstractContextManager[Page]],
                               new_page: Callable[..., AbstractContextManager[Page]],
                               static_server: str) -> None:
    """Run every opt-in part check as its own case, each on a freshly loaded gallery."""
    for check in (
        check_status_mark_names_and_draws_each_state,
        check_row_hover_lifts_the_whole_row_and_keeps_text_readable,
        check_row_fill_follows_the_card_corner,
        check_focus_and_press_fill_the_row_with_no_ring,
        check_swipe_rests_open_commits_and_holds_a_polled_list,
        check_swipe_pane_text_holds_aa,
    ):
        with c.case(check.__name__.removeprefix("check_")), new_gallery() as gallery:
            check(gallery)
    phone: dict[str, Any] = {"viewport": _PHONE, "has_touch": True, "is_mobile": True}
    with c.case("a_touch_screen_shows_no_hover"), new_page(**phone) as page:
        check_a_touch_screen_shows_no_hover(page, static_server)
