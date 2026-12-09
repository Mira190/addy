"""Load reviewer instructions from the base ref.

Two rules from the corpus are enforced here:

1. Rule files are read from the base/default branch, never from the change:
   "Code Review reads the REVIEW.md file from the base or default branch,
   never from the pull request's changes." (2122590683055993308)
2. CLAUDE.md is project context for every review; REVIEW.md holds review-only
   rules owned by code owners. Root CLAUDE.md plus the CLAUDE.md of each
   changed file's parent directories are read; subdirectory REVIEW.md files
   add checks for their subtree (skipped under test/vendor/generated dirs).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Callable

MAX_INCLUDES = 8
MAX_BYTES = 150_000

SKIP_DIRS = {
    "test", "tests", "__tests__", "testdata", "fixtures", "__fixtures__", "golden",
    "corpus", "snapshots", "__snapshots__", "example", "examples", "sample",
    "samples", "demo", "demos", "generated", "vendor", "third_party", "third-party",
    "thirdparty", "node_modules", "bower_components", "external", "extern", "deps",
    "godeps", "pods", "carthage", "site-packages", "contrib",
}

_INCLUDE = re.compile(r"^@(\S+)\s*$")

Reader = Callable[[str], "str | None"]  # path -> content at base ref


@dataclass
class RuleContext:
    claude_md: dict[str, str] = field(default_factory=dict)
    review_md: dict[str, str] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)

    def render(self) -> str:
        parts = []
        for path, text in self.claude_md.items():
            parts.append(f"<project_context file=\"{path}\">\n{text}\n</project_context>")
        for path, text in self.review_md.items():
            parts.append(f"<review_instructions file=\"{path}\">\n{text}\n</review_instructions>")
        return "\n\n".join(parts)

    @property
    def nit_cap_override(self) -> int | None:
        for text in self.review_md.values():
            m = re.search(r"at most (\w+) nits?", text, re.I)
            if m:
                words = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                         "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
                v = m.group(1).lower()
                return int(v) if v.isdigit() else words.get(v)
        return None

    @property
    def ignored_globs(self) -> list[str]:
        """Backticked globs listed under a 'Do not report' heading."""
        out: list[str] = []
        for text in self.review_md.values():
            section = re.split(r"^##\s+do not report\s*$", text, flags=re.I | re.M)
            if len(section) < 2:
                continue
            body = re.split(r"^##\s", section[1], maxsplit=1, flags=re.M)[0]
            for m in re.finditer(r"`([^`]+)`", body):
                tok = m.group(1)
                if "/" in tok or "*" in tok or tok.startswith("."):
                    out.append(tok.rstrip("/") + ("/**" if tok.endswith("/") else ""))
        return out


def _expand_includes(text: str, read: Reader, ctx: RuleContext) -> str:
    """Replace `@file` lines (root-level files or .claude/skills/<x>/SKILL.md)."""
    out_lines: list[str] = []
    used = 0
    total = len(text.encode())
    for line in text.splitlines():
        m = _INCLUDE.match(line)
        if not m:
            out_lines.append(line)
            continue
        target = m.group(1)
        ok_path = "/" not in target or re.fullmatch(r"\.claude/skills/[^/\s]+/SKILL\.md", target)
        content = read(target) if ok_path else None
        if content is None or used >= MAX_INCLUDES or total + len(content.encode()) > MAX_BYTES:
            ctx.skipped.append(target)
            out_lines.append(line)  # left as plain text, as documented
            continue
        used += 1
        total += len(content.encode())
        out_lines.append(content.rstrip("\n"))
    return "\n".join(out_lines)


def _parent_dirs(path: str) -> list[str]:
    parts = PurePosixPath(path).parts[:-1]
    return ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]


def load(read: Reader, changed_paths: list[str]) -> RuleContext:
    ctx = RuleContext()
    root_claude = read("CLAUDE.md") or read("AGENTS.md")  # AGENTS.md fallback
    if root_claude:
        ctx.claude_md["CLAUDE.md"] = root_claude
    root_review = read("REVIEW.md")
    if root_review:
        ctx.review_md["REVIEW.md"] = _expand_includes(root_review, read, ctx)

    dirs = sorted({d for p in changed_paths for d in _parent_dirs(p)})
    sub_bytes = 0
    for d in dirs:
        c = read(f"{d}/CLAUDE.md")
        if c:
            ctx.claude_md[f"{d}/CLAUDE.md"] = c
        if any(part.lower() in SKIP_DIRS for part in d.split("/")):
            continue
        r = read(f"{d}/REVIEW.md")
        if r:
            if sub_bytes + len(r.encode()) > MAX_BYTES:
                ctx.skipped.append(f"{d}/REVIEW.md")
                continue
            sub_bytes += len(r.encode())
            ctx.review_md[f"{d}/REVIEW.md"] = r
    return ctx
