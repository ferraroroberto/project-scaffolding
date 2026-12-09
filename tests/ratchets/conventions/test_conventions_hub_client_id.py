"""The `hub-client-id` rule: a local LLM hub call, or a client built for one, that sends no `X-Client-Id`.

A hub attributes each request and error row to the header's `<repo>/<feature>`; a caller without it is
untraceable. The rule fails each hub-call form with no header, passes the same call carrying it, and
leaves calls it cannot tie to a hub alone.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.ratchets import conventions_ratchet as cr
from tests._git_repo import git, write

RULE = "hub-client-id"
CFG = cr.Config(cr.DEFAULT_BASELINE, (RULE,))
APP_PATH = "src/llm.py"


def hits(src: str, path: str = APP_PATH) -> list[str]:
    return [f"{h.rule}:{h.line}" for h in cr.scan_source(src, path, cr.rules_for(path, CFG))]


def test_the_rule_is_known_opt_in_and_skips_tests() -> None:
    assert RULE in cr.RULES
    cfg = cr.parse_config(f'[conventions_ratchet]\nenabled = true\nrules = ["{RULE}"]\n')
    assert cfg is not None and cfg.rules == (RULE,)
    assert cr.rules_for(APP_PATH, CFG) == {RULE}
    assert cr.rules_for("tests/test_llm.py", CFG) == frozenset()
    assert cr.rules_for("src/page.html", CFG) == frozenset()


@pytest.mark.parametrize(
    ("bad", "good"),
    [
        pytest.param(
            "from anthropic import Anthropic\nc = Anthropic(api_key='local-dummy', base_url=url)\n",
            "from anthropic import Anthropic\n"
            "c = Anthropic(api_key='local-dummy', base_url=url, default_headers={'X-Client-Id': 'app/ocr'})\n",
            id="anthropic-sdk"),
        pytest.param(
            "import openai\nc = openai.AsyncOpenAI(api_key='x', base_url='http://127.0.0.1:8000/v1')\n",
            "import openai\nc = openai.AsyncOpenAI(api_key='x', base_url='http://127.0.0.1:8000/v1', "
            "default_headers=HEADERS)\n",
            id="openai-sdk-variable-headers"),
        pytest.param(
            "import requests\nr = requests.post(HUB_URL + '/v1/messages', json=body)\n",
            "import requests\nr = requests.post(HUB_URL + '/v1/messages', json=body, "
            "headers={'x-client-id': 'app/chat'})\n",
            id="requests-post"),
        pytest.param(
            "base = cfg.url\nr = session.get(f\"{base.rstrip('/')}/v1/models\", timeout=5)\n",
            "base = cfg.url\nr = session.get(f\"{base.rstrip('/')}/v1/models\", timeout=5, headers=h)\n",
            id="pooled-session-models"),
        pytest.param(
            "import httpx\nr = httpx.get(cfg['hub_url'] + '/admin/api/models')\n",
            "import httpx\nr = httpx.get(cfg['hub_url'] + '/admin/api/models', **opts)\n",
            id="httpx-hub-named-subscript"),
        pytest.param(
            "import httpx\nc = httpx.Client(base_url='http://localhost:8020')\n",
            "import httpx\nc = httpx.Client(base_url='http://localhost:8020', headers={'X-Client-Id': 'a/b'})\n",
            id="httpx-client-lite-port"),
        pytest.param(
            "import urllib.request\nreq = urllib.request.Request(HUB_URL + '/chat/completions', data=b)\n",
            "import urllib.request\nreq = urllib.request.Request(HUB_URL + '/chat/completions', b, "
            "{'X-Client-Id': 'a/b'})\n",
            id="urllib-request"),
        pytest.param(
            "from urllib.request import urlopen\nr = urlopen(f'{base}/v1/models')\n",
            "from urllib.request import Request, urlopen\n"
            "r = urlopen(Request(f'{base}/v1/models', headers={'X-Client-Id': 'a/b'}))\n",
            id="urlopen-string"),
    ],
)
def test_a_hub_call_without_the_header_fails_and_with_it_passes(bad: str, good: str) -> None:
    assert hits(bad) == [f"{RULE}:2"]
    assert hits(good) == []


def test_a_url_built_in_the_same_function_is_followed() -> None:
    src = ("def ask(session, base):\n"
           "    url = base.rstrip('/') + '/v1/chat/completions'\n"
           "    return session.post(url, json={})\n")
    assert hits(src) == [f"{RULE}:3"]


def test_a_name_assigned_in_another_function_is_not_followed() -> None:
    src = ("def a():\n    url = HUB + '/v1/messages'\n"
           "def b(url, store):\n    return store.get(url)\n")
    assert hits(src) == []


def test_urlopen_of_a_request_is_judged_once_at_the_request() -> None:
    src = ("import urllib.request\n"
           "req = urllib.request.Request(HUB_URL + '/v1/messages', data=b)\n"
           "urllib.request.urlopen(req)\n")
    assert hits(src) == [f"{RULE}:2"]


@pytest.mark.parametrize(
    "src",
    [
        pytest.param("from anthropic import Anthropic\nc = Anthropic()\n", id="sdk-without-base-url"),
        pytest.param("import requests\nr = requests.post(f'{api_url}/predict')\n", id="not-a-hub"),
        pytest.param("import requests\nr = requests.post('http://localhost:8000/predict')\n",
                     id="hub-port-alone-is-any-apps-default"),
        pytest.param("r = client.post('/v1/messages', json=b)\n", id="relative-path-client-carries-it"),
        pytest.param("PATH = '/v1/models'\nr = client.get(PATH)\n", id="relative-path-name"),
        pytest.param("@app.post('/v1/messages')\ndef serve():\n    pass\n", id="a-route-serves"),
        pytest.param("x = data.get('hub_url')\n", id="dict-get-of-a-hub-key"),
        pytest.param("x = github.get(GITHUB_URL + '/repos')\n", id="github-is-not-hub"),
        pytest.param("import httpx\nc = httpx.Client(base_url=app_url)\n", id="httpx-client-not-a-hub"),
    ],
)
def test_calls_it_cannot_tie_to_a_hub_are_not_hits(src: str) -> None:
    assert hits(src) == []


def test_the_exempt_marker_needs_a_reason() -> None:
    src = "import requests\n# hub-client-id-exempt{}\nr = requests.get(HUB_URL + '/health')\n"
    assert hits(src.format(": the hub probing its own liveness")) == []
    assert hits(src.format(":")) == [f"{RULE}:3"]


def test_a_missing_sibling_is_not_confirmed() -> None:
    with pytest.raises(SystemExit) as exc:
        cr._load_sibling("conventions_no_such_sibling")
    assert exc.value.code == cr.EXIT_NOT_CONFIRMED


def test_a_seeded_repo_fails_the_gate_on_a_new_hub_call(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(tmp_path, "init", "-q")
    (tmp_path / ".fleet.toml").write_text(f'[conventions_ratchet]\nenabled = true\nrules = ["{RULE}"]\n',
                                          encoding="utf-8")
    write(tmp_path, APP_PATH, "from anthropic import Anthropic\n"
                              "c = Anthropic(base_url=u, default_headers={'X-Client-Id': 'a/b'})\n")
    assert cr.run(tmp_path, init=True, update=False, allow_additions=False) == cr.EXIT_PASS
    write(tmp_path, APP_PATH, "from anthropic import Anthropic\nc = Anthropic(base_url=u)\n")
    assert cr.run(tmp_path, init=False, update=False, allow_additions=False) == cr.EXIT_RISE
    assert f"{APP_PATH}:2: [{RULE}] `Anthropic(base_url=...)` hub client sends no X-Client-Id" in capsys.readouterr().out
