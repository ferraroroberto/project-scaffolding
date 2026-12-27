# fleet-ratchets changelog

One entry per release, newest first. Each names its kind (major, minor or patch) and why; the rule is in [ratchets-package.md](ratchets-package.md).

## Unreleased (major)

- **A ratchet that reads no files fails with `EMPTY_SCAN` (exit 4) instead of passing.** It covers every ratchet that scans files, for each target the repo declares (`include`, `paths`, `code_folders` and the like) and for the scan as a whole, and each ratchet now prints how many files it read ([the rule](ratchet-catalog.md#a-scan-that-reads-nothing)). **Migration:** point the target at the folder the files moved to, delete a target that is gone, or declare it with `may_be_empty = { "<target>" = "<reason>" }` in the ratchet's table. The new key and the pin move in one change: an earlier version refuses the key as unknown. A read-only run over 50 adopter checkouts found 8 empty targets in 7 of them, which is why this is a major.
- The static ratchet lists its files with `git`, so outside a git work tree it is not confirmed (exit 3), like the others.
- **The update bot bumps a repo that commits the release wheel** (`<package> @ file:<folder>/<wheel>`): one commit replaces the wheel and the pin line and moves the wheel's SHA-256 wherever a tracked file carries it, after checking the download against the release's published digest. A wheel that cannot be fetched or verified is a `failed` step with no pull request. Release URL pins move as before.
- **The update bot's job fails only when the bot does.** A bump whose gate fails or is unknown still stays open, and is named in a new `HELD=` line, but the exit is 0 (it was 1 or 3). **Migration:** a job that watched the exit for a held bump reads that line instead.
- The update bot runs a repo's gate without the caller's own `PYTHONPATH`. A folder it named could shadow the repo's modules and fail a gate the release had not broken.
- The port host ratchet's own two regexes no longer read as a Windows drive path, so a repo whose contract scans its `scripts/` folder can carry a copy of the script. What the ratchet matches is unchanged.
- The design lint ratchet gains `switch_on`, the list of the lint's opt-in contracts that count in a repo. The first is `palette-role`: every colour custom property leads to a palette role, or carries `palette-role-exempt: <reason>`. A contract not named is printed as `not enabled here` and never blocks. **Migration:** none; the key and the pin move in one change, since an earlier version refuses the key as unknown.

## 4.0.0 (major)

- **The UX surface ratchet no longer baselines a missing id.** `unmarked-surface`, `invalid-surface-id` and `unmapped-surface` fail on any hit; `--init` and `--update-baseline` do not record one, and a count an older baseline holds for one absorbs nothing. **Migration:** fix each hit, or give a genuine one-off a `<rule>-exempt: <reason>`.
- **New rule `undeclared-walk`, on by default and never baselined:** every `docs/ux-surfaces.yaml` entry says how the design review's walk opens it, with a `walk` of `trigger`, `state` and `from`, or `none: <reason>` ([the schema](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ux-surface-map.md#how-a-walk-opens-it)). **Migration:** add a `walk` to every entry in the change that moves the pin. An earlier version refuses the key as unknown, so the entries cannot come first.
- `unmapped-surface` also reads the e2e tests: a name given to `surface(page, "<name>")` that no map entry lists is a hit, which catches a run-time state or a phone variant the markup does not announce. The new key `captures` names the tests, `tests/e2e/**` by default. **Migration:** give the name an entry, or use the id of the surface it is a state of. A repo's own test that compared those names with the map can go.
- `unmarked-surface` also fails a `data-surface` on an element whose markup says `aria-hidden="true"`. No adopter had one at release.

## 3.2.0 (minor)

- **The update bot has one merge rule: a bump whose gate passes merges, a major included.** A failing or unknown gate and a release with no changelog entry still leave the pull request open. `auto_merge` is retired in `[ratchets_update]` and `[helpers_update]`: the bot ignores it, `false` included, and warns once per repo. **Migration:** delete the line; a repo that must hold bumps back sets `enabled = false`.
- The rule is one function, `fleet_ratchets.update_bot.bump.merge_decision(gate, has_entry)`, for the bot and for any other tool that moves a pin, such as app-launcher's Packages card. `fetch_release(source, version, folder, package)` returns the changelog entry it asks about.
- The bot closes its own open pull requests that a repo's pin has already reached, and reports a close the forge does not confirm as unknown.
- Each repo runs on its own: an exception, a crash or a call that times out is that repo's `failed` or `unknown` outcome, and the next repo still runs. The run ends with one report line per repo and package, and exits non-zero only after every repo was tried. A failed step reads `BUMP=failed` (it read `BUMP=error`, which now means bad configuration only).

## 3.1.0 (minor)

- **The update bot's default changed: `auto_merge` is now on.** A `[ratchets_update]` or `[helpers_update]` table with no `auto_merge` key merges a passing patch or minor by itself; before, it waited for a person. A major, a failing or unknown gate and a release with no changelog entry still wait. To keep every bump for review, set `auto_merge = false`. A table that already says `auto_merge = false` behaves as before until the line is removed.

## 3.0.0 (major)

- The update bot writes its own output as UTF-8, so a non-ASCII gate line no longer stops the run under a cp1252 pipe.
- The conventions ratchet reads a grouped `_vendored/` (`controls/`, `surfaces/`, `shell/`, `access/`, `data/`) as well as a flat one, for the password-component and chip rules. **Migration:** a repo that groups its components before this release adds `exclude_by_rule = { "password-input-vendored" = ["**/_vendored/access/**"] }` under `[conventions_ratchet]`.
- The security ratchet reports a file a scanner could not parse or finish (a syntax error, a timeout) as `NOT READ` and exits 3; it used to scan on without the file and pass. **Migration:** fix the file, or name that one file in `exclude` when the scanner does not support its syntax.
- The security ratchet prints one line for each of 13 vulnerability categories (open and baselined counts, the rules that read it, `NOT CHECKED` when none does) and the version of each scanner. The new key `not_applicable` records why a category does not apply to a repo.
- The security ratchet names the packages pip-audit could not look up.
- Its Semgrep rules move from `security_rules.yaml` to the folder `security_rules/`, one file per category. Rule ids, severities and baseline keys are unchanged. **Migration:** a repo that still vendors the script replaces the file with the folder; a repo on the package does nothing.
- The security ratchet gains 11 rules and one ruff code. TLS: `tls-verify-off` and `node-tls-verify-off` (High), `browser-ignores-tls-errors`, `node-browser-ignores-tls-errors`, `http-client-patched-globally`, `credential-sent-in-url-query`. SSRF: `browser-opens-unchecked-url`, and `outbound-http-without-safe-helper` reads `aiohttp`. Loaders: `cloudpickle-load` (High), `torch-load-without-weights-only`, `numpy-allow-pickle`, `model-trusts-remote-code`, and ruff's `S302` (`marshal`). **Migration:** fix each hit or give it a `security-exempt: <reason>`; a repo that sets `ruff_rules` adds `S302` itself.
- The security ratchet gains 10 more rules. Access: `access-by-forwarded-address`, `ws-origin-unchecked`, and `streamlit-xsrf-off` (High), `streamlit-cors-off` and `streamlit-wildcard-address`, read from every `.streamlit/config.toml`. Injection: `sql-variable-built-from-values`, `shell-command-from-data`, `dynamic-import-of-variable`. Configuration, a category that had no rule: `config-model-accepts-unknown-keys`, `getattr-dispatch-from-input`. A `config.toml` that cannot be read is exit 3. **Migration:** fix each hit or give it a `security-exempt: <reason>`.
- The security ratchet gains 9 more rules, and with them every category has a reader. Paths: `archive-extracted-without-helper`, `uploaded-filename-as-path`, `recursive-delete-of-request-path`. Supply chain: `requirement-without-version`, `requirement-from-repository`, `download-without-digest`. Spreadsheet formulas, a category that had no rule: `csv-write-without-safe-export`, `frame-export-without-safe-export`, `worksheet-write-without-safe-export`. `path-route-local-only` leaves a name inside `path_inside(...)` alone and no longer reads `shutil.rmtree`. **Migration:** fix each hit with the helpers `safe_paths`, `safe_download` and `safe_export` (in `fleet-helpers` 1.2.0), or give it a `security-exempt: <reason>`.
- The security ratchet gains 7 more rules. Secrets: `secret-in-log`, `exception-text-in-server-error` (5xx answers only). Rendering: `html-built-from-unescaped-value`, `html-link-without-scheme-check`, `dom-link-without-scheme-check`, `blank-target-without-rel`, `dom-blank-target-without-rel`. **Migration:** fix each hit with the helpers `safe_redact` and `safe_markup` (in `fleet-helpers` 1.2.0) and the page component `safe-link`, or give it a `security-exempt: <reason>`.
- The security ratchet gains 5 more rules. AI trust: `model-reply-run-as-code` (High), `model-reply-in-subprocess`. Resources: `request-body-read-without-limit`, `upload-read-without-limit`, `decompression-without-limit`. `path-route-local-only` no longer reads `shutil.copyfileobj`, which takes open files. **Migration:** fix each hit, a body or an upload with the helper `safe_body` (in `fleet-helpers` 1.2.0), or give it a `security-exempt: <reason>`; an app with one body limit in front of every route names that layer as the reason.
- A read-only run over every adopter tuned the new rules before this release. Left alone: a new-tab link whose `rel` holds `noopener` without `noreferrer`, `int(...)` and `len(...)` in SQL text, an exception's `strerror`, a browser address typed on the command line (`args.url`), and a worksheet cell that cannot start a formula (an empty row, a number, an f-string that starts with a letter or digit). Nothing to edit on upgrade.
- The security contract gains three controls: `prompt`, `approval` and `body`. They are reported as not filled and fail nothing, also under `require_contract = true`, until the new key `require_controls` names them. **Migration:** none needed; copy the three new tests from the template, fill them, and list them in `require_controls`.
- The security ratchet gives Semgrep 30 seconds per rule and file instead of 5, so a busy computer no longer turns the stage into exit 3. Nothing to edit on upgrade.
- The install standard ratchet carries the hash of an `installer_migrate.py` whose loopback TLS exception is marked. **Migration:** re-vendor `src/installer_migrate.py`.

## 2.0.0 (major)

- The ratchet pages move from `docs/` to `docs/ratchets/<group>/` (`code`, `writing`, `web`, `safety`, `testing`, `machine`, `general`), in the package and in every repo; ratchet messages name the new paths, and the groups are exempt from the `thin` rule. **Migration:** move the repo's own copies of these pages and its links to them, and point `[vendored]` `dest` lines at the new paths.
- The security ratchet reads its contract test from `tests/api/security/test_security_contract.py`; it no longer looks in `tests/security/`, so a repo with `require_contract = true` fails until the files move. **Migration:** move `_security_contract.py`, the template and the filled contract test to `tests/api/security/` and change `tests.security._security_contract` to `tests.api.security._security_contract` in the imports (or import `fleet_ratchets.security_contract`). Then sort the rest of `tests/security/`: code scanners and static checks to `tests/unit/security/`, tests that call endpoints to `tests/api/security/` ([security-ratchet.md](../safety/security-ratchet.md)).
- The structure ratchet gains the warn-first rule `security-tests`: no `tests/security/`, and both `tests/unit/security/` and `tests/api/security/` present in a repo with tests; those two are exempt from `thin` ([structure-ratchet.md](../code/structure-ratchet.md#folder-rules)).

## 1.3.0 (minor)

- The structure ratchet gains two test-layout rules for `tests/<level>/<domain>/`: a folder under `tests/` that is not one of the levels `unit`, `api`, `e2e` (`test-level`), and a test file outside any domain folder (`test-domain`). Both are warn-first: they print until a repo lists them in `switch_on` ([structure-ratchet.md](../code/structure-ratchet.md#folder-rules)). Nothing that passes today starts failing.

## 1.2.0 (minor)

- The structure ratchet gains five folder rules: at most 7 loose files beside subfolders (`loose`), at most 20 entries a folder (`entries`), no file named after a sibling subfolder (`name-claim`), no subfolder of fewer than 3 files (`thin`) and no package with all its code in `__init__.py` (`init-only`). All are warn-first: they print until a repo lists them in `switch_on` ([structure-ratchet.md](../code/structure-ratchet.md#folder-rules)). `asset_folders` declares folders exempt from them.
- The structure ratchet's 40-module folder limit and its near-limit folder count are gone. A `max_dir_modules` setting and recorded folder counts are read and ignored, so a repo that has them still passes.

## 1.1.0 (minor)

- The update bot, `fleet_ratchets.update_bot`: opens a bump pull request in a pinning repo when a newer release is tagged and merges a passing patch or minor only where the repo switched `auto_merge` on ([ratchets-package.md](ratchets-package.md#update-bot)). New capability; nothing existing changes.
- The package docs describe how a repo moves off vendored copies, and that the runtime write probe deletes its snapshot whatever the verdict. Documentation only.
- The package docs describe the release step: before a version is tagged, the consumer sample's gates run against it and the label comes from their results ([ratchets-package.md](ratchets-package.md#release-step)). The step itself runs from this repo and is not in the wheel.
- The update bot also moves the `fleet-helpers` pin, in repos with an enabled `[helpers_update]` table, and names the package on each `BUMP=` line. New capability; a repo without the table sees no other change.
- The usage track, doc refs and dead code ratchets read a shared `src/` helper from the pinned `fleet-helpers` package where they looked for a vendored copy. A repo without that pin sees no change.

## 1.0.0 (major)

The first release: the ratchets that repos copied into `scripts/` become one installable package, so the shape is settled and semantic versioning applies from here.

- Every ratchet script and its siblings as `fleet_ratchets.<name>`, with the command line, `.fleet.toml` tables, baselines and exit codes of the vendored copies. Installed, a ratchet serves the repo it is run in.
- The security ratchet with `security_rules.yaml` as package data, the contract helper (`fleet_ratchets.security_contract`) and its test template. Every security failure prints a `FAIL (security baseline)` line.
- Warn-first for rules added after this release: `WARN_FIRST` and the `switch_on` key, wired into the personal data ratchet. No rule is warn-first yet.
- The ratchet docs under `fleet_ratchets/docs/`.
