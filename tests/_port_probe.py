"""Which PIDs are LISTENing on a local TCP port.

Both lifecycle harnesses need that answer before they can reclaim a port:
`tests/_streamlit_lifecycle.py` kills whatever holds the e2e Streamlit port, and
`tests/e2e/_tray_harness.py` checks the real `tray_lifecycle.ps1` reclaim
actually freed the test's own ephemeral port.

On Windows the answer is `src/ports_scan.py`'s: it reads no word netstat
translates, and it tells an unreadable scan from a free port. POSIX asks
`lsof`, whose state filter is never translated.

Test-only plumbing, and deliberately **not** a vendor-verbatim primitive: it is
imported by this repo's own harnesses only.
"""

from __future__ import annotations

import subprocess
import sys

from src.ports_scan import ScanUnknown, scan_listeners


def listening_pids(port: int) -> list[str]:
    """PIDs LISTENing on ``port``, sorted; empty means nothing listens.

    On Windows, raises ``RuntimeError`` when the scan could not establish who
    listens, so a harness never reads an unreadable scan as a free port.
    """
    if sys.platform == "win32":
        found = scan_listeners(port=port)
        if isinstance(found, ScanUnknown):
            raise RuntimeError(f"who listens on port {port} is unknown ({found.reason.value}): {found.detail}")
        return sorted({str(item.pid) for item in found})
    out = subprocess.run(
        # no-window-exempt: POSIX-only branch (guarded by sys.platform above);
        # CREATE_NO_WINDOW does not exist off Windows.
        ["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
        capture_output=True, text=True, check=False,
    ).stdout
    return [pid for pid in out.split() if pid]
