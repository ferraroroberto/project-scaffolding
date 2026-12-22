"""A Pull that moves the fleet-helpers pin installs it; one that does not leaves pip alone."""

from __future__ import annotations

from pathlib import Path

import pytest

from src import self_update as su
from tests._git_repo import git, write

PIN = "fleet-helpers @ https://example.invalid/helpers-v{0}/fleet_helpers-{0}-py3-none-any.whl"


def _commit(root: Path) -> None:
    git(root, "config", "core.hooksPath", str(root / "no-hooks"))  # the machine's commit hooks are not under test
    git(root, "add", ".")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "x")


@pytest.fixture()
def clone(tmp_path: Path) -> tuple[Path, Path]:
    origin, app = tmp_path / "origin", tmp_path / "app"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    write(origin, "requirements.txt", PIN.format("1.0.0") + "\n")
    _commit(origin)
    git(tmp_path, "clone", "-q", str(origin), str(app))
    return origin, app


def _pull(app: Path) -> dict:
    git(app, "fetch", "-q")
    return su.pull_update(app)


def test_a_moved_pin_is_installed_and_an_unmoved_one_is_not(clone, monkeypatch: pytest.MonkeyPatch) -> None:
    origin, app = clone
    seen: list[str] = []
    monkeypatch.setattr(su, "_install_pin", lambda pin: seen.append(pin))
    write(origin, "a.txt", "a")
    _commit(origin)
    assert _pull(app)["state"] == "pulled" and seen == []
    write(origin, "requirements.txt", PIN.format("1.1.0") + "\n")
    _commit(origin)
    assert _pull(app)["state"] == "pulled" and seen == [PIN.format("1.1.0")]


def test_a_pin_that_does_not_install_is_not_reported_as_pulled(clone, monkeypatch: pytest.MonkeyPatch) -> None:
    origin, app = clone
    monkeypatch.setattr(su, "_install_pin", lambda _pin: "no route")
    write(origin, "requirements.txt", PIN.format("1.1.0") + "\n")
    _commit(origin)
    answer = _pull(app)
    assert answer["state"] == "failed" and "no route" in answer["reason"] and "pip install" in answer["recovery"]
