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
from src.security_routes import MAX_LENGTH, PATH, security_router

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
    assert _client(restart=needed).post(PATH, json={"password": SECRET}).json() == {"restart_needed": needed}


@pytest.mark.parametrize(
    "body",
    [{"password": ""}, {"password": 1234}, {}, ["x"], {"password": "x" * (MAX_LENGTH + 1)}],
    ids=["empty", "not-a-string", "missing", "not-an-object", "too-long"],
)
def test_an_unusable_body_is_refused_and_stores_nothing(pw_file: Path, body: object) -> None:
    reply = _client().post(PATH, json=body)
    assert reply.status_code == 422
    assert not pw_file.exists()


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
