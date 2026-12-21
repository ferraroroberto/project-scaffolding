"""`python -m fleet_ratchets.update_bot`: the update bot (bump.py holds it and its reference)."""

import sys

from .bump import main

sys.exit(main())
