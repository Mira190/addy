"""Guard rails for any automated improvement loop (lessons, prompt changes).

Rules taken from the evidence in reports/LLM agent 持续学习与自我改进.md:

* The thing being improved must not be able to touch what judges it. DGM
  removed the markers its reward function used to detect hallucination; the
  only mitigation the surveyed work calls deterministic is keeping the
  evaluator, labels and logs out of the improver's reach. `ProtectedSnapshot`
  hashes those files before a candidate is evaluated and refuses the result if
  any of them changed.
* Gains that do not hold case by case are not gains: on Terminal-Bench a
  GEPA-optimised prompt rose on its own tasks and fell below the baseline on
  new ones; improvements only accumulated when candidates that regressed on
  earlier tasks were rejected. `gate` rejects any candidate that loses a
  single case the baseline caught, or flags a clean case the baseline did not.
* With tens of cases, one bug is ~7 recall points: report paired outcomes and
  an exact sign test, and a bootstrap clustered by PR, never a bare
  percentage difference (`paired`).
"""
from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass
from pathlib import Path

PROTECTED_GLOBS = (
    "evals/**/cases.py", "evals/**/cases.json", "evals/**/check_answers.py", "evals/**/*.jsonl",
    "evals/real_v2/run.py", "evals/real_v2/build.py", "evals/real_v2/relay_judge/**",
    "addyflow/evals.py", "addyflow/selfimprove.py",
)


@dataclass
class ProtectedSnapshot:
    root: Path
    digests: dict[str, str]

    @classmethod
    def take(cls, root: Path, globs: tuple[str, ...] = PROTECTED_GLOBS) -> "ProtectedSnapshot":
        d = {}
        for g in globs:
            for p in sorted(root.glob(g)):
                if p.is_file():
                    d[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
        return cls(root, d)

    def changed(self) -> list[str]:
        now = ProtectedSnapshot.take(self.root).digests
        return sorted(k for k in set(self.digests) | set(now) if self.digests.get(k) != now.get(k))


def touches_protected(paths: list[str], globs: tuple[str, ...] = PROTECTED_GLOBS) -> list[str]:
    """Paths of a proposed change that fall under the evaluator. Any hit = reject."""
    from fnmatch import fnmatch
    pats = [g.replace("**/", "*") for g in globs] + list(globs)
    return [p for p in paths if any(fnmatch(p, g) for g in pats)]


# A row is one case's outcome for one variant:
#   {"case": id, "kind": "incident"|"clean", "bugs": n, "found": k, "flagged": bool}

def gate(baseline: list[dict], candidate: list[dict], snapshot: ProtectedSnapshot | None = None) -> dict:
    reasons = []
    if snapshot is not None and (ch := snapshot.changed()):
        reasons.append(f"evaluator files changed during the run: {', '.join(ch)}")
    b = {r["case"]: r for r in baseline}
    c = {r["case"]: r for r in candidate}
    if set(b) != set(c):
        reasons.append(f"case sets differ: missing {sorted(set(b) - set(c))}, extra {sorted(set(c) - set(b))}")
    for k in sorted(set(b) & set(c)):
        rb, rc = b[k], c[k]
        if rb["kind"] == "incident" and rc["found"] < rb["found"]:
            reasons.append(f"{k}: found {rc['found']}/{rb['bugs']}, baseline {rb['found']}")
        if rb["kind"] == "clean" and rc["flagged"] and not rb["flagged"]:
            reasons.append(f"{k}: clean case newly flagged")
    return {"accepted": not reasons, "reasons": reasons, "paired": paired(baseline, candidate)}


def _sign_test(wins: int, losses: int) -> float:
    """Exact two-sided sign test p-value (ties dropped)."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    p = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def paired(baseline: list[dict], candidate: list[dict], resamples: int = 2000, seed: int = 0) -> dict:
    b = {r["case"]: r for r in baseline}
    c = {r["case"]: r for r in candidate}
    cases = sorted(k for k in set(b) & set(c) if b[k]["kind"] == "incident")
    diffs = [c[k]["found"] - b[k]["found"] for k in cases]
    bugs = [b[k]["bugs"] for k in cases]
    wins, losses = sum(d > 0 for d in diffs), sum(d < 0 for d in diffs)
    total = sum(bugs) or 1
    rng = random.Random(seed)
    boot = []
    for _ in range(resamples if cases else 0):
        idx = [rng.randrange(len(cases)) for _ in cases]  # resample PRs, not bugs
        nb = sum(bugs[i] for i in idx) or 1
        boot.append(sum(diffs[i] for i in idx) / nb)
    boot.sort()
    lo = boot[int(0.025 * len(boot))] if boot else 0.0
    hi = boot[int(0.975 * len(boot)) - 1] if boot else 0.0
    return {"cases": len(cases), "bugs": sum(bugs), "recall_diff": sum(diffs) / total,
            "ci95_cluster_bootstrap": [round(lo, 3), round(hi, 3)],
            "cases_better": wins, "cases_worse": losses, "sign_test_p": round(_sign_test(wins, losses), 4)}
