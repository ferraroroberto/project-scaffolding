"""Checks for the note-field (one line at rest, growing textarea) component.

Each check takes a freshly loaded `demo.html` gallery; `test_vendored_components.py`
runs them as cases. They pin the contract: at rest the field is the height of a
single-line `.input-native` with its text centred the way that input centres it
(measured on rendered pixels, in both themes), it grows past one line and returns
to one line when emptied, and past its cap it scrolls instead of growing.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from contextlib import AbstractContextManager

from PIL import Image
from playwright.sync_api import Page, expect

from tests.e2e._cases import Cases
from tests.e2e._color_assertions import set_theme as _set_theme
from tests.e2e._color_assertions import style as _style
from tests.e2e._geometry import assert_min_target

_REF = "#demoNoteRef"
_EMPTY = "#demoNoteEmpty"
_ONE = "#demoNoteOne"
_LONG = "#demoNoteLong"
_TEXT = "Bring the ladder"
# Rendering differs by under a pixel between an <input> and a <textarea>; more is off-centre.
_CENTRE_TOLERANCE_PX = 1.0


def _height(page: Page, selector: str) -> float:
    return float(_style(page, selector, "height").removesuffix("px"))


def _ink_centre(page: Page, selector: str) -> float:
    """Vertical centre of the text's pixels inside the control, in px from the field's top edge.

    The transparent band, the 1px ring and the corners are skipped: only the text rows are read,
    and a pixel counts as ink when it differs from the fill at its left padding.
    """
    page.mouse.move(0, 0)
    page.locator(selector).evaluate("el => el.blur()")
    image = Image.open(io.BytesIO(page.locator(selector).screenshot())).convert("RGB")
    scale = image.width / float(_style(page, selector, "width").removesuffix("px"))
    top = int(7 * scale)
    bottom = image.height - int(7 * scale)
    left, right = int(14 * scale), image.width - int(14 * scale)
    fill = image.getpixel((int(5 * scale), image.height // 2))
    rows = [
        y for y in range(top, bottom)
        if any(sum(abs(a - b) for a, b in zip(image.getpixel((x, y)), fill)) > 90 for x in range(left, right))
    ]
    assert rows, f"{selector} shows no text"
    return ((rows[0] + rows[-1]) / 2 + 0.5) / scale


def _assert_one_line_and_centred(gallery: Page, theme: str) -> None:
    ref_height = _height(gallery, _REF)
    assert ref_height == 44.0, f"{theme}: the reference input is {ref_height}px"
    for selector in (_EMPTY, _ONE):
        assert _height(gallery, selector) == ref_height, (
            f"{theme}: {selector} is {_height(gallery, selector)}px, the input {ref_height}px")
    # The same words in the input and the field: their ink must sit at the same height.
    gallery.locator(_REF).fill(_TEXT)
    field_centre, input_centre = _ink_centre(gallery, _ONE), _ink_centre(gallery, _REF)
    assert abs(field_centre - input_centre) <= _CENTRE_TOLERANCE_PX, (
        f"{theme}: text centre {field_centre:.1f}px in the field, {input_centre:.1f}px in the input")
    # The box centre is the control centre: equal bands above and below the one line.
    for selector in (_EMPTY, _ONE):
        above = float(_style(gallery, selector, "paddingTop").removesuffix("px"))
        below = float(_style(gallery, selector, "paddingBottom").removesuffix("px"))
        assert above == below, f"{theme}: {selector} pads {above}px above, {below}px below"


def check_note_field_is_one_line_with_centred_text_in_both_themes(gallery: Page) -> None:
    """note-field: empty and one-line fields are the single-line input's height, text centred, light and dark."""
    _assert_one_line_and_centred(gallery, "light")
    _set_theme(gallery, "dark")
    _assert_one_line_and_centred(gallery, "dark")
    # The box is the touch floor on every pointer, and the placeholder stays readable as a placeholder.
    assert_min_target(gallery.locator(".note-field"))
    assert _style(gallery, _EMPTY, "color") == _style(gallery, _ONE, "color")


def check_note_field_text_has_the_size_of_a_text_row(gallery: Page) -> None:
    """note-field: its text is the size of a text row's on the same sheet."""
    assert _style(gallery, _ONE, "fontSize") == _style(gallery, "#demoRowText input", "fontSize")


def check_note_field_grows_with_its_text_and_returns_to_one_line(gallery: Page) -> None:
    """note-field: more lines grow the box, clearing it shrinks back, a short line stays one line."""
    rest = _height(gallery, _EMPTY)
    gallery.locator(_EMPTY).fill("a short line")
    assert _height(gallery, _EMPTY) == rest
    gallery.locator(_EMPTY).fill("one\ntwo\nthree")
    grown = _height(gallery, _EMPTY)
    assert grown > rest + 20, f"three lines left the field at {grown}px"
    gallery.locator(_EMPTY).fill("")
    assert _height(gallery, _EMPTY) == rest, "clearing the field did not return it to one line"
    expect(gallery.locator(_EMPTY)).to_have_attribute("rows", "1")


def check_note_field_scrolls_past_its_cap(gallery: Page) -> None:
    """note-field: text past the cap stops growing at max-height and scrolls inside the field."""
    cap = float(_style(gallery, _LONG, "maxHeight").removesuffix("px"))
    assert _height(gallery, _LONG) == cap
    assert _style(gallery, _LONG, "overflowY") == "auto"
    assert gallery.locator(_LONG).evaluate("el => el.scrollHeight > el.clientHeight")
    # The box stays one line wide of the cap while it holds less: no scrollbar under it.
    assert _style(gallery, _ONE, "overflowY") == "hidden"


def run_note_field_cases(c: Cases, new_gallery: Callable[[], AbstractContextManager[Page]]) -> None:
    """Run every note-field check as its own case, each on a freshly loaded gallery."""
    for check in (
        check_note_field_is_one_line_with_centred_text_in_both_themes,
        check_note_field_text_has_the_size_of_a_text_row,
        check_note_field_grows_with_its_text_and_returns_to_one_line,
        check_note_field_scrolls_past_its_cap,
    ):
        with c.case(check.__name__.removeprefix("check_")), new_gallery() as gallery:
            check(gallery)
