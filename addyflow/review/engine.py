"""The multi-agent review: find -> verify -> filter -> rank -> post.

Reconstructed from "How the Claude Code team does code review"
(2114604912520921136) and the verification write-up (2122590683055993308):

  * "Multiple agents run in parallel to hunt for bugs"
  * "A separate vote decides if a finding is valid or a false positive, only
    confirming the findings that have enough votes"
  * "Findings that are only style/diagnostics/cleanup related are filtered out"
  * "inline comments, ordered by severity level and marked as: Important, Nit,
    Pre-existing"
  * Convergence: "Limit the number of cycles ... re-evaluate the approach after
    three cycles. Limit re-review to just diff after the initial cycles.
    Specify the class of bugs ... Avoid re-reporting issues already observed."

Every stage's output is kept in `ReviewResult.stages`, because the eval needs
recall measured "for raw findings, post-verification, and final review
separately" to see whether a later stage loses bugs an earlier one found.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..config import Config, any_match
from ..diff import Diff
from ..llm import Backend
from ..models import NON_BUG_CATEGORIES, Finding, Severity
from . import prompts
from .rulefiles import RuleContext

LineCounter = Callable[[str], "int | None"]  # path at head -> number of lines


@dataclass
class ReviewInput:
    diff: Diff
    intent: str = ""
    rules: RuleContext = field(default_factory=RuleContext)
    checklist: str = ""
    files_context: str = ""
    head_line_count: LineCounter = lambda path: None
    incremental_diff: Diff | None = None  # diff since last reviewed head


@dataclass
class Ledger:
    """Per-PR convergence state, persisted between review cycles."""

    cycles: int = 0
    last_reviewed_head: str = ""
    seen: dict[str, str] = field(default_factory=dict)  # fingerprint -> title

    @classmethod
    def load(cls, path: Path) -> "Ledger":
        if not path.exists():
            return cls()
        return cls(**json.loads(path.read_text()))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.__dict__, indent=2, sort_keys=True))


@dataclass
class ReviewResult:
    status: str  # "clean" | "findings" | "re-evaluate"
    findings: list[Finding]
    cycle: int
    stages: dict[str, list[Finding]] = field(default_factory=dict)
    dropped: list[tuple[str, str]] = field(default_factory=list)  # (fingerprint, reason)
    reviewed_scope: str = "full"

    @property
    def important(self) -> list[Finding]:
        return [f for f in self.findings if f.severity is Severity.IMPORTANT]

    @property
    def passed(self) -> bool:
        """pass = no Important finding open (same definition as the built-in
        claude/code_review classifier: "A review finished with no Important
        finding open")."""
        return self.status != "re-evaluate" and not self.important

    def summary(self) -> str:
        if self.status == "re-evaluate":
            return (
                f"Review cycle limit reached ({self.cycle - 1} cycles). Re-evaluate the approach "
                "before asking for another review: repeated rounds are finding old bugs, not new ones."
            )
        if not self.findings:
            return "No issues found. (0 findings)"
        counts = {s: sum(1 for f in self.findings if f.severity is s) for s in Severity}
        head = (
            f"{len(self.findings)} findings: {counts[Severity.IMPORTANT]} important, "
            f"{counts[Severity.PRE_EXISTING]} pre-existing, {counts[Severity.NIT]} nit."
        )
        classes = sorted({f.bug_class for f in self.important})
        if classes:
            head += " Bug classes to fix everywhere they occur: " + "; ".join(classes) + "."
        return head

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "passed": self.passed,
            "cycle": self.cycle,
            "reviewed_scope": self.reviewed_scope,
            "summary": self.summary(),
            "findings": [f.to_dict() for f in self.findings],
            "stage_counts": {k: len(v) for k, v in self.stages.items()},
            "dropped": [{"fingerprint": fp, "reason": r} for fp, r in self.dropped],
        }

    def to_markdown(self) -> str:
        icon = {Severity.IMPORTANT: "🔴 Important", Severity.NIT: "🟡 Nit",
                Severity.PRE_EXISTING: "🟣 Pre-existing"}
        lines = [f"## Code review (cycle {self.cycle}, {self.reviewed_scope} diff)", "", self.summary(), ""]
        for f in self.findings:
            lines.append(f"### {icon[f.severity]} — `{f.file}:{f.line}` — {f.title}")
            lines.append(f"*Bug class:* {f.bug_class}  ·  *votes:* {f.votes_valid}/{f.votes_valid + f.votes_invalid}")
            lines.append("")
            lines.append(f.body)
            if f.suggested_fix:
                lines += ["", f"**Suggested fix:** {f.suggested_fix}"]
            if f.citations:
                lines += ["", "Evidence: " + ", ".join(f"`{c}`" for c in f.citations)]
            lines.append("")
        return "\n".join(lines)


def _dedupe(cands: list[Finding], window: int = 3) -> list[Finding]:
    kept: list[Finding] = []
    for c in sorted(cands, key=lambda f: (f.file, f.line)):
        dup = next(
            (k for k in kept if k.file == c.file and abs(k.line - c.line) <= window
             and k.bug_class.strip().lower() == c.bug_class.strip().lower()),
            None,
        )
        if dup is None:
            kept.append(c)
        else:
            if len(c.body) > len(dup.body):
                dup.body, dup.title = c.body, c.title
            dup.lens = ",".join(sorted(set(dup.lens.split(",")) | {c.lens}))
            dup.citations = sorted(set(dup.citations) | set(c.citations))
    return kept


class Reviewer:
    def __init__(self, backend: Backend, cfg: Config, lenses: list[str] | None = None,
                 max_workers: int = 8):
        self.backend = backend
        self.cfg = cfg
        spec = cfg.level_spec
        self.lenses = lenses or spec["lenses"]
        self.n_verifiers = spec["verifiers"]
        self.quorum = spec["quorum"]
        self.max_workers = max_workers

    # ---- stage 1: find ---------------------------------------------------
    def _find(self, inp: ReviewInput, diff: Diff, ledger: Ledger) -> list[Finding]:
        already = sorted(ledger.seen.values())
        shared = prompts.finder_shared(
            intent=inp.intent, rules=inp.rules.render(), checklist=inp.checklist,
            diff_text=diff.raw, files_context=inp.files_context,
        )

        def run(lens: str) -> list[Finding]:
            out = self.backend.complete_json(
                role=f"finder:{lens}", system=prompts.FINDER_SYSTEM,
                prompt=prompts.finder_prompt(lens=lens, already_reported=already),
                shared=shared, schema=prompts.FINDER_SCHEMA, effort=self.cfg.effort,
            )
            found = []
            for d in out.get("findings", []):
                found.append(Finding(
                    file=d["file"], line=int(d["line"]), title=d["title"], body=d["body"],
                    bug_class=d["bug_class"], category=d.get("category", "correctness"),
                    severity=Severity(d.get("severity", "important")),
                    suggested_fix=d.get("suggested_fix", ""), lens=lens,
                    citations=list(d.get("citations", [])),
                ))
            return found

        with ThreadPoolExecutor(self.max_workers) as ex:
            return [f for batch in ex.map(run, self.lenses) for f in batch]

    # ---- stage 2: verify by vote ----------------------------------------
    def _verify(self, inp: ReviewInput, diff: Diff, cands: list[Finding]) -> list[Finding]:
        jobs = [(c, i) for c in cands for i in range(self.n_verifiers)]
        shared = prompts.verifier_shared(
            rules=inp.rules.render(), files_context=inp.files_context, diff_text=diff.raw,
        )

        def run(job):
            c, i = job
            out = self.backend.complete_json(
                role=f"verifier:{i}", system=prompts.VERIFIER_SYSTEM,
                prompt=prompts.verifier_prompt(finding=c.to_dict()),
                shared=shared, schema=prompts.VERIFIER_SCHEMA, effort=self.cfg.effort,
            )
            return c, bool(out.get("valid")), out.get("reason", "")

        with ThreadPoolExecutor(self.max_workers) as ex:
            for c, valid, reason in ex.map(run, jobs):
                if valid:
                    c.votes_valid += 1
                else:
                    c.votes_invalid += 1
                c.verifier_notes.append(("valid: " if valid else "invalid: ") + reason)
        return [c for c in cands if c.votes_valid >= self.quorum]

    # ---- stage 3: filter -------------------------------------------------
    def _filter(self, inp: ReviewInput, cands: list[Finding], ledger: Ledger,
                dropped: list[tuple[str, str]]) -> list[Finding]:
        ignore = list(self.cfg.ignore_paths) + inp.rules.ignored_globs
        out = []
        for f in cands:
            reason = None
            if f.category in NON_BUG_CATEGORIES:
                reason = f"non-bug category: {f.category}"
            elif any_match(f.file, ignore):
                reason = "ignored path"
            elif f.fingerprint in ledger.seen:
                reason = "already reported in an earlier cycle"
            else:
                n = inp.head_line_count(f.file)
                if n is None:
                    reason = "cited file does not exist at head"
                elif not (1 <= f.line <= n):
                    reason = f"cited line {f.line} outside file (1..{n})"
            if reason:
                dropped.append((f.fingerprint, reason))
            else:
                out.append(f)
        return out

    # ---- stage 4: classify + rank ---------------------------------------
    def _rank(self, inp: ReviewInput, cands: list[Finding]) -> list[Finding]:
        for f in cands:
            fd = inp.diff.file(f.file)
            introduced = fd is not None and (fd.status == "added" or inp.diff.is_added_line(f.file, f.line, slack=2))
            if not introduced:
                f.severity = Severity.PRE_EXISTING
        cap = inp.rules.nit_cap_override
        cap = self.cfg.nit_cap if cap is None else cap
        nits = [f for f in cands if f.severity is Severity.NIT]
        nits.sort(key=lambda f: -f.votes_valid)
        keep_nits = {id(f) for f in nits[:cap]}
        cands = [f for f in cands if f.severity is not Severity.NIT or id(f) in keep_nits]
        return sorted(cands, key=lambda f: (f.severity.rank, -f.votes_valid, f.file, f.line))

    def review(self, inp: ReviewInput, ledger: Ledger) -> ReviewResult:
        cycle = ledger.cycles + 1
        if ledger.cycles >= self.cfg.max_cycles:
            return ReviewResult(status="re-evaluate", findings=[], cycle=cycle)
        scope_diff, scope = inp.diff, "full"
        if ledger.cycles >= 1 and inp.incremental_diff is not None:
            scope_diff, scope = inp.incremental_diff, "incremental"
        dropped: list[tuple[str, str]] = []
        raw = self._find(inp, scope_diff, ledger)
        deduped = _dedupe(raw)
        verified = self._verify(inp, scope_diff, deduped)
        filtered = self._filter(inp, verified, ledger, dropped)
        final = self._rank(inp, filtered)
        ledger.cycles = cycle
        for f in final:
            ledger.seen[f.fingerprint] = f"{f.file}: {f.title} [{f.bug_class}]"
        return ReviewResult(
            status="findings" if final else "clean",
            findings=final,
            cycle=cycle,
            stages={"raw": raw, "deduped": deduped, "verified": verified, "final": final},
            dropped=dropped,
            reviewed_scope=scope,
        )
