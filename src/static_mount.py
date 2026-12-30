"""The one static-file mount for a web app: build-stamped URLs, an ``ETag`` and a cache policy.

A bare ``StaticFiles`` mount sends no ``Cache-Control``. After an update a browser reuses a cached
module next to a newer one, the module graph fails at import, and nothing on the page can be
clicked. This module is the mount that cannot do that, for every web page an app serves, installed
or not:

* ``stamp_page(html, build)`` puts ``?v=<build>`` on every ``/static/`` script and stylesheet the
  page names; ``stamp_module(source, build)`` does the same for every module a script imports
  (static, dynamic and side-effect imports, relative or under ``/static/``) and
  ``stamp_stylesheet`` for every ``@import``. A copy the browser cached under the bare URL is left
  behind, because the new URL was never fetched. Stamping replaces an existing ``?v=``, so a body
  stamped twice is the same body.
* ``StampedStaticFiles(directory=..., build=..., policy=...)`` serves the files. Scripts and
  stylesheets are sent with their imports stamped. Every response carries a ``Cache-Control`` and
  an ``ETag`` (weak, over the bytes sent, so an edit under the same URL is sent again), and a
  matching ``If-None-Match`` gets a bodiless ``304``.
* The policy is the app's choice. ``"immutable"`` is for assets frozen at startup: a script or
  stylesheet fetched at its stamped URL is cached for a year, one fetched at a bare URL is
  ``no-cache`` so it is never pinned. ``"no-cache"`` is for assets served live from the checkout:
  every answer revalidates. ``no-cache`` alone does not rescue a browser that already holds a copy
  cached without the header, so the stamp is needed under both.
* ``components=`` names a second folder, looked in after ``directory``: the web components of the
  ``fleet-helpers`` package (``fleet_helpers.web_components``), so an app serves them with no copy of its own.
* ``fleet_hash(directory)`` is one hash over every script, stylesheet and icon, for an app that has
  no build identity of its own: any edit rotates every stamp, so a transitive edit is never missed.

The shell document is not served from here: route ``/`` through ``src/shell_etag.py`` after
``stamp_page``. Register ``StreamSafeGZipMiddleware`` (``src/compression.py``) last as usual.

Vendor-verbatim: an adopter copies this file byte-identical into its own ``src/`` (with
``src/shell_etag.py``) and mounts it::

    app.mount("/static", StampedStaticFiles(directory=STATIC_DIR, build=BUILD_HASH), name="static")

The conventions ratchet's ``static-mount`` rule fails a ``StaticFiles`` mount or subclass anywhere
else. Requires ``starlette`` (already present in any FastAPI app).
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from src.shell_etag import etag_for, etag_matches

IMMUTABLE_CACHE = "public, max-age=31536000, immutable"
REVALIDATE_CACHE = "no-cache"
# Icons, manifests and fonts keep their URL across builds and change rarely.
DAY_CACHE = "public, max-age=86400"
POLICIES = ("immutable", "no-cache")

DEFAULT_URL_PREFIX = "/static/"
_MODULE_SUFFIXES = (".js", ".mjs")
_STYLESHEET_SUFFIX = ".css"
# The files the fleet hash covers: what a stamped URL can name, plus the icons a page draws from.
_HASHED_SUFFIXES = (".js", ".mjs", ".css", ".svg")
_HASH_LENGTH = 12
_STAMP_QUERY = "v="
_PATH_CHARS = r"[\w\-./]+"
# Content types sent for what is rewritten; Starlette adds the charset to a ``text/`` type.
_MEDIA_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css"}


def _page_pattern(prefix: str) -> re.Pattern[str]:
    """``href``/``src`` naming a script or stylesheet under ``prefix``, with any existing stamp."""
    return re.compile(
        r"""((?:href|src)=(['"]))(""" + re.escape(prefix) + _PATH_CHARS + r"""\.(?:css|m?js))(\?v=[^'"]*)?(\2)"""
    )


def _module_pattern(prefix: str) -> re.Pattern[str]:
    """The specifier of ``from '…'``, ``import '…'`` and ``import('…')``: relative, or under ``prefix``."""
    return re.compile(
        r"""((?:\bfrom|\bimport\s*\(|^\s*import)\s*(['"]))"""
        r"""((?:\.{1,2}/|""" + re.escape(prefix) + r""")""" + _PATH_CHARS + r"""\.m?js)(\?v=[^'"]*)?(\2)""",
        re.MULTILINE,
    )


def _stylesheet_pattern(prefix: str) -> re.Pattern[str]:
    """The specifier of ``@import '…'`` and ``@import url('…')``: relative, or under ``prefix``."""
    return re.compile(
        r"""(@import\s+(?:url\(\s*)?(['"]))"""
        r"""((?:\.{1,2}/|""" + re.escape(prefix) + r""")""" + _PATH_CHARS + r"""\.css)(\?v=[^'"]*)?(\2)"""
    )


def _stamp(pattern: re.Pattern[str], text: str, build: str) -> str:
    return pattern.sub(lambda m: f"{m.group(1)}{m.group(3)}?v={build}{m.group(5)}", text)


def stamp_page(html: str, build: str, url_prefix: str = DEFAULT_URL_PREFIX) -> str:
    """``?v=<build>`` on every script and stylesheet URL under ``url_prefix`` the page names."""
    return _stamp(_page_pattern(url_prefix), html, build)


def stamp_module(source: str, build: str, url_prefix: str = DEFAULT_URL_PREFIX) -> str:
    """``?v=<build>`` on every module ``source`` imports, relative or under ``url_prefix``."""
    return _stamp(_module_pattern(url_prefix), source, build)


def stamp_stylesheet(source: str, build: str, url_prefix: str = DEFAULT_URL_PREFIX) -> str:
    """``?v=<build>`` on every stylesheet ``source`` imports with ``@import``."""
    return _stamp(_stylesheet_pattern(url_prefix), source, build)


def _hashed_files(directory: Path) -> Iterator[Path]:
    for path in sorted(directory.rglob("*")):
        if path.is_file() and path.suffix.lower() in _HASHED_SUFFIXES:
            yield path


def fleet_hash(directory: str | os.PathLike[str]) -> str:
    """One short hash over every script, stylesheet and icon under ``directory``; ``""`` when none.

    A single value, not one per file: a module whose own bytes did not change can still import one
    that did, so any edit has to rotate every stamp.
    """
    root = Path(directory)
    if not root.is_dir():
        return ""
    lines = [
        f"{path.relative_to(root).as_posix()}:{hashlib.sha256(path.read_bytes()).hexdigest()}"
        for path in _hashed_files(root)
    ]
    if not lines:
        return ""
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:_HASH_LENGTH]


class StampedStaticFiles(StaticFiles):
    """A static mount that stamps what it serves and says how long it may be cached."""

    def __init__(
        self,
        *,
        directory: str | os.PathLike[str],
        build: str,
        policy: str = "immutable",
        url_prefix: str = DEFAULT_URL_PREFIX,
        components: str | os.PathLike[str] | None = None,
        **options: Any,
    ) -> None:
        if not build:
            raise ValueError("StampedStaticFiles needs a non-empty build to stamp URLs with")
        if policy not in POLICIES:
            raise ValueError(f"policy must be one of {', '.join(POLICIES)}, not {policy!r}")
        super().__init__(directory=directory, **options)
        if components is not None:
            if not Path(components).is_dir():
                raise ValueError(f"the components folder does not exist: {components}")
            # Starlette tries these in order, so a file the app keeps itself wins over the package's.
            self.all_directories = [*self.all_directories, components]
        self._build = build
        self._policy = policy
        self._url_prefix = url_prefix

    def _cache_control(self, suffix: str, scope: Scope) -> str:
        if self._policy == "no-cache":
            return REVALIDATE_CACHE
        if suffix in _MODULE_SUFFIXES or suffix == _STYLESHEET_SUFFIX:
            # Pinned for a year only at a stamped URL; a bare one is what an unstamped import asks for.
            stamped = _STAMP_QUERY in scope.get("query_string", b"").decode("latin-1")
            return IMMUTABLE_CACHE if stamped else REVALIDATE_CACHE
        return DAY_CACHE

    def _rewrite(self, text: str, suffix: str) -> str:
        if suffix == _STYLESHEET_SUFFIX:
            return stamp_stylesheet(text, self._build, self._url_prefix)
        return stamp_module(text, self._build, self._url_prefix)

    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        suffix = Path(full_path).suffix.lower()
        cache_control = self._cache_control(suffix, scope)
        if suffix not in _MEDIA_TYPES:
            response = super().file_response(full_path, stat_result, scope, status_code)
            response.headers["Cache-Control"] = cache_control
            return response
        body = self._rewrite(Path(full_path).read_text(encoding="utf-8"), suffix).encode("utf-8")
        etag = etag_for(body)
        headers = {"Cache-Control": cache_control, "ETag": etag}
        # A repeated If-None-Match header line is one comma-joined list (RFC 9110).
        if etag_matches(", ".join(Headers(scope=scope).getlist("if-none-match")), etag):
            return Response(status_code=304, headers=headers)
        return Response(body, status_code, headers, media_type=_MEDIA_TYPES[suffix])
