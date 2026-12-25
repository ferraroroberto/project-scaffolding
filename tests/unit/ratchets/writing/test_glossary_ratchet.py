"""Tests for the glossary ratchet.

Three layers, mirroring `test_personal_data_ratchet.py`:

1. **Glossary parsing and the strict rules** on in-memory text. The
   vocabulary here is invented (a "widget pane" whose avoided words are
   "gizmo panel" and "doohickey view"), so this module never uses a word the
   real fleet glossary avoids.
2. **Ratchet behaviour** on throwaway git repos: every mode, a new avoided word,
   an exemption, the never-baselined rules and "not confirmed".
3. **Self-adoption**: this repo's fleet glossary, its own declaration and the
   gate wiring.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ratchets import glossary_ratchet as gr
from scripts.ratchets import run_ratchets
from src.no_window import NO_WINDOW
from tests._git_repo import git, write
from tests._ratchet_not_confirmed import assert_unreadable_file_not_confirmed, git_failure_test

REPO_ROOT = Path(__file__).resolve().parents[4]

FLEET = """\
# Fleet glossary

Words every repo shares.

## Core

**Widget pane**: The panel that shows one widget. It opens from the home view.\\
_Avoid_: gizmo panel, doohickey view

**Sprocket**: A unit of work the queue hands out.\\
_Spellings_: sprocket job
"""

REPO_GLOSSARY = """\
# Glossary

**Flange**: The app's own settings bundle.\\
_Avoid_: setting blob
"""


def parse(text: str, path: str = "GLOSSARY.md") -> gr.Glossary:
    return gr.parse_glossary(text, path)


def problems(text: str) -> list[str]:
    return [what for _, what in parse(text).problems]


# ------------------------------------------------------------- parsing

def test_entries_fields_and_definitions_are_read() -> None:
    gloss = parse(FLEET, gr.DEFAULT_FLEET)
    assert [e.term for e in gloss.entries] == ["Widget pane", "Sprocket"]
    pane = gloss.entries[0]
    assert pane.definition == "The panel that shows one widget. It opens from the home view."
    assert [w for _, w in pane.avoid] == ["gizmo panel", "doohickey view"]
    assert [w for _, w in gloss.entries[1].spellings] == ["sprocket job"]
    assert gloss.problems == []


def test_a_definition_can_continue_on_the_next_lines() -> None:
    gloss = parse("**Term**: First half\nsecond half.\n_Avoid_: other thing\n")
    assert gloss.entries[0].definition == "First half second half."


def test_a_fenced_block_and_the_intro_are_not_entries() -> None:
    text = "Intro with **bold** words.\n\n```\n**Fake**: not an entry\n_Avoid_: nothing\n```\n"
    gloss = parse(text)
    assert gloss.entries == [] and gloss.problems == []


def test_the_templates_commented_example_is_not_an_entry() -> None:
    template = (REPO_ROOT / "docs" / "templates" / "GLOSSARY.md").read_text(encoding="utf-8")
    assert "<!--" in template and "_Avoid_:" in template  # or this proves nothing
    gloss = parse(template)
    assert gloss.entries == [] and gloss.problems == []
    assert gr.avoided_words([gloss]) == {}


def test_only_the_text_inside_a_comment_is_dropped() -> None:
    text = ("<!--\n**Fake**: Commented out.\n_Avoid_: nothing\n```\n-->\n"
            "**Flange**: The bundle. <!-- one. two. three. -->\n"
            "_Avoid_: setting blob <!-- , old blob -->\n")
    gloss = parse(text)
    assert [(e.term, e.line) for e in gloss.entries] == [("Flange", 6)] and gloss.problems == []
    assert gr.avoided_words([gloss]) == {"setting blob": "Flange"}


@pytest.mark.parametrize(("before", "after"), [
    ("```\n<!--\n```\n", "<!-- later -->\n"),  # literal in a fence
    ("Write `<!--` to start.\n", "<!-- later -->\n"),  # literal in a code span
    ("<!-- never closed\n", ""),  # a typo must not silently switch the ratchet off
])
def test_a_literal_or_unclosed_comment_marker_hides_no_entry(before: str, after: str) -> None:
    gloss = parse(f"{before}**Flange**: The bundle.\n_Avoid_: setting blob\n{after}")
    assert gr.avoided_words([gloss]) == {"setting blob": "Flange"}


@pytest.mark.parametrize(("text", "says"), [
    ("**Term**:\n", "has no definition"),
    ("**Term**: One. Two. Three.\n", "longer than 2 sentences"),
    ("**Term**: One.\n\n**term**: Two.\n", "repeats the term"),
    ("**Term**: One.\n_Avoid_: a thing\n_Avoid_: b thing\n", "twice"),
    ("**Term**: One.\n_Avoid_:\n", "empty `_Avoid_:` list"),
    ("**Term**: One.\n_Avoids_: a thing\n", "unknown field"),
    ("_Avoid_: a thing\n", "outside an entry"),
    ("**Term**\n", "no definition on its line"),
])
def test_format_problems_are_found(text: str, says: str) -> None:
    assert any(says in what for what in problems(text)), problems(text)


def test_common_abbreviations_do_not_end_a_sentence() -> None:
    assert problems("**Term**: A thing, e.g. a widget. It is small.\n") == []


@pytest.mark.parametrize("spelling", ["Widget pane", "widget_pane", "WidgetPane", "WIDGET_PANE", "widget-pane"])
def test_every_casing_of_a_term_has_the_same_words(spelling: str) -> None:
    assert gr.words(spelling) == ("widget", "pane")


# ------------------------------------------------------- strict rules

def strict(fleet: str, repo: str | None = None) -> list[str]:
    found = gr.strict_findings(parse(fleet, gr.DEFAULT_FLEET), parse(repo) if repo is not None else None)
    return [f"{rule}:{path}" for path, _, rule, _ in found]


def test_clean_glossaries_have_no_strict_finding() -> None:
    assert strict(FLEET, REPO_GLOSSARY) == []


def test_an_avoided_word_defined_as_a_term_fails() -> None:
    assert strict(FLEET + "\n**Gizmo panel**: Something else.\n") == ["avoided-defined:docs/fleet-glossary.md"]


def test_an_avoided_word_defined_as_a_spelling_in_the_other_glossary_fails() -> None:
    repo = "**Thing**: One.\n_Spellings_: setting-blob\n"
    assert "avoided-defined:GLOSSARY.md" in strict(FLEET, repo + "\n" + REPO_GLOSSARY)


@pytest.mark.parametrize("name", ["**WidgetPane**: Mine.\n", "**Thing**: Mine.\n_Spellings_: sprocket_job\n"])
def test_a_repo_glossary_redefining_a_fleet_term_fails(name: str) -> None:
    assert strict(FLEET, name) == ["fleet-redefined:GLOSSARY.md"]


def test_a_format_problem_is_a_strict_finding() -> None:
    assert strict(FLEET, "**Thing**:\n") == ["glossary-format:GLOSSARY.md"]


# ----------------------------------------------------- avoided words

def hits(line: str) -> list[str]:
    pattern = gr.avoided_pattern(gr.avoided_words([parse(FLEET)]))
    assert pattern is not None
    return [m.group(0) for m in pattern.finditer(line)]


@pytest.mark.parametrize("line", [
    "open the gizmo panel", "Gizmo Panel", "gizmo_panel = 1", "GizmoPanel()", "GIZMO_PANEL=",
    "gizmo-panel", "renderGizmoPanel()", "two gizmo panels",
])
def test_every_casing_of_an_avoided_word_is_found(line: str) -> None:
    assert len(hits(line)) == 1, line


@pytest.mark.parametrize("line", ["agizmo panel", "gizmo panelling", "gizmo", "the widget pane"])
def test_a_longer_word_or_the_term_itself_is_not_found(line: str) -> None:
    assert hits(line) == []


def test_no_avoided_word_means_no_pattern() -> None:
    assert gr.avoided_pattern({}) is None


# ---------------------------------------------- ratchet on a git repo

def run_mode(repo: Path, *, init: bool = False, update: bool = False, allow: bool = False) -> int:
    return gr.run(repo, init=init, update=update, allow_additions=allow)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    write(root, ".fleet.toml", "[glossary_ratchet]\nenabled = true\n")
    write(root, gr.DEFAULT_FLEET, FLEET)
    write(root, gr.DEFAULT_REPO, REPO_GLOSSARY)
    write(root, "src/app.py", "SHOWN = 'the widget pane'\n")
    return root


def baseline(repo: Path) -> list[dict[str, object]]:
    data = json.loads((repo / gr.DEFAULT_BASELINE).read_text(encoding="utf-8"))
    entries: list[dict[str, object]] = data["entries"]
    return entries


def test_not_enabled_passes_and_refuses_to_write(repo: Path) -> None:
    write(repo, ".fleet.toml", "[glossary_ratchet]\nenabled = false\n")
    assert run_mode(repo) == gr.EXIT_PASS
    assert run_mode(repo, init=True) == gr.EXIT_CONFIG


def test_a_missing_baseline_fails(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_mode(repo) == gr.EXIT_RISE
    assert "--init" in capsys.readouterr().out


def test_existing_uses_are_baselined_and_a_new_one_fails(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "docs/old.md", "Open the gizmo panel.\n")
    assert run_mode(repo, init=True) == gr.EXIT_PASS
    assert baseline(repo) == [{"key": "docs/old.md", "counts": {"avoided-word": 1}}]
    assert run_mode(repo) == gr.EXIT_PASS
    write(repo, "src/app.py", "def show_doohickey_view(): ...\n")
    capsys.readouterr()
    assert run_mode(repo) == gr.EXIT_RISE
    out = capsys.readouterr().out
    assert "src/app.py:1: [avoided-word] `doohickey_view` -- say `Widget pane`" in out


def test_the_glossaries_themselves_are_not_scanned(repo: Path) -> None:
    assert run_mode(repo, init=True) == gr.EXIT_PASS
    assert baseline(repo) == []


def test_update_shrinks_and_refuses_growth_without_allow(repo: Path) -> None:
    write(repo, "docs/old.md", "gizmo panel\ngizmo panel\n")
    run_mode(repo, init=True)
    write(repo, "docs/old.md", "gizmo panel\n")
    assert run_mode(repo) == gr.EXIT_PASS
    assert run_mode(repo, update=True) == gr.EXIT_PASS
    assert baseline(repo) == [{"key": "docs/old.md", "counts": {"avoided-word": 1}}]
    write(repo, "docs/new.md", "setting blob\n")
    assert run_mode(repo, update=True) == gr.EXIT_RISE
    assert run_mode(repo, update=True, allow=True) == gr.EXIT_PASS
    assert {e["key"] for e in baseline(repo)} == {"docs/old.md", "docs/new.md"}


def test_init_never_overwrites(repo: Path) -> None:
    assert run_mode(repo, init=True) == gr.EXIT_PASS
    assert run_mode(repo, init=True) == gr.EXIT_CONFIG


@pytest.mark.parametrize("text", [
    "x = 'gizmo panel'  # glossary-exempt: the old name, kept for imports\n",
    "# glossary-exempt: quoting the old name\nx = 'gizmo panel'\n",
    "<!-- glossary-exempt: quoting the old name -->\nThe gizmo panel was renamed.\n",
])
def test_an_exemption_with_a_reason_is_honoured_and_printed(
    repo: Path, text: str, capsys: pytest.CaptureFixture[str]
) -> None:
    run_mode(repo, init=True)
    write(repo, "src/x.md" if text.startswith("<!--") else "src/x.py", text)
    assert run_mode(repo) == gr.EXIT_PASS
    assert "1 exemption(s):" in capsys.readouterr().out


def test_a_bare_exemption_is_not_honoured(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_mode(repo, init=True)
    write(repo, "src/x.py", "x = 'gizmo panel'  # glossary-exempt\n")
    assert run_mode(repo) == gr.EXIT_RISE
    assert "with no reason -- not honoured" in capsys.readouterr().out


def test_strict_rules_fail_even_with_a_fresh_baseline(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, gr.DEFAULT_REPO, "**WidgetPane**: Mine.\n")
    assert run_mode(repo, init=True) == gr.EXIT_RISE
    assert (repo / gr.DEFAULT_BASELINE).is_file(), "the avoided-word baseline is still written"
    assert run_mode(repo) == gr.EXIT_RISE
    assert "[fleet-redefined]" in capsys.readouterr().out


def test_no_repo_glossary_yet_checks_the_fleet_words(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (repo / gr.DEFAULT_REPO).unlink()
    git(repo, "add", "-A")
    assert run_mode(repo, init=True) == gr.EXIT_PASS
    assert "GLOSSARY.md: none yet" in capsys.readouterr().out


def test_a_missing_fleet_glossary_is_not_confirmed(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (repo / gr.DEFAULT_FLEET).unlink()
    assert run_mode(repo, init=True) == gr.EXIT_NOT_CONFIRMED
    assert "manifest key fleet_glossary" in capsys.readouterr().out
    assert not (repo / gr.DEFAULT_BASELINE).exists()


def test_vendored_copies_and_excludes_are_not_scanned(repo: Path) -> None:
    run_mode(repo, init=True)
    write(repo, "app/_vendored/x.js", "gizmoPanel()\n")
    write(repo, "third_party/x.js", "gizmoPanel()\n")
    write(repo, ".fleet.toml", "[glossary_ratchet]\nenabled = true\nexclude = ['third_party/**']\n"
                               "[vendored]\nx = { src = 'app/v', dest = 'app/_vendored' }\n")
    assert run_mode(repo) == gr.EXIT_PASS


@pytest.mark.parametrize("table", [
    "[glossary_ratchet]\nenabled = true\ntypo = 1\n",
    "[glossary_ratchet]\nenabled = 'yes'\n",
    "[glossary_ratchet]\nenabled = true\nglossary = 'docs/fleet-glossary.md'\n",
    "[glossary_ratchet]\nenabled = true\nexclude = 'x'\n",
])
def test_bad_configuration_is_a_config_error(repo: Path, table: str) -> None:
    write(repo, ".fleet.toml", table)
    assert run_mode(repo, init=True) == gr.EXIT_CONFIG


def test_an_unusable_baseline_is_a_config_error(repo: Path) -> None:
    run_mode(repo, init=True)
    (repo / gr.DEFAULT_BASELINE).write_text('{"version": 1, "entries": [{"key": "a", "counts": {"x": 1}}]}',
                                            encoding="utf-8")
    assert run_mode(repo) == gr.EXIT_CONFIG


def test_a_file_it_cannot_read_through_is_not_confirmed(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert_unreadable_file_not_confirmed(gr, run_mode, repo, "src/latin.py", b"x = '\xe9'\n", "is not UTF-8", capsys)


test_git_that_cannot_list_the_tree_is_not_confirmed = git_failure_test(gr, run_mode)


def test_the_script_runs_standalone(repo: Path) -> None:
    run_mode(repo, init=True)
    proc = subprocess.run([sys.executable, "-P", str(REPO_ROOT / "scripts" / "ratchets" / "glossary_ratchet.py"), "--root", str(repo)],
                          capture_output=True, text=True, encoding="utf-8", creationflags=NO_WINDOW, timeout=120,
                          check=False)
    assert proc.returncode == gr.EXIT_PASS, proc.stdout + proc.stderr


# ------------------------------------------------------- self-adoption

FLEET_TERMS = ("Lane", "Gate", "Chief", "Board", "Owner check", "Session host", "Tray", "Worktree", "Ratchet",
               "Primary checkout", "Satellite", "Adopter", "Vendored component", "Owner", "Hub", "Skill source")


def test_the_fleet_glossary_holds_the_approved_terms_and_is_well_formed() -> None:
    fleet = gr.parse_glossary((REPO_ROOT / gr.DEFAULT_FLEET).read_text(encoding="utf-8"), gr.DEFAULT_FLEET)
    assert fleet.problems == []
    assert sorted(e.term for e in fleet.entries) == sorted(FLEET_TERMS)


def test_the_fleet_glossary_links_nothing_an_adopter_lacks() -> None:
    # An adopter vendors this file alone, so only a URL or an in-page anchor resolves there.
    text = (REPO_ROOT / gr.DEFAULT_FLEET).read_text(encoding="utf-8")
    targets = re.findall(r"\]\(\s*<?([^)\s>]+)", text)
    assert [t for t in targets if not t.startswith(("https://", "#"))] == []
    # A URL into this repo has to name a file that is here, or it rots unseen.
    here = "https://github.com/ferraroroberto/project-scaffolding/blob/main/"
    paths = [t.removeprefix(here).partition("#")[0] for t in targets if t.startswith(here)]
    assert [p for p in paths if not (REPO_ROOT / p).is_file()] == []


def test_this_repo_adopts_the_ratchet_after_personal_data() -> None:
    cfg, _ = gr.load_config(REPO_ROOT)
    assert cfg is not None and (REPO_ROOT / cfg.baseline).is_file()
    stages = run_ratchets.STAGES
    assert stages.index("glossary") == stages.index("personal_data") + 1
    gate = (REPO_ROOT / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    assert '"scripts/ratchets/glossary_ratchet.py"' in gate
