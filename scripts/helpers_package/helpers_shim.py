# The shared helpers (`from src.<name> import ...`) come from the pinned fleet-helpers package; a file of the
# same name in this folder wins. Keep this block first: project-scaffolding's docs/shared-code/helpers-package.md.
import importlib.metadata
import importlib.util
import re
import sys
from pathlib import Path

_reqs = Path(__file__).resolve().parent.parent / "requirements.txt"
_lines = _reqs.read_text(encoding="utf-8").splitlines() if _reqs.is_file() else []
_can_install = sys.prefix != sys.base_prefix and importlib.util.find_spec("pip") is not None
if importlib.util.find_spec("fleet_helpers") is None and _can_install:
    # Code pulled onto a .venv from before the pin: install that one line, once. Elsewhere (setup on the
    # system Python) a module that needs no helper still runs, and one that does fails naming it.
    import subprocess

    # no-window-exempt: runs before the package that holds the shared constant is installed
    _NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    _PIN_TIMEOUT_S = 120  # one small wheel over HTTPS; past this the start fails with pip's error
    for _pin in [ln.strip() for ln in _lines if ln.startswith("fleet-helpers")]:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", _pin], check=True,
                       timeout=_PIN_TIMEOUT_S, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    importlib.invalidate_caches()
if importlib.util.find_spec("fleet_helpers") is not None:
    import fleet_helpers

    __path__.append(fleet_helpers.MODULES)
    # Code that needs a newer package may import a module this one lacks, whose own error cannot say why.
    # Said, not raised: the install that puts it right (`python -m src.self_update`) starts through here too.
    _want = re.search(r"^fleet-helpers\b.*?(?:/fleet_helpers-|@helpers-v|==\s*)(\d+)\.(\d+)\.(\d+)", "\n".join(_lines), re.MULTILINE)
    try:
        _have = importlib.metadata.version("fleet-helpers")
    except importlib.metadata.PackageNotFoundError:
        _have = ""
    if _want and _have and sys.stderr and tuple(map(int, re.findall(r"\d+", _have)[:3])) < tuple(map(int, _want.groups())):
        sys.stderr.write(f"fleet-helpers {_have} is installed and {'.'.join(_want.groups())} is pinned: run "
                         "`python -m pip install -r requirements.txt` with this app's .venv Python\n")
