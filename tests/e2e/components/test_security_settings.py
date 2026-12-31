"""Render and behaviour harness for the vendored `security-settings` Set password sheet.

The real `security-settings.js` and `.css` run on the `demo.html` gallery, which
carries the tokens, the icons sprite and the settings-group, row-control, modal
and button recipes the sheet builds on. Each check binds its own Password row
with the default fetchers, and the app's route is a Playwright route the test
answers, so each server reply is driven exactly. The passwords are fixtures.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page, Route, expect

from tests.e2e._cases import cases
from tests.e2e._color_assertions import set_theme, style

_ENDPOINT = "/api/security/password"
_DIALOG = "dialog.security-password[open]"
_NEW = f"{_DIALOG} .security-password-new"
_CONFIRM = f"{_DIALOG} .security-password-confirm"
_SAVE = f"{_DIALOG} .security-password-save"
_ERROR = f"{_DIALOG} .security-password-error"
_HINT = f"{_DIALOG} .security-password-hint"
_VALUE = "#testSecurity [data-security-password-state]"
_SECRET = "a fixture passphrase"

# Light / dark `--danger-text` from the gallery's token blocks (design.md, design.dark.md).
_DANGER_TEXT = {"light": "rgb(164, 14, 38)", "dark": "rgb(255, 123, 114)"}

_BIND = """
async (withRestart) => {
  const markup = await (await fetch('../access/security-settings/security-settings.html')).text();
  const group = new DOMParser().parseFromString(markup, 'text/html').querySelector('.settings-group');
  group.id = 'testSecurity';
  group.querySelector('#securityPasswordRow').id = 'testSecurityRow';
  document.querySelector('main, body').appendChild(group);
  const { bindSecuritySettings } = await import('../access/security-settings/security-settings.js');
  window.__restarts = 0;
  const opts = withRestart ? { restart: () => { window.__restarts += 1; } } : {};
  window.__bound = await bindSecuritySettings(document.getElementById('testSecurityRow'), opts);
}
"""


def _answer(page: Page, *, configured: bool | None, post: Callable[[Route], None]) -> list[dict[str, object]]:
    """Answer the route: GET with `configured` (None for a refused read), POST with `post`; record POST bodies."""
    bodies: list[dict[str, object]] = []

    def handle(route: Route) -> None:
        if route.request.method == "GET":
            if configured is None:
                route.fulfill(status=500, json={})
            else:
                route.fulfill(status=200, json={"configured": configured})
            return
        bodies.append(route.request.post_data_json)
        post(route)

    page.route(f"**{_ENDPOINT}", handle)
    return bodies


def _open(page: Page, *, configured: bool | None = True, post: Callable[[Route], None] = lambda r: None,
          restart: bool = True) -> list[dict[str, object]]:
    bodies = _answer(page, configured=configured, post=post)
    page.evaluate(_BIND, restart)
    page.click("#testSecurityRow")
    expect(page.locator(_DIALOG)).to_be_visible()
    return bodies


def _type(page: Page, first: str = _SECRET, second: str = _SECRET) -> None:
    page.fill(_NEW, first)
    page.fill(_CONFIRM, second)


def _check_the_row_and_sheet_render_two_new_password_fields(gallery: Page) -> None:
    _open(gallery, configured=False)
    expect(gallery.locator(_VALUE)).to_have_text("Not set")
    assert gallery.get_attribute(_VALUE, "data-tone") == "attention"
    dialog = gallery.locator(_DIALOG)
    assert dialog.get_attribute("data-track-view") == "security.password"
    assert dialog.get_attribute("data-surface") == "shared.set-password"
    assert gallery.evaluate(
        "document.querySelector('dialog.security-password[open]').parentElement === document.body")
    expect(dialog.locator(".security-password-title")).to_have_text("Set password")
    for field in (_NEW, _CONFIRM):
        assert gallery.get_attribute(field, "type") == "password"
        assert gallery.get_attribute(field, "autocomplete") == "new-password"
        expect(gallery.locator(field)).to_have_value("")
    assert gallery.evaluate("document.activeElement.classList.contains('security-password-new')")
    expect(gallery.locator(_SAVE)).to_be_disabled()
    gallery.fill(_NEW, "x")
    expect(gallery.locator(_SAVE)).to_be_disabled()
    gallery.fill(_CONFIRM, "x")
    expect(gallery.locator(_SAVE)).to_be_enabled()


def _check_the_two_fields_share_one_label_column_and_one_width(gallery: Page, theme: str, width: int) -> None:
    set_theme(gallery, theme)
    gallery.set_viewport_size({"width": width, "height": 844})
    _open(gallery)
    boxes = {}
    for name, field in (("new", _NEW), ("confirm", _CONFIRM)):
        label = gallery.locator(f"{field} >> xpath=../span")
        # One line: the label is no taller than its own line box.
        assert label.evaluate(
            "el => el.getBoundingClientRect().height <= parseFloat(getComputedStyle(el).lineHeight) + 1")
        boxes[name] = gallery.locator(field).bounding_box()
    assert boxes["new"] and boxes["confirm"]
    assert abs(boxes["new"]["width"] - boxes["confirm"]["width"]) < 0.5
    assert abs(boxes["new"]["x"] - boxes["confirm"]["x"]) < 0.5


def _check_entries_that_differ_are_refused_before_any_request(gallery: Page, theme: str) -> None:
    set_theme(gallery, theme)
    bodies = _open(gallery)
    _type(gallery, second=_SECRET + "!")
    gallery.click(_SAVE)
    expect(gallery.locator(_ERROR)).to_have_text("The two passwords differ")
    assert style(gallery, _ERROR, "color") == _DANGER_TEXT[theme]
    assert gallery.evaluate("document.activeElement.classList.contains('security-password-confirm')")
    assert bodies == []


def _check_the_minimum_is_shown_and_a_shorter_entry_is_refused_before_any_request(
        gallery: Page, theme: str) -> None:
    set_theme(gallery, theme)
    bodies = _open(gallery, post=lambda r: r.fulfill(status=200, json={"restart_needed": False}))
    minimum = gallery.locator(f"{_DIALOG} .security-password-minimum")
    expect(minimum).to_be_visible()
    expect(minimum).to_have_text("At least 8 characters.")
    assert gallery.get_attribute(_NEW, "minlength") == "8"
    assert gallery.get_attribute(_NEW, "aria-describedby") == minimum.get_attribute("id")
    row, line = gallery.locator(f"{_DIALOG} .settings-row").last.bounding_box(), minimum.bounding_box()
    assert row and line and line["y"] - (row["y"] + row["height"]) >= 4, "the line touches its field row"
    # Seven characters, eight UTF-16 units: counted as the server counts them.
    _type(gallery, "six ch\U0001f511", "six ch\U0001f511")
    gallery.click(_SAVE)
    expect(gallery.locator(_ERROR)).to_have_text("The password must be at least 8 characters")
    assert gallery.evaluate("document.activeElement.classList.contains('security-password-new')")
    assert bodies == []
    _type(gallery, "8 chars!", "8 chars!")
    gallery.click(_SAVE)
    expect(gallery.locator(f"{_DIALOG} .security-password-title")).to_have_text("Password saved")
    assert bodies == [{"password": "8 chars!"}]


def _check_each_server_refusal_has_its_one_message(gallery: Page) -> None:
    for status, message in [(401, "Sign in again to change the password"), (422, "The app refused this password"),
                            (500, "Not saved (HTTP 500)")]:
        gallery.unroute(f"**{_ENDPOINT}")
        _answer(gallery, configured=True, post=lambda r, s=status: r.fulfill(status=s, json={"detail": "server words"}))
        if not gallery.locator(_DIALOG).count():
            gallery.evaluate(_BIND, True)
            gallery.click("#testSecurityRow")
        _type(gallery)
        gallery.click(_SAVE)
        expect(gallery.locator(_ERROR)).to_have_text(message)
        expect(gallery.locator(_DIALOG)).to_be_visible()


def _check_an_unreachable_server_says_so(gallery: Page) -> None:
    _open(gallery, post=lambda r: r.abort("connectionrefused"))
    _type(gallery)
    gallery.click(_SAVE)
    expect(gallery.locator(_ERROR)).to_have_text("Can't reach the app")


def _check_save_is_busy_while_pending_and_esc_waits(gallery: Page) -> None:
    held: list[Route] = []
    _open(gallery, post=held.append)
    _type(gallery)
    gallery.click(_SAVE)
    expect(gallery.locator(_SAVE)).to_have_text("Saving…")
    expect(gallery.locator(_SAVE)).to_be_disabled()
    assert gallery.get_attribute(_SAVE, "aria-busy") == "true"
    gallery.wait_for_function("document.querySelector('dialog.security-password[open] .security-password-new').readOnly")
    gallery.keyboard.press("Escape")
    expect(gallery.locator(_DIALOG)).to_be_visible()
    held[0].fulfill(status=422, json={})
    expect(gallery.locator(_SAVE)).to_have_text("Save")
    assert gallery.get_attribute(_SAVE, "aria-busy") == "false"


def _check_a_save_that_applies_now_says_so_and_offers_done(gallery: Page) -> None:
    bodies = _open(gallery, configured=False,
                   post=lambda r: r.fulfill(status=200,
                                            json={"restart_needed": False, "access_token_created": True}))
    _type(gallery)
    gallery.click(_SAVE)
    expect(gallery.locator(f"{_DIALOG} .security-password-title")).to_have_text("Password saved")
    expect(gallery.locator(_HINT)).to_have_text(
        "Sign-ins use the new password from now on. Sign-in from other devices is set up too.")
    assert bodies == [{"password": _SECRET}]
    expect(gallery.locator(_VALUE)).to_have_text("Set")
    expect(gallery.locator(f"{_DIALOG} .security-password-restart")).to_be_hidden()
    gallery.click(f"{_DIALOG} .security-password-done")
    expect(gallery.locator(_DIALOG)).to_have_count(0)
    assert gallery.evaluate("window.__restarts") == 0
    assert gallery.evaluate(
        "[...document.querySelectorAll('dialog.security-password input')].every((i) => i.value === '')")


def _check_a_save_that_needs_a_restart_offers_it_and_later_declines(gallery: Page) -> None:
    _open(gallery, post=lambda r: r.fulfill(status=200, json={"restart_needed": True}))
    _type(gallery)
    gallery.click(_SAVE)
    expect(gallery.locator(_HINT)).to_have_text(
        "The new password takes effect when the app restarts. Until then, nothing changes.")
    expect(gallery.locator(f"{_DIALOG} .security-password-done")).to_be_hidden()
    gallery.click(f"{_DIALOG} .security-password-later")
    expect(gallery.locator(_DIALOG)).to_have_count(0)
    assert gallery.evaluate("window.__restarts") == 0
    gallery.click("#testSecurityRow")
    _type(gallery)
    gallery.click(_SAVE)
    gallery.click(f"{_DIALOG} .security-password-restart")
    gallery.wait_for_function("window.__restarts === 1")
    expect(gallery.locator(_DIALOG)).to_have_count(0)


def _check_without_a_restart_path_a_needed_restart_is_only_described(gallery: Page) -> None:
    _open(gallery, configured=None, post=lambda r: r.fulfill(status=200, json={"restart_needed": True}),
          restart=False)
    assert gallery.evaluate("window.__bound") is None
    expect(gallery.locator(_VALUE)).to_have_text("Unknown")
    _type(gallery)
    gallery.click(_SAVE)
    expect(gallery.locator(f"{_DIALOG} .security-password-restart")).to_be_hidden()
    expect(gallery.locator(f"{_DIALOG} .security-password-done")).to_be_visible()


def test_security_settings_contract(new_gallery: Callable[[], AbstractContextManager[Page]]) -> None:
    """The Set password sheet: its shape, the match check, each answer's message, busy state and the restart offer."""
    with cases() as c:
        with c.case("the_row_and_sheet_render_two_new_password_fields"), new_gallery() as gallery:
            _check_the_row_and_sheet_render_two_new_password_fields(gallery=gallery)
        for theme in ["light", "dark"]:
            for width in (320, 340, 360, 390, 1280):
                with c.case(f"the_two_fields_share_one_label_column_and_width[{theme}-{width}]"), \
                        new_gallery() as gallery:
                    _check_the_two_fields_share_one_label_column_and_one_width(gallery, theme, width)
            with c.case(f"entries_that_differ_are_refused_before_any_request[{theme}]"), new_gallery() as gallery:
                _check_entries_that_differ_are_refused_before_any_request(gallery=gallery, theme=theme)
            with c.case(f"the_minimum_is_shown_and_enforced[{theme}]"), new_gallery() as gallery:
                _check_the_minimum_is_shown_and_a_shorter_entry_is_refused_before_any_request(
                    gallery=gallery, theme=theme)
        with c.case("each_server_refusal_has_its_one_message"), new_gallery() as gallery:
            _check_each_server_refusal_has_its_one_message(gallery=gallery)
        with c.case("an_unreachable_server_says_so"), new_gallery() as gallery:
            _check_an_unreachable_server_says_so(gallery=gallery)
        with c.case("save_is_busy_while_pending_and_esc_waits"), new_gallery() as gallery:
            _check_save_is_busy_while_pending_and_esc_waits(gallery=gallery)
        with c.case("a_save_that_applies_now_says_so_and_offers_done"), new_gallery() as gallery:
            _check_a_save_that_applies_now_says_so_and_offers_done(gallery=gallery)
        with c.case("a_save_that_needs_a_restart_offers_it_and_later_declines"), new_gallery() as gallery:
            _check_a_save_that_needs_a_restart_offers_it_and_later_declines(gallery=gallery)
        with c.case("without_a_restart_path_a_needed_restart_is_only_described"), new_gallery() as gallery:
            _check_without_a_restart_path_a_needed_restart_is_only_described(gallery=gallery)
