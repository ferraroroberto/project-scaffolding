"""Whether the security contract test is filled, for the security ratchet.

A scanner rule sees a code shape; the contract test proves behaviour (docs/ratchets/safety/security-ratchet.md,
"Safe remote control"). This module reads the test file and names what is left unfilled. It cannot tell
whether a filled check drives the app's own code: the review does. Vendor-verbatim, part of the folder
component `security_rules`; loaded by `security_ratchet.py`.
"""

from __future__ import annotations

import re
from pathlib import Path

CONTRACT_FILE = "tests/api/security/test_security_contract.py"
CONTRACT_TEMPLATE = CONTRACT_FILE + ".template"
#: Each remote-control control and the check in tests/api/security/_security_contract.py that proves it.
CONTRACT_CHECKS = {
    "redirect": "assert_redirect_to_metadata_refused",
    "replay": "assert_replayed_delivery_refused",
    "ticket": "assert_ticket_single_use",
}
CONTRACT_EXEMPT_MARK = "security-contract-exempt:"
#: A template line left unfilled: a `# FILL:` comment or a `"FILL: ..."` placeholder string.
_FILL_LINE = re.compile(r"#\s*FILL:|[\"']FILL:")
_CONTRACT_EXEMPT = re.compile(r"security-contract-exempt:\s*([a-z]+)\s*:\s*(\S.*)?")


def contract_gaps(root: Path) -> list[str]:
    """What keeps the contract test from proving this app's controls; empty when it is filled."""
    path = root / CONTRACT_FILE
    if not path.is_file():
        source = CONTRACT_TEMPLATE if (root / CONTRACT_TEMPLATE).is_file() else f"{CONTRACT_TEMPLATE} (vendor it first)"
        return [f"{CONTRACT_FILE} is missing: rename {source} to it and fill it"]
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{CONTRACT_FILE} cannot be read: {exc}"]
    gaps = [f"{CONTRACT_FILE}:{n} still holds a FILL: line" for n, line in enumerate(lines, 1) if _FILL_LINE.search(line)]
    exempt: set[str] = set()
    for n, line in enumerate(lines, 1):
        match = _CONTRACT_EXEMPT.search(line)
        if not match:
            continue
        control, reason = match.group(1), match.group(2)
        if control not in CONTRACT_CHECKS:
            gaps.append(f"{CONTRACT_FILE}:{n} exempts an unknown control {control!r} (one of {', '.join(CONTRACT_CHECKS)})")
        elif not reason:
            gaps.append(f"{CONTRACT_FILE}:{n} exempts {control} with no reason")
        else:
            exempt.add(control)
    text = "\n".join(lines)
    for control, check in CONTRACT_CHECKS.items():
        if control not in exempt and not re.search(rf"\b{check}\(", text):
            gaps.append(f"{CONTRACT_FILE} neither calls {check} nor carries `{CONTRACT_EXEMPT_MARK} {control}: <reason>`")
    return gaps


def report_contract(root: Path, required: bool) -> bool:
    """Print the contract test's state; True when it blocks (unfilled under `require_contract`)."""
    gaps = contract_gaps(root)
    if not gaps:
        print(f"security ratchet: contract test filled ({CONTRACT_FILE})")
        return False
    label = "BLOCKING" if required else "reported, not blocking until require_contract = true"
    print(f"security ratchet: contract test NOT FILLED ({label}):")
    for gap in gaps:
        print(f"  {gap}")
    print(f"  Fill each FILL: line with this app's own code path, and mark a control the app does not have "
          f"`{CONTRACT_EXEMPT_MARK} <{'|'.join(CONTRACT_CHECKS)}>: <reason>` "
          "(docs/ratchets/safety/security-ratchet.md, \"Safe remote control\").")
    return required
