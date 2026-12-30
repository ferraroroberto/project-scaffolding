# Robust Windows tray: idempotent start + orphan-proof restart (didactic)

Personal reference for projects that ship a **Windows tray app owning a long-lived service** (a uvicorn webapp, a PTY session-host, a cloudflared tunnel) launched on login. Captures the *mental model* and the canonical `tray.bat` shape that keeps a restart from silently serving stale code. Sister-app trays derive from this.

> **Audience.** Me, plus any AI coding agent I hand a project to.
> **Status.** Living reference, not a changelog. Update in place when the recipe changes.

---

## TL;DR

- A `start` script is not a `restart` script. Re-running `tray.bat` while an instance is up just spawns a duplicate (or silently no-ops once a port is bound). The pattern is **kill-then-start**, never "run start again".
- A restart must **not** assume the old instance's service-bound children are still in the tray's process subtree. They can orphan. `taskkill /T /PID <tray>` alone misses an orphan, the fresh tray can't bind the port, and the old orphan keeps serving stale code while the restart *reports success*.
- The reliable mechanism is a **port-reclaim sweep**: for each fixed loopback port the app owns, find the current listener and kill its owning PID, scoped to **this app's `.venv`**, *then* start.
- Scope the sweep by the holder's **CommandLine**, not its process image path. On Python 3.14 Windows venvs a venv-launched `pythonw.exe` re-execs the base interpreter, so the process image path reports the *shared base* interpreter — only the CommandLine still carries the `.venv` path. A path-based guard never matches the real webapp and the reclaim silently no-ops.
- Single-instance must be enforced **in the tray process** by a named mutex, not by the launcher `.bat`'s pre-check alone — two near-simultaneous starts both pass the `.bat`'s CIM blind-spot and both survive. Adopt-or-spawn must be **race-safe** (serialize the check-then-spawn), or two trays both spawn a duplicate service. One byte-identical primitive does both: `app/tray/single_instance.py`.
- A restart is **adopt / reclaim / spawn**, not reclaim-only: re-attach to healthy owned children, kill stale port-holders, spawn only what's missing. Classify every child as **owned-and-cycled** (dies + respawns) or **linked-and-preserved** (PTY windows / launched apps that must survive a restart) — the reclaim sweep touches only the former.
- The **agent** restarts with `python -m src.restart_check restart --port <port>` (the repo's `tray.bat --restart` by absolute path, then a **bounded** poll of `GET /api/version` that fails unless a new process serves `HEAD`); a hand-run bat is `.\tray.bat --restart` (PowerShell) or `./tray.bat --restart` (Git Bash), never the bare name, fire-and-forget plus the same bounded poll (hard timeout + attempt cap, fail loud) — never a foreground launch, never an unbounded wait, never re-deriving the kill by hand.
- The webapp must **self-heal**: the initial spawn at tray boot retries with backoff (a lost transient race must not kill the webapp for the tray's lifetime), and a health watchdog distinguishes **dead** (not listening → auto-respawn) from **wedged** (listening but not answering → alert only). Every start/retry/wedge/respawn/recovery gets a line in a **breadcrumb file** — a `pythonw` tray has no stderr, so `logging` alone captures nothing. One byte-identical primitive does all three: `app/tray/watchdog.py`.

---

## The mental model

A tray app owns a small constellation of processes: itself (the tray icon), plus the services it spawns — a webapp on a fixed loopback port, maybe a session-host on another, maybe a cloudflared tunnel. The tray is the parent; the services are its children.

Two facts make a naive restart unsafe:

1. **Children can outlive (or detach from) their parent.** The tray process can die, be replaced, or be killed while a child keeps running. That child is now an *orphan* — still bound to its service port, no longer in any tray's process subtree. A subtree kill (`taskkill /T /PID <tray>`) cannot reach it.
2. **A second bind silently fails.** When the fresh tray spawns a new webapp, the new process tries to bind the same fixed port, the OS refuses (the orphan still holds it), and depending on framing the failure is swallowed. The phone keeps talking to the *orphan* — the old build — and the restart looks like it worked.

So a correct restart cleans up by **port ownership**, not by process parentage. For every port the app definitively owns, reclaim it by PID, then start fresh.

## The rule

`tray.bat --restart` = **(1) reclaim each owned service port by PID** (orphan-proof) → **(2) start**. Plus, belt-and-braces, keep the existing tray-PID-subtree kill for non-port children like cloudflared.

1. **Detect the running tray** by CIM on command line + this repo's `.venv` path (idempotency guard for the no-arg start). Match the tray's own invocation (`scripts\launcher.py tray` or equivalent), never a bound port — single-instance is the tray's named mutex's job, not the detection's.
2. **On `--restart`, kill the tray subtree by PID** (`taskkill /T /F /PID <tray>`), so cloudflared and any non-port children go down with it.
3. **Then reclaim each owned service port.** For each fixed port the app owns, find the listener's `OwningProcess`, and kill it **only if its CommandLine is under this repo's `.venv`**. This catches an orphan that the subtree kill missed.
4. **Wait briefly** for Windows to release the ports, then start.
5. **Verify the served build** by polling `GET /api/version` and comparing its `git_sha` to repo `HEAD`. A stale mismatch is a hard non-zero failure.

### Scope by CommandLine, not image path (the correction that matters)

The obvious scope guard — "only match the process if its *image path* is under `<app>\.venv`" — is **wrong on modern Windows venvs** and was corrected out of the canonical form. On Python 3.14, a venv-launched `pythonw.exe` re-execs the *base* interpreter, so a running tray/webapp/session-host reports the **shared base interpreter** as its image path (`Get-Process.Path` / `Win32_Process.ExecutablePath` = `…\pythoncore-3.14-64\pythonw.exe`), not the repo's `.venv`. Only the process **CommandLine** still carries the `.venv` path (it's how the venv launcher invoked it). An image-path guard therefore *never matches the real process*, the operation silently no-ops, and you get back the exact "reports success, changes nothing" failure the convention exists to prevent.

This applies to **both** uses of the per-app match: the `--restart` **port-reclaim** (which holder to kill) **and** the single-instance **detection** (is a tray already running?). The original 2026-06-04 correction fixed only the reclaim block; the detection block kept an `ExecutablePath.StartsWith(...)` guard and so never recognised a live tray on a pythoncore venv — every `tray.bat` invocation then stacked another tray and the webapp port deadlocked. Both blocks now match on CommandLine.

**Before Python 3.14 the re-exec names no checkout at all.** The venv launcher of a 3.12 or 3.13 base (standard `python -m venv` and `uv venv` alike) starts the base interpreter with the same arguments but the **base exe as argv[0]**, so the process that does the work (the one listening) has a command line like `"<base>\pythonw.exe" -m app.webapp.serve ...`. Only its parent, the launcher, carries the `.venv` path. The helper therefore owns a process whose command line names no checkout when it is its parent's re-exec: the parent's command line is this checkout's, the parent started first (a reused parent PID is a stranger), and both carry the same arguments after argv[0]. Any other child, or anything else that names no checkout, stays `foreign` and a restart it serves is "not confirmed", with the judged command line and parent PID printed. A tray on such a venv also shows one matching tray PID instead of the launcher/re-exec pair.

Match on `CommandLine` containing the repo's `.venv` path (ordinal, case-insensitive). That uniquely identifies *this* app's processes while leaving sibling apps' processes (and unrelated processes that merely happen to hold the port) untouched. The match ignores the drive letter and the slash style, because a junctioned fleet root (the same folder on two drive letters) is one checkout with two spellings and a live process keeps the one it started from: `--restart` from either spelling reclaims a tray started from the other, and the behavioral e2e harness proves it in both directions over two `subst` drive letters.

### Only reclaim ports the tray definitively owns

A port that is **mutex-shared with another app** must **not** go in the reclaim list. Example: an audio/whisper port (`:8090`) shared between a dictation app's tray and the local-LLM hub. Reclaiming a shared port would kill the *other* app's legitimately-running process. List only the ports this tray exclusively owns (its own webapp / session-host). Shared ports are coordinated by mutex, not reclaimed.

## Platform gotcha (Windows / PowerShell 5.1)

- `tray.bat` shells out to **Windows PowerShell 5.1** (`C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe`), running the whole lifecycle via one `launch` call of `tray_lifecycle.ps1` (the shared `%USERPROFILE%/.claude/tray/` copy where `fleet-config` is installed, else the repo's own vendored `scripts/tray_lifecycle.ps1`), started through `src/ps_script.py` ("Execution policy" below). Keep that `.ps1` **ASCII-only** — a stray em-dash or other non-ASCII char breaks PS 5.1 parsing. (Write the prose with em-dashes; keep the *code* plain.)
- Read the listener from `netstat -ano`: a listening row is told by its foreign address (`0.0.0.0:0` or `[::]:0`), never by the state word, which Windows translates. Take its PID, then resolve the CommandLine via `Get-CimInstance Win32_Process -Filter 'ProcessId = <pid>'` (`Get-Process` alone won't give you the command line). Python code calls `src/ports_scan.py` ([listener scan](listener-scan.md)) instead of parsing the table itself.
- **A failed lookup is never a free port.** A table that cannot be read, or that lists no listener at all, is `unknown`: fail the step, and neither start, reclaim nor report the port free. Do not use `Get-NetTCPConnection` for this: it can answer `No matching MSFT_NetTCPConnection objects found` for a live listener while other such lookups run, and `-ErrorAction SilentlyContinue` turns that answer into an empty holder list.
- `tray.bat.template` itself must **also** stay ASCII-only, for a distinct reason: it opens with `chcp 65001` to switch the console to UTF-8, but `cmd.exe` read-ahead-buffers a chunk of the batch file for parsing at whatever codepage was active when the buffer was filled. A multi-byte UTF-8 character anywhere inside that pre-fetch window gets misparsed once the codepage switches mid-file, throwing spurious `'X' is not recognized as an internal or external command` errors on unrelated later lines — reproduced with a minimal `chcp 65001` + em-dash-in-a-REM-comment `.bat` invoked non-interactively (`cmd.exe //c` from Git Bash), confirmed fixed by removing the non-ASCII character. Same rule as the `.ps1` above, different underlying mechanism (cmd.exe batch read-ahead, not PS 5.1's parser).

## The canonical shape

`tray.bat.template` is the reference implementation. The load-bearing shape is a single helper invocation:

```bat
set "PS=C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
set "TRAY_VENV=%SCRIPT_DIR%.venv"
set "TRAY_PS_SHARED=%USERPROFILE%/.claude/tray/tray_lifecycle.ps1"
set "TRAY_PS_VENDORED=%SCRIPT_DIR%scripts\tray_lifecycle.ps1"
set "TRAY_PS=%TRAY_PS_SHARED%"
if not exist "%TRAY_PS%" set "TRAY_PS=%TRAY_PS_VENDORED%"
set "OWNED_PORTS=8445,8446"
set "VERSION_URL="
set "RESTART_ARG="
if defined WANT_RESTART set "RESTART_ARG=-Restart"
REM  %SCRIPT_DIR% always ends in a trailing backslash, which a quoted argument
REM  can't carry (it escapes the closing quote and swallows every later
REM  switch empty -- project-scaffolding#145). Pass the de-slashed copy.
set "SCRIPT_DIR_ARG=%SCRIPT_DIR:~0,-1%"

set "PSL_ARG_AppName=%TRAY_APP_NAME%"
set "PSL_ARG_ScriptDir=%SCRIPT_DIR_ARG%"
set "PSL_ARG_VenvDir=%TRAY_VENV%"
set "PSL_ARG_TrayMatch=%TRAY_MATCH%"
set "PSL_ARG_Ports=%OWNED_PORTS%"
set "PSL_ARG_TrayLaunch=%TRAY_LAUNCH%"
set "PSL_ARG_VersionUrl=%VERSION_URL%"
set "PSL_SWITCH_Restart="
if defined WANT_RESTART set "PSL_SWITCH_Restart=1"
"%TRAY_VENV%\Scripts\python.exe" -m src.ps_script "%TRAY_PS%" launch
exit /b %ERRORLEVEL%
```

Inside the helper, `launch` performs idempotent start when `-Restart` is absent; when `-Restart` is present it detects matching tray PIDs, kills the tray subtree, reclaims owned ports by CommandLine-scoped PID, starts the tray, and polls the version endpoint until served `git_sha` matches repo `HEAD`.

### Execution policy: the helper is started without weakening it

`powershell -File` refuses an unsigned script under `AllSigned` and `Restricted`, and the policy is the machine owner's: nothing here sets or overrides it, and `-ExecutionPolicy Bypass` is never the fix. `tray.bat` therefore starts the helper through **`src/ps_script.py`** (vendor-verbatim, manifest key `ps_script`, standard library only), which reads the effective policy:

- `Bypass` / `Unrestricted` / `RemoteSigned`: the plain `-File` launch.
- Anything else, or a policy that could not be read: the script is loaded as text and run as a ScriptBlock, which is not a file execution, so the policy does not apply and stays as it was.

It prints the method used (`PowerShell launch: -File …` or `… ScriptBlock …`) and exits with the script's own code. A script it cannot read, parse, bind or run to its end exits non-zero, so a failed `--restart` is never reported as a start. The shared helper being present does not mean it is loadable: under `AllSigned` only this launch path reaches it.

- **Arguments travel as environment variables.** The helper finds a running tray by matching the command lines of `python.exe` processes under the repo's `.venv`. A launcher with `-TrayLaunch` on its command line would match: a plain start would say "already running" and `--restart` would stop itself. `tray.bat` sets `PSL_ARG_<Name>` / `PSL_SWITCH_<Name>` and passes only the script and `launch`; no `PSL_` variable reaches the helper's environment or the tray it starts. For the same reason `TRAY_MATCH` must be more specific than a bare word such as `tray`.
- **A repo with no `.venv`** starts nothing; see "No `.venv`" below.
- **A script run this way** must not rely on `$PSCommandPath` or `$MyInvocation.MyCommand.Path` (empty under a ScriptBlock); `$PSScriptRoot` is supplied. A statement-terminating error ends it with exit 1, where `-File` would print it and carry on.

On `--restart` it first installs what the checkout's `requirements.txt` asks for and the `.venv` lacks. If that fails it exits 1 before the helper runs, so nothing is stopped and the old build keeps serving. A plain start installs nothing.

An adopter carries `src/ps_script.py` byte-for-byte and re-copies the matching `tray.bat` lines; those lines without the file exit non-zero.

### No `.venv`: say so and stop

When `.venv\Scripts\python.exe` or `.venv\Scripts\pythonw.exe` is missing, every form of `tray.bat` (plain or `--restart`, with or without the shared helper) prints an error naming `setup.bat` and exits 1. It starts no PowerShell, so the execution policy plays no part, and nothing is started or stopped. There is no plain `-File` fallback: `AllSigned` refuses it, and where a policy allows it the helper would start the tray on a system Python that detect and reclaim, both scoped to `.venv`, could never find again. The check comes first in the template, so an adopter that reads a value with the `.venv` python (its port, say) does so after it.

### The lifecycle lives in one `.ps1`, not cmd capture (the non-interactive fix)

The batch shells to the helper's `launch` action once rather than embedding the CIM/`Get-NetTCPConnection` logic in inline `powershell.exe -Command "…"` or parsing helper output through `for /f`. This is load-bearing, not cosmetic. The first broken shape needed a CIM `-Filter` with **doubled single quotes nested inside the batch's double quotes**, all inside a `for /f usebackq` **backtick** block. The second broken shape moved the CIM logic to `-File` but still wrapped `detect` in `for /f`; launched **non-interactively through a nested shell** — Git Bash → `cmd /c "tray.bat --restart"`, or a finisher skill's Bash tool — that capture can still return **empty**. Neither the running tray nor the port holder is found, so `--restart` silently degrades to a plain start.

That degradation is dangerous precisely because **a plain start adopts whatever is already serving the port**: a tray's `WebappManager.start()` runs `status()` first and, finding a live listener, *adopts* it (`OWNERSHIP_EXTERNAL`) and returns healthy — it never swaps in new code. The **only** thing that forces a new build to load is `--restart`'s reclaim killing the old holder *before* the fresh tray starts. So a mangled detection doesn't just "miss a kill" — it turns `--restart` into "adopt the stale build" while reporting success. Observed live in one adopter: the run emitted only the `cmd` banner, none of the batch's own `Stopping previous…` echoes, the old trays survived, and `GET /api/version` kept reporting the previous `git_sha`.

Shelling once to the helper removes cmd output parsing from the lifecycle entirely (app-specific values — venv path, tray-match regex, owned ports, tray launch, optional version URL — are passed as plain arguments), so detection, reclaim, start, and verification behave **identically** whether `tray.bat` is run from an interactive console, the Startup folder, or a non-interactive agent shell. `tray.bat` looks for the helper in two places, in order: the shared copy at `%USERPROFILE%\.claude\tray\tray_lifecycle.ps1` (exposed by `fleet-config`'s `install.ps1` junction, so a fix there is live for every tray the moment it merges), then the repo's own vendored `scripts\tray_lifecycle.ps1` (see "Single source of truth" below). With either one, start and `--restart` behave identically, so an app on a PC with no `fleet-config` install still restarts itself. `tray.bat --restart` hard-errors if **neither** exists rather than silently degrading back into the stale-adopt failure — the error names both paths and says to re-vendor `scripts\tray_lifecycle.ps1`. A **plain** `tray.bat` (no `--restart`) has no such risk, so with neither helper it does a **standalone start** instead: it launches the tray with the repo's own `.venv\Scripts\pythonw.exe` and the template's `TRAY_LAUNCH` args (child stdio pointed at `NUL`, so a caller capturing output isn't blocked on the tray's lifetime), prints one `NOTE:` line saying the helper is missing, and exits 0. It does no detect/adopt — the tray's own in-process single-instance guard (`app/tray/single_instance.py`) stops a duplicate. A missing `.venv` is refused before either path is chosen ("No `.venv`" above).

**Verification is by served `git_sha` vs repo `HEAD`, never a `healthz` 200** — a stale adopted process passes a health check fine. The agent owns the bounded version-endpoint poll (see "The agent-side contract" below); `fleet-config`'s `/issue-finish` invokes `tray.bat --restart` through a real Windows shell and **stops + surfaces** a `git_sha ≠ HEAD` mismatch rather than improvising process kills.

Adapt per repo:

- **Ports** — replace `8445,8446` with the ports *this tray owns*. One app → `8444`. Another → `8443` (plus `:8091` only if the tray owns it; **not** `:8090`, which is mutex-shared with the local-LLM hub).
- **Tray match** — replace `launcher\.py\s+tray` with this project's tray entry invocation. Leave the path off the pattern: it then matches `scripts\launcher.py tray`, and still finds a tray started before the launcher moved, so the next `--restart` stops it instead of adopting its old build.
- **App name** — set `TRAY_APP_NAME`, never a bare `APP_NAME`. `setlocal` hides a variable from the calling console but not from child processes, so the whole tray → service chain inherits every tray-local name, and so does every session or app that service spawns — where `APP_NAME` is another project's own config key. The template also clears an inherited `APP_NAME` right after `setlocal`, because the usual restart route is an agent in a session that already carries the old leaked value.
- Everything else (the `.venv` paths, the CommandLine-scoped reclaim, the release delay) stays as-is.

## Single source of truth

Don't re-derive the lifecycle logic per project. A copy-to-adapt **`tray.bat.template`** ships at the scaffold root — for a new tray app, copy it to `tray.bat` and replace the four `__PLACEHOLDER__` tokens (`__APP_NAME__`, `__TRAY_LAUNCH__`, `__TRAY_MATCH__`, `__OWNED_PORTS__`); a filled-in copy is byte-identical to every sister tray. For an existing tray, replace the cmd-side detect/reclaim/start blocks with the single `launch` helper call and change only the ports + tray-match regex. The `--restart` recipe (which port to reclaim, which command relaunches, what signal confirms the new build is live — e.g. `GET /api/version` returning the current `git_sha`) also gets a one-line entry in each repo's own `CLAUDE.md` under `## This repository`.

**The lifecycle helper `tray_lifecycle.ps1` is shared where `fleet-config` is installed and vendored everywhere.** An app's runtime never needs a file that only a `fleet-config` install provides (decision in [architecture-decisions.md](../architecture-decisions.md)), so each tray app carries its own copy as a fallback:

- **Master:** `fleet-config`'s `scripts/tray/tray_lifecycle.ps1` — edit it there, never here or in an adopter. That repo's `install.ps1` junctions it to `%USERPROFILE%\.claude\tray\`, and `tray.bat` prefers that path, so a fix merged in `fleet-config` is live at once on every machine that has it.
- **Scaffold copy:** `scripts/tray_lifecycle.ps1`, the `tray_lifecycle` `[components]` entry, byte-identical to the master. `tests/unit/tray/test_tray_lifecycle.py` fails when the two differ (it reports not confirmed, as a skip, where no master is reachable), so a master change lands here as a copy-over PR.
- **Adopter copy:** `scripts/tray_lifecycle.ps1`, declared under `[vendored]` and re-vendored by `/propagate-vendored tray_lifecycle`; the drift scan reports it behind once the scaffold copy moves. `tray.bat` runs it when the shared copy is absent.

The behavioural e2e harness (`tests/e2e/test_tray_lifecycle_behavior.py`, through `_tray_harness.py`'s `resolve_tray_lifecycle_path()`) drives the scaffold copy, and covers both lookups: a restart through the shared copy and one through the vendored copy with no shared copy present. `tray.bat` hard-errors (never silently no-ops) on `--restart` when neither copy exists — see the non-interactive-fix section above.

The in-process single-instance + race-safe adopt-or-spawn primitive (see the single-instance section below) is the other channel and is vendored: **`app/tray/single_instance.py`** is **vendored verbatim** — copy it byte-for-byte into each tray app, never edit it per-app (the app-specific mutex *names* are passed at the call site, so the file stays identical fleet-wide). A fix made once in the scaffold re-propagates by re-copying. A new tray app therefore vendors **four** scaffold files — `single_instance.py` (single-instance), `watchdog.py` (self-heal), `src/ps_script.py` (policy-safe start) and `scripts/tray_lifecycle.ps1` (the lifecycle fallback) — plus the filled-in `tray.bat`, and needs nothing from `fleet-config` to start or restart. All four keep the same rule: only *call-site arguments* differ per app, never the file's bytes.

## Gotcha 4 — single-instance must hold in-process; adopt-or-spawn must be race-safe

The restart machinery (port reclaim) cleans up the *previous* instance on restart; this is the orthogonal guarantee that a *single start* never creates *two*. Two independent layers, both proven on one adopter from a verified-clean baseline (one `tray.bat` spawned two trays + two uvicorns contending for one port):

1. **The single-instance lock must live in the tray process.** `tray.bat`'s pre-launch CIM detection is necessary but not sufficient: two near-simultaneous launches both read the process table before either tray is visible, both pass the check, and both survive. The guarantee belongs to a **named mutex held by the tray process itself** — acquire it at the top of `run_tray()`; if another process already holds it, exit immediately. The `.bat` check stays (it makes the common case a fast no-op), but it is the *outer* guard, not the only one.
2. **Adopt-or-spawn must be race-safe.** A `WebappManager.start()` that does `status()` (is the port in use?) then `Popen(uvicorn)` is check-then-act: two trays that both observe "not running" before either binds will **both** spawn — a TOCTOU race. Serialize the critical section with a named mutex keyed on the owned port so the second caller blocks, then sees the now-listening port and **adopts** instead of spawning.

Both are solved by one byte-identical primitive vendored verbatim from the scaffold — `app/tray/single_instance.py`:

```python
# tray entry -- in-process single instance (held for the process lifetime)
from app.tray.single_instance import SingleInstance, cross_process_lock

_instance = SingleInstance(r"Global\my-app-tray")
if not _instance.acquired:
    logger.info("Another my-app tray is already running; exiting.")
    return 0

# WebappManager.start() -- race-safe adopt-or-spawn
with cross_process_lock(rf"Global\my-app-webapp-start-{self.config.port}"):
    current = self.status()
    if current.running:          # someone bound it while we waited -> adopt
        return current
    self._proc = subprocess.Popen(self._build_command(), ...)
```

The mutex *names* are the only per-app difference; the file is identical everywhere. A `Global\` prefix makes the lock span terminal-server sessions; use a bare/`Local\` name only if per-session scope is what you want.

**The cascade caveat.** On a python.org "pythoncore" venv the symptom can *look* like a double-spawn even after the locks are correct: a venv-launched `pythonw.exe` re-execs the base interpreter, so each logical process appears as a parent/child PID pair (the venv stub waiting on the re-exec'd child). That is two PIDs, one logical process — distinct from the genuine double-spawn the locks fix. Pin which one you're seeing (parentage + CommandLine) before concluding the lock failed.

## Gotcha 5 — the webapp must self-heal, and every attempt must leave a breadcrumb

The port-reclaim and single-instance guarantees make a *restart* deterministic; this is the orthogonal guarantee that the webapp survives the hours between restarts — and that when it doesn't, you can find out why. Three defects, all observed live, all from the same root: **the tray starts the webapp exactly once and then never looks at it again.**

1. **The initial spawn is unretried.** `manager.start()` at tray boot races the world: the previous webapp's port may still be in `TIME_WAIT`, a `tailscale cert --check` renewal may be in flight, a dependency hub may not be up yet. One `OSError` and the webapp is dead for the tray's entire lifetime — no menu entry was clicked, so nothing ever tries again.
2. **Nothing notices a later death or wedge.** A crashed uvicorn stops listening; a wedged one still `LISTEN`s but never answers `/healthz`. Both look identical from the tray's process table.
3. **Neither event is diagnosable afterwards.** A tray launched by `pythonw` has **no `sys.stderr`**, so `logging.basicConfig()`'s default handler writes into the void and the boot-time traceback is captured nowhere. In one adopter the webapp died at tray boot and stayed down for **six days** with a completely empty log trail. Redirecting the uvicorn child's `stdout` to `DEVNULL` (the standard windowless-child recipe) does not help either — the missing record is the *tray's* own, not the child's.

**The vendored primitive is `app/tray/watchdog.py`** — `retry_with_backoff`, `HealthWatchdog` (with `rearm()`), `RespawnGuard`, and `BreadcrumbLog`. Copy it byte-for-byte into a tray app; everything app-specific (the probe, the respawn action, the log path, the toast) is a call-site argument, exactly as `single_instance.py`'s mutex names are.

**Dead vs wedged are not the same failure and must not get the same response.** One adopter's watchdog is deliberately **alert-only**: auto-killing a process that is listening but not answering could mask whatever is actually wrong, and the failure mode wasn't understood well enough to automate. A second one keeps that precedent and splits the cases — the decision lives in the caller's `on_wedge`, never inside the watchdog:

| Symptom | Detection | Response |
|---|---|---|
| **starting** — our own child is alive, inside its startup window | `guard.is_starting()` | back off: breadcrumb + `rearm()`, never spawn or alert |
| **dead** — not listening at all | `manager.is_port_in_use()` is False | `guard.respawn(...)`, then `rearm()` |
| **wedged** — listening, `/healthz` silent | port in use but the probe fails | toast + breadcrumb only; recovery stays a human clicking *Restart webapp* |

**Every spawn goes through one `RespawnGuard`, or copies stack.** On a slow boot (after an unclean reboot) a child is still importing when the next probe fails. A handler that spawns again leaves both alive, and on Windows both can bind the port, so requests land on a random copy. A `manager.start(wait=True)` makes it worse: it raises on its readiness timeout with the child still running, and the next `Popen` overwrites the only reference to it. The guard owns the one child the tray spawned:

- `respawn(spawn)` refuses (`RespawnOutcome.STARTING`) while the child spawned last is alive and younger than the startup window (`DEFAULT_STARTUP_WINDOW_S`, 300 s).
- Past the window it stops that child **and its process tree** (`taskkill /T /F`), names the stopped pid in the breadcrumb, then spawns. A child that survives the stop raises instead of getting a sibling.
- Each child stopped for never getting healthy doubles the next child's window (capped at 8×), so a boot slower than 300 s is backed off rather than cut short forever; `guard.mark_healthy()` in `on_recover` resets it.
- `spawn` returns the new pid **without waiting for readiness** (`manager.start(wait=False).pid`); readiness is the probe's job. A spawn made elsewhere (the tray-menu restart) is reported with `guard.track(pid)`.
- Liveness is checked by process identity (creation time on Windows), so a pid the OS reused for another process is never stopped.

**A stopped child gets a bounded wait, not an instant check.** On macOS and Linux `SIGTERM` only asks, and an exited child stays a zombie that still answers signal 0 until its parent reaps it. The guard therefore reads an exited, unreaped child as gone and polls for up to 10 s after the stop; only a child still running then blocks the spawn.

**`rearm()` is what stops a failed respawn going silent forever.** The watchdog is edge-triggered: `on_wedge` fires once and does not fire again until a *recovery* re-arms it. A handler that respawned and failed would therefore wait for a recovery that a genuinely-dead process can never produce on its own. Calling `rearm()` from inside the handler says "I acted; re-evaluate me next tick".

**The watchdog is a declared four-state machine** (`WatchState`, read-only through `watchdog.state`; the one transition function is `next_watch_state`, declared as `tray-watchdog` in `.fleet.toml` `[[state_machines]]`). A tooltip or status route reads `state`; it never re-derives the mode from private fields.

| State | Meaning | Reached by |
|---|---|---|
| `healthy` | no failing probe on the books | start, or any passing probe |
| `failing` | failing probes, below the threshold, no alert yet | a failing probe |
| `wedged` | at or past the threshold, `on_wedge` fired, awaiting a recovery | the threshold probe |
| `rearmed` | at or past the threshold, alert already sent, handler called `rearm()` | `rearm()` from `wedged` |

| From | Probe passes | Probe fails |
|---|---|---|
| `healthy` | `healthy` | `failing`, or `wedged` when the threshold is 1 (fires `on_wedge`) |
| `failing` | `healthy`, silent | `failing`, or `wedged` at the threshold (fires `on_wedge`, then `on_failing`) |
| `wedged` | `healthy`, fires `on_recover` | `wedged`, fires `on_failing` |
| `rearmed` | `healthy`, fires `on_recover` | `wedged`, fires `on_wedge` again, then `on_failing` unless the handler re-armed |

`rearm()` moves `wedged` to `rearmed` and does nothing in any other state. A recovery fires `on_recover` from both alerted states, because the owner already got the wedge alert: a respawn that failed and a webapp that later came back still ends in a "recovered" line. A state and count pair that cannot occur (`healthy` with failures, `wedged` below the threshold) raises `ValueError` rather than being read as the nearest legal state.

**`on_failing(count)` is the level-triggered counterpart, for a recovery policy that outlives the first alert.** Pass it as the optional `on_failing=` constructor argument and it fires on every failed probe while the watchdog is alerted — on the alert tick itself (right after `on_wedge`) and on each failing tick after it — with the running consecutive-failure count. It stops at the first success and starts over at the next alert. Use it for "restart once the service has been failing past a grace period" or a back-off retry: the callback owns the grace period and the retry, the watchdog stays ignorant of both. Unlike `rearm()` it needs no state in the handler and does not re-fire `on_wedge`. A handler that calls `rearm()` has declared itself un-alerted (`rearmed`), so no `on_failing` call follows on that tick. Omitted (the default `None`), the watchdog behaves exactly as without it.

The canonical wiring, at the end of `run_tray()`:

```python
from app.tray.watchdog import (
    DEFAULT_STARTUP_RETRY_DELAYS_S, BreadcrumbLog, HealthWatchdog, RespawnGuard,
    retry_with_backoff,
)

# The breadcrumb file is the ONLY durable record under pythonw. Gitignored (*.log).
wd_log = BreadcrumbLog(PROJECT_ROOT / "webapp" / "watchdog.log")
guard = RespawnGuard(wd_log)                      # owns the one webapp child

def _spawn() -> int:
    return manager.start(wait=False).pid          # the pid, before readiness

def _on_start_attempt_failed(attempt: int, exc: BaseException) -> None:
    wd_log(f"webapp start attempt {attempt} failed: {exc}")

def _start() -> None:
    try:
        retry_with_backoff(
            lambda: guard.respawn(_spawn),
            DEFAULT_STARTUP_RETRY_DELAYS_S,
            _on_start_attempt_failed,
        )
        wd_log("webapp spawned")
    except Exception as exc:                      # exhausted -- loud, not silent
        wd_log(f"webapp start FAILED permanently: {exc}")
        _notify("<app> start failed", str(exc))

threading.Thread(target=_start, daemon=True).start()

watchdog_stop = threading.Event()

def _on_wedge(count: int) -> None:
    if guard.is_starting():                       # our child is still booting -> back off
        wd_log(f"webapp pid {guard.pid} still starting ({count} failed probes)")
        watchdog.rearm()
        return
    if manager.is_port_in_use():                  # wedged -> alert only
        wd_log(f"webapp wedged ({count} consecutive failures) -- listening, not answering")
        _notify("<app> webapp wedged", "Use Restart webapp")
        return
    wd_log(f"webapp not listening ({count} consecutive failures) -- respawning")
    try:                                          # dead -> stop our old child, then spawn
        guard.respawn(_spawn)
    except Exception as exc:
        wd_log(f"webapp respawn failed: {exc}")
    watchdog.rearm()                              # re-evaluate next interval either way

def _on_recover() -> None:
    guard.mark_healthy()
    wd_log("webapp health recovered")

watchdog = HealthWatchdog(manager.is_reachable, _on_wedge, _on_recover)
threading.Thread(target=watchdog.run, args=(watchdog_stop,), daemon=True).start()
# ... and watchdog_stop.set() on tray shutdown.
```

Notes that matter:

- **Start the webapp on a background thread** so the tray icon still appears while uvicorn boots — the retry schedule (5 s / 15 s / 30 s) otherwise delays the tray by up to 50 s.
- **The first probe fires after one full interval**, not immediately, so the watchdog doesn't race the spawn it supervises.
- **The default threshold (3 consecutive failures at 60 s)** absorbs a normal tray-menu restart without a false alarm.
- **`is_reachable` must be a real `/healthz` round-trip**, not "is the port bound" — the port check is precisely what cannot see a wedge.
- **Breadcrumb writes are best-effort and never raise**; a full disk must not take the tray down. The file rotates to `watchdog.log.1` past ~1 MB so a tray running for months doesn't grow one unbounded.

## Re-adoption and child lifecycle on restart

The port-reclaim sweep only ever **reclaims** (kills stale port-holders). A correct restart is the fuller **adopt / reclaim / spawn**:

- **Adopt** the owned children already up *and healthy* (re-attach, don't kill-and-respawn) — and reload cache/assets as part of normal boot.
- **Reclaim** the stale ones (a port-holder under this `.venv` that is unhealthy or that the fresh tray supersedes).
- **Spawn** only what is actually missing.

"Don't spawn it 20 times" is exactly this: discover-then-decide, never blind-spawn.

**Child-lifecycle classes — classify every tray child as one of:**

| Class | Examples | On tray restart |
|---|---|---|
| **owned-and-cycled** | the uvicorn webapp, a worker, cloudflared | dies + respawns to pick up new code (or is adopted if already healthy); its port **is** in the reclaim list and it lives **inside** the tray's process subtree, so the `/T` subtree kill cleans it up |
| **linked-but-independent** | a launcher's session-host + its PTY-backed shells, externally-launched apps | must **survive** the restart and re-attach; **spawned re-parented out of the tray subtree** (via `cmd /c start`, *not* a creation flag) so `taskkill /T` can't reach them; never in the reclaim sweep |

**The detach + re-adopt mechanism is what makes a `/T` restart safe — "must survive" is enforced by *where the child runs*, not by hope.** A linked child spawned as an ordinary tray subprocess is in the tray's subtree, so `tray.bat --restart`'s `taskkill /T /F /PID <tray>` cascades into it and kills it. This is the documented footgun: a `--restart` run from inside a launcher-hosted coding session killed the user's own PTY, because the session-host on `:8446` was a child of the tray supervisor (`feedback_tray_restart_kills_sessions`). The fix is structural, not a warning label: **spawn linked-but-independent children re-parented out of the tray subtree** so they are not in the kill tree, and have the **fresh tray re-adopt them on start** by port/identity. **Re-parenting is the load-bearing detail — and `CREATE_NEW_PROCESS_GROUP` / `DETACHED_PROCESS` do NOT achieve it** (empirically verified: `taskkill /T` walks the parent-child *PID tree*, which those creation flags don't change, so the child is still killed). The reliable way on Windows is to launch through an intermediary that exits, orphaning the child out of the tray's tree — e.g. `cmd /c start "" /b <pythonw> launcher.py session-host` (cmd exits, the session-host's parent is gone, `/T` can't reach it). The adopt side is the same race-safe adopt-or-spawn as the webapp (adopt if healthy, reclaim only if stale). Then one `tray.bat --restart` is deterministic *and* safe: it `/T`-kills the tray + the owned-and-cycled subtree (webapp, cloudflared), reclaims owned ports (orphan-proof), and starts a fresh tray that **adopts the surviving detached children and respawns the cycled ones with new code** — safe to run even from inside a session the tray's session-host is hosting, because that session-host is no longer in the kill tree.

The launcher app is the motivating case and the only fleet tray with linked children: its session-host (`:8446`) must live *outside* the tray subtree (detached) and be adopted on start. Every other fleet tray has only owned-and-cycled children, so a `/T` restart is already safe for them today. The reclaim list holds *only* owned-and-cycled ports; mutex-shared and linked-preserved ports stay out of it. Until a tray with linked children is detach-compliant, its `CLAUDE.md` `## This repository` must say so — and `tray.bat --restart` stays a confirm-first operation there.

## The agent-side contract: invoke + bounded-verify, never re-derive

The agent side is where the 10–20-minute hangs actually lived. The intelligence (which ports, which children, what to reclaim) belongs in the app's `--restart`, which already holds it; the agent must **delegate**, not reconstruct:

1. **Invoke `python -m src.restart_check restart --port <port>`** — the *single* canonical restart, the same command for every tray (only the port differs), identical from Git Bash, PowerShell and cmd. It starts the repo's `tray.bat --restart` by absolute path, because the bare name is found by no shell when `NoDefaultCurrentDirectoryInExePath=1` and Git Bash `cmd.exe /c "tray.bat --restart"` exits 0 without entering the script (the failure table is in `long-lived-process-conventions.md`). It does steps 2 and 3 below itself, so a finisher that runs it needs nothing else. **By hand, fire-and-forget** — `.\tray.bat --restart` in PowerShell, `./tray.bat --restart` in Git Bash. A tray launcher is long-lived and holds the console it starts in; run as a normal foreground tool call it never returns and burns the tool timeout. The `.bat`'s relaunch is already detached (`start "Title" pythonw …` returns immediately), so the *agent* must also call it non-blocking (background/detached) so the tool returns at once. **Safety precondition:** this is safe for any tray whose linked-but-independent children are detached + adopted (per the section above) — true for every tray with only owned-and-cycled children. For a tray that still hosts linked children *in its subtree* (until it is made detach-compliant), `--restart` will kill them; its `CLAUDE.md` flags this and the agent must confirm first.
2. **Verify with a bounded poll of the build signal.** Poll `GET /api/version` (live `git_sha` + asset hash) with a **hard timeout and attempt cap** (e.g. ≤30 s / fixed attempts), then **fail loud**. A slow or failed boot must become a fast, explicit failure — never an open-ended wait.
3. **Assert `git_sha == HEAD`** and report the build line. A health check alone is not enough — a stale process answers `/healthz` fine.

No `Get-NetTCPConnection`/PID-hunting in the agent skill: that logic lives in `--restart`. A hand-rolled kill only catches the one listener it finds and misses the orphan the reclaim sweep exists to kill. The same recipe is mandated agent-side in the scaffold `CLAUDE.md` ("Restart and verify before hand-off") and in the `/issue-finish` finisher.
