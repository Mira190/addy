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


DUP = F("src/q.py", 3, "Query not scoped to tenant (dup)", "unscoped tenant query")  # another lens, same bug
FINDINGS = [
    F("src/q.py", 2, "Query not scoped to tenant", "unscoped tenant query"),
    DUP,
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
            # one lens lists each bug once; the duplicate comes from a second lens
            if role in ("finder:correctness", "finder:general"):
                return {"findings": [f for f in findings if f is not DUP]}
            return {"findings": [DUP] if role == "finder:edge_cases" and DUP in findings else []}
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
    res = Reviewer(be, cfg, early_stop=False).review(inp(), Ledger())
    assert all("Query not scoped" not in f.title for f in res.findings)
    assert len([c for c in be.calls if c[0].startswith("verifier")]) == 7 * 3  # 3 voters per candidate
    be2 = ScriptedBackend(handler_factory(invalid_titles={"Query not scoped to tenant (dup)", "Query not scoped to tenant"}))
    res2 = Reviewer(be2, cfg).review(inp(), Ledger())             # early stop: same result, 2 votes each
    assert [f.title for f in res2.findings] == [f.title for f in res.findings]
    assert len([c for c in be2.calls if c[0].startswith("verifier")]) == 7 * 2


def test_verifiers_get_a_fresh_context_without_finder_reasoning():
    r, be = make()
    r.review(inp(), Ledger())
    for role, _system, prompt in be.calls:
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
        cfg = Config(level=level)
        be = ScriptedBackend(handler_factory())
        Reviewer(be, cfg, early_stop=False).review(inp(), Ledger())
        assert len({c[0] for c in be.calls if c[0].startswith("finder")}) == lenses
        assert len({c[0] for c in be.calls if c[0].startswith("verifier")}) == voters


def test_eval_judge_accepts_region_answers():
    from addyflow.evals import keyword_judge
    from addyflow.models import Finding
    ans = {"file": "p.py", "line": 14, "line_end": 24, "keywords_any": ["idempot", "twice"]}
    hit = Finding(file="p.py", line=21, title="Retry is not idempotent", body="", bug_class="retry")
    assert keyword_judge(hit, ans)
    assert not keyword_judge(hit, {**ans, "line_end": 14})          # strict single line misses it
    assert not keyword_judge(Finding(file="p.py", line=21, title="slow backoff", body="",
                                     bug_class="perf"), ans)          # right place, wrong bug
    assert not keyword_judge(Finding(file="p.py", line=40, title="not idempotent", body="",
                                     bug_class="x"), ans)             # right bug, wrong place


def _f(line, bug_class, title, file="a.py"):
    from addyflow.models import Finding
    return Finding(file=file, line=line, title=title, body=title, bug_class=bug_class)


def test_dedupe_merges_one_bug_worded_differently_by_lenses():
    """Pairs taken verbatim from a Sonnet-backed eval run, where exact
    bug_class matching reported each bug 2-3 times."""
    from addyflow.review.engine import _dedupe
    same = [
        [_f(12, "unit mismatch (seconds vs milliseconds)", "Seconds-valued TTL added to millisecond timestamp"),
         _f(12, "unit mismatch", "TTL in seconds added to a millisecond timestamp")],
        [_f(7, "off-by-one / incomplete index-base migration", "Offset not adjusted for 1-based pages: first page skipped"),
         _f(7, "off-by-one", "Offset still computed 0-based after switching to 1-based pages")],
        [_f(14, "non-idempotent retry", "Retrying non-idempotent charge on timeout can double-charge customers"),
         _f(21, "unsafe retry of non-idempotent operation (duplicate payment)",
            "Retrying a non-idempotent charge after a timeout can double-charge the customer")],
        [_f(5, "SQL injection (unvalidated identifier in ORDER BY)", "SQL injection via unvalidated sort column interpolated into ORDER BY"),
         _f(5, "SQL injection", "SQL injection through sort column interpolated into ORDER BY")],
    ]
    for pair in same:
        assert len(_dedupe(pair)) == 1, pair[0].title


def test_dedupe_keeps_distinct_bugs_apart():
    from addyflow.review.engine import _dedupe
    distinct = [
        [_f(3, "nit-a", "nit one"), _f(3, "nit-b", "nit two")],
        [_f(10, "SQL injection", "Sort column interpolated into SQL"),
         _f(11, "sensitive data in logs", "Query with user email logged at info level")],
        [_f(10, "unit mismatch", "TTL seconds vs ms"), _f(10, "unit mismatch", "TTL seconds vs ms", file="b.py")],
        [_f(5, "non-idempotent retry", "Retry can double-charge"), _f(40, "non-idempotent retry", "Retry can double-charge")],
    ]
    for pair in distinct:
        assert len(_dedupe(pair)) == 2, pair[0].title


def test_one_failed_lens_does_not_sink_the_review_and_fails_closed():
    """Measured: with ThreadPoolExecutor.map, one raising finder cancelled the
    others and aborted the review. Now each call is isolated, the error is
    recorded, and an otherwise clean result is 'incomplete', never a pass."""
    def handler(role, prompt):
        if role == "finder:edge_cases":
            raise RuntimeError("model declined")
        if role.startswith("finder"):
            return {"findings": []}
        return {"valid": True, "reason": "", "citations": []}
    res = Reviewer(ScriptedBackend(handler), Config(level="standard")).review(inp(), Ledger())
    assert res.status == "incomplete" and not res.passed
    assert any("finder:edge_cases" in e for e in res.errors)
    assert "Review incomplete" in res.summary()


def test_failed_vote_is_an_abstention_and_relay_pending_still_propagates(tmp_path):
    import pytest
    from addyflow.llm import PendingAnswer, RelayBackend

    def handler(role, prompt):
        if role.startswith("finder"):
            return {"findings": [FINDINGS[0]] if role == "finder:correctness" else []}
        if role == "verifier:1":
            raise TimeoutError("slow")
        return {"valid": True, "reason": "ok", "citations": []}
    res = Reviewer(ScriptedBackend(handler), Config(level="standard")).review(inp(), Ledger())
    assert [f.votes_valid for f in res.findings] == [2]      # vote 1 abstained; vote 2 was asked and reached quorum
    assert res.errors and not res.passed
    with pytest.raises(PendingAnswer):                        # relay control flow is never swallowed
        Reviewer(RelayBackend(tmp_path), Config(level="quick")).review(inp(), Ledger())
    assert list((tmp_path / "requests").glob("finder_general-*.json"))


def test_gate_blocks_an_incomplete_review():
    from addyflow.gate import GateInput, evaluate
    g = evaluate(GateInput(head_sha="a" * 40, verify={"passed": True, "evidence": []},
                           review={"status": "incomplete", "errors": ["finder:x failed"]},
                           security={"status": "clean"}, open_threads=[], ci_checks={},
                           pr_body="", approvals=None))
    assert any("incomplete" in b for b in g.blockers)


CROSS_FILE_DIFF = """diff --git a/ledger/core.py b/ledger/core.py
--- a/ledger/core.py
+++ b/ledger/core.py
@@ -1,2 +1,2 @@
-def transfer(amount, from_acct, to_acct):
+def transfer(from_acct, to_acct, amount):
     pass
"""


def test_breakage_outside_the_diff_is_introduced_when_it_cites_a_changed_line():
    """From the Sonnet eval: a caller left on the old signature (untouched
    file) was labelled pre-existing. Citing the changed definition makes it
    introduced; a finding citing only untouched code stays pre-existing."""
    from addyflow.models import Finding

    def F2(file, line, cites):
        return Finding(file=file, line=line, title="t", body="b", bug_class="stale caller", citations=cites)
    ri = ReviewInput(diff=parse(CROSS_FILE_DIFF))
    assert Reviewer._introduced(ri, F2("ledger/payroll.py", 6, ["ledger/payroll.py:6", "ledger/core.py:1"]))
    assert Reviewer._introduced(ri, F2("ledger/payroll.py", 6, ["`ledger/core.py:1-2`"]))
    assert not Reviewer._introduced(ri, F2("ledger/payroll.py", 6, ["ledger/payroll.py:6", "ledger/core.py:2"]))
    assert not Reviewer._introduced(ri, F2("ledger/payroll.py", 6, ["see core.py"]))


def test_dedupe_same_line_partial_overlap():
    from addyflow.review.engine import _dedupe
    a = _f(9, "broken access control (role check without resource ownership)",
           "Owner check is by global role, not ownership of this project")
    b = _f(9, "broken object-level authorization", "Any user with global OWNER role can delete any project")
    assert len(_dedupe([a, b])) == 1
    c = _f(5, "money rounding / lost remainder", "Floor division drops the remainder cents")
    d = _f(6, "unvalidated input / key collision", "Duplicate payer names collapse in the dict")
    assert len(_dedupe([c, d])) == 2


def test_early_stop_voting_reaches_the_same_decision_as_full_voting():
    """Property: for any sequence of votes, stopping once the majority is
    settled gives the same keep/drop as casting every vote, never more calls."""
    from hypothesis import given, settings
    from hypothesis import strategies as st

    @settings(max_examples=300, deadline=None)
    @given(level=st.sampled_from(["quick", "standard", "deep"]),
           votes=st.lists(st.booleans(), min_size=5, max_size=5))
    def check(level, votes):
        def handler(role, prompt):
            if role.startswith("finder"):
                return {"findings": [FINDINGS[0]] if role in ("finder:correctness", "finder:general") else []}
            return {"valid": votes[int(role.split(":")[1])], "reason": "", "citations": []}
        full, early = ScriptedBackend(handler), ScriptedBackend(handler)
        a = Reviewer(full, Config(level=level), early_stop=False).review(inp(), Ledger())
        b = Reviewer(early, Config(level=level)).review(inp(), Ledger())
        assert [f.title for f in a.findings] == [f.title for f in b.findings]
        assert len(early.calls) <= len(full.calls)
    check()


def test_early_stop_asks_the_third_vote_only_on_a_split():
    seen = []

    def handler(role, prompt):
        if role.startswith("finder"):
            return {"findings": [FINDINGS[0]] if role == "finder:correctness" else []}
        seen.append(role)
        return {"valid": role != "verifier:1", "reason": "", "citations": []}   # split 1-1, then decided
    res = Reviewer(ScriptedBackend(handler), Config(level="standard")).review(inp(), Ledger())
    assert sorted(seen) == ["verifier:0", "verifier:1", "verifier:2"]
    assert res.findings[0].votes_valid == 2


def test_dedupe_never_merges_two_findings_of_one_lens_and_lets_the_medoid_speak():
    """click style(): overline (574) and italic (576) are two copy-pasted bugs
    with one bug class. One lens cited italic at 574; the old dedupe merged
    overline into it and lost the overline bug."""
    from addyflow.models import Finding
    from addyflow.review.engine import _dedupe

    def f(line, title, lens):
        return Finding(file="termui.py", line=line, title=title, body=title, lens=lens,
                       bug_class="wrong variable in conditional (copy-paste)")
    raw = [f(574, "italic branch uses the underline flag and the blink code", "correctness"),
           f(576, "italic branch uses wrong condition and wrong SGR code", "correctness"),
           f(574, "overline branch tests `underline` instead of `overline`", "edge_cases"),
           f(576, "italic branch uses wrong condition and wrong SGR code", "edge_cases"),
           f(574, "overline branch tests `underline` instead of `overline`", "intent"),
           f(576, "italic branch uses the underline flag and the blink code", "intent")]
    before = [(x.line, x.lens, x.title) for x in raw]
    out = _dedupe(raw)
    titles = " | ".join(x.title for x in out)
    assert "overline" in titles and "italic" in titles, titles
    assert [(x.line, x.lens, x.title) for x in raw] == before  # inputs untouched


def test_dedupe_output_does_not_share_verifier_notes_with_raw_findings():
    """Audit repro: dataclasses.replace shared the list, so verifier votes were
    appended to stages['raw'] too."""
    from addyflow.models import Finding
    from addyflow.review.engine import _dedupe
    raw = [Finding(file="a.py", line=3, title="x", body="x", bug_class="b", category="correctness",
                   severity=Severity.IMPORTANT, lens="finder:correctness")]
    out = _dedupe(raw)
    out[0].verifier_notes.append("valid: r")
    assert raw[0].verifier_notes == []
