"""`.github/workflows/nightly-mac.yml` keeps the self-hosted runner safe.

The workflow runs on a self-hosted Mac registered on a public repo. Anything
that lets an outsider's code start it (a pull-request trigger, a fork event, a
write token, an uploaded artifact holding a rendered page) turns the Mac into
someone else's machine. Each rule in docs/testing/mac-runner.md -> "Safety" is
asserted here, so a later edit cannot quietly loosen one.

Line-based on the executable body (comments stripped), like
`test_ci_template.py`, so no YAML dependency is needed. The job guard is also
evaluated as a dry run against the event payloads that must and must not
start the job.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "nightly-mac.yml"
ADOPTERS = REPO_ROOT / ".github" / "nightly-adopters.example.txt"
# What the owner's repository variable holds, as the dry run sees it. A fork has
# no repository variables, so there NIGHTLY_REPOSITORY reads as empty.
HOME = "owner/project-scaffolding"
FORK = "someone/project-scaffolding"


def _body() -> str:
    lines = []
    for line in WORKFLOW.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("#"):
            continue
        lines.append(re.sub(r"\s+#\s.*$", "", line))
    return "\n".join(lines)


def _on_block() -> str:
    match = re.search(r"^on:\n((?:[ \t]+.*\n|\n)+)", _body() + "\n", re.M)
    assert match, "no top-level `on:` block"
    return match.group(1)


def _jobs() -> dict[str, str]:
    """Each job's body, keyed by job id."""
    jobs_block = _body().split("\njobs:\n", 1)[1] + "\n"
    parts = re.split(r"^  ([\w-]+):\n", jobs_block, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _job_guard(job: str) -> str:
    match = re.search(r"^    if: >-\n((?:      .*\n)+)", _jobs()[job], re.M)
    assert match, f"the {job} job has no folded `if: >-` guard"
    return " ".join(line.strip() for line in match.group(1).splitlines())


def _run_scripts() -> list[str]:
    """The text of every `run:` script, inline or block."""
    scripts: list[str] = []
    current: list[str] | None = None
    indent = 0
    for line in _body().splitlines():
        if current is not None:
            if line.strip() and len(line) - len(line.lstrip()) <= indent:
                scripts.append("\n".join(current))
                current = None
            else:
                current.append(line)
                continue
        found = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", line)
        if found:
            indent = len(found.group(1))
            if found.group(2) in ("|", ">"):
                current = []
            else:
                scripts.append(found.group(2))
    if current is not None:
        scripts.append("\n".join(current))
    return scripts


_ATOM = re.compile(r"^\s*([\w.]+)\s*(==|!=)\s*('[^']*'|true|false|vars\.\w+)\s*$")


def _evaluate(guard: str, repository: str, event_name: str, fork: bool | None, count: str = "1") -> bool:
    """A dry run of a job's `if:` for one event: `&&` of `||`-groups of `==`/`!=` atoms."""
    context: dict[str, object] = {
        "github.repository": repository,
        "vars.NIGHTLY_REPOSITORY": HOME if repository == HOME else "",
        "github.event_name": event_name,
        "github.event.pull_request.head.repo.fork": fork,
        "needs.select.outputs.count": count,
    }

    def atom(text: str) -> bool:
        if text.strip() == "!cancelled":
            return True  # `!cancelled()` with its parentheses stripped; no event here is a cancelled run
        match = _ATOM.match(text)
        assert match, f"guard atom the dry run cannot read: {text!r}"
        name, op, raw = match.groups()
        assert name in context, f"guard reads {name}, which the dry run does not model"
        literal: object = {"true": True, "false": False}.get(raw, raw.strip("'"))
        if raw.startswith("vars."):
            assert raw in context, f"guard reads {raw}, which the dry run does not model"
            literal = context[raw]
        return (context[name] == literal) is (op == "==")

    return all(
        any(atom(part) for part in clause.strip().strip("()").split("||"))
        for clause in guard.split("&&")
    )


def test_triggers_are_schedule_and_dispatch_only() -> None:
    on = _on_block()
    triggers = set(re.findall(r"^  (\w+):", on, re.M))
    assert triggers == {"schedule", "workflow_dispatch"}
    body = _body()
    for forbidden in ("pull_request", "pull_request_target", "workflow_run", "issue_comment"):
        assert forbidden not in body.replace("github.event.pull_request", ""), forbidden


def test_schedule_is_in_the_quiet_hours() -> None:
    crons = re.findall(r'cron:\s*"([^"]+)"', _on_block())
    assert crons == ["23 1 * * *"], "01:23 UTC is 02:23 local at UTC+1 / 03:23 at UTC+2, inside 02:00-05:00"
    assert not crons[0].startswith("0 "), "the top of the hour is GitHub's high-load slot"


@pytest.mark.parametrize(
    ("repository", "event", "fork", "runs"),
    [
        (HOME, "schedule", None, True),
        (HOME, "workflow_dispatch", None, True),
        (HOME, "pull_request", True, False),
        (HOME, "pull_request", False, False),
        (HOME, "pull_request_target", True, False),
        (HOME, "push", None, False),
        (FORK, "schedule", None, False),
        (FORK, "workflow_dispatch", None, False),
    ],
)
def test_job_guard_dry_run(repository: str, event: str, fork: bool | None, runs: bool) -> None:
    assert set(_jobs()) == {"scaffold", "select", "platform", "report"}
    for job in _jobs():
        assert _evaluate(_job_guard(job), repository, event, fork) is runs, job


def test_an_empty_matrix_skips_the_platform_job() -> None:
    guard = _job_guard("platform")
    assert not _evaluate(guard, HOME, "schedule", None, count="0")
    assert re.search(r"^    needs: select$", _jobs()["platform"], re.M)


def test_an_adopter_red_never_fails_the_run_and_the_report_decides_it() -> None:
    jobs = _jobs()
    assert re.search(r"^    continue-on-error: true$", jobs["platform"], re.M), "an adopter's red is its own"
    own = jobs["scaffold"] + jobs["select"] + jobs["report"]
    assert not re.search(r"continue-on-error", own), "a scaffold, selection or report failure is the run's"
    report = jobs["report"]
    assert re.search(r"^    needs: \[scaffold, select, platform\]$", report, re.M)
    assert "SCAFFOLD_RESULT: ${{ needs.scaffold.result }}" in report, "a failed scaffold check turns the run red"
    assert "-m pytest tests/unit/tray/test_ports_scan.py" in jobs["scaffold"], "the real listener scan runs on the Mac"
    assert _job_guard("report").startswith("!cancelled() &&"), "the report runs after a failed or skipped platform job"
    assert "SELECT_RESULT: ${{ needs.select.result }}" in report, "a failed selection turns the run red"
    assert "MATRIX: ${{ needs.select.outputs.matrix }}" in report
    assert "scaffold/scripts/ci/nightly_matrix.py report" in report
    assert '--state-root "$HOME/mac-nightly-results" --run "$GITHUB_RUN_ID"' in report
    assert 'rm -f "$root/$GITHUB_RUN_ID/READY"' in jobs["platform"], "a re-run attempt must not reuse an old READY"


def test_runs_only_on_the_labelled_mac() -> None:
    for job, body in _jobs().items():
        assert re.search(r"^    runs-on: \[self-hosted, macos, arm64, iphone-sim\]$", body, re.M), job


def test_no_expression_text_inside_run_scripts() -> None:
    """Adopter settings come from their .fleet.toml: they reach scripts as env vars, never as script text."""
    scripts = _run_scripts()
    assert len(scripts) >= 10, "the run-script parser lost track of the steps"
    for script in scripts:
        assert "${{" not in script, script[:120]


def test_least_privilege_and_no_secrets() -> None:
    body = _body()
    assert re.search(r"^permissions:\n  contents: read\n(?!  )", body + "\n", re.M)
    assert "secrets." not in body
    assert body.count("persist-credentials: false") == body.count("actions/checkout@")


def test_no_artifact_upload() -> None:
    assert "upload-artifact" not in _body(), "results stay on the runner host; the repo is public"


def test_one_run_at_a_time_and_a_wedge_is_capped() -> None:
    body = _body()
    assert "max-parallel: 1" in body
    assert re.search(r"concurrency:\n  group: nightly-mac\n  cancel-in-progress: false", body)
    assert re.search(r"timeout-minutes: \d+", body)


def test_the_platform_job_holds_the_mac_lock_the_premerge_check_takes() -> None:
    """The pre-merge check (scripts/ci/mac_premerge.py) shares the Mac; each adopter job waits it out and frees it."""
    platform = _jobs()["platform"]
    take = platform.split("name: Take the Mac lock", 1)[1].split("      - name:", 1)[0]
    assert 'mac_lock.py acquire --lock "$HOME/.mac-ci-lock"' in take and "--wait " in take
    assert platform.index("name: Take the Mac lock") < platform.index("name: Create .venv and install deps")
    free = platform.split("name: Release the Mac lock", 1)[1]
    assert "if: ${{ always() }}" in free and 'mac_lock.py release --lock "$HOME/.mac-ci-lock"' in free
    premerge = (REPO_ROOT / "scripts" / "ci" / "mac_premerge_remote.sh").read_text(encoding="utf-8")
    assert 'LOCK="$HOME/.mac-ci-lock"' in premerge, "both sides must take the one lock"


def test_the_premerge_script_puts_the_homebrew_prefix_on_the_ssh_path() -> None:
    """A non-interactive ssh PATH lacks Node; the script adds the prefixes before any adopter tool runs."""
    premerge = (REPO_ROOT / "scripts" / "ci" / "mac_premerge_remote.sh").read_text(encoding="utf-8")
    export = premerge.index("/opt/homebrew/bin /usr/local/bin")
    assert export < premerge.index("worker=$(runner_worker)"), "PATH is set before the first command that uses it"
    assert 'PATH="$PATH:$brew_bin"' in premerge, "appended, so a tool already on PATH wins"


def test_action_majors_are_node_24() -> None:
    assert set(re.findall(r"uses:\s*(\S+)", _body())) == {"actions/checkout@v6", "actions/setup-python@v6"}


def test_the_adopter_list_comes_from_the_repository_variable() -> None:
    select = _jobs()["select"]
    assert "ADOPTERS: ${{ vars.NIGHTLY_ADOPTERS }}" in select
    assert 'printf \'%s\\n\' "$ADOPTERS" > "$RUNNER_TEMP/nightly-adopters.txt"' in select
    assert '--adopters "$RUNNER_TEMP/nightly-adopters.txt"' in select
    assert "include:" not in _body(), "the matrix is built from the adopters' [ci.nightly] tables, never hand-written"


def test_the_example_list_is_the_format_the_variable_takes() -> None:
    """One name per line: what the select job writes to a file is what `read_adopters` reads."""
    names = [ln.split("#", 1)[0].strip() for ln in ADOPTERS.read_text(encoding="utf-8").splitlines()]
    assert [n for n in names if n] == ["repo-a", "repo-b"]


def test_adopters_are_read_anonymously_in_the_select_job_only() -> None:
    jobs = _jobs()
    assert "OWNER: ${{ github.repository_owner }}" in jobs["select"]
    assert '--url-base "https://github.com/$OWNER/"' in jobs["select"]
    assert "repository: ${{ github.repository_owner }}/${{ matrix.repo }}" in jobs["platform"]
    assert "https://" not in jobs["platform"]
    assert "matrix: ${{ fromJSON(needs.select.outputs.matrix) }}" in jobs["platform"]
    assert "ref: ${{ matrix.sha }}" in jobs["platform"], "test the exact commit the select job read"


def test_delivery_is_pull_only_no_outbound_calls() -> None:
    body = _body()
    for forbidden in ("curl ", "wget ", "scp ", "rsync ", "ssh ", "nc ", "gh ", "git push"):
        assert forbidden not in body, f"delivery is pull-only; the workflow must not call {forbidden.strip()}"


def test_routing_audit_step_stays_on_the_runner() -> None:
    body = _body()
    step = body.split("name: Routing audit", 1)[1].split("      - name:", 1)[0]
    assert "scripts/tools/routing_audit.py audit" in step, "the runner half is the `audit` subcommand only"
    assert " file " not in step, "filing needs `gh`; it runs on the trusted host, never here"
    assert "!cancelled()" in step, "an audit must run after a red e2e leg, which is when it matters"
    assert '--junit "$RESULTS/junit.xml"' in step and '--junit "$RESULTS/junit.xml"' in _jobs()["platform"].split(
        "name: Routing audit", 1)[0], "the audit reads the e2e leg's first-attempt junit file"
    assert re.search(r"^          fetch-depth: 0$", body, re.M), "the audit walks the adopter's history"
    assert '--audit "$AUDIT"' in body, "READY carries the audit outcome for the puller"


def test_scaffold_scripts_never_run_on_the_adopters_bare_python() -> None:
    # In the platform job a bare `python` is the adopter's setup-python interpreter, and a traceback there
    # exits 1, which the routing-audit step reads as "a miss is a finding", so the crash would go green.
    # The select job installs only the tool Python, so a bare `python` is right there; an explicit
    # `adopter/.venv/bin/python` is deliberate.
    platform = _jobs()["platform"]
    tooled = re.findall(r'^\s*"\$TOOL_PY" scaffold/scripts/', platform, re.M)
    bare = re.findall(r"^\s*python3? scaffold/scripts/\S+", platform, re.M)
    assert tooled, "no platform step runs a scaffold script on $TOOL_PY; this guard has gone stale"
    assert not bare, bare
