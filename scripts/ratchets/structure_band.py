"""Near-limit band of the structure ratchet: the band's definition and its warning lines.

`scripts/structure_ratchet.py` loads this module for everything that depends on the band, the
files and functions at or above `near_limit_ratio` of their limit and not over it.

- **The ratcheted band** (`BANDS`, `SPLIT_TARGET_RATIO`, `band_low`): the ratchet keeps the count
  of files and of functions in the band shrink-only, and fails a split that lands in it.
- **The recorded counts** (`read_counts`, `record_missing`): the baseline's `band` object, and the
  rule that a baseline without one takes today's counts, so an update never fails an adopter.
- **The warning lines** (`warning_lines`): every file and function in the band, listed on
  every check. They never change the exit code. A file whose functions could not all be measured
  has an unknown function band, and is listed as unknown, never as clear.

Vendor-verbatim (manifest key `structure_band`), stdlib-only, no import of the ratchet.
"""

from __future__ import annotations

import math

#: Where a split should land: low enough that both halves start well clear of the near-limit band.
SPLIT_TARGET_RATIO = 0.75
#: Ratcheted band -> (unit counted, failure title, docs/repo-standards/repo-layout.md anchor, advice, unit measured).
BANDS = {
    "files": ("file(s)", "near-limit file", "file-size",
              "split it to about {target:,} lines, moving code into a new module beside it named for what it does",
              "lines"),
    "functions": ("function(s)", "near-limit function", "function-length",
                  "split it into named helpers of about {target:,} lines", "lines"),
}
#: Counts of a rule that no longer exists: a recorded `band` object may hold them, and they are ignored.
RETIRED_COUNTS = frozenset({"dirs"})
#: Warning-only member list, beside the `BANDS` keys: files with unmeasured functions.
WARN_ONLY = ("unknown",)


def band_low(limit: int, ratio: float) -> int:
    """The lowest count inside the band; the rounding keeps 0.9 * 100 at 90, not 91."""
    return math.ceil(round(limit * ratio, 9))


def empty_members() -> dict[str, list[str]]:
    """One empty member list per ratcheted band and per warning-only list."""
    return {key: [] for key in (*BANDS, *WARN_ONLY)}


def read_counts(band: object) -> dict[str, int] | None:
    """A baseline's `band` object, None when it has none; `ValueError` on anything else."""
    if band is None:
        return None
    if not (isinstance(band, dict) and set(band) - RETIRED_COUNTS == set(BANDS) and all(
            isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in band.values())):
        raise ValueError(f"`band` must hold a count of zero or more for {' and '.join(BANDS)}")
    return {name: band[name] for name in BANDS}


def record_missing(recorded: dict[str, int] | None, current: dict[str, int]) -> tuple[dict[str, int], str]:
    """(the counts to compare with, what the baseline does not record yet, or "").

    A band never recorded takes today's counts from `current` (keyed `band:<band>`); a recorded one stays.
    """
    if recorded is None:
        return {b: current[f"band:{b}"] for b in BANDS}, "the near-limit band"
    return dict(recorded), ""


def warning_lines(members: dict[str, list[str]], ratio: float) -> list[str]:
    """The gate's warning output: a summary line, then one line per member. Informational, never a failure."""
    files, functions, unknown = (sorted(members[key]) for key in ("files", "functions", "unknown"))
    head = (f"structure ratchet: warning band ({ratio:.0%} of a limit; reported, never failed): "
            f"{len(files)} file(s), {len(functions)} function(s)")
    if unknown:
        head += f"; function band UNKNOWN in {len(unknown)} file(s)"
    out = [head]
    out += [f"  [warning] {member}" for member in (*files, *functions)]
    out += [f"  [unknown] {member}: the end of a function was not found, so its band is unknown"
            for member in unknown]
    return out
