"""The ratchet catalog lists every rule the vendored scripts enforce, once.

`docs/ratchets/general/ratchet-catalog.md` is derived from the scripts' own rule tables. A rule is listed once, as a
`####` heading or as the first cell of a table row. This test reads each registry from the script and
fails when the catalog is missing a rule, lists one twice, or still lists one a script dropped.
"""

from __future__ import annotations

import re
from pathlib import Path

from scripts.ratchets import (
    clean_tree_ratchet,
    comment_ratchet,
    conventions_ratchet,
    design_lint_ratchet,
    glossary_ratchet,
    install_standard_ratchet,
    instruction_ratchet,
    personal_data_ratchet,
    port_host_ratchet,
    probe_fake_ratchet,
    request_budget_ratchet,
    runtime_write_ratchet,
    security_ratchet,
    start_here_ratchet,
    static_ratchet,
    structure_ratchet,
    test_value_ratchet,
    unknown_state_ratchet,
    untrack_pull_ratchet,
    usage_track_ratchet,
    windows_only_ratchet,
)
from scripts.ratchets.security_rules import path_flow, security_categories, streamlit_config

CATALOG = Path(__file__).resolve().parents[4] / "docs" / "ratchets" / "general" / "ratchet-catalog.md"
TEXT = CATALOG.read_text(encoding="utf-8")

# Rules the scripts do not keep in one table: the detectors of the comment, docs, doc-references,
# dead-code and static ratchets, and the structure ratchet's bands and root-layout check.
NAMED_IN_CODE = (
    "comment-issue-reference", "docstring-issue-reference", "history-phrase", "history-pattern", "extra-history-pattern",
    "readme-size", "doc-issue-reference", "dated-heading", "heading-changelog",
    "path", "module", "link", "port", "retired", "tree", "tree-missing",
    "dead-definition",
    "duplicate-block", "F401", "F841",
    "near-limit-files", "near-limit-functions", "root-layout",
    "probe",
)


def listed(rule: str) -> int:
    """How many headings or table rows open with `rule`."""
    pattern = re.compile(rf"^(?:#{{3,4}} |\| ){re.escape(f'`{rule}`')}(?: |$)", re.MULTILINE)
    return len(pattern.findall(TEXT))


def expected_rules() -> list[str]:
    return [
        *conventions_ratchet.RULES,
        *usage_track_ratchet.RULES,
        *design_lint_ratchet.RULES,
        *request_budget_ratchet.RULES,
        *windows_only_ratchet.RULES,
        *port_host_ratchet.RULES,
        *probe_fake_ratchet.RULES,
        *clean_tree_ratchet.RULES,
        *install_standard_ratchet.RULES,
        *glossary_ratchet.RULES,
        *unknown_state_ratchet.RULES,
        *start_here_ratchet.RULES,
        *untrack_pull_ratchet.RULES,
        *security_ratchet.DEFAULT_RUFF_RULES,
        *security_categories.custom_rules(security_ratchet.RULES_DIR),
        *streamlit_config.RULES,
        *path_flow.RULES,
        # `bare-exempt` is one rule shared with the request budget and port host rows.
        *(r for r in personal_data_ratchet.RULES if r != "bare-exempt"),
        *instruction_ratchet.RULES,
        *instruction_ratchet.SHAPE_RULES,
        *static_ratchet.DEFAULT_RULES,
        *structure_ratchet.KINDS,
        *runtime_write_ratchet.KINDS,
        *test_value_ratchet.ALL_RULES,
        *NAMED_IN_CODE,
    ]


def test_every_rule_is_listed_exactly_once() -> None:
    wrong = {rule: listed(rule) for rule in expected_rules() if listed(rule) != 1}
    assert not wrong, f"rules the catalog lists a number of times other than once: {wrong}"


def test_every_history_phrase_is_listed() -> None:
    missing = [phrase for phrase in comment_ratchet.HISTORY_PHRASES if f"`{phrase}`" not in TEXT]
    assert not missing, f"history phrases missing from the catalog: {missing}"


def test_the_catalog_lists_no_rule_a_script_dropped() -> None:
    known = set(expected_rules())
    listed_ids = set(re.findall(r"^\| `((?:R|S)-\d+|[BSIF]\d{3})` \|", TEXT, re.MULTILINE))
    assert listed_ids <= known, f"rows for rules no script defines: {sorted(listed_ids - known)}"
