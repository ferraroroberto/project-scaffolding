"""The listener scan (`src/ports_scan.py`) against a fake scanner on each platform.

The one property that matters: only a scan that read the whole answer returns a
list. The fakes are recorded command shapes, fed through the `runner` seam.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from collections.abc import Sequence

import pytest

from src.ports_scan import Listener, Reason, Runner, ScanUnknown, run_command, scan_listeners

WINDOWS = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1200
  TCP    127.0.0.1:8000         0.0.0.0:0              ABHOEREN        4321
  TCP    127.0.0.1:8000         127.0.0.1:50111        ESTABLISHED     4321
  TCP    [::]:445               [::]:0                 A L'ECOUTE      4
  UDP    0.0.0.0:5353           *:*                                    900
"""
MAC_TABLE = """Active Internet connections (including servers)
Proto Recv-Q Send-Q  Local Address          Foreign Address        (state)
tcp4       0      0  127.0.0.1.8000         *.*                    LISTEN
tcp46      0      0  *.22                   *.*                    LISTEN
tcp4       0      0  127.0.0.1.8000         127.0.0.1.50111        ESTABLISHED
"""
LINUX_TABLE = """State  Recv-Q Send-Q Local Address:Port  Peer Address:Port Process
LISTEN 0      2048       127.0.0.1:8000       0.0.0.0:*
LISTEN 0      128             [::]:22            [::]:*
"""
OWN_ONLY = "p4321\nf3\nn127.0.0.1:8000\n"
BOTH_OWNERS = OWN_ONLY + "p1\nf4\nn*:22\n"
# `nettop -L 1 -n -m tcp -J state` as recorded on macOS 27: a line per process, then its sockets.
MAC_NETTOP = """,state,
launchd.1,,
tcp6 *.22<->*.*,Listen,
tcp4 *:22<->*:*,Listen,
Python.4321,,
tcp4 127.0.0.1:8000<->*:*,Listen,
tcp6 ::1.8000<->*.*,Listen,
tcp4 127.0.0.1:8000<->127.0.0.1:50111,Established,
"""
# netstat under an ad-hoc signed ancestor on macOS 27: success, and nothing at all.
WITHHELD = (0, "", "")


def _fake(replies: dict[str, tuple[int, str, str] | BaseException], calls: list[str] | None = None) -> Runner:
    """A scanner answering each command name with (exit code, stdout, stderr), or raising."""

    def run(argv: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
        if calls is not None:
            calls.append(argv[0])
        reply = replies[argv[0]]
        if isinstance(reply, BaseException):
            raise reply
        return subprocess.CompletedProcess(list(argv), *reply)

    return run


def _unknown(platform: str, replies: dict[str, tuple[int, str, str] | BaseException],
             port: int | None = None) -> Reason:
    result = scan_listeners(port, runner=_fake(replies), platform=platform)
    assert isinstance(result, ScanUnknown), result
    assert not isinstance(result, list)
    return result.reason


def test_win32_success_lists_listeners_whatever_the_state_word_says() -> None:
    runner = _fake({"netstat": (0, WINDOWS, "")})
    assert scan_listeners(runner=runner, platform="win32") == [
        Listener("0.0.0.0", 135, 1200),
        Listener("127.0.0.1", 8000, 4321),
        Listener("[::]", 445, 4),
    ]
    assert scan_listeners(8000, runner=runner, platform="win32") == [Listener("127.0.0.1", 8000, 4321)]
    assert scan_listeners(9999, runner=runner, platform="win32") == []


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (PermissionError(5, "Access is denied"), Reason.REFUSED),
        ((1, "", "Access is denied.\n"), Reason.REFUSED),
        (subprocess.TimeoutExpired("netstat", 10), Reason.TIMEOUT),
        (FileNotFoundError("netstat"), Reason.UNAVAILABLE),
        ((1, "", ""), Reason.FAILED),
        ((0, "", ""), Reason.UNPARSEABLE),
        ((0, "something else entirely\n", ""), Reason.UNPARSEABLE),
        ((0, "  TCP    nonsense\n", ""), Reason.UNPARSEABLE),
        # A row cut short, and a listing that ends in a non-zero exit.
        ((0, WINDOWS + "  TCP    0.0.0.0:9000       0.0.0.0:0\n", ""), Reason.PARTIAL),
        ((1, WINDOWS, ""), Reason.PARTIAL),
    ],
)
def test_win32_failed_scan_is_unknown(reply: tuple[int, str, str] | BaseException, reason: Reason) -> None:
    assert _unknown("win32", {"netstat": reply}) is reason


@pytest.mark.parametrize(("platform", "table", "text"), [("darwin", "netstat", MAC_TABLE), ("linux", "ss", LINUX_TABLE)])
def test_posix_answers_only_when_every_listening_port_has_an_owner(platform: str, table: str, text: str) -> None:
    # Root sees every owner.
    full = _fake({table: (0, text, ""), "lsof": (0, BOTH_OWNERS, "")})
    assert scan_listeners(runner=full, platform=platform) == [
        Listener("127.0.0.1", 8000, 4321),
        Listener("*", 22, 1),
    ]
    # Another user's listener is in the table only: partial machine-wide and on
    # its own port, still answered for a port whose owner is visible.
    own = {table: (0, text, ""), "lsof": (1, OWN_ONLY, "")}
    assert _unknown(platform, own) is Reason.PARTIAL
    assert _unknown(platform, own, port=22) is Reason.PARTIAL
    assert scan_listeners(8000, runner=_fake(own), platform=platform) == [Listener("127.0.0.1", 8000, 4321)]
    # lsof exits 1 with nothing when every listener is hidden from it.
    assert _unknown(platform, {table: (0, text, ""), "lsof": (1, "", "")}) is Reason.PARTIAL


@pytest.mark.parametrize(
    ("platform", "table", "text", "row"),
    [
        ("darwin", "netstat", MAC_TABLE, "tcp4       0      0  *.*                    *.*                    LISTEN\n"),
        ("linux", "ss", LINUX_TABLE, "LISTEN 0      128                *:*                  *:*\n"),
    ],
)
def test_posix_a_socket_with_no_port_listens_on_none(platform: str, table: str, text: str, row: str) -> None:
    replies = {table: (0, text + row, ""), "lsof": (0, BOTH_OWNERS + "f5\nn*:*\n", "")}
    assert scan_listeners(runner=_fake(replies), platform=platform) == [
        Listener("127.0.0.1", 8000, 4321),
        Listener("*", 22, 1),
    ]
    assert scan_listeners(8000, runner=_fake(replies), platform=platform) == [Listener("127.0.0.1", 8000, 4321)]


@pytest.mark.parametrize(
    ("replies", "shape"),
    [
        ({"netstat": (0, MAC_TABLE + "tcp4 0 0 10.1.2.3.http *.* LISTEN\n", "")}, "aaa9 9 9 99.9.9.9.aaaa *.* aaaaaa"),
        ({"netstat": (0, MAC_TABLE, ""), "lsof": (0, BOTH_OWNERS + "nhost7:http\n", "")}, "naaaa9:aaaa"),
    ],
)
def test_an_unreadable_row_is_named_by_its_masked_shape(
    replies: dict[str, tuple[int, str, str] | BaseException], shape: str
) -> None:
    result = scan_listeners(runner=_fake(replies), platform="darwin")
    assert isinstance(result, ScanUnknown) and result.reason is Reason.PARTIAL
    assert result.detail.endswith(f"first unreadable: {shape}"), result.detail


@pytest.mark.parametrize(
    ("reply", "account"),
    [
        ((0, "", ""), "exit 0, 0 line(s), stderr: none"),
        ((0, "", "netstat: a warning\nsecond\n"), "exit 0, 0 line(s), stderr: netstat: a warning"),
        ((0, "Other 10.1.2.3\nrow\n", ""), "exit 0, 2 line(s), first: aaaaa 99.9.9.9, stderr: none"),
    ],
)
@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_an_answer_with_no_listing_says_what_the_command_gave(
    platform: str, reply: tuple[int, str, str], account: str
) -> None:
    result = scan_listeners(runner=_fake({"netstat": reply, "nettop": WITHHELD}), platform=platform)
    assert isinstance(result, ScanUnknown) and result.reason is Reason.UNPARSEABLE
    expected = f"netstat printed no socket listing ({account})"
    if platform == "darwin" and not reply[1]:  # nothing at all: nettop is asked too
        empty = "exit 0, 0 line(s), stderr: none"
        expected = f"netstat printed nothing ({account}); nettop printed no socket listing ({empty})"
    assert result.detail == expected


def test_darwin_reads_nettop_when_netstat_prints_nothing() -> None:
    calls: list[str] = []
    full = _fake({"netstat": WITHHELD, "nettop": (0, MAC_NETTOP, ""), "lsof": (0, BOTH_OWNERS, "")}, calls)
    assert scan_listeners(runner=full, platform="darwin") == [
        Listener("127.0.0.1", 8000, 4321),
        Listener("*", 22, 1),
    ]
    assert calls == ["netstat", "nettop", "lsof"]
    # Another user's listener is still in the table, so lsof's silence about it stays partial.
    own = {"netstat": WITHHELD, "nettop": (0, MAC_NETTOP, ""), "lsof": (1, OWN_ONLY, "")}
    assert _unknown("darwin", own) is Reason.PARTIAL
    assert scan_listeners(8000, runner=_fake(own), platform="darwin") == [Listener("127.0.0.1", 8000, 4321)]
    assert scan_listeners(9999, runner=_fake(own), platform="darwin") == []
    # A netstat that prints its listing is believed, and nettop is never run.
    calls.clear()
    listed = _fake({"netstat": (0, MAC_TABLE, ""), "lsof": (0, BOTH_OWNERS, "")}, calls)
    assert not isinstance(scan_listeners(runner=listed, platform="darwin"), ScanUnknown)
    assert calls == ["netstat", "lsof"]


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        ((0, "", ""), Reason.UNPARSEABLE),
        ((0, ",state,\n", ""), Reason.UNPARSEABLE),  # columns and no socket: not "nothing listens"
        ((0, ",bytes_in,state,\ntcp4 *:22<->*:*,0,Listen,\n", ""), Reason.UNPARSEABLE),
        ((0, MAC_NETTOP + "tcp4 127.0.0.1:9000<->*:*\n", ""), Reason.PARTIAL),
        ((1, "", ""), Reason.FAILED),
        ((1, MAC_NETTOP, ""), Reason.PARTIAL),
        (subprocess.TimeoutExpired("nettop", 10), Reason.TIMEOUT),
        (FileNotFoundError("nettop"), Reason.UNAVAILABLE),
        (PermissionError(1, "denied"), Reason.REFUSED),
    ],
)
def test_darwin_failed_nettop_is_unknown_and_names_both_commands(
    reply: tuple[int, str, str] | BaseException, reason: Reason
) -> None:
    result = scan_listeners(runner=_fake({"netstat": WITHHELD, "nettop": reply}), platform="darwin")
    assert isinstance(result, ScanUnknown) and result.reason is reason, result
    assert result.detail.startswith("netstat printed nothing (exit 0, 0 line(s), stderr: none); nettop"), result.detail


@pytest.mark.parametrize(("platform", "table", "text"), [("darwin", "netstat", MAC_TABLE), ("linux", "ss", LINUX_TABLE)])
def test_posix_nothing_listening_is_an_empty_list(platform: str, table: str, text: str) -> None:
    calls: list[str] = []
    runner = _fake({table: (0, text, "")}, calls)
    assert scan_listeners(9999, runner=runner, platform=platform) == []
    idle = _fake({table: (0, text.split("LISTEN ")[0].split("tcp4")[0], "")}, calls)
    assert scan_listeners(runner=idle, platform=platform) == []
    assert "lsof" not in calls


@pytest.mark.parametrize(
    ("replies", "reason"),
    [
        ({"netstat": (1, "", "Operation not permitted")}, Reason.REFUSED),
        ({"netstat": subprocess.TimeoutExpired("netstat", 10)}, Reason.TIMEOUT),
        ({"netstat": (0, "garbage\n", "")}, Reason.UNPARSEABLE),
        ({"netstat": (0, MAC_TABLE + "tcp4 0 0 broken LISTEN\n", "")}, Reason.PARTIAL),
        ({"netstat": (0, MAC_TABLE, ""), "lsof": PermissionError(1, "denied")}, Reason.REFUSED),
        ({"netstat": (0, MAC_TABLE, ""), "lsof": (1, "", "lsof: Permission denied")}, Reason.REFUSED),
        ({"netstat": (0, MAC_TABLE, ""), "lsof": FileNotFoundError("lsof")}, Reason.UNAVAILABLE),
        ({"netstat": (0, MAC_TABLE, ""), "lsof": subprocess.TimeoutExpired("lsof", 10)}, Reason.TIMEOUT),
        ({"netstat": (0, MAC_TABLE, ""), "lsof": (2, "", "")}, Reason.FAILED),
        ({"netstat": (0, MAC_TABLE, ""), "lsof": (0, "garbage\n", "")}, Reason.UNPARSEABLE),
        ({"netstat": (0, MAC_TABLE, ""), "lsof": (0, BOTH_OWNERS + "nbroken\n", "")}, Reason.PARTIAL),
    ],
)
def test_darwin_failed_scan_is_unknown(replies: dict[str, tuple[int, str, str] | BaseException],
                                       reason: Reason) -> None:
    assert _unknown("darwin", replies) is reason


def test_unknown_has_no_truth_value_and_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="src.ports_scan"):
        result = scan_listeners(8000, runner=_fake({}), platform="sunos")
    assert isinstance(result, ScanUnknown) and result.reason is Reason.FAILED
    with pytest.raises(TypeError):
        bool(result)
    assert [(r.levelno, "port 8000 (failed)" in r.getMessage()) for r in caplog.records] == [(logging.INFO, True)]


def _without_netstat(argv: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
    """The real runner with ``netstat`` withheld, so the ``nettop`` path runs for real on any Mac."""
    if argv[0] == "netstat":
        return subprocess.CompletedProcess(list(argv), *WITHHELD)
    return run_command(argv, timeout)


def test_the_real_scan_sees_this_process_listening() -> None:
    import os
    import socket

    runners = [run_command, _without_netstat] if sys.platform == "darwin" else [run_command]
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        results = [scan_listeners(port, runner=runner) for runner in runners]
    for result in results:
        assert not isinstance(result, ScanUnknown), result
        # On Windows a venv interpreter is the process holding the socket, so the pid is ours.
        assert [(item.port, item.pid) for item in result] == [(port, os.getpid())]
