# Ratchet catalog

Every rule every vendored ratchet enforces, grouped by what it protects, each with what it catches, a minimal bad and fixed snippet, whether it is on by default, and how to except one hit. Read it top to bottom to learn the system; open one section to look a rule up. A person and an agent read the same page.

The ratchets are the baseline-and-ratchet stages of the pre-ship gate: stdlib-only scripts that measure one kind of debt and fail only when it grows. They sit in `scripts/ratchets/` in this scaffold and flat in `scripts/` in a repo that adopts them, so every path on this page and in each ratchet's own page is the adopter's, `scripts/<name>.py`. This page is the rule reference. The steps to bring them into a repository are in [adopting-ratchets.md](adopting-ratchets.md), every ratchet has [one shared shape](#the-shared-shape), and each ratchet's own page (linked in its section) holds its limits and procedure. Every rule below was derived from the scripts' own rule tables and the bad and fixed snippets were run against them; `tests/unit/ratchets/general/test_ratchet_catalog.py` fails when a script gains or drops a rule this page does not list.

- [The mechanism in one screen](#the-mechanism-in-one-screen)
- [Tiers: per change and weekly](#tiers)
- [How to read an entry](#how-to-read-an-entry)
- [Code shape: structure](#code-shape-structure)
- [Comments and docs: comment, docs, doc references](#comments-and-docs)
- [Dead and duplicate code: dead code, static](#dead-and-duplicate-code)
- [Runtime safety: conventions, runtime write](#runtime-safety)
- [Agent instructions: instruction](#agent-instructions)
- [Usage tracking: usage track](#usage-tracking)
- [UX surfaces: ux surface](#ux-surfaces)
- [Design system: design lint](#design-system)
- [Request budget: request budget](#request-budget)
- [Windows-only tests: windows only](#windows-only-tests)
- [Per-platform probes: probe fake](#per-platform-probes)
- [Machine-local values: port host, clean tree](#machine-local-values)
- [Install standard: install standard](#install-standard)
- [Personal data: personal data](#personal-data)
- [Shared vocabulary: glossary](#shared-vocabulary)
- [Failures reported as empty: unknown state](#failures-reported-as-empty)
- [Start-here pages: start here](#start-here-pages)
- [Security: security](#security)
- [Test value: test value](#test-value)
- [Exceptions and burn-down](#exceptions-and-burn-down)
- [Adoption order](#adoption-order)

## The mechanism in one screen

A ratchet **measures** one kind of debt, **records** today's count in a committed baseline, and **fails only when a count rises**. Existing debt never blocks work, and it cannot grow.

Each ratchet is off until the repository's `.fleet.toml` has a table for it with `enabled = true`. An absent table, or `enabled = false`, prints "not enabled" and exits 0: a declared skip, never an inferred one.

A rule added after the package's 1.0.0 ships warn-first: it prints `WARN (warn-first rule, not failing)` until the repo lists it in the table's `switch_on`, then one `--update-baseline --allow-additions` absorbs what exists. Security rules are the exception and fail at once ([ratchets-package.md](ratchets-package.md)).

```toml
[comment_ratchet]
enabled  = true
baseline = ".ratchets/comment.json"   # the default; one baseline file per ratchet
include  = ["src/"]                    # path prefixes; the default is the whole tree
```

The first run writes the baseline. It is sorted JSON with one entry per line and no line numbers, so an edit above a finding never churns it:

```
$ .venv/Scripts/python.exe scripts/comment_ratchet.py --init
comment ratchet: wrote .ratchets/comment.json with 1 entr(ies), 1 finding(s)
```

```json
{
  "version": 1,
  "entries": [
    {"key": "src/billing.py", "count": 1}
  ]
}
```

A change that adds a finding fails by name, with the line and the fix:

```
$ .venv/Scripts/python.exe scripts/comment_ratchet.py
comment ratchet: 1 entr(ies) with MORE findings than the baseline:
  src/orders.py: 1 (baseline none -- not baselined)
      line 2: #77  | # retry once, added for #77
```

Paying debt down is a separate, visible step:

```
$ .venv/Scripts/python.exe scripts/comment_ratchet.py --update-baseline
comment ratchet: .ratchets/comment.json now has 0 entr(ies), 0 finding(s) (1 lowered or dropped, 0 raised or added)
```

| Command | What it does |
|---|---|
| (no flag) | Check: what the gate runs. Compares the tree with the baseline. |
| `--init` | Write the first baseline. Never overwrites an existing one. |
| `--update-baseline` | Lower or drop entries. Refuses, and writes nothing, while anything rose. |
| `--update-baseline --allow-additions` | The one flag that raises or adds entries. It shows in review as added baseline lines. |

| Exit | Meaning | Gate |
|---|---|---|
| 0 | Pass, or the ratchet is not enabled | passes |
| 1 | A count rose, or the baseline file is missing | fails |
| 2 | Bad configuration, baseline or arguments | fails |
| 3 | **Not confirmed**: the check could not run (a tool, sibling module or file missing, `git` unusable). Its own state, never folded into a pass | fails |
| 4 | **`EMPTY_SCAN`**: a scan target matched no files, so nothing was checked. The message names the target | fails |

### The shared shape

Every ratchet is built the same way; only its perimeter and scope differ:

- one stdlib script, `scripts/ratchets/<name>_ratchet.py`, shipped in the [`fleet-ratchets` package](ratchets-package.md) that every repo pins;
- a `[<name>_ratchet]` table in `.fleet.toml` (`enabled`, `baseline`, scope options);
- a committed `.ratchets/<name>.json`: `--update-baseline` only shrinks it, `--allow-additions` adds and shows in review;
- exit 0 pass, 1 a measure rose, 2 bad config, 3 not confirmed (fails the gate, never a skip);
- its own stage in `verify-before-ship`, never path-routed;
- one `docs/<name>-ratchet.md` explaining the rule and how to fix a hit, shipped with the package, published as its own `[components]` entry, kept at the same path in an adopter and named in the script's failure output;
- a legitimate single exception carries `<rule>-exempt: <reason>`.

### How a new convention joins

A new convention is a ratchet change in project-scaffolding, then a `fleet-ratchets` release that the update bot brings to each repo, [warn-first](ratchets-package.md#new-rules-ship-warn-first-with-three-exceptions) until the repo switches the rule on; adopters go in green on an `--init` baseline and burn it down. Where it goes depends on its shape:

- **One pattern** joins the [conventions ratchet](../code/conventions-ratchet.md) as an opt-in rule, even when it reads text files rather than Python (`no-pwsh-stub`, `subprocess-timeout`).
- **Its own perimeter, baseline semantics or size measure** makes it a new ratchet.
- **A job with one home** (a pooled HTTP session, one connection dependency, one static-file class) is a [`[[conventions_ratchet.must_use]]`](../code/conventions-ratchet.md#must-use) entry in the adopting repo's `.fleet.toml`, so it needs data, not new code.
- **A name a repo removes** (a flag, a skill, an environment variable, a config key) is a `retired` entry in the [doc references ratchet](../writing/doc-refs-ratchet.md), added in the PR that removes it.

### A scan that reads nothing

A ratchet that points at a folder whose files moved away has no hits, and would pass for the wrong reason. So every ratchet that reads a set of files goes through one shared guard (`ScanGuard` in `ratchet_baseline.py`). It prints how many files were read, in total and under each target the repository declares, and exits 4 when a declared target, or the whole scan, matched none:

```
comment ratchet: scanned 41 file(s) (src/: 41, scripts/old/: 0)
comment ratchet: EMPTY_SCAN: scan target "scripts/old/" matched no files, so nothing there was checked
```

A declared target is an entry the repository itself writes in a key that names what to read: `include`, `paths`, `print_paths`, `must_use` `paths`, `code_folders`, `browser_paths`, `server_paths`, `handler_dirs`, `test_paths`, `probes`, `captures`, `skill_dirs` or `unit_roots`. A ratchet's built-in default is not one: a repository without `docs/` passes as long as the ratchet reads something. `--init` and `--update-baseline` stop too, so an empty scan never writes or shrinks a baseline.

When a target may be empty, say so with the reason, and the ratchet passes and prints it. Use `"."` for the whole scan:

```toml
[comment_ratchet]
enabled      = true
include      = ["src/", "tools/"]
may_be_empty = { "tools/" = "the first tool arrives with the importer" }
```

An entry that names no target of that ratchet is a configuration error (exit 2), so a declaration cannot outlive its target. Four ratchets have no scan to guard, because they judge named files or a running app, and a missing file is already their finding: install standard, start here, clean tree and untrack pull. `run_ratchets.py` prints the stage as `EMPTY SCAN` and exits 1.

Every baseline lives in the `.ratchets/` folder at the repository root, one `<name>.json` per ratchet, so the root shows what the project is rather than its debt records. Every ratchet resolves the path through one shared sibling, `scripts/ratchet_baseline.py`, vendored with each. A ratchet that finds its baseline at the old root path (`.<name>-ratchet-baseline.json`) moves it into `.ratchets/` on its next run and says so; commit the move. It never keeps two copies: when both exist it stops with exit 2 and leaves both untouched until one is deleted. A `baseline` key in `.fleet.toml` that names the old root path is read as the new default, so an adopter's existing table needs no edit; any other `baseline` value is used as written.

A check that is switched off (`duplicates = false`, a runtime probe with no test command) prints **OFF**, never "clean". `scripts/run_ratchets.py` runs every enabled ratchet in stage order: static, comment, docs, structure, instruction, doc references, dead code, conventions, runtime write, usage track, ux surface, design lint.

## Tiers

Every ratchet is judged on each change, except the checks below, whose reds have been upkeep rather than a functional or security defect. The list is `WEEKLY` in `ratchet_baseline.py`.

| Weekly check | Still judged on each change |
|---|---|
| test value (`new-test-value`, `spawn-budget`, `flake-ledger`) | nothing |
| dead code | nothing |
| glossary | nothing |
| runtime write, the static scan | the probe around the tests |
| structure, the near-limit band | the hard limits and folder rules |
| instruction, the size caps (`R-14`, `S-03`) | the lint rules |
| personal data, `user-path` | terms, email and every other rule |

A per-change run prints `WEEKLY` for what it did not judge, which is not a pass of it. `--init` and `--update-baseline` measure everything. `FLEET_RATCHET_TIER=weekly` makes any ratchet judge everything.

Two checks are narrower on a change without being weekly. The request budget ratchet judges the files the change touches against `origin/main` (everything when git cannot say), and the sweep judges the whole tree. The static ratchet sorts a new unsorted import block in place with `ruff --fix` before it judges, prints `IMPORT ORDER FIXED` for the files to commit, and edits nothing when `CI=true`.

The docs, comment and start-here checks run as one stage (`run_ratchets.py --docs`), each with its own baseline and state line.

Every `run_ratchets.py` summary ends with what is not enforced: ratchets off, rules off, weekly checks. A gate that calls the ratchets one by one prints the same list with `python -m fleet_ratchets.run_ratchets --off`.

**The weekly sweep** is `update_bot/weekly_sweep.py`, run by a scheduled job over `--repo` folders or `--fleet-root`. It judges each repo's weekly checks in a detached worktree of its base branch, and reads the weekly burst's ledger for test value (`new-test-value` and `hermetic`; `spawn-budget` and `flake-ledger` run by hand). A repo with a red or unconfirmed check gets one open issue, `Weekly ratchet sweep is red`, assigned to the person running the job; later sweeps comment on it. A weekly check in a repo the job does not sweep is not checked anywhere.

**The daily security scan** is the same script with `--daily`: the security ratchet [reads only the change](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/safety/security-ratchet.md#what-a-run-reads) on a change, so a daily job reads everything and files a red repo.

## How to read an entry

- **Default** says whether the rule counts as soon as its ratchet is enabled (**on**), or only after the repository lists it or sets an option (**opt-in**). Every ratchet itself is opt-in.
- **Except** says how one hit is excused: a reasoned marker on the line, or a setting in the ratchet's table. See [Exceptions and burn-down](#exceptions-and-burn-down) for when to use which.
- Each bad and fixed pair is minimal: the smallest code that trips the rule and the smallest change that clears it.
- Paths in the snippets are placeholders for your own tree.

## Code shape: structure

[structure-ratchet.md](../code/structure-ratchet.md) and [repo-layout.md](../../repo-standards/repo-layout.md). The structure ratchet stops a file, a function or a folder from only ever growing, and holds the repository's top-level layout to its declared shape. Failures name the section of the layout reference that says where the code goes instead.

The limits are settings, shown with their defaults:

```toml
[structure_ratchet]
enabled            = true
max_file_lines     = 1000
max_function_lines = 100
near_limit_ratio   = 0.9
layers             = [["src", "app"]]   # the first folder may never import the second
exclude            = ["src/generated/**"]
asset_folders      = []                 # folders of images or data, exempt from the folder rules
switch_on          = []                 # the folder rules that fail; the others warn
```

None of these rules has a per-hit marker. Except by `exclude`, or by leaving the offender in the baseline.

#### `size`

A file past `max_file_lines` (counted for `.py`, `.js`, `.mjs`, `.ts`, `.css`, `.html`, `.ps1` and `.sql`). A big file is what every agent then imitates. **Default:** on. A file already over the limit is baselined at its size and may only shrink.

```
# bad:  src/orders.py is 1,240 lines and gains a new function
# fixed: the new code goes in src/order_totals.py beside it; the big file does not grow
```

#### `fn`

A Python function (from `ast`) or a JavaScript function (from a brace matcher) past `max_function_lines`. **Default:** on.

```python
# bad: one 130-line function
def build_report(rows): ...

# fixed: named helpers of about 75 lines each
def build_report(rows):
    return render(summarise(group(rows)))
```

#### `unmeasured`

A JavaScript function whose end the brace matcher cannot find. It is reported as unmeasured, never passed. **Default:** on. Fix by simplifying the construct that hid the closing brace (an unusual regex or template literal), so the function can be measured.

#### `loose`

A folder with subfolders holding more than 7 files that are not its marker or entry files (`__init__.py`, `README.md`, `index.js` and the like), vendored files included. Asset folders are exempt. **Default:** warn; fails once listed in `switch_on`, like the six rules after it.

```
# bad:  src/ holds billing/ and 8 loose modules
# fixed: the loose modules are sorted by meaning into subpackages, all in one change
```

#### `entries`

Any folder showing more than 20 entries, files and subfolders together, counted as a person sees them, so vendored files count. Asset folders are exempt. **Default:** warn.

```
# bad:  docs/ shows 21 files
# fixed: docs/ is split by subject into folders of about 12 entries
```

#### `name-claim`

A loose file named after a sibling subfolder. **Default:** warn.

```
# bad:  src/board_lane.py beside src/board/
# fixed: src/board/lane.py
```

#### `thin`

A subfolder holding fewer than 3 files, everything below it included. **Default:** warn.

```
# bad:  src/dates/ holds __init__.py and parse.py
# fixed: parse.py moves into the sibling package it serves
```

#### `init-only`

A package whose functions and classes are all in `__init__.py`, with no other module. **Default:** warn.

```
# bad:  src/billing/__init__.py defines total()
# fixed: src/billing/totals.py defines it, and __init__.py re-exports it
```

#### `test-level`

A folder directly under `tests/` that is not one of the test levels in [repo-layout.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/repo-layout.md#test-layout). Asset folders are exempt. **Default:** warn.

```
# bad:  tests/acceptance/test_checkout.py
# fixed: tests/e2e/checkout/test_checkout.py
```

#### `test-domain`

A test file in `tests/` or directly in a level, outside any domain folder. **Default:** warn.

```
# bad:  tests/unit/test_totals.py
# fixed: tests/unit/billing/test_totals.py
```

#### `security-tests`

A `tests/security/` folder, or a repo with tests that lacks `tests/unit/security/` or `tests/api/security/`. **Default:** warn.

```
# bad:  tests/security/test_login_refused.py
# fixed: tests/api/security/test_login_refused.py
```

#### `layer`

A module in the lower layer importing the upper one. The default pair is `src` and `app`: logic never imports the UI. **Default:** on; change the pairs with `layers`.

```python
# bad: src/totals.py
from app.views import format_row

# fixed: the shared helper lives in src/, and app/ imports it
from src.formatting import format_row
```

#### `near-limit-files`

A file inside the band just under `max_file_lines` (from `near_limit_ratio`, 0.9 by default, so 900 to 1,000 lines). The count of such files is a second, shrink-only baseline number, so a split that stops just under the limit fails like a new offender. Every check also lists the band's members as warnings that never fail. **Default:** on.

```
# bad:  a 1,300-line file split into 950 and 350 lines; the 950-line half is in the band
# fixed: split to about 750 lines, the target the failure message names
```

#### `near-limit-functions`

The same band for functions: a function at or above `near_limit_ratio` of `max_function_lines`. **Default:** on.

```python
# bad: a 130-line function split into 95 lines and 35 lines
# fixed: split into helpers of about 75 lines
```


#### `root-layout`

A required root folder with no tracked file, or a tracked root folder that neither the shape nor `extra_roots` lists. **Default:** on once `shape` is declared. **Never baselined:** an undeclared root must be declared or removed.

```
# bad:  a tracked top-level folder named misc/ in a streamlit-shaped repo
# fixed: move its files to a folder the shape lists, or declare it: extra_roots = ["misc"]
```

#### `root`

A declared `extra_roots` folder that the shape's preset does not already list. It is a deviation, so it is baselined and the list only shrinks. **Default:** on once `shape` is declared.

#### `rootfile`

The root allowlist. A tracked file at the repository root that neither the common set (`README.md`, `CLAUDE.md`, `.fleet.toml`, `pyproject.toml` and similar) nor the shape lists. Baselined by name, so a new one fails and the existing ones only shrink. **Default:** on once `shape` is declared. A file the repo must keep at the root (a framework reads it there, a scheduled job calls it by path) is declared in `extra_root_files` in `.fleet.toml` with its reason in a comment beside it; the declaration is a to-do, not a permission, so the file stays recorded until it moves. The ratchet baselines are not root files: they live in `.ratchets/`.

```
# bad:  notes.txt at the root
# fixed: move it under docs/, or declare it: extra_root_files = ["notes.txt"]
```

#### `type`

A file whose extension its folder's type does not take (a `.py` file in a folder typed `css`, an `.html` file in `src/`), counted per folder. **Default:** on once `shape` is declared.

```
# bad:  src/page.html            (src takes code)
# fixed: app/webapp/static/page.html, or a folder the shape types as web
```

#### `place`

Where a shape declares homes for a root's second level, a file under that root that sits outside every home, counted per folder. **Default:** on once `shape` is declared, for the shapes that declare homes.

```
# bad:  app/utils/format.py     (utils/ is not one of the shape's homes)
# fixed: app/views/format.py
```

#### `redundant`

An `extra_roots` or `extra_root_files` entry the shape's preset already allows. **Default:** on once `shape` is declared. Delete the entry.

```
# bad:  extra_roots = ["scripts"]    (a streamlit-shaped repo already allows scripts)
# fixed: extra_roots = []
```

## Comments and docs

Three ratchets keep prose current: the comment ratchet for comments, the docs ratchet for the README and `docs/`, and the doc references ratchet for pointers that no longer resolve. The convention is in [readme-and-docs.md](../../repo-standards/readme-and-docs.md): a comment or a doc states what is true now and why; how it got here lives in the issue, the pull request and `git log`.

### Comment ratchet

[comment-ratchet.md](../code/comment-ratchet.md). Reads comments with a real scanner for each language (`.py` via `tokenize`, `.js`/`.mjs`/`.cjs`, `.css`, `.ps1`/`.psm1`, `.yml`/`.yaml`), never by grepping source lines, so a string is not a comment. Product code only: tests, minified files, generated files (first lines say `DO NOT EDIT` or `@generated`) and every `[vendored]` destination are skipped. Counts are per file; the two opt-in rules count under their own baseline keys (`<path>::docstring`, `<path>::history`), so a removal under one never pays for an addition under the other. Except by `exclude`; there is no per-hit marker.

```toml
[comment_ratchet]
enabled         = true
include         = ["app/", "src/"]
exclude         = ["**/generated/**"]
docstrings      = false
history_phrases = false
extra_history_patterns = []   # only with history_phrases = true
```

#### `comment-issue-reference`

An issue reference (a `#` followed by one to five digits, optionally after a repository name) inside a comment. A comment that carries the story of how the code got here teaches the next change to add another. **Default:** on.

```python
# bad
# keep cents as ints, fixed for #412
# fixed
# integer cents: floats drift on repeated addition
```

#### `docstring-issue-reference`

The same reference inside a module, class or function docstring of a `.py` file, the one place the comment scan cannot see. **Default:** opt-in, `docstrings = true`.

```python
# bad
def total(items):
    """Sum the items. See #77 for the rounding story."""
# fixed
def total(items):
    """Sum the items; money stays in integer cents."""
```

#### `history-phrase`

A phrase from a short curated list, matched case-insensitively on whole words, in comments of every language and in Python docstrings: `used to be`, `formerly`, `extracted verbatim`, `pure code move`, `previously recorded`, `had drifted`. **Default:** opt-in, `history_phrases = true`.

```python
# bad
# this used to be a float loop
# fixed
# a generator keeps memory flat for large inputs
```

#### `history-pattern`

Narration that needs a number or a symbol, so it cannot be a literal phrase, from a short curated list (`HISTORY_PATTERNS`): a pointer into a planning epic (`epic §`), a step decision (`step-6 decision`), a value decided in a step or phase (`chosen in step 3`), `each used to`, and a decision word (`decision`, `decided`, `chose`, `chosen`, `agreed`, `settled`) within 40 characters of an ISO date on the same line. Case-insensitive, in the same places as `history-phrase` and counted under the same `<path>::history` key. Broader shapes (a bare `step N`, `phase N`, `§N`, a bare date) are left out: across the fleet they are mostly procedure, domain words or spec sections. **Default:** opt-in, `history_phrases = true`.

```python
# bad
# split per tenant, see epic §4.2
# fixed
# split per tenant: one tenant's backlog never delays another's
```

```python
# bad
# the step-6 decision keeps one queue
# fixed
# one queue keeps the jobs in arrival order
```

```python
# bad
# limit chosen in step 3
# fixed
# 50 keeps one page under the API's 1 MB response cap
```

```python
# bad
# the services each used to carry their own copy
# fixed
# one shared copy, so the services cannot drift apart
```

```css
/* bad */
/* one elevation (owner's decision 2026-10-13) */
/* fixed */
/* one elevation: menus sit on the same surface as the sheet */
```

#### `extra-history-pattern`

The repository's own case-insensitive regexes, listed in `extra_history_patterns`, for narration that is history there and noise elsewhere (a bare `step N`, a private decision id such as `D7`). Matched in the same places as `history-phrase` and counted under the same `<path>::history` key; a hit that overlaps a shared phrase counts once. Valid only with `history_phrases = true`. A regex that does not compile is NOT CONFIRMED (exit 3), never skipped; one that matches empty text is a configuration error. **Default:** off (empty list).

```toml
[comment_ratchet]
enabled                = true
history_phrases        = true
extra_history_patterns = ['\bstep \d+\b', '\bD\d+\b']
```

```python
# bad
# per D7 we keep two queues
# fixed
# two queues: a slow export never blocks the interactive path
```

### Docs ratchet

[docs-ratchet.md](../writing/docs-ratchet.md). Reads the root `README.md` and `docs/**/*.md`. For history markers, fenced code blocks, HTML comments, bare URLs, link targets and `href`/`src` values are not read; an issue reference inside inline code still counts, because a backtick is not a way around the rule. Except by `exclude` (generated reports) or `allow_refs` (exact reference text, for an intentional link); there is no per-hit marker for history. Fenced shell blocks are read only by `bare-command`, which has a per-block exemption.

```toml
[docs_ratchet]
enabled          = true
include          = ["README.md", "docs/"]
exclude          = ["docs/reports/**"]
readme_max_bytes = 40960
allow_refs       = ["owner/repo#178"]
```

#### `readme-size`

The root `README.md` past `readme_max_bytes` (40,960, with CRLF counted as LF so a Windows checkout and CI agree). The README is the first file every agent reads, so its size is a cost per session. **Default:** on. An over-budget README is baselined at today's size and may only shrink; a new over-budget README fails by name.

```
# bad:  README.md is 52 KB, with the install guide, the API tables and the FAQ inline
# fixed: README.md is an index under 40 KB; reference moves to docs/<topic>.md
```

#### `doc-issue-reference`

An issue reference (a `#` and digits, alone or after a repository name or an owner and repository) in the README or a doc. Git, the pull requests and the issues already hold that history. **Default:** on.

```
# bad
Added in #123 after the outage.
# fixed
Retries use exponential backoff because the upstream rate-limits bursts.
```

#### `dated-heading`

A heading that holds an ISO date. Prose dates are legal (rotation and expiry dates belong in the README); a dated heading is a walk log. **Default:** on.

```
# bad
## 2026-06-24 notes
# fixed
## Rate limits
```

#### `heading-changelog`

A heading that opens with `Changelog`, `Release notes`, `Release history` or `What's new`. **Default:** on.

```
# bad
## Changelog
# fixed
(no section: the pull requests and `git log` are the changelog)
```

#### `bare-command`

A command in a fenced shell block (untagged, `bash`, `sh`, `powershell`, `ps1`, `bat`, `cmd`, `console`, ...) that calls bare `python`, `pip` or a venv-installed tool (`pytest`, `ruff`, `mypy`, `streamlit`, ...), which resolves to the system interpreter. The venv interpreter by path and venv creation (`python -m venv .venv`, `py -m venv .venv`) are legal. **Default:** on where the root `.gitignore` lists `.venv`, off elsewhere. Except a block with `<!-- bare-command-exempt: <reason> -->` on the line above it.

<!-- bare-command-exempt: the bad example of this rule -->
````
# bad
```bash
python -m venv .venv
pip install -r requirements.txt
streamlit run app/app.py
```
# fixed
```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -m streamlit run app/app.py
```
````

### Doc references ratchet

[doc-refs-ratchet.md](../writing/doc-refs-ratchet.md). Reads `README.md`, `CLAUDE.md` and `docs/**/*.md` (override with `include`), outside fenced blocks (except layout trees, with `trees = true`) and HTML comments, and resolves each reference against the tracked tree. A path resolves when it is a tracked file, a folder holding one, or git-ignored. Not checked: placeholders (`<name>`, `*`, `{a,b}`, `$VAR`), absolute and home paths, URLs, links that leave the repo, bare file names, and paths whose first segment is not a tracked root folder. Except by `allow_refs`, globs over the reported text, for an intentional pointer (a file an adopter creates, another service's port).

```toml
[doc_refs_ratchet]
enabled    = true
include    = ["README.md", "CLAUDE.md", "docs/"]
exclude    = ["docs/reports/**"]
allow_refs = ["docs/layout.md", ":8000"]
retired    = [{ term = "--old-flag", why = "flag removed; use --new-flag" }]
trees      = true   # also check fenced layout trees; default false
trees_missing = true   # also report what a tree marked complete omits; default false
```

#### `path`

A path in inline code whose first segment is a tracked top-level folder, read word by word (so a command span is checked per token), that does not exist. A span right after a possessive or a repo slug belongs to another owner and is skipped. **Default:** on.

```
# bad:   Run `scripts/deploy.py` to publish.        (the script moved)
# fixed: Run `scripts/publish.py` to publish.
```

#### `module`

A `python -m <module>` in inline code whose first segment is a tracked folder or root `.py` file, and whose module does not exist. Stdlib and installed tools are someone else's. **Default:** on.

```
# bad:   `python -m app.tools.sync`     (renamed)
# fixed: `python -m app.sync`
```

#### `link`

A relative Markdown link, image, reference definition or `href`/`src` target that does not resolve from the doc's own folder (`#fragment` and `?query` dropped). **Default:** on.

```
# bad:   See [the guide](docs/setup.md).     (the file was renamed)
# fixed: See [the guide](docs/getting-started.md).
```

#### `port`

A loopback port (`localhost:N`, `127.0.0.1:N`, `0.0.0.0:N`, inline `:N`) that is not the one the app declares. **Default:** on only once `.fleet.toml` declares the app's own `port`; otherwise it is not checked.

```
# bad:   Open http://localhost:9999/        (port = 8000 in .fleet.toml)
# fixed: Open http://localhost:8000/
```

#### `retired`

Any occurrence, on word boundaries, in prose, code spans and fences alike, of a term the repository lists as retired: a removed flag, skill, environment variable or config key. The hit prints its `why`. With `retired` set, every `CLAUDE.md`, `AGENTS.md` and `SKILL.md`, and the Markdown a `SKILL.md` links to, is read for retired terms wherever it sits. **Default:** opt-in; off while the list is empty.

```
# bad:   Pass `--old-flag` to enable it.
# fixed: Pass `--new-flag` to enable it.
```

#### `tree`

An entry of a fenced layout tree (`├──` / `└──` lines in a `text` or unlabelled fence) that does not exist under the tree's root. A missing folder is one finding, not one per child; a tree with no top-level entry on disk is another repo's or an excerpt and is skipped and counted. **Default:** off, set `trees = true` to enable.

```
# bad:   ├── tests/
#        │   └── data/          (the folder is now tests/fixtures/)
# fixed: │   └── fixtures/
```

#### `tree-missing`

A tracked file or folder that a tree marked as a complete listing (` ```tree complete `) does not name: a direct child of the tree's root, or of a folder the tree lists something inside. An unmarked tree is never reported. Except by `allow_refs` over the omitted path ([Complete listings](../writing/doc-refs-ratchet.md#complete-listings)). **Default:** off, set `trees = true` and `trees_missing = true` to enable.

```
# bad:   ├── scripts/
#        │   └── build.py       (scripts/publish.py exists too)
# fixed: │   ├── build.py
#        │   └── publish.py
```

## Dead and duplicate code

### Dead code ratchet

[dead-code-ratchet.md](../code/dead-code-ratchet.md). Unused imports and locals are the static ratchet's job; this one finds dead *definitions*.

#### `dead-definition`

A Python `def`, `async def` or `class`, at any depth, whose name is read nowhere in the tracked Python tree (a bare name, an attribute, a `from m import f`). Matching is by name, so a dead `close` hides behind any other `.close`: the check misses, it does not cry wolf. **Default:** on.

Never reported: dunder names, a module's `__all__`, pytest tests, hooks and unittest set-ups, definitions with a built-in entry decorator (route verbs, fixtures, validators, commands, `*.register`), and a public top-level name of a component this repository publishes.

**Confidence** is 100 when the name appears nowhere else, and 60 when it may be reached dynamically (the name sits in a string or a tracked non-Python file, its module calls `getattr` with a computed name or reads `globals()`, or it is a method of a class whose base comes from outside the repo). Only findings at or above `min_confidence` (default 100) count.

```python
# bad: nothing calls orphan(), nothing builds Unbuilt
def used():
    return 1

def orphan():
    return 2

class Unbuilt:
    pass

# fixed: delete both
def used():
    return 1
```

**Except** by `allow` (globs over `<path>:<qualname>`) for a function something outside the tree calls, or `entry_decorators` (globs over a decorator) for a framework hook. There is no per-hit marker.

```toml
[dead_code_ratchet]
enabled          = true
include          = ["src/", "app/"]
min_confidence   = 100
entry_decorators = ["bus.subscribe"]
allow            = ["app/tray/menu.py:on_*"]
```

### Static ratchet

[static-ratchet.md](../code/static-ratchet.md). Four detectors under one baseline. Findings are reduced to line-number-free keys so the baseline survives edits above them. A vendored destination is excluded: a vendor-verbatim copy is checked once, where it lives. Except by `exclude`, or `# noqa: <code>` (ruff's own marker, which the repository's ruff configuration still applies). An off half (`duplicates = false`, `ruff = false`) reports OFF on every run and keeps its baselined entries untouched; both off is a configuration error.

```toml
[static_ratchet]
enabled    = true
min_lines  = 10
min_tokens = 100
exclude    = ["**/_vendored/**"]
ruff_rules = ["B006", "S113", "I001"]   # replaces the default set below; [] means none
duplicates = true                        # false: no jscpd, no Node needed
ruff       = true                        # false: no ruff detectors
```

#### `duplicate-block`

A block of at least `min_lines` lines and `min_tokens` tokens repeated across Python and JavaScript files, found by `jscpd` (pinned to an exact version, run through `npx`, so Node is a prerequisite). Editing a cloned block reads as one hit gone and one new. **Default:** on.

```python
# bad: the same 14-line block in src/a.py and src/b.py
# fixed: one helper in src/shared.py, called from both
```

#### Unused names

Found by `ruff --select F401,F841`, Python only. **Default:** on.

| Rule | Catches | Bad | Fixed |
|---|---|---|---|
| `F401` | an import nothing uses | `import json` | delete the line |
| `F841` | a local variable assigned and never read | `unused = 1` | delete the assignment |

#### Likely bugs, security patterns and import order

A curated set of ruff `B` (bugbear) and `S` (bandit) codes, plus `I001`, run in the same ruff call. Each is one a reviewer fixes rather than argues with. **Default:** all on; `ruff_rules` replaces the set. In test files the codes `S102`, `S307`, `S602`, `S604` and `S605` are not reported: running code or a shell command there is the test's own job on fixture input.

| Rule | Catches | Bad | Fixed |
|---|---|---|---|
| `B002` | `++n` is two unary pluses, not an increment | `++n` | `n += 1` |
| `B003` | rebinding `os.environ` does not reach child processes | `os.environ = {}` | `os.environ["A"] = "1"` |
| `B004` | `hasattr(x, "__call__")` misses callables | `hasattr(x, "__call__")` | `callable(x)` |
| `B005` | `.strip(".txt")` strips a character set, not a suffix | `name.strip(".txt")` | `name.removesuffix(".txt")` |
| `B006` | a mutable default argument is shared by every call | `def f(x=[]):` | `def f(x=None):` |
| `B012` | `return` in `finally` swallows the in-flight exception | `finally: return 2` | drop the `return` |
| `B015` | a comparison whose result is discarded is a missing `assert` | `x == 1` | `assert x == 1` |
| `B016` | raising a literal is a `TypeError` | `raise "boom"` | `raise ValueError("boom")` |
| `B017` | `pytest.raises(Exception)` passes on any error | `pytest.raises(Exception)` | `pytest.raises(ValueError)` |
| `B018` | a statement with no effect is a typo or a missing call | `[x, 3]` | `total = [x, 3]` |
| `B020` | a loop variable that rebinds its own iterable | `for items in items:` | `for item in items:` |
| `B021` | an f-string docstring is not a docstring | `f"doc {x}"` as the first statement | a plain string docstring |
| `B022` | `contextlib.suppress()` with no exceptions suppresses nothing | `suppress()` | `suppress(KeyError)` |
| `B025` | the second handler for the same exception is dead code | two `except ValueError:` | distinct exception types |
| `B026` | `*args` after a keyword argument binds positionally first | `f(a=1, *args)` | `f(*args, a=1)` |
| `B029` | `except ():` catches nothing | `except ():` | `except ValueError:` |
| `B030` | `except` on a non-exception class raises `TypeError` when reached | `except 1:` | `except ValueError:` |
| `B031` | a `groupby` group reused after the generator moved on is empty | `list(g)` twice | `rows = list(g)` once |
| `B032` | `d["k"]: 1` is an annotation, not an assignment | `d["k"]: 1` | `d["k"] = 1` |
| `B033` | a set literal that repeats an item | `{"a", "a"}` | `{"a"}` |
| `B034` | `re.sub` count or flags passed positionally are easy to swap | `re.sub("a", "b", s, 2)` | `re.sub("a", "b", s, count=2)` |
| `B035` | a dict comprehension with a constant key keeps only the last item | `{"k": v for v in vs}` | `{v: 1 for v in vs}` |
| `B039` | a mutable `ContextVar` default is shared by every context | `ContextVar("v", default=[])` | `ContextVar("v", default=())` |
| `S102` | `exec` runs whatever string reaches it | `exec(code)` | call the function directly |
| `S103` | a world-writable `chmod` | `os.chmod(p, 0o777)` | `os.chmod(p, 0o700)` |
| `S113` | an HTTP call without a timeout hangs on a silent peer | `requests.get(url)` | `requests.get(url, timeout=10)` |
| `S201` | Flask `debug=True` serves the remote-code console | `app.run(debug=True)` | `app.run()` |
| `S307` | `eval` of data is code execution | `eval(s)` | `ast.literal_eval(s)` |
| `S506` | `yaml.load` without a safe loader builds arbitrary objects | `yaml.load(s)` | `yaml.safe_load(s)` |
| `S602` | `shell=True` runs shell metacharacters inside an argument | `subprocess.run("ls -l", shell=True)` | `subprocess.run(["ls", "-l"])` |
| `S604` | the same, through a non-subprocess call taking `shell=True` | `go("ls", shell=True)` | `go("ls")` |
| `S605` | `os.system` and `os.popen` always go through a shell | `os.system("ls")` | `subprocess.run(["ls"])` |
| `S701` | Jinja2 with autoescape off renders HTML injection | `Environment(autoescape=False)` | `Environment(autoescape=select_autoescape())` |
| `I001` | an unsorted import block (stdlib, third-party, local) | `import sys` then `import os` | `ruff check --select I001 --fix` |

## Runtime safety

### Conventions ratchet

[conventions-ratchet.md](../code/conventions-ratchet.md). Fleet conventions that one syntax-tree or markup rule can check, each opted into per repository. **One rule is on by default**, `static-mount`; every other rule is opt-in: `rules` is required and names the ones the repository enforces, and an unknown name is a configuration error, so a typo never runs with less than asked for. Test modules (and any file under `tests/` or `test/`) are held to `no-window` and `browser-per-iteration`, plus the three rules that read only them, `sleep-poll`, `host-identity` and `state-monkeypatch`. Counts are per file and rule.

```toml
[conventions_ratchet]
enabled        = true
rules          = ["no-window", "no-drive-path", "subprocess-timeout"]
exclude        = ["src/generated/**"]
print_paths    = ["app/", "src/"]            # logging-not-print scope; the default
secret_helpers = ["src/secret_compare.py"]   # required by secret-compare
git_wrappers   = ["src/git_run.py"]          # required by git-wrapper
```

**Except** one call with `# <rule>-exempt: <reason>` on the call's own lines or in the comment block right above it. In a web file the comment is `<!-- ... -->`, `// ...` or `/* ... */`. A marker with no reason, or one that names a different rule, exempts nothing.

#### `no-window`

A `subprocess.run/Popen/call/check_call/check_output` or `asyncio.create_subprocess_*` call with no `creationflags=` keyword. On Windows, a console child of a windowless process flashes a console window. A call that passes `**kwargs` is not seen. This is the one rule test modules are held to.

```python
# bad
subprocess.Popen(["tool", "--version"])

# fixed
NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
subprocess.Popen(["tool", "--version"], creationflags=NO_WINDOW)
```

#### `logging-not-print`

A builtin `print(...)` in app code (`print_paths`), outside a command-line module (one with an `if __name__ == "__main__":` block, an `argparse`, `click`, `typer`, `fire` or `optparse` import, a `cli.py` or `__main__.py` name, or a `cli/` folder), not writing to a file, and not a `print` the module binds itself. A long-lived process has no console to read.

```python
# bad
print("starting")

# fixed
log = logging.getLogger(__name__)
log.info("starting")
```

#### `no-drive-path`

A string literal that starts with a Windows drive letter. The system folders `Windows`, `Program Files`, `Program Files (x86)` and `ProgramData` are never reported (the instructions mandate absolute system binaries), and neither is a bare drive root.

```python
# bad
DATA = "E:\\data\\in"

# fixed
DATA = Path(os.environ["APP_DATA_DIR"])
```

#### `secret-compare`

An `hmac.compare_digest` or `secrets.compare_digest` call outside the repository's declared helper, so every secret comparison goes through one audited place. Needs `secret_helpers`.

```python
# bad
return hmac.compare_digest(supplied, expected)

# fixed
from src.secret_compare import same
return same(supplied, expected)
```

#### `git-wrapper`

A spawn whose program is literally `git` outside the repository's declared wrapper, which owns the environment, timeout and window flags for every git call. Needs `git_wrappers`.

```python
# bad
subprocess.run(["git", "status"], creationflags=NO_WINDOW, timeout=30)

# fixed
from src.git_run import run_git
run_git("status")
```

#### `password-input-vendored`

A password input (`type="password"`, `type: 'password'`, `.type = 'password'`, `setAttribute('type', 'password')`) in a web file outside a `_vendored/access/sign-in/` or `_vendored/access/security-settings/` folder: every app asks for and sets its password through those vendored components. It reads web files (`.html`, `.htm`, `.js`, `.mjs`, `.cjs`, `.ts`, `.jsx`, `.tsx`, `.vue`, `.svelte` and the Jinja suffixes), and it reads no `.py`.

```html
<!-- bad -->
<input type="password" name="pw">

<!-- fixed: the app mounts the vendored sign-in sheet and ships no password input of its own -->
<div data-sign-in></div>
```

#### `nav-standalone-head`

A page that links the vendored nav's `nav-tabs.css` without the nav's page head: a viewport meta carrying `viewport-fit=auto` and the `black-translucent` status-bar meta. Under `viewport-fit=cover` the installed iPhone app's pill lands on the screen's bottom edge. Reads the same web files as `password-input-vendored`.

```html
<!-- bad -->
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-status-bar-style" content="default">

<!-- fixed -->
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=auto">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
```

#### `chip-class`

In a repository that carries the vendored `chip`, a stylesheet selector that starts at the bare `.chip` class: that class is the toggle chip's, so a status badge or link pill drawn under it picks up the toggle's size and press behaviour, and overrides its fill. Reads `.css` files outside `_vendored/`; a `.chip` placed under an ancestor (`.usual-chips > .chip`) adjusts the toggle and is not a hit. Markup and scripts are not read.

```css
/* bad */
.chip[data-tone="danger"] { color: var(--danger-text); }

/* fixed */
.status-chip[data-tone="danger"] { color: var(--danger-text); }
```

#### `login-lockout`

A FastAPI password route, `@<x>.post("<path>")` whose last path segment is `login`, in a module that does not import the vendored `login_lockout`, or whose handler never calls `retry_after(...)`. Every password route answers `429` with `Retry-After` after repeated wrong passwords. A route registered another way (`add_api_route`) or with a computed path is not seen.

```python
# bad
@app.post("/api/login")
def login(body: dict):
    return {"ok": True}

# fixed
from src.login_lockout import LoginLockout, retry_after_header

lockout = LoginLockout()

@app.post("/api/login")
def login(body: dict, request: Request):
    wait = lockout.retry_after(request.client.host)
    if wait > 0:
        raise HTTPException(429, "too many attempts", headers=retry_after_header(wait))
    ...
```

#### `no-pwsh-stub`

The `pwsh` stub run as a command (`pwsh` or `pwsh.exe` followed by a switch, or the first quoted item of an argv list) in a `.md`, `.ps1`, `.bat`, `.cmd`, `.toml`, `.json`, `.yml`, `.yaml` or `.py` file. On the machine this rule protects, `pwsh` is a 0-byte alias, so a gate or restart command written with it never runs. An absolute path to a real install, `shell: pwsh` and prose that names the stub with no switch are not hits. It reads lines of text, so a line that only names the stub to forbid it carries its marker on the same line or the line right above.

```
# bad
Run `pwsh -File gate.ps1` before shipping.

# fixed
Run the gate with the absolute Windows PowerShell path:
C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe -File gate.ps1
```

#### `subprocess-timeout`

A `subprocess.run/call/check_call/check_output` call with no `timeout=` keyword (and no `**kwargs`, which may carry it). An unattended run that hangs on its child never reports it. `Popen` and `asyncio.create_subprocess_*` are not hits: their lifetime is managed by the caller.

```python
# bad
subprocess.run(["tool"], creationflags=NO_WINDOW)

# fixed
subprocess.run(["tool"], creationflags=NO_WINDOW, timeout=30)
```

#### `browser-per-iteration`

A Playwright `<x>.new_context(...)`, `browser.new_page(...)` or `<chromium|firefox|webkit|browser_type>.launch(...)` / `.launch_persistent_context(...)` inside a `for`, `while` or comprehension body, test modules included. Every fresh context re-fetches its assets, and each closed connection holds the target port in TIME_WAIT for minutes; a walk that opens one per screenshot can drain the host's whole ephemeral port pool. A context opened by a helper the loop calls is not seen.

```python
# bad
for url in urls:
    context = browser.new_context()
    context.new_page().goto(url)

# fixed
with paced_walk(browser, port) as walk:
    for url in urls:
        walk.visit(url)
```

#### `sleep-poll`

A `time.sleep`, `asyncio.sleep` or `anyio.sleep` in a test module's wait loop: a `while` with a non-constant test, or a loop with a `break` or `return`. A test that looks again after a sleep loses the race on the slowest runner; join the work's own handle instead ([join-not-poll](../../processes/join-not-poll.md)). A pacing loop (a fake producer, a ticker) is not a hit. A wait for another process takes `# sleep-poll-exempt: <reason>`.

```python
# bad
while job.running:
    time.sleep(0.05)

# fixed
join(job.thread)
```

#### `path-sep`

Text a regex parsed in the same function (`.group()`, `.groups()`, `.groupdict()`, `.findall()`, `.expand()`), carried through `str` methods, slices, f-strings and assignment, reaching `<path> / <text>`, `Path(...)`, `PurePath(...)`, `PurePosixPath(...)`, `.joinpath(...)` or `os.path.join(...)` without `.replace` of the backslash with `/`, `.split` on the backslash or `PureWindowsPath(...)`. A `.bat` or Windows config spells its paths with backslashes, which POSIX reads as part of one file name, so the join works on the Windows gate and fails on the Mac nightly. Whole-file reads, `posixpath.join`, parameters and test modules are not read. Marker: `# path-sep-exempt: <reason>`, for text the repo itself writes with `/`.

```python
# bad
for match in BAT_PY_RE.findall(text):
    candidate = root / match

# fixed
for match in BAT_PY_RE.findall(text):
    candidate = root / match.replace("\\", "/")
```

#### `no-constant-getter`

A `get_*` function or method (a leading `_` allowed) that takes at least one parameter besides `self` or `cls`, reads none of them, and returns only literals on every `return` with a value. Its signature promises a lookup its body cannot do, so the constant's reason is never written. A parameterless getter, one that reads an argument, and test modules are not hits. Marker: `# no-constant-getter-exempt: <reason>`, for a signature a framework fixes.

```python
# bad
def get_cluster_size(path):
    return 4096

# fixed
# NTFS default cluster size; the fallback rounds up to it
ASSUMED_CLUSTER_BYTES = 4096
```

#### `host-identity`

A test reading the real account name or home folder: `getpass.getuser()`, `os.getlogin()`, `pwd.getpw*`, `Path.home()`, `os.path.expanduser("~...")` or `Path("~...").expanduser()`, or `USERNAME`/`USER`/`LOGNAME`/`LNAME`/`HOME`/`USERPROFILE`/`HOMEDRIVE`/`HOMEPATH` read through `os.environ[...]`, `os.environ.get` or `os.getenv`. Test modules only: on the developer's machine the real value is the expected one, so the test fails first on another host. Writes (`monkeypatch.setenv`) and `sys.executable` are not hits. Marker: `# host-identity-exempt: <reason>`, for a privacy check or a live-install guard.

```python
# bad
def test_config_path():
    assert config_path() == Path.home() / ".config" / "app.toml"

# fixed: the synthetic_host fixture (tests/host/_synthetic_host.py)
def test_config_path(synthetic_host):
    assert config_path() == synthetic_host.home / ".config" / "app.toml"
```

#### `state-monkeypatch`

A test's `<patcher>.setattr(<x>.state, "name", value)` (or `setattr("pkg.app.state.name", value)`). pytest 9.2 undoes a `setattr` from the target's `__dict__`; Starlette's `State` keeps its values in a private dict, so the undo deletes the attribute and every later test in the process fails with `AttributeError`. Patching an object held in state (`app.state.config, "key"`) is not a hit. Test modules only. Marker: `# state-monkeypatch-exempt: <reason>`.

```python
# bad
monkeypatch.setattr(app.state, "flag", True)

# fixed: assign in a fixture and restore after the yield
@pytest.fixture
def flag_on(app):
    old = app.state.flag
    app.state.flag = True
    yield
    app.state.flag = old
```

#### `hub-client-id`

A local LLM hub call or hub client with no `X-Client-Id` header: an Anthropic or OpenAI SDK client given a `base_url=` and no `default_headers=`, an `httpx` client whose `base_url` is a hub, or a request or `urllib` call whose url carries a hub API path (`/v1/messages`, `/v1/models`, ...) or a `hub`-named value. A headers value the scanner cannot see counts as carrying it; a bare path, a route decorator and test modules are not read. Read by the sibling `conventions_hub.py`, loaded only while the rule is on. Marker: `# hub-client-id-exempt: <reason>`, for a hub's own liveness probe or a benchmark.

```python
# bad
client = Anthropic(api_key="local-dummy", base_url=hub_url)

# fixed: the caller names itself on every request
client = Anthropic(api_key="local-dummy", base_url=hub_url,
                   default_headers={"X-Client-Id": "example-app/ocr"})
```

#### `loopback-env`

An HTTP call to a literal loopback url (`127.x.x.x`, `localhost`, `[::1]`) that still reads the environment's proxy and CA settings: a `requests` module call, an `httpx` call or client without `trust_env=False`, a `urllib` `urlopen`, a `pooled_request` on the default session, or a verb on a session built without `trust_env = False`. A url the scanner cannot see, a `**` spread and test modules are not read. Read by the sibling `conventions_hub.py`, loaded only while the rule is on. Marker: `# loopback-env-exempt: <reason>`, for a test of proxy handling.

```python
# bad
requests.get("http://127.0.0.1:8000/healthz", timeout=3)

# fixed: the shared helper ignores HTTPS_PROXY and REQUESTS_CA_BUNDLE
from src.safe_files.loopback_http import loopback_request
loopback_request("GET", "http://127.0.0.1:8000/healthz", timeout=3)
```

#### `static-mount`

A `fastapi.staticfiles.StaticFiles` or `starlette.staticfiles.StaticFiles` call, or a class with one as a base, in any file but `static_mount.py`. On for every repository that enables the stage, with no `rules` entry and no `must_use` table, so a new web app is covered from adoption; an existing mount is recorded in the baseline and moved to the vendored `StampedStaticFiles` later. `exclude_by_rule` keeps one path out. Marker: `# static-mount-exempt: <reason>`.

```python
# bad
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# fixed
app.mount("/static", StampedStaticFiles(directory=STATIC_DIR, build=fleet_hash(STATIC_DIR)), name="static")
```

#### `must-use`

A call to a dotted name outside the file or files the repository declares as the one home for that job. Listing a `[[conventions_ratchet.must_use]]` entry is what turns the rule on; each entry takes `call` (a dotted name or a list), `helper`, `why` and an optional `paths` scope. The name is resolved through the module's imports (`import x as y`, `from x import f`). A method on an instance is not seen. `secret-compare` and `git-wrapper` are this same check with the call set built in. Marker: `# must-use-exempt: <reason>`.

```toml
[[conventions_ratchet.must_use]]
call   = "sqlite3.connect"
helper = ["src/db.py"]
why    = "one get_db dependency owns the connection"
paths  = ["src/", "app/"]
```

```python
# bad: src/orders.py
conn = sqlite3.connect("orders.db")

# fixed: src/orders.py
conn = get_db()          # defined in src/db.py, the only module that connects
```

#### `state-literal`

A lifecycle string (`running`, `failed`, `pending`, `ready`, …) compared or stored as a state: the name on the other side ends in `status`, `state`, `phase`, `stage` or `lifecycle`. Each one is a suspect implicit state machine ([implicit-state-machines.md](../../processes/implicit-state-machines.md)); an agent confirms it before anything is declared. Code in a module the top-level `[[state_machines]]` table declares is never reported. Python and JavaScript/TypeScript (`.js` `.mjs` `.cjs` `.ts` `.jsx` `.tsx`) are both read; in JS a `case` in a `switch` over a state and `[...].includes(x.status)` count too.

```python
# bad: src/jobs/queue.py
if latest.get("status") in ("running", "pending"):
    ...

# fixed: src/jobs/queue.py
if derive_job_state(latest).is_active:   # the one declared JobState, in src/jobs/state.py
    ...
```

```js
// bad: app/webapp/static/jobs.js
const isLive = job.status === 'running' || job.status === 'pending';

// fixed: app/webapp/static/jobs.js
const isLive = deriveJobState(job).live;   // the one declared JobState, in job-state.js
```

#### `state-set-repeat`

One set of two or more lifecycle strings (a tuple, list or set literal, `frozenset({...})`, `Literal[...]`, or an `Enum`'s values; in JS/TS an array, a string-literal union, an `enum`, or an enum-shaped `{ RUNNING: 'running' }` object) spelled out in more than one module. A declared module's spelling counts, so a second module that re-spells the declared states is a hit. A JS spelling also counts the same set spelled in Python (a frontend re-spelling its backend); a Python spelling counts only Python.

```python
# bad: the active set, in two modules
ACTIVE = ("running", "pending")          # src/jobs/queue.py
if status not in {"running", "pending"}:  # app/routers/jobs.py

# fixed: both import it
from src.jobs.state import ACTIVE_STATES
```

```js
// bad: the backend's active set, re-spelled in the frontend
const LIVE = new Set(['pending', 'running']);   // app/webapp/static/jobs.js

// fixed: the server sends the derived state, so the frontend holds no set
if (job.live) { ... }
```

#### `state-write`

A boolean, `None`, comparison or `not ...` written to a lifecycle-named flag (`ready`, `_loading`, `is_started`, `scan_pending`) on the same receiver name from more than one module: no single owner sets it. A bare local name is never a write. In JS/TS the values are `true`, `false`, `null`, `undefined`, `!x` or a comparison (`===`, `!==`, `==`, `!=`, `<=`, `>=`). A JS write counts a Python write of the same key; a Python write never counts a JS one.

```python
# bad: load.ready set in the declared module and again in the process module
load.ready = True        # src/process/backend_process.py

# fixed: the process module reports the fact; the declared module derives the state
serving_state.record_ready(load)
```

```toml
[[state_machines]]
name   = "serving"
module = "src/process/serving_state.py"
type   = "ServingState"
derive = "derive_serving_state"

[[state_machines]]
name   = "upload"
module = "app/webapp/static/upload-state.js"   # a JS/TS owner: its top-level const, class, enum or type
type   = "UploadState"
derive = "deriveUploadState"
```

#### `env-ignored`

The repository's own root `.gitignore` does not ignore `.env`, or a `.env` is committed. Secrets live in that file, and without the line one `git add -A` commits it. A machine-local exclude does not count. It is about the repository rather than a call, so it takes no exempt marker; the hit is keyed to `.gitignore`.

```gitignore
# bad: nothing matches .env

# fixed
.env
.env.*
!.env.example
```

#### `launcher-tmp-ignored`

The repository's own root `.gitignore` does not ignore `.launcher-tmp/`, where App Launcher saves pasted images and uploads. A global ignore on one computer hides them there only, so the check switches it off. It is about the repository rather than a call, so it takes no exempt marker; the hit is keyed to `.gitignore`.

```gitignore
# bad: nothing matches .launcher-tmp/

# fixed
.launcher-tmp/
```

### Runtime write ratchet

[runtime-write-ratchet.md](../safety/runtime-write-ratchet.md). Runtime output (logs, run records, caches, databases) belongs under `data/` or the machine's runtime root, never next to the code that writes it. The ratchet finds every write target in the repository's Python source and resolves its path statically. Write targets are `open()` with a writing mode, `<path>.write_text/write_bytes/touch/mkdir()`, `os.mkdir/makedirs`, `shutil.copy*/move` (the destination), `logging.*FileHandler`, `logging.basicConfig(filename=)` and `sqlite3.connect()`. A relative path is read from the repository root. Test modules are not scanned: they write under pytest's `tmp_path`, and the probe covers a run. **Except** one call with `# runtime-write-exempt: <reason>`, or by `exclude` and `safe_calls` (calls that return a path outside the tree).

```toml
[runtime_write_ratchet]
enabled      = true
code_folders = ["src", "app", "scripts", "hooks", "skills"]   # the default
exclude      = ["src/generated/**"]
safe_calls   = ["my_runtime_dir"]
```

#### `code-folder`

A write target that resolves under a code folder. **Default:** on. A rise fails with exit 1.

```python
# bad
with open("src/state.json", "w") as fh:
    fh.write("{}")

# fixed
(Path("data") / "state.json").write_text("{}")
```

#### `unresolved`

A write target the source does not settle (a parameter, an attribute, an environment variable). That is **unknown, never clean**: a new one exits 3 until the path is made resolvable, the call carries `# runtime-write-exempt: <reason>`, or the baseline is raised in review. **Default:** on.

```python
# bad
def save(path, text):
    with open(path, "w") as fh:
        fh.write(text)

# fixed: the destination is built from a known root inside the function
def save(text):
    (DATA_DIR / "state.json").write_text(text)
```

#### `probe`

A file the test run added under a code folder, found by comparing two snapshots around the run. Bytecode and tool caches aside. **Default:** on when run with a test command (`scripts/run_ratchets.py --tests <command>`); without one the probe prints OFF. Never baselined.

```
$ .venv/Scripts/python.exe scripts/runtime_write_ratchet.py --snapshot snap.json
$ <run the tests>
$ .venv/Scripts/python.exe scripts/runtime_write_ratchet.py --probe snap.json
runtime write probe: FAIL: the run wrote 1 file(s) under the code folders:
  src/run.log
```

## Agent instructions

[instruction-ratchet.md](../writing/instruction-ratchet.md). The deterministic, lint-tier rules of a prompt audit, run over the instruction files: the root `CLAUDE.md` and `AGENTS.md`, `.claude/rules/*.md`, each `<skill_dir>/*/SKILL.md`, the `.md` files a skill references, and `extra_files`. A line that makes a model over-trigger costs every session that reads the file.

**The reader decides whether a hit counts.** A rule is tagged `shared` or with one vendor. A shared rule counts in any file. A single-vendor rule counts only in a file or heading section scoped to that vendor's agent (`.claude/rules/*.md`, a `CLAUDE.md` that `AGENTS.md` does not point at, or a heading carrying `Claude Code only` or `Codex only`); in an agent-neutral file it is advisory and adds nothing to the count. Fenced code blocks, inline code and frontmatter are not linted (the backslash-path rule reads inline code, because that is what gets copied). Counts are per file and rule. **Except:** there is no per-hit marker; reword the line, or accept the hit in the baseline.

```toml
[instruction_ratchet]
enabled              = true
skill_dirs           = [".claude/skills"]   # the default
extra_files          = []
ci_expectations      = false                # S-01
agents_pointer       = false                # S-02
claude_md_max_lines  = 120                  # S-03; unset means off
repeated_text_words  = 12                   # S-04; unset means off
repeated_text_global = false                # S-04
repeated_text_exclude = []                   # S-04; docs/ files that are never a source
```

**Default:** the `R-` rules below are on. The four `S-` rules are opt-in.

| Rule | Reader | Catches | Bad | Fixed |
|---|---|---|---|---|
| `R-01` | Anthropic | ALL-CAPS pressure words | `You MUST run the tests.` | `Run the tests.` |
| `R-02` | Anthropic | blanket tool defaults | `When in doubt, use the search tool.` | `Use the search tool for questions about the codebase.` |
| `R-03` | shared | forced verification or re-check lines | `Double-check your answer before replying.` | `Run the gate command and report its result.` |
| `R-04` | shared | periodic progress-summary scaffolding | `Summarise progress after every 3 tool calls.` | `Report progress when a phase finishes.` |
| `R-05` | Anthropic | narration suppression | `Hold all findings until the final report.` | `Report each finding as you confirm it.` |
| `R-06` | Anthropic | blanket anti-formatting lines | `Do not use markdown in answers.` | `Answer in short paragraphs; put code in fences.` |
| `R-07` | Anthropic | hand-written reasoning plans | `Think step by step before answering.` | `State the cause, then the fix.` |
| `R-08` | Anthropic | "do not think" rules | `Never think before editing.` | `Read the file before editing.` |
| `R-09` | Anthropic | recall-suppressing review lines | `Only report high-severity issues.` | `Report every issue with its severity.` |
| `R-10` | Anthropic | prefill or thinking-budget references | `Use a prefilled assistant turn.` | `Start the reply with the answer.` |
| `R-11` | Anthropic | time-sensitive phrasing | `Before March 2025 use the old API.` | `Use the current API.` |
| `R-12` | OpenAI | upfront-plan or preamble demands | `Outline a plan before answering.` | `Start with the first action.` |
| `R-14` | shared | an instruction file past its size cap (below) | a 251-line rules file | move scoped detail into a skill or a referenced doc |
| `R-15` | Anthropic | a skill description over 1,024 characters, first- or second-person words, an XML tag, or a `name` that is not 1 to 64 characters of `[a-z0-9-]` | `description: I help you review code.` | `description: Reviews a diff for unsafe defaults. Use when asked to review a change.` |
| `R-16` | shared | the same action phrase under both an always/must and a never/do-not modal in one file | `Always run the linter.` and `Never run the linter.` | keep one |
| `R-17` | shared | an agent-neutral paragraph that names one vendor's products without a scope marker | `Claude reads this file at the start of every session.` | `The agent reads this file at the start of every session.` |
| `R-30` | Anthropic | reasoning-in-the-answer instructions | `Show your work in the answer.` | `Give the result and the evidence.` |
| `R-34` | Anthropic | a skill's reference doc linking a further local `.md` that the `SKILL.md` does not reference | `ref.md` links `more.md` | link `more.md` from `SKILL.md` too |
| `R-35` | Anthropic | a reference doc over 100 lines with no Contents heading in its first 40 lines | a 120-line `ref.md` that opens with prose | open it with a `## Contents` list |
| `R-36` | Anthropic | a backslash path in a `SKILL.md` (a relative one counts; a drive or `.venv` path is advisory) | `.claude\skills\review\x.md` | `.claude/skills/review/x.md` |
| `R-45` | Anthropic | blanket tool-use discouragement | `Minimize tool calls.` | `Call the tool when the answer needs repo state.` |

In a typical repository, whose `AGENTS.md` points at `CLAUDE.md`, the counted rules are the shared ones (`R-03`, `R-04`, `R-14`, `R-16`, `R-17`) plus the relative backslash paths of `R-36`. `R-15` reports against the frontmatter on line 1 of a `SKILL.md`, which no heading can scope, so it stays advisory and adds nothing to a count. `R-34` counts only inside a heading section scoped to Claude, and `R-35` only when the reference doc's first line is itself a heading scoped to Claude. Two audit rules are deliberately left to the weekly audit, because a count cannot decide them: a positive-framing ratio, and fully qualified tool names across the fleet's skills.

**Size caps** (the `R-14` rule): `CLAUDE.md` and `.claude/rules/*.md` at 200 lines, the body of a `SKILL.md` at 500 lines, `AGENTS.md` at 32,768 bytes (CRLF counted as LF). An over-cap file is baselined at its size (`{"key": ".claude/rules/long.md", "size": 251}`) and may only shrink. Deleting directives to pass is never the fix.

The four file-shape rules count a property of the files, not a line. Each is off until its option is set, so re-vendoring never turns a repository red. A finding is baselined under the file it is about, even a missing one.

| Rule | Option | Catches | Bad | Fixed |
|---|---|---|---|---|
| `S-01` | `ci_expectations = true` | a repository with a file under `.github/workflows/` whose root `CLAUDE.md` has no `CI expectations` heading (or has no `CLAUDE.md`) | a workflow folder and no such heading | add `## CI expectations` with durations and the flaky leg |
| `S-02` | `agents_pointer = true` | an `AGENTS.md` that is missing, does not name `CLAUDE.md`, or has more than 10 non-blank lines (a copy, not a pointer) | a 40-line `AGENTS.md` | `See CLAUDE.md.` |
| `S-03` | `claude_md_max_lines = N` | the root `CLAUDE.md` past `N` lines, counted as the number of lines over, so the baseline falls as the file shrinks | a 140-line file with `N = 120` | move scoped detail into a doc or skill |
| `S-04` | `repeated_text_words = N` (5 or more) | a run of `N` or more consecutive words that a `CLAUDE.md` shares with a `docs/**/*.md` file (or, with `repeated_text_global = true`, the owner's global file); one hit per maximal run | a paragraph pasted from a doc | replace it with a pointer to the doc |

## Usage tracking

[usage-track-ratchet.md](../web/usage-track-ratchet.md). A web app's usage log sees only what the markup names. This ratchet reads the app's HTML and JavaScript and counts, per file and rule, the controls and sheets that would be invisible to it. **No rule is on by default:** `rules` is required and names at least one. A nav tab (`data-tab` inside a `<nav>`) is a view, not a tap. **Except** one hit with `<rule>-exempt: <reason>` in a `//` comment in JavaScript or a `<!-- -->` comment in HTML, on its own line or in the comment block right above it; a marker with no reason exempts nothing. Or by `exclude`.

```toml
[usage_track_ratchet]
enabled  = true
rules    = ["untracked-control", "untracked-sheet", "dynamic-id", "usage-log-wired", "health-routes-wired"]
paths    = ["app/webapp/static/**", "app/webapp/templates/**"]   # the default
exclude  = ["app/webapp/static/vendor/**"]
builders = ["app/webapp/static/row.js:row"]   # control builders whose callers pass `track:`
```

#### `untracked-control`

A control (`<button>`, `<summary>`, `<select>`, an `<input>` of type button, submit, reset, checkbox, radio or image, an element with a control `role`, an `<a>` whose `href` is `#...` or `javascript:`) with no constant `data-track` of its own and no tracked control or grouping parent (`role` group, radiogroup, tablist, toolbar, menu, menubar or listbox). In JavaScript it also reads a control inside a string or template literal, a `createElement` control that never gets `dataset.track` or `setAttribute('data-track', ...)` in the same block, and a call to a declared builder with no `track:` key.

```html
<!-- bad -->
<button class="go">Save</button>

<!-- fixed -->
<button class="go" data-track="save">Save</button>
```

#### `untracked-sheet`

A `<dialog>` (in HTML, in a JavaScript string, or from `createElement('dialog')`) with no `data-track-view`. Without it, a sheet's minutes are billed to the tab under it.

```html
<!-- bad -->
<dialog id="d"><p>hi</p></dialog>

<!-- fixed -->
<dialog id="d" data-track-view="save-sheet"><p>hi</p></dialog>
```

#### `dynamic-id`

A `data-track` or `data-track-view` value (also a `dataset.track` assignment, a `setAttribute('data-track...')` value, a `.track(...)` or `.trackView(...)` argument, or a builder's `track:` value) that is not a string literal matching the id pattern: a letter or digit first, then up to 63 of letters, digits, `.`, `_`, `:` and `-`, with no whitespace and no `/`. A name bound to a module-level `const` string literal is resolved and accepted. An id built from content breaks the privacy contract.

```js
// bad
el.innerHTML = `<button data-track="row-${item.name}">Open</button>`;

// fixed
el.innerHTML = `<button data-track="row-open">Open</button>`;
```

#### `usage-log-wired`

The repository-level check, and **never baselined**: `[vendored]` declares both `usage-log` (the client) and `usage_log` (the server), a file in scope calls `initUsageLog(`, and a tracked Python file calls `usage_router(` (the vendored Starlette adapter counts when `[vendored]` declares it). A web app that does not reach its own log is the failure.

```
usage track ratchet: [usage-log-wired] the app does not reach its usage log:
  `[vendored]` does not declare `usage-log` (the client)
  `[vendored]` does not declare `usage_log` (the server)
  no file in `paths` calls `initUsageLog(`
```

#### `health-routes-wired`

The second repository-level check, also **never baselined**: `[vendored]` declares `health_routes` and a tracked Python file outside the vendored copies and tests calls `health_router(`, so the app answers `GET /healthz` and `GET /api/version`. A hand-wired route does not count.

```python
# bad
@app.get("/healthz")
def healthz(): return {"ok": True}

# fixed
app.include_router(health_router(service="my-app", authorize=is_signed_in))
```

## UX surfaces

[ux-surface-ratchet.md](../web/ux-surface-ratchet.md). A web app's [UX surface map](../../ux-surface-map.md) lists every surface under a stable id, and the code marks each surface root with the same id as `data-surface`. The map is `docs/ux-surfaces.yaml`, and `scripts/ux_surface_map.py` generates the readable `docs/ux-surface-map.md` from it, a git-ignored build output that is never committed. This ratchet reads the app's HTML and JavaScript, the names its e2e tests give the surfaces they open, and the map, and finds where they disagree. `unmarked-surface`, `invalid-surface-id`, `unmapped-surface` and `undeclared-walk` always fail; no baseline absorbs them. `stale-entry`, `duplicate-surface` and `dangling-link` are counted per file and may not rise. It renders the map on every run, so a map no page can be made from fails. **Every rule is on by default**; `rules` narrows them. A missing or invalid map fails until the template is copied or the map is fixed. `committed-page` is never baselined and has no exception. **Except** one hit with `<rule>-exempt: <reason>` in a `//` comment in JavaScript, a `<!-- -->` comment in HTML or a `#` comment in the map or a test, on its own line or in the comment block right above it. Or by `exclude`.

```toml
[ux_surface_ratchet]
enabled = true
map     = "docs/ux-surfaces.yaml"                               # the default
page    = "docs/ux-surface-map.md"                              # the default, generated and git-ignored
paths   = ["app/webapp/static/**", "app/webapp/templates/**"]   # the default
```

#### `unmarked-surface`

An element that is a surface by its markup (a `<dialog>`, a `role` of dialog, alertdialog, menu or tabpanel, a `popover` attribute) with no `data-surface`. In JavaScript it also reads a surface inside a string or template literal, and a `createElement` root (tag `dialog`, or a role or `popover` set in the same block) that never gets `dataset.surface` or `setAttribute('data-surface', ...)` in that block. An element whose markup carries both `data-surface` and `aria-hidden="true"` is a hit too: no walk sees that id.

```html
<!-- bad -->
<dialog id="add"><p>New task</p></dialog>

<!-- fixed -->
<dialog id="add" data-surface="strip.quick-add"><p>New task</p></dialog>
```

#### `invalid-surface-id`

A `data-surface` value (also a `dataset.surface` assignment or a `setAttribute('data-surface', ...)` value), or a map entry's id, that is not a string literal of lowercase letters and digits in segments joined by `.` or `-` (the e2e `surface()` name form). A name bound to a module-level `const` string literal is resolved and accepted.

```js
// bad
menu.dataset.surface = `menu-${kind}`;

// fixed
menu.dataset.surface = 'today.row-menu';
```

#### `unmapped-surface`

An id the code declares, or a name an e2e test gives `surface(page, "<name>")`, that no map entry lists. The test side catches a state or a phone variant nothing in the markup announces.

```yaml
# bad: the code has data-surface="strip.quick-add", or a test calls
# surface(page, "strip.quick-add"), and the map has no entry

# fixed
  - id: strip.quick-add
    area: strip
    title: Quick-add dialog
    root: data-surface
    reach:
      - the + button
```

#### `undeclared-walk`

A map entry that does not say how the design review's walk opens it: a `walk` with a `trigger` (and `from`, the surface to open first) or a `state`, or `none` with a reason.

```yaml
# bad: no walk
  - id: today.row-menu
    area: today
    title: Row menu
    root: data-surface

# fixed
  - id: today.row-menu
    area: today
    title: Row menu
    root: data-surface
    walk:
      from: today.list
      trigger: .task-row .row-kebab
```

#### `stale-entry`

A map entry no element in the code carries, unless its `root` is `none: <reason>` (a gesture, a key, a state drawn inside another surface).

```yaml
# bad: no element carries data-surface="row.swipe"
  - id: row.swipe
    area: today
    title: Swipe
    root: data-surface

# fixed
  - id: row.swipe
    area: today
    title: Swipe
    root:
      none: a gesture on the row
```

#### `duplicate-surface`

An id declared on more than one element in the code, or listed by more than one map entry. Every site is a hit.

```html
<!-- bad -->
<div popover data-surface="row.date"></div>
<dialog data-surface="row.date"></dialog>

<!-- fixed: one root, or the second excepted with its reason -->
<div popover data-surface="row.date"></div>
<!-- duplicate-surface-exempt: the phone renders the same date picker as a sheet -->
<dialog data-surface="row.date"></dialog>
```

#### `dangling-link`

A map entry's `links` item whose `to:` id no entry lists. The page draws it to a stub saying the entry is missing.

```yaml
# bad: no entry has id today.row-menus
    links:
      - to: today.row-menus
        via: the kebab

# fixed
    links:
      - to: today.row-menu
        via: the kebab
```

#### `committed-page`

Git tracks `docs/ux-surface-map.md`, or would add it. The page is generated, never committed. It fails when the change adds or edits the page (measured from the merge base with `origin/main`), is listed without failing while the change leaves it alone, and is not confirmed (exit 3) without a merge base.

```text
bad:   python scripts/ux_surface_map.py, then commit the page with the map
fixed: docs/ux-surface-map.md in .gitignore; a tracked copy removed with git rm --cached
```

## Design system

[design-lint-ratchet.md](../web/design-lint-ratchet.md). Where a repository's `## UX surface` block says the design spec applies, this ratchet runs `fleet-config`'s `design_lint` contracts and vendored-byte compare, so a drift is blocked by the change that makes it instead of the weekly sweep. It needs a fleet machine: without the lint, the spec or the scaffold checkout it is not confirmed. **Both rules are on**; `switch_on` adds the lint's opt-in contracts, which are only printed until a repository names them. The repository that authors the shared components names their folder in `publishes`: the contracts then judge the components themselves, which an app's run skips, and the vendored compare is left out. **Except** a contract with a `[[design.accepted]]` entry, a line of an opt-in contract with a `<contract>-exempt: <reason>` comment, and a deliberate fork with a `[vendored_forks]` entry, each with its reason. A Streamlit app names its folders in `streamlit` and gets the four `streamlit-*` rules, which need no fleet machine.

```toml
[design_lint_ratchet]
enabled   = true
switch_on = ["palette-role"]   # opt-in contracts that count here; default none
streamlit = ["app"]            # the folders of a Streamlit app; default none
```

#### `contract`

A WARN or FAIL row of `design_lint contracts` that is new, went from WARN to FAIL, or names something the baseline does not.

```css
/* bad: not one of the five lifecycle values */
[data-state="running"] { opacity: 1; }

/* fixed */
[data-state="loading"] { opacity: 1; }
```

The opt-in contract `palette-role`: a custom property that holds a colour, in either theme, leads to a role of the design spec.

```css
/* bad: a colour the palette does not have */
--brand: #d97757;

/* fixed: a role, or a derivation from one */
--brand: var(--tile-orange);
--brand-soft: color-mix(in srgb, var(--tile-orange) 16%, transparent);

/* a declared exception */
--term-bg: #0a0a0a;  /* palette-role-exempt: the ground ANSI output is authored against */
```

The opt-in contract `shadow-layer`: a shadow marks a layer that floats over other content, and only through a shadow token.

```css
/* bad: a shadow on a card, and one of the app's own on a menu */
.card { box-shadow: var(--shadow); }
.row-menu { box-shadow: 0 8px 24px rgba(0, 0, 0, 0.4); }

/* fixed: the card lifts by surface and hairline, the menu names the token */
.card { border: 1px solid var(--line); }
.row-menu { box-shadow: var(--shadow); }

/* a drawn line is a border, not depth */
.field { box-shadow: inset 0 0 0 1px var(--control-border); }
```

#### `vendored`

A vendored UI file whose content matches no version `project-scaffolding` committed, or that the app deleted. A copy that is only behind never blocks.

```js
// bad: app/webapp/static/_vendored/shell/nav/nav-tabs.js edited in the app
const STORAGE_KEY = 'myapp.tab';

// fixed: leave the file as published and pass the value from the app's own code
initNavTabs({ storageKey: 'myapp.tab' });
```

## Request budget

[request-budget-ratchet.md](../web/request-budget-ratchet.md); the rules and why: [polling-budget.md](../../webapp/polling-budget.md). A web app built and tested on a fast machine hides its waste. This ratchet reads browser JavaScript (and inline `<script>` blocks) and server Python, and counts, per file and rule, the polls, loops, scans and pool submits that cost work nobody is looking at. **Every rule is on by default**; `rules` narrows them. **Except** one hit with `request-budget-exempt: <reason>` in a comment on its line or in the comment block right above it; a marker with no reason exempts nothing and is itself a hit. Exemptions are counted and printed on every run.

```toml
[request_budget_ratchet]
enabled      = true
handler_dirs = ["app/webapp/routers"]   # turns scan-per-request on
stat_cache   = ["src.stat_cache"]       # a handler module importing one passes scan-per-request

[[request_budget.loops]]                # a background loop that must run while nobody views
path       = "src/watcher.py"
function   = "Watcher.run"
interval_s = 1
why        = "reads the hardware's state while nobody is viewing"
```

#### `fixed-rate-poll`

RB1. A `setInterval` (or a declared `poll_wrappers` name built on one) whose callback reaches a server call: `fetch`, `XMLHttpRequest`, `EventSource`, `sendBeacon`, `axios`, a jQuery read or a declared `fetch_wrappers` name, directly or through a function the same file defines. A callback that calls something the file does not define cannot be ruled out and counts.

```js
// bad
setInterval(() => fetch('/api/board').then(render), 5000);

// fixed
import { startPoll, singleFlight } from './_vendored/data/poll/poll.js';
startPoll(singleFlight(() => fetch('/api/board').then(render)), 5000);
```

#### `poll-floor`

RB2. A poll interval under 2000 ms: a `startPoll` call, or a `fixed-rate-poll` hit, whose interval is a numeric literal, a product of literals or a `const` bound to one. A `startPoll` call that declares `activeWhile` runs only while a job is in progress and passes.

```js
// bad
startPoll(loadProgress, 1000);

// fixed
startPoll(loadProgress, 1000, { activeWhile: () => state.jobRunning });
```

#### `unwatched-loop`

RB3. A server `while` loop paced by a `sleep(...)` or a `wait(timeout)`, or a `Timer`/`call_later` that re-arms the function it is created in, that sleeps under 5 s, sleeps for an interval the source does not fix, or starts an outside program on each pass. A `[[request_budget.loops]]` entry naming the file and the enclosing function declares it.

```python
# bad
while True:
    refresh_status()
    time.sleep(1)

# fixed: run the work when a viewer asks, behind a cache; or declare the loop
POLL_S = 30
while True:
    refresh_status()
    time.sleep(POLL_S)
```

#### `scan-per-request`

RB4. `os.walk`, `glob`/`iglob`/`rglob`/`Path.glob`, `iterdir`, `scandir` or `listdir` in a module under `handler_dirs` that does not import a `stat_cache` module. Off (printed as OFF) until `handler_dirs` is declared.

```python
# bad (app/webapp/routers/logs.py)
def list_logs():
    return sorted(p.name for p in LOG_DIR.iterdir())

# fixed
from src import stat_cache
def list_logs():
    return stat_cache.listing(LOG_DIR)
```

#### `default-pool`

RB5. `asyncio.to_thread(...)` or `run_in_executor(None, ...)`: work on the one shared default pool, where a slow fan-out starves the hot polls.

```python
# bad
rows = await asyncio.to_thread(read_rows)

# fixed
HEAVY_READS = TimedExecutor("heavy-reads", 4)
rows = await loop.run_in_executor(HEAVY_READS, read_rows)
```

#### `timing-middleware`

RB6. A web app (a `FastAPI(` or `Starlette(` call) whose tracked Python never imports the vendored `RequestTimingMiddleware`; one hit, on the file that builds the app.

```python
# bad
app = FastAPI()

# fixed
from src.request_timing import RequestTimingMiddleware
app = FastAPI()
app.add_middleware(RequestTimingMiddleware, classes=BUDGETS)
```

#### `bare-exempt`

A `request-budget-exempt` marker with no reason after a colon. It exempts nothing.

```js
// bad
// request-budget-exempt
setInterval(paintClock, 1000);

// fixed
// request-budget-exempt: an on-screen clock whose paint function is passed in
setInterval(paintClock, 1000);
```

## Windows-only tests

[windows-only-ratchet.md](../testing/windows-only-ratchet.md). The Mac nightly's unit leg runs `pytest -m "not windows_only"` ([mac-runner.md](../../testing/mac-runner.md)), so a test that needs Windows and carries no marker passes in the Windows gate and turns the Mac night red. This ratchet reads the test modules and counts, per file and rule, the tests that touch a Windows-only API with no cover: the marker on the test, its class or the module's `pytestmark`, a platform `skipif`, a platform-guarded `pytest.skip`, or a module-level `importorskip`. Code under a platform `if` or a `try` that catches the `ImportError` is guarded, and a test that fakes the platform or puts a mock in `sys.modules` is clean. **Every rule is on by default**; adopt it alongside `[ci.nightly]`. **Except** one hit with `windows-only-exempt: <reason>` on its line, in the comment block right above it, or on its test's `def`; a marker with no reason exempts nothing and is itself a hit.

```toml
[windows_only_ratchet]
enabled = true
marker  = "windows_only"   # the default; the marker the nightly's exclude_marker filters on
```

#### `win-module`

An import of a Windows-only module (`winreg`, `msvcrt`, `winsound`, `pywintypes`, `pythoncom`, `wmi`, `comtypes`, any `win32*`) in a test or at module level.

```python
# bad
def test_reads_the_run_key():
    import winreg
    assert read_run_key(winreg.HKEY_CURRENT_USER)

# fixed
@pytest.mark.windows_only
def test_reads_the_run_key():
    import winreg
    assert read_run_key(winreg.HKEY_CURRENT_USER)
```

#### `win-api`

A Windows-only attribute: `ctypes.windll`/`WinDLL`/`oledll`/`OleDLL`, `os.startfile`, the Windows `subprocess` flags (`CREATE_NO_WINDOW`, `STARTUPINFO`, `DETACHED_PROCESS`, `CREATE_NEW_CONSOLE`, `CREATE_NEW_PROCESS_GROUP`), `signal.CTRL_C_EVENT`/`CTRL_BREAK_EVENT`.

```python
# bad
def test_spawn_hides_the_console(spawned):
    assert spawned.kwargs["creationflags"] == subprocess.CREATE_NO_WINDOW

# fixed: read it the way the code does, so the test runs everywhere
def test_spawn_hides_the_console(spawned):
    assert spawned.kwargs["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
```

#### `win-env-read`

`os.environ["<var>"]` for a Windows-only variable (`ProgramFiles`, `LOCALAPPDATA`, `APPDATA`, `USERPROFILE`, `SystemRoot`, ...) that nothing in the file sets: a `KeyError` off Windows.

```python
# bad
def test_default_install_root():
    assert default_root() == Path(os.environ["ProgramFiles"]) / "App"

# fixed
def test_default_install_root(monkeypatch, tmp_path):
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    assert default_root() == tmp_path / "App"
```

#### `win-exe-lookup`

One test points a Windows-only variable at a folder and plants a `.exe` path on disk: a Windows install lookup no other OS resolves.

```python
# bad
def test_finds_chrome_in_program_files(monkeypatch, tmp_path):
    exe = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    assert find_browser("chrome") == str(exe)

# fixed
@pytest.mark.windows_only
def test_finds_chrome_in_program_files(monkeypatch, tmp_path):
    ...
```

A `windows-only-exempt` marker with no reason is a `bare-exempt` hit, the rule the request budget ratchet above shares.

## Per-platform probes

[probe-fake-ratchet.md](../testing/probe-fake-ratchet.md). Every lane gates on Windows, so a process, port or listener probe that reads macOS differently (a framework Python's moved image path, a refused or partial `lsof`, a listener on `*` or `::1`) passes the gate and turns the Mac night red. The repo lists its probe modules in `probes`; this ratchet asks for a test that reaches each one (imports it, or names it in a string) and fakes each declared platform's probe output, read from the test's names and string data (docstrings, comments and skip reasons never count), and for a change to a probe to move such a test with it. A diff that touches a probe prints `MAC_NIGHTLY: unverified`, which the finish report carries as unverified. **Every rule is on**; `probes` is required. **Except** a probe module with `probe-fake-exempt: <reason>` (anywhere in it for the missing fake; among the lines the diff adds for the diff rule); a marker with no reason exempts nothing and is a `bare-exempt` hit, the rule the request budget ratchet above shares.

```toml
[probe_fake_ratchet]
enabled = true
probes  = ["src/ports.py"]   # required; platforms = ["win32", "darwin"] by default
```

#### `probe-fake-missing`

A declared probe module with no test that reaches it and fakes one platform: one hit per module and platform, baselined and shrink-only.

```python
# bad: runs the real probe, so the gate only ever sees Windows
def test_holders():
    assert ports.holders(8000) == []

# fixed: each platform's recorded output through the seam
WIN32_NETSTAT = "  TCP    127.0.0.1:8000    0.0.0.0:0    LISTENING    4242\n"
DARWIN_LSOF = "python3 4242 me 5u IPv6 0t0 TCP [::1]:8000 (LISTEN)\n"

@pytest.mark.parametrize("platform,output", [("win32", WIN32_NETSTAT), ("darwin", DARWIN_LSOF)])
def test_holders(platform, output):
    assert ports.holders(8000, platform=platform, run=lambda cmd: output) == [4242]
```

#### `probe-changed-no-fake`

The branch's diff against the merge base with `base_ref` changes a probe module and no test module that reaches it. Never baselined: the change ships its fake, or adds `probe-fake-exempt: <reason>` to the probe in the same diff.

```
# bad: the diff
 M src/ports.py

# fixed: the diff
 M src/ports.py
 M tests/test_ports.py
```

## Machine-local values

[port-host-ratchet.md](../machine/port-host-ratchet.md). Updating a fleet app is a clean `git pull --ff-only` plus its restart recipe ([architecture-decisions.md](../../architecture-decisions.md)), so a port or host a machine might need to change lives in ignored config with a tracked sample, read through the repo's config resolver. This ratchet reads the tracked scripts and code (`.py`, `.ps1`, `.psm1`, `.bat`, `.cmd`, `.sh`, `.js`, `.mjs`, `.cjs`, `.ts`) and counts, per file and rule, the literals written outside the files listed in `resolvers`, the samples (a name holding `.sample` or `.example`), tests (unless `include_tests = true`) and vendored copies. Full-line comments, PowerShell `<# ... #>` and JS `/* ... */` blocks and Python docstrings are prose and are skipped. **Every rule is on by default.** **Except** one hit with `port-host-exempt: <reason>` on its line or the comment line right above it; a marker with no reason exempts nothing and is itself a `bare-exempt` hit, the rule the request budget ratchet above shares.

```toml
[port_host_ratchet]
enabled   = true
resolvers = ["src/app_config.py"]   # the files that own the defaults
```

#### `port-literal`

A port number written next to a host (`127.0.0.1:8445`, `localhost:8501`, `{host}:8445`, `%HOST%:8445`) or given to a port name (`PORT=8501`, `--port 8130`, `DEFAULT_PORT = 8446`, `-Ports "8465"`, `"port": 8000`). A side-by-side instance moves its port in config, never in a tracked script.

```bat
:: bad
set "PORT=8445"

:: fixed: the resolver reads config/config.json (ignored) over its tracked sample
for /f %%p in ('.venv\Scripts\python.exe -m src.app_config port') do set "PORT=%%p"
```

#### `host-literal`

A private-LAN or CGNAT/tailnet IPv4 address (`10.x`, `172.16-31.x`, `192.168.x`, `100.64-127.x`) or a `*.ts.net` name. Loopback, `0.0.0.0`, public addresses and CIDR networks (`100.64.0.0/10`) are not hits.

```python
# bad
NAS_URL = "http://192.168.1.20:5000"

# fixed
NAS_URL = app_config.load().nas_url
```

#### `hub-literal`

A local LLM hub address: a loopback host (`127.0.0.1`, `localhost`, `[::1]`) with one of `hub_ports` (default `8000` and `8020`). The address is one fact about the machine, so every hub client asks the vendored [hub endpoint resolver](../../processes/hub-endpoint.md), which reads the app's setting, then `FLEET_<NAME>_URL`, then `~/.fleet/endpoints.toml`. The same line is also a `port-literal`.

```python
# bad
client = Anthropic(api_key="local-dummy", base_url="http://127.0.0.1:8000")

# fixed
client = Anthropic(api_key="local-dummy", base_url=hub_endpoint.resolve(cfg.hub_url).url)
```

### Clean tree ratchet

[clean-tree-ratchet.md](../machine/clean-tree-ratchet.md). The same decision's second check: starting a repo leaves `git status` unchanged. The ratchet records `git status --porcelain` with each listed file's content hash, runs the start smoke the repo declares in `smoke` once (a free loopback `{port}`, a scratch `{data_dir}`, never the live instance), records the status again and fails on a path beyond the baseline. A smoke that does not start, dies, exits non-zero or is not ready in time is exit 3, never a pass. **On once enabled; it needs a declared `smoke`.** **No per-hit marker:** a path that must stay goes in the baseline, reviewed.

```toml
[clean_tree_ratchet]
enabled    = true
smoke      = ["{python}", "-m", "app.webapp.serve", "--host", "127.0.0.1", "--port", "{port}"]
ready_path = "/healthz"   # absent: the smoke runs to completion and must exit 0
```

#### `tree-write`

A path whose `git status` entry or content the smoke changed: a new untracked file, a tracked file modified or deleted, or a file already dirty before the run that the smoke changed again or reverted. Ignored files never count. A path an earlier red run flagged and nobody reverted is still a hit, so re-running the gate does not clear it.

```python
# bad: the app writes its state next to its code on every start
STATE = Path(__file__).parent / "state.json"

# fixed: runtime output lives under the runtime root (or an ignored folder)
STATE = runtime_db_path("myapp", "state.json")
```

## Install standard

### Install standard ratchet

[install-standard-ratchet.md](../machine/install-standard-ratchet.md). Enforces "Every app installs, reinstalls and migrates through the scaffold installer" in [architecture-decisions.md](../../architecture-decisions.md): the repo carries the scaffold installer at its current content, declares what a migration moves, keeps one playbook with Install, Update and Migrate sections, and has a `setup.bat` that offers its migrate entry points. It reads files only, never runs `setup.bat`. **On once enabled.** **No per-hit marker:** a piece that is missing on purpose goes in the baseline, reviewed.

```toml
[install_standard_ratchet]
enabled  = true
playbook = "docs/install.md"   # the default
setup    = "setup.bat"         # the default
```

#### `installer-vendored`

An installer module (`src/installer.py`, `src/installer_migrate.py`, `src/installer_declaration.py`, `src/installer_inplace.py`, `src/ports_scan.py`) that is missing, not declared under its manifest key in `[vendored]`, or not the scaffold's current content (CRLF read as LF). The script carries each module's hash, so a re-vendor of the ratchet without the installer goes red.

```toml
# bad: the module is there but not declared, so /propagate-vendored never refreshes it
[vendored]
installer = { src = "src/installer.py", sha = "<scaffold sha>", dest = "src/installer.py" }

# fixed: all five declared and re-vendored together
[vendored]
installer         = { src = "src/installer.py", sha = "<scaffold sha>", dest = "src/installer.py" }
installer_migrate = { src = "src/installer_migrate.py", sha = "<scaffold sha>", dest = "src/installer_migrate.py" }
installer_declaration = { src = "src/installer_declaration.py", sha = "<scaffold sha>", dest = "src/installer_declaration.py" }
installer_inplace = { src = "src/installer_inplace.py", sha = "<scaffold sha>", dest = "src/installer_inplace.py" }
ports_scan = { src = "src/ports_scan.py", sha = "<scaffold sha>", dest = "src/ports_scan.py" }
```

#### `migrate-table`

`[install.migrate]` (with `[install.endpoint]`) absent or not parsing, as judged by the repo's own `src/installer_migrate.py`; the hit carries the installer's message naming the key.

```toml
# bad: a machine path, which the installer refuses
[install.migrate]
copy = ["C:/apps/myapp/config.json"]

# fixed: repo-relative
[install.migrate]
copy    = ["config/config.json", ".env"]
secrets = [".env"]
```

#### `playbook-sections`

The playbook missing, or lacking an `## Install`, `## Update` or `## Migrate` heading outside code fences. Other sections are allowed.

```text
bad:   docs/install.md has "## Fresh PC" and "## Migrate from an existing install"
fixed: "## Install", "## Update" and "## Migrate", from docs/templates/install-playbook.md
```

#### `setup-flags`

`setup.bat` missing, or not offering `-MigrateFrom`, `-Replace` or `-InPlace` outside its comment lines. The hit names the file and the flag.

```bat
REM bad: -Replace only in a comment, so the installer gets an argument it does not know
REM    setup.bat -Replace <install>
"%PY_EXE%" -I "%SCRIPT_DIR%src\installer.py" %*

REM fixed: the branch from scripts/templates/setup.bat tests for the flag and runs installer_inplace.py
if /i "%%~A"=="-Replace" set "REPLACE_FLAG=1"
"%PY_EXE%" -I "%STAGE%\installer_inplace.py" -Folder "%REPLACE%" -Incoming "%SCRIPT_DIR%." %*
```

## Personal data

### Personal data ratchet

[personal-data-ratchet.md](../safety/personal-data-ratchet.md). A repository that other people will read must not carry its owner's paths, address, handle or private app names. The ratchet reads every tracked text file and counts findings per file and rule; vendored copies and binary files are not read. It prints file, line and rule, **never the matched text**. **Every rule is on by default**; a term rule with nothing to read is `unknown` and the run exits 3, never a pass. **Except** one hit with `<rule>-exempt: <reason>` on its line or the comment line right above it; a marker with no reason is a `bare-exempt` hit, the rule the request budget ratchet shares.

```toml
[personal_data_ratchet]
enabled = true
rules   = ["user-path", "personal-email", "handle-default", "internal-host", "national-id", "internal-value", "live-operational-identifier-url", "bare-exempt"]   # absent: every rule, the term rules included
```

#### `user-path`

An absolute local user or checkout path, in Windows or POSIX form, and in a settings file a server folder under `/srv`, `/mnt` or `/opt`. The segments `<root>`, `<you>`, `me`, `you` and `sample` are placeholders.

```python
# bad
# user-path-exempt: this page's bad example
LOG_DIR = r"C:\Users\alice\app\logs"

# fixed
LOG_DIR = Path(__file__).resolve().parent / "logs"
```

#### `personal-email`

An email address outside the reserved example domains.

```python
# bad
# personal-email-exempt: this page's bad example
SENDER = "jo@corp-mail.io"

# fixed
SENDER = "jo@example.com"
```

#### `handle-default`

The owner's GitHub handle (the `origin` remote's owner, plus the list's `handles`) as a value in code or a config sample. A clone URL, an issue reference and a comment are not hits.

```yaml
# bad: only one account can run it
if: github.repository == 'repo-owner/app'

# fixed
if: github.repository_owner == vars.APP_OWNER
```

#### `internal-host`

A host name only an internal network resolves (`.internal`, `.lan`, `.local`, `.home.arpa`, `.corp`, `.intranet`), or a private address or `*.ts.net` name in a config or shell file. In code that is the port host ratchet's `host-literal`, which reads the same pattern. **Default:** warn.

```json
// bad
{"host": "<private address of your server>"}

// fixed
{"host": "server.example.com"}
```

#### `national-id`

A Spanish NIF, NIE or CIF whose check character is right, in any text file. The two usual specimen numbers and one repeated digit are left alone. It fails from the start. **Except** `national-id-exempt: <reason>`.

```python
# bad
TAX_ID = "<a person's or a company's number>"

# fixed
TAX_ID = config["tax_id"]  # ignored machine-local config
```

#### `internal-value`

A setting named for a resource (`project`, `host`, `bucket`, `tenant`...) or a person (`owner`, `user_id`...) whose value looks internal: a host with an internal label, any host written as the fallback of a `host`, `server`, `service_name` or `proxy` setting, a name with an environment word, a staff id. **Default:** warn. **Except** `internal-value-exempt: <reason>`.

```python
# bad
project = os.getenv("GCP_PROJECT", "<your real project>")

# fixed
project = os.environ["GCP_PROJECT"]
```

#### `live-operational-identifier-url`

A link that joins a live meeting, poll or quiz, in any text file. A line that says `placeholder`, `synthetic` or `fixture` is left alone. It fails from the start. **Except** `live-operational-identifier-url-exempt: <reason>`.

```python
# bad
POLL_URL = "https://<poll site>/<live id>"

# fixed
POLL_URL = config["poll_url"]  # ignored machine-local config
```

The term rules read the machine-local list (`~/.config/personal-data/terms.toml`, or the file `PERSONAL_DATA_TERMS` names), which is never committed. Each fails on a listed term anywhere in a text file, whatever the case, and is fixed by rewording.

| Rule | A hit is |
|---|---|
| `term-name` | a listed person's name |
| `term-handle` | a listed account handle |
| `term-email` | a listed email address |
| `term-domain` | a listed personal domain |
| `term-app` | a listed private app or repository name |
| `term-pattern` | text one of the list's own regular expressions describes (the optional `patterns` key) |

## Shared vocabulary

### Glossary ratchet

[glossary-ratchet.md](../writing/glossary-ratchet.md). One thing keeps one name across every app. The ratchet reads the vendored fleet glossary (`docs/fleet-glossary.md`) and the repo's `GLOSSARY.md` (format: [glossary.md](../../repo-standards/glossary.md)); a missing fleet glossary is exit 3, a missing repo glossary narrows the check to the fleet's words. **Every rule is on**; only `avoided-word` has a baseline, the other three fail on any finding. **Except** one avoided word with `glossary-exempt: <reason>` on its line or the comment line right above it; a marker with no reason is not honoured.

```toml
[glossary_ratchet]
enabled = true
```

#### `avoided-word`

A word either glossary lists under `_Avoid_`, in any casing or separator, in any tracked text file. Counted per file.

```python
# bad: the glossary avoids "gizmo panel" in favour of "Widget pane"
def open_gizmo_panel(): ...

# fixed
def open_widget_pane(): ...
```

#### `glossary-format`

A glossary entry with no definition, more than two sentences, a repeated term, an unknown, repeated or empty field, a field outside an entry, or a bold term alone on its line.

```markdown
<!-- bad -->
**Widget pane**
_Avoids_: gizmo panel

<!-- fixed -->
**Widget pane**: The panel that shows one widget._Avoid_: gizmo panel
```

#### `avoided-defined`

A word a glossary avoids that a glossary also defines as a term or a spelling: fixed by choosing one.

#### `fleet-redefined`

A repo glossary entry whose term or spelling is a fleet term in any casing: fixed by using the fleet term as defined, or naming the app's own thing with a new word.

## Failures reported as empty

### Unknown state ratchet

[unknown-state-ratchet.md](../safety/unknown-state-ratchet.md). A read that could not run must not return what a read that found nothing returns: a failed listener scan that returns `[]` tells its caller "nothing is listening", a fact nobody established. The ratchet parses the tracked Python files (tests excluded by default) and counts hits per function, keyed by rule, file and qualified name, never by line. An empty value is an empty list, dict, tuple, string or bytes literal, `0`, `0.0`, a no-argument `list()`/`dict()`/`set()`/`tuple()`/`frozenset()`, or a tuple of only those; `None` and `False` are not, since `None` is the unknown state the fix uses. **Every rule is on.** **Except** one hit with `<rule>-exempt: <reason>` on the return's lines, in the comment block right above it, on the `except` or `if` line, or in the comment block above that; a marker with no reason exempts nothing and is a `bare-exempt` hit, the rule the request budget ratchet above shares.

```toml
[unknown_state_ratchet]
enabled = true
include = ["**/*.py"]     # the default
exclude = ["tests/**"]    # the default
```

#### `except-empty`

A `return` of an empty value inside an `except` handler, so the caller cannot tell the failure from a real empty result.

```python
# bad
def listeners():
    try:
        out = subprocess.check_output(["netstat", "-ano"], text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    return [line for line in out.splitlines() if "LISTENING" in line]

# fixed: None means "could not tell"; [] stays the real empty result
def listeners() -> list[str] | None:
    try:
        out = subprocess.check_output(["netstat", "-ano"], text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return [line for line in out.splitlines() if "LISTENING" in line]
```

#### `exit-empty`

A `return` of an empty value in the branch a non-zero `returncode` takes: `if proc.returncode != 0:`, `if proc.returncode:`, `if proc.returncode > 0:`, or the `else` of `if proc.returncode == 0:`.

```python
# bad
proc = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, timeout=30)
if proc.returncode != 0:
    return []

# fixed
if proc.returncode != 0:
    raise GitUnavailable(proc.stderr.strip())
```

## Start-here pages

### Start here ratchet

[start-here-ratchet.md](../writing/start-here-ratchet.md). Enforces "Start here and quick reference" in [readme-and-docs.md](../../repo-standards/readme-and-docs.md): every app carries `docs/start-here.md` (numbered steps, each with a check and a fix line, closed by a "For an agent" block) and `docs/quick-reference.md`, and its README links the first instead of repeating it. It reads files only. **On once enabled.** **No per-hit marker:** a repo with nothing to install declares `exempt = "<reason>"` in the table; a missing piece anywhere else goes in the baseline, reviewed.

```toml
[start_here_ratchet]
enabled         = true
start_here      = "docs/start-here.md"       # the default
quick_reference = "docs/quick-reference.md"  # the default
readme          = "README.md"                # the default
# exempt        = "a library with nothing to install"
```

#### `pages-present`

`docs/start-here.md` or `docs/quick-reference.md` does not exist. One hit per missing page.

```text
# bad: the README is the only install guide, rebuilt from the docs by every reader
docs/
  layout.md

# fixed: copy docs/templates/start-here.md and docs/templates/quick-reference.md and fill them in
docs/
  start-here.md
  quick-reference.md
```

#### `readme-link`

The README is missing, or has no Markdown link to the start page outside a code fence (inline or reference style, an anchor is allowed, a URL is not).

```markdown
<!-- bad: the commands live in the README, so there are two places to keep current -->
## Install
Run `py -m venv .venv`, then `pip install -r requirements.txt`...

<!-- fixed: a sentence and the link -->
## Install
Step by step, with a check for each: [docs/start-here.md](docs/start-here.md).
```

#### `start-here-shape`

The start page has no `## N. Title` step, a step with no `Check:` line or no `If it fails:` line, or its last `##` section is not `## For an agent`. One hit per missing line, so a page fixes one step at a time.

```markdown
<!-- bad: the step ends at the command, and nothing closes the page -->
## 2. Start the app

    .\tray.bat

<!-- fixed -->
## 2. Start the app

    .\tray.bat

- **Check:** `/healthz` answers 200.
- **If it fails:** read `data/logs/`.

## For an agent

Work the steps in order and run each check first. Stop at every step marked **human**.
```

#### `placeholders`

Either page still holds the template's `<!-- Template: ... -->` comment or an `<ANGLE BRACKET>` placeholder (`<e.g. ...>`, or two or more capitalised words such as `<APP NAME>`).

```markdown
<!-- bad: the template was copied and not filled in -->
# Start here: install and run <APP NAME>

<!-- fixed -->
# Start here: install and run Demo
```

## Security

### Security ratchet

[security-ratchet.md](../safety/security-ratchet.md). Runs maintained scanners (ruff's bandit codes, Semgrep Community Edition with registry packs, pip-audit, gitleaks; osv-scanner and npm audit optional), reduces their reports to one keyed list, and adds the rules below for patterns no scanner ships. A finding not in the baseline fails when it is High or when the change touches its file; a new Medium or Low finding in an untouched file is listed and passes, and is not in the baseline, so a repo can pass with findings still listed; `fail_on_listed = true` (off by default, for repos at zero) fails every new finding instead, reported as `BLOCKING (fail_on_listed)`, at the cost that a scanner or advisory update can turn an unrelated change red. A listed tool that is missing, or a file one could not parse, is exit 3, never a pass. Every run prints one line per vulnerability category; `not_applicable` records why one does not apply. The registry rules and the dependency advisories are the scanners' own and are not listed here. **On once enabled**, every rule. **Except** one hit with `security-exempt: <reason>` on its line or in the comment block right above it; a marker with no reason exempts nothing. It also checks that `tests/api/security/test_security_contract.py` is filled (no `FILL:` line; each of `redirect`, `replay`, `ticket`, `prompt`, `approval`, `body` called or marked `security-contract-exempt: <control>: <reason>`): reported and passing by default; the first three fail once `require_contract = true`, the others once `require_controls` names them.

```toml
[security_ratchet]
enabled = true
tools   = ["ruff", "semgrep", "pip-audit", "gitleaks"]   # the default
```

The ruff codes it runs, the ones the static ratchet leaves out:

| Rule | Catches | Severity |
|---|---|---|
| `S104` | binding every interface; a deliberate LAN bind behind real auth takes the marker | medium |
| `S108` | a fixed path in the shared temp folder | medium |
| `S301` | a `pickle` load | high |
| `S302` | a `marshal` load | medium |
| `S323` | an unverified TLS context | high |
| `S403` | importing `pickle` | low |
| `S501` | `verify=False` on an HTTP call | high |

#### `auth-fail-open`

A function named for auth, login, verification, tokens or permissions returns `True` from an exception handler, so an error grants access. High.

```python
# bad
def check_token(token):
    try:
        return verify(token)
    except ValueError:
        return True

# fixed
def check_token(token):
    try:
        return verify(token)
    except ValueError:
        return False
```

#### `streamlit-unsafe-html`

Streamlit renders a value that is neither a literal nor `html.escape(...)` as raw HTML. Medium.

```python
# bad
st.markdown(f"<b>{name}</b>", unsafe_allow_html=True)

# fixed
st.markdown(html.escape(name), unsafe_allow_html=True)
```

#### `sql-built-from-values`

SQL built from a value with an f-string, `+`, `%` or `.format`, then executed. A `join(...)` of placeholders, names such as `placeholders` or `cols`, and a table or column name passed through `quote_identifier(...)` are left alone. High.

```python
# bad
conn.execute(f"SELECT * FROM t WHERE name = '{user}'")

# fixed
conn.execute("SELECT * FROM t WHERE name = ?", (user,))
```

#### `joblib-load-without-digest`

`joblib.load` runs code from the file it reads, in a function that never checks the file's digest. Medium.

```python
# bad
def load(path):
    return joblib.load(path)

# fixed
def load(path, digest):
    if hashlib.sha256(open(path, "rb").read()).hexdigest() != digest:
        raise ValueError(path)
    return joblib.load(path)
```

#### `ai-safety-filter-off`

A model safety filter is switched off: `HarmBlockThreshold.BLOCK_NONE` or `.OFF`, a `threshold` of `"BLOCK_NONE"` or `"OFF"`, `disable_safety_checker=True`. Medium.

```python
# bad
types.SafetySetting(category="x", threshold=types.HarmBlockThreshold.BLOCK_NONE)

# fixed
types.SafetySetting(category="x", threshold=types.HarmBlockThreshold.BLOCK_ONLY_HIGH)
```

#### `unbounded-image-decode`

Pillow's decompression-bomb limit removed, or its warning silenced. Medium.

```python
# bad
Image.MAX_IMAGE_PIXELS = None

# fixed
Image.MAX_IMAGE_PIXELS = 50_000_000
```

#### `fail-closed-auth-on-wide-bind`

An empty token or password admits every request: `if not token:` returning `True` or `call_next`. On an app that binds beyond loopback, a fresh install is open to the network. Medium.

```python
# bad
if not self.token:
    return await call_next(request)

# fixed
if not self.token:
    if is_loopback(request) and not cross_site(request):
        return await call_next(request)
    return refuse()
```

#### `path-route-local-only`

A route opens, lists or creates a path the request names, with no `require_local` first. A name inside `path_inside(...)`, or of which only the last part or the extension is used, is left alone. Medium.

```python
# bad
@router.post("/api/sessions")
async def create_session(body: NewSession):
    root = Path(body.root)

# fixed
@router.post("/api/sessions", dependencies=[Depends(require_local)])
async def create_session(body: NewSession):
    root = Path(body.root)
```

#### `public-listener-headers`

A header layer sets a frame policy (`X-Frame-Options` or `frame-ancestors`) but not `X-Content-Type-Options` and `Referrer-Policy` in the same file. Medium.

```python
# bad
HEADERS = {"X-Frame-Options": "DENY"}

# fixed
HEADERS = {"X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}
```

#### `html-sink-escaped`

JavaScript puts a value into HTML (`innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, a library's `.html()`) without `esc(...)`. Medium.

```javascript
// bad
el.innerHTML = `<b>${name}</b>`;

// fixed
el.innerHTML = `<b>${esc(name)}</b>`;
```

#### `bearer-tier-exec-route`

A write route stores something that later runs (a command, a script, a scan root, an agent permission mode) with no step-up. Medium.

```python
# bad
@router.post("/api/jobs")
async def create_job(body: JobIn):
    return store.add(body.name, body.script_body)

# fixed
@router.post("/api/jobs", dependencies=[Depends(require_passkey)])
async def create_job(body: JobIn):
    return store.add(body.name, body.script_body)
```

#### `credential-mgmt-step-up`

A route changes a password or mints a token on the bearer alone. Medium.

```python
# bad
@router.post("/api/security/password")
async def set_password(body: PasswordIn):
    save(body.new_password)

# fixed
@router.post("/api/security/password")
async def set_password(body: PasswordIn):
    if not verify_password(body.current_password):
        raise HTTPException(403)
    save(body.new_password)
```

#### `hmac-empty-key`

An HMAC is computed with a key never checked for being empty; under an empty key anyone can sign. Medium.

```python
# bad
return hmac.new(secret.encode(), body, "sha256").hexdigest()

# fixed
if not secret:
    return None
return hmac.new(secret.encode(), body, "sha256").hexdigest()
```

#### `ws-route-gate`

A WebSocket route accepts and talks with no gate before the first send or receive; HTTP middleware never sees the handshake. Medium.

```python
# bad
@router.websocket("/ws")
async def screen_socket(websocket):
    await websocket.accept()

# fixed
@router.websocket("/ws")
async def screen_socket(websocket):
    if not await ws_terminal_gate(websocket):
        return
    await websocket.accept()
```

#### `loopback-csrf`

A request from this PC's address is admitted with no origin check, so another site's page in this PC's browser can write as this PC. Medium.

```python
# bad
if request.client.host in LOOPBACK:
    return True

# fixed
if request.client.host in LOOPBACK:
    if request.method not in SAFE and from_another_site(request):
        return False
    return True
```

#### `security-headers`

A module builds a FastAPI or Starlette app and adds no security-header layer. Medium.

```python
# bad
app = FastAPI(title="demo")

# fixed
app = FastAPI(title="demo")
app.add_middleware(SecurityHeadersMiddleware)
```

#### `credential-from-url-query`

A credential (a token, password, secret, API key or signature) is read from the URL's query string: `query_params`, Flask's `args`, `parse_qs`, a name bound to one of those in the same function, a name that says it holds the query mapping (`query_params`, `qs`, `query` and the like, often a parameter the request's query was passed in as), a FastAPI `Query(...)` parameter, or a plain parameter of a socket route, which FastAPI fills from the query string. The URL leaks into logs, history and `Referer` and the credential stays reusable. A `ticket` is not reported: a short-lived single-use ticket is the fix. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
@router.websocket("/ws")
async def term(websocket: WebSocket, token: str = ""):
    ...

# fixed: the page mints a single-use ticket over an authenticated request first
@router.websocket("/ws")
async def term(websocket: WebSocket, ticket: str = ""):
    if not tickets.redeem(ticket):
        return
```

#### `outbound-http-without-safe-helper`

A `requests`, `httpx`, `aiohttp` or `urllib` call, a call on a `requests.Session`, `httpx.Client` / `AsyncClient` or `aiohttp.ClientSession`, or the vendored `pooled_request` fetches a URL that is not a string literal or an UPPER_CASE module constant, outside the vendored `safe_outbound` helper. A caller, a stored setting or a parsed message can then point it at this PC, the LAN or a cloud metadata address, directly or through a redirect. A session or client counts when it is made in the same scope or a `with` block, is a parameter typed as one, or has a name ending in `session` or `http_client` (`self._session`); one with any other name is not read. Medium. **Except** `security-exempt: <reason>` for a destination the owner configured (a loopback sibling, a LAN device, a fixed API host).

```python
# bad
requests.get(body.callback_url, timeout=5)

# fixed
safe_outbound.fetch(body.callback_url)
```

#### `browser-opens-unchecked-url`

An automated browser opens a URL that is not a constant (`page.goto`, a web driver's `get`), so a caller, a stored setting or scraped text can point it at this PC, the LAN or a cloud metadata address. A constant origin followed by `/`, and a `.as_uri()` file, are left alone. Medium. **Except** `security-exempt: <reason>` for a URL the owner configured.

```python
# bad
page.goto(link)

# fixed
safe_outbound.check_url(link)
page.goto(link)
```

#### `tls-verify-off`

Certificate or host name checks are switched off: `.verify = False` on an HTTP session, `CERT_NONE`, `check_hostname = False`, or `NODE_TLS_REJECT_UNAUTHORIZED` set to `"0"` for a child process. High. **Except** `security-exempt: <reason>` for this PC's own self-signed certificate.

```python
# bad
session.verify = False

# fixed
session.verify = "private-ca.pem"
```

#### `node-tls-verify-off`

The same in JavaScript or TypeScript: `rejectUnauthorized: false`, or `NODE_TLS_REJECT_UNAUTHORIZED` set to `0`. High. **Except** `security-exempt: <reason>`.

```js
// bad
new https.Agent({ rejectUnauthorized: false });

// fixed
new https.Agent({ ca: privateCa });
```

#### `browser-ignores-tls-errors`

An automated browser context accepts any certificate, for every site it opens. A computed value is left alone. Medium. **Except** `security-exempt: <reason>` for a context that only opens this PC.

```python
# bad
browser.new_context(ignore_https_errors=True)

# fixed
browser.new_context()  # the private CA is trusted on the machine
```

#### `node-browser-ignores-tls-errors`

The same in JavaScript or TypeScript. Medium. **Except** `security-exempt: <reason>`.

```js
// bad
await browser.newContext({ ignoreHTTPSErrors: true });

// fixed
await browser.newContext();
```

#### `http-client-patched-globally`

A method of the HTTP library itself is replaced, so every request in the process takes the new path, other modules' included. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
requests.Session.request = patched

# fixed
class RetrySession(requests.Session):
    def request(self, *args, **kwargs):
        ...
```

#### `credential-sent-in-url-query`

An outbound call puts a credential in the query string, in `params=` or an f-string URL, where every log on the way keeps it. Paging and CSRF tokens are left alone. Medium. **Except** `security-exempt: <reason>` for an API that takes it no other way.

```python
# bad
session.get(API, params={"api_key": key})

# fixed
session.get(API, headers={"Authorization": f"Bearer {key}"})
```

#### `cloudpickle-load`

`cloudpickle.load` and `loads` run code from the bytes they read. High. **Except** `security-exempt: <reason>`.

```python
# bad
state = cloudpickle.loads(raw)

# fixed
state = json.loads(raw)
```

#### `torch-load-without-weights-only`

`torch.load` without `weights_only=True` can run code from the file, depending on the installed version. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
torch.load(path)

# fixed
torch.load(path, weights_only=True)
```

#### `numpy-allow-pickle`

A NumPy file loaded with `allow_pickle=True` can run code. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
np.load(path, allow_pickle=True)

# fixed
np.load(path)
```

#### `model-trusts-remote-code`

`trust_remote_code=True` runs Python from the model's or dataset's repository. Medium. **Except** `security-exempt: <reason>` with the reviewed commit pinned in `revision=`.

```python
# bad
AutoModel.from_pretrained(name, trust_remote_code=True)

# fixed
AutoModel.from_pretrained(name)
```

#### `streamlit-xsrf-off`

A `.streamlit/config.toml` switches cross-site request protection off, so a page from another site can act as the signed-in user. High. **Except** `security-exempt: <reason>` in a comment on or above the line.

```toml
# bad
[server]
enableXsrfProtection = false

# fixed: the line is gone; protection is on by default
[server]
headless = true
```

#### `streamlit-cors-off`

A `.streamlit/config.toml` lets any site read the app's answers. Medium. **Except** `security-exempt: <reason>`.

```toml
# bad
[server]
enableCORS = false

# fixed
[server]
corsAllowedOrigins = ["https://app.example.invalid"]
```

#### `streamlit-launcher-xsrf-off`

A launcher starts Streamlit with cross-site request protection off. High. **Except** `security-exempt: <reason>`.

```bat
rem bad
.venv\Scripts\python.exe -m streamlit run app.py --server.enableXsrfProtection false

rem fixed
.venv\Scripts\python.exe -m streamlit run app.py
```

#### `streamlit-launcher-cors-off`

A launcher starts Streamlit so that any site can read the app's answers. Medium. **Except** `security-exempt: <reason>`.

```bat
rem bad
.venv\Scripts\python.exe -m streamlit run app.py --server.enableCORS false

rem fixed
.venv\Scripts\python.exe -m streamlit run app.py
```

#### `streamlit-wildcard-address`

A `.streamlit/config.toml` binds every interface (`0.0.0.0`, `::`, `*`). An `address` that is not set is not reported. Medium. **Except** `security-exempt: <reason>` for an app behind a sign-in.

```toml
# bad
[server]
address = "0.0.0.0"

# fixed
[server]
address = "127.0.0.1"
```

#### `access-by-forwarded-address`

An access decision reads the caller's address from a header the caller writes (`X-Forwarded-For`, `X-Real-IP`...). So does an answer of trust decided by whether such a header is there. Logging it is left alone. Medium. **Except** `security-exempt: <reason>` when a proxy the app names always overwrites the header.

```python
# bad
if request.headers.get("X-Forwarded-For") == "127.0.0.1":
    return allow()

# fixed
if request.client.host == "127.0.0.1":
    return allow()
```

#### `streamlit-privileged-action-no-auth`

A Streamlit button whose label names a change, or a function that changes an issue record, has no guard before it. Medium. **Except** `security-exempt: <reason>` for an app only this PC reaches.

```python
# bad
if st.button("Delete all rows"):
    wipe()

# fixed
require_owner()
if st.button("Delete all rows"):
    wipe()
```

#### `issue-edit-owner-field-authorizes`

A name the caller typed or sent (owner, editor, approver), or an edit mode a getter returns, decides whether the action is allowed. High. **Except** `security-exempt: <reason>`.

```python
# bad
if st.text_input("Editor name") == issue.owner:
    store()

# fixed
if st.user.email == issue.owner:
    store()
```

#### `remote-caller-process-action`

A value from a request or a page field becomes a program or one of its arguments. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
subprocess.run(["tool", payload["option"]], timeout=60)

# fixed
subprocess.run(["tool", OPTIONS[payload["option"]]], timeout=60)
```

#### `login-process-unbounded`

A sign-in or credential command waits for a person with no time limit. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
subprocess.run(["gcloud", "auth", "login"], check=True)

# fixed
subprocess.run(["gcloud", "auth", "login"], check=True, timeout=300)
```

#### `ws-origin-unchecked`

A WebSocket route accepts the connection and no code in it names the `Origin`, so a page from another site can open the socket with the user's cookies. Medium. **Except** `security-exempt: <reason>` when the gate it calls refuses other origins.

```python
# bad
@router.websocket("/feed")
async def feed(websocket: WebSocket):
    await websocket.accept()

# fixed
@router.websocket("/feed")
async def feed(websocket: WebSocket):
    if not same_origin(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept()
```

#### `sql-variable-built-from-values`

`sql-built-from-values` for a statement built in a variable first and executed later in the same function, or sent to a cloud client's `query`. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
sql = f"SELECT * FROM t WHERE name = '{user}'"
conn.execute(sql)

# fixed
sql = "SELECT * FROM t WHERE name = ?"
conn.execute(sql, (user,))
```

#### `shell-command-from-data`

A shell (`bash -c`, `powershell -Command`, `cmd /c`) runs a command string that is not a constant, so text in it can add a command. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
subprocess.run(["bash", "-c", f"ls {name}"])

# fixed
subprocess.run(["ls", "--", name])
```

#### `dynamic-import-of-variable`

A module is imported by a name that is not a constant, or a module file is run from a path that is not built from `__file__` or a constant, so whoever sets it picks the code that runs. A table entry, a name checked with `in` first and a module of the code's own package are left alone. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
importlib.import_module(name)

# fixed
importlib.import_module(PLUGINS[name])
```

#### `asyncio-shell-command-from-data`

A shell runs a command string that is not a constant. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
await asyncio.create_subprocess_shell(f"convert {name}")

# fixed
await asyncio.create_subprocess_exec("convert", name)
```

#### `sql-script-content-executed`

SQL read from a file the code does not name is executed. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
conn.execute(Path(chosen).read_text())

# fixed
conn.execute(SCRIPTS[chosen].read_text())
```

#### `config-model-accepts-unknown-keys`

A pydantic settings model drops a key it does not know, so a misspelled security setting keeps its default without a word. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
class ServerConfig(BaseModel):
    port: int = 0

# fixed
class ServerConfig(BaseModel, extra="forbid"):
    port: int = 0
```

#### `getattr-dispatch-from-input`

A name from a request, a parsed message or the command line picks the method to call through `getattr`. A name checked with `in` first, or behind a fixed prefix, is left alone. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
getattr(service, action)()

# fixed
ACTIONS[action]()
```

#### `archive-extracted-without-helper`

`extractall` or `shutil.unpack_archive` unpacks an archive outside the vendored `safe_paths.extract_archive`. A member can name a place outside the folder, be a link, or unpack to any size. pandas' `.str.extractall` is left alone. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
archive.extractall(dest)

# fixed
extract_archive(source, dest)
```

#### `uploaded-filename-as-path`

The file name a client sent (an upload, a mail part, a Streamlit upload) becomes part of a path. Keeping only its last part or its extension is left alone. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
(INBOX / upload.filename).write_bytes(data)

# fixed
path_inside(INBOX, upload.filename).write_bytes(data)
```

#### `cross-helper-path-flow`

A path from a page field is read, written, moved or deleted in another function than the one that got it, or a path from a setting is written, moved or deleted there. Medium. **Except** `security-exempt: <reason>` for a folder only the owner can set.

```python
# bad
def clear(folder):
    shutil.rmtree(folder)

clear(settings.export_dir)

# fixed
clear(path_inside(ROOT, settings.export_dir))
```

#### `recursive-delete-of-request-path`

`shutil.rmtree` or `os.removedirs` on a path that comes from a request: a route parameter, the query, the body. A recursive delete of any other path is not reported. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
@router.delete("/projects/{name}")
def drop(name: str):
    shutil.rmtree(PROJECTS / name)

# fixed
@router.delete("/projects/{name}")
def drop(name: str):
    shutil.rmtree(path_inside(PROJECTS, name))
```

#### `url-derived-filename-as-path`

The last part of a URL is used as a file name. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
target = folder / url.split("/")[-1]

# fixed
target = folder / safe_filename(url)  # src.safe_files.safe_paths
```

#### `configured-ui-path-to-filesystem-sink`

A path from a page field or an editable setting (`config["output_dir"]`, `settings.export_dir`) is created, written, moved or deleted. Medium. **Except** `security-exempt: <reason>` for a folder only the owner can set.

```python
# bad
shutil.rmtree(config["output_dir"])

# fixed
shutil.rmtree(path_inside(ROOT, config["output_dir"]))
```

#### `path-resolution-without-approved-root`

Such a path is joined to a folder or resolved, and nothing checks that it stays inside. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
full = Path(config["output_dir"]).resolve()

# fixed
full = path_inside(ROOT, config["output_dir"])
```

#### `requirement-without-version`

A line of a requirements file names a package and no version. A lower bound (`>=`) counts as a version. Medium. **Except** `security-exempt: <reason>`.

```text
# bad
requests

# fixed
requests>=2.31.0
```

#### `requirement-from-repository`

A line of a requirements file installs from a repository, or from a repository's source archive, at anything but a full commit hash. A release file (a wheel URL) is left alone. Medium. **Except** `security-exempt: <reason>`.

```text
# bad
helper @ git+https://git.example.invalid/team/helper.git@main

# fixed
helper @ git+https://git.example.invalid/team/helper.git@0123456789abcdef0123456789abcdef01234567
```

#### `download-without-digest`

A program, archive or model is downloaded to disk and nothing in the function checks a digest. `urlretrieve` always counts; another client counts when the URL names such a file, or the function is named `download` or `install_*`. A page, a photo or an API answer is left alone. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
urllib.request.urlretrieve(TOOL_URL, dest)

# fixed
download_verified(TOOL_URL, dest, sha256=TOOL_SHA256)
```

#### `generated-remote-resource-integrity`

Code writes a script or a style sheet from another site into a page with no `integrity`. A frame or an image cannot carry one and is left alone. Medium. **Except** `security-exempt: <reason>`.

```javascript
// bad
tag.src = 'https://cdn.example.com/chart.js';

// fixed
tag.src = '/static/chart.js';
```

#### `csv-write-without-safe-export`

`csv.writer` or `csv.DictWriter` writes text that a spreadsheet can run as a formula. Medium. **Except** `security-exempt: <reason>` for a file only programs read.

```python
# bad
csv.writer(stream).writerows(rows)

# fixed
safe_csv_writer(stream).writerows(rows)
```

#### `frame-export-without-safe-export`

`to_csv`, `to_excel`, `write_csv` or `write_excel` on a frame that did not go through `safe_frame`. Medium. **Except** `security-exempt: <reason>` for a file only programs read.

```python
# bad
frame.to_csv(path)

# fixed
safe_frame(frame).to_csv(path)
```

#### `worksheet-write-without-safe-export`

A value is written to an openpyxl or XlsxWriter cell outside `safe_cell` and `safe_row`. A literal is left alone, a formula the code means to write included. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
sheet.append(row)

# fixed
sheet.append(safe_row(row))
```

#### `cloud-credential-literal`

An AWS access key, secret key or session token is written in the code and given to a call. An empty value and one that says it is made up are left alone. High. **Except** `security-exempt: <reason>`.

```python
# bad
boto3.client("s3", aws_secret_access_key="<the key itself>")

# fixed
boto3.client("s3")  # the environment, a profile or the machine's role gives the credentials
```

#### `secret-in-log`

A password, token or key, or text built from one, or a model's whole reply, is passed to a log call. Its length, a comparison or `masked(...)` is left alone. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
logger.info("signed in with %s", token)

# fixed
logger.info("signed in, token %s", masked(token))
```

#### `exception-text-in-server-error`

The text of an exception is sent to the caller in a 5xx answer, returned as a dict's `error` or `detail`, or shown on a page. A 4xx answer is never reported. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
raise HTTPException(status_code=500, detail=str(exc))

# fixed
raise HTTPException(status_code=500, detail=error_reply(exc, "The list could not be read", logger))
```

#### `raw-query-print-log-export`

The text of an SQL statement is printed, logged, shown or written to a file. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
logger.info("running %s", sql)

# fixed
logger.info("running %s: %d rows", query_name, rows)
```

#### `live-looking-fixture-token`

Saved markup or a sample, under `tests/` too, holds what looks like a real session or CSRF token; the value itself has to say it is made up. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
"csrf_token": "<24 characters or more, with a digit or mixed case>"

# fixed
"csrf_token": "SYNTHETIC-CSRF-TOKEN-0000000001"
```

#### `html-built-from-unescaped-value`

An HTML page, `Markup` or HTML mail body is built from a value that is not escaped. A call and a name that says it holds markup are left alone. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
HTMLResponse(f"<h1>{name}</h1>")

# fixed
HTMLResponse(f"<h1>{escape_html(name)}</h1>")
```

#### `html-link-without-scheme-check`

The target of an `<a>` in a Python or script string is a value whose scheme nothing checks. Escaping it is not enough: `javascript:` passes. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
link = f'<a href="{html.escape(url)}">open</a>'

# fixed
link = f'<a href="{safe_url(url)}">open</a>'
```

#### `dom-link-without-scheme-check`

A page script sets a link's `href` to a value whose scheme nothing checks. Medium. **Except** `security-exempt: <reason>`.

```js
// bad
link.href = item.url;

// fixed
link.href = safeUrl(item.url);
```

#### `blank-target-without-rel`

A tag opens a new tab and its `rel` has neither `noopener` nor `noreferrer`. Medium. **Except** `security-exempt: <reason>`.

```html
<!-- bad -->
<a href="/help" target="_blank">Help</a>

<!-- fixed -->
<a href="/help" target="_blank" rel="noopener noreferrer">Help</a>
```

#### `dom-blank-target-without-rel`

A page script makes a link open a new tab and does not set its `rel`. Medium. **Except** `security-exempt: <reason>`.

```js
// bad
link.target = '_blank';

// fixed
link.target = '_blank';
link.rel = 'noopener noreferrer';
```

#### `model-reply-run-as-code`

A model's reply reaches `eval`, `exec`, a shell command or the text of an SQL statement. High. **Except** `security-exempt: <reason>`.

```python
# bad
conn.execute(reply.content[0].text)

# fixed
conn.execute(QUERIES[reply.content[0].text])
```

#### `model-reply-in-subprocess`

A model's reply becomes a program or one of its arguments. Medium. **Except** `security-exempt: <reason>` for one argument that cannot be read as an option.

```python
# bad
subprocess.run(["git", "checkout", reply.output_text], check=True)

# fixed
subprocess.run(COMMANDS[reply.output_text], check=True)
```

#### `untrusted-text-concatenated-in-model-prompt`

Text from outside (a transcript, a page, a document, a parameter named `text`) is joined into the same string as the instructions. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
prompt = f"Summarise this:\n{transcript}"
ask_model(prompt)

# fixed
ask_model(system="Summarise the text.", messages=[{"role": "user", "content": transcript}])
```

#### `request-body-read-without-limit`

A request body is read whole and nothing before the read names a limit. Medium. **Except** `security-exempt: <reason>` when a layer in front of every route refuses the size.

```python
# bad
body = await request.body()

# fixed
body = await limited_body(request, MAX_BODY_BYTES)  # src.safe_files.safe_body; limited_json for JSON
```

#### `upload-read-without-limit`

An uploaded file is read or copied whole with no limit. Medium. **Except** `security-exempt: <reason>`.

```python
# bad
data = await file.read()

# fixed
data = await limited_upload(file, MAX_UPLOAD_BYTES)  # src.safe_files.safe_body
```

#### `decompression-without-limit`

Compressed data is unpacked whole with no largest size. Medium. **Except** `security-exempt: <reason>` for data the app wrote itself.

```python
# bad
text = gzip.decompress(data)

# fixed
unpacker = zlib.decompressobj(wbits=31)
text = unpacker.decompress(data, MAX_BYTES)
if unpacker.unconsumed_tail:
    raise ValueError("too large")
```

## Untracking a file

### Untrack pull ratchet

[untrack-pull-ratchet.md](../safety/untrack-pull-ratchet.md). Enforces the two-release rule: a branch that stops tracking a file its ignore rules ignore must be pullable by the Pull already deployed on the target. It replays the untrack against the target's own `pull_update` in a throwaway folder. **No baseline and no per-hit marker:** an untrack is a one-off event, fixed by splitting the change.

```toml
[untrack_pull_ratchet]
enabled = true
```

#### `untrack-not-pullable`

The Pull at the merge base (`src/self_update.py`, else `src/self_restart.py`) refuses, fails, keeps a file aside or loses one when it meets the branch's untrack.

```text
# bad: one change stops tracking the generated page while machines still run a Pull that refuses it
git rm --cached docs/ux-surface-map.md && echo docs/ux-surface-map.md >> .gitignore

# fixed: first land a Pull that keeps the live file (self_restart at dcfcefa or later) on every machine,
# then merge the same untrack in a second change
```

## Test value

### Test value ratchet

`scripts/test_value_ratchet.py`, off by default. Unlike every ratchet above it reads the results of a test run, so it runs after the tests, on the run the `unit_ledger.py` wrapper recorded; `run_ratchets.py` does not run it. A unit is a check function or a test file (a pytest module). Its siblings, the run ledger, the probe, the pytest reporter and the weekly burst, and the gate wiring: [test-value-ratchet.md](../testing/test-value-ratchet.md).

#### `new-test-value`

A unit new in the diff (missing from the baseline at the merge base) with no red-before-fix record, no covered source line the weekly coverage map lacks, no sole kill on a mutant of a line the diff touches, and no marker. A missing or stale map is exit 3, never a pass.

```python
# bad: re-runs lines other tests already cover, never seen failing
def test_total_again():
    assert total([1, 2]) == 3

# fixed: seen red on the pre-fix tree (a ledger row), or excepted with its reason
# test-value-exempt: pins the rounding the invoice footer prints
def test_total_rounds_half_up():
    assert total([0.125]) == 0.13
```

#### `spawn-budget`

A unit whose process spawns in this run rise above its baseline entry, or a unit with no entry. Spawns stand in for cost because they do not flake under load.

```text
bad:   tests/test_cli.py: 14 spawns, above its baseline of 9
fixed: call the CLI's main() in-process and keep one real spawn for the wiring
```

#### `flake-ledger`

More open flakes than the baseline's `flake_count`, or one open past `flake_max_age_days`. A flake is a unit that passed and failed on one tree hash; it closes after `flake_clear_runs` passes in a row, or, once its cause is fixed, on one pass after a commit carrying a `Flake-Fixed: <unit>` trailer.

```text
bad:   tests/test_poll.py: open flake since 2026-01-02 (20 days), past the 14-day cap
fixed: remove the timing dependence (a fake clock) in a commit with the trailer `Flake-Fixed: tests/test_poll.py`; the next gate pass closes it
```

#### `hermetic`

Weekly only. A unit red in the fresh-clone gate leg of the burst but green in the checkout, not listed in the baseline's `hermetic` list.

```text
bad:   tests/test_paths.py: red in a fresh clone, green in the primary checkout (it reads a gitignored file)
fixed: build the file the test needs in a temporary folder
```

## Exceptions and burn-down

A hit has five possible fates. Pick the narrowest.

| Fate | Use it when | Visible in review as |
|---|---|---|
| **Fix it** | The rule is right and the fix is small. The default. | the code change |
| **A reasoned marker** (`# <rule>-exempt: <reason>`, or `# noqa: <code>` for the static ratchet) | This one call or control is a deliberate exception, and the reason belongs next to it. A marker with no reason, or for another rule, exempts nothing. | a comment at the call |
| **A setting** (`allow`, `allow_refs`, `safe_calls`, `entry_decorators`, `builders`, `extra_roots`, `extra_root_files`) | A whole class of thing is legitimate in this repository: a function a framework calls, an intentional link, a folder the shape does not list. | a line in `.fleet.toml` |
| **`exclude`** | Generated or third-party code the repository does not own. Excluded files are never scanned, so it also hides future hits; keep the glob narrow. A vendor-verbatim copy listed in `[vendored]` is excluded for you. | a glob in `.fleet.toml` |
| **The baseline** | Existing debt that cannot be fixed in this change. | added lines in a `.ratchets/<name>.json` |

Which ratchets take which:

| Ratchet | Per-hit marker | Settings that except |
|---|---|---|
| static | `# noqa: <code>` | `exclude`, `ruff_rules` |
| comment | none | `include`, `exclude`; `extra_history_patterns` widens the history rule |
| docs | none | `include`, `exclude`, `allow_refs` |
| structure | none | `exclude`, `asset_folders`, `switch_on`, `layers`, `extra_roots`, `extra_root_files` |
| instruction | none | `skill_dirs`, `extra_files` widen the scope; no exclusion |
| doc references | none | `include`, `exclude`, `allow_refs` |
| dead code | none | `include`, `exclude`, `allow`, `entry_decorators` |
| conventions | `# <rule>-exempt: <reason>` | `exclude`, `print_paths` |
| runtime write | `# runtime-write-exempt: <reason>` | `exclude`, `safe_calls`, `code_folders` |
| usage track | `<rule>-exempt: <reason>` | `exclude`, `paths`, `builders` |
| ux surface | `<rule>-exempt: <reason>` | `exclude`, `paths`, `rules` |
| design lint | `<contract>-exempt: <reason>` for an opt-in contract or a `streamlit-*` rule; else `[[design.accepted]]`, `[vendored_forks]` | `switch_on` |
| windows only | `windows-only-exempt: <reason>` | `exclude`, `test_paths`, `rules` |
| probe fake | `probe-fake-exempt: <reason>` in the probe module | `probes`, `platforms`, `test_paths` |
| port host | `port-host-exempt: <reason>` | `resolvers`, `exclude`, `include_tests`, `rules` |
| install standard | none: the baseline names a piece that is missing on purpose | `playbook` |
| clean tree | none: the baseline names a path that must stay | `smoke`, `ready_path`, `timeout_s`, `settle_s`, `data_dir_env` |
| personal data | `<rule>-exempt: <reason>` | `exclude`, `rules` |
| glossary | `glossary-exempt: <reason>` (avoided words only) | `exclude`, `fleet_glossary`, `glossary` |
| unknown state | `<rule>-exempt: <reason>` | `include`, `exclude` |
| security | `security-exempt: <reason>` | `exclude`, `tools`, `ruff_rules`, `severity` |
| untrack pull | none: split the change | `module`, `base` |
| test value | `test-value-exempt: <reason>` (new units only) | `unit_roots` |

**A baseline is a ledger to burn to zero, never a permanent allowance.** It records debt, not approval:

- When a counted hit disappears, the check still passes and prints a hint. Run `--update-baseline` and commit the smaller file. The baseline only ever shrinks on its own.
- A new hit that must stay needs `--update-baseline --allow-additions`, which shows up in review as added lines. Re-baselining just to get green is the one thing a ratchet exists to stop; say so in the pull request when you do it.
- A burn-down is a series of small changes that each shrink the file: fix a group of hits, run `--update-baseline`, commit. Several rules also have an automatic fix (`ruff check --select I001 --fix` clears the import-order baseline in one pass).
- Moving or renaming a file with baselined hits reads as a new file with new hits, so resolve it with `--allow-additions` in that one change, or fix the hits first.

## Adoption order

[adopting-ratchets.md](adopting-ratchets.md) has the steps and the prerequisites table, and `scripts/tools/adopt_ratchets.py` does them. A sensible order: start with the set that is Python only and needs no choices (comment, docs, structure, instruction, doc references, dead code, runtime write), then add static once `ruff` is installed, then conventions and usage track by choosing the rules that match the repository, ux surface once the web app has its surface map, design lint in any fleet web app, request budget (every rule on, no choices) in any repo, web code or not, windows only in any repo the Mac nightly tests, probe fake in any of those whose code probes processes, ports or listeners, and port host once the repo has a config resolver to list, then clean tree once it has a disposable start smoke to declare, install standard in any app that ships `setup.bat`, personal data in any repo other people will read, glossary in any fleet repo once the fleet glossary is vendored, unknown state in any repo with Python code (no choices), security once its scanners are installed on every machine that runs the gate, and untrack pull (no baseline, no choices) in any app that vendors the in-app Pull. Run `--init` on each, review the baseline, and burn it down in later changes.
