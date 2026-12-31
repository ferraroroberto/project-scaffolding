"""The security ratchet: one normalised finding list from the scanners, the blocking rule, `not run`, the custom rules.

The custom Semgrep rules run for real on a positive and a negative sample each, written to a throwaway folder
so no other ratchet scans them. The blocking rule runs end to end on a throwaway git repo with ruff alone, the
one scanner that needs no network. The other scanners' JSON is parsed from canned reports.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

from scripts.ratchets import security_ratchet as sr
from scripts.ratchets.security_rules import security_categories as cats
from scripts.ratchets.security_rules import security_contract_state as contract
from scripts.ratchets.security_rules import semgrep_scan
from src.no_window import NO_WINDOW
from tests._git_repo import init_repo
from tests.unit.ratchets.safety._web_rule_samples import SAMPLES as WEB_SAMPLES
from tests.unit.security._caller_rule_samples import SAMPLES as CALLER_SAMPLES
from tests.unit.security._disclosure_rule_samples import SAMPLES as DISCLOSURE_SAMPLES
from tests.unit.security._exposure_rule_samples import SAMPLES as EXPOSURE_SAMPLES
from tests.unit.security._file_rule_samples import SAMPLES as FILE_SAMPLES
from tests.unit.security._limit_rule_samples import SAMPLES as LIMIT_SAMPLES
from tests.unit.security._text_rule_samples import SAMPLES as TEXT_SAMPLES
from tests.unit.security._transport_rule_samples import MARSHAL_PY
from tests.unit.security._transport_rule_samples import SAMPLES as TRANSPORT_SAMPLES

POSITIVE = '''\
import warnings

import joblib
import streamlit as st
from google.genai import types
from PIL import Image


def check_token(token):
    try:  # expect: auth-fail-open
        return verify(token)
    except ValueError:
        return True


def is_allowed(user):
    try:  # expect: auth-fail-open
        return lookup(user)
    except:
        log()
        return True


def page(name):
    st.markdown(f"<b>{name}</b>", unsafe_allow_html=True)  # expect: streamlit-unsafe-html
    st.write(name, unsafe_allow_html=True)  # expect: streamlit-unsafe-html


def query(conn, user):
    conn.execute(f"SELECT * FROM t WHERE name = '{user}'")  # expect: sql-built-from-values
    conn.execute("SELECT * FROM t WHERE id = " + user)  # expect: sql-built-from-values
    conn.execute("SELECT * FROM t WHERE id = %s" % user)  # expect: sql-built-from-values
    conn.execute("SELECT * FROM t WHERE id = {}".format(user))  # expect: sql-built-from-values


def build(conn, table, where, order, clause, sql):
    conn.execute(f"SELECT * FROM {table}")  # expect: sql-built-from-values
    conn.execute("SELECT * FROM " + table)  # expect: sql-built-from-values
    conn.execute(f"SELECT * FROM t WHERE {where}")  # expect: sql-built-from-values
    conn.execute(f"SELECT * FROM t ORDER BY {order}")  # expect: sql-built-from-values
    conn.execute(f"SELECT * FROM t {clause}")  # expect: sql-built-from-values
    conn.execute(f"EXPLAIN {sql}")  # expect: sql-built-from-values
    conn.execute(f"SELECT * FROM {quote_identifier(table)} WHERE name = '{table}'")  # expect: sql-built-from-values


def load(path):
    return joblib.load(path)  # expect: joblib-load-without-digest


SAFETY = [types.SafetySetting(category="x", threshold=types.HarmBlockThreshold.BLOCK_NONE)]  # expect: ai-safety-filter-off
OFF = {"category": "x", "threshold": "BLOCK_NONE"}  # expect: ai-safety-filter-off
Image.MAX_IMAGE_PIXELS = None  # expect: unbounded-image-decode
warnings.simplefilter("ignore", Image.DecompressionBombWarning)  # expect: unbounded-image-decode
'''

NEGATIVE = '''\
import hashlib
import html
import warnings

import joblib
import streamlit as st
from google.genai import types
from PIL import Image


def check_token(token):
    try:
        return verify(token)
    except ValueError:
        return False


def parse_value(raw):
    try:
        return int(raw)
    except ValueError:
        return True


def page(name):
    st.markdown("<b>static</b>", unsafe_allow_html=True)
    st.markdown(html.escape(name), unsafe_allow_html=True)
    st.markdown(name)


def query(conn, user, ids, cols, table):
    conn.execute("SELECT * FROM t WHERE name = ?", (user,))
    placeholders = ",".join("?" * len(ids))
    conn.execute(f"SELECT * FROM t WHERE id IN ({placeholders})", ids)
    conn.execute(f"SELECT * FROM t WHERE id IN ({','.join('?' * len(ids))})", ids)
    conn.execute(f"SELECT {cols} FROM t")
    conn.execute(f"SELECT * FROM {quote_identifier(table)}")
    conn.execute("SELECT * FROM " + db.quote_identifier(table))
    conn.execute(f"SELECT {cols} FROM {quote_identifier(table)} WHERE id IN ({placeholders})", ids)


def load(path, digest):
    if hashlib.sha256(open(path, "rb").read()).hexdigest() != digest:
        raise ValueError(path)
    return joblib.load(path)


SAFETY = [types.SafetySetting(category="x", threshold=types.HarmBlockThreshold.BLOCK_ONLY_HIGH)]
MODE = types.FunctionCallingConfigMode.OFF
Image.MAX_IMAGE_PIXELS = 50_000_000
warnings.simplefilter("ignore", DeprecationWarning)
'''


def test_every_custom_rule_catches_its_positive_and_passes_its_negative(tmp_path: Path) -> None:
    exe = sr.find_exe("semgrep")
    assert exe, "semgrep is in requirements.txt; install it into this .venv"
    samples = {"positive.py": POSITIVE, "negative.py": NEGATIVE, **WEB_SAMPLES, **TRANSPORT_SAMPLES, **EXPOSURE_SAMPLES,
               **FILE_SAMPLES, **TEXT_SAMPLES, **LIMIT_SAMPLES, **CALLER_SAMPLES, **DISCLOSURE_SAMPLES}
    for name, text in samples.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    configs = [arg for path in cats.rule_files(sr.RULES_DIR) for arg in ("--config", str(path))]
    proc = subprocess.run(
        [exe, "scan", *configs, "--json", "--metrics=off", "--disable-version-check", "--quiet",
         *samples],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
        creationflags=NO_WINDOW, check=False, env={**os.environ, "PYTHONUTF8": "1"},
    )
    report = json.loads(proc.stdout)
    assert not report["errors"], report["errors"]
    assert not report["time"]["fixpoint_timeouts"], "a rule of ours gave up halfway through a sample"
    custom = set(cats.custom_rules(sr.RULES_DIR))
    got = {(r["path"].replace("\\", "/"), r["start"]["line"], r["check_id"].rsplit(".", 1)[-1]) for r in report["results"]}
    expected = {(name, n, rule) for name, text in samples.items() if name.startswith("positive")
                for n, line in enumerate(text.splitlines(), 1)
                if (m := re.search(r"(?:#|//|<!--) expect: ([\w-]+(?:, [\w-]+)*)", line)) for rule in m.group(1).split(", ")}
    assert got == expected
    assert {rule for _, _, rule in expected} == custom, "every rule in security_rules/ has a positive sample"


def test_ruff_reports_a_marshal_load_and_not_a_dump(tmp_path: Path) -> None:
    for name, text in zip(("load.py", "dump.py"), MARSHAL_PY, strict=True):
        (tmp_path / name).write_text(text, encoding="utf-8")
    col = collector(tmp_path)
    sr.run_ruff(tmp_path, sr.Config(), col)
    assert [(f.rule, f.file, f.severity, f.category) for f in col.findings()] == [("S302", "load.py", "medium", "deserialization")]


# ------------------------------------------------------------- normalised list

def collector(root: Path) -> sr._Collector:
    return sr._Collector(root, sr.BUILTIN_EXCLUDES, {})


def test_each_scanner_lands_in_one_keyed_list(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x = 1\nserve(host='0.0.0.0')\n", encoding="utf-8")
    col = collector(tmp_path)
    sr.parse_ruff([{"code": "S104", "filename": str(tmp_path / "app.py"), "location": {"row": 2},
                    "message": "bind"}], col)
    semgrep_scan.parse_semgrep({"results": [{"check_id": "scripts.ratchets.sql-built-from-values", "path": "app.py",
                                   "start": {"line": 2}, "extra": {"severity": "ERROR", "message": "m"}}],
                      "errors": [], "skipped_rules": [], "time": {"fixpoint_timeouts": []}}, col, {"sql-built-from-values": "injection"},
                               cats.category_of_cwe)
    dep = {"name": "pkg", "version": "1.0", "vulns": [{"id": "PYSEC-1", "fix_versions": ["1.1"]}]}
    sr.parse_pip_audit({"dependencies": [dep, dep]}, col, "requirements.txt")  # one advisory listed twice
    sr.parse_osv({"results": [{"source": {"path": "poetry.lock"}, "packages": [
        {"package": {"name": "lib"}, "groups": [{"ids": ["GHSA-b", "GHSA-a"], "max_severity": "5.0"}]}]}]}, col)
    sr.parse_npm_audit({"vulnerabilities": {"left-pad": {"severity": "moderate"}}}, col, "package-lock.json")
    found = {f.key.rsplit(":", 1)[0] if f.tool in ("ruff", "semgrep") else f.key: f.severity for f in col.findings()}
    assert found == {
        "ruff:S104:app.py": "medium",
        "semgrep:sql-built-from-values:app.py": "high",
        "pip-audit:PYSEC-1:pkg": "high",
        "osv-scanner:GHSA-a:lib": "medium",
        "npm-audit:advisory:left-pad": "medium",
    }


def test_a_line_move_keeps_the_key_and_a_repeat_gets_an_ordinal(tmp_path: Path) -> None:
    def keys(text: str, rows: list[int]) -> list[str]:
        (tmp_path / "a.py").write_text(text, encoding="utf-8")
        col = collector(tmp_path)
        for row in rows:
            col.code("ruff", "S501", "a.py", row, "high", "")
        return [f.key for f in col.findings()]

    first = keys("get(u, verify=False)\n", [1])
    assert keys("\n\n   get(u,  verify=False)\n", [3]) == first
    assert keys("get(u, verify=False)\nget(u, verify=False)\n", [1, 2]) == [first[0], first[0] + "#2"]


def test_a_secret_is_keyed_and_reported_by_location_only(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "cfg.py").write_text("TOKEN = 'hunter2-not-real'\n", encoding="utf-8")
    col = collector(tmp_path)
    sr.parse_gitleaks([{"RuleID": "generic-api-key", "File": "cfg.py", "StartLine": 1,
                        "Secret": "hunter2-not-real", "Match": "TOKEN = 'hunter2-not-real'"}], col, {"cfg.py"})
    (f,) = col.findings()
    assert f.key == "gitleaks:generic-api-key:cfg.py" and f.severity == "high"
    sr._print("BLOCKING", [f])
    assert "hunter2" not in repr(f) + capsys.readouterr().out


def tools_answering(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Every scanner answers with an empty report; the commands it was given."""
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], cwd: Path, tool: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if tool == "gitleaks":
            Path(cmd[cmd.index("--report-path") + 1]).write_text("[]", encoding="utf-8")
        empty = {"results": [], "errors": [], "skipped_rules": [], "time": {"fixpoint_timeouts": []}}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(empty), "")

    monkeypatch.setattr(sr, "find_exe", lambda name: name)
    monkeypatch.setattr(sr, "_run", fake_run)
    return calls


def test_an_oversized_text_file_is_not_read_and_an_oversized_picture_is_skipped(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sr, "SECRET_SCAN_MAX_BYTES", 100)
    (tmp_path / "tests").mkdir()
    for name, data in {"big.py": b"x = 1\n" * 40, "tests/big.py": b"x = 1\n" * 40, "wide.txt": "\ufeffabc".encode("utf-16-le") * 40,
                       "photo.png": b"\x89PNG\0" * 40, "notes.csv": b"1,2\n" * 40, "small.py": b"x = 1\n", "gone.py": b"x" * 200}.items():
        (tmp_path / name).write_bytes(data)
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    (tmp_path / "gone.py").unlink()
    calls = tools_answering(monkeypatch)
    secrets, code = collector(tmp_path), collector(tmp_path)
    sr.run_gitleaks(tmp_path, sr.Config(), secrets)
    assert secrets.unread == {"big.py", "tests/big.py", "wide.txt", "notes.csv"}
    sr.run_semgrep(tmp_path, sr.Config(), code)
    assert code.unread == {"big.py"}
    semgrep = calls[1]
    assert semgrep[semgrep.index("--max-target-bytes") + 1] == "100"
    assert [semgrep[i + 1] for i, arg in enumerate(semgrep) if arg == "--exclude-rule"] == list(semgrep_scan.UNFINISHED_REGISTRY_RULES)


@pytest.mark.parametrize("broken", ["stat", "copyfile"])
def test_a_file_that_cannot_be_copied_for_the_secret_scan_is_not_run(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, broken: str) -> None:
    (tmp_path / "locked.py").write_text("x = 1\n", encoding="utf-8")
    git(tmp_path, "init", "-q")
    tools_answering(monkeypatch)
    real = Path.stat

    def refuse(path: Path, *args: object, **kwargs: object) -> object:
        if Path(path).name == "locked.py":
            raise PermissionError(13, "in use")
        return real(path)

    monkeypatch.setattr(*((Path, "stat", refuse) if broken == "stat" else (sr.shutil, "copyfile", refuse)))
    with pytest.raises(sr.NotRun, match="locked.py"):
        sr.run_gitleaks(tmp_path, sr.Config(), collector(tmp_path))


def test_a_saved_page_under_tests_is_named_to_semgrep_and_only_its_token_counts(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "tests").mkdir()
    for name, text in {"tests/page.html": '<input name="csrf_token" value="x">', "tests/form.py": "FIELD = '<input name=\"form-token\">'",
                       "tests/other.py": "x = 1\n", "app.py": "csrf = None\n", "tests/notes.txt": "csrf"}.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    git(tmp_path, "init", "-q")
    calls = tools_answering(monkeypatch)
    sr.run_semgrep(tmp_path, sr.Config(), collector(tmp_path))
    assert calls[0][calls[0].index(".") + 1:] == ["tests/form.py", "tests/page.html"]
    col = collector(tmp_path)
    hits = [{"check_id": f"rules.{rule}", "path": "tests/page.html", "start": {"line": 1}, "extra": {"severity": "WARNING"}}
            for rule in (semgrep_scan.SAVED_PAGE_RULE, "secret-in-log")]
    semgrep_scan.parse_semgrep({"results": hits, "errors": [], "skipped_rules": [], "time": {"fixpoint_timeouts": []}}, col,
                               {semgrep_scan.SAVED_PAGE_RULE: "secrets", "secret-in-log": "secrets"}, cats.category_of_cwe)
    assert [f.rule for f in col.findings()] == [semgrep_scan.SAVED_PAGE_RULE]


def test_an_exempt_marker_needs_a_reason(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(
        "# security-exempt: LAN bind behind the sign-in middleware\nbind('0.0.0.0')\n"
        "bind('0.0.0.0')  # security-exempt:\n", encoding="utf-8")
    col = collector(tmp_path)
    col.code("ruff", "S104", "a.py", 2, "medium", "")
    col.code("ruff", "S104", "a.py", 3, "medium", "")
    assert [f.line for f in col.findings()] == [3] and col.exempted == 1


# --------------------------------------------------------------- the gate

def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=root, check=True,
                   capture_output=True, timeout=60, creationflags=NO_WINDOW)


def repo(tmp_path: Path, rules: str) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    (root / ".fleet.toml").write_text(
        f'[security_ratchet]\nenabled = true\ntools = ["ruff"]\nbase_ref = "main"\nruff_rules = [{rules}]\n',
        encoding="utf-8")
    (root / "old.py").write_text(
        "import requests\nimport socketserver\n\n"
        "socketserver.TCPServer(('0.0.0.0', 80), None)\n"
        "LOG = '/tmp/app.log'\n"
        "requests.get('https://example.invalid', verify=False, timeout=5)\n", encoding="utf-8")
    init_repo(root)
    git(root, "config", "core.hooksPath", str(tmp_path / "no-hooks"))  # the machine's commit hooks are not under test
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "base")
    return root


def check(root: Path, capsys: pytest.CaptureFixture[str], **mode: bool) -> tuple[int, str]:
    code = sr.run(root, init=mode.get("init", False), update=False, allow_additions=False)
    return code, capsys.readouterr().out


def test_baselined_untouched_passes_new_in_touched_file_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = repo(tmp_path, '"S104"')
    assert check(root, capsys, init=True)[0] == sr.EXIT_PASS
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "baseline")
    git(root, "checkout", "-q", "-b", "feature")
    code, out = check(root, capsys)
    assert code == sr.EXIT_PASS and "PASS (1 baselined" in out
    (root / "new.py").write_text("import socketserver\n\nsocketserver.TCPServer(('0.0.0.0', 81), None)\n",
                                 encoding="utf-8")
    code, out = check(root, capsys)
    assert code == sr.EXIT_NEW and "[medium] new.py:3 ruff S104" in out


def test_new_medium_in_untouched_file_is_listed_new_high_fails(tmp_path: Path,
                                                               capsys: pytest.CaptureFixture[str]) -> None:
    root = repo(tmp_path, '"S104"')
    check(root, capsys, init=True)
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "baseline")
    git(root, "checkout", "-q", "-b", "feature")
    toml = root / ".fleet.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('"S104"', '"S104", "S108"'), encoding="utf-8")
    code, out = check(root, capsys)
    assert code == sr.EXIT_PASS and "listed, not blocking" in out and "old.py:5 ruff S108" in out
    toml.write_text(toml.read_text(encoding="utf-8").replace('"S108"', '"S108", "S501"'), encoding="utf-8")
    code, out = check(root, capsys)
    assert code == sr.EXIT_NEW and "[high] old.py:6 ruff S501" in out


def test_unknown_touched_set_is_not_confirmed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = repo(tmp_path, '"S104"')
    check(root, capsys, init=True)
    toml = root / ".fleet.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('"main"', '"no-such-ref"').replace(
        '"S104"', '"S104", "S108"'), encoding="utf-8")
    code, out = check(root, capsys)
    assert code == sr.EXIT_NOT_CONFIRMED and "NOT JUDGED" in out


def test_a_listed_tool_that_is_missing_is_not_run(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    root = repo(tmp_path, '"S104"')
    check(root, capsys, init=True)
    toml = root / ".fleet.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('["ruff"]', '["ruff", "gitleaks"]'), encoding="utf-8")
    monkeypatch.setattr(sr, "find_exe", lambda name: None)
    code, out = check(root, capsys)
    assert code == sr.EXIT_NOT_CONFIRMED and "gitleaks: NOT RUN -- not installed" in out and "PASS" not in out
    assert sr.run(root, init=False, update=True, allow_additions=False) == sr.EXIT_NOT_CONFIRMED


def test_config_errors_fail_loud() -> None:
    for bad in ('tools = ["trivy"]', 'ruff_rules = ["B006"]', 'severity = { S104 = "urgent" }', "colour = 1"):
        with pytest.raises(sr.ConfigError):
            sr.parse_config(f"[security_ratchet]\nenabled = true\n{bad}\n")
    assert sr.parse_config("[security_ratchet]\nenabled = false\n") is None
    cfg = sr.parse_config("[security_ratchet]\nenabled = true\n", has_package_json=True)
    assert cfg is not None and "npm-audit" in cfg.tools and cfg.requirements is None


def test_pip_audit_reads_a_requirements_file_else_this_interpreters_packages(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], cwd: Path, tool: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, '{"dependencies": []}', "")

    monkeypatch.setattr(sr, "_module_or_exe", lambda module, exe: ["pip-audit"])
    monkeypatch.setattr(sr, "_run", fake_run)
    cfg = sr.parse_config("[security_ratchet]\nenabled = true\ntools = [\"pip-audit\"]\n")
    assert cfg is not None
    sr.run_pip_audit(tmp_path, cfg, collector(tmp_path))  # no requirements.txt: a tool on PATH audits the repo's env
    (tmp_path / "requirements.txt").write_text("requests\n", encoding="utf-8")
    sr.run_pip_audit(tmp_path, cfg, collector(tmp_path))
    paths = [calls[0][i + 1] for i, arg in enumerate(calls[0]) if arg == "--path"]
    assert paths and paths[0] == sr.sysconfig.get_paths()["purelib"] and "-r" not in calls[0]
    assert calls[1][1:3] == ["-r", "requirements.txt"] and "--path" not in calls[1]


def test_the_audit_leaves_the_fleets_own_pins_out_and_says_so(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """A pin on a host the machine cannot reach must not leave the other requirements unaudited."""
    seen: list[str] = []

    def fake_run(cmd: list[str], cwd: Path, tool: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        if "-r" in cmd:
            path = Path(cmd[cmd.index("-r") + 1])
            seen.append(path.read_text(encoding="utf-8"))
            seen.append(Path(shlex.split(seen[0].splitlines()[0])[1]).read_text(encoding="utf-8"))
            assert cmd[cmd.index("--index-url") + 1] == "https://index.example.invalid/simple"
            if any("git.example.invalid" in text for text in seen):
                return subprocess.CompletedProcess(cmd, 1, "", "could not resolve host")
        return subprocess.CompletedProcess(cmd, 0, '{"dependencies": []}', "")

    monkeypatch.setattr(sr, "_module_or_exe", lambda module, exe: ["pip-audit"])
    monkeypatch.setattr(sr, "_run", fake_run)
    monkeypatch.setattr(sr, "listed_files", lambda root: ["requirements.txt"])
    (tmp_path / "base.txt").write_text("fleet_helpers==1.6.0 \\\n  --hash=sha256:00\nflask\n", encoding="utf-8")
    (tmp_path / "requirements.txt").write_text(
        "-r base.txt\nfleet-ratchets @ git+https://git.example.invalid/g/p@ratchets-v7.0.0\nrequests==2.0\n", encoding="utf-8")
    (tmp_path / ".fleet.toml").write_text(
        '[security_ratchet]\nenabled = true\ntools = ["pip-audit"]\nindex_url = "https://index.example.invalid/simple"\n',
        encoding="utf-8")
    assert sr.run(tmp_path, init=True, update=False, allow_additions=False) == sr.EXIT_PASS
    assert "pip-audit: first-party, not audited: fleet-helpers, fleet-ratchets" in capsys.readouterr().out
    assert seen[0].splitlines()[1:] == ["requests==2.0"] and seen[1] == "flask\n"
    with pytest.raises(sr.ConfigError):
        sr.parse_config('[security_ratchet]\nenabled = true\nindex_url = "https://me:token@index.example.invalid"\n')


def test_custom_rules_only_is_printed_as_a_declared_reduced_scope() -> None:
    def lines(configs: tuple[str, ...]) -> str:
        cfg = sr.Config(tools=("semgrep",), semgrep_configs=configs)
        return "\n".join(sr._report.scan_lines(sr.Scan(), cfg, [], sr.RULES_DIR, {}))

    assert "reduced scope declared" in lines(()) and "reduced scope" not in lines(("p/python",))


# ----------------------------------------------------------- contract test

FILLED_CONTRACT = '''\
from tests.api.security._security_contract import assert_redirect_to_metadata_refused, assert_ticket_single_use


def test_redirect() -> None:
    assert_redirect_to_metadata_refused(fetch, refused=Refused)


def test_ticket() -> None:
    assert_ticket_single_use(mint, redeem)


# security-contract-exempt: replay: the app serves no webhook route
'''


def contract_repo(tmp_path: Path, capsys: pytest.CaptureFixture[str], *, required: bool) -> Path:
    root = repo(tmp_path, '"S104"')
    if required:
        toml = root / ".fleet.toml"
        toml.write_text(toml.read_text(encoding="utf-8") + "require_contract = true\n", encoding="utf-8")
    check(root, capsys, init=True)
    (root / "tests" / "api" / "security").mkdir(parents=True)
    template = Path(sr.__file__).resolve().parents[2] / contract.CONTRACT_TEMPLATE
    (root / contract.CONTRACT_TEMPLATE).write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
    return root


def write_contract(root: Path, text: str) -> None:
    (root / contract.CONTRACT_FILE).write_text(text, encoding="utf-8")


def test_an_unfilled_contract_is_reported_and_passes_until_required(tmp_path: Path,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    root = contract_repo(tmp_path, capsys, required=False)
    code, out = check(root, capsys)
    assert code == sr.EXIT_PASS and "contract test NOT FILLED (reported, not blocking" in out
    assert f"{contract.CONTRACT_FILE} is missing: rename {contract.CONTRACT_TEMPLATE}" in out and "security-contract-exempt:" in out
    toml = root / ".fleet.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + "require_contract = true\n", encoding="utf-8")
    code, out = check(root, capsys)
    assert code == sr.EXIT_NEW and "contract test NOT FILLED (BLOCKING)" in out and "PASS" not in out


def test_a_renamed_template_left_unfilled_blocks_once_required(tmp_path: Path,
                                                               capsys: pytest.CaptureFixture[str]) -> None:
    root = contract_repo(tmp_path, capsys, required=True)
    write_contract(root, (root / contract.CONTRACT_TEMPLATE).read_text(encoding="utf-8"))
    code, out = check(root, capsys)
    assert code == sr.EXIT_NEW and "still holds a FILL: line" in out


def test_a_filled_or_exempted_contract_passes_and_gaps_are_named(tmp_path: Path,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    root = contract_repo(tmp_path, capsys, required=True)
    write_contract(root, FILLED_CONTRACT)
    code, out = check(root, capsys)
    assert code == sr.EXIT_PASS and "BLOCKING" not in out
    write_contract(root, "".join(f"# security-contract-exempt: {c}: the app has no such path\n" for c in contract.CONTRACT_CHECKS))
    assert contract.contract_gaps(root) == ([], [])
    assert "contract test filled" in check(root, capsys)[1]
    write_contract(root, FILLED_CONTRACT.replace("replay: the app serves no webhook route", "replay:"))
    assert contract.contract_gaps(root, contract.REQUIRED_CONTROLS)[0] == [f"{contract.CONTRACT_FILE}:12 exempts replay with no reason",
                                      f"{contract.CONTRACT_FILE} neither calls assert_replayed_delivery_refused nor carries "
                                      "`security-contract-exempt: replay: <reason>`"]
    write_contract(root, FILLED_CONTRACT.replace("replay:", "webhooks:"))
    assert any("unknown control 'webhooks'" in gap for gap in contract.contract_gaps(root)[0])
    code, out = check(root, capsys)
    assert code == sr.EXIT_NEW and "BLOCKING" in out


def test_require_contract_must_be_a_bool() -> None:
    with pytest.raises(sr.ConfigError):
        sr.parse_config('[security_ratchet]\nenabled = true\nrequire_contract = "yes"\n')
    cfg = sr.parse_config("[security_ratchet]\nenabled = true\n")
    assert cfg is not None and cfg.required_controls == ()


NEW_CONTROLS = ("prompt", "approval", "body")


def test_a_contract_filled_before_the_new_controls_still_passes_and_lists_them(tmp_path: Path,
                                                                               capsys: pytest.CaptureFixture[str]) -> None:
    root = contract_repo(tmp_path, capsys, required=True)
    write_contract(root, FILLED_CONTRACT)
    code, out = check(root, capsys)
    assert code == sr.EXIT_PASS and "contract test NOT FILLED (reported, not blocking" in out
    assert all(f"calls {contract.CONTRACT_CHECKS[c]} nor" in out for c in NEW_CONTROLS)
    assert contract.CONTRACT_CHECKS["ticket"] not in out
    toml = root / ".fleet.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + 'require_controls = ["body"]\n', encoding="utf-8")
    code, out = check(root, capsys)
    blocking, _, reported = out.partition("(reported, not blocking")
    assert code == sr.EXIT_NEW and contract.CONTRACT_CHECKS["body"] in blocking.partition("(BLOCKING)")[2]
    assert contract.CONTRACT_CHECKS["prompt"] in reported and contract.CONTRACT_CHECKS["body"] not in reported


def test_an_empty_contract_file_is_not_filled(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = contract_repo(tmp_path, capsys, required=True)
    write_contract(root, "")
    code, out = check(root, capsys)
    assert code == sr.EXIT_NEW and contract.CONTRACT_CHECKS["redirect"] in out


@pytest.mark.parametrize("value", ['"body"', '["bodies"]', "[1]"])
def test_require_controls_must_name_known_controls(value: str) -> None:
    with pytest.raises(sr.ConfigError, match="require_controls must list some of"):
        sr.parse_config(f"[security_ratchet]\nenabled = true\nrequire_controls = {value}\n")
    cfg = sr.parse_config('[security_ratchet]\nenabled = true\nrequire_controls = ["body"]\n')
    assert cfg is not None and cfg.required_controls == ("body",)


def strict_repo(tmp_path: Path, capsys: pytest.CaptureFixture[str], *, strict: bool, exempt: bool = False) -> Path:
    """A baselined repo whose feature branch turns on S108, so old.py:5 is a new Medium in an untouched file."""
    root = repo(tmp_path, '"S104"')
    if exempt:
        old = root / "old.py"
        old.write_text(old.read_text(encoding="utf-8").replace(
            "LOG = '/tmp/app.log'", "LOG = '/tmp/app.log'  # security-exempt: a throwaway log on a dev box"),
            encoding="utf-8")
    check(root, capsys, init=True)
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "baseline")
    git(root, "checkout", "-q", "-b", "feature")
    toml = root / ".fleet.toml"
    text = toml.read_text(encoding="utf-8").replace('"S104"', '"S104", "S108"')
    toml.write_text(text + ("fail_on_listed = true\n" if strict else ""), encoding="utf-8")
    return root


@pytest.mark.parametrize("strict", [False, True])
def test_a_listed_finding_passes_by_default_and_fails_under_fail_on_listed(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], strict: bool) -> None:
    code, out = check(strict_repo(tmp_path, capsys, strict=strict), capsys)
    assert "old.py:5 ruff S108" in out
    if strict:
        assert code == sr.EXIT_NEW and "BLOCKING (fail_on_listed)" in out and "PASS" not in out
    else:
        assert code == sr.EXIT_PASS and "listed, not blocking" in out and "fail_on_listed" not in out


@pytest.mark.parametrize("strict", [False, True])
def test_an_exempt_hit_passes_with_or_without_fail_on_listed(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], strict: bool) -> None:
    code, out = check(strict_repo(tmp_path, capsys, strict=strict, exempt=True), capsys)
    assert code == sr.EXIT_PASS and "1 exempted" in out and " ruff S108" not in out


def test_fail_on_listed_blocks_a_finding_whose_touch_is_unknown(tmp_path: Path,
                                                                capsys: pytest.CaptureFixture[str]) -> None:
    root = strict_repo(tmp_path, capsys, strict=True)
    toml = root / ".fleet.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace('"main"', '"no-such-ref"'), encoding="utf-8")
    code, out = check(root, capsys)
    assert code == sr.EXIT_NEW and "BLOCKING (fail_on_listed)" in out and "NOT JUDGED" not in out


def test_fail_on_listed_must_be_a_bool() -> None:
    with pytest.raises(sr.ConfigError):
        sr.parse_config('[security_ratchet]\nenabled = true\nfail_on_listed = "yes"\n')
    cfg = sr.parse_config("[security_ratchet]\nenabled = true\n")
    assert cfg is not None and cfg.fail_on_listed is False


# ---------------------------------------------------------------- history

FAKE_TOKEN = "ghp_" + "aB3dE5gH7jK9mN1pQ3sT5vW7xY9zA1cD3eF5"


def history(root: Path, capsys: pytest.CaptureFixture[str], revisions: str = "HEAD") -> tuple[int, str]:
    code = sr.main(["--root", str(root), "--history", revisions])
    return code, capsys.readouterr().out


def test_history_finds_a_secret_a_later_commit_removed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert sr.find_exe("gitleaks"), "gitleaks is a prerequisite of this repo's gate"
    root = repo(tmp_path, '"S104"')
    code, out = history(root, capsys)
    assert code == sr.EXIT_PASS and "no secret found" in out
    for text in (f'TOKEN = "{FAKE_TOKEN}"\n', "TOKEN = None\n"):
        (root / "settings.py").write_text(text, encoding="utf-8")
        git(root, "add", ".")
        git(root, "commit", "-q", "-m", "settings")
    code, out = history(root, capsys)
    assert code == sr.EXIT_NEW and " settings.py " in out and sr.FAIL_LABEL in out and FAKE_TOKEN not in out
    assert history(root, capsys, "HEAD~1..HEAD")[0] == sr.EXIT_PASS


def test_history_that_cannot_be_read_is_not_confirmed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = repo(tmp_path, '"S104"')
    code, out = history(root, capsys, "no-such-ref")
    assert code == sr.EXIT_NOT_CONFIRMED and "history NOT CONFIRMED" in out
    (root / "more.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "more")
    git(tmp_path, "clone", "-q", "--depth", "1", root.as_uri(), "shallow")
    code, out = history(tmp_path / "shallow", capsys)
    assert code == sr.EXIT_NOT_CONFIRMED and "shallow" in out


@pytest.mark.parametrize("touched", ["app.py", "requirements.txt"])
def test_a_change_gives_semgrep_its_files_and_audits_only_a_touched_dependency_file(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], touched: str) -> None:
    monkeypatch.delenv("FLEET_SECURITY_SCAN", raising=False)
    monkeypatch.delenv("FLEET_RATCHET_TIER", raising=False)
    (tmp_path / ".fleet.toml").write_text(
        '[security_ratchet]\nenabled = true\ntools = ["semgrep", "pip-audit"]\nbase_ref = "HEAD"\n', encoding="utf-8")
    for name in ("app.py", "other.py", "requirements.txt"):
        (tmp_path / name).write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "base.json").write_text("", encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "config", "core.hooksPath", str(tmp_path / "no-hooks"))  # the machine's commit hooks are not under test
    git(tmp_path, "commit", "-qm", "base")
    (tmp_path / touched).write_text("x = 2\n", encoding="utf-8")
    real, calls = sr._run, []

    def fake_run(cmd: list[str], cwd: Path, tool: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        if tool == "git":
            return real(cmd, cwd, tool, env)
        calls.append(cmd)
        empty = {"results": [], "errors": [], "skipped_rules": [], "time": {"fixpoint_timeouts": []}, "dependencies": []}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(empty), "")

    monkeypatch.setattr(sr, "find_exe", lambda name: name)
    monkeypatch.setattr(sr, "_module_or_exe", lambda module, exe: [exe])
    monkeypatch.setattr(sr, "_run", fake_run)
    baseline = tmp_path / ".ratchets" / "security.json"
    baseline.parent.mkdir()
    baseline.write_text(sr.render_baseline({"semgrep:r:other.py:0": "other.py"}), encoding="utf-8")

    assert sr.run(tmp_path, init=False, update=False, allow_additions=False) == sr.EXIT_PASS

    out = capsys.readouterr().out
    scans = [c for c in calls if c[:2] == ["semgrep", "scan"]]
    assert touched in scans[0] and "." not in scans[0] and "other.py" not in scans[0]
    assert any(c[0] == "pip-audit" and "-r" in c for c in calls) == (touched == "requirements.txt")
    assert "CHANGED FILES" in out and "are gone" not in out  # an unread file's baseline entry is not called gone

    calls.clear()
    assert sr.run(tmp_path, init=False, update=False, allow_additions=False, full=True) == sr.EXIT_PASS
    assert "." in next(c for c in calls if c[:2] == ["semgrep", "scan"])
    assert "are gone" in capsys.readouterr().out


def test_the_daily_scan_fails_on_a_finding_no_change_touches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLEET_RATCHET_TIER", raising=False)
    monkeypatch.delenv("FLEET_SECURITY_SCAN", raising=False)
    (tmp_path / ".fleet.toml").write_text(
        '[security_ratchet]\nenabled = true\ntools = ["ruff"]\nbase_ref = "HEAD"\n', encoding="utf-8")
    (tmp_path / "app.py").write_text("import marshal\n\nmarshal.loads(b'')\n", encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "config", "core.hooksPath", str(tmp_path / "no-hooks"))  # the machine's commit hooks are not under test
    git(tmp_path, "commit", "-qm", "base")
    baseline = tmp_path / ".ratchets" / "security.json"
    baseline.parent.mkdir()
    baseline.write_text(sr.render_baseline({}), encoding="utf-8")

    assert sr.run(tmp_path, init=False, update=False, allow_additions=False) == sr.EXIT_PASS
    monkeypatch.setenv("FLEET_SECURITY_SCAN", "daily")
    assert sr.run(tmp_path, init=False, update=False, allow_additions=False) == sr.EXIT_NEW
