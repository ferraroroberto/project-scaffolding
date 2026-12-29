"""A free local TCP port that a test binds later, one block of ports per pytest-xdist worker.

A test that picks a port, lets it go and has a server bind it later can lose it in between. A port-0
bind draws from the ephemeral range (49152 up), which every outbound connection on the box draws from
too, other workers included. Each worker here picks from its own block below that range instead, so two
workers of one run never pick the same port.

Test-only plumbing, imported by this repo's own tests and harnesses.
"""

from __future__ import annotations

import os
import random
import socket

PORT_BASE = 21000
PORT_BLOCK = 500


def worker_index() -> int:
    """This pytest-xdist worker's number (`gw3` is 3); 0 outside xdist."""
    return int(os.environ.get("PYTEST_XDIST_WORKER", "gw0").removeprefix("gw") or 0)


def free_port() -> int:
    """A port in this worker's block that nothing listens on now."""
    start = PORT_BASE + worker_index() * PORT_BLOCK
    for port in random.sample(range(start, start + PORT_BLOCK), PORT_BLOCK):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise RuntimeError(f"no free port in {start}-{start + PORT_BLOCK - 1}")
