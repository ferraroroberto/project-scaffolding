"""The `sleep-poll` rule: a sleep inside a test's wait loop.

A test that looks again after a sleep is racing the work it waits for, and the race is lost on the
slowest runner. The rule fails the wait loop and passes the sleeps that wait for nothing: a fake
slow write, a producer or ticker pacing itself.
"""

from __future__ import annotations

import pytest

from scripts.ratchets import conventions_ratchet as cr

RULE = "sleep-poll"
CFG = cr.Config(cr.DEFAULT_BASELINE, (RULE,))


def hits(src: str, path: str = "tests/test_job.py") -> list[str]:
    return [f"{h.rule}:{h.line}" for h in cr.scan_source(src, path, cr.rules_for(path, CFG))]


def test_it_is_a_test_module_rule() -> None:
    assert RULE in cr.RULES
    src = "import time\nwhile busy():\n    time.sleep(1)\n"
    assert hits(src) == [f"{RULE}:3"]
    assert hits(src, "src/worker.py") == []  # app code paces its loops on purpose


@pytest.mark.parametrize(
    ("imports", "loop"),
    [
        pytest.param("import time", "while job.running:\n    time.sleep(0.05)", id="while-test"),
        pytest.param("import time", "for _ in range(100):\n    if done():\n        break\n    time.sleep(0.05)",
                     id="for-break"),
        pytest.param("import time as t", "while True:\n    if done():\n        return\n    t.sleep(1)",
                     id="module-alias"),
        pytest.param("from time import sleep", "while not done():\n    sleep(1)", id="from-import"),
        pytest.param("import asyncio", "while tasks:\n    await asyncio.sleep(0.01)", id="asyncio"),
        pytest.param("import anyio", "while tasks:\n    await anyio.sleep(0)", id="anyio"),
        pytest.param("import time", "while time.sleep(1) or busy():\n    pass", id="in-the-test"),
    ],
)
def test_a_sleep_in_a_wait_loop_fails_once(imports: str, loop: str) -> None:
    body = "".join(f"    {line}\n" for line in loop.splitlines())
    src = f"{imports}\n\nasync def wait(job, done, busy, tasks):\n{body}"
    assert len(hits(src)) == 1


def test_a_sleep_in_nested_wait_loops_is_one_hit() -> None:
    src = "import time\nwhile a():\n    while b():\n        time.sleep(1)\n"
    assert hits(src) == [f"{RULE}:4"]


@pytest.mark.parametrize(
    "src",
    [
        pytest.param("import time\n\ndef slow_write():\n    time.sleep(0.2)\n", id="no-loop"),
        pytest.param("import time\nwhile True:\n    emit()\n    time.sleep(0.01)\n", id="endless-producer"),
        pytest.param("import time\nfor chunk in chunks:\n    emit(chunk)\n    time.sleep(0.01)\n", id="paced-for"),
        pytest.param("import time\nwhile busy():\n    def slow():\n        time.sleep(1)\n    run(slow)\n",
                     id="function-defined-in-the-loop"),
        pytest.param("while busy():\n    clock.sleep(1)\n", id="not-the-time-module"),
        pytest.param("SCRIPT = 'import time\\nwhile True: time.sleep(1)'\n", id="child-script-text"),
    ],
)
def test_a_sleep_that_waits_for_nothing_passes(src: str) -> None:
    assert hits(src) == []


def test_a_reasoned_marker_exempts_a_readiness_poll() -> None:
    src = ("import time\nwhile not listening():\n"
           "    time.sleep(0.1)  # sleep-poll-exempt: another process, no handle to join\n")
    assert hits(src) == []
