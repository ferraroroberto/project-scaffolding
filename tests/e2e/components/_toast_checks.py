"""Toast checks: the page and sheet toast contracts, and that the toast family sits centred.

Centring means the box on the page or sheet, and the message in the box. Left and right gaps are compared for the page toast, a sheet's toast and the two
persistent prompts, at phone and desktop width, in both themes, with a short, a
long and an unbroken message. The probe page loads no `box-sizing` reset, so the
toast stylesheets are held to centring on their own. The startup prompt is built
by the real vendored `startup-update.js`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page, expect

from tests.e2e._cases import Cases
from tests.e2e._color_assertions import set_theme as _set_theme
from tests.e2e._color_assertions import style as _style

_VENDORED = "/_vendored"
_TOLERANCE_PX = 1.0
_VIEWPORTS = {"phone": {"width": 390, "height": 800}, "desktop": {"width": 1280, "height": 900}}
_MESSAGES = {
    "short": "Saved",
    "long": "Not updated automatically. The checkout has uncommitted changes. "
            "No pull offered. 3 commits waiting on main.",
    "unbroken": "Pull failed: " + "some_very_long_unbroken_token_" * 4,
}

_PAGE = """<!doctype html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="{base}/shell/tokens/tokens.css">
<link rel="stylesheet" href="{base}/controls/button/button.css">
<link rel="stylesheet" href="{base}/controls/icon-button/icon-button.css">
<link rel="stylesheet" href="{base}/surfaces/modal/modal.css">
<link rel="stylesheet" href="{base}/surfaces/toast/toast.css">
<link rel="stylesheet" href="{base}/shell/build-watch/build-watch.css">
</head><body>
<dialog class="detail-dialog" id="sheet"><div class="detail-card">
<p>Sheet body</p>
<div class="detail-actions">
<div class="sheet-toast" id="sheetToast" hidden></div>
<button type="button" class="button-primary">Save</button>
</div></div></dialog>
<script type="module">
import {{ showToast, hideToast }} from "{base}/surfaces/toast/toast.js";
import {{ initStartupUpdate }} from "{base}/shell/page-foot/startup-update.js";
window.toasts = {{ showToast, hideToast, initStartupUpdate }};
</script></body></html>"""

# Gaps of `inner` inside `outer`; a null `outer` is the viewport.
_GAPS = """([inner, outer]) => {
  const i = document.querySelector(inner).getBoundingClientRect();
  const o = outer ? document.querySelector(outer).getBoundingClientRect()
                  : { left: 0, right: document.documentElement.clientWidth };
  return { left: i.left - o.left, right: o.right - i.right };
}"""


def check_toast_contract(gallery: Page) -> None:
    """toast: nav-bar glass, centred above the nav, one line; only an error tints, never green."""
    gallery.click("#demoToastShow")
    toast = gallery.locator("#toast")
    expect(toast).to_be_visible()
    expect(toast).to_have_attribute("role", "status")
    expect(toast).to_have_attribute("aria-live", "polite")
    assert _style(gallery, "#toast", "position") == "fixed"
    # The nav-bar glass (--tabbar-bg), not a solid block and not a status colour.
    assert _style(gallery, "#toast", "backgroundColor") == "rgba(255, 255, 255, 0.62)"
    assert "blur(20px)" in _style(gallery, "#toast", "backdropFilter")
    assert _style(gallery, "#toast", "color") == "rgb(31, 35, 40)"
    assert _style(gallery, "#toast", "fontWeight") == "700"
    assert _style(gallery, "#toast", "textAlign") == "center"
    assert _style(gallery, "#toast", "borderRadius") == "12px"
    # 8px above the nav: nav height 61 + 2 x margin 21 + 8, with no safe-area inset here.
    assert _style(gallery, "#toast", "bottom") == "111px"
    geo = gallery.evaluate(
        "() => { const r = document.getElementById('toast').getBoundingClientRect();"
        " return { mid: (r.left + r.right) / 2, vw: innerWidth, w: r.width, h: r.height }; }"
    )
    assert abs(geo["mid"] - geo["vw"] / 2) <= 1, geo  # centred
    assert geo["w"] <= 560 and geo["h"] < 60, geo  # max-content: one line, bounded
    # Only a real error tints, and it interrupts.
    gallery.click("#demoToastError")
    expect(toast).to_have_attribute("aria-live", "assertive")
    assert _style(gallery, "#toast", "borderTopColor") == "rgb(207, 34, 46)"
    assert _style(gallery, "#toast", "color") == "rgb(255, 255, 255)"
    assert _style(gallery, "#toast", "backgroundColor") != "rgba(255, 255, 255, 0.62)"
    # The next neutral toast drops the tint again.
    gallery.click("#demoToastShow")
    assert _style(gallery, "#toast", "backgroundColor") == "rgba(255, 255, 255, 0.62)"
    # opts.icon draws the sprite glyph before the text, as nodes, and the text stays plain.
    gallery.click("#demoToastIcon")
    expect(toast.locator("svg.icon use")).to_have_attribute("href", "#i-copy")
    expect(toast).to_have_text("Link copied")
    gallery.click("#demoToastShow")
    expect(toast.locator("svg")).to_have_count(0)
    # opts.action: one tracked button on the same row; a tap runs it and hides the toast.
    gallery.click("#demoToastAction")
    action = toast.locator("button.toast-action")
    expect(action).to_have_text("Undo")
    expect(action).to_have_attribute("data-track", "toast.action")
    assert _style(gallery, "#toast", "display") == "flex"
    geo = gallery.evaluate(
        "() => { const t = document.querySelector('#toast .toast-text').getBoundingClientRect();"
        " const b = document.querySelector('#toast .toast-action').getBoundingClientRect();"
        " return { tmid: (t.top + t.bottom) / 2, bmid: (b.top + b.bottom) / 2, h: b.height }; }"
    )
    assert abs(geo["tmid"] - geo["bmid"]) <= 1 and geo["h"] >= 44, geo  # one row, a 44px target
    action.click()
    expect(gallery.locator("#demoToastUndone")).to_be_visible()
    expect(toast).to_be_hidden()
    # The next plain toast drops the action again.
    gallery.click("#demoToastShow")
    expect(toast.locator("button")).to_have_count(0)
    assert _style(gallery, "#toast", "display") == "block"
    # Dark: the same glass over the dark nav-bar fill.
    _set_theme(gallery, "dark")
    assert _style(gallery, "#toast", "backgroundColor") == "rgba(42, 45, 52, 0.55)"
    assert _style(gallery, "#toast", "color") == "rgb(230, 237, 243)"


def check_sheet_toast_contract(gallery: Page) -> None:
    """opts.host: the toast inside an open modal sheet rides above its footer, visible over the top layer."""
    gallery.click("#openModalBtn")
    expect(gallery.locator("#demoDialog")).to_be_visible()
    gallery.evaluate(
        "async () => { const m = await import('../surfaces/toast/toast.js');"
        " m.showToast('Sent', 'error', { ms: 0, host: document.getElementById('demoSheetToast') }); }"
    )
    sheet = gallery.locator("#demoSheetToast")
    expect(sheet).to_be_visible()
    expect(sheet).to_have_class("sheet-toast error")
    expect(sheet).to_have_attribute("aria-live", "assertive")
    # The page's own toast is untouched: the sheet carries its own.
    expect(gallery.locator("#toast")).to_have_count(0)
    assert _style(gallery, "#demoSheetToast", "position") == "absolute"
    assert "blur(20px)" in _style(gallery, "#demoSheetToast", "backdropFilter")
    geo = gallery.evaluate(
        "() => { const t = document.getElementById('demoSheetToast').getBoundingClientRect();"
        " const f = document.querySelector('#demoDialog .detail-actions').getBoundingClientRect();"
        " return { gap: f.top - t.bottom, mid: (t.left + t.right) / 2, fmid: (f.left + f.right) / 2 }; }"
    )
    assert abs(geo["gap"] - 8) <= 1, geo  # 8px above the footer
    assert abs(geo["mid"] - geo["fmid"]) <= 1, geo  # centred over it
    gallery.evaluate(
        "async () => { const m = await import('../surfaces/toast/toast.js');"
        " m.hideToast(document.getElementById('demoSheetToast')); }"
    )
    expect(sheet).to_be_hidden()


# ---------------------------------------------------------------------- dark


def _assert_centred(page: Page, inner: str, outer: str | None, what: str) -> None:
    gaps = page.evaluate(_GAPS, [inner, outer])
    assert gaps["left"] >= 0 and gaps["right"] >= 0, f"{what} overflows: {gaps}"
    assert abs(gaps["left"] - gaps["right"]) <= _TOLERANCE_PX, f"{what} is off-centre: {gaps}"


def _open(page: Page, static_server: str, theme: str) -> None:
    url = f"{static_server}/toast-centring-probe.html"
    html = _PAGE.format(base=f"{static_server}{_VENDORED}")
    page.route(url, lambda route: route.fulfill(body=html, content_type="text/html"))
    page.goto(url)
    page.wait_for_function("window.toasts && document.fonts.status === 'loaded'")
    page.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", theme)


def check_page_and_sheet_toast(page: Page, message: str) -> None:
    """A routine toast, plain and with its action, on the page and inside a sheet."""
    page.evaluate("(m) => window.toasts.showToast(m, undefined, { ms: 0 })", message)
    _assert_centred(page, "#toast", None, "the page toast")
    _assert_centred(page, "#toast .toast-text", "#toast", "the page toast's message")
    page.evaluate(
        "(m) => window.toasts.showToast(m, undefined, { ms: 0, action: { label: 'Undo', onClick() {} } })",
        message,
    )
    _assert_centred(page, "#toast", None, "the page toast with an action")
    page.evaluate("window.toasts.hideToast()")
    page.evaluate(
        "(m) => { document.getElementById('sheet').showModal();"
        " window.toasts.showToast(m, undefined,"
        " { ms: 0, host: document.getElementById('sheetToast') }); }",
        message,
    )
    _assert_centred(page, "#sheetToast", "#sheet", "the sheet toast")
    _assert_centred(page, "#sheetToast .toast-text", "#sheetToast", "the sheet toast's message")


def check_dismiss_only_prompt(page: Page, message: str) -> None:
    """The auto-update result prompt has no action: its message still sits centred."""
    answer = {"state": "behind", "checked_at": message,
              "pull": {"state": "failed", "reason": message}}
    page.evaluate(
        "(a) => window.toasts.initStartupUpdate({ fetchJson: async () => JSON.parse(a) })",
        json.dumps(answer),
    )
    _assert_centred(page, "#startupUpdatePrompt", None, "the auto-update prompt")
    _assert_centred(
        page, "#startupUpdatePrompt .build-prompt-text", "#startupUpdatePrompt",
        "the auto-update prompt's message",
    )


def check_action_prompt(page: Page) -> None:
    """A prompt that offers a button stays centred on the page."""
    page.evaluate(
        "window.toasts.initStartupUpdate({ fetchJson: async () =>"
        " ({ state: 'behind', checked_at: 'now', target: 'webapp' }) })"
    )
    _assert_centred(page, "#startupUpdatePrompt", None, "the prompt with an action")


# A fine pointer on a wide window turns the nav into a left rail that the content
# clears; the toast centres on what is left of the window, not on the window.
_ADD_NAV = """async (base) => {
  const css = document.createElement('link');
  css.rel = 'stylesheet';
  css.href = base + '/shell/nav/nav-tabs.css';
  await new Promise((done) => { css.onload = done; document.head.append(css); });
  document.body.insertAdjacentHTML('afterbegin',
    '<nav class="tabs"><button type="button" class="tab">Home</button></nav><div class="app">Content</div>');
}"""


def check_toast_clears_the_rail(page: Page, static_server: str) -> None:
    """With the nav a side rail the toast and prompt centre on the content; without, on the window."""
    page.evaluate(_ADD_NAV, f"{static_server}{_VENDORED}")
    page.evaluate("(m) => window.toasts.showToast(m, undefined, { ms: 0 })", _MESSAGES["short"])
    _assert_centred(page, "#toast", ".app", "the page toast beside the nav")
    page.evaluate(
        "window.toasts.initStartupUpdate({ fetchJson: async () =>"
        " ({ state: 'behind', checked_at: 'rail', target: 'webapp' }) })"
    )
    _assert_centred(page, "#startupUpdatePrompt", ".app", "the prompt beside the nav")


def run_toast_centring_cases(
    c: Cases, new_page: Callable[..., AbstractContextManager[Page]], static_server: str
) -> None:
    """Equal left and right gaps for every toast shape, width, theme and message length."""
    for width, viewport in _VIEWPORTS.items():
        with c.case(f"toast_centred_beside_the_nav[{width}]"), new_page(viewport=viewport) as page:
            _open(page, static_server, "light")
            check_toast_clears_the_rail(page, static_server)
        for theme in ("light", "dark"):
            for length, message in _MESSAGES.items():
                leg = f"{width}-{theme}-{length}"
                with c.case(f"toast_centred[{leg}]"), new_page(viewport=viewport) as page:
                    _open(page, static_server, theme)
                    check_page_and_sheet_toast(page, message)
                with c.case(f"dismiss_only_prompt_centred[{leg}]"), new_page(viewport=viewport) as page:
                    _open(page, static_server, theme)
                    check_dismiss_only_prompt(page, message)
            with c.case(f"action_prompt_centred[{width}-{theme}]"), new_page(viewport=viewport) as page:
                _open(page, static_server, theme)
                check_action_prompt(page)
