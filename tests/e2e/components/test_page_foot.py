"""Checks for the page-foot restart readout's hit area.

The readout's touch target is a `::after` that must reach the fleet minimum
without ever extending the document (an app whose footer sits flush at the
window bottom, `margin-block-end: 0`, must not gain page scroll) and without
covering the control that ends the content above it. Each case opens a fresh
browser context.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page, Playwright

from tests.e2e._cases import cases
from tests.e2e._geometry import effective_rect

_VENDORED = "/_vendored"
_FLUSH_PAGE = """<!doctype html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="{base}/page-foot/page-foot.css">
<link rel="stylesheet" href="{base}/page-foot/restart-sheet.css">
<style>
  html, body {{ margin: 0; }}
  .app {{ display: flex; flex-direction: column; min-height: 100vh; }}
  .app > main {{ flex: 1; }}
  .page-foot {{ margin-block-end: 0; }}
</style></head>
<body><div class="app">
<main>Content</main>
<footer class="page-foot"><p class="page-foot-restart" id="readout">Build: abc1234</p></footer>
</div></body></html>"""


def check_flush_footer_hit_area_adds_no_page_scroll(page: Page, static_server: str) -> None:
    """A footer flush at the window bottom keeps the page unscrollable, target still 44px."""
    page.set_content(_FLUSH_PAGE.format(base=f"{static_server}{_VENDORED}"))
    page.wait_for_function("document.fonts.status === 'loaded'")
    page.wait_for_function(
        "getComputedStyle(document.querySelector('.page-foot-restart'), '::after').position === 'absolute'"
    )
    scroll = page.evaluate(
        "({ doc: document.documentElement.scrollHeight, view: window.innerHeight })"
    )
    assert scroll["doc"] <= scroll["view"], f"the hit area added page scroll: {scroll}"
    rect = effective_rect(page.locator("#readout")).effective
    assert rect.height >= 44, f"the readout's tap target shrank to {rect.height}px"
    assert rect.bottom <= scroll["view"], "the hit area extends below the window"


# The last card ends in a full-width 44px row button, flush inside its 1px
# border, in a column that spaces its children by the fleet `--gap`. The sheet
# links are the vendored ones and the tokens the gallery's defaults.
_CARD_END_PAGE = """<!doctype html>
<html data-textsize="{textsize}"><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="{base}/demo-tokens.css">
<link rel="stylesheet" href="{base}/text-size/text-size.css">
<link rel="stylesheet" href="{base}/card/card.css">
<link rel="stylesheet" href="{base}/page-foot/page-foot.css">
<link rel="stylesheet" href="{base}/page-foot/restart-sheet.css">
<style>
  .app {{ display: flex; flex-direction: column; gap: var(--gap); }}
  #lastCard {{ padding: 0; }}
  #last {{ display: block; width: 100%; height: 44px; border: 0; }}
</style></head>
<body><div class="app">
<section class="card" id="lastCard"><button id="last">End</button></section>
<footer class="page-foot" id="foot"><p class="{readout_class}" id="readout">Build: abc1234</p></footer>
</div></body></html>"""

_TEXT_SIZES = ("small", "default", "large")

# Nothing but the footer's own margin between the button and the readout: no
# card border, no column gap, and block flow so the <p> margin collapses into
# it. An app that zeroes the footer's top margin still gets the reserved one.
_FLUSH_CONTROL_CSS = (
    ".app { display: block } #lastCard { border: 0; margin: 0 } .page-foot { margin-top: 0 }"
)


def _open_card_end(page: Page, static_server: str, textsize: str, readout_class: str) -> None:
    page.set_content(
        _CARD_END_PAGE.format(
            base=f"{static_server}{_VENDORED}", textsize=textsize, readout_class=readout_class
        )
    )
    page.wait_for_function("document.fonts.status === 'loaded'")
    page.wait_for_function(
        "getComputedStyle(document.querySelector('#foot')).textAlign === 'center'"
        " && getComputedStyle(document.querySelector('#lastCard')).borderTopWidth === '1px'"
    )


def check_hit_area_clears_the_control_above(
    page: Page, static_server: str, textsize: str, app_css: str = ""
) -> None:
    """The tappable readout's effective target stays below the button ending the last card."""
    _open_card_end(page, static_server, textsize, "page-foot-restart")
    if app_css:
        page.add_style_tag(content=app_css)
    button = effective_rect(page.locator("#last")).effective
    readout = effective_rect(page.locator("#readout")).effective
    assert button.height == 44, f"the fixture's button is {button.height}px, not 44px"
    assert readout.height >= 44, f"the readout's tap target is only {readout.height}px"
    assert readout.top >= button.bottom, (
        f"the readout's tap target overlaps the control above by {button.bottom - readout.top:.4f}px"
    )


def check_plain_readout_keeps_the_footer_margin(page: Page, static_server: str) -> None:
    """With no restart route the readout is plain text and the footer keeps its 16px margin."""
    _open_card_end(page, static_server, "default", "")
    margin = page.evaluate("getComputedStyle(document.querySelector('#foot')).marginTop")
    assert margin == "16px", f"a footer without a restart route moved: margin-top {margin}"


def test_restart_readout_hit_area(
    new_page: Callable[..., AbstractContextManager[Page]],
    static_server: str,
    playwright: Playwright,
) -> None:
    """No added page scroll, and no overlap with the control above on both projections."""
    with cases() as c:
        with c.case("flush_footer_adds_no_page_scroll"), new_page() as page:
            check_flush_footer_hit_area_adds_no_page_scroll(page, static_server)
        for engine, device in (("webkit", "iPhone 14"), ("chromium", "Desktop Chrome")):
            browser = getattr(playwright, engine).launch()
            try:
                # browser-per-iteration-exempt: two passes, one per engine; a context cannot span browsers
                context = browser.new_context(**playwright.devices[device])
                page = context.new_page()
                for textsize in _TEXT_SIZES:
                    with c.case(f"clears_control_above[{engine}-{textsize}]"):
                        check_hit_area_clears_the_control_above(page, static_server, textsize)
                for textsize in ("default", "large"):
                    with c.case(f"clears_control_above[{engine}-{textsize}-flush]"):
                        check_hit_area_clears_the_control_above(
                            page, static_server, textsize, _FLUSH_CONTROL_CSS
                        )
                with c.case(f"plain_readout_keeps_margin[{engine}]"):
                    check_plain_readout_keeps_the_footer_margin(page, static_server)
            finally:
                browser.close()
