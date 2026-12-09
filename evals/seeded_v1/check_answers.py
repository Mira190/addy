"""Validate every answer in relay/answers against its request's JSON schema."""
import json
import sys
from pathlib import Path

import jsonschema

root = Path(__file__).parent / "relay"
bad = 0
checked = 0
for a in sorted((root / "answers").glob("*.json")):
    rp = root / "requests" / a.name
    if not rp.exists():  # requests are not committed; only answers to live requests can be checked
        continue
    checked += 1
    req = json.loads(rp.read_text())
    try:
        jsonschema.validate(json.loads(a.read_text()), req["schema"])
    except Exception as e:  # noqa: BLE001
        bad += 1
        print(f"INVALID {a.name}: {str(e).splitlines()[0]}")
print(f"{checked} answers checked against live requests, {bad} invalid")
sys.exit(1 if bad else 0)
