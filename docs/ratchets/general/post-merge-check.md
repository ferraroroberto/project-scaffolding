# Post-merge check

The update bot merges a package bump when the repo's gate passes on it ([ratchets-package.md](ratchets-package.md#update-bot)). `update_bot/post_merge.py` is the net behind that merge: it judges the base branch the bump landed on, and a red one reaches the fleet's chief as an event that names the bump. The bot runs it over its own repos at the end of every run, so a repo on the bot needs no setup and no CI.

## The signal per repo class

| Repo class | Signal after a merge without this check | What was missing | What closes it |
|---|---|---|---|
| Public, in the Mac nightly | the nightly runs the unit and e2e suites on `main`, and a red one is a `ci-failed` event | it runs no ratchet, and the event names a commit, not the bump | this check runs the repo's gate; the issue and the job event name the bump |
| Public, not in the nightly (`skip_reason`, or no `[ci.nightly]`) | none | everything | this check |
| Private, with a hosted workflow | a red run on `main` is a `ci-failed` event | the workflow need not run the ratchets, and the event does not name the bump | this check |
| Private, no workflow | none | everything | this check |
| Pins a package, but is not on the bot's `--repo` list | none, and no bump either | everything | add the repo to the job's list |
| The scaffold itself | its own gate and the nightly | nothing: it pins no package | not needed |

## What it checks

A bump is read from git: the newest commit of the last three days (`--days`) on the remote's base that raised a pin. It counts whoever merged it: the bot, app-launcher's Packages card or a person. The check works in a detached worktree of the base's tip in a temporary folder, never in the repo's checkout.

| Check | What it catches that the bump's own gate cannot |
|---|---|
| **resolve**: `pip install --dry-run` of the requirements file under the repo's own interpreter | a new dependency that conflicts, and a Python or platform the release does not support. The bump gate installs the release with `--no-deps` into a temporary folder, so it meets none of them |
| **imports**: every name the tracked Python files import from the package, imported against the release and its dependencies | a script that runs later, such as a scheduled job, and imports what the release dropped. An import that did not work with the previous release either is not counted |
| **gate**: the repo's update gate against every release the tip pins, with `FLEET_SECURITY_SCAN=full` | two merges that each pass and fail together, and a rule that bites in a file the bump did not touch |

The bump's own gate also sets `FLEET_SECURITY_SCAN=full`, so a new security rule with a real hit holds the bump instead of merging it. When the tip's tree is the one that gate passed on, its answer counts and the gate does not run twice.

A gate that fails runs once more, since one flaky test is not a red base. A second failure is asked of the release before the bump, on the same tree: if that passes, the bump is the cause; if it fails too, the base is red for another reason, and it is raised all the same and says so.

## What it does

- **Red base**: one issue in the repo, titled `main is red after the bump to <package> <version>` and labelled `ci-red-main`, which the chief's drain queues ahead of its other work. The run exits 1, so the scheduled job fails and its last line, `RED=<n> ...`, names the repo and the bump in the job's own event. An issue that cannot be filed (a forge other than GitHub) leaves that event as the alert, and the next run tries again.
- **Revert**: when the bump is the cause, a `<ratchets|helpers>-bump-revert/v<version>` branch and a pull request that revert it. The check never merges it and never force-pushes: fixing the repo for the release is often the better answer, and that choice is the reviewer's. A pin that moved together with other changes is not reverted.
- **Hold**: a release that broke a repo is recorded, and the bot reports `BUMP=held` instead of bumping that repo to it again. The next release is tried as usual.
- **Unknown**: a check that gave no answer (no `.venv`, no network, a gate that exits 3) exits 3 and is named in an `UNCONFIRMED=` line. It is tried again at every run while the bump is in the window, and never reads as a pass.
- **Over**: the first run in which the checks pass, or the pin is no longer the broken one, closes the issue with the commit it judged.

The same red or unknown state is raised once: later runs print it and exit 0. The record is one file per repo under `<state root>/fleet-ratchets/post-merge/` (state root: `FLEET_DATA_ROOT`, else the fleet's runtime data folder). The issue names checks, states and commits only; output stays in the job's local log, because a repo may be public.

By hand, `scripts/ratchets/update_bot/post_merge.py --repo <repo> --no-issue` reports and changes nothing.

## What it does not cover

- **A process that still runs the old release, and a `.venv` that still holds it.** A merge installs nothing and restarts nothing.
- **An advisory published later, and the weekly-tier checks.** The daily security scan and the weekly sweep read the base branch and file their own issue ([ratchet-catalog.md](ratchet-catalog.md#tiers)).
- **A break only the Mac shows.** The nightly raises it, without the bump's name.
