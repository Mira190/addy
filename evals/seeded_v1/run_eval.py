"""Drive addyflow's real review engine over the seeded cases with a RelayBackend.

  python run_eval.py step     -> run every (level, case); report pending requests
  python run_eval.py report   -> once nothing is pending: metrics + findings dump

Only the model is outside: requests/answers live in ./relay.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from addyflow import config, evals  # noqa: E402
from addyflow.llm import PendingAnswer, RelayBackend  # noqa: E402
from addyflow.models import Severity  # noqa: E402
from addyflow.review.engine import Ledger, Reviewer  # noqa: E402

HERE = Path(__file__).parent
CASES = evals.load_cases(HERE / "cases.jsonl") + evals.load_cases(HERE / "hard.jsonl")
LEVELS = ["quick", "standard"]


def judge(f, a):  # region-aware judge (addyflow.evals.keyword_judge), plus alternative locations
    main = {k: v for k, v in a.items() if k != "alts"}
    return evals.keyword_judge(f, main) or any(evals.keyword_judge(f, {**main, **alt, "line_end": alt.get("line_end", alt["line"])})
                                               for alt in a.get("alts", []))


def judge_strict(f, a):  # single answer line +-5, as before the judge fix
    return evals.keyword_judge(f, {k: v for k, v in a.items() if k not in ("line_end", "alts")})


def run_one(level, case, backend):
    cfg = config.load(text=f"review:\n  level: {level}\n")
    rev = Reviewer(backend, cfg, max_workers=128)
    files = case["files"]
    from addyflow.diff import parse
    from addyflow.review.engine import ReviewInput
    ctx = "\n\n".join(f"=== {p} ===\n" + "\n".join(f"{i + 1}: {l}" for i, l in enumerate(t.splitlines()))
                      for p, t in files.items())
    inp = ReviewInput(diff=parse(case["diff"]), intent=case["intent"], files_context=ctx,
                      head_line_count=lambda p: len(files[p].splitlines()) if p in files else None)
    return rev.review(inp, Ledger())


def step():
    backend = RelayBackend(HERE / "relay")
    pending, done = 0, 0
    for level in LEVELS:
        for c in CASES:
            try:
                run_one(level, c, backend)
                done += 1
            except PendingAnswer:
                pending += 1
    reqs = {p.stem for p in (HERE / "relay/requests").glob("*.json")}
    ans = {p.stem for p in (HERE / "relay/answers").glob("*.json")}
    open_ = sorted(reqs - ans)
    print(f"runs complete: {done}/{len(LEVELS) * len(CASES)}; runs waiting: {pending}; open requests: {len(open_)}")
    by_role = {}
    for k in open_:
        by_role.setdefault(k.split("-")[0], []).append(k)
    for r, ks in sorted(by_role.items()):
        print(f"  {r}: {len(ks)}")
    (HERE / "open.json").write_text(json.dumps(by_role, indent=1))


def report():
    backend = RelayBackend(HERE / "relay")
    out = {"levels": {}, "cases": []}
    for level in LEVELS:
        rows = []
        for c in CASES:
            backend.calls.clear()
            res = run_one(level, c, backend)
            calls = len(backend.calls)
            row = {"level": level, "id": c["id"], "kind": c["kind"], "model_calls": calls,
                   "raw": len(res.stages["raw"]), "deduped": len(res.stages["deduped"]),
                   "verified": len(res.stages["verified"]), "final": len(res.findings),
                   "dropped": res.dropped,
                   "findings": [{**{k: f.to_dict()[k] for k in ("file", "line", "severity", "title", "bug_class", "lens")},
                                 "votes": f"{f.votes_valid}/{f.votes_valid + f.votes_invalid}"}
                                for f in res.findings],
                   "raw_findings": [{k: f.to_dict()[k] for k in ("file", "line", "title", "bug_class", "lens")}
                                    | {"votes": f"{f.votes_valid}/{f.votes_valid + f.votes_invalid}"}
                                    for f in res.stages["deduped"]]}
            if c["kind"] == "incident":
                for st in ("raw", "verified", "final"):
                    row[f"hit_{st}"] = any(judge(f, c["answer"]) for f in res.stages[st])
                    row[f"strict_{st}"] = any(judge_strict(f, c["answer"]) for f in res.stages[st])
                row["hit_severity"] = next((f.severity.value for f in res.findings if judge(f, c["answer"])), None)
                row["extra_important"] = sum(1 for f in res.findings
                                             if f.severity is Severity.IMPORTANT and not judge(f, c["answer"]))
            else:
                row["important_on_clean"] = sum(1 for f in res.findings if f.severity is Severity.IMPORTANT)
            rows.append(row)
        out["cases"] += rows
        for setname, pick in (("base", lambda r: not r["id"].startswith("HARD")),
                              ("hard", lambda r: r["id"].startswith("HARD"))):
            out["levels"][f"{level}/{setname}"] = summarize([r for r in rows if pick(r)])
    (HERE / "report.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out["levels"], indent=1))


def summarize(rows):
        inc = [r for r in rows if r["kind"] == "incident"]
        cl = [r for r in rows if r["kind"] == "clean"]
        return {
            "recall_raw": sum(r["hit_raw"] for r in inc) / len(inc),
            "recall_verified": sum(r["hit_verified"] for r in inc) / len(inc),
            "recall_final": sum(r["hit_final"] for r in inc) / len(inc),
            "recall_final_strict_judge": sum(r["strict_final"] for r in inc) / len(inc),
            "clean_flag_rate": sum(r["important_on_clean"] > 0 for r in cl) / len(cl),
            "extra_important_on_incidents": sum(r["extra_important"] for r in inc),
            "model_calls": sum(r["model_calls"] for r in rows),
            "lost": [f'{r["id"]}: raw hit, lost in {"verification" if not r["hit_verified"] else "filter/rank"}'
                     for r in inc if r["hit_raw"] and not r["hit_final"]],
            "hit_severity": {r["id"]: r.get("hit_severity") for r in inc},
        }


if __name__ == "__main__":
    {"step": step, "report": report}[sys.argv[1]]()
