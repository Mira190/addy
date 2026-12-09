"""Merge gate: combine every layer into one mergeable/blocked verdict.

Layers (2114604912520921136): 1 pre-PR verification, 2 AI review on every PR,
3 security review that can block, 4 automated checks that block, 5 human
approval scaled by risk. Layers 6-7 (merge queue, flags, staged rollout,
rollback) happen after this gate and are checked by `rollout_readiness`.

"When nothing blocks merge and ship." (2109358790298787931)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class GateInput:
    head_sha: str
    verify: dict[str, Any] | None  # VerifyReport.to_dict() for the head tree
    review: dict[str, Any] | None  # ReviewResult.to_dict() for head
    security: dict[str, Any] | None
    open_threads: list[dict[str, Any]] = field(default_factory=list)
    ci_checks: dict[str, str] = field(default_factory=dict)  # name -> success|failure|pending
    approvals: dict[str, Any] | None = None  # approvals.Decision.to_dict()
    pr_body: str = ""


PR_TEMPLATE_SECTIONS = ("testing", "risk", "how to revert")


@dataclass
class GateResult:
    mergeable: bool
    blockers: list[str]
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {"mergeable": self.mergeable, "blockers": self.blockers, "warnings": self.warnings}


def evaluate(inp: GateInput) -> GateResult:
    b: list[str] = []
    w: list[str] = []
    # 1. evidence that the change was run
    if not inp.verify:
        b.append("no verification evidence for this content")
    elif not inp.verify.get("passed"):
        failed = [e["name"] for e in inp.verify.get("evidence", []) if not e["passed"]]
        b.append(f"verification failed: {', '.join(failed) or 'unknown'}")
    if inp.verify and inp.verify.get("escalate_to_human"):
        b.append("checks failed 3 rounds in a row: a human must look at the approach")
    if inp.verify and inp.verify.get("flaky"):
        w.append("flaky checks: " + ", ".join(inp.verify["flaky"]))
    # 2/3. reviews ran on this commit and nothing is left open
    for name, res in (("code review", inp.review), ("security review", inp.security)):
        if res is None:
            b.append(f"{name} has not run on {inp.head_sha[:12]}")
        elif res.get("status") == "re-evaluate":
            b.append(f"{name}: cycle limit reached; re-evaluate the approach")
        elif res.get("errors"):
            b.append(f"{name} incomplete ({len(res['errors'])} model call(s) failed): re-run it")
    if inp.open_threads:
        b.append(f"{len(inp.open_threads)} review thread(s) open: fix them or resolve each with a reason")
    # 4. CI
    bad = sorted(n for n, s in inp.ci_checks.items() if s != "success")
    if bad:
        b.append("CI not green: " + ", ".join(bad))
    body = inp.pr_body.lower()
    missing = [s for s in PR_TEMPLATE_SECTIONS if s not in body]
    if missing:
        b.append("PR description lacks: " + ", ".join(missing))
    # 5. approvals
    if inp.approvals is None:
        b.append("approval policy not evaluated")
    elif inp.approvals.get("mode") == "observe":
        w.append(f"approvals in observe mode would say: {inp.approvals.get('decision')} "
                 f"{inp.approvals.get('missing') or ''}".rstrip())
    elif inp.approvals.get("decision") != "approved":
        b.append("approvals: " + "; ".join(inp.approvals.get("missing", [])))
    return GateResult(mergeable=not b, blockers=b, warnings=w)


@dataclass
class Rollout:
    feature_flag: str | None
    internal_first: bool
    staged: bool
    revert_command: str | None


def rollout_readiness(r: Rollout) -> list[str]:
    """Layers 6-7: "Create a one-step revert mechanism", flags, internal users
    first, staged rollout. Returns what is missing."""
    gaps = []
    if not r.revert_command:
        gaps.append("no one-step revert")
    if not r.feature_flag:
        gaps.append("no feature flag (cannot disable without a deploy)")
    if not r.internal_first:
        gaps.append("not launched to internal users first")
    if not r.staged:
        gaps.append("no staged rollout (latest -> stable)")
    return gaps
