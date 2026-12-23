"""The status function: connected needs a live answer, and anything unread is unknown."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from src.google_oauth import (
    CALENDAR_EVENTS,
    CALENDAR_READONLY,
    CONNECTED,
    EXPIRED,
    GMAIL_READONLY,
    MISSING,
    UNKNOWN,
    ConnectionStatus,
    connection_status,
)
from src.google_oauth.token_store import UseRecorder, last_use_path
from tests.unit.google_oauth._fakes import (
    SECRET,
    FakeCredentials,
    FakeService,
    HttpError,
    RefreshError,
    TransportError,
    write_token,
)

PROFILE = {"users.getProfile": {"emailAddress": "someone@example.com"}}


def _status(
    token: Path,
    *,
    required: tuple[str, ...] = (GMAIL_READONLY,),
    credentials: FakeCredentials | None = None,
    answers: dict[str, Any] | None = None,
) -> ConnectionStatus:
    service = FakeService(PROFILE if answers is None else answers)
    loaded = credentials or FakeCredentials()
    return connection_status(
        token,
        required,
        credential_loader=lambda data, scopes: loaded,
        request_factory=object,
        service_builder=lambda api, version, creds: service,
        sleep=lambda seconds: None,
    )


@pytest.fixture
def token(tmp_path: Path) -> Path:
    return write_token(tmp_path / "token.json", [GMAIL_READONLY])


def test_connected_shows_a_masked_account_the_scopes_and_the_last_use(token: Path) -> None:
    UseRecorder(token)()
    status = _status(token)
    assert (status.state, status.account, status.scopes) == (CONNECTED, "s***@example.com", (GMAIL_READONLY,))
    assert status.last_success is not None


def test_the_probe_is_not_a_use(token: Path) -> None:
    assert _status(token).last_success is None
    assert not last_use_path(token).exists()


@pytest.mark.parametrize(
    ("scope", "answers", "account"),
    [
        pytest.param(
            CALENDAR_READONLY, {"calendars.get": {"id": "someone@example.com"}}, "s***@example.com", id="readonly"
        ),
        pytest.param(
            CALENDAR_EVENTS,
            {"events.list": {"items": [
                {"creator": {"email": "other@example.com"}, "organizer": {"email": "someone@example.com", "self": True}},
            ]}},
            "s***@example.com",
            id="events",
        ),
        pytest.param(CALENDAR_EVENTS, {"events.list": {}}, None, id="events-account-not-named"),
    ],
)
def test_a_calendar_token_is_probed_with_what_it_may_read(
    tmp_path: Path, scope: str, answers: dict[str, Any], account: str | None
) -> None:
    token = write_token(tmp_path / "token.json", [scope])
    status = _status(token, required=(scope,), answers=answers)
    assert (status.state, status.account) == (CONNECTED, account)


def test_no_token_is_missing(tmp_path: Path) -> None:
    status = _status(tmp_path / "absent.json")
    assert (status.state, status.account, status.scopes) == (MISSING, None, ())


def test_a_grant_without_a_needed_scope_is_missing(token: Path) -> None:
    status = _status(token, required=(GMAIL_READONLY, CALENDAR_EVENTS))
    assert status.state == MISSING
    assert status.scopes == (GMAIL_READONLY,)
    assert CALENDAR_EVENTS in status.detail


@pytest.mark.parametrize(
    "credentials",
    [
        pytest.param(
            FakeCredentials(valid=False, failures=[RefreshError("invalid_grant: " + SECRET, {"error": "invalid_grant"})]),
            id="revoked",
        ),
        pytest.param(FakeCredentials(valid=False, refresh_token=None), id="no-refresh-token"),
    ],
)
def test_a_grant_google_refuses_is_expired(token: Path, credentials: FakeCredentials) -> None:
    status = _status(token, credentials=credentials)
    assert status.state == EXPIRED
    assert SECRET not in repr(status)


def test_an_unauthorized_probe_is_expired(token: Path) -> None:
    assert _status(token, answers={"users.getProfile": HttpError(401)}).state == EXPIRED


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="empty"),
        pytest.param('{"refresh_token": "' + SECRET, id="half-written"),
        pytest.param("[]", id="not-an-object"),
        pytest.param(json.dumps({"refresh_token": SECRET}), id="no-scopes"),
        pytest.param(json.dumps({"refresh_token": SECRET, "scopes": [1]}), id="scopes-not-text"),
    ],
)
def test_an_unreadable_token_is_unknown(tmp_path: Path, text: str) -> None:
    token = tmp_path / "token.json"
    token.write_text(text, encoding="utf-8")
    status = _status(token)
    assert (status.state, status.account, status.scopes) == (UNKNOWN, None, ())
    assert SECRET not in repr(status)


def test_a_token_file_that_is_not_utf8_is_unknown(tmp_path: Path) -> None:
    token = tmp_path / "token.json"
    token.write_bytes(b"\xff\xfe\x00\x81")
    assert _status(token).state == UNKNOWN


def test_a_token_path_that_cannot_be_opened_is_unknown_not_missing(tmp_path: Path) -> None:
    folder = tmp_path / "token.json"
    folder.mkdir()
    assert _status(folder).state == UNKNOWN


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(HttpError(403), id="denied"),
        pytest.param(HttpError(500), id="server-error"),
        pytest.param(TimeoutError(SECRET), id="timeout"),
        pytest.param(ConnectionError(SECRET), id="no-network"),
        pytest.param(None, id="unexpected-shape"),
    ],
)
def test_a_failed_probe_is_unknown(token: Path, answer: Any, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    status = _status(token, answers={"users.getProfile": answer})
    assert (status.state, status.account) == (UNKNOWN, None)
    assert SECRET not in repr(status) + caplog.text


@pytest.mark.parametrize(
    "failures",
    [
        pytest.param([TransportError(SECRET)] * 3, id="google-unreachable"),
        pytest.param([RefreshError("invalid_client: " + SECRET, {"error": "invalid_client"})], id="client-refused"),
        pytest.param([RuntimeError(SECRET)], id="anything-else"),
    ],
)
def test_a_refresh_that_proves_nothing_is_unknown(token: Path, failures: list[Exception]) -> None:
    status = _status(token, credentials=FakeCredentials(valid=False, failures=failures))
    assert status.state == UNKNOWN
    assert SECRET not in repr(status)


def test_a_malformed_token_field_is_unknown(token: Path) -> None:
    def refuse(data: dict[str, Any], scopes: list[str]) -> Any:
        raise ValueError(SECRET)

    status = connection_status(token, [GMAIL_READONLY], credential_loader=refuse, request_factory=object)
    assert status.state == UNKNOWN
    assert SECRET not in repr(status)


def test_a_scope_the_probe_cannot_check_is_unknown(tmp_path: Path) -> None:
    token = write_token(tmp_path / "token.json", ["https://example.com/other"])
    assert _status(token, required=()).state == UNKNOWN


def test_without_the_google_libraries_the_state_is_unknown(token: Path) -> None:
    status = connection_status(token, [GMAIL_READONLY])
    assert status.state == UNKNOWN
    assert "not installed" in status.detail


def test_an_unreadable_last_use_note_is_not_a_time(token: Path) -> None:
    last_use_path(token).write_text("{}", encoding="utf-8")
    status = _status(token)
    assert (status.state, status.last_success) == (CONNECTED, None)
