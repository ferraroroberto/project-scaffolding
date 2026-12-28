"""Positive and negative samples for the security ratchet's AI trust and resource limit rules.

Same contract as `tests/unit/ratchets/safety/_web_rule_samples.py`: each positive line carries `expect: <rule>`; every other line, and every
line of a negative sample, must not match.
"""

from __future__ import annotations

POSITIVE_AI_PY = '''\
import asyncio
import json
import os
import subprocess


def calculate(client, question):
    reply = client.messages.create(model="m", max_tokens=100, messages=question)
    text = reply.content[0].text
    exec(text)  # expect: model-reply-run-as-code
    return eval(reply.content[0].text)  # expect: model-reply-run-as-code


def report(client, conn, question):
    answer = client.chat.completions.create(model="m", messages=question)
    statement = json.loads(answer.choices[0].message.content)["sql"]
    return conn.execute(statement).fetchall()  # expect: model-reply-run-as-code


def shells(client, question):
    command = client.responses.create(model="m", input=question).output_text.strip()
    os.system(command)  # expect: model-reply-run-as-code
    subprocess.run(command, shell=True, check=True)  # expect: model-reply-run-as-code


def tools(client, question):
    reply = client.messages.create(model="m", max_tokens=100, messages=question)
    for block in reply.content:
        subprocess.run(block.input["argv"], check=True)  # expect: model-reply-in-subprocess


async def wrapped(question):
    name = await ask_model(question)
    subprocess.run(["git", "checkout", name], check=True)  # expect: model-reply-in-subprocess
    await asyncio.create_subprocess_exec("git", "checkout", name)  # expect: model-reply-in-subprocess
    await asyncio.create_subprocess_shell(f"git checkout {name}")  # expect: model-reply-run-as-code, asyncio-shell-command-from-data


def generated(model, question):
    code = model.generate_content(question).text
    subprocess.Popen(["python", "-c", code])  # expect: model-reply-in-subprocess
'''

NEGATIVE_AI_PY = '''\
import re
import subprocess

COMMANDS = {"status": ["git", "status"], "log": ["git", "log"]}
QUERIES = {"all": "SELECT * FROM t"}
ALLOWED = ("SELECT 1", "SELECT 2")


def stored(client, conn, question):
    reply = client.messages.create(model="m", max_tokens=100, messages=question)
    text = reply.content[0].text
    conn.execute("INSERT INTO replies (body) VALUES (?)", (text,))
    conn.execute(QUERIES[text])
    subprocess.run(COMMANDS[text], check=True)
    subprocess.run(COMMANDS.get(text, COMMANDS["status"]), check=True)
    subprocess.run(["clip"], input=text, text=True, check=True)
    subprocess.run(["head", "-n", str(int(text))], check=True)
    return re.compile("x").match(text)


def checked(client, conn, question):
    statement = client.messages.create(model="m", max_tokens=100, messages=question).content[0].text
    if statement not in ALLOWED:
        raise ValueError(statement)
    conn.execute(statement)


def unrelated(client, conn, question):
    reply = client.messages.create(model="m", max_tokens=100, messages=question)
    subprocess.run(["git", "status"], check=True)
    conn.execute("SELECT 1")
    return reply


def prompt_user(name):
    subprocess.run(["git", "checkout", name], check=True)
'''

POSITIVE_BODY_PY = '''\
import shutil
from typing import Optional

from fastapi import APIRouter, File, Request, UploadFile

from src.safe_files.safe_body import limited_body, limited_upload

router = APIRouter()


@router.post("/raw")
async def raw(request: Request):
    # max_bytes is not looked at here
    return len(await request.body())  # expect: request-body-read-without-limit


@router.post("/late")
async def late(request: Request):
    body = await request.body()  # expect: request-body-read-without-limit
    if len(body) > MAX_BODY_BYTES:
        return 413
    return 200


@router.post("/json")
async def as_json(request: Request, limit: int = 20):
    data = await request.json()  # expect: request-body-read-without-limit
    form = await request.form()  # expect: request-body-read-without-limit
    return data, form, limit


@router.post("/file")
async def one_file(file: UploadFile):
    return len(await file.read())  # expect: upload-read-without-limit


@router.post("/default")
async def with_default(photo: UploadFile = File(...)):
    return len(await photo.read())  # expect: upload-read-without-limit


@router.post("/optional")
async def optional(photo: Optional[UploadFile] = File(None)):
    return len(await photo.read())  # expect: upload-read-without-limit


@router.post("/copy")
def copied(photo: UploadFile, out):
    shutil.copyfileobj(photo.file, out)  # expect: upload-read-without-limit


@router.post("/many")
async def many(files: list[UploadFile]):
    return [len(await upload.read()) for upload in files]  # expect: upload-read-without-limit


class Handler:
    def do_POST(self):
        length = int(self.headers["Content-Length"])
        return self.rfile.read(length)  # expect: request-body-read-without-limit

    def do_PUT(self):
        return self.rfile.read()  # expect: request-body-read-without-limit
'''

NEGATIVE_BODY_PY = '''\
from fastapi import APIRouter, Depends, File, Request, UploadFile

from src.safe_files import safe_body
from src.safe_files.safe_body import limited_body, limited_json, limited_upload

router = APIRouter()


@router.post("/helper")
async def helper(request: Request):
    return await limited_body(request, 4096)


@router.post("/helper-json")
async def helper_json(request: Request):
    try:
        return await limited_json(request, 4096)
    except ValueError:
        return await safe_body.limited_json(request, 4096)


@router.post("/helper-upload")
async def helper_upload(file: UploadFile, photo: UploadFile = File(...)):
    return await limited_upload(file, 4096) + await safe_body.limited_upload(photo, 4096)


@router.post("/declared")
async def declared(request: Request):
    if int(request.headers.get("content-length", MAX_BODY_BYTES + 1)) > MAX_BODY_BYTES:
        return 413
    return await request.body()


@router.post("/dependency", dependencies=[Depends(limit_body)])
async def dependency(request: Request):
    return await request.json()


@router.post("/stream")
async def stream(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            return 413
    return bytes(body)


@router.post("/file")
async def one_file(file: UploadFile = File(...)):
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    return 413 if len(data) > MAX_UPLOAD_BYTES else 200


async def other_reads(snapshot, response, file):
    await response.json()
    await file.read()
    return await snapshot.read()


class Handler:
    def do_POST(self):
        return self.rfile.read(min(int(self.headers["Content-Length"]), 65536))

    def do_PUT(self):
        length = int(self.headers["Content-Length"])
        if length > MAX_BODY_BYTES:
            return self.send_error(413)
        return self.rfile.read(length)

    def do_PATCH(self):
        return self.rfile.read(1024)
'''

POSITIVE_UNPACK_PY = '''\
import bz2
import gzip
import lzma
import zipfile
import zlib


def unpack(data, path):
    first = gzip.decompress(data)  # expect: decompression-without-limit
    second = zlib.decompress(data, 31)  # expect: decompression-without-limit
    third = bz2.decompress(data)  # expect: decompression-without-limit
    fourth = lzma.decompress(data)  # expect: decompression-without-limit
    whole = gzip.open(path).read()  # expect: decompression-without-limit
    return first, second, third, fourth, whole


def stepwise(data):
    unpacker = zlib.decompressobj(31)
    return unpacker.decompress(data)  # expect: decompression-without-limit


def opened(path):
    with gzip.open(path, "rb") as stream:
        return stream.read()  # expect: decompression-without-limit


def member(path, name):
    with zipfile.ZipFile(path) as archive:
        return archive.read(name)  # expect: decompression-without-limit
'''

NEGATIVE_UNPACK_PY = '''\
import gzip
import zipfile
import zlib


def stepwise(data):
    return zlib.decompressobj(31).decompress(data, 1_000_000)


def opened(path):
    with gzip.open(path, "rb") as stream:
        return stream.read(1_000_001)


def by_line(path):
    with gzip.open(path, "rt", encoding="utf-8") as lines:
        return [line.strip() for line in lines]


def member(path, name):
    with zipfile.ZipFile(path) as archive:
        if archive.getinfo(name).file_size > 1_000_000:
            raise ValueError(name)
        return archive.read(name)


def packed(data):
    return gzip.compress(data)


def other(path, codec, data):
    with open(path, "rb") as stream:
        return stream.read(), codec.decompress(data)
'''

# File name -> text. Names starting `positive` carry the `expect:` markers.
SAMPLES = {
    "positive_ai.py": POSITIVE_AI_PY,
    "negative_ai.py": NEGATIVE_AI_PY,
    "positive_body.py": POSITIVE_BODY_PY,
    "negative_body.py": NEGATIVE_BODY_PY,
    "positive_unpack.py": POSITIVE_UNPACK_PY,
    "negative_unpack.py": NEGATIVE_UNPACK_PY,
}
