"""Validate every answer in relay/answers against its request's JSON schema."""
import json
import sys
from pathlib import Path

import jsonschema

root = Path(__file__).parent / (sys.argv[1] if len(sys.argv) > 1 else "relay")
bad = 0
for a in sorted((root / "answers").glob("*.json")):
    req = json.loads((root / "requests" / a.name).read_text())
    try:
        jsonschema.validate(json.loads(a.read_text()), req["schema"])
    except Exception as e:  # noqa: BLE001
        bad += 1
        print(f"INVALID {a.name}: {str(e).splitlines()[0]}")
print(f"{len(list((root / 'answers').glob('*.json')))} answers, {bad} invalid")
sys.exit(1 if bad else 0)
