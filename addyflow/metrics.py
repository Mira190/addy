"""Measure the system, not the activity.

* Human effort: "median human approvals per PR (along with the 95th
  percentile), the number of human comments, and how long a PR waits on a
  person. We use the revert and incident rates as a guardrail: if these
  metrics increase, we haven't reduced human time, just relocated it."
  (2114604912520921136)
* Countermeasures: "If you measure the number of PRs merged, then also
  measure reverts and rework." "Measuring the percentage of AI-written code
  isn't a useful goal" (2119332146485891501)
* Noise: how humans reacted to each comment - fixed / rejected / intentional /
  did not matter.
* Ambition (2128026328871952420): "revert rate for verification, time from
  evidence to decision for deciding, and the share of missed-threshold
  experiments you actually kill on time for killing. Revert rate is your slop
  meter ... If you're adding a zero and the revert rate is climbing, go back a
  level and build the checks you skipped."

Input: JSONL of merged PRs:
  {"pr": "123", "merged_at": "2026-11-02", "human_approvals": 1,
   "human_comments": 2, "wait_hours": 3.5, "reverted": false, "incident": false,
   "review_cycles": 1, "reactions": {"fixed": 2, "rejected": 1}}
"""
from __future__ import annotations

import math
import statistics
from typing import Any

from .threads import REACTIONS


def percentile(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    k = (len(s) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summarize(prs: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(prs)
    if n == 0:
        return {"prs": 0}
    approvals = [p.get("human_approvals", 0) for p in prs]
    comments = [p.get("human_comments", 0) for p in prs]
    wait = [p.get("wait_hours", 0.0) for p in prs]
    cycles = [p.get("review_cycles", 0) for p in prs]
    reactions = {r: sum(p.get("reactions", {}).get(r, 0) for p in prs) for r in REACTIONS}
    total_r = sum(reactions.values())
    return {
        "prs": n,
        "human_approvals_median": statistics.median(approvals),
        "human_approvals_p95": percentile(approvals, 0.95),
        "human_comments_median": statistics.median(comments),
        "wait_hours_median": statistics.median(wait),
        "wait_hours_p95": percentile(wait, 0.95),
        "review_cycles_mean": sum(cycles) / n,
        "revert_rate": sum(bool(p.get("reverted")) for p in prs) / n,
        "incident_rate": sum(bool(p.get("incident")) for p in prs) / n,
        "comment_reactions": reactions,
        "comment_fix_rate": (reactions["fixed"] / total_r) if total_r else None,
    }


def compare(before: list[dict[str, Any]], after: list[dict[str, Any]],
            tolerance: float = 0.0) -> dict[str, Any]:
    """Did human effort fall *without* the guardrails rising?"""
    a, b = summarize(before), summarize(after)
    if not a.get("prs") or not b.get("prs"):
        return {"before": a, "after": b, "verdict": "insufficient data"}
    effort_down = (b["human_approvals_median"] <= a["human_approvals_median"]
                   and b["wait_hours_median"] <= a["wait_hours_median"])
    guard_up = (b["revert_rate"] > a["revert_rate"] + tolerance
                or b["incident_rate"] > a["incident_rate"] + tolerance)
    if guard_up:
        verdict = "relocated, not reduced: reverts/incidents rose - go back and build the checks you skipped"
    elif effort_down:
        verdict = "reduced: less human effort with guardrails holding"
    else:
        verdict = "no reduction in human effort"
    return {"before": a, "after": b, "verdict": verdict}


def ambition_signals(prs: list[dict[str, Any]], decisions: list[dict[str, Any]],
                     experiments: list[dict[str, Any]]) -> dict[str, Any]:
    """decisions: {"evidence_at": iso, "decided_at": iso}
    experiments: {"missed_threshold": bool, "killed_by_kill_date": bool}"""
    from datetime import datetime

    lat = [
        (datetime.fromisoformat(d["decided_at"]) - datetime.fromisoformat(d["evidence_at"])).total_seconds() / 3600
        for d in decisions
    ]
    missed = [e for e in experiments if e.get("missed_threshold")]
    return {
        "slop_meter_revert_rate": summarize(prs).get("revert_rate"),
        "evidence_to_decision_hours_median": statistics.median(lat) if lat else None,
        "killed_on_time_share": (sum(bool(e.get("killed_by_kill_date")) for e in missed) / len(missed)) if missed else None,
    }
