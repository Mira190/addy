"""pipeline.yml loading, with defaults that encode Addy's stated numbers.

Every default below has a source in the corpus (see knowledge/traceability.md):
  * max_cycles = 3      "The review system asks the author to re-evaluate the
                         approach after three cycles." / "If a check is still
                         failing after three rounds, Claude stops and brings in
                         a human." / steward "pushes at most 3 times"
  * quorum              "A separate vote decides if a finding is valid ... only
                         confirming the findings that have enough votes"
  * nit_cap = 5         REVIEW.md example "Report at most five Nits per review"
  * commit_gate.mode    "off, observe, and enforce modes" - start in observe
"""
from __future__ import annotations

import functools
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_PROTECTED = [
    # Files that set the rules. Agents never commit these; a human does.
    # ("The watch's own commits also leave out the files that set the rules:
    #  .github/, CODEOWNERS, CLAUDE.md, .claude/, git hooks")
    "CLAUDE.md",
    "**/CLAUDE.md",
    "AGENTS.md",
    "REVIEW.md",
    "**/REVIEW.md",
    ".claude/**",
    ".github/**",
    "CODEOWNERS",
    "**/CODEOWNERS",
    ".githooks/**",
    ".husky/**",
    "pipeline.yml",
    ".addyflow/policy/**",
]

SECRET_NAME_PATTERNS = [
    "**/.env",
    "**/.env.*",
    ".env",
    ".env.*",
    "**/*.pem",
    "**/*.key",
    "**/id_rsa*",
    "**/*credentials*.json",
    "**/*secret*",
]

# Paths that always need a human, regardless of risk tier ("Auditing dangerous
# code (billing, auto-updater, CI workflows)"; "Designate humans as the approvers
# for code and policies controlling auth, billing, CI, and release workflows, as
# well as installers").
DEFAULT_SENSITIVE = [
    ".github/workflows/**",
    "**/auth/**",
    "**/billing/**",
    "**/payments/**",
    "**/migrations/**",
    "**/*updater*/**",
    "**/install*",
    "**/release/**",
]

LEVELS: dict[str, dict[str, Any]] = {
    "quick": {"lenses": ["general"], "verifiers": 1, "quorum": 1},
    # `contracts` added after real_v2: dev 29->31/40, holdout 22->23/28, no case
    # lost on either split (audits/2026-12-10-real-v2-optimization.md); ~+20% calls.
    "standard": {
        "lenses": ["correctness", "edge_cases", "intent", "contracts"],
        "verifiers": 3,
        "quorum": 2,
    },
    "deep": {
        "lenses": [
            "correctness",
            "edge_cases",
            "intent",
            "contracts",
            "concurrency_state",
            "cross_system",
            "data_safety",
        ],
        "verifiers": 5,
        "quorum": 3,
    },
}


@functools.lru_cache(maxsize=512)
def _glob_re(pattern: str) -> re.Pattern[str]:
    out = []
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def glob_match(path: str, pattern: str) -> bool:
    """Gitignore-like matching: `**` crosses directories, `*` does not."""
    return bool(_glob_re(pattern).match(path))


def any_match(path: str, patterns: list[str]) -> bool:
    return any(glob_match(path, p) for p in patterns)


@dataclass
class CheckSpec:
    name: str
    run: str
    timeout: int = 600
    cost: int = 1  # cheap checks run first ("The team also runs cheap checks first")


@dataclass
class Config:
    model: str = "claude-opus-5-5"
    effort: str = "medium"  # "Opus 5.5 at medium is a great daily driver"
    level: str = "standard"
    max_cycles: int = 3
    nit_cap: int = 5
    ignore_paths: list[str] = field(default_factory=list)
    checks: list[CheckSpec] = field(default_factory=list)
    max_attempts: int = 3
    slow_seconds: int = 300
    commit_gate_mode: str = "observe"
    commit_gate_required: list[str] = field(default_factory=lambda: ["verify", "code-review"])
    protected_paths: list[str] = field(default_factory=lambda: list(DEFAULT_PROTECTED))
    sensitive_paths: list[str] = field(default_factory=lambda: list(DEFAULT_SENSITIVE))
    checklist_path: str = "reliability-checklist.yml"
    state_dir: str = ".addyflow"

    @property
    def level_spec(self) -> dict[str, Any]:
        return LEVELS[self.level]


def load(path: str | Path | None = None, text: str | None = None) -> Config:
    if text is None:
        p = Path(path or "pipeline.yml")
        text = p.read_text() if p.exists() else ""
    raw = yaml.safe_load(text) or {}
    if raw.get("version", 1) != 1:
        raise ValueError("pipeline.yml: only version 1 is supported")
    cfg = Config()
    cfg.model = raw.get("model", cfg.model)
    cfg.effort = raw.get("effort", cfg.effort)
    review = raw.get("review", {}) or {}
    cfg.level = review.get("level", cfg.level)
    if cfg.level not in LEVELS:
        raise ValueError(f"review.level must be one of {sorted(LEVELS)}")
    cfg.max_cycles = int(review.get("max_cycles", cfg.max_cycles))
    cfg.nit_cap = int(review.get("nit_cap", cfg.nit_cap))
    cfg.ignore_paths = list(review.get("ignore_paths", []))
    verify = raw.get("verify", {}) or {}
    cfg.checks = [CheckSpec(**c) for c in verify.get("checks", [])]
    cfg.max_attempts = int(verify.get("max_attempts", cfg.max_attempts))
    cfg.slow_seconds = int(verify.get("slow_seconds", cfg.slow_seconds))
    gate = raw.get("commit_gate", {}) or {}
    cfg.commit_gate_mode = gate.get("mode", cfg.commit_gate_mode)
    if cfg.commit_gate_mode not in ("off", "observe", "enforce"):
        raise ValueError("commit_gate.mode must be off | observe | enforce")
    cfg.commit_gate_required = list(gate.get("required", cfg.commit_gate_required))
    cfg.protected_paths = list(DEFAULT_PROTECTED) + list(raw.get("protected_paths", []))
    cfg.sensitive_paths = list(DEFAULT_SENSITIVE) + list(raw.get("sensitive_paths", []))
    cfg.checklist_path = raw.get("checklist", cfg.checklist_path)
    cfg.state_dir = raw.get("state_dir", cfg.state_dir)
    return cfg


def state_path(root: Path, cfg: Config) -> Path:
    """The pipeline's private state directory, ignored by git so that it can
    never change the tree hash that evidence is bound to."""
    p = Path(root) / cfg.state_dir
    p.mkdir(parents=True, exist_ok=True)
    gi = p / ".gitignore"
    if not gi.exists():
        gi.write_text("*\n")
    return p
