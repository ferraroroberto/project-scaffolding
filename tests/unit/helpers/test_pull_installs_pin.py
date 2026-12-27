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
    answer = _pull(app)
    assert answer["state"] == "pulled" and seen == [PIN.format("1.1.0")]
    assert [(step["id"], step["state"]) for step in answer["steps"]] == [("pull", "done"), ("helpers", "done")]
    assert answer["steps"][1]["text"].startswith("Installed fleet-helpers ")


def test_a_pin_that_does_not_install_is_not_reported_as_pulled(clone, monkeypatch: pytest.MonkeyPatch) -> None:
    origin, app = clone
    monkeypatch.setattr(su, "_install_pin", lambda _pin: "no route")
    write(origin, "requirements.txt", PIN.format("1.1.0") + "\n")
    _commit(origin)
    answer = _pull(app)
    assert answer["state"] == "failed" and "no route" in answer["reason"] and "pip install" in answer["recovery"]
    step = answer["steps"][-1]
    assert (step["state"], step["reason"], step["recovery"]) == ("failed", "no route", answer["recovery"])
    assert "fleet-helpers" in step["package"]


def test_the_steps_of_a_pull_are_readable_while_it_runs(clone, monkeypatch: pytest.MonkeyPatch) -> None:
    origin, app = clone
    steps, during = su.Steps(), []
    monkeypatch.setattr(su, "_install_pin", lambda _pin: during.extend(steps.snapshot()))
    write(origin, "requirements.txt", PIN.format("1.1.0") + "\n")
    _commit(origin)
    git(app, "fetch", "-q")
    su.pull_update(app, steps=steps)
    assert [step["state"] for step in during] == ["done", "running"]
    assert during[1]["text"].startswith("New shared helpers version found: fleet-helpers ")


def test_a_step_nobody_finished_is_unknown() -> None:
    steps = su.Steps()
    steps.report("pull", "done", "Pulled")
    steps.report("install", "running", "Installing")
    assert [step["state"] for step in su.abandoned_steps(steps.snapshot())] == ["done", "unknown"]
