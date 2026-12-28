"""The Streamlit config reader: each open setting is found on its line, and a file it cannot read is never clean."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.ratchets import security_ratchet as sr
from scripts.ratchets.security_rules.streamlit_config import Hit, read_config, read_launcher, scan
from tests.unit.ratchets.safety.test_security_ratchet import check, collector
from tests.unit.security.test_security_categories import line, repo

OPEN = """\
[theme]
base = "dark"

[server]
enableXsrfProtection = false
enableCORS = false
address = "0.0.0.0"
"""
SAFE = """\
# enableXsrfProtection = false
[server]
headless = true
enableXsrfProtection = true
address = "127.0.0.1"

[browser]
serverAddress = "0.0.0.0"
"""


def streamlit_repo(tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str) -> Path:
    """A baselined repo whose Streamlit config, new since the baseline, holds `text`."""
    root = repo(tmp_path, 'tools = ["ruff"]\nruff_rules = ["S104"]')
    assert check(root, capsys, init=True)[0] == sr.EXIT_PASS
    (root / "app" / ".streamlit").mkdir(parents=True)
    (root / "app" / ".streamlit" / "config.toml").write_text(text, encoding="utf-8")
    return root


def test_each_open_setting_fails_with_its_rule_and_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = streamlit_repo(tmp_path, capsys, OPEN)
    toml = root / ".fleet.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + "fail_on_listed = true\n", encoding="utf-8")
    code, out = check(root, capsys)
    assert code == sr.EXIT_NEW
    for severity, row, rule in (("high", 5, "xsrf-off"), ("medium", 6, "cors-off"), ("medium", 7, "wildcard-address")):
        assert f"[{severity}] app/.streamlit/config.toml:{row} streamlit-config streamlit-{rule}" in out
    assert line(out, "access").startswith("access: 3 open") and "streamlit-config 5 rules" in line(out, "access")


def test_a_safe_config_and_an_exempt_line_pass(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = streamlit_repo(tmp_path, capsys, SAFE)
    code, out = check(root, capsys)
    assert code == sr.EXIT_PASS and line(out, "access").startswith("access: 0 open")
    (root / "app" / ".streamlit" / "config.toml").write_text(
        '[server]\n# security-exempt: a kiosk on a closed network\naddress = "0.0.0.0"\n', encoding="utf-8")
    code, out = check(root, capsys)
    assert code == sr.EXIT_PASS and line(out, "access").startswith("access: 0 open") and "1 exempted" in out


def test_a_config_that_cannot_be_read_is_not_confirmed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = check(streamlit_repo(tmp_path, capsys, "[server\naddress = "), capsys)
    assert code == sr.EXIT_NOT_CONFIRMED and "PASS" not in out
    assert "streamlit-config: 1 file(s) NOT READ" in out and "\n  app/.streamlit/config.toml\n" in out
    assert "NOT CONFIRMED: streamlit-config" in line(out, "access")


@pytest.mark.parametrize("text", ["[server\naddress = ", 'server = "x"\n', '[server]\naddress = "env:BIND"\n',
                                  '[server]\nenableXsrfProtection = "false"\n'])
def test_a_setting_only_streamlit_can_resolve_is_not_read(tmp_path: Path, text: str) -> None:
    (tmp_path / ".streamlit").mkdir()
    (tmp_path / ".streamlit" / "config.toml").write_text(text, encoding="utf-8")
    col = collector(tmp_path)
    scan(tmp_path, [".streamlit/config.toml", "gone/.streamlit/config.toml"], col)
    assert col.unread == {".streamlit/config.toml"} and not col.findings()


@pytest.mark.parametrize(("text", "row"), [
    ("server.enableXsrfProtection = false\n", 1),
    ('[theme]\nbase = "dark"\n["server"]\n"enableXsrfProtection" = false\n', 4),
    ("server = { enableXsrfProtection = false }\n", 0),  # found, though its line is not
])
def test_the_ways_toml_can_write_a_setting(text: str, row: int) -> None:
    assert read_config(text) == ([Hit("streamlit-xsrf-off", row)], True)


@pytest.mark.parametrize("address", ["0.0.0.0", "::"])
def test_a_wildcard_address_is_found_and_an_unset_one_is_not(address: str) -> None:
    assert [hit.rule for hit in read_config(f'[server]\naddress = "{address}"\n')[0]] == ["streamlit-wildcard-address"]
    assert read_config("[server]\nheadless = true\n") == ([], True)


XSRF = "--server.enable" + "XsrfProtection"
CORS = "--server.enable" + "CORS"


@pytest.mark.parametrize(("text", "expected"), [
    (f"streamlit run app.py {XSRF}=false\n", [("streamlit-launcher-xsrf-off", 1)]),
    (f"@echo off\nstreamlit run app.py {CORS} false {XSRF} False\n",
     [("streamlit-launcher-cors-off", 2), ("streamlit-launcher-xsrf-off", 2)]),
    (f'cmd = [\n    "{XSRF}",\n    "false",\n]\n', [("streamlit-launcher-xsrf-off", 2)]),
    (f"# never {XSRF}=false\nREM {XSRF}=false\n:: {CORS}=false\n", []),
    (f"streamlit run app.py {XSRF}=true --server.headless true\n", []),
])
def test_a_launch_flag_that_turns_a_protection_off_is_found(text: str, expected: list[tuple[str, int]]) -> None:
    assert [tuple(hit) for hit in read_launcher(text)] == expected


def test_launchers_are_read_by_their_suffix_whatever_their_code_page(tmp_path: Path) -> None:
    names = ("run.bat", "run.ps1", "tray.bat.template", "notes.md")
    for name in names:
        (tmp_path / name).write_bytes(f"rem caf\xe9\nstreamlit run app.py {XSRF}=false\n".encode("latin-1"))
    col = collector(tmp_path)
    scan(tmp_path, names, col)
    assert [(f.file, f.line, f.severity) for f in col.findings()] == [(name, 2, "high") for name in sorted(names[:3])]
    assert not col.unread
