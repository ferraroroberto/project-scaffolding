"""Positive and negative samples for the security ratchet's rules on internal text, live tokens and remote resources in what the code writes.

Same contract as `tests/unit/ratchets/safety/_web_rule_samples.py`: each positive line carries `expect: <rule>`; every other line, and every
line of a negative sample, must not match. The token is put together here, so no scanner reads one in the tree.
"""

from __future__ import annotations

_TOKEN = "q7Rz" + "41Lm" * 7
_LETTERS = "qRzT" + "LmXw" * 7
_CLOUD_KEY = "AKIA" + "Q7RZ" * 4

POSITIVE_SHOWN_PY = '''\
import logging
import traceback

import streamlit as st

logger = logging.getLogger(__name__)


def answer(work):
    try:
        work()
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}  # expect: exception-text-in-server-error
    except KeyError as exc:
        return {"detail": f"failed: {exc}"}  # expect: exception-text-in-server-error
    except OSError as exc:
        return str(exc)  # expect: exception-text-in-server-error


def page(work):
    try:
        work()
    except ValueError as exc:
        st.error(f"Import failed: {exc}")  # expect: exception-text-in-server-error
        st.code(traceback.format_exc())  # expect: exception-text-in-server-error
        st.sidebar.warning(str(exc))  # expect: exception-text-in-server-error
        st.exception(exc)  # expect: exception-text-in-server-error


def run(conn, sql, query, statement, path, raw_response, llm_response):
    logger.info(sql)  # expect: raw-query-print-log-export
    print("running", query)  # expect: raw-query-print-log-export
    conn.execute(query)
    st.code(statement)  # expect: raw-query-print-log-export
    path.write_text(sql)  # expect: raw-query-print-log-export
    logger.debug(f"statement: {statement}")  # expect: raw-query-print-log-export
    logger.info(raw_response)  # expect: secret-in-log
    logger.warning("bad reply: %s", llm_response.text)  # expect: secret-in-log
'''

NEGATIVE_SHOWN_PY = '''\
import logging

import streamlit as st

from src.safe_files.safe_redact import error_reply

logger = logging.getLogger(__name__)


def answer(work):
    try:
        work()
    except ValueError as exc:
        return {"error": error_reply(exc, "import failed", logger)}
    except KeyError as exc:
        logger.error("no key: %s", exc)
        return {"error": "import failed", "kind": type(exc).__name__}
    except OSError as exc:
        return {"error": "import failed", "code": exc.errno}


def page(work, message):
    try:
        work()
    except ValueError as exc:
        st.error(error_reply(exc, "Import failed", logger))
    st.error(f"Import failed: {message}")


def run(conn, sql, query, llm_response):
    rows = conn.execute(sql).fetchall()
    logger.info("BigQuery query took 3 s, %d rows", len(rows))
    print("the statement ran", len(sql))
    logger.info("reply of %d characters from %s", len(llm_response.text), llm_response.model)


def search(query):
    logger.info("search for %s", query)
'''

POSITIVE_SAVED_HTML = f'''\
<input type="hidden" name="csrf_token" value="{_TOKEN}"> <!-- expect: live-looking-fixture-token -->
<meta content="{_TOKEN}" name="authenticity_token"> <!-- expect: live-looking-fixture-token -->
<input type="hidden" name="csrf_token" value="{_LETTERS}"> <!-- expect: live-looking-fixture-token -->
<input placeholder="Search"><input type="hidden" name="csrf_token" value="{_TOKEN}"> <!-- expect: live-looking-fixture-token -->
'''

NEGATIVE_SAVED_HTML = '''\
<input type="hidden" name="csrf_token" value="SYNTHETIC-0000000000000000000000">
<input type="hidden" name="csrf_token" value="{{ csrf_token_for_this_form_1 }}">
<input type="hidden" name="page" value="0123456789012345678901234567">
<input type="hidden" name="csrf_token" value="Session0000-SYNTHETIC-000000000001">
<input type="hidden" name="csrf_token" value="the_token_the_form_sends_back">
'''

POSITIVE_CLOUD_KEY_PY = f'''\
import boto3

SECRET = "{_TOKEN}"


def clients(session, region):
    boto3.client("s3", aws_access_key_id="{_CLOUD_KEY}", region_name=region)  # expect: cloud-credential-literal
    boto3.session.Session(aws_secret_access_key=SECRET)  # expect: cloud-credential-literal
    session.resource("s3", aws_session_token="{_TOKEN}")  # expect: cloud-credential-literal
    return dict(aws_secret_access_key="{_TOKEN}")  # expect: cloud-credential-literal
'''

NEGATIVE_CLOUD_KEY_PY = '''\
import os

import boto3


def clients(settings, key):
    boto3.client("s3")
    boto3.client("s3", aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"], aws_secret_access_key=key)
    boto3.client("s3", aws_access_key_id=settings.key_id, aws_session_token="")
    boto3.client("s3", aws_access_key_id="testing", aws_secret_access_key="SYNTHETIC-0000000000")
    return boto3.client("s3", region_name="eu-west-1")
'''

POSITIVE_REMOTE_PAGE_PY = '''\
CDN_URL = "https://cdn.example.invalid/chart.js"


def page(cdn_url):
    head = '<script src="https://cdn.example.invalid/chart.js"></script>'  # expect: generated-remote-resource-integrity
    head += f'<script src="{cdn_url}"></script>'  # expect: generated-remote-resource-integrity
    head += '<link rel="stylesheet" href="https://cdn.example.invalid/a.css">'  # expect: generated-remote-resource-integrity
    return head
'''

NEGATIVE_REMOTE_PAGE_PY = '''\
def page(name, digest):
    head = '<script src="/static/chart.js"></script>'
    head += f'<img src="{name}">'
    head += '<img src="https://cdn.example.invalid/a.png">'
    head += "<iframe src='https://video.example.invalid/1'></iframe>"  # neither tag can carry an integrity value
    head += '<a href="https://example.invalid/">home</a>'


def pinned(digest):
    return (
        '<script src="https://cdn.example.invalid/chart.js" '
        f'integrity="{digest}" crossorigin="anonymous"></script>')
'''

POSITIVE_REMOTE_PAGE_JS = '''\
export function load(cdnUrl) {
  const script = document.createElement("script");
  script.src = "https://cdn.example.invalid/chart.js"; // expect: generated-remote-resource-integrity



  script.setAttribute("src", cdnUrl); // expect: generated-remote-resource-integrity
}
'''

NEGATIVE_REMOTE_PAGE_JS = '''\
export function load(cdnUrl, photo) {
  const script = document.createElement("script");
  script.src = cdnUrl;
  script.integrity = DIGEST;
  const picture = document.createElement("img");



  picture.src = photo.url;
  const frame = document.createElement('iframe');
  frame.src = `https://video.example.invalid/embed/${id}`;
  script.src = "/static/chart.js";
}
'''

SAMPLES = {
    "positive_cloud_key.py": POSITIVE_CLOUD_KEY_PY,
    "negative_cloud_key.py": NEGATIVE_CLOUD_KEY_PY,
    "positive_shown.py": POSITIVE_SHOWN_PY,
    "negative_shown.py": NEGATIVE_SHOWN_PY,
    "positive_saved.html": POSITIVE_SAVED_HTML,
    "negative_saved.html": NEGATIVE_SAVED_HTML,
    "positive_remote_page.py": POSITIVE_REMOTE_PAGE_PY,
    "negative_remote_page.py": NEGATIVE_REMOTE_PAGE_PY,
    "positive_remote_page.js": POSITIVE_REMOTE_PAGE_JS,
    "negative_remote_page.js": NEGATIVE_REMOTE_PAGE_JS,
}
