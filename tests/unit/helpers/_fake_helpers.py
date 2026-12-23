"""A stand-in for the installed `fleet-helpers` package, for tests of what reads its module list."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest


def install_fake_helpers(monkeypatch: pytest.MonkeyPatch, site: Path, *modules: str) -> None:
    """Put a `fleet_helpers` holding empty `modules` (`name`, or `folder/__init__`) first on `sys.path`."""
    package = site / "fleet_helpers"
    for name in ("__init__", *(f"modules/{m}" for m in modules)):
        file = package / f"{name}.py"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("", encoding="utf-8")
    monkeypatch.delitem(sys.modules, "fleet_helpers", raising=False)
    monkeypatch.syspath_prepend(str(site))
