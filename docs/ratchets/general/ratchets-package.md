# fleet-ratchets package

The gate ratchets of project-scaffolding as one versioned package. Each ratchet measures one kind of debt, records today's count in a committed baseline under `.ratchets/`, and fails the gate only when the count rises. The package holds every ratchet script, the security rules (`security_rules/`) as package data, the security contract helper (`fleet_ratchets.security_contract`) with the contract test template, and the ratchet docs under `fleet_ratchets/docs/`. It is standard library only and needs Python 3.11 or newer.

## Pin it

One line in the repo's requirements file. `<scaffold clone URL>` is any project-scaffolding clone the repo can reach with git, on GitHub, GitLab or another host:

```
fleet-ratchets @ git+<scaffold clone URL>@ratchets-v7.2.0
```

pip builds the wheel from the tag, so the machine needs `hatchling==1.27.0` from its package index. The credential comes from git's own credential helper, never from the line. The security ratchet flags any pin on a tag, so put `# security-exempt: the scaffold's own release tag` on the line above.

Three channels carry the same release. The update bot moves all three:

| Channel | Pin line | Needs |
|---|---|---|
| git (the default) | `fleet-ratchets @ git+<scaffold clone URL>@ratchets-v<version>` | a clone that carries the release tags; nothing is published |
| package index | `fleet-ratchets==<version>` | an index this machine's pip configuration names: a GitLab project's package registry, or a wheelhouse folder (`find-links`). The location never goes in the repo |
| file | `fleet-ratchets @ <release URL>/<wheel>`, or a wheel committed in the repo, `file:./<folder>/<wheel>` | the release asset's host at install time, or nothing at all for a committed wheel |

A GitHub release asset is pinned by its URL:

```
fleet-ratchets @ https://github.com/ferraroroberto/project-scaffolding/releases/download/ratchets-v7.2.0/fleet_ratchets-7.2.0-py3-none-any.whl
```

## Channel

A release is the git tag `ratchets-v<version>` plus the digests recorded in the tag's message (`commit=`, `wheel_sha256=`, `sdist_sha256=`). A host is only a transport: any clone that carries the tag can install, verify and bump with no forge account, and no host is the canonical one.

**A clone must carry the release tags.** An import, or a push of `main` alone, brings none, and the bot then reports `BUMP=unknown`. Push them with the branch, and check that they arrived:

```sh
git push <remote> main "refs/tags/ratchets-v*" "refs/tags/helpers-v*"
git ls-remote --tags <remote> "refs/tags/ratchets-v*" "refs/tags/helpers-v*"
```

To bring a clone on another host up to date, use whichever of the two its machine allows:

- **The machine reaches the first host.** On `main`, fetch from it, fast-forward, then push to the other host as above:

  ```sh
  git fetch <first host's URL> main "refs/tags/ratchets-v*:refs/tags/ratchets-v*" "refs/tags/helpers-v*:refs/tags/helpers-v*"
  git merge --ff-only FETCH_HEAD
  ```

- **It does not.** Make a bundle where the tags are, carry the one file over, and run the same two commands with the file's path in place of the URL. The bot also accepts a bundle file as its `source`.

  ```sh
  git bundle create scaffold.bundle main "--glob=refs/tags/ratchets-v*" "--glob=refs/tags/helpers-v*"
  ```

A rebuild of the tag gives the recorded bytes on Windows, macOS and Linux. The release build pins its build backend, checks the files out with the commit's line endings, and writes the wheel uncompressed in name order, because the platform and the zlib version otherwise change the bytes.

A machine with no route to any host installs the same wheel from a folder (`pip install --no-index --find-links <folder> fleet-ratchets==7.2.0`).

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

A repo moving from vendored copies deletes them and their `[vendored]` lines in the same change that adds the pin; the per-ratchet docs in `docs/` still describe every rule. The runtime write probe deletes its snapshot whatever the verdict, so a test or a rerun takes a fresh snapshot before each probe.

Before deleting the copies, run each enabled stage once from the package and compare exit codes with the copy's. A repo whose copies lag sees the newer rules at once: the usual two are the default-on `static-mount` rule of the conventions ratchet (a repo's own `StaticFiles` mount needs a `static-mount-exempt:` reason) and the install standard ratchet, which expects `installer_inplace.py` and `installer_migrate.py` from the release tag. Also search `src/`, `app/` and tests for the deleted file names: a runtime import or a throwaway-repo copy of a script needs the package instead.

## Versioning

Semantic Versioning, starting at 1.0.0: under 0.x every release may break, so the kind of an update tells a repo nothing before 1.0.0.

- **Major**: a repo that worked yesterday could fail after the change with no edits on its side.
- **Minor**: new capability; nothing existing breaks.
- **Patch**: a fix with no change to the public surface.

Every release has an entry in [ratchets-changelog.md](ratchets-changelog.md) stating its kind and why. The version lives once, in `pyproject.toml` at the repo root.

## Update bot

`fleet_ratchets.update_bot` moves the pin when a newer release is tagged, so a bump costs nobody an edit. A repo switches it on with a committed table in `.fleet.toml`:

```toml
[ratchets_update]
enabled    = true
remote     = "origin"     # where the bump branch goes and the forge project is read from
# base     = "main"       # only when the base is not the remote's default branch
gate       = ["{python}", "-m", "fleet_ratchets.run_ratchets"]   # {python} is the repo's .venv interpreter
# requirements = "requirements.txt"; gate_timeout = 1800 (seconds)
# source = "<scaffold clone URL>"; forge = "github" (gh) | "gitlab" (glab) | "none" (push the branch only)
# wheel_sha256 = "..."   # written by the bot for a `==` pin
```

**Where releases come from** (`source`), in this order: the key above; the repository a pin line names (this package's, else the other package's, since both are released from one repository); `scaffold_source` in this machine's `~/.fleet/fleet.toml`. When none answers, the repo is `BUMP=error` (exit 2) with "no package source configured". No host is assumed. A committed wheel or a `==` pin names no repository, so it needs one of the other two.

**Which forge** (`forge`), when the key is absent, comes from the remote's host: a host with `github` or `gitlab` in its name; a host listed under `gitlab_hosts` in this machine's `~/.fleet/fleet.toml`; a host `glab` is logged in to. Any other host gets the branch and no request.

**Which tree the settings come from.** The bot reads the table from `.fleet.toml` on the remote's base branch, the tree it reads the pin from, so a checkout left on an old branch gets the same verdict as one on `main`. The base is the remote's default branch, or the `base` the table there names. The checkout's own file is asked only for a `remote` other than `origin`. A base branch that cannot be read is `BUMP=unknown` (exit 3), never `disabled`. The weekly sweep, the daily scan, the post-merge check and the release step read the same way.

Each run, for each repo named with `--repo` (default: the working folder):

1. It reads the pinned version and lists the source's `ratchets-v<X.Y.Z>` tags over plain git, so reading needs no forge account and works from any host. Nothing newer: `BUMP=none`. No such tag at all: `BUMP=unknown` (exit 3), because the newest release is then not known.
2. A `ratchets-bump/v<X.Y.Z>` branch already on the remote means the bump is open or was handled: `BUMP=exists`, and nothing more, so a daily job never opens a second one.
3. It reads the release's changelog entry from the tag. The kind is the version's (major, minor or patch), or the entry's when that is stricter.
4. It cuts the branch in a temporary worktree off the remote's base, moves the pin, and runs the gate there against the new release: the tagged package is installed into a temporary folder that is the gate's whole `PYTHONPATH`, so the repo's own `.venv` is never changed and a path the caller had set cannot shadow the repo's modules. The security scan reads the whole tree (`FLEET_SECURITY_SCAN=full`), since a new rule bites in files the bump does not touch. Exit 0 is pass, 3 or a timeout is unknown, anything else is fail.
5. It pushes the branch and opens the pull request (merge request on GitLab), whose body links the changelog entry, quotes its reason, and states the gate result and the merge decision. The gate's output goes to the bot's own log, never into the pull request.
6. It merges when the gate passed and the release has its changelog entry, whatever the kind, a major included, and it reports `merged` only once the forge says the request is merged. Everything else stays open for a person and changes nothing on the base branch.

A wheel is held to the digest the release tag records, whatever host it comes from:

- **A wheel committed in the repo** (`file:./<folder>/<wheel>`, resolved from the repo root). The bot builds the wheel from the tag, checks it, and in the same commit puts it in the folder, deletes the old one, rewrites the line, and replaces the old SHA-256 with the new one in every tracked text file that holds it (a test, or a `.sha256` file beside the wheel).
- **A `==` pin.** The bot downloads the wheel this machine's package index serves, checks it, and records the digest as `wheel_sha256` in the update table. The digest stays out of the pin line: one `--hash=` there makes pip demand a hash for every line of the file.

Bytes that do not match, or that cannot be had, are `BUMP=failed`. A tag that records no digest, as releases before 7.1.0 do, is `BUMP=unknown`. In each case nothing is pushed and no request is opened.

The rule is one function, `merge_decision(gate, has_entry)` in `fleet_ratchets.update_bot.bump`. Any other tool that moves a pin, such as app-launcher's Packages card, calls it rather than deciding for itself, so two ways to move a pin cannot disagree. The owner's control is the gate. `auto_merge` is not a key: the bot ignores a leftover one and warns once per repo.

Before the bump, the bot closes its own open pull requests that the pin on the remote's base has already reached, with a comment naming that pin, and deletes their branches. Only a `ratchets-bump/v<X.Y.Z>` branch of the same repo aimed at that base counts, and a close the forge does not confirm is reported unknown.

Each repo runs on its own: an exception, a crash or a timeout in one is that repo's outcome, and the run goes on to the next. A repo prints its `BUMP=<disabled|none|held|exists|opened|pushed|merged|failed|unknown|error>` line as it ends, and the run closes with a `REPORT` of one line per repo and package: repo, package, from and to version, outcome, reason. A bump whose gate failed or was unknown is left open and named in a `HELD=<n>` line; it does not fail the job, because the bot did its work and the release step gated every adopter before the tag. The exit comes after every repo was tried and is the worst of them. Exit 0: nothing to do, or a request left as the rules say, a held one included. Exit 1: a step failed (`failed`). Exit 2: bad configuration (`error`). Exit 3: a result could not be established (merge or close not confirmed, a call that timed out), never a pass.

After the report, the same run judges every base branch a recent bump landed on ([post-merge-check.md](post-merge-check.md)). A base newly red after a bump exits 1 and a check newly not established exits 3, with a last line that names the bump. A release that broke a repo is `BUMP=held` there: the bot does not bump that repo to it again.

Where a repo has no CI, a local scheduled job runs it (the fleet runs one daily launcher job over the pinning repos): `python -m fleet_ratchets.update_bot --repo <repo> [--repo <repo> ...]`, or `scripts/ratchets/update_bot/bump.py` from a project-scaffolding checkout, which needs nothing installed. A repo on GitLab goes through `glab`, which must be logged in to its host; `forge = "none"` pushes the branch for a forge the bot does not drive. `--source <repo or URL>` points a run at another release repo, which is how a sandbox release is tried without tagging this one.

The gate builds the new release from its tag, so a repo that pins the wheel's URL needs the wheel published before the bot's next run: the bump could otherwise merge a line that does not install yet. A release whose files are published, and whose changelog entry names its kind, gives a bump pull request with a verdict: a passing gate merges it and a failing gate leaves it open, whatever the kind.

## Release step

Before `ratchets-v<version>` is tagged, the checks of all adopters run against the candidate, because what breaks an adopter (a stricter rule, a new required file, a moved path, a changed output) shows only in that adopter's own checks. The adopters are read from the fleet, not from a list: every repo under the fleet root whose remote base pins the package in a root `requirements*.txt` or has its update table switched on. A repo with a remote whose base cannot be read counts, and is reported unknown; a repo with no remote is judged by its checkout. A repo with no checkout on this machine cannot be seen, so read the `ADOPTERS=` line the run opens with.

<!-- bare-command-exempt: the maintainer's own environment, from a project-scaffolding checkout -->
```
python scripts/tools/ratchets_release.py                    # gate all adopters against this checkout, write the release record
python scripts/tools/ratchets_release.py --tag              # and create the annotated tag when the release is ready
python scripts/tools/ratchets_release.py --publish          # push the tag and upload the files to every channel
python scripts/tools/ratchets_release.py --exclude <repo>   # an adopter not to run now; it is reported unknown
```

For each adopter it reads the repo's `[ratchets_update]` gate and timeout (a repo without the table runs `{python} -m fleet_ratchets.run_ratchets`), the same gate the update bot runs on the bump; adds a detached worktree of the repo's remote base in a temporary folder, so the adopter's checkout and running services are never touched; and runs the gate there with the repo's own `.venv`, the candidate installed into a temporary folder that is the gate's `PYTHONPATH`. It sets `FLEET_SECURITY_SCAN=full`, since such a worktree touches no file and a run scoped to the change would read nothing of the candidate's security rules. `--fleet-root` names another folder of checkouts.

A gate that fails runs once more, in a second worktree, against the release the repo pins today. If that fails too, the repo is a `pre-existing red`: named in the record and not held against the candidate. Such a repo says nothing about the candidate, so fix it before trusting the bump there. If the pinned release passes, the gate runs against the candidate once more and only a second failure counts, because one flaky test among all the adopters would otherwise hold every release; the record marks a pass on the second run as flaky, with the first run's exit.

`--jobs` gates (4 by default) run at once, each queued for one of the machine's gate slots through fleet-config's `gate_evidence.py`; where that is not installed they run without a queue. They always run on this machine: a [gate host](../../testing/remote-gate-hosts.md) runs a repo's committed gate with its pinned packages, so its pass would say nothing about the candidate.

The label comes from the results alone, never from reading the change:

| Adopter results | Label | Tag |
|---|---|---|
| any gate failed | major | held: a release that breaks an adopter waits for the owner |
| none failed, any unknown (not run, timed out, unreadable, unreachable, no `.venv`), or no pass at all | unknown | held for the owner; never a pass |
| all passed, pre-existing reds aside | the kind the changelog states (`## <version> (<kind>)`, else `## Unreleased (<kind>)`) | made for a patch or minor; a major, or no stated kind, waits for the owner |

An LLM may draft the changelog text; it never sets the label. When adopters fail, the changelog entry is rewritten as a major before the release goes ahead. The release record is a Markdown file holding the candidate commit, the stated kind, the count of adopters gated, passed, failed, already red, unconfirmed and skipped, and the label with its reason; for a clean candidate it ends with the commit and the digest of each built file.

The record is public text and names no adopter, because this repo is public and some adopters are not. The per-repo table of result, time and detail stays on the releasing machine: the run prints it and writes it beside the record as `<record name>.adopters.md` (gitignored; in the temporary folder unless `--record` names another place). Never put it, or a name from it, into a tag, a release body, a changelog, an issue or a pull request.

With `--tag` the record becomes the tag's message, and the tag is made only when the release is ready, the candidate tree is clean and the files built. A tag the owner makes by hand for a held release takes the same record (`git tag -a <tag> -F <record>`), or it carries no digest. It prints one `RELEASE=<ready|hold> label=<kind|unknown>` line and exits 0 when no adopter broke, 1 when one did, 2 on bad configuration and 3 when a result could not be established. After the tag, the update bot's merge on a green gate only, in each repo, is the second net.

### Publish

`--publish` alone gates nothing: it takes the tag that exists, builds its files again, and refuses to go on unless they have the digests the tag records. Then, for each channel, it writes what is missing and reads the result back:

- **each git remote** named in `[release] remotes` of this repo's `.fleet.toml` (`origin` when absent), or by `--remote <name>`: the tag; then, on GitHub, the files as the release's assets (`gh`), and on GitLab, the files in the project's PyPI package registry (`glab`). Any other host gets the tag alone, which is all a git pin needs;
- **each `--folder <path>`**: the files, for `find-links`. A file already there is never overwritten.

Credentials are the tools' own logins or their environment variables (`GH_TOKEN`, `GITLAB_TOKEN`); none is read, stored or passed. Each channel prints `PUBLISH=<published|tag-only|unknown>`. `published` means the forge or the folder itself reports the recorded size and SHA-256; anything else is `unknown` and exits 3. A line that says the forge `stored no digest` names files uploaded without one: GitLab refuses a second file of the same name, so delete those files from the registry by hand, then publish again. Files that do not match the tag are `PUBLISH=failed` (exit 1) and go nowhere. A second run sends only what is missing. `--dry-run` builds and verifies, and writes nothing.

A repo installs from a GitLab registry once its machine's pip configuration has `extra-index-url = https://<host>/api/v4/projects/<id>/packages/pypi/simple`, with the credential in the machine's keyring or `.netrc`.

## On a restricted network

What a machine cannot reach reads `NOT CONFIRMED` (exit 3), which is correct and never a pass:

- **The build backend.** A git pin and the bot's own install need `hatchling==1.27.0` and its dependencies from the configured index. A repo whose machines lack it installs from a committed wheel.
- **The security scanners.** pip-audit's advisory database and Semgrep's registry rules are read over the network. What each can do without it: [security-ratchet.md](../safety/security-ratchet.md#restricted-networks).

## New rules ship warn-first, with three exceptions

A rule a ratchet adds after 1.0.0 is listed in `WARN_FIRST` in `ratchet_baseline.py`. Until a repo switches it on, the ratchet prints its hits as `WARN (warn-first rule, not failing)`, keeps them out of the baseline, and does not fail; so a release that adds a rule is a minor, not a major. To switch one on, add its name to `switch_on` in the ratchet's table, then run that ratchet once with `--update-baseline --allow-additions`: the baseline absorbs what exists, and from then on a new hit fails like any other.

```toml
[personal_data_ratchet]
enabled   = true
switch_on = ["<rule>"]
```

The security ratchet is one exception. Its scanners (ruff's bandit codes, Semgrep with its registry packs, pip-audit, gitleaks) and their rules are not pinned by the package, and the rules in `security_rules/` are never warn-first: a rule a scanner or the package adds is judged like any new finding, so a new High finding, or one in a file the change touches, fails at once. Every such failure prints a `security ratchet: FAIL (security baseline)` line, so a gate log tells it apart from any other stage's failure.

The [UX surface ratchet](../web/ux-surface-ratchet.md) is the second, by the owner's decision. A surface with no id, an id with no map entry and an entry with no `walk` fail from the release that brings the rule, and no baseline holds one: a missing id carried as debt is what the design review then keeps reporting. Such a release is a major.

The personal data ratchet's `live-operational-identifier-url` and `national-id` are the third: a link that lets any reader join a live meeting, or somebody's identity number, is a leak the day it is written, like a security finding, so they fail from the release that brings them. `term-pattern` reads nothing until a machine's term list holds a pattern, and fails from then on.
