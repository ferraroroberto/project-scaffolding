"""A web app serving its page's shared components from the built ``fleet-helpers`` wheel, with no copy of its own."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ratchets.update_bot import bump
from src.no_window import NO_WINDOW

REPO_ROOT = Path(__file__).resolve().parents[3]
SHIM = (REPO_ROOT / "scripts" / "helpers_package" / "helpers_shim.py").read_text(encoding="utf-8")
VERSION = "9.8.7"
STAMP = hashlib.sha256(f"abc123 {VERSION}".encode()).hexdigest()[:12]
PIN = "fleet-helpers @ https://example.invalid/fleet_helpers-{}-py3-none-any.whl\n"

# Walks every script and stylesheet the page reaches, as a browser does, and prints each URL with its status.
WALK = r'''
import posixpath, re
from pathlib import Path
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.testclient import TestClient
from fleet_helpers import web_components
from src.static_mount import StampedStaticFiles, stamp_page
build = web_components.stamped_build('abc123')
static = Path('static').resolve()
files = StampedStaticFiles(directory=static, build=build, components=web_components.static_root())
client = TestClient(Starlette(routes=[Mount('/static', files)]))
todo = re.findall(r'(?:href|src)="([^"]+)"', stamp_page((static / 'index.html').read_text('utf-8'), build))
seen = {}
while todo:
    url = todo.pop()
    if url in seen:
        continue
    answer = client.get(url)
    seen[url] = answer.status_code
    base = url.split('?')[0]
    todo += [posixpath.normpath(posixpath.join(posixpath.dirname(base), ref))
             for ref in re.findall(r"""(?:from|import)\s*\(?\s*['"]([./][^'"]+)['"]""", answer.text)]
for url, status in sorted(seen.items()):
    print(status, url)
'''


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The wheel of this tree, installed under a version of its own so the pin can be older or newer."""
    source = tmp_path_factory.mktemp("source")
    for folder in ("config/helpers_package", "scripts/helpers_package", "src", "app/webapp/static/_vendored"):
        shutil.copytree(REPO_ROOT / folder, source / folder, ignore=shutil.ignore_patterns("__pycache__"))
    manifest = source / "config" / "helpers_package" / "pyproject.toml"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(re.sub(r'(?m)^version = ".*"$', f'version = "{VERSION}"', text), encoding="utf-8")
    overlay = tmp_path_factory.mktemp("wheel") / "site-packages"
    bump.install_release(source, overlay, bump.HELPERS)
    return overlay


@pytest.fixture()
def app(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "__init__.py").write_text(SHIM, encoding="utf-8")
    (tmp_path / "requirements.txt").write_text(PIN.format(VERSION), encoding="utf-8")
    (tmp_path / "static").mkdir()
    (tmp_path / "static" / "index.html").write_text(
        '<link rel="stylesheet" href="/static/_vendored/shell/page-foot/restart-sheet.css">'
        '<script type="module" src="/static/app.js"></script>', encoding="utf-8")
    (tmp_path / "static" / "app.js").write_text(
        "import { openRestartSheet } from '/static/_vendored/shell/page-foot/restart-sheet.js';\n"
        "import { bindSecuritySettings } from './_vendored/access/security-settings/security-settings.js';\n",
        encoding="utf-8")
    return tmp_path


def _run(app: Path, site: Path, code: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(PYTHONPATH=str(site), PYTHONUTF8="1")
    return subprocess.run([sys.executable, "-c", code], cwd=app, env=env, capture_output=True, text=True, encoding="utf-8",
                          timeout=60, creationflags=NO_WINDOW, check=False)


def _walk(app: Path, site: Path) -> dict[str, str]:
    done = _run(app, site, WALK)
    assert done.returncode == 0, done.stderr
    return dict(reversed(line.split(" ", 1)) for line in done.stdout.splitlines())


def test_the_restart_sheet_and_all_it_imports_load_with_no_copy_in_the_app(app: Path, site: Path) -> None:
    served = _walk(app, site)
    assert set(served.values()) == {"200"}, served
    assert f"/static/_vendored/shell/page-foot/restart-sheet.js?v={STAMP}" in served
    assert f"/static/_vendored/shell/page-foot/page-foot.js?v={STAMP}" in served, "a component's own import"
    assert all(url.endswith(f"?v={STAMP}") for url in served), "the package version busts the cache"


def test_a_file_the_app_keeps_wins_over_the_package(app: Path, site: Path) -> None:
    fork = app / "static" / "_vendored" / "shell" / "page-foot" / "page-foot.js"
    fork.parent.mkdir(parents=True)
    fork.write_text("import '/static/only-in-the-fork.js';\n", encoding="utf-8")
    assert _walk(app, site)[f"/static/only-in-the-fork.js?v={STAMP}"] == "404"


@pytest.mark.parametrize(("pinned", "starts"), [("9.8.7", True), ("9.8.6", True), ("9.10.0", False)])
def test_a_package_older_than_the_pin_refuses_to_start_and_names_the_fix(
    app: Path, site: Path, pinned: str, starts: bool
) -> None:
    (app / "requirements.txt").write_text(PIN.format(pinned), encoding="utf-8")
    done = _run(app, site, WALK)
    assert (done.returncode == 0) is starts, done.stderr
    if not starts:
        assert f"fleet-helpers {VERSION} is installed and {pinned} is pinned" in done.stderr
        assert "python -m pip install -r requirements.txt" in done.stderr


@pytest.mark.parametrize("pin", ["fleet-helpers=={}", "fleet-helpers @ git+https://git.example.invalid/g/p.git@helpers-v{}"
                                 "#subdirectory=config/helpers_package"], ids=["index", "git"])
def test_a_pin_with_no_wheel_name_is_compared_too(app: Path, site: Path, pin: str) -> None:
    (app / "requirements.txt").write_text(pin.format("9.10.0") + "\n", encoding="utf-8")
    done = _run(app, site, WALK)
    assert done.returncode != 0 and done.stderr.count("9.10.0 is pinned") == 2, done.stderr  # the shim, then the package
    (app / "requirements.txt").write_text(pin.format(VERSION) + "\n", encoding="utf-8")
    assert "is pinned" not in _run(app, site, "import src.no_window; from src import self_update as s, build_info as b; "
                                   "assert s.packages_to_install((b.repo_root() / 'requirements.txt').read_text()) == []").stderr


def test_server_code_reads_one_component_file_and_a_missing_one_is_named(app: Path, site: Path) -> None:
    code = "import src; from fleet_helpers.web_components import component_file as f; print('<symbol' in f({!r}).read_text('utf-8'))"
    assert _run(app, site, code.format("shell/icons/icons-sprite.html")).stdout.strip() == "True"
    assert "no web component file shell/icons/gone.html" in _run(app, site, code.format("shell/icons/gone.html")).stderr


def test_a_module_the_old_package_lacks_fails_beside_the_line_that_names_the_fix(app: Path, site: Path) -> None:
    """The first adopting pull on a machine nothing installed on: the old package has no `web_components` to refuse."""
    (app / "requirements.txt").write_text(PIN.format("9.10.0"), encoding="utf-8")
    done = _run(app, site, "import src.a_later_module")
    assert done.returncode == 1 and "No module named 'src.a_later_module'" in done.stderr
    assert f"fleet-helpers {VERSION} is installed and 9.10.0 is pinned" in done.stderr
    assert "python -m pip install -r requirements.txt" in done.stderr
    (app / "requirements.txt").write_text(PIN.format(VERSION), encoding="utf-8")
    assert "is pinned" not in _run(app, site, "import src.a_later_module").stderr
