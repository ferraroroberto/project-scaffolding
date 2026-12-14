"""The toast family sits centred: the box on the page or sheet, the message in the box.

Left and right gaps are compared for the page toast, a sheet's toast and the two
persistent prompts, at phone and desktop width, in both themes, with a short, a
long and an unbroken message. The probe page loads no `box-sizing` reset, so the
toast stylesheets are held to centring on their own. The startup prompt is built
by the real vendored `startup-update.js`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page

from tests.e2e._cases import Cases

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
<link rel="stylesheet" href="{base}/demo-tokens.css">
<link rel="stylesheet" href="{base}/button/button.css">
<link rel="stylesheet" href="{base}/icon-button/icon-button.css">
<link rel="stylesheet" href="{base}/modal/modal.css">
<link rel="stylesheet" href="{base}/toast/toast.css">
<link rel="stylesheet" href="{base}/build-watch/build-watch.css">
</head><body>
<dialog class="detail-dialog" id="sheet"><div class="detail-card">
<p>Sheet body</p>
<div class="detail-actions">
<div class="sheet-toast" id="sheetToast" hidden></div>
<button type="button" class="button-primary">Save</button>
</div></div></dialog>
<script type="module">
import {{ showToast, hideToast }} from "{base}/toast/toast.js";
import {{ initStartupUpdate }} from "{base}/page-foot/startup-update.js";
window.toasts = {{ showToast, hideToast, initStartupUpdate }};
</script></body></html>"""

# Gaps of `inner` inside `outer`; a null `outer` is the viewport.
_GAPS = """([inner, outer]) => {
  const i = document.querySelector(inner).getBoundingClientRect();
  const o = outer ? document.querySelector(outer).getBoundingClientRect()
                  : { left: 0, right: document.documentElement.clientWidth };
  return { left: i.left - o.left, right: o.right - i.right };
}"""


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


def run_toast_centring_cases(
    c: Cases, new_page: Callable[..., AbstractContextManager[Page]], static_server: str
) -> None:
    """Equal left and right gaps for every toast shape, width, theme and message length."""
    for width, viewport in _VIEWPORTS.items():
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
