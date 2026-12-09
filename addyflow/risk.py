"""Deterministic risk tier, decided by the change and never by the author.

"Some changes are more risky than others (e.g. a docs fix vs. an
auto-updater change) ... The tier is determined by the change, not the
author." (2114604912520921136)

"Blast radius decides how much you read ... Production code should have a
higher bar than if a human wrote it, especially anything that touches money,
auth, or user data." (2098662421644853433)

The tier is an ordinal answer `addyflow/risk` in {docs, low, medium, high}
usable from approval-policy conditions. It is intentionally conservative: one
high-risk path makes the whole change high.
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import any_match
from .diff import Diff

ORDER = ["docs", "low", "medium", "high"]

DOC_GLOBS = ["**/*.md", "**/*.mdx", "**/*.rst", "**/*.txt", "docs/**", "**/docs/**", "LICENSE*"]
TEST_GLOBS = ["**/test/**", "**/tests/**", "**/__tests__/**", "**/*_test.*", "**/*.test.*", "**/*.spec.*", "**/test_*.py"]
HIGH_CONTENT_HINTS = ("DROP TABLE", "ALTER TABLE", "DELETE FROM", "rm -rf", "chmod 777", "eval(", "exec(")


@dataclass
class RiskResult:
    tier: str
    reasons: list[str]


def classify(diff: Diff, sensitive: list[str], large_lines: int = 400) -> RiskResult:
    reasons: list[str] = []
    paths = diff.paths
    if not paths:
        return RiskResult("docs", ["empty diff"])
    hits = sorted({p for p in paths if any_match(p, sensitive)})
    if hits:
        reasons.append("sensitive paths: " + ", ".join(hits))
        return RiskResult("high", reasons)
    added = diff.added_text()
    hint = next((h for h in HIGH_CONTENT_HINTS if h in added), None)
    if hint:
        return RiskResult("high", [f"risky content added: {hint!r}"])
    if all(any_match(p, DOC_GLOBS) for p in paths):
        return RiskResult("docs", ["documentation only"])
    if all(any_match(p, DOC_GLOBS + TEST_GLOBS) for p in paths):
        return RiskResult("low", ["tests and docs only"])
    if diff.lines_changed > large_lines:
        return RiskResult("medium", [f"{diff.lines_changed} lines changed (> {large_lines})"])
    if any(f.status in ("deleted", "renamed") for f in diff.files):
        return RiskResult("medium", ["files deleted or renamed"])
    return RiskResult("low", ["small change outside sensitive paths"])
