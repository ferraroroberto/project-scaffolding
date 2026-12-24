"""The vendored data structure view, driven under Node: states, Mermaid text and diagram geometry.

`_data_structure_probe.mjs` loads the real modules against a stubbed `document` and
scripted answers. Node is part of the gate's toolchain, so its absence fails here.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from itertools import combinations, pairwise
from pathlib import Path
from typing import Any

import pytest

from src.no_window import NO_WINDOW

REPO_ROOT = Path(__file__).resolve().parents[2]
FOLDER = REPO_ROOT / "app" / "webapp" / "static" / "_vendored" / "data" / "data-structure"
PROBE = Path(__file__).resolve().parent / "_data_structure_probe.mjs"


@pytest.fixture(scope="module")
def probe() -> dict[str, Any]:
    node = shutil.which("node")
    assert node, "node is required to run the data structure view test"
    done = subprocess.run(
        [node, str(PROBE), str(FOLDER)],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
        creationflags=NO_WINDOW, check=False,
    )
    assert done.returncode == 0, done.stderr
    result: dict[str, Any] = json.loads(done.stdout)
    return result


def test_a_read_database_says_how_many_tables_it_has(probe: dict[str, Any]) -> None:
    views = probe["views"]
    assert (views["ok"]["word"], views["one"]["word"], views["empty"]["word"]) == ("4 tables", "1 table", "0 tables")
    assert views["empty"]["state"] == "ok" and "no tables" in views["empty"]["note"]


@pytest.mark.parametrize("name", ["halfAnswer", "newState", "newReason", "missing", "nothing"])
def test_anything_but_a_complete_answer_is_unknown_with_a_reason(probe: dict[str, Any], name: str) -> None:
    view = probe["views"][name]
    assert (view["state"], view["word"], view["model"]) == ("unknown", "Unknown", False)
    assert view["note"]


def test_unknown_reasons_have_their_own_words(probe: dict[str, Any]) -> None:
    views = probe["views"]
    assert len({views[name]["note"] for name in ("missing", "nothing", "newReason")}) == 3


@pytest.mark.parametrize("name", ["failsFirst", "throwsAtOnce", "emptyAnswer", "notAnAnswer", "late"])
def test_an_answer_that_was_not_read_shows_an_unknown_row(probe: dict[str, Any], name: str) -> None:
    (step,) = probe["scenarios"][name]
    assert step["after"] == [{
        "label": "Database", "word": "Unknown", "state": "unknown", "disabled": False,
        "track": "settings.data-structure",
    }]


def test_the_last_answer_is_not_repeated_while_the_next_read_runs(probe: dict[str, Any]) -> None:
    good, failed = probe["scenarios"]["failsAfterGood"]
    assert (good["after"][0]["label"], good["after"][0]["word"]) == ("Shop", "4 tables")
    assert (failed["during"][0]["word"], failed["during"][0]["disabled"]) == ("Checking…", True)
    assert (failed["after"][0]["label"], failed["after"][0]["word"]) == ("Shop", "Unknown")
    assert good["same"] and failed["same"]


def test_mermaid_names_inferred_links_and_keeps_to_its_alphabet(probe: dict[str, Any]) -> None:
    assert probe["mermaid"] == (
        'erDiagram\n'
        '  "users" {\n'
        '    INTEGER id PK\n'
        '  }\n'
        '  "odd _name_" {\n'
        '    any id PK\n'
        '    VARCHAR_20_ x2nd_col\n'
        '    INTEGER user_id FK\n'
        '  }\n'
        '  "profiles" {\n'
        '    INTEGER user PK, FK\n'
        '  }\n'
        '  "alone" {\n'
        '    TEXT v\n'
        '  }\n'
        '  "nowhere"\n'
        '  "users" |o..o{ "odd _name_" : "inferred user_id"\n'
        '  "users" ||--o| "profiles" : "user"\n'
        '  "nowhere" ||--o{ "odd _name_" : "gone"\n'
    )


def test_mermaid_of_one_table_holds_only_its_direct_links(probe: dict[str, Any]) -> None:
    focused = probe["focused"]
    assert '"users" ||--o| "profiles"' in focused
    assert "odd" not in focused and "alone" not in focused and "nowhere" not in focused


def _layouts(probe: dict[str, Any], kind: str) -> list[tuple[str, dict[str, Any]]]:
    found = [(name, layout) for name, layout in probe["layouts"].items() if name.startswith(kind)]
    assert len(found) == 6
    return found


def _overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return bool(
        a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]
    )


def _crosses(start: list[float], end: list[float], box: dict[str, Any]) -> bool:
    left, right = sorted((start[0], end[0]))
    top, bottom = sorted((start[1], end[1]))
    return bool(
        left < box["x"] + box["w"] and right > box["x"] and top < box["y"] + box["h"] and bottom > box["y"]
    )


@pytest.mark.parametrize("kind", ["all", "focus"])
def test_a_layout_fits_its_width_and_no_box_or_line_runs_through_a_box(probe: dict[str, Any], kind: str) -> None:
    for name, layout in _layouts(probe, kind):
        boxes = layout["boxes"]
        for box in boxes:
            assert 0 <= box["x"] and box["x"] + box["w"] <= layout["width"], (name, box)
            assert box["h"] >= 44 and box["y"] + box["h"] <= layout["height"], (name, box)
        for a, b in combinations(boxes, 2):
            assert not _overlap(a, b), (name, a, b)
        assert layout["edges"]
        for edge in layout["edges"]:
            for start, end in pairwise(edge["points"]):
                assert start[0] == end[0] or start[1] == end[1], (name, edge)
                assert all(0 <= x <= layout["width"] for x, _ in (start, end)), (name, edge)
                assert not any(_crosses(start, end, box) for box in boxes), (name, edge)


def test_the_whole_diagram_holds_every_table_once_and_every_link(probe: dict[str, Any]) -> None:
    for name, layout in _layouts(probe, "all"):
        assert sorted(box["name"] for box in layout["boxes"]) == sorted(f"table_{i}" for i in range(24)), name
        assert len(layout["edges"]) == 30, name


def test_a_focused_table_stands_between_what_it_points_to_and_what_points_at_it(probe: dict[str, Any]) -> None:
    for name, layout in _layouts(probe, "focus"):
        top = {box["name"]: box["y"] for box in layout["boxes"] if box["name"] in ("table_0", "table_5")}
        parents = [box["y"] for box in layout["boxes"] if box["name"] == "table_7"]
        # table_5 points at it; table_7 does too, and is pointed to, so it stands on both sides.
        assert top["table_0"] < top["table_5"], name
        assert min(parents) < top["table_0"] < max(parents), name
        assert {box["name"] for box in layout["boxes"] if box.get("focus")} == {"table_0"}, name


def test_a_database_with_no_table_has_no_diagram(probe: dict[str, Any]) -> None:
    assert probe["layouts"]["none"] == {"width": 316, "height": 0, "boxes": [], "edges": []}
