"""Positive and negative samples for the security ratchet's TLS, browser navigation, aiohttp and loader rules.

Same contract as `tests/unit/ratchets/safety/_web_rule_samples.py`: each positive line carries `expect: <rule>`; every other line, and every
line of a negative sample, must not match. `MARSHAL_PY` is read by ruff's own code instead of a Semgrep rule.
"""

from __future__ import annotations

POSITIVE_TRANSPORT_PY = '''\
import os
import ssl

import aiohttp
import httpx
import requests
import urllib3


class Client:
    def __init__(self):
        self._session = requests.Session()
        self._session.verify = False  # expect: tls-verify-off


def plain_session():
    s = requests.Session()
    s.verify = False  # expect: tls-verify-off
    return s


def both_lines():
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # expect: tls-verify-off
    return context


def one_line(context):
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # expect: tls-verify-off


def host_name_only(context):
    context.check_hostname = False  # expect: tls-verify-off


def pool():
    urllib3.PoolManager(cert_reqs="CERT_NONE")  # expect: tls-verify-off
    urllib3.PoolManager(cert_reqs=ssl.CERT_NONE)  # expect: tls-verify-off
    mode = ssl.CERT_NONE  # expect: tls-verify-off
    options = {"timeout": 5, "cert_reqs": ssl.CERT_NONE}  # expect: tls-verify-off


def start_node(env):
    env["NODE_TLS_REJECT_UNAUTHORIZED"] = "0"  # expect: tls-verify-off
    run(["node", "x.js"], env={**os.environ, "NODE_TLS_REJECT_UNAUTHORIZED": "0"})  # expect: tls-verify-off


def browser_context(browser):
    options = {
        "locale": "en",
        "ignore_https_errors": True,  # expect: browser-ignores-tls-errors
    }
    browser.new_context(**options)
    return browser.new_context(ignore_https_errors=True, locale="en")  # expect: browser-ignores-tls-errors


requests.Session.request = patched  # expect: http-client-patched-globally
requests.sessions.Session.send = patched  # expect: http-client-patched-globally
setattr(requests.Session, "request", patched)  # expect: http-client-patched-globally
httpx.Client.send = patched  # expect: http-client-patched-globally
requests.get = patched  # expect: http-client-patched-globally


def send_credentials(session, key, token):
    session.get("https://example.invalid/v1", params={"q": "x", "api_key": key})  # expect: credential-sent-in-url-query
    query = {"access_token": token}  # expect: credential-sent-in-url-query
    session.get("https://example.invalid/v1", params=query)
    session.get("https://example.invalid/v1", params={**query, "sig": key})  # expect: credential-sent-in-url-query
    return f"https://example.invalid/feed?page=1&token={token}"  # expect: credential-sent-in-url-query


def scrape(page, driver, link, base):
    page.goto(link)  # expect: browser-opens-unchecked-url
    page.goto(f"{base}/login", timeout=1000)  # expect: browser-opens-unchecked-url
    page.goto(f"https://{link}/login")  # expect: browser-opens-unchecked-url
    driver.get(link)  # expect: browser-opens-unchecked-url
    page.goto(request.args.url)  # expect: browser-opens-unchecked-url


class Reader:
    async def read(self, link):
        await self._page.goto(link)  # expect: browser-opens-unchecked-url


async def via_aiohttp(url):
    async with aiohttp.ClientSession() as http:
        await http.get(url)  # expect: outbound-http-without-safe-helper
        async with http.post(url) as reply:  # expect: outbound-http-without-safe-helper
            await reply.read()
    async with aiohttp.request("GET", url) as reply:  # expect: outbound-http-without-safe-helper
        return await reply.read()


async def via_aiohttp_parameter(http: aiohttp.ClientSession, url):
    return await http.request("GET", url)  # expect: outbound-http-without-safe-helper
'''

NEGATIVE_TRANSPORT_PY = '''\
import os
import ssl

import aiohttp
import requests
import urllib3

START_PAGE = "https://example.invalid/start"


class Client:
    def __init__(self, ca_file):
        self._session = requests.Session()
        self._session.verify = ca_file


def options(args):
    args.verify = False
    args.dry_run = False


def private_ca(ca_file):
    context = ssl.create_default_context(cafile=ca_file)
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED
    required = {"cert_reqs": ssl.CERT_REQUIRED}
    names = {ssl.CERT_NONE: "off"}
    return context, required, names, context.verify_mode == ssl.CERT_NONE


def pool():
    return urllib3.PoolManager(cert_reqs="CERT_REQUIRED")


def start_node(env):
    env["NODE_TLS_REJECT_UNAUTHORIZED"] = "1"
    run(["node", "x.js"], env={**os.environ, "NODE_EXTRA_CA_CERTS": "ca.pem"})


def browser_context(browser):
    return browser.new_context(ignore_https_errors=False, locale="en")


class RetrySession(requests.Session):
    def request(self, *args, **kwargs):
        return super().request(*args, **kwargs)


def one_session(adapter):
    session = requests.Session()
    session.mount("https://", adapter)
    session.request_count = 0
    return session


def send(session, token, cursor):
    session.get("https://example.invalid/v1", headers={"Authorization": f"Bearer {token}"})
    session.get("https://example.invalid/v1", params={"page_token": cursor, "nextPageToken": cursor, "max_tokens": 5})
    session.post("https://example.invalid/v1", json={"token": token})
    query = {"page": cursor}
    session.get("https://example.invalid/v1", params=query)
    # a comment about https://example.invalid/?token={token} is not a URL
    return f"https://example.invalid/feed?page={cursor}&page_token={cursor}"


def scrape(page, driver, handle, report, link, cache, args):
    page.goto(args.url, timeout=1000)
    page.goto("https://example.invalid/login")
    page.goto(START_PAGE, timeout=1000)
    page.goto(f"{START_PAGE}/{handle}")
    page.goto(f"https://example.invalid/{handle}")
    page.goto(report.as_uri())
    driver.get(START_PAGE)
    safe_outbound.check_url(link)
    page.goto(link)
    return cache.get(link)


class Slides:
    def jump(self, target):
        self.goto(target)
        self.hub.goto(target)


async def fixed_host():
    async with aiohttp.ClientSession() as http:
        return await http.get("https://example.invalid/status")
'''

POSITIVE_TRANSPORT_JS = '''\
const agent = new https.Agent({ keepAlive: true, rejectUnauthorized: false }); // expect: node-tls-verify-off
options.rejectUnauthorized = false; // expect: node-tls-verify-off
process.env.NODE_TLS_REJECT_UNAUTHORIZED = "0"; // expect: node-tls-verify-off
process.env["NODE_TLS_REJECT_UNAUTHORIZED"] = 0; // expect: node-tls-verify-off
spawn("node", ["x.js"], { env: { ...process.env, NODE_TLS_REJECT_UNAUTHORIZED: "0" } }); // expect: node-tls-verify-off
const context = await browser.newContext({ ignoreHTTPSErrors: true }); // expect: node-browser-ignores-tls-errors
await page.goto(link); // expect: browser-opens-unchecked-url
await page.goto(`https://${host}/login`); // expect: browser-opens-unchecked-url
'''

NEGATIVE_TRANSPORT_JS = '''\
const agent = new https.Agent({ ca, rejectUnauthorized: true });
process.env.NODE_EXTRA_CA_CERTS = "ca.pem";
const context = await browser.newContext({ ignoreHTTPSErrors: false });
await page.goto("https://example.invalid/login");
await page.goto(START_PAGE);
await page.goto(`https://example.invalid/${handle}`);
await page.goto(`${START_PAGE}/${handle}`);
router.goto(target);
'''

POSITIVE_LOADERS_PY = '''\
import cloudpickle
import numpy as np
import torch
from transformers import AutoModel


def load(path, raw):
    cloudpickle.loads(raw)  # expect: cloudpickle-load
    cloudpickle.load(path)  # expect: cloudpickle-load
    torch.load(path)  # expect: torch-load-without-weights-only
    torch.load(path, map_location="cpu", weights_only=False)  # expect: torch-load-without-weights-only
    np.load(path, allow_pickle=True)  # expect: numpy-allow-pickle
    options = {"trust_remote_code": True}  # expect: model-trusts-remote-code
    AutoModel.from_pretrained("example/model", **options)
    more = {**options, "trust_remote_code": True}  # expect: model-trusts-remote-code
    AutoModel.from_pretrained("example/model", **more)
    return AutoModel.from_pretrained("example/model", trust_remote_code=True)  # expect: model-trusts-remote-code
'''

NEGATIVE_LOADERS_PY = '''\
import json

import cloudpickle
import numpy as np
import torch
from transformers import AutoModel


def load(path, raw, model):
    cloudpickle.dumps(model)
    torch.load(path, map_location="cpu", weights_only=True)
    np.load(path)
    np.load(path, allow_pickle=False)
    AutoModel.from_pretrained("example/model", trust_remote_code=False)
    return json.loads(raw)
'''

# `S302` in the ratchet's ruff codes: vulnerable text, then safe text.
MARSHAL_PY = ("import marshal\n\n\ndef load(raw):\n    return marshal.loads(raw)\n",
              "import marshal\n\n\ndef dump(value):\n    return marshal.dumps(value)\n")

# File name -> text. Names starting `positive` carry the `expect:` markers.
SAMPLES = {
    "positive_transport.py": POSITIVE_TRANSPORT_PY,
    "negative_transport.py": NEGATIVE_TRANSPORT_PY,
    "positive_transport.js": POSITIVE_TRANSPORT_JS,
    "negative_transport.js": NEGATIVE_TRANSPORT_JS,
    "positive_loaders.py": POSITIVE_LOADERS_PY,
    "negative_loaders.py": NEGATIVE_LOADERS_PY,
}
