# Fleet paths

`src/fleet_paths.py` (manifest key `fleet_paths`) answers where the fleet's own places are on this machine: the config repo, its Python, the folder holding the repos and any sibling repo. Fleet code asks it instead of spelling one machine's absolute path, so the same code runs whatever the config repo is called, whichever drive the repos sit on and under whichever agent harness. The decision it implements is the architecture decision "Fleet paths are resolved, never hard-coded to one machine" in [architecture-decisions.md](../architecture-decisions.md).

## Where the answer lives

Each machine keeps its answer once, in the harness-neutral folder `~/.fleet`, written only by the config repo's own installer:

- `fleet.toml` — `version = 1`, `config_kind` (`fleet-config` or `fleet-config-lite`), `config_home`, `fleet_root`, `written_by`, `written_at`;
- `config/`, `venv/`, `root/` — junctions to the config repo, its `.venv` and the fleet root, for text an agent runs in a shell (`~/.fleet/venv/Scripts/python.exe`, `~/.fleet/root/<repo>`).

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

## Relation to `fleet_root.py`

`src/fleet_root.py` is the older fleet-root resolver that the [conventions ratchet](../ratchets/code/conventions-ratchet.md)'s `no-drive-path` fix points at, and `google_oauth` needs it. It keeps its public API (`fleet_root()` returning a `Path`, `FleetRootError`, `fleet_config_path()`) and delegates to `fleet_paths`, so every adopter that imports it keeps working; its manifest key `requires` `fleet_paths`.

The order is `FLEET_ROOT`, then `~/.fleet/fleet.toml`, both through `fleet_paths`; then the older `~/.config/fleet/fleet.toml` key `root`; then `fleet_paths`' marker walk; then the nearest `.git` above the module. Where `fleet_paths` reports `unknown`, `fleet_root` raises `FleetRootError` with its reason, but only when a variable or a `fleet.toml` was there to read, so a set-but-wrong value never falls through to a later step. A new caller uses `fleet_paths` directly.

Tests: `tests/unit/locations/test_fleet_paths.py`, `tests/unit/locations/test_fleet_root.py`.
