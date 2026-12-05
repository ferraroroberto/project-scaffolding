"""src/hub_endpoint.py: the lookup order, the machine file and hub detection."""

from __future__ import annotations

import http.server
import json
import threading

import pytest

from src import hub_endpoint as he

HUB = {"ok": True, "service": "local-llm-hub"}
HUB_LITE = {"ok": True, "service": "local-llm-hub-lite"}


@pytest.fixture(autouse=True)
def _clean_env(synthetic_host, monkeypatch):
    for name in he.DEFAULTS:
        monkeypatch.delenv(he.env_var(name), raising=False)
    monkeypatch.delenv(he.ENV_DETECT, raising=False)
    he._DETECTORS.clear()
    yield synthetic_host
    he._DETECTORS.clear()


def _write_machine_file(synthetic_host, text: str) -> None:
    path = synthetic_host.home / ".fleet" / "endpoints.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _fake_fetch(answers: dict):
    """A fetch answering each base URL from `answers`: a (status, body) or an exception to raise."""
    asked: list[str] = []

    def fetch(url: str, timeout: float):
        asked.append(url)
        answer = answers.get(url.removesuffix("/healthz"), ConnectionRefusedError())
        if isinstance(answer, BaseException):
            raise answer
        return answer

    fetch.asked = asked
    return fetch


# ---- lookup order -----------------------------------------------------------

def test_default_when_nothing_is_configured():
    assert he.resolve() == he.HubEndpoint("http://127.0.0.1:8000", he.SOURCE_DEFAULT)
    lite = he.resolve(name=he.LOCAL_LLM_HUB_LITE)
    assert (lite.url, lite.source) == ("http://127.0.0.1:8020", he.SOURCE_DEFAULT)


def test_machine_file_beats_default(_clean_env):
    _write_machine_file(_clean_env, 'local_llm_hub = "http://127.0.0.1:8020/"\n')
    assert he.resolve() == he.HubEndpoint("http://127.0.0.1:8020", he.SOURCE_MACHINE)
    # A key for one hub leaves the other on its default.
    assert he.resolve(name=he.LOCAL_LLM_HUB_LITE).source == he.SOURCE_DEFAULT


def test_env_beats_machine_file(_clean_env, monkeypatch):
    _write_machine_file(_clean_env, 'local_llm_hub = "http://127.0.0.1:8020"\n')
    monkeypatch.setenv("FLEET_LOCAL_LLM_HUB_URL", "http://127.0.0.1:9000")
    assert he.resolve() == he.HubEndpoint("http://127.0.0.1:9000", he.SOURCE_ENV)


def test_saved_beats_everything(_clean_env, monkeypatch):
    _write_machine_file(_clean_env, 'local_llm_hub = "http://127.0.0.1:8020"\n')
    monkeypatch.setenv("FLEET_LOCAL_LLM_HUB_URL", "http://127.0.0.1:9000")
    found = he.resolve(" http://hub.example:8000 ", detect=True)
    assert found == he.HubEndpoint("http://hub.example:8000", he.SOURCE_SAVED)


@pytest.mark.parametrize("text, reason", [
    ("local_llm_hub = [", "cannot read"),
    ("local_llm_hub = 8000\n", "must be a string"),
    ('local_llm_hub = "127.0.0.1:8000"\n', "not an http(s) URL"),
])
def test_broken_machine_file_is_unknown_not_default(_clean_env, text, reason):
    _write_machine_file(_clean_env, text)
    found = he.resolve()
    assert (found.url, found.source) == ("", he.SOURCE_UNKNOWN)
    assert reason in found.reason


def test_bad_env_value_is_unknown_not_a_fall_through(_clean_env, monkeypatch):
    _write_machine_file(_clean_env, 'local_llm_hub = "http://127.0.0.1:8020"\n')
    monkeypatch.setenv("FLEET_LOCAL_LLM_HUB_URL", "ftp://nope")
    found = he.resolve()
    assert found.source == he.SOURCE_UNKNOWN and "FLEET_LOCAL_LLM_HUB_URL" in found.reason


def test_speech_uses_its_own_url_else_the_hub_v1(_clean_env):
    assert he.speech("http://127.0.0.1:8090/v1/").url == "http://127.0.0.1:8090/v1"
    assert he.speech("").url == "http://127.0.0.1:8000/v1"
    unknown = he.HubEndpoint("", he.SOURCE_UNKNOWN, "no hub")
    assert he.speech("", detector_fn=lambda: unknown) == unknown


# ---- detection --------------------------------------------------------------

def test_candidates_put_the_callers_hub_first():
    assert he.candidates(he.LOCAL_LLM_HUB_LITE) == ("http://127.0.0.1:8020", "http://127.0.0.1:8000")
    assert he.candidates(he.LOCAL_LLM_HUB) == ("http://127.0.0.1:8000", "http://127.0.0.1:8020")


def test_detects_the_second_candidate_when_only_it_answers():
    fetch = _fake_fetch({"http://127.0.0.1:8000": (200, HUB_LITE)})
    det = he.Detector(he.candidates(he.LOCAL_LLM_HUB_LITE), fetch=fetch)
    found = he.resolve(name=he.LOCAL_LLM_HUB_LITE, detector_fn=det.detect)
    assert found == he.HubEndpoint("http://127.0.0.1:8000", he.SOURCE_DETECTED)
    assert fetch.asked == ["http://127.0.0.1:8020/healthz", "http://127.0.0.1:8000/healthz"]


def test_a_service_that_is_not_a_hub_is_skipped():
    fetch = _fake_fetch({
        "http://127.0.0.1:8020": (200, {"ok": True, "service": "some-other-app"}),
        "http://127.0.0.1:8000": (404, None),
    })
    found = he.Detector(he.candidates(he.LOCAL_LLM_HUB_LITE), fetch=fetch).detect()
    assert (found.url, found.source) == ("", he.SOURCE_UNKNOWN)
    assert "answered, but not as a local hub" in found.reason
    assert "answered HTTP 404" in found.reason


def test_nothing_answering_is_unknown_with_each_reason():
    fetch = _fake_fetch({"http://127.0.0.1:8000": TimeoutError()})
    found = he.Detector(he.candidates(), fetch=fetch).detect()
    assert found.source == he.SOURCE_UNKNOWN
    assert "did not answer in 1 s" in found.reason and "nothing answered" in found.reason


def test_detection_result_is_cached_until_it_is_old():
    now = [100.0]
    fetch = _fake_fetch({"http://127.0.0.1:8000": (200, HUB)})
    det = he.Detector(he.candidates(), fetch=fetch, clock=lambda: now[0])
    assert det.cached() == (None, False)
    det.detect()
    det.detect()
    assert len(fetch.asked) == 1
    now[0] += he.CACHE_SECONDS
    det.detect()
    assert len(fetch.asked) == 2
    det.reset()
    assert det.cached() == (None, False)


def test_detection_off_never_probes(monkeypatch):
    monkeypatch.setenv(he.ENV_DETECT, "off")
    fetch = _fake_fetch({"http://127.0.0.1:8000": (200, HUB)})
    found = he.Detector(he.candidates(), fetch=fetch).detect()
    assert found.source == he.SOURCE_UNKNOWN and fetch.asked == []


def test_configured_address_is_never_probed(_clean_env):
    _write_machine_file(_clean_env, 'local_llm_hub_lite = "http://127.0.0.1:8000"\n')

    def must_not_probe() -> he.HubEndpoint:
        raise AssertionError("a configured hub was probed")

    found = he.resolve(name=he.LOCAL_LLM_HUB_LITE, detector_fn=must_not_probe)
    assert found.source == he.SOURCE_MACHINE


def test_default_fetch_reads_a_real_healthz():
    """The stdlib fetch against a real loopback server on a free port, hub and non-hub."""
    body = {"value": json.dumps(HUB).encode()}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 -- http.server's name
            self.send_response(200 if self.path == "/healthz" else 404)
            self.end_headers()
            self.wfile.write(body["value"])

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        assert he.why_not_a_hub(base) == ""
        body["value"] = b"not json"
        assert he.why_not_a_hub(base) == "answered, but not as a local hub"
    finally:
        server.shutdown()
        server.server_close()
