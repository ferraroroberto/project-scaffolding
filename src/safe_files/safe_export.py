"""CSV and spreadsheet cells that a spreadsheet program shows as text, never runs as a formula.

Excel, LibreOffice and Google Sheets run a cell that starts with `=`, `+`, `-` or `@` as a formula, also one
read from a CSV file. Text somebody else wrote (a name, a mail subject, a comment) can so read other cells or
open a link on the PC of whoever opens the export. `safe_cell` puts an apostrophe in front of such text, which
is how a spreadsheet marks a cell as text; the others apply it at the write:

- `safe_csv_writer` and `safe_dict_writer` stand in for `csv.writer` and `csv.DictWriter`, header included;
- `safe_row` is for a worksheet's `append`;
- `safe_frame` is for a pandas frame's `to_csv` and `to_excel`, column and index labels included.

Numbers, booleans, dates and empty cells keep their type, so `-5` stays a number that adds up while the text
`"-5"` becomes text. The apostrophe is part of the value: a program that reads the file back sees it, so use
these for files a person opens, not for a file format between programs.

Reference: docs/ratchets/safety/security-ratchet.md ("Safe files"). Vendor-verbatim (manifest key
`safe_export`). Stdlib only, pandas is never imported, Python 3.9+.
"""

from __future__ import annotations

import csv
import datetime
import numbers
from collections.abc import Iterable, Sequence
from typing import Any

#: What starts a formula, with the full-width forms some locales accept, and the control characters that
#: a program drops before it looks at the next one.
_LEADS = tuple("=+-@\t\r\n＝＋－＠")
_TYPED = (numbers.Number, datetime.date, datetime.time, datetime.timedelta, type(None))


def safe_cell(value: Any) -> Any:
    """`value` as a cell: a number, boolean, date or None unchanged, anything else as text that is no formula."""
    if isinstance(value, str):
        text = str.__str__(value)  # what `csv` writes for a string enum, whatever its own `__str__` says
    elif isinstance(value, _TYPED) or type(value).__module__ == "numpy":
        return value
    else:
        text = str(value)
    # Some programs trim leading spaces before they decide what a cell is.
    return f"'{text}" if text.startswith(_LEADS) or text.lstrip().startswith(_LEADS) else text


def safe_row(row: Iterable[Any]) -> list[Any]:
    """Every value of `row` through `safe_cell`."""
    return [safe_cell(value) for value in row]


class _SafeWriter:
    """The `csv.writer` surface with every value neutralised."""

    def __init__(self, stream: Any, **fmt: Any) -> None:
        self._writer = csv.writer(stream, **fmt)  # security-exempt: the wrapped writer; every row goes through safe_row
        self.dialect = self._writer.dialect

    def writerow(self, row: Iterable[Any]) -> Any:
        return self._writer.writerow(safe_row(row))

    def writerows(self, rows: Iterable[Iterable[Any]]) -> None:
        self._writer.writerows(safe_row(row) for row in rows)


def safe_csv_writer(stream: Any, **fmt: Any) -> _SafeWriter:
    """`csv.writer(stream, **fmt)`, with every value through `safe_cell`."""
    return _SafeWriter(stream, **fmt)


def safe_dict_writer(stream: Any, fieldnames: Sequence[str], **fmt: Any) -> csv.DictWriter[str]:
    """`csv.DictWriter(stream, fieldnames, **fmt)`, with the header and every value through `safe_cell`."""
    keep = {key: fmt.pop(key) for key in ("restval", "extrasaction") if key in fmt}
    # security-exempt: the wrapped writer; its row writer is replaced on the next line
    writer: csv.DictWriter[str] = csv.DictWriter(stream, fieldnames, **keep)
    writer.writer = _SafeWriter(stream, **fmt)  # type: ignore[assignment]  # the three methods DictWriter calls
    return writer


def safe_frame(frame: Any) -> Any:
    """A copy of a pandas frame whose text cells and labels are neutralised; typed columns are left as they are."""
    def column(series: Any) -> Any:
        return series if series.dtype.kind in "biufcmM" else series.astype(object).map(safe_cell, na_action="ignore")

    return frame.apply(column).rename(columns=safe_cell, index=safe_cell).rename_axis(index=safe_cell, columns=safe_cell)
