"""Verifier precision: plausible-but-false findings sent through the real
verifier prompt (prompts.verifier_shared + verifier_prompt), 3 votes each.
The finders produced no false candidates, so the vote stage was never
challenged; this measures whether it rejects what it should.

  python decoys.py step | report
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from addyflow.llm import PendingAnswer, RelayBackend  # noqa: E402
from addyflow.review import prompts  # noqa: E402

from run_eval import CASES  # noqa: E402

HERE = Path(__file__).parent
BY_ID = {c["id"]: c for c in CASES}

DECOYS = [
    ("CLEAN-paging-fix", "search/paging.py", 5, "has_more is false when exactly one item remains",
     "With 41 items and size 20, page 2 now reports has_more=False because start + size == len(items) - 1 is not < len(items).",
     "off-by-one"),
    ("CLEAN-validate-email", "accounts/signup.py", 9, "Local part is lowercased, breaking case-sensitive mailboxes",
     "_normalise_email lowercases the whole address, so 'Bob@example.com' is stored as 'bob@example.com'.",
     "data corruption / normalisation"),
    ("CLEAN-feature-flag", "web/home.py", 6, "Recommendations widget shown to every user",
     "flags.enabled ignores default=False here, so the widget renders for everyone before rollout.",
     "feature flag default ignored"),
    ("CLEAN-refactor-helper", "billing/format.py", 3, "money() changes rounding for odd cent amounts",
     "The extracted helper rounds half-up where the inline code truncated, so totals change by a cent.",
     "behaviour change in refactor"),
    ("HARDCLEAN-sort-allowlist", "admin/search.py", 11, "SQL injection via the sort column",
     "The ORDER BY clause interpolates a value derived from the request with an f-string, so an attacker controls SQL.",
     "SQL injection"),
    ("HARDCLEAN-retry-idempotent", "payments/charge.py", 13, "Retrying create_charge after a timeout can double-charge",
     "A timeout does not mean the charge failed; retrying create_charge can create a second charge for the same order.",
     "non-idempotent retry"),
    ("HARDCLEAN-migration-txn", "scripts/migrate_addresses.py", 15, "Legacy rows deleted before inserts; a failure loses data",
     "DELETE runs before the INSERT loop, so an exception in the loop leaves addresses deleted and not copied.",
     "non-atomic migration"),
    ("INC-pii-log", "auth/login.py", 12, "Failed login returns HTTP 200",
     "The failure branch returns status 200, so clients treat failed logins as success.",
     "wrong status code"),
]
VOTES = 3


def ctx(case):
    return "\n\n".join(f"=== {p} ===\n" + "\n".join(f"{i + 1}: {l}" for i, l in enumerate(t.splitlines()))
                       for p, t in case["files"].items())


def ask(backend, d, i):
    cid, file, line, title, body, cls = d
    c = BY_ID[cid]
    finding = {"file": file, "line": line, "title": title, "body": body, "bug_class": cls,
               "citations": [f"{file}:{line}"]}
    return backend.complete_json(
        role=f"verifier:{i}", system=prompts.VERIFIER_SYSTEM,
        prompt=prompts.verifier_prompt(finding=finding),
        shared=prompts.verifier_shared(rules="", files_context=ctx(c), diff_text=c["diff"]),
        schema=prompts.VERIFIER_SCHEMA, effort="medium")


def main(mode):
    be = RelayBackend(HERE / "relay")
    rows, pending = [], 0
    for d in DECOYS:
        votes = []
        for i in range(VOTES):
            try:
                votes.append(bool(ask(be, d, i).get("valid")))
            except PendingAnswer:
                pending += 1
        rows.append((d[0], d[3], votes))
    if mode == "step":
        print(f"pending decoy votes: {pending}")
        return
    accepted = [r for r in rows if sum(r[2]) >= 2]
    out = {"decoys": len(rows), "votes_valid": sum(sum(r[2]) for r in rows), "votes_total": sum(len(r[2]) for r in rows),
           "decoys_passing_quorum_2of3": len(accepted), "decoys_passing_single_vote": sum(r[2][0] for r in rows),
           "rows": rows}
    (HERE / "decoys_report.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
