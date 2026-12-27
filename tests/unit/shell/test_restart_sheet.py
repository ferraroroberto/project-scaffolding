"""The vendored page-foot restart sheet, driven under Node.

`_restart_sheet_probe.mjs` loads the real `restart-sheet.js` against stubbed
browser globals and scripted server answers. The contract pinned here: no
targets or no route leaves the readout untouched; a restart reloads only once
a new process answers and the server recorded `ok`; a failed, vanished,
refused or timed-out restart is said as such and never reloads; a target with
a warning asks twice; the update check runs only on a tap, offers a pull only
when behind and never shows unknown as in sync; every control and the sheet
carry constant tracking ids.
Node is part of the gate's toolchain, so its absence fails here.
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
MODULE = REPO_ROOT / "app" / "webapp" / "static" / "_vendored" / "shell" / "page-foot" / "restart-sheet.js"
PROBE = Path(__file__).resolve().parent / "_restart_sheet_probe.mjs"


@pytest.fixture(scope="module")
def probe() -> dict[str, Any]:
    node = shutil.which("node")
    assert node, "node is required to run the restart-sheet test"
    done = subprocess.run(
        [node, str(PROBE), str(MODULE)],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
        creationflags=NO_WINDOW, check=False,
    )
    assert done.returncode == 0, done.stderr
    result: dict[str, Any] = json.loads(done.stdout)
    return result


def test_cadence_is_a_short_poll_inside_a_ninety_second_window(probe: dict[str, Any]) -> None:
    assert probe["constants"] == {"timeout": 90_000, "poll": 1500}


def test_restarted_needs_a_new_process_and_an_ok_record(probe: dict[str, Any]) -> None:
    o = probe["outcomes"]
    assert o["restarted"] == "restarted"
    assert o["waiting"] == o["back_record_running"] == o["no_before_ok"] == "pending"
    assert o["other_run_failed"] == "pending"


def test_unknown_is_never_success(probe: dict[str, Any]) -> None:
    o = probe["outcomes"]
    assert o["failed"] == o["runner_gone"] == "failed"
    assert o["never_back"] == o["same_process_at_timeout"] == "timed-out"
    assert o["back_unrecorded_at_timeout"] == o["ok_but_same_process_at_timeout"] == "unconfirmed"


@pytest.mark.parametrize("case", ["no_targets", "no_route"])
def test_no_restart_offered_leaves_the_readout_plain(probe: dict[str, Any], case: str) -> None:
    assert probe[case] == {"offered": False, "readoutAttrs": {}, "sheets": 0}


def test_readout_becomes_a_tracked_button_opening_a_tracked_sheet(probe: dict[str, Any]) -> None:
    run = probe["restarted"]
    assert run["open"] is True
    assert run["readoutAttrs"]["role"] == "button"
    assert run["readoutAttrs"]["data-track"] == "build.restart-open"
    assert run["readoutClasses"] == ["page-foot-restart"]
    assert run["trackView"] == "build.restart"
    assert run["surface"] == "app.restart-sheet"
    assert run["tracks"] == ["build.restart-close", "build.restart-check", "build.restart-pull", "build.restart-confirm"]
    assert probe["picker"]["tracks"] == [
        "build.restart-close", "build.restart-target", "build.restart-check", "build.restart-pull",
        "build.restart-confirm",
    ]


def test_a_restart_reloads_on_the_new_build(probe: dict[str, Any]) -> None:
    run = probe["restarted"]
    assert run["posted"] == {"target": "app"}
    assert run["note"] == "Restarted · Build: aaa1111 · 2026-11-21 10:01"
    assert run["reloads"] == 1


def test_a_failed_restart_shows_its_exit_and_log_and_does_not_reload(probe: dict[str, Any]) -> None:
    run = probe["failed"]
    assert (run["note"], run["tone"], run["log"], run["reloads"]) == (
        "Restart failed (exit 1).", "error", "ERROR: reclaim failed", 0)


def test_a_restart_that_never_comes_back_times_out_loudly(probe: dict[str, Any]) -> None:
    run = probe["timed_out"]
    assert run["note"].startswith("The app did not come back in 90 s.")
    assert (run["tone"], run["reloads"], run["elapsed"]) == ("error", 0, 90_000)


@pytest.mark.parametrize(("case", "note"), [
    ("refused", "Not allowed from here: sign in to this app first."),
    ("busy", "A restart is already running."),
])
def test_refusals_are_named(probe: dict[str, Any], case: str, note: str) -> None:
    assert (probe[case]["note"], probe[case]["reloads"]) == (note, 0)


def test_a_warned_target_asks_twice(probe: dict[str, Any]) -> None:
    run = probe["warned_once"]
    assert run["posted"] is None
    assert run["labels"] == ["Restart worker", "Restart anyway"]
    assert (run["note"], run["tone"]) == ("Stops the running jobs.", "warning")


def test_the_warning_is_the_one_true_when_the_sheet_opens(probe: dict[str, Any]) -> None:
    run = probe["warning_follows_live_state"]
    # Read 1 (page load) said 3 sessions; read 2 (the open) said 6.
    assert (run["note"], run["tone"]) == ("This ends 6 live sessions.", "warning")
    assert run["labels"] == ["Restart hub", "Restart anyway"]
    assert run["posted"] is None


def test_confirm_is_held_while_the_open_reads_the_targets(probe: dict[str, Any]) -> None:
    assert probe["warning_follows_live_state"]["lockedWhileReading"] is True


def test_a_failed_reread_keeps_the_warning_the_page_loaded_with(probe: dict[str, Any]) -> None:
    run = probe["warning_kept_when_the_reread_fails"]
    assert (run["note"], run["tone"]) == ("This ends 3 live sessions.", "warning")


@pytest.mark.parametrize("case", ["update_hidden_without_server_support", "update_hidden_when_off"])
def test_no_update_offered_unless_the_server_says_so(probe: dict[str, Any], case: str) -> None:
    assert probe[case]["hidden"] is True
    assert probe[case]["postsAtOpen"] == 0


def test_nothing_is_checked_until_the_tap(probe: dict[str, Any]) -> None:
    run = probe["update_in_sync"]
    assert (run["hidden"], run["checkLabel"], run["postsAtOpen"]) == (False, "Check for update", 0)
    assert run["opened"] == "Check whether the remote has a newer version."


def test_in_sync_says_so_and_offers_no_pull(probe: dict[str, Any]) -> None:
    run = probe["update_in_sync"]
    assert (run["checked"], run["pullOffered"], run["commits"]) == ("No new version, in sync.", False, [])


def test_behind_lists_the_commits_pulls_and_restarts_on_the_pulled_sha(probe: dict[str, Any]) -> None:
    run = probe["update_behind_pull_restart"]
    assert (run["checked"], run["commits"], run["pullLabel"]) == ("2 new commits on main.", ["fix b", "add a"], "Pull 2 commits")
    assert run["pulled"] == "Pulled 2 commits · now at bbb2222. Restart to run it."
    assert run["pullOfferedAfter"] is False
    assert run["restartNote"] == "Restarted · Build: bbb2222 · 2026-11-21 10:02"
    assert run["posts"] == ["/api/restart/check", "/api/restart/pull", "/api/restart"]


IDLE_NOTE = "The app stops for a few seconds and comes back on its current code."
PULLED_NOTE = "The app stops for a few seconds and comes back on the pulled version, bbb2222."


def test_after_a_pull_the_restart_note_names_the_pulled_version(probe: dict[str, Any]) -> None:
    run = probe["update_behind_pull_restart"]
    assert (run["idleNote"], run["noteAfterPull"]) == (IDLE_NOTE, PULLED_NOTE)
    # Still said when the sheet is opened again before the restart.
    assert probe["moved_after_pull_unchecked"][-1]["openedNote"] == PULLED_NOTE


@pytest.mark.parametrize("case", ["update_pull_refused", "update_pull_kept_aside"])
def test_without_a_landed_pull_the_restart_note_is_unchanged(probe: dict[str, Any], case: str) -> None:
    assert probe[case]["idleNote"] == probe[case]["noteAfterPull"] == IDLE_NOTE


def test_a_check_after_a_pull_drops_the_pulled_version_from_the_note(probe: dict[str, Any]) -> None:
    assert probe["moved_then_checked"][-1]["openedNote"] == IDLE_NOTE


def test_a_restart_that_comes_back_on_another_sha_says_so(probe: dict[str, Any]) -> None:
    run = probe["update_restart_on_the_wrong_sha"]
    assert (run["restartNote"], run["restartTone"]) == (
        "Restarted, but the app serves aaa1111, not the pulled bbb2222.", "warning")


@pytest.mark.parametrize(("case", "served"), [
    ("moved_then_checked", "ccc3333"),
    ("moved_after_pull_unchecked", "ccc3333"),
    ("no_head_moved_then_checked", "ccc3333"),
    ("no_head_after_a_matched_restart", "ccc3333"),
])
def test_an_earlier_pull_never_flags_a_newer_build(probe: dict[str, Any], case: str, served: str) -> None:
    last = probe[case][-1]
    assert last["note"].startswith(f"Restarted · Build: {served} ")
    assert last["tone"] is None


@pytest.mark.parametrize("case", ["moved_then_checked", "no_head_moved_then_checked"])
def test_a_check_drops_the_pulled_hint(probe: dict[str, Any], case: str) -> None:
    assert probe[case][-1]["opened"] == "Check whether the remote has a newer version."


@pytest.mark.parametrize(("case", "note"), [
    ("older_than_checkout", "Restarted, but the app serves bbb2222, not the checkout's ccc3333."),
    ("no_head_unknown_check_keeps_the_pull", "Restarted, but the app serves aaa1111, not the pulled bbb2222."),
])
def test_a_build_older_than_the_checkout_still_warns(probe: dict[str, Any], case: str, note: str) -> None:
    last = probe[case][-1]
    assert (last["note"], last["tone"]) == (note, "warning")


def test_an_unreadable_checkout_commit_is_not_confirmed(probe: dict[str, Any]) -> None:
    last = probe["head_unreadable"][-1]
    assert last["note"].startswith("Restarted, but the build is not confirmed: the checkout's commit could not be read.")
    assert last["tone"] == "warning"


def test_a_refused_pull_says_why(probe: dict[str, Any]) -> None:
    run = probe["update_pull_refused"]
    assert run["pulled"] == (
        "Pull refused: a restart is running. To fix: wait for the restart to finish, then Pull again."
    )
    assert run["pullTone"] == "error"


def test_a_pull_names_the_live_files_it_kept(probe: dict[str, Any]) -> None:
    run = probe["update_pull_kept"]
    assert run["pulled"] == "Pulled 1 commit · now at bbb2222. Kept docs/map.md (no longer tracked). Restart to run it."
    assert run["pullTone"] is None


def test_a_file_not_put_back_is_an_error_never_pulled(probe: dict[str, Any]) -> None:
    run = probe["update_pull_kept_aside"]
    assert run["pulled"] == "Pulled, but could not put back docs/map.md; a copy is kept in T."
    assert run["pullTone"] == "error"


@pytest.mark.parametrize(("state", "text"), [
    ("ahead", "This checkout has 3 commits the remote does not. No pull offered."),
    ("diverged", "This checkout and the remote have both moved (2 behind, 1 ahead). No pull offered."),
    ("dirty", "The checkout has uncommitted changes. No pull offered. 1 commit waiting on main."),
    ("wrong_branch", "The checkout is on feature, not main. No pull offered."),
])
def test_each_no_pull_state_has_its_own_wording(probe: dict[str, Any], state: str, text: str) -> None:
    assert probe["update_states"][state] == {"text": text, "tone": "warning", "offerPull": False}


@pytest.mark.parametrize("state", ["unknown", "garbled", "missing"])
def test_unknown_is_never_in_sync(probe: dict[str, Any], state: str) -> None:
    shown = probe["update_states"][state]
    assert shown["text"].startswith("Could not check for an update")
    assert (shown["tone"], shown["offerPull"]) == ("error", False)
    assert "in sync" not in shown["text"]


def test_an_unreachable_check_is_an_error(probe: dict[str, Any]) -> None:
    run = probe["update_check_unreachable"]
    assert (run["checked"], run["checkTone"], run["pullOffered"]) == ("Could not check for an update (HTTP 500).", "error", False)


def test_short_shas_match_across_abbreviation_lengths(probe: dict[str, Any]) -> None:
    assert probe["sha_matches"] == [True, True, False, False]


def test_the_readouts_hit_area_grows_upward_only_with_webkit_slack() -> None:
    css = (MODULE.parent / "restart-sheet.css").read_text(encoding="utf-8")
    # Top inset only (bottom 0) so a flush footer gains no scroll; 1px covers line-box snapping.
    assert "inset: calc(1.1em - var(--hit-min, 44px) - 1px) 0 0;" in css


INSTALLING = "Installing 2 packages: fleet-helpers 1.0.1, hypercorn >=0.18…"


def test_a_restart_says_what_it_installs_and_waits_for_it(probe: dict[str, Any]) -> None:
    run = probe["installed"]
    assert INSTALLING in run["said"]
    assert run["said"].index("Restarting…", run["said"].index(INSTALLING)) > 0
    assert run["note"] == "Restarted · Build: aaa1111 · 2026-11-21 10:01. Installed 2 packages."
    # pip ran past the 90 s restart window, and the outcome stays up before the reload covers it.
    assert run["elapsed"] > 90_000
    assert run["reloads"] == 1
    assert run["reloadedAt"] % 1500 == 4000 % 1500


def test_a_failed_install_is_said_as_failed_and_not_reloaded_over(probe: dict[str, Any]) -> None:
    run = probe["install_failed"]
    assert run["note"] == (
        "Restarted · Build: aaa1111 · 2026-11-21 10:01. Package install failed: "
        "No matching distribution found for x; the app started on the old packages."
    )
    assert (run["tone"], run["reloads"]) == ("warning", 0)


def test_a_refused_restart_says_the_app_kept_its_build_and_why(probe: dict[str, Any]) -> None:
    run = probe["install_refused"]
    assert run["note"] == (
        "Not restarted: the app still runs its old build, aaa1111. The failed step above says why.")
    assert run["steps"] == ["Installing a 1 failed: boom. To fix: try again."]
    assert (run["tone"], run["reloads"], run["log"]) == ("error", 0, "pip said no")


@pytest.mark.parametrize(("case", "steps"), [
    ("steps_done", ["Installed a 1.", "Done, now on aaa1111."]),
    ("runner_vanished_installing", ["Installing a 1: result unknown."]),
    ("steps_silent", ["Installing a 1: result unknown."]),
    ("timed_out", ["Restarting: result unknown."]),
    ("failed", ["Restarting: Restart failed (exit 1). To fix: run tray.bat --restart on the PC."]),
])
def test_the_steps_never_claim_more_than_was_confirmed(probe: dict[str, Any], case: str, steps: list[str]) -> None:
    assert probe[case]["steps"] == steps


def test_a_failed_restart_never_claims_the_app_started(probe: dict[str, Any]) -> None:
    run = probe["install_failed_restart_failed"]
    assert (run["note"], run["tone"]) == ("Restart failed (exit 1). Package install failed: boom.", "error")


def test_nothing_to_install_says_nothing_and_reloads_at_once(probe: dict[str, Any]) -> None:
    run = probe["nothing_to_install"]
    assert run["note"] == "Restarted · Build: aaa1111 · 2026-11-21 10:01"
    assert (run["reloads"], run["elapsed"]) == (1, 1500)


def test_the_packages_are_listed_before_the_pull_and_counted_after_it(probe: dict[str, Any]) -> None:
    run = probe["update_with_packages"]
    assert run["checked"] == (
        "1 new commit on main. This update also installs 2 packages: fleet-helpers 1.0.1, hypercorn >=0.18."
    )
    # One was installed by the pull itself, the other by the restart.
    assert run["restartNote"].endswith(" Installed 2 packages.")


@pytest.mark.parametrize(("state", "text"), [
    ("behind_no_packages", "1 new commit on main."),
    ("behind_packages_unknown",
     "1 new commit on main. Could not tell which packages this update installs: git show failed."),
    ("behind_many_packages",
     "1 new commit on main. This update also installs 7 packages: a 1, b 1, c 1, d 1, e 1 and 2 more."),
])
def test_planned_packages_wording(probe: dict[str, Any], state: str, text: str) -> None:
    assert probe["update_states"][state] == {"text": text, "tone": "", "offerPull": True}
