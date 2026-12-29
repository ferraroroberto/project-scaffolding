"""The ratchet tests judge every rule, weekly ones included: the tiers are `test_ratchet_tiers.py`'s subject."""

import pytest


@pytest.fixture(autouse=True)
def every_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLEET_RATCHET_TIER", "weekly")
