"""No test or script creates a repository with `git init -b`.

The flag (and `--initial-branch`) needs Git 2.28, so on an older install the test or ratchet that
uses it cannot run. Tests call `tests._git_repo.init_repo`; a script runs `git init` and then
`git symbolic-ref HEAD refs/heads/main`.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCANNED_DIRS = ("app", "src", "scripts", "tests")

#: `-b`, a bundle ending in it (`-qb`), or the long spelling.
_FLAG = re.compile(r"-[a-zA-Z]*b|--initial-branch(=.*)?")
#: The same call written as one command line.
_COMMAND = re.compile(r"\bgit\b[^\n;&|]*?\binit\b[^\n;&|]*?\s(-[a-zA-Z]*b|--initial-branch)(?![\w-])")


def offending_lines(source: str) -> list[int]:
    """Lines where `source` passes a branch flag to `git init`, as arguments or as a command string."""
    found: set[int] = set()
    nodes = list(ast.walk(ast.parse(source)))
    # A string standing alone is a docstring, which may name the flag.
    prose = {id(n.value) for n in nodes if isinstance(n, ast.Expr)}
    for node in nodes:
        if isinstance(node, ast.Call | ast.List | ast.Tuple):
            items = node.args if isinstance(node, ast.Call) else node.elts
            words = [i.value for i in items if isinstance(i, ast.Constant) and isinstance(i.value, str)]
            if "init" in words and any(_FLAG.fullmatch(w) for w in words[words.index("init") + 1:]):
                found.add(node.lineno)
        elif (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose
              and _COMMAND.search(node.value)):
            found.add(node.lineno)
    return sorted(found)


def test_no_python_file_creates_a_repository_with_a_branch_flag() -> None:
    this_file = Path(__file__).resolve()
    files = [p for d in SCANNED_DIRS for p in (REPO_ROOT / d).rglob("*.py") if p != this_file]
    assert files, "the scan read no files"
    hits = [f"{p.relative_to(REPO_ROOT).as_posix()}:{line}"
            for p in files for line in offending_lines(p.read_text(encoding="utf-8-sig"))]
    assert not hits, "use tests._git_repo.init_repo (`git init -b` needs Git 2.28):\n" + "\n".join(sorted(hits))


@pytest.mark.parametrize("source", [
    'git(root, "init", "-q", "-b", "main")',
    'run(["git", "init", "-qb", "main", str(path)])',
    'git(seed, "init", "--initial-branch=main")',
    'run("git init --bare -b main origin.git", shell=True)',
])
def test_every_spelling_of_the_flag_is_found(source: str) -> None:
    assert offending_lines(source) == [1]


@pytest.mark.parametrize("source", [
    'git(root, "init", "-q")',
    'git(root, "checkout", "-q", "-b", "main")',
    'run("git init -q && git checkout -b main", shell=True)',
    '"""Two steps because `git init -b` needs Git 2.28."""',
])
def test_a_plain_init_and_a_branch_checkout_pass(source: str) -> None:
    assert offending_lines(source) == []
