"""The ADR register stays in sync with the `adr`-labelled issues.

`docs/architecture-decisions.md` lists every standing decision once, each entry
linking the `adr` issue that holds its reasoning. Prose kept it in sync only as
long as every author remembered, so this test checks it against a committed
snapshot of the issues (`docs/architecture-decisions.issues.json`), offline:

- every `adr` issue that is not superseded appears exactly once in the register;
- every register entry links exactly one issue, and that issue is in the snapshot;
- no superseded issue (closed as not planned) stays listed.

It also holds every entry to the one template (status, decision date, the four
sections, a word cap) and every replacement to both directions: the new entry's
`Supersedes` line and the old record's line under "Superseded".

The snapshot is refreshed with the command in the register's "How it works"
section whenever an `adr` issue is filed, closed or superseded. This module is
scaffold-only: it is not in the `[components]` catalog, so a re-vendor never
carries it into an adopter.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
REGISTER = REPO_ROOT / "docs" / "architecture-decisions.md"
SNAPSHOT = REPO_ROOT / "docs" / "architecture-decisions.issues.json"

ISSUE_URL = "https://github.com/ferraroroberto/project-scaffolding/issues/"
ISSUE_LINE = re.compile(r"^Issue: " + re.escape(ISSUE_URL) + r"(\d+)\s*$")
IN_FORCE_HEADING = "## Decisions in force"
SUPERSEDED_HEADING = "## Superseded"
# "About 150 words" for an entry's own prose: heading, links' targets and the issue line not counted.
MAX_ENTRY_WORDS = 150
STATUSES = ("Accepted", "Deprecated")
SECTIONS = ("Context", "Decision", "Consequences", "Enforcement")
_RECORD = r"\[[Rr]ecord (\d+)\]\(" + re.escape(ISSUE_URL)
STUB_LINE = re.compile(r"^- " + _RECORD + r"\1\), .+: superseded by " + _RECORD + r"\2\)\.$")
SUPERSEDES_LINE = re.compile(r"(?m)^- Supersedes " + _RECORD + r"\1\)$")


def parse_register(text: str) -> dict[str, list[int]]:
    """Map each `###` entry under "Decisions in force" to the issue numbers it links."""
    if IN_FORCE_HEADING not in text:
        raise AssertionError(f"register has no `{IN_FORCE_HEADING}` heading")
    body = text.split(IN_FORCE_HEADING, 1)[1]
    entries: dict[str, list[int]] = {}
    current: str | None = None
    for line in body.splitlines():
        if line.startswith("## "):
            break
        if line.startswith("### "):
            current = line[4:].strip()
            entries[current] = []
            continue
        match = ISSUE_LINE.match(line)
        if match:
            if current is None:
                raise AssertionError(f"issue link outside any entry: {line}")
            entries[current].append(int(match.group(1)))
    return entries


def is_superseded(issue: dict[str, Any]) -> bool:
    """A superseded decision is an `adr` issue closed as not planned."""
    return issue.get("state") == "CLOSED" and issue.get("stateReason") == "NOT_PLANNED"


def register_drift(entries: dict[str, list[int]], issues: list[dict[str, Any]]) -> list[str]:
    """Every way the register disagrees with the issue snapshot; empty means in sync."""
    problems: list[str] = []
    known = {int(i["number"]): i for i in issues}
    for title, numbers in entries.items():
        if len(numbers) != 1:
            problems.append(f"entry {title!r} links {len(numbers)} issues, expected exactly 1")
    listed = Counter(n for numbers in entries.values() for n in numbers)
    for number, count in sorted(listed.items()):
        if number not in known:
            problems.append(f"#{number} is listed but is not an `adr` issue in the snapshot")
        elif is_superseded(known[number]):
            problems.append(f"#{number} is superseded (closed as not planned) but still listed")
        if count > 1:
            problems.append(f"#{number} is listed {count} times, expected once")
    for number, issue in sorted(known.items()):
        if not is_superseded(issue) and number not in listed:
            problems.append(f"#{number} ({issue.get('title', '')}) is an `adr` issue missing from the register")
    return problems


def entry_blocks(text: str) -> dict[str, str]:
    """Map each entry title under "Decisions in force" to the text below its heading."""
    body = text.split(IN_FORCE_HEADING, 1)[1].split("\n## ", 1)[0]
    blocks = (block.partition("\n") for block in re.split(r"(?m)^### ", body)[1:])
    return {title.strip(): rest for title, _, rest in blocks}


def word_count(block: str) -> int:
    prose = re.sub(r"\]\([^)]*\)", "]", block)
    prose = re.sub(r"(?m)^Issue:.*$|https?://\S+", "", prose)
    return sum(1 for word in prose.split() if re.search(r"\w", word))


def template_problems(entries: dict[str, str]) -> list[str]:
    """Every way an entry departs from the one template; empty means all follow it."""
    problems: list[str] = []
    for title, block in entries.items():
        status = re.findall(r"(?m)^- Status: (.+)$", block)
        if len(status) != 1 or status[0] not in STATUSES:
            problems.append(f"entry {title!r} needs one `- Status:` line, one of {', '.join(STATUSES)}")
        if len(re.findall(r"(?m)^- Decided: \d{4}-\d{2}-\d{2}$", block)) != 1:
            problems.append(f"entry {title!r} needs one `- Decided: YYYY-MM-DD` line")
        for section in SECTIONS:
            if len(re.findall(rf"(?m)^{section}: \S", block)) != 1:
                problems.append(f"entry {title!r} needs one `{section}:` paragraph")
        if word_count(block) > MAX_ENTRY_WORDS:
            problems.append(f"entry {title!r} has {word_count(block)} words, at most {MAX_ENTRY_WORDS}")
    return problems


def replacement_drift(text: str, issues: list[dict[str, Any]]) -> list[str]:
    """Every replacement not linked in both directions; empty means all are."""
    stubs: dict[int, int] = {}
    if SUPERSEDED_HEADING in text:
        for line in text.split(SUPERSEDED_HEADING, 1)[1].splitlines():
            match = STUB_LINE.match(line)
            if match:
                stubs[int(match.group(1))] = int(match.group(2))
    numbers = parse_register(text)
    claimed: dict[int, int] = {}
    for title, block in entry_blocks(text).items():
        for old in SUPERSEDES_LINE.findall(block):
            claimed[int(old)] = numbers[title][0] if numbers[title] else 0
    problems = [
        f"#{old}: `Supersedes` says #{claimed.get(old, 'nothing')}, its stub says #{stubs.get(old, 'nothing')}"
        for old in sorted(set(stubs) | set(claimed))
        if stubs.get(old) != claimed.get(old)
    ]
    superseded = {int(i["number"]) for i in issues if is_superseded(i)}
    problems += [f"#{n} is superseded but has no line under `Superseded`" for n in sorted(superseded - set(stubs))]
    problems += [f"#{n} has a superseded line but is not closed as not planned" for n in sorted(set(stubs) - superseded)]
    return problems


def _load_snapshot() -> list[dict[str, Any]]:
    data = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert isinstance(data, list), "snapshot must be the JSON list `gh issue list --json` prints"
    return data


def test_snapshot_is_well_formed() -> None:
    issues = _load_snapshot()
    numbers = [i["number"] for i in issues]
    assert numbers, "snapshot lists no `adr` issues"
    assert len(numbers) == len(set(numbers)), "snapshot repeats an issue number"
    for issue in issues:
        assert {"number", "title", "state", "stateReason"} <= issue.keys(), issue


def test_register_matches_adr_issues() -> None:
    entries = parse_register(REGISTER.read_text(encoding="utf-8"))
    problems = register_drift(entries, _load_snapshot())
    assert not problems, "ADR register out of sync:\n- " + "\n- ".join(problems)


def test_every_entry_follows_the_template() -> None:
    problems = template_problems(entry_blocks(REGISTER.read_text(encoding="utf-8")))
    assert not problems, "ADR entries off the template:\n- " + "\n- ".join(problems)


def test_every_replacement_is_linked_both_ways() -> None:
    problems = replacement_drift(REGISTER.read_text(encoding="utf-8"), _load_snapshot())
    assert not problems, "ADR replacements not two-way:\n- " + "\n- ".join(problems)


_GOOD_ENTRY = "- Status: Accepted\n- Decided: 2026-01-02\n" + "".join(f"\n{s}: text.\n" for s in SECTIONS)


@pytest.mark.parametrize(
    ("block", "fragment"),
    [
        (_GOOD_ENTRY.replace("Accepted", "Agreed"), "`- Status:`"),
        (_GOOD_ENTRY.replace("- Decided: 2026-01-02", ""), "`- Decided:"),
        (_GOOD_ENTRY.replace("Consequences: text.", ""), "`Consequences:`"),
        (_GOOD_ENTRY + "word " * MAX_ENTRY_WORDS, "words, at most"),
    ],
)
def test_template_departure_is_reported(block: str, fragment: str) -> None:
    assert template_problems({"A": _GOOD_ENTRY}) == []
    problems = template_problems({"A": block})
    assert any(fragment in p for p in problems), problems


def test_one_way_replacement_is_reported() -> None:
    issues = [_issue(2), _issue(1, "CLOSED", "NOT_PLANNED")]
    entry = _register(("B", [2])).replace("Decision text.", f"- Supersedes [record 1]({ISSUE_URL}1)")
    stub = f"\n{SUPERSEDED_HEADING}\n\n- [Record 1]({ISSUE_URL}1), old: superseded by [record 2]({ISSUE_URL}2).\n"
    assert replacement_drift(entry + stub, issues) == []
    assert replacement_drift(entry, issues)
    assert replacement_drift(_register(("B", [2])) + stub, issues)


def _issue(number: int, state: str = "OPEN", reason: str = "") -> dict[str, Any]:
    return {"number": number, "title": f"ADR {number}", "state": state, "stateReason": reason}


def _register(*sections: tuple[str, list[int]]) -> str:
    lines = ["# Architecture decisions", "", IN_FORCE_HEADING, ""]
    for title, numbers in sections:
        lines += [f"### {title}", "", "Decision text.", ""]
        lines += [f"Issue: {ISSUE_URL}{n}" for n in numbers]
        lines.append("")
    lines += ["## Afterword", f"Issue: {ISSUE_URL}999"]
    return "\n".join(lines)


def test_in_sync_register_has_no_drift() -> None:
    text = _register(("A", [1]), ("B", [2]))
    issues = [_issue(1, "CLOSED", "COMPLETED"), _issue(2), _issue(3, "CLOSED", "NOT_PLANNED")]
    assert register_drift(parse_register(text), issues) == []


@pytest.mark.parametrize(
    ("sections", "issues", "fragment"),
    [
        ((("A", [1]),), [_issue(1), _issue(2)], "#2 (ADR 2) is an `adr` issue missing"),
        ((("A", [1]), ("B", [4])), [_issue(1)], "#4 is listed but is not an `adr` issue"),
        ((("A", [1]), ("B", [1])), [_issue(1)], "#1 is listed 2 times"),
        ((("A", [1]),), [_issue(1, "CLOSED", "NOT_PLANNED")], "#1 is superseded"),
        ((("A", []),), [], "entry 'A' links 0 issues"),
        ((("A", [1, 2]),), [_issue(1), _issue(2)], "entry 'A' links 2 issues"),
    ],
)
def test_drift_is_reported(
    sections: tuple[tuple[str, list[int]], ...], issues: list[dict[str, Any]], fragment: str
) -> None:
    problems = register_drift(parse_register(_register(*sections)), issues)
    assert any(fragment in p for p in problems), problems


def test_missing_in_force_heading_fails() -> None:
    with pytest.raises(AssertionError):
        parse_register("# Architecture decisions\n\nnothing here\n")
