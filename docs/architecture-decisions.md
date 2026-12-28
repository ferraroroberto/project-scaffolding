# Architecture decisions

The register of every standing architecture decision in the fleet. Read it before building: if a decision here covers what you are about to do, follow it. For a human-readable tour of what each app does, the layers and how work flows, see the [fleet guide](https://github.com/ferraroroberto/fleet-config/blob/main/docs/fleet-guide.md).

## How it works

An architecture decision record (ADR) here is one GitHub issue in this repo labelled `adr`, written as Context / Decision / Consequences / Status. The issue holds the full reasoning; this page holds the decision in force, in a sentence or two, with its why and a link to the issue.

- **When one is offered:** only a decision that passes all [three tests](repo-standards/owner-decisions.md#when-a-decision-is-offered-as-an-adr).
- **Add one:** file the issue with the `adr` label, then add its entry below in the same PR that applies the decision.
- **Supersede one:** file the new `adr` issue, comment on the old one linking the new, close the old one as not planned, and replace the entry here in the same PR. A superseded decision does not stay listed.
- **Keep it present tense:** an entry says what is true now. History lives in the issue and in `git log`.
- **Keep it in sync:** `tests/unit/repo/test_adr_register.py` runs in the gate and fails when an `adr` issue that is not superseded is missing here, listed twice, or when an entry links no issue, several issues, a non-`adr` issue or a superseded one. It reads the committed snapshot `docs/architecture-decisions.issues.json`, so it runs offline; refresh the snapshot in the same PR whenever an `adr` issue is filed or closed:

```
gh issue list --label adr --state all --limit 500 --json number,title,state,stateReason | .venv/Scripts/python.exe -m json.tool --sort-keys - docs/architecture-decisions.issues.json
```

## Decisions in force

### Ratchets are the default way to enforce a convention

A convention that can be checked mechanically is enforced by a baseline-and-ratchet script in the scaffold family, run as its own stage of each app's gate, rather than by a prose rule, a review step or a one-off lint. Every ratchet is built the same way; only its perimeter and scope differ:

- one stdlib script, `scripts/ratchets/<name>_ratchet.py`, shipped in the [`fleet-ratchets` package](ratchets/general/ratchets-package.md) that every repo pins;
- a `[<name>_ratchet]` table in `.fleet.toml` (`enabled`, `baseline`, scope options);
- a committed `.ratchets/<name>.json`: `--update-baseline` only shrinks it, `--allow-additions` adds and shows in review;
- exit 0 pass, 1 a measure rose, 2 bad config, 3 not confirmed (fails the gate, never a skip);
- its own stage in `verify-before-ship`, never path-routed;
- one `docs/<name>-ratchet.md` explaining the rule and how to fix a hit, shipped with the package and published as its own `[components]` entry, kept at the same path in an adopter, and named in the script's failure output;
- a legitimate single exception carries `<rule>-exempt: <reason>`.

A new convention arrives as a ratchet PR here, then a `fleet-ratchets` release that the update bot brings to each repo, warn-first until it switches the rule on (the three exceptions: [new rules](ratchets/general/ratchets-package.md#new-rules-ship-warn-first-with-three-exceptions)); adopters go in green on an `--init` baseline and burn it down. A one-off lint, hook or checklist item needs a stated reason it cannot be a ratchet. A rule that cannot be checked mechanically stays prose and says why. A repo's `CLAUDE.md` does not restate a ratchet's rule: it points at the vendored doc, with only what is local to the repo.

Why: prose rules and review steps drift, while a ratchet is deterministic, baselines existing debt instead of blocking on it, and fails the ship the moment a measure rises. Shipping the one explanation with the script keeps the two from drifting apart in an adopter, and stops each repo re-telling the rule in its own words.

Enforcement: a convention that is one pattern joins the [conventions ratchet](ratchets/code/conventions-ratchet.md) as an opt-in rule, even when it reads text files rather than Python (`no-pwsh-stub` refuses the 0-byte `pwsh` stub run as a command in `.md`, `.ps1`, `.bat`, `.toml`, `.yml` and `.py` files; `subprocess-timeout` refuses a blocking `subprocess` call with no `timeout=`); one that needs its own perimeter, baseline semantics or size measure becomes a new ratchet. A convention that gives a job one home (a pooled HTTP session, one connection dependency, one static-file class) is a `[[conventions_ratchet.must_use]]` entry in the adopting repo's `.fleet.toml`: the `must-use` rule fails a call to the primitive made outside the declared helper, so a new single-home helper needs a data entry, not new code in the scaffold. A name a repo removes (a flag, a skill, an environment variable, a config key) is a `retired` entry in the [doc references ratchet](ratchets/writing/doc-refs-ratchet.md), added in the PR that removes it, so the name cannot return in prose. A `CLAUDE.md` that re-tells a rule doc is held by the [instruction ratchet](ratchets/writing/instruction-ratchet.md)'s S-04 rule (`repeated_text_words = 12`), which fails a run of shared words with a tracked `docs/` file above its shrink-only baseline; a vendored rule doc that links a relative path an adopter lacks fails `test_no_published_file_links_what_an_adopter_lacks`.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1215

### A new test earns its place, and the suite's cost only shrinks

The unit of a test suite's value is the whole unit: a check function or a test file (a pytest module), never one assertion. Every gate run appends one row per unit (outcome, seconds, process spawns, tree hash) to a run ledger kept as machine-local state beside the repo's runtime logs, never committed. One ratchet, `test_value_ratchet`, reads it with several deterministic rules, each its own failure mode: a unit new in the diff shows red-before-fix, a covered line no other unit covers, a sole kill on a capped set of mutants of the touched lines, or a `test-value-exempt: <reason>` marker (`new-test-value`); no unit's spawn count rises (`spawn-budget`); open flakes only shrink in number and age (`flake-ledger`); a unit green in the checkout is green in a fresh clone (`hermetic`, weekly). Burn and load proofs, the full coverage map, the fresh-clone re-run and wall-clock medians are never per-change gate stages: they run once a week as their own scheduled burst on the main machine (the focused load run on timing diffs is its own decision, "Two CPU-load proofs stay, one weekly and one on timing diffs" below). Wall-clock time is measured there and never fails a change. Existing units are baselined and are never failed or deleted for low value; merge candidates go to a person.

Why: suites only grow and their cost lands on every change of every lane; the process spawn count is a cost proxy that does not flake under box load, and a capped flake ledger stops red-then-green reruns from becoming normal, while deleting tests on coverage alone would lose fault detection.

Enforcement: the [test value ratchet](ratchets/testing/test-value-ratchet.md) and its siblings (`test_value_mutants` in the `fleet-ratchets` package with it; `unit_ledger`, `spawn_probe`, `unit_ledger_pytest` and `weekly_burst` as vendored components), off until a repo enables `[test_value_ratchet]` and `[test_value_burst]`; a stale coverage map or a run with no report is exit 3, never a pass.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/858

### Tests read host identity only through a synthetic fixture

A test never reads the machine's account name, home folder or interpreter path. Unit tests take the vendored `synthetic_host` fixture, which provides a fake account, a fake home under `tmp_path` and a fake interpreter path. The e2e harness boots the app under test with `synthetic_host_env()`, and the screenshot privacy check fails a page that shows the synthetic account name as well as one that shows the real home. The synthetic home covers only fixture users and that app process, never the whole gate. `sys.executable` stays the way tests spawn children.

Why: on the developer's machine the real value is the expected one, so a host-reading test passes there and fails first on another host (the macOS nightly), a day late and one repo at a time.

Enforcement: the [conventions ratchet](ratchets/code/conventions-ratchet.md)'s test-only `host-identity` rule flags direct reads (`getpass.getuser()`, `os.getlogin()`, `pwd`, `Path.home()`, `~` expansion, account and home variables read through `os.environ`/`os.getenv`). A deliberate privacy check or live-install guard carries `# host-identity-exempt: <reason>`.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/912

### Every UX control is tracked in usage-log

Every feature that touches the UX is tracked in the app's `usage-log` and ingested by its `/api/usage` routes: each interactive control carries a constant tracking id, each sheet, dialog and drawer records its view on open and returns to the previous view on close, and every fleet web app initialises `usage-log` and mounts its routes. Ids are constants, never built from content.

Why: the owner judges UX from usage statistics and time-spent figures, and untracked controls or views make both wrong.

Enforcement: the [usage track ratchet](ratchets/web/usage-track-ratchet.md) fails the ship on a new untracked control, an untracked `<dialog>`, a tracking id built at run time, or a web app that does not vendor, start and mount its usage log; existing gaps sit in each app's baseline and only shrink. The client records a `data-track-view` sheet on open and hands back the view on close, and `tests/unit/usage_log/test_usage_log_time_spent.py` holds the time-spent minutes exact through the real client and server.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/561

### Every web app keeps a UX surface map held to its `data-surface` ids

Every fleet web app keeps one [UX surface map](ux-surface-map.md) as a structured YAML file, `docs/ux-surfaces.yaml`: one entry per surface (screen, drill-in, menu, sheet, dialog, popover, Settings row, state, gesture, key) under a stable id, with the links between surfaces. A vendored generator renders the readable `docs/ux-surface-map.md` from it, with one diagram per area; the page is generated, never committed. The map is read by a strict, stdlib-only YAML subset, so the vendored ratchet adds no dependency to any adopter. Each surface root carries the same id as a constant `data-surface="<id>"`, in the e2e capture hook's name form, and the entry and the attribute change in the same PR as the surface.

Why: a layout change or a design review can only check every surface when there is a complete list of them, and a list kept by memory drifts; tying it to the code makes it stay true. One structured source keeps the prose and the diagrams from drifting apart, lets an agent read an entry without parsing paragraphs, and keeps each area's diagram small enough to read.

Enforcement: the [UX surface ratchet](ratchets/web/ux-surface-ratchet.md) fails the ship on a surface root with no id, an id or an e2e capture name with no entry, and an entry that does not say how a walk opens it, and no baseline can hold one of those: an id left for later is what the design review then keeps reporting. An entry no element carries, a duplicated id and a link to no entry sit in each app's baseline and only shrink; a map the page cannot be generated from, or a change that commits the page, fails too. The design-review and e2e walk reports a surface it opened that carries no id.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/838

### Polling web apps keep a request budget

Every fleet web app that polls its own API holds to a [request budget](webapp/polling-budget.md), so it stays responsive on a slower computer with several sessions open: polls are self-scheduling and single-flight (the vendored `poll` helper), a hidden tab makes no requests and returns with one catch-up read, unchanged files cost a stat, work runs in bounded pools by class, fleet-wide scans are capped and run only while viewed, and every request reports `queue_ms`/`worker_ms`/`total_ms` through the vendored request-timing middleware. Every limit (poll intervals, pool sizes, scan TTLs, concurrency caps) is an owner setting in the app's Settings with sensible defaults, never a constant only code can change.

Why: on a slower computer one app reached 10–37 s per request with 17+ in flight, from repeated directory walks, re-parses of unchanged files, overlapping browser polls and one shared thread pool. The same shapes exist in other fleet apps; a faster computer hides the waste rather than removing it.

Enforcement: the [request budget ratchet](ratchets/web/request-budget-ratchet.md) fails the ship on a new fixed-rate fetch poll, a poll under the 2 s floor, an undeclared fast server loop, a directory walk in a request handler, a submit to the shared default pool, or a web app without the timing middleware; existing gaps sit in each repo's baseline and only shrink. In the browser tests, the vendored request-budget probe counts requests for a minute visible and a minute hidden on a fake clock.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/914

### Fleet web apps use inset list sections, swipe on inset rows and one Filters & sort sheet

Fleet web apps lay lists out as **inset** sections (rounded cards inside the page gutter) on phone and desktop; a full-bleed list section is not used.

- **Swipe stays.** Left and right swipe actions on list rows are allowed inside inset cards; the reveal clips to the card's rounded corners, and swipe never requires full-bleed.
- **One filter sheet.** A view with two or more filters, sorts or view toggles shows one filter field that opens a single **Filters & sort** sheet holding all of them. The field shows a badge with the number of active filters, so filtered-out content never disappears silently.
- **Settings is a full page** opened from the header gear, never a small pop-up: inset groups, a centred column on desktop.
- **Settings group labels are sentence case** at the section-header size (16px, weight 700, muted), never all caps; the `overline` wording is retired for them.

Why: the real problem was inconsistency, with some apps and screens full-bleed and others inset. A full-bleed trial on a disposable instance, checked on a phone after every round, did not converge on something clearly better, and inset is what most apps already use, so it is the smaller change. The trial also showed that swipe does not depend on full-bleed and that one filter sheet makes a busy view cleaner.

Enforcement: prose in the design spec (`design.md` / `design.dark.md`, owned by `fleet-config`), applied app by app; no ratchet yet, because the rules are visual and need a rendered check.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/847

### LLM access goes through the local LLM hub

Downstream apps reach Claude, Gemini and open-weight models through the hub's Anthropic-shape and OpenAI-shape endpoints, at the address the vendored hub endpoint resolver gives (see "One machine-local hub address, read by one vendored resolver" below), and audio through its transcription and translation endpoints, using standard SDKs. No app wraps `claude -p`, `codex exec` or `gemini -p` itself or hard-codes a whisper port; when the hub lacks a feature, the answer is a plan for the hub to add it.

Why: the hub owns subprocess management, prompt assembly, multi-turn flattening, host routing and observability, and a whisper port is a host-local detail that may not listen on this machine.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/567

### One machine-local hub address, read by one vendored resolver

Every hub client finds a local LLM hub through the vendored [hub endpoint resolver](processes/hub-endpoint.md), `src/hub_endpoint.py`, and never writes the hub's address. The lookup order: the app's own saved setting, then the environment variable `FLEET_<NAME>_URL`, then the machine-local, never-committed `~/.fleet/endpoints.toml`, then (only for a caller that asks for it, such as the lite launcher) `/healthz` detection of the well-known hub ports, then the committed default (`127.0.0.1:8000` for the hub, `:8020` for the hub-lite). A value that is set but wrong, or detection that finds no hub, is `unknown` with the reason, never a quiet default. Reaching satellites and routing between machines stay the hub's job.

Why: the hub address is one fact about the whole machine, yet each app found it by its own setting, some of them tracked; running the hub-lite on 8000 on another computer meant editing a tracked file that the next pull discarded. With one resolver, changing a hub port is one edit to one ignored file plus app restarts.

Enforcement: the [port host ratchet](ratchets/machine/port-host-ratchet.md)'s `hub-literal` rule counts a loopback hub address in scripts and code outside the resolver, the samples and the tests. Existing hits sit in each repo's baseline and burn down app by app, one rollout PR per adopter.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1178

### Every repo declares its map card in `.fleet.toml`

Every fleet repo carries a root `.fleet.toml` with its architecture-map card (`layer`, `icon`, `description`, and optional `display_name`, `port`, `chips`, `tag`), and updates it in the same PR as any material change to its port, layer, role, description or exposed services. The system map aggregates these files; the central file is only a fallback.

Why: a central hand-kept list goes stale and fights the rule that conventions flow up, while a card beside the code is updated by the people changing it and a new repo appears on the map with no central edit.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/568

### Plans live as GitHub issues, never as files

Plans, roadmaps and proposed features are GitHub issues, one per topic and self-contained enough to hand off cold; `docs/` holds durable present-tense reference only, with topic filenames and no plans, TODOs or dated retrospectives. The issue, the closing PR and `git log` are the changelog.

Why: files in the tree go stale and pile up, while an issue can be assigned, tracked, superseded and closed.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/569

### Model tiers come from one doc

Lane and sub-agent models are chosen by tier (`easy`, `hard`, `extreme`) and resolved to a model and effort per host from fleet-config's `docs/agents/model-tiers.md`, the single source; skills reference it rather than restating a table. A tier's human-review requirement holds whichever model handles it.

Why: hard-coded model names do not survive a new model or host, while one table changes in one place.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/570

### CI is advisory; the local gate is the contract

A repo's local gate (`scripts/verify-before-ship.ps1`, or `pytest + ruff + mypy`) decides whether a change ships; GitHub Actions is advisory. Each project declares a `## CI expectations` block in its `CLAUDE.md`, and the finish flow skips the CI wait when no declared e2e surface is touched and the local gate is green, reruns only the documented flaky leg and only once, never reruns a real failure, and always states its CI decision.

Why: fleet repos have no branch protection and CI's only signal beyond the local gate is the browser e2e leg, the part that wedges on the hosted runner, so a blocking wait mostly bought delay.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/635

### A clean pull plus restart is the whole update

Updating any fleet app on any machine is exactly a clean `git pull --ff-only` followed by the repo's own restart recipe; no machine ever edits a tracked file to run an app. Ports, hosts, paths and per-machine toggles live only in an ignored `config/*.json` (or `.env`) with a tracked `*.sample` default, and code, scripts and `.bat` files read them through the repo's config resolver. Nothing is signed or re-pointed in place: a machine that needs signed scripts gets them from an ignored, regenerated copy, and repo PowerShell scripts start through the AllSigned-safe launcher pattern. Starting, restarting and gating a repo leaves `git status` unchanged, with runtime output in ignored state dirs, and two instances of one app on a machine differ only in their ignored config.

Why: a machine running a second launcher beside another under AllSigned needed its ports and signatures edited into tracked files, so every update meant discarding local edits before the pull and re-applying them after, the opposite of an app that can be exported to another machine.

Enforcement: the [port host ratchet](ratchets/machine/port-host-ratchet.md) fails a new port or machine-local host literal in scripts and code outside the declared config resolvers and the samples. The [clean tree ratchet](ratchets/machine/clean-tree-ratchet.md) is the second: it runs the repo's declared start smoke in the gate on a free port and a scratch data dir, and fails when `git status --porcelain` shows a path the run wrote. The lite family adopts both first, then every other repo through the scaffold.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/891

### An app runs without fleet-config, through vendored fallbacks

An app's runtime never requires a file that only a `fleet-config` install provides without a vendored fallback in the app's own repo. Where `fleet-config` is installed its shared copy is preferred, so a fix there is live at once; everywhere else the app runs its own copy, a scaffold `[components]` entry byte-identical to the master, declared under `[vendored]` and re-vendored by `/propagate-vendored`. The tray lifecycle helper is the first: `tray.bat` runs the shared `~/.claude/tray/tray_lifecycle.ps1`, else the vendored `scripts/tray_lifecycle.ps1` ([windows-tray.md](processes/windows-tray.md)). Dev-only tools (gates, skills, hooks) are out of scope.

Why: a computer with a fleet app but no `fleet-config` install could not restart the app, because its `tray.bat` needed a helper only that install provides.

Enforcement: `tests/unit/tray/test_tray_lifecycle.py` holds the scaffold copy equal to the `fleet-config` master and proves the shared-then-vendored lookup; the drift scan reports an adopter's copy behind once the scaffold copy moves. The component, the template lookup and that test are in the scaffold. Every other runtime dependency on `~/.claude/` the survey found (tray helper paths and hook-state readers, notifier fallbacks, `mac_results`, the master's header, the lite launcher's own copy) has its fix, or a stated fleet-only unknown, in its own repo.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1189

### Every app installs, reinstalls and migrates through the scaffold installer

Every fleet app that has an install vendors the scaffold [installer](shared-code/installer.md) and runs all three from it: `setup.bat` for a fresh install, `setup.bat -MigrateFrom <folder>` into a fresh clone, and `setup.bat -Replace` (run from a fresh clone, so an install of any age qualifies; `-InPlace` from an install new enough to have it), the reinstall into the same folder path that keeps the replaced copy as `<folder>.bak-YYYYMMDD-N` until the owner deletes it. What moves is declared in `.fleet.toml` (`[install.endpoint]`, `[install.migrate]` with `copy`, `secrets`, `shared`), never as a machine path. Each app keeps one playbook, `docs/install.md`, with Install, Update and Migrate sections, the Migrate section being only the installer call plus the steps only the owner can take. Updating in place stays the clean pull plus restart above; this decision covers reinstalling from scratch.

Why: moving the toolbox to another PC meant each app improvising its own steps (finding the old copy, copying files by hand, stopping the old process, checking which copy serves the port, repointing the launcher at suffixed folders); one installer that stops only the old folder's processes, keeps a working backup and proves the new clone serves its own commit makes a migration one repeatable call, and the unchanged path means the launcher's settings never need editing.

Enforcement: the [install standard ratchet](ratchets/machine/install-standard-ratchet.md) fails an adopter's gate when an installer module is missing, undeclared or not at the scaffold's current content, when `[install.migrate]` does not parse, when the playbook lacks one of the three sections, or when `setup.bat` does not offer `-MigrateFrom`, `-Replace` and `-InPlace`. The scaffold holds its templates, `docs/templates/install-playbook.md` and `scripts/templates/setup.bat`, to the same rules.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1014

### Fleet paths are resolved, never hard-coded to one machine

A fleet path (the config repo, the folder holding the app repos, a sibling repo, the user's home) is resolved on the machine that runs it, never written as one machine's absolute path, so a repo, the config repo or the whole root can sit under any name and drive, on any harness. The answer lives once per machine in one harness-neutral place, `~/.fleet`, that every harness reads; it is never stored under one harness's home. Only the config repo's own installer writes it: `fleet-config`'s `install.ps1` on a full machine, and the lite config repo's `install.ps1` on a lite machine (fleet-config-lite, or a clone of it under another name). The lite launcher's Copilot installer only reads it and warns when its own location disagrees.

- **The resolver contract.** `~/.fleet/` (redirected by `FLEET_HOME`, for tests) holds `fleet.toml` (`version = 1`, `config_kind = "fleet-config" | "fleet-config-lite"`, `config_home`, `fleet_root`, `written_by`, `written_at`) and three junctions: `config/` to the config repo, `venv/` to its `.venv` (so the config Python is always `~/.fleet/venv/Scripts/python.exe`) and `root/` to the fleet root (so a sibling repo is always `~/.fleet/root/<repo>`). `fleet_root` is the config repo's parent unless the installer is given another. Code resolves through one vendored, standard-library-only module, `fleet_paths` (`config_home()`, `fleet_root()`, `repo(name)`, `config_python()`), in this order: the environment (`FLEET_CONFIG_HOME`, `FLEET_ROOT`), then `fleet.toml` in `~/.fleet` (in `$FLEET_HOME` instead when that is set, so a test never reads the real home), then, for the fleet root only, a walk up from the module's own location to a `.fleet.toml` marker, whose repo's parent is the root (the config repo's folder name cannot be assumed, so the config home has no such fallback); failing these it returns an unresolved result with its reason, reported `unknown`, never a guess.
- **Text an agent executes** refers to `~/.fleet/...` in Git Bash, PowerShell 7 and Python, `"$env:USERPROFILE/.fleet/..."` in Windows PowerShell 5.1 (which does not expand `~` for a native program) and `%USERPROFILE%\.fleet\...` in cmd.exe.
- **Hook wiring files** (the Claude settings template, the Codex hooks file, the Copilot hook file) are rendered by the installer with resolved absolute paths and are machine-local install output, because the shell Codex and Copilot run hooks under is not known; a hook-wiring edit therefore needs a re-install.
- **Data folder roots are not fleet paths.** They never become keys of `~/.fleet/fleet.toml`; each kind has one owner that resolves it: runtime data through `runtime_data` (`FLEET_DATA_ROOT`, else its per-OS default), temp files through the operating system's temp folder, backup destinations through the backup tool's machine-local config, and cloud-sync, archive and download folders through the config of the app that reads them. A folder nobody has configured is reported as not configured, never replaced by one machine's drive path ([fleet-paths.md](shared-code/fleet-paths.md#data-folders); reasoning in https://github.com/ferraroroberto/project-scaffolding/issues/1302).

Why: the fleet runs as more than one configuration (fleet-config with its launcher, a fleet-config-lite clone with the lite launcher), on different drive roots and under four harnesses. A hard-coded path works only where it was written, and one writer per machine keeps two installers from disagreeing about the answer. Data folders stay out of `fleet.toml` because the installer rewrites that file whole, so a value typed by hand would be lost, and because each kind already has an owner, so a key there would be a second answer to the same question. Rendering the hook wiring removes the one place where an unknown hook shell would have to expand `~`, and one resolver replaces the separate fleet-root guesses that already disagreed.

Enforcement: a `machine-path` rule in the [conventions ratchet](ratchets/code/conventions-ratchet.md) flags a drive-letter root or a home folder by name in a text file, honours `machine-path-exempt: <reason>`, and leaves test fixtures to the `host-identity` rule. It covers data folders too; only the documented runtime-data default root is recognised by the rule itself and needs no marker. Repos adopt it on a baseline that shrinks to zero as each repo's literals are rewritten. The rollout runs in stages tracked from https://github.com/ferraroroberto/project-scaffolding/issues/1031: write the resolver (old paths keep working), rewrite the literals one repo per PR, turn on the rule, then drop the old fallbacks; until the rule ships this entry is held by review.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1020

### Runtime data lives on a fast drive

A long-lived process resolves its SQLite and other fsync-heavy state through the vendored `src/runtime_data.py`: `runtime_db_path(app, filename, env_var=...)` returns `<root>/<app>/<filename>`, the root being `FLEET_DATA_ROOT` or a fixed per-OS default. A repo-relative database path is a defect, fixed by changing the path and never by a junction; a harness that spawns the app sets `<APP>_DATA_DIR` to a per-run temp folder.

Why: a path relative to the checkout ties the physical drive to wherever the repo was cloned, and a junction records nothing, cannot be tested and is walked by a recursive delete.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/636

### One `get_db` dependency owns each SQLite connection

A FastAPI app backed by SQLite opens connections in one `get_db()` dependency (row factory, WAL, `try`/`finally` close), and handlers take it through `Depends(get_db)`, never calling `sqlite3.connect(...)` themselves. Stdlib `sqlite3` stays the default: no ORM, async driver or pool.

Why: a connection opened per handler leaks when the handler raises, and its setup drifts between handlers.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/637

### Outbound HTTP goes through pooled sessions

A long-lived process makes outbound HTTP calls through the vendored `src/pooled_http.py`, a keep-alive session built once, with one retry only for idempotent methods; a bare `requests.get`/`requests.post` in a poll loop, health check or fan-out is a defect. Failing targets are backed off, fan-out is capped and spawned children are not leaked.

Why: a fresh connection per call leaves a `TIME_WAIT` port behind each time, and on Windows that drains the dynamic port range and takes every local web app down at once.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/638

### A dispatched agent works in a worktree, never the primary checkout

Every agent spawned by fan-out tooling builds in an isolated sibling worktree (`<repo>-wt-<N>`, the primary's `.venv` junctioned in) for every repo, enforced by the claim helper on a flag or a dispatch marker rather than by prose; interactive human sessions keep claim-or-worktree. Teardown is each lane's terminal step and strips the `.venv` junction first, residue halts the run, and a live-e2e guard refusal is a hard stop.

Why: a live webapp or tray served from the primary checkout publishes no claim, so a claim-based rule would let an unattended agent edit files out from under it.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/639

### Console subprocess spawns pass `CREATE_NO_WINDOW`

Every console-tool spawn from a Windows process without its own console passes `creationflags=subprocess.CREATE_NO_WINDOW` (0 off Windows) through one helper, `src/no_window.py`, and never adds `DETACHED_PROCESS`; vendor-verbatim modules derive the flag locally. Keeping a child alive across a tray teardown is done by re-parenting, not by a flag.

Why: each unsuppressed child flashes a console window, and `DETACHED_PROCESS` was measured to show one anyway and not to escape a subtree kill.

Enforcement: the [conventions ratchet](ratchets/code/conventions-ratchet.md)'s `no-window` rule.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/640

### The self-hosted Mac nightly is the fleet's one CI

Each public repo's `main` is checked nightly on the self-hosted Mac runner (`nightly-mac.yml`): unit with `windows_only` tests excluded, WebKit e2e and an iOS Simulator smoke, for every adopter whose `main` moved since its last green night and for every adopter on Sunday. Opt-in is a `[ci.nightly]` table in the repo's `.fleet.toml` plus one line in the `NIGHTLY_ADOPTERS` repository variable. A failed test is retried once; a pass on the retry is recorded as flaky, a second failure is red. The local gate stays the per-change contract, hosted Actions gates are retired per repo after three consecutive green nights, and the runner's safety rules (schedule and dispatch only, read-only, no secrets, results stay on the Mac, pull-only delivery) stay as they are. Private repos keep their hosted CI until a private runner registration is decided.

Why: one engine, one result format and no hosted minutes for the whole fleet, running only where something changed, with flakes counted rather than hidden.

Enforcement: `tests/unit/mac/test_nightly_mac_workflow.py` (the safety rules) and `scripts/ci/nightly_matrix.py` (the table contract, selection and retry); contract in [mac-runner.md](testing/mac-runner.md).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/661

### A probe change ships a per-platform fake test

A change that touches process, port or listener probing ships a test that pins each supported platform's probe output with a fake: a recorded or hand-built probe result per platform, injected through a seam, so the macOS shape (a framework Python's moved image path, a refused or partial listener scan, listeners on another address) is caught in the Windows gate with no Mac. Each repo lists its probe modules in `.fleet.toml`. For a probe-touching diff the finish report names the Mac nightly as `unverified`, never folded into the gate's pass. There is no per-change Mac run.

Why: lanes gate on Windows only, so a probe that reads macOS differently reached `main` and turned the Mac nightly red a day later, one repo at a time; a fake per platform moves that discovery into the gate at the cost of a test, not a machine.

Enforcement: the [probe fake ratchet](ratchets/testing/probe-fake-ratchet.md) counts each declared probe module and platform that no test fakes, in a shrink-only baseline; fails any branch whose probe edits leave every test of that probe untouched, a hit no baseline can hold; and prints the Mac nightly's `unverified` line whenever probes moved.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1018

### Every web app binds through one rule, remote access on by default

Every fleet web app decides where it listens through the vendored `src/remote_bind.py` (manifest key `remote_bind`). `remote_access` is on unless the app's config turns it off. On, the app serves every interface over HTTPS: with the certificate in `webapp/certificates/` when there is one (a `tailscale cert` leaf or any other pair the module did not make, never touched), else with a self-signed leaf the module creates once there, reuses and renews only near expiry. Until an app password is set it stays on loopback and Settings says so; a pair it cannot use keeps it on loopback as its own state. Every caller that is not this PC signs in; loopback stays free.

Why: apps that bound loopback whenever no tailnet certificate was present could not be opened from a phone on a computer reached over a VPN by IP, whatever their setting said; the launcher already proved the self-signed path with the browser's Proceed.

Enforcement: the component's tests pin each state, and an app that vendors it is reachable from a phone by IP on a computer with no tailnet, the browser warning once about the certificate. What an untrusted certificate blocks (installing as an app, a service worker) still needs the tailnet certificate, which stays preferred. Each app adopts through its own issue, and an app that has not adopted keeps its own rule until then.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1202

### One fleet glossary plus a glossary per repo

Every thing has one name across the fleet, in code, UI text, docs and issue titles. Two glossaries hold the names: the [fleet glossary](fleet-glossary.md), a vendored component (`fleet_glossary`) for the words every repo shares, and one `GLOSSARY.md` per repo for the app's own words, which never defines a fleet term again. Each entry is a bold term, a definition of one or two sentences, and optional `_Avoid_` (rejected synonyms) and `_Spellings_` lines; casing variants of a term are one term ([glossary.md](repo-standards/glossary.md)). Agents read both before naming anything, through one pointer line in `CLAUDE.md`, with no glossary text in always-on context. Terms are written in as decisions settle them, in the PR that applies them, and the owner reviews them there.

Why: the same thing had several names across repos and inside one repo, so an agent arriving cold coined another and a reader could not tell whether two words meant one thing.

Enforcement: the [glossary ratchet](ratchets/writing/glossary-ratchet.md) counts avoided words per file in a shrink-only baseline and fails, with no baseline, a malformed entry, an avoided word that is also defined, and a repo glossary that defines a fleet term. A word used in the wrong sense, a wrong definition or an unlisted synonym is left to review and the weekly audit.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1021

### Hub callers identify themselves and never assume a model

Every fleet app that calls a local LLM hub (the main hub or its lite sibling) sends `X-Client-Id: <repo>/<feature>` on every request, so the hub's request and error rows name the caller. It never assumes a hub serves a given model: the model is configurable, or read from the hub's `GET /v1/models`, and a model the hub does not serve is skipped with one clear log line naming the feature.

Why: a hub logged repeated `400` errors for a model it does not serve, and nobody could trace them because the hard-coded caller sent no identity; the main hub already reads the header for attribution, but no app sent it and no rule said to.

Enforcement: the [conventions ratchet](ratchets/code/conventions-ratchet.md)'s opt-in `hub-client-id` rule flags an SDK client given a hub `base_url`, or a request to a hub path, that sends no `X-Client-Id` (a hub probing a hub's liveness and a benchmark carry `# hub-client-id-exempt: <reason>`). Each caller repo adopts it through its own issue and adds the header until its baseline reaches zero. Which model a hub serves stays a review matter, since a static scan cannot know it. The hub usage guide in `fleet-config` points here.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1206

### One signed-in public connector may type into sessions

Tailscale is the only path to sensitive surfaces, with one exception that starts with app-launcher's first voice write tool: app-launcher's **voice connector**, a public MCP endpoint that can read and type into sessions. Every condition is a code path, never an instruction to a model:

- **Own listener and hostname:** a separate loopback process behind its own Cloudflare tunnel hostname. The launcher's hostname and its refusal of terminal routes through Cloudflare do not change.
- **Two sign-in layers:** Cloudflare Access is the one sign-in at the edge, so unauthenticated traffic never reaches the PC, and the connector independently verifies Cloudflare's signed token and the owner's identity.
- **Off by default:** a master switch and a switch per vendor; off means nothing is listening.
- **Armed window for writes:** write tools work only for 12 hours after the owner arms them from the launcher on the tailnet with the passkey. Outside it the connector only reads.
- **Refusals:** secret-looking text, destructive steers and killing a session are refused by voice.
- **Read-back:** answering a prompt, stopping a session and a yolo dispatch each need a second, confirming call that repeats what will happen.
- **Log and tag:** every call is logged without message text, and every voice-sent message carries a visible sender tag.

No other app gains a public path to a sensitive surface; a second one needs its own decision.

Why: every hosted voice mode calls a custom connector from the vendor's cloud, so a tailnet-only server cannot serve one, and the realtime speech APIs that could run privately are metered. The owner accepts that session output, personal conversations included, goes to whichever vendor's voice chat reads it. A read tool hands untrusted session text to a model that also holds write tools: the conditions bound what a hijacked model can do, they do not remove the risk.

Enforcement: code and tests in app-launcher, built with the connector's steps. No ratchet: the conditions are the run-time behaviour of one app's listener, which a fleet-wide static scan cannot check.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1265

### Apps publish a capability manifest and the voice connector only routes

An app that voice may drive publishes `GET /api/capabilities` on its own loopback port: `{"contract": 1, "domain": ..., "capabilities": [...]}`. Each entry has an `id` (`^[a-z0-9_.-]{1,64}$`), a one-line voice-ready `description` of at most 200 characters, `kind` (`read` is a `GET` with query arguments, `write` is a `POST` with a JSON body), a `path` under `/api/` and `args` as a JSON Schema object. A `[capabilities]` table in the app's `.fleet.toml` (`domain`, `summary`) opts it in, on the card's `port`.

- **The connector only routes:** it calls `127.0.0.1` on that port, never a host named by a manifest. It validates arguments against the schema and sends `X-Automation-Source: voice`. Writes stay behind its armed window and read-back.
- **Fixed tools, bounded data:** one tool pair per domain switched on (`<domain>_list_actions`, `<domain>_run_action`). Lists are paged at 25, and a manifest is capped at 200 capabilities, truncated with a logged warning past that.
- **The app owns its domain:** its auth, audit, business logic and result wording stay in the app. The connector holds no per-app code, and each domain has a switch that is off by default.

Why: per-app adapters would put every app's domain knowledge in the connector and grow its tool list with every action. Voice apps that cache or cap tool lists make that growth costly, so a new voice action is one change in the owning app instead.

Enforcement: tests in app-launcher's connector (contract validation, caps, armed window, read-back) and a test in each adopting app that every capability it publishes meets the contract. No ratchet: the contract is runtime JSON, which a static scan cannot read.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1296

### Security is held in three layers over 13 categories, and remote-control apps keep six controls

Every repo that runs the security ratchet is checked in 13 vulnerability categories: access, secrets, injection, rendering, paths, transport, ssrf, deserialization, supply-chain, config, ai-trust, resources and formula. Each is held in the first of three layers that can decide it: a scanner rule where a code pattern shows the flaw, a vendored helper where apps share the fix, a contract test in each adopter where only behaviour shows it. A rule is High only for a near-certain pattern and Medium for the rest. Two bounds, how many jobs run at once and how long one may run, are runtime only: the app sets them and its soak test measures them.

An app reached from other devices, or that fetches on someone's behalf, keeps six controls: outbound fetches of a URL it was given go through the vendored `safe_outbound` (public addresses only, every redirect hop re-checked, the address pinned); no credential travels in a query string; a WebSocket presents a short-lived single-use ticket; a webhook route refuses a replayed or stale delivery through the vendored `webhook_replay`; data and scan roots come from the resolver and the owner's configuration, never a bearer-reachable write; and a permission-bypass launch flag (`--allow-all` and equivalents) is an owner-controlled exception, allowed when the owner's setting turns it on and never flagged or gated.

Why: a static scan cannot prove redirect, replay or ticket behaviour, and six apps each inventing a fix would give six partial versions. So the controls sit in the three layers: scanner rules for the shapes, vendored helpers for the shared code, and contract tests each adopter runs against its own code path. The same split fits every other category, and a category nobody reads is printed as `NOT CHECKED` instead of passing for clean.

Enforcement: the security ratchet, whose report has one line per category; for the six controls its `outbound-http-without-safe-helper` and `credential-from-url-query` rules, with `bearer-tier-exec-route` for root and permission-mode writes; the helpers' own tests here; the vendored contract checks (`tests/api/security/_security_contract.py`) and the template each adopter fills. Baselines stay shrink-only: an adopter fixes what the new rules list, never baselines it; the code fixes themselves are not automatic. Doc: [security-ratchet.md](ratchets/safety/security-ratchet.md) ("The category report", "Safe remote control").

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1309

### A branch folder keeps at most 7 loose files and shows at most 20 entries

A folder with subfolders holds its package marker and entry files plus at most 7 loose files. Any folder shows at most 20 entries, counted as a person sees them (vendored files included); a split aims for 12. Asset folders are exempt from both rules.

Why: judges classed about 15% of loose files as belonging to the folder as a whole, about seven a folder. Five leaves no room for an entry file and its wiring, ten lets the half-split return, and 20 entries fit one screen and one unfiltered listing.

Enforcement: both rules are mechanical, so a ratchet checks them and a folder that fails today is fixed by a folder pull request. The structure ratchet's `loose` and `entries` rules do, warn-first until a repo switches them on: [structure-ratchet.md](ratchets/code/structure-ratchet.md#folder-rules).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1351

### The 40-module limit is retired

The 20-entry rule is the only folder-size rule; asset folders stay exempt. There is no module-count limit and no second size number.

Why: a numeric limit is met one file at a time (42 folders hold exactly 40 modules), and the 26 folders that show more than 40 modules pass only because vendored files are not counted.

Enforcement: the structure ratchet counts no modules; its folder rules replace the limit ([structure-ratchet.md](ratchets/code/structure-ratchet.md#folder-rules)).

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1352

### Tests use one axis, `tests/<level>/<domain>/`, with levels unit, api and e2e

Tests sit in `tests/<level>/<domain>/` with a closed list of three levels: `unit`, `api` and `e2e`. Integration is not a level and no other level may be created; a folder under another level name (js, acceptance) moves into one of the three.

Why: one axis is the one a reader guesses first, and a closed list written in one place is checkable where an open convention drifts.

Enforcement: a ratchet rule checks the level list, shipped as a warning first.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1353

### Security tests split by what they do, under `unit` and `api`

A code scanner or static check (secrets or passwords in the code) sits in `tests/unit/security/`; a test that calls endpoints (auth, bad input) sits in `tests/api/security/`. There is no `tests/security/`. Both folders exist in every repo with tests, even where the level is under the folder limit, and the folder names them, so the files take no prefix.

Why: security tests matter enough to stand on their own, and a top-level `security` folder would be a fourth test level.

Enforcement: the structure ratchet's `security-tests` rule, shipped as a warning first, and the security ratchet, which reads its contract test from `tests/api/security/`.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1388

### Shared code ships as packages pinned by version, not copied

The ratchet scripts and the `src/` helpers are each published as a versioned package from project-scaffolding, and every other repo pins a version instead of copying the files. Semantic Versioning from 1.0.0, with a changelog entry on every release stating its kind and why. An update bot in each repo's CI opens the pin change, and a repo with no CI uses a self-hosted runner or a local job. A passing patch or minor bump merges itself only in repos the owner switched on; a major is always manual.

Why: a pinned package removes the copies from every folder at once (1,553 loose files are vendored copies) and makes an update a one-line change.

The helpers keep their `src.<name>` import names through a shim in the app's `src/__init__.py` ([helpers-package.md](shared-code/helpers-package.md)).

Enforcement: the ratchet scripts and `src/` helpers ship as `fleet-ratchets` and `fleet-helpers`, outside the vendored manifest and the hand-run propagation waves; what is not packaged, such as the web components, stays vendored.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1354

### The release step runs every adopter's checks before tagging

Before a version of `fleet-ratchets` or `fleet-helpers` is tagged, the checks of all adopters run against it, read from the pins of the repos under the fleet root and never from a list. A repo the version breaks makes the release a major and it waits for the owner; a result that cannot be established holds it too; all passing makes it a minor or patch as the changelog states. A repo already red on the release it pins is named and not counted. The label comes only from pass or fail, never from an LLM; an LLM may draft the changelog text.

Why: a check of removed or renamed public functions would have caught none of the 20 changes that broke consumers in 90 days; what breaks them is stricter rules, new required files, moved paths and changed outputs, which only real consumers' checks reveal. A sample protects only the repos in it: a release that passed one broke five adopters outside it.

Enforcement: the release step itself ([Release step](ratchets/general/ratchets-package.md#release-step)), with the update bot's green-only auto-merge as the second net.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1501

### Security scanners and rules stay unpinned; failures are labelled as the security baseline

Scanners and their rules are fully unpinned. A new security rule fails the ratchet on purpose and forces a fix; security is an exception to warn-first, and the only other one is the UX surface ratchet's missing ids and walks. Every such failure states that it comes from the security baseline.

Why: security is the current priority, so a new finding surfaces at once rather than waiting for a release, and the label tells a security failure from any other at a glance.

Enforcement: the security ratchet inside the ratchets package. A repo can go red with no change of its own when a scanner or rule updates, and the release step's pass or fail covers package changes, not scanner drift.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1356

### New ratchet rules ship as warnings first

A new ratchet rule reports and does not fail. Each repo switches the rule on itself, and at that moment its baseline absorbs what already exists, so only new violations fail. Security rules are the one exception.

Why: most breaks in 90 days of scaffold changes came from stricter rules and new required fields landing as hard failures across many repos at once; a per-repo opt-in is taken when the repo is ready, not as a fleet-wide red.

Enforcement: the ratchets package ships each new rule at warning level, and the per-repo switch is tracked.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1357

### The ratchets package is built first and proven on the pilots

The ratchets package is built first and the whole package flow (release step, pin, bump, gate, merge) is proven on the pilots app-launcher, app-launcher-lite and fleet-config; then the release step is added, then the folder pull requests. The pilots are the three repos with the lowest sum of ranks by source lines and by commits in 90 days.

Why: the layout sort's waves move files that the ratchets check and would otherwise re-vendor copies the packages then replace; the biggest, busiest repos make the test real, and app-launcher-lite also exercises the GitLab-only sync path.

Enforcement: the order of the epic's child issues; the folder pull requests wait until the package flow is proven.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1358

### Two CPU-load proofs stay, one weekly and one on timing diffs

Two deliberate CPU-load proofs stay in the fleet. The **weekly burst** runs the burn, load and wall-clock acceptance units, the CPU-burn helper's self-test included, once on Sunday on the main machine, never per change. The **focused load run** in `/issue-finish` fires only when a diff touches threads, executors, background tasks or timing code: the unit tests that exercise that code run once more under below-normal-priority CPU burners, holding the [box load lock](testing/ci-conventions.md#box-load-lock--a-cpu-burn-never-overlaps-a-gate) exclusively. A new burn proof is a weekly unit or a load-run test, never a per-change gate stage, and a proposal to retire either proof has to show that the race class is caught some other way before merge.

Why: a test that reads background work before it finished passes on the fast development machine and fails on a slower one, and the load run turns that race red before the merge instead of a night later. The PC load check and lane admission prevent overload but expose no timing bug, so neither replaces it. The cost is bounded: one weekly run, and a load run only on timing diffs, over the affected tests, below normal priority, never beside a gate.

Enforcement: the weekly burst of the [test value ratchet](ratchets/testing/test-value-ratchet.md) and step 3d of `fleet-config`'s `/issue-finish` skill, which decides from the diff whether the load run fires.

Issue: https://github.com/ferraroroberto/project-scaffolding/issues/1392
