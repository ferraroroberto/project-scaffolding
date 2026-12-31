# Adoption guide: a repo on the pinned packages

How a repository gets the layout rules, the gate ratchets and the shared helpers as pinned packages, with an update bot that moves the pins. [Start a new repo](#start-a-new-repo) begins from an empty folder; [Migrate an existing repo](#migrate-an-existing-repo) covers a repo that has code.

Two packages come from [project-scaffolding](https://github.com/ferraroroberto/project-scaffolding), each a wheel attached to a GitHub release, with no package index and no account:

| Package | What it is | Reference |
|---|---|---|
| `fleet-ratchets` | the gate stages: each fails only when a count rises above its committed baseline | [ratchets-package.md](../ratchets/general/ratchets-package.md) |
| `fleet-helpers` | the shared `src/` helpers, imported as `src.<name>` | [helpers-package.md](../shared-code/helpers-package.md) |

A repo that copies the ratchet scripts instead of pinning them follows [adopting-ratchets.md](../ratchets/general/adopting-ratchets.md).

## Before you start

- Python 3.11 or newer, and `git`.
- HTTPS access to github.com for the install. Without it, see [offline installs](#offline-installs).
- For the security stage, also `semgrep` and `pip-audit` as isolated tools (`uv tool install semgrep`, `uv tool install pip-audit`) and the gitleaks release binary, all on `PATH`.

Commands below use the Windows interpreter path `.venv/Scripts/python.exe`. On macOS and Linux it is `.venv/bin/python`, and `py -3` is `python3`. The venv is never activated.

## Start a new repo

The example is a `pipeline-cli` repo (a command-line tool). Another shape changes the `shape` line and the folders: each has a tree in [repo-layout.md](repo-layout.md), and its required folders must hold a tracked file (`pipeline-cli` requires only `tests`).

Cloning project-scaffolding gives its Streamlit starter with the scripts copied in, not these packages. Start from an empty folder.

### 1. Create the folder, pin and install

```
git init -b main
py -3 -m venv .venv
```

`requirements.txt`:

```
fleet-ratchets @ https://github.com/ferraroroberto/project-scaffolding/releases/download/ratchets-v7.1.0/fleet_ratchets-7.1.0-py3-none-any.whl
fleet-helpers @ https://github.com/ferraroroberto/project-scaffolding/releases/download/helpers-v1.7.0/fleet_helpers-1.7.0-py3-none-any.whl
pytest>=8.0.0
ruff>=0.10.0
```

The newest versions are on the [releases page](https://github.com/ferraroroberto/project-scaffolding/releases); the number appears twice in each line.

```
.venv/Scripts/python.exe -m pip install -r requirements.txt
```

### 2. Write the starting files

```
src/__init__.py                      the helpers shim (below)
src/greeting.py                      your first module
tests/unit/core/test_greeting.py     its test
tests/unit/security/README.md        one line: code scanners and static security checks
tests/api/security/README.md         one line: tests that call endpoints (auth, bad input)
docs/layout.md                       one line per top-level folder
README.md                            links docs/layout.md
CLAUDE.md                            agent instructions; names docs/layout.md
AGENTS.md                            one line pointing at CLAUDE.md
.fleet.toml  pytest.ini  .gitignore  .gitattributes
```

Both `security` test folders are required, even with nothing in them but the README.

`src/__init__.py` is a docstring line followed by the whole of [`helpers_shim.py`](../../scripts/helpers_package/helpers_shim.py), which makes `from src.no_window import NO_WINDOW` find the package. Download it from the tag you pinned (`https://raw.githubusercontent.com/ferraroroberto/project-scaffolding/helpers-v1.6.0/scripts/helpers_package/helpers_shim.py`).

The module:

```python
def greet(name: str) -> str:
    return f"hello {name}"
```

Its test:

```python
from src.greeting import greet
from src.no_window import NO_WINDOW


def test_greet() -> None:
    assert greet("you") == "hello you"
    assert isinstance(NO_WINDOW, int)
```

`pytest.ini`:

```ini
[pytest]
pythonpath = .
testpaths = tests
```

`.gitignore`:

```
.venv/
__pycache__/
*.py[cod]
.pytest_cache/
.ruff_cache/
.env
```

`.gitattributes` is `* text=auto`.

`.fleet.toml` (the first three keys describe the repo; `layer` is one of `governance`, `enabling`, `working-web`, `working-pipe`):

```toml
layer       = "working-pipe"
icon        = "🧪"
description = "One short line about this repo."

shape = "pipeline-cli"

[comment_ratchet]
enabled = true
[docs_ratchet]
enabled = true
[structure_ratchet]
enabled   = true
switch_on = ["loose", "entries", "test-level", "test-domain", "security-tests"]
[instruction_ratchet]
enabled = true
[doc_refs_ratchet]
enabled = true
[dead_code_ratchet]
enabled = true
[runtime_write_ratchet]
enabled = true
[security_ratchet]
enabled = true
tools = ["ruff", "semgrep", "pip-audit", "gitleaks"]
```

Without the scanners, leave the `[security_ratchet]` table out until they are installed: a listed tool that is missing is exit 3, never a pass.

### 3. Record the first baselines

Once per enabled ratchet (`--init` writes `.ratchets/<name>.json` and never overwrites one):

```
.venv/Scripts/python.exe -m fleet_ratchets.comment_ratchet --init
.venv/Scripts/python.exe -m fleet_ratchets.docs_ratchet --init
.venv/Scripts/python.exe -m fleet_ratchets.structure_ratchet --init
.venv/Scripts/python.exe -m fleet_ratchets.instruction_ratchet --init
.venv/Scripts/python.exe -m fleet_ratchets.doc_refs_ratchet --init
.venv/Scripts/python.exe -m fleet_ratchets.dead_code_ratchet --init
.venv/Scripts/python.exe -m fleet_ratchets.runtime_write_ratchet --init
.venv/Scripts/python.exe -m fleet_ratchets.security_ratchet --init
```

### 4. Run the gate

```
.venv/Scripts/python.exe -m fleet_ratchets.run_ratchets --tests ./.venv/Scripts/python.exe -m pytest -q
```

Green ends `run ratchets: PASS`. Everything after `--tests` is the test command; without it the runtime write probe prints OFF. Then commit everything, `.ratchets/` included, and put that one command wherever the repo's checks run (a pre-push hook, a `scripts/verify-before-ship.ps1`, CI). Git on Windows may warn that `LF will be replaced by CRLF`; that is harmless.

Lines that are expected on a new repo and are not failures: pip-audit saying it has no advisory lookup for the two fleet packages, `osv-scanner` and `npm-audit` not listed, and `contract test NOT FILLED`. The last one can be ignored on a repo without network code, even though its output asks for the file. With network code, copy `test_security_contract.py.template` from the installed package into `tests/api/security/`, rename it to `.py` and fill its `FILL:` lines ([security-ratchet.md](../ratchets/safety/security-ratchet.md), "Contract tests"). The package folder is what `.venv/Scripts/python.exe -c "import fleet_ratchets; print(fleet_ratchets.__path__[0])"` prints.

## The ratchets

A gate stage runs when its `.fleet.toml` table says `enabled = true`. [adopting-ratchets.md](../ratchets/general/adopting-ratchets.md) lists them all with their prerequisites, and [ratchet-catalog.md](../ratchets/general/ratchet-catalog.md) every rule with a bad and a fixed snippet. A failure message names a page as `docs/<name>-ratchet.md` or `docs/ratchets/<group>/`; read it in project-scaffolding, or in the `docs/` folder of the installed package.

| Exit | Meaning |
|---|---|
| 0 | pass, or not enabled |
| 1 | a count rose, or the baseline is missing |
| 2 | bad configuration |
| 3 | not confirmed: the stage could not establish its result; never a pass |
| 4 | `EMPTY_SCAN`: a scan target matched no files ([how to declare one](../ratchets/general/ratchet-catalog.md#a-scan-that-reads-nothing)) |

The runner prints an exit 4 stage as `EMPTY SCAN` and itself exits 1.

**A baseline only goes down.** After a fix, `--update-baseline` lowers it. Raising one needs `--update-baseline --allow-additions` and shows in review; never do it only to get green. One deliberate exception takes a `<rule>-exempt: <reason>` comment.

### Warn-first, and switching a rule on

A rule added to a ratchet after its first package release prints `WARN` and does not fail until the repo lists it in `switch_on`. Each repo decides when:

1. Add the rule name to `switch_on` in that ratchet's table.
2. Run that ratchet once with `--update-baseline --allow-additions`, which records what already exists.
3. Commit the table and the baseline together. From then on a new hit fails.

Three kinds of rule are not warn-first and fail from the release that brings them: security rules, the UX surface ratchet's missing ids and walks, and the personal data ratchet's `live-operational-identifier-url` and `national-id`.

### Security failures are different

The scanners and their rules are not pinned by the package. A new scanner or rule version can turn a repo red with no change of its own, on purpose: fix the finding. Every such failure prints `security ratchet: FAIL (security baseline)`, which tells it apart from the other stages. A High finding, or any finding in a file the change touches, fails at once. In a public repo, quote a finding by rule id and file only.

## Folders and tests

The rules apply to every shape ([repo-layout.md](repo-layout.md)). The ones a repo meets first:

| Rule (`switch_on` name) | Limit | Fix for a hit |
|---|---|---|
| file size, function length (always on) | 1,000 lines; 100 lines | a new module beside it, named for what it does |
| `loose` | a folder with subfolders holds at most 7 loose files | move files into the subfolder for their subject |
| `entries` | a folder shows at most 20 entries, vendored files included | split by meaning into subfolders of about 12, all in one change |
| `test-level` | only `tests/unit/`, `tests/api/`, `tests/e2e/`; integration is not a level | move the file to the level that matches what it drives |
| `test-domain` | a test sits in `tests/<level>/<domain>/` | name the folder after the module, router or view it covers |
| `security-tests` | `tests/unit/security/` and `tests/api/security/` exist; no `tests/security/` | scanners and static checks go to `unit`, endpoint tests to `api` |
| `name-claim` | a loose file is not named after a sibling folder | move it into that folder, or rename it |
| `thin` | a subfolder holds at least 3 files | merge it, or take in the rest of its subject |
| `init-only` | a package's code is not in `__init__.py` | move it to a named module |

Asset folders (images, data) are exempt from the folder rules. The example leaves `name-claim`, `thin` and `init-only` warning, because a small repo's new one-file folder trips `thin`; switch them on once the folders have filled.

Never split into `misc/`, `part1/` or `a-m/`, and never move one file only to get under a count.

## The update bot

The bot moves a pin when a newer release is tagged. Add to `.fleet.toml` (the `{python}` placeholder is the repo's `.venv` interpreter):

```toml
[ratchets_update]
enabled = true
forge   = "github"    # gitlab (through glab), or none (push the branch only)
gate    = ["{python}", "-m", "fleet_ratchets.run_ratchets", "--tests", "{python}", "-m", "pytest", "-q"]

[helpers_update]
enabled = true
forge   = "github"
gate    = ["{python}", "-m", "fleet_ratchets.run_ratchets", "--tests", "{python}", "-m", "pytest", "-q"]
```

It needs a pushed `origin` with the `main` branch; `github` also needs `gh` signed in. Run it by hand, then once a day from CI or, where the repo has none, a scheduled job (Task Scheduler, cron):

```
.venv/Scripts/python.exe -m fleet_ratchets.update_bot --repo .
```

`BUMP=none` means nothing newer; with `forge = "none"` a newer release ends `BUMP=pushed ... merged=no`, leaving the branch for you. A bump is gated in a temporary worktree, so a test that needs an untracked local file fails there: give it a committed sample.

**When a bump merges.** There is no auto-merge switch: the gate is the control. A bump whose gate passes, and whose release has a changelog entry, merges itself, a major release included. A failing or unknown gate leaves the pull request open for you, named in the `HELD=` line. To hold bumps back, set `enabled = false`; `forge = "none"` pushes the branch and never merges.

So the gate has to be good enough to trust: what it does not test, an update can break.

Before a release is tagged, the gates of the adopting repos on the maintainer's machine run against it, and one that fails holds the release. A repo with no checkout there is covered only by its own bump gate.

A repo on GitLab needs nothing extra when the host has `gitlab` in its name or `glab` is logged in to it. It pins from the project-scaffolding clone on its own host, `fleet-ratchets @ git+<scaffold clone URL>@ratchets-v<version>`, and that clone must carry the release tags ([channels](../ratchets/general/ratchets-package.md#channel)).

## Offline installs

A machine with no route to the release host installs the same wheels from a folder:

```
.venv/Scripts/python.exe -m pip install --no-index --find-links <folder> fleet-ratchets==7.1.0 fleet-helpers==1.7.0
```

`pytest` and `ruff` have to come from that folder too. A repo whose every machine is offline commits the wheels and pins them by relative path, which the bot also moves ([the update bot](../ratchets/general/ratchets-package.md#update-bot)).

## Migrate an existing repo

One change per step, each with the gate green. Run the current checks first and keep their exit codes.

### Replace copied code with the pins

1. Add the pins and install. Before deleting anything, run each enabled stage once from the package and compare its exit code with the copy's. Copies that lag see newer rules at once; the usual two are the conventions ratchet's `static-mount` (a `StaticFiles` mount of your own needs a `static-mount-exempt: <reason>`) and the install standard ratchet, which expects `installer_inplace.py` and `installer_migrate.py` from the release tag.
2. Add the helpers shim at the top of `src/__init__.py`, before any import.
3. Delete the copied scripts and helpers and their `[vendored]` lines, in the same change. [What stays a copy](../shared-code/helpers-package.md#what-stays-a-copy) lists the exceptions. Scripts that are not ratchets (`classify_e2e.py`, `shot_baseline.py`) stay.
4. Search the whole repo for each deleted file name: application code that imports a ratchet at run time, tests that copy a script into a throwaway repo, lint excludes, layout pages, `.ignore` lines.
5. Where ruff checks import order, add `known-first-party = ["src"]` under `[tool.ruff.lint.isort]`. Where mypy runs over an importer, list the `src.<name>` helper modules under `ignore_missing_imports`. A test that limits process spawns allows the shim's one in `src/__init__.py`.
6. Reinstall requirements on every machine and every long-lived `.venv`: one made before the pin fails with `No module named`.

Keep the existing `.ratchets/` baselines. `--init` is only for a ratchet enabled for the first time.

### Move files to meet the folder rules

Declare `shape` in `.fleet.toml` and write `docs/layout.md`. A root folder the shape does not list is moved, or declared in `extra_roots` with its reason. Switch a folder rule on when you are ready; nothing has to move before that, and the baseline holds what exists.

Before a move, note how many tests are collected. Then check what reads the old path:

| What breaks | How it shows | Fix |
|---|---|---|
| imports | import errors; `from pkg import a, b` when only `a` moves | split the line, then `ruff check --select I001 --fix` |
| paths built from `__file__` | a test reads nothing and still passes | correct the depth; compare the collected count and each module-level path |
| relative imports in JavaScript tests | module not found | correct the `../` depth |
| launchers, scheduled jobs, CI workflows, `[e2e]` rules in `.fleet.toml` | the job fails later, outside the gate | search for the old path; repoint, or leave a thin wrapper where the path is fixed elsewhere |
| docs links and folder drawings | the doc refs ratchet; also search for the `\` form | correct the path |
| agent configuration | a skill or a linked instruction file is loaded by path | keep skill folders where they are; recreate junctions and symlinks ([project skills](../agents/project-skills.md)) |
| baseline keys | a moved file reads as new debt | `--update-baseline --allow-additions`, and check in the diff that only the key changed |
| Docker Compose | the project name comes from the folder name | keep the leaf folder's name |

A long-lived app is restarted and checked on its served build after a move: a green gate does not start it.
