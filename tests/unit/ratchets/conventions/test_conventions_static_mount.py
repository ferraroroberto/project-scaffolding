"""The `static-mount` rule: a web app's static files go through the vendored `StampedStaticFiles`.

A bare `StaticFiles` mount sends no `Cache-Control`, so a browser mixes a cached module with a newer one
and the page dies at import. The rule is on for every repo that enables the stage, with no `rules` entry
and no `[[conventions_ratchet.must_use]]` table, so a new app is held to it from its first commit.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.ratchets import conventions_ratchet as cr
from tests._git_repo import git, write

RULE = "static-mount"
MOUNT = 'app.mount("/static", StaticFiles(directory="static"), name="static")\n'
BARE_APP = "from fastapi.staticfiles import StaticFiles\n\n" + MOUNT


def parse(extra: str = "") -> cr.Config:
    """The config the gate runs: what the repo named, plus the rules every enabled stage runs."""
    cfg = cr.parse_config('[conventions_ratchet]\nenabled = true\nrules = ["no-window"]\n' + extra)
    assert cfg is not None and cfg.rules == ("no-window",), "the default rule is not part of what a repo declares"
    return cr.with_default_rules(cfg)


def hits(src: str, path: str = "app/webapp/server.py", cfg: cr.Config | None = None) -> list[str]:
    cfg = cfg or parse()
    return [f"{h.rule}:{h.line}" for h in cr.scan_source(src, path, cr.rules_for(path, cfg))]


def run_mode(root: Path, *, init: bool = False, update: bool = False, allow: bool = False) -> int:
    return cr.run(root, init=init, update=update, allow_additions=allow)


def test_the_rule_is_known_and_on_without_being_named_or_declared() -> None:
    assert RULE in cr.RULES and RULE in cr.DEFAULT_RULES
    cfg = parse()
    assert cfg.rules == ("no-window", RULE) and not cfg.must_use
    assert RULE in cr.rules_for("app/webapp/server.py", cfg)


@pytest.mark.parametrize(
    "src",
    [
        pytest.param("from fastapi.staticfiles import StaticFiles\n" + MOUNT, id="fastapi-from"),
        pytest.param("from starlette.staticfiles import StaticFiles\n" + MOUNT, id="starlette-from"),
        pytest.param("from starlette.staticfiles import StaticFiles as SF\napp.mount('/s', SF(directory='s'))\n", id="alias"),
        pytest.param("import fastapi.staticfiles\napp.mount('/s', fastapi.staticfiles.StaticFiles(directory='s'))\n",
                     id="dotted-import"),
        pytest.param("from starlette import staticfiles\napp.mount('/s', staticfiles.StaticFiles(directory='s'))\n",
                     id="module-import"),
        pytest.param("import starlette.staticfiles as sf\napp.mount('/s', sf.StaticFiles(directory='s'))\n", id="module-alias"),
    ],
)
def test_a_bare_mount_is_a_hit_in_every_spelling(src: str) -> None:
    assert hits(src)[-1].startswith(f"{RULE}:"), src


@pytest.mark.parametrize("module", ["fastapi.staticfiles", "starlette.staticfiles"])
def test_a_subclass_is_a_hit_too(module: str) -> None:
    src = f"from {module} import StaticFiles\n\n\nclass CachingStaticFiles(StaticFiles):\n    pass\n"
    assert hits(src) == [f"{RULE}:4"]


def test_the_vendored_mount_and_unrelated_names_are_not_hits() -> None:
    assert hits("from src.static_mount import StampedStaticFiles\n\napp.mount('/s', StampedStaticFiles(directory='s', build='x'))\n") == []
    assert hits("class StaticFiles:\n    pass\n\nStaticFiles()\n") == []  # a name this module defines, not the library's
    assert hits("from .staticfiles import StaticFiles\nStaticFiles()\n") == []  # a sibling module
    assert hits("from fastapi import FastAPI\n\napp = FastAPI()\n") == []


def test_the_vendored_module_a_test_module_and_a_reasoned_marker_are_not_held_to_it() -> None:
    src = "from starlette.staticfiles import StaticFiles\n\n\nclass StampedStaticFiles(StaticFiles):\n    pass\n"
    assert hits(src, "src/static_mount.py") == []
    assert hits(src, "app/vendor/static_mount.py") == []  # wherever the adopter copied it
    assert hits(src, "tests/test_server.py") == []
    marked = "from starlette.staticfiles import StaticFiles\n# static-mount-exempt: serves one file, never a page\n" + MOUNT
    assert hits(marked) == []
    assert hits(marked.replace("serves one file, never a page", "")) == [f"{RULE}:3"]  # no reason exempts nothing


def test_exclude_by_rule_lets_one_path_keep_a_bare_mount() -> None:
    cfg = parse('exclude_by_rule = { static-mount = ["scripts/preview/**"] }\n')
    src = "from starlette.staticfiles import StaticFiles\n" + MOUNT
    assert hits(src, "scripts/preview/serve.py", cfg) == []
    assert hits(src, "app/server.py", cfg) == [f"{RULE}:2"]


def fixture_repo(root: Path, extra_config: str = "") -> Path:
    """A web app that mounts stock static files and declares no `must_use` entry at all."""
    git(root, "init", "-q")
    (root / ".fleet.toml").write_text(
        '[conventions_ratchet]\nenabled = true\nrules = ["no-window"]\n' + extra_config, encoding="utf-8")
    write(root, "app/webapp/server.py", BARE_APP)
    return root


def test_a_fixture_repo_with_a_bare_mount_and_no_must_use_entry_fails_the_gate(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = fixture_repo(tmp_path)
    (repo / "app/webapp/server.py").unlink()
    assert run_mode(repo, init=True) == cr.EXIT_PASS  # the baseline is taken before the app mounts anything
    write(repo, "app/webapp/server.py", BARE_APP)
    capsys.readouterr()
    assert run_mode(repo) == cr.EXIT_RISE
    out = capsys.readouterr().out
    assert "app/webapp/server.py:3: [static-mount]" in out
    assert "mount the vendored `StampedStaticFiles`" in out


def test_an_existing_mount_is_recorded_and_a_new_one_still_fails(tmp_path: Path) -> None:
    repo = fixture_repo(tmp_path)
    assert run_mode(repo, init=True) == cr.EXIT_PASS
    assert '"static-mount": 1' in (repo / cr.DEFAULT_BASELINE).read_text(encoding="utf-8")
    assert run_mode(repo) == cr.EXIT_PASS
    write(repo, "app/webapp/other.py", "from starlette.staticfiles import StaticFiles\n\nM = StaticFiles(directory='x')\n")
    assert run_mode(repo) == cr.EXIT_RISE
    assert run_mode(repo, update=True) == cr.EXIT_RISE  # shrink-only: a rise needs --allow-additions
    assert run_mode(repo, update=True, allow=True) == cr.EXIT_PASS


def test_migrating_a_mount_to_the_vendored_one_shrinks_the_baseline_to_zero(tmp_path: Path) -> None:
    repo = fixture_repo(tmp_path)
    run_mode(repo, init=True)
    write(repo, "app/webapp/server.py",
          "from src.static_mount import StampedStaticFiles\n\n"
          'app.mount("/static", StampedStaticFiles(directory="static", build="x"))\n')
    assert run_mode(repo, update=True) == cr.EXIT_PASS
    assert '"entries": []' in (repo / cr.DEFAULT_BASELINE).read_text(encoding="utf-8")
