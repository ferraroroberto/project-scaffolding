"""The `state-monkeypatch` rule: a test patching an attribute of a Starlette `State` with `setattr`.

pytest 9.2 undoes a `setattr` from the target's `__dict__`; `State` keeps its values in a private dict, so
the undo deletes the attribute and every later test in the process fails. The rule fails the direct patch
in a test module and passes the fixture that assigns and restores, and a patch of an object held in state.
"""

from __future__ import annotations

import pytest

from scripts.ratchets import conventions_ratchet as cr

RULE = "state-monkeypatch"
CFG = cr.Config(cr.DEFAULT_BASELINE, (RULE,))
TEST_PATH = "tests/test_state.py"


def hits(src: str, path: str = TEST_PATH) -> list[str]:
    found = cr.scan_source(src, path, cr.rules_for(path, CFG))
    return [f"{h.rule}:{h.line}" for h in found]


def test_the_rule_is_known_and_opt_in() -> None:
    assert RULE in cr.RULES
    cfg = cr.parse_config(f'[conventions_ratchet]\nenabled = true\nrules = ["{RULE}"]\n')
    assert cfg is not None and cfg.rules == (RULE,)
    assert cr.rules_for(TEST_PATH, cr.Config(cr.DEFAULT_BASELINE, ("no-window",))) == {"no-window"}


def test_the_rule_reads_test_modules_only() -> None:
    assert cr.rules_for(TEST_PATH, CFG) == cr.rules_for("tests/conftest.py", CFG) == {RULE}
    assert cr.rules_for("src/app.py", CFG) == frozenset()


@pytest.mark.parametrize(
    "src",
    [
        pytest.param('def test_a(monkeypatch, app):\n    monkeypatch.setattr(app.state, "thing", 1)\n', id="app-state"),
        pytest.param('def test_a(monkeypatch, client):\n    monkeypatch.setattr(client.app.state, "thing", 1)\n', id="nested"),
        pytest.param('def test_a(mp):\n    mp.setattr(main.app.state, "thing", 1, raising=False)\n', id="other-patcher-name"),
        pytest.param('def test_a(monkeypatch):\n    monkeypatch.setattr("pkg.main.app.state.thing", 1)\n', id="dotted-string"),
        pytest.param('def test_a(request):\n    request.getfixturevalue("m").setattr(get_app().state, "thing", 1)\n',
                     id="call-result-receiver"),
    ],
)
def test_setattr_on_a_state_object_is_a_hit(src: str) -> None:
    assert hits(src) == [f"{RULE}:2"]


@pytest.mark.parametrize(
    "src",
    [
        pytest.param('def test_a(monkeypatch, app):\n    monkeypatch.setattr(app.state.config, "key", 1)\n', id="object-held-in-state"),
        pytest.param('def test_a(monkeypatch):\n    monkeypatch.setattr("pkg.main.app.state.config.key", 1)\n', id="dotted-held-in-state"),
        pytest.param('def test_a(monkeypatch, app):\n    monkeypatch.setattr(app, "state", fake)\n', id="replace-the-state-itself"),
        pytest.param('def test_a(monkeypatch):\n    monkeypatch.setattr("pkg.main.state", fake)\n', id="module-attribute-named-state"),
        pytest.param('def test_a(monkeypatch):\n    monkeypatch.setattr(mod, "thing", 1)\n', id="plain-module"),
        pytest.param('def test_a(app):\n    setattr(app.state, "thing", 1)\n', id="builtin-setattr-not-an-undo"),
        pytest.param('def test_a(app):\n    app.state.thing = 1\n', id="plain-assignment"),
        pytest.param(
            'import pytest\n\n@pytest.fixture\ndef thing(app):\n    old = app.state.thing\n    app.state.thing = 1\n'
            '    yield\n    app.state.thing = old\n', id="fixture-that-restores"),
        pytest.param('from unittest import mock\n\ndef test_a(app):\n    with mock.patch.object(app.state, "thing", 1):\n        pass\n',
                     id="mock-patch-restores"),
    ],
)
def test_the_compliant_forms_pass(src: str) -> None:
    assert hits(src) == []


def test_app_code_is_not_read() -> None:
    assert hits('monkeypatch.setattr(app.state, "thing", 1)\n', "src/setup.py") == []


def test_a_marker_with_a_reason_exempts_one_call() -> None:
    src = '# state-monkeypatch-exempt: the attribute is a property that restores itself\nmonkeypatch.setattr(app.state, "thing", 1)\n'
    assert hits(src) == []
    assert hits(src.replace(": the attribute is a property that restores itself", "")) == [f"{RULE}:2"]


def test_the_message_names_the_fix() -> None:
    (hit,) = cr.scan_source('monkeypatch.setattr(app.state, "thing", 1)\n', TEST_PATH, cr.rules_for(TEST_PATH, CFG))
    assert "fixture" in hit.message and "yield" in hit.message
