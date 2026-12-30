"""The shared web components, served from the pinned ``fleet-helpers`` package instead of from copies.

The package carries every component at the path an app used to keep its copy, so the page's URLs
(``/static/_vendored/shell/nav/nav-tabs.js``) and the components' imports of each other stay as they
are. An app wires it once, where it builds its static mount::

    from fleet_helpers import web_components

    BUILD = web_components.stamped_build(git_sha)
    app.mount("/static", StampedStaticFiles(
        directory=STATIC_DIR, build=BUILD, components=web_components.static_root()), name="static")

* :func:`static_root` is the folder that holds the package's ``_vendored/``. The mount looks in it
  after the app's own ``static/``, so a file the app keeps wins: that is how a declared fork works.
* :func:`stamped_build` adds the package version to the app's build, so a release that changes a
  component changes every asset URL. Stamp the page with the same value.
* :func:`component_file` is one file on disk, for server code that puts a component's markup in a page.

New code on an old package must never become a page whose scripts answer 404. :func:`static_root`
compares what is installed with the ``fleet-helpers`` line of the app's ``requirements.txt`` and
raises :class:`WebComponentsError`, naming both versions and the command that installs the right one.
A newer package than the pin passes: that is how a release candidate is tried.

Standard library only; Python 3.9. It lives in the package, not in ``src/``: a copy of it would have nothing to
serve. The app's own ``src`` is imported here, because it says where the app is and what it pins.
"""

from __future__ import annotations

import hashlib
import logging
import os
from importlib import metadata
from pathlib import Path

from src.build_info import repo_root
from src.self_update import helpers_behind_pin

_log = logging.getLogger(__name__)

CHANNEL = "_vendored"
WEB = Path(os.path.abspath(__file__)).with_name("web")
_STAMP_LENGTH = 12  # as static_mount.fleet_hash
#: The one command that puts a wrong package right, whatever the reason it is wrong.
FIX = "run `python -m pip install -r requirements.txt` in the app's folder with its .venv Python, then start it again"


class WebComponentsError(RuntimeError):
    """The installed package cannot serve this app's page; the message names the fix."""


def static_root(root: Path | None = None) -> Path:
    """The package folder to serve beside the app's own ``static/``; ``root`` is the app's checkout."""
    behind = helpers_behind_pin(root or repo_root())
    if behind:
        raise WebComponentsError(f"the shared web components are out of date: {behind}. To fix it, {FIX}")
    if not (WEB / CHANNEL).is_dir():
        raise WebComponentsError(f"the installed fleet-helpers package carries no web components. To fix it, {FIX}")
    return WEB


def component_file(path: str, root: Path | None = None) -> Path:
    """One file of a component, by its path under ``_vendored/``: ``shell/icons/icons-sprite.html``."""
    found = static_root(root) / CHANNEL / path
    if not found.is_file():
        raise WebComponentsError(f"the installed fleet-helpers package has no web component file {path}. "
                                 f"If it was added lately, {FIX}")
    return found


def stamped_build(build: str) -> str:
    """One short hash of ``build`` and the package version, for the static mount and ``stamp_page`` alike."""
    try:
        stamp = f"{build} {metadata.version('fleet-helpers')}"
        return hashlib.sha256(stamp.encode("utf-8")).hexdigest()[:_STAMP_LENGTH]
    except metadata.PackageNotFoundError:
        _log.warning("⚠️ the fleet-helpers version is unknown, so asset URLs do not change with it")
        return build
