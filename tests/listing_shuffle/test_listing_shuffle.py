"""The listing shuffle makes a sorted-order assumption fail, reproducibly, and only while a test body runs.

Two halves: the patch itself (every wrapped call comes back unsorted and the real functions return
afterwards) and the plugin around it (opt-in, seed in the header and on a failing test, replay, switches),
the second driven through a nested pytest run so the hooks themselves are exercised.
"""

from __future__ import annotations

import glob
import os
import pathlib
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.listing_shuffle import _listing_shuffle as ls

pytest_plugins = ["pytester"]

NAMES = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"]


def _make_dir(root: Path, names: list[str] = NAMES) -> Path:
    for name in names:
        (root / name).write_text("", encoding="utf-8")
    return root


def _walk_names(root: Path) -> list[str]:
    return [name for _, _, files in os.walk(root) for name in files]


# Each listing call, reduced to the names it returned in the order it returned them.
CALLS: dict[str, Callable[[Path], list[str]]] = {
    "os.listdir": lambda d: os.listdir(d),
    "os.scandir": lambda d: [e.name for e in os.scandir(d)],
    "os.scandir-with": lambda d: [e.name for e in _scandir_with(d)],
    "os.walk": _walk_names,
    "Path.iterdir": lambda d: [p.name for p in d.iterdir()],
    "Path.glob": lambda d: [p.name for p in d.glob("*")],
    "Path.rglob": lambda d: [p.name for p in d.rglob("*")],
    "glob.glob": lambda d: [os.path.basename(p) for p in glob.glob(str(d / "*"))],
    "glob.iglob": lambda d: [os.path.basename(p) for p in glob.iglob(str(d / "*"))],
}


def _scandir_with(d: Path) -> list[os.DirEntry[str]]:
    with os.scandir(d) as it:
        return list(it)


@pytest.mark.parametrize("call", sorted(CALLS))
@pytest.mark.parametrize("seed", [0, 1, 7, 2024])
def test_a_sorted_order_assumption_fails_with_the_shuffle_on(tmp_path: Path, call: str, seed: int) -> None:
    _make_dir(tmp_path)
    with ls.shuffled_listings(seed):
        names = CALLS[call](tmp_path)
    assert sorted(names) == sorted(NAMES)  # nothing lost, nothing added
    assert names != sorted(NAMES)


@pytest.mark.parametrize("call", sorted(CALLS))
def test_the_real_functions_are_back_and_untouched_with_it_off(tmp_path: Path, call: str) -> None:
    _make_dir(tmp_path)
    real = (os.listdir, os.scandir, glob.glob, glob.iglob, pathlib.Path.iterdir, pathlib.Path.glob, pathlib.Path.rglob)
    already_shuffled = any(getattr(fn, ls.MARKER, False) for fn in real)  # this suite may itself run under the plugin
    with ls.shuffled_listings(3):
        assert getattr(os.listdir, ls.MARKER, False)
        assert getattr(pathlib.Path.iterdir, ls.MARKER, False)
    assert (
        os.listdir,
        os.scandir,
        glob.glob,
        glob.iglob,
        pathlib.Path.iterdir,
        pathlib.Path.glob,
        pathlib.Path.rglob,
    ) == real
    assert any(getattr(fn, ls.MARKER, False) for fn in real) is already_shuffled
    assert sorted(CALLS[call](tmp_path)) == sorted(NAMES)


def test_the_real_functions_come_back_when_the_block_raises(tmp_path: Path) -> None:
    before = os.listdir
    with pytest.raises(RuntimeError), ls.shuffled_listings(1):
        raise RuntimeError("boom")
    assert os.listdir is before


def test_the_same_names_give_the_same_order_in_any_folder_and_any_call(tmp_path: Path) -> None:
    first, second = tmp_path / "one", tmp_path / "two"
    first.mkdir()
    second.mkdir()
    _make_dir(first)
    _make_dir(second)
    with ls.shuffled_listings(11):
        a, b = os.listdir(first), os.listdir(second)
        via_path = [p.name for p in first.iterdir()]
        again = os.listdir(first)
    assert a == b == via_path == again


def test_a_different_seed_gives_a_different_order_somewhere(tmp_path: Path) -> None:
    _make_dir(tmp_path)
    orders = set()
    for seed in range(8):
        with ls.shuffled_listings(seed):
            orders.add(tuple(os.listdir(tmp_path)))
    assert len(orders) > 1


@pytest.mark.parametrize("seed", range(200))
def test_shuffled_order_is_never_sorted_for_two_or_more_entries(seed: int) -> None:
    for count in (2, 3, 5):
        names = NAMES[:count]
        assert ls.shuffled_order(names, seed) != sorted(names)
        assert sorted(ls.shuffled_order(names, seed)) == sorted(names)


@pytest.mark.parametrize("names", [[], ["only"]])
def test_fewer_than_two_entries_are_left_alone(names: list[str]) -> None:
    assert ls.shuffled_order(names, 5) == names


def test_bytes_listings_are_shuffled_too(tmp_path: Path) -> None:
    _make_dir(tmp_path)
    with ls.shuffled_listings(4):
        names = os.listdir(os.fsencode(tmp_path))
    assert names != sorted(names)
    assert all(isinstance(name, bytes) for name in names)


def test_a_nested_listing_inside_a_walk_keeps_every_file(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    _make_dir(tmp_path)
    _make_dir(tmp_path / "sub", ["x", "y", "z"])
    with ls.shuffled_listings(9):
        found = sorted(
            os.path.relpath(os.path.join(root, f), tmp_path) for root, _, files in os.walk(tmp_path) for f in files
        )
    assert found == sorted([*NAMES, *(os.path.join("sub", n) for n in "xyz")])


# --- the plugin: opt-in, header, failing-test section, replay, switches ------------------------------------

ASSUMES_SORTED = """
import os


def test_assumes_sorted(tmp_path):
    for name in "abcdef":
        (tmp_path / name).write_text("")
    assert os.listdir(tmp_path) == sorted(os.listdir(tmp_path))
"""

# `OUTER` is whether the suite running this file is itself under the shuffle (the scaffold can run that way),
# in which case the nested run starts from the outer wrapper rather than the real function.
SEES_REAL_FUNCTIONS = """
import os


def test_sees_real_functions():
    assert getattr(os.listdir, "_listing_shuffle_wrapper", False) is OUTER
"""

SEES_SHUFFLE_ONLY_IN_THE_BODY = """
import os
import pytest


@pytest.fixture
def setup_saw(request):
    request.config.setup_saw = getattr(os.listdir, "_listing_shuffle_wrapper", False)
    yield
    request.config.teardown_saw = getattr(os.listdir, "_listing_shuffle_wrapper", False)


def test_body(setup_saw, request):
    assert getattr(os.listdir, "_listing_shuffle_wrapper", False)
    assert request.config.setup_saw is OUTER


def test_after(request):
    assert request.config.teardown_saw is OUTER
"""


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.delenv(ls.SWITCH_ENV, raising=False)
    monkeypatch.delenv(ls.SEED_ENV, raising=False)
    return monkeypatch


def _project(pytester: pytest.Pytester, source: str, fleet_toml: str | None) -> None:
    pytester.makeini("[pytest]\n")
    outer = bool(getattr(os.listdir, ls.MARKER, False))
    pytester.makepyfile(test_probe=source.replace("OUTER", repr(outer)))
    if fleet_toml is not None:
        (pytester.path / ".fleet.toml").write_text(fleet_toml, encoding="utf-8")


def _run(pytester: pytest.Pytester) -> pytest.RunResult:
    return pytester.runpytest_inprocess(
        "-p", "tests.listing_shuffle._listing_shuffle", "-p", "no:cacheprovider", "-p", "no:playwright"
    )


OPTED_IN = "[other]\nenabled = false\n\n[listing_shuffle]\nenabled = true  # on\n"


def test_opted_in_repo_fails_a_sorted_assumption_and_names_the_seed(
    pytester: pytest.Pytester, clean_env: pytest.MonkeyPatch
) -> None:
    clean_env.setenv(ls.SEED_ENV, "1234")
    _project(pytester, ASSUMES_SORTED, OPTED_IN)
    result = _run(pytester)
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "listing shuffle: on, seed=1234 (replay with LISTING_SHUFFLE_SEED=1234)",
            "*listing shuffle*",
            "*replay with LISTING_SHUFFLE_SEED=1234*",
        ]
    )


def test_the_seed_is_random_and_printed_when_none_is_given(
    pytester: pytest.Pytester, clean_env: pytest.MonkeyPatch
) -> None:
    _project(pytester, ASSUMES_SORTED, OPTED_IN)
    result = _run(pytester)
    result.assert_outcomes(failed=1)
    result.stdout.re_match_lines([r"listing shuffle: on, seed=\d+ \(replay with LISTING_SHUFFLE_SEED=\d+\)"])


@pytest.mark.parametrize(
    "fleet_toml",
    [None, "[listing_shuffle]\nenabled = false\n", "[listing_shuffle]\n", "[other]\nenabled = true\n"],
    ids=["no-file", "disabled", "no-key", "other-table"],
)
def test_a_repo_that_did_not_opt_in_is_left_alone(
    pytester: pytest.Pytester, clean_env: pytest.MonkeyPatch, fleet_toml: str | None
) -> None:
    _project(pytester, SEES_REAL_FUNCTIONS, fleet_toml)
    result = _run(pytester)
    result.assert_outcomes(passed=1)
    assert "listing shuffle" not in result.stdout.str()


def test_the_kill_switch_beats_the_opt_in(pytester: pytest.Pytester, clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv(ls.SWITCH_ENV, "0")
    _project(pytester, SEES_REAL_FUNCTIONS, OPTED_IN)
    result = _run(pytester)
    result.assert_outcomes(passed=1)
    assert "listing shuffle" not in result.stdout.str()


def test_the_force_on_switch_works_without_an_opt_in(pytester: pytest.Pytester, clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv(ls.SWITCH_ENV, "1")
    _project(pytester, ASSUMES_SORTED, None)
    result = _run(pytester)
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["listing shuffle: on, seed=*"])


def test_listings_are_shuffled_only_in_the_test_body(pytester: pytest.Pytester, clean_env: pytest.MonkeyPatch) -> None:
    _project(pytester, SEES_SHUFFLE_ONLY_IN_THE_BODY, OPTED_IN)
    result = _run(pytester)
    result.assert_outcomes(passed=2)


def test_an_unreadable_opt_in_is_a_usage_error_never_off(
    pytester: pytest.Pytester, clean_env: pytest.MonkeyPatch
) -> None:
    _project(pytester, SEES_REAL_FUNCTIONS, "[listing_shuffle\nenabled = true\n")
    result = _run(pytester)
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert "cannot parse" in result.stderr.str()


def test_a_seed_that_is_not_a_number_is_a_usage_error(pytester: pytest.Pytester, clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv(ls.SEED_ENV, "abc")
    _project(pytester, SEES_REAL_FUNCTIONS, OPTED_IN)
    result = _run(pytester)
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert "not an integer" in result.stderr.str()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[listing_shuffle]\nenabled = true\n", True),
        ("[listing_shuffle]\nenabled = false\n", False),
        ("[a]\nenabled = true\n[listing_shuffle]\nx = 1\n", False),
        ("[listing_shuffle]\nenabled = true # on\n[b]\nenabled = false\n", True),
        ("[b]\nenabled = true\n", False),
        ("", False),
    ],
)
def test_the_line_reader_matches_tomllib_for_an_interpreter_without_it(text: str, expected: bool) -> None:
    assert ls._enabled_by_lines(text) is expected
