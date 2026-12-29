"""Positive and negative samples for the security ratchet's rules on who may act, prompts, paths and SQL that come from people.

Same contract as `tests/unit/ratchets/safety/_web_rule_samples.py`: each positive line carries `expect: <rule>`; every other line, and every
line of a negative sample, must not match.
"""

from __future__ import annotations

POSITIVE_ACTIONS_PY = '''\
import asyncio
import os
import subprocess

import streamlit as st


def is_remote(request, headers):
    if request.headers.get("X-Forwarded-For"):  # expect: access-by-forwarded-address
        return True
    if headers.get("X-Forwarded-Host"):  # expect: access-by-forwarded-address
        mode = "remote"
    if "cf-connecting-ip" in request.headers:  # expect: access-by-forwarded-address
        return True
    return bool(request.headers.get("Tailscale-Funnel-Request"))  # expect: access-by-forwarded-address


def page(left):
    if st.button("Delete all rows"):  # expect: streamlit-privileged-action-no-auth
        wipe()
    if left.button("Convert to PDF", key="convert"):  # expect: streamlit-privileged-action-no-auth
        convert()
    if st.form_submit_button("Save"):  # expect: streamlit-privileged-action-no-auth
        store()
    if st.button("gcloud login"):  # expect: streamlit-privileged-action-no-auth
        sign_in()
    if st.button("Run selected SQL"):  # expect: streamlit-privileged-action-no-auth
        run_sql()
    if st.button("Update record"):  # expect: streamlit-privileged-action-no-auth
        store()
    st.button("Run live search" if live else "Dry run", on_click=launch)  # expect: streamlit-privileged-action-no-auth
    if st.button(run_label):  # expect: streamlit-privileged-action-no-auth
        launch()
    if st.button("Reprocess"):  # expect: streamlit-privileged-action-no-auth
        run_again()
    if st.button("Authorize"):  # expect: streamlit-privileged-action-no-auth
        grant()
    require_owner()


def save_issue(repo, issue, edit_mode):
    if not edit_mode:
        return
    repo.update_row(issue)  # expect: streamlit-privileged-action-no-auth


def link_repro(issue, repro):
    insert_link(issue, repro)  # expect: streamlit-privileged-action-no-auth


def edit(issue):
    editor = st.text_input("Editor name")
    if editor == issue.owner:  # expect: issue-edit-owner-field-authorizes
        store()
    if st.selectbox("Approver", NAMES) in issue.approvers:  # expect: issue-edit-owner-field-authorizes
        store()


def change(request, payload, issue):
    owner = request.query_params.get("owner")
    if issue.open and owner == "admin":  # expect: issue-edit-owner-field-authorizes
        store()
    if payload.get("edit_mode") != "on":  # expect: issue-edit-owner-field-authorizes
        return


def edit_through_a_getter(page, user):
    if get_edit_mode() == user.name:  # expect: issue-edit-owner-field-authorizes
        store()
    mode = page.editing_mode()
    if mode != user.name:  # expect: issue-edit-owner-field-authorizes
        return


def run_tool(request, payload: dict):
    subprocess.run(request.command)  # expect: remote-caller-process-action
    subprocess.run(["tool", payload["option"]], timeout=5)  # expect: remote-caller-process-action
    option = st.text_input("Option")
    subprocess.Popen(["tool", option])  # expect: remote-caller-process-action
    os.system(f"tool {request.name}")  # expect: remote-caller-process-action
    os.popen(request.command)  # expect: remote-caller-process-action


async def run_later(remote_args):
    await asyncio.create_subprocess_exec("tool", remote_args)  # expect: remote-caller-process-action


def cloud_sign_in(gcloud_path):
    subprocess.run(["gcloud", "auth", "login"], check=True)  # expect: login-process-unbounded
    subprocess.check_output([gcloud_path, "auth", "print-access-token"])  # expect: login-process-unbounded
    subprocess.run(["aws", "sso", "login"], check=True)  # expect: login-process-unbounded
    subprocess.call(["docker", "login", "registry.example.invalid"])  # expect: login-process-unbounded
'''

NEGATIVE_ACTIONS_PY = '''\
import logging
import subprocess

import streamlit as st

TOOLS = {"list": "ls"}


def is_remote(request):
    peer = request.client.host
    if peer in PROXIES and request.headers.get("X-Forwarded-For"):
        return True
    return False


def describe(request):
    if request.headers.get("X-Forwarded-For"):
        logging.info("behind a proxy")
        return False
    if request.headers.get("Accept"):
        return True
    return False


def page():
    require_owner()
    if st.button("Delete all rows"):
        wipe()


def signed_in_page():
    if not st.user.is_logged_in:
        st.stop()
    if st.button("Save"):
        store()


def reader():
    if st.button("Next page"):
        forward()
    if st.button("Dry run"):
        show_plan()
    if st.button("Preview update"):
        show_plan()
    if st.button("Author list"):
        show_authors()
    if st.button("Recreated items"):
        show_items()


def save_issue(repo, issue):
    require_authenticated_approval(issue)
    repo.update_row(issue)


def list_issues(repo):
    return repo.create_view("issues")


def edit(issue, user, payload):
    if find_job(payload["owner_line"]).state == DONE:
        return
    if user.name == issue.owner:
        store()
    editor = st.text_input("Editor name")
    if editor == "":
        st.warning("Type a name")
    issue.note = editor
    if get_edit_model() == issue.model:
        store()
    issue.mode = get_edit_mode()


def run_tool(request, payload):
    subprocess.run(["tool", "--version"], timeout=5)
    subprocess.run([TOOLS[payload["tool"]]], timeout=5)
    subprocess.run(["tool", str(int(payload["count"]))], timeout=5)
    name = request.name
    if name not in ALLOWED:
        raise ValueError(name)
    subprocess.run(["tool", name], timeout=5)


def cloud_sign_in():
    subprocess.run(["gcloud", "auth", "login"], timeout=300)
    subprocess.run(["aws", "sso", "login"], timeout=300)
    subprocess.run(["gcloud", "version"])
'''

# A guard at the top of the file covers the page the file draws.
NEGATIVE_GUARDED_PAGE_PY = '''\
import streamlit as st

require_sign_in()


def page():
    if st.button("Publish"):
        publish()
'''

POSITIVE_PROMPTS_PY = '''\
def judge(client, row, page_text, transcript):
    prompt = "Summarise this page. " + page_text  # expect: untrusted-text-concatenated-in-model-prompt
    judge_prompt = f"Score the talk:\\n{row['transcript_md']}"  # expect: untrusted-text-concatenated-in-model-prompt
    contents = [f"Rate it: {transcript}"]  # expect: untrusted-text-concatenated-in-model-prompt
    client.generate(contents=[f"Rate it: {transcript}"])  # expect: untrusted-text-concatenated-in-model-prompt
    user_message = TEMPLATE.format(text=transcript)  # expect: untrusted-text-concatenated-in-model-prompt
    user_text = f"TRANSCRIPT:\\n{transcript}\\nReturn JSON only."  # expect: untrusted-text-concatenated-in-model-prompt
    talk = row.get("transcript_md", "")
    messages = [{"role": "user", "content": f"Rate it: {talk}"}]  # expect: untrusted-text-concatenated-in-model-prompt
    return prompt, judge_prompt, contents, user_message, messages


def build_prompt(scraped_text):
    return f"Answer from this page only: {scraped_text}"  # expect: untrusted-text-concatenated-in-model-prompt


def summarise(client, text, limit=5):
    return client.generate(prompt=f"Summarise in {limit} lines:\\n{text}")  # expect: untrusted-text-concatenated-in-model-prompt


def classify(text: str = "") -> str:
    prompt = "Classify this: " + text  # expect: untrusted-text-concatenated-in-model-prompt
    return prompt
'''

NEGATIVE_PROMPTS_PY = '''\
import logging


def judge(client, row, transcript, language):
    prompt = f"Score the talk in {language}. The talk is the next message."
    messages = [{"role": "user", "content": transcript}]
    contents = [f"<document>{transcript}</document>"]
    logging.info(f"transcript of {len(transcript)} characters")
    prompt_note = f"{len(transcript)} characters"
    path = f"out/{row['transcript_md']}"
    return client.generate(system=prompt, messages=messages), contents, prompt_note, path


def summarise(client, text):
    return client.generate(system="Summarise the next message.", messages=[{"role": "user", "content": text}])


def greeting(language):
    text = "Say hello"
    return {"prompt": f"{text} in {language}"}
'''

POSITIVE_CHOSEN_PATHS_PY = '''\
import os
import shutil
from pathlib import Path
from urllib.parse import urlparse

import streamlit as st


def export(config, settings, body):
    Path(st.text_input("Folder")).mkdir(parents=True)  # expect: configured-ui-path-to-filesystem-sink
    shutil.rmtree(config["output_dir"])  # expect: configured-ui-path-to-filesystem-sink
    target = Path(settings.get("export_path"))
    target.write_text(body)  # expect: configured-ui-path-to-filesystem-sink
    os.makedirs(st.session_state["out_folder"], exist_ok=True)  # expect: configured-ui-path-to-filesystem-sink
    with open(config["log_file"], "a") as handle:  # expect: configured-ui-path-to-filesystem-sink
        handle.write(body)
    chosen = st.text_input("Folder to tidy")
    for item in Path(chosen).rglob("*"):
        item.rename(item.with_suffix(".old"))  # expect: configured-ui-path-to-filesystem-sink


def tidy(settings, app_config):
    shutil.rmtree(settings.reports.export_dir)  # expect: configured-ui-path-to-filesystem-sink
    Path(app_config.log_file).unlink()  # expect: configured-ui-path-to-filesystem-sink


def locate(root, config):
    full = Path(config["output_dir"]).resolve()  # expect: path-resolution-without-approved-root
    joined = root / st.text_input("Report")  # expect: path-resolution-without-approved-root
    other = os.path.join(root, config["sub_folder"])  # expect: path-resolution-without-approved-root
    return full, joined, other


def store(out, image_url, data):
    name = image_url.rsplit("/", 1)[-1]
    (out / name).write_bytes(data)  # expect: url-derived-filename-as-path
    parsed = urlparse(image_url)
    open(parsed.path.split("/")[-1], "wb").write(data)  # expect: url-derived-filename-as-path
    return os.path.join(out, urlparse(image_url).path)  # expect: url-derived-filename-as-path
'''

NEGATIVE_CHOSEN_PATHS_PY = '''\
import shutil
from pathlib import Path

import streamlit as st

from src.safe_files.safe_paths import path_inside, safe_filename

ROOT = Path(__file__).parent


def export(config, root, name, body):
    path_inside(ROOT, st.text_input("Folder")).mkdir(parents=True)
    shutil.rmtree(path_inside(ROOT, config["output_dir"]))
    (root / name).write_text(body)
    root.mkdir(exist_ok=True)
    label = config["output_dir"].replace("\\\\", "/")
    text = open(config["data_file"]).read()
    st.write(config["title"], label, text)
    return config["total_path_count"] / 2


def tidy(settings, root, report):
    shutil.rmtree(path_inside(ROOT, settings.reports.export_dir))
    Path(settings.reports.export_dir, "a").exists()
    report.output_dir.mkdir()
    return root / settings.reports.export_dir


def locate(root, config):
    full = (root / config["output_dir"]).resolve()
    if not full.is_relative_to(root):
        raise ValueError(full)
    return full


def store(out, image_url, row, data):
    (out / safe_filename(image_url.rsplit("/", 1)[-1])).write_bytes(data)
    parts = image_url.split("/")
    kind = row.split("/")[0]
    (out / kind).write_bytes(data)
    return len(parts)
'''

POSITIVE_QUERIES_PY = '''\
import asyncio
import importlib.util
from pathlib import Path


def cloud(client, bq, name, table):
    client.query(f"SELECT * FROM t WHERE name = '{name}'")  # expect: sql-variable-built-from-values
    sql_text = "SELECT * FROM " + table
    bq.query(sql_text, job_config=CONFIG)  # expect: sql-variable-built-from-values
    client.query(query="SELECT * FROM t WHERE name = '%s'" % name)  # expect: sql-variable-built-from-values


def script(conn, cursor, client, path, bucket):
    for part in path.read_text().split(";"):
        cursor.execute(part)  # expect: sql-script-content-executed
    with open(path) as handle:
        conn.executescript(handle.read())  # expect: sql-script-content-executed
    text = fetch_sql_file(bucket)
    for part in split_queries(substitute(text)):
        client.query(part)  # expect: sql-script-content-executed
    execute_sql_statements(split_queries(text), conn)  # expect: sql-script-content-executed


def scripts_by_name(conn, path):
    for name, parts in yaml.safe_load(path.read_text()).items():
        if isinstance(parts, str):
            parts = [parts]
        for part in parts:
            conn.execute(part)  # expect: sql-script-content-executed


def plugin(chosen_path):
    spec = importlib.util.spec_from_file_location("plugin", chosen_path)  # expect: dynamic-import-of-variable
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def shell(command):
    await asyncio.create_subprocess_shell(command)  # expect: asyncio-shell-command-from-data
'''

NEGATIVE_QUERIES_PY = '''\
import asyncio
import hashlib
import importlib.util
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")
SCRIPTS = {"seed": Path("sql/seed.sql")}


def cloud(client, frame, names, limit, params):
    client.query("SELECT * FROM t WHERE name = @name", job_config=params)
    client.databases.query(filter=f"name {names}", query=f"name {names}")
    client.query(f"SELECT * FROM {quote_identifier(names[0])} LIMIT {int(limit)}")
    return frame.query(f"score > {limit}")


def script(conn, name, path, digest):
    conn.executescript(SCHEMA.read_text())
    conn.executescript(Path(__file__).with_name("more.sql").read_text(encoding="utf-8"))
    conn.executescript(SCRIPTS[name].read_text())
    conn.execute("INSERT INTO notes VALUES (?)", (path.read_text(),))


def checked(conn, path, digest):
    text = path.read_text()
    if hashlib.sha256(text.encode()).hexdigest() != digest:
        raise ValueError(path)
    conn.executescript(text)


def sibling(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def listed(name, folder):
    if name not in ("a", "b"):
        raise ValueError(name)
    spec = importlib.util.spec_from_file_location(name, folder / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def shell():
    await asyncio.create_subprocess_shell("ls -l")
'''

SAMPLES = {
    "positive_actions.py": POSITIVE_ACTIONS_PY,
    "negative_actions.py": NEGATIVE_ACTIONS_PY,
    "negative_guarded_page.py": NEGATIVE_GUARDED_PAGE_PY,
    "positive_prompts.py": POSITIVE_PROMPTS_PY,
    "negative_prompts.py": NEGATIVE_PROMPTS_PY,
    "positive_chosen_paths.py": POSITIVE_CHOSEN_PATHS_PY,
    "negative_chosen_paths.py": NEGATIVE_CHOSEN_PATHS_PY,
    "positive_queries.py": POSITIVE_QUERIES_PY,
    "negative_queries.py": NEGATIVE_QUERIES_PY,
}
