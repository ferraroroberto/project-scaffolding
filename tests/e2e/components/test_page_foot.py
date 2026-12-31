"""Checks for the page-foot restart readout's hit area.

The readout's touch target is a `::after` that must reach the fleet minimum
without ever extending the document (an app whose footer sits flush at the
window bottom, `margin-block-end: 0`, must not gain page scroll) and without
covering the control that ends the content above it. The startup update toast
(and the build-watch prompt sharing its classes) must stay opaque: it is not
transient, so page text sitting behind its glass would show in the gaps between
its own text and buttons. The restart sheet lists an update's steps while they
happen and, when an install fails, says which package, why and what to do. Each case opens a fresh browser context.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page, Playwright, expect

from tests.e2e._cases import cases
from tests.e2e._geometry import effective_rect

_VENDORED = "/_vendored"
_FLUSH_PAGE = """<!doctype html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="{base}/shell/page-foot/page-foot.css">
<link rel="stylesheet" href="{base}/shell/page-foot/restart-sheet.css">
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
<link rel="stylesheet" href="{base}/shell/tokens/tokens.css">
<link rel="stylesheet" href="{base}/shell/text-size/text-size.css">
<link rel="stylesheet" href="{base}/surfaces/card/card.css">
<link rel="stylesheet" href="{base}/shell/page-foot/page-foot.css">
<link rel="stylesheet" href="{base}/shell/page-foot/restart-sheet.css">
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
# A control drawn under 44px grows its own target below itself; 28px is the
# smallest box the fleet draws (the icon-button).
_SMALL_CONTROL_CSS = _FLUSH_CONTROL_CSS + (
    " #last { height: 28px; position: relative }"
    " #last::after { content: ''; position: absolute; inset: -8px 0 }"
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


# The toast is a persistent prompt on the page's own ground. Large black text
# is placed behind it, so a translucent fill shows as a ghost in the toast's
# gaps; the real vendored `startup-update.js` builds the toast, and the
# build-watch prompt is the same classes as static markup.
_PROMPT_PAGE = """<!doctype html>
<html data-theme="{theme}"><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="{base}/shell/tokens/tokens.css">
<link rel="stylesheet" href="{base}/shell/base/base.css">
<link rel="stylesheet" href="{base}/controls/button/button.css">
<link rel="stylesheet" href="{base}/controls/icon-button/icon-button.css">
<link rel="stylesheet" href="{base}/surfaces/toast/toast.css">
<link rel="stylesheet" href="{base}/shell/build-watch/build-watch.css">
<style>
  body {{ background: var(--bg); font: 16px system-ui, sans-serif; }}
  #behind {{ position: fixed; inset-inline: 0; text-align: center; line-height: 40px;
             font: 900 34px/40px system-ui, sans-serif; color: #ff00ff; letter-spacing: 6px; }}
  #behind.off {{ visibility: hidden; }}
</style></head>
<body><div id="behind">WWWWWWWW 88888888 MMMMMMMM</div>
{markup}
<script type="module">
import {{ initStartupUpdate }} from "{base}/shell/page-foot/startup-update.js";
{boot}
</script></body></html>"""
_STARTUP_BOOT = (
    "await initStartupUpdate({ fetchJson: async () => "
    "({ state: 'behind', checked_at: 'now', target: 'webapp' }) });"
)
_BUILD_WATCH_MARKUP = (
    '<div class="toast build-prompt" id="buildPrompt" role="status">'
    '<span class="build-prompt-text">New version available</span>'
    '<button type="button" class="button-primary build-prompt-reload">Reload</button>'
    '<button type="button" class="icon-button build-prompt-dismiss" aria-label="Dismiss">'
    '<svg class="icon" viewBox="0 0 24 24"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>'
    "</button></div>"
)


def check_prompt_hides_what_is_behind(
    page: Page, static_server: str, theme: str, prompt_id: str, markup: str, boot: str
) -> None:
    """The prompt looks the same with and without text behind it: its fill is opaque."""
    base = f"{static_server}{_VENDORED}"
    url = f"{static_server}/prompt-probe.html"
    html = _PROMPT_PAGE.format(base=base, theme=theme, markup=markup, boot=boot)
    page.route(url, lambda route: route.fulfill(body=html, content_type="text/html"))
    page.goto(url)
    page.wait_for_selector(f"#{prompt_id}")
    page.wait_for_function("document.fonts.status === 'loaded'")
    # The text is centred on the prompt; the clip stays inside its rounded
    # corners, so only the fill (never the page beside the prompt) is compared.
    box = page.evaluate(
        "(id) => { const r = document.getElementById(id).getBoundingClientRect();"
        " document.getElementById('behind').style.top = (r.y + r.height / 2 - 20) + 'px';"
        " return { x: r.x + 14, y: r.y + 2, width: r.width - 28, height: r.height - 4 }; }",
        prompt_id,
    )
    page.evaluate("document.getElementById('behind').classList.add('off')")
    clear = page.screenshot(clip=box)
    page.evaluate("document.getElementById('behind').classList.remove('off')")
    busy = page.screenshot(clip=box)
    assert busy == clear, f"page text behind the {prompt_id} prompt shows through its fill ({theme})"


# Behind by two packages; after the tap, the runner stays in its install step.
_PACKAGES_BOOT = (
    "const packages = ['fleet-helpers 1.4.0 → 1.5.0', 'fleet-ratchets 2.10.0 → 2.11.0']; "
    "await initStartupUpdate({ sleep: (ms) => new Promise((done) => setTimeout(done, ms / 20)), "
    "fetchJson: async (url) => (url === '/api/restart/startup-check' "
    "? { state: 'behind', checked_at: 'now', target: 'webapp', packages } "
    ": { targets: [{ id: 'webapp' }], last: { id: 'r1', state: 'running', "
    "install: { state: 'installing', packages } } }), "
    "postJson: async (url) => (url === '/api/restart/pull' ? { status: 200, body: { state: 'pulled' } } "
    ": { status: 202, body: { restart_id: 'r1' } }) });"
)
# How many lines each match of a pattern is laid out over, across child elements.
_LINES_OF = """([selector, pattern]) => {
  const out = [];
  for (const el of document.querySelectorAll(selector)) {
    const nodes = [];
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let text = '';
    while (walker.nextNode()) { nodes.push([text.length, walker.currentNode]); text += walker.currentNode.data; }
    const at = (offset) => {
      const [start, node] = nodes.filter(([s]) => s <= offset).pop();
      return [node, offset - start];
    };
    for (const match of text.matchAll(new RegExp(pattern, 'g'))) {
      const range = document.createRange();
      range.setStart(...at(match.index));
      range.setEnd(...at(match.index + match[0].length));
      const tops = [];
      for (const r of range.getClientRects()) {
        if (r.width && !tops.some((t) => Math.abs(t - r.top) < r.height / 2)) tops.push(r.top);
      }
      out.push([match[0], tops.length]);
    }
  }
  return out;
}"""
_PAIR = r"[\w.-]+ [\d.]+ → [\d.]+"


def check_startup_toast_counts_packages(page: Page, static_server: str, theme: str) -> None:
    """With two packages the toast says how many, before and while they install, in three lines at most."""
    url = f"{static_server}/packages-probe.html"
    html = _PROMPT_PAGE.format(
        base=f"{static_server}{_VENDORED}", theme=theme, markup="", boot=_PACKAGES_BOOT
    )
    page.route(url, lambda route: route.fulfill(body=html, content_type="text/html; charset=utf-8"))
    page.goto(url)
    text = page.locator("#startupUpdatePrompt .build-prompt-text")
    expect(text).to_be_visible()
    [(_, lines)] = page.evaluate(_LINES_OF, ["#startupUpdatePrompt .build-prompt-text", "[^]+"])
    assert lines <= 3, f"the toast takes {lines} lines at 390px"
    expect(text).to_have_text("Update available, installs 2 packages")
    page.locator("#startupUpdatePrompt .build-prompt-reload").click()
    expect(text).to_have_text("Installing 2 packages…")


def check_sheet_keeps_each_package_pair_on_one_line(page: Page, selector: str, count: int) -> None:
    """A name and its two versions stay together at every phone width."""
    for width in range(320, 431, 10):
        page.set_viewport_size({"width": width, "height": 800})
        found = page.evaluate(_LINES_OF, [selector, _PAIR])
        assert len(found) == count and all(lines == 1 for _, lines in found), f"{width}px: {found}"
    page.set_viewport_size({"width": 390, "height": 800})


# A scripted app: the pull and the install each stay running until the test lets
# them end, so the sheet is read in the middle of both. Its waits are shortened.
_STEPS_PAGE = """<!doctype html>
<html data-theme="light"><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="{base}/shell/tokens/tokens.css">
<link rel="stylesheet" href="{base}/shell/base/base.css">
<link rel="stylesheet" href="{base}/surfaces/modal/modal.css">
<link rel="stylesheet" href="{base}/shell/page-foot/restart-sheet.css">
</head><body><p id="buildReadout">Build: aaa1111</p>
<script type="module">
import {{ initRestartSheet }} from "{base}/shell/page-foot/restart-sheet.js";
const helpers = (state, text) => ({{ id: 'helpers', state, text }});
const app = window.fakeApp = {{ pull_steps: [], last: null, reloads: 0 }};
const pulled = {{ id: 'pull', state: 'done', text: 'Pulled 2 commits, now at bbb2222' }};
app.endPull = () => app.answerPull({{ status: 200, body: {{ state: 'pulled', sha: 'bbb2222', pulled: 2,
  steps: [pulled, helpers('done', 'Installed fleet-helpers 1.3.0 → 1.4.0')] }} }});
app.failInstall = () => {{
  const why = {{ package: 'zz-lib 2.0 (new)', reason: 'No matching distribution found for zz-lib==2.0',
    recovery: 'try the restart again' }};
  const log_tail = ['GET https://example.invalid/' + 'a'.repeat(160) + ' failed'];
  app.last = {{ id: 'r1', state: 'failed', exit_code: null, log_tail, install: {{ state: 'failed', packages: [why.package], ...why }},
    steps: [{{ id: 'install', state: 'failed', text: 'Installing zz-lib 2.0 (new) failed', ...why }}] }};
}};
await initRestartSheet({{
  sleep: (ms) => new Promise((done) => setTimeout(done, ms / 20)),
  reload: () => {{ app.reloads += 1; }},
  fetchJson: async (url) => (url === '/api/version' ? {{ git_sha: 'aaa1111', built_at: 'one' }}
    : {{ targets: [{{ id: 'app', label: 'Restart app', warning: '' }}], update: true,
        last: app.last, pull_steps: app.pull_steps }}),
  postJson: async (url) => {{
    if (url === '/api/restart/check') return {{ status: 200, body: {{ state: 'behind', branch: 'main', behind: 2,
      packages: ['fleet-helpers 1.4.0 → 1.5.0', 'fleet-ratchets 2.10.0 → 2.11.0'] }} }};
    if (url === '/api/restart/pull') {{
      app.pull_steps = [pulled, helpers('running', 'New shared helpers version found: fleet-helpers 1.3.0 → 1.4.0')];
      return new Promise((done) => {{ app.answerPull = done; }});
    }}
    app.last = {{ id: 'r1', state: 'running', install: {{ state: 'installing', packages: ['zz-lib 2.0 (new)'] }},
      steps: [{{ id: 'install', state: 'running', text: 'Installing new or changed dependencies: zz-lib 2.0 (new)' }}] }};
    return {{ status: 202, body: {{ restart_id: 'r1' }} }};
  }},
}});
document.body.dataset.ready = '1';
</script></body></html>"""


def check_update_steps_show_live_and_a_failed_install_says_why(page: Page, static_server: str) -> None:
    url = f"{static_server}/steps-probe.html"
    html = _STEPS_PAGE.format(base=f"{static_server}{_VENDORED}")
    page.route(url, lambda route: route.fulfill(body=html, content_type="text/html; charset=utf-8"))
    page.goto(url)
    page.wait_for_selector("body[data-ready]")
    steps = page.locator(".restart-sheet-steps > li")
    page.locator("#buildReadout").click()
    page.locator(".restart-sheet-check").click()
    expect(page.locator(".restart-sheet-update-note")).to_contain_text("installs 2 packages")
    check_sheet_keeps_each_package_pair_on_one_line(page, ".restart-sheet-update-note", 2)
    page.locator(".restart-sheet-pull").click()
    expect(steps).to_have_text([
        "Pulled 2 commits, now at bbb2222.",
        "New shared helpers version found: fleet-helpers 1.3.0 → 1.4.0…",
    ])
    page.evaluate("fakeApp.endPull()")
    expect(steps.nth(1)).to_have_text("Installed fleet-helpers 1.3.0 → 1.4.0.")
    check_sheet_keeps_each_package_pair_on_one_line(page, ".restart-sheet-steps > li", 1)
    page.locator(".detail-save-btn").click()
    expect(steps).to_have_count(3)
    expect(steps.nth(2)).to_have_text("Installing new or changed dependencies: zz-lib 2.0 (new)…")
    page.evaluate("fakeApp.failInstall()")
    expect(steps.nth(2)).to_have_text(
        "Installing zz-lib 2.0 (new) failed: No matching distribution found for zz-lib==2.0. "
        "To fix: try the restart again."
    )
    expect(steps.nth(2)).to_be_in_viewport()
    expect(page.locator(".restart-sheet-note")).to_contain_text("Not restarted: the app still runs its old build")
    assert page.evaluate("fakeApp.reloads") == 0
    overflow = page.evaluate("(() => { const d = document.querySelector('.restart-sheet');"
                             " return d.scrollWidth - d.clientWidth; })()")
    assert overflow <= 0, f"the steps widen the sheet by {overflow}px on a phone"
    log = page.locator(".restart-sheet-log")
    expect(log).to_contain_text("https://example.invalid/")
    sideways = log.evaluate("(el) => el.scrollWidth - el.clientWidth")
    assert sideways <= 0, f"the restart log scrolls {sideways}px sideways on a phone"


def test_restart_readout_hit_area(
    new_page: Callable[..., AbstractContextManager[Page]],
    static_server: str,
    playwright: Playwright,
) -> None:
    """No added page scroll, and no overlap with the control above on both projections."""
    with cases() as c:
        with c.case("flush_footer_adds_no_page_scroll"), new_page() as page:
            check_flush_footer_hit_area_adds_no_page_scroll(page, static_server)
        with c.case("update_steps_live_and_failed_install"), new_page(
            viewport={"width": 390, "height": 800}
        ) as page:
            check_update_steps_show_live_and_a_failed_install_says_why(page, static_server)
        for theme in ("light", "dark"):
            with c.case(f"startup_toast_is_opaque[{theme}]"), new_page(
                viewport={"width": 390, "height": 800}
            ) as page:
                check_prompt_hides_what_is_behind(
                    page, static_server, theme, "startupUpdatePrompt", "", _STARTUP_BOOT
                )
        with c.case("build_watch_prompt_is_opaque[light]"), new_page(
            viewport={"width": 390, "height": 800}
        ) as page:
            check_prompt_hides_what_is_behind(
                page, static_server, "light", "buildPrompt", _BUILD_WATCH_MARKUP, ""
            )
        for theme in ("light", "dark"):
            with c.case(f"startup_toast_counts_packages[{theme}]"), new_page(
                viewport={"width": 390, "height": 800}
            ) as page:
                check_startup_toast_counts_packages(page, static_server, theme)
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
                    with c.case(f"clears_control_above[{engine}-{textsize}-small]"):
                        check_hit_area_clears_the_control_above(
                            page, static_server, textsize, _SMALL_CONTROL_CSS
                        )
                with c.case(f"plain_readout_keeps_margin[{engine}]"):
                    check_plain_readout_keeps_the_footer_margin(page, static_server)
            finally:
                browser.close()
