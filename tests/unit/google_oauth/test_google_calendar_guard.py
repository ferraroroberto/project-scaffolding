"""The delete guard: only a fleet event, only after its backup, never on a dry run."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from src.google_oauth import (
    CALENDAR_EVENTS,
    MARKER_FILTER,
    BackupFailedError,
    CalendarClient,
    GoogleApiError,
    MarkerGuardError,
    build_calendar_client,
    normalize_event,
)
from src.google_oauth.calendar import with_marker
from src.google_oauth.token_store import read_last_use
from tests.unit.google_oauth._fakes import SECRET, FakeCredentials, FakeService, HttpError, write_token

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
PLAIN: dict[str, Any] = {"id": "ev1", "summary": "Swimming", "start": {"date": "2026-01-03"}, "end": {"date": "2026-01-04"}}
MARKED = with_marker(PLAIN, app="demo-app")


def _client(service: FakeService, root: Path) -> CalendarClient:
    return CalendarClient(service, app="demo-app", backup_root=root, now=lambda: NOW)


def test_unmarked_event_is_refused_before_any_api_call(tmp_path: Path) -> None:
    service = FakeService({})
    with pytest.raises(MarkerGuardError, match="did not create it"):
        _client(service, tmp_path).delete_event(PLAIN, calendar_id="primary", reason="test")
    assert service.calls == []
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "private",
    [
        pytest.param({"fleet_event": "0"}, id="wrong-value"),
        pytest.param({"fleet_app": "demo-app"}, id="app-without-marker"),
        pytest.param("fleet_event=1", id="malformed"),
    ],
)
def test_only_the_exact_marker_counts(tmp_path: Path, private: Any) -> None:
    service = FakeService({})
    event = {**PLAIN, "extendedProperties": {"private": private}}
    with pytest.raises(MarkerGuardError):
        _client(service, tmp_path).delete_event(event, calendar_id="primary", reason="test")
    assert service.calls == []


def test_a_shared_marker_is_not_the_private_one(tmp_path: Path) -> None:
    """Anyone invited to an event can write its shared properties."""
    event = {**PLAIN, "extendedProperties": {"shared": {"fleet_event": "1"}}}
    with pytest.raises(MarkerGuardError):
        _client(FakeService({}), tmp_path).delete_event(event, calendar_id="primary", reason="test")


def test_a_marker_the_caller_forged_is_refused_by_the_live_copy(tmp_path: Path) -> None:
    service = FakeService({"events.get": PLAIN})
    with pytest.raises(MarkerGuardError):
        _client(service, tmp_path).delete_event(MARKED, calendar_id="primary", reason="test")
    assert service.names() == ["events.get"]
    assert list(tmp_path.iterdir()) == []


def test_a_live_copy_of_another_event_is_refused(tmp_path: Path) -> None:
    service = FakeService({"events.get": {**MARKED, "id": "other"}})
    with pytest.raises(MarkerGuardError, match="Google returned event"):
        _client(service, tmp_path).delete_event(MARKED, calendar_id="primary", reason="test")
    assert service.names() == ["events.get"]


def test_an_event_with_no_id_is_refused(tmp_path: Path) -> None:
    service = FakeService({})
    with pytest.raises(MarkerGuardError, match="no id"):
        _client(service, tmp_path).delete_event({**MARKED, "id": ""}, calendar_id="primary", reason="test")
    assert service.calls == []


def test_marked_delete_writes_its_backup_first(tmp_path: Path) -> None:
    live = {**MARKED, "summary": "Swimming, moved"}
    seen: list[dict[str, Any]] = []

    def delete(**_: Any) -> None:
        seen.extend(json.loads(path.read_text(encoding="utf-8")) for path in tmp_path.rglob("*.json"))

    service = FakeService({"events.get": live, "events.delete": delete})
    result = _client(service, tmp_path).delete_event(MARKED, calendar_id="me@example.com", reason="test")

    assert seen == [live], "the backup was on disk, holding Google's copy, when the delete was sent"
    assert service.calls[-1] == (
        "events.delete", {"calendarId": "me@example.com", "eventId": "ev1", "num_retries": 0},
    )
    assert result.backup == tmp_path / "2026-01-02" / "me_example.com-ev1-030405000000.json"
    assert not result.dry_run


def test_no_backup_means_no_delete(tmp_path: Path) -> None:
    blocked = tmp_path / "a-file"
    blocked.write_text("", encoding="utf-8")
    service = FakeService({"events.get": MARKED})
    with pytest.raises(BackupFailedError):
        _client(service, blocked).delete_event(MARKED, calendar_id="primary", reason="test")
    assert service.names() == ["events.get"]


def test_a_backup_is_never_overwritten(tmp_path: Path) -> None:
    service = FakeService({"events.get": MARKED, "events.delete": ""})
    client = _client(service, tmp_path)
    client.delete_event(MARKED, calendar_id="primary", reason="test")
    with pytest.raises(BackupFailedError):
        client.delete_event(MARKED, calendar_id="primary", reason="test")
    assert service.names().count("events.delete") == 1


def test_dry_run_writes_nothing_and_deletes_nothing(tmp_path: Path) -> None:
    service = FakeService({"events.get": MARKED})
    result = _client(service, tmp_path).delete_event(MARKED, calendar_id="primary", reason="test", dry_run=True)
    assert result.dry_run
    assert service.names() == ["events.get"]
    assert list(tmp_path.iterdir()) == []


def test_dry_run_still_refuses_an_unmarked_event(tmp_path: Path) -> None:
    with pytest.raises(MarkerGuardError):
        _client(FakeService({}), tmp_path).delete_event(PLAIN, calendar_id="primary", reason="test", dry_run=True)


def test_insert_always_marks_and_keeps_other_properties(tmp_path: Path) -> None:
    service = FakeService({"events.insert": lambda **kwargs: {**kwargs["body"], "id": "new"}})
    event = {"summary": "x", "extendedProperties": {"private": {"source": "a"}, "shared": {"b": "c"}}}
    created = _client(service, tmp_path).insert_event(calendar_id="primary", event=event)
    assert created["extendedProperties"] == {
        "private": {"source": "a", "fleet_event": "1", "fleet_app": "demo-app"},
        "shared": {"b": "c"},
    }
    assert event["extendedProperties"] == {"private": {"source": "a"}, "shared": {"b": "c"}}


def test_an_event_needs_a_named_app() -> None:
    with pytest.raises(ValueError, match="must be named"):
        with_marker(PLAIN, app=" ")


def test_list_follows_pages_and_filters_on_the_server(tmp_path: Path) -> None:
    def pages(**kwargs: Any) -> dict[str, Any]:
        if "pageToken" in kwargs:
            return {"items": [{"id": "b"}]}
        return {"items": [{"id": "a"}], "nextPageToken": "t"}

    service = FakeService({"events.list": pages})
    events = _client(service, tmp_path).list_events(
        calendar_id="primary", time_min=NOW, time_max=NOW, private_extended_property=MARKER_FILTER
    )
    assert [event["id"] for event in events] == ["a", "b"]
    assert {call["privateExtendedProperty"] for _, call in service.calls} == {"fleet_event=1"}


def test_an_api_failure_shows_its_class_and_no_content(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    service = FakeService({"events.get": HttpError(403)})
    with pytest.raises(GoogleApiError) as caught:
        _client(service, tmp_path).get_event(calendar_id="primary", event_id="ev1")
    assert caught.value.status == 403
    assert caught.value.__suppress_context__
    assert SECRET not in str(caught.value) + caplog.text


def test_a_built_client_records_its_last_use(tmp_path: Path) -> None:
    token = write_token(tmp_path / "token.json")
    service = FakeService({"calendarList.get": {"accessRole": "owner"}})
    client = build_calendar_client(
        token,
        app="demo-app",
        scopes=[CALENDAR_EVENTS],
        backup_root=tmp_path / "backups",
        credential_loader=lambda data, scopes: FakeCredentials(),
        request_factory=object,
        service_builder=lambda api, version, credentials: service,
    )
    assert read_last_use(token) is None
    assert client.calendar_access_role("primary") == "owner"
    assert read_last_use(token) is not None


def test_normalize_event_carries_the_private_properties() -> None:
    event = normalize_event(
        {**MARKED, "hangoutLink": "https://meet.google.com/x", "start": {"dateTime": "2026-01-03T10:00:00Z"}},
        calendar_id="primary",
    )
    assert event.extended_private == {"fleet_event": "1", "fleet_app": "demo-app"}
    assert event.start == datetime(2026, 1, 3, 10, tzinfo=UTC)
    assert event.end.tzinfo is not None and event.all_day
    assert event.video_link == "https://meet.google.com/x"
