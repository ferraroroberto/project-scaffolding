"""Checks for the vendored Google connection row and its sheet, in both themes.

`test_vendored_components.py` runs them as cases on the gallery, whose
`demo-google.js` renders one row per state from stubbed answers.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page, expect

from tests.e2e._cases import Cases
from tests.e2e._color_assertions import contrast, rgba, set_theme, style

_GROUP = "#demoGoogle"
_SHEET = ".google-connection-sheet"
# The status colours' `*-text` per theme (design.md, design.dark.md).
_TONE_TEXT = {
    "light": {"attention": "rgb(125, 78, 0)", "danger": "rgb(164, 14, 38)"},
    "dark": {"attention": "rgb(227, 179, 65)", "danger": "rgb(255, 123, 114)"},
}


def _row(state: str) -> str:
    return f'{_GROUP} .google-connection-row[data-state="{state}"]'


def _over(tint: str, card: str) -> str:
    """The opaque colour a translucent tint paints on the card."""
    r, g, b, a = rgba(tint)
    back = rgba(card)
    mixed = [round(a * fg + (1 - a) * bg) for fg, bg in zip((r, g, b), back[:3], strict=True)]
    return f"rgb({mixed[0]}, {mixed[1]}, {mixed[2]})"


def check_row_per_state(gallery: Page, theme: str) -> None:
    """One row per state: connected a plain value, each exception its own chip."""
    set_theme(gallery, theme)
    gallery.click("#openSettingsPage")
    expect(gallery.locator(f"{_GROUP} .google-connection-row")).to_have_count(4)
    expect(gallery.locator(f"{_row('connected')} .settings-row-value")).to_have_text("Connected")
    expect(gallery.locator(f"{_row('connected')} .google-connection-chip")).to_have_count(0)
    for state, word in (("missing", "Missing"), ("expired", "Expired"), ("unknown", "Unknown")):
        expect(gallery.locator(f"{_row(state)} .google-connection-chip")).to_have_text(word)
        expect(gallery.locator(_row(state))).not_to_contain_text("Connected")

    for state, tone in (("missing", "attention"), ("expired", "danger")):
        assert style(gallery, f"{_row(state)} .google-connection-chip", "color") == _TONE_TEXT[theme][tone]
    card = style(gallery, "#demoGoogle", "backgroundColor")
    for state in ("missing", "expired", "unknown"):
        chip_selector = f"{_row(state)} .google-connection-chip"
        text, tint = style(gallery, chip_selector, "color"), style(gallery, chip_selector, "backgroundColor")
        assert contrast(text, _over(tint, card), card) >= 4.5, (state, text, tint)
    neutral = f"{_row('unknown')} .google-connection-chip"
    assert style(gallery, neutral, "color") == style(gallery, _row("unknown"), "color")  # ink
    assert style(gallery, neutral, "borderTopLeftRadius") == "9999px"
    assert style(gallery, neutral, "fontSize") == "12px"
    # The chip ends on the chevron, as every trailing item does.
    chip = gallery.locator(neutral).bounding_box()
    chevron = gallery.locator(f"{_row('unknown')} .settings-row-chevron").bounding_box()
    assert chip and chevron and chevron["x"] - (chip["x"] + chip["width"]) == 12


def check_sheet_says_how_to_reconnect_only_when_not_connected(gallery: Page, theme: str) -> None:
    """The sheet shows the account, scopes and last use; the command only for an exception."""
    set_theme(gallery, theme)
    gallery.click("#openSettingsPage")
    sheet, fix = gallery.locator(_SHEET), gallery.locator(f"{_SHEET} .google-connection-fix")

    gallery.click(_row("connected"))
    expect(sheet).to_be_visible()
    for field, want in (
        ("account", "s***e@example.com"), ("scopes", "gmail.readonly"), ("lastUsed", "2026-11-30 09:15"),
    ):
        expect(sheet.locator(f'[data-field="{field}"]')).to_have_text(want)
    # Each value starts beside its key: one column, a short gap after the longest key.
    gaps = sheet.evaluate("""(el) => [...el.querySelectorAll('.settings-sheet-body > .row')].map((row) => {
      const [key, value] = [...row.children].map((cell) => {
        const range = document.createRange();
        range.selectNodeContents(cell);
        return range.getBoundingClientRect();
      });
      return value.left - key.right;
    })""")
    assert len(gaps) == 4 and 0 < min(gaps) <= 16, f"key to value gaps: {gaps}"
    expect(fix).to_be_hidden()
    gallery.click(f"{_SHEET} .google-connection-done")
    expect(sheet).to_be_hidden()

    gallery.click(_row("unknown"))
    expect(sheet.locator(".google-connection-status")).to_have_text("Unknown")
    expect(sheet.locator('[data-field="account"]')).to_have_text("Not known")
    expect(fix).to_be_visible()
    command = f"{_SHEET} .google-connection-command"
    expect(gallery.locator(command)).to_contain_text("python -m src.google_oauth")
    card = style(gallery, f"{_SHEET} .detail-card", "backgroundColor")
    note = style(gallery, f"{_SHEET} .google-connection-note", "color")
    assert contrast(note, card, card) >= 4.5
    box = gallery.locator(command).bounding_box()
    assert box
    assert gallery.evaluate(f"document.querySelector('{command}').scrollWidth") <= box["width"] + 1
    gallery.click(f"{_SHEET} .google-connection-close")
    expect(sheet).to_be_hidden()


def run_google_connection_cases(c: Cases, new_gallery: Callable[[], AbstractContextManager[Page]]) -> None:
    """Run each check in both themes as its own case."""
    for theme in ("light", "dark"):
        with c.case(f"google_connection_row_per_state[{theme}]"), new_gallery() as gallery:
            check_row_per_state(gallery, theme)
        with c.case(f"google_connection_sheet[{theme}]"), new_gallery() as gallery:
            check_sheet_says_how_to_reconnect_only_when_not_connected(gallery, theme)
