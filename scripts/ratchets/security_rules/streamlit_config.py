"""The Streamlit server settings that open an app up, read from every `.streamlit/config.toml` and launcher in the repo.

No scanner reads these: Semgrep has no TOML or batch parser. Each config file git lists is parsed, and a file that
cannot be read, or a setting whose value only Streamlit can resolve, is reported as not read, never as clean. A
launcher is searched for the flags that turn the XSRF or CORS protection off. A setting passed another way (a flag
built at run time, a `STREAMLIT_*` variable, the user's own config file) is not seen.
Vendor-verbatim, part of the folder component `security_rules`; loaded by `security_ratchet.py`.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple, Protocol

TOOL = "streamlit-config"
CATEGORY = "access"
#: Rule id -> severity. CORS off alone is Medium: Streamlit turns it back on while XSRF protection is on.
RULES = {
    "streamlit-xsrf-off": "high",
    "streamlit-cors-off": "medium",
    "streamlit-wildcard-address": "medium",
    "streamlit-launcher-xsrf-off": "high",
    "streamlit-launcher-cors-off": "medium",
}
_MESSAGES = {
    "streamlit-xsrf-off": "`enableXsrfProtection = false` lets a page from another site act as the signed-in user. Remove the line.",
    "streamlit-cors-off": "`enableCORS = false` lets any site read this app's answers. Remove the line, or list the allowed "
                          "origins in `corsAllowedOrigins`.",
    "streamlit-wildcard-address": "The app listens on every interface. Set `address = \"127.0.0.1\"`, or put it behind a sign-in "
                                  "and say so.",
    "streamlit-launcher-xsrf-off": "This launch flag turns the XSRF protection off, so a page from another site can act as the "
                                   "signed-in user. Remove it.",
    "streamlit-launcher-cors-off": "This launch flag lets any site read this app's answers. Remove it, or list the allowed origins "
                                   "in `corsAllowedOrigins`.",
}
_SWITCHES = {"enableXsrfProtection": "streamlit-xsrf-off", "enableCORS": "streamlit-cors-off"}
_WILDCARDS = ("0.0.0.0", "::", "[::]", "*")  # security-exempt: the addresses this rule looks for, never bound
_FILE = re.compile(r"(?:^|/)\.streamlit/config\.toml\Z")
_LAUNCHER = re.compile(r"\.(?:py|sh|bat|cmd|ps1|command)(?:\.template)?\Z", re.IGNORECASE)
#: `--server.enableCORS=false`, `--server.enableCORS false`, and the two as items of an argument list, on one line or two.
_FLAG = re.compile(r"--server\.(enableXsrfProtection|enableCORS)(?:\s*=\s*|[\"']\s*,\s*|[ \t]+)[\"']?false\b", re.IGNORECASE)
_FLAG_RULES = {"enablexsrfprotection": "streamlit-launcher-xsrf-off", "enablecors": "streamlit-launcher-cors-off"}
_COMMENT = re.compile(r"^[ \t@]*(?:#|::|rem\b).*$", re.IGNORECASE | re.MULTILINE)


class Collector(Protocol):
    """What the reader needs from `security_ratchet._Collector`."""
    def not_read(self, path: str) -> None: ...
    def code(self, tool: str, rule: str, path: str, row: int, severity: str, message: str, *, category: str) -> None: ...


class Hit(NamedTuple):
    rule: str
    row: int


def _row(text: str, key: str) -> int:
    """The line that sets `server.<key>`; 0 when it is written in a way this does not follow (an inline table)."""
    section = ""
    for number, line in enumerate(text.splitlines(), 1):
        bare = line.replace('"', "").replace("'", "").strip()
        if header := re.match(r"\[\s*([\w.]+)\s*\]", bare):
            section = header.group(1)
        elif re.match(rf"{re.escape(key) if section == 'server' else rf'server\s*\.\s*{re.escape(key)}'}\s*=", bare):
            return number
    return 0


def read_config(text: str) -> tuple[list[Hit], bool]:
    """(the settings that open the app up, whether every one could be judged). Invalid TOML raises `TOMLDecodeError`."""
    server = tomllib.loads(text).get("server", {})
    if not isinstance(server, dict):
        return [], False
    hits: list[Hit] = []
    judged = True
    for key, rule in _SWITCHES.items():
        value = server.get(key, True)
        judged = judged and isinstance(value, bool)
        if value is False:
            hits.append(Hit(rule, _row(text, key)))
    address = server.get("address", "")
    # Streamlit reads `env:NAME` from the environment of the machine that runs it.
    judged = judged and isinstance(address, str) and not address.startswith("env:")
    if isinstance(address, str) and address.strip() in _WILDCARDS:
        hits.append(Hit("streamlit-wildcard-address", _row(text, "address")))
    return hits, judged


def read_launcher(text: str) -> list[Hit]:
    """The launch flags that turn a protection off, comment lines aside."""
    code = _COMMENT.sub("", text)
    return [Hit(_FLAG_RULES[m.group(1).lower()], code.count("\n", 0, m.start()) + 1) for m in _FLAG.finditer(code)]


def scan(root: Path, files: Iterable[str], col: Collector) -> None:
    """Every Streamlit config and launcher among `files` (repo-relative) -> findings in `col`."""
    for rel in files:
        path = root / rel
        config = _FILE.search(rel)
        if not (config or _LAUNCHER.search(rel)) or not (path.exists() or path.is_symlink()):  # a tracked file deleted in the tree
            continue
        try:
            if config:
                hits, judged = read_config(path.read_text(encoding="utf-8-sig"))
            else:  # an old batch file may hold accents in the console's own code page; the flags are ASCII
                hits, judged = read_launcher(path.read_text(encoding="utf-8-sig", errors="replace")), True
        except (OSError, ValueError):  # a TOML error and a decoding error are both ValueErrors
            col.not_read(rel)
            continue
        if not judged:
            col.not_read(rel)
        for hit in hits:
            col.code(TOOL, hit.rule, rel, hit.row, RULES[hit.rule], _MESSAGES[hit.rule], category=CATEGORY)
