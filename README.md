# Project Scaffolding

A starter to clone for a **Streamlit app + Python pipelines** project, and the fleet's canonical source of vendored web-app and site components, `src/` primitives, gate ratchets and conventions.
Clone this directory, rename it, and start building.

## What you get

- `app/` — Streamlit UI: entry point + view registry, views, theme.
- `src/` — non-UI Python (logger, config, pipelines), reusable from the CLI and tests.
- An **elegant logger** (`src/logger.py`) — one `log.info(...)` call reaches the terminal, a rotating file, and a live Streamlit panel. See [Logger](#logger).
- `app/.streamlit/config.toml` — dark theme + sane server defaults.
- A **light-mode toggle** in the sidebar, CSS overlay, no restart. See [Theming](#theming).
- `launch_app.{bat,sh}` — one-click local launch.
- `launch_server.{bat,sh}` — local launch + Cloudflare Tunnel for public sharing.
- `tray.bat.template` + vendor-verbatim `src/ps_script.py` and `scripts/tray_lifecycle.ps1` (keys `ps_script`, `tray_lifecycle`) — copy-to-adapt tray launcher; AllSigned-safe, standalone. See [`docs/windows-tray.md`](docs/windows-tray.md).
- `scripts/templates/setup.bat` + `src/installer.py` — clone-and-setup installer (manifest keys `setup_bat`, `installer`). See [`docs/installer.md`](docs/installer.md).
- `.github/workflows/ci.yml.template` — copy-to-adapt web-app CI gate (unit + Playwright desktop/phone). See [`docs/ci-conventions.md`](docs/ci-conventions.md) ("Web-app CI template").
- `.github/workflows/nightly-mac.yml` + `scripts/ci/nightly_matrix.py` + `.github/nightly-adopters.example.txt` + `scripts/ci/ios_sim_smoke.py` + `scripts/ci/mac_runner_setup.sh` (+ `scripts/ci/audio_latency_probe.py`, the speech-to-text latency check, and `scripts/tools/routing_audit.py`, the audit of what per-change e2e routing skipped, and `scripts/ci/nightly_mac_fallback.py`, the PC-side trigger that dispatches the workflow when the schedule has not created a run) — the fleet's nightly CI on a self-hosted Mac runner: for each adopter whose `main` changed (all of them on Sunday), its unit suite, WebKit e2e and an iOS Simulator Mobile Safari smoke, built from its `.fleet.toml` `[ci.nightly]` table, with one retry and flakes recorded; `mac_premerge.py`: pre-merge check. See [`docs/mac-runner.md`](docs/mac-runner.md).
- `.github/workflows/main-gate-watch.yml.template` — copy-to-adapt watcher that files a tracking issue when your Actions gate goes red on `main`. See `CLAUDE.md` ("GitHub Actions CI conventions").
- `scripts/gen_tailscale_cert.py` — copy-to-adapt HTTPS cert generator via `tailscale cert`. See [`docs/app-onboarding.md`](docs/app-onboarding.md) §2.
- `app/tray/single_instance.py` — vendor-verbatim named-mutex primitive for tray apps. See [`docs/windows-tray.md`](docs/windows-tray.md) (single-instance gotcha).
- `app/tray/watchdog.py` — vendor-verbatim tray self-heal primitives (manifest key `tray_watchdog`): spawn retry/backoff, dead/wedged health watchdog, breadcrumb log. See [`docs/windows-tray.md`](docs/windows-tray.md) (webapp self-heal gotcha).
- `app/webapp/static/_vendored/` — vendor-verbatim fleet design-system component library (nav, card, modal, switch, toast, usage-log, day-row, ...) for the FastAPI + static PWA shape. See [`app/webapp/static/_vendored/README.md`](app/webapp/static/_vendored/README.md) and `CLAUDE.md` ("Web-app visual identity").
- `app/site/static/_vendored/` + `scripts/site_*.py` — vendor-verbatim components for a fleet web page (a built static site): tokens, header and phone menu, sections, image roles, card, carousel, testimonial, product page, video on tap, pen, footer, plus responsive images, the preview server and the offline site check. See [`app/site/static/_vendored/README.md`](app/site/static/_vendored/README.md); moving a site off a hosted builder: [`docs/site-migration.md`](docs/site-migration.md).
- `tests/e2e/_geometry.py` — vendor-verbatim rendered-geometry design-conformance helper (touch targets, overlap, overflow, sheet clearances, theme matrix). See [`docs/playwright-ui-testing.md`](docs/playwright-ui-testing.md) ("Rendered-geometry design-conformance helper").
- `tests/e2e/_e2e_live_guard.py` — vendor-verbatim e2e live-instance guard (manifest key `e2e_live_guard`): refuses to drive a port already live unless the caller opts in. See `CLAUDE.md` ("End-to-end UI testing" — regression suite).
- `tests/e2e/_surface.py` — vendor-verbatim design-surface capture hook (manifest key `surface_capture`) for `/design-review`'s screenshot inventory. See [`docs/playwright-ui-testing.md`](docs/playwright-ui-testing.md) ("Design surface capture").
- `tests/e2e/_shot.py` + `scripts/shot_baseline.py` — vendor-verbatim screenshot baseline (manifest keys `shot_capture`, `shot_baseline`): phone/desktop, light/dark, diffed against committed PNGs. See [`docs/playwright-ui-testing.md`](docs/playwright-ui-testing.md) ("Screenshot baseline").
- `tests/e2e/_layout_lint.py` — vendor-verbatim layout lint (manifest key `layout_lint`): captures each changed UI state at phone/desktop x light/dark outside the checkout and fails on overflow, clipped text, overlap, off-screen or small tap targets. See [`docs/playwright-ui-testing.md`](docs/playwright-ui-testing.md) ("Layout lint").
- `tests/e2e/_browser_sweep.py` — vendor-verbatim post-run sweep for leaked Playwright browser helpers. See [`docs/playwright-ui-testing.md`](docs/playwright-ui-testing.md) ("Post-run sweep for leaked browser helpers").
- `tests/e2e/_loopback.py` — vendor-verbatim loopback discipline for the e2e harness (manifest key `e2e_loopback`): answers the harness server's static GETs inside each browser context so a run opens no sockets to it, and reports `ERR_ADDRESS_IN_USE` as `PORT POOL EXHAUSTED`. See [`docs/playwright-ui-testing.md`](docs/playwright-ui-testing.md) ("Keeping the harness off the loopback port pool").
- `tests/e2e/_paced_browser.py` — vendor-verbatim paced browser for any capture or design walk (manifest key `paced_browser`): one reused context and page, a hard cap of 4 parallel pages, and a pause while TIME_WAIT on the target port is above a budget; the conventions ratchet's `browser-per-iteration` rule fails a context opened per loop pass. See [`docs/playwright-ui-testing.md`](docs/playwright-ui-testing.md) ("One paced, reused browser for every walk").
- `tests/background/_join_background.py` — test join helper (`join_background`): [join-not-poll](docs/join-not-poll.md).
- `tests/e2e/conftest.py`'s `_neutral_driver_cwd` — roots the Playwright driver in `%TEMP%` so a wedged helper can't pin the worktree. See [`docs/playwright-ui-testing.md`](docs/playwright-ui-testing.md) ("Freeing a pinned directory").
- `src/pooled_http.py` — vendor-verbatim pooled outbound HTTP client (manifest key `pooled_http`): keep-alive session + single-retry dispatch. See `CLAUDE.md` ("Outbound-connection discipline").
- `src/ports_scan.py` — vendor-verbatim listener scan (manifest key `ports_scan`); a failed scan is unknown. See [`docs/listener-scan.md`](docs/listener-scan.md).
- `src/request_timing.py` — vendor-verbatim request-timing middleware (manifest key `request_timing`): `Server-Timing` queue/worker split, slow and over-budget lines, timed named pools; with the `poll` helper and the `tests/e2e/budget/_request_budget.py` probe it makes up the [polling budget](docs/polling-budget.md).
- `src/usage_log.py` + `scripts/usage_summary.py` — vendor-verbatim server half of the local-only usage log (manifest key `usage_log`). See `CLAUDE.md` ("Usage log").
- `src/usage_log_starlette.py` — vendor-verbatim Starlette route for the usage log, with `GET` limited to the owner (manifest key `usage_log_starlette`). See the usage-log [README](app/webapp/static/_vendored/usage-log/README.md) ("Starlette apps").
- `app/webapp/serve.py` — vendor-verbatim HTTP/2 launch module (manifest key `webapp_serve`): `python -m app.webapp.serve` serves the app with hypercorn (`h2` + `http/1.1` by ALPN over the TLS cert) and keeps `--server uvicorn` as the HTTP/1.1 fallback. See [`docs/webapp-pwa-conventions.md`](docs/webapp-pwa-conventions.md) ("Webapp PWA HTTP/2 launch").
- `src/compression.py` — vendor-verbatim stream-safe gzip middleware (manifest key `compression`). See [`docs/webapp-pwa-conventions.md`](docs/webapp-pwa-conventions.md).
- `src/shell_etag.py` — vendor-verbatim shell revalidation (manifest key `shell_etag`): `shell_response(request, stamped_html)` answers a matching `If-None-Match` with a bodiless `304`, under a weak `ETag` over the stamped HTML. See [`docs/webapp-pwa-conventions.md`](docs/webapp-pwa-conventions.md).
- `src/login_lockout.py` — vendor-verbatim per-client login lock-out: `429` + `Retry-After` after repeated wrong passwords, one owner alert per guessing streak (manifest key `login_lockout`). See the sign-in sheet's [README](app/webapp/static/_vendored/sign-in/README.md) ("Server side").
- `src/password.py` — vendor-verbatim app sign-in password (manifest key `password`): one salted hash, its check and `python -m src.password set`. See the sign-in sheet's [README](app/webapp/static/_vendored/sign-in/README.md) ("The password").
- `src/subject_text.py` — vendor-verbatim reply/forward subject-prefix stripper (manifest key `subject_text`, colon required).
- `src/no_window.py` — vendor-verbatim `CREATE_NO_WINDOW` subprocess-flag definitions, `NO_WINDOW` and `NEW_GROUP_NO_WINDOW` for a `CTRL_BREAK_EVENT` child (manifest key `no_window`). See `CLAUDE.md` ("Windows console-subprocess suppression").
- `src/runtime_data.py` — vendor-verbatim runtime-data location resolver (manifest key `runtime_data`), so always-on SQLite writes land on a fast local drive. See `CLAUDE.md` ("Runtime data lives on a fast drive").
- `src/fleet_root.py` — vendor-verbatim fleet-root resolver (manifest key `fleet_root`): `fleet_root()` from `FLEET_ROOT`, a machine-local config, or the checkout's parent, never a drive letter. See [`docs/conventions-ratchet.md`](docs/conventions-ratchet.md) (`no-drive-path`).
- `src/resource_probe.py` + `tests/soak/_resource_soak.py` — vendor-verbatim thread/handle/RSS sampler with a runtime breadcrumb, and the gate soak that fails a webapp leaking threads or handles (manifest keys `resource_probe`, `resource_soak`). See [`docs/long-lived-process-conventions.md`](docs/long-lived-process-conventions.md) ("Resource soak").
- `src/build_info.py` — vendor-verbatim process build-identity capture (manifest key `build_info`). See `CLAUDE.md` ("Restart/deploy coverage — merged is not shipped").
- `src/restart_check.py` — vendor-verbatim shell-neutral tray restart (key `restart_check`): fails unless a new process serves `HEAD`.
- `src/self_restart.py` — vendor-verbatim server half of the page-foot restart (manifest key `self_restart`): `GET`/`POST /api/restart` behind the app's own auth, runs only targets declared in code, through a runner detached from the tray's process tree, and records each ending. See the page-foot [README](app/webapp/static/_vendored/page-foot/README.md) ("Restart from the readout").
- `src/self_update.py` — vendor-verbatim update half of that restart (manifest key `self_update`, required by `self_restart`): the update check, the Pull that keeps a live file the update stops tracking, a `recovery` step on every answer but `pulled`, and the terminal pull `python -m src.self_update pull`. Stdlib only, so the untrack pull ratchet can replay the deployed copy.
- `src/google_oauth/` — vendor-verbatim Google access (manifest key `google_oauth`): one shared OAuth client, one token per app, a Settings row. See [`docs/google-oauth.md`](docs/google-oauth.md).
- `src/doc_capture/` — vendor-verbatim doc-capture screenshot engine + README "tour" regen. See [`src/doc_capture/README.md`](src/doc_capture/README.md).
- `brand/` + `scripts/tools/brand_gen.py` — the fleet icon/brand generator (favicon, PWA icons, tray `.ico`, Stream Deck button). See [`docs/brand-icons.md`](docs/brand-icons.md).
- `CLAUDE.md` so AI coding agents can extend the project safely; `AGENTS.md` is a one-line pointer to it for non-Claude tools.
- `.fleet.toml` — this repo's card on the fleet architecture map. **After cloning, replace its values** with your repo's own. Schema: `fleet-config/architecture/README.md`.
- `scripts/ratchets/*_ratchet.py` (stages: [Verification gate](#verification-gate)) — opt-in, vendor-verbatim baseline-and-ratchet gate stages (flat in an adopter's `scripts/`); each fails only on a new hit past its committed baseline, and each is documented on its own page in `docs/`. Adopting them in any repo, fleet or not, with `scripts/tools/adopt_ratchets.py` and the cross-platform `scripts/ratchets/run_ratchets.py`: [`docs/adopting-ratchets.md`](docs/adopting-ratchets.md). Every rule of every ratchet, by category, with code: [`docs/ratchet-catalog.md`](docs/ratchet-catalog.md).
- `scripts/ratchets/test_value_ratchet.py` and, in `scripts/ledger/`, `unit_ledger.py`, `spawn_probe/`, `unit_ledger_pytest.py`, `weekly_burst.py` — opt-in, vendor-verbatim test value family: a per-unit run ledger, a ratchet that runs after the tests (new tests show their value, spawns and flakes only shrink) and the weekly burst for burn/load proofs, the fresh-clone re-run and the coverage map. See [`docs/test-value-ratchet.md`](docs/test-value-ratchet.md).
- `scripts/box_lock_gate.ps1` — vendor-verbatim wrapper that runs the gate under `fleet-config`'s shared box load lock, so a CPU-burn proof waits instead of starving the browser stage. See [Verification gate](#verification-gate).
- `scripts/tools/gen_verify_skill.py` + `scripts/tools/verify_skill_templates.py` — generator for a web app's own `verify-<app>` skill. See [`docs/verify-skill.md`](docs/verify-skill.md).
- `.fleet.toml`'s `[components]` table + `scripts/vendored_catalog.py` — the canonical catalog of every vendor-verbatim component this scaffold publishes. See [`docs/components.md`](docs/components.md).
- `docs/agents/` — the master AGENTS/CLAUDE templates, the adapt prompt and the rollout runbook.
- [`docs/architecture-decisions.md`](docs/architecture-decisions.md) — the register of standing architecture decisions, one `adr` issue each.
- [`docs/owner-decisions.md`](docs/owner-decisions.md) — grill rounds and proposal reports.
- [`docs/glossary.md`](docs/glossary.md) — the glossaries and their format.
- [`docs/ux-surface-map.md`](docs/ux-surface-map.md) — the per-app map of every user-facing surface (the `docs/ux-surfaces.yaml` schema, stable ids, the `data-surface` attribute in code, the generated page with one diagram per area), with the copy-to-start [`docs/templates/ux-surfaces.yaml`](docs/templates/ux-surfaces.yaml).
- [`docs/implicit-state-machines.md`](docs/implicit-state-machines.md) — what an implicit state machine is, how to spot one (signs, a deterministic scan then an agent deep-dive), and the declared-state shape that replaces it.
- [`docs/repo-layout.md`](docs/repo-layout.md) — where code goes: canonical tree, placement rules, extra roots per repo shape.
- [`docs/layout.md`](docs/layout.md) — this repo's own layout: its folders and where new code goes.
- `docs/playwright-ui-testing.md` — the two-loop browser-testing recipe (headed agent verification + optional headless regression suite).
- `docs/shared-chrome-profile.md` — serializing access to a persistent Chrome profile shared across jobs.
- `docs/windows-tray.md` — canonical `tray.bat` shape: idempotent single-instance start, orphan-proof `--restart`.
- `docs/app-onboarding.md` — playbook for a new self-hosted PWA app from this scaffold.

## Setup

Install and first run, step by step: [docs/start-here.md](docs/start-here.md); how the repo works behind the screens: [docs/quick-reference.md](docs/quick-reference.md). The venv is never activated: every command calls its interpreter by path, so it copy-pastes into a script, a hook or an agent tool call.

### Agent setup after cloning

`AGENTS.md` points to the maintained `CLAUDE.md`; keep both committed. This scaffold seeds no executable project skills. When adopting existing root or package skills, keep one source per skill and follow [Portable project skills](docs/agents/project-skills.md) to inspect native discovery, preserve private context and real agent directories, and recreate only the missing scoped links. Ignored links are local onboarding artifacts and must be recreated for each clone/worktree. That reference includes the Claude/Codex/Pi/Grok evidence matrix and collision/ignore checks; fleet-wide installation belongs to `fleet-config`.

## Run

```bash
# Local (opens browser)
launch_app.bat            # Windows
./launch_app.sh           # macOS / Linux

# Share via Cloudflare Tunnel
launch_server.bat         # Windows
./launch_server.sh        # macOS / Linux
```

Or directly:

```bash
.venv/Scripts/python.exe -m streamlit run app/app.py   # Windows
./.venv/bin/python -m streamlit run app/app.py         # macOS / Linux
```

Standalone pipeline run (no UI):

```bash
.venv/Scripts/python.exe -m src.pipelines.example_pipeline   # Windows
./.venv/bin/python -m src.pipelines.example_pipeline         # macOS / Linux
```

## Layout

```
app/
  .streamlit/config.toml    default (dark) theme + server defaults
  styles/light.css          light-mode overlay (runtime-injected)
  app.py                    Streamlit entry: page config,
                            st.navigation + light/dark toggle
  log_panel.py              Streamlit live/one-shot log panels over the logger's ring buffer
  views/                    one render() per file (welcome, ...)
  tray/single_instance.py   vendor-verbatim named-mutex primitive for tray apps
  tray/watchdog.py          vendor-verbatim tray self-heal primitives (spawn retry/backoff, health watchdog, breadcrumb log)
  site/static/_vendored/    vendor-verbatim web-page (static site) components (site-tokens/, site-base/, site-header/, site-section/, site-image/, site-video/, site-button/, site-card/, site-testimonial/, site-carousel/, site-product/, site-pen/, site-footer/, site-consent/, site-theme/)
  webapp/serve.py           vendor-verbatim HTTP/2 launch module (hypercorn + uvicorn fallback, selector loop pinned)
  webapp/static/_vendored/  vendor-verbatim web-app UI components (the folder list lives in `_vendored/README.md`)
src/
  config.py                 paths + env-driven settings
  logger.py                 the elegant logger
  no_window.py              the one CREATE_NO_WINDOW flag every spawn imports
  ps_script.py              vendor-verbatim AllSigned-safe PowerShell launcher
  pooled_http.py            vendor-verbatim pooled outbound HTTP client
  ports_scan.py             vendor-verbatim listener scan
  request_timing.py         vendor-verbatim request-timing middleware
  runtime_files.py          repo-local guarded writer for caller-named paths (refuses a code folder at run time)
  runtime_data.py           vendor-verbatim SQLite-location resolver (C:\sqlite\<app>\, off the spinning disk)
  fleet_root.py             vendor-verbatim fleet-root resolver (FLEET_ROOT -> machine config -> checkout parent)
  usage_log.py              vendor-verbatim local-only usage-log router
  usage_log_starlette.py    vendor-verbatim Starlette route for the usage log
  compression.py            vendor-verbatim stream-safe gzip middleware
  shell_etag.py             vendor-verbatim shell ETag + bodiless 304 (`shell_response`, weak tag)
  login_lockout.py          vendor-verbatim per-client login lock-out + guessing alert
  password.py               vendor-verbatim app password: PBKDF2 hash store, check, `python -m src.password set`
  security_routes.py        Settings password route
  subject_text.py           vendor-verbatim reply/forward subject-prefix stripper (`clean_subject`, colon required)
  resource_probe.py         vendor-verbatim thread/handle/RSS sampler + runtime breadcrumb
  build_info.py             vendor-verbatim process build-identity capture (git_sha + built_at, captured once at import)
  health_routes.py          vendor-verbatim /healthz + /api/version router
  self_restart.py           vendor-verbatim page-foot restart
  self_update.py            vendor-verbatim update check + Pull (keeps untracked live files; terminal pull)
  google_connection_routes.py Google status route
  schema_routes.py SQLite structure route
  notify/                   vendor-verbatim Telegram notifier (send_text + factory/config)
  doc_capture/              vendor-verbatim doc-capture screenshot engine + README tour regen
  google_oauth/             vendor-verbatim Google OAuth, Gmail and Calendar
  pipelines/                one run() per file
brand/                      curated, vendor-verbatim Lucide SVG masters + catalog.json (fleet icon identity)
scripts/
  ci/                         scaffold-only nightly-Mac tooling, never vendored: nightly_matrix.py, nightly_mac_fallback.py, ios_sim_smoke.py, audio_latency_probe.py, mac_runner_setup.sh (docs/mac-runner.md)
  tools/                      scaffold-only generators and audits, never vendored: adopt_ratchets.py (copies chosen ratchets + siblings into any repo, declares them in .fleet.toml, writes first baselines); brand_gen.py (render_set(): favicon/apple-touch/maskable/tray/Stream-Deck icons from a brand master); gen_verify_skill.py + verify_skill_templates.py (a web app's own verify-<app> skill); routing_audit.py (nightly audit of what e2e routing skipped); vendored_py39_check.py (the vendored modules read as 3.9 source, a gate stage); state_scoreboard.py + _read + _bugs (implicit-state-machine scoreboard, docs/implicit-state-machines.md)
  ledger/                     the unit ledger and its readers
  ratchets/                   the gate ratchets and siblings (flat in an adopter's scripts/)
    comment_ratchet.py          gate stage: #NNN comment references (and opt-in docstring refs, history phrases) may not rise
    conventions_ratchet.py      gate stage: fleet-convention rule hits may not rise
    runtime_write_ratchet.py    gate stage: write targets under code folders may not rise; probes the test run for runtime files there
    runtime_write_resolve.py    runtime_write_ratchet's sibling: resolves where each write target points
    usage_track_ratchet.py      gate stage: untracked controls and sheets, and built tracking ids, may not rise
    usage_track_scan.py         usage_track_ratchet's sibling: the HTML and JS readers
    ux_surface_ratchet.py       gate stage: data-surface ids and the docs/ux-surfaces.yaml entries may not drift apart
    ux_surface_map.py           ux_surface_ratchet's sibling: reads docs/ux-surfaces.yaml, generates its never-committed page
    design_lint_ratchet.py      gate stage: design drift may not rise
    request_budget_ratchet.py   gate stage: fixed-rate or fast polls and loops, per-request scans, default-pool submits may not rise
    request_budget_scan.py      request_budget_ratchet's sibling: the JS and Python rule readers
    windows_only_ratchet.py     gate stage: tests using a Windows-only API without the windows_only marker may not rise
    probe_fake_ratchet.py       gate stage: probe modules without per-platform fakes may not rise
    port_host_ratchet.py        gate stage: port and machine-local host literals outside the config resolver may not rise
    install_standard_ratchet.py gate stage: missing install-standard pieces may not rise
    clean_tree_ratchet.py       gate stage: paths a start smoke writes into `git status` may not rise
    personal_data_ratchet.py    gate stage: personal data may not rise
    glossary_ratchet.py         gate stage: avoided words may not rise
    unknown_state_ratchet.py    gate stage: failures as empty may not rise
    start_here_ratchet.py       gate stage: a missing start-here or quick-reference page may not rise
    security_ratchet.py         gate stage: new scanner findings (High, or in a touched file) may not rise
    untrack_pull_ratchet.py     gate stage: an untrack the deployed Pull cannot carry is blocked (no baseline)
    dead_code_ratchet.py        gate stage: unreferenced functions, classes, methods may not rise
    doc_refs_ratchet.py         gate stage: dangling doc refs and retired names may not rise (sibling in doc_refs/)
    docs_ratchet.py              gate stage: README byte budget + docs history markers may not rise
    instruction_ratchet.py      gate stage: prompt-audit lint hits, size caps and opt-in shape findings in instruction files may not rise
    instruction_frontmatter.py  the instruction ratchet's sibling: the SKILL.md frontmatter reader (vendored with it)
    instruction_repeats.py      the instruction ratchet's sibling: the repeated-text finder behind the opt-in S-04 rule (vendored with it)
    ratchet_baseline.py         every ratchet's sibling: the baseline in .ratchets/<name>.json
    run_ratchets.py             runs every enabled ratchet, the runtime write probe around a test command; `--files` checks edited files
    static_ratchet.py            gate stage: new duplicate code, unused names or bug/security patterns may not rise
    structure_ratchet.py        gate stage: oversized files/functions, flat folders, src->app imports and misplaced files may not rise
    structure_layout.py         the structure ratchet's sibling: the repo-shape contract
    structure_band.py           the structure ratchet's sibling: the near-limit band's warnings
  box_lock_gate.ps1           vendor-verbatim wrapper: dot-sourced by verify-before-ship.ps1 to hold fleet-config's shared box load lock for the run
  classify_e2e.py             routes the e2e browser phase to skip/static/full from `.fleet.toml`'s [e2e] table
  gen_tailscale_cert.py       copy-to-adapt HTTPS cert generator via `tailscale cert`
  shot_baseline.py             gate stage: recaptured screenshots may not visibly drift from the committed baseline
  usage_summary.py           per-view / per-control / device summary of an app's usage.sqlite3, --time = foreground minutes (exit 2 = no data yet)
  vendored_catalog.py         reads .fleet.toml's [components] table, the vendor-verbatim component catalog
  verify-before-ship.ps1       the one pass/fail pre-ship gate, sequencing every stage above
data/                       input / output / logs (gitignored)
launch_app.{bat,sh}
launch_server.{bat,sh}
tray.bat.template           canonical tray launcher (copy + adapt for tray apps)
.github/workflows/
  ci.yml.template                web-app CI gate: install, unit, Playwright desktop + phone (copy + adapt)
  main-gate-watch.yml.template   red-main issue filer (copy + adapt; needs an Actions gate)
```

See `CLAUDE.md` for the cross-project agent conventions.

## Conventions

### Import rules

- `app/app.py` prepends the project root to `sys.path`, so `from src.X import Y` works everywhere downstream.
- UI code in `app/` imports from `src/`, **never the other way around**.
- `streamlit` is imported only under `app/` — enforced by ruff `TID251` (banned-api in `pyproject.toml`, `app/**` is the one ignore), including imports inside functions. See [`docs/streamlit-conventions.md`](docs/streamlit-conventions.md).
- Views can import siblings as top-level modules (`from views import welcome`) because Streamlit puts `app/` on `sys.path` when it runs `app/app.py`.
- The view directory is named `views/` (not `pages/`) on purpose: Streamlit auto-discovers any subdirectory called `pages/` and adds it to the sidebar, which would duplicate the navigation built in `app.py`.
- Pipelines run standalone with `python -m src.pipelines.<name>` — they must not import from `app/`.

### Views

- One file per view in `app/views/`. Always export `def render() -> None`.
- Register the view in `app/app.py` by appending an `st.Page` entry to `nav_pages` (Streamlit's native multipage navigation renders the sidebar entries automatically).
- `app/app.py` itself only configures the page, renders the sidebar (light/dark toggle), and hands off to `st.navigation` — it does not draw view content directly. The landing view is `app/views/welcome.py` (registered with `default=True`).
- A view should orchestrate; **business logic lives in `src/`** so it can be reused from the CLI or tests.

### Pipelines

- One file per pipeline in `src/pipelines/`. Always export `def run(**kwargs)`.
- Pipelines must **never** call `print()` or `st.*`. They emit progress through the logger so they work the same way from the UI, the CLI, and tests.
- Return a small JSON-serialisable summary dict (counts, timings, output paths). The UI / caller decides how to display it.

### Logger

```python
from src import get_logger

log = get_logger("my_pipeline")
log.info("Loading %d rows", len(rows))
log.warning("Skipping malformed row id=%s", row.id)
log.error("Upload failed", exc_info=True)
```

One call → three sinks:

1. Color-tinted, timestamped terminal output.
2. Rotating file at `data/logs/app.log` (1 MB × 3 backups).
3. In-memory ring buffer that Streamlit views can render live via `app.log_panel.stream_to_streamlit` (runs the work on a background thread and streams its logs into a live panel; see `app/views/pipeline_runner.py` for the canonical usage) or one-shot via `app.log_panel.render_log_panel`.

Do not configure root logging elsewhere — it is set up once in `src/logger.py` and is idempotent.

### Config

Read settings from `src/config.py`, not from `os.environ` directly. Add new keys there with a sensible default so the app boots without a `.env` file.

## Testing

Two layers, both under `tests/`:

- **Unit** (`tests/test_*.py`) — one file per `src/` module, hermetic. Runs in well under a second.
- **Headless e2e** (`tests/e2e/`) — `pytest-playwright` against a real browser. The `streamlit_app` session fixture (`tests/e2e/conftest.py`) **boots a disposable instance and refuses an occupied port**: before booting anything it checks the e2e port through the vendor-verbatim guard (`_e2e_live_guard.py`'s `require_disposable_instance`) and, with no opt-in set, ends the run rather than killing or adopting a process it did not start — a bare `pytest tests/e2e` must never drive a live app. On a free port it boots fresh against the current code on disk via `tests/_streamlit_lifecycle.py`, so the suite can never pass against a stale process. Set `STREAMLIT_E2E_LIVE=1` to explicitly permit reclaiming an occupied port (see below); if a run exits with the guard's refusal, that flag — not a manual kill — is the documented way past it.
  - The suite is fourteen test files, one collected test per file (two in `test_shot_capture.py`, whose `test_gallery_shots` is the capture entry point), so it is **15 collected items against the under-15-per-project target** (recount with `pytest tests/e2e --collect-only -q`). Each test runs its contract's checks as isolated cases (`tests/e2e/_cases.py`: a fresh browser context per case, every failed case named): `test_smoke.py`, `test_geometry_helper.py`, `test_tray_lifecycle_behavior.py`, `test_shot_capture.py`, `test_harness_helpers.py` (the layout lint, the surface capture hook and the helper cwd isolation), the vendored-component harnesses `test_vendored_components.py` (the gallery, with the action-row avatar, the code listing, the day components and the settings group) + `test_vendored_home_head.py` (with the page foot) + `test_vendored_row_menu.py` (with its phone placement) + `test_vendored_nav.py` (with press-and-slide) + `test_nav_offset.py` + `test_vendored_base.py` (the font inheritance and `color-scheme`) + `test_vendored_rec_wave.py` (with the mic notice), `test_vendored_sign_in.py`, and `test_vendored_usage_log.py`. A module that absorbed another keeps the absorbed check bodies in an underscore-prefixed `_<name>_checks.py` beside it and lists them as cases. Expand per the regression-suite rules in `CLAUDE.md` ("End-to-end UI testing") — the target is under 15 tests *per project*; this scaffold carries more because it is also the proving ground for the vendor-verbatim primitives it ships.
  - `test_tray_lifecycle_behavior.py` is the odd one out — no browser, Windows-only, `pytest.mark.slow` — it drives the real `tray.bat.template` + `scripts/tray_lifecycle.ps1` through a cold-start/restart/verify cycle; see `docs/windows-tray.md`. `test_geometry_helper.py` proves the vendor-verbatim rendered-geometry helper against hermetic twin fixtures (needs a one-time `playwright install webkit` for its two-engine run); see `docs/playwright-ui-testing.md` ("Rendered-geometry design-conformance helper").

One-time setup:

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m playwright install chromium
```

Run (POSIX: swap `.\.venv\Scripts\python.exe` for `./.venv/bin/python`):

```powershell
& .\.venv\Scripts\python.exe -m pytest                      # everything
& .\.venv\Scripts\python.exe -m pytest --ignore=tests/e2e    # unit only, fast
& .\.venv\Scripts\python.exe -m pytest tests/e2e             # e2e only
```

The e2e port is `STREAMLIT_E2E_PORT` in `tests/_streamlit_lifecycle.py` (default `8766`) — change it per project so two scaffolded projects don't collide.

`STREAMLIT_E2E_LIVE=1` is the one opt-in that lets the fixture **act on** that port when something is already listening on it — a kill + fresh restart through this repo's own `ensure_fresh_streamlit` helper, never a by-hand kill. Unset (the default), an occupied port is a hard refusal with a message naming the flag, not a silent adoption. Opt-**in** on purpose: forgetting an opt-*out* flag is what silently re-enables driving a live app. This scaffold's Streamlit dev server is stateless and cheap to restart, which is what makes reclaiming a legitimate choice here — a host holding user state (a session-host, a worker with in-flight jobs) gets its own disposable instance unconditionally instead. See `CLAUDE.md` ("End-to-end UI testing").

```powershell
$env:STREAMLIT_E2E_LIVE = "1"; & .\.venv\Scripts\python.exe -m pytest tests/e2e
```

**Force-restart the dev Streamlit yourself** — the same thing the e2e fixture does *under `STREAMLIT_E2E_LIVE=1`*, handy when an edit isn't showing up in the browser:

```powershell
& .\.venv\Scripts\python.exe -c "from tests._streamlit_lifecycle import ensure_fresh_streamlit; ensure_fresh_streamlit()"
```

### Verification gate

`scripts/verify-before-ship.ps1` is the one pass/fail pre-ship gate — run it before declaring any change done:

```powershell
& .\scripts\verify-before-ship.ps1
```

It sequences, fail-fast: **byte-compile** → **ruff** (whole repo) → the opt-in **ratchets**, each failing only on a measure that rises above its committed baseline: [static](docs/static-ratchet.md) → [comment](docs/comment-ratchet.md) → [docs](docs/docs-ratchet.md) → [structure](docs/structure-ratchet.md) → [instruction](docs/instruction-ratchet.md) → [doc refs](docs/doc-refs-ratchet.md) → [dead code](docs/dead-code-ratchet.md) → [conventions](docs/conventions-ratchet.md) → [runtime write](docs/runtime-write-ratchet.md) → [usage track](docs/usage-track-ratchet.md) → [ux surface](docs/ux-surface-ratchet.md) → [request budget](docs/request-budget-ratchet.md) → [windows only](docs/windows-only-ratchet.md) → [probe fake](docs/probe-fake-ratchet.md) → [port host](docs/port-host-ratchet.md) → [install standard](docs/install-standard-ratchet.md) → [clean tree](docs/clean-tree-ratchet.md) → [personal data](docs/personal-data-ratchet.md) → [glossary](docs/glossary-ratchet.md) → [unknown state](docs/unknown-state-ratchet.md) → [start here](docs/start-here-ratchet.md) → [security](docs/security-ratchet.md) → **mypy `--strict`** (vendor-verbatim primitives only) → **py39** (the same modules read as Python 3.9 source; [Python 3.9 floor](docs/components.md)) → **pytest (unit, non-e2e)** → **routed e2e** → **request budget on WebKit** (as the Mac nightly runs them; `[NOT RUN]` without WebKit, [Also on WebKit](docs/polling-budget.md)) → **shot baseline** (the browser slice's screenshots against the committed ones, [Screenshot baseline](docs/playwright-ui-testing.md)) → **runtime write probe** (fails on a file the test stages left under a code folder). Strictness lives in `pyproject.toml` (ruff adds `UP`, mypy is `strict`); the script only sequences the tools. The whole run holds the shared box load lock through `scripts/box_lock_gate.ps1`.

**The last stdout line of a gate run is `GATE-RESULT: PASS` or `GATE-RESULT: FAIL`**, on every path that can still run code: the pass, a failed stage, a missing `.venv`, a box load lock not taken in time (exit 3, printed by `box_lock_gate.ps1` since the inner gate never ran), and an unhandled terminating error (a script-scope `trap` prints the error on stdout first, since the `Stop` preference would otherwise send it to stderr only). Exit codes are unchanged, 0 for a pass and 1 for anything else. A pipeline reports its last command's status, so `verify-before-ship.ps1 | tail -40` turns a red run green: do not pipe the gate when its exit code matters, and a caller that cannot avoid a pipe asserts on that line. A run with no `GATE-RESULT:` line is not a pass; it was killed or timed out.

The mypy stage gates **vendor-verbatim primitives** — modules like `app/tray/single_instance.py` and `scripts/classify_e2e.py` that consumers copy byte-identical and run through *their* `ruff` + `mypy --strict` gates. Gating them here means a canonical primitive can never ship lint- or type-dirty and redden every consumer's CI. When you add a new vendored primitive, add it to `.fleet.toml`'s `[components]` table — `tests/test_vendored_catalog.py` is the anti-drift guard.

The final **routed e2e** stage is diff-proportionate ([`docs/e2e-routing.md`](docs/e2e-routing.md)): instead of always running the whole `tests/e2e` browser suite, `scripts/classify_e2e.py` maps the branch's changed files to a tier declared in `.fleet.toml`'s `[e2e]` table — `skip` (backend/docs-only diff → no browser suite), `static` (inert assets → the narrow smoke target), or `full` (real UI/behaviour, or **any** unrecognized/mixed/empty diff → the whole suite). Routing is fail-safe: uncertainty always runs `full`. It only ever narrows an already-narrow diff, never an unmatched one.

## Extending the scaffold

- **New view** → create `app/views/<name>.py` with `render()`, append `st.Page(<module>.render, title=..., icon=...)` to `nav_pages` inside `app/app.py`.
- **New pipeline** → create `src/pipelines/<name>.py` with `run(...)`, log via `get_logger("<name>")`.
- **New shared helper** → put it under `src/` and re-export from `src/__init__.py` if it is part of the public surface.
- **New dependency** → add to `requirements.txt` (follow the existing version-specifier style), then re-run `pip install -r requirements.txt` in `.venv`.

## What NOT to do

- Don't sprinkle `print()` for progress — use the logger.
- Don't import Streamlit anywhere in `src/`, not even lazily inside a function — ruff `TID251` fails the gate. Streamlit-only helpers belong under `app/` (e.g. `app/log_panel.py`).
- Don't hardcode paths. Build them off `src.config.ROOT_DIR`, `INPUT_DIR`, `OUTPUT_DIR`, `LOG_DIR`.
- Don't add per-project files to this scaffold itself. Clone it, rename, and customise downstream.

## Theming

The app ships two themes: **dark** (default) and **light** (sidebar
toggle). They are implemented with two *different* mechanisms on
purpose — not an oversight:

| Theme | Where it lives                | Mechanism                       |
| ----- | ----------------------------- | ------------------------------- |
| Dark  | `app/.streamlit/config.toml`  | Streamlit native theme config   |
| Light | `app/styles/light.css`        | Runtime CSS overlay (`st.markdown`) |

**Why the asymmetry?**

- `config.toml` is Streamlit's *native* theme mechanism. It sets the
  CSS variables that propagate through the entire component tree —
  including charts, internal widget states, and elements that don't
  expose a stable `data-testid`. That's what you want for the default.
- `config.toml` is read **once at server startup**, so it can't be
  toggled at runtime. A light/dark switch therefore *has* to be an
  overlay: a stylesheet injected into the DOM on demand.
- The overlay is a pragmatic bag of `!important` overrides that only
  reaches selectors visible in the DOM. It's good enough to flip
  surface colors, but it won't cleanly re-theme things like Plotly
  charts or Streamlit's internal color variables.

**Practical rule:** the theme you want as default goes in
`config.toml` (complete, native). The alternate theme goes in
`app/styles/*.css` (runtime-switchable, pragmatic). If you want
*light* as the default instead, swap them: set the light palette in
`config.toml` and write a `dark.css` overlay.

**Extending:**

- Tweak colors in [`app/styles/light.css`](app/styles/light.css) —
  plain CSS with full editor support.
- Add more overlays by dropping another `.css` file in `app/styles/`
  and calling `_inject_css("name.css")` from `app/app.py`.
- Selectors target Streamlit's `data-testid` attributes (e.g.
  `[data-testid="stTextInput"] input`) and BaseWeb's `data-baseweb`
  attributes (e.g. `[data-baseweb="select"]`). These are stable in
  practice but not a public API — re-check after major Streamlit
  upgrades.
