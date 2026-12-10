"""real_v2 eval: real regressions mined from four pallets repos, judged by
location + meaning, with a locked holdout.

  python run.py step   [--split dev|holdout] [--variant V]   run; list open reviewer requests
  python run.py judge  [--split dev|holdout] [--variant V]   list open judge requests
  python run.py report [--split dev|holdout]                 metrics -> report-<split>.json
  python run.py compare BASE CAND [--split dev]              paired stats + no-regression gate

Cases (cases.json, built by build.py from blind-validated mined pairs): the
PR under review is the commit that introduced the bug; the answer is the line
the later fix had to change, and a one-sentence description of the defect.

Judging, two steps so neither can be gamed alone:
  1. place: the finding is in the answer's file within 5 lines of the answer line;
  2. meaning: a separate judge (own relay dir, never seen by the reviewer's
     answerers) reads the reference description and the finding and says
     whether they describe the same defect.

Holdout: a third of the cases, chosen by hash of the case id, so the split
never moves when cases are added. Iterate on dev only. Every holdout run is
appended to holdout_log.jsonl with the commit it ran at, so any peeking is
on the record.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from addyflow import config, evals  # noqa: E402
from addyflow.context import review_input_for  # noqa: E402
from addyflow.diff import parse  # noqa: E402
from addyflow.gitutil import git  # noqa: E402
from addyflow.llm import PendingAnswer, RelayBackend  # noqa: E402
from addyflow.models import Severity  # noqa: E402
from addyflow.review.engine import Ledger, Reviewer  # noqa: E402
from addyflow.review import prompts  # noqa: E402

PALLETS = Path(os.environ.get("PALLETS_DIR", "/home/user/pallets"))
RELAY = HERE / "relay"
JUDGE_RELAY = HERE / "relay_judge"
HOLDOUT_FRACTION = 1 / 3
VARIANTS = {
    "quick": dict(level="quick"),
    # the pre-optimization baseline, pinned so its recorded answers stay valid
    # now that config's "standard" level includes `contracts`
    "standard": dict(level="standard", lenses=["correctness", "edge_cases", "intent"]),
    # candidate: the three standard lenses overlap heavily on dev (each finds
    # 25-27 of the 30 raw hits), so swap the one with the fewest unique hits
    # for a lens with a different viewpoint. Same number of calls.
    "standard_contracts": dict(level="standard", lenses=["correctness", "edge_cases", "contracts"]),
    # second candidate after the swap lost the one case only `intent` caught:
    # keep all three and add `contracts` (+1 finder call per PR).
    "standard_plus_contracts": dict(level="standard", lenses=["correctness", "edge_cases", "intent", "contracts"]),
    # third: the verifier rejected real regressions as "deliberate" (see prompts.VERIFIER_SYSTEM_V2)
    "plus_contracts_vsys2": dict(level="standard", lenses=["correctness", "edge_cases", "intent", "contracts"],
                                 verifier_system="v2"),
}

JUDGE_SYSTEM = (
    "You grade a code-review benchmark. You get the reference description of one real defect "
    "(written from the commit that later fixed it) and one finding a reviewer reported at the same "
    "place. Say whether the finding identifies the same defect: the same wrong behaviour with the "
    "same cause. A finding that only mentions the line, names a different problem, or is too vague "
    "to act on does not count. Wording, depth and the suggested fix do not matter."
)
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {"same_defect": {"type": "boolean"}, "why": {"type": "string"}},
    "required": ["same_defect", "why"],
}


def load_cases() -> list[dict]:
    return json.loads((HERE / "cases.json").read_text())


def split_of(case_id: str) -> str:
    return "holdout" if evals.split(case_id, HOLDOUT_FRACTION) == "test" else "dev"


def cases_for(split: str) -> list[dict]:
    return [c for c in load_cases() if split_of(c["id"]) == split]


def run_case(variant: str, case: dict, backend):
    repo = PALLETS / case["repo"]
    head = case["intro"]
    base = f"{head}^"
    intent = git("show", "-s", "--format=%s%n%n%b", head, cwd=repo).strip()
    raw = git("diff", "-U3", "--no-color", "--no-ext-diff", base, head, cwd=repo)
    diff = parse(raw)
    cfg = config.Config(level=VARIANTS[variant]["level"])
    inp = review_input_for(repo, base, head, diff, intent, cfg)
    return Reviewer(backend, cfg, lenses=VARIANTS[variant].get("lenses"), max_workers=128,
                    verifier_system={"v2": prompts.VERIFIER_SYSTEM_V2}.get(VARIANTS[variant].get("verifier_system"))).review(inp, Ledger())


def at_place(f, a) -> bool:
    return evals.keyword_judge(f, {"file": a["file"], "line": a["line"], "line_end": a.get("line_end", a["line"])})


def judge_prompt(f, a) -> str:
    return (f"<reference_defect file=\"{a['file']}\" line=\"{a['line']}\">\n{a['summary']}\n</reference_defect>\n\n"
            f"<finding file=\"{f.file}\" line=\"{f.line}\">\nTitle: {f.title}\n\n{f.body}\n</finding>")


def same_defect(judge: RelayBackend, f, a) -> bool:
    ans = judge.complete_json(role="judge", system=JUDGE_SYSTEM, prompt=judge_prompt(f, a),
                              schema=JUDGE_SCHEMA, effort="low")
    return bool(ans["same_defect"])


def match(findings, answers, judge):
    """Greedy, answers in order; one finding satisfies at most one answer.
    Raises PendingAnswer while a judge request is open."""
    used, hits = set(), []
    pending = None
    for a in answers:
        hit = None
        for i, f in enumerate(findings):
            if i in used or not at_place(f, a):
                continue
            try:
                if same_defect(judge, f, a):
                    hit = i
                    break
            except PendingAnswer as e:
                pending = pending or e
        hits.append(hit is not None)
        if hit is not None:
            used.add(hit)
    if pending:
        raise pending
    return hits, used


def _open(relay: Path) -> list[str]:
    reqs = {p.stem for p in (relay / "requests").glob("*.json")}
    ans = {p.stem for p in (relay / "answers").glob("*.json")}
    return sorted(reqs - ans)


def _log_holdout(action: str, variant: str) -> None:
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True).stdout.strip()
    with (HERE / "holdout_log.jsonl").open("a") as fh:
        fh.write(json.dumps({"at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                             "action": action, "variant": variant, "commit": sha}) + "\n")


def variants_of(args) -> list[str]:
    return args.variant or list(VARIANTS)


def step(args):
    be = RelayBackend(RELAY)
    done = waiting = 0
    for v in variants_of(args):
        for c in cases_for(args.split):
            try:
                run_case(v, c, be)
                done += 1
            except PendingAnswer:
                waiting += 1
    if args.split == "holdout":
        _log_holdout("step", ",".join(variants_of(args)))
    print(f"runs complete {done}, waiting {waiting}, open reviewer requests {len(_open(RELAY))}")


def judge(args):
    be, jb = RelayBackend(RELAY), RelayBackend(JUDGE_RELAY)
    waiting = 0
    for v in variants_of(args):
        for c in cases_for(args.split):
            try:
                res = run_case(v, c, be)
            except PendingAnswer:
                continue
            for stage in ("raw", "final"):
                fs = res.stages["raw"] if stage == "raw" else res.findings
                try:
                    match(fs, c["answers"], jb)
                except PendingAnswer:
                    waiting += 1
    print(f"cases waiting on the judge {waiting}, open judge requests {len(_open(JUDGE_RELAY))}")


def _prompt_chars(key: str) -> int:
    p = RELAY / "requests" / f"{key}.json"
    if not p.exists():
        return 0
    r = json.loads(p.read_text())
    return len(r["system"]) + len(r["prompt"])


def report(args):
    be, jb = RelayBackend(RELAY), RelayBackend(JUDGE_RELAY)
    rows = []
    for v in variants_of(args):
        for c in cases_for(args.split):
            be.calls.clear()
            res = run_case(v, c, be)
            calls = list(be.calls)
            raw_hits, _ = match(res.stages["raw"], c["answers"], jb)
            hits, used = match(res.findings, c["answers"], jb)
            rows.append({
                "variant": v, "id": c["id"], "repo": c["repo"], "kind": "incident",
                "hits_raw": raw_hits, "hits_final": hits,
                "hit_severity": [res.findings[i].severity.value for i in sorted(used)],
                "unmatched_important": [f"{f.file}:{f.line} {f.title}" for i, f in enumerate(res.findings)
                                        if f.severity is Severity.IMPORTANT and i not in used],
                "calls": len(calls), "input_tokens_est": sum(_prompt_chars(k) for _, k in calls) // 4,
                "errors": res.errors,
            })
    summary = {}
    for v in variants_of(args):
        vr = [r for r in rows if r["variant"] == v]
        for group in ["all", *sorted({r["repo"] for r in vr})]:
            g = [r for r in vr if group in ("all", r["repo"])]
            bugs = sum(len(r["hits_final"]) for r in g)
            found = sum(sum(r["hits_final"]) for r in g)
            summary[f"{v}/{group}"] = {
                "cases": len(g), "bugs": bugs, "found_raw": sum(sum(r["hits_raw"]) for r in g),
                "found_final": found, "recall_final": round(found / bugs, 3) if bugs else None,
                "lost_in_verification": sum(a and not b for r in g for a, b in zip(r["hits_raw"], r["hits_final"], strict=True)),
                "unmatched_important": sum(len(r["unmatched_important"]) for r in g),
                "input_tokens_est": sum(r["input_tokens_est"] for r in g),
            }
    if args.split == "holdout":
        _log_holdout("report", ",".join(variants_of(args)))
    out = {"split": args.split, "summary": summary, "rows": rows}
    (HERE / f"report-{args.split}.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(summary, indent=1))


def compare(args):
    from addyflow.selfimprove import gate
    rows = json.loads((HERE / f"report-{args.split}.json").read_text())["rows"]

    def gr(v):
        return [{"case": r["id"], "kind": "incident", "bugs": len(r["hits_final"]),
                 "found": sum(r["hits_final"]), "flagged": False} for r in rows if r["variant"] == v]
    print(json.dumps(gate(gr(args.base), gr(args.cand)), indent=1))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["step", "judge", "report", "compare"])
    p.add_argument("base", nargs="?")
    p.add_argument("cand", nargs="?")
    p.add_argument("--split", choices=["dev", "holdout"], default="dev")
    p.add_argument("--variant", choices=list(VARIANTS), action="append",
                   help="repeatable; default: every variant")
    args = p.parse_args()
    {"step": step, "judge": judge, "report": report, "compare": compare}[args.cmd](args)


if __name__ == "__main__":
    main()
