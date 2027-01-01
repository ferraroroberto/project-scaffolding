"""Checks for the borderless row control (picker, number, text, date, link and add rows).

Each check takes a freshly loaded `demo.html` gallery; `test_vendored_components.py`
runs them as cases. They pin the contract: no box on any field in a row, the value
in the muted colour, the whole row as the target, one fill for hover, press and
keyboard focus with no ring, values and links ending on one line, and a number
that is checked when it is left.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page, expect

from tests.e2e._cases import Cases
from tests.e2e._color_assertions import contrast as _contrast
from tests.e2e._color_assertions import set_theme as _set_theme
from tests.e2e._color_assertions import style as _style
from tests.e2e._geometry import assert_no_horizontal_overflow

_PHONE = {"width": 390, "height": 844}
_CLEAR = "rgba(0, 0, 0, 0)"
_AA = 4.5
_MUTED = {"light": "rgb(101, 109, 118)", "dark": "rgb(125, 133, 144)"}
_FILL = {"light": "rgb(234, 238, 242)", "dark": "rgb(33, 38, 45)"}
_FIELDS = {
    "#demoRowPick": ".settings-row-select",
    "#demoRowText": ".row-control-input",
    "#demoRowNumber": ".settings-row-input",
    "#demoRowDate": ".row-control-input",
    "#demoRowAddInput": ".row-control-input",
}


def _tab_to(page: Page, selector: str) -> None:
    """Focus as a keyboard does, so `:focus-visible` holds."""
    page.locator(selector).focus()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    assert page.evaluate("(s) => document.querySelector(s).matches(':focus-visible')", selector), selector


def _right(page: Page, selector: str) -> float:
    """The right edge of an element's content box, in viewport pixels."""
    return float(page.evaluate(
        "(s) => { const e = document.querySelector(s), c = getComputedStyle(e);"
        " return e.getBoundingClientRect().right - parseFloat(c.paddingRight); }", selector))


def check_row_control_draws_no_box_and_a_muted_value(gallery: Page) -> None:
    """row-control: no field in a row has a border, fill or shadow, and its value is the muted colour, both themes."""
    for theme, muted in _MUTED.items():
        _set_theme(gallery, theme)
        for row, field in _FIELDS.items():
            sel = f"{row} {field}"
            assert _style(gallery, sel, "borderTopWidth") == "0px", (theme, sel)
            assert _style(gallery, sel, "boxShadow") == "none", (theme, sel)
            assert _style(gallery, sel, "backgroundColor") == _CLEAR, (theme, sel)
            assert _style(gallery, sel, "color") == muted, (theme, sel)


def check_row_control_fills_the_row_and_draws_no_ring(gallery: Page) -> None:
    """row-control: hover and keyboard focus are the same whole-row fill, no ring, the value still AA on it, both themes."""
    for theme, fill in _FILL.items():
        _set_theme(gallery, theme)
        for row, field in _FIELDS.items():
            sel = f"{row} {field}"
            gallery.locator(row).hover()
            assert _style(gallery, row, "backgroundColor") == fill, (theme, row, "hover")
            gallery.mouse.move(0, 0)
            assert _style(gallery, row, "backgroundColor") == _CLEAR, (theme, row, "rest")
            _tab_to(gallery, sel)
            assert _style(gallery, row, "backgroundColor") == fill, (theme, row, "focus")
            assert _style(gallery, sel, "outlineStyle") == "none", (theme, sel)
            ratio = _contrast(_style(gallery, sel, "color"), fill, fill)
            assert ratio >= _AA, f"{sel} is {ratio:.2f}:1 on the {theme} fill"
        gallery.evaluate("() => document.activeElement.blur()")
        _tab_to(gallery, "#demoRowAdd")
        assert _style(gallery, "#demoRowAdd", "outlineStyle") == "none"
        assert _style(gallery, "#demoRowAdd", "backgroundColor") == fill
        gallery.evaluate("() => document.activeElement.blur()")


def check_row_control_whole_row_is_the_target(gallery: Page) -> None:
    """row-control: every row is at least 44px, the select covers its row, and a click on a label focuses the field."""
    gallery.set_viewport_size(_PHONE)
    for row in (*_FIELDS, "#demoRowAdd", "#demoRowLinks"):
        box = gallery.locator(row).bounding_box()
        assert box is not None and box["height"] >= 44, (row, box)
    row_box, select_box = (gallery.locator(s).bounding_box() for s in ("#demoRowPick", "#demoRowPick select"))
    assert row_box and select_box
    assert abs(select_box["width"] - row_box["width"]) < 0.5 and abs(select_box["height"] - row_box["height"]) < 0.5
    for row in ("#demoRowText", "#demoRowNumber"):
        gallery.locator(f"{row} .settings-row-label").click()
        expect(gallery.locator(f"{row} input")).to_be_focused()
    assert_no_horizontal_overflow(gallery)


def check_row_control_values_and_links_end_on_one_line(gallery: Page) -> None:
    """row-control: on an edit surface a typed value, a number's unit, a picker's value and a link share one right edge."""
    for width in (390, 1440):
        gallery.set_viewport_size({"width": width, "height": 844})
        ends = {sel: _right(gallery, sel) for sel in (
            "#demoRowPick select", "#demoRowText input", "#demoRowNumber .settings-row-unit",
            "#demoRowLinks .reference-link", "#demoRowLinks .reference-link:last-child")}
        assert max(ends.values()) - min(ends.values()) <= 1, (width, ends)


def check_row_control_facts_are_grey_and_end_with_the_fields(gallery: Page) -> None:
    """row-control: an edit surface's facts are grey, carry no glyph and end where the fields' values end; no pencil there."""
    expect(gallery.locator("#demoRowControl use[href$='#i-pencil']")).to_have_count(0)
    expect(gallery.locator("#demoRowInfo .settings-row-chevron")).to_have_count(0)
    for theme in ("light", "dark"):
        _set_theme(gallery, theme)
        for part in (".settings-row-label", ".settings-row-value"):
            assert _style(gallery, f"#demoRowFact {part}", "color") == _MUTED[theme], (theme, part)
        for width in (390, 1440):
            gallery.set_viewport_size({"width": width, "height": 844})
            ends = {sel: _right(gallery, sel) for sel in ("#demoRowText input", "#demoRowFact .settings-row-value")}
            assert max(ends.values()) - min(ends.values()) <= 1, (theme, width, ends)
            assert_no_horizontal_overflow(gallery)


def check_row_control_settings_text_row_ends_like_a_number_row(gallery: Page) -> None:
    """row-control: on a Settings page a text row's value stands as close to its pencil as a number's unit does."""
    gallery.locator("#demoSettingsPage").evaluate("el => el.showModal()")
    for width in (390, 1440):
        gallery.set_viewport_size({"width": width, "height": 844})
        ends = {sel: _right(gallery, sel) for sel in (
            "#demoSettingsTextRow input", "#demoSettingsNumberRow .settings-row-unit")}
        assert max(ends.values()) - min(ends.values()) <= 1, (width, ends)


def check_row_control_number_is_checked_when_left(gallery: Page) -> None:
    """row-control: a refused number stays with its reason under the row and is not saved; Escape restores; a good one saves once."""
    field = gallery.locator("#demoRowNumber input")
    error = gallery.locator("#demoRowNumberError")
    field.fill("500")
    field.press("Enter")
    expect(error).to_have_text("Enter a whole number from 1 to 99")
    expect(field).to_have_attribute("aria-invalid", "true")
    expect(field).to_have_value("500")
    row, line = gallery.locator("#demoRowNumber .settings-row-number").bounding_box(), error.bounding_box()
    assert row and line and line["y"] >= row["y"] + row["height"], "the reason is not under the value"
    field.press("Escape")
    expect(field).to_have_value("2")
    expect(error).to_be_hidden()
    field.fill("7")
    field.press("Enter")
    field.focus()
    field.press("Enter")
    assert gallery.evaluate("window.__rowSaves") == [7]


def check_row_control_date_row_opens_the_picker(gallery: Page) -> None:
    """row-control: a click on the date row's label opens the native picker, and a picked day reaches the value and the caller."""
    gallery.evaluate(
        "() => { window.__opened = 0;"
        " document.querySelector('#demoRowDate .row-control-date').showPicker = () => { window.__opened += 1; }; }")
    gallery.locator("#demoRowDate .settings-row-label").click()
    gallery.locator("#demoRowDate .icon-button").click()
    assert gallery.evaluate("window.__opened") == 2
    gallery.evaluate(
        "() => { const d = document.querySelector('#demoRowDate .row-control-date'); d.value = '2027-03-01';"
        " d.dispatchEvent(new Event('change', { bubbles: true })); }")
    expect(gallery.locator("#demoRowDate .row-control-input")).to_have_value("2027-03-01")
    assert gallery.evaluate("window.__rowSaves") == ["2027-03-01"]


def run_row_control_cases(c: Cases, new_gallery: Callable[[], AbstractContextManager[Page]]) -> None:
    """Run every row-control check as its own case, each on a freshly loaded gallery."""
    for check in (
        check_row_control_draws_no_box_and_a_muted_value,
        check_row_control_fills_the_row_and_draws_no_ring,
        check_row_control_whole_row_is_the_target,
        check_row_control_values_and_links_end_on_one_line,
        check_row_control_facts_are_grey_and_end_with_the_fields,
        check_row_control_settings_text_row_ends_like_a_number_row,
        check_row_control_number_is_checked_when_left,
        check_row_control_date_row_opens_the_picker,
    ):
        with c.case(check.__name__.removeprefix("check_")), new_gallery() as gallery:
            check(gallery)
