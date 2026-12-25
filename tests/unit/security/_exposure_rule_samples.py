"""Positive and negative samples for the security ratchet's exposure, injection and configuration rules.

Same contract as `tests/unit/ratchets/safety/_web_rule_samples.py`: each positive line carries `expect: <rule>`; every other line, and every
line of a negative sample, must not match. The Streamlit settings are read from TOML, not by Semgrep, and are tested in
`test_streamlit_config.py`.
"""

from __future__ import annotations

POSITIVE_EXPOSURE_PY = '''\
import ipaddress

from fastapi import APIRouter, WebSocket

router = APIRouter()


def admits(request, trusted):
    if request.headers.get("X-Forwarded-For") != "192.0.2.10":  # expect: access-by-forwarded-address
        return False
    client = request.headers.get("x-real-ip", "").strip()
    if client in trusted:  # expect: access-by-forwarded-address
        return True
    first = request.headers["X-Forwarded-For"].split(",")[0]
    if ipaddress.ip_address(first).is_private:  # expect: access-by-forwarded-address
        return True
    return is_loopback_host(first)  # expect: access-by-forwarded-address


@router.websocket("/feed")
async def feed(websocket: WebSocket):
    require_session(websocket)
    # the origin is not looked at here
    await websocket.accept()  # expect: ws-origin-unchecked
    await websocket.send_text("hello")


@router.websocket("/late")
async def late(websocket: WebSocket):
    require_session(websocket)
    await websocket.accept()  # expect: ws-origin-unchecked
    await websocket.send_text("hello")
    check_origin(websocket)
'''

NEGATIVE_EXPOSURE_PY = '''\
import logging

from fastapi import APIRouter, Depends, WebSocket

router = APIRouter()


def admits(request, trusted):
    forwarded = request.headers.get("X-Forwarded-For")
    logging.info("forwarded for %s", forwarded)
    if forwarded:
        return False
    if request.headers.get("X-Real-IP", "") != "":
        return False
    if request.headers.get("Accept") == "text/html":
        return False
    return request.client.host in trusted


@router.websocket("/feed")
async def feed(websocket: WebSocket):
    require_session(websocket)
    if websocket.headers.get("origin") != "https://app.example.invalid":
        await websocket.close(code=4403)
        return
    await websocket.accept()
    await websocket.send_text("hello")


@router.websocket("/closed-with-a-reason")
async def closed_with_a_reason(websocket: WebSocket):
    require_session(websocket)
    await websocket.accept()
    if not same_origin(websocket):
        await websocket.close(code=4403)
        return
    await websocket.send_text("hello")


@router.websocket("/declared", dependencies=[Depends(require_same_origin)])
async def declared(websocket: WebSocket):
    require_session(websocket)
    await websocket.accept()


async def client(websocket):
    await websocket.accept()
'''

POSITIVE_INJECTION_PY = '''\
import asyncio
import importlib
import shutil
import subprocess


def query(conn, user, table, limit):
    sql = f"SELECT * FROM t WHERE name = '{user}'"
    conn.execute(sql)  # expect: sql-variable-built-from-values
    text = "SELECT * FROM t"
    if limit:
        text += f" LIMIT {limit}"
    conn.execute(text)  # expect: sql-variable-built-from-values
    joined = "SELECT * FROM " + table
    conn.executemany(joined, [])  # expect: sql-variable-built-from-values
    percent = "SELECT * FROM t WHERE id = %s" % user
    conn.execute(percent)  # expect: sql-variable-built-from-values
    partly = f"SELECT * FROM t WHERE name = '{user}' LIMIT {int(limit)}"
    conn.execute(partly)  # expect: sql-variable-built-from-values
    formatted = "SELECT * FROM t WHERE id = {}".format(user)
    rows = conn.execute(formatted).fetchall()  # expect: sql-variable-built-from-values
    mixed = f"SELECT * FROM {quote_identifier(table)} WHERE name = '{user}'"
    conn.execute(mixed)  # expect: sql-variable-built-from-values
    return rows


async def shells(name, command, powershell):
    subprocess.run(["bash", "-c", f"ls {name}"], check=True)  # expect: shell-command-from-data
    subprocess.run(["/bin/sh", "-lc", command], check=True)  # expect: shell-command-from-data
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", "Get-Item " + name])  # expect: shell-command-from-data
    subprocess.run([powershell, "-Command", command])  # expect: shell-command-from-data
    subprocess.run([shutil.which("bash"), "-c", command])  # expect: shell-command-from-data
    subprocess.run(["cmd", "/c", command])  # expect: shell-command-from-data
    argv = ["ssh", "host", "bash", "-c", command]  # expect: shell-command-from-data
    subprocess.run(argv)
    await asyncio.create_subprocess_exec("bash", "-c", command)  # expect: shell-command-from-data


def plugins(name, settings):
    importlib.import_module(name)  # expect: dynamic-import-of-variable
    importlib.import_module(f"plugins.{name}")  # expect: dynamic-import-of-variable
    return __import__(settings["module"])  # expect: dynamic-import-of-variable
'''

NEGATIVE_INJECTION_PY = '''\
import asyncio
import importlib
import shlex
import subprocess

PLUGINS = {"csv": "plugins.csv", "json": "plugins.json"}
NAMES = ("plugins.csv", "plugins.json")
SCRIPT = "ls -l"
TABLE = "t"
_SCHEMA = f"CREATE TABLE {TABLE} (id INTEGER)"


def query(conn, user, ids, cols, table, limit):
    sql = "SELECT * FROM t WHERE name = ?"
    conn.execute(sql, (user,))
    capped = "SELECT * FROM t"
    capped += f" LIMIT {int(limit)}"
    conn.execute(capped)
    conn.execute(f"SELECT * FROM t LIMIT {int(limit)}")
    placeholders = ",".join("?" * len(ids))
    many = f"SELECT * FROM t WHERE id IN ({placeholders})"
    conn.execute(many, ids)
    wide = f"SELECT {cols} FROM {quote_identifier(table)}"
    wide += " WHERE id = ?"
    conn.execute(wide, (user,))
    conditions = ["name = ?", "id = ?"]
    both = f"SELECT * FROM t WHERE {' AND '.join(conditions)}"
    conn.execute(both, (user, 1))
    conn.executescript(_SCHEMA)
    label = f"query for {user}"
    conn.execute(sql, (label,))
    return label


async def shells(name, args):
    subprocess.run(["bash", "-c", "ls -l"], check=True)
    subprocess.run(["bash", "-c", SCRIPT], check=True)
    subprocess.run(["bash", "-c", "ls -- $1", "bash", name], check=True)
    subprocess.run(["bash", "-c", shlex.join(args)], check=True)
    subprocess.run(["bash", "-c", f"ls {shlex.quote(name)}"], check=True)
    subprocess.run(["bash", "script.sh", name], check=True)
    subprocess.run(["cmd", "/c", str(args.batch_file), "--quiet"], check=True)
    subprocess.run(["powershell", "-File", "run.ps1", name], check=True)
    subprocess.run(["git", "-c", f"user.name={name}", "commit"], check=True)
    subprocess.run(["python", "-c", name], check=True)
    await asyncio.create_subprocess_exec("bash", "script.sh", name)


def plugins(name):
    importlib.import_module("plugins.csv")
    importlib.import_module(PLUGINS[name])
    importlib.import_module(f"{__package__}.{name}")
    for each in NAMES:
        importlib.import_module(each)
    for each in ("plugins.csv", "plugins.json"):
        importlib.import_module(each)
    if name not in NAMES:
        raise ValueError(name)
    return importlib.import_module(name)
'''

POSITIVE_CONFIG_PY = '''\
import argparse
import json
import sys

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from pydantic_settings import BaseSettings, SettingsConfigDict

router = APIRouter()


class ServerConfig(BaseModel):  # expect: config-model-accepts-unknown-keys
    port: int = 0


class OpenSettings(BaseModel):  # expect: config-model-accepts-unknown-keys
    model_config = ConfigDict(extra="allow")
    port: int = 0


class EnvSettings(BaseSettings):  # expect: config-model-accepts-unknown-keys
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    port: int = 0


@router.post("/run/{action}")
def run_action(action: str):
    return getattr(service, action)()  # expect: getattr-dispatch-from-input


@router.post("/call")
async def call(request):
    limit_body(request)
    body = await request.json()
    method = getattr(service, body["method"], None)  # expect: getattr-dispatch-from-input
    return method()


def on_message(raw):
    message = json.loads(raw)
    name = message.get("op")
    getattr(service, name)(message)  # expect: getattr-dispatch-from-input


def main():
    args = argparse.ArgumentParser().parse_args()
    getattr(service, args.command)()  # expect: getattr-dispatch-from-input
    getattr(service, sys.argv[1])()  # expect: getattr-dispatch-from-input
'''

NEGATIVE_CONFIG_PY = '''\
import json

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from pydantic_settings import BaseSettings, SettingsConfigDict

router = APIRouter()
ACTIONS = ("start", "stop")


class ServerConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    port: int = 0


class KeywordConfig(BaseModel, extra="forbid"):
    port: int = 0


class DictConfig(BaseModel):
    """Read from a file."""
    port: int = 0
    model_config = {"extra": "forbid"}


class OldConfig(BaseModel):
    port: int = 0

    class Config:
        extra = "forbid"


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")
    port: int = 0


class Reply(BaseModel):
    text: str = ""


@router.post("/run/{action}")
def run_action(action: str):
    if action not in ACTIONS:
        raise ValueError(action)
    return getattr(service, action)()


@router.post("/prefixed/{action}")
def prefixed(action: str):
    return getattr(service, f"handle_{action}")()


@router.post("/read/{field}")
def read_field(field: str):
    return {"value": getattr(record, field, None)}


def on_message(raw):
    message = json.loads(raw)
    HANDLERS[message["op"]](message)


def each_step(steps):
    for step in steps:
        getattr(service, step.name)()
'''

# File name -> text. Names starting `positive` carry the `expect:` markers.
SAMPLES = {
    "positive_exposure.py": POSITIVE_EXPOSURE_PY,
    "negative_exposure.py": NEGATIVE_EXPOSURE_PY,
    "positive_injection.py": POSITIVE_INJECTION_PY,
    "negative_injection.py": NEGATIVE_INJECTION_PY,
    "positive_config.py": POSITIVE_CONFIG_PY,
    "negative_config.py": NEGATIVE_CONFIG_PY,
}
