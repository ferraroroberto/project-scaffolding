"""Text for a log, an error answer or an export with the credentials and personal data taken out.

A log line, an exception and a traceback carry whatever was at hand: the header that was sent, the URL with its
key, the folder with somebody's name in it. Once written they are copied into tickets, chats and backups.

- `redact(text)` replaces what can be recognised: a value after a credential name, an authorization or cookie
  header, a password or key in a URL, tokens with a known shape, private keys, mail addresses, home folders.
- `masked(secret)` is for a value that is a credential itself. `redact` cannot tell a bare password from a word,
  so this one never shows any of it, only whether it is set.
- `redact_data(value)` walks dicts and lists for an export and also empties every credential-named field.
- `error_reply(exc, message, logger)` logs the redacted traceback and returns the message for the caller with a
  reference number to find it by.
- `RedactingFilter` puts `redact` on everything one log handler writes, tracebacks included.

Reference: docs/ratchets/safety/security-ratchet.md ("Safe text"). Vendor-verbatim (manifest key `safe_redact`).
Stdlib only, Python 3.9+.
"""

from __future__ import annotations

import logging
import re
import secrets
import traceback
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Optional

HIDDEN = "[redacted]"

_NAMES = (r"(?:password|passwd|passphrase|passcode|\bpwd|secret|token|credentials?"
          r"|(?:api|access|private|secret|signing|encryption)[_-]?key)")
_CREDENTIAL_FIELD = re.compile(rf"(?:{_NAMES}|^(?:proxy-)?authorization|^(?:set-)?cookie)$", re.IGNORECASE)
_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL), HIDDEN),
    # An unquoted header holds the scheme, the value and more pairs: all of it, to the end of the line.
    (re.compile(r"\b((?:proxy-)?authorization|(?:set-)?cookie)(\s*[:=]\s*)(?![\"'\s])[^\r\n]+", re.IGNORECASE),
     rf"\1\2{HIDDEN}"),
    (re.compile(r"\b(bearer|basic)\s+[\w.~+/=-]{8,}", re.IGNORECASE), rf"\1 {HIDDEN}"),
    # name=value, name: value, "name": "value", and the same inside a repr or a query string.
    (re.compile(rf"({_NAMES}|\b(?:proxy-)?authorization|\b(?:set-)?cookie)(\\?[\"']?\s*[:=]\s*)"
                r"(?:b?\"(?:[^\"\\]|\\.)*\"|b?'(?:[^'\\]|\\.)*'|[^\s,;&\"'})\]]+)", re.IGNORECASE), rf"\1\2{HIDDEN}"),
    (re.compile(r"([?&](?:key|sig|signature|auth|code)=)[^\s&\"'<>]+", re.IGNORECASE), rf"\1{HIDDEN}"),
    (re.compile(r"://[^/\s@\"'<>]{1,512}@"), f"://{HIDDEN}@"),
    (re.compile(r"\beyJ[\w-]{8,}\.[\w-]{4,}\.[\w-]*"), HIDDEN),
    (re.compile(r"\b(?:gh[pousr]_|github_pat_|glpat-|sk-|xox[abeprs]-|AKIA|AIza)[\w-]{12,}"), HIDDEN),
    (re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+"), "[email]"),
    (re.compile(r"\b[A-Za-z]:[\\/]+[Uu]sers[\\/]+[^\\/\s\"':]+|(?<![\w.])/(?:home|Users)/[^/\s\"':]+"), "~"),
)


def _home() -> Optional[str]:
    try:
        return str(Path.home())
    except RuntimeError:  # no home folder is set for this account
        return None


def redact(text: object) -> str:
    """`text` as a string with every credential, mail address and home folder that can be recognised replaced."""
    out = str(text)
    parts = [re.escape(part) for part in re.split(r"[\\/]+", _home() or "") if part]
    if len(parts) > 1:  # first, whole: an account name may hold a space, and a repr doubles the backslashes
        out = re.sub(r"(?<![\w.])[\\/]*" + r"[\\/]+".join(parts) + r"(?!\w)", "~", out, flags=re.IGNORECASE)
    for pattern, replacement in _RULES:
        out = pattern.sub(replacement, out)
    return out


def masked(secret: object) -> str:
    """Whether a credential is set, never any part of it or its length."""
    return "[set]" if secret else "[not set]"


def redact_data(value: Any) -> Any:
    """A copy of nested dicts and lists with credential-named fields emptied and every text redacted."""
    if isinstance(value, Mapping):
        return {key: HIDDEN if isinstance(key, str) and _CREDENTIAL_FIELD.search(key) and item not in (None, "")
                else redact_data(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [redact_data(item) for item in value]
    if isinstance(value, (str, bytes)):
        return redact(value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value)
    return value


def error_reply(exc: BaseException, message: str, logger: logging.Logger) -> str:
    """Log `exc` with its redacted traceback; return `message` with the reference the log line carries."""
    reference = secrets.token_hex(4)
    trace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    logger.error("%s (reference %s)\n%s", message, reference, redact(trace))
    return f"{message} (reference {reference})"


class RedactingFilter(logging.Filter):
    """Add to a handler (`handler.addFilter(RedactingFilter())`): each record it writes is redacted first."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = redact(record.getMessage()), None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True
