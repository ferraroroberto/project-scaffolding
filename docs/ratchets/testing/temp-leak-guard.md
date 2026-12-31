# Temp leak guard

`scripts/temp_leak_guard.py` runs a test command under a private temp folder and **names every folder the command leaves behind**. It is not a baseline ratchet: it wraps the test stages of the Gate, so a leak is reported by the run that made it, and the host's temp folder gains nothing from a failing run either.

## Why

A test that makes a folder with a bare `tempfile.mkdtemp(...)` and never removes it leaves one folder per run. A gate run many times a day, in several repos at once, leaves hundreds of thousands in a month, and every tool that walks the temp folder slows down. Diffing the shared temp folder before and after a run cannot find the owner: parallel runs write to it at once, and listing a folder that large is slow. A folder the run owns lists in milliseconds, and anything in it came from that run.

## How it runs

```text
python scripts/temp_leak_guard.py -- python -m pytest -q
```

1. It reads `[temp_leak_guard]` in `.fleet.toml`. With the table absent or `enabled = false` the command runs unchanged.
2. It makes one short folder (`gate-tmp-*`) in the system temp folder. The path stays short on purpose, so a tool that builds long paths under it (Semgrep, a git fixture) does not hit the Windows path limit.
3. It runs the command with `TEMP`, `TMP` and `TMPDIR` pointing at that folder, so the command and every process it spawns create their temp files there.
4. It lists the **immediate child folders** left in the folder. These do not count:
   - the singleton tool caches `pytest-of-*`, `node-compile-cache` and `semgrep-mcp`, which an external runtime creates once per temp root;
   - any folder whose name matches an `allow` pattern.
5. It removes the whole folder in a `finally`, clearing the read-only bit first (git writes object files read-only, which Windows refuses to delete) and retrying a few times (a process that just exited can hold a folder for a moment). A run that fails, or is interrupted, still adds nothing to the host's temp folder.

A folder the removal could not delete is printed by name. A run that is killed outright, with no chance to run its `finally`, leaves its one `gate-tmp-*` folder.

## Configuration

```toml
[temp_leak_guard]
enabled = true
mode    = "report"                # "report" (default) lists and passes; "enforce" fails the stage
allow   = ["my-app-cache-*"]      # optional: folder-name patterns that may stay
```

An unknown key, a `mode` other than the two above, or an `allow` that is not a list of patterns is exit 2.

## Exit codes

| Exit | Meaning |
|---|---|
| 0 | the command passed and left nothing, or `mode = "report"` listed what it left, or the table is absent or `enabled = false` |
| 1 | the command passed but left folders, and `mode = "enforce"` |
| 2 | bad configuration, no command after `--`, or the command names no program (`test command not found: <token>`) |
| 3 | **not confirmed**: the per-run folder could not be made (the command did not run) or could not be listed, so its leaks are unknown. The Gate fails on it |
| other | the command's own failing exit code, passed through; its leftovers are still listed |

`report` is the default so that adopting the guard turns no repo red: it shows the leaks, and the owner switches to `enforce` once the list is empty.

## Where it is wired

- `scripts/verify-before-ship.ps1` runs the unit pytest stage and the browser pytest stage through it.
- `scripts/run_ratchets.py --tests <command>` runs the test command through it when `[temp_leak_guard]` is enabled, and a missing `temp_leak_guard.py` is exit 3, never an unguarded run.
- The runtime write probe's snapshot file is removed whatever the probe finds, and the Gate removes it in a `finally` when an earlier stage fails first, so a red run leaves no `runtime-write-snapshot-*.json` behind.

## Fixing a leak

The report shows each leftover folder with the first entries inside it, enough to tell a git fixture from a data folder. The three causes seen in practice:

- **A folder made at import time and never removed.** A root `conftest.py` that sets `APP_PASSWORD_FILE` or `<APP>_DATA_DIR` from `tempfile.mkdtemp(...)` needs an `atexit` removal that clears read-only bits first; the snippet is in [playwright-ui-testing.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/testing/playwright-ui-testing.md), "Isolating the runtime-data folder".
- **A per-test helper that makes a folder outside `tmp_path`.** Use `tmp_path`, or remove the folder in a `finally` or a fixture teardown.
- **A removal that silently fails.** `shutil.rmtree(path, ignore_errors=True)` leaves a git fixture behind on Windows, because its object files are read-only. Clear the read-only bit first and retry briefly; `TemporaryDirectory(ignore_cleanup_errors=True)` has the same fault on a handle that is held for a moment.

## Adopting it by hand

Copy `scripts/temp_leak_guard.py` (manifest key `temp_leak_guard`) and this page into the repo, byte for byte, and add the `[temp_leak_guard]` table. Run the repo's test command through it in the repo's gate: `python scripts/temp_leak_guard.py -- <test command>`. `adopt_ratchets.py` does not copy it, because it brackets the test command rather than running as a stage. The scaffold's own copy lives in `scripts/ratchets/`; an adopter keeps it flat in `scripts/`, and the script finds `.fleet.toml` from either place.

## What is not checked

- **Files.** Only child folders are listed; a stray file in the temp root is not a leak this guard names.
- **Folders made outside the temp variables.** A tool that ignores `TEMP`, `TMP` and `TMPDIR` writes to the host's temp folder as before; the guard cannot see it.
- **A folder a process still holds open** when the command exits. It is listed as a leak, and the final removal retries before reporting it could not be removed.
- **The shared temp folder's existing contents.** The guard never deletes a folder it did not make.
