"""Which PIDs are listening on a local TCP port.

Both lifecycle harnesses need that answer before they can reclaim a port:
`tests/_streamlit_lifecycle.py` kills whatever holds the e2e Streamlit port, and
`tests/e2e/_tray_harness.py` checks the real `tray_lifecycle.ps1` reclaim
actually freed the test's own ephemeral port. The parsing is `src/ports_scan.py`'s,
which reads no translated word and tells an unreadable scan from a free port.

Test-only plumbing, and deliberately **not** a vendor-verbatim primitive: it is
imported by this repo's own harnesses only.
"""

from __future__ import annotations

from src.ports_scan import ScanUnknown, scan_listeners


def listening_pids(port: int) -> list[str]:
    """PIDs listening on ``port``, sorted; empty means nothing listens.

    Raises ``RuntimeError`` when the scan could not establish who listens, so a
    harness never reads an unreadable scan as a free port.
    """
    found = scan_listeners(port=port)
    if isinstance(found, ScanUnknown):
        raise RuntimeError(f"who listens on port {port} is unknown ({found.reason.value}): {found.detail}")
    return sorted({str(item.pid) for item in found})
