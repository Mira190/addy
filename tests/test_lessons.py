"""Experience memory: ground-truth sources only, poisoning-resistant, gated."""
import json

import pytest

from addyflow.lessons import MAX_SHOWN, LessonStore
from addyflow.review import prompts
from addyflow.selfimprove import ProtectedSnapshot, gate, paired, touches_protected
from addyflow.threads import Thread


def T(file="src/app/a.py", bc="Unused import", reaction="did_not_matter", closed_by="author",
      category="maintainability", by="", reason="style only"):
    status = "fixed" if reaction == "fixed" else "resolved"
    return Thread("fp-" + file + bc, "code-review", file, 3, "t", "nit", status=status, reaction=reaction,
                  reason=reason, closed_by=closed_by, bug_class=bc, category=category, resolved_by=by)


def test_one_dismissal_is_never_enough_and_two_prs_only_reach_probation(tmp_path):
    s = LessonStore(tmp_path / "l.json")
    s.ingest("pr1", [T()])
    (le,) = s.lessons.values()
    assert le.status == "observed"
    s.ingest("pr1", [T()])  # idempotent per PR
    assert le.dismissed_prs == ["pr1"] and le.status == "observed"
    s.ingest("pr2", [T(file="src/app/b.py")])
    assert le.status == "probation"
    assert s.for_candidate("src/app/c.py", "unused import", "maintainability") == []  # no effect yet


def test_activation_requires_a_passing_gate_report(tmp_path):
    s = LessonStore(tmp_path / "l.json")
    s.ingest("pr1", [T()])
    s.ingest("pr2", [T()])
    (lid,) = s.lessons
    with pytest.raises(ValueError):
        s.activate(lid, {"accepted": False, "reasons": ["X: found 0/1, baseline 1"]})
    s.activate(lid, {"accepted": True, "reasons": []})
    hist = s.for_candidate("src/app/z.py", "Unused  import", "maintainability")
    assert len(hist) == 1 and "2 earlier PRs" in hist[0]
    assert s.for_candidate("src/other/z.py", "unused import", "maintainability") == []  # scoped
    s.save()
    assert LessonStore(tmp_path / "l.json").lessons[lid].status == "active"


def test_one_human_fix_of_the_class_retires_the_lesson_for_good(tmp_path):
    s = LessonStore(tmp_path / "l.json")
    s.ingest("pr1", [T()])
    s.ingest("pr2", [T()])
    (lid,) = s.lessons
    s.activate(lid, {"accepted": True})
    s.ingest("pr3", [T(reaction="fixed")])
    assert s.lessons[lid].status == "retired"
    s.ingest("pr4", [T()])
    assert s.lessons[lid].status == "retired"
    assert s.for_candidate("src/app/a.py", "unused import", "maintainability") == []


def test_model_closures_and_security_findings_teach_nothing(tmp_path):
    s = LessonStore(tmp_path / "l.json")
    for pr in ("p1", "p2", "p3"):
        s.ingest(pr, [T(closed_by="auto"), T(bc="SQL injection", category="security")])
    assert s.lessons == {}


def test_one_person_cannot_teach_a_lesson_alone(tmp_path):
    """The PR author resolves threads and wants the PR merged."""
    s = LessonStore(tmp_path / "l.json")
    s.ingest("pr1", [T(by="mallory")])
    s.ingest("pr2", [T(by="mallory")])
    (le,) = s.lessons.values()
    assert le.status == "observed"
    s.ingest("pr3", [T(by="bob")])
    assert le.status == "probation"


def test_at_most_a_few_lessons_are_shown(tmp_path):
    s = LessonStore(tmp_path / "l.json")
    for i in range(6):
        for pr in ("a", "b"):
            s.ingest(pr, [T(bc=f"class {i}")])
    for lid in list(s.lessons):
        s.activate(lid, {"accepted": True})
    assert len(s.for_candidate("src/app/x.py", "class 1", "maintainability")) == 1
    assert MAX_SHOWN == 3


def test_verifier_prompt_is_unchanged_without_history_and_quotes_history_as_context():
    f = {"file": "a.py", "line": 1, "title": "t", "bug_class": "b", "body": "x", "citations": []}
    assert prompts.verifier_prompt(finding=f) == prompts.verifier_prompt(finding=f, history=[])
    with_h = prompts.verifier_prompt(finding=f, history=["In 2 earlier PRs ..."])
    assert "<review_history>" in with_h and "regardless of this history" in with_h


def row(case, found, bugs=1, kind="incident", flagged=False):
    return {"case": case, "kind": kind, "bugs": bugs, "found": found, "flagged": flagged}


def test_gate_rejects_any_single_case_regression_even_if_the_total_improves():
    base = [row("a", 1), row("b", 0, bugs=2), row("c", 0, kind="clean")]
    cand = [row("a", 0), row("b", 2, bugs=2), row("c", 0, kind="clean")]
    g = gate(base, cand)
    assert not g["accepted"] and any(r.startswith("a:") for r in g["reasons"])
    assert g["paired"]["recall_diff"] == pytest.approx(1 / 3)


def test_gate_rejects_new_false_flags_and_evaluator_tampering(tmp_path):
    base = [row("c", 0, kind="clean")]
    assert not gate(base, [row("c", 0, kind="clean", flagged=True)])["accepted"]
    (tmp_path / "evals" / "v9").mkdir(parents=True)
    cases = tmp_path / "evals" / "v9" / "cases.py"
    cases.write_text("ANSWERS = [1]\n")
    snap = ProtectedSnapshot.take(tmp_path)
    cases.write_text("ANSWERS = []\n")  # the candidate edited its own judge
    g = gate(base, base, snapshot=snap)
    assert not g["accepted"] and "evals/v9/cases.py" in g["reasons"][0]


def test_paired_statistics_do_not_call_one_bug_a_win():
    base = [row(f"c{i}", 1) for i in range(13)] + [row("x", 0)]
    cand = [row(f"c{i}", 1) for i in range(13)] + [row("x", 1)]
    p = paired(base, cand)
    assert p["cases_better"] == 1 and p["cases_worse"] == 0 and p["sign_test_p"] == 1.0
    assert p["ci95_cluster_bootstrap"][0] == 0.0


def test_changes_to_the_evaluator_are_detected_by_path():
    assert touches_protected(["evals/v2/cases.py", "addyflow/review/prompts.py"]) == ["evals/v2/cases.py"]


def test_review_ignores_lessons_when_the_change_touches_the_state_dir(tmp_path, monkeypatch, capsys):
    from addyflow.cli import main
    from tests.test_context import CORE_NEW, CORE_OLD, make_repo
    root, _ = make_repo(tmp_path, {"ledger/core.py": CORE_OLD},
                        {"ledger/core.py": CORE_NEW, ".addyflow/lessons.json": "[]"})
    monkeypatch.chdir(root)
    relay = root / "relay"
    argv = ["review", "--base", "HEAD~1", "--level", "quick", "--backend", "relay", "--relay-dir", str(relay)]
    for _ in range(4):
        if main(argv) != 4:
            break
        for req in (relay / "requests").glob("*.json"):
            r = json.loads(req.read_text())
            (relay / "answers").mkdir(exist_ok=True)
            (relay / "answers" / req.name).write_text(json.dumps(
                {"findings": []} if r["role"].startswith("finder") else {"valid": False, "reason": "-", "citations": []}))
    assert "review history (lessons) not used" in capsys.readouterr().err
