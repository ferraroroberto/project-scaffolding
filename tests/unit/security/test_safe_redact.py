"""Text that leaves the app through a log, an error answer or an export carries no credential and no address."""

from __future__ import annotations

import io
import logging
import sys
import time
from pathlib import Path

import pytest

from src.safe_files.safe_redact import HIDDEN, RedactingFilter, error_reply, masked, redact, redact_data

VALUE = "Tr0ub4dor-and-3"


@pytest.mark.parametrize("text", [
    f"password={VALUE}",
    f"DB_PASSWORD: {VALUE}",
    f'{{"client_secret": "{VALUE} with \\" a quote {VALUE}", "n": 1}}',
    f"{{'api_key': '{VALUE}'}}",
    f"Authorization: Bearer {VALUE}",
    f"headers={{'Authorization': 'Bearer {VALUE}'}}",
    f"sent bearer {VALUE}",
    f"Cookie: a=1; session={VALUE}",
    f"https://user:{VALUE}@host.example.invalid/x",
    f"GET /x?key={VALUE}&n=1",
    f"GET /x?access_token={VALUE}",
    "eyJ" + "hbGciOiJIUzI1NiJ9." + f"eyJzdWIiOiIxIn0.{VALUE}",
    "gh" + f"p_{VALUE}{VALUE}",
    "-----BEGIN " + f"PRIVATE KEY-----\n{VALUE}\n-----END PRIVATE KEY-----",
    "-----BEGIN " + f"RSA PRIVATE KEY-----\n{VALUE}",
])
def test_a_credential_is_taken_out_wherever_it_sits(text: str) -> None:
    out = redact(text)
    assert VALUE not in out and HIDDEN in out


def test_what_is_not_a_credential_stays() -> None:
    text = ('max_tokens=4096, 12 tokens used, keyboard: qwerty, /api/v1/items?page=2 at https://host.example.invalid:8443/a, '
            'File "app.py", line 3, in <module>')
    assert redact(text) == text
    assert redact(f"password={VALUE}, user=7") == f"password={HIDDEN}, user=7", "the rest of the line stays readable"


def test_an_address_and_a_home_folder_are_taken_out(monkeypatch: pytest.MonkeyPatch) -> None:
    home = r"D:\people\Jo Doe" if sys.platform == "win32" else "/srv/people/jo doe"
    monkeypatch.setattr(Path, "home", lambda: Path(home))
    assert redact("to jo.doe+x@mail.example.invalid failed") == "to [email] failed"
    for spelling in (home, home.replace("\\", "/"), home.replace("\\", "\\\\"), home.upper()):
        assert "doe" not in redact(f"no file {spelling}/notes.txt").lower(), spelling
    assert redact(r"D:\Users\sample\a.txt") == r"~\a.txt"
    assert redact("open /home/sample/a.txt") == "open ~/a.txt"


def test_a_long_line_does_not_stall_it() -> None:
    start = time.perf_counter()
    for text in ("a" * 200_000, "token" * 40_000, "://" * 60_000, "a.b-" * 50_000, "eyJ" + "a." * 80_000):
        redact(text)
    assert time.perf_counter() - start < 10


def test_masked_shows_nothing_of_the_value() -> None:
    assert (masked(VALUE), masked("x"), masked(""), masked(None)) == ("[set]", "[set]", "[not set]", "[not set]")


def test_an_export_keeps_its_shape_and_loses_its_credentials() -> None:
    data = {"user": "jo", "api_key": VALUE, "token": None, "tokens": 12, "nested": [{"Authorization": VALUE}],
            "note": f"password={VALUE}", "password": {"old": VALUE}, "on": True, 7: b"x"}
    out = redact_data(data)
    assert VALUE not in repr(out)
    assert (out["user"], out["token"], out["tokens"], out["on"], out[7]) == ("jo", None, 12, True, "x")
    assert data["api_key"] == VALUE, "the caller's data is not changed"


def logger_into(stream: io.StringIO) -> logging.Logger:
    logger = logging.Logger("sample")
    logger.addHandler(logging.StreamHandler(stream))
    return logger


def test_an_error_answers_with_a_reference_and_logs_the_redacted_detail() -> None:
    stream = io.StringIO()
    try:
        raise OSError(f"no answer from https://u:{VALUE}@db.example.invalid")
    except OSError as exc:
        answer = error_reply(exc, "The list could not be read", logger_into(stream))
    logged = stream.getvalue()
    reference = answer.rsplit(" ", 1)[1].rstrip(")")
    assert answer == f"The list could not be read (reference {reference})" and len(reference) == 8
    assert reference in logged and "Traceback" in logged and "OSError" in logged
    assert VALUE not in logged


def test_the_filter_covers_arguments_and_tracebacks() -> None:
    stream = io.StringIO()
    logger = logger_into(stream)
    logger.handlers[0].addFilter(RedactingFilter())
    logger.warning("calling with token=%s", VALUE)
    try:
        raise ValueError(f"secret: {VALUE}")
    except ValueError:
        logger.exception("failed", stack_info=True)
    logged = stream.getvalue()
    assert VALUE not in logged and "calling with token=" in logged and "ValueError" in logged
