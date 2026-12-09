#!/bin/bash
# One review pass per commit (session-board dogfood, audits/2026-12-09-session-board-verification.md).
# Re-run after answering open relay requests until no commit exits 4.
S=${DOGFOOD_DIR:?set DOGFOOD_DIR to a work dir holding a click clone at ./click}
ADDY=$(cd "$(dirname "$0")/../.." && pwd)
cd $S/click
for c in 7e2545f 7996a89 90a2973 f8c5a8e fc518e4 a6256bf; do
  git checkout -q --detach $c
  git log -1 --format=%B $c > $S/intent-$c.txt
  PYTHONPATH=$ADDY python -m addyflow.cli review --base $c^ --level standard --backend relay \
     --relay-dir $S/relay/$c --intent-file $S/intent-$c.txt --json > $S/out-$c.json 2> $S/err-$c.txt
  code=$?
  open=0
  if [ -d $S/relay/$c/requests ]; then
    for r in $S/relay/$c/requests/*.json; do [ -f $S/relay/$c/answers/$(basename $r) ] || open=$((open+1)); done
  fi
  echo "$c exit=$code open=$open"
done
