"""Checks for the vendored data structure rows and their sheet, on phone and desktop in both themes.

`test_vendored_components.py` runs them as cases on the gallery, whose
`demo-structure.js` renders a linked, an unlinked and an unread database.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page, expect

from tests.e2e._cases import Cases
from tests.e2e._color_assertions import contrast, set_theme, style

_SHEET = ".data-structure-sheet"
_BODY = f"{_SHEET} .schema-body"
_VIEWPORTS = {"phone": {"width": 390, "height": 844}, "desktop": {"width": 1280, "height": 900}}


def _open(gallery: Page, theme: str, viewport: str, label: str) -> None:
    gallery.set_viewport_size(_VIEWPORTS[viewport])  # type: ignore[arg-type]
    set_theme(gallery, theme)
    gallery.click("#openSettingsPage")
    rows = gallery.locator("#demoStructure .data-structure-row")
    expect(rows).to_have_count(3)
    rows.filter(has_text=label).click()
    expect(gallery.locator(_SHEET)).to_be_visible()


def _box(name: str) -> str:
    return f'{_SHEET} .schema-box[data-table="{name}"]'


def _fits(gallery: Page) -> None:
    """Nothing runs past the sheet sideways, and the sheet fits the screen."""
    assert gallery.evaluate(f"(b => b.scrollWidth <= b.clientWidth)(document.querySelector('{_BODY}'))")
    header = f"document.querySelector('{_SHEET} .schema-header')"
    assert gallery.evaluate(f"(h => h.scrollWidth <= h.clientWidth)({header})")
    box = gallery.locator(_SHEET).bounding_box()
    size = gallery.viewport_size
    assert box and size
    assert box["x"] >= 0 and box["x"] + box["width"] <= size["width"]
    assert box["y"] >= 0 and box["y"] + box["height"] <= size["height"]
    # The card fills the sheet, whatever height the app gives its sheets.
    card = gallery.locator(f"{_SHEET} > .detail-card").bounding_box()
    assert card and abs(card["height"] - box["height"]) <= 1


def check_step_from_table_to_neighbour(gallery: Page, theme: str, viewport: str) -> None:
    """The diagram draws both kinds of link, and a table opens on its direct neighbours."""
    _open(gallery, theme, viewport, "Shop")
    sheet = gallery.locator(_SHEET)
    expect(sheet.locator(".schema-row")).to_have_count(7)
    _fits(gallery)
    gallery.click(f'{_SHEET} [data-view="diagram"]')
    expect(sheet.locator(".schema-box")).to_have_count(7)
    _fits(gallery)
    declared, inferred = (
        style(gallery, f'{_SHEET} .schema-edge[data-kind="{kind}"] .schema-line', "strokeDasharray")
        for kind in ("declared", "inferred")
    )
    assert declared == "none" and inferred == "5px, 4px"
    expect(sheet.locator(".schema-legend-item")).to_have_text(["Declared link", "Inferred from a column name"])

    card = style(gallery, f"{_SHEET} .detail-card", "backgroundColor")
    assert contrast(style(gallery, f"{_SHEET} .schema-line", "stroke"), card, card) >= 3
    assert contrast(style(gallery, f"{_box('products')} .schema-box-name", "color"), card, card) >= 4.5
    bounds = gallery.locator(_box("products")).bounding_box()
    assert bounds and bounds["height"] >= 44 and bounds["width"] >= 44

    gallery.click(_box("products"))
    title = sheet.locator(".schema-title")
    expect(title).to_have_text("products")
    expect(title).to_be_focused()
    expect(sheet.locator(".schema-box-name")).to_have_text(["categories", "products", "order_items"])
    expect(sheet.locator(_box("products").removeprefix(_SHEET))).to_be_disabled()
    expect(sheet.locator(".schema-link .schema-row-note").first).to_contain_text("Inferred from the column name")
    expect(sheet.locator(".schema-body")).to_contain_text("products_title")
    _fits(gallery)

    gallery.click(_box("order_items"))
    expect(title).to_have_text("order_items")
    expect(sheet.locator(".schema-box-name")).to_have_text(["orders", "products", "order_items"])
    gallery.click(f"{_SHEET} .schema-back")
    expect(title).to_have_text("Shop")
    expect(sheet.locator(".schema-box")).to_have_count(7)


def check_copy_mermaid_copies_what_is_shown(gallery: Page, theme: str, viewport: str) -> None:
    """Copy Mermaid gives the whole database, or the open table's own links."""
    _open(gallery, theme, viewport, "Shop")
    gallery.click(f"{_SHEET} .schema-copy")
    expect(gallery.locator(f"{_SHEET} .schema-status")).to_have_text("Mermaid copied")
    copied = gallery.evaluate("document.getElementById('demoStructure').dataset.copied")
    assert copied.startswith("erDiagram\n") and "sales_by_day" in copied
    gallery.click(f'{_SHEET} .schema-row[data-table="orders"]')
    expect(gallery.locator(f"{_SHEET} .schema-status")).to_have_text("")
    gallery.click(f"{_SHEET} .schema-copy")
    expect(gallery.locator(f"{_SHEET} .schema-status")).to_have_text("Mermaid copied")
    copied = gallery.evaluate("document.getElementById('demoStructure').dataset.copied")
    assert '"customers" ||--o{ "orders" : "customer_id"' in copied and "sales_by_day" not in copied


def check_unlinked_and_unknown_are_not_the_same(gallery: Page, theme: str, viewport: str) -> None:
    """A database with no link says so; one that was not read shows its reason and no table."""
    _open(gallery, theme, viewport, "Notes")
    sheet = gallery.locator(_SHEET)
    expect(sheet.locator(".schema-row")).to_have_count(2)
    expect(sheet.locator(".schema-body")).to_contain_text("No links between these tables")
    gallery.click(f"{_SHEET} .schema-done")
    expect(sheet).to_be_hidden()

    row = gallery.locator("#demoStructure .data-structure-row").filter(has_text="Archive")
    expect(row).to_contain_text("Unknown")
    row.click()
    expect(sheet.locator(".schema-body")).to_contain_text("does not exist yet, or was moved")
    expect(sheet.locator(".schema-retry")).to_be_visible()
    for absent in (".schema-row", ".schema-box"):
        expect(sheet.locator(absent)).to_have_count(0)
    expect(sheet.locator(".schema-tools")).to_be_hidden()
    _fits(gallery)


def run_data_structure_cases(c: Cases, new_gallery: Callable[[], AbstractContextManager[Page]]) -> None:
    """Run each check on both viewports in both themes as its own case."""
    for viewport in _VIEWPORTS:
        for theme in ("light", "dark"):
            for check in (
                check_step_from_table_to_neighbour,
                check_copy_mermaid_copies_what_is_shown,
                check_unlinked_and_unknown_are_not_the_same,
            ):
                with c.case(f"data_structure_{check.__name__}[{viewport}-{theme}]"), new_gallery() as gallery:
                    check(gallery, theme, viewport)
