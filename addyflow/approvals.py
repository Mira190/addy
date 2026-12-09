"""Human approval, scaled by risk (layer 5).

Reconstructed rules (2114604912520921136, 2124960211287101656, 2125492213903978917):

  * The policy lives in a file in the repo, read from the default branch.
  * A rule: `paths`, optional `if`, a `verdict {claude, seats}`, optional
    `override` list (first matching `if` replaces the verdict), `advisory`
    classifiers (run, decide nothing). "If more than one rule matches, the
    strictest one wins."
  * `seats` = number of people who must approve; "the author can take one of
    those seats". `claude: approve` lets Claude take one seat when Code Review
    passed; `claude: comments` means Claude never approves.
  * "Agent approvals don't count as human approvals."
  * "A PR approval is only good for one commit. If a new commit lands that
    can't be trusted (e.g. an agent pushed something, or someone resolved a
    merge by hand), the PR must be reapproved."
  * "Only authors on the repo's trusted list receive relaxed review
    requirements ... All others require a second person to approve."
  * "if an agent authors a PR the operator of the agent is always counted as
    one of the required reviewers."
  * "Some paths always require another approval -- anything marked as
    sensitive by owners, and any CI workflow file."
  * "start in observe-only mode to gain confidence before enabling it as a
    required check".
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import yaml

from .conditions import ConditionError, Env, evaluate
from .config import any_match

DEFAULT_VERDICT = {"claude": "comments", "seats": 1}


@dataclass
class Verdict:
    claude: str = "comments"  # approve | comments
    seats: int = 1

    @classmethod
    def parse(cls, d: dict[str, Any]) -> "Verdict":
        c = d.get("claude", "comments")
        if c not in ("approve", "comments"):
            raise ValueError(f"verdict.claude must be approve|comments, not {c!r}")
        s = int(d.get("seats", 1))
        if s < 0:
            raise ValueError("verdict.seats must be >= 0")
        return cls(c, s)

    def stricter(self, other: "Verdict") -> "Verdict":
        return Verdict(
            claude="comments" if "comments" in (self.claude, other.claude) else "approve",
            seats=max(self.seats, other.seats),
        )


@dataclass
class Rule:
    purpose: str
    paths: list[str]
    verdict: Verdict
    cond: str | None = None
    overrides: list[tuple[str, Verdict]] = field(default_factory=list)
    advisory: list[str] = field(default_factory=list)


@dataclass
class Policy:
    mode: str = "observe"
    trusted_authors: list[str] = field(default_factory=list)
    rules: list[Rule] = field(default_factory=list)

    @property
    def referenced_classifiers(self) -> set[str]:
        import re
        names: set[str] = set()
        for r in self.rules:
            texts = [r.cond or ""] + [c for c, _ in r.overrides]
            for t in texts:
                names |= set(re.findall(r"\b([a-z_]+/[a-z0-9_]+)", t))
            names |= set(r.advisory)
        return names


def parse_policy(text: str) -> Policy:
    raw = yaml.safe_load(text) or {}
    if raw.get("version") != 1:
        raise ValueError("approvals policy: version must be 1")
    mode = raw.get("mode", "enforce")
    if mode not in ("observe", "enforce"):
        raise ValueError("approvals policy: mode must be observe | enforce")
    rules = []
    for i, r in enumerate(raw.get("rules", [])):
        if "paths" not in r or "verdict" not in r:
            raise ValueError(f"rule {i}: needs paths and verdict")
        rules.append(Rule(
            purpose=r.get("purpose", f"rule {i}"),
            paths=list(r["paths"]),
            verdict=Verdict.parse(r["verdict"]),
            cond=r.get("if"),
            overrides=[(o["if"], Verdict.parse(o["verdict"])) for o in r.get("override", [])],
            advisory=list(r.get("advisory", [])),
        ))
    return Policy(mode=mode, trusted_authors=list(raw.get("trusted_authors", [])), rules=rules)


@dataclass
class Approval:
    user: str
    sha: str
    is_bot: bool = False


@dataclass
class PullRequest:
    author: str
    head_sha: str
    changed_paths: list[str]
    approvals: list[Approval] = field(default_factory=list)
    agent_authored: bool = False
    operator: str | None = None  # the human who ran the agent
    # False when the head commit was pushed by an agent or is a hand-resolved
    # merge: then nobody (not even the author) holds a seat until re-approval.
    head_commit_trusted: bool = True


@dataclass
class Decision:
    decision: str  # "approved" | "needs_human"
    mode: str
    required: Verdict
    seats_filled: list[str]
    missing: list[str]
    matched_rules: list[str]
    claude_approved: bool
    errors: list[str] = field(default_factory=list)

    @property
    def check_conclusion(self) -> str:
        if self.mode == "observe":
            return "neutral"  # report, never block
        return "success" if self.decision == "approved" else "failure"

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "mode": self.mode,
            "check_conclusion": self.check_conclusion,
            "required": {"claude": self.required.claude, "seats": self.required.seats},
            "seats_filled": self.seats_filled,
            "missing": self.missing,
            "matched_rules": self.matched_rules,
            "claude_approved": self.claude_approved,
            "errors": self.errors,
        }


def _safe_eval(expr: str, env: Env, errors: list[str]) -> bool:
    try:
        return evaluate(expr, env)
    except ConditionError as e:
        errors.append(f"{expr!r}: {e}")
        return False  # unparseable -> keep the stricter verdict


def decide(policy: Policy, pr: PullRequest, env: Env, sensitive_paths: list[str],
           code_review_passed: bool) -> Decision:
    errors: list[str] = []
    required: Verdict | None = None
    matched: list[str] = []
    for rule in policy.rules:
        if not any(any_match(p, rule.paths) for p in pr.changed_paths):
            continue
        if rule.cond and not _safe_eval(rule.cond, env, errors):
            continue
        v = rule.verdict
        for cond, ov in rule.overrides:
            if _safe_eval(cond, env, errors):
                v = ov
                break
        matched.append(rule.purpose)
        required = v if required is None else required.stricter(v)
    if required is None:
        required = Verdict.parse(DEFAULT_VERDICT)
        matched.append("(default: no rule matched)")

    author_trusted = pr.author in policy.trusted_authors
    touches_sensitive = any(any_match(p, sensitive_paths) for p in pr.changed_paths)
    # Always a non-author human on sensitive paths or for untrusted authors.
    need_other_human = touches_sensitive or not author_trusted
    if touches_sensitive:
        required = required.stricter(Verdict("comments", 1))

    valid_humans = sorted({a.user for a in pr.approvals if not a.is_bot and a.sha == pr.head_sha})
    filled: list[str] = []
    # The author holds a seat only for a commit they can vouch for.
    if pr.head_commit_trusted and not pr.agent_authored:
        filled.append(f"author:{pr.author}")
    elif pr.author in valid_humans:
        filled.append(f"author:{pr.author}")
    others = [u for u in valid_humans if u != pr.author]
    filled += [f"human:{u}" for u in others]

    claude_ok = required.claude == "approve" and code_review_passed
    if claude_ok:
        filled.append("claude")

    missing: list[str] = []
    if len(filled) < required.seats:
        missing.append(f"{required.seats - len(filled)} more approval(s)")
    if need_other_human and not others:
        why = "sensitive path" if touches_sensitive else f"author {pr.author!r} is not on the trusted list"
        missing.append(f"a human other than the author ({why})")
    if pr.agent_authored:
        op = pr.operator
        if not op:
            missing.append("agent-authored PR has no operator on record")
        elif op not in valid_humans and op != pr.author:
            missing.append(f"operator {op!r} must approve the agent's PR")
        elif op == pr.author and op not in valid_humans:
            missing.append(f"operator {op!r} must approve the latest commit")
    return Decision(
        decision="approved" if not missing else "needs_human",
        mode=policy.mode, required=required, seats_filled=filled, missing=missing,
        matched_rules=matched, claude_approved=claude_ok, errors=errors,
    )
