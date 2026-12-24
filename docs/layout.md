# Layout

Where code goes in this repo. `scripts/structure_ratchet.py` enforces it (shape `streamlit`, declared in `.fleet.toml`, no extra roots); the rules themselves are in [repo-layout.md](repo-standards/repo-layout.md) and the mechanism in [structure-ratchet.md](ratchets/code/structure-ratchet.md).

This repo is the scaffold: it is both a working Streamlit starter and the publisher of the vendor-verbatim components every fleet repo copies. A derived project keeps the folders it uses and deletes the rest.

## Top-level folders

- `app/` — the Streamlit shell. `app.py` is the entry point (page config, then navigation); `views/` holds one `render()` module per view and `styles/` the CSS overlays. Three folders beside them are vendored components that adopters carry at the same path: `tray/` (single-instance mutex and watchdog), `webapp/` (the HTTP/2 launch module and the `_vendored/` static channel with the nav, the usage log and the other shared UI components) and `site/` (the static-site starter).
- `src/` — non-UI logic: config, logging, runtime-data paths, the pooled HTTP client, the listener scan, the compression and login-lockout middleware, the usage log, the SQLite structure reader, the shared Google access under `google_oauth/`, the safe path, download, export, redaction and escaping helpers under `safe_files/`, and the example pipelines under `pipelines/` and notifier under `notify/`. No `streamlit` import, and nothing here imports `app` (the ratchet's layer check fails it).
- `scripts/` — operations CLIs. `scripts/ratchets/` holds the ratchets and everything they load, vendored byte-identical (`doc_refs/` holds the doc refs ratchet's tree reader and `test_value/` the test value ratchet's mutants; `update_bot/` is the package's update bot, shipped in the wheel and never vendored); `scripts/ledger/` holds the unit ledger, its pytest reporter, the weekly burst and `spawn_probe/` (a folder because the interpreter loads its `sitecustomize.py` from `PYTHONPATH`). An adopter keeps each of those files flat in its own `scripts/`, so the `[components]` entry of each carries the flat path as its `dest`; the ratchets find the repo root by its `.fleet.toml`, so the same bytes run at both depths. A new ratchet or one more module for a ratchet goes in `scripts/ratchets/`, which is over the folder limits and held by the structure baseline: a new file goes in a subpackage with its siblings. `security_rules/` holds the security ratchet's Semgrep rules, one `<category>.yaml` per vulnerability category, and its three modules (the category report, the contract test's state, the Streamlit config reader); a new security rule goes in its category's file. The flat folder holds the rest that adopters vendor, byte-identical: `classify_e2e.py`, the site tooling, `shot_baseline.py`, `verify-before-ship.ps1` (the pre-ship gate), plus `vendored_catalog.py`, `usage_summary.py` and the certificate generator. Launchers an adopter puts in its root live in `scripts/templates/` (the installer's `setup.bat`, vendored verbatim). Scaffold-only tooling is grouped: `scripts/ci/` (nightly Mac run) and `scripts/tools/` (`adopt_ratchets.py`, `ratchets_release.py` (the package's release step), `gen_verify_skill.py`, `vendored_py39_check.py`, `brand_gen.py`, the audits and scoreboard). `scripts/brand_gen.py` is the one flat exception: a re-export of `render_set` so the icon generators that put `scripts/` on `sys.path` keep importing it. Never imported by `app/`.
- `tests/` — pytest suite mirroring what it tests (`ratchets/`, `site/`, `locations/`, `ci/`, `vendored/`, `docs/`), the soak harness under `soak/`, the background-join helper under `background/`, the Playwright regression suite under `e2e/` and the pages it serves under `fixtures/` and `e2e/fixtures/`.
- `docs/` — durable reference: the conventions, the ratchet references, the onboarding playbook and the architecture diagram.
- `brand/` — the fleet icon masters (`*.svg`) and `catalog.json`, which `scripts/tools/brand_gen.py` turns into the generated icons.
- `data/` — runtime input, output and logs. Contents are gitignored; only the `.gitkeep` files are tracked.

## Root files

The root holds the instructions (`CLAUDE.md`, `AGENTS.md`, `README.md`), the project config (`.fleet.toml`, `pyproject.toml`, `pytest.ini`, `requirements.txt`, `.gitignore`, `.gitattributes`, `LICENSE`), the four launchers (`launch_app.*`, `launch_server.*`) and `tray.bat.template`. Each is in the `streamlit` shape's list of root files; nothing else belongs at the root. The ratchet baselines live in `.ratchets/`.

## Where new code goes

- A new view: `app/views/<name>.py` exposing `render()`, registered in `app/app.py`. Never `tab_x.py`, `x_tab.py` or a `main()`.
- New logic: `src/<domain>/`: `src/` is over the folder limits and its baseline takes no new loose file. A pipeline job is `src/pipelines/<job>.py` with one `run()`.
- A new vendor-verbatim component: its source in the folder its adopters will carry it in, plus a line in the `[components]` table of `.fleet.toml` in the same change. UI components go under `app/webapp/static/_vendored/<component>/`.
- A new ratchet or a module one loads: `scripts/ratchets/` (the unit ledger's files: `scripts/ledger/`), with its `[components]` row carrying `dest = "scripts/<file>"`. Another ops script: `scripts/` if adopters vendor it (with its `[components]` row), else `scripts/ci/` or `scripts/tools/`. A helper the app imports belongs in `src/`.
- Test data a test reads: `tests/fixtures/`. A new test goes in `tests/<level>/<domain>/` ([test layout](repo-standards/repo-layout.md#test-layout)): level `unit`, `api` or `e2e`, domain the module or view it covers. The folders `tests/` still has under other names are recorded in the structure baseline until the folder sort moves them.

## Exceptions

None. `extra_roots` and `extra_root_files` are empty, and the structure baseline records no root file, folder type, placement or redundant entry. The folders over the [folder rules](ratchets/code/structure-ratchet.md#folder-rules)' limits are recorded there and may only shrink. A new exception needs its reason in this file and in `.fleet.toml`.
