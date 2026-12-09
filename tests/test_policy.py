"""Approvals policy, conditions, classifiers, risk tier, checklist, rule files."""
import pytest

from addyflow import approvals as A
from addyflow import checklist as C
from addyflow.classifiers import parse_def, register_orders, run_custom
from addyflow.conditions import Answer, ConditionError, Env, evaluate
from addyflow.config import DEFAULT_SENSITIVE
from addyflow.diff import parse
from addyflow.llm import ScriptedBackend
from addyflow.review.rulefiles import load as load_rules
from addyflow.risk import classify

POLICY = """
version: 1
mode: enforce
trusted_authors: [alice]
rules:
  - purpose: "Two people. One is enough when the risk is low."
    paths: ["**"]
    verdict: { claude: comments, seats: 2 }
    override:
      - { if: "repo/change_risk = low", verdict: { claude: comments, seats: 1 } }
  - purpose: "Docs: Claude approves when its review passes"
    paths: ["docs/**"]
    verdict: { claude: approve, seats: 1 }
"""


def env(risk="low", review="pass"):
    e = Env(answers={"repo/change_risk": Answer({"risk": risk}),
                     "claude/code_review": Answer({"result": review, "severity": "none"})},
            orders={"repo/change_risk.risk": ["low", "medium", "high"]})
    return e


def pr(paths, author="alice", approvals=(), **kw):
    return A.PullRequest(author=author, head_sha="h1", changed_paths=list(paths),
                         approvals=[A.Approval(*a) for a in approvals], **kw)


def test_conditions_ordinal_severity_error_and_facts():
    e = env("medium")
    e.facts = {"lines_changed": 40, "author_trusted": True}
    assert evaluate("repo/change_risk <= medium", e)
    assert not evaluate("repo/change_risk < medium", e)
    assert evaluate("claude/code_review.severity <= minimal", e)
    assert evaluate("facts.lines_changed < 50 and facts.author_trusted = true", e)
    assert not evaluate("repo/never_ran = low", e)  # missing answer -> False (strict)
    e.answers["repo/broken"] = Answer(status="error")
    assert evaluate("repo/broken = error", e) and not evaluate("repo/broken = low", e)
    with pytest.raises(ConditionError):
        evaluate("this is not a condition", e)


def test_override_relaxes_only_when_classifier_says_low():
    pol = A.parse_policy(POLICY)
    d = A.decide(pol, pr(["src/a.py"]), env("low"), DEFAULT_SENSITIVE, True)
    assert d.required.seats == 1 and d.decision == "approved"  # trusted author fills the seat
    d = A.decide(pol, pr(["src/a.py"]), env("high"), DEFAULT_SENSITIVE, True)
    assert d.required.seats == 2 and d.decision == "needs_human"


def test_strictest_rule_wins_when_several_match():
    pol = A.parse_policy(POLICY)
    d = A.decide(pol, pr(["docs/x.md"]), env("high"), DEFAULT_SENSITIVE, True)
    assert d.required.seats == 2 and d.required.claude == "comments"


def test_untrusted_author_needs_another_human_and_bots_do_not_count():
    pol = A.parse_policy(POLICY)
    d = A.decide(pol, pr(["src/a.py"], author="mallory", approvals=[("ci-bot", "h1", True)]),
                 env("low"), DEFAULT_SENSITIVE, True)
    assert d.decision == "needs_human" and any("other than the author" in m for m in d.missing)
    d = A.decide(pol, pr(["src/a.py"], author="mallory", approvals=[("bob", "h1", False)]),
                 env("low"), DEFAULT_SENSITIVE, True)
    assert d.decision == "approved"


def test_approval_is_only_good_for_one_commit():
    pol = A.parse_policy(POLICY)
    d = A.decide(pol, pr(["src/a.py"], author="mallory", approvals=[("bob", "OLD", False)]),
                 env("low"), DEFAULT_SENSITIVE, True)
    assert d.decision == "needs_human"


def test_untrusted_head_commit_means_author_must_reapprove():
    pol = A.parse_policy(POLICY)
    d = A.decide(pol, pr(["src/a.py"], head_commit_trusted=False), env("low"), DEFAULT_SENSITIVE, True)
    assert d.decision == "needs_human"
    d = A.decide(pol, pr(["src/a.py"], head_commit_trusted=False, approvals=[("alice", "h1", False)]),
                 env("low"), DEFAULT_SENSITIVE, True)
    assert d.decision == "approved"


def test_sensitive_paths_always_need_a_second_human_even_for_trusted_authors():
    pol = A.parse_policy(POLICY)
    d = A.decide(pol, pr([".github/workflows/ci.yml"]), env("low"), DEFAULT_SENSITIVE, True)
    assert d.decision == "needs_human"


def test_claude_takes_a_seat_only_when_policy_allows_and_review_passed():
    pol = A.parse_policy(POLICY.replace("trusted_authors: [alice]", "trusted_authors: [alice, dana]"))
    docs = pr(["docs/x.md"], author="dana", head_commit_trusted=False)
    # docs rule alone would be satisfied by Claude, but the ** rule is stricter
    d = A.decide(pol, docs, env("low"), DEFAULT_SENSITIVE, True)
    assert d.claude_approved is False  # strictest verdict says comments
    only_docs = A.parse_policy("""
version: 1
trusted_authors: [dana]
rules:
  - purpose: docs
    paths: ["docs/**"]
    verdict: { claude: approve, seats: 1 }
""")
    assert A.decide(only_docs, docs, env(), DEFAULT_SENSITIVE, True).decision == "approved"
    assert A.decide(only_docs, docs, env(), DEFAULT_SENSITIVE, False).decision == "needs_human"


def test_agent_authored_pr_requires_operator():
    pol = A.parse_policy(POLICY)
    d = A.decide(pol, pr(["src/a.py"], agent_authored=True, operator="alice"), env("low"), DEFAULT_SENSITIVE, True)
    assert d.decision == "needs_human" and any("operator" in m for m in d.missing)
    d = A.decide(pol, pr(["src/a.py"], agent_authored=True, operator="alice",
                         approvals=[("alice", "h1", False)]), env("low"), DEFAULT_SENSITIVE, True)
    assert d.decision == "approved"


def test_observe_mode_never_fails_the_check():
    pol = A.parse_policy(POLICY.replace("mode: enforce", "mode: observe"))
    d = A.decide(pol, pr(["src/a.py"], author="x"), env("high"), DEFAULT_SENSITIVE, True)
    assert d.decision == "needs_human" and d.check_conclusion == "neutral"


def test_bad_condition_keeps_the_strict_verdict():
    pol = A.parse_policy(POLICY.replace("repo/change_risk = low", "repo/change_risk ~~ low"))
    d = A.decide(pol, pr(["src/a.py"]), env("low"), DEFAULT_SENSITIVE, True)
    assert d.required.seats == 2 and d.errors


DEF = """
version: 1
description: "How risky is this change to ship?"
model: opus
prompt: |
  Rate how risky this change is to ship.
outputs:
  risk: { type: ordinal, values: [low, medium, high] }
"""


def test_classifier_definition_and_malformed_answer_is_error():
    d = parse_def("change_risk", DEF)
    e = Env()
    register_orders(e, "repo/change_risk", d)
    good = run_custom(d, ScriptedBackend(lambda r, p: {"risk": "low", "reason": "x"}), "pr")
    bad = run_custom(d, ScriptedBackend(lambda r, p: {"risk": "tiny", "reason": "x"}), "pr")
    boom = run_custom(d, ScriptedBackend(lambda r, p: 1 / 0), "pr")
    assert good.outputs == {"risk": "low"} and bad.status == "error" and boom.status == "error"
    with pytest.raises(ValueError):
        parse_def("Bad-Name", DEF)
    with pytest.raises(ValueError):
        parse_def("x", DEF.replace("[low, medium, high]", "[true, false]"))


def _diff(path, added="x = 1"):
    return parse(f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-old\n+{added}\n")


def test_risk_tier_by_change():
    assert classify(_diff("docs/a.md"), DEFAULT_SENSITIVE).tier == "docs"
    assert classify(_diff("tests/test_a.py"), DEFAULT_SENSITIVE).tier == "low"
    assert classify(_diff("src/billing/x.py"), DEFAULT_SENSITIVE).tier == "high"
    assert classify(_diff("src/a.py", "db.execute('DROP TABLE t')"), DEFAULT_SENSITIVE).tier == "high"
    assert classify(_diff("src/a.py"), DEFAULT_SENSITIVE).tier == "low"


CHECKLIST = """
items:
  - id: resume-old-transcripts
    trigger: { paths: ["src/session/**"], added_regex: "\\\\w+\\\\?:" }
    check: "Does a new field load safely from older transcripts?"
    sources: ["INC-1"]
  - id: logs-pii
    trigger: { added_regex: "log\\\\.(info|debug)\\\\(.*email" }
    check: "No email addresses in logs"
    sources: ["INC-2"]
"""


def test_checklist_triggers_only_on_matching_diffs():
    items = C.load(CHECKLIST)
    hit = C.matching(items, _diff("src/session/t.ts", "  resumedAt?: string"))
    assert [i.id for i in hit] == ["resume-old-transcripts"]
    assert [i.id for i in C.matching(items, _diff("src/a.py", "log.info(user.email)"))] == ["logs-pii"]
    with pytest.raises(ValueError):
        C.load("items:\n  - {id: a, check: b, sources: [x]}\n")  # no trigger
    with pytest.raises(ValueError):
        C.load("items:\n  - {id: a, check: b, trigger: {paths: [x]}}\n")  # no source


def test_rule_files_come_from_reader_with_includes_and_skips():
    files = {
        "CLAUDE.md": "root ctx",
        "REVIEW.md": "Report at most two nits.\n@review-api.md\n@missing.md\n@sub/dir.md\n",
        "review-api.md": "API routes need tests",
        "services/billing/REVIEW.md": "money rules",
        "services/billing/CLAUDE.md": "billing ctx",
        "vendor/lib/REVIEW.md": "ignored",
    }
    ctx = load_rules(files.get, ["services/billing/pay.py", "vendor/lib/x.py"])
    assert "API routes need tests" in ctx.review_md["REVIEW.md"]
    assert "@missing.md" in ctx.review_md["REVIEW.md"] and "missing.md" in ctx.skipped
    assert "sub/dir.md" in ctx.skipped
    assert "services/billing/REVIEW.md" in ctx.review_md and "vendor/lib/REVIEW.md" not in ctx.review_md
    assert "services/billing/CLAUDE.md" in ctx.claude_md
    assert ctx.nit_cap_override == 2
