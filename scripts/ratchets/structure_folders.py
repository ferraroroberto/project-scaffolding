"""Folder rules of the structure ratchet: how many loose files and entries a folder may show.

`structure_ratchet.py` loads this module for every rule about a folder as a person sees it:

- `loose`: a folder with subfolders holds more than `MAX_LOOSE` files that are not about the folder as a whole.
- `entries`: any folder shows more than `MAX_ENTRIES` files and subfolders.
- `name-claim`: a loose file is named after a sibling subfolder, so it belongs inside it.
- `thin`: a subfolder holds fewer than `MIN_FILES` files, everything below it included. The groups under
  `docs/ratchets/` are exempt: their names are the same in every repo. So are
  the component groups under a `_vendored/` channel, for the same reason.
- `init-only`: a package defines its functions or classes in `__init__.py` and has no other module.
- `test-level`: a folder directly under `tests/` is not one of the `TEST_LEVELS`.
- `test-domain`: a test file sits in `tests/` or directly in a level, outside any domain folder.
- `security-tests`: a `tests/security/` folder exists, or a repo with tests lacks `tests/unit/security/` or
  `tests/api/security/`. Those two are never `thin`: they exist however few tests they hold.

Loose files and entries count every file, vendored ones included, because a reader scrolls past them all.
The others leave out what the repo cannot fix: vendored files and the ratchet's excludes. Hidden folders
and dependency folders are never counted. Asset folders (`asset_folders`) are declared, never guessed, and
exempt from every rule. All of them are warn-first (`WARN_FIRST` in `ratchet_baseline.py`).

Vendor-verbatim, stdlib-only, no import of the ratchet. Rules and fixes: docs/ratchets/code/structure-ratchet.md.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import PurePosixPath

MAX_LOOSE = 7
MAX_ENTRIES = 20
#: How many entries a split aims for, so the folder does not fill up again with the next few files.
SPLIT_ENTRIES = 12
MIN_FILES = 3
#: The closed list of test levels, the one place it is written: tests live at `tests/<level>/<domain>/`.
TEST_LEVELS = ("unit", "api", "e2e")
TESTS_ROOT = "tests"
#: Security tests split by what they do: code scanners and static checks under `unit`, endpoint calls under `api`.
SECURITY_FOLDERS = tuple(f"{TESTS_ROOT}/{level}/security" for level in ("unit", "api"))
#: A test module by its name: pytest, Node and Pester forms.
_TEST_FILE = re.compile(r"^test_.+\.(py|[cm]?js|ts|ps1)$|.+_test\.(py|[cm]?js|ts)$|.+\.(test|spec)\.([cm]?js|ts)$|.+\.tests\.ps1$",
                        re.IGNORECASE)
#: Ratchet pages are grouped under the same names in every repo, so a repo may hold one or two of a group.
RATCHET_DOCS = "docs/ratchets"
#: The component channel (`structure_layout.CHANNEL`): its group folders carry the same names in every repo.
COMPONENT_CHANNEL = "_vendored"
#: How many findings per rule the warning lists before it says how many are left.
WARNED_SHOWN = 5

#: Rule -> (baseline field, failure title, docs/repo-standards/repo-layout.md anchor), the shape of the ratchet's `KINDS`.
KINDS = {
    "loose": ("files", "loose files", "loose-files"),
    "entries": ("entries", "folder entries", "folder-entries"),
    "name-claim": ("files", "name claim", "name-claims"),
    "thin": ("folders", "thin subfolder", "thin-subfolders"),
    "init-only": ("packages", "init-only package", "init-only-packages"),
    "test-level": ("files", "test level", "test-layout"),
    "test-domain": ("files", "test domain", "test-layout"),
    "security-tests": ("folders", "security tests", "test-layout"),
}
#: Files about the folder as a whole (package markers and entry files), lowercased: never loose.
FOLDER_FILES = frozenset({
    "__init__.py", "__main__.py", "conftest.py", "py.typed", "readme.md", "skill.md", ".gitkeep", "package.json",
    "index.js", "index.mjs", "index.ts", "index.html", "index.css", "mod.rs",
})
#: Root folders no shape gives a file type: they hold data, images and page content.
ASSET_ROOTS = ("assets", "brand", "content", "data", "site")
#: Folder types (`structure_layout.TYPES`) that hold assets rather than code or documents.
ASSET_TYPES = frozenset({"any", "image"})
_DEPENDENCY_FOLDERS = frozenset({"node_modules", ".venv", "venv", "__pycache__"})

_ADVICE = {
    "loose": "sort all the loose files into subfolders by meaning, in one change; moving one file to get under "
             "the limit leaves the folder half-split",
    "entries": f"split it by meaning into subfolders of about {SPLIT_ENTRIES} entries, in one change; a folder of "
               "images or data is declared in `asset_folders` instead",
    "name-claim": "move each into the subfolder it is named after, or rename it if it does not belong there",
    "thin": "merge each into a sibling it belongs with, or move the rest of its subject into it",
    "init-only": "move the code into a module named for what it does; __init__.py only re-exports it",
    "test-level": f"the test levels are {', '.join(TEST_LEVELS)} and no other: move these files to "
                  f"{TESTS_ROOT}/<level>/<domain>/",
    "test-domain": f"move each into {TESTS_ROOT}/<level>/<domain>/, named for what it tests",
    "security-tests": f"code scanners and static checks go in {SECURITY_FOLDERS[0]}/, tests that call "
                      f"endpoints in {SECURITY_FOLDERS[1]}/; there is no {TESTS_ROOT}/security/",
}


@dataclass
class _Folder:
    files: list[str] = field(default_factory=list)
    subs: set[str] = field(default_factory=set)
    below: int = 0  # files anywhere under it


def _component_group(folder: str) -> bool:
    """A group folder of a component channel (`_vendored/<group>`): its components keep their names everywhere."""
    return folder.split("/")[-2:-1] == [COMPONENT_CHANNEL]


def asset_folders(folder_types: dict[str, str], declared: Iterable[str]) -> tuple[str, ...]:
    """The repo's asset folders: the untyped roots, the folders typed as assets, and the ones it declares."""
    typed = (folder for folder, kind in folder_types.items() if kind in ASSET_TYPES)
    return tuple(sorted({*ASSET_ROOTS, *typed, *declared}))


def declared_folders(value: object) -> tuple[str, ...]:
    """The `asset_folders` setting as repo-relative folder paths; ValueError when malformed."""
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip("/\\. ") for v in value):
        raise ValueError("[structure_ratchet] asset_folders must be a list of repo-relative folder paths")
    return tuple(v.replace("\\", "/").removeprefix("./").strip("/") for v in value)


def _is_asset(folder: str, assets: tuple[str, ...]) -> bool:
    return any(folder == a or folder.startswith(a + "/") for a in assets)


def _join(folder: str, name: str) -> str:
    return name if folder == "." else f"{folder}/{name}"


def build_tree(paths: Iterable[str]) -> dict[str, _Folder]:
    """Folder -> what it shows, `.` being the root; hidden and dependency folders are left out."""
    tree: dict[str, _Folder] = {}
    for path in paths:
        *parents, name = path.split("/")
        if any(part.startswith(".") or part in _DEPENDENCY_FOLDERS for part in parents):
            continue
        folder = "."
        for part in parents:
            here = tree.setdefault(folder, _Folder())
            here.subs.add(part)
            here.below += 1
            folder = _join(folder, part)
        here = tree.setdefault(folder, _Folder())
        here.files.append(name)
        here.below += 1
    return tree


def _norm(token: str) -> str:
    """Lowercased, without a leading underscore or a plain plural ending."""
    name = token.lower().lstrip("_")
    if name.endswith("ies") and len(name) > 4:
        return name[:-3] + "y"
    return name[:-1] if name.endswith("s") and not name.endswith("ss") and len(name) > 3 else name


def claimed_by(filename: str, subfolders: Iterable[str]) -> str | None:
    """The sibling subfolder a file is named after: its first word (or first two), after any `test` prefix."""
    stem = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", filename.split(".")[0])
    words = [_norm(word) for word in re.split(r"[_\-\s]+", stem) if word]
    words = words[1:] if words[:1] == ["test"] else words
    by_name = {_norm(sub): sub for sub in subfolders}
    return next((by_name[key] for key in ("".join(words[:1]), "".join(words[:2])) if key and key in by_name), None)


def defines_code(tree: ast.Module) -> bool:
    """Does a module define a function or a class? Imports, constants and a docstring are a plain package marker."""
    return any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for node in tree.body)


def _init_only(tree: dict[str, _Folder], own: dict[str, _Folder], has_code: Callable[[str], bool]) -> list[str]:
    """Packages of the repo's own whose only Python module, subfolders included, is an `__init__.py` with code."""
    with_module: set[str] = set()
    for folder, shown in tree.items():
        if any(name.endswith(".py") and name != "__init__.py" for name in shown.files):
            with_module.update((folder, *(str(p) for p in PurePosixPath(folder).parents)))
    return [folder for folder, shown in own.items()
            if "__init__.py" in shown.files and folder not in with_module and has_code(_join(folder, "__init__.py"))]


def _test_layout(own: dict[str, _Folder], assets: tuple[str, ...]) -> list[tuple[str, str, int, str, list[str]]]:
    """(rule, folder, count, detail, members) for the `tests/<level>/<domain>/` layout."""
    root = own.get(TESTS_ROOT)
    if root is None:
        return []
    found: list[tuple[str, str, int, str, list[str]]] = []
    for sub in sorted(root.subs - set(TEST_LEVELS)):
        path = _join(TESTS_ROOT, sub)
        if not _is_asset(path, assets):
            count = own[path].below
            found.append(("test-level", path, count, f"is not a test level and holds {count} file(s)", []))
    for folder in (TESTS_ROOT, *(_join(TESTS_ROOT, level) for level in TEST_LEVELS)):
        shown = own.get(folder, _Folder())
        loose = [name for name in shown.files if _TEST_FILE.match(name)]
        if loose and not _is_asset(folder, assets):
            found.append(("test-domain", folder, len(loose),
                          f"holds {len(loose)} test file(s) outside a domain folder", loose))
    return found


def _security_tests(tree: dict[str, _Folder], own: dict[str, _Folder]) -> list[tuple[str, str, int, str, list[str]]]:
    """(rule, folder, count, detail, members) for where the security tests sit."""
    found: list[tuple[str, str, int, str, list[str]]] = []
    top = _join(TESTS_ROOT, "security")
    if top in own:
        found.append(("security-tests", top, own[top].below, f"holds {own[top].below} file(s) outside a test level", []))
    if not any(_TEST_FILE.match(name) for folder, shown in own.items()
               if folder.startswith(TESTS_ROOT + "/") or folder == TESTS_ROOT for name in shown.files):
        return found
    found += [("security-tests", folder, 1, "is missing", []) for folder in SECURITY_FOLDERS if folder not in tree]
    return found


def findings(
    paths: list[str], own_paths: list[str], assets: tuple[str, ...], has_code: Callable[[str], bool],
) -> dict[str, tuple[int, str, str, tuple[str, ...]]]:
    """Every folder finding: baseline key -> (count, what was found, the fix, the files or folders to look at).

    `paths` is everything a person sees; `own_paths` is that less the vendored and excluded files.
    `has_code` says whether one `__init__.py` defines a function or class.
    """
    tree, own = build_tree(paths), build_tree(own_paths)
    found: dict[str, tuple[int, str, str, tuple[str, ...]]] = {}

    def add(rule: str, folder: str, count: int, detail: str, members: Iterable[str] = ()) -> None:
        shown = "the root" if folder == "." else f"{folder}/"
        found[f"{rule}:{folder}"] = (count, f"{shown} {detail}", _ADVICE[rule], tuple(sorted(members)))

    for folder, shown in sorted(tree.items()):
        if _is_asset(folder, assets):
            continue
        entries = len(shown.files) + len(shown.subs)
        if entries > MAX_ENTRIES:
            add("entries", folder, entries, f"shows {entries} entries (limit {MAX_ENTRIES})")
        if not shown.subs or folder == ".":  # the root files check holds the root's own files
            continue
        loose = [name for name in shown.files if name.lower() not in FOLDER_FILES]
        if len(loose) > MAX_LOOSE:
            add("loose", folder, len(loose),
                f"holds {len(loose)} loose files beside its {len(shown.subs)} subfolder(s) (limit {MAX_LOOSE})")
        mine = own.get(folder, _Folder())
        claims = [f"{name} -> {sub}/" for name in mine.files
                  if name.lower() not in FOLDER_FILES and (sub := claimed_by(name, shown.subs))]
        if claims:
            add("name-claim", folder, len(claims), f"holds {len(claims)} file(s) named after a sibling subfolder", claims)
        thin = [f"{path}/" for sub in shown.subs if (path := _join(folder, sub)) in own and path not in SECURITY_FOLDERS and folder != RATCHET_DOCS and not _component_group(folder)
                and tree[path].below < MIN_FILES and not _is_asset(path, assets)]
        if thin:
            add("thin", folder, len(thin), f"has {len(thin)} subfolder(s) of fewer than {MIN_FILES} files", thin)
    for folder in _init_only(tree, own, has_code):
        if folder != "." and not _is_asset(folder, assets):
            add("init-only", folder, 1, "keeps all its code in __init__.py")
    for rule, folder, count, detail, members in (*_test_layout(own, assets), *_security_tests(tree, own)):
        add(rule, folder, count, detail, members)
    return found


def warning_lines(found: dict[str, tuple[int, str]]) -> list[str]:
    """The warned findings (key -> count, detail), the largest of each rule first; a long list says what it leaves out."""
    lines = []
    for rule, (_field, title, _anchor) in KINDS.items():
        hits = sorted((-count, detail) for key, (count, detail) in found.items() if key.split(":", 1)[0] == rule)
        lines += [f"  [warning] [{title}] {detail}" for _count, detail in hits[:WARNED_SHOWN]]
        if len(hits) > WARNED_SHOWN:
            lines.append(f"  [warning] [{title}] ... and {len(hits) - WARNED_SHOWN} more folder(s)")
    return lines
