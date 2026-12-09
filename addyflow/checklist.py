"""Reliability checklist triggered by the diff.

"We maintain a reliability checklist with 39 items, each with a trigger that
can be read from a diff, a check, and the incidents or PRs behind it ...
Claude reads the diff and checks only the items whose trigger matches -
usually 3 to 10 - so nobody has to memorize past outages." (2122590683055993308)

File format (reliability-checklist.yml):

    items:
      - id: resume-old-transcripts
        trigger:
          paths: ["src/session/**", "src/messages/types.ts"]   # any changed path
          added_regex: "interface \\w+Message"                 # any added line
        check: "Does a new field load safely from older transcripts that lack it?"
        sources: ["INC-412", "PR #9876"]

An item matches when *every* trigger kind it declares matches (paths AND
regex), so triggers stay precise. An item with no trigger is rejected: a check
that fires on everything is not a trigger, it is noise.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import yaml

from .config import any_match
from .diff import Diff


@dataclass
class ChecklistItem:
    id: str
    check: str
    paths: list[str] = field(default_factory=list)
    added_regex: str | None = None
    sources: list[str] = field(default_factory=list)

    def matches(self, diff: Diff) -> bool:
        if self.paths and not any(any_match(p, self.paths) for p in diff.paths):
            return False
        if self.added_regex and not re.search(self.added_regex, diff.added_text(), re.M):
            return False
        return True


def load(text: str) -> list[ChecklistItem]:
    raw = yaml.safe_load(text) or {}
    items = []
    seen: set[str] = set()
    for it in raw.get("items", []):
        trig = it.get("trigger") or {}
        item = ChecklistItem(
            id=it["id"],
            check=it["check"],
            paths=list(trig.get("paths", [])),
            added_regex=trig.get("added_regex"),
            sources=list(it.get("sources", [])),
        )
        if not item.paths and not item.added_regex:
            raise ValueError(f"checklist item {item.id!r} has no diff-readable trigger")
        if not item.sources:
            raise ValueError(f"checklist item {item.id!r} must cite the incident/PR behind it")
        if item.id in seen:
            raise ValueError(f"duplicate checklist id {item.id!r}")
        if item.added_regex:
            re.compile(item.added_regex)
        seen.add(item.id)
        items.append(item)
    return items


def matching(items: list[ChecklistItem], diff: Diff) -> list[ChecklistItem]:
    return [i for i in items if i.matches(diff)]


def render(items: list[ChecklistItem]) -> str:
    if not items:
        return ""
    lines = ["Reliability checklist items triggered by this diff (check each one):"]
    for i in items:
        lines.append(f"- [{i.id}] {i.check} (from: {', '.join(i.sources)})")
    return "\n".join(lines)
