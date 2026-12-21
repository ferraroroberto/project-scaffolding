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

## New rules ship warn-first, except security

A rule a ratchet adds after 1.0.0 is listed in `WARN_FIRST` in `ratchet_baseline.py`. Until a repo switches it on, the ratchet prints its hits as `WARN (warn-first rule, not failing)`, keeps them out of the baseline, and does not fail; so a release that adds a rule is a minor, not a major. To switch one on, add its name to `switch_on` in the ratchet's table, then run that ratchet once with `--update-baseline --allow-additions`: the baseline absorbs what exists, and from then on a new hit fails like any other.

```toml
[personal_data_ratchet]
enabled   = true
switch_on = ["<rule>"]
```

The security ratchet is the one exception. Its scanners (ruff's bandit codes, Semgrep with its registry packs, pip-audit, gitleaks) and their rules are not pinned by the package, and `security_rules.yaml` is never warn-first: a rule a scanner or the package adds is judged like any new finding, so a new High finding, or one in a file the change touches, fails at once. Every such failure prints a `security ratchet: FAIL (security baseline)` line, so a gate log tells it apart from any other stage's failure.
