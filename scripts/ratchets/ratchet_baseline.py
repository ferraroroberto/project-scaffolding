"""Where every gate ratchet keeps its baseline: `.ratchets/<name>.json`, so the repo root holds no debt records.

Each ratchet loads this sibling to resolve its baseline path. A ratchet from before the folder kept
the file at the root as `.<name>-ratchet-baseline.json`; the first run of a newer copy moves it into
`.ratchets/` and says so, and the move must be committed. There is never a second copy: when both
exist, `resolve` names them and returns None, and the ratchet exits 2 with both left untouched.

Adopters wrote the old default out in `.fleet.toml` (`baseline = ".<name>-ratchet-baseline.json"`);
`configured` reads that value as the new default, so an existing table needs no edit. Any other
`baseline` value is a deliberate choice and is used as written, with no move.

It also holds the warn-first switch: a rule a ratchet ships after the package's 1.0.0 is listed in
`WARN_FIRST` and reports as a warning, never a failure, until the repo names it in the table's
`switch_on` list. The security ratchet never uses it: a new security rule fails at once.

And it answers which shared `src/` helpers the repo takes from the pinned `fleet-helpers` package
instead of holding a copy, for the ratchets that would otherwise look for the copy.

And it holds the scan guard: a check whose scan target matched no file read nothing, so it exits 4
(`EMPTY_SCAN`), never a pass, unless `may_be_empty` in the ratchet's table names the target and why.

Vendor-verbatim (manifest key `ratchet_baseline`), stdlib-only, no import of any ratchet.
Mechanism: docs/ratchets/general/ratchet-catalog.md in project-scaffolding.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import tomllib
from collections.abc import Callable, Collection, Iterable
from pathlib import Path, PurePosixPath
from typing import NoReturn

FOLDER = ".ratchets"
#: The `[<name>_ratchet]` key a repo lists a warn-first rule under to make it fail like any other.
SWITCH_ON = "switch_on"
#: The package `src/__init__.py` puts on the app's own `src` path (docs/shared-code/helpers-package.md in project-scaffolding).
HELPERS_PACKAGE = "fleet-helpers"
#: Rules each ratchet added after the package's 1.0.0, by table name. Until a repo switches one on, its
#: hits are printed as a warning, kept out of the baseline, and never fail. Never holds `security_ratchet`.
WARN_FIRST: dict[str, tuple[str, ...]] = {
    "personal_data_ratchet": ("internal-host",),
    "structure_ratchet": ("loose", "entries", "name-claim", "thin", "init-only", "test-level", "test-domain",
                          "security-tests"),
}

EXIT_CONFIG, EXIT_EMPTY_SCAN = 2, 4
#: The `[<name>_ratchet]` key that maps a scan target which may match no file to the reason.
MAY_BE_EMPTY = "may_be_empty"
#: The name of the target every scan has: all the files the ratchet reads in this repo.
WHOLE_SCAN = "."


def installed(script: Path) -> bool:
    """True when the script runs from an installed package rather than a copy inside a repo."""
    return "site-packages" in script.resolve().parts


def repo_root(script: Path) -> Path:
    """The repo a ratchet script serves: the nearest folder above it holding `.fleet.toml`.

    The scaffold keeps the scripts one folder deeper (`scripts/ratchets/`) than an adopter's flat
    `scripts/`, so the bytes cannot say how far up the root is. Two levels up when no folder has one.
    Run from the installed package, the repo is the working folder or the nearest one above it holding
    `.fleet.toml`: an environment can be shared by several checkouts, so its own location says nothing.
    """
    here = script.resolve()
    if installed(here):
        cwd = Path.cwd().resolve()
        return next((p for p in (cwd, *cwd.parents) if (p / ".fleet.toml").is_file()), cwd)
    return next((p for p in here.parents if (p / ".fleet.toml").is_file()), here.parent.parent)


def packaged_helpers_dir(root: Path) -> Path | None:
    """The folder of the installed package this repo's `fleet-helpers` pin (`requirements.txt`) puts on `src`.

    None without the pin, and None when the pinned package is not installed here: the caller then
    judges the repo as if the helpers were missing, so an environment that lacks them never passes.
    """
    pins = root / "requirements.txt"
    if not pins.is_file() or not any(
            line.startswith(HELPERS_PACKAGE) for line in pins.read_text(encoding="utf-8").splitlines()):
        return None
    spec = importlib.util.find_spec(HELPERS_PACKAGE.replace("-", "_"))
    return Path(spec.origin).parent / "modules" if spec is not None and spec.origin else None


def packaged_helpers(root: Path) -> frozenset[str]:
    """The `src/` modules (`build_info`, `notify`) that come from the pinned package; empty when none do."""
    modules = packaged_helpers_dir(root)
    return frozenset() if modules is None else frozenset(
        p.stem for p in modules.iterdir() if p.suffix == ".py" or (p / "__init__.py").is_file())


def warned_rules(table_name: str, table: dict[str, object]) -> frozenset[str]:
    """The warn-first rules of `table_name` this repo has not switched on; ValueError on a malformed `switch_on`."""
    new = WARN_FIRST.get(table_name, ())
    value = table.get(SWITCH_ON, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"[{table_name}] {SWITCH_ON} must be a list of rule names")
    unknown = sorted(set(value) - set(new))
    if unknown:
        raise ValueError(f"[{table_name}] {SWITCH_ON} names a rule that is not warn-first: {', '.join(unknown)}"
                         f" (warn-first here: {', '.join(new) or 'none'})")
    return frozenset(new) - frozenset(value)


def report_warned(label: str, table_name: str, counts: dict[str, int]) -> None:
    """One warning line per warn-first rule with hits; nothing when none has any."""
    for rule in sorted(r for r, n in counts.items() if n):
        print(f"{label}: WARN (warn-first rule, not failing): {counts[rule]} hit(s) of `{rule}` -- to make it "
              f"fail, add \"{rule}\" to {SWITCH_ON} in [{table_name}] and run --update-baseline "
              "--allow-additions once, so the baseline absorbs what exists")


_PRIVATE_V4 = re.compile(
    r"(?<![\w.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))"
    r"\.\d{1,3}\.\d{1,3}(?![\w.]|/\d)")
_TAILNET_NAME = re.compile(r"(?i)\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.ts\.net\b")


def private_host(line: str) -> str | None:
    """The first private-LAN or CGNAT/tailnet IPv4 address on the line, else the first `*.ts.net` name; a CIDR network is neither."""
    for match in _PRIVATE_V4.finditer(line):
        if all(int(octet) <= 255 for octet in match.group(0).split(".")):
            return match.group(0)
    tailnet = _TAILNET_NAME.search(line)
    return tailnet.group(0) if tailnet else None


def history_gap(git: Callable[..., str | None], revisions: str) -> str | None:
    """Why the history of `revisions` cannot be read whole (`git(*args)` gives stdout, or None on a failure); None when it can."""
    if revisions.startswith("-") or git("rev-list", "--max-count=1", revisions, "--") is None:
        return "git could not read the revisions asked for"
    if (git("rev-parse", "--is-shallow-repository") or "").strip() != "false":
        return "this is a shallow clone, or git could not tell: the older commits are not here (`git fetch --unshallow`)"
    return None


def legacy_of(default: str) -> str:
    """The root path a ratchet kept its baseline at before `.ratchets/`: `.ratchets/x.json` -> `.x-ratchet-baseline.json`."""
    return f".{PurePosixPath(default).stem}-ratchet-baseline.json"


def configured(value: object, default: str) -> object:
    """The `baseline` value as the ratchet should read it: the old root default means the new default."""
    return default if value == legacy_of(default) else value


def resolve(root: Path, baseline: str, default: str, label: str) -> Path | None:
    """The baseline file, after moving an old root copy into `.ratchets/` once.

    Creates `.ratchets/` so `--init` can write into it. None, after printing why, when both copies exist:
    they could disagree, so neither is picked.
    """
    path, legacy = root / baseline, root / legacy_of(default)
    if baseline != default:
        return path
    # runtime-write-exempt: .ratchets/ holds the repo's baselines, never a code folder
    path.parent.mkdir(exist_ok=True)
    if not legacy.is_file():
        return path
    if path.exists():
        print(f"{label}: CONFIG ERROR: both {legacy.name} and {baseline} exist -- keep one, delete the other")
        return None
    # runtime-write-exempt: the repo's own baseline moving into .ratchets/; os.replace keeps one copy at every instant
    legacy.replace(path)
    print(f"{label}: moved {legacy.name} to {baseline} -- commit the move")
    return path


# -------------------------------------------------------------- scan guard

def _stop(message: str, code: int) -> NoReturn:
    """End the ratchet's run: no caller can go on to a verdict about files it never read."""
    print(message)
    sys.exit(code)


class ScanGuard:
    """How many files each scan target of one ratchet matched, and the refusal to pass on none.

    `declared` adds the targets the repo itself wrote under a config key; a ratchet's built-in default
    is not one, so a repo without `docs/` is judged on the whole scan. `check` closes the scan.
    """

    def __init__(self, root: Path, table_name: str) -> None:
        self._table_name = table_name
        self._label = table_name.replace("_", " ")
        path = root / ".fleet.toml"
        data = tomllib.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
        table = data.get(table_name)
        self._table: dict[str, object] = table if isinstance(table, dict) else {}
        self._counts: dict[str, int] = {}

    def declared(self, key: str, files: Collection[str], match: Callable[[str, str], bool]) -> ScanGuard:
        """Count the `files` under each target the repo lists in `key`; nothing when the key is absent."""
        value = self._table.get(key)
        return self.targets(value if isinstance(value, list) else (), files, match)

    def targets(self, names: Iterable[str], files: Collection[str], match: Callable[[str, str], bool]) -> ScanGuard:
        """Count the `files` under each named target; a target counted twice keeps its larger count."""
        for name in names:
            self._counts[name] = max(self._counts.get(name, 0), sum(match(f, name) for f in files))
        return self

    def check(self, files: Collection[str]) -> None:
        """Print the counts; exit 4 when a target matched nothing and is not declared so."""
        allowed = self._allowed()
        stale = sorted(set(allowed) - set(self._counts) - {WHOLE_SCAN})
        if stale:
            _stop(f"{self._label}: CONFIG ERROR: [{self._table_name}] {MAY_BE_EMPTY} names no scan target: "
                  f"{', '.join(stale)} (targets here: {', '.join([WHOLE_SCAN, *self._counts])})", EXIT_CONFIG)
        each = ", ".join(f"{name}: {n}" for name, n in self._counts.items())
        print(f"{self._label}: scanned {len(files)} file(s)" + (f" ({each})" if each else ""))
        # The repo's own targets name an empty scan better than the whole does, so the whole speaks only without one.
        empty = [name for name, n in self._counts.items() if not n] or ([] if files else [WHOLE_SCAN])
        for name in empty:
            if name in allowed:
                print(f"{self._label}: {self._named(name)} matched no files, declared {MAY_BE_EMPTY}: {allowed[name]}")
        blocked = [self._named(name) for name in empty if name not in allowed]
        if blocked:
            _stop(
                f"{self._label}: EMPTY_SCAN: {', '.join(blocked)} matched no files, so nothing there was checked\n"
                f"  Point the target at the folder the files moved to, or, when it may be empty, say why: "
                f'{MAY_BE_EMPTY} = {{ "<target>" = "<reason>" }} in [{self._table_name}]', EXIT_EMPTY_SCAN)

    @staticmethod
    def _named(name: str) -> str:
        return f'the whole scan ("{WHOLE_SCAN}")' if name == WHOLE_SCAN else f'scan target "{name}"'

    def _allowed(self) -> dict[str, str]:
        value = self._table.get(MAY_BE_EMPTY, {})
        if not isinstance(value, dict) or not all(isinstance(v, str) and v.strip() for v in value.values()):
            _stop(f"{self._label}: CONFIG ERROR: [{self._table_name}] {MAY_BE_EMPTY} must map a scan target "
                  "to the reason it may match no files", EXIT_CONFIG)
        return {str(name): str(why).strip() for name, why in value.items()}
