# Project guide for agents

<!-- Keep this brief. Spend words on what the agent cannot learn by reading the
     repo: decisions made elsewhere, misleading areas, how to verify. -->

## How to verify (run before saying you're done, and show the output)

- Lint: `npm run lint`
- Types: `npm run typecheck`
- Tests: `npm test`
- End to end: use the `verify` skill (.claude/skills/verify/SKILL.md)

Report the commands you ran and what they returned. "Looks done" is not done.

## Misleading areas

- (example) `src/legacy/` looks dead but the nightly export still imports it.

## Decisions that aren't in the code

- (example) We keep REST, not GraphQL, for the public API (decided 2026-03, ADR-12).

## Corrected twice -> written down here

- (add a line each time you correct the agent on the same thing a second time)
