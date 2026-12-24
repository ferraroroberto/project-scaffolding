"""The Settings password route (`src/security_routes.py`): one store with the script, behind the app's guard.

Every test points ``APP_PASSWORD_FILE`` at a temp file, so no run reads or
writes the live ``config/app_password.json``. The passwords are fixtures.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from src import password
from src.security_routes import MAX_BODY_BYTES, MAX_LENGTH, PATH, security_router

SECRET = "correct horse battery staple"


def _guard(request: Request) -> None:
    if request.headers.get("authorization") != "Bearer ok":
        raise HTTPException(status_code=401, detail="sign in")


def _client(*, restart: bool = False, legacy: str = "", signed_in: bool = True) -> TestClient:
    app = FastAPI()
    app.include_router(security_router(guard=_guard, restart_needed=lambda: restart, legacy=lambda: legacy))
    return TestClient(app, headers={"authorization": "Bearer ok"} if signed_in else {})


@pytest.fixture
def pw_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "config" / "app_password.json"
    monkeypatch.setenv(password.ENV_VAR, str(target))
    return target


def test_a_password_set_here_is_the_one_the_login_check_accepts(pw_file: Path) -> None:
    client = _client()
    assert client.get(PATH).json() == {"configured": False}
    reply = client.post(PATH, json={"password": SECRET})
    assert reply.status_code == 200
    assert reply.headers["cache-control"] == "no-store"
    assert password.check_password(SECRET)
    assert not password.check_password(SECRET + "!")
    assert client.get(PATH).json() == {"configured": True}


def test_a_password_set_by_the_script_is_the_one_the_route_replaces(
    pw_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("from the terminal\n"))
    assert password.main(["set", "--stdin"]) == 0
    client = _client()
    assert client.get(PATH).json() == {"configured": True}
    assert client.post(PATH, json={"password": SECRET}).status_code == 200
    assert password.check_password(SECRET)
    assert not password.check_password("from the terminal")
    assert password.main(["status"]) == 0


def test_an_old_plaintext_password_counts_as_configured(pw_file: Path) -> None:
    assert _client(legacy="old").get(PATH).json() == {"configured": True}


@pytest.mark.parametrize("needed", [True, False])
def test_the_reply_carries_the_apps_restart_answer(pw_file: Path, needed: bool) -> None:
    reply = _client(restart=needed).post(PATH, json={"password": SECRET}).json()
    assert reply == {"restart_needed": needed, "access_token_created": False}


@pytest.mark.parametrize(
    "body",
    [{"password": ""}, {"password": 1234}, {}, ["x"], {"password": "x" * (MAX_LENGTH + 1)}],
    ids=["empty", "not-a-string", "missing", "not-an-object", "too-long"],
)
def test_an_unusable_body_is_refused_and_stores_nothing(pw_file: Path, body: object) -> None:
    reply = _client().post(PATH, json=body)
    assert reply.status_code == 422
    assert not pw_file.exists()


def test_a_password_under_eight_characters_is_refused_and_eight_is_stored(pw_file: Path) -> None:
    client = _client()
    short = client.post(PATH, json={"password": "7 chars"})
    assert short.status_code == 422
    assert short.json() == {"detail": "the password must be at least 8 characters"}
    assert not pw_file.exists()
    assert client.post(PATH, json={"password": "8 chars!"}).status_code == 200
    assert password.check_password("8 chars!")


def test_the_sheet_shows_the_setters_floor() -> None:
    script = Path(__file__).parents[2] / "app/webapp/static/_vendored/access/security-settings/security-settings.js"
    assert f"const MIN_LENGTH = {password.MIN_LENGTH};" in script.read_text(encoding="utf-8")


def test_a_json_declared_body_that_does_not_parse_is_refused(pw_file: Path) -> None:
    reply = _client().post(PATH, content=b"password=x", headers={"content-type": "application/json"})
    assert reply.status_code == 422
    assert not pw_file.exists()


@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        ("application/x-www-form-urlencoded", b"password=x"),
        ("text/plain", b'{"password": "x"}'),
        ("multipart/form-data; boundary=b", b'{"password": "x"}'),
        ("application/json-seq", b'{"password": "x"}'),
        (None, b'{"password": "x"}'),
    ],
    ids=["form", "text-plain-json", "multipart", "json-lookalike", "no-header"],
)
def test_a_write_not_declared_json_is_refused_before_it_is_read(
    pw_file: Path, content_type: str | None, body: bytes
) -> None:
    headers = {"content-type": content_type} if content_type else {}
    reply = _client().post(PATH, content=body, headers=headers)
    assert reply.status_code == 415
    assert not pw_file.exists()


def test_a_json_write_with_a_charset_is_accepted(pw_file: Path) -> None:
    body = b'{"password": "correct horse battery staple"}'
    reply = _client().post(PATH, content=body, headers={"content-type": "Application/JSON; charset=utf-8"})
    assert reply.status_code == 200
    assert password.check_password(SECRET)


def test_both_routes_sit_behind_the_guard(pw_file: Path) -> None:
    client = _client(signed_in=False)
    assert client.get(PATH).status_code == 401
    assert client.post(PATH, json={"password": SECRET}).status_code == 401
    assert not pw_file.exists()


def test_the_password_never_reaches_the_log_or_a_reply(pw_file: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    client = _client()
    ok = client.post(PATH, json={"password": SECRET})
    refused = client.post(PATH, json={"password": SECRET + "x" * MAX_LENGTH})
    assert SECRET not in ok.text and SECRET not in refused.text
    assert SECRET not in caplog.text
    assert SECRET not in pw_file.read_text(encoding="utf-8")


class _Config:
    """An app's live config: the token its sign-in reads, and a count of saves to disk."""

    def __init__(self, token: str = "") -> None:
        self.auth_token = token
        self.saves = 0

    def store(self, token: str) -> None:
        self.auth_token = token
        self.saves += 1


def _token_app(cfg: _Config) -> FastAPI:
    """The route wired to a token store, plus a sign-in shaped like the adopters' (503 with no token)."""
    app = FastAPI()
    app.include_router(
        security_router(
            guard=_guard,
            restart_needed=lambda: False,
            read_access_token=lambda: cfg.auth_token,
            store_access_token=cfg.store,
        )
    )

    @app.post("/api/login")
    def login(body: dict[str, str]) -> dict[str, str]:
        if not password.is_configured() or not cfg.auth_token:
            raise HTTPException(status_code=503, detail="not configured")
        if not password.check_password(body.get("password", "")):
            raise HTTPException(status_code=401, detail="bad password")
        return {"token": cfg.auth_token}

    return app


def test_a_password_saved_with_no_token_makes_one_and_sign_in_works_at_once(pw_file: Path) -> None:
    cfg = _Config()
    client = TestClient(_token_app(cfg), headers={"authorization": "Bearer ok"})
    assert client.post("/api/login", json={"password": SECRET}).status_code == 503
    reply = client.post(PATH, json={"password": SECRET})
    assert reply.json() == {"restart_needed": False, "access_token_created": True}
    assert len(cfg.auth_token) >= 40 and cfg.saves == 1
    signed_in = client.post("/api/login", json={"password": SECRET})
    assert signed_in.status_code == 200
    assert signed_in.json() == {"token": cfg.auth_token}


def test_an_existing_token_is_never_replaced(pw_file: Path) -> None:
    cfg = _Config(token="already-there")
    client = TestClient(_token_app(cfg), headers={"authorization": "Bearer ok"})
    for _ in range(2):
        assert client.post(PATH, json={"password": SECRET}).json()["access_token_created"] is False
    assert cfg.auth_token == "already-there" and cfg.saves == 0


def test_only_the_first_save_makes_a_token(pw_file: Path) -> None:
    cfg = _Config()
    client = TestClient(_token_app(cfg), headers={"authorization": "Bearer ok"})
    created = [client.post(PATH, json={"password": SECRET}).json()["access_token_created"] for _ in range(2)]
    assert created == [True, False] and cfg.saves == 1


def test_the_token_never_reaches_a_reply_or_the_log(pw_file: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    cfg = _Config()
    client = TestClient(_token_app(cfg), headers={"authorization": "Bearer ok"})
    reply = client.post(PATH, json={"password": SECRET})
    status = client.get(PATH)
    assert cfg.auth_token
    assert cfg.auth_token not in reply.text and cfg.auth_token not in status.text
    assert cfg.auth_token not in caplog.text
    assert "Created the access token" in caplog.text


def test_a_token_reader_without_a_store_is_refused_at_wiring() -> None:
    with pytest.raises(ValueError):
        security_router(guard=_guard, restart_needed=lambda: False, read_access_token=lambda: "")


@pytest.mark.parametrize("streamed", [False, True])
def test_an_oversized_body_is_refused_and_stores_nothing(pw_file: Path, streamed: bool) -> None:
    body = b'{"password": "' + SECRET.encode() + b'"}' + b" " * MAX_BODY_BYTES
    reply = _client().post(PATH, content=iter([body]) if streamed else body, headers={"content-type": "application/json"})
    assert reply.status_code == 413
    assert not pw_file.exists()
