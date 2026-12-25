"""Positive and negative samples for the security ratchet's redaction and escaping rules.

Same contract as `tests/unit/ratchets/safety/_web_rule_samples.py`: each positive line carries `expect: <rule>`; every other line, and every
line of a negative sample, must not match.
"""

from __future__ import annotations

POSITIVE_LOG_PY = '''\
import logging
import os

logger = logging.getLogger(__name__)


def sign_in(user, password, settings, self):
    logger.info("sign in %s %s", user, password)  # expect: secret-in-log
    logger.debug(f"trying {settings.api_key}")  # expect: secret-in-log
    logging.warning("key " + settings["client_secret"])  # expect: secret-in-log
    self.logger.error("refused {}".format(self.access_token))  # expect: secret-in-log
    logging.getLogger("app").info("key %s", os.environ["SERVICE_API_KEY"])  # expect: secret-in-log
    logger.log(10, "sent", extra={"token": settings.get("token")})  # expect: secret-in-log
    line = f"using {password}"
    logger.info(line)  # expect: secret-in-log
    address = append_auth_token(settings.url, password)
    logger.info("open %s", address)  # expect: secret-in-log
    logger.info("using %s", str(password))  # expect: secret-in-log
    logger.info("using %s", redact(password))  # expect: secret-in-log
'''

NEGATIVE_LOG_PY = '''\
import logging

from src.safe_files import safe_redact
from src.safe_files.safe_redact import masked, redact

logger = logging.getLogger(__name__)


def sign_in(user, password, token, settings, client, usage):
    logger.info("sign in %s, password %s", user, masked(password))
    logger.info(f"token {safe_redact.masked(token)}")
    logger.info("token is not set")
    logger.info("the field %s is empty", "token")
    logger.info("a token of %d characters ends %s", len(token), token[-4:])
    logger.info(f"token {'sent' if token is not None else 'not sent'}")
    logger.info("token %s of %s", token.id, usage.max_tokens)
    logger.info("tokens %s", usage.total_tokens)
    record, raw = mint_token(user)
    logger.info("minted %s", record["id"])
    account, password = load_credentials()
    logger.info("signing in as %s", account)
    answer = client.get("https://api.example.invalid", headers={"Authorization": token})
    logger.info("answered %s", answer.status_code)
    try:
        client.check(password)
    except ValueError as exc:
        logger.error("refused: %s", redact(exc))
    client.log_in(password)
    settings.save("password", password)
'''

POSITIVE_ERRORS_PY = '''\
import traceback
from http import HTTPStatus

from fastapi import APIRouter, FastAPI, HTTPException, status
from fastapi.responses import JSONResponse, PlainTextResponse
from flask import Flask, abort, jsonify

router = APIRouter()
flask_app = Flask(__name__)


@router.get("/a")
def read(name):
    try:
        return load(name)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc  # expect: exception-text-in-server-error
    except KeyError as exc:
        raise HTTPException(502, f"upstream failed: {exc}")  # expect: exception-text-in-server-error
    except TypeError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, exc.args[0])  # expect: exception-text-in-server-error
    except ValueError as exc:
        message = "failed: " + repr(exc)
        return JSONResponse({"error": message}, status_code=500)  # expect: exception-text-in-server-error
    except Exception:
        return PlainTextResponse(traceback.format_exc(), HTTPStatus.INTERNAL_SERVER_ERROR)  # expect: exception-text-in-server-error


@flask_app.route("/b")
def flask_read():
    try:
        return load("b")
    except OSError as exc:
        return jsonify(error=str(exc)), 500  # expect: exception-text-in-server-error
    except KeyError as exc:
        return {"error": str(exc)}, 503, {"Retry-After": "5"}  # expect: exception-text-in-server-error
    except ValueError as exc:
        abort(500, description=str(exc))  # expect: exception-text-in-server-error
    except PermissionError as exc:
        abort(500, description=exc.strerror or str(exc))  # expect: exception-text-in-server-error


def handlers(target: FastAPI):
    @target.exception_handler(Exception)
    async def failed(request, exc):
        return JSONResponse(status_code=500, content={"detail": str(exc)})  # expect: exception-text-in-server-error
'''

NEGATIVE_ERRORS_PY = '''\
import logging

from fastapi import APIRouter, FastAPI, HTTPException, status
from fastapi.responses import JSONResponse
from flask import Flask, jsonify

from src.safe_files import safe_redact
from src.safe_files.safe_redact import redact, error_reply

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/a")
def read(name):
    try:
        return load(name)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=error_reply(exc, "the file could not be read", logger)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=502, detail=f"upstream failed: {redact(exc)}") from exc
    except TypeError as exc:
        return JSONResponse({"error": safe_redact.error_reply(exc, "failed", logger)}, status_code=500)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"not found: {exc}")
    except RuntimeError as exc:
        logger.error("failed: %s", exc)
        raise HTTPException(status_code=500, detail="failed") from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=type(exc).__name__) from exc


def flask_read():
    try:
        return load("b")
    except ValueError as exc:
        return jsonify(error=str(exc)), 422
    except OSError as exc:
        return jsonify(error="failed", code=exc.errno), 500
    except PermissionError as exc:
        abort(500, description="not saved: " + (exc.strerror or "refused"))


def handlers(target: FastAPI):
    @target.exception_handler(ValueError)
    async def refused(request, exc):
        return JSONResponse(status_code=422, content={"detail": str(exc)})
'''

POSITIVE_HTML_PY = '''\
import markupsafe
from email.mime.text import MIMEText
from fastapi.responses import HTMLResponse, Response
from markupsafe import Markup


def page(name, item, rows, message):
    HTMLResponse(f"<h1>{name}</h1>")  # expect: html-built-from-unescaped-value
    HTMLResponse("<h1>" + item.title + "</h1>")  # expect: html-built-from-unescaped-value
    HTMLResponse(content="<h1>%s</h1>" % name)  # expect: html-built-from-unescaped-value
    Response("<h1>{}</h1>".format(item["title"]), media_type="text/html")  # expect: html-built-from-unescaped-value
    body = f"<p>{item.text}</p>"
    HTMLResponse(f"<main>{body}</main>")  # expect: html-built-from-unescaped-value
    cells = []
    for row in rows:
        cells.append(f"<li>{row}</li>")
    HTMLResponse("".join(cells))  # expect: html-built-from-unescaped-value
    listed = "".join(cells)
    HTMLResponse(f"<ul>{listed}</ul>")  # expect: html-built-from-unescaped-value
    HTMLResponse("".join(f"<li>{row}</li>" for row in rows))  # expect: html-built-from-unescaped-value
    Markup(f"<b>{name}</b>")  # expect: html-built-from-unescaped-value
    markupsafe.Markup("<b>%s</b>" % name)  # expect: html-built-from-unescaped-value
    Markup(name)  # expect: html-built-from-unescaped-value
    MIMEText(f"<p>{name}</p>", "html")  # expect: html-built-from-unescaped-value
    message.add_alternative(f"<p>{name}</p>", subtype="html")  # expect: html-built-from-unescaped-value


def links(url, item):
    first = f'<a href="{url}">open</a>'  # expect: html-link-without-scheme-check
    second = f'<a href="{html.escape(item.url)}">open</a>'  # expect: html-link-without-scheme-check
    third = '<a href="' + escape_html(url) + '">open</a>'  # expect: html-link-without-scheme-check
    fourth = f'<a href="{safe_url(url)}" target="_blank">open</a>'  # expect: blank-target-without-rel
    return first, second, third, fourth
'''

NEGATIVE_HTML_PY = '''\
import html
import markupsafe
from email.mime.text import MIMEText
from fastapi.responses import HTMLResponse, JSONResponse
from markupsafe import Markup

from src.safe_files import safe_markup
from src.safe_files.safe_markup import escape_html, external_link, safe_url


def page(name, item, rows, message, page_html, url):
    HTMLResponse("<h1>static</h1>")
    HTMLResponse(f"<h1>{escape_html(name)}</h1>")
    HTMLResponse("<h1>" + safe_markup.escape_html(item.title) + "</h1>")
    HTMLResponse(f"<h1>{html.escape(name)}</h1><style>{STYLE}</style>")
    title = escape_html(item.title)
    count = len(rows)
    HTMLResponse(f"<h1>{title}</h1>{count}")
    body = f"<p>{escape_html(item.text)}</p>"
    HTMLResponse(f"<main>{body}</main>")
    HTMLResponse(page_html)
    HTMLResponse("".join(f"<li>{escape_html(row)}</li>" for row in rows))
    Markup("<b>{}</b>").format(name)
    Markup("<b>%s</b>") % name
    Markup("&nbsp;")
    MIMEText(f"<p>{escape_html(name)}</p>", "html")
    MIMEText(f"Hello {name}", "plain")
    message.set_content(f"Hello {name}")
    message.add_alternative(f"<p>{escape_html(name)}</p>", subtype="html")
    JSONResponse({"title": f"Hello {name}"})
    link = f'<a href="{safe_url(url)}" target="_blank" rel="noopener noreferrer">open</a>'
    preload = f'<link rel="modulepreload" href="{url}">'
    return external_link(url, name), link, preload, f'<a href="/items/{item.id}">', f'<a href="{HOME_URL}">'
'''

POSITIVE_LINKS_JS = '''\
function row(item, a, el) {
  a.href = item.url; // expect: dom-link-without-scheme-check
  a.setAttribute('href', item.links[0]); // expect: dom-link-without-scheme-check
  const link = `<a class="x" href="${esc(item.url)}">open</a>`; // expect: html-link-without-scheme-check
  const other = '<a href="' + escapeHtml(item.url) + '">open</a>'; // expect: html-link-without-scheme-check
  const blank = '<a target="_blank" rel="nofollow" href="/help">help</a>'; // expect: blank-target-without-rel
  a.target = '_blank'; // expect: dom-blank-target-without-rel
  el.setAttribute('target', '_blank'); // expect: dom-blank-target-without-rel
  return [link, other, blank];
}
'''

NEGATIVE_LINKS_JS = '''\
import { esc, safeUrl } from './_vendored/data/safe-link/safe-link.js';

const HELP_URL = 'https://help.example.invalid/';

function row(item, a, b, blob) {
  a.href = safeUrl(item.url);
  a.setAttribute('href', safeUrl(item.url));
  a.href = '/items/' + item.id;
  a.href = HELP_URL;
  a.href = window.location.href;
  a.target = '_blank';
  a.rel = 'noopener noreferrer';
  b.setAttribute('target', '_blank');
  b.setAttribute('rel', 'noopener noreferrer');
  sheetLink.target = '_blank';
  sheetLink.rel = 'noopener';
  const url = URL.createObjectURL(blob);
  a.href = url;
  const own = `/items/${item.id}`;
  b.href = own;
  const run = '/runs/' + encodeURIComponent(item.id) + '/files/' + encodeURIComponent(item.name);
  b.href = run;
  const sheet = document.createElement('link');
  sheet.href = item.path;
  const checked = safeUrl(item.url);
  b.href = checked;
  return `<a href="${esc(safeUrl(item.url))}" target="_blank" rel="noopener noreferrer">open</a>`
    + '<a href="' + esc(safeUrl(item.url)) + '">open</a>' + `<a href="#${item.id}">`;
}
'''

POSITIVE_BLANK_HTML = '''\
<a href="/help" target="_blank">Help</a> <!-- expect: blank-target-without-rel -->
<a href="/help" rel="nofollow" target=_blank>Help</a> <!-- expect: blank-target-without-rel -->
'''

NEGATIVE_BLANK_HTML = '''\
<a href="/help" target="_blank" rel="noopener noreferrer">Help</a>
<a href="/help"
   target="_blank"
   rel="noreferrer">Help</a>
<a href="/help" target="_blank" rel="noopener">Help</a>
<a href="/help">Help</a>
'''

# File name -> text. Names starting `positive` carry the `expect:` markers.
SAMPLES = {
    "positive_log.py": POSITIVE_LOG_PY,
    "negative_log.py": NEGATIVE_LOG_PY,
    "positive_errors.py": POSITIVE_ERRORS_PY,
    "negative_errors.py": NEGATIVE_ERRORS_PY,
    "positive_html.py": POSITIVE_HTML_PY,
    "negative_html.py": NEGATIVE_HTML_PY,
    "positive_links.js": POSITIVE_LINKS_JS,
    "negative_links.js": NEGATIVE_LINKS_JS,
    "positive_blank.html": POSITIVE_BLANK_HTML,
    "negative_blank.html": NEGATIVE_BLANK_HTML,
}
