"""Layer 1 evidence + commit gate, run against a real temporary git repo."""
import json
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from addyflow import commitgate, gitutil
from addyflow.config import CheckSpec, Config
from addyflow.verify import Verifier

from .conftest import commit_all, sh


def cfg(**kw) -> Config:
    c = Config(**kw)
    c.checks = kw.get("checks") or [
        CheckSpec("lint", "test -f ok", cost=1),
        CheckSpec("test", "echo ran-tests", cost=5),
    ]
    return c


def test_cheap_checks_first_and_stop_on_failure(repo: Path):
    (repo / "a.txt").write_text("1")
    c = cfg()
    rep = Verifier(c, repo).run(gitutil.worktree_tree(repo))
    assert [e.name for e in rep.evidence] == ["lint"] and not rep.passed  # test never spent
    (repo / "ok").write_text("")
    rep = Verifier(c, repo).run(gitutil.worktree_tree(repo))
    assert rep.passed and "ran-tests" in rep.evidence[1].output_tail
    assert "$ echo ran-tests" in rep.to_markdown()


def test_three_failed_attempts_escalate_to_a_human(repo: Path):
    c = cfg(checks=[CheckSpec("test", "exit 1")])
    v = Verifier(c, repo)
    for i in range(3):
        (repo / "a.txt").write_text(str(i))  # each attempt is new content
        rep = v.run(gitutil.worktree_tree(repo))
    assert rep.escalate == ["test"]
    rep = v.run(gitutil.worktree_tree(repo))  # rerunning same content is not a new attempt
    assert rep.escalate == ["test"]


def test_flaky_is_detected_on_identical_content(repo: Path):
    (repo / "a.txt").write_text("same")
    c = cfg(checks=[CheckSpec("test", "test -f flag && rm flag || (touch flag; exit 1)")])
    v = Verifier(c, repo)
    tree = gitutil.worktree_tree(repo, exclude=(".addyflow", "flag"))
    v.run(tree)
    rep = v.run(tree)
    assert rep.flaky == ["test"]


def test_state_dir_does_not_change_the_tree_hash(repo: Path):
    (repo / "a.txt").write_text("x")
    t1 = gitutil.worktree_tree(repo)
    (repo / ".addyflow").mkdir()
    (repo / ".addyflow" / "junk").write_text("y")
    assert gitutil.worktree_tree(repo) == t1


@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\r"), min_size=1, max_size=80),
       st.lists(st.sampled_from(["verify", "code-review"]), unique=True))
def test_stamp_is_idempotent_and_always_present(msg, methods):
    once = commitgate.stamp(msg, methods)
    assert commitgate.stamp(once, methods) == once
    assert once.count("Verified-By:") == 1
    assert ("Verified-By: none" in once) == (not methods)


def _decide(repo, c, msg="feat: x\n"):
    sh("git add -A", repo)
    return commitgate.decide(repo, c, gitutil.staged_tree(repo), msg)


def test_gate_modes_reason_and_two_block_escape(repo: Path, monkeypatch):
    monkeypatch.setenv("ADDYFLOW_SESSION", "s1")
    (repo / "a.txt").write_text("x")
    off = _decide(repo, cfg(commit_gate_mode="off"))
    assert off.allowed and off.missing == ["verify", "code-review"]
    obs = _decide(repo, cfg(commit_gate_mode="observe"))
    assert obs.allowed and obs.would_block
    log = (repo / ".addyflow" / "commit-gate.jsonl").read_text().splitlines()
    assert json.loads(log[-1])["outcome"] == "would-block"
    enf = cfg(commit_gate_mode="enforce")
    assert _decide(repo, enf, "x\n\nUnverified-Reason: docs typo\n").allowed
    assert not _decide(repo, enf).allowed
    assert not _decide(repo, enf).allowed
    third = _decide(repo, enf)
    assert third.allowed and "blocked twice" in third.message
    assert not _decide(repo, enf).allowed  # counter reset


def test_evidence_counts_only_for_the_exact_content(repo: Path):
    (repo / "ok").write_text("")
    c = cfg(commit_gate_mode="enforce", commit_gate_required=["verify"])
    Verifier(c, repo).run(gitutil.worktree_tree(repo))
    d = _decide(repo, c)
    assert d.allowed and d.methods == ["verify"]
    (repo / "ok").write_text("changed after verify")
    assert not _decide(repo, c).allowed


def test_commit_msg_hook_end_to_end(repo: Path):
    import os
    import sys
    (repo / "pipeline.yml").write_text(
        "version: 1\nverify:\n  checks:\n    - {name: smoke, run: 'true'}\ncommit_gate:\n  mode: enforce\n  required: [verify]\n"
    )
    root = Path(__file__).resolve().parents[1]
    hook = repo / ".git" / "hooks" / "commit-msg"
    hook.write_text(f"#!/bin/sh\nPYTHONPATH={root} exec {sys.executable} -m addyflow commit-msg \"$1\"\n")
    hook.chmod(0o755)
    env = {"PYTHONPATH": str(root), "ADDYFLOW_SESSION": "e2e"}
    r = sh("git add -A && git commit -q -m 'add pipeline'", repo, env, check=False)
    assert r.returncode != 0 and "commit blocked" in r.stderr
    sh(f"{sys.executable} -m addyflow verify", repo, env)
    sh("git add -A && git commit -q -m 'add pipeline'", repo, env)
    body = sh("git log -1 --format=%B", repo).stdout
    assert "Verified-By: verify" in body
