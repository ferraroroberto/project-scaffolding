"""Makes the sibling ``_fakes`` module importable, and refuses the real Google libraries."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture(autouse=True)
def no_real_google(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A test that forgets a fake fails here instead of reaching Google or the real client file."""
    for name in ("google", "google_auth_httplib2", "google_auth_oauthlib", "googleapiclient", "httplib2"):
        monkeypatch.setitem(sys.modules, name, None)
    monkeypatch.setenv("FLEET_GOOGLE_OAUTH_CLIENT", str(tmp_path / "client" / "oauth_client.json"))
