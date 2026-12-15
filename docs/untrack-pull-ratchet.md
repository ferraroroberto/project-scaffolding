# Untrack pull ratchet

`scripts/untrack_pull_ratchet.py` is a stage of the Gate. It **fails a branch that stops tracking a live file when the Pull already deployed on the target branch could not carry that change**. It has no baseline: an untrack is a one-off event in a diff, so there is nothing to grandfather.

## The rule: an untrack is a two-release change

A fleet app updates itself through its in-page Pull (`pull_update` in the vendored `src/self_update.py`; inside `src/self_restart.py` in older copies). Every later change, including a fix to the Pull itself, reaches a machine through the Pull that machine runs **now**, not the one in the change.

Stopping tracking of a file (`git rm --cached` plus a `.gitignore` line, typical for a generated page or a machine-local config) deletes the live copy on every checkout that merges it, even though the file is ignored afterwards. A Pull that refuses that merge leaves every copy stuck: the release that would teach it to cope can only arrive through the Pull that refuses it. Deleting the file by hand does not help either, because the file is still tracked there, so the checkout turns dirty and the Pull refuses for that reason.

So stopping tracking of a file takes two releases:

1. **First**, ship a release whose Pull keeps an untracked live file (copies it aside, fast-forwards, puts it back), and land it on every machine. The vendored Pull does this from scaffold commit `dcfcefa` on; re-vendor `self_restart`, which requires `self_update`.
2. **Only then**, merge the untrack.

## What the stage checks

1. **The untracked paths:** the paths the branch removes since its merge base with the target (committed, staged, or deleted in the work tree), kept when the branch's own ignore rules ignore them. A plain delete of a file nobody ignores is not an untrack and passes.
2. **The deployed Pull:** the first of `src/self_update.py` and `src/self_restart.py` (or the declared `module`) present at the merge base. None there means the repo has no in-app Pull, and the stage passes and says so.
3. **The replay:** in a throwaway folder, an origin holds those paths and every `.gitignore` that can rule on them as the target has them; a clean live clone is made; the origin then untracks them as the branch does. The deployed module's own `pull_update` runs against the live clone in a child process, under a timeout. The repo the stage reads is never touched.

It passes only when that Pull answers `pulled` and every live file is still on disk with its bytes.

### `untrack-not-pullable`

The deployed Pull refused, failed, kept a file aside, or pulled but lost a file. The output names the paths, the module and merge base, the Pull's own answer, and the first release to ship. Fix: split the change. Ship the Pull first (re-vendor `self_restart` at `dcfcefa` or later), land it everywhere, then merge the untrack.

## When a Pull refuses anyway

Every answer of the Pull but `pulled` carries `recovery`, the next step for its cause, and the restart sheet and the startup toast show it after the reason. Where the app could not finish the pull itself, that step is the same pull from a terminal, which keeps live files aside just the same:

```text
python -m src.self_update pull     # in the app's folder, with the app's own Python (its .venv)
```

It fetches, keeps aside every live file the update stops tracking, fast-forwards, puts them back and prints the answer as JSON; it exits 0 only on `pulled`. A copy deployed before the terminal pull existed has no such command: fast-forward it with `git fetch` and `git merge --ff-only`, after copying each file the update stops tracking aside, and put the copies back afterwards. On a fleet machine `fleet-config`'s `untrack_guard.py fast-forward` does exactly that.

## Configuration

```toml
[untrack_pull_ratchet]
enabled = true
module  = "src/self_update.py"    # optional; default: the first of src/self_update.py, src/self_restart.py
base    = "origin/main"           # optional; default: origin's default branch
```

## What is not checked

- **Machines that have not updated yet.** The stage replays the Pull on the target branch, the best record of what was shipped. Landing that release on every machine before merging the untrack is the human half of the rule.
- **Other reasons a Pull refuses.** The replay is a clean checkout with only the untracked paths; a machine with local edits still reads `dirty`.
- **Nested ignore rules beyond the paths' own folders.** The replay carries the root `.gitignore` and the one in each parent folder of an untracked path; global excludes and `.git/info/exclude` are machine-local and not replayed.

## Exit codes

| Exit | Meaning |
|---|---|
| 0 | pass, nothing untracked, no deployed Pull, or the table is absent or `enabled = false` |
| 1 | `untrack-not-pullable`: the deployed Pull would not keep a live file this branch untracks |
| 2 | bad configuration: an unknown key, an empty `module` or `base`, `.fleet.toml` that does not parse |
| 3 | **not confirmed**: git unusable, no merge base with the target (not fetched), a replay that could not be built, or a deployed module that did not load, answer or finish in time. The gate fails on it: unknown is blocked |

`--init` and `--update-baseline` are accepted, so `adopt_ratchets.py` can run the stage like any other ratchet; they check the branch and write nothing.
