"""What the reviewers see: changed files in full, plus the code that depends on them.

A review that sees only the files in the diff cannot catch the most common
cross-file regression: a signature or behaviour change whose callers were
not updated. The caller sits on an untouched line in an untouched file. A
seeded eval made this concrete (audits/2026-12-09-sonnet-eval.md): the model
found the stale caller when the eval happened to show it, and the CLI never
showed it.

So the context has two parts:
  1. every changed file at the reviewed tree, with line numbers;
  2. references: for each symbol the change defines, redefines or edits the
     body of, the places in *unchanged* files that name it (git grep -w), with
     a few lines around each, under a byte budget.

`review_input_for` assembles the whole ReviewInput. The CLI and the eval both
call it, so an eval measures exactly what the CLI shows the model.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import checklist as ckl
from . import gitutil
from .config import Config, any_match
from .diff import Diff
from .review.engine import ReviewInput
from .review.rulefiles import load as load_rules

MAX_CONTEXT_BYTES = 200_000
MAX_REFERENCE_BYTES = 40_000
MAX_SYMBOLS = 25
MAX_HITS_PER_SYMBOL = 8
RADIUS = 3

# Definitions in the languages addyflow is most often pointed at. A miss only
# costs context; a false symbol is filtered by git grep finding nothing.
_DEF_PATTERNS = [
    re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\("),                      # python def
    re.compile(r"^\s*class\s+([A-Za-z_]\w*)\b"),                                      # python/js/ts/java class
    re.compile(r"^([A-Z][A-Z0-9_]{2,})\s*(?::[^=]*)?=(?!=)"),                         # module constant
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\*?\s+([A-Za-z_$][\w$]*)\s*\("),
    re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"),
    re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Z][A-Z0-9_]{2,})\s*="),   # js constant
    re.compile(r"^func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\("),                     # go
    re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?fn\s+([A-Za-z_]\w*)"),                 # rust
]
_HEADER = re.compile(r"^@@ [^@]* @@ ?(.*)$")
_SKIP = frozenset({"__init__", "main", "setup", "test", "tests", "run", "get", "set", "init", "self", "cls"})


@dataclass(frozen=True)
class Symbol:
    name: str
    path: str        # file whose change touched it
    signature: bool  # its definition line was added or removed (not just its body)


def _def_name(line: str) -> str | None:
    for p in _DEF_PATTERNS:
        m = p.match(line)
        if m:
            return m.group(1)
    return None


def _ok(n: str | None) -> bool:
    return n is not None and n not in _SKIP and len(n) > 2 and not n.startswith("test_")


def changed_symbols(diff: Diff) -> list[Symbol]:
    """Symbols whose definition line changed (first), then symbols whose body
    a hunk edited: each changed line is attributed to the nearest definition
    above it in the hunk (a context line, or git's hunk-header function name)."""
    sig: dict[str, Symbol] = {}
    body: dict[str, Symbol] = {}
    for f in diff.files:
        if f.binary:
            continue
        for text in list(f.removed.values()) + list(f.added.values()):
            n = _def_name(text)
            if n and _ok(n):
                sig.setdefault(n, Symbol(n, f.path, True))
        for h in f.hunks:
            lines = h.splitlines()
            m = _HEADER.match(lines[0])
            current = _def_name(m.group(1)) if m and m.group(1) else None
            for line in lines[1:]:
                code = line[1:] if line[:1] in "+- " else line
                n = _def_name(code)
                if n:
                    current = n
                    continue
                if line[:1] in "+-" and current and _ok(current) and current not in sig:
                    body.setdefault(current, Symbol(current, f.path, False))
    return (list(sig.values()) + list(body.values()))[:MAX_SYMBOLS]


def _grep(tree: str, name: str, root: Path) -> list[tuple[str, int]]:
    proc = subprocess.run(
        ["git", "grep", "-n", "-w", "-F", "-I", "-e", name, tree, "--"],
        cwd=root, capture_output=True, text=True,
    )
    hits = []
    prefix = f"{tree}:"
    for line in proc.stdout.splitlines():
        if line.startswith(prefix):
            line = line[len(prefix):]
        parts = line.split(":", 2)
        if len(parts) == 3 and parts[1].isdigit():
            hits.append((parts[0], int(parts[1])))
    return hits


def references_context(tree: str, diff: Diff, root: Path, ignore: list[str] | None = None,
                       budget: int = MAX_REFERENCE_BYTES) -> str:
    """Call sites and uses of changed symbols in files the diff does not touch."""
    changed = set(diff.paths)
    ignore = ignore or []
    # file -> line -> names referenced there
    want: dict[str, dict[int, set[str]]] = {}
    for sym in changed_symbols(diff):
        n = 0
        for path, line in _grep(tree, sym.name, root):
            if path in changed or any_match(path, ignore):
                continue
            want.setdefault(path, {}).setdefault(line, set()).add(sym.name)
            n += 1
            if n >= MAX_HITS_PER_SYMBOL:
                break
    if not want:
        return ""
    blocks, total = [], 0
    for path in sorted(want):
        text = gitutil.show_file(tree, path, root)
        if text is None:
            continue
        lines = text.splitlines()
        keep: set[int] = set()
        for ln in want[path]:
            keep.update(range(max(1, ln - RADIUS), min(len(lines), ln + RADIUS) + 1))
        names = sorted({n for s in want[path].values() for n in s})
        out, prev = [f"=== {path} (unchanged; refers to: {', '.join(names)}) ==="], 0
        for i in sorted(keep):
            if prev and i > prev + 1:
                out.append("...")
            out.append(f"{i}: {lines[i - 1]}")
            prev = i
        block = "\n".join(out)
        if total + len(block) > budget:
            blocks.append(f"=== {path} === (omitted: reference budget reached; it refers to {', '.join(names)})")
            continue
        total += len(block)
        blocks.append(block)
    head = ("Unchanged code that names symbols this change defines or edits. "
            "Check that each of these uses still holds after the change.")
    return head + "\n\n" + "\n\n".join(blocks)


HUNK_WINDOW = 40
_LOW_PRIORITY = ("docs/", "doc/", "tests/", "test/", "examples/")
_LOW_SUFFIX = (".md", ".rst", ".txt", ".lock", ".json", ".yml", ".yaml", ".toml", ".cfg", ".ini")


def _priority(f) -> tuple:
    """Upgrade order for full text: source before tests/docs/changelogs, then
    the files with the most changed lines."""
    low = f.path.startswith(_LOW_PRIORITY) or f.path.endswith(_LOW_SUFFIX) or "/tests/" in f.path
    return (low, -f.changed_line_count, f.path)


def _numbered(lines: list[str], keep: set[int] | None = None) -> str:
    if keep is None:
        return "\n".join(f"{i + 1}: {l}" for i, l in enumerate(lines))
    out, prev = [], 0
    for i in sorted(keep):
        if prev and i > prev + 1:
            out.append("...")
        out.append(f"{i}: {lines[i - 1]}")
        prev = i
    return "\n".join(out)


def files_context(tree: str, diff: Diff, root: Path, budget: int = MAX_CONTEXT_BYTES) -> str:
    """Changed files at the reviewed tree, with line numbers.

    If every file fits the budget, each is shown in full, in diff order. If not,
    every file first gets windows around its changed lines (so no change is
    ever invisible), and the remaining budget upgrades files to full text in
    priority order. Measured on real click PRs: filling the budget in diff
    order let a 3,000-line file with a 2-line change crowd out the file that
    held the whole change and the bug.
    """
    files = [f for f in diff.files if f.status != "deleted" and not f.binary]
    texts = {}
    for f in files:
        t = gitutil.show_file(tree, f.path, root)
        if t is not None:
            texts[f.path] = t.splitlines()
    full = {p: f"=== {p} ===\n" + _numbered(ls) for p, ls in texts.items()}
    if sum(len(b) for b in full.values()) <= budget:
        return "\n\n".join(full[f.path] for f in files if f.path in full)

    windows: dict[str, str] = {}
    for f in files:
        ls = texts.get(f.path)
        if ls is None:
            continue
        keep: set[int] = set()
        for n in f.added:
            keep.update(range(max(1, n - HUNK_WINDOW), min(len(ls), n + HUNK_WINDOW) + 1))
        for n in f.removed:  # old-side numbers: close enough to place a window on the new side
            keep.update(range(max(1, n - HUNK_WINDOW), min(len(ls), n + HUNK_WINDOW) + 1))
        windows[f.path] = (f"=== {f.path} === (excerpt: changed regions +/-{HUNK_WINDOW} lines; "
                           f"{len(ls)} lines in full)\n" + _numbered(ls, keep))
    chosen = dict(windows)
    total = sum(len(b) for b in chosen.values())
    for f in sorted((f for f in files if f.path in texts), key=_priority):
        extra = len(full[f.path]) - len(chosen[f.path])
        if total + extra <= budget:
            chosen[f.path] = full[f.path]
            total += extra
    out = []
    for f in files:
        if f.path not in chosen:
            continue
        if total > budget and chosen[f.path] is windows[f.path] and _priority(f)[0]:
            out.append(f"=== {f.path} === (omitted: context budget reached; read it before claiming anything about it)")
            total -= len(windows[f.path])
            continue
        out.append(chosen[f.path])
    return "\n\n".join(out)


def build_context(tree: str, diff: Diff, root: Path, cfg: Config | None = None,
                  references: bool = True) -> str:
    files = files_context(tree, diff, root)
    if not references:
        return files
    refs = references_context(tree, diff, root, ignore=list(cfg.ignore_paths) if cfg else None,
                              budget=min(MAX_REFERENCE_BYTES, max(0, MAX_CONTEXT_BYTES - len(files))))
    return files + ("\n\n" + refs if refs else "")


def review_input_for(root: Path, base: str, treeish: str, diff: Diff, intent: str, cfg: Config,
                     incremental_diff: Diff | None = None, references: bool = True) -> ReviewInput:
    """The full input the reviewers get. Rule files and the checklist are read
    from the base ref, never from the change under review."""
    read_base = lambda p: gitutil.show_file(base, p, root)  # noqa: E731
    rules = load_rules(read_base, diff.paths)
    items = []
    ck_text = read_base(cfg.checklist_path)
    if ck_text:
        items = ckl.matching(ckl.load(ck_text), diff)
    return ReviewInput(
        diff=diff, intent=intent, rules=rules, checklist=ckl.render(items),
        files_context=build_context(treeish, diff, root, cfg, references=references),
        head_line_count=lambda p: gitutil.file_line_count(treeish, p, root),
        incremental_diff=incremental_diff,
    )
