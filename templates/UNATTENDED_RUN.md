# Before an agent runs without you

Answer all five, or don't start the run (`addyflow.steward.UnattendedRunSpec`).

1. **Done:** what does done look like? (goal condition, spec file, or a failing test it has to turn green)
2. **Self-verification:** how does it check itself? (test suite, Stop hook, review step)
3. **Boundaries:** what may it touch? (permissions, sandbox, worktree, the one branch it may push)
4. **Guardrails:** when does it stop? (turn limit or spend limit)
5. **Output + approver:** where does the result go and who approves irreversible actions? (a PR or summary; a human)

Pilot first: run a batch job on three files, fix the prompt, then run the rest.
Watch the first few runs of anything new before you trust it unattended.
