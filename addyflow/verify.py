"""Layer 1: pre-PR verification - run the change, keep the evidence.

Sources:
  * "Verification means running the change" / "Instead of saying the task is
    done, we ask it to show us the result." (2114604912520921136, 2122590683055993308)
  * "If a check is still failing after three rounds, Claude stops and brings
    in a human."
  * "If your tests are flaky you'll train the agent to run them again rather
    than fixing the failing code. If your tests are slow, the agent will do
    fewer tests" - so flakiness and slowness are reported, never retried away.
  * "The team also runs cheap checks first."

Evidence is keyed by the git *tree* hash of the content that was checked, so a
later commit gate can prove that exactly these bytes were verified.
"""
from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .config import CheckSpec, Config, state_path
from .models import Evidence

TAIL = 4000


@dataclass
class VerifyReport:
    tree: str
    evidence: list[Evidence]
    escalate: list[str]  # checks that failed max_attempts times in a row
    flaky: list[str]  # checks with different outcomes on identical content
    slow: list[str]
    max_attempts: int = 3

    @property
    def passed(self) -> bool:
        return bool(self.evidence) and all(e.passed for e in self.evidence)

    def to_dict(self) -> dict:
        return {
            "tree": self.tree,
            "passed": self.passed,
            "evidence": [e.to_dict() for e in self.evidence],
            "escalate_to_human": self.escalate,
            "flaky": self.flaky,
            "slow": self.slow,
        }

    def to_markdown(self) -> str:
        lines = [f"## Verification evidence (tree `{self.tree[:12]}`)", ""]
        for e in self.evidence:
            mark = "PASS" if e.passed else "FAIL"
            lines += [f"### {mark} `{e.name}` — exit {e.exit_code} in {e.duration_s:.1f}s",
                      f"```\n$ {e.command}\n{e.output_tail.strip()}\n```"]
        for name in self.escalate:
            lines.append(f"- **Escalate:** `{name}` failed {self.max_attempts} attempts in a row; stop and bring in a human. "
                         "The approach is probably wrong.")
        for name in self.flaky:
            lines.append(f"- **Flaky:** `{name}` gave different results on identical content. "
                         "Find the root cause, or delete the test and write down why. No sleeps, skips or retries.")
        for name in self.slow:
            lines.append(f"- **Slow:** `{name}` exceeded the time budget; slow loops make agents test less.")
        return "\n".join(lines)


def run_check(spec: CheckSpec, cwd: Path) -> Evidence:
    started = datetime.now(timezone.utc).isoformat()
    t0 = time.monotonic()
    try:
        proc = subprocess.run(spec.run, shell=True, cwd=cwd, capture_output=True,
                              text=True, timeout=spec.timeout)
        code, out = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired as e:
        code = 124
        out = f"{(e.stdout or b'')!s}\n[timed out after {spec.timeout}s]"
    return Evidence(name=spec.name, command=spec.run, exit_code=code,
                    duration_s=time.monotonic() - t0, output_tail=out[-TAIL:],
                    started_at=started)


class Verifier:
    def __init__(self, cfg: Config, root: Path):
        self.cfg = cfg
        self.root = root
        self.state = state_path(root, cfg)

    def _history_path(self) -> Path:
        return self.state / "verify-history.jsonl"

    def _attempts_path(self) -> Path:
        return self.state / "verify-attempts.json"

    def run(self, tree: str, only: list[str] | None = None) -> VerifyReport:
        if not self.cfg.checks:
            raise ValueError("pipeline.yml has no verify.checks: give the agent a way to check its work")
        specs = sorted(self.cfg.checks, key=lambda c: c.cost)  # cheap first
        if only:
            specs = [s for s in specs if s.name in only]
        evidence = []
        for spec in specs:
            ev = run_check(spec, self.root)
            evidence.append(ev)
            if not ev.passed:
                break  # don't spend expensive checks on a change that fails a cheap one
        return self._record(tree, evidence)

    def _record(self, tree: str, evidence: list[Evidence]) -> VerifyReport:
        self.state.mkdir(parents=True, exist_ok=True)
        # flaky: same content, same check, different outcome
        history: dict[tuple[str, str], set[bool]] = {}
        hp = self._history_path()
        if hp.exists():
            for line in hp.read_text().splitlines():
                row = json.loads(line)
                history.setdefault((row["tree"], row["check"]), set()).add(row["passed"])
        with hp.open("a") as fh:
            for e in evidence:
                fh.write(json.dumps({"tree": tree, "check": e.name, "passed": e.passed}) + "\n")
                history.setdefault((tree, e.name), set()).add(e.passed)
        flaky = sorted({e.name for e in evidence if len(history[(tree, e.name)]) > 1})

        ap = self._attempts_path()
        attempts = json.loads(ap.read_text()) if ap.exists() else {}
        escalate = []
        for e in evidence:
            a = attempts.get(e.name, {"consecutive_failures": 0, "trees": []})
            if e.passed:
                a = {"consecutive_failures": 0, "trees": []}
            elif tree not in a["trees"]:  # a new attempt = new content
                a["consecutive_failures"] += 1
                a["trees"].append(tree)
            if a["consecutive_failures"] >= self.cfg.max_attempts:
                escalate.append(e.name)
            attempts[e.name] = a
        ap.write_text(json.dumps(attempts, indent=2, sort_keys=True))

        slow = [e.name for e in evidence if e.duration_s > self.cfg.slow_seconds]
        report = VerifyReport(tree=tree, evidence=evidence, escalate=escalate, flaky=flaky, slow=slow,
                              max_attempts=self.cfg.max_attempts)
        ev_dir = self.state / "evidence"
        ev_dir.mkdir(parents=True, exist_ok=True)
        (ev_dir / f"{tree}.verify.json").write_text(json.dumps(report.to_dict(), indent=2))
        return report


def evidence_for(root: Path, cfg: Config, tree: str, kind: str) -> dict | None:
    p = root / cfg.state_dir / "evidence" / f"{tree}.{kind}.json"
    return json.loads(p.read_text()) if p.exists() else None
