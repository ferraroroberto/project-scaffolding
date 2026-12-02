"""The design-surface capture hook's pure contract, no browser needed.

`surface()` is a no-op with the capture env var unset, rejects a bad name or a
missing capture directory before it touches the page, and in capture mode the
collection hook keeps a test that reaches `surface(` directly or through a repo helper
and deselects the rest.
The page stand-in fails on any use, so none of this can reach a browser; the
in-page capture itself is pinned by `tests/e2e/_surface_hook_checks.py`.
"""

from __future__ import annotations

import codecs
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from playwright.sync_api import Page

from tests.e2e._surface import (
    CAPTURE_ENV,
    SurfaceCaptureError,
    _load_capture_dir,
    pytest_collection_modifyitems,
    surface,
)


def _capture_dir(root: Path) -> Path:
    """A prepared capture directory; its script never runs, the page is untouchable."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "script.js").write_text("(params) => ({})", encoding="utf-8")
    (root / "params.json").write_text("{}", encoding="utf-8")
    return root


class _Untouchable:
    """A page stand-in that fails the test on any use."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"surface() touched the page ({name}) when it must not")


def test_unset_env_is_a_noop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    page = cast(Page, _Untouchable())
    for value in (None, ""):
        if value is None:
            monkeypatch.delenv(CAPTURE_ENV, raising=False)
        else:
            monkeypatch.setenv(CAPTURE_ENV, value)
        # Not even the name is looked at: the gate path is one env lookup.
        surface(page, "Not A Valid Name")
        assert list(tmp_path.iterdir()) == []


def test_misuse_fails_loudly(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    page = cast(Page, _Untouchable())
    monkeypatch.setenv(CAPTURE_ENV, str(_capture_dir(tmp_path / "cap")))
    for bad in ("", "Jobs.Sheet", "jobs sheet", "jobs..sheet", "-jobs", "jobs.", "jobs_sheet"):
        with pytest.raises(ValueError):
            surface(page, bad)
    monkeypatch.setenv(CAPTURE_ENV, str(tmp_path / "missing"))
    with pytest.raises(SurfaceCaptureError):
        surface(page, "jobs.sort-sheet")


def test_bom_prefixed_capture_files_load_the_same(tmp_path: Path) -> None:
    root = _capture_dir(tmp_path / "cap")
    (root / "capture.json").write_text('{"theme_storage_key": "theme"}', encoding="utf-8")
    plain = _load_capture_dir(root)
    for name in ("script.js", "params.json", "capture.json"):
        (root / name).write_bytes(codecs.BOM_UTF8 + (root / name).read_bytes())
    assert _load_capture_dir(root) == plain


def _opens_and_captures() -> None:
    surface(cast(Page, None), "jobs.sort-sheet")


def _delegates_to_a_helper() -> None:
    _opens_and_captures()


def _delegates_two_levels_down() -> None:
    _delegates_to_a_helper()


_HELPERS = SimpleNamespace(open_and_capture=_opens_and_captures)


def _delegates_through_a_namespace_attribute() -> None:
    _HELPERS.open_and_capture()


def _run_flows(*flows: Any) -> None:  # a runner that never captures itself
    return None


def _passes_flows_as_arguments() -> None:
    _run_flows(_helper_test_surface, (_opens_and_captures, {"theme": "dark"}))


def _helper_test_surface() -> None:  # the name merely ends in "surface"
    pass


def _passes_only_non_capturing_flows() -> None:
    _run_flows(_helper_test_surface)


def _calls_a_helper_that_never_captures() -> None:
    _helper_test_surface()
    len("no capture anywhere down this chain")


def _calls_itself() -> None:
    _calls_itself()


def _calls_an_unreadable_helper() -> None:
    _helper_test_surface()
    _UNREADABLE_HELPER()


# A callable defined in repo code whose source cannot be read: unknown, never "does not capture".
_UNREADABLE_HELPER = eval("lambda: None")  # noqa: S307 — no source file backs it


class _Suite:
    def _open(self) -> None:
        surface(cast(Page, None), "jobs.sort-sheet")

    def test_method_helper(self) -> None:
        self._open()


def _items() -> list[Any]:
    return [
        SimpleNamespace(function=_opens_and_captures),
        SimpleNamespace(function=_delegates_to_a_helper),
        SimpleNamespace(function=_delegates_two_levels_down),
        SimpleNamespace(function=_delegates_through_a_namespace_attribute),
        SimpleNamespace(function=_Suite.test_method_helper, cls=_Suite),
        SimpleNamespace(function=_passes_flows_as_arguments),
        SimpleNamespace(function=_passes_only_non_capturing_flows),
        SimpleNamespace(function=_helper_test_surface),
        SimpleNamespace(function=_calls_a_helper_that_never_captures),
        SimpleNamespace(function=_calls_itself),
        SimpleNamespace(function=_calls_an_unreadable_helper),
        SimpleNamespace(),  # no python function at all
        SimpleNamespace(function=len),  # source unreadable: unknown, so kept
    ]


_KEPT = [
    _opens_and_captures,
    _delegates_to_a_helper,
    _delegates_two_levels_down,
    _delegates_through_a_namespace_attribute,
    _Suite.test_method_helper,
    _passes_flows_as_arguments,
    _calls_an_unreadable_helper,
    len,
]


def _config() -> tuple[Any, list[Any]]:
    deselected: list[Any] = []
    config = SimpleNamespace(
        rootpath=Path(__file__).resolve().parents[2],
        hook=SimpleNamespace(pytest_deselected=lambda items: deselected.extend(items)),
    )
    return config, deselected


def test_capture_mode_keeps_tests_that_reach_surface_and_drops_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    config, deselected = _config()

    monkeypatch.delenv(CAPTURE_ENV, raising=False)
    items = _items()
    pytest_collection_modifyitems(cast(pytest.Config, config), items)
    assert len(items) == len(_items()) and deselected == []

    monkeypatch.setenv(CAPTURE_ENV, "somewhere")
    items = _items()
    pytest_collection_modifyitems(cast(pytest.Config, config), items)
    assert [getattr(i, "function", None) for i in items] == _KEPT
    assert [getattr(i, "function", None) for i in deselected] == [
        _passes_only_non_capturing_flows,
        _helper_test_surface,
        _calls_a_helper_that_never_captures,
        _calls_itself,
        None,
    ]


def test_capture_mode_logs_how_each_test_was_kept(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    config, _ = _config()
    monkeypatch.setenv(CAPTURE_ENV, "somewhere")
    with caplog.at_level(logging.INFO, logger="tests.e2e._surface"):
        pytest_collection_modifyitems(cast(pytest.Config, config), _items())
    messages = [r.getMessage() for r in caplog.records if r.name == "tests.e2e._surface"]
    assert len(messages) == 1  # once per run
    assert "direct=1" in messages[0] and "helper=5" in messages[0]
    assert "unreadable=2" in messages[0] and "deselected=5" in messages[0]


def test_capture_mode_warns_when_nothing_is_kept(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    config, _ = _config()
    monkeypatch.setenv(CAPTURE_ENV, "somewhere")
    items = [SimpleNamespace(function=_helper_test_surface)]
    with caplog.at_level(logging.INFO, logger="tests.e2e._surface"):
        pytest_collection_modifyitems(cast(pytest.Config, config), items)
    assert items == []
    assert any(r.levelno == logging.WARNING and "kept=0" in r.getMessage() for r in caplog.records)
