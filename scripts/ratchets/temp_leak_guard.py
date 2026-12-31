"""Run a test command under its own temp folder and name every folder it leaves behind.

    python scripts/temp_leak_guard.py -- python -m pytest -q
    python scripts/temp_leak_guard.py --root <repo> -- <command...>

Reads `[temp_leak_guard]` in `.fleet.toml`. With the table absent or `enabled = false` the command runs
unchanged. With it on, the guard makes one short folder in the system temp folder, points `TEMP`, `TMP`
and `TMPDIR` at it for the command and every child it spawns, then lists the immediate child folders the
command left in it. Singleton tool caches (`pytest-of-*`, `node-compile-cache`, `semgrep-mcp`) and the
`allow` patterns do not count. The per-run folder is removed afterwards, read-only files included, so even
a failing run adds nothing to the host's temp folder.

Why a private root: a diff of the shared temp folder is noisy under parallel runs and slow when the folder
holds hundreds of thousands of entries; a folder the run owns lists in milliseconds and names the leak.

Exit codes (a state is never folded into a pass):

  0  the command passed and left nothing, or `mode = "report"` (the default) listed what it left
  1  the command passed but left folders, and `mode = "enforce"`
  2  a configuration error, no command given, or the command names no program
  3  NOT CONFIRMED: the per-run folder could not be made or listed, so leaks are unknown
  any other code is the command's own failing exit code, passed through; leftovers are still listed

Vendor-verbatim, stdlib-only, Python 3.11+. Procedure and limits: docs/ratchets/testing/temp-leak-guard.md.
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

_HERE = Path(__file__).resolve()
#: Run from the installed package the repo is the working folder (or above it), not where the package sits.
INSTALLED = "site-packages" in _HERE.parts
_SEARCH = (Path.cwd().resolve(), *Path.cwd().resolve().parents) if INSTALLED else tuple(_HERE.parents)
REPO_ROOT = next((p for p in _SEARCH if (p / ".fleet.toml").is_file()), _SEARCH[0] if INSTALLED else _HERE.parent.parent)
TABLE = "temp_leak_guard"
MODES = ("report", "enforce")
#: Singleton caches an external runtime creates once per temp root; they are bounded, not leaks.
SINGLETON_DIRS = ("pytest-of-*", "node-compile-cache", "semgrep-mcp")
TEMP_ENV_VARS = ("TEMP", "TMP", "TMPDIR")
#: Child entries shown under each leftover folder, enough to tell a git fixture from a data folder.
PEEK_ENTRIES = 3
#: Windows holds a folder for a moment after its last child exits (a venv redirector, an antivirus scan).
REMOVE_ATTEMPTS = 4
REMOVE_PAUSE_S = 0.25
EXIT_PASS, EXIT_FAIL, EXIT_CONFIG, EXIT_NOT_CONFIRMED = 0, 1, 2, 3
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class ConfigError(ValueError):
    """The `[temp_leak_guard]` table is unusable."""


@dataclass(frozen=True)
class Config:
    mode: str = "report"
    allow: tuple[str, ...] = ()


def load_config(root: Path) -> Config | None:
    """The table as a `Config`; None when it is absent or off. Raises `ConfigError`."""
    path = root / ".fleet.toml"
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    table = data.get(TABLE)
    if table is None or table.get("enabled") is not True:
        return None
    unknown = sorted(set(table) - {"enabled", "mode", "allow"})
    if unknown:
        raise ConfigError(f"[{TABLE}] has unknown key(s): {', '.join(unknown)}")
    mode = table.get("mode", "report")
    if mode not in MODES:
        raise ConfigError(f'[{TABLE}] mode must be "report" or "enforce", not {mode!r}')
    allow = table.get("allow", [])
    if not (isinstance(allow, list) and all(isinstance(p, str) and p for p in allow)):
        raise ConfigError(f"[{TABLE}] allow must be a list of folder-name patterns")
    return Config(mode=mode, allow=tuple(allow))


def leftover_dirs(run_root: Path, allow: tuple[str, ...] = ()) -> list[str]:
    """Sorted names of the child folders under `run_root` that are neither a singleton cache nor allowed.

    Raises OSError when the folder cannot be listed: an unreadable root is unknown, never clean."""
    ignored = (*SINGLETON_DIRS, *allow)
    with os.scandir(run_root) as entries:
        names = [e.name for e in entries if e.is_dir(follow_symlinks=False)]
    return sorted(n for n in names if not any(fnmatch.fnmatch(n, pattern) for pattern in ignored))


def _is_junction(path: str) -> bool:
    """A Windows junction; `os.path.isjunction` only exists from Python 3.12."""
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction and isjunction(path))


def _make_writable(path: Path) -> None:
    """Clear the read-only bit git sets on object files, which Windows refuses to delete."""
    for folder, dirs, files in os.walk(path):
        # os.walk descends a Windows junction; a venv linked into a fixture is not ours to touch.
        dirs[:] = [d for d in dirs if not _is_junction(os.path.join(folder, d))]
        for name in (*dirs, *files):
            target = os.path.join(folder, name)
            try:
                if not os.path.islink(target):
                    os.chmod(target, stat.S_IRWXU)
            except OSError:
                continue  # the removal below decides, and reports what it could not delete


def remove_tree(path: Path) -> bool:
    """Delete `path`, read-only files included, retrying briefly; True when it is gone."""
    for attempt in range(REMOVE_ATTEMPTS):
        _make_writable(path)
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return True
        time.sleep(REMOVE_PAUSE_S * (attempt + 1))
    return not path.exists()


def _spawn(command: list[str], env: dict[str, str] | None) -> int:
    """Run `command` with this process's own stdout and stderr handed to it, and return its exit code.

    A child started with CREATE_NO_WINDOW inherits no console, so on a redirected stdout its output
    would vanish; naming the handles explicitly keeps the test output flowing wherever the guard's goes."""
    out: int | None = None
    err: int | None = None
    try:
        sys.stdout.flush()
        sys.stderr.flush()
        out, err = sys.stdout.fileno(), sys.stderr.fileno()
    except (AttributeError, OSError, ValueError):
        out = err = None  # a stream with no file descriptor: the child keeps the default handles
    # subprocess-timeout-exempt: the caller's test command, whose length is the caller's to bound
    return subprocess.run(command, env=env, stdout=out, stderr=err, creationflags=_NO_WINDOW, check=False).returncode


def _peek(folder: Path) -> str:
    """The first few entry names of a leftover folder, so the report says what kind of fixture it is."""
    try:
        with os.scandir(folder) as entries:
            names = sorted(e.name for e in entries)
    except OSError:
        return "(cannot list)"
    shown = ", ".join(names[:PEEK_ENTRIES])
    return f"{shown}{', ...' if len(names) > PEEK_ENTRIES else ''}" if names else "(empty)"


def _report(run_root: Path, leftovers: list[str], cfg: Config, code: int) -> int:
    """Print the verdict and return the exit code the leftovers earn after the command's own `code`."""
    if not leftovers:
        print("temp leak guard: PASS (the command left no folder in its temp root)")
        return code
    verb = "FAIL" if cfg.mode == "enforce" else "REPORT"
    print(f"temp leak guard: {verb}: the command left {len(leftovers)} folder(s) in its temp root:")
    for name in leftovers:
        print(f"  {name}  [{_peek(run_root / name)}]")
    print("  Create test folders with `tmp_path`, `TemporaryDirectory` or a read-only-safe `atexit` removal; "
          "docs/ratchets/testing/temp-leak-guard.md")
    if cfg.mode != "enforce":
        print('  (mode = "report": listed, not failed; set mode = "enforce" once the repo is clean)')
        return code
    return code or EXIT_FAIL


def _start_failure(command: list[str], exc: OSError) -> int:
    """Say why `command` did not start: no such program is a configuration error, anything else not confirmed."""
    if isinstance(exc, FileNotFoundError):
        print(f"test command not found: {command[0]}")
        return EXIT_CONFIG
    print(f"temp leak guard: could not start {command[0]}: {exc}")
    return EXIT_NOT_CONFIRMED


def run_guarded(command: list[str], cfg: Config) -> int:
    """Run `command` in a private temp root and judge what it left; see the module docstring for the codes."""
    try:
        run_root = Path(tempfile.mkdtemp(prefix="gate-tmp-"))
    except OSError as exc:
        print(f"temp leak guard: NOT CONFIRMED: no per-run temp folder could be made: {exc}")
        print("  (the command did not run: its leaks could not have been seen)")
        return EXIT_NOT_CONFIRMED
    env = {**os.environ, **dict.fromkeys(TEMP_ENV_VARS, str(run_root))}
    try:
        try:
            code = _spawn(command, env)
        except OSError as exc:
            return _start_failure(command, exc)
        try:
            leftovers = leftover_dirs(run_root, cfg.allow)
        except OSError as exc:
            print(f"temp leak guard: NOT CONFIRMED: the per-run temp folder could not be listed: {exc}")
            return code or EXIT_NOT_CONFIRMED
        return _report(run_root, leftovers, cfg, code)
    finally:
        if not remove_tree(run_root):
            print(f"temp leak guard: the per-run temp folder {run_root} could not be removed")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repo root holding .fleet.toml (default: this repo)")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="after `--`: the command to run")
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        print("temp leak guard: CONFIG ERROR: no command given; usage: temp_leak_guard.py [--root R] -- <command...>")
        return EXIT_CONFIG
    try:
        cfg = load_config(args.root.resolve())
    except ConfigError as exc:
        print(f"temp leak guard: CONFIG ERROR: {exc}")
        return EXIT_CONFIG
    if cfg is None:
        try:
            return _spawn(command, None)
        except OSError as exc:
            return _start_failure(command, exc)
    return run_guarded(command, cfg)


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # real console streams are TextIOWrapper
    sys.exit(main())
