"""Prompts and output schemas for the review agents.

Wording is distilled from Addy's posts; the comments name the source idea.

Style rules for these prompts, from the same sources:
  * goal, reasons and completion criteria rather than a numbered procedure or
    ALL-CAPS rules ("ALL CAPS directions, 'think harder' ... tend to lead to
    over-enforced rules and overwork", 2119332146485891501; "give Claude the
    goal, the reasons behind it, and completion criteria ... avoid boosters and
    scripted reasoning", Unhobbling agent harnesses, shared in 2130565205382009002);
  * no "double-check your work" rituals: verification is a separate stage with
    a fresh context (the verifiers), not an instruction to the finder.
"""
from __future__ import annotations

FINDER_SYSTEM = """You are one of several independent bug finders reviewing a code change before
it merges. The goal is to catch defects that would break behaviour in
production, leak data, or block a rollback, so a human reviewer can spend their
attention on design and risk instead. Style, naming and refactoring are out of
scope: linters and the author own those, and reporting them buries real bugs.

The change has a stated intent. A diff that is locally correct but doesn't do
what was intended, or that breaks something elsewhere in the system, is a
defect; for a bug fix, a patch over the symptom that leaves the root cause is
one too.

A finding is useful when the author can act on it without re-deriving it: it
points at a file and line present in the material below, cites the code that
shows the problem ("path:line") rather than inferring behaviour from names, and
names the bug class (for example "unscoped tenant query") so every instance can
be fixed, not just one line. Separate verifiers will try to disprove each
finding, so an unsupported claim costs time and is dropped. Zero findings is a
complete, valid answer.
"""

LENSES = {
    "general": "Look at the whole change; no particular focus.",
    "correctness": "Focus on logic errors: wrong conditions, wrong defaults, broken control flow, incorrect results.",
    "edge_cases": "Focus on edge cases and error paths: empty/null/boundary inputs, failures of called code, partial writes, retries.",
    "intent": "Focus on intent: does the diff do what the PR description says? Does it reinterpret a requirement? What did it silently leave out?",
    "concurrency_state": "Focus on state: ordering, transaction boundaries, races, caching and invalidation, idempotency.",
    "cross_system": "Focus on what this change breaks elsewhere: callers, persisted data written by older versions, public APIs, migrations, config.",
    "contracts": "Focus on contracts the change alters or relies on: default values, signatures and parameter names, return and state formats (including pickled or stored data), behaviour subclasses inherit or override, and the language and platform versions the project supports. For each, ask who depended on the old behaviour (callers, subclasses, data written by older versions, users on the oldest supported runtime) and whether it still works for them.",
    "data_safety": "Focus on data safety: PII in logs/errors, missing authorization or tenant scoping, injection, secrets.",
    "security": "You are the security reviewer. Find exploitable issues: authn/authz gaps, injection, SSRF, path traversal, unsafe deserialization, secrets in code or logs, unsafe defaults.",
}

FINDER_SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "file": {"type": "string"},
                    "line": {"type": "integer"},
                    "title": {"type": "string"},
                    "body": {"type": "string"},
                    "bug_class": {"type": "string"},
                    "category": {
                        "type": "string",
                        "enum": [
                            "correctness", "security", "data_loss", "performance",
                            "reliability", "style", "naming", "cleanup", "refactor",
                            "diagnostics", "formatting", "docs-wording",
                        ],
                    },
                    "severity": {"type": "string", "enum": ["important", "nit"]},
                    "suggested_fix": {"type": "string"},
                    "citations": {"type": "array", "items": {"type": "string"}},
                },
                "required": [
                    "file", "line", "title", "body", "bug_class", "category",
                    "severity", "suggested_fix", "citations",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["findings"],
    "additionalProperties": False,
}

# Verifiers see the claim and the code, never the finder's chain of reasoning:
# a fresh context, biased to disprove ("Three agents will try to disprove them").
VERIFIER_SYSTEM = """\
You are verifying one candidate bug report against the code. Try to disprove it.
Check the callers, guards and tests that reach the code. If they rule the bug
out, it is invalid. If the report only concerns style, naming or cleanup, it is
invalid. If the cited file or line does not contain what the report claims, it
is invalid. Mark it valid only if you can point to the specific code that makes
it a real defect.
"""

# v2 (candidate, real_v2 dev): most wrong rejections there read "the change is
# deliberate, so not a defect" for regressions the project later fixed. Looking
# intentional is not the same as being asked for.
VERIFIER_SYSTEM_V2 = VERIFIER_SYSTEM + """\
A change that looks deliberate is not thereby correct. If the diff changes
behaviour that callers, subclasses, stored data or users on a supported
platform relied on, and the PR intent neither asks for nor announces that
change, the report is valid: judge it by who breaks, not by whether the code
looks intentional. Mark it invalid as intended only when the PR intent, or a
changelog or docs edit in this diff, states the new behaviour.
"""

VERIFIER_SCHEMA = {
    "type": "object",
    "properties": {
        "valid": {"type": "boolean"},
        "reason": {"type": "string"},
        "citations": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["valid", "reason", "citations"],
    "additionalProperties": False,
}

DISPROVER_SYSTEM = """\
You are given a proposed review rule mined from past review comments and
reverts. Try to disprove that it is a good rule: find cases where it would
flag correct code, cases where it cannot be judged from a diff, or evidence
that the examples are coincidence. Answer disproved=true only with a concrete
counterexample.
"""

DISPROVER_SCHEMA = {
    "type": "object",
    "properties": {"disproved": {"type": "boolean"}, "reason": {"type": "string"}},
    "required": ["disproved", "reason"],
    "additionalProperties": False,
}


def finder_shared(*, intent: str, rules: str, checklist: str, diff_text: str,
                  files_context: str) -> str:
    """Material identical for every finder lens in one cycle. Sent first and
    cached; long documents before the question also reads better."""
    parts = [f"<pr_intent>\n{intent or '(no description given)'}\n</pr_intent>"]
    if rules:
        parts.append(rules)
    if checklist:
        parts.append(f"<checklist>\n{checklist}\n</checklist>")
    parts.append(f"<diff>\n{diff_text}\n</diff>")
    if files_context:
        parts.append(f"<surrounding_code>\n{files_context}\n</surrounding_code>")
    return "\n\n".join(parts)


def finder_prompt(*, lens: str, already_reported: list[str]) -> str:
    """The part that differs per finder: its lens, and what earlier cycles raised."""
    parts = []
    if already_reported:
        parts.append(
            "<already_reported>\nThese issues were raised in earlier review rounds. Do not report them again:\n"
            + "\n".join(f"- {t}" for t in already_reported)
            + "\n</already_reported>"
        )
    parts.append(f"<lens>{LENSES[lens]}</lens>")
    return "\n\n".join(parts)


def verifier_shared(*, rules: str, files_context: str, diff_text: str) -> str:
    """Material identical for every verifier of every candidate in one cycle."""
    parts = []
    if rules:
        parts.append(rules)
    parts.append(f"<diff>\n{diff_text}\n</diff>")
    if files_context:
        parts.append(f"<surrounding_code>\n{files_context}\n</surrounding_code>")
    return "\n\n".join(parts)


def verifier_prompt(*, finding: dict, history: list[str] | None = None) -> str:
    claim = (
        f"File: {finding['file']}\nLine: {finding['line']}\nTitle: {finding['title']}\n"
        f"Bug class: {finding['bug_class']}\nClaim: {finding['body']}\n"
        f"Cited: {', '.join(finding.get('citations', []))}"
    )
    out = f"<candidate>\n{claim}\n</candidate>"
    if history:
        # Human outcomes on earlier PRs (addyflow/lessons.py). Context only: a
        # past dismissal of the same class is not evidence about this code.
        out += ("\n\n<review_history>\n" + "\n".join(f"- {h}" for h in history) +
                "\nThis is context about how this repo treated similar findings before, not a rule. "
                "Judge this candidate only on the evidence in the code. If it is a real defect here, "
                "it is valid regardless of this history.\n</review_history>")
    return out
