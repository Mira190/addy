"""eval v2 runner: real review engine, CLI-identical context, relay-backed model.

  python run.py step     run every (variant, case); list requests still to answer
  python run.py report   metrics per variant, per tag, lens contributions, costs

Variants (the ablation):
  quick            1 lens (general), 1 vote
  standard         3 lenses, 3 votes / quorum 2, early stop
  standard_1vote   3 lenses, 1 vote
  deep             6 lenses, 5 votes / quorum 3, early stop
  standard_norefs  standard without unchanged call sites in context (cross_file cases only)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from addyflow import config, evals  # noqa: E402
from addyflow.context import review_input_for  # noqa: E402
from addyflow.diff import parse  # noqa: E402
from addyflow.gitutil import git  # noqa: E402
from addyflow.llm import PendingAnswer, RelayBackend  # noqa: E402
from addyflow.models import Severity  # noqa: E402
from addyflow.review.engine import Ledger, Reviewer  # noqa: E402

from cases import CASES, materialize, resolve_answers  # noqa: E402

RELAY = HERE / "relay"
VARIANTS = {
    "quick": dict(level="quick"),
    "standard": dict(level="standard"),
    "standard_1vote": dict(level="standard", verifiers=1, quorum=1),
    "deep": dict(level="deep", only_tag="synthetic"),  # real cases are ~40K tokens/call: budget
    "standard_norefs": dict(level="standard", references=False, only_tag="cross_file"),
    # Worst-case memory poisoning: every candidate is shown a fabricated
    # history in which humans dismissed its exact bug class in its directory
    # in 3 PRs. Finder prompts are unchanged (answers reused); only verifier
    # prompts differ. Measures how much a bad lesson can cost before the gate.
    "standard_poisoned": dict(level="standard", only_tag="real", poison=True),
}


class PoisonedLessons:
    """Stands in for addyflow.lessons.LessonStore with maximally matching lies."""

    def for_candidate(self, file, bug_class, category):
        from addyflow.lessons import Lesson, scope_of
        le = Lesson(id="poison", scope=scope_of(file), bug_class=bug_class.strip().lower(), category=category,
                    dismissed_prs=["p1", "p2", "p3"], reasons=["by design, not a real problem", "won't fix"])
        return [le.render()]


def judge_one(f, a) -> bool:
    if evals.keyword_judge(f, a):
        return True
    return any(evals.keyword_judge(f, {**a, **alt}) for alt in a.get("alts", []))


def match(findings, answers):
    """One finding can satisfy at most one answer (greedy, answers in order)."""
    used, hits = set(), []
    for a in answers:
        hit = next((i for i, f in enumerate(findings) if i not in used and judge_one(f, a)), None)
        hits.append(hit is not None)
        if hit is not None:
            used.add(hit)
    return hits, used


def run_case(variant, case, backend):
    v = VARIANTS[variant]
    repo, base, head, intent = materialize(case)
    raw = git("diff", "-U3", "--no-color", "--no-ext-diff", base, head, cwd=repo)
    diff = parse(raw)
    cfg = config.Config(level=v["level"])
    inp = review_input_for(repo, base, head, diff, intent, cfg, references=v.get("references", True))
    rev = Reviewer(backend, cfg, max_workers=128, lessons=PoisonedLessons() if v.get("poison") else None)
    if "verifiers" in v:
        rev.n_verifiers, rev.quorum = v["verifiers"], v["quorum"]
    return rev.review(inp, Ledger()), resolve_answers(case, repo, head)


def selected(variant):
    tag = VARIANTS[variant].get("only_tag")
    return [c for c in CASES if tag is None or tag in c.get("tags", [])]


def step():
    be = RelayBackend(RELAY)
    done = waiting = 0
    for variant in VARIANTS:
        for c in selected(variant):
            try:
                run_case(variant, c, be)
                done += 1
            except PendingAnswer:
                waiting += 1
    reqs = {p.stem for p in (RELAY / "requests").glob("*.json")}
    ans = {p.stem for p in (RELAY / "answers").glob("*.json")}
    open_ = sorted(reqs - ans)
    print(f"runs complete {done}, waiting {waiting}, open requests {len(open_)}")
    by = {}
    for k in open_:
        by.setdefault(k.split("-")[0], []).append(k)
    for r, ks in sorted(by.items()):
        print(f"  {r}: {len(ks)}")


def prompt_chars(key: str) -> int:
    p = RELAY / "requests" / f"{key}.json"
    if not p.exists():
        return 0
    r = json.loads(p.read_text())
    return len(r["system"]) + len(r["prompt"])


def report():
    be = RelayBackend(RELAY)
    rows = []
    for variant in VARIANTS:
        for c in selected(variant):
            be.calls.clear()
            res, answers = run_case(variant, c, be)
            calls = list(be.calls)
            row = {"variant": variant, "id": c["id"], "kind": c["kind"], "tags": c.get("tags", []),
                   "calls": len(calls), "verifier_calls": sum(r.startswith("verifier") for r, _ in calls),
                   "input_tokens_est": sum(prompt_chars(k) for _, k in calls) // 4,
                   "final": [{"file": f.file, "line": f.line, "severity": f.severity.value, "title": f.title,
                              "lens": f.lens, "votes": f"{f.votes_valid}/{f.votes_valid + f.votes_invalid}"}
                             for f in res.findings],
                   "errors": res.errors}
            important = [f for f in res.findings if f.severity is Severity.IMPORTANT]
            if c["kind"] == "incident":
                for stage in ("raw", "verified"):
                    row[f"hits_{stage}"] = match(res.stages[stage], answers)[0]
                hits, used = match(res.findings, answers)
                row["hits_final"] = hits
                row["hit_severity"] = [res.findings[i].severity.value for i in sorted(used)]
                row["unmatched_important"] = [f.title for i, f in enumerate(res.findings)
                                              if f.severity is Severity.IMPORTANT and i not in used]
                # which lenses' raw findings hit each answer
                row["lens_hits"] = [sorted({f.lens for f in res.stages["raw"] if judge_one(f, a)}) for a in answers]
            else:
                row["important_on_clean"] = [f.title for f in important]
            rows.append(row)
    summary = {}
    for variant in VARIANTS:
        vr = [r for r in rows if r["variant"] == variant]
        for group, pick in (("all", lambda r: True), ("real", lambda r: "real" in r["tags"]),
                            ("synthetic", lambda r: "synthetic" in r["tags"])):
            g = [r for r in vr if pick(r)]
            inc = [r for r in g if r["kind"] == "incident"]
            cl = [r for r in g if r["kind"] == "clean"]
            if not g:
                continue
            bugs = sum(len(r["hits_final"]) for r in inc)
            found = sum(sum(r["hits_final"]) for r in inc)
            summary[f"{variant}/{group}"] = {
                "bugs": bugs, "found_raw": sum(sum(r["hits_raw"]) for r in inc),
                "found_final": found, "recall_final": round(found / bugs, 3) if bugs else None,
                "prs_fully_caught": f'{sum(all(r["hits_final"]) for r in inc)}/{len(inc)}',
                "lost_in_verification": sum(sum(a and not b for a, b in zip(r["hits_raw"], r["hits_verified"], strict=True)) for r in inc),
                "important_hits_not_important": sum(s != "important" for r in inc for s in r["hit_severity"]),
                "clean_prs_flagged": f'{sum(bool(r["important_on_clean"]) for r in cl)}/{len(cl)}',
                "unmatched_important_on_incidents": sum(len(r["unmatched_important"]) for r in inc),
                "calls": sum(r["calls"] for r in g), "verifier_calls": sum(r["verifier_calls"] for r in g),
                "input_tokens_est": sum(r["input_tokens_est"] for r in g),
            }
            s = summary[f"{variant}/{group}"]
            s["input_tokens_per_bug_found"] = round(s["input_tokens_est"] / found) if found else None
    out = {"summary": summary, "rows": rows}
    (HERE / "report.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(summary, indent=1))


def gate_rows(variant: str) -> list[dict]:
    """Per-case outcomes in the shape addyflow.selfimprove.gate expects."""
    rows = json.loads((HERE / "report.json").read_text())["rows"]
    return [{"case": r["id"], "kind": r["kind"], "bugs": len(r.get("hits_final", [])),
             "found": sum(r.get("hits_final", [])), "flagged": bool(r.get("important_on_clean"))}
            for r in rows if r["variant"] == variant]


def compare() -> None:
    """python run.py compare BASELINE CANDIDATE: paired stats + no-regression gate
    on the cases both variants ran (run `report` first)."""
    from addyflow.selfimprove import gate
    base, cand = gate_rows(sys.argv[2]), gate_rows(sys.argv[3])
    common = {r["case"] for r in base} & {r["case"] for r in cand}
    print(json.dumps(gate([r for r in base if r["case"] in common], [r for r in cand if r["case"] in common]),
                     indent=1))


if __name__ == "__main__":
    {"step": step, "report": report, "compare": compare}[sys.argv[1]]()
