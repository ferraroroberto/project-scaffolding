"""Values put into HTML so that they stay text, and links that can only open a web page or a mail.

Escaping alone does not make a link safe: `javascript:...` holds no character that HTML escapes, and it runs
when the link is tapped. So a link target goes through `safe_url`, which looks at the scheme as well.

- `escape_html(value)` for text and attribute values;
- `safe_url(url)` for `href` and `src`: http, https, mailto, tel or a relative address, already escaped for the
  attribute; anything else becomes `#`;
- `external_link(url, text)` for a link that opens a new tab, with the `rel` that keeps the opened page from
  steering this one or seeing its address.

What they return is marked as HTML (`__html__`), so a Jinja template does not escape it a second time. The
browser half is `safe-link.js` (manifest key `safe-link`).

Reference: docs/ratchets/safety/security-ratchet.md ("Safe text"). Vendor-verbatim (manifest key `safe_markup`).
Stdlib only, Python 3.9+.
"""

from __future__ import annotations

import html
import re

SAFE_SCHEMES = frozenset({"http", "https", "mailto", "tel"})

_SCHEME = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*):")
#: What a browser drops from an address before it reads the scheme: `java\nscript:` is `javascript:` to it.
_DROPPED = re.compile(r"[\t\r\n]")
_ENDS = "".join(map(chr, range(0x21)))


class Escaped(str):
    """Text that is already HTML."""

    __slots__ = ()

    def __html__(self) -> str:
        return str(self)


def escape_html(value: object) -> Escaped:
    """`value` as text that is safe between tags and inside a quoted attribute; None is empty."""
    return Escaped("" if value is None else html.escape(str(value), quote=True))


def safe_url(url: object, fallback: str = "#") -> Escaped:
    """`url` ready for a quoted `href` or `src`, or `fallback` when its scheme is not one of `SAFE_SCHEMES`."""
    text = _DROPPED.sub("", "" if url is None else str(url)).strip(_ENDS)
    scheme = _SCHEME.match(text)
    if not text or (scheme and scheme.group(1).lower() not in SAFE_SCHEMES):
        text = fallback
    return escape_html(text)


def external_link(url: object, text: object) -> Escaped:
    """An `<a>` that opens `url` in a new tab."""
    return Escaped(f'<a href="{safe_url(url)}" target="_blank" rel="noopener noreferrer">{escape_html(text)}</a>')
