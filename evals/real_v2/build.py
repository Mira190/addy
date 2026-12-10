"""Build cases.json from blind validation verdicts.

    python build.py VERDICT.json [VERDICT.json ...]

A mined pair becomes a case only if its validator said all three: the fix
repairs a real behavioural defect, the intro commit introduced it, and a
reviewer could see it from the intro diff. The validator also named the line
a reviewer should point at; here that line is located mechanically among the
lines the intro commit added (so the answer is where the PR put the bug, not
where a later file happens to have it), and cases whose line cannot be found
are dropped with a message, never guessed.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from addyflow.diff import parse  # noqa: E402
from addyflow.gitutil import git  # noqa: E402
from run import PALLETS, split_of  # noqa: E402


def added_lines(repo: Path, sha: str, path: str) -> list[tuple[int, str]]:
    raw = git("diff", "-U0", "--no-color", "--no-ext-diff", f"{sha}^", sha, "--", path, cwd=repo)
    return sorted((n, t) for fd in parse(raw).files for n, t in fd.added.items())


def locate(repo: Path, sha: str, path: str, line: str) -> tuple[int, int] | None:
    """(line, line_end) of the named added line. When the same text was added
    more than once close together (a copy-paste bug is exactly that), the
    answer is the span covering every copy; further apart, it is ambiguous."""
    want = line.strip()
    hits = [n for n, t in added_lines(repo, sha, path) if t.strip() == want]
    if not hits:
        hits = [n for n, t in added_lines(repo, sha, path) if want and want in t]
    if not hits or hits[-1] - hits[0] > 30:
        return None
    return hits[0], hits[-1]


def main(paths: list[str]) -> None:
    verdicts = [v for p in paths for v in json.loads(Path(p).read_text())]
    cases, dropped = [], []
    for v in verdicts:
        if not (v["real_defect"] and v["introduced_by_intro"] and v["detectable"]):
            continue
        repo_name, short = v["id"].rsplit("-", 1)
        repo = PALLETS / repo_name
        sha = git("rev-parse", short, cwd=repo).strip()
        loc = locate(repo, sha, v["path"], v["line"])
        if loc is None:
            dropped.append(v["id"])
            continue
        cases.append({"id": v["id"], "repo": repo_name, "intro": sha, "split": split_of(v["id"]),
                      "confidence": v["confidence"],
                      "answers": [{"file": v["path"], "line": loc[0], "line_end": loc[1], "summary": v["summary"],
                                   "category": v["category"]}]})
    cases.sort(key=lambda c: c["id"])
    (HERE / "cases.json").write_text(json.dumps(cases, indent=1) + "\n")
    by = {s: sum(c["split"] == s for c in cases) for s in ("dev", "holdout")}
    print(f"cases {len(cases)} {by}; dropped (line not found uniquely): {dropped}")


if __name__ == "__main__":
    main(sys.argv[1:])
