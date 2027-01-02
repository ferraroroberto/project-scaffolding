"""Ratchet on the fleet design lint: component contracts and vendored bytes may only improve.

`fleet-config`'s `design_lint` checks a web UI against the design system. This stage
runs two of its lenses in the gate, so a change is blocked where it is made:

  * `contract: <check>` -- a WARN or FAIL row of `design_lint contracts` (a
    non-canonical `data-state` value, a missing focus ring, an emoji used as an
    icon). It rises when the check is new, goes from WARN to FAIL, or names
    something the baseline does not: a new item, or a higher count.
  * `vendored: <component>/<file>` -- a vendored UI file changed in the app: its
    content matches no version project-scaffolding ever committed, or the app
    deleted it. A copy that is only behind the scaffold is reported and never
    blocks (the re-vendor wave owns it), so a scaffold change does not turn
    every adopter red. A fork declared in `[vendored_forks]` is reported too.
    Which of these a differing copy is comes from the lint's `copy_state`; a
    `fleet-config` whose lint does not report it is not confirmed.

`spec-contrast` (a defect of the design spec, not of the app) and
`accepted-exception` (a stale `[[design.accepted]]` entry) are printed, never
counted. Every file git tracks or does not ignore is linted, staged or not.

`row-box`, a field drawn with a box inside a list, settings or sheet row, is read here
(`web/design_lint_rows.py`) and judged like an opt-in contract of the lint. So are `row-pencil`
(the same file: a row's pencil, and a sheet's group that mixes editable and fixed values),
`button-padding` (`web/design_lint_buttons.py`): a raw px padding or minimum height on a
button, and an app's override of a shared button's padding. And so is `hover-state`
(`web/design_lint_states.py`): a hover colour that is not the state token, a hover a tap
leaves stuck, and an open row in the hover colour.

A contract the lint reports as `OPT-IN` (`palette-role`) counts only where
`switch_on` names it; elsewhere it is printed as "not enabled here". A name in
`switch_on` that the lint does not report is not confirmed.

The stage runs only where `fleet-config`'s `ux_surface.py applies` says the design
spec applies; elsewhere it says "not applicable" and passes.

`publishes` is for the repo the shared components are authored in, which serves no
app. An app's contracts skip its `_vendored/` copies, so a component's own values are
judged only here: the stage then lints the component files under that folder, does not
ask `ux_surface.py`, and leaves out the `vendored` rule, which would compare the
folder with itself. No component file there is a failure, never a pass.

`streamlit` adds the Streamlit profile for the folders it names: colours and fonts written
beside the theme of `.streamlit/config.toml`, a missing theme, and a function of a shared
Streamlit component defined again (`web/design_lint_streamlit.py`). It needs neither
`fleet-config` nor the scaffold. The web rules above still run where the design spec applies.

Opt-in, per adopter, in its own `.fleet.toml`:

    [design_lint_ratchet]
    enabled  = true
    baseline = ".ratchets/design-lint.json"  # default
    switch_on = ["palette-role"]             # opt-in contracts that count here; default none
    publishes = "app/webapp/static/_vendored"  # only in the repo that authors the components
    streamlit = ["app"]                      # folders or files of a Streamlit app; default none

The config repo and `project-scaffolding` are found through the app's vendored
`src/fleet_paths.py`; without it or without an answer, under `$FLEET_ROOT`, else
beside the checkout `~/.claude/skills/_lib` points at.

Exit codes: 0 pass, not enabled or not applicable; 1 a rise, or the baseline is
missing / a mode was refused; 2 bad configuration, baseline or arguments; 3 NOT
CONFIRMED (`fleet-config`, the scaffold, the lint, the spec or git could not
answer) -- the gate fails on it. Modes: `check`, `--init`, `--update-baseline`
(shrink only), `--update-baseline --allow-additions` (shows in review).

Vendor-verbatim (manifest key `design_lint_ratchet`, siblings `ratchet_baseline`, `design_lint_rows`,
`design_lint_buttons`, `design_lint_states` and `design_lint_streamlit`), stdlib-only.
Mechanism and limits: docs/ratchets/web/design-lint-ratchet.md in project-scaffolding.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any


def _load_sibling(name: str) -> ModuleType:
    """A sibling module (`x` or `folder/x`), loaded by path so `python -P` (scripts/ off `sys.path`) finds it."""
    try:
        if __package__:  # imported as a package member (the tests)
            return importlib.import_module(f"{__package__}.{name.replace('/', '.')}")
        spec = importlib.util.spec_from_file_location(name.rpartition("/")[2], Path(__file__).parent / f"{name}.py")
        assert spec is not None and spec.loader is not None
        module = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except (ImportError, OSError, SyntaxError):
        print(f"design lint ratchet: NOT CONFIRMED: {name}.py is missing beside this script -- vendor it with its "
              "siblings (manifest keys design_lint_ratchet, ratchet_baseline, design_lint_rows, "
              "design_lint_buttons, design_lint_states and design_lint_streamlit)")
        sys.exit(3)


_baseline = _load_sibling("ratchet_baseline")  # where the baseline lives, and its move into .ratchets/
_rows = _load_sibling("web/design_lint_rows")  # the row-box contract
_buttons = _load_sibling("web/design_lint_buttons")  # the button-padding contract
_states = _load_sibling("web/design_lint_states")  # the hover-state contract
_streamlit = _load_sibling("web/design_lint_streamlit")  # the Streamlit profile

REPO_ROOT = _baseline.repo_root(Path(__file__))

RULES: tuple[str, ...] = ("contract", "vendored")
BASELINE_VERSION = 1
DEFAULT_BASELINE = ".ratchets/design-lint.json"
LABEL = "design lint ratchet"
EXIT_PASS, EXIT_RISE, EXIT_CONFIG, EXIT_NOT_CONFIRMED = 0, 1, 2, 3
TOOL_TIMEOUT_S = 300
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

#: Rows that are not the app's to fix at the change that trips them: printed, never counted.
REPORT_ONLY = frozenset({"spec-contrast", "accepted-exception"})
#: The lint's status for a finding of a contract that counts only where `switch_on` names it.
OPT_IN = "OPT-IN"
#: The row in which a publisher's lint says how many component files it judged.
PUBLISHED = "published-components"
_CONFIG_KEYS = {"enabled", "baseline", "publishes", "streamlit", _baseline.SWITCH_ON, _baseline.MAY_BE_EMPTY}
#: The app files the lint judges.
UI_SUFFIXES = (".css", ".html", ".js")
_LINE_NUMBER = re.compile(r"(\.[A-Za-z]{2,5}):\d+")
_RANKED = re.compile(r"\b(\d+px)x(\d+)\b")  # `22pxx3`: the value and how many rules use it
_COUNTS = re.compile(r"\b(\d+) [^\d,;:()]*?\(s\)|\bshowing \d+ of (\d+)")
_WORD = re.compile(r"[^\s,;:|()\[\]{}\"'`=]+")
#: File verdicts of `design_lint vendored` that are not the scaffold's current copy.
DIFFERING = ("FORKED", "MISSING", "UNREADABLE")


class ConfigError(RuntimeError):
    """The adopter's configuration or baseline is unusable (exit 2)."""


class NotConfirmed(RuntimeError):
    """A tool, a sibling repo or git could not answer, so the result is unknown (exit 3)."""


@dataclass(frozen=True)
class Tools:
    """`fleet-config`'s `skills/_lib` and the scaffold checkout the app's copies came from."""

    lib: Path
    scaffold: Path


@dataclass(frozen=True)
class Finding:
    key: str
    items: Counter[str]
    detail: str


# ----------------------------------------------------------------- config

def parse_config(data: dict[str, Any]) -> str | None:
    """`[design_lint_ratchet]` -> its baseline path, or None when the stage is not enabled."""
    table = data.get("design_lint_ratchet")
    if table is None:
        return None
    if not isinstance(table, dict):
        raise ConfigError("[design_lint_ratchet] must be a table")
    unknown = sorted(set(table) - _CONFIG_KEYS)
    if unknown:
        raise ConfigError(f"[design_lint_ratchet]: unknown key(s) {', '.join(unknown)}")
    enabled = table.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("[design_lint_ratchet] enabled must be true or false")
    if not enabled:
        return None
    baseline = _baseline.configured(table.get("baseline", DEFAULT_BASELINE), DEFAULT_BASELINE)
    if not isinstance(baseline, str) or not baseline:
        raise ConfigError("[design_lint_ratchet] baseline must be a non-empty string")
    return baseline


def switched_on(data: dict[str, Any]) -> frozenset[str]:
    """The opt-in contracts `[design_lint_ratchet] switch_on` makes count in this repo."""
    names = data["design_lint_ratchet"].get(_baseline.SWITCH_ON, [])
    if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
        raise ConfigError("[design_lint_ratchet] switch_on must be a list of contract names")
    return frozenset(names)


def _is_repo_path(value: object) -> bool:
    return isinstance(value, str) and not any(
        p in ("", ".", "..") or ":" in p or "\\" in p for p in value.split("/"))


def published_folder(data: dict[str, Any]) -> str | None:
    """The folder of components this repo authors, or None in an app that only copies them."""
    folder = data["design_lint_ratchet"].get("publishes")
    if folder is None:
        return None
    if not _is_repo_path(folder):
        raise ConfigError("[design_lint_ratchet] publishes must be a folder relative to the repo root, with `/`")
    return str(folder)


def streamlit_targets(data: dict[str, Any]) -> list[str]:
    """The folders or files of this repo's Streamlit app; empty in a repo without the Streamlit profile."""
    targets = data["design_lint_ratchet"].get("streamlit", [])
    if not isinstance(targets, list) or not all(_is_repo_path(t) for t in targets):
        raise ConfigError("[design_lint_ratchet] streamlit must be a list of folders or files relative to the "
                          "repo root, with `/`")
    return targets


def read_toml(root: Path) -> dict[str, Any]:
    path = root / ".fleet.toml"
    if not path.is_file():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read .fleet.toml: {exc}") from exc


# ------------------------------------------------------------------ tools

def _resolved_tools(root: Path) -> Tools | None:
    """The tools through the app's own vendored `src/fleet_paths.py`; None when it or an answer is missing."""
    path = root / "src" / "fleet_paths.py"
    if not path.is_file():
        return None
    name = "_design_lint_fleet_paths"
    try:
        # security-exempt: a fixed file of the repo under check, whose code this gate runs anyway
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None and spec.loader is not None
        paths = sys.modules[name] = importlib.util.module_from_spec(spec)  # a dataclass resolves its module here
        spec.loader.exec_module(paths)
        home, scaffold = paths.config_home(), paths.repo("project-scaffolding")
    except (ImportError, OSError, SyntaxError, AttributeError):
        return None
    if home.path is None or scaffold.path is None:
        return None
    return Tools(home.path / "skills" / "_lib", scaffold.path)


def find_tools(root: Path = REPO_ROOT) -> Tools:
    """The two sibling repos; NotConfirmed when either cannot be found.

    The resolver answers first; a machine with no `~/.fleet` answer, or an app that has not
    vendored `fleet_paths` yet, falls back to `$FLEET_ROOT`, then the checkout `~/.claude/skills/_lib`
    points at.
    """
    tools = _resolved_tools(root)
    if tools is None:
        named = os.environ.get("FLEET_ROOT", "").strip()
        if named:
            lib = Path(named) / "fleet-config" / "skills" / "_lib"
            fleet = Path(named)
        else:
            lib = (Path.home() / ".claude" / "skills" / "_lib").resolve()
            fleet = lib.parents[2]
        tools = Tools(lib, fleet / "project-scaffolding")
    for needed in (tools.lib / "design_lint" / "__main__.py", tools.lib / "ux_surface.py"):
        if not needed.is_file():
            raise NotConfirmed(f"fleet-config's {needed.name} not found at {needed.parent} -- "
                               "set FLEET_CONFIG_HOME or FLEET_ROOT, or run the config repo's install.ps1")
    return tools


def _run(cmd: list[str], what: str, extra_env: dict[str, str] | None = None) -> bytes:
    """A command's stdout; any failure to answer is NotConfirmed, with what it printed."""
    env = {**os.environ, "PYTHONUTF8": "1", "GIT_OPTIONAL_LOCKS": "0", **(extra_env or {})}
    try:
        proc = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW,
                              timeout=TOOL_TIMEOUT_S, env=env, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NotConfirmed(f"{what} could not run: {exc}") from exc
    if proc.returncode != 0:
        said = (proc.stdout + proc.stderr).decode("utf-8", "replace").strip().splitlines()
        raise NotConfirmed(f"{what} exited {proc.returncode}: {said[-1] if said else '(no output)'}")
    return proc.stdout


def _json(cmd: list[str], what: str, extra_env: dict[str, str] | None = None) -> Any:
    try:
        return json.loads(_run(cmd, what, extra_env).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise NotConfirmed(f"{what} did not print JSON: {exc}") from exc


def _git(repo: Path, *args: str, extra_env: dict[str, str] | None = None) -> bytes:
    return _run(["git", "-C", str(repo), "-c", "core.quotepath=off", *args], f"git {args[0]} in {repo.name}",
                extra_env)


@contextmanager
def working_tree_index(root: Path) -> Iterator[dict[str, str]]:
    """The environment under which `git ls-files` also names the files not staged yet.

    `design_lint` picks its files with `git ls-files` but reads a vendored component from disk,
    so one not yet staged is judged without the tokens it declares itself. The names go into a
    throwaway copy of the index; the repo's own index is not written.
    """
    index = root / _git(root, "rev-parse", "--git-path", "index").decode("utf-8", "replace").strip()
    with tempfile.TemporaryDirectory(prefix="design-lint-") as tmp:
        copy = Path(tmp) / "index"
        try:
            if index.is_file():  # a repo with nothing staged yet has no index
                # runtime-write-exempt: a throwaway copy of the index in the temp dir, removed with it
                shutil.copyfile(index, copy)
        except OSError as exc:
            raise NotConfirmed(f"cannot copy the git index of {root.name}: {exc}") from exc
        env = {"GIT_INDEX_FILE": str(copy)}
        _git(root, "add", "--intent-to-add", "--", ".", extra_env=env)
        yield env


def _static_folder(root: Path, listed: list[str]) -> str:
    """The folder the app's page serves its files from: the `static` above the files that name a component."""
    found = {path[:path.index("static/") + len("static")] for path in listed
             if "static/" in path and _baseline.packaged_components(root, [path])}
    if len(found) != 1:
        raise NotConfirmed("the app loads packaged web components, but which `static` folder serves them is unclear: "
                           f"{', '.join(sorted(found)) or 'none names one'}")
    return found.pop()


@contextmanager
def with_packaged_components(root: Path, listed: list[str], env: dict[str, str]) -> Iterator[tuple[Path, dict[str, str]]]:
    """The tree the contracts are judged on, and its git environment.

    The lint asks whether the nav, a modal's rules or the motion rule exist in what the app ships, and
    reads that from its folder. An app that serves components from the installed `fleet-helpers` has no
    copy there, so it is judged on a throwaway copy of its files with the ones it loads put in place.
    """
    packaged = _baseline.packaged_components(root, listed)
    if not packaged:
        yield root, env
        return
    static = _static_folder(root, listed)
    with tempfile.TemporaryDirectory(prefix="design-lint-tree-") as tmp:
        tree = Path(tmp) / root.name
        wanted = {path: root / path for path in listed if path}
        # A file the app keeps wins, as it does when the page is served.
        wanted = {f"{static}/{path}": file for path, file in packaged.items()} | wanted
        try:
            for path, file in wanted.items():
                if file.is_file():  # tracked but deleted in the working tree: nothing to judge
                    # runtime-write-exempt: a throwaway tree in the temp dir, removed with it
                    (tree / path).parent.mkdir(parents=True, exist_ok=True)
                    # runtime-write-exempt: a throwaway tree in the temp dir, removed with it
                    shutil.copyfile(file, tree / path)
        except OSError as exc:
            raise NotConfirmed(f"cannot lay out {root.name} with its packaged components: {exc}") from exc
        print(f"{LABEL}: judged with {len(packaged)} component file(s) of the installed fleet-helpers in place")
        _git(tree, "init", "-q")
        _git(tree, "add", "--intent-to-add", "-f", "--", ".")
        yield tree, {}


def ux_surface(tools: Tools, root: Path) -> str | None:
    """The spec this repo is held to (`web-app` / `web-page`), or None when no design spec applies."""
    out = _run([sys.executable, str(tools.lib / "ux_surface.py"), "applies", str(root)], "ux_surface.py")
    answers = dict(line.split("=", 1) for line in out.decode("utf-8", "replace").splitlines() if "=" in line)
    applies, kind = answers.get("SPEC_APPLIES", "").strip(), answers.get("SPEC_KIND", "").strip()
    if applies == "no":
        return None
    if applies != "yes" or kind not in ("web-app", "web-page"):
        raise NotConfirmed("ux_surface.py gave no usable SPEC_APPLIES / SPEC_KIND answer")
    return kind


def lint(tools: Tools, root: Path, lens: str, surface: str, env: dict[str, str], *extra: str) -> Any:
    cmd = [sys.executable, str(tools.lib / "design_lint"), lens, str(root), "--surface", surface, *extra]
    if lens == "vendored":
        cmd += ["--scaffold", str(tools.scaffold)]
    return _json(cmd, f"design_lint {lens}", env)


# -------------------------------------------------------------- contracts

def _finding_identity(row: Any) -> tuple[str, str, str]:
    """A row without what `design_lint` added for its accepted exception."""
    detail = str(row.get("detail") or "").split(" [accepted exception not applied", 1)[0]
    return str(row.get("id")), str(row.get("evidence") or ""), detail


def _with_checkout_exceptions(rows: Any, tools: Tools, root: Path, surface: str, env: dict[str, str]) -> Any:
    """The throwaway tree's rows, with each exception it could not apply judged on the real checkout.

    An `identical_to` assertion reads a sibling repo beside the linted folder and the committed blobs
    of both, and the tree has neither. A finding the checkout does not raise in the same words
    keeps the tree's row, so it stays raised.
    """
    if not isinstance(rows, list) or not any(isinstance(row, dict) and "exception" in row for row in rows):
        return rows
    real = lint(tools, root, "contracts", surface, env)
    if not isinstance(real, list):
        raise NotConfirmed("design_lint contracts returned no check rows")
    judged = {_finding_identity(row): row for row in real if isinstance(row, dict)}
    return [judged.get(_finding_identity(row), row) if isinstance(row, dict) and "exception" in row else row
            for row in rows]


def contract_items(status: str, detail: str) -> Counter[str]:
    """What a lint row claims, as a multiset a fix can only shrink.

    A row that states totals (`23 arrow/shape character(s)`) is held to the totals, because
    its list of sites is cut off and would shift under a fix; any other row to its words.
    Line numbers and the upstream-only part of a detail are dropped.
    """
    text = " | ".join(part for part in detail.split(" | ") if "fix upstream" not in part)
    text = _LINE_NUMBER.sub(r"\1", text)
    ranked = Counter({value: int(n) for value, n in _RANKED.findall(text)})
    counts = Counter({f"total {i}": int(a or b) for i, (a, b) in enumerate(_COUNTS.findall(text), 1)})
    items = ranked + counts if ranked or counts else Counter(
        word for word in (w.strip(".") for w in _WORD.findall(text)) if word)
    if status == "FAIL":
        items["status FAIL"] = 1
    return items


def _counted_status(row: dict[str, Any], switched: frozenset[str]) -> str | None:
    """The status a row is judged by; None for an opt-in finding this repo has not switched on."""
    if row["status"] != OPT_IN:
        return str(row["status"])
    if row.get("raised_status") not in ("WARN", "FAIL"):
        raise NotConfirmed(f"design_lint contracts returned an opt-in {row['id']} row without its raised status")
    return str(row["raised_status"]) if row["id"] in switched else None


def contract_findings(rows: Any, switched: frozenset[str] = frozenset()) -> tuple[list[Finding], list[str]]:
    """(findings, notes) from `design_lint contracts`; `switched` names the opt-in contracts that count."""
    if not isinstance(rows, list) or not rows:
        raise NotConfirmed("design_lint contracts returned no check rows")
    found: dict[str, Finding] = {}
    notes: list[str] = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not isinstance(row.get("status"), str):
            raise NotConfirmed("design_lint contracts returned a row without an id and status")
        status, detail = _counted_status(row, switched), str(row.get("detail") or "")
        if status is None:
            notes.append(f"not enabled here: {row['id']}: {detail}")
            continue
        if status not in ("WARN", "FAIL"):
            continue
        if row["id"] in REPORT_ONLY:
            notes.append(f"not counted: {row['id']}: {detail}")
            continue
        target = re.sub(r":\d+$", "", str(row.get("evidence") or ""))
        key = f"contract: {row['id']}" + (f" @ {target}" if target else "")
        items = contract_items(status, detail)
        if key in found:
            items, detail = items + found[key].items, f"{found[key].detail}\n      {detail}"
        found[key] = Finding(key, items, f"{status}: {detail}")
    unknown = sorted(switched - {row["id"] for row in rows})
    if unknown:
        raise NotConfirmed(f"switch_on names {', '.join(unknown)}, which design_lint does not report for this repo -- "
                           "a misspelt name, or a fleet-config from before that contract")
    return list(found.values()), notes


# --------------------------------------------------------------- vendored

def declared_forks(data: dict[str, Any]) -> list[str]:
    """Scaffold paths `[vendored_forks]` declares with a reason."""
    table = data.get("vendored_forks")
    if not isinstance(table, dict):
        return []
    return [str(entry["src"]).strip("/") for entry in table.values()
            if isinstance(entry, dict) and entry.get("src") and entry.get("reason")]


def judge_copy(label: str, copy: dict[str, Any]) -> tuple[Counter[str], str] | None:
    """(items, what happened) for a copy the app changed; None when it is only behind."""
    state, path = copy.get("state"), copy.get("path")
    if state == "behind":
        return None
    if state == "deleted" and path:
        return Counter({"deleted": 1}), f"{path} was deleted in the app"
    if state == "edited" and path and copy.get("digest"):
        return Counter({f"content {copy['digest']}": 1}), f"{path} matches no version project-scaffolding committed"
    if state == "unconfirmed" and copy.get("why"):
        raise NotConfirmed(str(copy["why"]))
    raise NotConfirmed(f"design_lint vendored gave an unusable copy_state for {label}")


def vendored_findings(tools: Tools, root: Path, surface: str, forks: list[str],
                      env: dict[str, str]) -> tuple[list[Finding], list[str]]:
    """(findings, notes) from `design_lint vendored`, which tells an edited copy from an old one."""
    report = lint(tools, root, "vendored", surface, env)
    if not isinstance(report, dict) or "components" not in report:
        why = report.get("error") if isinstance(report, dict) else "unexpected output"
        raise NotConfirmed(f"design_lint vendored: {why}")
    found: list[Finding] = []
    notes: list[str] = []
    behind: list[str] = []
    for comp, entry in sorted(report["components"].items()):
        states = entry.get("copy_state")
        if not isinstance(states, dict):
            raise NotConfirmed("design_lint vendored reports no copy_state -- update fleet-config")
        for name, verdict in sorted(entry.get("files", {}).items()):
            if verdict not in DIFFERING:
                continue
            label = f"{comp}/{name}"
            copy = states.get(name)
            if not isinstance(copy, dict) or not isinstance(copy.get("ref"), str):
                raise NotConfirmed(f"design_lint vendored gave no copy_state for {label}")
            if any(copy["ref"] == fork or copy["ref"].startswith(f"{fork}/") for fork in forks):
                notes.append(f"declared fork: {label}")
                continue
            changed = judge_copy(label, copy)
            if changed is None:
                behind.append(label)
            else:
                found.append(Finding(f"vendored: {label}", *changed))
    if behind:
        notes.append(f"behind project-scaffolding, not blocked (re-vendor): {', '.join(behind)}")
    return found, notes


def _published_rows(tools: Tools, root: Path, folder: str, env: dict[str, str]) -> Any:
    """The contract rows for the components under `folder`; NotConfirmed unless the lint says it judged them."""
    rows = lint(tools, root, "contracts", "web-app", env, "--publisher", folder)
    read = [row for row in rows if isinstance(row, dict) and row.get("id") == PUBLISHED] if isinstance(rows, list) else []
    if not read:
        raise NotConfirmed(f"design_lint contracts returned no {PUBLISHED} row, so it judged no component")
    print(f"{LABEL}: {read[0].get('detail')}")
    return rows


def _with_own_contracts(rows: Any, root: Path, files: list[str], *, publisher: bool = False) -> Any:
    """`rows` of the lint plus the rows read here for `files`; an unusable lint answer is left for its reader."""
    if not isinstance(rows, list) or not rows:
        return rows
    styles = [name for name in files if name.lower().endswith(".css")]
    try:
        markup = (_rows.read_ui(root, name) or "" for name in files if name not in styles)
        partners = None if publisher else _buttons.partner_classes(markup)
        return [*rows, *_rows.contract_rows(root, files),
                *_rows.contract_rows(root, files, _rows.PENCIL_RULE, _rows.pencils),
                *_rows.contract_rows(root, styles, _buttons.RULE,
                                     lambda text, _suffix: _buttons.css_problems(text, partners)),
                *_rows.contract_rows(root, styles, _states.RULE, lambda text, _suffix: _states.css_problems(text))]
    except _rows.Unreadable as exc:
        raise NotConfirmed(str(exc)) from exc


def scan_published(tools: Tools, root: Path, folder: str, data: dict[str, Any]) -> tuple[list[Finding], list[str]]:
    """(findings, notes) of the contracts on the components this repo authors."""
    with working_tree_index(root) as env:
        listed = _git(root, "ls-files", "-z", "--", folder, extra_env=env).decode("utf-8", "replace").split("\0")
        files = [p for p in listed if p.lower().endswith(UI_SUFFIXES)]
        _baseline.ScanGuard(root, "design_lint_ratchet").targets(
            [folder], files, lambda path, name: path.startswith(f"{name}/")).check(files)
        rows = _with_own_contracts(_published_rows(tools, root, folder, env), root,
                                   [p for p in files if not p.startswith(f"{folder}/demo/")], publisher=True)
        return contract_findings(rows, switched_on(data))


def scan(tools: Tools, root: Path, surface: str, data: dict[str, Any]) -> tuple[list[Finding], list[str]]:
    with working_tree_index(root) as env:
        listed = _git(root, "ls-files", "-z", extra_env=env).decode("utf-8", "replace").split("\0")
        files = [p for p in listed if p.lower().endswith(UI_SUFFIXES)]
        _baseline.ScanGuard(root, "design_lint_ratchet").check(files)
        with with_packaged_components(root, listed, env) as (tree, tree_env):
            rows = lint(tools, tree, "contracts", surface, tree_env)
            if tree != root:
                rows = _with_checkout_exceptions(rows, tools, root, surface, env)
        if surface == "web-app":
            rows = _with_own_contracts(rows, root, [p for p in files if "/_vendored/" not in f"/{p}"])
        contracts, contract_notes = contract_findings(rows, switched_on(data))
        copies, copy_notes = vendored_findings(tools, root, surface, declared_forks(data), env)
    return contracts + copies, contract_notes + copy_notes


def scan_streamlit(root: Path, targets: list[str]) -> list[Finding]:
    """The findings of the Streamlit profile on the files under `targets`."""
    with working_tree_index(root) as env:
        listed = _git(root, "ls-files", "-z", extra_env=env).decode("utf-8", "replace").split("\0")
    files = _streamlit.app_files(listed, targets)
    _baseline.ScanGuard(root, "design_lint_ratchet").targets(targets, files, _streamlit.under).check(files)
    try:
        return [Finding(*found) for found in _streamlit.findings(root, listed, files)]
    except _streamlit.Unreadable as exc:
        raise NotConfirmed(str(exc)) from exc


def _declares_ux_surface(root: Path) -> bool:
    """False when the repo has no `## UX surface` block, which `ux_surface.py` answers as `SPEC_APPLIES=no`."""
    path = root / "CLAUDE.md"
    try:
        return path.is_file() and re.search(r"^##\s+UX surface\b", path.read_text(encoding="utf-8-sig"), re.M) is not None
    except (OSError, UnicodeDecodeError) as exc:
        raise NotConfirmed(f"cannot read CLAUDE.md: {exc}") from exc


def web_findings(root: Path, data: dict[str, Any], tools: Tools | None) -> tuple[list[Finding], list[str]] | None:
    """(findings, notes) of the web rules, or None when no design spec applies here."""
    folder = published_folder(data)
    if streamlit_targets(data) and not folder and not _declares_ux_surface(root):
        return None  # so a Streamlit repo needs no fleet machine
    tools = tools or find_tools(root)
    surface = "web-app" if folder else ux_surface(tools, root)
    if surface is None:
        return None
    return scan_published(tools, root, folder, data) if folder else scan(tools, root, surface, data)


# ---------------------------------------------------------------- baseline

def read_baseline(path: Path) -> dict[str, Counter[str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"cannot read baseline {path}: {exc}") from exc
    except ValueError as exc:
        raise ConfigError(f"baseline {path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != BASELINE_VERSION:
        raise ConfigError(f"baseline {path}: expected an object with version {BASELINE_VERSION}")
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise ConfigError(f"baseline {path}: `entries` must be a list")
    out: dict[str, Counter[str]] = {}
    for entry in entries:
        items = entry.get("items") if isinstance(entry, dict) else None
        if (not isinstance(items, dict) or not isinstance(entry.get("key"), str) or not entry["key"]
                or not all(type(n) is int and n > 0 for n in items.values())):
            raise ConfigError(f"baseline {path}: each entry needs a `key` and `items` with positive counts")
        out[entry["key"]] = Counter(items)
    return out


def render_baseline(entries: dict[str, Counter[str]]) -> str:
    """Sorted, one entry per line, so a change to one finding is one line in review."""
    lines = ",\n".join(
        f'    {{"key": {json.dumps(key)}, "items": {json.dumps(dict(sorted(entries[key].items())))}}}'
        for key in sorted(entries))
    body = "[\n" + lines + "\n  ]" if lines else "[]"
    return f'{{\n  "version": {BASELINE_VERSION},\n  "entries": {body}\n}}\n'


# -------------------------------------------------------------------- CLI

def _rose(found: list[Finding], baseline: dict[str, Counter[str]]) -> list[Finding]:
    return [f for f in found if f.key not in baseline or f.items - baseline[f.key]]


def _report(rose: list[Finding], baseline: dict[str, Counter[str]]) -> None:
    print(f"{LABEL}: {len(rose)} finding(s) the baseline does not hold:")
    for f in rose:
        extra = ", ".join(sorted(f.items - baseline.get(f.key, Counter())))
        print(f"  {f.key} ({'new: ' + extra if f.key in baseline else 'not baselined'})")
        print(f"      {f.detail}")


def _write(path: Path, entries: dict[str, Counter[str]]) -> None:
    # runtime-write-exempt: the repo's own baseline file, named by the config, never a code folder
    path.write_text(render_baseline(entries), encoding="utf-8", newline="\n")


def _load_baseline(path: Path, name: str, init: bool) -> dict[str, Counter[str]] | int:
    if init:
        if path.exists():
            print(f"{LABEL}: {name} already exists; --init never overwrites it")
            return EXIT_CONFIG
        return {}
    if not path.is_file():
        print(f"{LABEL}: FAIL: baseline {name} is missing -- run `python scripts/design_lint_ratchet.py --init`")
        return EXIT_RISE
    try:
        return read_baseline(path)
    except ConfigError as exc:
        print(f"{LABEL}: BASELINE ERROR: {exc}")
        return EXIT_CONFIG


def _verdict(path: Path, name: str, found: list[Finding], baseline: dict[str, Counter[str]],
             *, init: bool, update: bool, allow_additions: bool) -> int:
    current = {f.key: f.items for f in found}
    if init:
        _write(path, current)
        print(f"{LABEL}: wrote {name} with {len(current)} finding(s)")
        return EXIT_PASS
    rose = _rose(found, baseline)
    shrunk = sum(1 for key, items in baseline.items() if items - current.get(key, Counter()))
    if update:
        if rose and not allow_additions:
            _report(rose, baseline)
            print(f"{LABEL}: nothing written -- fix the finding, or raise the baseline with --allow-additions")
            return EXIT_RISE
        _write(path, current)
        print(f"{LABEL}: {name} now has {len(current)} finding(s) ({shrunk} lowered or dropped, "
              f"{len(rose)} raised or added)")
        return EXIT_PASS
    if rose:
        _report(rose, baseline)
        print("  Fix it here: follow design.md for a contract; take a Streamlit colour or font from "
              "`[theme]` in .streamlit/config.toml (`st.get_option(\"theme.primaryColor\")`); change a vendored component in "
              "project-scaffolding and re-vendor it, never in the app (docs/ratchets/web/design-lint-ratchet.md). A real "
              "exception is a `<rule>-exempt: <reason>` comment where the contract reads one, or a [[design.accepted]] or [vendored_forks] entry with its reason; or (reviewed) "
              "raise the baseline with `--update-baseline --allow-additions`.")
        return EXIT_RISE
    print(f"{LABEL}: PASS ({len(current)} baselined finding(s), none new)")
    if shrunk:
        print("  some baselined findings are fixed -- run "
              "`python scripts/design_lint_ratchet.py --update-baseline` to lower it")
    return EXIT_PASS


def run(root: Path, *, init: bool = False, update: bool = False, allow_additions: bool = False,
        tools: Tools | None = None) -> int:
    try:
        data = read_toml(root)
        name = parse_config(data)
        if name is not None:
            switched_on(data)
            published_folder(data)
            streamlit = streamlit_targets(data)
    except ConfigError as exc:
        print(f"{LABEL}: CONFIG ERROR: {exc}")
        return EXIT_CONFIG
    if name is None:
        if init or update:
            print(f"{LABEL}: not enabled -- set [design_lint_ratchet] enabled = true in .fleet.toml first")
            return EXIT_CONFIG
        print(f"{LABEL}: not enabled (no [design_lint_ratchet] enabled = true in .fleet.toml)")
        return EXIT_PASS
    try:
        web = web_findings(root, data, tools)
        if web is None and not streamlit:
            print(f"{LABEL}: not applicable (the `## UX surface` block says no design spec applies)")
            return EXIT_PASS
        found, notes = web or ([], [])
        found += scan_streamlit(root, streamlit) if streamlit else []
        path = _baseline.resolve(root, name, DEFAULT_BASELINE, LABEL)
        if path is None:
            return EXIT_CONFIG
        baseline = _load_baseline(path, name, init)
        if isinstance(baseline, int):
            return baseline
    except NotConfirmed as exc:
        print(f"{LABEL}: NOT CONFIRMED: {exc}")
        print("  (the lint did not run to an answer, so this is neither a pass nor a finding)")
        return EXIT_NOT_CONFIRMED
    for note in notes:
        print(f"  {note}")
    return _verdict(path, name, found, baseline, init=init, update=update, allow_additions=allow_additions)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repo root (default: this repo)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true", help="write the first baseline; never overwrites")
    mode.add_argument("--update-baseline", action="store_true", help="drop fixed findings (shrink only)")
    parser.add_argument("--allow-additions", action="store_true",
                        help="with --update-baseline: also add findings (shows in review)")
    args = parser.parse_args(argv)
    if args.allow_additions and not args.update_baseline:
        parser.error("--allow-additions only applies with --update-baseline")
    return run(args.root.resolve(), init=args.init, update=args.update_baseline,
               allow_additions=args.allow_additions)


if __name__ == "__main__":
    # Reports contain non-ASCII; a cp1252 console would otherwise crash after the verdict.
    for _stream in (sys.stdout, sys.stderr):
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # real console streams are TextIOWrapper
    sys.exit(main())
