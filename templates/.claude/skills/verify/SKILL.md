---
name: verify
description: Verify a change end to end in the running app before calling it done. Use after any change that affects behavior a user can see.
---

# Verify end to end

Unit tests passing is not the same as the feature working. Do all five steps:

1. Start the stack: `docker compose up -d` (or the project's dev command).
2. Wait until `curl -fsS localhost:3000/healthz` returns 200. Give up after 120s and report the logs.
3. Sign in as the seeded test user (`test@example.com`, password from `.env.test`).
4. Exercise the flow the change touches, the way a user would. Take a screenshot of the end state.
5. Report the steps you ran, what you saw, and the screenshot path.

Do not report success without steps 1-5. If a step fails three times in a row,
stop and say what failed and what you tried; do not add retries, sleeps or
skips to make it pass. Then run `addyflow verify` so the evidence is recorded
against the exact tree.
