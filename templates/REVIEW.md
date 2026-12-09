# Review instructions

<!-- Owned by code owners. Read from the default branch, never from the PR.
     Keep it short; every line here is read on every review. Add a rule only
     when the same comment appeared on at least 2 PRs and can be judged from a
     diff; delete rules that stop earning their place. -->

## What Important means here

Reserve Important for findings that would break behavior, leak data, or block
a rollback: incorrect logic, unscoped database queries, PII in logs or error
messages, and migrations that aren't backward compatible. Style, naming and
refactoring suggestions are Nit at most.

## Cap the nits

Report at most five Nits per review.

## Do not report

- Anything CI already enforces: lint, formatting, type errors
- Generated files under `src/gen/` and any `*.lock` file

## Always check

- New API routes have an integration test
- Log lines don't include email addresses, user IDs, or request bodies
- Database queries are scoped to the caller's tenant

## Evidence

- Behavior claims need a file:line citation in the source, not an inference from naming.
- Start the review with a one-line summary that gives the number of findings,
  or says plainly "No issues found".
