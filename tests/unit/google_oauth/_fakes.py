"""Fakes for Google's client libraries: no network, no real token, no installed library.

A token here is a dict of obviously invented values. ``SECRET`` stands in for
every value that must never reach a message, so a test can search for it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.google_oauth.scopes import CALENDAR_EVENTS

SECRET = "never-show-this"


class RefreshError(Exception):
    """Named as google-auth's, which the package recognises by class name."""


class TransportError(Exception):
    """Named as google-auth's, which the package recognises by class name."""


class HttpError(Exception):
    """An API failure carrying ``resp.status``, as googleapiclient's does."""

    def __init__(self, status: int) -> None:
        super().__init__(f"{status} {SECRET}")
        self.resp = type("Resp", (), {"status": status})()


class FakeCredentials:
    """The part of google-auth's Credentials the package touches."""

    def __init__(
        self, *, valid: bool = True, refresh_token: str | None = SECRET, failures: list[Exception] | None = None
    ) -> None:
        self.valid = valid
        self.refresh_token = refresh_token
        self.failures = list(failures or [])
        self.refreshes = 0
        self.scopes = [CALENDAR_EVENTS]
        self.granted_scopes: list[str] | None = None

    def refresh(self, request: Any) -> None:
        self.refreshes += 1
        if self.failures:
            raise self.failures.pop(0)
        self.valid = True

    def to_json(self) -> str:
        return json.dumps({"refresh_token": SECRET, "token": "refreshed", "scopes": self.scopes})


def write_token(path: Path, scopes: list[str] | None = None) -> Path:
    """Write an invented token file granted ``scopes``."""
    granted = [CALENDAR_EVENTS] if scopes is None else scopes
    path.write_text(json.dumps({"refresh_token": SECRET, "scopes": granted}), encoding="utf-8")
    return path


class FakeService:
    """Stands in for a discovery service: any chain of calls ends in one recorded request.

    ``answers`` maps a method path (``"events.delete"``) to what its execute
    returns: a value, an exception to raise, or a callable given the arguments.
    """

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def __getattr__(self, name: str) -> Callable[..., Any]:
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda: _Resource(self, name)


class _Resource:
    def __init__(self, service: FakeService, path: str) -> None:
        self._service = service
        self._path = path

    def __getattr__(self, name: str) -> Callable[..., Any]:
        path = f"{self._path}.{name}"

        def method(**kwargs: Any) -> Any:
            return _Request(self._service, path, kwargs) if kwargs else _Resource(self._service, path)

        return method


class _Request:
    def __init__(self, service: FakeService, path: str, kwargs: dict[str, Any]) -> None:
        self._service, self._path, self._kwargs = service, path, kwargs

    def execute(self, num_retries: int = 0) -> Any:
        self._service.calls.append((self._path, {**self._kwargs, "num_retries": num_retries}))
        answer = self._service.answers[self._path]
        if isinstance(answer, Exception):
            raise answer
        return answer(**self._kwargs) if callable(answer) else answer
