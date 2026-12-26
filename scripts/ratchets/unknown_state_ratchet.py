"""Ratchet on failures reported as empty: a read that could not run must not look like a read that found nothing.

A scan, a listener read or a status query that fails and returns `[]`, `{}`, `""` or `0`
hands its caller a result it cannot tell apart from a real, successful empty read: "no
listeners", "no sessions", "nothing changed". The caller then acts on a fact nobody
established. The fix is a distinct unknown state: `None`, a sentinel, a raised error,
or a result object that carries a status (docs/ratchets/safety/unknown-state-ratchet.md).

The rules, all on Python source:

  * `except-empty` -- a `return` of an empty value inside an `except` handler.
  * `exit-empty` -- a `return` of an empty value in the branch taken when a
    subprocess's `returncode` is non-zero (`if proc.returncode != 0:`, `if
    proc.returncode:`, or the `else` of `if proc.returncode == 0:`).
  * `bare-exempt` -- an `except-empty-exempt` or `exit-empty-exempt` marker with
    no reason; it exempts nothing and is itself a hit.

An empty value is an empty list, dict, tuple, string or bytes literal, `0`, `0.0`,
a no-argument `list()`/`dict()`/`set()`/`tuple()`/`frozenset()`, or a tuple made only
of those. `None` and `False` are not empty values here: `None` is the unknown state
the rule asks for. An empty return anywhere else (`if not rows: return []` after a
read that worked) is the real result and never a hit.

A hit is exempt when `# <rule>-exempt: <reason>` sits on the return's lines, in the
comment block right above it, on the `except`/`if` line or in the comment block
right above that. Every exemption is printed on every run.

Opt-in, per adopter, in its own `.fleet.toml`:

    [unknown_state_ratchet]
    enabled  = true
    baseline = ".ratchets/unknown-state.json"   # default
    include  = ["**/*.py"]                     # default; globs over tracked files
    exclude  = ["tests/**"]                    # default

A vendor-verbatim copy listed in `[vendored]` is never scanned: its hits belong to
the publisher, which runs this ratchet over its own source.

Exit codes: 0 pass or not enabled; 1 a hit beyond the baseline, or the baseline is
missing / a mode was refused; 2 bad configuration, baseline or arguments; 3 NOT
CONFIRMED (git cannot list the tree, a file cannot be read or does not parse) -- the
gate fails on it. Modes: `check`, `--init`, `--update-baseline` (shrink only),
`--update-baseline --allow-additions` (shows in review).

Vendor-verbatim (manifest key `unknown_state_ratchet`), stdlib-only.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import importlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tomllib
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any


def _load_sibling(name: str) -> ModuleType:
    """A sibling module, loaded by path so `python -P` (scripts/ off `sys.path`) finds it."""
    try:
        if __package__:  # imported as a package member (the tests)
            return importlib.import_module(f"{__package__}.{name}")
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
        assert spec is not None and spec.loader is not None
        module = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except (ImportError, OSError, SyntaxError):
        print(f"unknown state ratchet: NOT CONFIRMED: {name}.py is missing beside this script -- vendor both "
              "(manifest keys unknown_state_ratchet and ratchet_baseline)")
        sys.exit(3)


_baseline = _load_sibling("ratchet_baseline")  # where the baseline lives, and its move into .ratchets/

REPO_ROOT = _baseline.repo_root(Path(__file__))

RULES: tuple[str, ...] = ("except-empty", "exit-empty", "bare-exempt")
BASELINE_VERSION = 1
DEFAULT_BASELINE = ".ratchets/unknown-state.json"
DEFAULT_INCLUDE: tuple[str, ...] = ("**/*.py",)
# Tests stub failures on purpose; the rule is about the code a caller trusts.
DEFAULT_EXCLUDE: tuple[str, ...] = ("tests/**",)
LABEL = "unknown state ratchet"
EXIT_PASS, EXIT_RISE, EXIT_CONFIG, EXIT_NOT_CONFIRMED = 0, 1, 2, 3
GIT_TIMEOUT_S = 60
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

_CONFIG_KEYS = {"enabled", "baseline", "include", "exclude", _baseline.MAY_BE_EMPTY}
_EMPTY_CALLS = frozenset({"list", "dict", "set", "tuple", "frozenset"})
_MARKER = re.compile(r"\b(except-empty|exit-empty)-exempt\b:?[ \t]*(.*)")
_COMMENT_ONLY = re.compile(r"^\s*#")


class ConfigError(RuntimeError):
    """The adopter's configuration or baseline is unusable (exit 2)."""


class NotConfirmed(RuntimeError):
    """git or a file could not be read, so the result is unknown (exit 3)."""


# ----------------------------------------------------------------- config

def _str_list(table: dict[str, Any], key: str, default: tuple[str, ...]) -> list[str]:
    value = table.get(key, list(default))
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(f"[unknown_state_ratchet] {key} must be a list of non-empty strings")
    return list(value)


def parse_config(data: dict[str, Any]) -> dict[str, Any] | None:
    """`[unknown_state_ratchet]` -> its settings, or None when the stage is not enabled."""
    table = data.get("unknown_state_ratchet")
    if table is None:
        return None
    if not isinstance(table, dict):
        raise ConfigError("[unknown_state_ratchet] must be a table")
    unknown = sorted(set(table) - _CONFIG_KEYS)
    if unknown:
        raise ConfigError(f"[unknown_state_ratchet]: unknown key(s) {', '.join(unknown)}")
    enabled = table.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("[unknown_state_ratchet] enabled must be true or false")
    if not enabled:
        return None
    baseline = _baseline.configured(table.get("baseline", DEFAULT_BASELINE), DEFAULT_BASELINE)
    if not isinstance(baseline, str) or not baseline:
        raise ConfigError("[unknown_state_ratchet] baseline must be a non-empty string")
    return {"baseline": baseline, "include": _str_list(table, "include", DEFAULT_INCLUDE),
            "exclude": _str_list(table, "exclude", DEFAULT_EXCLUDE), "vendored": vendored_dests(data)}


def vendored_dests(data: dict[str, Any]) -> list[str]:
    """The `[vendored]` copies' paths: their hits belong to the publisher, which runs this ratchet itself."""
    table = data.get("vendored")
    found = []
    for entry in (table.values() if isinstance(table, dict) else ()):
        value = entry.get("dest") if isinstance(entry, dict) else None
        if isinstance(value, str) and value.strip("/"):
            found.append(value.replace("\\", "/").strip("/"))
    return sorted(found)


def read_toml(root: Path) -> dict[str, Any]:
    path = root / ".fleet.toml"
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc


# -------------------------------------------------------------------- git

def tree_files(root: Path) -> list[str]:
    """Tracked and untracked-but-not-ignored files, POSIX-relative; NotConfirmed when git cannot list them."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")  # a read-only check must not leave index locks
    args = ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"]
    try:
        # git-wrapper-exempt: a stdlib script that ports to other repos; it sets GIT_OPTIONAL_LOCKS=0 itself
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, env=env, creationflags=_NO_WINDOW,
                              timeout=GIT_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise NotConfirmed(f"git ls-files could not run: {exc}") from exc
    if proc.returncode != 0:
        raise NotConfirmed(f"git ls-files failed: {proc.stderr.strip() or proc.returncode}")
    return sorted({line.strip() for line in proc.stdout.splitlines() if line.strip()})


def _matches(path: str, globs: list[str]) -> bool:
    # fnmatch's `*` crosses `/`, so `**/*.py` would miss a root file without the bare form.
    return any(fnmatch.fnmatchcase(path, g) or fnmatch.fnmatchcase(path, g.removeprefix("**/")) for g in globs)


def scanned_files(root: Path, cfg: dict[str, Any]) -> list[str]:
    vendored = cfg.get("vendored", [])
    files = [f for f in tree_files(root)
             if f.endswith(".py") and _matches(f, cfg["include"]) and not _matches(f, cfg["exclude"])
             and not any(f == d or f.startswith(d + "/") for d in vendored)]
    _baseline.ScanGuard(root, "unknown_state_ratchet").declared(
        "include", files, lambda path, glob: _matches(path, [glob])).check(files)
    return files


# ------------------------------------------------------------------- scan

def is_empty_value(node: ast.expr | None) -> bool:
    """An empty literal or constructor: the value a caller reads as "found nothing"."""
    if isinstance(node, ast.List):
        return not node.elts
    if isinstance(node, ast.Dict):
        return not node.keys
    if isinstance(node, ast.Tuple):
        return all(is_empty_value(e) for e in node.elts)
    if isinstance(node, ast.Constant):
        value = node.value
        return type(value) in (int, float, str, bytes) and not value
    if isinstance(node, ast.Call):
        return (isinstance(node.func, ast.Name) and node.func.id in _EMPTY_CALLS
                and not node.args and not node.keywords)
    return False


def _is_returncode(node: ast.expr) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "returncode"


def _is_zero(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) is int and node.value == 0


def failure_branch(test: ast.expr) -> str | None:
    """Which branch of `if <test>` runs on a non-zero exit: "body", "orelse", or None when the test is not one."""
    if _is_returncode(test):
        return "body"
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        return "body" if any(failure_branch(v) == "body" for v in test.values) else None
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        left, op, right = test.left, test.ops[0], test.comparators[0]
        if _is_returncode(right) and _is_zero(left):
            left, right = right, left
        if _is_returncode(left) and _is_zero(right):
            if isinstance(op, (ast.NotEq, ast.Gt, ast.IsNot)):
                return "body"
            if isinstance(op, (ast.Eq, ast.Is)):
                return "orelse"
    return None


_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _returns(stmts: list[ast.stmt]) -> Iterator[ast.Return]:
    """Every return in these statements, not descending into a nested function or class."""
    stack: list[ast.AST] = list(reversed(stmts))
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Return):
            yield node
        for child in reversed(list(ast.iter_child_nodes(node))):
            if not isinstance(child, _SCOPES):
                stack.append(child)


def _functions(tree: ast.Module) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    """(dotted qualified name, node) for every function, nested ones included."""
    stack: list[tuple[str, ast.AST]] = [("", tree)]
    while stack:
        prefix, node = stack.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}{child.name}"
                if not isinstance(child, ast.ClassDef):
                    yield name, child
                stack.append((f"{name}.", child))
            elif not isinstance(child, ast.Lambda):
                stack.append((prefix, child))


def _own_nodes(func: ast.AST) -> Iterator[ast.AST]:
    """The function's nodes, not those of a function or class nested in it."""
    stack = [c for c in ast.iter_child_nodes(func) if not isinstance(c, _SCOPES)]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(c for c in ast.iter_child_nodes(node) if not isinstance(c, _SCOPES))


def _comment_block_above(lines: list[str], lineno: int) -> list[str]:
    """The contiguous comment-only lines right above 1-based `lineno`."""
    block: list[str] = []
    i = lineno - 2
    while i >= 0 and _COMMENT_ONLY.match(lines[i]):
        block.append(lines[i])
        i -= 1
    return block


def _window(lines: list[str], ret: ast.Return, guard: ast.AST) -> list[str]:
    """The lines a marker for this return may sit on."""
    end = ret.end_lineno or ret.lineno
    guard_line = getattr(guard, "lineno", ret.lineno)
    return [*lines[ret.lineno - 1:end], *_comment_block_above(lines, ret.lineno),
            lines[guard_line - 1], *_comment_block_above(lines, guard_line)]


def _exemption(rule: str, window: list[str]) -> str | None:
    """The reason of a `<rule>-exempt` marker in the window, else None."""
    for line in window:
        m = _MARKER.search(line)
        if m and m.group(1) == rule and m.group(2).strip():
            return m.group(2).strip()
    return None


def scan_source(path: str, text: str) -> tuple[list[tuple[str, int, str]], list[str]]:
    """([(hit key, line, source line)], exemption notes) for one module; SyntaxError propagates."""
    tree = ast.parse(text, filename=path)
    lines = text.splitlines()
    hits: list[tuple[str, int, str]] = []
    notes: list[str] = []
    seen: set[int] = set()

    def judge(rule: str, qualname: str, ret: ast.Return, guard: ast.AST) -> None:
        if id(ret) in seen or not is_empty_value(ret.value):
            return
        seen.add(id(ret))
        reason = _exemption(rule, _window(lines, ret, guard))
        if reason:
            notes.append(f"{path}:{ret.lineno} {qualname}: {rule} exempt: {reason}")
        else:
            hits.append((f"{rule}: {path}::{qualname}", ret.lineno, lines[ret.lineno - 1].strip()))

    for qualname, func in _functions(tree):
        for node in _own_nodes(func):
            if isinstance(node, ast.ExceptHandler):
                for ret in _returns(node.body):
                    judge("except-empty", qualname, ret, node)
            elif isinstance(node, ast.If):
                branch = failure_branch(node.test)
                if branch:
                    for ret in _returns(node.body if branch == "body" else node.orelse):
                        judge("exit-empty", qualname, ret, node)
    for i, line in enumerate(lines, 1):
        m = _MARKER.search(line)
        if m and not m.group(2).strip():
            hits.append((f"bare-exempt: {path}", i, line.strip()))
    return sorted(hits, key=lambda h: h[1]), notes


def scan(root: Path, cfg: dict[str, Any]) -> tuple[list[tuple[str, int, str]], list[str]]:
    """Every hit and exemption note across the scanned files; NotConfirmed when one cannot be read or parsed."""
    hits: list[tuple[str, int, str]] = []
    notes: list[str] = []
    for rel in scanned_files(root, cfg):
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise NotConfirmed(f"cannot read {rel}: {exc}") from exc
        try:
            file_hits, file_notes = scan_source(rel, text)
        except SyntaxError as exc:
            raise NotConfirmed(f"{rel} does not parse: {exc.msg} (line {exc.lineno})") from exc
        hits.extend(file_hits)
        notes.extend(file_notes)
    return hits, notes


# ---------------------------------------------------------------- baseline

def read_baseline(path: Path) -> Counter[str]:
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
    counts: Counter[str] = Counter()
    for item in entries:
        if (not isinstance(item, dict) or not isinstance(item.get("key"), str) or not item["key"]
                or type(item.get("count")) is not int or item["count"] < 1):
            raise ConfigError(f"baseline {path}: each entry needs a non-empty `key` and a positive `count`")
        counts[item["key"]] = item["count"]
    return counts


def render_baseline(counts: Counter[str]) -> str:
    """Sorted, one entry per line and no line numbers, so an edit above a hit never churns it."""
    lines = ",\n".join(f'    {{"key": {json.dumps(k, ensure_ascii=False)}, "count": {counts[k]}}}'
                       for k in sorted(counts))
    body = "[\n" + lines + "\n  ]" if lines else "[]"
    return f'{{\n  "version": {BASELINE_VERSION},\n  "entries": {body}\n}}\n'


# -------------------------------------------------------------------- CLI

def _rose(counts: Counter[str], baseline: Counter[str]) -> list[str]:
    return sorted(k for k in counts if counts[k] > baseline.get(k, 0))


def _report(rose: list[str], counts: Counter[str], baseline: Counter[str],
            hits: list[tuple[str, int, str]]) -> None:
    print(f"{LABEL}: {len(rose)} entr(ies) with MORE hits than the baseline:")
    for key in rose:
        print(f"  {key}: {counts[key]} (baseline {baseline.get(key, 0) or 'none -- not baselined'})")
        for hit_key, line, source in hits:
            if hit_key == key:
                print(f"      line {line}: {source}")


def _load_baseline(path: Path, name: str, init: bool) -> Counter[str] | int:
    if init:
        if path.exists():
            print(f"{LABEL}: {name} already exists; --init never overwrites it")
            return EXIT_CONFIG
        return Counter()
    if not path.is_file():
        print(f"{LABEL}: FAIL: baseline {name} is missing -- run `python scripts/unknown_state_ratchet.py --init`")
        return EXIT_RISE
    try:
        return read_baseline(path)
    except ConfigError as exc:
        print(f"{LABEL}: BASELINE ERROR: {exc}")
        return EXIT_CONFIG


def _write(path: Path, counts: Counter[str]) -> None:
    # runtime-write-exempt: the repo's own baseline file, named by the config, never a code folder
    path.write_text(render_baseline(counts), encoding="utf-8", newline="\n")


def run(root: Path, *, init: bool, update: bool, allow_additions: bool) -> int:
    try:
        cfg = parse_config(read_toml(root))
    except ConfigError as exc:
        print(f"{LABEL}: CONFIG ERROR: {exc}")
        return EXIT_CONFIG
    if cfg is None:
        if init or update:
            print(f"{LABEL}: not enabled -- set [unknown_state_ratchet] enabled = true in .fleet.toml first")
            return EXIT_CONFIG
        print(f"{LABEL}: not enabled (no [unknown_state_ratchet] enabled = true in .fleet.toml)")
        return EXIT_PASS
    baseline_path = _baseline.resolve(root, cfg["baseline"], DEFAULT_BASELINE, LABEL)
    if baseline_path is None:
        return EXIT_CONFIG
    baseline = _load_baseline(baseline_path, cfg["baseline"], init)
    if isinstance(baseline, int):
        return baseline
    try:
        hits, notes = scan(root, cfg)
    except NotConfirmed as exc:
        print(f"{LABEL}: NOT CONFIRMED: {exc}")
        print("  (the tree could not be read, so this is neither a pass nor a hit)")
        return EXIT_NOT_CONFIRMED
    for note in notes:
        print(f"  exempt: {note}")
    counts: Counter[str] = Counter(key for key, _, _ in hits)
    total = sum(counts.values())

    if init:
        _write(baseline_path, counts)
        print(f"{LABEL}: wrote {cfg['baseline']} with {len(counts)} entr(ies), {total} hit(s)")
        return EXIT_PASS
    rose = _rose(counts, baseline)
    if update:
        if rose and not allow_additions:
            _report(rose, counts, baseline, hits)
            print(f"{LABEL}: nothing written -- return an unknown state, or raise the baseline with "
                  "--allow-additions")
            return EXIT_RISE
        _write(baseline_path, counts)
        lowered = sum(1 for k in baseline if counts.get(k, 0) < baseline[k])
        print(f"{LABEL}: {cfg['baseline']} now has {len(counts)} entr(ies), {total} hit(s) "
              f"({lowered} lowered or dropped, {len(rose)} raised or added)")
        return EXIT_PASS
    if rose:
        _report(rose, counts, baseline, hits)
        print("  A read that failed returns an unknown state (None, a sentinel, a raised error or a result "
              "with a status), never the empty value a real read returns (docs/ratchets/safety/unknown-state-ratchet.md). "
              "A real exception carries `# <rule>-exempt: <reason>`; or (reviewed) raise the baseline with "
              "`--update-baseline --allow-additions`.")
        return EXIT_RISE
    print(f"{LABEL}: PASS ({total} baselined hit(s), none new)")
    if any(counts.get(k, 0) < baseline[k] for k in baseline):
        print("  some baselined hits are fixed -- run "
              "`python scripts/unknown_state_ratchet.py --update-baseline` to lower it")
    return EXIT_PASS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repo root (default: this repo)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true", help="write the first baseline; never overwrites")
    mode.add_argument("--update-baseline", action="store_true", help="drop fixed hits (shrink only)")
    parser.add_argument("--allow-additions", action="store_true",
                        help="with --update-baseline: also add hits (shows in review)")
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
