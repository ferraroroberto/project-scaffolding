"""Positive and negative samples for the security ratchet's path, download and export rules.

Same contract as `tests/unit/ratchets/safety/_web_rule_samples.py`: each positive line carries `expect: <rule>`; every other line, and every
line of a negative sample, must not match.
"""

from __future__ import annotations

POSITIVE_PATHS_PY = '''\
import os
import shutil
import tarfile
import zipfile
from pathlib import Path

import streamlit as st
from fastapi import APIRouter, UploadFile

router = APIRouter()


def unpack(source, dest):
    with zipfile.ZipFile(source) as archive:
        archive.extractall(dest)  # expect: archive-extracted-without-helper
    with tarfile.open(source) as archive:
        archive.extractall(dest, filter="data")  # expect: archive-extracted-without-helper
    shutil.unpack_archive(source, dest)  # expect: archive-extracted-without-helper


@router.post("/upload")
async def upload(sent: UploadFile):
    target = INBOX / sent.filename  # expect: uploaded-filename-as-path
    target.write_bytes(await sent.read(1_000_001))


def flask_upload(request):
    f = request.files["photo"]
    name = request.files["photo"].filename
    f.save(os.path.join(INBOX, name))  # expect: uploaded-filename-as-path


def store(uploaded_file, number):
    with open(f"inbox/{number}_{uploaded_file.filename}", "wb") as out:  # expect: uploaded-filename-as-path
        out.write(uploaded_file.read())


def mail_part(part):
    name = part.get_filename()
    return Path("inbox", name)  # expect: uploaded-filename-as-path


def view():
    picked = st.file_uploader("File")
    if picked:
        (INBOX / picked.name).write_bytes(picked.getvalue())  # expect: uploaded-filename-as-path


@router.delete("/projects/{name}")
def drop(name: str):
    shutil.rmtree(PROJECTS / name)  # expect: recursive-delete-of-request-path


@router.post("/clean")
async def clean(request):
    limit_body(request)
    body = await request.json()
    folder = Path(body["folder"])
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)  # expect: recursive-delete-of-request-path
'''

NEGATIVE_PATHS_PY = '''\
import shutil
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, UploadFile

from src.safe_files import safe_paths
from src.safe_files.safe_paths import extract_archive, path_inside

router = APIRouter()


def unpack(source, dest, frame):
    extract_archive(source, dest)
    safe_paths.extract_archive(source, dest)
    return frame["text"].str.extractall("([a-z])")


@router.post("/upload")
async def upload(sent: UploadFile):
    path_inside(INBOX, sent.filename).write_bytes(await sent.read(1_000_001))
    target = safe_paths.path_inside(INBOX, sent.filename)
    target.write_bytes(b"")
    (INBOX / f"{uuid.uuid4()}{Path(sent.filename).suffix}").write_bytes(b"")
    (INBOX / Path(sent.filename).name).write_bytes(b"")
    return {"name": sent.filename}


def syntax(exc, module):
    return Path(exc.filename), Path(module.name)


@router.delete("/projects/{name}")
def drop(name: str):
    shutil.rmtree(path_inside(PROJECTS, name))
    target = safe_paths.path_inside(PROJECTS, name)
    shutil.rmtree(target)
    shutil.rmtree(FOLDERS[name])


@router.post("/rebuild/{name}")
def rebuild(name: str):
    work = tempfile.mkdtemp()
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(CACHE)
    return name


def prune(folder: Path):
    for old in folder.iterdir():
        shutil.rmtree(old)
'''

POSITIVE_DOWNLOADS_PY = '''\
import shutil
import urllib.request
from pathlib import Path

import requests

MODEL_URL = "https://files.example.invalid/model.onnx"
TOOL_URL = "https://files.example.invalid/tool.zip"
SOURCE = "https://files.example.invalid/get"
RELEASE_URL = "https://files.example.invalid/releases/latest/download/tool"


def fetch_tool(dest):
    urllib.request.urlretrieve("https://files.example.invalid/tool.exe", dest)  # expect: download-without-digest


def fetch_model(dest):
    answer = requests.get(MODEL_URL, timeout=30)
    answer.raise_for_status()
    Path(dest).write_bytes(answer.content)  # expect: download-without-digest


def fetch_in_parts(dest):
    with requests.get(TOOL_URL, stream=True, timeout=30) as answer:
        with open(dest, "wb") as out:
            for chunk in answer.iter_content(65536):
                out.write(chunk)  # expect: download-without-digest


def download(dest):
    answer = requests.get(SOURCE, timeout=30)
    Path(dest).write_bytes(answer.content)  # expect: download-without-digest


def fetch_release(dest):
    with urllib.request.urlopen(RELEASE_URL) as answer, open(dest, "wb") as out:
        shutil.copyfileobj(answer, out)  # expect: download-without-digest
'''

NEGATIVE_DOWNLOADS_PY = '''\
import hashlib
import urllib.request
from pathlib import Path

import requests

from src.safe_files.safe_download import download_verified, require_sha256

TOOL_URL = "https://files.example.invalid/tool.exe"
PHOTO_URL = "https://api.example.invalid/photos/latest"


def fetch_tool(dest):
    download_verified(TOOL_URL, dest, sha256=TOOL_SHA256)


def fetch_big(dest):
    urllib.request.urlretrieve(TOOL_URL, dest)
    require_sha256(dest, TOOL_SHA256)


def fetch_by_hand(dest):
    data = requests.get(TOOL_URL, timeout=30).content
    if hashlib.sha256(data).hexdigest() != TOOL_SHA256:
        raise ValueError("another file")
    Path(dest).write_bytes(data)


def fetch_photo(dest):
    answer = requests.get(PHOTO_URL, timeout=30)
    Path(dest).write_bytes(answer.content)


def read_setting(settings, dest):
    Path(dest).write_text(settings.get("installer"))


def latest():
    return requests.get("https://api.example.invalid/tool/releases/latest", timeout=30).json()["tag_name"]
'''

POSITIVE_REQUIREMENTS = '''\
requests  # expect: requirement-without-version
fastapi[standard]  # expect: requirement-without-version
colorama ; sys_platform == "win32"  # expect: requirement-without-version
helper @ git+https://git.example.invalid/team/helper.git@main  # expect: requirement-from-repository
-e git+ssh://git@git.example.invalid/team/helper.git  # expect: requirement-from-repository
helper @ https://git.example.invalid/team/helper/archive/refs/heads/main.zip  # expect: requirement-from-repository
'''

NEGATIVE_REQUIREMENTS = '''\
# requests
-r other.txt
--extra-index-url https://index.example.invalid/simple

requests==2.32.0
fastapi[standard]>=0.115.0
colorama>=0.4 ; sys_platform == "win32"
pinned==1.0 \\
    --hash=sha256:0000000000000000000000000000000000000000000000000000000000000000
helper @ git+https://git.example.invalid/team/helper.git@0123456789abcdef0123456789abcdef01234567
wheel @ https://files.example.invalid/releases/download/v1.0.0/wheel-1.0.0-py3-none-any.whl
'''

POSITIVE_EXPORT_PY = '''\
import csv

import openpyxl
import xlsxwriter
from openpyxl import Workbook
from openpyxl.worksheet.worksheet import Worksheet


def as_csv(stream, rows, frame):
    writer = csv.writer(stream)  # expect: csv-write-without-safe-export
    writer.writerows(rows)
    keyed = csv.DictWriter(stream, ["name"])  # expect: csv-write-without-safe-export
    keyed.writeheader()
    frame.to_csv(stream)  # expect: frame-export-without-safe-export
    frame[["name"]].to_excel("out.xlsx")  # expect: frame-export-without-safe-export


def as_workbook(rows, name):
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)  # expect: worksheet-write-without-safe-export
    sheet["A1"] = name  # expect: worksheet-write-without-safe-export
    sheet.cell(row=1, column=2, value=name)  # expect: worksheet-write-without-safe-export
    sheet.cell(row=1, column=3).value = name  # expect: worksheet-write-without-safe-export
    other = openpyxl.load_workbook("in.xlsx")["Data"]
    other.append([name, 1])  # expect: worksheet-write-without-safe-export
    other["A2"] = f"{name} total"  # expect: worksheet-write-without-safe-export
    other["A3"] = f"={name}"  # expect: worksheet-write-without-safe-export
    other["A4"] = "none" if not name else name  # expect: worksheet-write-without-safe-export


def fill(page: Worksheet, name):
    page["A1"] = name  # expect: worksheet-write-without-safe-export


def fill_untyped(ws, name):
    ws["A1"].value = name  # expect: worksheet-write-without-safe-export


def with_xlsxwriter(name):
    sheet = xlsxwriter.Workbook("out.xlsx").add_worksheet()
    sheet.write(0, 0, name)  # expect: worksheet-write-without-safe-export
'''

NEGATIVE_EXPORT_PY = '''\
import csv

import openpyxl
import xlsxwriter

from src.safe_files import safe_export
from src.safe_files.safe_export import safe_cell, safe_csv_writer, safe_dict_writer, safe_frame, safe_row


def as_csv(stream, rows, frame):
    safe_csv_writer(stream).writerows(rows)
    safe_dict_writer(stream, ["name"]).writeheader()
    safe_frame(frame).to_csv(stream)
    safe_export.safe_frame(frame).to_excel("out.xlsx")
    clean = safe_frame(frame)
    clean.to_csv(stream)
    return list(csv.reader(stream))


def as_workbook(rows, name):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["Name", "Total"])
    for row in rows:
        sheet.append(safe_row(row))
        sheet.append(safe_export.safe_row(row))
    sheet["A1"] = safe_cell(name)
    sheet["B9"] = "=SUM(B2:B8)"
    sheet["C1"] = 5
    sheet["C2"] = len(rows)
    sheet["C3"] = f"Total for {name}"
    sheet.append([])
    sheet.cell(row=1, column=2, value=safe_cell(name))
    sheet.cell(row=1, column=3).value = safe_cell(name)
    sheet.column_dimensions["A"].width = 20


def read_back(name):
    sheet = openpyxl.load_workbook("in.xlsx").active
    found = [cell.value for cell in sheet[1]]
    found.append(name)
    rows = []
    for row in sheet.iter_rows(values_only=True):
        rows.append(row)
        rows.append(name)
    index = {}
    index[sheet["A1"].value] = name
    return found, rows, index


def with_xlsxwriter(name):
    sheet = xlsxwriter.Workbook("out.xlsx").add_worksheet()
    sheet.write_string(0, 0, name)
    sheet.write(0, 1, safe_cell(name))


def other_writers(stream, lines, name):
    lines.append(name)
    stream.write(name)
'''

# File name -> text. Names starting `positive` carry the `expect:` markers; pip reads the two folders' files.
SAMPLES = {
    "positive_paths.py": POSITIVE_PATHS_PY,
    "negative_paths.py": NEGATIVE_PATHS_PY,
    "positive_downloads.py": POSITIVE_DOWNLOADS_PY,
    "negative_downloads.py": NEGATIVE_DOWNLOADS_PY,
    "positive/requirements.txt": POSITIVE_REQUIREMENTS,
    "negative/requirements-dev.txt": NEGATIVE_REQUIREMENTS,
    "positive_export.py": POSITIVE_EXPORT_PY,
    "negative_export.py": NEGATIVE_EXPORT_PY,
}
