"""Adopt this scaffold's gate ratchets into another repo, in one command.

    python scripts/tools/adopt_ratchets.py <target-repo> [--ratchets comment,structure,...]

For every chosen ratchet it copies the script and its sibling modules into
`<target>/scripts/`, and its rule doc and the components its rules point code
at (the security ratchet's helpers and contract tests) to the same path,
byte for byte, records each copy in the target's
`.fleet.toml` `[vendored]` table (so the ratchets skip their own vendored
copies), appends a minimal `[<name>_ratchet]` table, copies the cross-platform
runner `run_ratchets.py`, and runs `--init` to write each first baseline.

Idempotent: an identical copy, an existing table or an existing baseline is
left alone and reported. A copy that differs from this scaffold's is refused,
never overwritten -- the adopter decides. Needs Python 3.11+ (`tomllib`) and
`git`; no other dependency. The procedure it automates, and what each ratchet
checks, is docs/ratchets/general/adopting-ratchets.md.

Exit codes: 0 every chosen ratchet adopted and its baseline written or
already present; 1 a ratchet was refused or its `--init` failed (each line
says which); 2 bad arguments or an unusable target.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

SCAFFOLD_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SCAFFOLD_ROOT))  # a script's own dir is sys.path[0], not the repo root

from src.no_window import NO_WINDOW  # noqa: E402 -- needs the sys.path line above
from src.safe_files import runtime_files  # noqa: E402 -- needs the sys.path line above

SCRIPTS = SCAFFOLD_ROOT / "scripts" / "ratchets"  # the adopter keeps each file flat in its own scripts/
RUNNER = "run_ratchets.py"
INIT_TIMEOUT_S = 900
EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2


@dataclass(frozen=True)
class Ratchet:
    name: str  # the `.fleet.toml` table is `[<name>_ratchet]`
    siblings: tuple[str, ...]  # modules the script loads from beside itself
    needs: str  # prerequisites beyond Python 3.11 and git
    starter: str = ""  # extra lines the table needs before `--init` can run
    folders: tuple[str, ...] = ()  # folders of rules and modules beside the script, each one component copied whole
    # (manifest key, path) of the components the ratchet's rules send code to, copied to the same path
    extras: tuple[tuple[str, str], ...] = ()

    @property
    def table(self) -> str:
        return f"{self.name}_ratchet"

    @property
    def data(self) -> tuple[str, ...]:
        return tuple(f"{d}/{p.name}" for d in self.folders for p in sorted((SCRIPTS / d).iterdir()) if p.is_file())

    @property
    def files(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((f"{self.table}.py", *(f"{s}.py" for s in self.siblings), *self.data)))

    @property
    def doc(self) -> str:
        """The rule doc, kept at the same path in the adopter so the script's failure output is right there too."""
        return rule_doc(self.name)


#: The `docs/ratchets/<group>/` a rule doc sits in: the same names in every repo.
DOC_GROUPS: dict[str, tuple[str, ...]] = {
    "code": ("structure", "comment", "static", "dead_code", "conventions"),
    "writing": ("docs", "doc_refs", "instruction", "glossary", "start_here"),
    "web": ("usage_track", "ux_surface", "design_lint", "request_budget"),
    "safety": ("security", "personal_data", "runtime_write", "unknown_state", "untrack_pull"),
    "testing": ("windows_only", "probe_fake", "test_value"),
    "machine": ("port_host", "clean_tree", "install_standard"),
}


def rule_doc(name: str) -> str:
    """Where the rule doc of ratchet `name` sits, here and in an adopter."""
    group = next(g for g, names in DOC_GROUPS.items() if name in names)
    return f"docs/ratchets/{group}/{name.replace('_', '-')}-ratchet.md"


#: Every ratchet, in gate stage order (scripts/verify-before-ship.ps1, run_ratchets.py).
RATCHETS: tuple[Ratchet, ...] = (
    Ratchet("static", ("ratchet_baseline",), "ruff (pip install ruff); Node with npx for the duplicate check, else duplicates = false"),
    Ratchet("comment", ("ratchet_baseline",), "-"),
    Ratchet("docs", ("ratchet_baseline",), "-"),
    Ratchet("structure", ("structure_layout", "structure_band", "structure_folders", "ratchet_baseline"), "-"),
    Ratchet("instruction", ("instruction_frontmatter", "instruction_repeats", "ratchet_baseline"), "-"),
    Ratchet("doc_refs", ("doc_refs/doc_refs_trees", "ratchet_baseline"), "-"),
    Ratchet("dead_code", ("ratchet_baseline",), "-"),
    Ratchet("conventions", ("conventions_readers", "conventions_state", "conventions_hub", "ratchet_baseline"), "-",
            'rules = ["subprocess-timeout"]  # pick more: docs/ratchets/code/conventions-ratchet.md\n'),
    Ratchet("runtime_write", ("runtime_write_resolve", "ratchet_baseline"), "-"),
    Ratchet("usage_track", ("usage_track_scan", "ratchet_baseline"), "a web UI (HTML/JS) to scan",
            'rules = ["untracked-control", "untracked-sheet", "dynamic-id"]  # docs/ratchets/web/usage-track-ratchet.md\n'),
    Ratchet("ux_surface", ("usage_track_scan", "ux_surface_map", "web/ux_surface_code", "web/ux_surface_captures",
                           "web/ux_surface_git", "ratchet_baseline"),
            "a web UI (HTML/JS) to scan and its docs/ux-surfaces.yaml; the page generated from it is git-ignored"),
    Ratchet("design_lint", ("web/design_lint_rows", "web/design_lint_buttons", "web/design_lint_states",
                            "web/design_lint_streamlit", "ratchet_baseline"),
            "a Streamlit app: its folders in `streamlit`; a web app: a fleet machine (fleet-config's design_lint and the "
            "design spec) and a `## UX surface` that applies",
            '# streamlit = ["app"]  # a Streamlit app\'s folders: docs/ratchets/web/design-lint-ratchet.md\n'),
    Ratchet("request_budget", ("request_budget_scan", "ratchet_baseline"), "-"),
    Ratchet("windows_only", ("ratchet_baseline",), "pytest tests marked windows_only for the Mac nightly ([ci.nightly])"),
    Ratchet("probe_fake", ("ratchet_baseline",), "the process, port and listener probe modules, listed in `probes`",
            '# probes = ["src/ports.py"]  # required before --init: docs/ratchets/testing/probe-fake-ratchet.md\n'),
    Ratchet("port_host", ("ratchet_baseline",), "ports and hosts read from the repo's config resolver (declare it in `resolvers`)"),
    Ratchet("install_standard", ("ratchet_baseline",),
            "the scaffold installer (src/installer.py, installer_migrate.py, installer_declaration.py, installer_inplace.py, ports_scan.py) and docs/install.md"),
    Ratchet("clean_tree", ("ratchet_baseline",), "a disposable start smoke declared in `smoke` (a free `{port}`, a scratch `{data_dir}`)",
            '# smoke = ["{python}", "-m", "myapp", "--port", "{port}"]  # required before --init: '
            'docs/ratchets/machine/clean-tree-ratchet.md\n'),
    Ratchet("personal_data", ("ratchet_baseline",),
            "a machine-local term list for the term rules, else narrow `rules` (docs/ratchets/safety/personal-data-ratchet.md)"),
    Ratchet("glossary", ("ratchet_baseline",),
            "the vendored fleet glossary docs/fleet-glossary.md (manifest key fleet_glossary), copied first "
            "(docs/ratchets/writing/glossary-ratchet.md)"),
    Ratchet("unknown_state", ("ratchet_baseline",), "-"),
    Ratchet("start_here", ("ratchet_baseline",),
            "docs/start-here.md, docs/quick-reference.md and a README link (docs/ratchets/writing/start-here-ratchet.md)",
            '# exempt = "a library with nothing to install"  # a reason; docs/ratchets/writing/start-here-ratchet.md\n'),
    Ratchet("security", ("security_rules/security_categories", "security_rules/security_contract_state",
                          "security_rules/streamlit_config", "security_rules/touched_files", "security_rules/secret_history",
                          "security_rules/semgrep_scan", "security_rules/path_flow", "ratchet_baseline"),
            "the scanners listed in `tools`: ruff (pip install), semgrep and pip-audit (uv tool install, isolated on PATH), "
            "gitleaks (a release binary on PATH); a listed tool that is missing is exit 3 (docs/ratchets/safety/security-ratchet.md)",
            'tools = ["ruff", "semgrep", "pip-audit", "gitleaks"]  # docs/ratchets/safety/security-ratchet.md\n',
            folders=("security_rules",),
            extras=(("safe_outbound", "src/safe_outbound.py"), ("webhook_replay", "src/webhook_replay.py"),
                    ("safe_paths", "src/safe_files/safe_paths.py"), ("safe_download", "src/safe_files/safe_download.py"),
                    ("safe_export", "src/safe_files/safe_export.py"), ("safe_redact", "src/safe_files/safe_redact.py"),
                    ("safe_markup", "src/safe_files/safe_markup.py"), ("safe_body", "src/safe_files/safe_body.py"),
                    ("security_tests_readme", "tests/unit/security/README.md"),
                    ("security_contract", "tests/api/security/_security_contract.py"),
                    ("security_contract_template", "tests/api/security/test_security_contract.py.template"))),
    Ratchet("untrack_pull", (),
            "an in-app Pull vendored as src/self_update.py or src/self_restart.py (else it passes); the target "
            "branch fetched as origin/<default> (docs/ratchets/safety/untrack-pull-ratchet.md)"),
)
BY_NAME = {r.name: r for r in RATCHETS}
#: Ratchets that read a recorded test run, so they run after the tests and are wired by hand
#: (docs/ratchets/testing/test-value-ratchet.md); this kit copies pre-test stages only.
POST_RUN = ("test_value",)
#: Python-only, no choices to make: what `--ratchets` defaults to.
RECOMMENDED = ("comment", "docs", "structure", "instruction", "doc_refs", "dead_code", "runtime_write")


def _run(cmd: list[str], cwd: Path, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=timeout, check=False,
    )


def scaffold_sha() -> str | None:
    """This scaffold's commit, recorded as each copy's provenance; None when not a git checkout."""
    try:
        proc = _run(["git", "rev-parse", "HEAD"], SCAFFOLD_ROOT)
    except (OSError, subprocess.TimeoutExpired):
        return None
    sha = proc.stdout.strip()
    return sha if proc.returncode == 0 and len(sha) == 40 else None


def has_npx() -> bool:
    return shutil.which("npx") is not None


def has_ruff() -> bool:
    try:
        return _run([sys.executable, "-m", "ruff", "--version"], SCAFFOLD_ROOT).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# ------------------------------------------------------------------- copying

def copy_file(src: Path, dest: Path) -> str:
    """Copy one file to `dest`; returns `copied`, `same` or `refused`."""
    if dest.exists():
        return "same" if dest.read_bytes() == src.read_bytes() else "refused"
    runtime_files.make_dirs(dest.parent)
    runtime_files.copy_file(src, dest)
    return "copied"


# ---------------------------------------------------------------- .fleet.toml

def table_lines(r: Ratchet, *, npx: bool) -> str:
    body = f"[{r.table}]\nenabled = true\n{r.starter}"
    if r.name == "static" and not npx:
        body += "duplicates = false  # no npx here: the duplicate check reports OFF, never clean\n"
    return body


def vendored_key(name: str) -> str:
    """The manifest key of a script: its file stem, whatever folder it sits in."""
    return Path(name).stem


def vendored_line(name: str, sha: str | None) -> str:
    key = vendored_key(name)
    pin = f', sha = "{sha}"' if sha else ""
    return f'{key} = {{ src = "scripts/ratchets/{name}"{pin}, dest = "scripts/{name}" }}\n'


def doc_vendored_line(r: Ratchet, sha: str | None) -> str:
    pin = f', sha = "{sha}"' if sha else ""
    return f'{r.table}_doc = {{ src = "{r.doc}"{pin}, dest = "{r.doc}" }}\n'


def extra_vendored_line(key: str, path: str, sha: str | None) -> str:
    pin = f', sha = "{sha}"' if sha else ""
    return f'{key} = {{ src = "{path}"{pin}, dest = "{path}" }}\n'


def merge_toml(text: str, tables: list[str], vendored: list[str]) -> str:
    """Append ratchet tables and insert `[vendored]` entries, keeping everything already there.

    A missing `[vendored]` table is appended; an existing one gets the new
    lines directly under its header, since TOML forbids a second header.
    """
    out = text if not text or text.endswith("\n") else text + "\n"
    if vendored:
        lines = out.splitlines(keepends=True)
        header = next((i for i, ln in enumerate(lines) if ln.strip() == "[vendored]"), None)
        if header is None:
            out += ("\n" if out else "") + "[vendored]\n" + "".join(vendored)
        else:
            out = "".join(lines[: header + 1] + vendored + lines[header + 1:])
    for table in tables:
        out += ("\n" if out else "") + table
    return out


def plan_toml(target: Path, chosen: list[Ratchet], files: list[str], sha: str | None,
              *, npx: bool) -> tuple[str, list[str]]:
    """(new text, notes) -- raises ValueError on an unusable file."""
    path = target / ".fleet.toml"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    try:
        before = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path} is not valid TOML: {exc}") from exc
    vendored_table = before.get("vendored", {})
    if not isinstance(vendored_table, dict):
        raise ValueError(f"{path}: [vendored] is not a table")
    notes: list[str] = []
    tables = []
    for r in chosen:
        existing = before.get(r.table)
        if existing is None:
            tables.append(table_lines(r, npx=npx))
        elif isinstance(existing, dict) and existing.get("enabled") is not True:
            notes.append(f"{r.name}: [{r.table}] exists but is not enabled -- left as is; set enabled = true")
    whole = {name: folder for r in chosen for folder in r.folders for name in r.data if name.startswith(f"{folder}/")}
    components = dict.fromkeys(whole.get(f, f) for f in files)
    vendored = [vendored_line(c, sha) for c in components if vendored_key(c) not in vendored_table]
    vendored += [doc_vendored_line(r, sha) for r in chosen if f"{r.table}_doc" not in vendored_table]
    vendored += [extra_vendored_line(key, path, sha) for r in chosen for key, path in r.extras if key not in vendored_table]
    new = merge_toml(text, tables, vendored)
    try:
        tomllib.loads(new)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"merging into {path} would produce invalid TOML ({exc}); edit it by hand") from exc
    return new, notes


# ---------------------------------------------------------------------- init

def baseline_paths(target: Path, r: Ratchet) -> tuple[Path, Path]:
    """(the ratchet's baseline file, the root path an older version kept it at).

    The baseline file is the table's `baseline` key, else the scripts' shared default in `.ratchets/`; a key
    naming the old root default means the default, as the scripts read it. The ratchet moves an old root copy
    into place on its next run, so either one existing means a baseline exists."""
    text = (target / ".fleet.toml").read_text(encoding="utf-8")
    table = tomllib.loads(text).get(r.table, {})
    hyphenated = r.name.replace("_", "-")
    default, legacy = f".ratchets/{hyphenated}.json", f".{hyphenated}-ratchet-baseline.json"
    name = table.get("baseline", default) if isinstance(table, dict) else default
    return target / (default if name == legacy else str(name)), target / legacy


def init_ratchet(target: Path, r: Ratchet) -> tuple[int, str]:
    """(exit code, last output line) of `--init`, or of a plain check when a baseline exists."""
    mode = [] if any(path.exists() for path in baseline_paths(target, r)) else ["--init"]
    try:
        proc = _run([sys.executable, f"scripts/{r.table}.py", *mode], target, INIT_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 3, f"could not run: {exc}"
    lines = (proc.stdout + proc.stderr).strip().splitlines()
    return proc.returncode, (lines[-1] if lines else "(no output)")


EXIT_MEANING = {0: "ok", 1: "fail", 2: "config error", 3: "NOT CONFIRMED"}


# ----------------------------------------------------------------------- CLI

def parse_names(raw: str | None) -> list[Ratchet]:
    names = list(RECOMMENDED) if raw in (None, "recommended") else (
        [r.name for r in RATCHETS] if raw == "all" else [n.strip().removesuffix("_ratchet") for n in raw.split(",") if n.strip()]
    )
    unknown = [n for n in names if n not in BY_NAME]
    if unknown:
        raise ValueError(f"unknown ratchet(s) {', '.join(unknown)}; choose from {', '.join(BY_NAME)}")
    return [r for r in RATCHETS if r.name in names]  # stage order, whatever order was typed


def check_target(target: Path) -> str | None:
    """Why `target` cannot be adopted into, or None."""
    if not target.is_dir():
        return f"{target} is not a directory"
    if target.resolve() == SCAFFOLD_ROOT:
        return "the target is this scaffold itself"
    try:
        proc = _run(["git", "rev-parse", "--is-inside-work-tree"], target)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"git is not usable: {exc}"
    if proc.stdout.strip() != "true":
        return f"{target} is not inside a git work tree (the ratchets read `git ls-files`); run `git init` first"
    return None


def adopt(target: Path, chosen: list[Ratchet]) -> int:
    npx = has_npx()
    failed = False
    if any(r.name == "static" for r in chosen) and not has_ruff():
        print("static: NOT ADOPTED -- ruff is not installed for this Python (pip install ruff), and the static ratchet needs it")
        chosen = [r for r in chosen if r.name != "static"]
        failed = True
    refused: set[str] = set()
    files: list[str] = []
    refused_files: set[str] = set()
    for r in chosen:
        for name in r.files:
            if name in refused_files:  # a sibling several ratchets share is copied and recorded once
                refused.add(r.name)
                continue
            if name in files:
                continue
            state = copy_file(SCRIPTS / name, target / "scripts" / name)
            print(f"  scripts/{name}: {state}")
            if state == "refused":
                print(f"    differs from this scaffold's copy -- not overwritten; compare, then delete it or keep {r.name} out")
                refused.add(r.name)
                refused_files.add(name)
            else:
                files.append(name)
        for rel in (r.doc, *(path for _, path in r.extras)):
            state = copy_file(SCAFFOLD_ROOT / rel, target / rel)
            print(f"  {rel}: {state}")
            if state == "refused":
                print(f"    differs from this scaffold's copy -- not overwritten; compare, then delete it or keep {r.name} out")
                refused.add(r.name)
    runner_state = copy_file(SCRIPTS / RUNNER, target / "scripts" / RUNNER)
    print(f"  scripts/{RUNNER}: {runner_state}")
    if runner_state == "refused":
        print("    differs from this scaffold's copy -- not overwritten")
        failed = True
    else:
        files.append(RUNNER)
    sha = scaffold_sha()
    if sha is None:
        print("  provenance: unknown (this scaffold is not a git checkout) -- [vendored] entries carry no sha")
    usable = [r for r in chosen if r.name not in refused]
    try:
        text, notes = plan_toml(target, usable, files, sha, npx=npx)
    except ValueError as exc:
        print(f"adopt ratchets: .fleet.toml: {exc}")
        return EXIT_FAILED
    runtime_files.save_text(target / ".fleet.toml", text, newline="\n")
    for note in notes:
        print(f"  {note}")
    if any(r.name == "static" for r in usable) and not npx:
        print("  static: duplicates = false written (no npx here) -- the duplicate check reports OFF on every run")
    failed |= bool(refused)
    print("baselines:")
    for r in chosen:
        if r.name in refused:
            print(f"  {r.name}: REFUSED (a modified copy is in the way)")
            continue
        code, last = init_ratchet(target, r)
        print(f"  {r.name}: exit {code} ({EXIT_MEANING.get(code, 'unexpected')}) -- {last}")
        failed |= code != 0
    if any(r.name == "security" for r in usable):
        print("  security: not automatic -- route the outbound fetches, URL credentials, webhooks and socket tickets its "
              "rules flag through the copied helpers")
        print("  security: fill the contract test -- rename tests/api/security/test_security_contract.py.template to "
              "test_security_contract.py, fill each FILL: line, mark a control the app lacks "
              "`security-contract-exempt: <redirect|replay|ticket|prompt|approval|body>: <reason>`, then set require_contract = true and list "
              "prompt, approval and body in require_controls in [security_ratchet]; until then each run lists it as not filled (docs/ratchets/safety/security-ratchet.md, "
              "\"Contract tests\")")
    print("next: review and commit scripts/, the docs/*-ratchet.md copies, .fleet.toml and the .ratchets/ baseline files; "
          f"then wire `python scripts/{RUNNER}` into the gate (docs/ratchets/general/adopting-ratchets.md)")
    return EXIT_FAILED if failed else EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("target", type=Path, help="the repo to adopt the ratchets into")
    parser.add_argument("--ratchets", help=f"comma list, `recommended` (default: {','.join(RECOMMENDED)}) or `all`")
    args = parser.parse_args(argv)
    try:
        chosen = parse_names(args.ratchets)
    except ValueError as exc:
        parser.error(str(exc))
    target = args.target.resolve()
    problem = check_target(target)
    if problem:
        print(f"adopt ratchets: {problem}")
        return EXIT_USAGE
    print(f"adopting {', '.join(r.name for r in chosen)} into {target}")
    return adopt(target, chosen)


if __name__ == "__main__":
    sys.exit(main())
