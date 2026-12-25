"""The vendored Google connection row, driven under Node: each state, and what is never connected.

`_google_connection_probe.mjs` loads the real `google-connection.js` against a stubbed
`document` and scripted answers. Node is part of the gate's toolchain, so its absence
fails here.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from src.no_window import NO_WINDOW

REPO_ROOT = Path(__file__).resolve().parents[3]
MODULE = REPO_ROOT / "app" / "webapp" / "static" / "_vendored" / "access" / "google-connection" / "google-connection.js"
PROBE = Path(__file__).resolve().parent / "_google_connection_probe.mjs"


@pytest.fixture(scope="module")
def probe() -> dict[str, Any]:
    node = shutil.which("node")
    assert node, "node is required to run the Google connection row test"
    done = subprocess.run(
        [node, str(PROBE), str(MODULE)],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
        creationflags=NO_WINDOW, check=False,
    )
    assert done.returncode == 0, done.stderr
    result: dict[str, Any] = json.loads(done.stdout)
    return result


@pytest.mark.parametrize(
    ("state", "word", "tone", "command"),
    [
        ("connected", "Connected", "", ""),
        ("missing", "Missing", "attention", "consent-command"),
        ("expired", "Expired", "danger", "consent-command"),
        ("unknown", "Unknown", "neutral", "consent-command"),
    ],
)
def test_each_state_reads_as_itself(probe: dict[str, Any], state: str, word: str, tone: str, command: str) -> None:
    view = probe["views"][state]
    assert (view["state"], view["word"], view["tone"], view["command"]) == (state, word, tone, command)


@pytest.mark.parametrize("name", ["something-new", "toString", "nothing"])
def test_a_state_the_row_does_not_know_is_unknown(probe: dict[str, Any], name: str) -> None:
    assert (probe["views"][name]["state"], probe["views"][name]["word"]) == ("unknown", "Unknown")


def test_values_that_were_not_read_say_so(probe: dict[str, Any]) -> None:
    unread, full = probe["views"]["connected"], probe["views"]["full"]
    assert (unread["account"], unread["scopes"], unread["lastUsed"]) == ("Not known",) * 3
    assert (full["account"], full["scopes"], full["lastUsed"]) == (
        "s***@example.com", "gmail.readonly", "2026-11-30 09:15",
    )


@pytest.mark.parametrize("name", ["failsFirst", "throwsAtOnce", "emptyAnswer", "notAnAnswer", "late"])
def test_an_answer_that_was_not_read_shows_unknown_never_connected(probe: dict[str, Any], name: str) -> None:
    (step,) = probe["scenarios"][name]["seen"]
    assert step["after"] == [{
        "label": "Google", "word": "Unknown", "cls": "google-connection-chip", "tone": "neutral",
        "state": "unknown", "disabled": False, "track": "settings.google",
    }]


def test_connected_is_a_plain_value_and_is_not_repeated_while_the_next_read_runs(probe: dict[str, Any]) -> None:
    good, failed = probe["scenarios"]["failsAfterGood"]["seen"]
    (row,) = good["after"]
    assert (row["label"], row["word"], row["cls"], row["state"]) == (
        "Gmail", "Connected", "settings-row-value", "connected",
    )
    (checking,) = failed["during"]
    assert (checking["label"], checking["word"], checking["disabled"]) == ("Gmail", "Checking…", True)
    (after,) = failed["after"]
    assert (after["label"], after["word"], after["state"]) == ("Gmail", "Unknown", "unknown")


def test_refreshes_made_while_one_runs_share_it(probe: dict[str, Any]) -> None:
    script = probe["scenarios"]["failsAfterGood"]
    assert script["reads"] == 2
    assert all(step["same"] for step in script["seen"])
