"""Tests for `run_ratchets.py --files`, the per-file mode an after-edit hook calls.

Each test builds a throwaway git repo, writes its baselines with the stage's own
`--init`, then edits one file and asks the per-file mode about it: a new hit
fails with `file:line rule message`, an untouched or baselined file passes, and
a stage that cannot answer is `unknown`, never a pass.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.ratchets import (
    comment_ratchet,
    conventions_ratchet,
    glossary_ratchet,
    run_ratchets,
    static_ratchet,
    structure_ratchet,
)
from tests._git_repo import git, write

# Invented vocabulary, so this module never uses a word the real fleet glossary avoids.
FLEET = """\
# Fleet glossary

**Widget pane**: The panel that shows one widget.\\
_Avoid_: gizmo panel
"""

TOML = """\
[structure_ratchet]
enabled = true
max_file_lines = 40
max_function_lines = 5
switch_on = ["entries"]

[comment_ratchet]
enabled = true

[conventions_ratchet]
enabled = true
rules = ["logging-not-print"]

[static_ratchet]
enabled = true
duplicates = false

[glossary_ratchet]
enabled = true
"""

INITS = (structure_ratchet, comment_ratchet, conventions_ratchet, static_ratchet, glossary_ratchet)


def py_function(name: str, lines: int) -> str:
    return f"def {name}():\n" + "    x = 1\n" * (lines - 1)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """A repo with all five per-file stages on, every baseline written, and one clean module."""
    git(tmp_path, "init", "-q")
    write(tmp_path, ".fleet.toml", TOML)
    write(tmp_path, "docs/fleet-glossary.md", FLEET)
    write(tmp_path, "lib/clean.py", '"""A clean module."""\n\n\n' + py_function("small", 3))
    for module in INITS:
        assert module.main(["--root", str(tmp_path), "--init"]) == 0, module.__name__
    return tmp_path


def per_file(root: Path, capsys: pytest.CaptureFixture[str], *files: str) -> tuple[int, list[str]]:
    code = run_ratchets.main(["--root", str(root), "--files", *(str(root / f) for f in files)])
    return code, capsys.readouterr().out.splitlines()


def test_an_untouched_file_passes(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = per_file(repo, capsys, "lib/clean.py")
    assert (code, out) == (0, ["PER_FILE=pass"])


def test_a_new_over_limit_function_fails_at_its_def_line(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(repo, "lib/clean.py", '"""A clean module."""\n\n\n' + py_function("small", 3) + "\n\n" + py_function("big", 9))
    code, out = per_file(repo, capsys, "lib/clean.py")
    assert code == run_ratchets.EXIT_FAIL
    assert out[-1] == "PER_FILE=fail"
    assert out[0].startswith("lib/clean.py:9 structure:fn lib/clean.py: big() is 9 lines (limit 5)")


def test_a_baselined_offender_at_its_size_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git(tmp_path, "init", "-q")
    write(tmp_path, ".fleet.toml", "[structure_ratchet]\nenabled = true\nmax_function_lines = 5\n")
    write(tmp_path, "lib/old.py", py_function("big", 9))
    assert structure_ratchet.main(["--root", str(tmp_path), "--init"]) == 0
    capsys.readouterr()
    assert per_file(tmp_path, capsys, "lib/old.py") == (0, ["PER_FILE=pass"])
    write(tmp_path, "lib/old.py", py_function("big", 10))  # grew past its own baseline entry
    code, out = per_file(tmp_path, capsys, "lib/old.py")
    assert code == run_ratchets.EXIT_FAIL and "big() is 10 lines" in out[0]


def test_a_new_file_in_a_full_folder_fails(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for n in range(20):
        write(repo, f"lib/m{n}.py", "X = 1\n", track=n != 19)
    assert per_file(repo, capsys, "src/other.py") == (0, ["PER_FILE=pass"]), "a folder with no edited file is not judged"
    code, out = per_file(repo, capsys, "lib/m19.py")
    assert code == run_ratchets.EXIT_FAIL
    assert out[0].startswith("lib/m19.py:1 structure:entries lib/ shows 21 entries (limit 20)")


@pytest.mark.parametrize(("text", "rule"), [
    pytest.param("X = 1  # see #123\n", "comment", id="comment"),
    pytest.param("print('hi')\n", "conventions:logging-not-print", id="conventions"),
    pytest.param("import os\n", "static:unused", id="static-ruff"),
    pytest.param("# the gizmo panel opens\n", "glossary:avoided-word", id="glossary"),
])
def test_each_stage_reports_a_new_hit(repo: Path, capsys: pytest.CaptureFixture[str], text: str, rule: str) -> None:
    write(repo, "src/edited.py", text, track=False)
    code, out = per_file(repo, capsys, "src/edited.py")
    assert code == run_ratchets.EXIT_FAIL, out
    assert any(line.startswith(f"src/edited.py:1 {rule} ") for line in out), out


def test_a_missing_baseline_is_unknown_not_pass(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (repo / ".ratchets" / "comment.json").unlink()
    code, out = per_file(repo, capsys, "lib/clean.py")
    assert code == run_ratchets.EXIT_NOT_CONFIRMED
    assert out[-1] == "PER_FILE=unknown"
    assert any(line.startswith("unknown: comment: baseline .ratchets/comment.json is missing") for line in out)


def test_a_file_outside_the_repo_is_noted_and_not_checked(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, capsys: pytest.CaptureFixture[str],
) -> None:
    elsewhere = tmp_path_factory.mktemp("elsewhere") / "x.py"
    elsewhere.write_text("print('hi')\n", encoding="utf-8")
    code = run_ratchets.main(["--root", str(repo), "--files", str(elsewhere)])
    out = capsys.readouterr().out.splitlines()
    assert code == 0 and out[-1] == "PER_FILE=pass" and "is outside" in out[0]


def test_an_unusable_fleet_toml_is_unknown(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / ".fleet.toml").write_text("not = [valid\n", encoding="utf-8")
    code, out = per_file(tmp_path, capsys, "x.py")
    assert code == run_ratchets.EXIT_CONFIG and out[-1] == "PER_FILE=unknown"


def test_files_and_tests_are_separate_modes() -> None:
    with pytest.raises(SystemExit):
        run_ratchets.main(["--files", "a.py", "--tests", "pytest"])
