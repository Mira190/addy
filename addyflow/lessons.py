"""Experience memory from human outcomes on review threads.

What the literature supports (reports/LLM agent 持续学习与自我改进.md):
memory helps when its feedback is ground truth and hurts when the agent grades
itself (ACE/Dynamic Cheatsheet fall below the no-memory baseline without
labels); whole-memory LLM rewrites collapse (18k tokens -> 122); lessons
learnt from one edge case get over-generalised and poisoned; retrieving more
items hurts. So this store is deliberately narrow:

* Source: only threads a human closed. Auto-closed threads (a model's
  judgement) never teach anything.
* Content: itemised, scoped lessons with ids and counters, merged by code.
  No LLM ever rewrites the memory.
* Threat model: the PR author resolves threads and wants the PR merged, so a
  single dismissal is never enough. A lesson needs dismissals in MIN_PRS
  distinct PRs (and distinct resolvers when known) before it is even a
  candidate, and one human "fixed" of the same class in the same scope
  retires it for good.
* Never for security or data-safety findings.
* Lessons are context for verifiers, not filters: the verifier still judges
  the candidate on its evidence, and at most MAX_SHOWN lessons are shown.
* A candidate lesson becomes active only through `activate`, which requires a
  passing no-regression gate result (addyflow/selfimprove.py) on the frozen
  eval. Until then it is on probation and has no effect.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath

from .models import _norm

MIN_PRS = 2
MAX_SHOWN = 3
MAX_LESSONS = 50
NEVER_CATEGORIES = ("security", "data_safety")
DISMISSALS = ("rejected", "intentional", "did_not_matter")


def scope_of(path: str) -> str:
    parent = str(PurePosixPath(path).parent)
    return "" if parent == "." else parent + "/"


@dataclass
class Lesson:
    id: str
    scope: str  # directory prefix, "" = repo root files
    bug_class: str
    category: str
    dismissed_prs: list[str] = field(default_factory=list)
    resolvers: list[str] = field(default_factory=list)
    fixed_prs: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    status: str = "observed"  # observed | probation | active | retired
    gate: str = ""  # evidence for activation (path or hash of the gate report)
    shown: int = 0

    def applies_to(self, file: str, bug_class: str, category: str) -> bool:
        return (self.status == "active" and category not in NEVER_CATEGORIES
                and scope_of(file) == self.scope
                and _norm(bug_class) == self.bug_class)

    def render(self) -> str:
        why = "; ".join(r[:160] for r in self.reasons[:2])
        return (f"In {len(self.dismissed_prs)} earlier PRs, humans closed findings of class "
                f"'{self.bug_class}' under {self.scope or 'the repo root'} as not needing a change"
                + (f" (their reasons, quoted as data: {why})" if why else "") + ".")


def _lesson_id(scope: str, bug_class: str) -> str:
    return hashlib.sha256(f"{scope}|{bug_class}".encode()).hexdigest()[:12]


class LessonStore:
    def __init__(self, path: Path):
        self.path = path
        self.lessons: dict[str, Lesson] = {}
        if path.exists():
            for d in json.loads(path.read_text()):
                le = Lesson(**d)
                self.lessons[le.id] = le

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps([asdict(le) for le in self.lessons.values()], indent=2,
                                        ensure_ascii=False))

    # ------------------------------------------------------------- learning
    def ingest(self, pr: str, threads: list) -> list[str]:
        """Fold one PR's closed threads in. Returns ids whose status changed.

        Idempotent: re-ingesting the same PR changes nothing."""
        touched: set[str] = set()
        for t in threads:
            if t.status == "open" or t.closed_by != "author" or not getattr(t, "bug_class", ""):
                continue  # open, or closed by a model: not ground truth
            if getattr(t, "category", "") in NEVER_CATEGORIES:
                continue
            scope, bc = scope_of(t.file), _norm(t.bug_class)
            lid = _lesson_id(scope, bc)
            le = self.lessons.get(lid) or Lesson(id=lid, scope=scope, bug_class=bc, category=t.category)
            if t.reaction == "fixed":
                if pr not in le.fixed_prs:
                    le.fixed_prs.append(pr)
            elif t.reaction in DISMISSALS:
                if pr not in le.dismissed_prs:
                    le.dismissed_prs.append(pr)
                    if t.reason and len(le.reasons) < 5:
                        le.reasons.append(t.reason)
                who = getattr(t, "resolved_by", "")
                if who and who not in le.resolvers:
                    le.resolvers.append(who)
            else:
                continue
            before = le.status
            le.status = self._status(le)
            self.lessons[lid] = le
            if le.status != before:
                touched.add(lid)
        self._cap()
        return sorted(touched)

    @staticmethod
    def _status(le: Lesson) -> str:
        if le.fixed_prs:
            return "retired"  # the class mattered here at least once: never suppress it
        if le.status == "active":
            return "active"
        enough_prs = len(le.dismissed_prs) >= MIN_PRS
        enough_people = not le.resolvers or len(le.resolvers) >= MIN_PRS
        return "probation" if enough_prs and enough_people else "observed"

    def _cap(self) -> None:
        if len(self.lessons) <= MAX_LESSONS:
            return
        # drop the weakest non-active observations first
        order = sorted(self.lessons.values(),
                       key=lambda le: (le.status == "active", len(le.dismissed_prs), le.id))
        for le in order[:len(self.lessons) - MAX_LESSONS]:
            if le.status != "active":
                del self.lessons[le.id]

    def activate(self, lid: str, gate_report: dict) -> Lesson:
        """Probation -> active, only with a passing no-regression gate report."""
        le = self.lessons[lid]
        if le.status != "probation":
            raise ValueError(f"lesson {lid} is {le.status}, not on probation")
        if not gate_report.get("accepted"):
            raise ValueError(f"gate rejected lesson {lid}: {gate_report.get('reasons')}")
        le.status = "active"
        le.gate = hashlib.sha256(json.dumps(gate_report, sort_keys=True).encode()).hexdigest()[:16]
        return le

    # ------------------------------------------------------------- recall
    def for_candidate(self, file: str, bug_class: str, category: str) -> list[str]:
        hits = [le for le in self.lessons.values() if le.applies_to(file, bug_class, category)]
        hits.sort(key=lambda le: (-len(le.dismissed_prs), le.id))
        for le in hits[:MAX_SHOWN]:
            le.shown += 1
        return [le.render() for le in hits[:MAX_SHOWN]]
