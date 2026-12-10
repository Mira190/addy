"""Mine real regression cases from a git history (pallets/click by default).

A case is the commit that introduced a bug, reviewed as a PR; the answer key
comes from the later commit that fixed it. Pairing is by `git blame`: every
line the fix removed or rewrote must trace back to one earlier commit, and
that commit must be a reviewable size. Clean controls are commits of similar
size whose added source lines all still survive, unchanged, at HEAD.

    python -I mine_click.py /path/to/click > candidates.json

real_v2: generalised to any repo and source prefix, and it records the
answer anchors mechanically: for each line the fix removed that blames to the
intro commit, the text of that line (as the intro left it) and its path.
These anchors are the location half of the judge; whether a pair is a real,
diff-detectable defect is decided separately (validate step), never by the
miner.

    python -I mine.py REPO SRC_PREFIX [SINCE] > candidates-<repo>.json
"""
import json
import re
import subprocess
import sys
from collections import Counter

REPO = sys.argv[1]
SRC = sys.argv[2]
SINCE = sys.argv[3] if len(sys.argv) > 3 else "2016-01-01"


def git(*a, check=True):
    p = subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True)
    if check and p.returncode:
        raise RuntimeError(p.stderr)
    return p.stdout


def numstat(sha):
    rows = []
    for line in git("show", "--numstat", "--format=", sha).splitlines():
        a, d, path = line.split("\t", 2)
        if a != "-":
            rows.append((int(a), int(d), path))
    return rows


def removed_lines(sha, path):
    """Old-side line numbers the commit removed or rewrote in path."""
    out, old = [], 0
    for line in git("show", "-U0", "--format=", sha, "--", path).splitlines():
        m = re.match(r"^@@ -(\d+)(?:,(\d+))? ", line)
        if m:
            old = int(m.group(1))
            continue
        if line.startswith("-") and not line.startswith("---"):
            if line[1:].strip():
                out.append(old)
            old += 1
    return out


def blame_commits(sha, path, lines, anchors=None):
    c = Counter()
    for ln in lines:
        b = git("blame", "-l", "-f", "-s", "-L", f"{ln},{ln}", f"{sha}^", "--", path, check=False)
        if b:
            m = re.match(r"^\^?([0-9a-f]{40})\s+(\S+)\s+\d+\)\s?(.*)$", b.rstrip("\n"))
            if not m:
                continue
            c[m.group(1)] += 1
            if anchors is not None:
                anchors.append({"commit": m.group(1), "path": m.group(2), "text": m.group(3)})
    return c


def main():
    fixes = git("log", "--no-merges", "--format=%H\t%s", "-i", "--grep=fix", f"--since={SINCE}", "--", SRC).splitlines()
    cands, seen = [], set()
    for row in fixes:
        sha, subj = row.split("\t", 1)
        ns = [r for r in numstat(sha) if r[2].startswith(SRC) and r[2].endswith(".py")]
        if not ns or len(ns) > 2 or sum(a + d for a, d, _ in ns) > 40:
            continue
        rem = {p: removed_lines(sha, p) for _, d, p in ns if d}
        if not any(rem.values()):
            continue  # pure additions: nothing to blame
        blamed, anchors = Counter(), []
        for p, lines in rem.items():
            blamed += blame_commits(sha, p, lines, anchors)
        if not blamed:
            continue
        intro, hits = blamed.most_common(1)[0]
        if hits < sum(blamed.values()) * 0.8 or intro in seen:
            continue
        ins = numstat(intro)
        src_rows = [r for r in ins if r[2].startswith(SRC)]
        size = sum(a + d for a, d, _ in ins)
        parents = git("show", "-s", "--format=%P", intro).split()
        if len(parents) != 1 or not src_rows or size > 400 or len(ins) > 8 or size < 6:
            continue
        seen.add(intro)
        cands.append({
            "intro": intro, "intro_subject": git("show", "-s", "--format=%s", intro).strip(),
            "intro_size": size, "intro_files": [r[2] for r in ins],
            "fix": sha, "fix_subject": subj, "fix_files": [r[2] for r in ns],
            "anchors": [a for a in anchors if a["commit"] == intro and a["text"].strip()],
        })
    json.dump({"regressions": cands}, sys.stdout, indent=1)


if __name__ == "__main__":
    main()
