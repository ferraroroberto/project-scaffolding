# Listing shuffle

`tests/listing_shuffle/_listing_shuffle.py` is a pytest plugin that returns directory listings in a seeded, shuffled order while a test body runs. A test that assumes a sorted listing fails on the developer's Windows machine instead of in the Mac nightly after merge.

## Why

Windows (NTFS) returns a directory's names sorted. macOS (APFS) and most Linux file systems promise no order. Code that iterates a directory and assumes sorted output passes every Windows gate and fails only on a Mac runner, a night after it reached `main`. The fix on the code side is one `sorted(...)`; the cost is finding out late, once per occurrence. The plugin moves the finding to the Windows gate.

## What it does

While a test's call phase runs, these return their entries in a shuffled order:

| Call | Notes |
|---|---|
| `os.listdir` | str and bytes paths |
| `os.scandir` | read to the end, then reordered; `os.walk` and `os.fwalk` read through it, so they are covered |
| `pathlib.Path.iterdir`, `Path.glob`, `Path.rglob` | the result is a one-shot iterator |
| `glob.glob`, `glob.iglob` | `iglob` is no longer lazy under the shuffle |

The order is a function of the seed and the entry names alone. The same directory contents give the same order on every run, under any temp folder, and for every call (`os.listdir` and `Path.iterdir` of one directory agree). For two or more distinct entries the result is never the sorted order, so a sorted-order assumption always fails rather than failing one run in six.

It does not touch setup, teardown, collection or anything outside the test run: the real functions are put back when the test body ends, also when it raises. Code that reads a directory in a fixture is not shuffled; code under test that the body calls is.

What it cannot see: a listing read by a subprocess or a C extension, and a worker thread that outlives the test body.

## Adopting it

Register the plugin from the repo's root `tests/conftest.py`, then opt in in `.fleet.toml`:

```python
pytest_plugins = ["tests.listing_shuffle._listing_shuffle"]
```

```toml
[listing_shuffle]
enabled = true
```

Copy `tests/listing_shuffle/_listing_shuffle.py` verbatim (manifest key `listing_shuffle`); `/propagate-vendored listing_shuffle` carries later changes. The self-test next to it, `test_listing_shuffle.py`, is the scaffold's own proof and is not vendored.

`_listing_shuffle.py` is stdlib plus pytest and runs on Python 3.9. On an interpreter without `tomllib` it reads the one `enabled` key from the file's lines.

## Reading a failure

The pytest header shows `listing shuffle: on, seed=<n> (replay with LISTING_SHUFFLE_SEED=<n>)`, and every failing test carries a `listing shuffle` section with the same replay line. Rerun with the variable set to get the same orders:

```
$env:LISTING_SHUFFLE_SEED = 1234; & .\.venv\Scripts\python.exe -m pytest tests/test_scan.py
```

The fix is in the code under test: sort the listing where order matters (`sorted(os.listdir(d))`, `sorted(path.iterdir())`), or compare as a set where it does not.

## Switches

| Setting | Effect |
|---|---|
| `[listing_shuffle] enabled = true` in `.fleet.toml` | the repo opts in |
| `LISTING_SHUFFLE=0` | off for this run, to compare with the real order |
| `LISTING_SHUFFLE=1` | on for this run in a repo that has not opted in |
| `LISTING_SHUFFLE_SEED=<n>` | replay a seed; a value that is not an integer is a usage error |

A `.fleet.toml` that exists but cannot be read or parsed is a usage error that stops the run. An opt-in that cannot be established is never treated as "off".

## Using the patch directly

`shuffled_listings(seed)` is the same patch as a context manager, for a test that proves one function's order handling:

```python
with shuffled_listings(7):
    assert load_all(folder) == load_all_sorted(folder)
```

`shuffled_order(items, seed)` returns the reordered list for any sequence of names, paths or `DirEntry` objects.

## Proof

`tests/listing_shuffle/test_listing_shuffle.py` holds the proof. Every wrapped call comes back unsorted with the shuffle on; the real functions are back, identical, afterwards and after a raise; the order is the same across folders and calls; and a nested pytest run exercises the plugin: the header and failure section carry the seed, a repo that did not opt in is untouched, the kill switch wins, a seed replays, and an unreadable `.fleet.toml` stops the run.
