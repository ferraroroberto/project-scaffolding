# fleet-helpers package

The shared `src/` helpers of project-scaffolding (build identity, restart and Pull, sign-in, binding, usage log, outbound guard and the rest) and the shared [web components](#web-components) as one versioned package. A repo pins a release instead of keeping copies. Python 3.9 or newer; no dependencies of its own, since each app already pins the web framework or client a helper uses.

## Adopt it

1. Pin a release, one line in the repo's `requirements.txt`, and install it. `<scaffold clone URL>` is any project-scaffolding clone the repo can reach with git:

```
fleet-helpers @ git+<scaffold clone URL>@helpers-v1.8.0#subdirectory=config/helpers_package
```

   The [other two channels](../ratchets/general/ratchets-package.md#pin-it) work as for the ratchets: `fleet-helpers==1.8.0` from a package index, or the wheel's file, such as the GitHub release asset `https://github.com/ferraroroberto/project-scaffolding/releases/download/helpers-v1.8.0/fleet_helpers-1.8.0-py3-none-any.whl`.

2. Paste [`scripts/helpers_package/helpers_shim.py`](../../scripts/helpers_package/helpers_shim.py) at the top of the repo's `src/__init__.py`, after the docstring and before any import (create the file if there is none).
3. Delete the vendored copies and their `[vendored]` lines. Imports stay as they are: `from src.no_window import NO_WINDOW`, `python -m src.restart_check`.

4. Pin `fleet-ratchets` 1.1.0 or newer in the same change: older ratchets look for the copies.
5. Where the static ratchet checks import order, add `known-first-party = ["src"]` under `[tool.ruff.lint.isort]` in `pyproject.toml`, since ruff otherwise files a helper it cannot find on disk as third-party.
6. Regenerate the repo's `.ignore` block of vendored copies.

Then search the repo for the deleted file names: a lint exclude, a layout page or a test that reads a copy by path needs its line removed. A guard that lists allowed process spawns needs `src/__init__.py`, for the one install described below. A repo that runs `mypy` over code importing a helper lists those `src.<name>` modules under `ignore_missing_imports`, because a type checker does not follow a path extended at run time.

## Import layout

One package, one namespace. The modules sit in `fleet_helpers/modules/`, and the shim adds that folder to the app's own `src` package path. So a helper has one name, `src.<name>`, whichever form it comes in; a file of the same name in the app's `src/` wins, which is how a declared fork works; and the helpers' imports of each other need no rewrite. They are not importable as `fleet_helpers.<name>`: two names for one module would be two copies of its state. `fleet_helpers.web_components` is the one module of the package's own.

A helper never locates the app from its own `__file__`, which is in `site-packages`; it asks `repo_root()` in `src.build_info`.

The shim installs the pin itself when the package is missing, once and only inside a `.venv`. A machine that pulls the adopting commit with an older Pull has the new code and not the package, and would otherwise not start. Where it cannot install (the system Python that setup uses, or a `.venv` without pip) it does nothing, so a module that needs no helper still runs and one that does fails naming the helper. Later bumps are installed by the Pull (`src.self_update`).

## Web components

The wheel also holds every component of [`_vendored/`](../../app/webapp/static/_vendored/README.md) except the gallery, at `fleet_helpers/web/_vendored/<group>/<component>/`. An app serves them from there, at the URLs its copies had:

```python
from fleet_helpers import web_components
from src.static_mount import StampedStaticFiles, stamp_page

BUILD = web_components.stamped_build(git_sha)   # stamp_page(html, BUILD) takes the same value
app.mount("/static", StampedStaticFiles(
    directory=STATIC_DIR, build=BUILD, components=web_components.static_root()), name="static")
```

Then delete the app's `_vendored/<group>/<component>/` folders and their `[vendored]` lines. Templates and imports do not change. Server code that puts a component's markup in a page reads it with `web_components.component_file("shell/icons/icons-sprite.html")`.

- **A file the app keeps wins**, so a fork declared in `[vendored_forks]` keeps working. Remove whole component folders: a leftover file would be served next to newer ones.
- **The package version is part of every asset URL**, so a release reaches a browser that cached the old files.
- **An older package than the pin stops the app** with both versions and the command that fixes it, where it would otherwise serve a page whose scripts are missing. A newer one is accepted, which is how the release step tries a candidate.
- **An app that bundles its modules with `src.js_bundle` keeps its copies**: the bundler resolves imports inside the app's `static/` only. Without them the build fails and the page falls back to separate modules.

### Every update installs the package first

| Way to new code | What installs the pin | When the install fails |
|---|---|---|
| Update from the app's own page, and the update at startup | `src.self_update`, then `src.self_restart` before the restart | the restart is refused and the sheet says why |
| `python -m src.self_update pull` | the command itself | exit 1, naming the package |
| `git pull`, then `tray.bat --restart` or `src.restart_check` | `src.ps_script`, before anything is stopped | exit 1, and the old build keeps serving |
| `setup.bat` | the installer | setup stops |
| `git pull`, then a plain start | nothing | the app refuses to start and names the fix |

## What stays a copy

| Files | Why |
|---|---|
| `installer.py`, `installer_migrate.py`, `installer_declaration.py`, `installer_inplace.py`, `ports_scan.py` | They run before the `.venv` exists, from the system Python with `-I`, load each other by file path, and the install standard ratchet compares their bytes. |
| `usage_log_worker.js` | JavaScript, deployed inside a site's Worker bundle. |
| `app/tray/single_instance.py`, `app/tray/watchdog.py`, `app/webapp/serve.py` | Outside `src/`, so outside this package. |

## Channel, versioning and release

As for the ratchets ([ratchets-package.md](../ratchets/general/ratchets-package.md#channel)): a git tag, here `helpers-v<version>`, whose message records the wheel's SHA-256, on any host the clone lives on. The manifest is `config/helpers_package/pyproject.toml`, which holds the version. There is no sdist: the manifest reads the modules from outside its own folder. `scripts/tools/ratchets_release.py --package helpers --publish` hands the tag and the wheel to every channel.

### Versioning

- **Major**: a repo that worked yesterday could fail after the change with no edits on its side.
- **Minor**: new capability; nothing existing breaks.
- **Patch**: a fix with no change to the public surface.

Every release has an entry in [helpers-changelog.md](helpers-changelog.md) stating its kind and why.

### Release step

`scripts/tools/ratchets_release.py --package helpers` runs the gates of all adopters against the candidate under the same rules as the ratchets. An adopter without an enabled `[helpers_update]` table is unknown, because nothing there exercises the candidate. The candidate wheel carries the web components, so an app that serves them needs a test inside that gate that loads its page's scripts and stylesheets; `tests/unit/helpers/test_helpers_package.py` holds the wheel to every published component.

### Update bot

The same bot and daily job move this pin, a [committed wheel](../ratchets/general/ratchets-package.md#update-bot) included. The table takes the keys of `[ratchets_update]`; `gate` is required, since only the app's own tests exercise a helper:

```toml
[helpers_update]
enabled    = true
gate       = ["{python}", "-m", "pytest", "-q", "tests", "--ignore=tests/e2e"]
```
