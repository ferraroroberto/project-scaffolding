"""``src/static_mount.py`` serves a web app's static files stamped, tagged and with a cache policy."""

from __future__ import annotations

import posixpath
import re
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Mount, Route
from starlette.testclient import TestClient

from src.shell_etag import shell_response
from src.static_mount import (
    DAY_CACHE,
    IMMUTABLE_CACHE,
    REVALIDATE_CACHE,
    StampedStaticFiles,
    fleet_hash,
    stamp_module,
    stamp_page,
    stamp_stylesheet,
)

BUILD = "abc123def456"

TREE = {
    "index.html": (
        '<!doctype html><link rel="stylesheet" href="/static/app.css">'
        '<script type="module" src="/static/app.js"></script>'
    ),
    "app.js": (
        "import { a } from './a.js';\n"
        "import { b } from '/static/lib/b.js';\n"
        "import './side.js';\n"
        "export * from './lib/c.js';\n"
        "export const lazy = () => import('./lazy.js');\n"
    ),
    "a.js": "export const a = 1;\n",
    "side.js": "document.title = 'side';\n",
    "lazy.js": "import { a } from './a.js';\nexport default a;\n",
    "lib/b.js": "import { a } from '../a.js';\nexport const b = a;\n",
    "lib/c.js": "export const c = 3;\n",
    "app.css": '@import "./base.css";\n@import url("/static/theme.css");\nbody { margin: 0; }\n',
    "base.css": "html { color: black; }\n",
    "theme.css": "body { color: navy; }\n",
    "icon.svg": '<svg xmlns="http://www.w3.org/2000/svg"/>',
}
# Every script and stylesheet the page can reach, by its path under /static/.
GRAPH = {name for name in TREE if name != "index.html" and not name.endswith(".svg")}

# A deliberately generic reader of a served body, apart from the module's own patterns: any quoted
# path that ends in .js or .css is a URL the browser will fetch.
_NAMED_URL = re.compile(r"""['"]((?:\.{1,2}/|/static/)[\w\-./]+\.(?:m?js|css))(\?[^'"]*)?['"]""")
_PAGE_URL = re.compile(r"""(?:href|src)="(/static/[\w\-./]+\.(?:m?js|css))(\?[^"]*)?\"""")


def _write_tree(root: Path) -> Path:
    for name, text in TREE.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _app(static_dir: Path, *, policy: str = "immutable", build: str = BUILD) -> Starlette:
    async def index(request: Request) -> Response:
        html = stamp_page((static_dir / "index.html").read_text(encoding="utf-8"), build)
        return shell_response(request, html)

    mount = Mount("/static", StampedStaticFiles(directory=static_dir, build=build, policy=policy), name="static")
    return Starlette(routes=[Route("/", index), mount])


@pytest.fixture
def static_dir(tmp_path: Path) -> Path:
    return _write_tree(tmp_path / "static")


# ------------------------------------------------------------ the served graph


@pytest.mark.parametrize("policy", ["immutable", "no-cache"])
def test_every_url_in_the_served_graph_is_stamped_tagged_and_cacheable(static_dir: Path, policy: str) -> None:
    client = TestClient(_app(static_dir, policy=policy))
    shell = client.get("/")
    assert shell.status_code == 200
    pending = [(url, query, "/static/") for url, query in _PAGE_URL.findall(shell.text)]
    assert pending, "the shell names no script or stylesheet"
    seen: set[str] = set()
    while pending:
        url, query, _ = pending.pop()
        assert query == f"?v={BUILD}", f"{url} is not stamped in the page that names it"
        if url in seen:
            continue
        seen.add(url)
        response = client.get(f"{url}?v={BUILD}")
        assert response.status_code == 200, url
        assert response.headers["Cache-Control"], url
        assert response.headers["ETag"], url
        base = posixpath.dirname(url)
        for specifier, imported_query in _NAMED_URL.findall(response.text):
            target = specifier if specifier.startswith("/") else posixpath.normpath(posixpath.join(base, specifier))
            assert imported_query == f"?v={BUILD}", f"{url} imports {specifier} unstamped"
            pending.append((target, imported_query, base))
    assert {url.removeprefix("/static/") for url in seen} == GRAPH


# ------------------------------------------------------------------- policies


def test_immutable_pins_a_stamped_url_and_never_a_bare_one(static_dir: Path) -> None:
    client = TestClient(_app(static_dir, policy="immutable"))
    assert client.get(f"/static/a.js?v={BUILD}").headers["Cache-Control"] == IMMUTABLE_CACHE
    assert client.get(f"/static/app.css?v={BUILD}").headers["Cache-Control"] == IMMUTABLE_CACHE
    # An import nobody stamped must not be cached for a year under its bare URL.
    assert client.get("/static/a.js").headers["Cache-Control"] == REVALIDATE_CACHE
    assert client.get("/static/app.css").headers["Cache-Control"] == REVALIDATE_CACHE
    assert client.get("/static/icon.svg").headers["Cache-Control"] == DAY_CACHE


def test_no_cache_revalidates_every_answer(static_dir: Path) -> None:
    client = TestClient(_app(static_dir, policy="no-cache"))
    for name in ("a.js", "app.css", "icon.svg"):
        response = client.get(f"/static/{name}?v={BUILD}")
        assert response.headers["Cache-Control"] == REVALIDATE_CACHE, name
        assert response.headers["ETag"], name


def test_a_bad_policy_or_an_empty_build_is_refused(static_dir: Path) -> None:
    with pytest.raises(ValueError, match="policy"):
        StampedStaticFiles(directory=static_dir, build=BUILD, policy="forever")
    with pytest.raises(ValueError, match="build"):
        StampedStaticFiles(directory=static_dir, build="")


# --------------------------------------------------------------------- the tag


@pytest.mark.parametrize("name", ["app.js", "app.css", "icon.svg"])
def test_a_matching_if_none_match_gets_a_bodiless_304_that_keeps_its_policy(static_dir: Path, name: str) -> None:
    client = TestClient(_app(static_dir))
    first = client.get(f"/static/{name}?v={BUILD}")
    again = client.get(f"/static/{name}?v={BUILD}", headers={"If-None-Match": first.headers["ETag"]})
    assert again.status_code == 304
    assert again.content == b""
    assert again.headers["ETag"] == first.headers["ETag"]
    assert again.headers["Cache-Control"] == first.headers["Cache-Control"]


def test_the_tag_covers_the_bytes_sent(static_dir: Path) -> None:
    client = TestClient(_app(static_dir, policy="no-cache"))
    before = client.get(f"/static/app.js?v={BUILD}").headers["ETag"]
    (static_dir / "app.js").write_text(TREE["app.js"] + "// edited\n", encoding="utf-8")
    after = client.get(f"/static/app.js?v={BUILD}", headers={"If-None-Match": before})
    assert after.status_code == 200, "an edit under the same URL must be sent again"
    assert after.headers["ETag"] != before
    # The same source under another build is other bytes, so another tag.
    other = TestClient(_app(static_dir, policy="no-cache", build="999999999999"))
    assert other.get("/static/app.js?v=999999999999").headers["ETag"] != after.headers["ETag"]


# -------------------------------------------------------------------- stamping


def test_stamping_replaces_an_existing_stamp_and_is_idempotent() -> None:
    source = "import { a } from './a.js?v=old';\nimport('/static/lazy.js?v=old');\n"
    once = stamp_module(source, BUILD)
    assert once == f"import {{ a }} from './a.js?v={BUILD}';\nimport('/static/lazy.js?v={BUILD}');\n"
    assert stamp_module(once, BUILD) == once


def test_stamping_leaves_what_it_does_not_own_alone() -> None:
    source = (
        "import x from 'lodash';\n"
        "import y from 'https://cdn.example/y.js';\n"
        "import z from '/other/z.js';\n"
        "import w from './data.json';\n"
        "const note = 'see ./a.js for details';\n"
    )
    assert stamp_module(source, BUILD) == source
    page = '<script src="https://cdn.example/x.js"></script><img src="/static/logo.png"><a href="/static/readme.md">'
    assert stamp_page(page, BUILD) == page


def test_a_custom_url_prefix_is_stamped_and_the_default_one_is_not() -> None:
    page = '<script src="/assets/app.js"></script><script src="/static/app.js"></script>'
    assert stamp_page(page, BUILD, "/assets/") == (
        f'<script src="/assets/app.js?v={BUILD}"></script><script src="/static/app.js"></script>'
    )


def test_stylesheet_imports_are_stamped_in_both_spellings() -> None:
    source = '@import "./a.css";\n@import url(\'/static/b.css\');\n@import url("https://x/y.css");\n'
    assert stamp_stylesheet(source, BUILD) == (
        f'@import "./a.css?v={BUILD}";\n@import url(\'/static/b.css?v={BUILD}\');\n@import url("https://x/y.css");\n'
    )


# ------------------------------------------------------------------ fleet hash


def test_the_fleet_hash_rotates_on_any_edit_and_is_empty_without_files(static_dir: Path, tmp_path: Path) -> None:
    first = fleet_hash(static_dir)
    assert re.fullmatch(r"[0-9a-f]{12}", first)
    assert fleet_hash(static_dir) == first
    (static_dir / "lib" / "c.js").write_text("export const c = 4;\n", encoding="utf-8")
    assert fleet_hash(static_dir) != first, "an edit to a module nothing else changed must still rotate the hash"
    (tmp_path / "empty").mkdir()
    assert fleet_hash(tmp_path / "empty") == ""
    assert fleet_hash(tmp_path / "missing") == ""
