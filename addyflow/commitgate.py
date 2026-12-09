"""Commit gate + verification stamp.

Reconstructed from "Start a new gate in observe mode" (2122590683055993308):

  * "we stamp each commit with how it was verified. The stamp even includes
    'none' so we can query for commits that weren't verified."
  * "a commit gate that can block a commit if the session did not contain
    /code-review or /verify ... off, observe, and enforce modes."
  * "Observe mode will log what would have been blocked"
  * "Any commit can carry an explanation in its message as to why it didn't
    get verified. If commits have been blocked twice in the session, the next
    one will be allowed through so Claude doesn't get stuck."

Install as a commit-msg hook (see templates/hooks/commit-msg).
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from .config import Config, state_path
from .verify import evidence_for

TRAILER = "Verified-By"
REASON = "Unverified-Reason"
SESSION_WINDOW_S = 3600


@dataclass
class GateDecision:
    allowed: bool
    methods: list[str]
    missing: list[str]
    message: str
    would_block: bool = False


def _session_id() -> str:
    for var in ("ADDYFLOW_SESSION", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID"):
        if os.environ.get(var):
            return os.environ[var]
    return f"window-{int(time.time() // SESSION_WINDOW_S)}"


def methods_for_tree(root: Path, cfg: Config, tree: str) -> list[str]:
    methods = []
    v = evidence_for(root, cfg, tree, "verify")
    if v and v.get("passed"):
        methods.append("verify")
    r = evidence_for(root, cfg, tree, "code-review")
    if r is not None:  # a review ran on these bytes; its findings are its own gate
        methods.append("code-review")
    return methods


def stamp(message: str, methods: list[str]) -> str:
    message = re.sub(rf"^{TRAILER}:.*\n?", "", message, flags=re.M).rstrip("\n")
    value = ", ".join(methods) if methods else "none"
    sep = "\n" if re.search(r"^[\w-]+: .+$", message.splitlines()[-1] if message else "") else "\n\n"
    return f"{message}{sep}{TRAILER}: {value}\n"


def decide(root: Path, cfg: Config, tree: str, message: str) -> GateDecision:
    methods = methods_for_tree(root, cfg, tree)
    missing = [m for m in cfg.commit_gate_required if m not in methods]
    mode = cfg.commit_gate_mode
    if mode == "off" or not missing:
        return GateDecision(True, methods, missing, "ok")
    has_reason = bool(re.search(rf"^{REASON}:\s*\S", message, flags=re.M))
    log = state_path(root, cfg) / "commit-gate.jsonl"
    entry = {"ts": time.time(), "tree": tree, "missing": missing, "mode": mode, "reason": has_reason}
    if mode == "observe":
        with log.open("a") as fh:
            fh.write(json.dumps({**entry, "outcome": "would-block" if not has_reason else "allowed-with-reason"}) + "\n")
        return GateDecision(True, methods, missing, "observe: would have blocked", would_block=not has_reason)
    # enforce
    if has_reason:
        with log.open("a") as fh:
            fh.write(json.dumps({**entry, "outcome": "allowed-with-reason"}) + "\n")
        return GateDecision(True, methods, missing, "allowed: commit explains why it is unverified")
    counter_p = root / cfg.state_dir / "commit-gate-blocks.json"
    counters = json.loads(counter_p.read_text()) if counter_p.exists() else {}
    sid = _session_id()
    blocks = counters.get(sid, 0)
    if blocks >= 2:
        counters[sid] = 0
        counter_p.write_text(json.dumps(counters))
        with log.open("a") as fh:
            fh.write(json.dumps({**entry, "outcome": "allowed-after-two-blocks"}) + "\n")
        return GateDecision(True, methods, missing, "allowed: blocked twice this session already")
    counters[sid] = blocks + 1
    counter_p.write_text(json.dumps(counters))
    with log.open("a") as fh:
        fh.write(json.dumps({**entry, "outcome": "blocked"}) + "\n")
    return GateDecision(
        False, methods, missing,
        f"commit blocked: missing {', '.join(missing)} for this exact content (tree {tree[:12]}). "
        f"Run `addyflow verify` / `addyflow review --worktree`, or add '{REASON}: <why>' to the message.",
    )
