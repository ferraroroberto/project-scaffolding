# Test clocks: no fixed date standing in for "now"

A fixture that pins a calendar date as "a year ahead", "still valid" or "not yet due" passes on the day it is written and fails on the day that date arrives, with no code change. Nothing in the diff explains the red, so it costs a debugging session each time, and every adopter that copied the fixture fails on the same day.

## The rule

A test never lets a literal date stand in for the real clock. Every time the code under test compares against `now` is one of:

1. **Injected.** The code takes the clock as an argument (`now=`, `today=`) and the test passes a fixed instant. This is the preferred form: the literal date is then an input, never a promise about the future.
2. **Relative.** The date is built from the real clock: `now + timedelta(days=365)`, `Date.now() + 365 * 864e5`, SQL `datetime('now', '+1 year')`.
3. **Frozen.** One fixture freezes the clock at a fixed instant for the whole test, and every date in the test sits relative to that instant.

A literal date is fine when the code never compares it with the real clock: a label, a sort key, a display string, a golden file.

## Grep recipe

List every fixed date in the tests, from the current year onward (move the lower bound forward each January; earlier years were meant as the past and cannot expire):

```powershell
git grep -n -E "(datetime|date|Timestamp)\(\s*20(2[6-9]|[3-9][0-9])\s*,|[\"'`]20(2[6-9]|[3-9][0-9])-[0-9]{2}-[0-9]{2}|new Date\(\s*[\"'`]?20(2[6-9]|[3-9][0-9])|Date\.UTC\(\s*20(2[6-9]|[3-9][0-9])" -- tests test "*.test.*" "*.spec.*"
```

A date written as an epoch number expires the same way and the pattern above cannot see it. List those too, and read every one greater than the current `[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()`:

```powershell
git grep -n -w -E "[12](_?[0-9]){9}(\.[0-9]+)?" -- tests test "*.test.*" "*.spec.*"
```

Most hits are harmless, because most are injected clocks. Triage each file by one question: **does the code under test read the real clock, and does this date decide the outcome?** Real clock reads are `datetime.now()`, `date.today()`, `time.time()`, `Date.now()` and SQL `now`; an outcome is an expiry, a retention or reporting window, a "due" or "valid until" check, a cooldown or a schedule.

- Yes, and the clock is not injected or frozen: a defect. Fix it with one of the three forms above.
- The clock is injected or frozen and the date is that instant: leave it.
- Lines near `expire`, `valid`, `until`, `deadline`, `renew`, `due`, `ttl` or `retention` deserve the first look.

## Prove it by shifting the clock

A red under a shifted clock names the tests that depend on today's date. Run every suite twice with `scripts/tools/clock_probe_plugin.py`, once with `CLOCK_PROBE_DAYS=0` and once with the default shift of 800 days. A test that fails only in the shifted run is a candidate.

```powershell
$probe = "$env:TEMP\clock-probe"
& <repo>\.venv\Scripts\python.exe -m pip install --target $probe time-machine
$env:PYTHONPATH = "<clone>;<project-scaffolding>\scripts\tools;$probe"
$env:CLOCK_PROBE_DAYS = "800"   # then "0"
& <repo>\.venv\Scripts\python.exe -m pytest tests -p clock_probe_plugin -p no:cacheprovider --continue-on-collection-errors
```

- **Nothing to install in the probed repo.** `time-machine` goes in a throwaway folder. It patches the clock in C, so collection does not crash the way it can under `freezegun`.
- **Probe a clone, with `USERPROFILE`, `LOCALAPPDATA`, `APPDATA`, `TEMP` and `FLEET_DATA_ROOT` pointed at empty folders.** To a retention sweep running 800 days ahead, every real file is expired.
- **Standalone test scripts** run as `python <script>`: for those, write a `sitecustomize.py` into the throwaway folder, `Set-Content $probe\sitecustomize.py "import clock_probe_plugin; clock_probe_plugin.start()"`, which shifts them and every Python child that inherits the environment.
- **A clone lacks gitignored files.** Copy in the machine-local config a suite reads, or those files fail at both dates and nothing is learned from them.
- **Run every test folder, not only `tests/`.** Suites also live beside skills and starters, and a folder whose modules collide or import a sibling repo runs on its own, with that path on `PYTHONPATH`.

The shift is a probe, not a gate, so read each red before calling it a defect:

- File times move with the clock in Python processes only; anything reading them from outside sees a file 800 days out.
- Browser, Node, PowerShell and SQLite code keep the real clock, so a shifted run says nothing about them: read their fixed dates that are still in the future.
- A test that mixes two clocks (the Python clock and SQLite's `now`, or the test's `date.today()` and a subprocess's own date) fails under the shift and not in production; both sides read the same real clock there.
- A subprocess that does not inherit the probe's `PYTHONPATH` keeps the real clock, so a shifted run says nothing about code that runs in one.
