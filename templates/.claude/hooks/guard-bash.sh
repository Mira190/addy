#!/bin/sh
# PreToolUse hook for Bash: refuse merges, force pushes, --no-verify, etc.
# Claude Code passes the tool call as JSON on stdin; exit 2 blocks it and shows stderr to the agent.
cmd=$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("command",""))')
addyflow guard --cmd "$cmd"
[ $? -eq 1 ] && exit 2   # 1 = refused; any other failure is reported but doesn't block
exit 0
