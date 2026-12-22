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
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", _pin[0]], check=True, timeout=300,
                   stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    importlib.invalidate_caches()
    import fleet_helpers
__path__.append(fleet_helpers.MODULES)
