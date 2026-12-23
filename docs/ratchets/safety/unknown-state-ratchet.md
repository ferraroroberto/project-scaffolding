# Unknown state ratchet

`scripts/unknown_state_ratchet.py` is a baseline-and-ratchet stage of the gate. It holds the rule that a check which could not establish a fact reports that as its own state: a read that failed never returns the empty value a successful read that found nothing returns.

## Why

A listener scan, a `netstat` read, a session list or a status query that fails and returns `[]`, `{}`, `""` or `0` hands its caller "nothing is listening", "no sessions" or "nothing changed". The caller cannot tell that from a real empty result, so it acts on a fact nobody established: it reports a port free, a session gone or a tree clean. The rule already stands in the global instructions ("a check that can fail to establish a fact must report unknown"), and the same bug still reached several repos in one week through these exact shapes. The ratchet catches the two shapes mechanically.

The fix is a distinct unknown state the caller has to handle:

- `None` (`list[str] | None`), when callers already branch on it;
- a raised error, when the caller should stop;
- a result that carries a status (`ScanResult(status="unknown", rows=[])`), when the caller needs both.

## The rules

An **empty value** is an empty list, dict, tuple, string or bytes literal, `0`, `0.0`, a no-argument `list()`, `dict()`, `set()`, `tuple()` or `frozenset()`, or a tuple made only of those (`return [], 0`). `None` and `False` are not empty values here: `None` is the unknown state the rule asks for, and a `False` predicate is left to review.

### `except-empty`

A `return` of an empty value anywhere inside an `except` handler of a function (nested `if`, `for` and `with` included; a function or class defined inside the handler is judged on its own).

### `exit-empty`

A `return` of an empty value in the branch a subprocess's non-zero exit takes: the body of `if proc.returncode != 0:`, `if proc.returncode:`, `if proc.returncode > 0:`, `if 0 != proc.returncode:` or an `or` that contains one of them, and the `else` of `if proc.returncode == 0:`. Any attribute named `returncode` counts.

### `bare-exempt`

An `except-empty-exempt` or `exit-empty-exempt` marker with no reason. It exempts nothing and is itself a hit, counted per file.

### What is not a hit

An empty return anywhere else is the real result of a read that worked, and never counts:

```python
def listeners() -> list[str] | None:
    try:
        out = subprocess.check_output(["netstat", "-ano"], text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None                      # unknown: the scan did not run
    rows = [line for line in out.splitlines() if "LISTENING" in line]
    if not rows:
        return []                        # the scan ran and found nothing
    return rows
```

## Exempting one hit

Some empty returns from a handler are the real answer: `except FileNotFoundError: return []` where a missing file means "no entries yet" by design. Mark the hit with `# <rule>-exempt: <reason>` on the return's lines, in the comment block right above it, on the `except` or `if` line, or in the comment block right above that line:

```python
    except FileNotFoundError:
        # except-empty-exempt: no history file yet means no history, by design
        return []
```

A marker for the other rule does not exempt. Every exemption is printed on every run.

## Scope

Tracked and untracked-but-not-ignored `.py` files, from `git ls-files`, matching `include` (default `**/*.py`) and not `exclude` (default `tests/**`: tests stub failures on purpose). A vendor-verbatim copy listed in `[vendored]` is never scanned: its hits belong to the publisher, which runs this ratchet over its own source. Hits are counted per rule, file and qualified function name (`Class.method.inner`), never per line, so an edit above a hit does not churn the baseline.

## What is not checked

- An empty value assigned in the handler and returned later (`rows = []` then `return rows` after the `try`).
- A failure reported as `False`, or an empty value yielded, logged or stored instead of returned.
- Other exit signals than `returncode` (an HTTP status, an `ok` flag): review and the weekly audit cover those.

## Exit codes

| Exit | Meaning |
|---|---|
| 0 | Pass, or not enabled |
| 1 | A count rose above the baseline, the baseline is missing, or `--update-baseline` was refused |
| 2 | Bad configuration, baseline or arguments |
| 3 | **Not confirmed**: `git` cannot list the tree, or a scanned file cannot be read or does not parse. A failure, never a pass |

## The baseline file

`.ratchets/unknown-state.json`: `{"version": 1, "entries": [{"key": "<rule>: <path>::<function>", "count": N}]}`, sorted, one entry per line. It only shrinks on its own.

## Modes

- (no flag): check, what the gate runs.
- `--init`: write the first baseline; never overwrites.
- `--update-baseline`: lower or drop fixed entries; refuses while anything rose.
- `--update-baseline --allow-additions`: also raise or add entries; shows in review.

## Adopting it (opt-in per repo)

Vendor `scripts/unknown_state_ratchet.py` and its sibling `scripts/ratchet_baseline.py` byte for byte (manifest keys `unknown_state_ratchet` and `ratchet_baseline`), then:

```toml
[unknown_state_ratchet]
enabled = true
```

Run `python scripts/unknown_state_ratchet.py --init`, review the baseline (each entry is a function that may be lying to its caller), commit it, and add the stage to the gate after the glossary ratchet. `scripts/tools/adopt_ratchets.py --ratchets unknown_state` does these steps.

## Tests

`tests/ratchets/unknown_state/test_unknown_state_ratchet.py`: every empty value, the unknown states that pass, each non-zero exit form, nested scopes, exemptions and bare markers, and the CLI's init, rise, shrink, not-enabled, unparseable and config-error paths.
