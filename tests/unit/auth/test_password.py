"""Tests for the vendored app password (`src/password.py`).

Every test points ``APP_PASSWORD_FILE`` at a temp file, so no run reads or
writes the live ``config/app_password.json``. The passwords are fixtures.
"""

from __future__ import annotations

import codecs
import io
import json
from pathlib import Path

import pytest

from src import password


@pytest.fixture
def pw_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    target = tmp_path / "config" / "app_password.json"
    monkeypatch.setenv(password.ENV_VAR, str(target))
    return target


def test_env_override_wins(pw_file: Path) -> None:
    assert password.password_file() == pw_file


def test_default_path_is_config_beside_src(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(password.ENV_VAR, raising=False)
    assert password.password_file() == Path(password.__file__).resolve().parent.parent / "config" / "app_password.json"


@pytest.mark.parametrize("secret", ["12345678", "correct horse battery staple", "pässwörd-ñ", " " * 8])
def test_any_password_of_the_minimum_length_round_trips(pw_file: Path, secret: str) -> None:
    password.set_password(secret)
    assert password.check_password(secret)
    assert not password.check_password(secret + "!")
    assert password.is_configured()


def test_stored_file_holds_only_a_salted_hash(pw_file: Path) -> None:
    password.set_password("12345678")
    data = json.loads(pw_file.read_text(encoding="utf-8"))
    assert list(data) == [password.HASH_KEY]
    assert "12345678" not in pw_file.read_text(encoding="utf-8")
    first = data[password.HASH_KEY]
    password.set_password("12345678")
    assert json.loads(pw_file.read_text(encoding="utf-8"))[password.HASH_KEY] != first


@pytest.mark.parametrize("secret", ["", "7 chars"], ids=["empty", "one-under"])
def test_the_setter_refuses_a_short_password(pw_file: Path, secret: str) -> None:
    with pytest.raises(ValueError, match=password.TOO_SHORT):
        password.set_password(secret)
    assert not pw_file.exists()


def test_empty_presented_is_always_refused(pw_file: Path) -> None:
    assert not password.check_password("", legacy="")
    assert not password.check_password("", legacy="old")


def test_legacy_password_works_until_the_setter_runs(pw_file: Path) -> None:
    assert password.is_configured(legacy="old-one")
    assert password.check_password("old-one", legacy="old-one")
    assert not password.check_password("wrong", legacy="old-one")
    password.set_password("new-password")
    assert password.check_password("new-password", legacy="old-one")
    assert not password.check_password("old-one", legacy="old-one")


def test_nothing_configured(pw_file: Path) -> None:
    assert not password.is_configured()
    assert not password.check_password("anything")


def test_non_ascii_legacy_compare_does_not_raise(pw_file: Path) -> None:
    assert password.check_password("clé", legacy="clé")
    assert not password.check_password("cle", legacy="clé")


@pytest.mark.parametrize(
    "content",
    ["not json", "[]", json.dumps({"password_hash": 5}), json.dumps({"password_hash": "plaintext"}), b"\xff\xfe"],
)
def test_broken_file_falls_back_to_legacy(pw_file: Path, content: str | bytes) -> None:
    pw_file.parent.mkdir(parents=True)
    pw_file.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    assert password.stored_hash() == ""
    assert password.check_password("old", legacy="old")


@pytest.mark.parametrize("stored", ["", "md5$1$a$b", "pbkdf2_sha256$x$a$b", "pbkdf2_sha256$1$!!$??", "a$b"])
def test_malformed_hash_never_verifies(stored: str) -> None:
    assert not password.verify_hash("anything", stored)


def test_cli_set_prompts_twice(pw_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter(["43214321", "43214321"])
    monkeypatch.setattr(password.getpass, "getpass", lambda prompt="": next(answers))
    assert password.main(["set"]) == 0
    assert password.check_password("43214321")


def test_cli_set_mismatch_changes_nothing(pw_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter(["43214321", "43214322"])
    monkeypatch.setattr(password.getpass, "getpass", lambda prompt="": next(answers))
    assert password.main(["set"]) == 1
    assert not pw_file.exists()


def test_cli_set_from_stdin(pw_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("long pass phrase\n"))
    assert password.main(["set", "--stdin"]) == 0
    assert password.check_password("long pass phrase")
    assert "long pass phrase" not in capsys.readouterr().out


def test_cli_set_empty_stdin_is_refused(pw_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("\n"))
    assert password.main(["set", "--stdin"]) == 1
    assert not pw_file.exists()


@pytest.mark.parametrize("flags", [[], ["--stdin"]], ids=["prompt", "stdin"])
def test_cli_set_refuses_seven_characters_and_stores_eight(
    pw_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], flags: list[str]
) -> None:
    def enter(value: str) -> int:
        monkeypatch.setattr(password.getpass, "getpass", lambda prompt="": value)
        monkeypatch.setattr("sys.stdin", io.StringIO(value + "\n"))
        return password.main(["set", *flags])

    assert enter("7 chars") == 1
    assert "The password must be at least 8 characters" in capsys.readouterr().err
    assert not pw_file.exists()
    assert enter("8 chars!") == 0
    assert password.check_password("8 chars!")


def test_a_shorter_password_already_stored_still_signs_in(pw_file: Path) -> None:
    pw_file.parent.mkdir(parents=True)
    pw_file.write_text(json.dumps({password.HASH_KEY: password.hash_password("1234")}), encoding="utf-8")
    assert password.check_password("1234")


def test_cli_status(pw_file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # The installer reads this exit code: 0 ok, 1 missing, anything else unknown.
    assert password.main(["status"]) == 1
    assert "No password stored" in capsys.readouterr().out
    password.set_password("12345678")
    assert password.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "hash stored" in out and "12345678" not in out


@pytest.mark.parametrize(
    "config,code", [({"auth_password": "old-fixture"}, 0), ({"auth_password": ""}, 1), ({}, 1)]
)
def test_cli_status_counts_a_legacy_password(
    pw_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], config: dict, code: int
) -> None:
    app_config = tmp_path / "webapp_config.json"
    app_config.write_text(json.dumps(config), encoding="utf-8")
    assert password.main(["status", "--legacy", str(app_config), "auth_password"]) == code
    assert "old-fixture" not in capsys.readouterr().out


@pytest.mark.parametrize("content", [None, "not json", "[]"])
def test_cli_status_unreadable_legacy_config_is_unknown(pw_file: Path, tmp_path: Path, content: str | None) -> None:
    app_config = tmp_path / "webapp_config.json"
    if content is not None:
        app_config.write_text(content, encoding="utf-8")
    argv = ["status", "--legacy", str(app_config), "auth_password"]
    assert password.main(argv) == 2
    password.set_password("12345678")
    assert password.main(argv) == 0


def test_cli_status_unreadable_password_file_is_unknown(pw_file: Path) -> None:
    pw_file.mkdir(parents=True)
    assert password.main(["status"]) == 2


@pytest.mark.parametrize("stored,code", [(False, 1), (True, 0)])
def test_cli_status_exit_code_survives_a_cp1252_pipe(
    pw_file: Path, monkeypatch: pytest.MonkeyPatch, stored: bool, code: int
) -> None:
    # A captured Windows child prints through the ANSI code page; a print that
    # raises there exits 1, which the installer reads as "missing".
    if stored:
        password.set_password("12345678")
    monkeypatch.setattr("sys.stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    assert password.main(["status"]) == code


def test_password_never_logged(pw_file: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    password.set_password("s3cret-fixture")
    password.check_password("s3cret-fixture")
    assert "s3cret-fixture" not in caplog.text


def test_a_bom_prefixed_password_file_and_legacy_config_read_the_same(pw_file: Path, tmp_path: Path) -> None:
    password.set_password("12345678")
    plain = password.stored_hash()
    pw_file.write_bytes(codecs.BOM_UTF8 + pw_file.read_bytes())
    assert password.stored_hash() == plain
    assert password.check_password("12345678", legacy="old") and not password.check_password("old", legacy="old")
    pw_file.unlink()
    app_config = tmp_path / "webapp_config.json"
    app_config.write_bytes(codecs.BOM_UTF8 + json.dumps({"auth_password": "old-fixture"}).encode("utf-8"))
    assert password.main(["status", "--legacy", str(app_config), "auth_password"]) == 0


@pytest.mark.parametrize("content", [b"", b"{", b"not json", b"[]", b"\xff\xfe"])
def test_cli_status_of_a_password_file_that_does_not_parse_is_missing_logged_and_untouched(
    pw_file: Path, caplog: pytest.LogCaptureFixture, content: bytes
) -> None:
    # Exit 2 is for a file that cannot be read; content no login can use is a known "none stored".
    pw_file.parent.mkdir(parents=True)
    pw_file.write_bytes(content)
    assert password.main(["status"]) == 1
    assert pw_file.read_bytes() == content
    assert "password file" in caplog.text
