"""Text that starts a formula leaves an export as text; numbers, booleans and dates leave it typed."""

from __future__ import annotations

import csv
import datetime
import enum
import io
from decimal import Decimal

import pandas as pd
import pytest

from src.safe_files.safe_export import safe_cell, safe_csv_writer, safe_dict_writer, safe_frame, safe_row

FORMULA = '=HYPERLINK("https://example.invalid","open")'


class Label(str, enum.Enum):  # noqa: UP042 -- a `StrEnum` would write itself; this one's `str()` hides its value
    BAD = "=1+1"


@pytest.mark.parametrize("text", [FORMULA, "+1", "-1", "@SUM(A1)", "\t=1", "\r=1", "\n=1", "  =1", "\u00a0=1", "＝1", Label.BAD])
def test_formula_text_is_neutralised(text: str) -> None:
    cell = safe_cell(text)
    assert cell == f"'{str.__str__(text)}" and type(cell) is str


@pytest.mark.parametrize("value", [-5, -1.5, True, None, Decimal("-2.50"), datetime.date(2026, 1, 2), datetime.datetime(2026, 1, 2)])
def test_typed_values_are_the_same_object(value: object) -> None:
    assert safe_cell(value) is value


def test_plain_text_is_unchanged_and_other_objects_are_judged_by_their_text() -> None:
    class Odd:
        def __str__(self) -> str:
            return "=1"

    assert safe_row(["a=b", "", "'=1", Odd()]) == ["a=b", "", "'=1", "'=1"]


def test_the_csv_writers_neutralise_the_header_and_every_row() -> None:
    plain, keyed = io.StringIO(), io.StringIO()
    writer = safe_csv_writer(plain, delimiter=";", lineterminator="\n")
    writer.writerow(["=h", 1])
    writer.writerows([[FORMULA, -5]])
    assert list(csv.reader(io.StringIO(plain.getvalue()), delimiter=";")) == [["'=h", "1"], [f"'{FORMULA}", "-5"]]
    rows = safe_dict_writer(keyed, ["=h", "n"], restval="=r", extrasaction="ignore", lineterminator="\n")
    rows.writeheader()
    rows.writerow({"=h": "@x", "n": -5, "more": 1})
    rows.writerows([{"n": True}])
    assert keyed.getvalue() == "'=h,n\n'@x,-5\n'=r,True\n"


def test_a_frame_keeps_its_number_types_and_loses_its_formulas() -> None:
    frame = pd.DataFrame({"=name": [FORMULA, None], "n": [-1, 2], "ok": [True, False], "mixed": ["-x", -3]},
                         index=pd.Index(["=i", "j"], name="@label"))
    safe = safe_frame(frame)
    assert [safe[c].dtype for c in ("n", "ok")] == [frame[c].dtype for c in ("n", "ok")]
    assert safe["mixed"].tolist() == ["'-x", -3]
    out = safe.to_csv(lineterminator="\n")
    assert out.splitlines()[0] == "'@label,'=name,n,ok,mixed"
    assert out.splitlines()[2] == "j,,2,False,-3" and out.splitlines()[1].startswith("'=i,\"'=HYPERLINK")
    assert frame.columns[0] == "=name", "the caller's frame is not changed"
