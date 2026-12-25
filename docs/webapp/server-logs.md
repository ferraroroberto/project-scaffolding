# Server logs

Two helpers of the [fleet-helpers package](../shared-code/helpers-package.md) (1.4.0 or newer), for every app with a launcher-managed server and a rotating log. Without the first, a server started with its output discarded dies without a trace; without the second, a test run writes fixture lines into the live log and rotates real ones out.

## The server's output goes to a file

The tray or launcher starts the server through `spawn_logged` instead of `subprocess.Popen` with `DEVNULL`:

```python
from src.logfiles.server_log import spawn_logged

self._proc, _ = spawn_logged(cmd, PROJECT_ROOT / "data" / "logs" / "server.log",
                             cwd=PROJECT_ROOT, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
```

- stdout and stderr share one file, with a line at each start (pid) and end (exit code).
- The file stays within `max_bytes` (2 MB), with `backups` (3) older files beside it. A file another program holds open is emptied rather than renamed.
- Give it its own file, not the one the app's logger rotates: two writers cannot rotate one file.
- The child runs with `PYTHONUNBUFFERED=1`, so the lines before a hard kill are on disk.
- The launcher owns the pipe. A detached child that must outlive its launcher opens its own log instead.

## Tests write to a temporary folder

One line in `tests/conftest.py`:

```python
from src.logfiles.log_isolation import pytest_configure  # noqa: F401
```

Every `logging.FileHandler` (rotating ones included) whose file is inside the checkout, open already or created later, writes to a temporary folder for the run, which is removed afterwards. Handlers elsewhere are left alone.

Add the guard, which fails without that line:

```python
from src.logfiles.log_isolation import live_log_handlers

def test_no_handler_writes_under_this_checkout_during_tests() -> None:
    get_logger("guard").debug("guard")  # the app's own logger setup
    assert live_log_handlers() == []
```

A server a test starts (an e2e autoboot) is a separate process. It inherits the run's folder in `FLEET_TEST_LOG_DIR` and follows it when the app's own log setup says so, before it opens a file:

```python
from src.logfiles.log_isolation import follow_test_redirect

follow_test_redirect()  # nothing outside a test run
```

A harness that builds the server's environment from scratch must pass that variable on.

**Not covered:** code that opens a log file without `logging`.
