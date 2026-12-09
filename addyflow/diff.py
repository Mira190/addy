"""Unified-diff parsing.

The parser has to be exact: the Pre-existing severity depends on knowing
which lines a PR actually added, and the reliability checklist triggers on
added content.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def split_lines(text: str) -> list[str]:
    """Lines as git counts them: split on "\n" only, no trailing empty line."""
    if not text:
        return []
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


@dataclass
class FileDiff:
    path: str
    old_path: str | None = None
    status: str = "modified"  # added | deleted | modified | renamed
    added: dict[int, str] = field(default_factory=dict)  # new line no -> text
    removed: dict[int, str] = field(default_factory=dict)  # old line no -> text
    removed_at: dict[int, int] = field(default_factory=dict)  # old line no -> new-side line it sat before
    hunks: list[str] = field(default_factory=list)
    binary: bool = False

    @property
    def changed_line_count(self) -> int:
        return len(self.added) + len(self.removed)


@dataclass
class Diff:
    files: list[FileDiff]
    raw: str

    @property
    def paths(self) -> list[str]:
        out = []
        for f in self.files:
            out.append(f.path)
            if f.old_path and f.old_path != f.path:
                out.append(f.old_path)
        return out

    @property
    def lines_changed(self) -> int:
        return sum(f.changed_line_count for f in self.files)

    def file(self, path: str) -> FileDiff | None:
        for f in self.files:
            if f.path == path:
                return f
        return None

    def added_text(self) -> str:
        return "\n".join(t for f in self.files for t in f.added.values())

    def is_added_line(self, path: str, line: int, slack: int = 0) -> bool:
        f = self.file(path)
        if f is None:
            return False
        return any(abs(line - n) <= slack for n in f.added)


def _strip_prefix(p: str) -> str:
    p = p.strip()
    if p == "/dev/null":
        return p
    if p.startswith('"') and p.endswith('"'):
        p = p[1:-1]
    return p[2:] if p[:2] in ("a/", "b/") else p


def parse(raw: str) -> Diff:
    files: list[FileDiff] = []
    cur: FileDiff | None = None
    old_no = new_no = 0
    hunk_lines: list[str] = []

    def flush_hunk() -> None:
        nonlocal hunk_lines
        if cur is not None and hunk_lines:
            cur.hunks.append("\n".join(hunk_lines))
        hunk_lines = []

    # Split on "\n" only: git counts lines by newline, while str.splitlines()
    # also breaks on form feed, \x1c-\x1e, \x85 and lone \r, which shifts every
    # line number after such a character.
    for line in split_lines(raw):
        if line.startswith("diff --git "):
            flush_hunk()
            m = re.match(r"diff --git (\S+) (\S+)$", line)
            a, b = (m.group(1), m.group(2)) if m else ("", "")
            cur = FileDiff(path=_strip_prefix(b), old_path=_strip_prefix(a))
            files.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith("new file mode"):
            cur.status = "added"
        elif line.startswith("deleted file mode"):
            cur.status = "deleted"
        elif line.startswith("rename from "):
            cur.status = "renamed"
            cur.old_path = line[len("rename from "):]
        elif line.startswith("rename to "):
            cur.path = line[len("rename to "):]
        elif line.startswith("Binary files "):
            cur.binary = True
        elif line.startswith("--- "):
            p = _strip_prefix(line[4:])
            if p != "/dev/null":
                cur.old_path = p
        elif line.startswith("+++ "):
            p = _strip_prefix(line[4:])
            if p != "/dev/null":
                cur.path = p
        elif line.startswith("@@"):
            flush_hunk()
            m = _HUNK.match(line)
            if m:
                old_no = int(m.group(1))
                new_no = int(m.group(3))
            hunk_lines.append(line)
        elif hunk_lines:
            hunk_lines.append(line)
            if line.startswith("+"):
                cur.added[new_no] = line[1:]
                new_no += 1
            elif line.startswith("-"):
                cur.removed[old_no] = line[1:]
                cur.removed_at[old_no] = new_no
                old_no += 1
            elif line.startswith("\\"):
                pass  # "\ No newline at end of file"
            else:
                old_no += 1
                new_no += 1
    flush_hunk()
    for f in files:
        if f.status == "deleted" and f.old_path:
            f.path = f.old_path
    return Diff(files=files, raw=raw)
