"""The path reader that follows a page field or a setting into another function (`security_rules/path_flow.py`)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from scripts.ratchets import security_ratchet as sr
from scripts.ratchets.security_rules import path_flow
from tests.unit.ratchets.safety.test_security_ratchet import collector

STORE = "from pathlib import Path\n\n\ndef load(path):\n    return Path(path).read_text()  # hit\n"


def hits(tmp_path: Path, **modules: str) -> list[str]:
    """`file:line` of each finding; `pkg__mod` is written to `pkg/mod.py`."""
    files = {f"{name.replace('__', '/')}.py": text for name, text in modules.items()}
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    col = collector(tmp_path)
    path_flow.scan(tmp_path, files, col)
    assert not col.unread
    return sorted(f"{f.file}:{f.line}" for f in col.findings())


def marked(**modules: str) -> list[str]:
    return sorted(f"{name.replace('__', '/')}.py:{n}" for name, text in modules.items()
                  for n, line in enumerate(text.splitlines(), 1) if line.endswith("# hit"))


POSITIVE = {
    "a parameter, across modules": {
        "src__store": STORE,
        "app__page": "import streamlit as st\nfrom src.store import load\n\n\ndef page():\n    load(st.text_input('File'))\n"},
    "a package under src, by its own name": {
        "src__pkg__store": STORE, "app__page": "import streamlit as st\nfrom pkg import store\n\n\ndef page():\n    store.load(st.text_input('File'))\n"},
    "a relative import and a keyword": {
        "app__store": STORE, "app__page": "import streamlit as st\nfrom .store import load\n\n\ndef page():\n    load(path=st.text_area('File'))\n"},
    "a returned value": {
        "page": "from pathlib import Path\nimport streamlit as st\n\n\ndef chosen():\n    return st.text_input('Folder').strip()\n\n\n"
                "def page():\n    Path(chosen()).mkdir()  # hit\n"},
    "a page's own top level": {
        "page": "import os\nimport streamlit as st\n\n\ndef clear(path):\n    os.remove(path)  # hit\n\n\nclear(st.text_input('File'))\n"},
    "a thread's arguments": {
        "page": "import threading\nfrom pathlib import Path\nimport streamlit as st\n\n\ndef convert(source, out):\n"
                "    Path(out).mkdir()  # hit\n\n\ndef start(source, out):\n"
                "    threading.Thread(target=convert, args=(source, Path(out))).start()\n\n\n"
                "def page():\n    start('fixed', st.text_input('Output'))\n"},
    "an executor": {
        "page": "import shutil\nimport streamlit as st\n\n\ndef copy(out):\n    shutil.copy('a.txt', out)  # hit\n\n\n"
                "def page(pool, loop):\n    pool.submit(copy, st.text_input('Output'))\n    loop.run_in_executor(None, copy, 'fixed')\n"},
    "a method on self": {
        "page": "import streamlit as st\n\n\nclass Export:\n    def run(self):\n        self.write(st.text_input('File'))\n\n"
                "    def write(self, path):\n        with open(path, 'w') as handle:  # hit\n            handle.write('x')\n"},
    "a nested function": {
        "page": "import streamlit as st\n\n\ndef page():\n    def load(path):\n        return open(path).read()  # hit\n    load(st.text_input('File'))\n"},
    "a setting that is deleted": {
        "src__clean": "import shutil\n\n\ndef clear(folder):\n    shutil.rmtree(folder)  # hit\n",
        "app__job": "from src.clean import clear\n\n\ndef run(settings, config):\n    clear(settings.reports.export_dir)\n    clear(config['tmp_dir'])\n"},
    "a setting that is written through a helper": {
        "page": "def save(path, text):\n    path.write_text(text)  # hit\n\n\ndef run(settings):\n    save(settings.export_path, 'x')\n"},
    "a loader's setting is written and deleted": {
        "page": "def run():\n    settings = load_settings()\n    target = settings.logging.log_dir / settings.logging.log_file\n"
                "    target.write_text('x')  # hit\n    target.unlink()  # hit\n"},
    "a loader's setting, under any name or none": {
        "page": "import shutil\nfrom pathlib import Path\nfrom src import conf\n\n\ndef run():\n    loaded = conf.get_config()\n"
                "    Path(loaded['paths']['out_dir']).mkdir()  # hit\n    shutil.rmtree(_load_settings().tmp_dir)  # hit\n"
                "    Path(loaded.get('log_file')).touch()  # hit\n"},
    "a page field kept in a config object": {
        "page": "import shutil\nimport streamlit as st\n\n\ndef clear(options):\n    shutil.rmtree(options['old_dir'])  # hit\n\n\n"
                "def load(job):\n    return open(job['old_dir']).read()  # hit\n\n\n"
                "def page():\n    config = {}\n    config['old_dir'] = st.text_input('Previous output')\n    clear(config)\n    load(config)\n"},
    "two functions deep": {
        "page": "import streamlit as st\n\n\ndef inner(path):\n    path.unlink()  # hit\n\n\ndef outer(path):\n    inner(path.parent / 'a')\n\n\n"
                "def page():\n    outer(st.text_input('File'))\n"},
}

FIELD_HELPER = "from pathlib import Path\nimport streamlit as st\nfrom src.safe_files.safe_paths import path_inside\n\nROOT = Path('data')\n\n\n"
NEGATIVE = {
    "kept inside a root by the caller": {
        "page": FIELD_HELPER + "def load(path):\n    return path.read_text()\n\n\ndef page():\n    load(path_inside(ROOT, st.text_input('File')))\n"},
    "kept inside a root by the helper": {
        "page": FIELD_HELPER + "def load(path):\n    return path_inside(ROOT, path).read_text()\n\n\ndef page():\n    load(st.text_input('File'))\n"},
    "a function of the same name elsewhere": {
        "other": "import streamlit as st\n\n\ndef load(path):\n    return path\n\n\ndef page():\n    load(st.text_input('File'))\n",
        "store": STORE.replace("  # hit", "")},
    "an import a function of the module replaces": {
        "field": "import streamlit as st\n\n\ndef chosen():\n    return st.text_input('Folder')\n",
        "page": "from pathlib import Path\nfrom field import chosen\n\n\ndef chosen():\n    return 'fixed'\n\n\ndef page():\n    Path(chosen()).mkdir()\n"},
    "a call through a parameter": {
        "page": "import streamlit as st\n\n\ndef load(path):\n    return open(path)\n\n\ndef page(load):\n    load(st.text_input('File'))\n"},
    "a call that cannot be resolved": {
        "page": "import streamlit as st\nfrom vendor import load\n\n\ndef page():\n    load(st.text_input('File'))\n"},
    "text, not a path": {
        "page": "import streamlit as st\n\n\ndef tidy(text):\n    return text.replace('a', 'b')\n\n\ndef page():\n    tidy(st.text_input('Text'))\n"},
    "only looked at": {
        "page": "from pathlib import Path\nimport streamlit as st\n\n\ndef known(path):\n    return Path(path).exists() and list(Path(path).glob('*'))\n\n\n"
                "def page():\n    known(st.text_input('Folder'))\n"},
    "a setting that is read": {
        "page": "def load(path):\n    return path.read_text()\n\n\ndef run():\n    load(load_settings().export_path)\n"},
    "a loader's setting that is no path, or is kept inside a root": {
        "page": FIELD_HELPER + "def run():\n    settings = load_settings()\n    Path(settings.title).mkdir()\n"
                "    path_inside(ROOT, settings.export_dir).mkdir()\n    Path(load_data().export_dir).mkdir()\n"},
    "a config object that holds another field, or keeps the path inside a root": {
        "page": FIELD_HELPER + "def load(job):\n    return open(job['old_dir']).read()\n\n\ndef page():\n    config = {}\n"
                "    config['title'] = st.text_input('Title')\n    config['old_dir'] = path_inside(ROOT, st.text_input('Old'))\n    load(config)\n"},
    "a config object whose method a module gives": {
        "config": "def save(path):\n    return path\n",
        "page": "import streamlit as st\nimport config\n\n\ndef page():\n    config['old_dir'] = st.text_input('Old')\n    config.save('fixed')\n"},
    "a helper's other caller": {
        "page": "from pathlib import Path\nimport streamlit as st\n\n\ndef full(path):\n    return Path(path).resolve()\n\n\n"
                "def shown():\n    return full(st.text_input('File')).exists()\n\n\ndef run(path):\n    full(path).unlink()\n"},
    "inside one function, which Semgrep reads": {
        "page": "from pathlib import Path\nimport streamlit as st\n\n\ndef page():\n    Path(st.text_input('File')).unlink()\n"},
}


@pytest.mark.parametrize("case", POSITIVE)
def test_a_path_that_crossed_a_function_is_a_hit(tmp_path: Path, case: str) -> None:
    assert hits(tmp_path, **POSITIVE[case]) == marked(**POSITIVE[case]) != []


@pytest.mark.parametrize("case", NEGATIVE)
def test_a_path_that_is_kept_in_or_cannot_be_followed_is_not(tmp_path: Path, case: str) -> None:
    assert hits(tmp_path, **NEGATIVE[case]) == []


def test_functions_that_call_each_other_end(tmp_path: Path) -> None:
    text = ("import streamlit as st\n\n\ndef a(path):\n    return b(path)\n\n\ndef b(path):\n    path.unlink()  # hit\n    return a(path)\n\n\n"
            "def page():\n    a(st.text_input('File'))\n")
    assert hits(tmp_path, page=text) == marked(page=text)


def test_a_long_chain_of_functions_is_read_in_linear_time(tmp_path: Path) -> None:
    """2,000 functions, each handing the value to the next: re-reading all of them for each would take minutes."""
    chain = "".join(f"def f{n}(path):\n    return f{n + 1}(path)\n\n\n" for n in range(2000))
    text = f"import streamlit as st\n\n\n{chain}def f2000(path):\n    path.unlink()  # hit\n    return path\n\n\nf0(st.text_input('File'))\n"
    started = time.monotonic()
    assert hits(tmp_path, page=text) == marked(page=text)
    assert time.monotonic() - started < 20


def test_a_file_that_does_not_parse_is_not_read_and_an_exemption_holds(tmp_path: Path) -> None:
    (tmp_path / "broken.py").write_text("def f(:\n", encoding="utf-8")
    (tmp_path / "page.py").write_text(POSITIVE["a returned value"]["page"].replace("# hit", "# security-exempt: the owner's own folder"),
                                      encoding="utf-8")
    col = collector(tmp_path)
    path_flow.scan(tmp_path, ["broken.py", "page.py", "gone.py"], col)
    assert col.unread == {"broken.py"} and col.findings() == [] and col.exempted == 1


def test_the_reader_runs_whatever_tools_lists() -> None:
    assert path_flow.TOOL in sr.RUNNERS and path_flow.TOOL not in sr.TOOLS
