"""Core data types shared by every stage of the pipeline.

Severity follows the three-way split Addy describes for the Claude Code
reviewer (post 2114604912520921136, 2122590683055993308): a finding is
Important, a Nit, or Pre-existing (a bug the PR did not introduce, so the
author is not penalised for it).
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    IMPORTANT = "important"
    NIT = "nit"
    PRE_EXISTING = "pre_existing"

    @property
    def rank(self) -> int:
        # Lower rank sorts first in a report.
        return {"important": 0, "pre_existing": 1, "nit": 2}[self.value]


# Categories the reviewer must never post (A/B-tested filter in the CC write-up:
# "Findings that are only style/diagnostics/cleanup related are filtered out").
NON_BUG_CATEGORIES = frozenset(
    {"style", "formatting", "naming", "cleanup", "refactor", "diagnostics", "docs-wording"}
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


@dataclass
class Finding:
    file: str
    line: int
    title: str
    body: str
    bug_class: str
    category: str = "correctness"
    severity: Severity = Severity.IMPORTANT
    suggested_fix: str = ""
    lens: str = ""
    citations: list[str] = field(default_factory=list)  # "path:line" evidence
    votes_valid: int = 0
    votes_invalid: int = 0
    verifier_notes: list[str] = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        """Stable identity across review cycles.

        Line numbers drift between commits, so the fingerprint uses the file,
        the bug class and the normalised title. This is what lets the
        convergence ledger avoid re-reporting an issue it already raised.
        """
        key = f"{self.file}|{_norm(self.bug_class)}|{_norm(self.title)}"
        return hashlib.sha256(key.encode()).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["severity"] = self.severity.value
        d["fingerprint"] = self.fingerprint
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Finding":
        d = dict(d)
        d.pop("fingerprint", None)
        d["severity"] = Severity(d.get("severity", "important"))
        return cls(**d)


@dataclass
class Evidence:
    """Proof that a check actually ran: the command and what it returned.

    "When you receive a finish notification from an agent, before you look at
    the summary, first review the code snippet of the command executed and its
    output." (2117512471930167377)
    """

    name: str
    command: str
    exit_code: int
    duration_s: float
    output_tail: str
    started_at: str

    @property
    def passed(self) -> bool:
        return self.exit_code == 0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["passed"] = self.passed
        return d
