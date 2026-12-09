"""Review the reviewer: incident-based evals, clean controls, stage recall.

Reconstructed from (2114604912520921136, 2122590683055993308):
  * "We use incidents as an evaluation metric ... incident-causing PRs ...
    engineers ... verify the location and correctness of each bug. The review
    system is evaluated daily against this collection."
  * "They recreate the repo to the state at the time of review for each
    example, and provide a one-sentence answer key ... Only findings that
    correctly describe the bug in question get points."
  * "They use merged and stable changes as a control to prevent over-flagging."
  * "Their tuning set is split out from the fixed test set"
  * "evaluated the recall rate for raw findings, post-verification, and final
    review separately. This lets them see if the system is losing bugs"
  * "tunes recall up to the point where the next improvement would be
    overfitting to the eval"
  * "Rescore the reviewer any time you change its prompts, tools or model"
  * Also track cycles-to-pass, not just recall.

Dataset (JSONL), one case per line:
  {"id": "INC-1", "kind": "incident", "intent": "...", "diff": "<unified diff>",
   "files": {"path": "<content at head>"},
   "answer": {"file": "src/a.py", "line": 42, "key": "one-sentence answer key",
              "keywords": ["tenant"], "keywords_any": ["scope", "filter"],
              "line_end": 44}}   # line_end optional: the bug spans a region
  {"id": "CLEAN-7", "kind": "clean", "diff": "...", "files": {...}}
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .diff import parse
from .models import Finding, Severity
from .review.engine import Ledger, ReviewInput, Reviewer

Judge = Callable[[Finding, dict[str, Any]], bool]


def keyword_judge(f: Finding, answer: dict[str, Any], line_window: int = 5) -> bool:
    """Point only for a finding at the right place that describes the bug.

    Place: within `line_window` of `line`, or of the span `line`..`line_end`
    when the bug is a region (a retry loop, a transaction) rather than a line;
    a finding citing the loop's except-clause describes the same bug.
    Description: every word in `keywords`, and at least one in `keywords_any`.
    """
    lo = int(answer["line"])
    hi = int(answer.get("line_end", lo))
    if f.file != answer["file"] or not (lo - line_window <= f.line <= hi + line_window):
        return False
    text = f"{f.title} {f.body} {f.bug_class}".lower()
    if not all(k.lower() in text for k in answer.get("keywords", [])):
        return False
    anyk = [k.lower() for k in answer.get("keywords_any", [])]
    return any(k in text for k in anyk) if anyk else True


def split(case_id: str, test_fraction: float = 0.5) -> str:
    """Deterministic tune/test split by id hash: a case never changes side."""
    h = int(hashlib.sha256(case_id.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "test" if h < test_fraction else "tune"


@dataclass
class CaseResult:
    id: str
    kind: str
    split: str
    hit: dict[str, bool] = field(default_factory=dict)  # stage -> found the answer
    important_on_clean: int = 0
    findings_final: int = 0


@dataclass
class EvalReport:
    cases: list[CaseResult]

    def _sel(self, kind: str, which: str | None) -> list[CaseResult]:
        return [c for c in self.cases if c.kind == kind and (which is None or c.split == which)]

    def recall(self, stage: str, which: str | None = None) -> float | None:
        inc = self._sel("incident", which)
        return sum(c.hit.get(stage, False) for c in inc) / len(inc) if inc else None

    def clean_flag_rate(self, which: str | None = None) -> float | None:
        cl = self._sel("clean", which)
        return sum(c.important_on_clean > 0 for c in cl) / len(cl) if cl else None

    def lost_between_stages(self) -> list[str]:
        out = []
        for c in self._sel("incident", None):
            if c.hit.get("raw") and not c.hit.get("final"):
                where = "verification" if not c.hit.get("verified") else "filter/rank"
                out.append(f"{c.id}: found in raw, lost in {where}")
        return out

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {}
        for which in ("tune", "test"):
            d[which] = {
                "recall_raw": self.recall("raw", which),
                "recall_verified": self.recall("verified", which),
                "recall_final": self.recall("final", which),
                "clean_flag_rate": self.clean_flag_rate(which),
                "incidents": len(self._sel("incident", which)),
                "clean": len(self._sel("clean", which)),
            }
        d["lost_between_stages"] = self.lost_between_stages()
        return d


def load_cases(path: Path) -> list[dict[str, Any]]:
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def _line_counter(files: dict[str, str]) -> Callable[[str], int | None]:
    return lambda p: len(files[p].splitlines()) if p in files else None


def run(cases: Iterable[dict[str, Any]], reviewer: Reviewer, judge: Judge = keyword_judge,
        only_split: str | None = None) -> EvalReport:
    results = []
    for case in cases:
        which = split(case["id"])
        if only_split and which != only_split:
            continue
        files = case.get("files", {})
        diff = parse(case["diff"])
        ctx = "\n\n".join(f"=== {p} ===\n" + "\n".join(f"{i + 1}: {l}" for i, l in enumerate(t.splitlines()))
                          for p, t in files.items())
        inp = ReviewInput(
            diff=diff, intent=case.get("intent", ""), files_context=ctx,
            head_line_count=_line_counter(files),
        )
        res = reviewer.review(inp, Ledger())
        cr = CaseResult(case["id"], case["kind"], which, findings_final=len(res.findings))
        if case["kind"] == "incident":
            for stage in ("raw", "verified", "final"):
                cr.hit[stage] = any(judge(f, case["answer"]) for f in res.stages.get(stage, []))
        else:
            cr.important_on_clean = sum(1 for f in res.findings if f.severity is Severity.IMPORTANT)
        results.append(cr)
    return EvalReport(results)
