"""The `loopback-env` rule: a literal loopback url called with the environment's proxy and CA settings still on."""

from __future__ import annotations

import pytest

from scripts.ratchets import conventions_ratchet as cr

RULE = "loopback-env"
CFG = cr.Config(cr.DEFAULT_BASELINE, (RULE,))
APP_PATH = "src/probe.py"
URL = "http://127.0.0.1:8000/healthz"


def hits(src: str, path: str = APP_PATH) -> list[str]:
    return [f"{h.rule}:{h.line}" for h in cr.scan_source(src, path, cr.rules_for(path, CFG))]


def test_the_rule_is_known_opt_in_and_skips_tests() -> None:
    assert RULE in cr.RULES
    cfg = cr.parse_config(f'[conventions_ratchet]\nenabled = true\nrules = ["{RULE}"]\n')
    assert cfg is not None and cfg.rules == (RULE,)
    assert cr.rules_for(APP_PATH, CFG) == {RULE}
    assert cr.rules_for("tests/test_probe.py", CFG) == frozenset()
    assert cr.rules_for("src/page.html", CFG) == frozenset()


@pytest.mark.parametrize(
    ("bad", "good"),
    [
        pytest.param(
            f"import requests\nrequests.get('{URL}', timeout=3)\n",
            "import requests\nfrom src.safe_files.loopback_http import loopback_request\nloopback_request('GET', 'http://127.0.0.1:8000/h', timeout=3)\n",
            id="requests-module-call",
        ),
        pytest.param(
            f"import requests\nrequests.request('POST', '{URL}', timeout=3)\n",
            "import requests\ns = requests.Session()\ns.trust_env = False\ns.post('http://127.0.0.1:1/', timeout=3)\n",
            id="requests-request",
        ),
        pytest.param(
            f"import httpx\nhttpx.get('{URL}')\n",
            f"import httpx\nhttpx.get('{URL}', trust_env=False)\n",
            id="httpx-call",
        ),
        pytest.param(
            "import httpx\nc = httpx.Client(base_url='http://localhost:9')\n",
            "import httpx\nc = httpx.Client(base_url='http://localhost:9', trust_env=False)\n",
            id="httpx-client",
        ),
        pytest.param(
            f"import urllib.request\nurllib.request.urlopen('{URL}')\n",
            "import urllib.request\nfrom src.safe_files.loopback_http import loopback_opener\nloopback_opener().open('http://127.0.0.1:8000/h')\n",
            id="urlopen",
        ),
        pytest.param(
            f"from urllib.request import Request, urlopen\nreq = Request('{URL}')\nurlopen(req)\n",
            "from urllib.request import Request, build_opener, ProxyHandler\nreq = Request('http://127.0.0.1:8000/h')\nbuild_opener(ProxyHandler({})).open(req)\n",
            id="urlopen-of-a-request",
        ),
        pytest.param(
            f"import requests\ns = requests.Session()\ns.get('{URL}', timeout=3)\n",
            f"import requests\ns = requests.Session()\ns.trust_env = False\ns.get('{URL}', timeout=3)\n",
            id="session-method",
        ),
        pytest.param(
            f"import requests\nclass P:\n    def __init__(self):\n        self.http = requests.Session()\n    def up(self):\n        return self.http.get('{URL}', timeout=3)\n",
            f"import requests\nclass P:\n    def __init__(self):\n        self.http = requests.Session()\n        self.http.trust_env = False\n    def up(self):\n        return self.http.get('{URL}', timeout=3)\n",
            id="session-on-self",
        ),
        pytest.param(
            f"from src.pooled_http import pooled_request\npooled_request('GET', '{URL}', timeout=3)\n",
            f"from src.pooled_http import pooled_request\nfrom src.safe_files.loopback_http import LOOPBACK_SESSION\npooled_request('GET', '{URL}', timeout=3, session=LOOPBACK_SESSION)\n",
            id="pooled-request-default-session",
        ),
        pytest.param(
            f"from src.pooled_http import SESSION\nSESSION.get('{URL}', timeout=3)\n",
            f"from src.safe_files.loopback_http import LOOPBACK_SESSION\nLOOPBACK_SESSION.get('{URL}', timeout=3)\n",
            id="shared-pooled-session",
        ),
        pytest.param(
            "import requests\nrequests.get(f'https://localhost:{port}/api/version', timeout=3)\n",
            "from src.safe_files.loopback_http import loopback_request\nloopback_request('GET', f'https://localhost:{port}/api/version', timeout=3)\n",
            id="f-string-head",
        ),
        pytest.param(
            "import requests\nrequests.get('http://[::1]:8000/x', timeout=3)\n",
            "import requests\nrequests.get('https://example.com/x', timeout=3)\n",
            id="ipv6-vs-public",
        ),
        pytest.param(
            f"import requests\nURL = '{URL}'\nrequests.get(URL, timeout=3)\n",
            "import requests\nURL = 'https://example.com/'\nrequests.get(URL, timeout=3)\n",
            id="module-constant",
        ),
    ],
)
def test_each_call_form_fails_with_the_environment_on_and_passes_without(bad: str, good: str) -> None:
    assert [h.split(":")[0] for h in hits(bad)] == [RULE]
    assert hits(good) == []


@pytest.mark.parametrize(
    "src",
    [
        pytest.param("import requests\nrequests.get(url, timeout=3)\n", id="url-from-a-parameter"),
        pytest.param("import requests\nrequests.get('http://127.0.0.1.evil.test/', timeout=3)\n", id="lookalike-host"),
        pytest.param("import requests\nrequests.get('http://localhost.example.com/', timeout=3)\n", id="localhost-prefix"),
        pytest.param("import requests\nrequests.get('https://example.com/', timeout=3)\n", id="public-host"),
        pytest.param("import requests\nrequests.get('/relative', timeout=3)\n", id="bare-path"),
        pytest.param("import httpx\nhttpx.get('http://127.0.0.1:1/', **opts)\n", id="spread-may-carry-it"),
        pytest.param("d = {}\nd.get('http://127.0.0.1:1/')\n", id="dict-lookup"),
        pytest.param("import requests\nother.get('http://127.0.0.1:1/')\n", id="unknown-receiver"),
        pytest.param("from flask import request\nrequest.get('http://127.0.0.1:1/')\n", id="untracked-module"),
        pytest.param("import requests\nrequests.get(f'{base}/http://127.0.0.1/', timeout=3)\n", id="f-string-not-at-head"),
    ],
)
def test_calls_it_cannot_tie_to_a_loopback_url_are_not_hits(src: str) -> None:
    assert hits(src) == []


def test_a_name_bound_to_both_a_loopback_and_a_public_url_is_not_seen() -> None:
    src = "import requests\nurl = 'http://127.0.0.1:1/'\nurl = 'https://example.com/'\nrequests.get(url, timeout=3)\n"
    assert hits(src) == []


def test_import_aliases_are_followed() -> None:
    assert hits(f"import requests as r\nr.get('{URL}', timeout=3)\n") == [f"{RULE}:2"]
    assert hits(f"from requests import get\nget('{URL}', timeout=3)\n") == [f"{RULE}:2"]
    assert hits(f"import urllib.request as ur\nur.urlopen('{URL}')\n") == [f"{RULE}:2"]


def test_a_session_set_to_ignore_the_environment_by_helper_is_not_a_hit() -> None:
    src = f"from src.safe_files.loopback_http import loopback_session\ns = loopback_session()\ns.get('{URL}', timeout=3)\n"
    assert hits(src) == []


def test_a_reasoned_exempt_marker_clears_only_this_rule() -> None:
    call = f"requests.get('{URL}', timeout=3)"
    assert hits(f"import requests\n{call}  # loopback-env-exempt: probes through the proxy on purpose\n") == []
    assert hits(f"import requests\n# loopback-env-exempt: a proxy test\n{call}\n") == []
    assert hits(f"import requests\n{call}  # loopback-env-exempt\n") == [f"{RULE}:2"]
    assert hits(f"import requests\n{call}  # no-window-exempt: wrong rule\n") == [f"{RULE}:2"]


def test_a_name_another_function_assigned_is_not_this_functions_parameter() -> None:
    src = ("import urllib.request\n"
           "def start():\n    url = 'http://127.0.0.1:1/'\n    return url\n"
           "def ready(url):\n    return urllib.request.urlopen(url, timeout=2)\n")
    assert hits(src) == []
    own = ("import urllib.request\n"
           "def ready():\n    url = 'http://127.0.0.1:1/'\n    return urllib.request.urlopen(url, timeout=2)\n")
    assert hits(own) == [f"{RULE}:4"]
