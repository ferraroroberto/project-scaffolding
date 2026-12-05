"""Where a modal sits beside the wide layout's nav rail, run as a case of `test_vendored_nav.py`.

A `showModal()` dialog is in the top layer, so the `body` padding that moves the
page past the rail does not move it. The modal contract places it itself: on the
content column beside the rail, on the window everywhere there is no rail to
clear (below the wide layout, a touch device, under the full-screen Settings
page, which covers the rail).
"""

from __future__ import annotations

from playwright.sync_api import Browser, Page

from tests.e2e._nav_graft import mount_nav, phone_nav

_OPEN_JS = "(id) => document.getElementById(id).showModal()"
_CLOSE_ALL_JS = "() => document.querySelectorAll('dialog[open]').forEach((d) => d.close())"
_GEOMETRY_JS = """(id) => {
  const dialog = document.getElementById(id).getBoundingClientRect();
  const column = document.querySelector('.tabs ~ .app').getBoundingClientRect();
  return {
    left: dialog.left, right: dialog.right, window: window.innerWidth,
    center: dialog.left + dialog.width / 2, column: column.left + column.width / 2,
  };
}"""


def _opened(page: Page, dialog_id: str) -> dict[str, float]:
    page.evaluate(_OPEN_JS, dialog_id)
    box = page.evaluate(_GEOMETRY_JS, dialog_id)
    page.evaluate(_CLOSE_ALL_JS)
    return box


def _assert_on_window(box: dict[str, float], where: str) -> None:
    assert abs(box["center"] - box["window"] / 2) <= 1, (where, box)


def check_modal_centres_beside_the_rail(browser: Browser, base_url: str) -> None:
    """At the wide layout a modal centres on the content column and stays in the window."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    try:
        page = mount_nav(context.new_page(), base_url)

        box = _opened(page, "demoDialog")
        assert abs(box["center"] - box["column"]) <= 1, ("1440", box)

        # Over the full-screen Settings page there is no rail to clear.
        page.evaluate(_OPEN_JS, "demoSettingsPage")
        _assert_on_window(_opened(page, "demoDialog"), "over settings")

        # A dialog that asks for more than the room beside the rail is capped,
        # a gutter (--gap, 12px) clear of the rail and of the window's edge.
        page.set_viewport_size({"width": 1100, "height": 800})
        page.add_style_tag(content="#demoDialog { width: 2000px; }")
        box = _opened(page, "demoDialog")
        assert box["left"] == 80 + 12 and box["right"] == box["window"] - 12, box

        page.set_viewport_size({"width": 1099, "height": 800})
        page.add_style_tag(content="#demoDialog { width: 440px; }")
        _assert_on_window(_opened(page, "demoDialog"), "below the wide layout")
    finally:
        context.close()

    with phone_nav(browser, base_url) as phone:
        _assert_on_window(_opened(phone, "demoDialog"), "phone")
        # A touch device never gets the rail, however wide it is.
        phone.set_viewport_size({"width": 1440, "height": 900})
        _assert_on_window(_opened(phone, "demoDialog"), "wide touch")
