# Architecture decisions

The register of every standing architecture decision in the fleet. Read it before building: if a decision here covers what you are about to do, follow it. For a human-readable tour of what each app does, the layers and how work flows, see the [fleet guide](https://github.com/ferraroroberto/fleet-config/blob/main/docs/fleet-guide.md).

## How it works

An architecture decision record (ADR) here is one GitHub issue in this repo labelled `adr`, holding one decision. The issue holds the full reasoning; this page holds the decision in force, in about 150 words, with a link to the issue.

- **One template**, for the entry and the issue body: `Status` (Proposed, Accepted, Superseded or Deprecated), `Decided` (the date the owner took it), `Supersedes` / `Superseded by` where they apply, then Context, Decision, Consequences and Enforcement. Mechanics belong in the ratchet or topic doc, linked from the entry.
- **When one is offered:** only a decision that passes all [three tests](repo-standards/owner-decisions.md#when-a-decision-is-offered-as-an-adr).
- **Add one:** file the issue with the `adr` label, then add its entry below in the same PR that applies the decision. Until then the record is `Proposed`: it has no entry and is left out of the snapshot.
- **Supersede one:** file the new `adr` issue with a `Supersedes` line, set the old one to `Status: Superseded` with a `Superseded by` line, close it as not planned, and in the same PR replace its entry here and add its line under "Superseded".
- **Keep it present tense:** an entry says what is true now. History lives in the issue and in `git log`.
- **Keep it in sync:** `tests/unit/repo/test_adr_register.py` runs in the gate and holds the entries to the template and the committed snapshot `docs/architecture-decisions.issues.json`, so it runs offline. Refresh the snapshot in the same PR whenever an `adr` issue is filed or closed:

```
gh issue list --label adr --state all --limit 500 --json number,title,state,stateReason,body --jq 'map(select(.body | test("(?m)^Status: Proposed") | not) | del(.body))' | .venv/Scripts/python.exe -m json.tool --sort-keys - docs/architecture-decisions.issues.json
```

## Decisions in force

### Ratchets are the default way to enforce a convention

- Status: Accepted
- Decided: 2026-12-09
- Supersedes [record 560](https://github.com/ferraroroberto/project-scaffolding/issues/560)

Context: prose rules and review steps drift.

Decision: a convention that can be checked mechanically is enforced by a baseline-and-ratchet script in the scaffold family, run as its own stage of each app's gate, instead of a prose rule, review step or one-off lint. Every ratchet has the [shared shape](ratchets/general/ratchet-catalog.md#the-shared-shape).

Consequences: existing debt is baselined and only shrinks. A one-off check needs a stated reason it cannot be a ratchet; a rule that cannot be checked mechanically stays prose and says why.

Enforcement: review of new conventions against [how a convention joins](ratchets/general/ratchet-catalog.md#how-a-new-convention-joins).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1215

### Each shared rule is explained once, in a doc that ships with its script

- Status: Accepted
- Decided: 2026-12-09

Context: when only the script travelled to an adopter, each repo re-told the rule in its own `CLAUDE.md`, slightly differently.

Decision: each ratchet's rule doc ships with its script, is kept at the same path in an adopter and is named in the script's failure output. A repo's `CLAUDE.md` points at it and adds only what is local, never restating the rule.

Consequences: a doc and its script cannot drift apart in an adopter. A shipped doc links by URL anything an adopter lacks.

Enforcement: the [instruction ratchet](ratchets/writing/instruction-ratchet.md)'s S-04 rule (`repeated_text_words = 12`), and `test_no_published_file_links_what_an_adopter_lacks`.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1575

### A new test earns its place, and the suite's cost only shrinks

- Status: Accepted
- Decided: 2026-11-18

Context: suites only grow, and their cost lands on every change of every lane; deleting tests on coverage alone loses fault detection.

Decision: the unit of value is a whole check function or test file. A new unit must show what it adds, the suite's process spawn count never rises, and open flakes only shrink. Burn, load, coverage-map and fresh-clone proofs run weekly, never per change; wall-clock time never fails a change.

Consequences: existing units are baselined and never failed or deleted for low value; merge candidates go to a person.

Enforcement: the [test value ratchet](ratchets/testing/test-value-ratchet.md), off until a repo enables it; a stale or missing measurement is exit 3, never a pass.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/858

### Tests read host identity only through a synthetic fixture

- Status: Accepted
- Decided: 2026-11-22

Context: on the developer's machine the real account and home are the expected ones, so a host-reading test passes there and fails a day late on another host.

Decision: a test never reads the machine's account name, home folder or interpreter path. It takes the vendored `synthetic_host` fixture, and the e2e harness boots the app with `synthetic_host_env()`. `sys.executable` stays the way tests spawn children.

Consequences: the synthetic home covers fixture users and the app process, never the whole gate. The screenshot privacy check also fails a page showing the synthetic account name.

Enforcement: the [conventions ratchet](ratchets/code/conventions-ratchet.md)'s `host-identity` rule; a deliberate read carries `# host-identity-exempt: <reason>`.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/912

### Every UX control is tracked in usage-log

- Status: Accepted
- Decided: 2026-11-03

Context: the owner judges UX from usage statistics and time-spent figures, and untracked controls or views make both wrong.

Decision: every feature that touches the UX is tracked in the app's `usage-log` and ingested by its `/api/usage` routes. Each control carries a constant tracking id; each sheet, dialog and drawer records its view on open and returns to the previous view on close. Ids are never built from content.

Consequences: every fleet web app initialises `usage-log` and mounts its routes; existing gaps are baselined and only shrink.

Enforcement: the [usage track ratchet](ratchets/web/usage-track-ratchet.md), which also holds the time-spent figures exact through a test.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/561

### Every web app keeps a UX surface map held to its `data-surface` ids

- Status: Accepted
- Decided: 2026-11-17

Context: a layout change or design review can only check every surface against a complete list, and a list kept by memory drifts.

Decision: each fleet web app keeps one [UX surface map](ux-surface-map.md) in `docs/ux-surfaces.yaml`, one entry per surface under a stable id. Each surface root carries the same id as a constant `data-surface`, and both change in the same PR as the surface.

Consequences: the readable page is generated, never committed. The YAML is a strict stdlib-only subset, so adopters gain no dependency.

Enforcement: the [UX surface ratchet](ratchets/web/ux-surface-ratchet.md); a missing id or walk is never baselined.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/838

### Polling web apps keep a request budget

- Status: Accepted
- Decided: 2026-11-22

Context: on a slower computer one app reached 10–37 s per request with 17+ in flight; a faster computer hides the same waste.

Decision: every fleet web app that polls its own API holds to a [request budget](webapp/polling-budget.md): single-flight polls, none from hidden tabs, unchanged files cost a stat, bounded pools and fan-out, timed requests. Every limit is an owner setting in the app, never a constant only code can change.

Consequences: a slower machine is fixed from Settings.

Enforcement: the [request budget ratchet](ratchets/web/request-budget-ratchet.md) and the browser request-budget probe.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/914

### Fleet web apps use inset list sections, and swipe works on inset rows

- Status: Accepted
- Decided: 2026-11-17

Context: some screens were full-bleed and others inset. A phone-checked full-bleed trial was not clearly better, and inset was already what most apps used.

Decision: list sections are inset (rounded cards inside the page gutter) on phone and desktop; full-bleed sections are not used. Swipe actions are allowed inside inset cards, with the reveal clipped to the rounded corners.

Consequences: apps that differ change, the smaller of the two moves.

Enforcement: prose in the design spec (`design.md` / `design.dark.md`, owned by `fleet-config`); no ratchet, since the rule needs a rendered check.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/847

### A view with several filters has one Filters & sort sheet

- Status: Accepted
- Decided: 2026-11-17

Context: filters, sorts and toggles spread across a view make it busy, and hidden ones can hide content.

Decision: a view with two or more filters, sorts or view toggles shows one filter field that opens a single **Filters & sort** sheet holding all of them.

Consequences: the field badges the number of active filters, so filtered-out content never disappears silently.

Enforcement: prose in the design spec; no ratchet, since the rule needs a rendered check.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1576

### Settings is a full page with sentence-case group labels

- Status: Accepted
- Decided: 2026-11-17

Context: a small pop-up does not hold an app's settings well, and apps styled their group labels differently.

Decision: Settings opens from the header gear as a full page of inset groups, a centred column on desktop. Group labels are sentence case at the section-header size (16px, weight 700, muted), never all caps.

Consequences: the `overline` style is retired for Settings group labels.

Enforcement: prose in the design spec; no ratchet, since the rule needs a rendered check.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1577

### A field inside a row has no box

- Status: Accepted
- Decided: 2026-12-29

Context: fields inside list rows were drawn as rounded boxes between the row's own hairlines, and screens mixed boxed and borderless ones.

Decision: a picker, number, text or date field in a list, settings group, drawer or sheet row is the shared [`row-control`](https://github.com/ferraroroberto/project-scaffolding/tree/main/app/webapp/static/_vendored/controls/row-control): label left, muted value right, the whole row the target. Hover, press and keyboard focus fill the row and draw no ring. A link in a row is accent text at the values' edge. Composer and search fields keep their capsule.

Consequences: a container names its surface (`settings`, `edit` or `read`). The pencil part is superseded by [the pencil record](#a-pencil-marks-a-row-that-opens-an-editor).

Enforcement: the `row-box` contract of the [design lint ratchet](ratchets/web/design-lint-ratchet.md#row-box), switched on per repo.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1640

### A pencil marks a row that opens an editor

- Status: Accepted
- Decided: 2027-01-01

Context: nothing showed which values could be typed in, and a sheet could mix values a person can change with ones they cannot.

Decision: a pencil shows where a tap opens an editor. Inside an edit sheet there are no pencils, because every value in its editable group is editable. Read-only facts sit in their own group below it, in secondary text, with no chevron. No group mixes editable and fixed values.

Consequences: this supersedes the point of [A field inside a row has no box](#a-field-inside-a-row-has-no-box) that the surface alone decides the pencil. A text row on a settings page ends in one, as a number row does, and a row that opens an editor from any other screen does too.

Enforcement: the `row-pencil` contract of the [design lint ratchet](ratchets/web/design-lint-ratchet.md#row-pencil), switched on per repo with the new component.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1677

### Interaction states come from one shared token file

- Status: Accepted
- Decided: 2026-12-29

Context: every web app carried its own copy of the same design values, and none named hover, pressed or selected, so an open row looked hovered in some apps and selected in others.

Decision: every shared value sits in the vendored [`tokens.css`](https://github.com/ferraroroberto/project-scaffolding/tree/main/app/webapp/static/_vendored/shell/tokens), generated from one Design Tokens source. Hover is one grey and nothing else, and a row or option with keyboard focus takes the same fill with no ring. An open row is a selected row, in the accent tint. An app defines no hover colour of its own.

Consequences: a value changes once and reaches the apps with the next re-vendor or package release. An app links the file first, so its own values win until it deletes them.

Enforcement: `tests/unit/styles/test_design_tokens.py` fails a stale stylesheet or a text and fill pair under 4.5:1; the design lint compares an app's state tokens with the spec.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1650

### LLM access goes through the local LLM hub

- Status: Accepted
- Decided: 2026-11-03

Context: the hub owns subprocess management, prompt assembly, multi-turn flattening, host routing and observability; a whisper port is a host-local detail.

Decision: apps reach models through the hub's Anthropic-shape and OpenAI-shape endpoints, and audio through its transcription and translation endpoints, with standard SDKs. No app wraps an agent CLI (`claude -p`, `codex exec`, `gemini -p`) or hard-codes a whisper port.

Consequences: when the hub lacks a feature, it is planned for the hub, never bypassed. The hub's address comes from the resolver below.

Enforcement: review.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/567

### One machine-local hub address, read by one vendored resolver

- Status: Accepted
- Decided: 2026-12-05

Context: each app found the hub by its own setting, some tracked, so moving a hub port meant editing files the next pull discarded.

Decision: every hub client finds the hub through the vendored [hub endpoint resolver](processes/hub-endpoint.md) and never writes its address. A value that is set but wrong is `unknown`, never a quiet default.

Consequences: changing a port is one edit to one ignored file plus restarts. Remote hosts and routing stay the hub's job.

Enforcement: the [port host ratchet](ratchets/machine/port-host-ratchet.md)'s `hub-literal` rule; existing hits burn down per repo.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1178

### Hub callers identify themselves

- Status: Accepted
- Decided: 2026-12-17

Context: a hub logged repeated errors that nobody could trace, because the caller sent no identity.

Decision: every app that calls a local LLM hub sends `X-Client-Id: <repo>/<feature>` on every request.

Consequences: the hub's request and error rows name the caller.

Enforcement: the [conventions ratchet](ratchets/code/conventions-ratchet.md)'s opt-in `hub-client-id` rule; a liveness probe or benchmark carries `# hub-client-id-exempt: <reason>`.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1206

### A hub caller never assumes a model is served

- Status: Accepted
- Decided: 2026-12-17

Context: the two hubs serve different models, and a hard-coded model name returned errors on one of them.

Decision: the model is configurable or read from the hub's `GET /v1/models`; a model the hub does not serve is skipped with one clear log line naming the feature.

Consequences: an app keeps working against either hub.

Enforcement: review; a static scan cannot know which models a hub serves.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1581

### Every app reaches Google through one shared package and one OAuth client

- Status: Accepted
- Decided: 2026-12-30

Context: consent code and a cloud project per app would multiply setup, scope choices and unsafe delete paths.

Decision: every app reaches Gmail and Calendar through the one [shared package](shared-code/google-oauth.md). The fleet uses one OAuth client, kept outside every repo; each app holds its own token with the narrowest scopes it needs, and tokens are never copied between apps.

Consequences: one app's access can be revoked without stopping another's. A new scope or operation is added to the shared package.

Enforcement: the shared package and its tests; no static rule forbids a direct Google client, so that part is review.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1582

### Every repo declares its map card in `.fleet.toml`

- Status: Accepted
- Decided: 2026-11-03

Context: a central hand-kept list of repos goes stale and fights the rule that conventions flow up.

Decision: every fleet repo carries a root `.fleet.toml` with its map card (`layer`, `icon`, `description`, optional `display_name`, `port`, `chips`, `tag`), updated in the same PR as any material change to what it says.

Consequences: a new repo appears on the system map with no central edit; the central file is only a fallback.

Enforcement: `fleet-config`'s drift test fails when an adopted repo loses its file.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/568

### Plans live as GitHub issues, never as files

- Status: Accepted
- Decided: 2026-11-03

Context: plan files in the tree go stale and pile up, while an issue can be assigned, tracked, superseded and closed.

Decision: plans, roadmaps and proposed features are GitHub issues, one per topic and self-contained. `docs/` holds present-tense reference only, under topic filenames, with no plans, TODOs or dated retrospectives.

Consequences: the issue, the closing PR and `git log` are the changelog.

Enforcement: the [docs ratchet](ratchets/writing/docs-ratchet.md) for history markers; the rest by review.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/569

### Model tiers come from one doc

- Status: Accepted
- Decided: 2026-11-03

Context: model names hard-coded in skills do not survive a new model or host.

Decision: lane and sub-agent models are chosen by tier (`easy`, `hard`, `extreme`) and resolved per host from `fleet-config`'s `docs/agents/model-tiers.md`; skills reference it and restate no table.

Consequences: a new model changes one table. A tier's human-review requirement holds whichever model handles it.

Enforcement: review.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/570

### CI is advisory; the local gate is the contract

- Status: Accepted
- Decided: 2026-11-06

Context: repos have no branch protection, and the hosted browser leg wedges, so a blocking wait mostly bought delay.

Decision: a repo's local gate decides whether a change ships; GitHub Actions is advisory.

Consequences: each project declares a `## CI expectations` block, from which the finish flow skips the wait when no declared e2e surface is touched, retries only the documented flaky leg once, and states its decision ([ci-conventions.md](testing/ci-conventions.md)).

Enforcement: `/issue-finish`.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/635

### A gate runs whole on any registered host and brings its evidence back

- Status: Accepted
- Decided: 2026-12-30

Context: a remote path with exceptions took few gates: some passes were thrown away and re-run on the PC, and some gates never left it.

Decision: a gate runs whole on any registered gate host (this PC, the Mac or a remote machine) and its full evidence, including the per-unit ledger rows, comes back bound to the same tree hash. Only a stage that genuinely needs this PC runs here, declared with its reason.

Consequences: where a gate runs is a scheduling choice. A host is data, not code. No report from a host is a failed transport, its own state, never a silent re-run here.

Enforcement: review, until the [ledger return](https://github.com/ferraroroberto/fleet-config/issues/2912) and the [stage contract](https://github.com/ferraroroberto/project-scaffolding/issues/1618) ship.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1569

### A clean pull plus restart is the whole update

- Status: Accepted
- Decided: 2026-11-21

Context: a machine that needed ports and signatures edited into tracked files had to discard and re-apply them on every update.

Decision: updating any app is a clean `git pull --ff-only` plus its restart recipe. No machine edits a tracked file to run an app: machine-local values live in ignored config with a tracked sample.

Consequences: running a repo leaves `git status` unchanged; scripts are signed only in ignored copies and start AllSigned-safe.

Enforcement: the [port host](ratchets/machine/port-host-ratchet.md) and [clean tree](ratchets/machine/clean-tree-ratchet.md) ratchets.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/891

### An app runs without fleet-config, through vendored fallbacks

- Status: Accepted
- Decided: 2026-12-07

Context: a computer with a fleet app but no `fleet-config` install could not restart it.

Decision: an app's runtime never requires a file that only `fleet-config` provides without a vendored fallback in its own repo. The shared copy is preferred where installed. Dev-only tools (gates, skills, hooks) are out of scope.

Consequences: a fallback is a byte-identical scaffold component, such as the tray lifecycle helper ([windows-tray.md](processes/windows-tray.md)).

Enforcement: `tests/unit/tray/test_tray_lifecycle.py` holds the copy equal to the master; the drift scan reports adopters behind.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1189

### Every app installs, reinstalls and migrates through the scaffold installer

- Status: Accepted
- Decided: 2026-11-27

Context: moving the toolbox to another PC meant each app improvising its own steps.

Decision: every fleet app that has an install vendors the scaffold [installer](shared-code/installer.md) and does fresh install, migration and in-place reinstall through it, keeping one playbook, `docs/install.md`.

Consequences: a reinstall keeps the same folder path and a dated working backup; what moves is declared in `.fleet.toml`, never as a machine path.

Enforcement: the [install standard ratchet](ratchets/machine/install-standard-ratchet.md).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1014

### Fleet paths are resolved, never hard-coded to one machine

- Status: Accepted
- Decided: 2026-11-27

Context: the fleet runs on several drives, configurations and harnesses; a hard-coded path works only where it was written.

Decision: a fleet path is resolved on the machine that runs it, from one harness-neutral place, `~/.fleet`, written only by the config repo's own installer. An unresolved path is `unknown`, never a guess ([fleet-paths.md](shared-code/fleet-paths.md)).

Consequences: hook wiring files are rendered by the installer, so editing them needs a re-install.

Enforcement: review, until a `machine-path` rule ships in the [conventions ratchet](ratchets/code/conventions-ratchet.md) (rollout: https://github.com/ferraroroberto/project-scaffolding/issues/1031).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1020

### Data folder roots are not fleet paths

- Status: Accepted
- Decided: 2026-12-27

Context: the installer rewrites `fleet.toml` whole, and each kind of data folder already has an owner.

Decision: data, temp, backup, cloud-sync, archive and download roots are never keys of `~/.fleet/fleet.toml`; each is resolved by its one owner ([data folders](shared-code/fleet-paths.md#data-folders)).

Consequences: a folder nobody configured is reported as not configured, never replaced by one machine's drive path.

Enforcement: review.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1579

### Runtime data lives on a fast drive

- Status: Accepted
- Decided: 2026-11-06

Context: a path relative to the checkout ties the physical drive to where the repo was cloned, and a junction records nothing and is walked by a recursive delete.

Decision: SQLite and other fsync-heavy state resolves through the vendored `src/runtime_data.py`, under `FLEET_DATA_ROOT` or a fixed per-OS default.

Consequences: a repo-relative database path is a defect, fixed by changing the path; a harness that spawns the app sets `<APP>_DATA_DIR` to a per-run folder.

Enforcement: review.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/636

### One `get_db` dependency owns each SQLite connection

- Status: Accepted
- Decided: 2026-11-06

Context: a connection opened per handler leaks when the handler raises, and its setup drifts.

Decision: a FastAPI app on SQLite opens connections in one `get_db()` dependency (row factory, WAL, `try`/`finally` close); handlers take it through `Depends(get_db)`.

Consequences: stdlib `sqlite3` stays the default: no ORM, async driver or pool. An app that needs one long-lived connection is the documented exception.

Enforcement: the [conventions ratchet](ratchets/code/conventions-ratchet.md)'s [`must-use`](ratchets/code/conventions-ratchet.md#must-use) entry in the adopting repo.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/637

### An app that shares records may keep them in the data service

- Status: Accepted
- Decided: 2026-12-29

Context: a private data service holds shared records behind an HTTP API, and a second database would keep some twice.

Decision: an app that shares records with other apps may store its records as tables it declares in the data service instead of a database of its own, reaching them only through the service's API. It keeps its own sign-in, rules and screens. An app that shares nothing keeps its own SQLite file, which stays the default.

Consequences: the app depends on the service: it shows stale data as stale, refuses to save, and loses nothing waiting to be stored. A table change goes through the service, so the service must not break an app on update.

Enforcement: review. Such an app has no `get_db()` and opens no database, so it passes the [conventions ratchet](ratchets/code/conventions-ratchet.md#must-use) `sqlite3.connect` entry as it is.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1503

### Outbound HTTP goes through pooled sessions

- Status: Accepted
- Decided: 2026-11-06

Context: a fresh connection per call leaves a `TIME_WAIT` port, which on Windows drains the port range and takes every local web app down.

Decision: a long-lived process calls out through the vendored `src/pooled_http.py`; a bare `requests.get`/`post` in a poll loop, health check or fan-out is a defect.

Consequences: only idempotent methods are retried, once; failing targets are backed off, fan-out is capped and children are not leaked.

Enforcement: review, plus the gate's [resource soak](processes/long-lived-process-conventions.md).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/638

### A dispatched agent works in a worktree, never the primary checkout

- Status: Accepted
- Decided: 2026-11-06

Context: a webapp or tray served from the primary checkout publishes no claim, so an unattended agent could edit files under it.

Decision: every agent spawned by fan-out tooling builds in an isolated sibling worktree for every repo; interactive human sessions keep claim-or-worktree.

Consequences: teardown is each lane's last step and residue halts the run ([multi-repo-fanout.md](repo-standards/multi-repo-fanout.md)).

Enforcement: the claim helper, on a flag or dispatch marker.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/639

### Console subprocess spawns pass `CREATE_NO_WINDOW`

- Status: Accepted
- Decided: 2026-11-06

Context: each unsuppressed child of a console-less process flashes a window, and `DETACHED_PROCESS` was measured to show one anyway.

Decision: every console-tool spawn passes `CREATE_NO_WINDOW` through one helper, `src/no_window.py`, and never adds `DETACHED_PROCESS`; vendor-verbatim modules derive the flag locally.

Consequences: a child is kept alive across a tray teardown by re-parenting, not by a flag.

Enforcement: the [conventions ratchet](ratchets/code/conventions-ratchet.md)'s `no-window` rule.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/640

### The self-hosted Mac nightly is the fleet's one CI

- Status: Accepted
- Decided: 2026-11-07

Context: hosted gates cost minutes across many repos and gave differing results.

Decision: each public repo's `main` is checked nightly on the self-hosted Mac runner, when it moved since its last green night, and every opted-in repo on Sunday. A failed test is retried once and a pass on retry is recorded as flaky.

Consequences: the local gate stays the per-change contract; hosted gates retire repo by repo. Private repos keep hosted CI until a private runner is decided.

Enforcement: `tests/unit/mac/test_nightly_mac_workflow.py` and `scripts/ci/nightly_matrix.py` ([mac-runner.md](testing/mac-runner.md)).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/661

### A probe change ships a per-platform fake test

- Status: Accepted
- Decided: 2026-11-27

Context: lanes gate on Windows only, so a probe that reads macOS differently turned the Mac nightly red a day later.

Decision: a change to process, port or listener probing ships a test that pins each supported platform's probe output with a fake; there is no per-change Mac run.

Consequences: the finish report names the Mac nightly as `unverified` for a probe-touching diff.

Enforcement: the [probe fake ratchet](ratchets/testing/probe-fake-ratchet.md).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1018

### Every web app binds through one rule, remote access on by default

- Status: Accepted
- Decided: 2026-12-08

Context: apps bound loopback without a tailnet certificate, so a computer reached over a VPN by IP was unreachable from a phone.

Decision: every web app decides where it listens through the vendored `src/remote_bind.py`. Remote access is on unless switched off, served over HTTPS on all interfaces with a tailnet or self-signed certificate; with no password the app stays local, and any other device must sign in.

Consequences: the browser warns once about a self-signed certificate; installing as an app still needs the tailnet one.

Enforcement: the component's tests; each app adopts through its own issue.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1202

### One fleet glossary plus a glossary per repo

- Status: Accepted
- Decided: 2026-11-28

Context: one thing had several names, so an agent arriving cold coined another.

Decision: every thing has one name across the fleet, held in the vendored [fleet glossary](fleet-glossary.md) and one `GLOSSARY.md` per repo, which never redefines a fleet term. Agents read both before naming anything; terms are added as decisions settle them ([glossary.md](repo-standards/glossary.md)).

Consequences: no glossary text sits in always-on context.

Enforcement: the [glossary ratchet](ratchets/writing/glossary-ratchet.md); wrong senses and unlisted synonyms stay with review.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1021

### One signed-in public connector may type into sessions

- Status: Accepted
- Decided: 2026-12-16

Context: hosted voice modes call a connector from the vendor's cloud, so a tailnet-only server cannot serve one.

Decision: Tailscale is the only path to sensitive surfaces, except app-launcher's voice connector: its own listener and hostname, two sign-ins, off by default, writes only in a 12-hour armed window, refusals for destructive steers, read-back and a call log. A second exception needs its own decision.

Consequences: the owner accepts that session output reaches the voice vendor; the conditions bound, not remove, prompt-injection risk. All conditions are in the issue.

Enforcement: code and tests in app-launcher.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1265

### Apps publish a capability manifest and the voice connector only routes

- Status: Accepted
- Decided: 2026-12-18

Context: per-app adapters would put every app's domain knowledge in the connector and grow its tool list with each action.

Decision: an app that voice may drive publishes a [capability manifest](webapp/capability-manifest.md); the connector validates and routes, and holds no per-app code.

Consequences: a new voice action is one change in the owning app, which keeps its own auth, audit and result wording.

Enforcement: contract tests in app-launcher and in each adopting app.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1296

### Security is checked in 13 categories, each in the first layer that can decide it

- Status: Accepted
- Decided: 2026-12-24

Context: a static scan cannot prove every behaviour, and a category nobody reads looks clean.

Decision: every repo on the security ratchet is checked in 13 vulnerability categories ([coverage](ratchets/safety/security-ratchet.md#coverage)), each held in the first of three layers that can decide it: scanner rule, vendored helper, adopter contract test.

Consequences: a category nobody reads prints `NOT CHECKED`; two resource bounds are runtime only.

Enforcement: the [security ratchet](ratchets/safety/security-ratchet.md#the-category-report), one report line per category.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1578

### Remote-control apps keep six security controls

- Status: Accepted
- Decided: 2026-12-19

Context: apps reached from other devices had gaps no rule alone could close, and each inventing a fix would give partial versions.

Decision: an app reached from other devices, or that fetches on someone's behalf, keeps six [controls](ratchets/safety/security-ratchet.md#safe-remote-control): SSRF-safe outbound, no credential in a query string, single-use socket tickets, replay-refusing webhooks, owner-set data roots, and permission-bypass flags only by the owner's setting.

Consequences: adopters fix findings rather than baseline them.

Enforcement: security rules, the vendored helpers and each adopter's [contract tests](ratchets/safety/security-ratchet.md#contract-tests).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1309

### A branch folder keeps at most 7 loose files and shows at most 20 entries

- Status: Accepted
- Decided: 2026-12-21

Context: judges classed about seven files a folder as belonging to it as a whole, and 20 entries fit one screen and one unfiltered listing.

Decision: a folder with subfolders holds its marker and entry files plus at most 7 loose files. Any folder shows at most 20 entries, counted as a person sees them; a split aims for 12. Asset folders are exempt.

Consequences: folders that fail are fixed by folder pull requests.

Enforcement: the structure ratchet's [folder rules](ratchets/code/structure-ratchet.md#folder-rules), warn-first.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1351

### The 40-module limit is retired

- Status: Accepted
- Decided: 2026-12-21

Context: a numeric limit is met one file at a time, and it passed crowded folders by not counting vendored files.

Decision: the 20-entry rule is the only folder-size rule; asset folders stay exempt.

Consequences: there is no module-count limit and no second size number.

Enforcement: the structure ratchet counts no modules ([folder rules](ratchets/code/structure-ratchet.md#folder-rules)).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1352

### Tests use one axis, `tests/<level>/<domain>/`, with levels unit, api and e2e

- Status: Accepted
- Decided: 2026-12-21

Context: one axis is the one a reader guesses first, and a closed list is checkable where an open convention drifts.

Decision: tests sit in `tests/<level>/<domain>/` with three levels only: `unit`, `api` and `e2e`.

Consequences: integration is not a level; folders under other level names move into one of the three.

Enforcement: a structure ratchet rule, warn-first.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1353

### Security tests split by what they do, under `unit` and `api`

- Status: Accepted
- Decided: 2026-12-23

Context: security tests matter enough to stand on their own, and a top-level `security` folder would be a fourth level.

Decision: scanners and static checks sit in `tests/unit/security/`; tests that call endpoints sit in `tests/api/security/`. There is no `tests/security/`.

Consequences: both folders exist in every repo with tests, and name the files, which take no prefix.

Enforcement: the structure ratchet's `security-tests` rule, warn-first; the security ratchet reads its contract test from `tests/api/security/`.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1388

### Shared code ships as packages pinned by version, not copied

- Status: Accepted
- Decided: 2026-12-21

Context: copies filled every folder and had no version.

Decision: the ratchet scripts, the `src/` helpers and the web components are versioned packages from project-scaffolding that every other repo pins, with Semantic Versioning from 1.0.0 and a changelog entry per release. An update bot opens the pin change.

Consequences: an update is one line. Helpers keep their `src.<name>` imports, and the web components ship in `fleet-helpers` too, not in a package of their own: they call its routes, so one pin keeps both halves in step ([helpers-package.md](shared-code/helpers-package.md)). An app that has not moved keeps its component copies.

Enforcement: `fleet-ratchets` and `fleet-helpers` sit outside the vendored manifest.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1354

### A package bump that passes its adopter's check merges itself

- Status: Accepted
- Decided: 2026-12-30

Context: majors have merged cleanly behind the check.

Decision: a bump whose adopter check passes, and whose release has a changelog entry, merges itself, major or not. A bump whose check fails, or cannot be established, waits for the owner.

Consequences: there is no auto-merge switch; the gate is the control, and a repo holds bumps back by switching its update bot off.

Enforcement: the [update bot](ratchets/general/ratchets-package.md#update-bot).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1580

### The release step runs every adopter's checks before tagging

- Status: Accepted
- Decided: 2026-12-27
- Supersedes [record 1355](https://github.com/ferraroroberto/project-scaffolding/issues/1355)

Context: a release that passed a hand-kept sample broke five adopters outside it.

Decision: before `fleet-ratchets` or `fleet-helpers` is tagged, the gates of all adopters, read from their pins and never a list, run against it. A break makes the release a major that waits for the owner; an unestablished result holds it too.

Consequences: a repo already red on its current pin is named, not counted. The label comes only from pass or fail and the stated kind, never an LLM.

Enforcement: the [release step](ratchets/general/ratchets-package.md#release-step).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1501

### Security scanners and rules stay unpinned; failures are labelled as the security baseline

- Status: Accepted
- Decided: 2026-12-21

Context: security findings should surface at once rather than wait for a release.

Decision: scanners and their rules are unpinned. A new security rule fails on purpose, an exception to warn-first, and every such failure says it comes from the security baseline.

Consequences: a repo can go red with no change of its own, and the release step does not cover scanner drift.

Enforcement: the security ratchet.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1356

### New ratchet rules ship as warnings first

- Status: Accepted
- Decided: 2026-12-21

Context: most breaks came from stricter rules landing as hard failures across many repos at once.

Decision: a new ratchet rule reports without failing until each repo switches it on, when its baseline absorbs what exists.

Consequences: the only exceptions are security rules and the UX surface ratchet's missing ids and walks.

Enforcement: the ratchets package's [warn-first list](ratchets/general/ratchets-package.md#new-rules-ship-warn-first-with-three-exceptions).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1357

### The ratchets package is built first and proven on the pilots

- Status: Accepted
- Decided: 2026-12-21

Context: the folder sort moves files the ratchets check and would re-vendor copies the packages then replace.

Decision: the package flow (release, pin, bump, gate, merge) is proven on app-launcher, app-launcher-lite and fleet-config before the folder pull requests.

Consequences: the folder sort waits for the package flow.

Enforcement: the order of the epic's child issues.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1358

### Two CPU-load proofs stay, one weekly and one on timing diffs

- Status: Accepted
- Decided: 2026-12-23

Context: a test that reads background work before it finished passes on a fast machine and fails on a slower one; the load run catches that before merge.

Decision: the burn and load acceptance units run once on Sunday, never per change; a diff touching threads, executors, background tasks or timing code also re-runs its unit tests under CPU burners, holding the [box load lock](testing/ci-conventions.md#box-load-lock--a-cpu-burn-never-overlaps-a-gate).

Consequences: retiring either proof needs another proven way to catch the race.

Enforcement: the [test value ratchet](ratchets/testing/test-value-ratchet.md)'s weekly burst and `/issue-finish`.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1392

## Superseded

- [Record 560](https://github.com/ferraroroberto/project-scaffolding/issues/560), ratchets are the default way to enforce a convention: superseded by [record 1215](https://github.com/ferraroroberto/project-scaffolding/issues/1215).
- [Record 1355](https://github.com/ferraroroberto/project-scaffolding/issues/1355), the release step runs a sample of consuming repos' checks before tagging: superseded by [record 1501](https://github.com/ferraroroberto/project-scaffolding/issues/1501).
