# fleet-ratchets package

The gate ratchets of project-scaffolding as one versioned package. Each ratchet measures one kind of debt, records today's count in a committed baseline under `.ratchets/`, and fails the gate only when the count rises. The package holds every ratchet script, `security_rules.yaml` as package data, the security contract helper (`fleet_ratchets.security_contract`) with the contract test template, and the ratchet docs under `fleet_ratchets/docs/`. It is standard library only and needs Python 3.11 or newer.

## Pin it

One line in the repo's requirements file, naming the release wheel:

```
fleet-ratchets @ https://github.com/ferraroroberto/project-scaffolding/releases/download/ratchets-v1.0.0/fleet_ratchets-1.0.0-py3-none-any.whl
```

An update edits the version in that one line (it appears twice: in the tag and in the wheel name). The same release can be installed from the tag instead, which builds the wheel from source:

```
fleet-ratchets @ git+https://github.com/ferraroroberto/project-scaffolding@ratchets-v1.0.0
```

## Channel

Each release is a git tag `ratchets-v<version>` on this public repository, with the built wheel attached to its GitHub release. There is no package index account to hold. A repo hosted on GitLab, or anywhere else, installs it over plain HTTPS with the line above and needs no GitHub account; a machine with no route to GitHub installs the same wheel from a local folder (`pip install --no-index --find-links <folder> fleet-ratchets==1.0.0`).

## Call it from the gate

Run from the repo root (the folder holding `.fleet.toml`, or one under it). Installed, a ratchet serves the repo it is run in, never the folder the package sits in.

<!-- bare-command-exempt: runs in the adopting repo's own environment, whichever interpreter that is -->
```
python -m fleet_ratchets.run_ratchets                              # every enabled stage, in stage order
python -m fleet_ratchets.run_ratchets --tests python -m pytest -q  # plus the runtime write probe around the tests
python -m fleet_ratchets.run_ratchets --files src/app.py           # per-file stages on the named files only
python -m fleet_ratchets.security_ratchet --init                   # any one ratchet, any of its modes
```

`fleet-ratchets` on `PATH` is the same as `python -m fleet_ratchets.run_ratchets`. Every ratchet keeps the command-line shape of its vendored copy: the same modes (`--init`, `--update-baseline`, `--update-baseline --allow-additions`), the same `.fleet.toml` table, the same baseline file and the same exit codes:

| Exit | Meaning |
|---|---|
| 0 | pass, or the stage is not enabled |
| 1 | a measure rose (a new hit), or the baseline is missing |
| 2 | bad configuration, baseline or arguments |
| 3 | not confirmed: the stage could not establish its result; never a pass |

A repo moving from vendored copies deletes them and their `[vendored]` lines in the same change that adds the pin; the per-ratchet docs in `docs/` still describe every rule.

## Versioning

Semantic Versioning, starting at 1.0.0: under 0.x every release may break, so a rule that lets a patch or minor update merge itself means nothing before 1.0.0.

- **Major**: a repo that worked yesterday could fail after the change with no edits on its side.
- **Minor**: new capability; nothing existing breaks.
- **Patch**: a fix with no change to the public surface.

Every release has an entry in [ratchets-changelog.md](ratchets-changelog.md) stating its kind and why. The version lives once, in `pyproject.toml` at the repo root.

## Update bot

`fleet_ratchets.update_bot` moves the pin when a newer release is tagged, so a bump costs a review, not an edit. A repo switches it on with a committed table in `.fleet.toml`; the merge switch sits there too, so turning it on is itself a reviewed change:

```toml
[ratchets_update]
enabled    = true
auto_merge = false        # true: a passing patch or minor merges itself; a major never does
forge      = "github"     # github (gh) | gitlab (glab) | none (push the branch only)
remote     = "origin"     # where the bump branch goes and the forge project is read from
base       = "main"
gate       = ["{python}", "-m", "fleet_ratchets.run_ratchets"]   # {python} is the repo's .venv interpreter
# requirements = "requirements.txt"; gate_timeout = 1800 (seconds); source = the release repo
```

Each run, for each repo named with `--repo` (default: the working folder):

1. It reads the pinned version and lists the source's `ratchets-v<X.Y.Z>` tags over plain git, so reading needs no forge account and works from any host. Nothing newer: `BUMP=none`.
2. A `ratchets-bump/v<X.Y.Z>` branch already on the remote means the bump is open or was handled: `BUMP=exists`, and nothing more, so a daily job never opens a second one.
3. It reads the release's changelog entry from the tag. The kind is the version's (major, minor or patch), or the entry's when that is stricter.
4. It cuts the branch in a temporary worktree off the remote's base, moves the pin, and runs the gate there against the new release: the tagged package is installed into a temporary folder put first on `PYTHONPATH`, so the repo's own `.venv` is never changed. Exit 0 is pass, 3 or a timeout is unknown, anything else is fail.
5. It pushes the branch and opens the pull request (merge request on GitLab), whose body links the changelog entry, quotes its reason, and states the gate result and the merge decision. The gate's output goes to the bot's own log, never into the pull request.
6. It merges only when `auto_merge` is on, the bump is a patch or a minor, the release has its changelog entry and the gate passed, and it reports `merged` only once the forge says the request is merged. Everything else stays open for a person.

Every run prints one `BUMP=<disabled|none|exists|opened|pushed|merged|error>` line per repo. Exit 0: nothing to do, or a request left as the rules say. Exit 1: the gate failed, or a step did. Exit 2: bad configuration. Exit 3: a result could not be established (gate unknown, merge not confirmed), never a pass.

Where a repo has no CI, a local scheduled job runs it (the fleet runs one daily launcher job over the pinning repos): `python -m fleet_ratchets.update_bot --repo <repo> [--repo <repo> ...]`, or `scripts/ratchets/update_bot/bump.py` from a project-scaffolding checkout, which needs nothing installed. A repo on GitLab sets `forge = "gitlab"` and its GitLab remote and goes through `glab`; `forge = "none"` pushes the branch for a forge the bot does not drive. `--source <repo or URL>` points a run at another release repo, which is how a sandbox release is tried without tagging this one.

The gate builds the new release from its tag, but the security stage also audits the pinned wheel URL, so the wheel has to be attached to the release before the bot's next run: until that URL resolves the gate reads unknown (exit 3) and the pull request stays open. A release whose wheel is attached, and whose changelog entry names its kind, gives a bump pull request with a verdict: a passing patch or minor merges itself where `auto_merge` is on, a passing major stays open, and a failing gate stays open whatever the kind.

## New rules ship warn-first, except security

A rule a ratchet adds after 1.0.0 is listed in `WARN_FIRST` in `ratchet_baseline.py`. Until a repo switches it on, the ratchet prints its hits as `WARN (warn-first rule, not failing)`, keeps them out of the baseline, and does not fail; so a release that adds a rule is a minor, not a major. To switch one on, add its name to `switch_on` in the ratchet's table, then run that ratchet once with `--update-baseline --allow-additions`: the baseline absorbs what exists, and from then on a new hit fails like any other.

```toml
[personal_data_ratchet]
enabled   = true
switch_on = ["<rule>"]
```

The security ratchet is the one exception. Its scanners (ruff's bandit codes, Semgrep with its registry packs, pip-audit, gitleaks) and their rules are not pinned by the package, and `security_rules.yaml` is never warn-first: a rule a scanner or the package adds is judged like any new finding, so a new High finding, or one in a file the change touches, fails at once. Every such failure prints a `security ratchet: FAIL (security baseline)` line, so a gate log tells it apart from any other stage's failure.
