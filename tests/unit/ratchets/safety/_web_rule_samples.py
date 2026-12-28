"""Positive and negative samples for the security ratchet's web app rules (routes, sockets, headers, HTML sinks, URL credentials, outbound fetches).

Each positive line carries `expect: <rule>` in the file's comment syntax; every other line, and every line of a
negative sample, must not match. The rule test writes these beside its own samples and scans them in one run.
"""

from __future__ import annotations

POSITIVE_WEB_PY = '''\
import hmac

from fastapi import FastAPI


class Gate:
    async def dispatch(self, request, call_next):
        if not self.token:  # expect: fail-closed-auth-on-wide-bind
            return await call_next(request)
        if is_local(request):
            return await call_next(request)  # expect: loopback-csrf
        return await self.check(request, call_next)


def admits(request, auth_token):
    if auth_token == "":  # expect: fail-closed-auth-on-wide-bind
        return True
    return request.headers.get("authorization") == auth_token


def admit(request, token):
    if request.client.host in LOOPBACK:
        return True  # expect: loopback-csrf
    return bearer_ok(request, token)


@router.post("/api/sessions")
async def create_session(body: NewSession):
    root = Path(body.root)  # expect: path-route-local-only
    return make(root)


@router.post("/api/sessions/{sid}/roster")
def import_roster(sid: str, path: str):
    with open(path) as fh:  # expect: path-route-local-only
        return fh.read()


@app.post("/api/open")
def open_folder(body: OpenBody):
    os.startfile(str(body.folder))  # expect: path-route-local-only


@router.post("/api/jobs")
async def create_job(body: JobIn):
    return store.add(body.name, body.script_body)  # expect: bearer-tier-exec-route


@router.put("/api/config")
def patch_config(patch: dict):
    cfg.update(apps_scan_root=patch.get("apps_scan_root"))  # expect: bearer-tier-exec-route


@router.post("/api/security/password")  # expect: credential-mgmt-step-up
async def set_password(body: PasswordIn):
    save(body.new_password)


@router.post("/api/tokens")  # expect: credential-mgmt-step-up
def mint_token():
    return {"token": new_token()}


def sign(secret, body):
    return hmac.new(secret.encode(), body, "sha256").hexdigest()  # expect: hmac-empty-key


def sign_raw(key, body):
    return hmac.digest(key, body, "sha256")  # expect: hmac-empty-key


@router.websocket("/ws")
async def screen_socket(websocket):
    refuse_other_origin(websocket)
    await websocket.accept()  # expect: ws-route-gate
    await websocket.send_text("hello")


@router.websocket("/ws/auth")
async def stream_auth(websocket):
    refuse_other_origin(websocket)
    await websocket.accept()  # expect: ws-route-gate
    await websocket.send_text("hello")
    check_auth(websocket)


HEADERS = {"X-Frame-Options": "DENY"}  # expect: public-listener-headers
CSP = "frame-ancestors 'none'"  # expect: public-listener-headers
app = FastAPI(title="demo")  # expect: security-headers
'''

NEGATIVE_WEB_PY = '''\
import hmac

from fastapi import FastAPI


class Gate:
    async def dispatch(self, request, call_next):
        if not self.token:
            if is_loopback(request) and not cross_site(request):
                return await call_next(request)
            return refuse()
        return await self.check(request, call_next)


def parse(flag):
    if not flag:
        return True
    return False


def admit(request, token):
    if request.client.host in LOOPBACK:
        if request.method not in SAFE and from_another_site(request):
            return False
        return True
    return bearer_ok(request, token)


def admit_checked(request):
    if is_cross_origin_write(request):
        return False
    if is_local(request):
        return True
    return False


@router.post("/api/sessions")
async def create_session(request: Request, body: NewSession):
    require_local(request)
    root = Path(body.root)
    return make(root)


@router.post("/api/sessions/{sid}/roster", dependencies=[Depends(require_local)])
def import_roster(sid: str, path: str):
    with open(path) as fh:
        return fh.read()


@router.get("/api/files")
def listing():
    return [p.name for p in Path(DATA_DIR).iterdir()]


@router.post("/api/jobs", dependencies=[Depends(require_passkey)])
async def create_job(body: JobIn):
    return store.add(body.name, body.script_body)


@router.post("/api/jobs/{jid}/rename")
async def rename_job(body: RenameIn):
    return store.rename(body.name)


@router.get("/api/jobs")
def list_jobs(q: Query):
    return q.command


@router.post("/api/security/password")
async def set_password(body: PasswordIn):
    if not verify_password(body.current_password):
        raise HTTPException(403)
    save(body.new_password)


@router.get("/api/tokens")
def list_tokens():
    return []


def sign(secret, body):
    if not secret:
        return None
    return hmac.new(secret.encode(), body, "sha256").hexdigest()


def sign_raw(key, body):
    if not key:
        raise ValueError("empty key")
    return hmac.digest(key, body, "sha256")


def verify_caller(websocket):
    return True


@router.websocket("/ws")
async def screen_socket(websocket):
    if not await ws_terminal_gate(websocket) or not same_origin(websocket):
        return
    await websocket.accept()


@router.websocket("/ws/screen")
async def screen_stream(websocket):
    refuse_other_origin(websocket)
    await websocket.accept()
    if ws_terminal_gate(websocket, label="screen"):
        return
    await websocket.send_text("frame")


PDF_HEADERS = {"Content-Security-Policy": "sandbox; default-src 'none'"}
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
RAW = [(b"x-frame-options", b"DENY"), (b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"same-origin")]
app = FastAPI(title="demo")
app.add_middleware(SecurityHeadersMiddleware)
'''

POSITIVE_WEB_JS = '''\
function render(el, name, row) {
  el.innerHTML = `<b>${name}</b>`; // expect: html-sink-escaped
  el.insertAdjacentHTML("beforeend", `<li>${esc(name)} ${row.label}</li>`); // expect: html-sink-escaped
  el.innerHTML = "<p>" + name; // expect: html-sink-escaped
  el.innerHTML = d.name; // expect: html-sink-escaped
  el.insertAdjacentHTML("beforeend", d.name); // expect: html-sink-escaped
  tooltip.html(d.name); // expect: html-sink-escaped
  tooltip.html(`<b>${d.name}</b>`); // expect: html-sink-escaped
  tooltip.html("<b>" + d.name); // expect: html-sink-escaped
  tooltip.html(d.name + "</b>"); // expect: html-sink-escaped
  document.write(d.name); // expect: html-sink-escaped
  el.outerHTML = `<div>${row.html}</div>`; // expect: html-sink-escaped
}
'''

NEGATIVE_WEB_JS = '''\
function render(el, name, n) {
  el.innerHTML = `<b>${esc(name)}</b> <i>${icon("x")}</i> ${n.toFixed(1)}`;
  el.insertAdjacentHTML("beforeend", `<li>${escapeHtml(name)}</li>`);
  el.innerHTML = "<p>" + esc(name);
  el.innerHTML = d.bodyHtml;
  const shown = esc(d.name);
  el.innerHTML = shown;
  tooltip.text(d.name);
  tooltip.html(esc(d.name));
  tooltip.html("<b>" + esc(d.name));
  preference.write(d.name);
  el.textContent = name;
  el.innerHTML = "";
}
'''

POSITIVE_REMOTE_PY = '''import urllib.request
from urllib.request import urlopen

import httpx
import requests


@router.get("/api/download")
def download(request: Request):
    token = request.query_params.get("token")  # expect: credential-from-url-query
    return token


@router.websocket("/ws/term")
async def term(websocket: WebSocket, auth_token: str | None = None):  # expect: credential-from-url-query
    return auth_token


@router.get("/api/export")
async def export(api_key: str = Query(None)):  # expect: credential-from-url-query
    return api_key


def legacy_view():
    return request.args["access_token"]  # expect: credential-from-url-query


def caller_is_trusted(headers, query_params):
    presented = headers.get("authorization", "")
    if not presented:
        presented = query_params.get("token", "").strip()  # expect: credential-from-url-query
    return presented


def from_request(request):
    params = request.query_params
    return params["api_key"]  # expect: credential-from-url-query


def from_url(url):
    qs = parse_qs(urlsplit(url).query)
    return qs.get("signature", [""])[0]  # expect: credential-from-url-query


def from_dict(request):
    args = dict(request.query_params)
    return args.get("password")  # expect: credential-from-url-query


def check(url, base, body):
    requests.get(url, timeout=5)  # expect: outbound-http-without-safe-helper
    httpx.post(f"{base}/hook", json={})  # expect: outbound-http-without-safe-helper
    requests.request("GET", url, timeout=5)  # expect: outbound-http-without-safe-helper
    urllib.request.urlopen(url, timeout=5)  # expect: outbound-http-without-safe-helper
    urlopen(body.callback_url, timeout=5)  # expect: outbound-http-without-safe-helper
    pooled_request("GET", url, timeout=5)  # expect: outbound-http-without-safe-helper


def follow(session: requests.Session, method, href):
    return session.request(method, href, allow_redirects=False)  # expect: outbound-http-without-safe-helper


def via_clients(url):
    s = requests.Session()
    s.get(url, timeout=5)  # expect: outbound-http-without-safe-helper
    with httpx.Client(follow_redirects=True) as client:
        client.head(url)  # expect: outbound-http-without-safe-helper


async def via_async(url):
    async with httpx.AsyncClient() as http:
        return await http.post(url)  # expect: outbound-http-without-safe-helper


class Resolver:
    def resolve(self, url):
        return self._session.get(url, timeout=5)  # expect: outbound-http-without-safe-helper
'''

NEGATIVE_REMOTE_PY = '''from urllib.request import urlopen

import httpx
import requests

HUB = "http://127.0.0.1:8000/healthz"


@router.get("/api/download")
def download(request: Request):
    page = request.query_params.get("page")
    return page, request.headers.get("authorization")


def paged(request, query_params, settings, config):
    page = query_params.get("page", "1")
    params = request.query_params
    return page, params["cursor"], settings.get("token"), config["api_key"]


@router.websocket("/ws/term")
async def term(websocket: WebSocket, ticket: str = ""):
    return redeem(ticket)


@router.get("/api/export")
async def export(q: str = Query(None), token: str = Header(None)):
    return q, token


def check(session, url):
    requests.get("https://example.invalid/status", timeout=5)
    httpx.get(HUB, timeout=5)
    requests.request("GET", "https://example.invalid", timeout=5)
    urlopen(HUB, timeout=5)
    return safe_outbound.fetch(url), session


def fixed(session: requests.Session, client, cache, url):
    session.get("https://example.invalid/status", timeout=5)
    session.request("GET", HUB, timeout=5)
    s = requests.Session()
    s.get(HUB, timeout=5)
    pooled_request("GET", HUB, timeout=5)
    return client.get(url), cache.get(url), self.settings.get(url)
'''

# File name -> text. Names starting `positive` carry the `expect:` markers.
SAMPLES = {
    "positive_web.py": POSITIVE_WEB_PY,
    "negative_web.py": NEGATIVE_WEB_PY,
    "positive_web.js": POSITIVE_WEB_JS,
    "negative_web.js": NEGATIVE_WEB_JS,
    "positive_remote.py": POSITIVE_REMOTE_PY,
    "negative_remote.py": NEGATIVE_REMOTE_PY,
}
