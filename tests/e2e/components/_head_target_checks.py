"""Checks for home-head's tappable exception parts.

Run as cases of `test_vendored_home_head.py` on a gallery page at phone width.
The hit areas are read from the browser's own hit testing (`elementFromPoint`),
not from the stylesheet, so a clipped or covered target cannot pass.
"""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Page, expect

from tests.e2e._color_assertions import set_theme, style
from tests.e2e._geometry import assert_min_target, assert_no_overlap

_HEAD = "#demoHomeHeadTone"
_SLOT = "#demoHomeStatusTone"
_PARTS = f"{_SLOT} button.head-exception"
_FLOOR = 44.0

# The header with every neighbour a part can have: the optional CPU-style readout
# before the toggle, a 38x34 button whose ::before reaches the 44px floor.
_SETUP_JS = """(title) => {
  const css = document.createElement('style');
  css.textContent = '.t-readout{position:relative;flex:none;width:38px;height:34px;padding:0;border:0}'
    + '.t-readout::before{content:"";position:absolute;inset:-5px -3px}';
  document.head.append(css);
  const head = document.querySelector('#demoHomeHeadTone');
  head.querySelector('.home-title').lastChild.textContent = title;
  const readout = document.createElement('button');
  readout.className = 't-readout';
  readout.textContent = '9%';
  head.querySelector('.home-toggle').before(readout);
}"""

_RENDER_JS = """async ([parts, fallback]) => {
  const { renderHeadStatus } = await import('../shell/home-head/home-head.js');
  window.__opened = [];
  renderHeadStatus(document.querySelector('#demoHomeStatusTone'), parts, fallback,
    (key) => window.__opened.push(key));
}"""

# Which control owns each half-pixel along the row's middle, then each target's
# own height at its centre: { name: {width, height} }, plus the order they come in.
_HIT_JS = """() => {
  const head = document.querySelector('#demoHomeHeadTone');
  head.scrollIntoView({ block: 'center' });
  const box = head.getBoundingClientRect();
  const midY = box.top + box.height / 2;
  const owner = (x, y) => {
    const b = document.elementFromPoint(x, y)?.closest('button');
    return b && head.contains(b) ? b.getAttribute('aria-label') || b.textContent : '';
  };
  const runs = [];
  for (let x = box.left; x < box.right; x += 0.5) {
    const name = owner(x, midY);
    const last = runs[runs.length - 1];
    if (last && last.name === name) last.width += 0.5; else runs.push({ name, x, width: 0.5 });
  }
  for (const run of runs) {
    run.height = 0;
    const x = run.x + run.width / 2;
    for (let y = box.top - 10; y < box.bottom + 10; y += 0.5) if (owner(x, y) === run.name) run.height += 0.5;
  }
  return runs;
}"""

_TWO = [
    {"text": "2 failing", "tone": "danger", "target": "failing", "label": "Open 2 failing jobs", "track": "head.failing"},
    {"text": "1 you", "tone": "attention", "target": "you", "label": "Open 1 session that needs you"},
]


def _render(page: Page, parts: list[dict[str, Any]], fallback: str = "7 jobs") -> None:
    page.evaluate(_RENDER_JS, [parts, fallback])


def check_targets_are_44px_and_apart(page: Page) -> None:
    """At 390px each part is hit over at least 44x44px, and a tap between parts does nothing."""
    page.evaluate(_SETUP_JS, "Jobs")
    _render(page, _TWO)
    parts = page.locator(_PARTS)
    expect(parts).to_have_count(2)
    assert_min_target(parts, _FLOOR)
    assert_no_overlap(page.locator(f"{_HEAD} button"))
    runs = page.evaluate(_HIT_JS)
    named = [run for run in runs if run["name"]]
    assert [run["name"] for run in named] == [
        "Open 2 failing jobs", "Open 1 session that needs you", "9%", "Toggle theme", "Settings",
    ], runs
    for run in named[:2]:
        # A scan in half-pixel steps can miss one step at each end.
        assert run["width"] >= _FLOOR - 1 and run["height"] >= _FLOOR - 1, run
    # Every neighbouring pair has pixels that belong to neither.
    for left, right in zip(named, named[1:]):
        assert right["x"] - (left["x"] + left["width"]) >= 1, (left, right)
    # The separator itself opens nothing.
    gap = named[0]["x"] + named[0]["width"]
    page.mouse.click((gap + named[1]["x"]) / 2, parts.first.evaluate(
        "el => { const r = el.getBoundingClientRect(); return r.top + r.height / 2; }"))
    assert page.evaluate("window.__opened") == []
    # The row is not taller for it, and nothing is cut.
    assert page.locator(_HEAD).evaluate("el => el.getBoundingClientRect().height") == 52
    assert page.locator(_SLOT).evaluate("el => el.scrollWidth <= el.clientWidth")
    # Real clicks land on the part under them.
    parts.nth(0).click()
    parts.nth(1).click()
    assert page.evaluate("window.__opened") == ["failing", "you"]


def check_target_reads_as_the_lines_text(page: Page) -> None:
    """A button part keeps the span's text style, tone colour and place, in both themes."""
    props = ("color", "fontSize", "fontFamily", "fontWeight", "letterSpacing", "textTransform")
    plain = [{"text": p["text"], "tone": p["tone"]} for p in _TWO]
    text_left = """sel => { const r = document.createRange();
      r.selectNodeContents(document.querySelector(sel)); return r.getBoundingClientRect().left; }"""
    for theme in ("light", "dark"):
        set_theme(page, theme)
        _render(page, plain)
        first = f"{_SLOT} .head-exception"
        want, left = {p: style(page, first, p) for p in props}, page.evaluate(text_left, first)
        _render(page, _TWO)
        assert {p: style(page, first, p) for p in props} == want, theme
        assert abs(page.evaluate(text_left, first) - left) <= 0.5, theme
        assert style(page, first, "backgroundColor") == "rgba(0, 0, 0, 0)"
        assert style(page, first, "borderTopWidth") == "0px"


def check_part_without_target_is_unchanged(page: Page) -> None:
    """No target, or a key nothing resolves: the exact markup of a plain line, at its own height."""
    snapshot = (
        '<span class="head-exception" data-tone="danger">1 stalled</span> · '
        '<span class="head-exception" data-tone="attention">1 needs you</span>'
    )
    parts: list[dict[str, Any]] = [
        {"text": "1 needs you", "tone": "attention"}, {"text": "1 stalled", "tone": "danger"},
    ]
    _render(page, parts)
    slot = page.locator(_SLOT)
    assert slot.inner_html() == snapshot
    assert slot.evaluate("el => getComputedStyle(el).margin + getComputedStyle(el).padding") == "0px0px"
    # A key with no resolver never becomes a dead button.
    html = page.evaluate(
        """async (parts) => {
          const { renderHeadStatus } = await import('../shell/home-head/home-head.js');
          const el = document.querySelector('#demoHomeStatusTone');
          renderHeadStatus(el, parts, 'x');
          return el.innerHTML;
        }""",
        [{**p, "target": "somewhere"} for p in parts],
    )
    assert html == snapshot
    # Only the part that has a target turns into a button.
    _render(page, [parts[0], {**parts[1], "target": "stalled"}])
    assert slot.locator("button").count() == 1
    assert slot.inner_html().endswith(snapshot.split(" · ")[1])
    # The fallback after a tappable line is plain text again.
    _render(page, [])
    assert slot.inner_html() == "7 jobs"


def check_keyboard_ring_and_names(page: Page) -> None:
    """The part names its destination, shows the ring on keyboard focus, and Enter and Space open it."""
    _render(page, [_TWO[0], {"text": "1 stalled", "tone": "danger", "target": "stalled"}])
    parts = page.locator(_PARTS)
    expect(parts.nth(0)).to_have_attribute("aria-label", "Open 2 failing jobs")
    expect(parts.nth(0)).to_have_attribute("data-track", "head.failing")
    expect(parts.nth(1)).to_have_attribute("aria-label", "Open 1 stalled")  # the default name
    parts.nth(1).focus()
    page.keyboard.press("Shift+Tab")
    expect(parts.nth(0)).to_be_focused()
    first = f"{_PARTS}:focus-visible"
    assert style(page, first, "outlineStyle") == "solid"
    assert style(page, first, "outlineWidth") == "2px"
    # Drawn inside the box, which the slot's overflow does not clip.
    assert style(page, first, "outlineOffset") == "-2px"
    inside = page.evaluate(
        """([slot, part]) => { const s = document.querySelector(slot).getBoundingClientRect();
          const p = document.querySelector(part).getBoundingClientRect();
          return p.left >= s.left - 0.01 && p.top >= s.top - 0.01 && p.bottom <= s.bottom + 0.01; }""",
        [_SLOT, _PARTS],
    )
    assert inside
    page.keyboard.press("Enter")
    page.keyboard.press("Space")
    assert page.evaluate("window.__opened") == ["failing", "failing"]


def check_a_redraw_keeps_the_button(page: Page) -> None:
    """A poll that redraws the same line keeps the pressed or focused button and opens the newest target."""
    result = page.evaluate(
        """async () => {
          const { renderHeadStatus } = await import('../shell/home-head/home-head.js');
          const el = document.querySelector('#demoHomeStatusTone');
          const hits = [];
          const line = (n, tag) => [{ text: n + ' failing', tone: 'danger', target: () => hits.push(tag) }];
          renderHeadStatus(el, line(2, 'old'), '');
          const button = el.querySelector('button');
          button.focus();
          renderHeadStatus(el, line(2, 'new'), '');
          const kept = el.querySelector('button') === button;
          button.click();
          renderHeadStatus(el, line(3, 'three'), '');
          const next = el.querySelector('button');
          const refocused = next !== button && document.activeElement === next;
          // Another writer replaced the slot's content: the same line is drawn again.
          el.textContent = 'elsewhere';
          renderHeadStatus(el, line(3, 'three'), '');
          return { kept, hits, refocused, text: el.textContent };
        }"""
    )
    assert result == {"kept": True, "hits": ["new"], "refocused": True, "text": "3 failing"}


CHECKS = (
    check_targets_are_44px_and_apart,
    check_target_reads_as_the_lines_text,
    check_part_without_target_is_unchanged,
    check_keyboard_ring_and_names,
    check_a_redraw_keeps_the_button,
)
