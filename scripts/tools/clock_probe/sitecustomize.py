"""Shifts the clock in every Python process that has this folder on PYTHONPATH.

The interpreter imports ``sitecustomize`` at startup, so standalone test scripts
and their children run shifted too. Does nothing unless ``CLOCK_PROBE_DAYS`` is set.
"""

import os

if os.environ.get("CLOCK_PROBE_DAYS"):
    import clock_probe_plugin

    clock_probe_plugin.start()
