# Gate hosts: run a gate on another machine

`scripts/ci/remote_gate.py` runs a repo's gate on another machine over SSH and reports one verdict. A **gate host** is any macOS or Linux machine set up as below; the PC keeps a private alias for each. The gate on the PC stays the default: a repo is sent only when its `.fleet.toml` has a `[ci.remote_gate]` table, and any answer other than pass or fail means "run it here instead".

```sh
.venv/Scripts/python.exe scripts/ci/remote_gate.py --host mac --smoke                       # is this host set up?
.venv/Scripts/python.exe scripts/ci/remote_gate.py --host mac --repo-dir <checkout>         # run that checkout's gate
.venv/Scripts/python.exe scripts/ci/remote_gate.py --host mac --repo-dir <checkout> --log-lines 80   # with the end of the log on a red
```

## Set up a macOS host

On the Mac, in Terminal, as the user the gates will run as:

1. Install the command line tools, which bring `git` and `/usr/bin/python3`: `xcode-select --install`.
2. Install the Python version your repos name, and Node for the ratchets that use `npx`. With Homebrew: `brew install python@3.14 node`. A Mac that is already the nightly's runner has Python in the runner's tool cache, and that one is found first.
3. Turn on SSH: System Settings → General → Sharing → Remote Login, for this user only.
4. Keep it awake: `sudo pmset -a sleep 0`.

Then continue with "Connect the PC".

## Set up a Linux host

On a fresh Ubuntu or Debian machine (a VPS or a spare box), as root:

```sh
apt-get update
apt-get install -y git openssh-server python3 curl ca-certificates procps nodejs npm
useradd -m -s /bin/bash gate
```

Then as the `gate` user, install the Python version your repos name:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
~/.local/bin/uv python install 3.14
```

A repo whose gate drives a browser also needs the browser's system libraries, once, as root: `npx playwright install-deps chromium`. The browser itself is installed by the gate run.

On a machine reachable from the internet, allow key logins only: `PasswordAuthentication no` in `/etc/ssh/sshd_config`, then `systemctl reload ssh`. Better still, let only your private network reach port 22.

The `gate` user needs no sudo and no credential of any kind: the gate runs whatever the repo's tests do, so give it nothing worth taking.

## Connect the PC

1. Put the PC's public key on the host: append the content of `~/.ssh/id_ed25519.pub` to `~/.ssh/authorized_keys` of the host's user (folder mode 700, file mode 600).
2. Connect once by hand, `ssh <user>@<host>`, and accept the host key. The runner never answers a prompt, so an unknown host key reads as `unreachable`.
3. Register the host on the PC under an alias. The address stays on this machine: never put it in a repo, an issue or a PR.

   ```powershell
   [Environment]::SetEnvironmentVariable("REMOTE_GATE_HOSTS", "vps=<user>@<host>", "User")
   ```

   Several hosts are separated by `;`. The alias `mac` falls back to `MAC_PREMERGE_HOST`, so a PC that already runs the [pre-merge check](mac-runner.md#pre-merge-check) needs nothing new. The target may also be a `Host` name from `~/.ssh/config`, which is where a port or a separate key goes. A caller that keeps its own host list passes `--destination` instead. Programs read the variable when they start, so restart the ones that should see it.
4. Run the smoke test: `remote_gate.py --host vps --smoke`. It sends a throwaway repo with two tests, so a pass proves SSH, the lock, Python, a package install and the skip list together. Expect:

   ```text
   REMOTE_GATE_SKIP=skipped test_smoke.py::test_skips the smoke test skips one on purpose
   REMOTE_GATE=pass reason=ok host=vps tree=<hash> skipped=1 seconds=<n>
   ```

Nothing else is installed on the host. The runner sends its own host half on every run, so there is no copy to update.

## What a run does

1. **Hashes the checkout** as it is on disk, committed or not and without ignored files, the same way `fleet-config`'s gate evidence does. The hash in the verdict is therefore the one the evidence is bound to.
2. **Sends that tree** as a git bundle over SSH. The bundle holds at most two commits, the merge base with `origin`'s default branch and the tree under test, so a stage that diffs against `origin/main` sees the change's own files. The repo's history is not sent.
3. **Takes the host's lock** before reading the bundle, so a busy host answers at once.
4. **Checks the tree out** in a disposable folder and hashes it again. A different hash ends the run as `tree-mismatch`.
5. **Prepares a venv**, cached per Python version, requirement files and pins. The pins are the versions in the checkout's own `.venv`, so the host judges with the same tools as the PC even where the requirement files give only a lower bound.
6. **Runs the declared commands** in order and stops at the first that is not green.
7. **Hashes the tree once more**, frees the lock and deletes the folder.

## The verdict

```text
REMOTE_GATE_SKIP=<stage|skipped|deselected> <what> <why>
REMOTE_GATE=<pass|fail|unknown> reason=<code> host=<alias> tree=<hash> skipped=<n|unknown> seconds=<n> [detail=...]
```

Exit code 0 is pass, 1 fail, 3 unknown. There is one `REMOTE_GATE_SKIP` line for everything the host did not run: a `stage` the table lists in `not_run`, a test that `skipped` itself, and a test `deselected` by an option such as `-m "not windows_only"`. A gate may run pytest in several passes: a test any pass ran is not listed. `skipped=unknown` means no pytest run reported, so the list of tests cannot be vouched for. Folders passed to `--ignore` are not tests pytest saw: name them in `not_run`.

| `reason` | Verdict | Meaning |
|---|---|---|
| `ok` | pass | every command was green on this tree |
| `gate-failed` | fail | a command exited with a code other than 0 or 3; `detail` names it |
| `not-confirmed` | unknown | a command exited 3, the fleet's code for "could not establish" (a missing scanner, for example) |
| `busy` | unknown | the lock is held, or the nightly runner is running a job |
| `unreachable`, `ssh-failed` | unknown | SSH did not connect (15 seconds), or the connection was lost |
| `timeout` | unknown | the commands ran past `timeout_s`, or the run past the time a host may be held |
| `tree-mismatch`, `tree-changed` | unknown | the host had another tree, or the gate changed the files it was testing |
| `disk-full`, `disk-unknown` | unknown | the host is below the free-space floor for a new environment, or its free space could not be read ([Disk space](#disk-space)) |
| `no-python`, `install-failed`, `command-not-started` | unknown | the host lacks something; `detail` says what |
| `not-adopted`, `bad-table` | unknown | no `[ci.remote_gate]` table, or one that cannot be used; nothing was sent |
| `no-host`, `bad-host`, `bad-repo` | unknown | the alias is not registered here, or a name has characters that are not allowed |
| `tree-unreadable`, `tree-too-big`, `pins-unreadable` | unknown | the checkout could not be packed; nothing was sent |
| `transfer-failed`, `git-failed`, `lock-unknown`, `runner-state-unknown`, `host-error`, `no-verdict` | unknown | something broke on the way or on the host |
| `skips-missing` | unknown | smoke test only: the host did not report the test that skips on purpose |

Unknown is never a pass. The verdict and skip lines hold no address, user or home folder, so they can go in a PR; a log printed with `--log-lines` stays private.

## The `[ci.remote_gate]` table

```toml
[ci.remote_gate]
python       = "3.14"                          # required: the version the venv is built with
requirements = ["requirements.txt"]            # installed into the cached venv
commands     = [                               # required: the gate without PowerShell, one argument list per command
    ["python", "-m", "ruff", "check", "."],
    ["python", "-m", "pytest", "-q", "-m", "not windows_only"],
]
browsers     = ["chromium"]                    # optional: chromium, webkit, firefox; needs playwright in the requirements
samples      = "config"                        # optional: folder of *.sample.* files copied to their ignored live names
not_run      = ["tests/e2e: needs the tray"]   # stages of the gate left out here, each with why; listed in every result
timeout_s    = 1200                            # optional: all commands together (1200 is the default, 1500 the most)
```

Commands run in the checkout without a shell; `python` is the venv's, and `.venv/bin/python` works too. Use `["bash", "-c", "..."]` where a shell is needed. An unknown key is an error, so a typo is not silently ignored.

To adopt it in a repo:

1. List the stages of the repo's gate as `commands`. Put a stage that cannot run elsewhere in `not_run`.
2. Mark tests that need Windows with `windows_only` ([windows-only ratchet](../ratchets/testing/windows-only-ratchet.md)) and leave them out with `-m`.
3. Run it with `--log-lines 80` until it passes, and read the skip list: it is exactly what a remote pass does not cover.
4. Add a test that every stage of the local gate is in `commands` or `not_run`, as `tests/unit/gate/test_remote_gate.py` does here, so a new stage cannot be missed.

pytest is worth running with `-o faulthandler_timeout=120 -o faulthandler_exit_on_timeout=true`: a test that hangs only on the other platform then names itself instead of using up the time.

## On the host

| Path | What | Removed |
|---|---|---|
| `~/.mac-ci-lock` | the one lock, shared with the Mac nightly and the [pre-merge check](mac-runner.md#pre-merge-check) | after each run |
| `~/remote-gate-cache/<repo>/` | the repo's newest cached venv | when a newer one is built, or 14 days after it was built |
| `~/remote-gate-results/<repo>/<time>/gate.log` | the full log | after 14 days |
| a `remote-gate.*` folder in the temp folder | the checkout and everything the gate writes | after each run |

A run holds the lock for at most 38 minutes, below the 40 after which the nightly treats a lock as abandoned. A host serves one gate at a time.

If a machine loses power in the middle of a run, the lock stays behind and the host answers `busy` with the lock's owner and age. The next run takes over a lock older than 100 minutes. To free it sooner, check that no gate is running and delete the folder.

## Disk space

Both environment caches (`~/remote-gate-cache` and the pre-merge check's `~/mac-premerge-cache`) keep one environment per repo: when a new one is finished, the repo's older ones are deleted. Two branches with different requirements therefore rebuild in turn, which costs an install and no disk. Copies that share files through `uv` would avoid that rebuild, but would add a tool to every host and change how each repo's requirements resolve.

`scripts/ci/gate_disk.py` looks at the free space before an environment is built. The levels are the ones the local LLM hub's health check already warns at for the same machine (`disk_free_percent`), so the hub is where a filling disk shows first:

| Free | Result |
|---|---|
| under 15% | `DISK=low` in the pre-merge log and the cleanup report; the hub shows its warning |
| under 5% | no new environment is built: the verdict is unknown, with the free space and the cleanup script's name. A cached environment is still used |

`scripts/ci/gate_host_cleanup.py` frees what builds up elsewhere. Run it from the PC, on a disposable clone:

<!-- bare-command-exempt: runs on the gate host, under its own interpreter -->
```sh
ssh <host> 'd=$(mktemp -d) && git clone -q --depth 1 https://github.com/<owner>/project-scaffolding "$d" && python3 "$d/scripts/ci/gate_host_cleanup.py"; rm -rf "$d"'
```

That only reports: each path with its size and why it is rebuildable. Read the list, then run it again with `--apply` after the script's name. It then takes the lock, refuses while a job runs, lists again and removes that list. It selects only:

- environments other than the newest finished one of each repo, in both caches;
- Playwright browsers beyond the newest two revisions of each;
- the pip download cache;
- temp folders of the fleet's test suites, Playwright and pip, untouched for a day;
- on a Mac, the data of simulators that are shut down, and a simulator runtime with no recorded use when another runtime of that platform has one.

A simulator with apps installed on it is listed as `KEEP`, since those were put there by hand; `xcrun simctl erase <id>` clears it once nobody needs them. The last line is `CLEANUP=report|applied|partial|refused`, exit 0, 0, 1 and 3.
