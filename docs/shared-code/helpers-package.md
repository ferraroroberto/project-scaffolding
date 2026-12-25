# fleet-helpers package

The shared `src/` helpers of project-scaffolding (build identity, restart and Pull, sign-in, binding, usage log, outbound guard and the rest) as one versioned package. A repo pins a release instead of keeping copies. Python 3.9 or newer; no dependencies of its own, since each app already pins the web framework or client a helper uses.

## Adopt it

1. Pin the release wheel, one line in the repo's `requirements.txt`, and install it:

```
fleet-helpers @ https://github.com/ferraroroberto/project-scaffolding/releases/download/helpers-v1.4.0/fleet_helpers-1.4.0-py3-none-any.whl
```

2. Paste [`scripts/helpers_package/helpers_shim.py`](../../scripts/helpers_package/helpers_shim.py) at the top of the repo's `src/__init__.py`, after the docstring and before any import (create the file if there is none).
3. Delete the vendored copies and their `[vendored]` lines. Imports stay as they are: `from src.no_window import NO_WINDOW`, `python -m src.restart_check`.

4. Pin `fleet-ratchets` 1.1.0 or newer in the same change: older ratchets look for the copies.
5. Where the static ratchet checks import order, add `known-first-party = ["src"]` under `[tool.ruff.lint.isort]` in `pyproject.toml`, since ruff otherwise files a helper it cannot find on disk as third-party.
6. Regenerate the repo's `.ignore` block of vendored copies.

Then search the repo for the deleted file names: a lint exclude, a layout page or a test that reads a copy by path needs its line removed. A guard that lists allowed process spawns needs `src/__init__.py`, for the one install described below. A repo that runs `mypy` over code importing a helper lists those `src.<name>` modules under `ignore_missing_imports`, because a type checker does not follow a path extended at run time.

## Import layout

One package, one namespace. The modules sit in `fleet_helpers/modules/`, and the shim adds that folder to the app's own `src` package path. So a helper has one name, `src.<name>`, whichever form it comes in; a file of the same name in the app's `src/` wins, which is how a declared fork works; and the helpers' imports of each other need no rewrite. They are not importable as `fleet_helpers.<name>`: two names for one module would be two copies of its state.

A helper never locates the app from its own `__file__`, which is in `site-packages`; it asks `repo_root()` in `src.build_info`.

The shim installs the pin itself when the package is missing, once and only inside a `.venv`. A machine that pulls the adopting commit with an older Pull has the new code and not the package, and would otherwise not start. Where it cannot install (the system Python that setup uses, or a `.venv` without pip) it does nothing, so a module that needs no helper still runs and one that does fails naming the helper. Later bumps are installed by the Pull (`src.self_update`).

## What stays a copy

| Files | Why |
|---|---|
| `installer.py`, `installer_migrate.py`, `installer_declaration.py`, `installer_inplace.py`, `ports_scan.py` | They run before the `.venv` exists, from the system Python with `-I`, load each other by file path, and the install standard ratchet compares their bytes. |
| `usage_log_worker.js` | JavaScript, deployed inside a site's Worker bundle. |
| `app/tray/single_instance.py`, `app/tray/watchdog.py`, `app/webapp/serve.py` | Outside `src/`, so outside this package. |

## Channel, versioning and release

As for the ratchets ([ratchets-package.md](../ratchets/general/ratchets-package.md)): a git tag, here `helpers-v<version>`, with the wheel attached to its GitHub release before the bot runs. The manifest is `config/helpers_package/pyproject.toml`, which holds the version; from the tag it installs as `fleet-helpers @ git+https://github.com/ferraroroberto/project-scaffolding@helpers-v1.4.0#subdirectory=config/helpers_package`.

### Versioning

- **Major**: a repo that worked yesterday could fail after the change with no edits on its side.
- **Minor**: new capability; nothing existing breaks.
- **Patch**: a fix with no change to the public surface.

Every release has an entry in [helpers-changelog.md](helpers-changelog.md) stating its kind and why.

### Release step

`scripts/tools/ratchets_release.py --package helpers` runs the consumer sample against the candidate under the same rules as the ratchets. A consumer without an enabled `[helpers_update]` table is unknown, because nothing there exercises the candidate.

### Update bot

The same bot and daily job move this pin. The table takes the keys of `[ratchets_update]`; `gate` is required, since only the app's own tests exercise a helper:

```toml
[helpers_update]
enabled    = true
# auto_merge = false      # opt out of the default: a passing patch or minor merges itself
gate       = ["{python}", "-m", "pytest", "-q", "tests", "--ignore=tests/e2e"]
```
