@echo off
rem Weekly test value burst for this checkout: fresh-clone gate, coverage map, hermetic rule, medians.
rem Run by a weekly scheduled job, no model. Exit 0 green, 1 a red unit, 3 not established.
setlocal
cd /d "%~dp0..\.."
set PYTHONUTF8=1
set "STATE="
for /f "delims=" %%i in ('.venv\Scripts\python.exe -c "from src.runtime_data import runtime_data_dir; print(runtime_data_dir('project-scaffolding') / 'test-value')"') do set "STATE=%%i"
if not defined STATE (echo the test value state folder could not be resolved& exit /b 3)
.venv\Scripts\python.exe scripts\ledger\weekly_burst.py --ledger "%STATE%\gate-unit-ledger.jsonl" --coverage-map "%STATE%\test-value-coverage-map.json" --results-dir "%STATE%\weekly-burst"
set "BURST=%ERRORLEVEL%"
rem A reading, not a verdict: open flakes do not gate a merge, so they are listed here.
.venv\Scripts\python.exe scripts\ratchets\test_value_ratchet.py --rules flake-ledger --ledger "%STATE%\gate-unit-ledger.jsonl"
exit /b %BURST%
