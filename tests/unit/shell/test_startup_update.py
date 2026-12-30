"""The page-foot startup update toast and the auto-update Settings row, driven under Node.

`_startup_update_probe.mjs` loads the real `startup-update.js` and
`auto-update.js` against stubbed browser globals and scripted server answers.
The contract pinned here: only `behind` offers "Pull and restart" and only a
`pulled` answer a bare "Restart"; up to date, still checking, not started and
unreadable show nothing; a state that blocked an automatic update is said only
with the setting on, an unknown one never as in sync; one tap pulls then runs
the target the server named and reloads only on a confirmed restart; a refused
pull restarts nothing; a warning asks twice; a dismissal holds until the next
process; the row shows what the server kept. Node is part of the gate's
toolchain, so its absence fails here.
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
VENDORED = REPO_ROOT / "app" / "webapp" / "static" / "_vendored"
STARTUP = VENDORED / "shell" / "page-foot" / "startup-update.js"
AUTO_UPDATE = VENDORED / "shell" / "auto-update" / "auto-update.js"
PROBE = Path(__file__).resolve().parent / "_startup_update_probe.mjs"


@pytest.fixture(scope="module")
def probe() -> dict[str, Any]:
    node = shutil.which("node")
    assert node, "node is required to run the startup-update test"
    done = subprocess.run(
        [node, str(PROBE), str(STARTUP), str(AUTO_UPDATE)],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
        creationflags=NO_WINDOW, check=False,
    )
    assert done.returncode == 0, done.stderr
    result: dict[str, Any] = json.loads(done.stdout)
    return result


def test_wait_is_a_three_second_retry_for_at_most_a_minute(probe: dict[str, Any]) -> None:
    assert probe["constants"] == {"retry": 3000, "wait": 60_000}


def test_only_behind_offers_a_pull_and_only_pulled_a_restart(probe: dict[str, Any]) -> None:
    p = probe["prompts"]
    assert p["behind"] == {"text": "Update available", "tone": "", "action": "pull-restart"}
    assert p["pulled"] == {"text": "Update downloaded", "tone": "", "action": "restart"}
    assert p["pulledKept"] == {
        "text": "Update downloaded. Kept docs/map.md (no longer tracked).", "tone": "", "action": "restart",
    }
    assert p["keptAside"]["text"] == (
        "Not updated automatically. Pulled, but could not put back docs/map.md; a copy is kept in T."
    )
    for name in ("refused", "failed", "keptAside", "dirtyOn", "unknownOn", "strangeOn"):
        assert p[name]["action"] is None, name
        assert p[name]["text"].startswith("Not updated automatically."), name


def test_nothing_to_say_shows_nothing(probe: dict[str, Any]) -> None:
    p = probe["prompts"]
    assert p["upToDate"] is p["checking"] is p["notStarted"] is p["none"] is None
    # With the setting off, a blocked state is the sheet's to say on a tap.
    assert p["dirtyOff"] is p["unknownOff"] is None


def test_unknown_is_never_in_sync(probe: dict[str, Any]) -> None:
    p = probe["prompts"]
    assert p["unknownOn"]["tone"] == p["strangeOn"]["tone"] == "error"
    assert "Could not check" in p["unknownOn"]["text"]
    assert "in sync" not in p["strangeOn"]["text"]


def test_up_to_date_or_unreadable_builds_no_toast(probe: dict[str, Any]) -> None:
    r = probe["runs"]
    assert r["upToDate"]["toast"] is None
    assert r["unreadable"]["toast"] is None


def test_a_running_check_is_awaited_then_shown(probe: dict[str, Any]) -> None:
    shown = probe["runs"]["checkingThenBehind"]
    assert shown["toast"] == {
        "id": "startupUpdatePrompt", "className": "toast build-prompt", "role": "status",
        "surface": "app.startup-update", "tracks": ["build.startup-update", "build.startup-dismiss"],
        "hidden": False,
    }
    assert (shown["texts"], shown["labels"]) == (["Update available"], ["Pull and restart"])


def test_a_check_that_never_settles_stops_asking(probe: dict[str, Any]) -> None:
    forever = probe["runs"]["checkingForever"]
    assert forever["toast"] is None
    assert (forever["reads"], forever["waitedMs"]) == (21, 60_000)


def test_one_tap_pulls_then_restarts_the_named_target(probe: dict[str, Any]) -> None:
    run = probe["runs"]["pullAndRestart"]
    assert run["posts"] == [["/api/restart/pull", {}], ["/api/restart", {"target": "app"}]]
    assert run["texts"][-1].startswith("Restarted · Build: bbb2222")
    assert run["reloads"] == 1


def test_a_refused_pull_restarts_nothing(probe: dict[str, Any]) -> None:
    run = probe["runs"]["pullRefused"]
    assert run["posts"] == [["/api/restart/pull", {}]]
    assert run["texts"][-1] == "Pull refused: the checkout is dirty."
    assert run["labels"][-1] is None
    assert run["reloads"] == 0
    assert run["toast"]["className"] == "toast build-prompt error"


def test_a_pulled_update_restarts_without_pulling_again(probe: dict[str, Any]) -> None:
    run = probe["runs"]["pulledRestart"]
    assert run["labels"][0] == "Restart"
    assert run["posts"] == [["/api/restart", {"target": "app"}]]
    assert run["reloads"] == 1


def test_a_target_warning_asks_twice(probe: dict[str, Any]) -> None:
    run = probe["runs"]["warned"]
    assert (run["texts"][-1], run["labels"][-1]) == ("Ends 2 live sessions.", "Restart anyway")
    assert run["posts"] == []


def test_a_target_the_app_does_not_declare_is_never_run(probe: dict[str, Any]) -> None:
    run = probe["runs"]["otherTarget"]
    assert run["posts"] == []
    assert "no restart" in run["texts"][-1]


def test_a_blocked_auto_update_says_why_with_no_button(probe: dict[str, Any]) -> None:
    run = probe["runs"]["dirtyOn"]
    assert run["labels"] == [None, None]
    assert run["posts"] == []
    assert "uncommitted changes" in run["texts"][0]


def test_a_dismissal_holds_until_the_next_process(probe: dict[str, Any]) -> None:
    r = probe["runs"]
    assert r["dismissed"]["toast"]["hidden"] is True
    assert r["afterDismiss"]["toast"] is None
    assert r["nextProcess"]["toast"]["hidden"] is False


def test_the_row_shows_what_the_server_kept(probe: dict[str, Any]) -> None:
    saved = probe["rows"]["saved"]
    assert (saved["shown"], saved["hidden"], saved["track"]) == (True, False, "settings.auto-update")
    assert saved["states"] == ["false", "true", "true", "true", "false"]
    assert saved["hints"][2] == "Not saved: sign in first."
    assert saved["hints"][3] == "Not saved: the app refused it."
    assert saved["hints"][4] == saved["hints"][0]
    assert [payload for _, payload in saved["posted"]] == [
        {"enabled": True}, {"enabled": False}, {"enabled": False}, {"enabled": False},
    ]


def test_the_row_stays_hidden_without_the_route(probe: dict[str, Any]) -> None:
    assert probe["rows"]["noRoute"] == {
        "shown": False, "hidden": True, "states": [None],
        "hints": ["Pulls a new version when the app starts."], "posted": [], "track": "settings.auto-update",
    }


def test_the_toast_lists_the_packages_before_the_tap(probe: dict[str, Any]) -> None:
    p = probe["prompts"]
    assert p["behindPackages"]["text"] == "Update available, installs 1 package"
    assert p["pulledPackages"]["text"] == "Update downloaded, installs 3 packages"
    assert p["keptPackages"]["text"] == "Update downloaded. Kept docs/map.md (no longer tracked). Installs 2 packages."
    assert p["untoldPackages"]["text"] == (
        "Update available. Could not tell which packages this update installs: offline."
    )


def test_the_toast_only_counts_the_packages_while_they_install(probe: dict[str, Any]) -> None:
    said = probe["runs"]["installing"]["said"]
    assert "Installing 2 packages…" in said
    assert not any("a 1.0" in line for line in said)


def test_the_toast_says_a_failed_install_and_does_not_reload(probe: dict[str, Any]) -> None:
    run = probe["runs"]["installFailed"]
    assert run["texts"][-1].endswith("Package install failed: boom; the app started on the old packages.")
    assert (run["labels"][-1], run["reloads"]) == ("Try again", 0)
