"""Behavioral e2e harness for the tray lifecycle (project-scaffolding#152).

Drives the REAL, canonical `tray_lifecycle.ps1` through a real `tray.bat`,
materialized from the real `tray.bat.template`, against a dummy stdlib
HTTP(S) app (`_dummy_tray_app.py`) -- cold start, idempotent relaunch,
`--restart` after a new commit (asserting the NEW git_sha is actually
served, not a stale adopt), the non-interactive nested-shell invocation
path that historically failed silently (#54/#144), an HTTPS loopback
variant with a self-signed cert (#147/#148), and a restart run from the other
spelling of a junctioned repo path than the one the old tray started from.

project-scaffolding#153 moved `tray_lifecycle.ps1` out of this repo to ONE
shared, machine-local copy owned by fleet-config -- see
`tests/e2e/_tray_harness.py`'s `resolve_tray_lifecycle_path()` for where this
harness finds it (both pre- and post-activation of that move).

This complements -- does not replace -- `tests/unit/tray/test_tray_lifecycle.py`,
which stays the fast, string/grep-level regression suite for the same four
July bugs. These tests are marked `slow` because they spawn and kill real
Windows processes; see `_tray_harness.py` for the shared plumbing.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests._port_probe import listening_pids
from tests.e2e import _tray_harness as harness
from tests.e2e._cases import cases

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="tray lifecycle is Windows-only"),
    pytest.mark.slow,
]


@pytest.fixture(autouse=True)
def _bound_default_timeouts() -> None:
    """Shadow tests/e2e/conftest.py's same-named autouse fixture.

    That fixture takes the Playwright `page` fixture, which would force a
    real browser launch (and a `[chromium]` parametrization) onto every test
    in this module even though none of them touch a browser -- this suite
    drives real OS processes, not a page.
    """
    return None


@contextmanager
def _env(root: Path, *, https: bool = False) -> Iterator[harness.TrayEnv]:
    """A fresh tray environment under *root*, torn down (processes included) on exit."""
    e = harness.build_env(root, https=https)
    try:
        yield e
    finally:
        harness.cleanup_env(e)


def _check_cold_start_serves_declared_sha(env: harness.TrayEnv) -> None:
    """A plain `tray.bat` launch boots the dummy app and serves repo HEAD."""
    result = harness.run_tray_bat(env.tray_bat, [])
    assert result.returncode == 0, result.stdout + result.stderr

    pids = harness.wait_for_tray_pids(env.venv_dir, env.tray_match)
    assert pids, "no tray process detected after a plain launch"

    version = harness.poll_version(env.port, https=False)
    assert version["git_sha"] == harness.head_sha(env.script_dir)


def _check_idempotent_second_launch_does_not_duplicate_process(env: harness.TrayEnv) -> None:
    """Re-running `tray.bat` (no `--restart`) while one is up must no-op, not
    spawn a second process -- the "idempotent start" claim in
    docs/processes/windows-tray.md and tray.bat.template's own header comment."""
    first = harness.run_tray_bat(env.tray_bat, [])
    assert first.returncode == 0, first.stdout + first.stderr
    pids_before = harness.wait_for_tray_pids(env.venv_dir, env.tray_match)
    assert pids_before, "no tray process detected after the first launch"

    second = harness.run_tray_bat(env.tray_bat, [])
    assert second.returncode == 0, second.stdout + second.stderr

    pids_after = harness.wait_for_tray_pids(env.venv_dir, env.tray_match)
    assert pids_after == pids_before, (
        f"a second plain launch must adopt the running tray, not duplicate it: "
        f"before={pids_before} after={pids_after}"
    )


def _check_restart_serves_new_sha_after_bump(env: harness.TrayEnv) -> None:
    """`--restart` after a new commit must serve the NEW git_sha -- not exit 0
    while still serving the process it never actually replaced (#144)."""
    first = harness.run_tray_bat(env.tray_bat, [])
    assert first.returncode == 0, first.stdout + first.stderr
    harness.wait_for_tray_pids(env.venv_dir, env.tray_match)
    old_sha = harness.poll_version(env.port, https=False)["git_sha"]
    assert old_sha == harness.head_sha(env.script_dir)

    new_sha = harness.git_commit_allow_empty(env.script_dir, "bump build")
    assert new_sha != old_sha

    restarted = harness.run_tray_bat(env.tray_bat, ["--restart"])
    assert restarted.returncode == 0, restarted.stdout + restarted.stderr

    served = harness.poll_version(env.port, https=False, timeout=30)["git_sha"]
    assert served == new_sha, (
        f"--restart reported success but served {served!r}, expected the new "
        f"HEAD {new_sha!r} -- this is the exact silent stale-serve #144 covers"
    )


def _check_restart_via_noninteractive_nested_shell_serves_new_build(env: harness.TrayEnv) -> None:
    """The full cold-start -> bump -> `--restart` cycle, launched the way that
    historically failed silently: a non-interactive nested shell with no
    console/tty attached (project-scaffolding#54, #144)."""
    first = harness.run_tray_bat(env.tray_bat, [], nested=True)
    assert first.returncode == 0, first.stdout + first.stderr
    harness.wait_for_tray_pids(env.venv_dir, env.tray_match)
    old_sha = harness.poll_version(env.port, https=False)["git_sha"]

    new_sha = harness.git_commit_allow_empty(env.script_dir, "bump build (nested)")

    restarted = harness.run_tray_bat(env.tray_bat, ["--restart"], nested=True)
    assert restarted.returncode == 0, restarted.stdout + restarted.stderr

    served = harness.poll_version(env.port, https=False, timeout=30)["git_sha"]
    assert served == new_sha != old_sha, (
        f"--restart from a non-interactive nested shell reported success but "
        f"served {served!r}; the old cmd `for /f` shape silently degraded to a "
        f"plain start under exactly this invocation (#54/#144)"
    )


def _check_https_loopback_self_signed_cert_restart_verifies(env_https: harness.TrayEnv) -> None:
    """The verify leg must reach an HTTPS PWA over loopback despite a
    self-signed cert that names 127.0.0.1, not a public host (#147/#148)."""
    first = harness.run_tray_bat(env_https.tray_bat, [])
    assert first.returncode == 0, first.stdout + first.stderr
    harness.wait_for_tray_pids(env_https.venv_dir, env_https.tray_match)

    old_sha = harness.poll_version(env_https.port, https=True)["git_sha"]
    assert old_sha == harness.head_sha(env_https.script_dir)

    new_sha = harness.git_commit_allow_empty(env_https.script_dir, "bump https build")

    restarted = harness.run_tray_bat(env_https.tray_bat, ["--restart"])
    # Load-bearing: Wait-RestartedAndServingHead inside the real ps1 must itself
    # succeed against the self-signed loopback cert (via LoopbackCertBypass)
    # for --restart to exit 0 at all -- a broken bypass fails right here.
    assert restarted.returncode == 0, restarted.stdout + restarted.stderr

    served = harness.poll_version(env_https.port, https=True, timeout=30)["git_sha"]
    assert served == new_sha


def _check_allsigned_start_and_restart_serve_head(env: harness.TrayEnv) -> None:
    """Under a process-scope AllSigned policy, where `-File` refuses the unsigned
    helper, a plain start and `--restart` both enter it and serve HEAD, and the
    launcher is not mistaken for the tray it starts (project-scaffolding#1003)."""
    first = harness.run_tray_bat(env.tray_bat, [], policy="AllSigned")
    assert first.returncode == 0, first.stdout + first.stderr
    assert "PowerShell launch: ScriptBlock" in first.stdout + first.stderr
    assert "already running" not in first.stdout, first.stdout
    assert harness.wait_for_tray_pids(env.venv_dir, env.tray_match)
    old_sha = harness.poll_version(env.port, https=True)["git_sha"]
    assert old_sha == harness.head_sha(env.script_dir)

    new_sha = harness.git_commit_allow_empty(env.script_dir, "bump build (allsigned)")
    restarted = harness.run_tray_bat(env.tray_bat, ["--restart"], policy="AllSigned")
    assert restarted.returncode == 0, restarted.stdout + restarted.stderr
    assert "from a new process" in restarted.stdout, restarted.stdout + restarted.stderr

    served = harness.poll_version(env.port, https=True, timeout=30)["git_sha"]
    assert served == new_sha != old_sha


def _check_restart_without_shared_helper_uses_the_vendored_copy(env: harness.TrayEnv) -> None:
    """With no fleet-config install, start and `--restart` run the app's own
    vendored helper and the restarted tray serves the new build."""
    harness.remove_shared_helper(env.script_dir)

    first = harness.run_tray_bat(env.tray_bat, [])
    assert first.returncode == 0, first.stdout + first.stderr
    assert "standalone" not in first.stdout, first.stdout
    old_pids = harness.wait_for_tray_pids(env.venv_dir, env.tray_match)
    assert old_pids, "no tray process detected after a start through the vendored helper"
    old_sha = harness.poll_version(env.port, https=False)["git_sha"]

    new_sha = harness.git_commit_allow_empty(env.script_dir, "bump build (vendored helper)")
    restarted = harness.run_tray_bat(env.tray_bat, ["--restart"])
    assert restarted.returncode == 0, restarted.stdout + restarted.stderr
    assert "from a new process" in restarted.stdout, restarted.stdout + restarted.stderr

    served = harness.poll_version(env.port, https=False, timeout=30)["git_sha"]
    assert served == new_sha != old_sha
    assert set(harness.wait_for_tray_pids(env.venv_dir, env.tray_match)).isdisjoint(old_pids)


def _check_plain_start_without_any_helper_serves_and_does_not_duplicate(
    env: harness.TrayEnv,
) -> None:
    """With neither the shared nor the vendored helper, a plain `tray.bat`
    still starts the tray (exit 0, one NOTE line) and a second run adds no
    process."""
    harness.remove_shared_helper(env.script_dir)
    harness.remove_vendored_helper(env.script_dir)

    first = harness.run_tray_bat(env.tray_bat, [])
    assert first.returncode == 0, first.stdout + first.stderr
    assert "standalone" in first.stdout, first.stdout

    version = harness.poll_version(env.port, https=False)
    assert version["git_sha"] == harness.head_sha(env.script_dir)
    pids_before = harness.wait_for_tray_pids(env.venv_dir, env.tray_match)
    assert pids_before, "no tray process detected after a standalone start"

    second = harness.run_tray_bat(env.tray_bat, [])
    assert second.returncode == 0, second.stdout + second.stderr
    # A duplicate dummy would fail to bind the port and exit; give it time to
    # appear and die so the set is read after it settles.
    time.sleep(3)
    pids_after = harness.wait_for_tray_pids(env.venv_dir, env.tray_match)
    assert pids_after == pids_before, (
        f"a second standalone start must not leave a duplicate tray: "
        f"before={pids_before} after={pids_after}"
    )


def _check_restart_without_any_helper_is_still_a_hard_error(env: harness.TrayEnv) -> None:
    """`--restart` must not degrade to a plain start when both helpers are
    missing: it exits non-zero, names the vendored path, and starts nothing."""
    harness.remove_shared_helper(env.script_dir)
    harness.remove_vendored_helper(env.script_dir)

    result = harness.run_tray_bat(env.tray_bat, ["--restart"])
    assert result.returncode != 0, result.stdout + result.stderr
    assert r"scripts\tray_lifecycle.ps1" in result.stdout, result.stdout
    assert not listening_pids(env.port), "--restart must not start a tray"


def _check_restart_reclaims_a_tray_started_from_the_other_spelling(
    root: Path, *, start_on: int,
) -> None:
    """`--restart` from one spelling of the repo path replaces a tray started from the other.

    A fleet root reached on two drive letters (a junction) is one checkout
    with two spellings, and a live process keeps the one it started from. Two
    drive letters mapped over *root* reproduce that. The old tray must be gone
    and one new tray serve the new build -- not two trays with the stale one
    still serving.
    """
    with harness.two_drive_spellings(root) as drives:
        name = f"spelling-{harness.find_free_port()}"
        started_under, restarted_under = drives[start_on], drives[1 - start_on]
        with _env(started_under / name) as env:
            first = harness.run_tray_bat(env.tray_bat, [])
            assert first.returncode == 0, first.stdout + first.stderr
            old_pids = harness.wait_for_tray_pids(env.venv_dir, env.tray_match)
            assert old_pids, "no tray process detected after a plain launch"
            old_sha = harness.poll_version(env.port, https=False)["git_sha"]

            new_sha = harness.git_commit_allow_empty(env.script_dir, "bump build (other spelling)")
            restarted = harness.run_tray_bat(restarted_under / name / "tray.bat", ["--restart"])
            assert restarted.returncode == 0, restarted.stdout + restarted.stderr

            served = harness.poll_version(env.port, https=False, timeout=30)["git_sha"]
            assert served == new_sha != old_sha, (
                f"--restart from {restarted_under} left the tray started from "
                f"{started_under} serving {served!r}, expected {new_sha!r}"
            )
            new_pids = harness.wait_for_tray_pids(env.venv_dir, env.tray_match)
            assert new_pids
            assert set(new_pids).isdisjoint(old_pids), (
                f"the old tray must be reclaimed, not kept beside a new one: "
                f"before={old_pids} after={new_pids}"
            )
            assert len(listening_pids(env.port)) == 1, "the owned port must have a single owner"


def test_tray_lifecycle(tmp_path_factory: pytest.TempPathFactory) -> None:
    """The tray launcher's start, restart and duplicate-launch contract, each case in a fresh tray environment."""
    with cases() as c:
        with c.case("cold_start_serves_declared_sha"), _env(tmp_path_factory.mktemp("tray")) as env:
            _check_cold_start_serves_declared_sha(env=env)
        with c.case("idempotent_second_launch_does_not_duplicate_process"), _env(tmp_path_factory.mktemp("tray")) as env:
            _check_idempotent_second_launch_does_not_duplicate_process(env=env)
        with c.case("restart_serves_new_sha_after_bump"), _env(tmp_path_factory.mktemp("tray")) as env:
            _check_restart_serves_new_sha_after_bump(env=env)
        with c.case("restart_via_noninteractive_nested_shell_serves_new_build"), _env(tmp_path_factory.mktemp("tray")) as env:
            _check_restart_via_noninteractive_nested_shell_serves_new_build(env=env)
        with c.case("https_loopback_self_signed_cert_restart_verifies"), _env(tmp_path_factory.mktemp("tray"), https=True) as env_https:
            _check_https_loopback_self_signed_cert_restart_verifies(env_https=env_https)
        with c.case("allsigned_start_and_restart_serve_head"), _env(tmp_path_factory.mktemp("tray"), https=True) as env_https:
            _check_allsigned_start_and_restart_serve_head(env=env_https)
        with c.case("restart_without_shared_helper_uses_the_vendored_copy"), _env(tmp_path_factory.mktemp("tray")) as env:
            _check_restart_without_shared_helper_uses_the_vendored_copy(env=env)
        with c.case("plain_start_without_any_helper_serves_and_does_not_duplicate"), _env(tmp_path_factory.mktemp("tray")) as env:
            _check_plain_start_without_any_helper_serves_and_does_not_duplicate(env=env)
        with c.case("restart_without_any_helper_is_still_a_hard_error"), _env(tmp_path_factory.mktemp("tray")) as env:
            _check_restart_without_any_helper_is_still_a_hard_error(env=env)
        for start_on, label in ((0, "first_to_second"), (1, "second_to_first")):
            with c.case(f"restart_reclaims_tray_started_from_other_drive_spelling_{label}"):
                _check_restart_reclaims_a_tray_started_from_the_other_spelling(
                    tmp_path_factory.mktemp("spelled"), start_on=start_on,
                )
