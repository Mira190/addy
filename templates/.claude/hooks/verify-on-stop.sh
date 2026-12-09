#!/bin/sh
# Stop hook: the agent may not stop while verification fails.
# stop_hook_active=true means we already blocked once this turn; let it stop and report.
input=$(cat)
active=$(printf '%s' "$input" | python3 -c 'import json,sys; print(str(json.load(sys.stdin).get("stop_hook_active", False)).lower())')
[ "$active" = "true" ] && exit 0
out=$(addyflow verify 2>&1) && exit 0
printf 'Verification failed; fix it or report why before stopping:\n%s\n' "$out" | tail -n 60 >&2
exit 2
