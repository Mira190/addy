"""The review engine with a scripted backend: every rule in the CC write-up."""
import re

from addyflow.config import Config
from addyflow.diff import parse
from addyflow.llm import ScriptedBackend
from addyflow.models import Severity
from addyflow.review.engine import Ledger, ReviewInput, Reviewer
from addyflow.review.rulefiles import RuleContext

DIFF = """diff --git a/src/q.py b/src/q.py
--- a/src/q.py
+++ b/src/q.py
@@ -1,3 +1,4 @@
 def get(db, tenant, id):
-    return db.one("select * from t where id=?", id)
+    row = db.one("select * from t where id=?", id)
+    return row
 # end
"""
FILES = {"src/q.py": 4, "src/old.py": 50}


def F(file, line, title, bug_class, category="correctness", severity="important"):
    return {"file": file, "line": line, "title": title, "body": f"{title} because reasons",
            "bug_class": bug_class, "category": category, "severity": severity,
            "suggested_fix": "scope by tenant", "citations": [f"{file}:{line}"]}


FINDINGS = [
    F("src/q.py", 2, "Query not scoped to tenant", "unscoped tenant query"),
    F("src/q.py", 3, "Query not scoped to tenant (dup)", "unscoped tenant query"),  # dedupe
    F("src/q.py", 3, "rename row to record", "naming", category="naming"),  # style -> drop
    F("src/ghost.py", 1, "made-up file", "hallucination"),  # nonexistent file -> drop
    F("src/q.py", 99, "line out of range", "bad cite"),  # out of range -> drop
    F("src/old.py", 10, "old bug", "null deref"),  # not in diff -> pre-existing
    F("src/q.py", 3, "nit one", "nit-a", severity="nit"),
    F("src/q.py", 3, "nit two", "nit-b", severity="nit"),
]


def handler_factory(findings=FINDINGS, invalid_titles=()):
    def handler(role, prompt):
        if role.startswith("finder"):
            return {"findings": findings if role in ("finder:correctness", "finder:general") else []}
        if role.startswith("verifier"):
            title = re.search(r"Title: (.*)", prompt).group(1)
            return {"valid": title not in invalid_titles, "reason": "checked", "citations": []}
        raise AssertionError(role)
    return handler


def make(level="standard", **kw):
    cfg = Config(level=level, **kw)
    be = ScriptedBackend(handler_factory())
    return Reviewer(be, cfg), be


def inp(**kw):
    return ReviewInput(diff=parse(DIFF), intent="fix get()", head_line_count=FILES.get, **kw)


def test_full_pipeline_filters_ranks_and_records_stages():
    r, be = make()
    res = r.review(inp(), Ledger())
    titles = [f.title for f in res.findings]
    assert "rename row to record" not in titles
    assert "made-up file" not in titles and "line out of range" not in titles
    assert sum("Query not scoped" in t for t in titles) == 1  # deduped
    old = next(f for f in res.findings if f.title == "old bug")
    assert old.severity is Severity.PRE_EXISTING
    # ordering: important, pre-existing, nit
    assert [f.severity for f in res.findings] == sorted([f.severity for f in res.findings], key=lambda s: s.rank)
    assert len(res.stages["raw"]) == 8 and len(res.stages["deduped"]) == 7
    assert not res.passed and res.status == "findings"
    assert "Bug classes to fix everywhere" in res.summary()
    reasons = {r for _, r in res.dropped}
    assert any("non-bug" in x for x in reasons) and any("does not exist" in x for x in reasons)


def test_vote_quorum_drops_findings_without_enough_votes():
    cfg = Config(level="standard")
    be = ScriptedBackend(handler_factory(invalid_titles={"Query not scoped to tenant (dup)", "Query not scoped to tenant"}))
    res = Reviewer(be, cfg).review(inp(), Ledger())
    assert all("Query not scoped" not in f.title for f in res.findings)
    assert len([c for c in be.calls if c[0].startswith("verifier")]) == 7 * 3  # 3 voters per candidate


def test_verifiers_get_a_fresh_context_without_finder_reasoning():
    r, be = make()
    r.review(inp(), Ledger())
    for role, system, prompt in be.calls:
        if role.startswith("verifier"):
            assert "<lens>" not in prompt and "already_reported" not in prompt


def test_nit_cap_from_review_md():
    r, _ = make()
    rules = RuleContext(review_md={"REVIEW.md": "Report at most one nit per review."})
    res = r.review(inp(rules=rules), Ledger())
    assert sum(f.severity is Severity.NIT for f in res.findings) == 1


def test_review_md_do_not_report_paths_are_ignored():
    r, _ = make()
    rules = RuleContext(review_md={"REVIEW.md": "## Do not report\n- Old code under `src/old.py`\n"})
    res = r.review(inp(rules=rules), Ledger())
    assert all(f.file != "src/old.py" for f in res.findings)


def test_convergence_no_rereport_incremental_scope_and_cycle_limit():
    r, be = make(max_cycles=3)
    ledger = Ledger()
    first = r.review(inp(), ledger)
    assert first.cycle == 1 and first.findings
    second = r.review(inp(incremental_diff=parse(DIFF)), ledger)
    assert second.reviewed_scope == "incremental"
    assert second.findings == []  # everything already reported
    assert second.status == "clean"
    finder_prompts = [p for role, _, p in be.calls if role.startswith("finder")]
    assert "already_reported" in finder_prompts[-1]
    r.review(inp(), ledger)
    fourth = r.review(inp(), ledger)
    assert fourth.status == "re-evaluate" and not fourth.passed
    assert "Re-evaluate the approach" in fourth.summary()


def test_clean_result_says_no_issues_explicitly():
    cfg = Config(level="quick")
    be = ScriptedBackend(lambda role, p: {"findings": []} if role.startswith("finder") else {})
    res = Reviewer(be, cfg).review(inp(), Ledger())
    assert res.passed and res.summary().startswith("No issues found")


def test_levels_change_breadth():
    for level, lenses, voters in (("quick", 1, 1), ("standard", 3, 3), ("deep", 6, 5)):
        r, be = make(level)
        r.review(inp(), Ledger())
        assert len({c[0] for c in be.calls if c[0].startswith("finder")}) == lenses
        assert len({c[0] for c in be.calls if c[0].startswith("verifier")}) == voters
