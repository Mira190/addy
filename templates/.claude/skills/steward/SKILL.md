---
name: steward
description: Drive an open PR to mergeable without merging it. Use when asked to babysit, watch or fix up a PR.
---

# PR steward

Goal: CI green, every review thread answered, the PR mergeable. A human merges.

For each failing check or review comment:

- Classify it (`addyflow.steward.classify_comment`): a fixable defect, a question,
  or something that needs a person (design, security, product, scope).
- Escalate, don't fix, anything that needs a person: write one comment that
  says what was asked, what you'd suggest, and what you need from them.
- Fix the rest in the smallest diff. Run `addyflow verify` before each push.
- At most 3 pushes per issue. After the third, stop and escalate with what you tried.
- Flaky test: report it with the run links. Never retry until green, add sleeps, or skip it.

Never: merge, approve, force-push, push to main, use `--no-verify`, or commit
CLAUDE.md, REVIEW.md, `.claude/`, `.github/`, hooks or anything that looks like
a secret. `addyflow guard --staged` checks this before every commit.

Reply on each thread with what changed and the commit, or why you didn't change it.
