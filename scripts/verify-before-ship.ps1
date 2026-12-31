#Requires -Version 5.1
<#
.SYNOPSIS
    Pre-ship verification gate for project-scaffolding. One pass/fail pipeline.

.DESCRIPTION
    Runs, fail-fast, the checks every consumer enforces — so a vendor-verbatim
    primitive (e.g. app/tray/single_instance.py) can never ship lint- or
    type-dirty and turn the CI of every repo that copies it red.

    Stages 4, 5 and 12l run as one stage (run_ratchets.py --docs). Some checks are
    weekly (ratchet_baseline.WEEKLY): their stage prints WEEKLY here and
    update_bot/weekly_sweep.py judges them. The gate ends by listing what is off.

    Stages:
      1. byte-compile  — every .py under app/ src/ tests/ parses
      2. ruff          — lint the whole repo (rules named in pyproject.toml)
      3. static ratchet — scripts/ratchets/static_ratchet.py: fails only on a duplicate
                         block (jscpd, Python + JS), unused import/variable
                         (ruff F401/F841), curated bug/security pattern
                         (ruff B/S) or unsorted import block (ruff I001) NEW relative to the committed baseline;
                         opt-in via .fleet.toml [static_ratchet]; exit 3 =
                         "not confirmed" (Node/ruff unusable), a failure, never
                         a pass (docs/ratchets/code/static-ratchet.md)
      4. comment ratchet — scripts/ratchets/comment_ratchet.py: fails only when a file's
                         count of #NNN issue references inside comments (py, js,
                         css, ps1) rises above the committed baseline; opt-in via
                         .fleet.toml [comment_ratchet]; exit 3 = "not confirmed"
                         (git/scanner unusable), a failure, never a pass
                         (docs/ratchets/code/comment-ratchet.md)
      5. docs ratchet  — scripts/ratchets/docs_ratchet.py: fails only when the root
                         README passes its byte budget or a file's count of
                         history markers (issue references, dated and changelog
                         headings) in README.md / docs/**/*.md rises above the
                         committed baseline; opt-in via .fleet.toml
                         [docs_ratchet]; exit 3 = "not confirmed", a failure,
                         never a pass (docs/ratchets/writing/docs-ratchet.md)
      6. structure ratchet — scripts/ratchets/structure_ratchet.py: fails when a file
                         passes 1,000 lines, a Python/JS function 100 lines, a
                         folder its folder rules, or a src/ module imports app/,
                         beyond the committed baseline, or a root folder falls
                         outside the declared shape; opt-in via .fleet.toml
                         [structure_ratchet]; exit 3 = "not confirmed", a
                         failure, never a pass (docs/ratchets/code/structure-ratchet.md)
      7. instruction ratchet — scripts/ratchets/instruction_ratchet.py: fails when an
                         instruction file (CLAUDE.md, AGENTS.md, rules, SKILL.md,
                         a skill's reference docs) gains a hit of a deterministic
                         prompt-audit lint rule, or passes its size cap, beyond
                         the committed baseline; opt-in via .fleet.toml
                         [instruction_ratchet]; exit 3 = "not confirmed", a
                         failure, never a pass (docs/ratchets/writing/instruction-ratchet.md)
      8. doc refs ratchet — scripts/ratchets/doc_refs_ratchet.py: fails on a README.md,
                         CLAUDE.md or docs/**/*.md reference to a repo path,
                         python -m module or port that does not exist, beyond the
                         committed baseline; opt-in via .fleet.toml
                         [doc_refs_ratchet]; exit 3 = "not confirmed", a
                         failure, never a pass (docs/ratchets/writing/doc-refs-ratchet.md)
      9. dead code ratchet — scripts/ratchets/dead_code_ratchet.py: fails when a tracked
                         Python file gains a function, class or method nothing
                         references (entry points excepted), beyond the
                         committed baseline; opt-in via .fleet.toml
                         [dead_code_ratchet]; exit 3 = "not confirmed", a
                         failure, never a pass (docs/ratchets/code/dead-code-ratchet.md)
     10. conventions ratchet — scripts/ratchets/conventions_ratchet.py: fails when a
                         tracked Python file gains a hit of an enabled
                         fleet-convention rule (no-window spawns, print in app
                         code, drive paths, raw secret compare, raw git), beyond
                         the committed baseline; opt-in per rule via .fleet.toml
                         [conventions_ratchet]; exit 3 = "not confirmed", a
                         failure, never a pass (docs/ratchets/code/conventions-ratchet.md)
     11. runtime write ratchet — scripts/ratchets/runtime_write_ratchet.py: fails when a
                         tracked Python file gains a write target whose path
                         resolves under a code folder, beyond the committed
                         baseline; a new unresolvable target is exit 3 = "not
                         confirmed", a failure, never a pass; opt-in via
                         .fleet.toml [runtime_write_ratchet]
                         (docs/ratchets/safety/runtime-write-ratchet.md)
     12. usage track ratchet — scripts/ratchets/usage_track_ratchet.py: fails when a web
                         app's HTML or JS gains a control with no constant
                         data-track id, a <dialog> with no data-track-view, or
                         a tracking id built at run time, beyond the committed
                         baseline, or (never baselined) when the app does not
                         reach its usage log; opt-in per rule via .fleet.toml
                         [usage_track_ratchet]; exit 3 = "not confirmed", a
                         failure, never a pass (docs/ratchets/web/usage-track-ratchet.md)
     12b. ux surface ratchet — scripts/ratchets/ux_surface_ratchet.py: fails when a web
                         app's HTML or JS has a surface root with no
                         data-surface id, a non-constant id, an id or an e2e
                         capture name with no entry in docs/ux-surfaces.yaml
                         or an entry with no walk (none can be baselined), or
                         gains a map entry no element carries, a duplicated id
                         or a link to no entry; also a map
                         that does not render, and a change that commits the
                         generated docs/ux-surface-map.md; opt-in via .fleet.toml
                         [ux_surface_ratchet]; exit 3 = "not confirmed", a
                         failure, never a pass (docs/ratchets/web/ux-surface-ratchet.md)
     12bb. design lint ratchet — scripts/ratchets/design_lint_ratchet.py: where the
                         design spec applies, runs fleet-config's design_lint
                         contracts and vendored-byte compare and fails on a
                         finding, or an in-app edit of a vendored file, that the
                         committed baseline does not hold; a copy only behind
                         the scaffold never blocks; the repo that authors the
                         components names them in `publishes` and is judged on
                         them instead; a Streamlit app names its folders in
                         `streamlit` and is held to its theme; opt-in via .fleet.toml
                         [design_lint_ratchet]; exit 3 = "not confirmed", a
                         failure, never a pass (docs/ratchets/web/design-lint-ratchet.md)
     12c. request budget ratchet — scripts/ratchets/request_budget_ratchet.py: fails when
                         a fixed-rate fetch poll, a poll under the 2 s floor,
                         an undeclared fast server loop, a directory walk in a
                         request handler, a shared-default-pool submit, or a
                         web app without the timing middleware is new beyond
                         the committed baseline; opt-in via .fleet.toml
                         [request_budget_ratchet]; exit 3 = "not confirmed", a
                         failure, never a pass (docs/ratchets/web/request-budget-ratchet.md)
     12d. windows only ratchet — scripts/ratchets/windows_only_ratchet.py: fails when a
                         test that touches a Windows-only API lacks the
                         windows_only marker the Mac nightly filters on,
                         beyond the committed baseline; opt-in via .fleet.toml
                         [windows_only_ratchet]; exit 3 = "not confirmed", a
                         failure, never a pass (docs/ratchets/testing/windows-only-ratchet.md)
     12e. probe fake ratchet — scripts/ratchets/probe_fake_ratchet.py: fails when a
                         declared process, port or listener probe module lacks
                         a test faking each platform's probe output beyond the
                         committed baseline, or when the branch's diff changes
                         a probe with no change to a test reaching it; prints
                         `MAC_NIGHTLY: unverified` for a probe-touching diff;
                         opt-in via .fleet.toml [probe_fake_ratchet]; exit 3 =
                         "not confirmed", a failure, never a pass
                         (docs/ratchets/testing/probe-fake-ratchet.md)
     12f. port host ratchet — scripts/ratchets/port_host_ratchet.py: fails when a script
                         or code file gains a port literal or a machine-local
                         host outside the declared config resolvers and the
                         samples, beyond the committed baseline; opt-in via
                         .fleet.toml [port_host_ratchet]; exit 3 = "not
                         confirmed", a failure, never a pass
                         (docs/ratchets/machine/port-host-ratchet.md)
     12g. install standard ratchet — scripts/ratchets/install_standard_ratchet.py: fails
                         when the repo lacks a piece of the install standard
                         (the installer modules at the scaffold's content,
                         [install.migrate] that parses, a playbook with
                         Install, Update and Migrate sections, a setup.bat
                         offering its migrate entry points) beyond the
                         committed baseline; opt-in via .fleet.toml
                         [install_standard_ratchet]; exit 3 = "not confirmed",
                         a failure, never a pass
                         (docs/ratchets/machine/install-standard-ratchet.md)
     12h. clean tree ratchet — scripts/ratchets/clean_tree_ratchet.py: records `git
                         status --porcelain`, runs the repo's declared start
                         smoke once (a free port, a scratch data dir), and
                         fails when it wrote a path beyond the committed
                         baseline; opt-in via .fleet.toml [clean_tree_ratchet];
                         a smoke that did not start, or git unusable, is an
                         "exit 3, not confirmed": a failure, never a pass
                         (docs/ratchets/machine/clean-tree-ratchet.md)
     12i. personal data ratchet — scripts/ratchets/personal_data_ratchet.py: fails when
                         a tracked file gains an absolute local path, a personal
                         email, the owner's handle used as a value or a term
                         from the machine-local list beyond the committed
                         baseline; opt-in via .fleet.toml
                         [personal_data_ratchet]; a term rule with no list is
                         unknown, "exit 3, not confirmed": a failure, never a
                         pass (docs/ratchets/safety/personal-data-ratchet.md)
     12j. glossary ratchet — scripts/ratchets/glossary_ratchet.py: fails when a tracked
                         file gains a word the fleet glossary or GLOSSARY.md
                         lists under _Avoid_ beyond the committed baseline, or
                         on any malformed, self-contradicting or fleet-redefining
                         glossary entry (never baselined); opt-in via
                         .fleet.toml [glossary_ratchet]; a missing fleet
                         glossary is "exit 3, not confirmed": a failure, never
                         a pass (docs/ratchets/writing/glossary-ratchet.md)
     12k. unknown state ratchet — scripts/ratchets/unknown_state_ratchet.py: fails
                         when a Python function gains an empty return
                         ([], {}, "", 0) from an except branch or on a
                         non-zero returncode beyond the committed baseline;
                         opt-in via .fleet.toml [unknown_state_ratchet]; a
                         file that does not parse is "exit 3, not
                         confirmed": a failure, never a pass
                         (docs/ratchets/safety/unknown-state-ratchet.md)
     12l. start here ratchet — scripts/ratchets/start_here_ratchet.py: fails when
                         docs/start-here.md or docs/quick-reference.md is
                         missing, the README does not link the start page,
                         the start page lacks numbered checked steps or its
                         closing "For an agent" block, or a page keeps
                         template text, beyond the committed baseline;
                         opt-in via .fleet.toml [start_here_ratchet]; a page
                         that cannot be read is "exit 3, not confirmed": a
                         failure, never a pass (docs/ratchets/writing/start-here-ratchet.md)
     12m. security ratchet — scripts/ratchets/security_ratchet.py: runs the
                         maintained scanners listed in its `tools` (ruff's
                         bandit codes, Semgrep with the registry packs and
                         scripts/ratchets/security_rules/, pip-audit,
                         gitleaks) and fails on a new High finding, or a new
                         finding in a file the change touches, beyond the
                         committed baseline; opt-in via .fleet.toml
                         [security_ratchet]; a listed tool that is not
                         installed, does not answer or cannot parse a
                         file is "exit 3, not confirmed": a failure, never a pass
                         (docs/ratchets/safety/security-ratchet.md)
     12n. untrack pull ratchet — scripts/ratchets/untrack_pull_ratchet.py:
                         when the branch stops tracking a file its ignore
                         rules ignore, replays that untrack against the
                         Pull deployed on the target (src/self_update.py,
                         else src/self_restart.py, at the merge base) and
                         fails unless it pulls and keeps every live file;
                         no baseline; opt-in via .fleet.toml
                         [untrack_pull_ratchet]; a replay that cannot run is
                         "exit 3, not confirmed": a failure, never a pass
                         (docs/ratchets/safety/untrack-pull-ratchet.md)
     13. mypy --strict — the vendor-verbatim primitives only; the list is
                         derived from .fleet.toml's [components] catalog via
                         scripts/vendored_catalog.py, never hand-maintained here
     13b. py39 (vendored) — scripts/tools/vendored_py39_check.py: the same list
                         read as Python 3.9 source (`ast`, no 3.9 interpreter):
                         fails on 3.10+ syntax, an `X | Y` 3.9 evaluates, or a newer
                         standard-library use in the google_oauth modules;
                         an unestablished result is "not confirmed", a failure,
                         never a pass (docs/shared-code/components.md "Python 3.9 floor")
     14. pytest (non-e2e) — unit suite, tests/e2e excluded, in parallel by test
                         module over pytest-xdist workers sized from the cores and
                         the load (scripts/tools/unit_workers.py; GATE_UNIT_WORKERS=0
                         is serial); run through
                         scripts/ratchets/temp_leak_guard.py, which gives the stage a private
                         temp folder and lists every folder the tests leave in it
                         (.fleet.toml [temp_leak_guard]; report-only unless mode =
                         "enforce"; exit 3 = "not confirmed", a failure;
                         docs/ratchets/testing/temp-leak-guard.md); the run is recorded in the
                         unit ledger by scripts/ledger/unit_ledger.py
     14b. test value ratchet — scripts/ratchets/test_value_ratchet.py: reads that run and
                         fails when a new test module shows no value (the
                         `new-test-value` rule alone); opt-in via
                         .fleet.toml [test_value_ratchet]; exit 3 = "not
                         confirmed", a failure, never a pass
                         (docs/ratchets/testing/test-value-ratchet.md)
     15. pytest (e2e)  — diff-proportionate: the browser slice is routed by
                         scripts/classify_e2e.py against the .fleet.toml [e2e]
                         rules (skip / static / full), fail-safe to full
                         (docs/testing/e2e-routing.md). Auto-boots Streamlit per
                         its fixture, through the same temp leak guard. A full-tier run writes the JUnit XML
                         .fleet.toml [e2e] junit_xml names, and a green one is
                         copied to the primary checkout.
     15b. request budget on webkit — scripts/tools/webkit_budget_check.py: runs the
                         tests that call measure_request_budget( on WebKit, as
                         the Mac nightly does; runs with the browser slice only.
                         WebKit not installed, no budget test, or no pytest
                         --browser option, prints [NOT RUN], never a pass; exit 3 = "not
                         confirmed" and exit 7 = no test passed (all skipped or none
                         collected) are failures (docs/webapp/polling-budget.md)
     16. shot baseline — scripts/shot_baseline.py: compares the screenshots the
                         e2e slice recaptured (phone + desktop, light + dark)
                         with the committed baseline, fails on a visible change,
                         restores the tree; runs the capture itself when the
                         slice did not; skipped with the browser suite; exit 3 =
                         "not confirmed", a failure, never a pass
                         (docs/testing/playwright-ui-testing.md "Screenshot baseline")
     17. runtime write probe — scripts/ratchets/runtime_write_ratchet.py --probe: fails
                         on any untracked or ignored file the test stages left
                         under a code folder (snapshot taken before stage 14);
                         an unreadable snapshot is exit 3 = "not confirmed"

    Box load lock: the whole run holds fleet-config's shared box lock
    (~/.claude/skills/_lib/box_lock.py), so a CPU-burn proof, which takes it
    exclusively, waits for the gate instead of starving its browser stage into
    timeouts. scripts/box_lock_gate.ps1 (vendor-verbatim, dot-sourced below)
    re-runs this script under `box_lock.py run --mode shared`; exit 3 = the
    lock stayed held past its timeout. A machine without the helper runs the
    gate unlocked with a [WARN] line.

    Strictness lives in pyproject.toml ([tool.ruff.lint], [tool.mypy]); this
    script only sequences the tools. Anchors to the repo root, so run it from
    anywhere:  & .\scripts\verify-before-ship.ps1

    Verdict line: the last line on stdout is `GATE-RESULT: PASS` or
    `GATE-RESULT: FAIL`, on every path that can still run code. Never pipe the
    gate when its exit code matters (a pipeline reports its last command's
    status, so `... | tail -40` turns a red run green); a caller that cannot
    avoid a pipe asserts on that line. A run with no such line is not a pass.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

# gate-verdict:begin
# The verdict is the last stdout line of every path that can still run code. A
# terminating error under the "Stop" preference above would otherwise print to
# stderr only and exit 1, leaving a piped caller an empty, apparently clean run,
# so the trap reports it on stdout first. Exit codes stay 0 (pass) and 1 (fail).
function Write-GateResult($verdict) {
    Write-Host "GATE-RESULT: $verdict"
}

function Write-DisabledRules {
    $lines = $null
    try {
        $python = Join-Path $PSScriptRoot "..\.venv\Scripts\python.exe"
        if (Test-Path $python) { $lines = & $python (Join-Path $PSScriptRoot "ratchets\run_ratchets.py") --off }
    } catch {
        $lines = $null
    }
    if (-not $lines) { $lines = "rules off: UNKNOWN (the listing did not run)" }
    Write-Host ""
    $lines | ForEach-Object { Write-Host $_ }
}

function Complete-Gate([int]$Code) {
    Write-DisabledRules
    Write-GateResult $(if ($Code -eq 0) { "PASS" } else { "FAIL" })
    exit $Code
}

trap {
    Write-Host ""
    Write-Host "[FAIL] the gate aborted on an unhandled error:" -ForegroundColor Red
    Write-Host ("       {0}" -f $_.Exception.Message) -ForegroundColor Red
    Complete-Gate 1
}

function Invoke-Stage {
    param([string]$Name, [scriptblock]$Body)
    Write-Host ""
    Write-Host ">> $Name" -ForegroundColor Cyan
    & $Body
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] $Name (exit $LASTEXITCODE)" -ForegroundColor Red
        Complete-Gate 1
    }
    Write-Host "[PASS] $Name" -ForegroundColor Green
}
# gate-verdict:end

# e2e-timing:begin
# Timing source for the e2e audit (.fleet.toml [e2e] junit_xml): the JUnit XML
# of the last full-tier browser run. A linked worktree is removed after its PR,
# so a green run is also copied to the primary checkout, written aside and moved
# into place so a reader never sees half a file. E2E_JUNIT_PUBLISH=0 keeps it
# local. A copy that fails warns and never fails the gate: it checks nothing.
$e2eJunit = "data/logs/e2e-junit.xml"

function Publish-E2eJunit([string]$Report) {
    if ($env:E2E_JUNIT_PUBLISH -eq "0") { return }
    try {
        $common = git rev-parse --path-format=absolute --git-common-dir
        if ($LASTEXITCODE -ne 0 -or -not $common) { throw "git could not name the primary checkout" }
        $source = [IO.Path]::GetFullPath((Join-Path (Get-Location).Path $Report))
        $target = [IO.Path]::GetFullPath((Join-Path (Split-Path $common -Parent) $Report))
        if ($source -eq $target) { return }
        New-Item -ItemType Directory -Force (Split-Path $target -Parent) | Out-Null
        Copy-Item -LiteralPath $source -Destination "$target.$PID.tmp" -Force
        Move-Item -LiteralPath "$target.$PID.tmp" -Destination $target -Force
        Write-Host "e2e timing copied to $target" -ForegroundColor DarkGray
    } catch {
        Write-Host "[WARN] e2e timing not copied to the primary checkout: $($_.Exception.Message)" -ForegroundColor Yellow
    }
}
# e2e-timing:end

Set-Location (Join-Path $PSScriptRoot "..")

$py = ".\.venv\Scripts\python.exe"
# Runs a test command under a private temp folder and names what it leaves (docs/ratchets/testing/temp-leak-guard.md).
$tempGuard = "scripts/ratchets/temp_leak_guard.py"
if (-not (Test-Path $py)) {
    Write-Host "[FAIL] .venv not found at $py" -ForegroundColor Red
    Write-Host "       Create it and run: $py -m pip install -r requirements.txt" -ForegroundColor Red
    Complete-Gate 1
}

# Box load lock: re-runs this script under the shared lock and exits with its
# code. The gate itself only ever exits 0 or 1, so the helper's exit 3 ("lock
# not taken in time") cannot be confused with it.
. (Join-Path $PSScriptRoot "box_lock_gate.ps1"); Enter-BoxLockGate

# Vendor-verbatim primitives — copied byte-identical into consumer repos. Each
# is gated with mypy --strict here so it passes what consumers enforce BEFORE it
# ships. The list is NOT maintained here: it is derived from .fleet.toml's
# [components] catalog, the one canonical answer to "what does this scaffold
# publish". A second hand-kept list is how a component ends up gated in
# one place and invisible in another — add the component to [components] and it
# is gated, catalogued and drift-checked from that single declaration.
$catalogLines = & $py "scripts/vendored_catalog.py" "mypy-targets"
$catalogExit = $LASTEXITCODE
$VendoredModules = @($catalogLines | ForEach-Object { $_.Trim() } | Where-Object { $_ })
if ($catalogExit -ne 0 -or $VendoredModules.Count -eq 0) {
    Write-Host "[FAIL] could not derive the vendored-module list from .fleet.toml [components]" -ForegroundColor Red
    Write-Host "       (an empty list would pass 'mypy --strict' while checking nothing)" -ForegroundColor Red
    Write-Host "       Run: $py scripts/vendored_catalog.py mypy-targets" -ForegroundColor Red
    Complete-Gate 1
}
Write-Host "vendored components (mypy --strict): $($VendoredModules.Count) targets from .fleet.toml [components]" -ForegroundColor DarkGray

Invoke-Stage "byte-compile"                      { & $py -m compileall -q app src tests }
Invoke-Stage "ruff"                               { & $py -m ruff check . }
Invoke-Stage "static ratchet"                     { & $py "scripts/ratchets/static_ratchet.py" }
Invoke-Stage "docs ratchet (docs, comment, start here)" { & $py "scripts/ratchets/run_ratchets.py" --docs }
Invoke-Stage "structure ratchet"                  { & $py "scripts/ratchets/structure_ratchet.py" }
Invoke-Stage "instruction ratchet"                { & $py "scripts/ratchets/instruction_ratchet.py" }
Invoke-Stage "doc refs ratchet"                   { & $py "scripts/ratchets/doc_refs_ratchet.py" }
Invoke-Stage "dead code ratchet"                  { & $py "scripts/ratchets/dead_code_ratchet.py" }
Invoke-Stage "conventions ratchet"                { & $py "scripts/ratchets/conventions_ratchet.py" }
Invoke-Stage "runtime write ratchet"              { & $py "scripts/ratchets/runtime_write_ratchet.py" }
Invoke-Stage "usage track ratchet"                { & $py "scripts/ratchets/usage_track_ratchet.py" }
Invoke-Stage "ux surface ratchet"                 { & $py "scripts/ratchets/ux_surface_ratchet.py" }
Invoke-Stage "design lint ratchet"                { & $py "scripts/ratchets/design_lint_ratchet.py" }
Invoke-Stage "request budget ratchet"             { & $py "scripts/ratchets/request_budget_ratchet.py" }
Invoke-Stage "windows only ratchet"               { & $py "scripts/ratchets/windows_only_ratchet.py" }
Invoke-Stage "probe fake ratchet"                 { & $py "scripts/ratchets/probe_fake_ratchet.py" }
Invoke-Stage "port host ratchet"                  { & $py "scripts/ratchets/port_host_ratchet.py" }
Invoke-Stage "install standard ratchet"           { & $py "scripts/ratchets/install_standard_ratchet.py" }
Invoke-Stage "clean tree ratchet"                 { & $py "scripts/ratchets/clean_tree_ratchet.py" }
Invoke-Stage "personal data ratchet"              { & $py "scripts/ratchets/personal_data_ratchet.py" }
Invoke-Stage "glossary ratchet"                   { & $py "scripts/ratchets/glossary_ratchet.py" }
Invoke-Stage "unknown state ratchet"              { & $py "scripts/ratchets/unknown_state_ratchet.py" }
Invoke-Stage "security ratchet"                   { & $py "scripts/ratchets/security_ratchet.py" }
Invoke-Stage "untrack pull ratchet"               { & $py "scripts/ratchets/untrack_pull_ratchet.py" }
Invoke-Stage "mypy --strict (vendored)"           { & $py -m mypy @VendoredModules }
Invoke-Stage "py39 (vendored)"                    { & $py "scripts/tools/vendored_py39_check.py" }
# Runtime write probe, first half: what already sits untracked or ignored under
# the code folders, so the probe after the tests names only what they wrote.
$runtimeSnapshot = Join-Path ([IO.Path]::GetTempPath()) "runtime-write-snapshot-$PID.json"
# The gate exits on its first red stage, and `finally` still runs on that exit: a red run must not
# leave the snapshot behind in the host temp folder.
try {
    Invoke-Stage "runtime write probe (snapshot)"     { & $py "scripts/ratchets/runtime_write_ratchet.py" --snapshot $runtimeSnapshot }
    # The unit run is recorded in the run ledger, which the test value ratchet reads right after.
    # The ledger is this machine's history, shared by every worktree, so it sits outside the tree.
    $tvState = & $py -c "from src.runtime_data import runtime_data_dir; print(runtime_data_dir('project-scaffolding') / 'test-value')"
    if ($LASTEXITCODE -ne 0 -or -not $tvState) {
        Write-Host "[FAIL] the test value state folder could not be resolved (src/runtime_data.py)" -ForegroundColor Red
        Complete-Gate 1
    }
    $tvLedger = Join-Path $tvState "gate-unit-ledger.jsonl"
    $tvMap = Join-Path $tvState "test-value-coverage-map.json"
    $tvRun = [guid]::NewGuid().ToString("N")
    # Parallel by test module (--dist loadfile): the ledger reporter counts one module per worker as one
    # unit, so a module must never be split across workers. GATE_UNIT_WORKERS=0 runs it serially.
    $unitWorkers = & $py "scripts/tools/unit_workers.py"
    if ($LASTEXITCODE -ne 0 -or -not ($unitWorkers -match '^\d+$')) {
        Write-Host "[FAIL] the unit stage's worker count could not be resolved (scripts/tools/unit_workers.py)" -ForegroundColor Red
        Complete-Gate 1
    }
    $unitParallel = @()
    if ([int]$unitWorkers -gt 0) { $unitParallel = @("-n", $unitWorkers, "--dist", "loadfile") }
    Write-Host "unit stage: $unitWorkers pytest-xdist workers (0 = serial)"
    Invoke-Stage "pytest (unit, non-e2e)"             { & $py "scripts/ledger/unit_ledger.py" run --ledger $tvLedger --label gate --run-id $tvRun -- $py $tempGuard -- $py -m pytest -p scripts.ledger.unit_ledger_pytest --ignore=tests/e2e @unitParallel }
    Invoke-Stage "test value ratchet"                 { & $py "scripts/ratchets/test_value_ratchet.py" --rules new-test-value --ledger $tvLedger --run-id $tvRun --coverage-map $tvMap --probe-dir "scripts/ledger/spawn_probe" }

    # ---------------------------------------------------------------- e2e routing
    # Diff-proportionate e2e routing (docs/testing/e2e-routing.md). Instead of always
    # running the whole tests/e2e suite, classify the branch's changed files vs
    # main and run a browser slice proportionate to the diff: backend/docs-only ->
    # skip the browser suite, static assets -> the narrow smoke target, real
    # UI/behaviour -> the full suite, or only its declared surface's targets when
    # every full-tier path sits in one [[e2e.surface]]. Fail-safe: a
    # mixed/ambiguous/unrecognized diff (or no [e2e] table declared) runs the full
    # suite. The path->tier rules
    # live in .fleet.toml [e2e] (one auditable place); scripts/classify_e2e.py is
    # the mechanism. On CI the full suite always runs -- the local gate is where
    # routing is proven first.
    $tier = "full"; $e2eTarget = "tests/e2e"; $e2eBrowsers = ""; $routeReason = ""
    if ($env:CI -eq "true") {
        $routeReason = "CI always runs the full e2e suite"
    } else {
        $classifyOut = & $py "scripts/classify_e2e.py"
        $kv = @{}
        foreach ($line in $classifyOut) {
            if ($line -match '^(E2E_[A-Z_]+)=(.*)$') { $kv[$matches[1]] = $matches[2] }
        }
        if ($kv.ContainsKey("E2E_TIER") -and $kv["E2E_TIER"]) {
            $tier = $kv["E2E_TIER"]
            $e2eTarget = $kv["E2E_PYTEST_TARGET"]
            $e2eBrowsers = $kv["E2E_BROWSERS"]
            $routeReason = $kv["E2E_REASON"]
        } else {
            $routeReason = "classifier gave no verdict -- defaulting to full (fail-safe)"
        }
    }

    if ($tier -eq "skip") {
        Write-Host ""
        Write-Host ">> e2e routing: SKIP browser suite (no e2e surface touched)" -ForegroundColor Cyan
        Write-Host "   reason: $routeReason" -ForegroundColor DarkGray
        Write-Host "[PASS] pytest (e2e) - skipped, diff touches no e2e surface" -ForegroundColor Green
    } else {
        Write-Host ""
        Write-Host ">> e2e routing: $tier" -ForegroundColor Cyan
        Write-Host "   reason: $routeReason" -ForegroundColor DarkGray
        # A `surface` tier names several targets, space-separated -- split
        # them into separate pytest args (one arg "a.py b.py" is a missing path).
        $e2eArgs = @($e2eTarget -split '\s+' | Where-Object { $_ })
        foreach ($b in ($e2eBrowsers -split ',' | Where-Object { $_ })) {
            $e2eArgs += @("--browser", $b)
        }
        $label = if ($e2eBrowsers) { $e2eBrowsers } else { "suite-default" }
        # Taken before the run: a shot written after it was recaptured by it.
        $shotSince = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0
        # A slice would overwrite the whole suite's timing with a few modules'.
        if ($tier -eq "full") { $e2eArgs += "--junitxml=$e2eJunit" }
        # 3 workers, a module to a worker: the slowest module is the floor, so more gain nothing.
        if ($tier -eq "full") { $e2eArgs += @("-n", "3", "--dist", "loadfile") }
        Invoke-Stage "pytest e2e (${tier}: $e2eTarget, $label)" { & $py $tempGuard -- $py -m pytest @e2eArgs }
        # Reached only when the stage passed: a red run's durations stay local.
        if ($tier -eq "full") { Publish-E2eJunit $e2eJunit }

        if ($tier -eq "static") {
            Write-Host "[SKIP] request budget on webkit - an inert-asset diff runs only the smoke target" -ForegroundColor DarkGray
        } else {
            # The Mac nightly runs the request-budget tests on WebKit, which the Chromium
            # slice above never does. 0 passed; 4 (WebKit not installed), 5 (the repo
            # has no budget test) and 6 (no pytest --browser option) are "not run", printed as such and never as a pass;
            # anything else, 3 (not confirmed) and 7 (no test passed) included, fails the gate.
            Write-Host ""
            Write-Host ">> request budget on webkit" -ForegroundColor Cyan
            & $py "scripts/tools/webkit_budget_check.py"
            $webkitBudget = $LASTEXITCODE
            if ($webkitBudget -eq 0) {
                Write-Host "[PASS] request budget on webkit" -ForegroundColor Green
            } elseif ($webkitBudget -eq 4) {
                Write-Host "[NOT RUN] request budget on webkit - WebKit is not installed here, so the nightly's engine was not checked" -ForegroundColor Yellow
            } elseif ($webkitBudget -eq 5) {
                Write-Host "[NOT RUN] request budget on webkit - no request-budget test in this repo" -ForegroundColor Yellow
            } elseif ($webkitBudget -eq 6) {
                Write-Host "[NOT RUN] request budget on webkit - this repo's pytest has no --browser option, so the nightly's engine was not checked" -ForegroundColor Yellow
            } else {
                Write-Host "[FAIL] request budget on webkit (exit $webkitBudget)" -ForegroundColor Red
                Complete-Gate 1
            }
        }

        # Screenshot baseline: when the slice just ran the capture, compare what it
        # wrote; otherwise run the capture itself. Either way the tree is restored.
        $sliceCaptured = ($e2eArgs -contains "tests/e2e") -or (@($e2eArgs | Where-Object { $_ -like "tests/e2e/*test_shot_capture.py*" }).Count -gt 0)
        if ($sliceCaptured) {
            $since = $shotSince.ToString([Globalization.CultureInfo]::InvariantCulture)
            Invoke-Stage "shot baseline (compare)" { & $py "scripts/shot_baseline.py" --check-tree --since $since }
        } else {
            Invoke-Stage "shot baseline (capture + compare)" { & $py "scripts/shot_baseline.py" --baseline }
        }
    }
    if ($tier -eq "skip") {
        Write-Host "[SKIP] shot baseline - no e2e surface touched, so no screen was recaptured or compared" -ForegroundColor DarkGray
    }
    Invoke-Stage "runtime write probe"                { & $py "scripts/ratchets/runtime_write_ratchet.py" --probe $runtimeSnapshot }
} finally {
    Remove-Item -LiteralPath $runtimeSnapshot -Force -ErrorAction SilentlyContinue
}

Write-Host ""
Write-Host "[PASS] all checks green - safe to ship." -ForegroundColor Green
Complete-Gate 0
