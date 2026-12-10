"""Review threads: every posted finding must be addressed before merge.

"All findings must be addressed -- fixed or the thread is resolved with a
reason." / "No PR can be merged while there is still an open finding (either
from the code review or the security review). The author can either fix the
issue or close the thread with a short reason (how we deal with a false
positive). A finding will be auto-closed if a subsequent commit addresses the
problem." (2114604912520921136)

Auto-close asks a fresh verifier whether the issue is still present after a
commit that touched the file. Resolution reasons are kept: they are the data
the eval uses to measure noise ("fixed the issue, rejected it, clarified it as
intentional, or decided it didn't matter").
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

from .diff import Diff
from .llm import Backend
from .models import Finding

REACTIONS = ("fixed", "rejected", "intentional", "did_not_matter")

RECHECK_SYSTEM = """\
A reviewer raised the issue below on an earlier commit. Look at the new diff and
the current code. Answer still_present=false only if the new code demonstrably
removes the defect (cite the line). If the diff does not address it, or you
cannot tell, answer still_present=true.
"""
RECHECK_SCHEMA = {
    "type": "object",
    "properties": {"still_present": {"type": "boolean"}, "reason": {"type": "string"}},
    "required": ["still_present", "reason"],
    "additionalProperties": False,
}


@dataclass
class Thread:
    fingerprint: str
    source: str  # code-review | security-review
    file: str
    line: int
    title: str
    severity: str
    status: str = "open"  # open | fixed | resolved
    reaction: str = ""  # one of REACTIONS once closed
    reason: str = ""
    closed_by: str = ""  # author | auto
    bug_class: str = ""
    category: str = ""
    resolved_by: str = ""  # who closed it, when known (lessons need >1 person)


class ThreadStore:
    def __init__(self, path: Path):
        self.path = path
        self.threads: dict[str, Thread] = {}
        if path.exists():
            for d in json.loads(path.read_text()):
                t = Thread(**d)
                self.threads[t.fingerprint] = t

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps([asdict(t) for t in self.threads.values()], indent=2))

    def open_from(self, findings: list[Finding], source: str) -> None:
        for f in findings:
            if f.fingerprint not in self.threads:
                self.threads[f.fingerprint] = Thread(
                    f.fingerprint, source, f.file, f.line, f.title, f.severity.value,
                    bug_class=f.bug_class, category=f.category)

    def resolve(self, fingerprint: str, reaction: str, reason: str, by: str = "") -> Thread:
        if reaction not in REACTIONS:
            raise ValueError(f"reaction must be one of {REACTIONS}")
        if reaction != "fixed" and not reason.strip():
            raise ValueError("closing a thread without fixing it needs a short reason")
        t = self.threads[fingerprint]
        t.status = "fixed" if reaction == "fixed" else "resolved"
        t.reaction, t.reason, t.closed_by, t.resolved_by = reaction, reason, "author", by
        return t

    @property
    def open(self) -> list[Thread]:
        return [t for t in self.threads.values() if t.status == "open"]

    def auto_close(self, backend: Backend, new_diff: Diff, files_context: str, effort: str) -> list[Thread]:
        touched = set(new_diff.paths)
        candidates = [t for t in self.open if t.file in touched]

        def check(t: Thread):
            out = backend.complete_json(
                role="recheck", system=RECHECK_SYSTEM,
                prompt=(f"<issue file=\"{t.file}\" line=\"{t.line}\">{t.title}</issue>\n\n"
                        f"<new_diff>\n{new_diff.raw}\n</new_diff>\n\n<current_code>\n{files_context}\n</current_code>"),
                schema=RECHECK_SCHEMA, effort=effort,
            )
            return t, out

        closed = []
        with ThreadPoolExecutor(8) as ex:
            for t, out in ex.map(check, candidates):
                if out.get("still_present") is False:
                    t.status, t.reaction, t.closed_by = "fixed", "fixed", "auto"
                    t.reason = out.get("reason", "")
                    closed.append(t)
        return closed
