"""Checks for the native select and the settings-group component.

Each check takes a freshly loaded `demo.html` gallery; `test_vendored_components.py`
runs them as cases. A select has two shapes: the bordered `select-native` form
control, and inside a Settings row the borderless muted value. The settings-group
checks pin the full Settings page: the page shell (full screen on a phone, a
centred column on desktop), the inset groups and their sentence-case labels at
the trial's measured edges, the separators and trailing edge, the detail sheet
fitting both phone heights, and what the hand-built Settings panes got wrong at
390px (labels that wrapped, values drawn as bordered pills, number fields of
different widths and sizes).
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page, Playwright, expect

from tests.e2e._cases import Cases
from tests.e2e._color_assertions import contrast as _contrast
from tests.e2e._color_assertions import set_theme as _set_theme
from tests.e2e._color_assertions import style as _style
from tests.e2e._geometry import assert_clearances, assert_no_horizontal_overflow
from tests.e2e.conftest import load_gallery

_PHONE = {"width": 390, "height": 844}


def _gap(gallery: Page, head: str, card: str) -> float:
    """Pixels between the bottom of a header and the top of its card (negative = overlap)."""
    return float(
        gallery.evaluate(
            "([h, c]) => document.querySelector(c).getBoundingClientRect().top"
            " - document.querySelector(h).getBoundingClientRect().bottom",
            [head, card],
        )
    )


def _lines(gallery: Page, selector: str) -> int:
    """How many line boxes an element's text occupies."""
    return int(
        gallery.evaluate(
            "(s) => { const r = document.createRange(); r.selectNodeContents(document.querySelector(s));"
            " return new Set([...r.getClientRects()].filter(q => q.width > 1).map(q => Math.round(q.top))).size; }",
            selector,
        )
    )


def check_select_native_contract(gallery: Page) -> None:
    """select-native: a 44px box (explicit height, not min-height) around a 36px visible control, control-border ring, input-bg fill."""
    # THE iOS decision: height is an explicit `height` (respected), never
    # `min-height` (ignored on a bare <select>, rendering it stubby).
    assert _style(gallery, "#demoSelectNative", "height") == "44px"
    assert _style(gallery, "#demoSelectNative", "borderTopLeftRadius").startswith("12px")
    # --control-border is drawn as an inset ring, not a border (the border is the transparent band).
    assert _style(gallery, "#demoSelectNative", "boxShadow") == "rgb(129, 139, 152) 0px 0px 0px 1px inset"
    # input-bg is card-off in light (var(--card-off) = #f6f8fa).
    assert _style(gallery, "#demoSelectNative", "backgroundColor") == "rgb(246, 248, 250)"
    assert _style(gallery, "#demoSelectNative", "color") == "rgb(31, 35, 40)"


def _assert_native_box(page: Page, sel: str) -> None:
    """One native control: a 44px box whose visible control (the padding box) is 36px."""
    box, visible = page.evaluate(
        "(s) => { const e = document.querySelector(s), c = getComputedStyle(e), h = e.getBoundingClientRect().height;"
        " return [h, h - parseFloat(c.borderTopWidth) - parseFloat(c.borderBottomWidth)]; }",
        sel,
    )
    assert box >= 44, (sel, box)
    assert visible == 36, (sel, visible)


def _assert_hit_floor_at_both_pointers(
    gallery: Page, selectors: tuple[str, ...], prepare: Callable[[Page], None]
) -> None:
    """Every selector is a 44px box (visible control 36px) at a fine pointer and again under coarse-pointer emulation."""
    assert gallery.evaluate("matchMedia('(pointer: fine)').matches"), "fine-pointer run expected"
    prepare(gallery)
    for sel in selectors:
        _assert_native_box(gallery, sel)
    context = gallery.context.browser.new_context(viewport=_PHONE, has_touch=True, is_mobile=True)
    try:
        phone = context.new_page()
        phone.goto(gallery.url)
        phone.wait_for_selector("body[data-demo-ready='1']")
        assert phone.evaluate("matchMedia('(pointer: coarse)').matches"), "coarse-pointer emulation is not active"
        prepare(phone)
        for sel in selectors:
            _assert_native_box(phone, sel)
    finally:
        context.close()


def _add_demo_input(page: Page) -> None:
    """The gallery's only `.input-native` sits in a closed dialog, so a probe input goes beside the select."""
    page.evaluate(
        "() => { const i = document.createElement('input'); i.className = 'input-native'; i.id = 'probeInputNative';"
        " i.type = 'text'; document.querySelector('#demoSelectNative').after(i); }"
    )


def check_select_native_meets_the_hit_floor(gallery: Page) -> None:
    """select-native: the select and the shared `.input-native` are 44px at a fine and a coarse pointer, visible control 36px."""
    _assert_hit_floor_at_both_pointers(gallery, ("#demoSelectNative", "#probeInputNative"), _add_demo_input)


def check_select_native_boundary_renders_in_webkit(playwright: Playwright, base_url: str) -> None:
    """select-native: in WebKit the ring is the control-border inset shadow, not the native menulist, with the chevron drawn."""
    browser = playwright.webkit.launch()
    try:
        context = browser.new_context(viewport=_PHONE, has_touch=True, is_mobile=True)
        page = load_gallery(context.new_page(), base_url)
        _assert_native_box(page, "#demoSelectNative")
        # --control-border is drawn as an inset ring; a WebKit native menulist computes it as `none`.
        assert _style(page, "#demoSelectNative", "boxShadow") == "rgb(129, 139, 152) 0px 0px 0px 1px inset"
        assert _style(page, "#demoSelectNative", "appearance") == "none"
        assert "linear-gradient" in _style(page, "#demoSelectNative", "backgroundImage"), "the chevron is missing"
    finally:
        browser.close()


# A select row in a detail sheet (narrower than the page): the value is the longest that
# WebKit drew past the select's own box once the flex row shrank it.
_SHEET_SELECT_ROW = (
    '<label class="settings-row" id="probeSelectRow">'
    '<svg class="icon settings-row-icon" aria-hidden="true"><use href="#i-folder"></use></svg>'
    '<span class="settings-row-label">Download limit</span>'
    '<select class="settings-row-select"><option>No limit (recommended)</option></select>'
    '<svg class="icon settings-row-chevron" aria-hidden="true"><use href="#i-chevron-down"></use></svg>'
    "</label>"
)


def check_settings_group_long_select_value_keeps_its_row_in_webkit(playwright: Playwright, base_url: str) -> None:
    """settings-group: in WebKit a long select value in a sheet row stays inside its box and never widens the row, both phone heights, both themes."""
    browser = playwright.webkit.launch()
    try:
        context = browser.new_context(viewport=_PHONE, has_touch=True, is_mobile=True)
        page = load_gallery(context.new_page(), base_url)
        for height in (844, 664):
            for theme in ("light", "dark"):
                _set_theme(page, theme)
                _open_page(page, {"width": 390, "height": height})
                page.locator("#demoSettingsLink").click()
                page.evaluate(
                    "(h) => { document.querySelector('#probeSelectRow')?.remove();"
                    " document.querySelector('#demoSettingsSheetBody').insertAdjacentHTML('afterbegin', h); }",
                    _SHEET_SELECT_ROW,
                )
                client, scroll = page.evaluate(
                    "() => { const r = document.querySelector('#probeSelectRow'); return [r.clientWidth, r.scrollWidth]; }"
                )
                assert scroll <= client, (height, theme, client, scroll)
                page.locator("#demoSettingsSheetDone").click()
                page.locator("#demoSettingsClose").click()
    finally:
        browser.close()


def _open_page(gallery: Page, viewport: dict[str, int] = _PHONE) -> None:
    """Size the window, then open the Settings page the way the gear does."""
    gallery.set_viewport_size(viewport)
    gallery.locator("#openSettingsPage").click()
    expect(gallery.locator("#demoSettingsPage")).to_be_visible()


def _box(page: Page, selector: str) -> tuple[float, float, float, float]:
    """An element's (left, top, right, bottom) in viewport pixels."""
    b = page.evaluate(
        "(s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }",
        selector,
    )
    return float(b[0]), float(b[1]), float(b[2]), float(b[3])


def _separator(page: Page, selector: str) -> tuple[float, float, float]:
    """A row's separator (its ::before) as (left, right, height) in viewport pixels."""
    s = page.evaluate(
        "(s) => { const e = document.querySelector(s), b = e.getBoundingClientRect(), c = getComputedStyle(e, '::before');"
        " return [b.left + parseFloat(c.left), b.right - parseFloat(c.right), parseFloat(c.height)]; }",
        selector,
    )
    return float(s[0]), float(s[1]), float(s[2])


def check_settings_group_page_fills_the_phone(gallery: Page) -> None:
    """settings-group: the page is a full-screen dialog on a phone, its header the app header's colour, close on the content edge."""
    _open_page(gallery)
    left, top, right, bottom = _box(gallery, "#demoSettingsPage")
    assert (left, top, right, bottom) == (0, 0, 390, 844), (left, top, right, bottom)
    assert _style(gallery, ".settings-page-head", "backgroundColor") == _style(gallery, "body", "backgroundColor")
    # Title and close glyph on the content edges (inset 20 + padding 16).
    assert _box(gallery, "#demoSettingsTitle")[0] == 36
    assert _box(gallery, "#demoSettingsClose .icon")[2] == 354
    assert gallery.evaluate(
        "() => { const d = document.querySelector('#demoSettingsPage'); return d.scrollWidth <= d.clientWidth; }"
    ), "the page scrolls sideways"
    gallery.locator("#demoSettingsClose").click()
    expect(gallery.locator("#demoSettingsPage")).to_be_hidden()


def check_settings_group_page_is_a_centred_column_on_desktop(gallery: Page) -> None:
    """settings-group: at 1440 the groups sit in a centred column at the layout measure."""
    _open_page(gallery, {"width": 1440, "height": 900})
    left, _, right, _ = _box(gallery, "#demoSettingsGroup")
    assert (left, right) == (354, 1086), (left, right)  # 772 measure, 20px inset each side
    assert _box(gallery, "#demoSettingsHead")[0] == 370
    assert _box(gallery, "#demoSettingsClose .icon")[2] == 1070
    # Every trailing item ends on the card's inner edge, a select included.
    for sel in ("#demoSettingsLink .settings-row-chevron", "#demoSettingsPick .settings-row-chevron", "#demoSettingsSwitch"):
        assert _box(gallery, sel)[2] == 1070, sel


def check_settings_group_label_sits_above_its_card(gallery: Page) -> None:
    """settings-group: the label is sentence case 16px/700 muted, outside its card with a positive gap, at every text size."""
    _open_page(gallery)
    head = "#demoSettingsHead"
    assert _style(gallery, head, "textTransform") == "none"
    assert _style(gallery, head, "letterSpacing") in ("normal", "0px")
    assert _style(gallery, head, "fontSize") == "16px"
    assert _style(gallery, head, "fontWeight") == "700"
    assert _box(gallery, head)[0] == 36
    # The label is not inside the card it names; groups are about 30px apart.
    assert gallery.locator("#demoSettingsGroup #demoSettingsHead").count() == 0
    assert _box(gallery, "#demoSettingsHead2")[1] - _box(gallery, "#demoSettingsFootnote")[3] == 30
    for root_px in ("16px", "18px", "20px"):
        gallery.evaluate("(px) => { document.documentElement.style.fontSize = px; }", root_px)
        for h, c in (("#demoSettingsHead", "#demoSettingsGroup"), ("#demoSettingsHead2", "#demoSettingsGroup2")):
            gap = _gap(gallery, h, c)
            assert gap >= 4, f"{h} is {gap}px from its card at a {root_px} root"
        assert _lines(gallery, "#demoSettingsSwitchRow .settings-row-label") == 1
    assert_no_horizontal_overflow(gallery)


def check_settings_group_label_clears_aa_on_the_canvas(gallery: Page) -> None:
    """settings-group: the label and the footnote measure at least 4.5:1 on the canvas, light and dark."""
    _open_page(gallery)
    for theme in ("light", "dark"):
        _set_theme(gallery, theme)
        for head in ("#demoSettingsHead", "#demoSettingsHead2", "#demoSettingsFootnote"):
            ratio = _contrast(
                _style(gallery, head, "color"),
                _style(gallery, "#demoSettingsPage", "backgroundColor"),
                _style(gallery, "#demoSettingsPage", "backgroundColor"),
            )
            assert ratio >= 4.5, f"{head} is {ratio:.2f}:1 on the {theme} settings canvas"


def check_settings_group_rows_and_value(gallery: Page) -> None:
    """settings-group: a borderless 20px-radius card inset 20px, 52px rows, separators title-to-edge, a muted unboxed value."""
    _open_page(gallery)
    group = "#demoSettingsGroup"
    left, _, right, _ = _box(gallery, group)
    assert (left, right) == (20, 370), (left, right)
    assert _style(gallery, group, "borderTopLeftRadius") == "20px"
    assert _style(gallery, group, "borderTopWidth") == "0px"
    assert _style(gallery, group, "paddingTop") == "0px"
    assert _style(gallery, group, "overflow") == "hidden"
    box = gallery.locator("#demoSettingsLink").bounding_box()
    assert box is not None and box["height"] >= 52, box
    assert _box(gallery, "#demoSettingsLink .settings-row-icon")[0] == 36
    # Separators: none above the first row; the next one runs from its title
    # (past the glyph) to the inner edge, a glyph-less row's from its label.
    assert gallery.evaluate(
        "() => getComputedStyle(document.querySelector('#demoSettingsLink'), '::before').content"
    ) == "none"
    sep_left, sep_right, sep_h = _separator(gallery, "#demoSettingsLong")
    assert (sep_left, sep_right, sep_h) == (_box(gallery, "#demoSettingsLongLabel")[0], 354, 1), (sep_left, sep_right)
    assert _separator(gallery, "#demoSettingsPlainRow")[:2] == (36, 354)
    assert gallery.evaluate(
        "() => getComputedStyle(document.querySelector('#demoSettingsLong'), '::before').backgroundColor"
    ) == "rgb(216, 222, 228)"
    # Every trailing item ends on the inner edge, symmetric with the left.
    for sel in (
        "#demoSettingsLink .settings-row-chevron",
        "#demoSettingsPick .settings-row-chevron",
        "#demoSettingsSwitch",
        "#demoSettingsNumberRow .settings-row-unit",
        "#demoSettingsSwitch2",
    ):
        assert _box(gallery, sel)[2] == 354, sel
    assert _style(gallery, "#demoSettingsLink .settings-row-icon", "width") == "18px"
    assert _style(gallery, "#demoSettingsLink .settings-row-chevron", "width") == "16px"
    # The value is muted text, never a bordered pill.
    assert _style(gallery, "#demoSettingsValue", "color") == "rgb(101, 109, 118)"
    assert _style(gallery, "#demoSettingsValue", "fontSize") == "14px"
    assert _style(gallery, "#demoSettingsValue", "borderTopWidth") == "0px"
    # A long value ellipsizes first; the label stays whole on one line.
    assert gallery.evaluate(
        "() => { const v = document.querySelector('#demoSettingsLongValue'); return v.scrollWidth > v.clientWidth; }"
    )
    assert gallery.evaluate(
        "() => { const l = document.querySelector('#demoSettingsLongLabel'); return l.scrollWidth <= l.clientWidth; }"
    )
    assert _style(gallery, "#demoSettingsToneValue", "color") == "rgb(125, 78, 0)"  # --attention-text
    # The hint line under a label is muted and single-line.
    assert _style(gallery, "#demoSettingsHint", "color") == "rgb(101, 109, 118)"
    assert _lines(gallery, "#demoSettingsHint") == 1


def check_settings_group_select_is_the_muted_value(gallery: Page) -> None:
    """settings-group: a select in a row is drawn as the value (borderless, muted, full-height target)."""
    _open_page(gallery)
    sel = "#demoSettingsSelect"
    assert _style(gallery, sel, "borderTopWidth") == "0px"
    assert _style(gallery, sel, "backgroundColor") == "rgba(0, 0, 0, 0)"
    assert _style(gallery, sel, "color") == "rgb(101, 109, 118)"
    assert _style(gallery, sel, "fontSize") == "14px"
    assert _style(gallery, sel, "height") == "44px"
    assert _style(gallery, sel, "appearance") == "none"


def check_settings_group_switch_row_toggles_from_the_row(gallery: Page) -> None:
    """settings-group: the switch row is a label, so a tap on its text toggles the switch."""
    _open_page(gallery)
    switch = gallery.locator("#demoSettingsSwitch")
    expect(switch).to_have_attribute("aria-checked", "false")
    expect(switch).to_have_accessible_name("Translate to English Any language in, English out")
    gallery.locator("#demoSettingsSwitchRow .settings-row-label").click()
    expect(gallery.locator("#demoSettingsSwitch")).to_have_attribute("aria-checked", "true")
    gallery.locator("#demoSettingsSwitch").click()
    expect(gallery.locator("#demoSettingsSwitch")).to_have_attribute("aria-checked", "false")


def check_settings_group_number_fields_are_one_shape(gallery: Page) -> None:
    """settings-group: every number field is 80px, 16px text (no iOS zoom), right-aligned figures."""
    for sel in ("#demoSettingsNumber", "#demoSettingsNumber2"):
        assert _style(gallery, sel, "width") == "80px", sel
        assert _style(gallery, sel, "fontSize") == "16px", sel
        assert _style(gallery, sel, "textAlign") == "right", sel
        assert _style(gallery, sel, "fontVariantNumeric") == "tabular-nums", sel
        # --control-border is drawn as an inset ring, not a border (the border is the transparent band).
        assert _style(gallery, sel, "boxShadow") == "rgb(129, 139, 152) 0px 0px 0px 1px inset", sel
    assert _style(gallery, "#demoSettingsNumberRow .settings-row-unit", "color") == "rgb(101, 109, 118)"


def check_settings_group_number_field_meets_the_hit_floor(gallery: Page) -> None:
    """settings-group: the number field's box is 44px at a fine and a coarse pointer, its visible control 36px."""
    _assert_hit_floor_at_both_pointers(gallery, ("#demoSettingsNumber", "#demoSettingsNumber2"), _open_page)


def check_settings_group_sheet_fits_both_phone_heights(gallery: Page) -> None:
    """settings-group: a detail sheet fits the viewport at 844 and 664, title and Done pinned, the body scrolling."""
    for height in (844, 664):
        _open_page(gallery, {"width": 390, "height": height})
        gallery.locator("#demoSettingsLink").click()
        expect(gallery.locator("#demoSettingsSheet")).to_be_visible()
        top, bottom = _box(gallery, "#demoSettingsSheet")[1::2]
        assert top >= 0 and bottom <= height, (height, top, bottom)
        assert gallery.evaluate(
            "() => { const b = document.querySelector('#demoSettingsSheetBody'); return b.scrollHeight > b.clientHeight; }"
        ), f"the sheet body does not scroll at {height}"
        gallery.evaluate("() => { document.querySelector('#demoSettingsSheetBody').scrollTop = 1e6; }")
        for sel in ("#demoSettingsSheetClose", "#demoSettingsSheetDone"):
            s_top, s_bottom = _box(gallery, sel)[1::2]
            assert s_top >= top and s_bottom <= bottom, (height, sel, s_top, s_bottom)
        expect(gallery.locator("#demoSettingsSheetDone")).to_be_in_viewport(ratio=1)
        expect(gallery.locator("#demoSettingsSheetClose")).to_be_in_viewport(ratio=1)
        gallery.locator("#demoSettingsSheetDone").click()
        expect(gallery.locator("#demoSettingsSheet")).to_be_hidden()
        gallery.locator("#demoSettingsClose").click()


def check_settings_group_sheet_body_clears_header_and_footer(gallery: Page) -> None:
    """settings-group: a sheet's body clears its title and Done's divider by the spacing step, populated and empty, both themes."""
    _open_page(gallery)
    gallery.locator("#demoSettingsLink").click()
    expect(gallery.locator("#demoSettingsSheet")).to_be_visible()
    body = gallery.locator("#demoSettingsSheetBody")
    edges = {"header": gallery.locator("#demoSettingsSheet .detail-header"), "footer": gallery.locator("#demoSettingsSheet .detail-actions")}
    for theme in ("light", "dark"):
        _set_theme(gallery, theme)
        assert_clearances(body, **edges)
    # The empty state: a lone control is the body's only child, as in an empty list.
    gallery.evaluate(
        "() => { const b = document.querySelector('#demoSettingsSheetBody'), n = document.createElement('button');"
        " n.type = 'button'; n.className = 'button-tint'; n.textContent = '+ New'; b.replaceChildren(n); }"
    )
    for theme in ("light", "dark"):
        _set_theme(gallery, theme)
        assert_clearances(body, **edges)


def _corner_radii(page: Page, selector: str) -> tuple[str, str, str, str]:
    """A row's (top-left, top-right, bottom-right, bottom-left) corner radii."""
    r = page.evaluate(
        "(s) => { const c = getComputedStyle(document.querySelector(s));"
        " return [c.borderTopLeftRadius, c.borderTopRightRadius, c.borderBottomRightRadius, c.borderBottomLeftRadius]; }",
        selector,
    )
    return r[0], r[1], r[2], r[3]


_ONE_ROW_GROUP = (
    '<section class="card settings-group" id="probeSingleGroup">'
    '<button type="button" class="settings-row" id="probeSingleRow">'
    '<span class="settings-row-label">Only row</span></button></section>'
)


def _separator_fills(page: Page, selector: str) -> tuple[str, str, str]:
    """The ::before separator fill of a row, of the row after it and of the row after that ("" = no row)."""
    r = page.evaluate(
        "(s) => { let e = document.querySelector(s); const out = [];"
        " for (let i = 0; i < 3; i++) { out.push(e ? getComputedStyle(e, '::before').backgroundColor : ''); e = e && e.nextElementSibling; }"
        " return out; }",
        selector,
    )
    return r[0], r[1], r[2]


def check_settings_group_edge_rows_follow_the_card_corners(gallery: Page) -> None:
    """settings-group: a focused first, last or only row takes the card's 20px corners on its outer edge, so its ring is not cut; middle rows stay square. A focused row's ring is also never crossed by a separator, its own or the next row's."""
    square, round_ = "0px", "20px"
    for theme in ("light", "dark"):
        for viewport in (_PHONE, {"width": 1440, "height": 900}):
            _set_theme(gallery, theme)
            _open_page(gallery, viewport)
            gallery.evaluate(
                "(h) => { document.querySelector('#probeSingleGroup')?.remove();"
                " document.querySelector('#demoSettings').insertAdjacentHTML('beforeend', h); }",
                _ONE_ROW_GROUP,
            )
            where = (theme, viewport["width"])
            assert _corner_radii(gallery, "#demoSettingsLink") == (round_, round_, square, square), where
            assert _corner_radii(gallery, "#demoSettingsLong") == (square,) * 4, where
            assert _corner_radii(gallery, "#demoSettingsTone") == (square, square, round_, round_), where
            assert _corner_radii(gallery, "#probeSingleRow") == (round_,) * 4, where
            # The ring the row draws is the one a keyboard user sees, on the edge rows too.
            clear = "rgba(0, 0, 0, 0)"
            for sel in ("#demoSettingsLink", "#demoSettingsLong", "#demoSettingsTone", "#probeSingleRow"):
                gallery.evaluate("() => document.activeElement.blur()")
                resting = _separator_fills(gallery, sel)
                gallery.locator(sel).focus()
                gallery.keyboard.press("Shift+Tab")
                gallery.keyboard.press("Tab")
                assert gallery.evaluate("(s) => document.querySelector(s).matches(':focus-visible')", sel), (sel, where)
                assert _style(gallery, sel, "outlineStyle") == "solid", (sel, where)
                assert _style(gallery, sel, "outlineOffset") == "-2px", (sel, where)
                # The 1px separator paints over the ring's 2px band, so the row's own and the next row's are hidden while it shows.
                own, nxt, after = _separator_fills(gallery, sel)
                assert own in ("", clear) and nxt in ("", clear), (sel, where, own, nxt)
                # Every separator not touching the ring is unchanged from its unfocused look.
                assert after == resting[2], (sel, where, after, resting[2])
                if sel == "#demoSettingsLong":
                    assert resting[0] != clear and resting[1] != clear, (sel, where, resting)
            gallery.locator("#demoSettingsClose").click()


def check_settings_group_hidden_edge_row_hands_the_corners_on(gallery: Page) -> None:
    """settings-group: a `hidden` first or last row is skipped, so the visible edge row takes the corners."""
    _open_page(gallery)
    square, round_ = "0px", "20px"
    gallery.evaluate("() => { document.querySelector('#demoSettingsTone').hidden = true; }")
    assert _corner_radii(gallery, "#demoSettingsNumberRow") == (square, square, round_, round_)
    gallery.evaluate(
        "() => { document.querySelector('#demoSettingsTone').hidden = false;"
        " document.querySelector('#demoSettingsLink').hidden = true; }"
    )
    assert _corner_radii(gallery, "#demoSettingsLong") == (round_, round_, square, square)
    assert _corner_radii(gallery, "#demoSettingsTone") == (square, square, round_, round_)


def check_settings_group_dark(gallery: Page) -> None:
    """settings-group: the dark theme re-skins label, value, separator, canvas and field from the tokens."""
    _set_theme(gallery, "dark")
    _open_page(gallery)
    assert _style(gallery, "#demoSettingsValue", "color") == "rgb(125, 133, 144)"
    assert gallery.evaluate(
        "() => getComputedStyle(document.querySelector('#demoSettingsLong'), '::before').backgroundColor"
    ) == "rgb(33, 38, 45)"
    assert _style(gallery, "#demoSettingsGroup", "backgroundColor") == "rgb(22, 27, 34)"
    # The canvas sits a step under the cards: the app canvas in dark.
    assert _style(gallery, "#demoSettingsPage", "backgroundColor") == "rgb(13, 17, 23)"
    assert _style(gallery, ".settings-page-head", "backgroundColor") == "rgb(13, 17, 23)"
    assert _style(gallery, "#demoSettingsNumber", "backgroundColor") == "rgb(33, 38, 45)"
    assert _style(gallery, "#demoSettingsToneValue", "color") == "rgb(227, 179, 65)"


_CHECKS = (
    check_settings_group_page_fills_the_phone,
    check_settings_group_page_is_a_centred_column_on_desktop,
    check_settings_group_label_sits_above_its_card,
    check_settings_group_label_clears_aa_on_the_canvas,
    check_settings_group_rows_and_value,
    check_settings_group_select_is_the_muted_value,
    check_settings_group_switch_row_toggles_from_the_row,
    check_settings_group_number_fields_are_one_shape,
    check_settings_group_number_field_meets_the_hit_floor,
    check_settings_group_sheet_fits_both_phone_heights,
    check_settings_group_sheet_body_clears_header_and_footer,
    check_settings_group_edge_rows_follow_the_card_corners,
    check_settings_group_hidden_edge_row_hands_the_corners_on,
    check_select_native_meets_the_hit_floor,
    check_settings_group_dark,
)


def run_settings_group_cases(c: Cases, new_gallery: Callable[[], AbstractContextManager[Page]]) -> None:
    """Run every settings-group check as its own case, each on a freshly loaded gallery."""
    for check in _CHECKS:
        with c.case(check.__name__.removeprefix("check_")), new_gallery() as gallery:
            check(gallery)
