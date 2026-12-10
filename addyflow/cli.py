"""addyflow command line.

    addyflow verify                      # layer 1: run the change, keep evidence
    addyflow review --base main          # layer 2: multi-agent review of HEAD
    addyflow review --base main --worktree   # pre-commit review of uncommitted work
    addyflow review --base main --security   # layer 3: security review
    addyflow threads list|resolve ...    # every finding addressed or resolved with a reason
    addyflow approvals --base main --pr pr.json   # layer 5: risk-scaled approval
    addyflow gate --base main --pr pr.json        # everything together
    addyflow commit-msg .git/COMMIT_EDITMSG       # commit gate + Verified-By stamp
    addyflow guard --staged | --cmd "<shell>"     # unattended-agent guardrails
    addyflow checklist --base main
    addyflow eval cases.jsonl --split test
    addyflow metrics prs.jsonl [--before old.jsonl]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from . import approvals as appr
from . import checklist as ckl
from . import classifiers, commitgate, config, gate, gitutil, metrics, risk, steward
from .conditions import Answer, Env
from .diff import parse
from .lessons import LessonStore
from .llm import PendingAnswer, make_backend
from .context import MAX_CONTEXT_BYTES, review_input_for
from .review.engine import Ledger, Reviewer
from .threads import ThreadStore
from .verify import Verifier, evidence_for



def _root() -> Path:
    return Path(gitutil.git("rev-parse", "--show-toplevel").strip())


def _cfg(root: Path, base: str | None) -> config.Config:
    # pipeline.yml is itself a rule file: read it from the base ref when one is given.
    if base:
        text = gitutil.show_file(base, "pipeline.yml", root)
        if text is not None:
            return config.load(text=text)
    return config.load(root / "pipeline.yml")


def _target(args, root: Path) -> tuple[str, str, str]:
    """Return (label, tree-ish to read files from, tree hash)."""
    if getattr(args, "worktree", False):
        t = gitutil.worktree_tree(root)
        return "worktree", t, t
    sha = gitutil.rev_parse(args.head, root)
    return sha, sha, gitutil.rev_parse(f"{sha}^{{tree}}", root)


def cmd_verify(args) -> int:
    root = _root()
    cfg = _cfg(root, None)
    tree = gitutil.worktree_tree(root, exclude=(cfg.state_dir,))
    rep = Verifier(cfg, root).run(tree, only=args.only)
    print(rep.to_markdown())
    if rep.escalate:
        return 2
    return 0 if rep.passed else 1


def cmd_review(args) -> int:
    root = _root()
    cfg = _cfg(root, args.base)
    if args.level:
        cfg.level = args.level
    label, treeish, tree = _target(args, root)
    mb = gitutil.git("merge-base", args.base, "HEAD", cwd=root).strip()
    raw = gitutil.git("diff", "-U3", "--no-color", "--no-ext-diff", mb, treeish, cwd=root)
    diff = parse(raw)
    if not diff.files:
        print("No changes to review.")
        return 0
    kind = "security-review" if args.security else "code-review"
    key = args.pr or gitutil.git("rev-parse", "--abbrev-ref", "HEAD", cwd=root).strip().replace("/", "_")
    if key == "HEAD":  # detached: a branch name would make unrelated commits share one ledger
        key = f"detached-{label[:12]}" if label != "worktree" else f"detached-{tree[:12]}"
    state = config.state_path(root, cfg)
    ledger_p = state / "reviews" / f"{key}.{kind}.json"
    ev = state / "evidence"
    ledger = Ledger.load(ledger_p)
    cached = ev / f"{tree}.{kind}.json"
    if ledger.last_reviewed_head == tree and cached.exists() and \
            json.loads(cached.read_text()).get("status") != "incomplete":
        # Same content as the last completed cycle: show that result again.
        # A rerun is not a new cycle; counting it would hit the cycle cap
        # without anything having changed.
        print(f"note: {tree[:12]} was already reviewed in cycle {ledger.cycles}; showing that result",
              file=sys.stderr)
        d = json.loads(cached.read_text())
        print(json.dumps({k: v for k, v in d.items() if k != "markdown"}, indent=2) if args.json
              else d.get("markdown", d.get("summary", "")))
        return 3 if d.get("status") == "re-evaluate" else (0 if d.get("passed") else 1)
    incremental = None
    if ledger.last_reviewed_head and ledger.last_reviewed_head != tree:
        inc_raw = gitutil.git("diff", "-U3", "--no-color", ledger.last_reviewed_head, treeish, cwd=root, check=False)
        incremental = parse(inc_raw) if inc_raw.strip() else None
        if incremental is not None and not set(incremental.paths) <= set(diff.paths):
            # The step since the last review touches files this change does not:
            # the ledger belongs to some other change (a reused branch name, a
            # rebase onto new upstream). Diffing against it would show the model
            # unrelated code as if this change had reverted it.
            print(f"note: ledger {ledger_p.name} is from a different change; starting a new review",
                  file=sys.stderr)
            ledger, incremental = Ledger(), None
    intent = Path(args.intent_file).read_text() if args.intent_file else (args.intent or "")
    # Same assembly the eval uses (addyflow/context.py): changed files plus
    # unchanged call sites of changed symbols, rules read from the base ref.
    rinp = review_input_for(root, args.base, treeish, diff, intent, cfg, incremental_diff=incremental,
                            references=not getattr(args, "no_references", False))
    ctx, rules = rinp.files_context, rinp.rules
    backend = make_backend(args.backend, cfg.model, getattr(args, "relay_dir", None))
    lenses = ["security", "data_safety"] if args.security else None
    lessons_p = state / "lessons.json"
    lessons = LessonStore(lessons_p) if lessons_p.exists() and not getattr(args, "no_lessons", False) else None
    if lessons is not None and any(p.startswith(cfg.state_dir.rstrip("/") + "/") for p in diff.paths):
        # A change may not edit what judges it: a PR that touches the state dir
        # could plant "lessons" that teach the reviewer to look away.
        print(f"note: this change touches {cfg.state_dir}/; review history (lessons) not used", file=sys.stderr)
        lessons = None
    reviewer = Reviewer(backend, cfg, lenses=lenses, lessons=lessons)

    store = ThreadStore(state / "threads" / f"{key}.json")
    if incremental is not None:
        for t in store.auto_close(backend, incremental, ctx, cfg.effort):
            print(f"auto-closed {t.fingerprint}: {t.title}", file=sys.stderr)

    res = reviewer.review(rinp, ledger)
    ledger.last_reviewed_head = tree
    ledger.save(ledger_p)
    store.open_from(res.findings, kind)
    store.save()
    ev.mkdir(parents=True, exist_ok=True)
    (ev / f"{tree}.{kind}.json").write_text(json.dumps({**res.to_dict(), "markdown": res.to_markdown()}, indent=2))
    if rules.skipped:
        print(f"note: rule includes skipped: {', '.join(rules.skipped)}", file=sys.stderr)
    out = json.dumps(res.to_dict(), indent=2) if args.json else res.to_markdown()
    print(out)
    if res.status == "re-evaluate":
        return 3
    return 0 if res.passed else 1


def cmd_threads(args) -> int:
    root = _root()
    cfg = _cfg(root, None)
    store = ThreadStore(root / cfg.state_dir / "threads" / f"{args.pr}.json")
    if args.action == "list":
        for t in store.threads.values():
            print(f"{t.fingerprint}  {t.status:8}  {t.severity:12}  {t.file}:{t.line}  {t.title}")
        return 0
    store.resolve(args.fingerprint, args.reaction, args.reason or "", by=getattr(args, "by", "") or "")
    store.save()
    return 0


def cmd_lessons(args) -> int:
    """Experience memory from human thread outcomes (addyflow/lessons.py)."""
    root = _root()
    cfg = _cfg(root, None)
    state = root / cfg.state_dir
    store = LessonStore(state / "lessons.json")
    if args.action == "ingest":
        for p in sorted((state / "threads").glob("*.json")):
            for lid in store.ingest(p.stem, list(ThreadStore(p).threads.values())):
                le = store.lessons[lid]
                print(f"{lid}  -> {le.status:9}  {le.scope or '/'}  {le.bug_class}")
        store.save()
        return 0
    if args.action == "activate":
        report = json.loads(Path(args.gate_report).read_text())
        try:
            le = store.activate(args.id, report)
        except (KeyError, ValueError) as e:
            print(f"refused: {e}", file=sys.stderr)
            return 1
        store.save()
        print(f"{le.id} active (gate {le.gate})")
        return 0
    for le in store.lessons.values():
        print(f"{le.id}  {le.status:9}  dismissed={len(le.dismissed_prs)} fixed={len(le.fixed_prs)} "
              f"shown={le.shown}  {le.scope or '/'}  {le.bug_class}")
    return 0


def _pr(path: str) -> dict:
    return json.loads(Path(path).read_text())


def _decision(args, root: Path, cfg: config.Config, prj: dict) -> appr.Decision | None:
    text = gitutil.show_file(args.base, ".claude/approvals.yml", root)
    if text is None:
        return None
    policy = appr.parse_policy(text)
    mb = gitutil.git("merge-base", args.base, prj["head_sha"], cwd=root).strip()
    diff = parse(gitutil.git("diff", "--no-color", mb, prj["head_sha"], cwd=root))
    head_tree = gitutil.rev_parse(f"{prj['head_sha']}^{{tree}}", root)
    env = Env(facts={
        "lines_changed": diff.lines_changed,
        "files_changed": len(diff.files),
        "author": prj["author"],
        "author_trusted": prj["author"] in policy.trusted_authors,
        "agent_authored": bool(prj.get("agent_authored")),
    })
    rv = evidence_for(root, cfg, head_tree, "code-review")
    if rv is not None:
        sev = "high" if any(f["severity"] == "important" for f in rv["findings"]) else (
            "minimal" if rv["findings"] else "none")
        env.answers["claude/code_review"] = Answer({"result": "pass" if rv["passed"] else "fail", "severity": sev})
    rk = risk.classify(diff, cfg.sensitive_paths)
    env.answers["addyflow/risk"] = Answer({"tier": rk.tier})
    env.orders["addyflow/risk.tier"] = risk.ORDER
    wanted = [n.split("/", 1)[1] for n in policy.referenced_classifiers if n.startswith("repo/")]
    defs = classifiers.load_repo_classifiers(lambda p: gitutil.show_file(args.base, p, root), wanted)
    if defs:
        backend = make_backend(args.backend, cfg.model, getattr(args, "relay_dir", None))
        pr_text = f"Title/body:\n{prj.get('body', '')}\n\nDiff:\n{diff.raw[:MAX_CONTEXT_BYTES]}"
        for name, d in defs.items():
            classifiers.register_orders(env, f"repo/{name}", d)
            env.answers[f"repo/{name}"] = classifiers.run_custom(d, backend, pr_text, cfg.effort)
    pr = appr.PullRequest(
        author=prj["author"], head_sha=prj["head_sha"], changed_paths=diff.paths,
        approvals=[appr.Approval(**a) for a in prj.get("approvals", [])],
        agent_authored=bool(prj.get("agent_authored")), operator=prj.get("operator"),
        head_commit_trusted=prj.get("head_commit_trusted", True),
    )
    return appr.decide(policy, pr, env, cfg.sensitive_paths, code_review_passed=bool(rv and rv["passed"]))


def cmd_approvals(args) -> int:
    root = _root()
    cfg = _cfg(root, args.base)
    d = _decision(args, root, cfg, _pr(args.pr))
    if d is None:
        print("no .claude/approvals.yml on the base branch")
        return 2
    print(json.dumps(d.to_dict(), indent=2))
    return 0 if d.check_conclusion != "failure" else 1


def cmd_gate(args) -> int:
    root = _root()
    cfg = _cfg(root, args.base)
    prj = _pr(args.pr)
    head_tree = gitutil.rev_parse(f"{prj['head_sha']}^{{tree}}", root)
    d = _decision(args, root, cfg, prj)
    key = prj.get("key") or args.pr_key
    store = ThreadStore(root / cfg.state_dir / "threads" / f"{key}.json") if key else None
    res = gate.evaluate(gate.GateInput(
        head_sha=prj["head_sha"],
        verify=evidence_for(root, cfg, head_tree, "verify"),
        review=evidence_for(root, cfg, head_tree, "code-review"),
        security=evidence_for(root, cfg, head_tree, "security-review"),
        open_threads=[t.__dict__ for t in store.open] if store else [],
        ci_checks=prj.get("ci_checks", {}),
        approvals=d.to_dict() if d else None,
        pr_body=prj.get("body", ""),
    ))
    print(json.dumps(res.to_dict(), indent=2))
    return 0 if res.mergeable else 1


def cmd_commit_msg(args) -> int:
    root = _root()
    cfg = _cfg(root, None)
    msg_p = Path(args.file)
    msg = msg_p.read_text()
    tree = gitutil.staged_tree(root)
    if args.agent:
        problems = steward.guard_paths(gitutil.staged_paths(root), cfg.protected_paths)
        if problems:
            print("agent commit refused:\n  " + "\n  ".join(problems), file=sys.stderr)
            return 1
    d = commitgate.decide(root, cfg, tree, msg)
    if not d.allowed:
        print(d.message, file=sys.stderr)
        return 1
    if d.would_block:
        print(f"[addyflow observe] would block: missing {', '.join(d.missing)}", file=sys.stderr)
    msg_p.write_text(commitgate.stamp(msg, d.methods))
    return 0


def cmd_guard(args) -> int:
    if args.cmd:
        why = steward.guard_command(args.cmd)
        if why:
            print(f"refused: {why}", file=sys.stderr)
            return 1
        return 0
    root = _root()
    cfg = _cfg(root, None)
    problems = steward.guard_paths(gitutil.staged_paths(root), cfg.protected_paths)
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


def cmd_checklist(args) -> int:
    root = _root()
    cfg = _cfg(root, args.base)
    text = gitutil.show_file(args.base, cfg.checklist_path, root)
    if text is None:
        print(f"no {cfg.checklist_path} on {args.base}")
        return 0
    diff = parse(gitutil.diff(args.base, args.head, root))
    print(ckl.render(ckl.matching(ckl.load(text), diff)) or "no checklist items triggered")
    return 0


def cmd_risk(args) -> int:
    root = _root()
    cfg = _cfg(root, args.base)
    r = risk.classify(parse(gitutil.diff(args.base, args.head, root)), cfg.sensitive_paths)
    print(json.dumps(r.__dict__, indent=2))
    return 0


def cmd_eval(args) -> int:
    from . import evals

    cfg = config.load(args.config) if args.config else config.Config()
    if args.level:
        cfg.level = args.level
    reviewer = Reviewer(make_backend(args.backend, cfg.model, getattr(args, "relay_dir", None)), cfg)
    rep = evals.run(evals.load_cases(Path(args.cases)), reviewer, only_split=args.split)
    print(json.dumps(rep.to_dict(), indent=2))
    return 0


def cmd_metrics(args) -> int:
    load = lambda p: [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()]
    after = load(args.prs)
    out = metrics.compare(load(args.before), after) if args.before else metrics.summarize(after)
    print(json.dumps(out, indent=2, default=str))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="addyflow", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("verify", help="run pipeline.yml checks on the working tree")
    s.add_argument("--only", nargs="*")
    s.set_defaults(fn=cmd_verify)

    s = sub.add_parser("review", help="multi-agent review")
    s.add_argument("--base", required=True)
    s.add_argument("--head", default="HEAD")
    s.add_argument("--worktree", action="store_true")
    s.add_argument("--security", action="store_true")
    s.add_argument("--level", choices=list(config.LEVELS))
    s.add_argument("--intent")
    s.add_argument("--intent-file")
    s.add_argument("--pr")
    s.add_argument("--backend", default="anthropic", choices=["anthropic", "none", "relay"])
    s.add_argument("--relay-dir", help="relay backend: directory for requests/ and answers/ (default .addyflow/relay)")
    s.add_argument("--no-lessons", action="store_true", help="ignore .addyflow/lessons.json")
    s.add_argument("--no-references", action="store_true",
                   help="show only the changed files, not unchanged call sites of changed symbols")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_review)

    s = sub.add_parser("threads")
    s.add_argument("action", choices=["list", "resolve"])
    s.add_argument("--pr", required=True)
    s.add_argument("--fingerprint")
    s.add_argument("--reaction", choices=["fixed", "rejected", "intentional", "did_not_matter"])
    s.add_argument("--reason")
    s.add_argument("--by", help="who closed it; lessons need closures by more than one person")
    s.set_defaults(fn=cmd_threads)

    s = sub.add_parser("lessons", help="experience memory learnt from human thread outcomes")
    s.add_argument("action", choices=["list", "ingest", "activate"])
    s.add_argument("--id")
    s.add_argument("--gate-report", help="JSON from addyflow.selfimprove.gate with accepted=true")
    s.set_defaults(fn=cmd_lessons)

    for name, fn in (("approvals", cmd_approvals), ("gate", cmd_gate)):
        s = sub.add_parser(name)
        s.add_argument("--base", required=True)
        s.add_argument("--pr", required=True, help="PR facts JSON")
        s.add_argument("--pr-key")
        s.add_argument("--backend", default="anthropic", choices=["anthropic", "none", "relay"])
        s.add_argument("--relay-dir", help="relay backend: directory for requests/ and answers/ (default .addyflow/relay)")
        s.set_defaults(fn=fn)

    s = sub.add_parser("commit-msg", help="commit-msg hook: gate + Verified-By stamp")
    s.add_argument("file")
    s.add_argument("--agent", action="store_true", help="also refuse rule/secret files")
    s.set_defaults(fn=cmd_commit_msg)

    s = sub.add_parser("guard")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--staged", action="store_true")
    g.add_argument("--cmd")
    s.set_defaults(fn=cmd_guard)

    for name, fn in (("checklist", cmd_checklist), ("risk", cmd_risk)):
        s = sub.add_parser(name)
        s.add_argument("--base", required=True)
        s.add_argument("--head", default="HEAD")
        s.set_defaults(fn=fn)

    s = sub.add_parser("eval")
    s.add_argument("cases")
    s.add_argument("--split", choices=["tune", "test"])
    s.add_argument("--level", choices=list(config.LEVELS))
    s.add_argument("--config")
    s.add_argument("--backend", default="anthropic", choices=["anthropic", "none", "relay"])
    s.add_argument("--relay-dir", help="relay backend: directory for requests/ and answers/ (default .addyflow/relay)")
    s.set_defaults(fn=cmd_eval)

    s = sub.add_parser("metrics")
    s.add_argument("prs")
    s.add_argument("--before")
    s.set_defaults(fn=cmd_metrics)

    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except PendingAnswer as e:  # relay backend: an outside answerer has work to do
        d = Path(getattr(args, "relay_dir", None) or ".addyflow/relay")
        print(f"addyflow: waiting on model answers ({e}). Write each answers/<key>.json for the "
              f"requests in {d / 'requests'} and re-run until no request is pending.", file=sys.stderr)
        return 4
    except (ValueError, yaml.YAMLError) as e:  # bad pipeline.yml / policy / checklist
        print(f"addyflow: configuration error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
