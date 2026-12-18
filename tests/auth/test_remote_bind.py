"""The fleet bind rule: remote access on by default, HTTPS by IP without a tailnet, never open without sign-in."""

from __future__ import annotations

import datetime
import json
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from src import password, remote_bind

NAMES = ["testhost", "192.0.2.10", "localhost", "127.0.0.1"]


def _write_pair(cert_dir: Path, common_name: str, days: int) -> None:
    """A self-issued pair under ``common_name``, valid ``days`` from now."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=days))
        .sign(key, hashes.SHA256())
    )
    cert_dir.mkdir(parents=True, exist_ok=True)
    (cert_dir / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (cert_dir / "key.pem").write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )


def _bind(tmp_path: Path, **kw: object) -> remote_bind.Bind:
    args = {"remote_access": True, "password_set": True, "cert_dir": tmp_path / "certs", "names": NAMES}
    args.update(kw)
    return remote_bind.resolve_bind(8130, **args)  # type: ignore[arg-type]


def test_off_binds_loopback_over_http(tmp_path: Path) -> None:
    bind = _bind(tmp_path, remote_access=False)
    assert (bind.host, bind.scheme, bind.state, bind.remote) == ("127.0.0.1", "http", "off", False)
    assert bind.local_url == "http://127.0.0.1:8130"
    assert not (tmp_path / "certs").exists()


def test_on_without_a_password_stays_on_loopback_and_says_why(tmp_path: Path) -> None:
    bind = _bind(tmp_path, password_set=False)
    assert (bind.host, bind.scheme, bind.state, bind.remote) == ("127.0.0.1", "http", "no-password", False)
    assert remote_bind.hint(bind.state) == "Set a password to open this from your phone."
    assert not (tmp_path / "certs").exists()


def test_on_with_a_tailnet_certificate_serves_it_on_every_interface(tmp_path: Path) -> None:
    certs = tmp_path / "certs"
    _write_pair(certs, "host.example.ts.net", days=10)
    before = (certs / "cert.pem").read_bytes()
    bind = _bind(tmp_path)
    assert (bind.host, bind.scheme, bind.state, bind.remote) == ("0.0.0.0", "https", "tailnet", True)
    assert bind.cert == certs / "cert.pem"
    # Even ten days from expiry, a pair this module did not make is never replaced.
    assert (certs / "cert.pem").read_bytes() == before


def test_on_without_a_certificate_makes_a_self_signed_one_for_this_pc(tmp_path: Path) -> None:
    bind = _bind(tmp_path)
    assert (bind.host, bind.scheme, bind.state, bind.remote) == ("0.0.0.0", "https", "self-signed", True)
    assert bind.local_url == "https://127.0.0.1:8130"
    cert =x509.load_pem_x509_certificate(bind.cert.read_bytes())  # type: ignore[union-attr]
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "testhost" in san.get_values_for_type(x509.DNSName)
    assert [str(a) for a in san.get_values_for_type(x509.IPAddress)] == ["192.0.2.10", "127.0.0.1"]
    assert bind.serve_args() == [
        "--host", "0.0.0.0", "--port", "8130", "--ssl-certfile", str(bind.cert), "--ssl-keyfile", str(bind.key),
    ]


def test_the_self_signed_certificate_is_reused(tmp_path: Path) -> None:
    first = _bind(tmp_path).cert.read_bytes()  # type: ignore[union-attr]
    again = _bind(tmp_path)
    assert again.state == "self-signed"
    assert again.cert.read_bytes() == first  # type: ignore[union-attr]


def test_its_own_leaf_is_renewed_before_it_expires(tmp_path: Path) -> None:
    certs = tmp_path / "certs"
    _write_pair(certs, remote_bind.COMMON_NAME, days=5)
    before = (certs / "cert.pem").read_bytes()
    bind = _bind(tmp_path)
    assert bind.state == "self-signed"
    assert (certs / "cert.pem").read_bytes() != before


@pytest.mark.parametrize("broken", ["half", "unreadable"])
def test_a_pair_it_cannot_use_keeps_the_app_on_this_pc(tmp_path: Path, broken: str) -> None:
    certs = tmp_path / "certs"
    certs.mkdir()
    (certs / "cert.pem").write_text("not a certificate")
    if broken == "unreadable":
        (certs / "key.pem").write_text("not a key")
    bind = _bind(tmp_path)
    assert (bind.host, bind.scheme, bind.state) == ("127.0.0.1", "http", "no-cert")
    assert (certs / "cert.pem").read_text() == "not a certificate"


def test_remote_access_is_on_unless_the_config_turns_it_off() -> None:
    assert remote_bind.remote_access_enabled({}) is True
    assert remote_bind.remote_access_enabled({"remote_access": False}) is False
    assert remote_bind.remote_access_enabled({"remote_access": "off"}) is False
    assert remote_bind.remote_access_enabled({"remote_access": "true"}) is True


@pytest.mark.parametrize(
    ("host", "must_sign_in"),
    [("127.0.0.1", False), ("127.0.0.5", False), ("::1", False), ("::ffff:127.0.0.1", False), ("localhost", False),
     ("192.168.1.20", True), ("100.64.0.7", True), ("fe80::1%12", True), ("", True), (None, True), ("evil", True)],
)
def test_only_this_pc_skips_sign_in(host: object, must_sign_in: bool) -> None:
    assert remote_bind.requires_sign_in(host) is must_sign_in  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("host", "headers", "must_sign_in"),
    [("127.0.0.1", {}, False), ("::1", {}, False),
     ("127.0.0.1", {"x-forwarded-for": "203.0.113.9"}, True), ("127.0.0.1", {"tailscale-funnel-request": "?1"}, True),
     ("192.168.1.20", {}, True), (None, {}, True)],
)
def test_a_proxied_loopback_request_signs_in(host: str | None, headers: dict[str, str], must_sign_in: bool) -> None:
    assert remote_bind.requires_sign_in(host, headers) is must_sign_in


def test_serve_args_command_reads_the_password_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = tmp_path / "app_password.json"
    monkeypatch.setenv(password.ENV_VAR, str(store))
    monkeypatch.setattr(remote_bind, "machine_names", lambda extra=(): NAMES)
    assert remote_bind.main(["serve-args", "--port", "8130", "--cert-dir", str(tmp_path / "certs")]) == 0
    assert capsys.readouterr().out.split() == ["--host", "127.0.0.1", "--port", "8130"]

    store.write_text(json.dumps({"password_hash": password.hash_password("1234")}), encoding="utf-8")
    assert remote_bind.main(["serve-args", "--port", "8130", "--cert-dir", str(tmp_path / "certs")]) == 0
    out = capsys.readouterr().out.split()
    assert out[:4] == ["--host", "0.0.0.0", "--port", "8130"] and "--ssl-certfile" in out
