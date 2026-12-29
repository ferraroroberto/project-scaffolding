"""The scripts a page holds inside a Python string or an HTML file, handed to the JavaScript rules (`security_rules/semgrep_scan.py`)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts.ratchets import security_ratchet as sr
from scripts.ratchets.security_rules import semgrep_scan
from src.no_window import NO_WINDOW
from tests.unit.ratchets.safety.test_security_ratchet import collector

PAGE_PY = '''\
JOINED = """<div id="tip"></div>
<script>
tip.innerHTML = "<b>" + row.label;
tip.innerHTML = "<b>" + esc(row.label);
</script>"""


def page(name):
    return f"""<script type="module">
const settings = {{ title: {name} }};
tip.innerHTML = `<b>${{settings.title}}</b>`;
</script>"""


ONE_LINE = "<p>\\\\n</p><script>tip.innerHTML = row.label;</script>"
# security-exempt: the label is a constant of this module
MARKED = "<script>tip.innerHTML = row.label;</script>"
'''

PAGE_HTML = '''\
<!-- <script>tip.innerHTML = row.old;</script> -->
<script src="app.js">tip.innerHTML = row.label;</script>
<script type="application/json">{"innerHTML": 1}</script>
<script type="text/template"><b>${row.label}</b></script>
<script>
const ROWS = /*DATA*/;
const USER = {{ user | tojson }};
tip.innerHTML = USER.name;
</script>
'''


def scanned(root: Path, monkeypatch: pytest.MonkeyPatch, **files: str) -> sr._Collector:
    """One real Semgrep run with our own rules only, so it needs no network."""
    for name, text in files.items():
        (root / name.replace("_", ".")).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, timeout=60, creationflags=NO_WINDOW)
    col = collector(root)
    sr.run_semgrep(root, sr.Config(semgrep_configs=()), col)
    return col


def test_an_inline_script_is_read_under_its_own_file_and_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    col = scanned(tmp_path, monkeypatch, page_py=PAGE_PY, index_html=PAGE_HTML,
                  broken_html="<p>\n<script>\nfunction ( { tip.innerHTML = ;\n</script>\n")
    assert {(f.file, f.line) for f in col.findings() if f.rule == "html-sink-escaped"} == {
        ("page.py", 3), ("page.py", 11), ("page.py", 15), ("index.html", 8)}
    assert col.exempted == 1 and col.unread == {"broken.html"}


def test_only_programs_are_taken_out_and_a_value_becomes_a_name() -> None:
    ((line, body),) = semgrep_scan.inline_scripts(PAGE_HTML, ".html")
    assert line == 5 and "const ROWS = 0;" in body and "const USER = __value__;" in body
    bodies = dict(semgrep_scan.inline_scripts(PAGE_PY, ".py"))
    assert "const settings = { title: __value__ };" in bodies[9] and set(bodies) == {2, 9, 15, 17}
    assert list(semgrep_scan.inline_scripts("x = (", ".py")) == [] == list(semgrep_scan.inline_scripts("no page here", ".html"))


def test_a_finding_the_first_scan_made_is_not_made_twice(tmp_path: Path) -> None:
    (tmp_path / "a.html").write_text("<script>\nlet x = 1;\n</script>\n", encoding="utf-8")
    asked: list[list[str]] = []

    def ask(args: list[str]) -> object:
        asked.append(args)
        inline = args[-1] != "."
        path = f"{args[-1]}\\0.js" if inline else "a.html"
        hits = [{"check_id": "rules.token", "path": path, "start": {"line": n}, "extra": {"severity": "ERROR"}} for n in ((1, 2) if inline else (1,))]
        return {"results": hits, "errors": [], "skipped_rules": [], "time": {"fixpoint_timeouts": []}}

    col = collector(tmp_path)
    semgrep_scan.scan(tmp_path, ["a.html"], ["p/python"], ["own.yaml"], col, {"token": "secrets"}, str, max_bytes=1000, ask=ask)
    assert [f.line for f in col.findings()] == [1, 2] and [f.file for f in col.findings()] == ["a.html", "a.html"]
    assert "p/python" in asked[0] and "p/python" not in asked[1] and "own.yaml" in asked[1]
