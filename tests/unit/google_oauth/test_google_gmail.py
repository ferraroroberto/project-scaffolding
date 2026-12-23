"""The read-only Gmail client and its mailbox facade."""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import Any

import pytest

from src.google_oauth import (
    GMAIL_READONLY,
    GmailLabel,
    GmailMailbox,
    GmailSearch,
    GmailSender,
    GoogleApiError,
    GoogleGmailClient,
    build_gmail_client,
    masked_email_address,
    normalize_message,
)
from src.google_oauth.token_store import read_last_use
from tests.unit.google_oauth._fakes import SECRET, FakeCredentials, FakeService, HttpError, write_token


def _message(message_id: str, when: int, html: str = "<style>x</style><p>Hello</p>") -> dict[str, Any]:
    return {
        "id": message_id,
        "internalDate": str(when),
        "payload": {
            "mimeType": "text/html",
            "headers": [{"name": "From", "value": "A <a@example.com>"}, {"name": "Subject", "value": "Hi"}],
            "body": {"data": base64.urlsafe_b64encode(html.encode()).decode().rstrip("=")},
        },
    }


def test_a_message_becomes_text_without_markup() -> None:
    message = normalize_message(_message("m1", 0))
    assert message.text == "Subject: Hi\n\nHello"
    assert (message.sender_name, message.sender_address) == ("A", "a@example.com")


def test_listing_follows_pages_and_records_the_use(tmp_path: Path) -> None:
    def pages(**kwargs: Any) -> dict[str, Any]:
        if "pageToken" in kwargs:
            return {"messages": [{"id": "b"}]}
        return {"messages": [{"id": "a"}], "nextPageToken": "t"}

    token = write_token(tmp_path / "token.json", [GMAIL_READONLY])
    service = FakeService({"users.messages.list": pages})
    client = build_gmail_client(
        token,
        credential_loader=lambda data, scopes: FakeCredentials(),
        request_factory=object,
        service_builder=lambda api, version, credentials: service,
    )
    assert GmailMailbox(client).search_ids(GmailSearch(query="from:a", lookback_days=2)) == ["a", "b"]
    assert service.calls[0][1]["q"] == "from:a newer_than:2d"
    assert read_last_use(token) is not None


class _Batch:
    """A batch that fails each id in ``failing`` the first time it is asked for."""

    def __init__(self, callback: Any, failing: dict[str, Exception]) -> None:
        self._callback, self._failing, self._ids = callback, failing, list[str]()

    def add(self, request: Any, request_id: str) -> None:
        self._ids.append(request_id)

    def execute(self) -> None:
        for message_id in self._ids:
            error = self._failing.pop(message_id, None)
            self._callback(message_id, None if error else {"id": message_id}, error)


def _batch_client(failing: dict[str, Exception]) -> GoogleGmailClient:
    service = FakeService({})
    service.new_batch_http_request = lambda callback: _Batch(callback, failing)  # type: ignore[method-assign]
    return GoogleGmailClient(service)


def test_a_rate_limited_message_is_retried_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("src.google_oauth.gmail_client.time.sleep", sleeps.append)
    ids = [f"m{number}" for number in range(51)]
    messages = _batch_client({"m3": HttpError(429)}).get_messages(ids)
    assert [message["id"] for message in messages] == ids
    assert sleeps == [1, 1.0], "one backoff for the limited message, one pause between batches"


def test_a_refused_message_fails_the_read_without_its_content(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr("src.google_oauth.gmail_client.time.sleep", lambda seconds: None)
    with pytest.raises(GoogleApiError) as caught:
        GmailMailbox(_batch_client({"m1": HttpError(403)})).messages_by_ids(["m1"])
    assert caught.value.status == 403
    assert SECRET not in str(caught.value) + caplog.text


def test_a_whitelist_gives_each_message_one_owner() -> None:
    service = FakeService({"users.labels.list": {"labels": [{"name": "News", "id": "L1"}]}})
    sources = GmailMailbox(GoogleGmailClient(service)).resolve_sources(
        senders=(GmailSender("A@example.com", "A"),), labels=(GmailLabel("News", "News"),)
    )
    assert [source.source_id for source in sources] == ["sender:a@example.com", "label:L1"]
    assert sources[1].search.query == "-from:a@example.com"


@pytest.mark.parametrize(
    ("address", "masked"),
    [("someone@example.com", "s***@example.com"), ("nobody", "***"), ("", "***")],
)
def test_an_address_is_masked(address: str, masked: str) -> None:
    assert masked_email_address(address) == masked
