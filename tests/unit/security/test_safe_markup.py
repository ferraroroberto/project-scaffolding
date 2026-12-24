"""Values stay text inside HTML, and a link opens only a web page, a mail or a call. Both halves: Python and JS.

The browser half is driven under Node; Node is part of the gate's toolchain, so its absence fails here.
"""

from __future__ import annotations

import html
import json
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import jinja2
import pytest

from src.no_window import NO_WINDOW
from src.safe_files.safe_markup import escape_html, external_link, safe_url

SAFE_LINK_JS = Path(__file__).resolve().parents[3] / "app/webapp/static/_vendored/data/safe-link/safe-link.js"

SAFE = ["https://host.example.invalid/a?b=1&c=2", "HTTP://host.example.invalid", "mailto:a@mail.example.invalid", "tel:+100",
        "/items/3", "items/3?at=10:30", "#top", "?q=a:b", "//host.example.invalid/a"]
UNSAFE = ["javascript:alert(1)", "JavaScript:alert(1)", " javascript:alert(1)", "\x01javascript:alert(1)", "java\nscript:alert(1)",
          "java\tscript:alert(1)", "\r\njavascript\n:alert(1)", "data:text/html,<script>1</script>", "vbscript:x", "file:///c:/x",
          "blob:https://host.example.invalid/1", "", "  "]


class _Hrefs(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.found: list[dict[str, str | None]] = []
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.found.append({"tag": tag, **dict(attrs)})


def test_text_cannot_open_a_tag_or_leave_an_attribute() -> None:
    assert escape_html("<img src=x onerror='a'>\"&") == "&lt;img src=x onerror=&#x27;a&#x27;&gt;&quot;&amp;"
    assert (escape_html(None), escape_html(5)) == ("", "5")


@pytest.mark.parametrize("url", SAFE)
def test_a_safe_address_survives_the_attribute(url: str) -> None:
    assert html.unescape(safe_url(url)) == url


@pytest.mark.parametrize("url", UNSAFE)
def test_an_address_that_runs_code_or_opens_a_file_is_dropped(url: str) -> None:
    assert safe_url(url) == "#" and safe_url(url, fallback="/home") == "/home"


def test_an_entity_in_the_scheme_is_not_decoded_into_one() -> None:
    (link,) = _Hrefs(f'<a href="{safe_url("javascript&colon;alert(1)")}">').found
    assert link["href"] == "javascript&colon;alert(1)", "a relative address, no scheme"


def test_an_external_link_is_one_tag_with_its_rel() -> None:
    (link,) = _Hrefs(external_link('https://host.example.invalid/"onclick="x', "<b>name</b>")).found
    assert link == {"tag": "a", "href": 'https://host.example.invalid/"onclick="x', "target": "_blank",
                    "rel": "noopener noreferrer"}


def test_a_template_does_not_escape_the_result_again() -> None:
    page = jinja2.Environment(autoescape=True).from_string("{{ link }}{{ text }}")
    assert page.render(link=safe_url("/a?b=1&c=2"), text="<") == "/a?b=1&amp;c=2&lt;"


def test_the_browser_half_agrees() -> None:
    node = shutil.which("node")
    assert node, "node is required to run the safe-link test"
    script = (f"import {{ esc, safeUrl }} from {json.dumps(SAFE_LINK_JS.as_uri())};"
              f"const urls = {json.dumps([*SAFE, *UNSAFE])};"
              "console.log(JSON.stringify({ urls: urls.map((u) => safeUrl(u)), none: safeUrl(null, '/home'),"
              " text: esc(`<a href=\"x\" id='y'>&`), empty: esc(undefined) + esc(null), zero: esc(0) }));")
    done = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8",
                          timeout=60, creationflags=NO_WINDOW, check=False)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["urls"] == [*SAFE, *["#"] * len(UNSAFE)]
    assert (out["none"], out["empty"], out["zero"]) == ("/home", "", "0")
    assert out["text"] == "&lt;a href=&quot;x&quot; id=&#39;y&#39;&gt;&amp;"
