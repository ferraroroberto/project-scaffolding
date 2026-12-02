"""Checks for the vendored "Update automatically" row on a phone, in both themes.

`test_vendored_components.py` runs them as cases on the gallery, whose
`demo-auto-update.js` binds the row's real markup to stubbed answers. A hint is
one muted line that ellipsizes, so each text the row can show must fit the
phone-width column whole.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page, expect

from tests.e2e._cases import Cases
from tests.e2e._color_assertions import set_theme

_PHONE = {"width": 390, "height": 844}
_ROW = "#demoAutoUpdate .auto-update-row"
_HINT = f"{_ROW} [data-auto-update-hint]"
_TOGGLE = f"{_ROW} [data-auto-update-toggle]"
# The server's answer to a tap, and the hint it leaves behind.
_SAVE_FAILURES = {"signed_out": 401, "rejected": 500}


def _hint_overflow(gallery: Page) -> tuple[int, int]:
    """(width the hint's text needs, width its box has) in pixels."""
    needs, has = gallery.evaluate(
        "(s) => { const h = document.querySelector(s); return [h.scrollWidth, h.clientWidth]; }", _HINT
    )
    return int(needs), int(has)


def _open_row(gallery: Page, theme: str) -> None:
    gallery.set_viewport_size(_PHONE)
    set_theme(gallery, theme)
    gallery.click("#openSettingsPage")
    expect(gallery.locator(_ROW)).to_be_visible()


def check_default_hint_fits_one_line(gallery: Page, theme: str) -> None:
    """The row's usual hint shows whole at 390px, and still says it never restarts by itself."""
    _open_row(gallery, theme)
    needs, has = _hint_overflow(gallery)
    assert needs <= has, f"default hint needs {needs}px but its box is {has}px"
    expect(gallery.locator(_HINT)).to_contain_text("never restarts")


def check_save_failure_hints_fit_one_line(gallery: Page, theme: str) -> None:
    """The hint a refused save leaves behind shows whole at 390px, whichever way it was refused."""
    _open_row(gallery, theme)
    usual = gallery.locator(_HINT).inner_text()
    for name, status in _SAVE_FAILURES.items():
        gallery.evaluate("(s) => { document.querySelector('#demoAutoUpdate').dataset.answer = s; }", str(status))
        gallery.click(_TOGGLE)
        expect(gallery.locator(_HINT)).not_to_have_text(usual)
        expect(gallery.locator(_HINT)).to_contain_text("Not saved")
        needs, has = _hint_overflow(gallery)
        assert needs <= has, f"{name} hint needs {needs}px but its box is {has}px"
        usual = gallery.locator(_HINT).inner_text()


def run_auto_update_cases(c: Cases, new_gallery: Callable[[], AbstractContextManager[Page]]) -> None:
    """Run each check in both themes as its own case."""
    for theme in ("light", "dark"):
        with c.case(f"auto_update_default_hint_fits[{theme}]"), new_gallery() as gallery:
            check_default_hint_fits_one_line(gallery, theme)
        with c.case(f"auto_update_failure_hints_fit[{theme}]"), new_gallery() as gallery:
            check_save_failure_hints_fit_one_line(gallery, theme)
