"""How the security ratchet gives a repo to Semgrep, and what it makes of the answer.

A run scoped to a change names its files to Semgrep; a full run gives it the whole tree.
Semgrep scans on when a rule stops halfway through a file, a file does not parse or a file is too big, and says so in
three places or not at all. Each is a file that was not read here, never a clean one.
It also hands Semgrep the scripts a page holds inside a Python string or an HTML file, which it does not look into.
Vendor-verbatim, part of the folder component `security_rules`; loaded by `security_ratchet.py`.
"""

from __future__ import annotations

import ast
import re
import stat
import tempfile
import warnings
from collections.abc import Callable, Iterator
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
_SCRIPT = re.compile(r"(?is)<script\b([^>]*)>(.*?)</script\s*>")
#: Loaded from elsewhere, or no program: JSON, an import map, a template.
_NOT_A_PROGRAM = re.compile(r"(?i)\bsrc\s*=|\btype\s*=\s*[\"']?(?!module\b|(?:text|application)/(?:java|ecma)script\b)[\w/]")
_HTML_COMMENT = re.compile(r"(?s)<!--.*?-->")
#: `const ROWS = /*DATA*/;`: a mark the page's builder fills in, which leaves no value behind.
_FILLED_IN = re.compile(r"([=(,:]\s*)/\*[^*\n]*\*/(?=\s*[;,)\n])")
_TEMPLATE_VALUE = re.compile(r"\{\{[^{}\n]*\}\}")
_TEMPLATE_TAG = re.compile(r"\{%[^\n]*?%\}")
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


def _programs(markup: str) -> Iterator[tuple[int, str]]:
    """(lines before it, body) of each inline script of a page."""
    markup = _HTML_COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), markup)
    for script in _SCRIPT.finditer(markup):
        if script[2].strip() and not _NOT_A_PROGRAM.search(script[1]):
            yield markup.count("\n", 0, script.start(2)), _FILLED_IN.sub(r"\g<1>0", script[2])


def inline_scripts(text: str, suffix: str) -> Iterator[tuple[int, str]]:
    """(line, body) of each script in an HTML file, or in a string of a Python file; a value put into it becomes a name."""
    if "<script" not in text.lower():
        return
    if suffix != ".py":
        yield from ((before + 1, _TEMPLATE_TAG.sub("", _TEMPLATE_VALUE.sub("__value__", body))) for before, body in _programs(text))
        return
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            nodes = list(ast.walk(ast.parse(text)))
    except (SyntaxError, ValueError):
        return  # Semgrep reads this file too, and reports it
    pieces = {id(part) for node in nodes if isinstance(node, ast.JoinedStr) for part in node.values}
    for node in nodes:
        if isinstance(node, ast.JoinedStr):
            markup = "".join(str(p.value) if isinstance(p, ast.Constant) else "__value__" for p in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in pieces:
            markup = node.value
        else:
            continue
        # A line break written as an escape is no line of the file, so the count stops at the string's last one.
        yield from ((min(node.lineno + before, node.end_lineno or node.lineno), body) for before, body in _programs(markup))


def _scan_inline(root: Path, listed: list[str], ask: Callable[[list[str]], object]) -> dict[str, list[object]] | None:
    """The report on every inline script, under the name and line of the file that holds it; None when there is no script."""
    with tempfile.TemporaryDirectory(prefix="security-ratchet-") as tmp:
        holder: dict[str, str] = {}
        for rel in listed:
            if not rel.lower().endswith((".py", ".html", ".htm")):
                continue
            text = (root / rel).read_text(encoding="utf-8-sig", errors="replace")
            for line, body in inline_scripts(text, Path(rel).suffix.lower()):
                name = f"{len(holder)}.js"
                holder[name] = rel
                # runtime-write-exempt: a throwaway copy inside this function's own temporary folder
                (Path(tmp) / name).write_text("\n" * (line - 1) + body, encoding="utf-8")
        if not holder:
            return None
        report = reread_stopped(ask([tmp]), ask)
        need(isinstance(report, dict) and all(isinstance(report.get(k), list) for k in ("results", "errors")), "semgrep",
             "no `results` or `errors` list")
        assert isinstance(report, dict)
        stops = _stops(report)
        for entry in (*report["results"], *report["errors"], *(s.get("location") for s in stops if isinstance(s, dict))):
            if isinstance(entry, dict) and entry.get("path"):
                entry["path"] = holder.get(Path(str(entry["path"]).replace("\\", "/")).name, entry["path"])
        return report


def _spots(report: object) -> set[tuple[str, str, object]]:
    """(rule, file, line) of each result; `parse_semgrep` judges the report's shape."""
    results = report.get("results") if isinstance(report, dict) else None
    return {(str(r.get("check_id")).rsplit(".", 1)[-1], str(r.get("path")).replace("\\", "/"), (r.get("start") or {}).get("line"))
            for r in results or [] if isinstance(r, dict)}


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


#: The most characters of file names one Semgrep command takes (Windows ends a command line at 32767); past it, the whole tree.
MAX_TARGET_CHARS = 20_000


def scan(root: Path, listed: list[str], registry: list[str], own: list[str], col: Collector, custom: dict[str, str],
         category_of_cwe: Callable[[object], str], *, max_bytes: int, ask: Callable[[list[str]], object],
         narrow: bool = False) -> None:
    """Scan the repo, or under `narrow` only the `listed` files; `ask` runs Semgrep with the arguments it is given and
    returns its JSON report."""
    # Semgrep already skips what .gitignore lists; excludes are applied to its results, because its own
    # `--exclude` aborts the whole scan on some globs (`**/.venv/**` on Windows). 120 s: the default 5 s runs out under load.
    options = [arg for rule in UNFINISHED_REGISTRY_RULES for arg in ("--exclude-rule", rule)]
    options += ["--json", "--metrics=off", "--disable-version-check", "--timeout", "120", "--max-target-bytes", str(max_bytes), "--quiet"]

    def run(targets: list[str]) -> object:
        return ask(["scan", *(arg for c in (*registry, *own) for arg in ("--config", c)), *options, *targets])

    def run_own(targets: list[str]) -> object:
        return ask(["scan", *(arg for c in own for arg in ("--config", c)), *options, *targets])

    saved_pages: list[str] = []
    code: list[str] = []
    other: list[str] = []  # a file Semgrep may read by its name or as text; the whole-tree target covers it on its own
    for rel in listed:
        read = rel.lower().endswith(READ_SUFFIXES)
        if not (read or narrow) or (size := file_size(root / rel)) is None:
            continue
        if not read:
            if size <= max_bytes and not col.in_tests(rel):
                other.append(rel)
        elif size > max_bytes:
            col.not_read(rel)
        elif col.in_tests(rel) and _SAVED_PAGE.search((root / rel).read_bytes()):
            saved_pages.append(rel)
        elif not col.in_tests(rel):
            code.append(rel)
    targets = [*code, *other, *saved_pages]
    if not narrow or sum(len(t) + 1 for t in targets) > MAX_TARGET_CHARS:
        targets = [".", *saved_pages]
    if not targets:
        return
    report = reread_stopped(run(targets), run)
    parse_semgrep(report, col, custom, category_of_cwe)
    if (inline := _scan_inline(root, code, run_own)) is not None:
        # A rule that searches text saw the script where it stands, too: one finding, not two.
        seen = _spots(report)
        fresh = [r for r in inline["results"] if not _spots({"results": [r]}) & seen]
        parse_semgrep({**inline, "results": fresh}, col, custom, category_of_cwe)
