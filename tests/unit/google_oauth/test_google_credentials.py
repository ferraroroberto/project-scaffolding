"""The shared client, the consent, and an app's own token."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.google_oauth import (
    CALENDAR_EVENTS,
    GMAIL_READONLY,
    ConsentError,
    GoogleApiError,
    MissingScopeError,
    MissingTokenError,
    SharedClientError,
    TokenExpiredError,
    TransientNetworkError,
    authorize,
    load_credentials,
    shared_client_path,
)
from src.google_oauth.consent import main
from src.google_oauth.token_store import write_atomically
from tests.unit.google_oauth._fakes import SECRET, FakeCredentials, RefreshError, TransportError, write_token


def _load(token: Path, credentials: FakeCredentials, sleeps: list[float] | None = None) -> Any:
    return load_credentials(
        token,
        [CALENDAR_EVENTS],
        credential_loader=lambda data, scopes: credentials,
        request_factory=object,
        sleep=(sleeps if sleeps is not None else []).append,
    )


# --------------------------------------------------------------- shared client


def test_the_shared_client_sits_in_the_fleet_config_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("FLEET_GOOGLE_OAUTH_CLIENT")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert shared_client_path() == tmp_path / "fleet" / "google" / "oauth_client.json"


@pytest.mark.parametrize("marker", ["folder", "file"])
def test_a_client_inside_a_checkout_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, marker: str
) -> None:
    git = tmp_path / "repo" / ".git"
    git.parent.mkdir()
    if marker == "folder":
        git.mkdir()
    else:
        git.write_text("gitdir: elsewhere", encoding="utf-8")
    monkeypatch.setenv("FLEET_GOOGLE_OAUTH_CLIENT", str(tmp_path / "repo" / "auth" / "client.json"))
    with pytest.raises(SharedClientError, match="outside every repo"):
        shared_client_path()


def test_a_relative_client_path_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLEET_GOOGLE_OAUTH_CLIENT", "client.json")
    with pytest.raises(SharedClientError, match="not absolute"):
        shared_client_path()


# --------------------------------------------------------------- consent


class _Flow:
    def __init__(self, result: Any) -> None:
        self.result = result

    def run_local_server(self, **kwargs: Any) -> Any:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def client_file() -> Path:
    path = shared_client_path()
    path.parent.mkdir(parents=True)
    path.write_text("{}", encoding="utf-8")
    return path


def test_consent_uses_the_shared_client_and_saves_the_apps_token(client_file: Path, tmp_path: Path) -> None:
    asked: list[Any] = []

    def flow(client: str, scopes: list[str]) -> _Flow:
        asked.append((client, scopes))
        return _Flow(FakeCredentials())

    token = tmp_path / "app" / "token.json"
    authorize(token, [CALENDAR_EVENTS], flow_loader=flow)
    assert asked == [(str(client_file), [CALENDAR_EVENTS])]
    assert json.loads(token.read_text(encoding="utf-8"))["scopes"] == [CALENDAR_EVENTS]


def test_consent_without_the_client_file_says_where_it_goes(tmp_path: Path) -> None:
    with pytest.raises(SharedClientError, match="no shared Google client file"):
        authorize(tmp_path / "token.json", [CALENDAR_EVENTS], flow_loader=lambda client, scopes: _Flow(None))


def _unticked() -> FakeCredentials:
    credentials = FakeCredentials()
    credentials.granted_scopes = []
    return credentials


@pytest.mark.parametrize(
    "result",
    [
        pytest.param(Warning("Scope has changed " + SECRET), id="scope-changed"),
        pytest.param(FakeCredentials(refresh_token=None), id="no-refresh-token"),
        pytest.param(_unticked(), id="box-left-unticked"),
    ],
)
@pytest.mark.usefixtures("client_file")
def test_a_consent_that_falls_short_saves_nothing(tmp_path: Path, result: Any) -> None:
    token = tmp_path / "token.json"
    with pytest.raises(ConsentError) as caught:
        authorize(token, [CALENDAR_EVENTS], flow_loader=lambda client, scopes: _Flow(result))
    assert not token.exists()
    assert SECRET not in str(caught.value)


def test_a_consent_needs_a_scope(tmp_path: Path) -> None:
    with pytest.raises(ConsentError, match="no scope"):
        authorize(tmp_path / "token.json", [])


def test_the_command_fails_without_the_client_file(tmp_path: Path) -> None:
    assert main(["--token", str(tmp_path / "token.json"), "--scope", "calendar.events"]) == 1


def test_the_command_offers_no_broader_scope(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(["--token", str(tmp_path / "token.json"), "--scope", "gmail.send"])


# --------------------------------------------------------------- the app's token


def test_a_valid_token_is_not_refreshed_or_rewritten(tmp_path: Path) -> None:
    token = write_token(tmp_path / "token.json")
    before = token.read_text(encoding="utf-8")
    assert _load(token, FakeCredentials()).refreshes == 0
    assert token.read_text(encoding="utf-8") == before


def test_a_run_out_token_is_refreshed_and_saved(tmp_path: Path) -> None:
    token = write_token(tmp_path / "token.json")
    assert _load(token, FakeCredentials(valid=False)).valid
    assert json.loads(token.read_text(encoding="utf-8"))["token"] == "refreshed"
    assert [path.name for path in tmp_path.iterdir()] == ["token.json"]


def test_a_dropped_connection_is_retried(tmp_path: Path) -> None:
    sleeps: list[float] = []
    credentials = FakeCredentials(valid=False, failures=[TransportError(SECRET), TransportError(SECRET)])
    assert _load(write_token(tmp_path / "token.json"), credentials, sleeps).refreshes == 3
    assert sleeps == [2.0, 4.0]


def test_an_unreachable_google_is_not_an_auth_failure(tmp_path: Path) -> None:
    credentials = FakeCredentials(valid=False, failures=[TransportError(SECRET)] * 3)
    with pytest.raises(TransientNetworkError) as caught:
        _load(write_token(tmp_path / "token.json"), credentials)
    assert SECRET not in str(caught.value)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        pytest.param(RefreshError("invalid_grant: " + SECRET), TokenExpiredError, id="revoked"),
        pytest.param(RefreshError("invalid_client: " + SECRET), GoogleApiError, id="client-refused"),
    ],
)
def test_a_refused_refresh_is_never_retried(
    tmp_path: Path, error: Exception, expected: type[Exception]
) -> None:
    credentials = FakeCredentials(valid=False, failures=[error, error])
    with pytest.raises(expected) as caught:
        _load(write_token(tmp_path / "token.json"), credentials)
    assert credentials.refreshes == 1
    assert SECRET not in str(caught.value)
    assert caught.value.__suppress_context__


def test_the_token_is_loaded_with_its_own_grant(tmp_path: Path) -> None:
    token = write_token(tmp_path / "token.json", [CALENDAR_EVENTS, GMAIL_READONLY])
    seen: list[list[str]] = []

    def loader(data: dict[str, Any], scopes: list[str]) -> FakeCredentials:
        seen.append(scopes)
        return FakeCredentials()

    load_credentials(token, [GMAIL_READONLY], credential_loader=loader, request_factory=object)
    assert seen == [[CALENDAR_EVENTS, GMAIL_READONLY]]


def test_a_missing_scope_stops_before_any_network_call(tmp_path: Path) -> None:
    credentials = FakeCredentials(valid=False)
    with pytest.raises(MissingScopeError):
        _load(write_token(tmp_path / "token.json", [GMAIL_READONLY]), credentials)
    assert credentials.refreshes == 0


def test_no_token_is_its_own_error(tmp_path: Path) -> None:
    with pytest.raises(MissingTokenError):
        _load(tmp_path / "absent.json", FakeCredentials())


def test_a_failed_save_leaves_the_old_token_and_no_stray_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = write_token(tmp_path / "token.json")
    before = token.read_text(encoding="utf-8")

    def refuse(source: Any, target: Any) -> None:
        raise PermissionError

    monkeypatch.setattr("src.google_oauth.token_store.os.replace", refuse)
    with pytest.raises(PermissionError):
        write_atomically(token, "new")
    assert token.read_text(encoding="utf-8") == before
    assert [path.name for path in tmp_path.iterdir()] == ["token.json"]
