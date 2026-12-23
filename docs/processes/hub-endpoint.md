# Hub endpoint resolver

`src/hub_endpoint.py` (manifest key `hub_endpoint`) answers one question for every fleet app that talks to a local LLM hub: where is the hub on this machine? It enforces the decision "one machine-local hub address, read by one vendored resolver" in [architecture-decisions.md](../architecture-decisions.md). Apps copy it byte for byte; no app keeps its own lookup.

## Lookup order

For one hub (`local_llm_hub` for the full hub, `local_llm_hub_lite` for the hub-lite), highest precedence first:

1. **The app's saved setting**: the address the owner typed in the app's Settings, passed in as `saved`.
2. **`FLEET_<NAME>_URL`**: `FLEET_LOCAL_LLM_HUB_URL` or `FLEET_LOCAL_LLM_HUB_LITE_URL`, for one-off runs and CI.
3. **`~/.fleet/endpoints.toml`**: the machine's own answer, never committed.
4. **Detection**, only when the caller passes `detect=True`: the well-known hub addresses, this hub's first, are asked `/healthz`.
5. **The committed default**: `127.0.0.1:8000` for the hub, `127.0.0.1:8020` for the hub-lite.

A machine with no file and no variable behaves exactly as before. Every call re-reads the variable and the file, so a change is picked up at the next call; apps that cache a client rebuild it on restart.

The machine file:

```toml
# ~/.fleet/endpoints.toml
local_llm_hub      = "http://127.0.0.1:8000"
local_llm_hub_lite = "http://127.0.0.1:8000"   # on this machine the hub-lite listens on 8000
```

## Using it

```python
from src import hub_endpoint

hub = hub_endpoint.resolve(cfg.hub_url)                # the full hub; default when nothing is set
lite = hub_endpoint.resolve(cfg.hub_url, name=hub_endpoint.LOCAL_LLM_HUB_LITE, detect=True)
if not lite.url:
    show_unknown(lite.reason)                           # never a silent default
client = Anthropic(api_key="local-dummy", base_url=hub.url)
audio = hub_endpoint.speech(cfg.speech_base_url, cfg.hub_url)   # the speech URL, else the hub's /v1
```

`resolve` returns a `HubEndpoint(url, source, reason)`. `source` is one of `saved`, `env`, `machine`, `detected`, `default` or `unknown`, so Settings can show where the address came from. `url` is empty only when `source` is `unknown`, and then `reason` says why.

## Unknown, never a quiet fall-through

- A value that is set but wrong (a file that does not parse, a key that is not a string, a URL that is not `http` or `https`) is `unknown` with the reason. It never falls through to a later step, so a typo surfaces instead of reaching some other hub.
- With `detect=True`, no hub answering is `unknown` with each address's reason, never the default.

## Detection

Detection asks `GET /healthz` at each candidate and accepts only `{"ok": true, "service": "local-llm-hub" | "local-llm-hub-lite"}`, the shape the vendored `health_routes` router gives a hub. Another service on port 8000 answers in some other shape and is skipped. Each probe has a 1 s timeout, and one result, found or not, is reused for 30 s through a shared `Detector` per hub; nothing polls on its own. `FLEET_HUB_DETECT=off` stops detection, so a test run or a disposable server never reaches the hub running on the machine.

An app with its own pooled HTTP session builds a `Detector(hub_endpoint.candidates(name), fetch=...)`, where `fetch(url, timeout)` returns `(status, parsed_json_or_None)` and raises `OSError` when nothing answers, and passes `detector_fn=my_detector.detect` to `resolve`. Without it the module uses `urllib`, which is fine for one short request per candidate every 30 s.

## Enforcement

The [port host ratchet](../ratchets/machine/port-host-ratchet.md)'s `hub-literal` rule counts a loopback hub address written anywhere outside this resolver, the samples, the docs and the tests. Existing hits sit in each repo's baseline and burn down app by app.

## Tests

`tests/unit/locations/test_hub_endpoint.py`: each step of the lookup order, broken values as `unknown`, the candidate order, the hub-shape check, the cache on a fake clock, detection switched off, and the stdlib fetch against a real loopback server.
