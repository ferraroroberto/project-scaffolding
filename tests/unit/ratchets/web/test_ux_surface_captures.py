"""Tests for the reader of the names e2e tests give the surfaces they open.

The first group is the `SURF-01` list of three fleet apps, one fixture per
shape: surfaces a design-review walk opened with no matching `data-surface`,
which the HTML and JS readers could not see. The two shapes no static reader
can catch are pinned as such, so the doc's limits stay true.
"""

from __future__ import annotations

import pytest

from scripts.ratchets import ux_surface_ratchet as us

IMPORT = "from tests.e2e._surface import surface\n"
IDS = {"history.take-menu", "record.pane", "search.pane", "settings.agent", "settings.life-os-calendars",
       "settings.display", "strip.filter-sheet", "lifeos.sources", "today.detail-split", "home.empty"}


def opened(body: str) -> tuple[list[str], int]:
    """(`rule: name` of every hit, how many names are computed) for one test file."""
    hits, computed = us.scan_captures(IMPORT + body, "tests/e2e/test_x.py", IDS)
    return [f"{h.rule}:{h.line} {h.message.split('`')[1]}" for h in hits], computed


@pytest.mark.parametrize(
    ("body", "names"),
    [
        pytest.param("surface(page, 'record.mic-silent')\n", ["record.mic-silent"], id="state-set-at-run-time"),
        pytest.param("surface(page, 'record.start-failure')\n", ["record.start-failure"], id="failure-state"),
        pytest.param("surface(page, 'history.take-menu-phone')\n", ["history.take-menu-phone"], id="phone-variant"),
        pytest.param("surface(page, 'strip.filter-sheet-issues-off')\n", ["strip.filter-sheet-issues-off"],
                     id="variant-by-setting"),
        pytest.param("surface(page, 'history.digest-summary')\n", ["history.digest-summary"], id="js-built-block"),
        pytest.param("def test_a(page):\n    for a in ('claude', 'codex'):\n        surface(page, f'settings.agent-{a}')\n",
                     ["settings.agent-claude", "settings.agent-codex"], id="one-sheet-many-names"),
        pytest.param("_NAMES = {'s1': 'calendars', 's2': 'display'}\ndef test_a(page, sheet):\n"
                     "    surface(page, f'settings.{_NAMES[sheet]}')\n", ["settings.calendars"], id="name-from-a-table"),
    ],
)
def test_each_surf_01_shape_a_test_opens_is_unmapped(body: str, names: list[str]) -> None:
    hits, computed = opened(body)
    assert [h.split(" ")[1] for h in hits] == names and not computed
    assert all(h.startswith("unmapped-surface:") for h in hits)


@pytest.mark.parametrize(
    ("markup", "name"),
    [
        pytest.param('<div class="lifeos-sources" data-surface="lifeos.sources"></div>', "lifeos.sources",
                     id="wrapper-the-stylesheet-gives-no-box"),
        pytest.param('<aside data-surface="today.detail-split"></aside>', "today.detail-split",
                     id="captured-while-another-surface-covers-it"),
    ],
)
def test_the_shapes_only_a_rendered_page_shows_are_not_seen(markup: str, name: str) -> None:
    """docs/ratchets/web/ux-surface-ratchet.md names both under its limits, with the reason."""
    hits, sites = us.scan_code(markup, "app/webapp/static/index.html", us.RULES)
    assert not hits and [s.id for s in sites] == [name]
    assert opened(f"surface(page, '{name}')\n") == ([], 0)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param("surface(page, name='x.y')\n", (["unmapped-surface:2 x.y"], 0), id="keyword"),
        pytest.param("surface(page, 'X Y')\n", (["invalid-surface-id:2 surface(page, 'X Y')"], 0), id="invalid-id"),
        pytest.param("surface(page, 'x.a' if phone else 'home.empty')\n", (["unmapped-surface:2 x.a"], 0),
                     id="conditional"),
        pytest.param("for tab in ('home', 'jobs'):\n    surface(page, tab + '.empty')\n",
                     (["unmapped-surface:3 jobs.empty"], 0), id="loop-and-concatenation"),
        pytest.param("for row, name in (('#a', 'x.a'), ('#b', None)):\n    surface(page, name)\n",
                     (["unmapped-surface:3 x.a"], 0), id="unpacked-table"),
        pytest.param("T = {'k': 'x.a'}\nfor k, name in T.items():\n    surface(page, name)\n",
                     (["unmapped-surface:4 x.a"], 0), id="dict-items"),
        pytest.param("def test_a(page, n):\n    surface(page, f'settings.{n}')\n", ([], 0), id="pattern-that-fits"),
        pytest.param("def test_a(page, n):\n    surface(page, f'jobs.{n}')\n",
                     (["unmapped-surface:3 jobs.{...}"], 0), id="pattern-nothing-fits"),
        pytest.param("def test_a(page, case):\n    surface(page, case.name)\n", ([], 1), id="computed-is-counted"),
        pytest.param("def show(page, name):\n    surface(page, name)\ndef test_a(page):\n    show(page, 'x.a')\n",
                     (["unmapped-surface:5 x.a"], 0), id="forwarding-helper"),
        pytest.param("def _leg(page, mark):\n    mark('x.a')\ndef test_a(page):\n"
                     "    _leg(page, lambda n: surface(page, n))\n", (["unmapped-surface:3 x.a"], 0),
                     id="lambda-passed-to-a-helper"),
        pytest.param("def _leg(page, mark):\n    mark('x.a')\ndef test_a(page):\n    mark = lambda n: surface(page, n)\n"
                     "    _leg(page, mark)\n", (["unmapped-surface:3 x.a"], 0), id="named-lambda"),
        pytest.param("from helpers import leg\ndef test_a(page):\n    leg(page, lambda n: surface(page, n))\n", ([], 1),
                     id="lambda-that-leaves-the-file"),
        pytest.param("def test_a(surface):\n    surface(1, 'x.a')\n", ([], 0), id="another-surface"),
        pytest.param("# unmapped-surface-exempt: shown for one release\nsurface(page, 'x.a')\n", ([], 0), id="exempt"),
        pytest.param("# unmapped-surface-exempt\nsurface(page, 'x.a')\n", (["unmapped-surface:3 x.a"], 0),
                     id="bare-marker"),
    ],
)
def test_a_name_is_read_where_it_is_stated(body: str, expected: tuple[list[str], int]) -> None:
    assert opened(body) == expected


def test_the_hook_file_and_tests_outside_the_captures_globs_are_not_read() -> None:
    cfg = us.Config()
    assert us.is_capture_file("tests/e2e/jobs/test_a.py", cfg)
    assert not us.is_capture_file("tests/e2e/_surface.py", cfg)
    assert not us.is_capture_file("tests/unit/test_a.py", cfg)
    assert us.is_capture_file("web_tests/test_a.py", us.Config(captures=("web_tests/**",)))
