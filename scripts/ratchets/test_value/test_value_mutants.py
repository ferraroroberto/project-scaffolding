"""Sole-kill evidence for the test value ratchet: a capped set of mutants over the lines a diff touches.

`judge` answers one question per new unit that showed no other evidence: is there a mutant of a touched
source line that this unit, and no other unit that could notice it, fails on? A kill is positive evidence
only. A mutant nobody kills (it may be equivalent) says nothing, so it never counts against a unit.

  mutants  One operator flip each, inside a function body, on a line the diff against the merge base touches
           and a pending unit covers: a comparison, `and`/`or`, `True`/`False`, an integer plus one, a
           returned value. Module-level lines run at import, where no unit owns them, so they are left out.
  rivals   The units that must not fail on the mutant: every unit the coverage map says covers the line, the
           other pending units, and every unit the diff declares or edits (the map predates those). The
           `host_unit` is left out: it runs this ratchet, so running it here would recurse.
  control  Pending units and rivals run once on the unmutated copy first. A unit that is not green there can
           neither kill nor be ruled out as a killer, so what depends on it is unresolved.

Every run happens in a temporary copy of the tree: the checkout under test is never written. The copy is a
git repository of its own whose `origin` points nowhere, so a unit that pushes cannot reach the checkout.

`timeout_s` bounds the whole step, the copy included. Anything it cuts short is unresolved (NOT CONFIRMED),
unless the unit already has its sole kill.

Vendor-verbatim (manifest key `test_value_mutants`), stdlib-only, no import of the ratchet that loads it.
Contract: docs/ratchets/testing/test-value-ratchet.md in project-scaffolding.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

KILL, NONE, UNRESOLVED = "kill", "none", "unresolved"
PASS, FAIL, SKIP = "pass", "fail", "skip"
# A mutant can loop forever: one run gets this many times the control run, never less than the floor.
SLOW_FACTOR = 5
RUN_FLOOR_S = 10.0
GIT_TIMEOUT_S = 60.0
KILL_WAIT_S = 10.0
REMOVE_ATTEMPTS = 4  # a folder a just-exited process held is free a moment later
ONLY_ENV = "FLEET_GATE_ONLY"
UNIT_REPORT_ENV = "FLEET_GATE_UNIT_REPORT"
#: The outer run's reports: a nested run must not write into them.
OUTER_ENVS = (UNIT_REPORT_ENV, "FLEET_GATE_SPAWN_REPORT", "FLEET_GATE_UNIT", "FLEET_GATE_WTREE",
              "FLEET_GATE_COVERAGE_REPORT", "FLEET_GATE_COVERAGE_ROOT")
#: These point git at the checkout under test from anywhere, the copy included.
GIT_LOCATION_ENVS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR",
                     "GIT_PREFIX", "GIT_NAMESPACE", "GIT_ALTERNATE_OBJECT_DIRECTORIES")
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
_COMPARE: dict[type[ast.cmpop], tuple[str, str]] = {
    ast.Lt: ("<", ">="), ast.LtE: ("<=", ">"), ast.Gt: (">", "<="), ast.GtE: (">=", "<"),
    ast.Eq: ("==", "!="), ast.NotEq: ("!=", "=="), ast.Is: ("is", "is not"), ast.IsNot: ("is not", "is"),
    ast.In: ("in", "not in"), ast.NotIn: ("not in", "in")}


@dataclass(frozen=True)
class Mutant:
    """One replacement of `old` at byte `start` of the source file `rel`, on line `line`."""

    rel: str
    line: int
    start: int
    old: bytes
    new: bytes

    def apply(self, source: bytes) -> bytes:
        return source[:self.start] + self.new + source[self.start + len(self.old):]

    def __str__(self) -> str:
        return f"{self.rel}:{self.line} `{_flat(self.old)}` -> `{_flat(self.new)}`"


@dataclass(frozen=True)
class Outcome:
    state: str
    text: str


@dataclass
class Request:
    """What `judge` needs from the ratchet; `keys` is, per pending unit, `{(rel, lineno): map key}` it covers."""

    root: Path
    runner: tuple[str, ...]
    unit_roots: tuple[str, ...]
    base: str
    map_path: Path
    pending: list[str]
    keys: dict[str, dict[tuple[str, int], str]]
    host_unit: str
    cap: int
    timeout_s: float
    deadline: float = field(init=False)

    def __post_init__(self) -> None:
        self.deadline = time.monotonic() + self.timeout_s

    def left(self) -> float:
        return self.deadline - time.monotonic()

    def covers(self, unit: str, mutant: Mutant) -> bool:
        return (mutant.rel, mutant.line) in self.keys.get(unit, {})


class Unresolved(Exception):
    """A fact this step needs could not be established; the message says which."""


def _flat(text: bytes) -> str:
    shown = " ".join(text.decode("utf-8", "replace").split())
    return shown if len(shown) <= 40 else shown[:37] + "..."


def _over(req: Request) -> str:
    return f"the mutant step took over {req.timeout_s:g}s (mutant_timeout_s)"


# ---------------------------------------------------------------- the diff


def _git(req: Request, args: list[str], cwd: Path) -> str:
    left = req.left()
    if left <= 0:
        raise Unresolved(_over(req))
    env = {k: v for k, v in os.environ.items() if k not in GIT_LOCATION_ENVS}
    # A read must not leave index locks, and a path is a path, never a pattern.
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_LITERAL_PATHSPECS="1")
    try:
        # git-wrapper-exempt: a stdlib script that ports to other repos; it sets GIT_OPTIONAL_LOCKS=0 itself
        proc = subprocess.run(["git", "-c", "core.quotePath=false", "-C", str(cwd), *args], capture_output=True,
                              text=True, encoding="utf-8", errors="surrogateescape", stdin=subprocess.DEVNULL,
                              env=env, creationflags=_NO_WINDOW, timeout=min(left, GIT_TIMEOUT_S), check=False)
    except subprocess.TimeoutExpired as exc:
        raise Unresolved(f"git {args[0]} did not finish in time") from exc
    except OSError as exc:
        raise Unresolved(f"git {args[0]} could not start: {exc}") from exc
    if proc.returncode != 0:
        raise Unresolved(f"git {args[0]} failed: {proc.stderr.strip()[-200:]}")
    return proc.stdout


def touched_lines(req: Request) -> dict[str, set[int]]:
    """Per Python file, the lines the working tree adds or changes against the merge base."""
    names = _git(req, ["diff", "--name-only", "-z", "--no-ext-diff", "--diff-filter=d", req.base], req.root)
    out: dict[str, set[int]] = {}
    for rel in names.split("\0"):
        if rel.endswith(".py"):
            text = _git(req, ["diff", "-U0", "--no-ext-diff", "--no-textconv", "--no-color", req.base, "--", rel],
                        req.root)
            out[rel] = {n for m in _HUNK.finditer(text)
                        for n in range(int(m[1]), int(m[1]) + int(m[2] if m[2] is not None else 1))}
    return out


def edited_units(root: Path, touched: dict[str, set[int]], unit_roots: Iterable[str]) -> set[str]:
    """Names the diff declares or edits under the unit roots: each file's path, each top-level function."""
    prefixes = tuple(r.rstrip("/") + "/" for r in unit_roots)
    out: set[str] = set()
    for rel, lines in touched.items():
        if not rel.startswith(prefixes):
            continue
        out.add(rel)
        try:
            tree = ast.parse((root / rel).read_bytes())
        except (SyntaxError, ValueError):
            continue  # a file that does not parse declares no unit that runs
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and lines & set(
                    range(node.lineno, (node.end_lineno or node.lineno) + 1)):
                out.add(node.name)
    return out


# ---------------------------------------------------------------- generating mutants


class _Source:
    """A file's bytes with the byte offset of an `ast` position (whose columns are UTF-8 bytes)."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.starts = [0]
        for line in data.splitlines(keepends=True):
            self.starts.append(self.starts[-1] + len(line))

    def begin(self, node: ast.expr) -> int:
        return self.starts[node.lineno - 1] + node.col_offset

    def end(self, node: ast.expr) -> int:
        return self.starts[(node.end_lineno or node.lineno) - 1] + (node.end_col_offset or node.col_offset)

    def line_of(self, offset: int) -> int:
        return self.data.count(b"\n", 0, offset) + 1


Flip = tuple[int, bytes, bytes]  # byte offset, old text, new text


def _operator(src: _Source, left: ast.expr, right: ast.expr, old: str, new: str) -> list[Flip]:
    """The flip of the operator `old` between two operands; nothing when it is not there exactly once."""
    start = src.end(left)
    gap = src.data[start:src.begin(right)]
    if b"#" in gap:
        return []
    words = rb"\s+".join(re.escape(w.encode()) for w in old.split())
    found = list(re.finditer(rb"\b" + words + rb"\b" if old[0].isalpha() else words, gap))
    return [(start + found[0].start(), found[0][0], new.encode())] if len(found) == 1 else []


def _flips(src: _Source, node: ast.AST) -> list[Flip]:
    if isinstance(node, ast.Compare):
        operands = [node.left, *node.comparators]
        return [flip for i, op in enumerate(node.ops)
                for flip in _operator(src, operands[i], operands[i + 1], *_COMPARE[type(op)])]
    if isinstance(node, ast.BoolOp):
        old, new = ("and", "or") if isinstance(node.op, ast.And) else ("or", "and")
        return [flip for i in range(1, len(node.values))
                for flip in _operator(src, node.values[i - 1], node.values[i], old, new)]
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        text = src.data[src.begin(node):src.end(node)]
        after = str(not node.value) if isinstance(node.value, bool) else str(node.value + 1)
        return [(src.begin(node), text, after.encode())]
    if isinstance(node, ast.Return) and node.value is not None and not (
            isinstance(node.value, ast.Constant) and node.value.value is None):
        start = src.begin(node.value)
        pad = b" " if src.data[start - 1:start].isalpha() else b""  # `return-x`
        return [(start, src.data[start:src.end(node.value)], pad + b"None")]
    return []


def _inner(node: ast.AST) -> Iterable[ast.AST]:
    """`node` and its descendants, minus f-strings, whose inner positions are not file positions before 3.12."""
    yield node
    if not isinstance(node, ast.JoinedStr):
        for child in ast.iter_child_nodes(node):
            yield from _inner(child)


def mutants_of(rel: str, data: bytes, lines: set[int]) -> list[Mutant]:
    """Every mutant inside a function body of `data` that starts on one of `lines`, in file order."""
    try:
        data.decode("utf-8")
        tree = ast.parse(data)
    except (SyntaxError, ValueError):
        return []
    src = _Source(data)
    before = ast.dump(tree)
    seen: dict[Flip, Mutant] = {}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in (n for stmt in fn.body for n in _inner(stmt)):
            for flip in _flips(src, node):
                mutant = Mutant(rel, src.line_of(flip[0]), *flip)
                if mutant.line in lines and flip not in seen and _differs(mutant, data, before):
                    seen[flip] = mutant
    return sorted(seen.values(), key=lambda m: (m.start, m.new))


def _differs(mutant: Mutant, data: bytes, before: str) -> bool:
    try:
        return ast.dump(ast.parse(mutant.apply(data))) != before
    except (SyntaxError, ValueError):
        return False


def pick(per_unit: dict[str, list[Mutant]], cap: int) -> list[Mutant]:
    """Up to `cap` mutants, one per unit in turn, each unit's lines in turn, so neither can crowd the set."""
    queues: list[list[Mutant]] = []
    for _unit, found in sorted(per_unit.items()):
        nth: dict[tuple[str, int], int] = {}
        ranked: list[tuple[int, Mutant]] = []
        for m in found:
            nth[(m.rel, m.line)] = nth.get((m.rel, m.line), 0) + 1
            ranked.append((nth[(m.rel, m.line)], m))
        queues.append([m for _rank, m in sorted(ranked, key=lambda p: (p[0], p[1].rel, p[1].start))])
    out: list[Mutant] = []
    while len(out) < cap and any(queues):
        for queue in queues:
            while queue and queue[0] in out:
                queue.pop(0)
            if queue and len(out) < cap:
                out.append(queue.pop(0))
    return out


def covering(map_path: Path) -> dict[str, set[str]]:
    """Per covered line of the weekly map, the units that cover it."""
    try:
        data = json.loads(map_path.read_text(encoding="utf-8"))
        units = sorted(data["units"])
        return {str(key): {units[i] for i in found} for key, found in data["covering"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        raise Unresolved("the coverage map does not say which units cover each line; the weekly burst rebuilds "
                         "it with that") from exc


# ---------------------------------------------------------------- the copy and its runs


def copy_tree(req: Request, work: Path) -> Path:
    """A copy of the working tree (ignored files left out) in a repository of its own at the same HEAD."""
    copy = work / req.root.name
    head = _git(req, ["rev-parse", "HEAD"], req.root).strip()
    _git(req, ["clone", "-q", "--shared", "--no-checkout", str(req.root), str(copy)], work)
    _git(req, ["remote", "set-url", "origin", str(work / "no-remote")], copy)
    _git(req, ["update-ref", "--no-deref", "HEAD", head], copy)
    listing = _git(req, ["ls-files", "-z", "--cached", "--others", "--exclude-standard"], req.root)
    for rel in sorted(set(filter(None, listing.split("\0")))):
        if req.left() <= 0:
            raise Unresolved(_over(req))
        source, target = req.root / rel, copy / rel
        if not source.is_symlink() and not source.is_file():
            continue  # deleted in the working tree, or a submodule
        # runtime-write-exempt: the target is this step's own temporary copy, outside the code folders
        target.parent.mkdir(parents=True, exist_ok=True)
        # runtime-write-exempt: the target is this step's own temporary copy, outside the code folders
        shutil.copy2(source, target, follow_symlinks=False)
    _git(req, ["reset", "-q"], copy)
    return copy


def _env(req: Request, copy: Path, units: Iterable[str], report: Path) -> dict[str, str]:
    """This process's environment with the outer run's reports and every path into the checkout taken out."""
    env = {k: v for k, v in os.environ.items() if k not in OUTER_ENVS and k not in GIT_LOCATION_ENVS}
    if env.get("PYTHONPATH"):
        env["PYTHONPATH"] = os.pathsep.join(_moved(p, req.root, copy) for p in env["PYTHONPATH"].split(os.pathsep))
    env.update({ONLY_ENV: ",".join(sorted(units)), UNIT_REPORT_ENV: str(report)})
    return env


def _moved(entry: str, root: Path, copy: Path) -> str:
    """A `PYTHONPATH` entry inside the checkout, as the same folder of the copy."""
    if not entry or not os.path.isabs(entry):
        return entry
    try:
        return str(copy / Path(entry).resolve().relative_to(root.resolve()))
    except ValueError:
        return entry


def _stop(proc: subprocess.Popen[bytes]) -> None:
    """End the run and its children: a survivor would keep the copy's files open."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW,
                           timeout=KILL_WAIT_S, check=False)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
        proc.wait(timeout=KILL_WAIT_S)
    except (OSError, subprocess.SubprocessError):
        pass


def run_units(req: Request, copy: Path, units: Iterable[str], limit: float) -> tuple[dict[str, str], int]:
    """`({unit: status}, exit code)` of one run of `units` in the copy; a fail wins when a unit repeats."""
    if req.left() <= 0:
        raise Unresolved(_over(req))
    report = Path(tempfile.mkdtemp(prefix="run_", dir=str(copy.parent))) / "units.jsonl"
    try:
        proc = subprocess.Popen([sys.executable, *req.runner], cwd=str(copy), stdin=subprocess.DEVNULL,
                                env=_env(req, copy, units, report), stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW,
                                start_new_session=sys.platform != "win32")
    except OSError as exc:
        raise Unresolved(f"the unit runner could not start: {exc}") from exc
    try:
        code = proc.wait(timeout=max(0.0, min(limit, req.left())))
    except subprocess.TimeoutExpired as exc:
        _stop(proc)
        raise Unresolved(_over(req) if req.left() <= 0 else f"a run took over {limit:.0f}s") from exc
    except BaseException:
        _stop(proc)
        raise
    statuses: dict[str, str] = {}
    for line in report.read_text(encoding="utf-8").splitlines() if report.exists() else []:
        try:
            row: Any = json.loads(line)
        except ValueError:
            continue  # a half-written trailing line must not hide the rest
        if isinstance(row, dict) and row.get("unit") and statuses.get(str(row["unit"])) != FAIL:
            statuses[str(row["unit"])] = str(row.get("status"))
    return statuses, code


def remove_tree(work: Path) -> bool:
    """Drop a temporary copy and say whether it is gone.

    Git marks objects read-only, which Windows refuses to delete, and a process that just exited can hold a
    folder for a moment, so the read-only bits are cleared and the removal retried a few times."""
    for attempt in range(REMOVE_ATTEMPTS):
        for folder, _dirs, files in os.walk(work):
            for name in files:
                path = os.path.join(folder, name)
                try:
                    if not os.path.islink(path):
                        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    continue  # the rmtree below decides, and what it leaves is reported
        shutil.rmtree(work, ignore_errors=True)
        if not work.exists():
            return True
        time.sleep(0.25 * (attempt + 1))  # sleep-poll-exempt: the OS releases a folder on its own clock; nothing to join
    return False


# ---------------------------------------------------------------- the verdict


class _Judge:
    """One request's state: what each pending unit has shown, and what could not be established."""

    def __init__(self, req: Request, pending: list[str], rivals: dict[Mutant, set[str]]) -> None:
        self.req = req
        self.pending = pending
        self.rivals = rivals
        self.kills: dict[str, Mutant] = {}
        self.doubts: dict[str, str] = {}
        self.control: dict[str, str] = {}
        self.control_code = 0

    def doubt(self, units: Iterable[str], why: str) -> None:
        for unit in units:
            self.doubts.setdefault(unit, why)

    def run(self, copy: Path) -> None:
        everyone = set(self.pending).union(*self.rivals.values())
        started = time.monotonic()
        self.control, self.control_code = run_units(self.req, copy, everyone, self.req.left())
        limit = max(RUN_FLOOR_S, SLOW_FACTOR * (time.monotonic() - started))
        for nth, mutant in enumerate(self.rivals, start=1):
            units = [u for u in self.pending if u not in self.kills and self.req.covers(u, mutant)
                     and self._usable(u)]
            if not units or not self._rivals_settled(mutant, units):
                continue
            try:
                self._try(copy, mutant, nth, units, limit)
            except Unresolved as exc:
                self.doubt(units, f"{mutant}: {exc}")

    def _usable(self, unit: str) -> bool:
        if self.control.get(unit) == PASS:
            return True
        self.doubt([unit], f"it reports {self.control.get(unit, 'nothing')} in the unmutated copy of the tree")
        return False

    def _rivals_settled(self, mutant: Mutant, units: list[str]) -> bool:
        """Is every rival green (or absent: deleted, or not a unit) on the unmutated copy?"""
        red = sorted(r for r in self.rivals[mutant] if self.control.get(r, PASS) not in (PASS, SKIP))
        if red:
            self.doubt(units, f"{mutant}: {red[0]} is already red in the unmutated copy of the tree")
        elif self.control_code != 0 and not self.rivals[mutant] <= set(self.control):
            self.doubt(units, f"{mutant}: the unmutated run exited {self.control_code} without every unit's result")
        else:
            return True
        return False

    def _try(self, copy: Path, mutant: Mutant, nth: int, units: list[str], limit: float) -> None:
        target = copy / mutant.rel
        source, info = target.read_bytes(), target.stat()
        players = {u for u in self.rivals[mutant].union(self.pending) if u in self.control}
        target.chmod(stat.S_IWRITE | stat.S_IREAD)
        try:
            # runtime-write-exempt: the target is this step's own temporary copy, outside the code folders
            target.write_bytes(mutant.apply(source))
            # A cached .pyc is matched by whole-second mtime and size, and a flip often keeps the size.
            os.utime(target, (info.st_mtime + 2 * nth, info.st_mtime + 2 * nth))
            statuses, _code = run_units(self.req, copy, players, limit)
        finally:
            # runtime-write-exempt: the target is this step's own temporary copy, outside the code folders
            target.write_bytes(source)
            os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))
        for unit in units:
            if statuses.get(unit) == FAIL and all(statuses.get(o) in (PASS, SKIP) for o in players - {unit}):
                self.kills[unit] = mutant

    def outcome(self, unit: str) -> Outcome:
        if unit in self.kills:
            return Outcome(KILL, f"the only unit that kills the mutant {self.kills[unit]}")
        if unit in self.doubts:
            return Outcome(UNRESOLVED, self.doubts[unit])
        return Outcome(NONE, "no sole kill")


def _choose(req: Request, pending: list[str], touched: dict[str, set[int]]) -> list[Mutant]:
    prefixes = tuple(r.rstrip("/") + "/" for r in req.unit_roots)
    found = [m for rel, lines in sorted(touched.items()) if not rel.startswith(prefixes)
             for m in mutants_of(rel, (req.root / rel).read_bytes(), lines)]
    return pick({u: [m for m in found if req.covers(u, m)] for u in pending}, req.cap)


def _rivals(req: Request, pending: list[str], chosen: list[Mutant],
            touched: dict[str, set[int]]) -> dict[Mutant, set[str]]:
    by_key = covering(req.map_path)
    edited = edited_units(req.root, touched, req.unit_roots)
    out: dict[Mutant, set[str]] = {}
    for m in chosen:
        keys = {req.keys[u][(m.rel, m.line)] for u in pending if req.covers(u, m)}
        out[m] = edited.union(*(by_key.get(k, set()) for k in keys)) - {req.host_unit}
    return out


def judge(req: Request) -> dict[str, Outcome]:
    """Per pending unit: a sole kill, none, or unresolved. Writes nothing inside `req.root`."""
    pending = [u for u in req.pending if u != req.host_unit]
    judged = _Judge(req, pending, {})
    concerned = pending  # whom a step that could not be established leaves in doubt
    work: Path | None = None
    try:
        touched = touched_lines(req)
        chosen = _choose(req, pending, touched)
        concerned = [u for u in pending if any(req.covers(u, m) for m in chosen)]
        if chosen:
            judged.rivals = _rivals(req, pending, chosen, touched)
            work = Path(tempfile.mkdtemp(prefix="test_value_mutants_")).resolve()
            judged.run(copy_tree(req, work))
    except Unresolved as exc:
        judged.doubt(concerned, str(exc))
    except OSError as exc:
        judged.doubt(concerned, f"the mutant step could not run: {type(exc).__name__}: {exc}")
    finally:
        if work is not None and not remove_tree(work):
            print(f"test_value_mutants: the temporary copy {work} could not be removed")
    return {u: judged.outcome(u) for u in req.pending}
