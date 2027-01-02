"""The fleet-helpers wheel, built and used as an app uses it: through the documented shim, from a folder of its own."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from scripts.ratchets.update_bot import bump
from src.no_window import NO_WINDOW

REPO_ROOT = Path(__file__).resolve().parents[3]
PACKAGE = REPO_ROOT / "scripts" / "helpers_package"
SHIM = (PACKAGE / "helpers_shim.py").read_text(encoding="utf-8")
MANIFEST = tomllib.loads((REPO_ROOT / "config" / "helpers_package" / "pyproject.toml").read_text(encoding="utf-8"))
# Kept as copies in an app; the reasons are in docs/shared-code/helpers-package.md ("What stays a copy").
CHANNEL = "app/webapp/static/_vendored"
STAYS_VENDORED = {"installer", "installer_migrate", "installer_declaration", "installer_inplace", "ports_scan",
                  "usage_log_worker"}


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    overlay = tmp_path_factory.mktemp("wheel") / "site-packages"
    bump.install_release(REPO_ROOT, overlay, bump.HELPERS)
    return overlay


@pytest.fixture()
def app(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "__init__.py").write_text(SHIM, encoding="utf-8")
    return tmp_path


def _python(app: Path, site: Path | None, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "APP_PASSWORD_FILE")}
    env["PYTHONUTF8"] = "1"
    if site:
        env["PYTHONPATH"] = str(site)
    return subprocess.run([sys.executable, *args], cwd=app, env=env, capture_output=True, text=True, encoding="utf-8",
                          timeout=60, creationflags=NO_WINDOW, check=False)


def test_the_wheel_holds_every_src_component_but_the_listed_exceptions() -> None:
    components = tomllib.loads((REPO_ROOT / ".fleet.toml").read_text(encoding="utf-8"))["components"]
    published = {v["src"].removeprefix("src/") for k, v in components.items()
                 if v["src"].startswith("src/") and k not in STAYS_VENDORED}
    files = MANIFEST["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]
    shipped = {src.removeprefix("../../src/") for src in files if src.startswith("../../src/")}
    assert shipped == published


def test_the_wheel_holds_every_web_component_byte_for_byte(site: Path) -> None:
    """The release step gates adopters on this wheel, so a component missing here would reach no gate."""
    components = tomllib.loads((REPO_ROOT / ".fleet.toml").read_text(encoding="utf-8"))["components"]
    folders = [v["src"] for v in components.values() if v["src"].startswith(f"{CHANNEL}/")]
    assert len(folders) > 30
    for folder in folders:
        source = REPO_ROOT / folder
        packaged = site / "fleet_helpers" / "web" / "_vendored" / source.relative_to(REPO_ROOT / CHANNEL)
        wanted = {f.relative_to(source): f.read_bytes() for f in source.rglob("*") if f.is_file()}
        assert wanted == {f.relative_to(packaged): f.read_bytes() for f in packaged.rglob("*") if f.is_file()}, folder


def test_every_module_imports_as_src_and_answers_for_the_app_not_the_package(app: Path, site: Path) -> None:
    names = sorted(p.stem for p in (site / "fleet_helpers" / "modules").iterdir() if p.name != "__pycache__")
    code = (f"import importlib\nfor n in {names!r}: importlib.import_module('src.' + n)\n"
            "from src import build_info, password, remote_bind, restart_check\n"
            "from src.doc_capture import engine\n"
            "print(build_info.PROJECT_ROOT, password.DEFAULT_PATH.parent.parent, remote_bind.PROJECT_ROOT, "
            "restart_check.TRAY_BAT.parent, engine.REPO_ROOT, sep='\\n')")
    done = _python(app, site, "-c", code)
    assert done.returncode == 0, done.stderr
    assert {Path(line) for line in done.stdout.splitlines()} == {app.resolve()}


def test_the_fleet_root_is_the_app_folder_parent_wherever_the_package_sits(app: Path, site: Path) -> None:
    """A worktree with a linked `.venv` runs the package from inside another checkout."""
    (app / ".fleet.toml").write_text("", encoding="utf-8")
    (site / ".fleet.toml").write_text("", encoding="utf-8")
    code = ("import os; os.environ.update(FLEET_HOME=os.getcwd(), XDG_CONFIG_HOME=os.getcwd(), FLEET_ROOT='')\n"
            "from src import fleet_paths, fleet_root\n"
            "print(fleet_paths.fleet_root().path, fleet_root.fleet_root(), sep='\\n')")
    done = _python(app, site, "-c", code)
    assert {Path(line) for line in done.stdout.splitlines()} == {app.resolve().parent}, done.stderr


def test_no_module_locates_the_app_from_its_own_file(site: Path) -> None:
    """Both name the app's `src` package first and fall back to `__file__` only as a plain local copy."""
    using = {p.name for p in (site / "fleet_helpers" / "modules").rglob("*.py")
             if any(isinstance(n, ast.Name) and n.id == "__file__" for n in ast.walk(ast.parse(p.read_bytes())))}
    assert using == {"build_info.py", "fleet_paths.py"}


def test_a_helper_runs_as_a_module_and_a_local_file_wins(app: Path, site: Path) -> None:
    assert _python(app, site, "-m", "src.restart_check", "--help").returncode == 0
    (app / "src" / "no_window.py").write_text("NO_WINDOW = 'the app own copy'\n", encoding="utf-8")
    done = _python(app, site, "-c", "from src.no_window import NO_WINDOW; print(NO_WINDOW)")
    assert done.stdout.strip() == "the app own copy", done.stderr


@pytest.mark.parametrize("no_install", ["sys.prefix = sys.base_prefix", "hidden.add('pip')", "pass"])
def test_where_nothing_can_be_installed_only_a_module_that_needs_a_helper_fails(app: Path, no_install: str) -> None:
    """The system Python, a .venv without pip and a missing pin: setup still runs its helper-free modules."""
    if no_install != "pass":
        (app / "requirements.txt").write_text("fleet-helpers @ https://example.invalid/x.whl\n", encoding="utf-8")
    (app / "src" / "plain.py").write_text("print('ran')\n", encoding="utf-8")
    probe = ("import importlib.util as u, sys\nfind, hidden = u.find_spec, {'fleet_helpers'}\n"
             "u.find_spec = lambda name, package=None: None if name in hidden else find(name, package)\n"
             f"{no_install}\nimport src.plain\nimport src.no_window")
    done = _python(app, None, "-c", probe)
    assert done.stdout.strip() == "ran", done.stderr
    assert done.returncode == 1 and "No module named 'src.no_window'" in done.stderr


def test_the_bot_moves_the_helpers_pin_and_leaves_the_ratchets_pin() -> None:
    line = ("fleet-{0} @ https://github.com/o/r/releases/download/{0}-v1.0.0/fleet_{0}-1.0.0-py3-none-any.whl\n")
    text = line.format("ratchets") + line.format("helpers")
    moved = bump.repin(text, "1.0.0", "1.2.0", bump.HELPERS)
    assert moved == line.format("ratchets") + line.format("helpers").replace("1.0.0", "1.2.0")
    assert (bump.pinned(moved), bump.pinned(moved, bump.HELPERS)) == ("1.0.0", "1.2.0")


def test_a_repo_on_the_bot_must_name_the_gate_that_exercises_its_helpers(tmp_path: Path) -> None:
    load = lambda: bump.parse_config(bump.checkout_tables(tmp_path), None, bump.HELPERS)  # noqa: E731
    (tmp_path / ".fleet.toml").write_text("[helpers_update]\nenabled = true\n", encoding="utf-8")
    with pytest.raises(ValueError, match="helpers_update.*gate"):
        load()
    (tmp_path / ".fleet.toml").write_text("", encoding="utf-8")
    assert load().enabled is False
