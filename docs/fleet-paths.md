# Fleet paths

`src/fleet_paths.py` (manifest key `fleet_paths`) answers where the fleet's own places are on this machine: the config repo, its Python, the folder holding the repos and any sibling repo. Fleet code asks it instead of spelling one machine's absolute path, so the same code runs whatever the config repo is called, whichever drive the repos sit on and under whichever agent harness. The decision it implements is the architecture decision "Fleet paths are resolved, never hard-coded to one machine" in [architecture-decisions.md](architecture-decisions.md).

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

`src/fleet_root.py` is the older fleet-root resolver that the [conventions ratchet](conventions-ratchet.md)'s `no-drive-path` fix points at. It reads `~/.config/fleet/fleet.toml` and raises `FleetRootError` instead of returning `unknown`. Both ship side by side while the fleet-paths rollout runs, so nothing that imports `fleet_root` changes in this stage. How the two converge is decided in the rollout's later stages.

Tests: `tests/locations/test_fleet_paths.py`.
