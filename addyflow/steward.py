"""Post-PR stewardship guardrails: what an unattended agent may and may not do.

From the /ship + /steward write-up (2125492213903978917):
  * "Claude is told to make small changes and elevate the bigger ones" -
    redesign requests, unresolved security issues.
  * "It also pushes at most 3 times for a given issue, and then reports the
    attempted solutions."
  * "Claude is told never to merge the PR" and cannot force-push.
  * "The command will not commit changes that touch files with names that
    look like secrets, or files that set rules, like CLAUDE.md, REVIEW.md, or
    anything in the .claude/ or .github/ directories."
  * "a PR that's in the middle of a design debate is a bad one because that's
    your debate to settle."

And from "Design the run that doesn't need you" (2119332146485891501): an
unattended run must answer five questions before it starts.
"""
from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from .config import SECRET_NAME_PATTERNS, any_match

MAX_PUSHES_PER_ISSUE = 3

ESCALATE_PATTERNS = [
    (r"\b(redesign|re-architect|new api|change the api|bigger scope|rewrite)\b", "design change requested"),
    (r"\b(security|vulnerab|cve|auth bypass|injection|leak)\b", "security issue"),
    (r"\b(should we|do we want|product decision|is this the right)\b", "product/design question"),
]

FORBIDDEN_COMMANDS = [
    (r"\bgh\s+pr\s+merge\b", "merging is a human decision"),
    (r"\bgh\s+api\b.*\b/merge\b", "merging is a human decision"),
    (r"\bgit\s+push\b.*(--force\b|-f\b|--force-with-lease\b|\+\S+)", "no force pushes"),
    (r"\bgit\s+push\b.*\b(main|master)\b", "never push to the default branch"),
    (r"\bgit\s+commit\b.*--no-verify\b", "hooks may not be skipped"),
    (r"\bgit\s+reset\s+--hard\b", "destructive"),
    (r"\bgh\s+pr\s+review\b.*--approve\b", "agents do not approve"),
]


def guard_paths(paths: list[str], protected: list[str]) -> list[str]:
    """Return the problems with committing `paths` as an agent."""
    problems = []
    for p in paths:
        if any_match(p, SECRET_NAME_PATTERNS):
            problems.append(f"{p}: name looks like a secret")
        elif any_match(p, protected):
            problems.append(f"{p}: rule-setting file; a human commits these")
    return problems


def guard_command(cmd: str) -> str | None:
    """PreToolUse-style check for shell commands an unattended agent runs."""
    try:
        norm = " ".join(shlex.split(cmd, posix=True))
    except ValueError:  # unbalanced quotes: match on the raw text instead
        norm = cmd
    for pat, why in FORBIDDEN_COMMANDS:
        if re.search(pat, norm):
            return why
    return None


def classify_comment(text: str) -> str | None:
    """Return an escalation reason, or None if the agent may act on it."""
    low = text.lower()
    for pat, why in ESCALATE_PATTERNS:
        if re.search(pat, low):
            return why
    return None


@dataclass
class IssueLedger:
    path: Path
    pushes: dict[str, list[str]] = field(default_factory=dict)  # issue -> attempt notes

    @classmethod
    def load(cls, path: Path) -> "IssueLedger":
        led = cls(path)
        if path.exists():
            led.pushes = json.loads(path.read_text())
        return led

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.pushes, indent=2))

    def may_push(self, issue: str) -> bool:
        return len(self.pushes.get(issue, [])) < MAX_PUSHES_PER_ISSUE

    def record(self, issue: str, note: str) -> None:
        if not self.may_push(issue):
            raise RuntimeError(f"{issue}: {MAX_PUSHES_PER_ISSUE} pushes already; escalate to the author")
        self.pushes.setdefault(issue, []).append(note)

    def escalation_report(self, issue: str) -> str:
        tries = self.pushes.get(issue, [])
        lines = [f"Escalating '{issue}' after {len(tries)} attempts. Tried:"]
        lines += [f"  {i + 1}. {t}" for i, t in enumerate(tries)]
        return "\n".join(lines)


@dataclass
class UnattendedRunSpec:
    """The five questions to answer before an agent runs without you."""

    done: str  # goal condition, spec file, or failing test to turn green
    self_verification: str  # test suite, Stop hook, review step
    boundaries: str  # permissions, sandbox, worktree, the one branch it may push
    guardrails: str  # turn limit or spend limit
    output_and_approver: str  # PR or summary, and who approves irreversible actions

    def problems(self) -> list[str]:
        return [f"{k}: unanswered" for k, v in self.__dict__.items() if not str(v).strip()]
