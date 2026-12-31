# Fleet paths

`src/fleet_paths.py` (manifest key `fleet_paths`) answers where the fleet's own places are on this machine: the config repo, its Python, the folder holding the repos and any sibling repo. Fleet code asks it instead of spelling one machine's absolute path, so the same code runs whatever the config repo is called, whichever drive the repos sit on and under whichever agent harness. The decision it implements is the architecture decision "Fleet paths are resolved, never hard-coded to one machine" in [architecture-decisions.md](../architecture-decisions.md).

## Where the answer lives

Each machine keeps its answer once, in the harness-neutral folder `~/.fleet`, written only by the config repo's own installer:

- `fleet.toml` — `version = 1`, `config_kind` (`fleet-config` or `fleet-config-lite`), `config_home`, `fleet_root`, `written_by`, `written_at`;
- the same file may hold two keys the shared packages read and `fleet_paths` ignores: `scaffold_source`, the project-scaffolding clone (a URL or a folder) this machine takes releases from, and `gitlab_hosts`, a list of hosts that run GitLab under another name ([the update bot](../ratchets/general/ratchets-package.md#update-bot)). They are written by hand, and an installer that rewrites the file drops them, so check them after a re-install;
- `config/`, `venv/`, `root/` — junctions to the config repo, its `.venv` and the fleet root, for text an agent runs in a shell (`~/.fleet/venv/Scripts/python.exe`, `~/.fleet/root/<repo>`).

Only one installer writes the folder on a machine: `fleet-config`'s `install.ps1` on a full machine, the lite config repo's `install.ps1` on a lite machine (`fleet-config-lite`, or a clone under another name). The lite launcher's Copilot installer only reads it and warns when its own location disagrees.

Text an agent executes names it in the form its shell expands: `~/.fleet/...` in Git Bash, PowerShell 7 and Python; `"$env:USERPROFILE/.fleet/..."` in Windows PowerShell 5.1, which does not expand `~` for a native program; `%USERPROFILE%\.fleet\...` in cmd.exe. Hook wiring files (the Claude settings template, the Codex hooks file, the Copilot hook file) are instead rendered by the installer with resolved absolute paths, because the shell a harness runs hooks under is not known; they are machine-local install output, so a hook-wiring edit needs a re-install.

`FLEET_HOME` redirects the folder. It replaces `~/.fleet` rather than adding to it, so a test pointed at a scratch home never reads the real one.

## Resolution order

| Path | 1. environment | 2. `fleet.toml` key | 3. fallback |
|---|---|---|---|
| `config_home()` | `FLEET_CONFIG_HOME` | `config_home` | none: the config repo's folder name cannot be assumed |
| `fleet_root()` | `FLEET_ROOT` | `fleet_root` | the parent of the repo holding the nearest `.fleet.toml` above the module |
| `repo(name)` | from `fleet_root()` | | |
| `config_python()` | from `config_home()`: its `.venv` interpreter | | |

A step with no answer (variable unset, no file, no key) passes to the next. A step that answers with something unusable (not absolute, not a directory, a file that does not parse, a `version` other than 1, Python older than 3.11 reading the file) stops there. Either way, when no usable answer is found the result is unresolved: its `path` is `None`, its `source` is `unknown` and its `reason` says why. A caller reports that as `unknown`, never as a guess.

## Using it

```python
from src.fleet_paths import config_python, repo

hub = repo("local-llm-hub")
if hub.path is None:
    logger.warning("⚠️ local-llm-hub location unknown: %s", hub.reason)
```

Each call returns a `Resolved` (`name`, `path`, `source`, `reason`, `known`) and resolves afresh, so a changed environment is seen at once.

From a shell:

```
.venv/Scripts/python.exe -m src.fleet_paths --json [--repo <name> ...]
```

prints every path with its source and reason, and exits 0 when all resolve, 3 when any is `unknown`.

## Data folders

A folder that holds data is not a fleet path. `fleet_paths` does not resolve it and `fleet.toml` has no key for it: the installer rewrites that file whole, and each kind already has one owner.

| Folder | Resolved by | When nothing is set |
|---|---|---|
| Runtime data (SQLite and other fsync-heavy state) | `src/runtime_data.py`: the app's own overrides, then `FLEET_DATA_ROOT` | its documented per-OS default |
| Temp and scratch files | the operating system: `tempfile.gettempdir()` in Python, the session's scratch folder or the shell's temp variable in agent text; `TMP`/`TEMP` or `TMPDIR` moves it | the system default |
| Backup destinations | the backup tool's machine-local config | not configured: the tool says so, because a destination on another drive cannot be derived |
| Cloud-sync folders | the reading app's ignored config, else the variable the sync client sets (`OneDrive`) | not configured |
| Archive and download folders | the reading app's ignored config | not configured |

"Not configured" is its own reported state. A literal drive path is never the fallback, even one checked for existence first, because it answers only on the machine it was written on. A tracked sample file shows the key with a placeholder value.

## Relation to `fleet_root.py`

`src/fleet_root.py` is the older fleet-root resolver that the [conventions ratchet](../ratchets/code/conventions-ratchet.md)'s `no-drive-path` fix points at, and `google_oauth` needs it. It keeps its public API (`fleet_root()` returning a `Path`, `FleetRootError`, `fleet_config_path()`) and delegates to `fleet_paths`, so every adopter that imports it keeps working; its manifest key `requires` `fleet_paths`.

The order is `FLEET_ROOT`, then `~/.fleet/fleet.toml`, both through `fleet_paths`; then the older `~/.config/fleet/fleet.toml` key `root`; then `fleet_paths`' marker walk; then the nearest `.git` above the module. Where `fleet_paths` reports `unknown`, `fleet_root` raises `FleetRootError` with its reason, but only when a variable or a `fleet.toml` was there to read, so a set-but-wrong value never falls through to a later step. A new caller uses `fleet_paths` directly.

Tests: `tests/unit/locations/test_fleet_paths.py`, `tests/unit/locations/test_fleet_root.py`.
