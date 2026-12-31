"""The cases of the vendored Settings rows that ship their own behaviour, run as one set."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from playwright.sync_api import Page

from tests.e2e._cases import Cases
from tests.e2e.components._auto_update_checks import run_auto_update_cases
from tests.e2e.components._data_structure_checks import run_data_structure_cases
from tests.e2e.components._fullscreen_checks import run_fullscreen_cases
from tests.e2e.components._google_connection_checks import run_google_connection_cases
from tests.e2e.components._row_control_checks import run_row_control_cases


def run_settings_row_cases(
    c: Cases,
    new_gallery: Callable[[], AbstractContextManager[Page]],
    new_page: Callable[..., AbstractContextManager[Page]],
    static_server: str,
) -> None:
    """Run the row control, full-screen, Google connection, auto-update and data structure row checks."""
    run_row_control_cases(c, new_gallery)
    run_fullscreen_cases(c, new_gallery, new_page, static_server)
    run_google_connection_cases(c, new_gallery)
    run_auto_update_cases(c, new_gallery)
    run_data_structure_cases(c, new_gallery)
