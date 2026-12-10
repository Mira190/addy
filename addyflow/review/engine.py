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
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from ..config import Config, any_match
from ..diff import Diff
from ..llm import Backend, NeedsRerun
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
    status: str  # "clean" | "findings" | "incomplete" | "re-evaluate"
    findings: list[Finding]
    cycle: int
    stages: dict[str, list[Finding]] = field(default_factory=dict)
    dropped: list[tuple[str, str]] = field(default_factory=list)  # (fingerprint, reason)
    reviewed_scope: str = "full"
    errors: list[str] = field(default_factory=list)  # model calls that failed

    @property
    def important(self) -> list[Finding]:
        return [f for f in self.findings if f.severity is Severity.IMPORTANT]

    @property
    def passed(self) -> bool:
        """pass = no Important finding open (same definition as the built-in
        claude/code_review classifier: "A review finished with no Important
        finding open")."""
        return self.status not in ("re-evaluate", "incomplete") and not self.important

    def summary(self) -> str:
        if self.status == "re-evaluate":
            return (
                f"Review cycle limit reached ({self.cycle - 1} cycles). Re-evaluate the approach "
                "before asking for another review: repeated rounds are finding old bugs, not new ones."
            )
        if self.status == "incomplete" and not self.findings:
            return ("Review incomplete: " + "; ".join(self.errors) +
                    ". Not a pass: part of the change was not reviewed. Re-run the review.")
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
            "errors": list(self.errors),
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


_CITE = re.compile(r"^`?([^\s:`]+):(\d+)(?:-(\d+))?`?$")
_STOP = frozenset("a an the and or of to in on is are be by for with not no its it this that can from "
                  "after before into via so as at".split())


def _words(f: Finding) -> set[str]:
    text = f"{f.bug_class} {f.title}".lower()
    words = (w for w in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", text) if w not in _STOP and len(w) > 2)
    return {w[:-1] if w.endswith("s") and not w.endswith("ss") else w for w in words}  # crude plural fold


def _same_bug(a: Finding, b: Finding, window: int, wide_window: int) -> bool:
    """Lenses describe one bug in different words ("unit mismatch" vs "unit
    mismatch (seconds vs milliseconds)"), so an exact bug_class match is too
    strict: measured on a Sonnet-backed eval it let the same bug through 2-3
    times. Same file, near line, and either a matching/contained bug class or
    clearly overlapping wording; very similar wording may sit a few lines
    further apart (a retry loop cited at its call vs its except clause)."""
    if a.file != b.file:
        return False
    d = abs(a.line - b.line)
    ca, cb = _norm_class(a.bug_class), _norm_class(b.bug_class)
    wa, wb = _words(a), _words(b)
    jac = len(wa & wb) / len(wa | wb) if wa | wb else 0.0
    if d <= window and (ca == cb or _contains(ca, cb) or jac >= 0.4):
        return True
    if d <= 1 and jac >= 0.25:  # same line, partial overlap: measured 0.31 for one bug, 0.0 for two
        return True
    return d <= wide_window and jac >= 0.6


def _contains(a: frozenset[str], b: frozenset[str]) -> bool:
    """One bug class is a more specific wording of the other. The shorter must
    carry at least two words: "nit" inside "nit b" is not the same bug."""
    small, big = (a, b) if len(a) <= len(b) else (b, a)
    return len(small) >= 2 and small <= big


def _norm_class(c: str) -> frozenset[str]:
    return frozenset(w for w in re.findall(r"[a-z0-9]+", c.lower()) if w not in _STOP)


def _dedupe(cands: list[Finding], window: int = 3, wide_window: int = 10) -> list[Finding]:
    """Group candidates that describe one bug; return one finding per group.

    Two rules beyond `_same_bug`, both from the click eval, where two
    copy-pasted bugs (overline at 574, italic at 576) shared a bug class and
    one lens cited italic at 574, so the overline bug was merged away:

    - cannot-link: a finder lists each distinct defect once, so two findings
      from the same lens are never the same bug;
    - the group speaks with its medoid (the member whose wording agrees most
      with the others), not with whichever member sorted first, so one
      mis-cited member cannot relabel the group.

    Inputs are not mutated: stages["raw"] keeps what each lens said.
    """
    groups: list[list[Finding]] = []
    for c in sorted(cands, key=lambda f: (f.file, f.line)):
        best, best_jac = None, -1.0
        for g in groups:
            if c.lens and any(m.lens == c.lens for m in g):
                continue
            if any(_same_bug(m, c, window, wide_window) for m in g):
                jac = max(_jaccard(m, c) for m in g)
                if jac > best_jac:
                    best, best_jac = g, jac
        if best is None:
            groups.append([c])
        else:
            best.append(c)
    return [_merge(g) for g in groups]


def _jaccard(a: Finding, b: Finding) -> float:
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa | wb else 0.0


def _merge(g: list[Finding]) -> Finding:
    if len(g) == 1:
        return replace(g[0], citations=list(g[0].citations), verifier_notes=list(g[0].verifier_notes))
    med = max(g, key=lambda m: (sum(_jaccard(m, o) for o in g if o is not m), len(m.body)))
    cites = set().union(*(m.citations for m in g)) | {f"{m.file}:{m.line}" for m in g if m.line != med.line}
    return replace(med, lens=",".join(sorted({m.lens for m in g})), citations=sorted(cites),
                   verifier_notes=list(med.verifier_notes))


class Reviewer:
    def __init__(self, backend: Backend, cfg: Config, lenses: list[str] | None = None,
                 max_workers: int = 8, early_stop: bool = True, lessons=None,
                 verifier_system: str | None = None):
        self.backend = backend
        self.lessons = lessons  # addyflow.lessons.LessonStore (active lessons only take effect)
        self.cfg = cfg
        spec = cfg.level_spec
        self.lenses = lenses or spec["lenses"]
        self.n_verifiers = spec["verifiers"]
        self.quorum = spec["quorum"]
        self.max_workers = max_workers
        self.early_stop = early_stop
        self.verifier_system = verifier_system or prompts.VERIFIER_SYSTEM

    # ---- stage 1: find ---------------------------------------------------
    def _find(self, inp: ReviewInput, diff: Diff, ledger: Ledger,
              errors: list[str] | None = None) -> list[Finding]:
        already = sorted(ledger.seen.values())
        shared = prompts.finder_shared(
            intent=inp.intent, rules=inp.rules.render(), checklist=inp.checklist,
            diff_text=diff.raw, files_context=inp.files_context,
        )

        def run(lens: str) -> list[Finding]:
            try:
                return _run(lens)
            except NeedsRerun:
                raise
            except Exception as e:  # noqa: BLE001 - one failed lens must not sink the others
                if errors is not None:
                    errors.append(f"finder:{lens} failed: {type(e).__name__}: {e}")
                return []

        def _run(lens: str) -> list[Finding]:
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
    def _verify(self, inp: ReviewInput, diff: Diff, cands: list[Finding],
                errors: list[str] | None = None) -> list[Finding]:
        shared = prompts.verifier_shared(
            rules=inp.rules.render(), files_context=inp.files_context, diff_text=diff.raw,
        )

        def run(job):
            c, i = job
            try:
                return _run(job)
            except NeedsRerun:
                raise
            except Exception as e:  # noqa: BLE001 - a failed vote is an abstention, recorded
                if errors is not None:
                    errors.append(f"verifier:{i} on {c.file}:{c.line} failed: {type(e).__name__}: {e}")
                return c, None, ""

        def _run(job):
            c, i = job
            out = self.backend.complete_json(
                role=f"verifier:{i}", system=self.verifier_system,
                prompt=prompts.verifier_prompt(
                    finding=c.to_dict(),
                    history=self.lessons.for_candidate(c.file, c.bug_class, c.category) if self.lessons else None),
                shared=shared, schema=prompts.VERIFIER_SCHEMA, effort=self.cfg.effort,
            )
            return c, bool(out.get("valid")), out.get("reason", "")

        # Votes are cast in rounds and stop once the majority is settled: with
        # 3 voters and quorum 2, two agreeing votes decide, and the third is
        # only asked for on a split. The keep/drop verdict is identical to
        # casting every vote (a settled majority cannot flip; checked
        # exhaustively for n<=7). Vote counts are lower, and an error a skipped
        # vote would have hit is never recorded.
        n, q = self.n_verifiers, self.quorum
        issued = {id(c): 0 for c in cands}

        def settled(c: Finding) -> bool:
            return c.votes_valid >= q or c.votes_invalid > n - q

        pending = list(cands)
        with ThreadPoolExecutor(self.max_workers) as ex:
            while pending:
                jobs = []
                for c in pending:
                    k = n - issued[id(c)]
                    if self.early_stop:
                        k = min(k, q - c.votes_valid, (n - q + 1) - c.votes_invalid)
                    jobs += [(c, issued[id(c)] + j) for j in range(max(k, 0))]
                    issued[id(c)] += max(k, 0)
                for c, valid, reason in ex.map(run, jobs):
                    if valid is None:
                        continue
                    if valid:
                        c.votes_valid += 1
                    else:
                        c.votes_invalid += 1
                    c.verifier_notes.append(("valid: " if valid else "invalid: ") + reason)
                pending = [c for c in pending if not settled(c) and issued[id(c)] < n]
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
            if not self._introduced(inp, f):
                f.severity = Severity.PRE_EXISTING
        cap = inp.rules.nit_cap_override
        cap = self.cfg.nit_cap if cap is None else cap
        nits = [f for f in cands if f.severity is Severity.NIT]
        nits.sort(key=lambda f: -f.votes_valid)
        keep_nits = {id(f) for f in nits[:cap]}
        cands = [f for f in cands if f.severity is not Severity.NIT or id(f) in keep_nits]
        return sorted(cands, key=lambda f: (f.severity.rank, -f.votes_valid, f.file, f.line))

    @staticmethod
    def _introduced(inp: ReviewInput, f: Finding) -> bool:
        """Did this change cause the finding? Yes if it sits on (or next to) an
        added line, in an added file, or if any line it cites as evidence was
        added. The citation rule matters for breakage outside the diff: a
        caller left on the old signature sits on an untouched line but cites
        the changed definition. Measured on the Sonnet eval, the location-only
        rule labelled exactly that regression "pre-existing", and whether a
        stale-cache bug was "important" depended on which line was cited."""
        d = inp.diff
        fd = d.file(f.file)
        if fd is not None and (fd.status == "added" or d.is_added_line(f.file, f.line, slack=2)):
            return True
        for c in f.citations:
            m = _CITE.match(c.strip())
            if not m:
                continue
            path, lo = m.group(1), int(m.group(2))
            hi = int(m.group(3) or lo)
            cfd = d.file(path)
            if cfd is not None and (cfd.status == "added" or
                                    any(d.is_added_line(path, n) for n in range(lo, min(hi, lo + 50) + 1))):
                return True
        return False

    def review(self, inp: ReviewInput, ledger: Ledger) -> ReviewResult:
        cycle = ledger.cycles + 1
        if ledger.cycles >= self.cfg.max_cycles:
            return ReviewResult(status="re-evaluate", findings=[], cycle=cycle)
        scope_diff, scope = inp.diff, "full"
        if ledger.cycles >= 1 and inp.incremental_diff is not None:
            scope_diff, scope = inp.incremental_diff, "incremental"
        dropped: list[tuple[str, str]] = []
        errors: list[str] = []
        raw = self._find(inp, scope_diff, ledger, errors)
        deduped = _dedupe(raw)
        verified = self._verify(inp, scope_diff, deduped, errors)
        filtered = self._filter(inp, verified, ledger, dropped)
        final = self._rank(inp, filtered)
        ledger.cycles = cycle
        for f in final:
            ledger.seen[f.fingerprint] = f"{f.file}: {f.title} [{f.bug_class}]"
        return ReviewResult(
            # Fail closed: if any finder or vote failed, part of the change went
            # unreviewed, so the result can never count as a pass.
            status="findings" if final else ("incomplete" if errors else "clean"),
            findings=final,
            cycle=cycle,
            stages={"raw": raw, "deduped": deduped, "verified": verified, "final": final},
            dropped=dropped,
            reviewed_scope=scope,
            errors=errors,
        )
