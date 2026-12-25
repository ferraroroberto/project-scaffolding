# Diff-proportionate e2e routing

The pre-ship gate (`scripts/verify-before-ship.ps1`) used to run the whole `tests/e2e` browser suite on every change, regardless of what the diff touched. For a dual-projection Playwright suite that is minutes of Chromium + WebKit for a diff that changed one backend function or one SVG — pure cost, no added signal.

**Diff-proportionate routing** fixes that: the gate's browser phase classifies the branch's changed files against a per-project rule table and runs a browser slice *proportionate* to the diff. It is **fail-safe** — any uncertainty escalates to the full suite, never narrows it — and **automatic**, driven by `git diff`, with no manual `--fast` flag.

This was proven first in one app (its `scripts/classify_e2e.py`) and promoted here as a parameterized fleet convention. The difference: that app hardcoded *its* layout into the classifier; the scaffold version reads the rules from each repo's own `.fleet.toml`, so the **mechanism** is shared and the **rules** are declared per-project.

## Who this applies to

Only web-app-shaped repos with a real browser e2e suite benefit — the dual-projection Playwright apps and this scaffold itself. A pipeline repo with no `tests/e2e/` has nothing to route; it simply declares no `[e2e]` table and the gate keeps running whatever `pytest` it already runs.

## The tiers

The gate's browser phase runs one of three tiers, plus an optional narrowing of `full` (below), chosen by the **worst** (highest) tier any changed file maps to:

| Tier | When | What runs |
|---|---|---|
| `skip` | every changed path matched a declared `none` rule (backend / docs / tooling only), or is the rule-less `.ignore` | no browser suite at all |
| `static` | the worst-matching path is a `static` rule (inert assets — images, fonts, an inert vendored HTML fragment) | the narrow `static_pytest_target` (e.g. the smoke test), on `static_browsers` |
| `full` | any path matched a `full` rule, **or matched no rule at all** (`.ignore` excepted), **or** the diff is empty, **or** the repo declares no usable `[e2e]` table | the whole `full_pytest_target` (default `tests/e2e`) |
| `surface` | the diff would route `full`, but every `full`-tier path belongs to exactly one declared `[[e2e.surface]]` | that surface's `pytest_targets` (plus `static_pytest_target` if a static path rides along), suite-default browsers |

The `full` row is the fail-safe. **Under-testing must never be the outcome of uncertainty** — an unrecognized path, a mixed diff, a malformed table, or an empty diff all run the full suite. The table only ever narrows what an *already-recognized-as-narrow* diff runs; it can never make an unmatched change run less.

## Declaring the rules — the `.fleet.toml` `[e2e]` table

The rules live in each repo's `.fleet.toml` (the same file that already carries the fleet-map card), under an `[e2e]` table plus an ordered list of `[[e2e.rule]]` entries. TOML was chosen over a CLAUDE.md block so the classifier loads it with stdlib `tomllib` — zero custom parsing — and the rules are versioned alongside the code they classify.

```toml
[e2e]
static_pytest_target = "tests/e2e/test_smoke.py"  # what `static` runs
static_browsers       = ["chromium"]              # browsers for the static slice
full_pytest_target    = "tests/e2e"               # what `full` runs (the default)

# Rules are evaluated top-to-bottom; FIRST MATCH WINS. Put the most specific
# rules first (e.g. an inert-HTML STATIC rule above the FULL rule for the same
# directory).

# A rule matches on any combination of:
#   prefix      = "app/webapp/static/"   posix path prefix
#   extensions  = ["svg", "png"]         lowercase extensions (no dot)
#   path        = "app/app.py"           exact repo-relative path
#   label       = "static-asset"         optional, shown in the routing reason
# prefix + extensions together = "under this dir AND one of these types".
# A rule with none of prefix/path/extensions matches NOTHING (guarded, so a
# stray `{tier=...}` row can't silently swallow the whole diff).

[[e2e.rule]]              # inert assets under the static tree -> static
tier       = "static"
prefix     = "app/webapp/static/"
extensions = ["svg", "png", "jpg", "webp", "ico", "woff2", "webmanifest"]

[[e2e.rule]]              # a vendored HTML fragment is inert markup -> static
tier       = "static"    # (its .css/.js siblings are NOT here -> fall to full)
prefix     = "app/webapp/static/_vendored/"
extensions = ["html"]

[[e2e.rule]]             # real browser surface -> full
tier   = "full"
prefix = "app/webapp/"

[[e2e.rule]]             # backend python -> no browser impact -> none
tier       = "none"
prefix     = "src/"
extensions = ["py"]
```

See this repo's own `.fleet.toml` for the complete worked example the scaffold ships.

### Rule-writing guidance

- **List `full` and `none` rules explicitly; let `unclassified` catch the rest.** Anything you don't classify falls to `full` by design. That is safe (over-tests) but noisy — if the gate keeps running `full` for diffs you expected to be `skip`, a path is unclassified and wants a `none` rule.
- **CSS/JS route to `full`, never to a curated subset.** Global stylesheets and the WebKit projection are exactly where layout regressions surface; a hand-maintained "layout subset" is both drift-prone and an under-testing risk. Keep static assets to genuinely inert file types. The one narrowing a shared stylesheet gets is the rule-by-rule selector ownership in [Shared stylesheets](#shared-stylesheets--narrowing-by-the-rules-a-diff-changes) below, which fails safe to `full` on anything it can't attribute.
- **`.ignore` needs no rule.** It only steers search tools and a re-vendor regenerates it, so the classifier routes it `none` when no rule of yours matches it; a declared rule still wins, and a missing or unusable table still runs the whole suite.
- **Order matters.** A `static` rule for `_vendored/**.html` must come *before* the `full` rule for the enclosing `app/webapp/` prefix, or the broader rule wins first and the fragment routes to `full`.

### A built static site's table

A built static site (the `static-site` shape with `content/`, `site/` and `scripts/`, see `docs/repo-standards/repo-layout.md`) routes on its **build output**, not its source. Its gate rebuilds `site/` and fails when the committed copy differs, so every source or build change that alters what a browser loads also changes `site/`, and `site/` alone decides the tier. The source and the build scripts can then be `none` without ever hiding a page change:

```toml
[e2e]
static_pytest_target = "tests/e2e/test_smoke.py"
static_browsers      = ["chromium"]
full_pytest_target   = "tests/e2e"

[[e2e.rule]]              # images and fonts in the build output are inert -> static
tier       = "static"
prefix     = "site/"
extensions = ["webp", "jpg", "jpeg", "png", "gif", "svg", "ico", "woff2"]

[[e2e.rule]]              # every other built file (pages, stylesheet, script, _redirects) -> full
tier   = "full"
prefix = "site/"

[[e2e.rule]]              # the source: a change a browser can see also changes site/
tier   = "none"
prefix = "content/"

[[e2e.rule]]              # the build, preview and check scripts: the same reason
tier       = "none"
prefix     = "scripts/"
extensions = ["py"]

[[e2e.rule]]
tier   = "none"
prefix = "docs/"
```

The `none` rules are safe only while the gate's stale-build check runs before the browser phase; a site without that check routes `content/` to `full` instead. `tests/e2e/`, the gate script and `.fleet.toml` match no rule, so they fall to `full`. `tests/unit/gate/test_classify_e2e.py` loads this block and pins its routing.

### Tests at `tests/<level>/<domain>/`

A repo on the [test layout](../repo-standards/repo-layout.md#test-layout) keeps the same table and moves only the paths that name a test. `tests/e2e/` stays the suite (`full_pytest_target`) and takes a `full` rule ahead of the `tests/` `none` rule; `unit` and `api` tests route `none`. The smoke target and each surface's targets name their domain folder:

```toml
[e2e]
static_pytest_target = "tests/e2e/smoke/test_smoke.py"
static_browsers      = ["chromium"]
full_pytest_target   = "tests/e2e"

[[e2e.rule]]
tier       = "static"
prefix     = "app/webapp/static/"
extensions = ["svg", "png", "ico"]

[[e2e.rule]]
tier   = "full"
prefix = "app/webapp/"

[[e2e.rule]]
tier   = "full"
prefix = "tests/e2e/"

[[e2e.rule]]
tier   = "none"
prefix = "tests/"

[[e2e.surface]]
name           = "board"
prefixes       = ["tests/e2e/board/"]
pytest_targets = ["tests/e2e/board"]
```

## Surfaces — narrowing `full` to one slice of the suite

A repo whose suite has grown past a handful of tests pays for the whole of it on every `full` diff, even when the change sits squarely inside one view. `[[e2e.surface]]` entries let the repo say which tests cover which paths. They are optional: with none declared, routing is exactly the three tiers above.

```toml
[[e2e.surface]]
name           = "nav"
prefixes       = ["app/webapp/static/_vendored/shell/nav/"]   # and/or exact `paths`
paths          = ["tests/e2e/test_vendored_nav.py"]
pytest_targets = ["tests/e2e/test_vendored_nav.py"]      # one or more test paths
```

The classifier narrows to `surface` **only** when every one of these holds; otherwise the verdict stays whole-suite `full`:

- no changed path is unclassified (the rules come first; a surface can never rescue an unmatched path);
- every path whose rule tier is `full` **or `static`** matches a surface, and exactly one (a path claimed by two surfaces is ambiguous). "Inert" markup can still be the page another harness drives, so a static path no surface owns keeps the whole suite;
- all of those paths belong to the **same** surface (a diff spanning two surfaces runs everything);
- the diff does not touch `.fleet.toml` or `scripts/classify_e2e.py` — a change to the surface map is never judged by that same unreviewed map — and no path contains a `..` segment;
- the surface declaration is usable. Every entry needs a `name` made only of `[A-Za-z0-9_.-]`, because names are echoed into the `E2E_*` lines the gate parses. It needs at least one matcher, and every `prefixes` entry must end in `/` so a prefix can never claim a sibling folder that starts with the same letters. `pytest_targets` must be a non-empty list of relative, whitespace-free paths that exist inside `full_pytest_target`, with no `..` and no absolute path. Names must be unique. One bad entry disables **all** surfaces, and the reason is appended to `E2E_REASON` on a rule-driven `full` verdict (an empty diff, a `skip` or a `static` verdict never consults surfaces).

Paths routed `none` ride along silently; a `static` path inside the surface adds `static_pytest_target`. The gate prints `E2E_TIER=surface`, `E2E_SURFACE=<name>` and a space-separated `E2E_PYTEST_TARGET`, which `verify-before-ship.ps1` splits into separate pytest arguments. Browsers are the suite default, exactly as for `full`.

**Surface-writing guidance.** A surface owns a feature's own files and its own tests, nothing shared. Keep global stylesheets, shared JS, `conftest.py`, shared test helpers and page shells out of every surface's `prefixes`/`paths`, so a change there still runs the whole suite. A global stylesheet is claimed rule by rule through `selectors` instead (next section). When one harness mounts on another surface's page (this repo's nav harness loads the component gallery), list that harness in the owning surface's `pytest_targets` too. Pin every surface in `tests/unit/gate/test_classify_e2e.py`, with one path that narrows and one shared path that must not, in the same PR that declares it.

## Shared stylesheets — narrowing by the rules a diff changes

A shared stylesheet sits outside every surface, and nearly every UI change touches it. In one app's 60 merged PRs before 2026-09-24, `styles.css` rode along in 36, and every one routed `full`. A repo can declare the stylesheet shared and give each surface the CSS selector prefixes it owns:

```toml
[e2e]
shared_stylesheets = ["app/webapp/static/styles.css"]

[[e2e.surface]]
name           = "board"
paths          = ["app/webapp/static/board.js"]
selectors      = [".board-", "#tabBoard", "#paneBoard"]   # literal prefixes of a selector
pytest_targets = ["tests/e2e/test_board_tab.py"]
```

The classifier reads the sheet at the merge-base and in the working tree, and attributes every changed line to the CSS rule whose selector or declarations it holds. Blank and comment-only lines are ignored. The sheet counts as that one surface's path for this diff **only** when each changed rule's every selector starts with a prefix of exactly one surface, and they all name the same surface. It keeps the whole suite (`full`) for:

- a custom property (`--token: …`) anywhere, or any rule whose selector starts with `:root`: a token reaches every rule that reads it;
- any at-rule and anything inside one: `@media`, `@supports`, `@container`, `@import`, `@font-face`, `@keyframes`…;
- a nested rule, or text outside every rule;
- a selector no surface claims (`body`, `.app-item …`), or one two surfaces claim;
- a sheet the scanner can't follow (an unclosed block, comment or string), a sheet deleted or unreadable, or a diff with nothing but comments changed;
- an explicit file list on the command line (`classify_e2e.py a.css`): it carries no diff text.

A `selectors` entry starting with `:root` disables every surface, like any other malformed entry.

**Counterfactual (one app, the 60 PRs merged before 2026-09-24).** The baseline is `main`'s classifier: 48 full, 2 surface, 10 skip. With `styles.css` declared shared, `board` owning `.board-`/`#tabBoard`/`#paneBoard` and `journal` owning `.journal-`/`#journal`/`#tabJournal`/`#paneJournal`, it is **44 full, 6 surface, 10 skip**. Two PRs narrowed through the sheet and two as self-only test modules (next section). Of the 36 PRs touching `styles.css`, 4 were owned by one surface, 17 changed a selector no surface claims (mostly `.app-item …` and other tabs with no surface yet), and 15 changed a token, `:root` or a rule inside `@media`. A repo gets more out of this by declaring surfaces for its other tabs than by loosening the fail-safes.

## Self-only e2e test modules

An edited test module that no surface owns (`test_*.py` or `*_test.py` under `full_pytest_target`) runs only itself, on the suite-default projections, when it exists on disk and no other file in the suite imports it. With nothing else to narrow, the verdict is `surface` named `self`; beside one surface's paths, the module joins that surface's targets. Shared helpers (`conftest.py`, `_*.py`, fixtures), a deleted module and a module another test imports keep the whole suite. Without this rule a lone test-module edit runs the whole suite (3 of that app's 54 full PRs did).

## How the gate consumes it

`scripts/classify_e2e.py` is the mechanism. It:

1. reads the `[e2e]` table from `.fleet.toml` (fail-safe to `full` if absent/invalid);
2. computes the changed-file set — the union of `main...HEAD`, working-tree edits (`git diff HEAD`), and untracked files, so a *pre-commit* run classifies correctly — and, for each declared shared stylesheet in it, the rules changed between the merge-base and the working tree;
3. classifies each path (first match wins) and takes the worst tier;
4. prints a machine-readable block the PowerShell gate parses:

```
E2E_TIER=static
E2E_BROWSERS=chromium
E2E_PYTEST_TARGET=tests/e2e/test_smoke.py
E2E_REASON=static-asset: app/webapp/static/icons/foo.svg
```

A `surface` verdict adds one line and a space-separated target:

```
E2E_TIER=surface
E2E_BROWSERS=
E2E_PYTEST_TARGET=tests/e2e/test_vendored_components.py tests/e2e/test_vendored_nav.py
E2E_REASON=surface components: app/webapp/static/_vendored/surfaces/card/card.css
E2E_SURFACE=components
```

`verify-before-ship.ps1` runs the byte-compile + non-e2e pytest phases **unconditionally** (they already cover backend Python), then routes **only** the browser phase on `E2E_TIER`. On CI (`$env:CI -eq "true"`) routing is bypassed and the full suite always runs — the local gate is where routing is proven first.

Run it standalone to see how the current branch would route:

```powershell
& .\.venv\Scripts\python.exe scripts\classify_e2e.py            # classify the live diff
& .\.venv\Scripts\python.exe scripts\classify_e2e.py a.js b.svg  # classify an explicit list
```

## Timing source

`fleet-config`'s `/e2e-audit` prices waits, durations and parallelism from the gate's own record. `[e2e] junit_xml` names it (`data/logs/e2e-junit.xml`, ignored by git). The gate writes it on a `full`-tier browser run only, so a surface or smoke slice never replaces the whole suite's timing, and copies a green one from a linked worktree to the primary checkout, which outlives the worktree. `E2E_JUNIT_PUBLISH=0` keeps a run's report in its own checkout. A copy that fails warns and leaves the verdict alone.

This repo's gate runs the `full` tier on 3 `pytest-xdist` workers (`-n 3 --dist loadfile`); a narrower tier and a bare `pytest tests/e2e` stay serial. The slowest module is the floor, so more workers gain nothing. A harness that takes a fixed or picked port derives it from `PYTEST_XDIST_WORKER`, so two workers never share one.

The report holds the last full run, not a history, so a red seen in an earlier run is not in it.

## Anti-drift guard

A routing table is only safe if it stays honest as the layout evolves — a new view directory that nobody adds a `full` rule for would silently route to `skip` if some broader `none` rule swallowed it. Two things guard against that:

- **The `unclassified → full` fail-safe** means a *new, unclassified* path over-tests rather than under-tests. Drift fails safe by construction.
- **`tests/unit/gate/test_classify_e2e.py`** loads the real `.fleet.toml` and asserts representative paths (a vendored CSS, an app page, a backend module, an SVG asset) each land in the tier their rule intends. An edit that silently under-routes a real e2e surface fails there.

Keep both. When you add a new e2e-relevant directory, add its `full` rule to `.fleet.toml` **and** a representative assertion to that test, in the same PR — the same anti-staleness contract as the `.fleet.toml` `description` field and `docs/architecture.mmd`.

## Auditing the routing

The nightly full run audits these rules after the fact: `scripts/tools/routing_audit.py` flags a failure that routing would have skipped (`docs/testing/mac-runner.md`, "Routing audit").

## Diff-proportionate e2e routing (`.fleet.toml` `[e2e]` + `classify_e2e.py`)

Moved verbatim from `CLAUDE.md` so the always-on file stays under its size cap. `CLAUDE.md` keeps each section's heading, its *apply only if* gate and one-line rules, and points here for the full procedure, reasoning, snippets and decision records. Headings match `CLAUDE.md`'s, so a reference to a section by name resolves in either file.

*Apply only if this project has a browser e2e suite (`tests/e2e/`) wired into `verify-before-ship.*`.*

Makes the local gate's browser phase proportionate to the diff instead of running all of `tests/e2e` every change. Proven in one app (`scripts/classify_e2e.py`), promoted here parameterized.

- **Mechanism shared, rules declared per-project.** `scripts/classify_e2e.py` reads an `[e2e]` table from the repo's own `.fleet.toml` (paths→tier map). TOML so stdlib `tomllib` loads it with zero custom parsing, rules versioned beside the code they classify. `.fleet.toml` is the single auditable home for the routing table.
- **Three tiers, worst-wins across the diff, plus an optional `surface` narrowing of `full`:** `skip` (every changed path declared `none` — backend/docs/tooling — or the rule-less `.ignore`) — no browser suite runs; `static` (worst path declared `static` inert asset) → narrow `static_pytest_target`; `full` (any `full` path, any unmatched path, empty diff, or no usable `[e2e]` table) → whole `full_pytest_target`.
- **Fail-safe is the point — uncertainty escalates, never narrows.** Unrecognized path, mixed diff, malformed/absent table all route to `full`. The table can only shrink an already-recognized-narrow diff, never a matched change further. CSS/JS route to `full` (no curated "layout subset" — drift-prone, under-testing risk), except a declared shared stylesheet whose changed rules one surface's `selectors` own, and a self-only e2e module that runs just itself; `static` stays to genuinely inert types (images, fonts, inert vendored HTML fragments). Rules are first-match-wins — declare specific `static` rules before the broader `full` prefix they sit under.
- **Wiring:** `verify-before-ship.*` runs byte-compile + non-e2e pytest **unconditionally**, then routes **only** the browser phase on the classifier's `E2E_TIER`. On CI (`$env:CI`) routing is bypassed, full suite always runs.
- **Anti-drift guard mandatory — two required:** the `unclassified→full` fail-safe, **and** `tests/unit/gate/test_classify_e2e.py` loading the real `.fleet.toml` and asserting representative paths land in their intended tier. New e2e-relevant directory → add its `full` rule to `.fleet.toml` **and** a representative assertion to that test **in the same PR** (same anti-staleness contract as `.fleet.toml` `description` and `docs/architecture.mmd`).
- **Ref:** full schema/rule-writing: `docs/testing/e2e-routing.md`. Web-app-shaped adopters get one-line pointer issues for follow-on adoption — not scoped here.
