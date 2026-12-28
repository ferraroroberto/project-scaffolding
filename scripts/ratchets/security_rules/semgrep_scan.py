"""How the security ratchet gives a repo to Semgrep, and what it makes of the answer.

Semgrep scans on when a rule stops halfway through a file, a file does not parse or a file is too big, and says so in
three places or not at all. Each is a file that was not read here, never a clean one.
Vendor-verbatim, part of the folder component `security_rules`; loaded by `security_ratchet.py`.
"""

from __future__ import annotations

import re
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

#: What the Semgrep rules read: Semgrep skips an oversized file without a word, so these are looked up here.
READ_SUFFIXES = (".py", ".pyi", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".html", ".htm", ".jinja", ".j2", ".md", ".json",
                    ".yaml", ".yml")
#: Its data-flow analysis stops halfway on ordinary files. `cloud-credential-literal` (secrets.yaml) reads the same calls.
UNFINISHED_REGISTRY_RULES = ("python.boto3.security.hardcoded-token.hardcoded-token",)
#: The one code rule that counts in a test file: a saved page is mostly kept there. Semgrep's own ignore list skips `tests/`, so a
#: test file that holds such a field is named to it.
SAVED_PAGE_RULE = "live-looking-fixture-token"
_SAVED_PAGE = re.compile(rb"(?i)csrf|xsrf|authenticity|name=[^\w\s]{1,2}[\w-]*token")
SEVERITY = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}


class NotRun(RuntimeError):
    """A tool is missing or did not answer, so its findings are unknown."""


class Collector(Protocol):
    """What this module needs of `security_ratchet._Collector`."""
    def not_read(self, path: str) -> None: ...
    def in_tests(self, path: str) -> bool: ...
    def code(self, tool: str, rule: str, path: str, row: int, severity: str, message: str, *, category: str) -> None: ...


def need(cond: bool, tool: str, what: str) -> None:
    if not cond:
        raise NotRun(f"{tool} output is malformed: {what}")


def file_size(path: Path) -> int | None:
    """The size of a listed file; None when it is deleted or no regular file. One that cannot be looked at is not a pass."""
    try:
        info = path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        raise NotRun(f"a listed file could not be read ({type(exc).__name__}): {path.name}") from exc
    return info.st_size if stat.S_ISREG(info.st_mode) else None


def is_text(path: Path) -> bool:
    """No zero byte near the start, or UTF-16 text: the personal data ratchet decides it the same way."""
    with path.open("rb") as handle:
        head = handle.read(8192)
    return head.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\0" not in head


def _named(path: object, entry: object) -> str:
    message = entry.get("message") if isinstance(entry, dict) else entry
    return str(path or f"(no file named: {str(message)[:120]})")


def _stops(report: dict[str, object]) -> list[object]:
    """The rules Semgrep gave up on halfway through a file: it lists them apart, and in no error."""
    for key, holder in (("skipped_rules", report), ("fixpoint_timeouts", report.get("time"))):
        if not isinstance(holder, dict) or not isinstance(holder.get(key), list):
            raise NotRun(f"semgrep's report has no `{key}`, so a rule it did not finish would go unseen: this Semgrep is too old, upgrade it")
        if key == "skipped_rules" and holder[key]:
            raise NotRun(f"semgrep skipped {len(holder[key])} rule(s)")
    return list(report["time"]["fixpoint_timeouts"])  # type: ignore[index]  # checked above


def _stop_path(stop: object) -> str:
    where = stop.get("location") if isinstance(stop, dict) else None
    return str(where.get("path") or "") if isinstance(where, dict) else ""


def reread_stopped(report: object, scan: Callable[[list[str]], object]) -> object:
    """The report with each file a rule stopped on read once more, by one worker. Semgrep gives a function a fixed fraction
    of a second, which a busy machine overruns on ordinary code; a file it stops on twice stays stopped."""
    try:
        stops = _stops(report) if isinstance(report, dict) else []
    except NotRun:
        return report  # `parse_semgrep` names the reason: Semgrep's own error first
    if not isinstance(report, dict) or not (paths := sorted({p for s in stops if (p := _stop_path(s))})):
        return report
    again = scan(["--jobs", "1", *paths])
    need(isinstance(again, dict) and all(isinstance(r.get(k), list) for r in (report, again) for k in ("results", "errors")),
          "semgrep", "no `results` or `errors` list")
    assert isinstance(again, dict)
    unnamed = [s for s in stops if not _stop_path(s)]
    spots = [[{k: r.get(k) for k in ("check_id", "path", "start", "end")} for r in whole["results"]] for whole in (report, again)]
    return {"results": report["results"] + [r for r, spot in zip(again["results"], spots[1]) if spot not in spots[0]],
            "errors": report["errors"] + again["errors"], "skipped_rules": [], "time": {"fixpoint_timeouts": unnamed + _stops(again)}}


def parse_semgrep(report: object, col: Collector, custom: dict[str, str], category_of_cwe: Callable[[object], str]) -> None:
    """Semgrep JSON -> findings; `custom` maps each of our own rules to its category."""
    need(isinstance(report, dict) and isinstance(report.get("results"), list), "semgrep", "no `results` list")
    assert isinstance(report, dict)
    errors = report.get("errors", [])
    need(isinstance(errors, list) and all(isinstance(e, dict) for e in errors), "semgrep", "`errors` is not a list of objects")
    fatal = [e for e in errors if e.get("level") == "error" and not e.get("path")]
    if fatal:
        raise NotRun(f"semgrep reported {len(fatal)} error(s): {str(fatal[0].get('message', fatal[0]))[:200]}")
    for error in errors:  # a syntax error or a timeout is only a warning to Semgrep: it scans on without the file
        if error.get("level") != "info":
            col.not_read(_named(error.get("path"), error))
    for stop in _stops(report):
        col.not_read(_named(_stop_path(stop), stop))
    for item in report["results"]:
        try:
            check, path, row = str(item["check_id"]), str(item["path"]), int(item["start"]["line"])
            severity = SEVERITY.get(str(item["extra"]["severity"]).upper(), "medium")
            message = " ".join(str(item["extra"].get("message", "")).split())
        except (KeyError, TypeError, ValueError) as exc:
            raise NotRun(f"semgrep result is malformed: {exc!r}") from exc
        tail = check.rsplit(".", 1)[-1]
        rule = tail if tail in custom else check
        if rule != SAVED_PAGE_RULE and col.in_tests(path):
            continue
        category = custom.get(tail) or category_of_cwe(item["extra"].get("metadata"))
        col.code("semgrep", rule, path, row, severity, message[:200], category=category)


def scan(root: Path, listed: list[str], configs: list[str], col: Collector, custom: dict[str, str],
         category_of_cwe: Callable[[object], str], *, max_bytes: int, ask: Callable[[list[str]], object]) -> None:
    """Scan the repo; `ask` runs Semgrep with the arguments it is given and returns its JSON report."""
    # Semgrep already skips what .gitignore lists; excludes are applied to its results, because its own
    # `--exclude` aborts the whole scan on some globs (`**/.venv/**` on Windows). 120 s: the default 5 s runs out under load.
    options = [arg for c in configs for arg in ("--config", c)]
    options += [arg for rule in UNFINISHED_REGISTRY_RULES for arg in ("--exclude-rule", rule)]
    options += ["--json", "--metrics=off", "--disable-version-check", "--timeout", "120", "--max-target-bytes", str(max_bytes), "--quiet"]

    def run(targets: list[str]) -> object:
        return ask(["scan", *options, *targets])

    saved_pages: list[str] = []
    for rel in listed:
        if not rel.lower().endswith(READ_SUFFIXES) or (size := file_size(root / rel)) is None:
            continue
        if size > max_bytes:
            col.not_read(rel)
        elif col.in_tests(rel) and _SAVED_PAGE.search((root / rel).read_bytes()):
            saved_pages.append(rel)
    parse_semgrep(reread_stopped(run([".", *saved_pages]), run), col, custom, category_of_cwe)
