"""Unit tests for the `[components]` catalog reader (project-scaffolding#230).

Two jobs, mirroring `test_classify_e2e.py`'s split:

1. Prove the *mechanism* — parsing, the fatal-on-absent contract (an empty
   catalog must raise, never quietly yield nothing), and the Python-subset
   derivation that feeds `mypy --strict`.
2. Act as the **anti-drift guard** for this repo's own declaration — load the
   real `.fleet.toml` `[components]` block and assert every declared `src`
   exists, every `_vendored/` UI folder is declared, every historically-gated
   module is still in the mypy list, and `verify-before-ship.ps1` really derives
   its list from here instead of carrying a second hand-kept copy.

Job 2 is the load-bearing half. #230's defect was not a bug in any one file: it
was that "what this scaffold publishes" lived in three partial restatements, so
a component could be present in one and absent from the others with nothing to
notice. A catalog that can silently fall behind the tree reintroduces exactly
that, one component at a time.
"""

from __future__ import annotations

import ast
import posixpath
import re
import tomllib
from pathlib import Path

import pytest

from scripts.tools.adopt_ratchets import rule_doc
from scripts.vendored_catalog import (
    CatalogError,
    load_catalog,
    mypy_targets,
    parse_components,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
VENDORED_UI_DIR = REPO_ROOT / "app" / "webapp" / "static" / "_vendored"
VERIFY_SCRIPT = REPO_ROOT / "scripts" / "verify-before-ship.ps1"
ARCHITECTURE_DOC = REPO_ROOT / "docs" / "architecture.mmd"
# Not catalogued, but an adopter copies them beside the component folders they index.
SHARED_READMES = ("app/webapp/static/_vendored/README.md", "app/site/static/_vendored/README.md")
# A markdown inline or reference link, or an HTML href/src.
LINK = re.compile(
    r"""\]\(\s*<?([^)\s>]+)|^ {0,3}\[[^\]]+\]:\s*<?([^\s>]+)|\b(?:href|src)=["']([^"'$]+)["']""", re.M
)
# Markdown code (a fence or an inline span) quotes link syntax rather than linking.
MD_CODE = re.compile(r"^ {0,3}```.*?^ {0,3}```|`[^`\n]+`", re.M | re.S)
REPO_URL = re.compile(r"https://github\.com/ferraroroberto/project-scaffolding/(blob|tree)/main/([^#?]*)")

# The mypy --strict list `verify-before-ship.ps1` carried by hand before #230.
# Every one of these must still be derived from the catalog — a refactor that
# quietly narrows the gate is the regression this pins.
HISTORICALLY_GATED = (
    "app/tray/single_instance.py",
    "app/tray/watchdog.py",
    "src/notify/",
    "src/doc_capture/",
    "tests/e2e/_geometry.py",
    "tests/e2e/_e2e_live_guard.py",
    "tests/e2e/_browser_sweep.py",
    "src/pooled_http.py",
    "scripts/classify_e2e.py",
    "src/build_info.py",
)


# --------------------------------------------------------------- mechanism

def test_parses_a_well_formed_table() -> None:
    catalog = parse_components(
        '[components]\n'
        'nav = { src = "app/webapp/static/_vendored/shell/nav" }\n'
        'no_window = { src = "src/no_window.py" }\n'
    )
    assert catalog == {
        "nav": {"src": "app/webapp/static/_vendored/shell/nav"},
        "no_window": {"src": "src/no_window.py"},
    }


@pytest.mark.parametrize(
    "toml_text",
    [
        pytest.param("", id="empty-file"),
        pytest.param('layer = "governance"\nicon = "x"\n', id="ordinary-fleet-toml"),
        pytest.param("[components]\n", id="declared-but-empty"),
    ],
)
def test_absent_catalog_raises_rather_than_returning_empty(toml_text: str) -> None:
    """No catalog is fatal, unlike an adopter's absent `[vendored]` table.

    An empty list would let the gate's `mypy --strict` stage pass while checking
    nothing, and the drift scan report "no undeclared carriers" while knowing of
    no components at all — a silent partial dressed as a clean result, which is
    the whole defect #230 is about.
    """
    with pytest.raises(CatalogError):
        parse_components(toml_text)


@pytest.mark.parametrize(
    "entry",
    [
        pytest.param('nav = "app/webapp/static/_vendored/shell/nav"', id="bare-string-not-a-table"),
        pytest.param("nav = { dest = \"x\" }", id="no-src-key"),
        pytest.param('nav = { src = "" }', id="empty-src"),
    ],
)
def test_malformed_entry_raises(entry: str) -> None:
    with pytest.raises(CatalogError):
        parse_components(f"[components]\n{entry}\n")


def test_mypy_targets_picks_python_only(tmp_path: Path) -> None:
    """A `.py` component passes through; a package gets a trailing slash; a
    directory with no Python in it (every `_vendored/` UI folder) is skipped."""
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("", encoding="utf-8")
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "nav.css").write_text("", encoding="utf-8")

    catalog = {
        "pkg": {"src": "pkg"},
        "ui": {"src": "ui"},
        "single": {"src": "a/b.py"},
    }
    assert mypy_targets(catalog, repo_root=tmp_path) == ["a/b.py", "pkg/"]


def test_a_component_folder_among_the_ratchets_is_passed_to_mypy_once(tmp_path: Path) -> None:
    folder = tmp_path / "scripts" / "ratchets" / "rules"
    folder.mkdir(parents=True)
    (folder / "report.py").write_text("", encoding="utf-8")
    catalog = {"rules": {"src": "scripts/ratchets/rules"}}
    assert mypy_targets(catalog, repo_root=tmp_path) == ["scripts/ratchets/rules/report.py"]


# ------------------------------------------------- anti-drift over the real repo

@pytest.fixture(scope="module")
def real_catalog() -> dict[str, dict[str, str]]:
    return load_catalog(REPO_ROOT)


def test_every_declared_component_exists(real_catalog: dict[str, dict[str, str]]) -> None:
    missing = sorted(k for k, v in real_catalog.items() if not (REPO_ROOT / v["src"]).exists())
    assert not missing, f"catalog declares components with no file on disk: {missing}"


def test_every_vendored_ui_component_is_declared(real_catalog: dict[str, dict[str, str]]) -> None:
    """A new `_vendored/<group>/<name>/` folder must be catalogued in the same PR.

    Undeclared is exactly the state #230 found across six repos: present on
    disk, invisible to `/propagate-vendored`, silently skipped by every wave.
    """
    groups = ("controls", "surfaces", "shell", "access", "data")
    loose = {p.name for p in VENDORED_UI_DIR.iterdir() if p.is_dir()} - {*groups, "demo"}
    assert not loose, f"components outside a group folder: {sorted(loose)}"
    on_disk = {p.name for g in groups for p in (VENDORED_UI_DIR / g).iterdir() if p.is_dir()}
    declared = {Path(v["src"]).name for v in real_catalog.values()
                if v["src"].startswith("app/webapp/static/_vendored/")}
    assert on_disk == declared, (
        f"undeclared UI components: {sorted(on_disk - declared)}; "
        f"declared but absent: {sorted(declared - on_disk)}"
    )


def test_every_requires_names_a_declared_component(real_catalog: dict[str, dict[str, str]]) -> None:
    """`/propagate-vendored` expands a component with its `requires`; a name that
    is not in the catalog would send a wave looking for a file that does not exist."""
    table = tomllib.loads((REPO_ROOT / ".fleet.toml").read_text(encoding="utf-8"))["components"]
    requires = {k: v["requires"] for k, v in table.items() if "requires" in v}
    unknown = sorted(d for deps in requires.values() for d in deps if d not in real_catalog)
    assert not unknown, f"`requires` names components the catalog does not declare: {unknown}"


def _loaded_siblings(script: Path) -> set[str]:
    """Module names a script loads through its `_load_sibling("<name>")` helper."""
    tree = ast.parse(script.read_text(encoding="utf-8"))
    return {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_load_sibling"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }


def test_every_loaded_sibling_is_required() -> None:
    """A script that loads a sibling through `_load_sibling` exits 3 when the sibling is
    missing beside it, so its entry must `requires` the sibling or `/propagate-vendored`
    re-vendors the script alone and the adopter's gate goes red."""
    table = tomllib.loads((REPO_ROOT / ".fleet.toml").read_text(encoding="utf-8"))["components"]
    by_src = {v["src"]: k for k, v in table.items()}
    missing: list[str] = []
    for key, entry in sorted(table.items()):
        script = REPO_ROOT / entry["src"]
        if script.suffix != ".py" or not script.is_file():
            continue
        for sibling in sorted(_loaded_siblings(script)):
            beside = (Path(entry["src"]).parent / f"{sibling}.py").as_posix()
            sibling_key = by_src.get(beside)
            if sibling_key is None:
                missing.append(f"{key} loads {beside}, which the catalog does not declare")
            elif sibling_key not in entry.get("requires", []):
                missing.append(f'{key} loads {sibling_key} but its entry has no requires = ["{sibling_key}"]')
    assert not missing, "\n".join(missing)


def _ratchet_entries() -> dict[str, dict[str, object]]:
    """Each ratchet script the package publishes, keyed by its module name."""
    return {p.stem: {"src": p.relative_to(REPO_ROOT).as_posix()}
            for p in sorted((REPO_ROOT / "scripts" / "ratchets").glob("*_ratchet.py"))}


def _doc_path(script_src: str) -> str:
    """`scripts/ratchets/doc_refs_ratchet.py` -> `docs/ratchets/writing/doc-refs-ratchet.md`."""
    return rule_doc(Path(script_src).stem.removesuffix("_ratchet"))


def test_every_ratchet_carries_its_rule_doc() -> None:
    """The rule doc is the one explanation of a ratchet and adopters keep a vendored page of
    it, so each packaged ratchet has a doc component with no `dest`: one path is right everywhere."""
    table = tomllib.loads((REPO_ROOT / ".fleet.toml").read_text(encoding="utf-8"))["components"]
    by_src = {entry["src"]: key for key, entry in table.items()}
    ratchets = _ratchet_entries()
    assert len(ratchets) >= 20, "the ratchet scripts were not found in scripts/ratchets/"
    wrong: list[str] = []
    for key, entry in sorted(ratchets.items()):
        doc = _doc_path(str(entry["src"]))
        doc_key = by_src.get(doc)
        if doc_key is None:
            wrong.append(f"{key}: no component has src = {doc!r}")
        elif "dest" in table[doc_key]:
            wrong.append(f"{doc_key}: an adopter keeps the doc at {doc}, so it takes no dest")
    assert not wrong, "\n".join(wrong)


def test_no_packaged_ratchet_is_vendored_too(real_catalog: dict[str, dict[str, str]]) -> None:
    """The ratchets ship as the pinned package, so a catalog row would re-vendor a second copy."""
    listed = sorted(e["src"] for e in real_catalog.values() if e["src"].startswith("scripts/ratchets/") and e["src"].endswith(".py"))
    assert not listed, f"remove these [components] rows: {listed}"


def _output_strings(script: Path) -> str:
    """Every string literal in a call (a print, an f-string argument, an error), docstrings left out."""
    tree = ast.parse(script.read_text(encoding="utf-8"))
    parts: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for arg in [*node.args, *(kw.value for kw in node.keywords)]:
                parts += [sub.value for sub in ast.walk(arg)
                          if isinstance(sub, ast.Constant) and isinstance(sub.value, str)]
    return "\n".join(parts)


def test_every_ratchet_names_its_rule_doc_in_its_output() -> None:
    """A reader of a red gate goes to the vendored doc, not to a CLAUDE.md that restates
    the rule, so each ratchet's output (not only its docstring) names the doc's path."""
    silent = sorted(
        f"{entry['src']} never prints {_doc_path(str(entry['src']))}"
        for entry in _ratchet_entries().values()
        if _doc_path(str(entry["src"])) not in _output_strings(REPO_ROOT / str(entry["src"]))
    )
    assert not silent, "\n".join(silent)


def test_mypy_gate_still_covers_every_historically_gated_module(
    real_catalog: dict[str, dict[str, str]],
) -> None:
    targets = set(mypy_targets(real_catalog, repo_root=REPO_ROOT))
    assert set(HISTORICALLY_GATED) <= targets, (
        f"the catalog-derived mypy list dropped: {sorted(set(HISTORICALLY_GATED) - targets)}"
    )


def test_verify_script_derives_its_list_from_the_catalog() -> None:
    """The gate must call the catalog, and must not have regrown a literal list."""
    text = VERIFY_SCRIPT.read_text(encoding="utf-8")
    assert "vendored_catalog.py" in text, "verify-before-ship.ps1 no longer reads the catalog"
    assert '"app/tray/single_instance.py"' not in text, (
        "verify-before-ship.ps1 has regrown a hand-maintained $VendoredModules list; "
        "the catalog in .fleet.toml [components] is the single source (#230)"
    )


def test_every_declared_component_is_in_the_architecture_diagram(
    real_catalog: dict[str, dict[str, str]],
) -> None:
    """Structural-check for project-scaffolding#502 (recurring docs audit
    finding): `src/compression.py` and `scripts/box_lock_gate.ps1` landed
    without a node in `docs/architecture.mmd`, which `CLAUDE.md`'s "Internal
    architecture" section requires in the same PR. A catalog entry is the
    cheapest proxy for "this component exists" — its basename, `.py`/`.ps1`
    extension included, must appear somewhere in the diagram text; a
    directory-shaped component (its `src` has no suffix) is checked without
    one, since the diagram and `.fleet.toml` both drop it for those (e.g.
    `notify/`, `day-row/`).
    """
    text = ARCHITECTURE_DOC.read_text(encoding="utf-8")
    missing = sorted(
        name for name in (Path(v["src"]).name for v in real_catalog.values())
        if name not in text
    )
    assert not missing, (
        f"docs/architecture.mmd has no node naming: {missing} — add one in the "
        f"same PR that added the component (CLAUDE.md 'Internal architecture')"
    )


def _linking_files(real_catalog: dict[str, dict[str, str]]) -> list[tuple[str, Path]]:
    """Each published markdown or HTML file with the path an adopter copies with it."""
    found = [(Path(readme).parent.as_posix(), REPO_ROOT / readme) for readme in SHARED_READMES]
    for entry in real_catalog.values():
        src = REPO_ROOT / entry["src"]
        found += [(entry["src"], path) for path in (src.rglob("*") if src.is_dir() else [src])
                  if path.suffix in (".md", ".html")]
    return found


def test_no_published_file_links_what_an_adopter_lacks(real_catalog: dict[str, dict[str, str]]) -> None:
    """An adopter copies a component without the rest of this tree, so a relative
    link that leaves it is dead there; a URL into this repo has to name a path that
    is here, or it rots unseen."""
    dead: list[str] = []
    for home, path in _linking_files(real_catalog):
        name = path.relative_to(REPO_ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        for match in LINK.finditer(MD_CODE.sub("", text) if path.suffix == ".md" else text):
            target = next(group for group in match.groups() if group)
            url = REPO_URL.match(target)
            if url:
                exists = Path.is_file if url[1] == "blob" else Path.is_dir
                if not exists(REPO_ROOT / url[2]):
                    dead.append(f"{name}: no such path in this repo: {target}")
            elif not re.match(r"[a-z][a-z0-9+.-]*:|[#/]", target):
                resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), target.partition("#")[0]))
                if resolved != home and not resolved.startswith(f"{home}/"):
                    dead.append(f"{name}: relative link leaves {home}: {target}")
    assert not dead, "link by URL (…/blob/main/<file> or …/tree/main/<folder>) instead:\n" + "\n".join(dead)


def test_a_component_filed_in_a_scripts_subfolder_keeps_the_adopters_flat_path_as_its_dest() -> None:
    """An adopter keeps each ratchet and ledger file flat in `scripts/`; the drift scan finds a moved component there by its `dest`."""
    table = tomllib.loads((REPO_ROOT / ".fleet.toml").read_text(encoding="utf-8"))["components"]
    folders = ("scripts/ratchets/", "scripts/ledger/")
    filed = {key: entry for key, entry in table.items() if entry["src"].startswith(folders)}
    wrong = {key: (entry["src"], entry.get("dest")) for key, entry in filed.items()
             if entry.get("dest") != "scripts/" + entry["src"].split("/", 2)[2]}
    assert not wrong, f"set dest to the flat scripts/ path of each: {wrong}"
    assert not [key for key, entry in table.items() if "dest" in entry and key not in filed], (
        "only the two script folders are filed apart from their adopters' path; any other dest needs its own reason here")
