"""Turn misses into rules - and keep the rule set small.

"In the Claude Code repo, we have two methods of turning missed cases into
rules. The first is extracting patterns in human code review comments and PR
reverts ... These must occur in at least two PRs and be identifiable from a
diff to be considered a potential rule. Three agents will try to disprove
them, and they will be reviewed and approved by a human in a PR.

The second method is replaying three bug finders against a PR that is
associated with a known incident. If at least two find the bug, it's a
detectable bug. If the bug is missed on a small diff, this is a gap that is
worth turning into a rule in REVIEW.md." (2122590683055993308)

"Rules need cleaning up too ... we tidy them up on a routine."
"""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from .llm import Backend
from .review.prompts import DISPROVER_SCHEMA, DISPROVER_SYSTEM

MIN_PRS = 2
DISPROVERS = 3
SMALL_DIFF_LINES = 200


@dataclass
class Observation:
    """A human review comment or a revert, tagged with the pattern it shows."""

    pr: str
    pattern: str  # normalised key, e.g. "query-missing-tenant-check"
    text: str
    diff_detectable: bool


@dataclass
class RuleProposal:
    pattern: str
    prs: list[str]
    rule_text: str
    survived: bool = False
    disproofs: list[str] = field(default_factory=list)
    status: str = "candidate"  # candidate | rejected | needs_human_approval


def mine(observations: list[Observation], backend: Backend,
         write_rule: Callable[[str, list[Observation]], str]) -> list[RuleProposal]:
    by_pattern: dict[str, list[Observation]] = defaultdict(list)
    for o in observations:
        by_pattern[o.pattern].append(o)
    proposals = []
    for pattern, obs in sorted(by_pattern.items()):
        prs = sorted({o.pr for o in obs})
        if len(prs) < MIN_PRS or not all(o.diff_detectable for o in obs):
            continue
        prop = RuleProposal(pattern, prs, write_rule(pattern, obs))
        examples = "\n".join(f"- {o.pr}: {o.text}" for o in obs)

        def attempt(i: int, prop: RuleProposal = prop, examples: str = examples) -> dict[str, Any]:
            return backend.complete_json(
                role=f"disprover:{i}", system=DISPROVER_SYSTEM,
                prompt=f"<rule>\n{prop.rule_text}\n</rule>\n<examples>\n{examples}\n</examples>",
                schema=DISPROVER_SCHEMA, effort="medium",
            )

        with ThreadPoolExecutor(DISPROVERS) as ex:
            outs = list(ex.map(attempt, range(DISPROVERS)))
        prop.disproofs = [o["reason"] for o in outs if o.get("disproved")]
        prop.survived = len(prop.disproofs) < (DISPROVERS + 1) // 2  # majority failed to disprove
        prop.status = "needs_human_approval" if prop.survived else "rejected"
        proposals.append(prop)
    return proposals


@dataclass
class ReplayResult:
    incident: str
    finders_hit: int
    detectable: bool
    diff_lines: int
    gap_worth_a_rule: bool


def replay(incident: str, finder_hits: list[bool], diff_lines: int) -> ReplayResult:
    """`finder_hits`: did each of three independent finder runs find the bug?"""
    if len(finder_hits) != 3:
        raise ValueError("replay uses exactly three bug finders")
    hits = sum(finder_hits)
    detectable = hits >= 2
    return ReplayResult(incident, hits, detectable, diff_lines,
                        gap_worth_a_rule=(hits == 0 and diff_lines <= SMALL_DIFF_LINES))


def render_review_md_patch(proposals: list[RuleProposal]) -> str:
    """A REVIEW.md snippet for a human-approved PR (agents never commit rule files)."""
    ok = [p for p in proposals if p.status == "needs_human_approval"]
    if not ok:
        return ""
    lines = ["## Always check (mined from review history; approve in a PR)"]
    lines += [f"- {p.rule_text}  <!-- pattern={p.pattern}; seen in {', '.join(p.prs)} -->" for p in ok]
    return "\n".join(lines) + "\n"
