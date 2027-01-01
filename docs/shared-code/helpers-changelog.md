# fleet-helpers changelog

One entry per release, newest first. Each names its kind (major, minor or patch) and why; the rule is in [helpers-package.md](helpers-package.md#versioning).

## Unreleased (minor)

- **A fact row on an edit sheet is grey** (`row-control`), a text row on a Settings page takes a pencil, and `note-field` text has the rows' body size. On upgrade, put read-only facts in their own group below the editable one, add the pencil to text rows on Settings pages, and switch on `row-pencil` in the design lint.
- **The web components gain `detail-pane`**, a list and the detail of its open row: side by side at the wide layout, a sheet anywhere else, with one header, close and empty state. Nothing to edit on upgrade; an app that moves to it deletes its own split, pane and close rules.
- **The web components gain `option-list`**, one choice from a list for a picker, sheet or drawer. `row-menu` rows now hover and take keyboard focus in `--state-hover` with no ring (the accent tint and ring before), and the dark menu surface is `--card`. Nothing to edit on upgrade; an app that tests the old menu colours needs its test changed.
- **The web components gain `tokens`**, the shared design tokens in light and dark: every common colour, size, state, motion and layer value. On upgrade, link `shell/tokens/tokens.css` (and `tokens-p3.css` for wide-gamut screens) before every other stylesheet; the app's own values still win until it deletes them.
- **Hover is one grey**, `--state-hover`, in `action-row`, `row-control` and `settings-group`: a little darker than before in light, unchanged in dark. Without `tokens.css` they keep `--card-2`.
- **An open row (`is-open`) takes the accent tint**, the same as a selected one. An app that tests for the grey fill on an open row needs its test changed.
- **Every action-row that opens something fills as a whole** on hover, press and keyboard focus, with no ring, and nothing to add to the markup; so do the rows of the data structure sheet. On upgrade, delete the app's own hover, press and focus rules for those rows. `row-hover` gives the same to a row of any other list or table: mark its opening control `row-main`. `.card.action-list` now clips its rows to its corners.
- **Every hover in a shared component needs a mouse** (`(hover: hover) and (pointer: fine)`), so a tap leaves none behind. A chip hovers in `--state-hover`.
- **Buttons take their padding and height from tokens.** Heights are unchanged; the sides are 12px on ghost and surface buttons (10px before) and 16px on tint (13px before) and primary (the browser's before). A tight row of buttons may need to wrap.

## 1.7.0 (minor)

- **`self_update` and the shim read every shape of the `fleet-helpers` pin**: a `git+<url>@helpers-v<version>` line and `fleet-helpers==<version>`, beside the wheel URL. A git pin no longer reads as unmet after each restart. An adopter gets the shim's part by pasting `helpers_shim.py` again; nothing else to edit on upgrade.
- The release tag records the wheel's SHA-256, and the wheel builds to the same bytes on any machine ([channels](../ratchets/general/ratchets-package.md#channel)).
- **The web components gain `row-control`**, the borderless field for a list, settings, drawer or sheet row, with `number-row.js` and `date-row.js`. A Settings row now fills on hover, press and keyboard focus and draws no ring, and a `reference-link` is underlined on hover only. The Set password sheet and the restart sheet's picker use the new rows. On upgrade, link `controls/row-control/row-control.css` after `settings-group.css`; until then those two sheets work and look plainer.
- `resource_probe` on Windows counts a process as a child only when it was created after its claimed parent. Windows keeps a dead parent's pid on its orphans and reuses it, so an unrelated process could make a sample unavailable (`cannot open process N (error 5)`) or inflate its counts. Nothing to edit on upgrade.

## 1.6.0 (minor)

- **The package carries the web components** (the nav, the restart sheet and the rest), and the new module `fleet_helpers.web_components` with `StampedStaticFiles(components=...)` serves them at the URLs an app's copies had ([web components](helpers-package.md#web-components)). Nothing to edit on upgrade; an app moves by wiring the mount and deleting its copies.
- `tray.bat --restart` installs changed requirements before it stops anything, through `ps_script`. A failed install refuses the restart and the old build keeps serving. `restart_check` waits up to 480 s for the bat, so an install fits.
- The shim says on stderr when the installed package is older than the pin. An adopter gets it by pasting `helpers_shim.py` again.
- `safe_paths` gains `safe_filename(value)`: one plain file name made from the last part of a URL, a path or a title. The security ratchet's `url-derived-filename-as-path` rule sends code to it. Nothing to edit on upgrade.

## 1.5.0 (minor)

- `safe_body`: a body read with `limited_body` or `limited_json` stays on the request, so a later `body()`, `json()` or limited read gets the same bytes instead of `RuntimeError: Stream consumed`; a later limited read with a smaller limit still answers 413. On upgrade, an app that kept the bytes on the request itself to read twice can drop that workaround.
- New helper `src.safe_files.loopback_http`: `loopback_request`, `loopback_session` and `loopback_opener` call this machine's own listeners with `trust_env=False`, so a set `HTTPS_PROXY` or CA bundle cannot turn a healthy local app into a dead one; a url that is not loopback is refused. Nothing to edit on upgrade; the conventions ratchet's `loopback-env` rule finds the calls to move.
- `restart_check` reads `/api/version` without the environment's proxy, so a set `HTTP_PROXY` or `HTTPS_PROXY` no longer makes a healthy restart report as not verified. Nothing to edit on upgrade.
- `self_update` gains `sync_requirements`, which `self_restart` runs before every restart it starts: requirement lines the `.venv` lacks are installed first, and the run record says how that went. A failed install refuses the restart, so the app keeps running its old build, and names the package, the reason and the recovery; a linked worktree is skipped. `python -m src.self_update pull` ends with the same install. Nothing to edit on upgrade; an app that ran such a sync itself can drop its copy.
- `GET /api/restart` serves the steps of a running pull (`pull_steps`) and of the last run (`last.steps`), and a pull's answer keeps its own (`steps`), so the sheet shows each one as it happens. An app test that compares that answer whole needs the new `pull_steps` key.
- `POST /api/restart/check` lists the `packages` an update brings, and a pull names what it `installed`. The sheet text needs the `page-foot` component from the same change; an older copy ignores the new fields.

## 1.4.0 (minor)

- New helper `src.logfiles.server_log.spawn_logged`: a launcher keeps its server's stdout and stderr in a size-capped rotating file, so a crash leaves its traceback ([server-logs.md](../webapp/server-logs.md)). Nothing to edit on upgrade.
- New helper `src.logfiles.log_isolation`: one import in `tests/conftest.py` sends every log file under the checkout to a temp folder for the test run; an app a test boots follows it with `follow_test_redirect()` in its log setup. Nothing to edit on upgrade.

## 1.3.0 (minor)

- New helper `src.snapshots.read_snapshot`: a slow read answered at once with its last value and age, refreshed once behind the reply and filled at startup; a value never read is `unknown` ([slow-reads.md](../webapp/slow-reads.md)). Nothing to edit on upgrade.

## 1.2.0 (minor)

- Three new helpers under `src.safe_files`: `safe_paths` (a name kept inside one folder, an archive unpacked through it), `safe_download` (a file used only when its SHA-256 matches) and `safe_export` (CSV and spreadsheet text that never runs as a formula). Nothing to edit on upgrade.
- Two more under `src.safe_files`: `safe_redact` (credentials, mail addresses and home folders taken out of logs, error answers and exports) and `safe_markup` (values escaped for HTML, links whose scheme is checked). Nothing to edit on upgrade.
- `safe_body`, also under `src.safe_files`: `limited_body`, `limited_json` and `limited_upload` read a request body or an upload up to a limit the caller names and answer 413 above it. Nothing to edit on upgrade.
- `security_routes` and `self_restart` refuse a request body over 16 KB with 413, whether or not its length was declared; they read any size before. Nothing to edit on upgrade.

## 1.1.0 (minor)

- `request_timing` no longer times a request that is open by design as a slow one: a `text/event-stream` response, or a route declared with the new `long_polls=[LongPoll(method, matcher)]`, gets no slow or budget line and is counted in the new `long_lived` field of `RequestStats.snapshot()`. Nothing to edit on upgrade; a repo with long polls declares them to silence their lines.

## 1.0.1 (patch)

- `fleet_paths` and `fleet_root` start their walk from the app's `src/`, not from the installed package. In a worktree whose `.venv` is linked from another checkout they answered for that checkout.

## 1.0.0 (major)

The first release: the helpers that repos copied into `src/` become one installable package, so the shape is settled and semantic versioning applies from here. No repo pins an earlier version, so nothing can break.

- Every shared `src/` helper, imported as `src.<name>` exactly as its copy was, through the shim in the app's `src/__init__.py`.
- A helper finds the app's checkout through the app's `src` package (`repo_root()` in `src.build_info`), so the build identity, password file, certificates folder and `tray.bat` stay the app's own.
- A Pull that moves the `fleet-helpers` pin installs it before it reports `pulled`.
