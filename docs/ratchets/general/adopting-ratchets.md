# Adopting the gate ratchets in any repo

The one entry point for bringing this scaffold's baseline-and-ratchet gate stages into a repository that is not part of the owner's fleet: a work repo, a fresh clone, any machine. You need nothing private, only this public repository.

A repo that pins the ratchets as a package, a new one or a migration, follows the [adoption guide](../../repo-standards/adoption-guide.md) instead.

A ratchet measures one kind of debt (issue references in comments, oversized files, writes into code folders...), records today's count in a committed baseline file, and fails the gate only when the count **rises**. Existing debt never blocks work; it just cannot grow. Each script is a single file (plus named sibling modules), Python standard library only, and does nothing until the repo opts in.

## Prerequisites

| Need | For | Without it |
|---|---|---|
| Python 3.11 or newer | every ratchet (`tomllib`) | the scripts do not start |
| `git`, target is a git work tree | every ratchet reads its file list from `git ls-files` | exit 3, not confirmed |
| `ruff` installed for the same Python | the static ratchet only | static is not adopted |
| Node with `npx` and network on first use | the static ratchet's duplicate check only | set `duplicates = false`; the check reports OFF |
| The scanners the security ratchet lists in `tools` (`ruff` in the repo's environment; `semgrep` and `pip-audit` as isolated tools on `PATH`; a gitleaks binary on `PATH`) and network for the Semgrep registry and the advisory databases | the security ratchet only | leave the tool out of `tools`; a listed tool that is missing is exit 3 |

Nothing else: no fleet tooling, no private skill, no configuration repository.

## The ratchets

Listed in gate stage order, the order `scripts/run_ratchets.py` runs them. Every path in this page is the one in the adopting repo, flat in `scripts/`; the scaffold keeps the same files in `scripts/ratchets/`. **Siblings** are modules the script loads from its own folder, or from a folder under it where the table shows one; copy them with it, at the same relative path, or it exits 3. Every script also loads `ratchet_baseline.py`, which keeps its baseline in `.ratchets/`; the table leaves it out of each row. **Start** marks the recommended first set: Python only, nothing to choose, and the default of `adopt_ratchets.py`.

| Ratchet | Script and siblings | Extra prerequisites | Cost | Start | Reference |
|---|---|---|---|---|---|
| static | `static_ratchet.py` | ruff; Node for duplicates | slow first run (downloads jscpd) | | [static-ratchet.md](../code/static-ratchet.md) |
| comment | `comment_ratchet.py` | - | fast | yes | [comment-ratchet.md](../code/comment-ratchet.md) |
| docs | `docs_ratchet.py` | - | fast | yes | [docs-ratchet.md](../writing/docs-ratchet.md) |
| structure | `structure_ratchet.py`, `structure_layout.py`, `structure_band.py`, `structure_folders.py` | - | fast | yes | [structure-ratchet.md](../code/structure-ratchet.md) |
| instruction | `instruction_ratchet.py`, `instruction_frontmatter.py`, `instruction_repeats.py` | - | fast | yes | [instruction-ratchet.md](../writing/instruction-ratchet.md) |
| doc refs | `doc_refs_ratchet.py`, `doc_refs/doc_refs_trees.py` | - | fast | yes | [doc-refs-ratchet.md](../writing/doc-refs-ratchet.md) |
| dead code | `dead_code_ratchet.py` | - | fast | yes | [dead-code-ratchet.md](../code/dead-code-ratchet.md) |
| conventions | `conventions_ratchet.py`, `conventions_readers.py`, `conventions_state.py`, `conventions_hub.py` | choose `rules` | fast | | [conventions-ratchet.md](../code/conventions-ratchet.md) |
| runtime write | `runtime_write_ratchet.py`, `runtime_write_resolve.py` | a test command, for the probe | fast | yes | [runtime-write-ratchet.md](../safety/runtime-write-ratchet.md) |
| usage track | `usage_track_ratchet.py`, `usage_track_scan.py` | a web UI; choose `rules` | fast | | [usage-track-ratchet.md](../web/usage-track-ratchet.md) |
| ux surface | `ux_surface_ratchet.py`, `usage_track_scan.py`, `ux_surface_map.py`, `web/ux_surface_*.py` | a web UI and its `docs/ux-surfaces.yaml` | fast | | [ux-surface-ratchet.md](../web/ux-surface-ratchet.md) |
| design lint | `design_lint_ratchet.py`, `web/design_lint_rows.py`, `web/design_lint_buttons.py`, `web/design_lint_states.py`, `web/design_lint_streamlit.py` | web: a fleet machine (`fleet-config`'s `design_lint`, the design spec) and a repo whose `## UX surface` applies; Streamlit: the app's folders in `streamlit` | fast | | [design-lint-ratchet.md](../web/design-lint-ratchet.md) |
| request budget | `request_budget_ratchet.py`, `request_budget_scan.py` | - | fast | | [request-budget-ratchet.md](../web/request-budget-ratchet.md) |
| windows only | `windows_only_ratchet.py` | tests marked `windows_only` for the Mac nightly | fast | | [windows-only-ratchet.md](../testing/windows-only-ratchet.md) |
| probe fake | `probe_fake_ratchet.py` | the probe modules listed in `probes`; `base_ref` fetched | fast | | [probe-fake-ratchet.md](../testing/probe-fake-ratchet.md) |
| port host | `port_host_ratchet.py` | list the config resolver in `resolvers` | fast | | [port-host-ratchet.md](../machine/port-host-ratchet.md) |
| install standard | `install_standard_ratchet.py` | the scaffold installer and a `docs/install.md` playbook | fast | | [install-standard-ratchet.md](../machine/install-standard-ratchet.md) |
| clean tree | `clean_tree_ratchet.py` | a disposable start smoke declared in `smoke` | slow (one app boot) | | [clean-tree-ratchet.md](../machine/clean-tree-ratchet.md) |
| personal data | `personal_data_ratchet.py` | a machine-local term list, or narrow `rules` | fast | | [personal-data-ratchet.md](../safety/personal-data-ratchet.md) |
| glossary | `glossary_ratchet.py` | the vendored fleet glossary (`fleet_glossary`) | fast | | [glossary-ratchet.md](../writing/glossary-ratchet.md) |
| unknown state | `unknown_state_ratchet.py` | nothing | fast | | [unknown-state-ratchet.md](../safety/unknown-state-ratchet.md) |
| start here | `start_here_ratchet.py` | `docs/start-here.md`, `docs/quick-reference.md` and a README link, or `exempt` | fast | | [start-here-ratchet.md](../writing/start-here-ratchet.md) |
| security | `security_ratchet.py`, `security_rules/` (the Semgrep rules, one file per category, and three modules), plus `src/safe_outbound.py`, `src/webhook_replay.py`, `src/safe_files/` and `tests/api/security/` contract tests | the scanners listed in `tools` | seconds to a minute on a change; minutes on a full run (Semgrep and pip-audit), which a [daily job](../safety/security-ratchet.md#what-a-run-reads) runs | | [security-ratchet.md](../safety/security-ratchet.md) |
| untrack pull | `untrack_pull_ratchet.py` (no baseline) | an in-app Pull (`src/self_update.py` or `src/self_restart.py`), else it passes; the target branch fetched | fast (seconds, only when the branch untracks a file) | | [untrack-pull-ratchet.md](../safety/untrack-pull-ratchet.md) |

The temp leak guard is not in this table either: it wraps the test command instead of running as a stage, so `adopt_ratchets.py` leaves it out. Copy `temp_leak_guard.py` and its page by hand and run the test command through it ([temp-leak-guard.md](../testing/temp-leak-guard.md)); it reports by default and fails nothing until `mode = "enforce"`.

The test value ratchet is not in this table: it reads a test run's recorded results, so it runs after the tests and `run_ratchets.py` and `adopt_ratchets.py` leave it out. Its siblings (`unit_ledger.py`, `spawn_probe/`, `unit_ledger_pytest.py`, `test_value/test_value_mutants.py`, `weekly_burst.py`), the gate wiring and the weekly job: [test-value-ratchet.md](../testing/test-value-ratchet.md).

## Security

The security ratchet is the one ratchet that is not standard library only: it runs maintained scanners, so they must be installed on every machine that runs the gate, and it needs network for the Semgrep registry and the advisory databases. Nothing in it is specific to GitHub or to this fleet, so it runs the same in a private repo or a private GitLab project.

1. Install the scanners: `pip install ruff` into the repo's own environment, and `uv tool install semgrep` and `uv tool install pip-audit` (or `pipx install`) as isolated tools on `PATH`. Semgrep pins shared libraries, so installing it into an app's environment can downgrade what the app runs on. Put the gitleaks release binary on `PATH` (osv-scanner too, if you list it).
2. Run `adopt_ratchets.py <target> --ratchets security`. It installs the whole remote-control convention in one go: the script, the `security_rules/` folder and `ratchet_baseline.py` into `scripts/`, the rule doc, and at the same paths the helpers the rules send code to (`src/safe_outbound.py`, `src/webhook_replay.py` and the five files of `src/safe_files/`) and the contract tests (`tests/api/security/_security_contract.py`, `tests/api/security/test_security_contract.py.template`), each recorded under `[vendored]`; a differing copy of any of them is refused, never overwritten. By hand, copy the same files and add their `[vendored]` lines. The starter table lists `ruff`, `semgrep`, `pip-audit` and `gitleaks`: remove a tool from `tools` on a machine that cannot have it, since a listed tool that is missing makes `--init` and every check exit 3.
3. **Not automatic: the adopter's own code.** `credential-from-url-query` and `outbound-http-without-safe-helper` list every spot at adoption. Fix each before relying on the rule: route the fetch through `safe_outbound.fetch`, move the credential to a header or a single-use socket ticket, wire a `ReplayGuard` into each webhook route, or give a destination the owner configured a reviewed `security-exempt:` reason. Never add these findings to the baseline. Then rename the template to `tests/api/security/test_security_contract.py` and fill its `FILL:` lines with the app's own code paths ([security-ratchet.md](../safety/security-ratchet.md), "Contract tests").
4. Review `.ratchets/security.json` like any baseline, with one rule for a public repo: quote a finding by rule and file only, never an exploit path or a live endpoint. A secret is keyed by rule and file and its value is never printed.
5. Burn the baseline to zero in later changes. A new High finding always fails; so does any new finding in a file the change touches.

CodeQL code scanning (free on public GitHub repos) and a weekly OWASP ZAP baseline scan of a running web app sit beside the gate, not in it: [security-ratchet.md](../safety/security-ratchet.md).

[ratchet-catalog.md](ratchet-catalog.md) lists every rule of every ratchet by category, with a bad and a fixed snippet for each; read it to learn what a ratchet will flag before you adopt it.

Two of the reference docs' terms belong to the owner's fleet and can be ignored here: `/propagate-vendored` (a private re-vendoring skill) and the e2e routing step (only for repos that use this scaffold's e2e router). `[vendored]` is **not** fleet-only: the ratchets read its `dest` entries to skip their own copies, so keep it.

## Steps

Clone this repository anywhere (it is the source; nothing is installed from it), then work in the target repo.

1. **Copy and initialise in one command:**

   ```
   <scaffold>/.venv/Scripts/python.exe <scaffold>/scripts/tools/adopt_ratchets.py <target> [--ratchets comment,structure,runtime_write]
   ```

   `--ratchets` takes a comma list, `recommended` (the default, the **Start** column) or `all`. For each ratchet it copies the script and siblings into `<target>/scripts/` and its rule doc to the same `docs/<name>-ratchet.md` path (the failure output names that path), records every copy in `<target>/.fleet.toml` under `[vendored]`, appends a minimal `[<name>_ratchet]` table with `enabled = true`, copies the runner `run_ratchets.py`, and runs `--init` to write the first baseline, printing each exit code. Run it again at any time: an identical copy, an existing table and an existing baseline are left alone. A copy that differs from the scaffold's is **refused, never overwritten**, and the run exits 1 naming it.

   Without the script, do the same by hand: copy the files from the table, add `[<name>_ratchet]` with `enabled = true` to `.fleet.toml`, add a `[vendored]` line `<module> = { src = "scripts/<file>", dest = "scripts/<file>" }` per copied file, copy `docs/<name>-ratchet.md` with a `<name>_ratchet_doc = { src = "docs/<name>-ratchet.md", dest = "docs/<name>-ratchet.md" }` line, and run `python scripts/<name>_ratchet.py --init` for each.

2. **Review the baselines.** Each `.ratchets/<name>.json` is today's debt, one entry per line. Adoption never requires cleaning it up first.

3. **Run the repo's own tests.** A copied script is a new file under `scripts/`, so a test that walks the whole tree sees it, and the ratchets' `[vendored]` skip does not reach that test. Give the new file its entry in the same commit; never edit the copy. Two such tests:

   | The repo's test | Entry the new script needs |
   |---|---|
   | a spawn guard that accepts only the repo's shared no-window constant | its list of vendored files: a copied script cannot import that constant, so it derives `_NO_WINDOW` itself and passes it on every spawn |
   | a README layout tree that must name every script | one line in the tree |

4. **Commit** `scripts/`, `.fleet.toml` and the baseline files together.

5. **Wire the gate.** Run the runner wherever the repo's checks run (a pre-push script, a Makefile target, CI):

   ```
   .venv/Scripts/python.exe scripts/run_ratchets.py --tests ./.venv/Scripts/python.exe -m pytest -q
   ```

   Everything after `--tests` is the test command. The runner runs every enabled ratchet in stage order, then takes the runtime write snapshot, runs the tests and runs the probe, so a file the tests leave under a code folder fails the gate. Without `--tests` the probe prints OFF.

   Never path-route a ratchet stage (run it only when some files changed): each one compares the whole tree with its baseline.

## A repo's own tests about its ratchets

`CLAUDE.md` points at each rule doc and restates nothing, so a test never reads ratchet facts out of it.

| The test needs | It reads |
|---|---|
| which ratchets are on | the `[<name>_ratchet]` tables with `enabled = true` in `.fleet.toml` |
| the rules switched on in one of them | that table's `rules` |
| what a ratchet checks and how to fix a hit | `docs/<name>-ratchet.md`, vendored with the script |
| that agents can find the explanation | `CLAUDE.md` names that doc path, once per enabled ratchet |

```python
fleet = tomllib.loads((ROOT / ".fleet.toml").read_text(encoding="utf-8"))
on = [key for key, table in fleet.items() if key.endswith("_ratchet") and table.get("enabled") is True]
claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
missing = [key for key in on if f"docs/{key.removesuffix('_ratchet').replace('_', '-')}-ratchet.md" not in claude]
```

Never assert a ratchet count, a stage range, a rule id or a sentence about a rule in `CLAUDE.md`: each forces the restatement back. A guard of the repo's own that reads Markdown takes its file list from `own_markdown` ([docs-ratchet.md](../writing/docs-ratchet.md)).

## Per-file mode, right after an edit

`--files` answers for a few files in about a second, so an agent hears about a hit while it still has the edit in mind, not at the end of the lane:

```
.venv/Scripts/python.exe scripts/run_ratchets.py --files src/app.py src/views/home.py
```

It runs only the enabled stages that can judge one file from that file's own baseline entries: static (the ruff part), comment, structure, conventions and glossary. A file at or under its baseline entries passes. Each new hit prints as `file:line rule message` (rule `structure:fn`, `comment:docstring`, `static:unused`, `conventions:no-window`, `glossary:avoided-word` and so on), then one final line:

| Line | Exit | Meaning |
|---|---|---|
| `PER_FILE=pass` | 0 | no new hit in the named files, or no per-file stage is enabled |
| `PER_FILE=fail` | 1 | at least one new hit, listed above it |
| `PER_FILE=unknown` | 2 | `.fleet.toml` is missing or unusable |
| `PER_FILE=unknown` | 3 | a stage could not answer (a missing baseline or sibling, a file it cannot read or parse); its `unknown:` line says which |

A named file outside the repo, or one no longer on disk, is not checked and is not a failure. Structure also counts the modules in each edited file's folder, so a new module in a full folder fails at once. Per-file mode only reads: it never writes or moves a baseline. Everything that needs the whole tree stays at the gate: duplicate blocks, the conventions state rules and `.env` check, and the docs, doc refs, dead code, request budget, runtime write, test value and every other stage. A pass here never replaces the gate.

## Exit codes

Every ratchet and the runner share one contract; a state is never folded into a pass.

| Exit | Meaning | Gate |
|---|---|---|
| 0 | pass, or the ratchet is not enabled (an absent table is a declared skip) | passes |
| 1 | a count rose above the baseline, or the baseline file is missing | fails |
| 2 | bad configuration, baseline or arguments | fails |
| 3 | **not confirmed**: the check could not run (a sibling or tool missing, git unusable, a file it cannot read) | fails |
| 4 | **`EMPTY_SCAN`**: a scan target matched no files, so nothing was checked; point it at the right folder, or declare it in `may_be_empty` ([how](ratchet-catalog.md#a-scan-that-reads-nothing)) | fails |

The runner adds two states of its own: no enabled ratchet at all is exit 2, a test command that names no program is exit 2 (`test command not found: <token>`), and a failing test command is exit 1. A relative path to the test command is read from the repo root, with or without `./`. A check that is switched off (`duplicates = false`, a probe without `--tests`) prints **OFF**, never "clean".

## Baselines burn down, never up

- When a counted hit disappears, the check still passes and prints a hint. Run `python scripts/<name>_ratchet.py --update-baseline` and commit the smaller file.
- `--update-baseline` refuses to add entries. A genuinely new, accepted hit needs `--update-baseline --allow-additions`, which shows up in review as added baseline lines. Re-baselining just to get green is the one thing the ratchet exists to stop.
- `--init` never overwrites an existing baseline.

## Turning on the state rules

Three rules of the conventions ratchet find **implicit state machines**: a concept that really has modes (stopped, loading, ready, failed) but never declares them as one official state. They flag suspects; a person or agent confirms each one before anything is declared. What a machine is and how to declare one well: [implicit-state-machines.md](../../processes/implicit-state-machines.md); every rule with bad and fixed snippets: [conventions-ratchet.md](../code/conventions-ratchet.md).

| Rule | A hit is |
|---|---|
| `state-literal` | a lifecycle string compared or stored as a state (`job.status == "running"`, `case 'failed':`) |
| `state-set-repeat` | one set of lifecycle strings spelled out in more than one module |
| `state-write` | a lifecycle-named flag (`load.ready = True`) written from more than one module |

**1. Turn them on.** The conventions ratchet is adopted first (the table above; `adopt_ratchets.py --ratchets conventions` copies all three files and writes a starter `rules` line). Add the three names to `rules` in `.fleet.toml`:

```toml
[conventions_ratchet]
enabled = true
rules   = ["subprocess-timeout", "state-literal", "state-set-repeat", "state-write"]
```

Python, JavaScript and TypeScript (`.js` `.mjs` `.cjs` `.ts` `.jsx` `.tsx`) are read with no further setting; test modules and minified bundles are skipped. Then record today's hits once. In a repo that already has a baseline, the new rules' hits read as additions, so the one time you run `python scripts/conventions_ratchet.py --update-baseline --allow-additions` and commit the larger file, say so in the pull request. On a first adoption `--init` writes it. Rules you did not list never appear, so a repo is never flagged for a rule it did not choose.

**2. Declare a machine.** When a suspect is confirmed, its owner is one module, declared as a top-level `[[state_machines]]` table in `.fleet.toml`. `name` is the concept, `module` the one file that owns it, `type` the declared state type defined there, `derive` the optional function that computes the state from the facts. Code in a declared module is never reported; any other module that re-derives the state stays a hit.

```toml
[[state_machines]]                       # a Python owner: a class, Enum or type alias
name   = "job"
module = "src/jobs/state.py"
type   = "JobState"
derive = "derive_job_state"

[[state_machines]]                       # a JavaScript or TypeScript owner: a top-level const, class, enum or type
name   = "upload"
module = "app/webapp/static/upload-state.js"
type   = "UploadState"
derive = "deriveUploadState"
```

A declaration that names a module, type or function that is not there is **not confirmed** (exit 3), never a skip. After declaring, migrate the other readers to the type or the derive function one at a time, then shrink the baseline (step 5).

**3. Add an illegal-transition test.** A machine counts as proven when at least one test shows it refuses a transition it must not allow. Mark that test with `state-machine-proof: <name>` (the machine's `name`) in the comment block right above its `def`, in its docstring or in a comment in its body:

```python
# state-machine-proof: job
def test_done_job_cannot_become_running():
    with pytest.raises(ValueError):
        derive_job_state(finished=True, process_alive=True)
```

Only Python functions named `test*` in a test file count; the scoreboard counts the marker, it does not run the test, so a reviewer checks that the test really asserts the refusal. A JavaScript or TypeScript test is marked the same way, in a `//` or `/* */` comment right above its `test(...)` / `it(...)` call or inside it:

```js
// state-machine-proof: job
test('a done job cannot become running', () => {
  assert.throws(() => deriveJobState({ finished: true, processAlive: true }));
});
```

**4. Read your row in the scoreboard.** `scripts/tools/state_scoreboard.py` is a scaffold script, not vendored; run it from a scaffold checkout with that checkout's interpreter and point `--root` at the folder holding your repos:

```
.venv/Scripts/python.exe scripts/tools/state_scoreboard.py --root <folder-with-your-repos> --repo <your-repo> --at default
```

The row carries the three rules' counts split Python / JavaScript, the duplicate derivations (`state-write` plus `state-set-repeat`: places outside the owner that write its flag or re-spell its states), the declared machines and how many of them have `no proof`. The first two targets are 0. A `?` means the repo could not be read (no committed baseline, a `.fleet.toml` that does not parse) and is never zero; `-` means the repo has not listed a state rule. The command reads committed state only, so the same commit prints the same bytes; the exit code is 3 when any repo is unknown. The columns are defined in [implicit-state-machines.md](../../processes/implicit-state-machines.md), "Scoreboard".

**5. Burn the baseline to zero.** Work the repo's own list, one separable change at a time:

1. Run `python scripts/conventions_ratchet.py`; it prints every hit of a risen rule, and the baseline file lists the files that still carry debt.
2. For each file, confirm the suspect. A real implicit machine is declared (step 2) and its readers migrated; a vocabulary that belongs to a remote or browser API is translated once, in the derive function; a deliberate exception takes `# state-literal-exempt: <reason>` (`// state-literal-exempt: <reason>` in JavaScript) on the line or in the comment block above.
3. Run `python scripts/conventions_ratchet.py --update-baseline` and commit the smaller file with the fix. `--allow-additions` is never part of a burn-down.
4. Stop at 0 findings and 0 machines without proof, then keep the three rules in `rules`: from there a new lifecycle comparison fails the gate.

## As a pinned package

The same ratchets ship as the versioned `fleet-ratchets` package: one requirements line pins a release, the gate calls `python -m fleet_ratchets.run_ratchets`, and an update is a one-line version change instead of a re-vendor. Every ratchet keeps its `.fleet.toml` table, baseline and exit codes. The pin line, the release channels (a clone on any git host, a package index, or a file), the versioning rule and warn-first for new rules: [ratchets-package.md](ratchets-package.md); what each release changed: [ratchets-changelog.md](ratchets-changelog.md).

## Updating later

Re-run `adopt_ratchets.py` from a newer scaffold checkout. Unchanged copies are skipped. A ratchet from before the `.ratchets/` folder kept its baseline at the root as `.<name>-ratchet-baseline.json`; the newer copy moves it into `.ratchets/` on its first run, so commit that move with the update. A copy the scaffold has since changed reads as "differs" and is refused, so delete the old copy first, re-run, and review the diff. The `sha` in each `[vendored]` line records which scaffold commit it came from.

## Prompt for an outside agent

Paste this into a coding agent working in the target repo:

> Adopt the baseline-and-ratchet gate stages from the public repository `ferraroroberto/project-scaffolding` in this repo. Clone it to a temporary folder outside this repo and read its `docs/ratchets/general/adopting-ratchets.md`, which is the whole procedure. Check the prerequisites table first and tell me which are missing. Run `python <clone>/scripts/tools/adopt_ratchets.py .` with the default set (add `--ratchets static` only if ruff is installed). Show me each printed exit code. Any exit other than 0 is a finding to report, never something to work around. Then run `python scripts/run_ratchets.py --tests <this repo's test command>`, show the summary, and wire that same command into this repo's existing check script or CI. Commit nothing until I have reviewed `scripts/`, `.fleet.toml` and the baseline files.
