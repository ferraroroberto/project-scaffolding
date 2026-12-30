"""The ``fleet_helpers`` package: the shared ``src/`` helpers of project-scaffolding, pinned by version.

An app adds :data:`MODULES` to its own ``src`` package's path (the shim in docs/shared-code/helpers-package.md) and
keeps importing ``src.<name>``. The modules are not importable as ``fleet_helpers.<name>`` on purpose:
two names for one module would mean two copies of its state. The one module of the package's own is
``fleet_helpers.web_components``, which has no ``src`` name.
"""

from __future__ import annotations

import os

#: The folder holding the helper modules, for the app's ``src.__path__``.
MODULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules")
