"""The settings row's route: each state as the page reads it, behind the app's guard, with no secret."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from src.google_connection_routes import GoogleConnection, google_connection_router
from src.google_oauth import GMAIL_READONLY
from src.google_oauth.token_store import UseRecorder
from tests.unit.google_oauth._fakes import (
    SECRET,
    FakeCredentials,
    FakeService,
    RefreshError,
    TransportError,
    write_token,
)

COMMAND = "python -m src.google_oauth --token data/token.json --scope gmail.readonly"
PROFILE = {"users.getProfile": {"emailAddress": "someone@example.com"}}


def _guard(request: Request) -> None:
    if request.headers.get("authorization") != "Bearer ok":
        raise HTTPException(status_code=401, detail="sign in")


def _client(token: Path, *, credentials: FakeCredentials | None = None) -> TestClient:
    loaded = credentials or FakeCredentials()
    app = FastAPI()
    app.include_router(google_connection_router(
        [GoogleConnection("gmail", "Gmail", token, (GMAIL_READONLY,), COMMAND)],
        guard=_guard,
        credential_loader=lambda data, scopes: loaded,
        request_factory=object,
        service_builder=lambda api, version, creds: FakeService(PROFILE),
        sleep=lambda seconds: None,
    ))
    return TestClient(app, headers={"authorization": "Bearer ok"})


def _read(client: TestClient) -> tuple[dict[str, Any], str]:
    reply = client.get("/api/google/connection")
    assert reply.status_code == 200
    assert reply.headers["cache-control"] == "no-store"
    (entry,) = reply.json()["connections"]
    return entry, reply.text


@pytest.fixture
def token(tmp_path: Path) -> Path:
    return write_token(tmp_path / "token.json", [GMAIL_READONLY])


def test_connected_sends_the_masked_account_short_scopes_and_last_use(token: Path) -> None:
    UseRecorder(token)()
    entry, text = _read(_client(token))
    assert entry.pop("last_success")
    assert entry == {
        "id": "gmail",
        "label": "Gmail",
        "state": "connected",
        "account": "s***@example.com",
        "scopes": ["gmail.readonly"],
        "consent_command": COMMAND,
    }
    assert SECRET not in text and "someone@example.com" not in text
    assert token.parent.name not in text  # the token's own path never leaves


@pytest.mark.parametrize(
    ("state", "credentials", "has_token"),
    [
        pytest.param("missing", None, False, id="missing"),
        pytest.param(
            "expired",
            FakeCredentials(valid=False, failures=[RefreshError("invalid_grant: " + SECRET, {"error": "invalid_grant"})]),
            True,
            id="expired",
        ),
        pytest.param(
            "unknown",
            FakeCredentials(valid=False, failures=[TransportError(SECRET) for _ in range(5)]),
            True,
            id="unknown",
        ),
    ],
)
def test_each_exception_is_sent_as_its_own_state_without_the_error_text(
    tmp_path: Path, state: str, credentials: FakeCredentials | None, has_token: bool
) -> None:
    token = tmp_path / "token.json"
    if has_token:
        write_token(token, [GMAIL_READONLY])
    entry, text = _read(_client(token, credentials=credentials))
    assert (entry["state"], entry["account"], entry["consent_command"]) == (state, None, COMMAND)
    assert "detail" not in entry
    assert SECRET not in text and token.parent.name not in text


def test_the_route_sits_behind_the_apps_guard(token: Path) -> None:
    client = _client(token)
    client.headers.pop("authorization")
    assert client.get("/api/google/connection").status_code == 401


def test_connections_need_their_own_ids(token: Path) -> None:
    one = GoogleConnection("gmail", "Gmail", token, (GMAIL_READONLY,), COMMAND)
    for declared in ([], [one, one]):
        with pytest.raises(ValueError):
            google_connection_router(declared, guard=_guard)
