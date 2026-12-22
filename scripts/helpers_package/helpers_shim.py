# The shared helpers (`from src.<name> import ...`) come from the pinned fleet-helpers package; a file of the
# same name in this folder wins. Keep this block first: project-scaffolding's docs/helpers-package.md.
try:
    import fleet_helpers
except ModuleNotFoundError:  # code pulled onto a .venv from before the pin: install that one line, once
    import importlib
    import subprocess
    import sys
    from pathlib import Path

    _reqs = Path(__file__).resolve().parent.parent / "requirements.txt"
    _pin = [ln.strip() for ln in _reqs.read_text(encoding="utf-8").splitlines() if ln.startswith("fleet-helpers")]
    if not _pin or sys.prefix == sys.base_prefix:
        raise
    # no-window-exempt: runs before the package that holds the shared constant is installed
    _NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    _PIN_TIMEOUT_S = 120  # one small wheel over HTTPS; past this the start fails with pip's error
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", _pin[0]], check=True,
                   timeout=_PIN_TIMEOUT_S, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    importlib.invalidate_caches()
    import fleet_helpers
__path__.append(fleet_helpers.MODULES)
