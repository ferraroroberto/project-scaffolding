"""`security_ratchet.py --history`: the secrets gitleaks finds in past commits.

Reported by commit, file and rule, never the value. History that cannot be read whole is not confirmed, never clean.
Vendor-verbatim, part of the folder component `security_rules`; loaded by `security_ratchet.py`.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

#: `security_ratchet._run(command, folder, tool, environment)`; raises a `RuntimeError` when the tool does not answer.
Run = Callable[[list[str], Path, str, "dict[str, str] | None"], "subprocess.CompletedProcess[str]"]
FOUND, NOT_CONFIRMED = 1, 3


def _scan(root: Path, revisions: str, gitleaks: str, run: Run) -> list[tuple[str, str, str]]:
    with tempfile.TemporaryDirectory(prefix="security-ratchet-") as tmp:
        report = Path(tmp) / "report.json"
        proc = run([gitleaks, "git", str(root), f"--log-opts={revisions}", "--report-format", "json", "--report-path",
                    str(report), "--redact", "--no-banner", "--exit-code", "0"], root, "gitleaks", None)
        if proc.returncode != 0 or not report.is_file():
            raise RuntimeError(f"gitleaks exited {proc.returncode} without a report")
        items = json.loads(report.read_text(encoding="utf-8")) or []
    return sorted({(str(i["Commit"])[:12], str(i["File"]), str(i["RuleID"])) for i in items})


def report_history(root: Path, revisions: str, *, gitleaks: str | None, run: Run, gap: Callable[..., str | None],
                   excluded: Callable[[str], bool], fail_label: str) -> int:
    """Print every possible secret in the commits of `revisions` -> the exit code. `gap` is `ratchet_baseline.history_gap`."""
    def git(*args: str) -> str | None:
        proc = run(["git", *args], root, "git", {"GIT_OPTIONAL_LOCKS": "0"})
        return proc.stdout if proc.returncode == 0 else None

    try:
        if why := gap(git, revisions) or (None if gitleaks else "gitleaks is not installed"):
            raise RuntimeError(why)
        found = [hit for hit in _scan(root, revisions, gitleaks or "", run) if not excluded(hit[1])]
    except (RuntimeError, OSError, ValueError, KeyError, TypeError) as exc:
        print(f"security ratchet: history NOT CONFIRMED: {exc}")
        return NOT_CONFIRMED
    for commit, file, rule in found:
        print(f"  {commit} {file} {rule}")
    if not found:
        print(f"security ratchet: history of {revisions}: no secret found")
        return 0
    print(f"{fail_label}: history of {revisions}: {len(found)} possible secret(s) (values not shown). Replace each one at its "
          "provider first: a rewritten history does not recall the copies already fetched.")
    return FOUND
