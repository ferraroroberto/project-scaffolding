"""Gate on the UX surface map: every surface carries a `data-surface` id with a map entry, and back.

A web app's `docs/ux-surfaces.yaml` lists every surface a person can reach,
one entry per stable id; the code marks each surface root with the same id as
`data-surface="<id>"`. This stage reads the app's HTML and JS, the names its e2e
tests give the surfaces they open, and the map. A surface with no id, an id or
a name with no entry and an entry that does not say how a walk opens it fail
outright; the other rules' hits are counted per file against a committed
baseline and fail only when a count rises. It also renders the map on every run, so a map the page cannot be generated from
fails; the page itself is a build output that is never committed.

The rules (docs/ratchets/web/ux-surface-ratchet.md quotes the convention each one holds):

  * `unmarked-surface` -- an element that is a surface by its markup (a
    `<dialog>`, a `role` of dialog/alertdialog/menu/tabpanel, a `popover`
    attribute; in HTML, in a JS string or template, or from `createElement`
    with that role or `popover` set in the same block) with no `data-surface`,
    or a `data-surface` in markup on an element that is `aria-hidden="true"`,
    where no walk sees it;
  * `invalid-surface-id` -- a `data-surface` value, a `dataset.surface =` or
    `setAttribute('data-surface', ...)` value that is not a string literal
    matching the id pattern (or a module-level `const` bound to one), or a map
    entry whose id does not match it;
  * `unmapped-surface` -- an id the code declares, or a name an e2e test gives
    `surface(page, "<name>")`, that no map entry lists;
  * `undeclared-walk` -- a map entry that does not say how a walk opens it: a
    `walk:` with a `trigger` or a `state`, or `none: <reason>`;
  * `stale-entry` -- a map entry no code declares, unless its `root:` is
    `none: <reason>`;
  * `duplicate-surface` -- an id declared on more than one element in the
    code, or listed by more than one map entry (every site is a hit);
  * `dangling-link` -- a map entry's `links` `to:` id that no entry lists;
  * `committed-page` -- git tracks the generated page, or would add it (it is
    not ignored). Never baselined: it fails when the change adds or edits the
    page (diffed from the merge base with `origin/main`), and is listed without
    failing while the change leaves it alone.

`unmarked-surface`, `invalid-surface-id`, `unmapped-surface` and
`undeclared-walk` are never baselined either: any hit fails, and no mode
records one.

A single hit keeps its exception with a `<rule>-exempt: <reason>` comment (`//`
in JS, `<!-- -->` in HTML, `#` in the map or a test) on its own line or in the comment
block right above it; a marker with no reason exempts nothing.

Opt-in, per adopter, in its own `.fleet.toml`:

    [ux_surface_ratchet]
    enabled  = true
    baseline = ".ratchets/ux-surface.json"            # default
    map      = "docs/ux-surfaces.yaml"                         # default: the source
    page     = "docs/ux-surface-map.md"                        # default: the build output, git-ignored
    rules    = ["unmarked-surface", "invalid-surface-id", "unmapped-surface", "undeclared-walk", "stale-entry",
                "duplicate-surface", "dangling-link", "committed-page"]  # default: all
    paths    = ["app/webapp/static/**", "app/webapp/templates/**"]  # default
    captures = ["tests/e2e/**"]                                # default: the Python tests that call `surface()`
    exclude  = ["app/webapp/static/vendor/**"]                 # globs; never scanned

Exit codes: 0 pass or not enabled; 1 a hit no baseline takes, a count rose, the map or the baseline is
missing or invalid, or a mode was refused; 2 bad configuration, baseline or arguments; 3
NOT CONFIRMED (`git` unusable, a file that cannot be read or decoded, a JS file
whose strings, comments or braces do not close, a test that does not parse, a committed page with no merge
base to tell whether the change touches it) -- the gate fails on it. Modes:
`check`, `--init`, `--update-baseline` (shrink only),
`--update-baseline --allow-additions` (shows in review).

Vendor-verbatim (manifest key `ux_surface_ratchet`), stdlib-only; it reads JS
through the usage track ratchet's tokenizer, `usage_track_scan.py` (manifest key
`usage_track_scan`), the map through `ux_surface_map.py` (manifest key
`ux_surface_map`) and the rest through the modules in `ux_surface/`. Procedure and limits: docs/ratchets/web/ux-surface-ratchet.md.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import re
import sys
import tomllib
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any


def _load_sibling(name: str) -> ModuleType:
    """A sibling module (`x` or `folder/x`), loaded by path so `python -P` (scripts/ off `sys.path`) finds it."""
    try:
        if __package__:  # imported as a package member (the tests)
            return importlib.import_module(f"{__package__}.{name.replace('/', '.')}")
        spec = importlib.util.spec_from_file_location(name.rpartition("/")[2], Path(__file__).parent / f"{name}.py")
        assert spec is not None and spec.loader is not None
        module = sys.modules[spec.name] = importlib.util.module_from_spec(spec)  # a dataclass resolves its module by name
        spec.loader.exec_module(module)
        return module
    except (ImportError, OSError, SyntaxError):
        print(f"ux surface ratchet: NOT CONFIRMED: {name}.py is missing beside this script -- vendor it with its "
              "siblings (usage_track_scan, ux_surface_map, the ux_surface/ folder, ratchet_baseline)")
        sys.exit(3)


scan = _load_sibling("usage_track_scan")
smap = _load_sibling("ux_surface_map")
_code = _load_sibling("ux_surface/ux_surface_code")  # the ids and unmarked roots of one HTML or JS file
_git = _load_sibling("ux_surface/ux_surface_git")
_captures = _load_sibling("ux_surface/ux_surface_captures")  # the names the e2e tests give what they open
_baseline = _load_sibling("ratchet_baseline")  # where the baseline lives, and its move into .ratchets/
NotConfirmed: type[RuntimeError] = scan.NotConfirmed

REPO_ROOT = _baseline.repo_root(Path(__file__))

BASELINE_VERSION = 1
DEFAULT_BASELINE = ".ratchets/ux-surface.json"
DEFAULT_MAP: str = smap.DEFAULT_MAP
DEFAULT_PAGE: str = smap.DEFAULT_PAGE
DEFAULT_PATHS = ("app/webapp/static/**", "app/webapp/templates/**")
DEFAULT_CAPTURES = ("tests/e2e/**",)
#: Always excluded, whatever the adopter's own `exclude` adds; a minified file is third-party output.
BUILTIN_EXCLUDES = ("**/node_modules/**", "**/.venv/**", "**/venv/**", "**/*.min.js")

RULES = ("unmarked-surface", "invalid-surface-id", "unmapped-surface", "undeclared-walk", "stale-entry",
         "duplicate-surface", "dangling-link", "committed-page")
#: Every hit fails, whatever the baseline holds: a missing id or walk is never debt to carry.
#: (`committed-page` is judged on its own, by `_report_page`, and never counted.)
NEVER_BASELINED = frozenset({"unmarked-surface", "invalid-surface-id", "unmapped-surface", "undeclared-walk"})
ATTR: str = _code.ATTR
#: The e2e capture hook's name form (tests/e2e/_surface.py), so one id names a surface in the map, the
#: markup and the `surface(page, ...)` capture.
SURFACE_ID: re.Pattern[str] = smap.SURFACE_ID
HTML_SUFFIXES: tuple[str, ...] = scan.HTML_SUFFIXES
JS_SUFFIXES: tuple[str, ...] = scan.JS_SUFFIXES

EXIT_PASS, EXIT_RISE, EXIT_CONFIG, EXIT_NOT_CONFIRMED = 0, 1, 2, 3

_CONFIG_KEYS = {"enabled", "baseline", "map", "page", "rules", "paths", "captures", "exclude", _baseline.MAY_BE_EMPTY}


class ConfigError(RuntimeError):
    """The `[ux_surface_ratchet]` table or the baseline file is unusable."""


@dataclass(frozen=True)
class Config:
    baseline: str = DEFAULT_BASELINE
    rules: tuple[str, ...] = RULES
    map: str = DEFAULT_MAP
    paths: tuple[str, ...] = DEFAULT_PATHS
    exclude: tuple[str, ...] = ()
    page: str = DEFAULT_PAGE
    captures: tuple[str, ...] = DEFAULT_CAPTURES


@dataclass(frozen=True)
class Hit:
    path: str
    line: int
    rule: str
    message: str


@dataclass(frozen=True)
class Site:
    """One place an id is declared: a `data-surface` in the code, or an entry in the map."""

    id: str
    path: str
    line: int
    rootless: bool = False  # a map entry whose `root` is `none: <reason>`


# ----------------------------------------------------------------- config

def _str_list(table: dict[str, object], name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    if name not in table:
        return default
    value = table[name]
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(f"[ux_surface_ratchet] {name} must be a list of non-empty strings")
    return tuple(v.replace("\\", "/") for v in value)


def _str(table: dict[str, object], name: str, default: str) -> str:
    value = table.get(name, default)
    if not isinstance(value, str) or not value:
        raise ConfigError(f"[ux_surface_ratchet] {name} must be a non-empty string")
    return value.replace("\\", "/")


def parse_config(toml_text: str) -> Config | None:
    """`[ux_surface_ratchet]` -> `Config`, or None when the stage is not enabled.

    An absent table, or `enabled = false`, is the one correct skip: the adopter
    declared it. Anything malformed raises `ConfigError` -- a typo'd key or rule
    must not quietly run with less than the adopter asked for.
    """
    table = tomllib.loads(toml_text).get("ux_surface_ratchet")
    if table is None:
        return None
    if not isinstance(table, dict):
        raise ConfigError("[ux_surface_ratchet] must be a table")
    unknown = sorted(set(table) - _CONFIG_KEYS)
    if unknown:
        raise ConfigError(f"[ux_surface_ratchet]: unknown key(s) {', '.join(unknown)}")
    enabled = table.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("[ux_surface_ratchet] enabled must be true or false")
    if not enabled:
        return None
    rules = _str_list(table, "rules", RULES)
    bad = sorted(set(rules) - set(RULES))
    if not rules or bad:
        raise ConfigError(f"[ux_surface_ratchet] rules must name some of: {', '.join(RULES)}"
                          + (f" (unknown: {', '.join(bad)})" if bad else ""))
    paths = _str_list(table, "paths", DEFAULT_PATHS)
    if not paths:
        raise ConfigError("[ux_surface_ratchet] paths must name at least one glob")
    source, page = _str(table, "map", DEFAULT_MAP).strip("/"), _str(table, "page", DEFAULT_PAGE).strip("/")
    if source.lower().endswith(".md"):
        raise ConfigError(f"[ux_surface_ratchet] map = {source!r}: the map is YAML now; move its entries into "
                          f"{DEFAULT_MAP} (docs/ux-surface-map.md, \"Moving a Markdown map\") and drop `map`")
    if source == page:
        raise ConfigError("[ux_surface_ratchet] map and page must be different files")
    return Config(_baseline.configured(_str(table, "baseline", DEFAULT_BASELINE), DEFAULT_BASELINE), tuple(r for r in RULES if r in rules),
                  source, paths, _str_list(table, "exclude", ()), page,
                  _str_list(table, "captures", DEFAULT_CAPTURES))


def vendored_dests(toml_text: str) -> tuple[str, ...]:
    table = tomllib.loads(toml_text).get("vendored")
    found = []
    for entry in (table.values() if isinstance(table, dict) else ()):
        value = entry.get("dest") if isinstance(entry, dict) else None
        if isinstance(value, str) and value.strip("/"):
            found.append(value.replace("\\", "/").strip("/"))
    return tuple(sorted(found))


def load_config(root: Path) -> tuple[Config | None, tuple[str, ...]]:
    """(config or None when not enabled, `[vendored]` dests)."""
    path = root / ".fleet.toml"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    try:
        return parse_config(text), vendored_dests(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc


# ------------------------------------------------------------------- globs

def _glob_regex(glob: str) -> re.Pattern[str]:
    """Repo-root-anchored glob -> regex; `**/` is zero or more directories."""
    out: list[str] = []
    i = 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] in "*?":
            out.append("[^/]*" if glob[i] == "*" else "[^/]")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def matches_any(text: str, globs: tuple[str, ...]) -> bool:
    return any(_glob_regex(g).match(text) for g in globs)


def _in_glob(path: str, glob: str) -> bool:
    return matches_any(path, (glob,))


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def _is_source(path: str) -> bool:
    """An HTML or JS file outside the test folders."""
    return (path.lower().endswith(HTML_SUFFIXES + JS_SUFFIXES)
            and not any(p in ("tests", "test") for p in PurePosixPath(path).parts[:-1]))


def in_scope(path: str, cfg: Config, vendored: tuple[str, ...]) -> bool:
    """Is `path` an HTML or JS file this stage holds to its rules? A vendored copy's surfaces are stamped by its callers."""
    if not _is_source(path):
        return False
    if any(_under(path, d) for d in vendored) or not matches_any(path, cfg.paths):
        return False
    return not matches_any(path, BUILTIN_EXCLUDES + cfg.exclude)


def in_vendored_scope(path: str, vendored: tuple[str, ...]) -> bool:
    """Is `path` a vendored HTML or JS file, read only for the surface ids it stamps itself?"""
    return (_is_source(path) and any(_under(path, d) for d in vendored)
            and not matches_any(path, BUILTIN_EXCLUDES))


# ------------------------------------------------------------- code reader

def is_surface_id(value: str) -> bool:
    return SURFACE_ID.match(value) is not None


def scan_code(text: str, path: str, rules: tuple[str, ...]) -> tuple[list[Hit], list[Site]]:
    """(hits of the per-site code rules, not exempted; the ids the file declares) for one HTML or JS file.

    Raises `NotConfirmed` when a JS source (a file, or an inline script) does not tokenize.
    """
    found = _code.Found(scan.tokenize_js, is_surface_id)
    if path.lower().endswith(JS_SUFFIXES):
        _code.scan_js(text, path, 1, found)
    else:
        _code.scan_markup(text, found, 0, path)
    lines = text.splitlines()
    hits = [Hit(path, line, rule, message) for line, end, rule, message in found.hits
            if rule in rules and not scan.is_exempt(rule, lines, line, end)]
    sites = [Site(value, path, line) for value, line, _ in found.sites]
    return sorted(hits, key=lambda h: (h.line, h.rule)), sites


# -------------------------------------------------------------- map reader

def read_map(smap_obj: Any, path: str) -> tuple[list[Site], list[Hit]]:
    """(the map's entries, as sites; its `invalid-surface-id`, `dangling-link` and `undeclared-walk` hits) from a loaded map."""
    sites = [Site(s.id, path, s.line, s.rootless) for s in smap_obj.surfaces]
    by_id = {s.id: s for s in smap_obj.surfaces}
    hits = [Hit(path, s.line, "invalid-surface-id", f"map entry id {s.id!r} is not a valid surface id")
            for s in smap_obj.surfaces if not is_surface_id(s.id)]
    hits += [Hit(path, link.line, "dangling-link", f"`{s.id}` links to `{link.to}`, which no entry lists")
             for s in smap_obj.surfaces for link in s.links if link.to not in by_id]
    hits += [Hit(path, s.line, "undeclared-walk", f"`{s.id}` {fault}")
             for s in smap_obj.surfaces if (fault := walk_fault(s, by_id))]
    return sites, hits


def walk_fault(surface: Any, by_id: dict[str, Any]) -> str | None:
    """Why a map entry does not say how a walk opens it, or None when it does."""
    walk = surface.walk
    if walk is None:
        return "does not say how a walk opens it (`walk:` with a `trigger` or a `state`, or `none: <reason>`)"
    if walk.none is not None:
        return None if walk.none else "has a `walk` of `none` with no reason"
    if not (walk.trigger or walk.state):
        return "has a `walk` with neither a `trigger` nor a `state`"
    seen = {surface.id}
    while walk is not None and walk.parent:
        parent = walk.parent
        if parent not in by_id:
            return f"is walked from `{parent}`, which no entry lists"
        if parent in seen:
            return f"is walked from `{parent}`, which closes a circle"
        seen.add(parent)
        walk = by_id[parent].walk
        if walk is not None and walk.none is not None:
            return f"is walked from `{parent}`, whose own `walk` is `none`"
    return None


# ---------------------------------------------------------- capture reader

def is_capture_file(path: str, cfg: Config) -> bool:
    """A Python test that may call the capture hook; the hook's own module only defines it."""
    return (path.endswith(".py") and matches_any(path, cfg.captures) and not matches_any(path, BUILTIN_EXCLUDES)
            and PurePosixPath(path).name != f"{_captures.HOOK_MODULE}.py")


def _fits(name: str, ids: set[str]) -> bool:
    """Is `name` a map id or, with parts only known at run time, could it be one?"""
    if _captures.HOLE not in name:
        return name in ids
    pattern = re.compile(".+".join(re.escape(part) for part in name.split(_captures.HOLE)))
    return any(pattern.fullmatch(i) for i in ids)


def scan_captures(text: str, path: str, ids: set[str]) -> tuple[list[Hit], int]:
    """(hits of the names one test file gives the surfaces it opens, not exempted; how many names are computed)."""
    try:
        found, computed = _captures.read_captures(text)
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise NotConfirmed(f"{path}: cannot be parsed as Python: {exc}") from exc
    hits: list[Hit] = []
    lines = text.splitlines()
    for capture in found:
        for name in capture.names:
            if _fits(name, ids):
                continue
            if _captures.HOLE in name or is_surface_id(name):
                shown = name.replace(_captures.HOLE, "{...}")
                rule, message = "unmapped-surface", f"a test opens `{shown}`, which no entry in the surface map lists"
            else:
                rule, message = "invalid-surface-id", f"`surface(page, {name!r})` does not name a valid surface id"
            if not any(smap.is_exempt(rule, lines, line) for line in range(capture.line, capture.end + 1)):
                hits.append(Hit(path, capture.line, rule, message))
    return hits, computed


# ----------------------------------------------------------------- matching

def cross_check(code: list[Site], entries: list[Site], rules: tuple[str, ...],
                vendored: tuple[Site, ...] = ()) -> list[Hit]:
    """The rules that compare the code's ids with the map's: unmapped, stale, duplicate.

    `vendored` are the ids a vendored component stamps itself. They keep a map
    entry from being stale; they are not held to the other rules, since the
    adopting app cannot edit a vendored copy to fix or except a hit there.
    """
    hits: list[Hit] = []
    mapped = {s.id for s in entries}
    declared = {s.id for s in code} | {s.id for s in vendored}
    if "unmapped-surface" in rules:
        hits += [Hit(s.path, s.line, "unmapped-surface", f"`{s.id}` has no entry in the surface map")
                 for s in code if s.id not in mapped]
    if "stale-entry" in rules:
        hits += [Hit(s.path, s.line, "stale-entry",
                     f"`{s.id}` is in the map but no element carries {ATTR}=\"{s.id}\" "
                     "(a surface with no element of its own sets `root:` to `none: <reason>`, nested under it)")
                 for s in entries if s.id not in declared and not s.rootless]
    if "duplicate-surface" in rules:
        for sites, where in ((code, "declared on"), (entries, "listed by")):
            count = Counter(s.id for s in sites)
            hits += [Hit(s.path, s.line, "duplicate-surface", f"`{s.id}` is {where} {count[s.id]} sites")
                     for s in sites if count[s.id] > 1]
    return hits


# ------------------------------------------------------------- whole tree

def committed_page(root: Path, cfg: Config) -> tuple[bool, bool | None]:
    """(git tracks the page or would add it; does the change touch it, None when unknown)."""
    if "committed-page" not in cfg.rules or cfg.page not in _git.tracked_files(root) or not (root / cfg.page).is_file():
        return False, False
    return True, _git.page_touched(root, cfg.page)


def _read_text(root: Path, path: str) -> str | None:
    """A file's text, None when it is tracked but deleted in the working tree."""
    try:
        return (root / path).read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise NotConfirmed(f"{path}: cannot be read: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise NotConfirmed(f"{path}: is not UTF-8 (byte {exc.start})") from exc


def scan_tree(root: Path, cfg: Config, vendored: tuple[str, ...], map_text: str) -> tuple[dict[str, list[Hit]], int]:
    """(every counted rule's hits, exempt markers applied, by file; how many surface names could not be read).

    The files are the in-scope HTML and JS, the e2e tests and the map. A name a test builds at run time is
    counted, so an unchecked one is never reported as a match.

    Raises `smap.MapError` when the map is outside the YAML subset or the schema.
    """
    hits: list[Hit] = []
    code: list[Site] = []
    from_vendored: list[Site] = []
    tests: dict[str, str] = {}
    paths = _git.tracked_files(root)
    files = [path for path in paths if in_scope(path, cfg, vendored)]
    _baseline.ScanGuard(root, "ux_surface_ratchet").declared("paths", files, _in_glob).declared(
        "captures", [path for path in paths if is_capture_file(path, cfg)], _in_glob).check(files)
    for path in paths:
        if is_capture_file(path, cfg):
            tests[path] = _read_text(root, path) or ""
        elif in_scope(path, cfg, vendored):
            text = _read_text(root, path)
            if text is not None:
                file_hits, sites = scan_code(text, path, cfg.rules)
                hits += file_hits
                code += sites
        elif in_vendored_scope(path, vendored):
            text = _read_text(root, path)
            if text is not None:
                from_vendored += scan_code(text, path, ())[1]  # ids only: no rule applies to a vendored copy
    for path, file in _baseline.packaged_components(root, files).items():
        if _is_source(path):
            from_vendored += scan_code(file.read_text(encoding="utf-8"), path, ())[1]
    loaded = smap.load(map_text, cfg.map)
    smap.render(loaded, cfg.map)  # output discarded: no page is committed, so this is the proof one can be built
    entries, map_hits = read_map(loaded, cfg.map)
    ids, computed = {s.id for s in entries}, 0
    for path, text in tests.items():
        capture_hits, unread = scan_captures(text, path, ids)
        hits += [h for h in capture_hits if h.rule in cfg.rules]
        computed += unread
    map_lines = map_text.splitlines()
    texts: dict[str, list[str]] = {}
    for h in [*map_hits, *cross_check(code, entries, cfg.rules, tuple(from_vendored))]:
        if h.rule not in cfg.rules:
            continue
        if h.path == cfg.map:
            exempt = smap.is_exempt(h.rule, map_lines, h.line)
        else:
            lines = texts.setdefault(h.path, (_read_text(root, h.path) or "").splitlines())
            exempt = scan.is_exempt(h.rule, lines, h.line, h.line)
        if not exempt:
            hits.append(h)
    found: dict[str, list[Hit]] = defaultdict(list)
    for h in sorted(hits, key=lambda h: (h.path, h.line, h.rule)):
        found[h.path].append(h)
    return dict(found), computed


# ---------------------------------------------------------------- baseline

Counts = dict[str, Counter[str]]  # path -> Counter(rule)


def current_counts(found: dict[str, list[Hit]]) -> Counts:
    return {path: Counter(h.rule for h in hits) for path, hits in found.items()}


def read_baseline(path: Path) -> Counts:
    """Baseline file -> ``{path: Counter(rule)}``. Raises `ConfigError` on anything off."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"cannot read baseline {path}: {exc}") from exc
    except ValueError as exc:
        raise ConfigError(f"baseline {path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != BASELINE_VERSION:
        raise ConfigError(f"baseline {path}: expected an object with version {BASELINE_VERSION}")
    raw_entries = data.get("entries")
    if not isinstance(raw_entries, list):
        raise ConfigError(f"baseline {path}: `entries` must be a list")
    out: Counts = {}
    for item in raw_entries:
        if not isinstance(item, dict) or not isinstance(item.get("key"), str):
            raise ConfigError(f"baseline {path}: malformed entry {item!r}")
        counts = item.get("counts")
        if (not isinstance(counts, dict) or not counts
                or not all(r in RULES and isinstance(n, int) and not isinstance(n, bool) and n > 0
                           for r, n in counts.items())):
            raise ConfigError(f"baseline {path}: entry {item!r} needs `counts` of rules to positive integers")
        out[item["key"]] = Counter(counts)
    return out


def render_baseline(counts: Counts) -> str:
    """Sorted, one file per line, no line numbers, so a baseline diff reviews cleanly."""
    lines = []
    for key in sorted(counts):
        record = {"key": key, "counts": {r: counts[key][r] for r in RULES if counts[key][r]}}
        lines.append("    " + json.dumps(record, ensure_ascii=False))
    body = "[\n" + ",\n".join(lines) + "\n  ]" if lines else "[]"
    return f'{{\n  "version": {BASELINE_VERSION},\n  "entries": {body}\n}}\n'


def baselined(counts: Counts) -> Counts:
    """`counts` without the rules no baseline may absorb."""
    kept = {path: Counter({r: n for r, n in rules.items() if r not in NEVER_BASELINED}) for path, rules in counts.items()}
    return {path: rules for path, rules in kept.items() if rules}


def diff(current: Counts, baseline: Counts) -> tuple[Counts, int]:
    """(per file, the rule counts beyond the baseline; how many baselined hits are gone).

    A count an older baseline holds for a rule that is no longer baselined absorbs nothing.
    """
    baseline = baselined(baseline)
    added: Counts = {}
    gone = 0
    for path in sorted(set(current) | set(baseline)):
        cur, base = current.get(path, Counter()), baseline.get(path, Counter())
        extra = cur - base
        if extra:
            added[path] = extra
        gone += sum((base - cur).values())
    return added, gone


# -------------------------------------------------------------------- CLI

def _total(counts: Counts) -> int:
    return sum(sum(c.values()) for c in counts.values())


def _report_added(added: Counts, found: dict[str, list[Hit]], baseline: Counts) -> None:
    print(f"ux surface ratchet: {_total(added)} hit(s) beyond the baseline, in {len(added)} file(s):")
    for path, extra in added.items():
        for rule in RULES:
            if not extra[rule]:
                continue
            had = 0 if rule in NEVER_BASELINED else baseline.get(path, Counter())[rule]
            held = "never baselined" if rule in NEVER_BASELINED else f"baseline {had}"
            print(f"  {path}: [{rule}] {had + extra[rule]} hit(s), {held}:")
            for h in found[path]:
                if h.rule == rule:
                    print(f"    {path}:{h.line}: [{rule}] {h.message}")


def _report_never(current: Counts, debt: Counts, found: dict[str, list[Hit]]) -> int:
    """After a baseline was written: the hits it does not take, which still fail the gate."""
    left, _ = diff(current, debt)
    if not left:
        return EXIT_PASS
    _report_added(left, found, debt)
    print("ux surface ratchet: these are never baselined -- fix each hit, or give it `<rule>-exempt: <reason>`")
    return EXIT_RISE


def _report_page(cfg: Config, present: bool, touched: bool | None) -> int:
    """Say that the generated page is committed, and what that does to the run."""
    if not present:
        return EXIT_PASS
    fix = f"`git rm --cached {cfg.page}` and add it to .gitignore; `python scripts/ux_surface_map.py` writes it locally"
    if touched:
        print(f"ux surface ratchet: {cfg.page}: [committed-page] the change adds or edits the generated page, "
              f"which is never committed -- {fix}")
        return EXIT_RISE
    if touched is None:
        print(f"ux surface ratchet: NOT CONFIRMED: {cfg.page}: [committed-page] no merge base with {_git.BASE_REF} to "
              f"tell whether the change touches it -- fetch it, or {fix}")
        return EXIT_NOT_CONFIRMED
    print(f"ux surface ratchet: {cfg.page}: [committed-page] -- listed, not failing, while the change leaves it "
          f"alone: {fix}")
    return EXIT_PASS


def _check(cfg: Config, found: dict[str, list[Hit]], current: Counts, baseline: Counts, page: int) -> int:
    """The counted rules' verdict; `page` is `_report_page`'s, which a PASS line must not contradict."""
    added, gone = diff(current, baseline)
    if added:
        _report_added(added, found, baseline)
        print(f"  Give each surface root a constant {ATTR} id and one entry in {cfg.map} (docs/ux-surface-map.md; "
              "the rules: docs/ratchets/web/ux-surface-ratchet.md); remove an entry with its surface. A hit that must stay carries "
              "`<rule>-exempt: <reason>`; `--update-baseline --allow-additions` (reviewed) raises only a rule that "
              "is baselined.")
        return EXIT_RISE
    if page:
        return page
    print(f"ux surface ratchet: PASS ({_total(current)} baselined hit(s) in {len(current)} file(s), none new; "
          f"rules: {', '.join(cfg.rules)})")
    if gone:
        print(f"  {gone} baselined hit(s) are gone -- run "
              "`python scripts/ux_surface_ratchet.py --update-baseline` to lower it")
    return EXIT_PASS


def _load_baseline(baseline_path: Path, cfg: Config, init: bool) -> Counts | int:
    """The committed baseline (empty for `--init`), or the exit code that refuses the run."""
    if init:
        if baseline_path.exists():
            print(f"ux surface ratchet: {cfg.baseline} already exists; --init never overwrites it")
            return EXIT_CONFIG
        return {}
    if not baseline_path.is_file():
        print(f"ux surface ratchet: FAIL: baseline {cfg.baseline} is missing -- "
              "run `python scripts/ux_surface_ratchet.py --init`")
        return EXIT_RISE
    try:
        return read_baseline(baseline_path)
    except ConfigError as exc:
        print(f"ux surface ratchet: BASELINE ERROR: {exc}")
        return EXIT_CONFIG


def _write(path: Path, counts: Counts) -> None:
    # runtime-write-exempt: the repo's own baseline file, named by the config, never a code folder
    path.write_text(render_baseline(counts), encoding="utf-8", newline="\n")


def run(root: Path, *, init: bool, update: bool, allow_additions: bool) -> int:
    try:
        cfg, vendored = load_config(root)
    except ConfigError as exc:
        print(f"ux surface ratchet: CONFIG ERROR: {exc}")
        return EXIT_CONFIG
    if cfg is None:
        if init or update:
            print("ux surface ratchet: not enabled -- set [ux_surface_ratchet] enabled = true in .fleet.toml first")
            return EXIT_CONFIG
        print("ux surface ratchet: not enabled (no [ux_surface_ratchet] enabled = true in .fleet.toml)")
        return EXIT_PASS
    baseline_path = _baseline.resolve(root, cfg.baseline, DEFAULT_BASELINE, "ux surface ratchet")
    if baseline_path is None:
        return EXIT_CONFIG
    baseline = _load_baseline(baseline_path, cfg, init)
    if isinstance(baseline, int):
        return baseline
    try:
        map_text = _read_text(root, cfg.map)
        if map_text is None:
            print(f"ux surface ratchet: FAIL: the surface map {cfg.map} is missing -- copy "
                  "docs/templates/ux-surfaces.yaml from project-scaffolding and fill it (docs/ux-surface-map.md)")
            return EXIT_RISE
        found, computed = scan_tree(root, cfg, vendored, map_text)
        page = committed_page(root, cfg)
    except smap.MapError as exc:
        print(f"ux surface ratchet: FAIL: the surface map is invalid: {exc}")
        print("  (fix the map: docs/ux-surface-map.md lists the schema, scripts/ux_surface_map.py the YAML subset)")
        return EXIT_RISE
    except (NotConfirmed, _git.GitError) as exc:
        print(f"ux surface ratchet: NOT CONFIRMED: {exc}")
        print("  (the tree could not be read through, so this is neither a pass nor a clean tree)")
        return EXIT_NOT_CONFIRMED
    current = current_counts(found)
    debt = baselined(current)

    if init:
        _write(baseline_path, debt)
        print(f"ux surface ratchet: wrote {cfg.baseline} with {_total(debt)} hit(s) in {len(debt)} file(s)")
        return _report_never(current, debt, found)
    if not update:
        if computed:
            print(f"ux surface ratchet: {computed} surface name(s) the e2e tests build at run time: not checked")
        return _check(cfg, found, current, baseline, _report_page(cfg, *page))
    added, gone = diff(debt, baseline)
    if added and not allow_additions:
        _report_added(added, found, baseline)
        print("ux surface ratchet: nothing written -- fix the code or the map, or raise the baseline "
              "with --allow-additions")
        return EXIT_RISE
    _write(baseline_path, debt)
    print(f"ux surface ratchet: {cfg.baseline} now has {_total(debt)} hit(s) in {len(debt)} file(s) "
          f"({gone} dropped, {_total(added)} added)")
    return _report_never(current, debt, found)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repo root (default: this repo)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true", help="write the first baseline; never overwrites")
    mode.add_argument("--update-baseline", action="store_true", help="drop hits now gone (shrink only)")
    parser.add_argument("--allow-additions", action="store_true",
                        help="with --update-baseline: also add hits (shows in review)")
    args = parser.parse_args(argv)
    if args.allow_additions and not args.update_baseline:
        parser.error("--allow-additions only applies with --update-baseline")
    return run(args.root.resolve(), init=args.init, update=args.update_baseline,
               allow_additions=args.allow_additions)


if __name__ == "__main__":
    # Reports contain non-ASCII (e.g. "—"); a cp1252 console would otherwise crash after the verdict.
    for _stream in (sys.stdout, sys.stderr):
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # real console streams are TextIOWrapper
    sys.exit(main())
