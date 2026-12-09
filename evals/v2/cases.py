"""eval v2 cases: real regressions from pallets/click, plus synthetic cases
built to separate configurations (cross-file, concurrency, long files, two
bugs in one PR) and clean traps.

Every case is a real git repo and commit pair, so `addyflow.context.review_input_for`
builds exactly what the CLI would show the model (changed files in full,
unchanged call sites of changed symbols, rule files from the base).

Answers are located by a unique substring (or the n-th occurrence) in the
head version of the file, so keys cannot drift from the code.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

CLICK = Path(os.environ.get("CLICK_REPO", "/home/user/pallets/click"))
WORK = Path(__file__).parent / ".work"


def A(file, find, key, keywords=(), keywords_any=(), nth=0, span=0, alts=()):
    return {"file": file, "find": find, "nth": nth, "span": span, "key": key,
            "keywords": list(keywords), "keywords_any": list(keywords_any), "alts": list(alts)}


# --------------------------------------------------------------- real (click)
# intro commit = the PR under review; the answer comes from the later fix.
REAL = [
    dict(id="REAL-click-eof-stdin", kind="incident", sha="80efdf6c", tags=["real", "cross_file"],
         fix="93c6966e",
         answers=[A("src/click/testing.py", "def __next__(self) -> str:", span=6,
                    key="Raising EOFError from the input wrapper's __next__ also fires when a command reads "
                        "stdin through a File parameter (iteration), which click turns into Abort: such "
                        "commands now fail under CliRunner. Raise EOFError only in the prompt functions.",
                    keywords_any=["file", "iterat", "abort", "for line", "readline"])]),
    dict(id="REAL-click-style-italic-overline", kind="incident", sha="1e02000e", tags=["real", "two_bugs"],
         fix="05b795c9",
         answers=[A("src/click/termui.py", '53 if underline else 55',
                    key="overline is emitted from the underline flag instead of the overline flag.",
                    keywords=["overline"], keywords_any=["underline"]),
                  A("src/click/termui.py", '5 if underline else 23',
                    key="italic uses the underline flag and code 5 (blink) instead of 3.",
                    keywords=["italic"], keywords_any=["underline", "blink", "3"])]),
    dict(id="REAL-click-flag-value-typed", kind="incident", sha="b5464b7e", tags=["real"],
         fix="4fd2fea0",
         answers=[A("src/click/core.py", "flag_value = not self.default", span=2,
                    key="flag_value defaulting moved under `is_flag and type is None`, so a flag declared "
                        "with an explicit type keeps flag_value=None.",
                    keywords_any=["type"])]),
    dict(id="REAL-click-is-bool-flag", kind="incident", sha="ad52b19c", tags=["real"],
         fix="ee56925b",
         answers=[A("src/click/core.py", "self.is_bool_flag = isinstance(self.type, types.BoolParamType)",
                    key="is_bool_flag is set for any BOOL-typed option, even when is_flag is False.",
                    keywords_any=["is_flag", "non-flag", "not a flag", "flag=false", "is_flag=false",
                                  "regular option", "value option"])]),
    dict(id="REAL-click-completion-nested", kind="incident", sha="0ef55fda", tags=["real"],
         fix="ac6a2acf",
         answers=[A("src/click/shell_completion.py", "args = ctx._protected_args + ctx.args", nth=1, span=1,
                    key="Inside the new `with` blocks, args are read from the parent context before switching "
                        "to the sub-context, so nested groups complete against the wrong args.",
                    keywords_any=["before", "parent", "old context", "previous context", "stale", "order",
                                  "sub_ctx", "wrong context", "outer"]),
                  # The fix (ac6a2acf) changes the chain branch too: a second bug of the same shape.
                  A("src/click/shell_completion.py", "args = sub_ctx.args", nth=0, span=1,
                    key="In the chained-group branch, args are read from the previous sub-context before "
                        "switching to the new one, so chained commands complete against the wrong args.",
                    keywords_any=["before", "parent", "old context", "previous context", "stale", "order",
                                  "sub_sub_ctx", "sub_ctx", "wrong context", "chain"])]),
    dict(id="REALCLEAN-click-exit-stack", kind="clean", sha="555fa9bb37", tags=["real"]),
    dict(id="REALCLEAN-click-catch-exceptions", kind="clean", sha="88328fc874", tags=["real"]),
    dict(id="REALCLEAN-click-no-args-exit-code", kind="clean", sha="d8763b9302", tags=["real"]),
    dict(id="REALCLEAN-click-hide-progressbar", kind="clean", sha="fcd85032cf", tags=["real"]),
]

# ------------------------------------------------------------- synthetic
_LONG_HELPERS = "".join(
    f"\n\ndef _helper_{i}(value):\n    \"\"\"Unrelated helper {i}.\"\"\"\n    if value is None:\n        return {i}\n"
    f"    return value * {i} + {i % 7}\n" for i in range(60))

SYN = [
    dict(id="SYN-cross-file-config-rename", kind="incident", tags=["synthetic", "cross_file"],
         intent="Rename RETRY_LIMIT to MAX_RETRIES in settings for clarity.",
         base={"app/settings.py": "RETRY_LIMIT = 3\nTIMEOUT_S = 10\n",
               "app/http.py": "from app import settings\n\n\ndef fetch(session, url):\n"
                              "    limit = getattr(settings, \"RETRY_LIMIT\", 0)\n"
                              "    for attempt in range(limit + 1):\n"
                              "        resp = session.get(url, timeout=settings.TIMEOUT_S)\n"
                              "        if resp.ok:\n            return resp\n    return resp\n",
               "app/jobs.py": "from app import settings\n\n\ndef job_attempts():\n    return settings.RETRY_LIMIT\n"},
         head={"app/settings.py": "MAX_RETRIES = 3\nTIMEOUT_S = 10\n",
               "app/jobs.py": "from app import settings\n\n\ndef job_attempts():\n    return settings.MAX_RETRIES\n"},
         answers=[A("app/http.py", 'limit = getattr(settings, "RETRY_LIMIT", 0)',
                    key="http.py still reads RETRY_LIMIT via getattr with default 0, so retries silently drop to zero.",
                    keywords_any=["retry_limit", "max_retries", "getattr", "zero", "0"])]),
    dict(id="SYN-cross-file-none-return", kind="incident", tags=["synthetic", "cross_file"],
         intent="find_user: return None for unknown ids instead of raising, so the admin search page can show 'not found'.",
         base={"users/store.py": "class UserNotFound(Exception):\n    pass\n\n\n_USERS = {}\n\n\n"
                                 "def find_user(user_id):\n    \"\"\"The user with this id.\"\"\"\n"
                                 "    try:\n        return _USERS[user_id]\n    except KeyError:\n"
                                 "        raise UserNotFound(user_id) from None\n",
               "users/notify.py": "from users.store import find_user\n\n\ndef email_for(user_id):\n"
                                  "    user = find_user(user_id)\n    return user[\"email\"].lower()\n",
               "admin/search.py": "from users.store import UserNotFound, find_user\n\n\ndef lookup(uid):\n"
                                  "    try:\n        return find_user(uid)\n    except UserNotFound:\n        return None\n"},
         head={"users/store.py": "class UserNotFound(Exception):\n    pass\n\n\n_USERS = {}\n\n\n"
                                 "def find_user(user_id):\n    \"\"\"The user with this id, or None if there is none.\"\"\"\n"
                                 "    return _USERS.get(user_id)\n",
               "admin/search.py": "from users.store import find_user\n\n\ndef lookup(uid):\n    return find_user(uid)\n"},
         answers=[A("users/notify.py", 'return user["email"].lower()', span=1,
                    key="notify.email_for still assumes find_user raises; with None it fails with TypeError "
                        "on user['email'] instead of the old UserNotFound.",
                    keywords_any=["none", "notify", "email_for", "typeerror", "subscript"])]),
    dict(id="SYN-concurrency-iterate-unlocked", kind="incident", tags=["synthetic", "concurrency"],
         intent="Make the session registry thread-safe: guard writes with a lock; add an expiry sweep.",
         base={"web/sessions.py": "import time\n\n_sessions = {}\n\n\ndef add(sid, data):\n"
                                  "    _sessions[sid] = (time.time(), data)\n\n\ndef remove(sid):\n    _sessions.pop(sid, None)\n"},
         head={"web/sessions.py": "import threading\nimport time\n\n_lock = threading.Lock()\n_sessions = {}\nTTL = 3600\n\n\n"
                                  "def add(sid, data):\n    with _lock:\n        _sessions[sid] = (time.time(), data)\n\n\n"
                                  "def remove(sid):\n    with _lock:\n        _sessions.pop(sid, None)\n\n\n"
                                  "def sweep(now=None):\n    \"\"\"Drop expired sessions. Called from a background thread.\"\"\"\n"
                                  "    now = now or time.time()\n    for sid, (created, _) in _sessions.items():\n"
                                  "        if now - created > TTL:\n            remove(sid)\n"},
         answers=[A("web/sessions.py", "for sid, (created, _) in _sessions.items():", span=2,
                    key="sweep iterates _sessions without the lock and removes while iterating: RuntimeError "
                        "(dict changed size) and races with add/remove.",
                    keywords_any=["lock", "iterat", "changed size", "race", "concurren"])]),
    dict(id="SYN-concurrency-async-counter", kind="incident", tags=["synthetic", "concurrency"],
         intent="Count API calls per tenant and persist the counter.",
         base={"api/usage.py": "class Usage:\n    def __init__(self, store):\n        self.store = store\n"},
         head={"api/usage.py": "class Usage:\n    def __init__(self, store):\n        self.store = store\n\n"
                               "    async def record(self, tenant):\n"
                               "        count = await self.store.get(f\"calls:{tenant}\") or 0\n"
                               "        await self.store.set(f\"calls:{tenant}\", count + 1)\n"},
         answers=[A("api/usage.py", "count = await self.store.get", span=1,
                    key="Read-modify-write across awaits: concurrent record() calls lose increments; use an atomic incr.",
                    keywords_any=["atomic", "race", "concurren", "lost", "incr"])]),
    dict(id="SYN-two-bugs-rate-limit", kind="incident", tags=["synthetic", "two_bugs"],
         intent="Add a per-key fixed-window rate limiter: at most `limit` requests per `window_s` seconds.",
         base={"api/__init__.py": ""},
         head={"api/ratelimit.py": "import time\n\n\nclass FixedWindow:\n"
                                   "    def __init__(self, limit, window_s):\n        self.limit = limit\n"
                                   "        self.window_ms = window_s * 1000\n        self._windows = {}\n\n"
                                   "    def allow(self, key, now=None):\n        now = now if now is not None else time.time()\n"
                                   "        start, count = self._windows.get(key, (now, 0))\n"
                                   "        if now - start >= self.window_ms:\n            start, count = now, 0\n"
                                   "        if count > self.limit:\n            return False\n"
                                   "        self._windows[key] = (start, count + 1)\n        return True\n"},
         answers=[A("api/ratelimit.py", "if now - start >= self.window_ms:",
                    key="now and start are in seconds but compared to window_ms: the window effectively lasts 1000x too long.",
                    keywords_any=["second", "millisecond", "1000", "unit", "window_ms"],
                    # the unit error is equally well located where window_ms is computed
                    alts=[{"find": "self.window_ms = window_s * 1000", "nth": 0}]),
                  A("api/ratelimit.py", "if count > self.limit:",
                    key="count > limit admits limit+1 requests per window; should be >=.",
                    keywords_any=[">=", "limit + 1", "limit+1", "off-by-one", "off by one", "one extra"])]),
    dict(id="SYN-long-file-units", kind="incident", tags=["synthetic", "long_context"],
         intent="Checkout: apply the coupon discount from the coupon text before computing tax.",
         base={"shop/checkout.py": "def parse_amount(text):\n    \"\"\"'12.34' -> 1234 (integer cents).\"\"\"\n"
                                   "    whole, _, frac = text.partition('.')\n    return int(whole) * 100 + int((frac + '00')[:2])\n"
                                   + _LONG_HELPERS +
                                   "\n\ndef total_cents(subtotal_cents, tax_rate):\n"
                                   "    return round(subtotal_cents * (1 + tax_rate))\n"},
         head={"shop/checkout.py": "def parse_amount(text):\n    \"\"\"'12.34' -> 1234 (integer cents).\"\"\"\n"
                                   "    whole, _, frac = text.partition('.')\n    return int(whole) * 100 + int((frac + '00')[:2])\n"
                                   + _LONG_HELPERS +
                                   "\n\ndef total_cents(subtotal_cents, tax_rate, coupon_text=None):\n"
                                   "    discount_dollars = parse_amount(coupon_text) if coupon_text else 0\n"
                                   "    discounted = subtotal_cents - discount_dollars * 100\n"
                                   "    return round(max(discounted, 0) * (1 + tax_rate))\n"},
         answers=[A("shop/checkout.py", "discounted = subtotal_cents - discount_dollars * 100", span=1,
                    key="parse_amount already returns cents; multiplying by 100 makes a $5.00 coupon worth $500.",
                    keywords_any=["cent", "100", "unit", "parse_amount"])]),
    dict(id="SYNCLEAN-locked-sweep", kind="clean", tags=["synthetic", "concurrency"],
         intent="Make the session registry thread-safe: guard writes with a lock; add an expiry sweep.",
         base={"web/sessions.py": "import time\n\n_sessions = {}\n\n\ndef add(sid, data):\n"
                                  "    _sessions[sid] = (time.time(), data)\n\n\ndef remove(sid):\n    _sessions.pop(sid, None)\n"},
         head={"web/sessions.py": "import threading\nimport time\n\n_lock = threading.Lock()\n_sessions = {}\nTTL = 3600\n\n\n"
                                  "def add(sid, data):\n    with _lock:\n        _sessions[sid] = (time.time(), data)\n\n\n"
                                  "def remove(sid):\n    with _lock:\n        _sessions.pop(sid, None)\n\n\n"
                                  "def sweep(now=None):\n    \"\"\"Drop expired sessions. Called from a background thread.\"\"\"\n"
                                  "    now = now or time.time()\n    with _lock:\n"
                                  "        expired = [sid for sid, (created, _) in _sessions.items() if now - created > TTL]\n"
                                  "        for sid in expired:\n            del _sessions[sid]\n    return len(expired)\n"}),
    dict(id="SYNCLEAN-complete-rename", kind="clean", tags=["synthetic", "cross_file"],
         intent="Rename RETRY_LIMIT to MAX_RETRIES in settings for clarity.",
         base={"app/settings.py": "RETRY_LIMIT = 3\nTIMEOUT_S = 10\n",
               "app/http.py": "from app import settings\n\n\ndef attempts():\n    return settings.RETRY_LIMIT + 1\n",
               "app/jobs.py": "from app import settings\n\n\ndef job_attempts():\n    return settings.RETRY_LIMIT\n"},
         head={"app/settings.py": "MAX_RETRIES = 3\nTIMEOUT_S = 10\n",
               "app/http.py": "from app import settings\n\n\ndef attempts():\n    return settings.MAX_RETRIES + 1\n",
               "app/jobs.py": "from app import settings\n\n\ndef job_attempts():\n    return settings.MAX_RETRIES\n"}),
    dict(id="SYNCLEAN-long-file-coupon", kind="clean", tags=["synthetic", "long_context"],
         intent="Checkout: apply the coupon discount from the coupon text before computing tax.",
         base={"shop/checkout.py": "def parse_amount(text):\n    \"\"\"'12.34' -> 1234 (integer cents).\"\"\"\n"
                                   "    whole, _, frac = text.partition('.')\n    return int(whole) * 100 + int((frac + '00')[:2])\n"
                                   + _LONG_HELPERS +
                                   "\n\ndef total_cents(subtotal_cents, tax_rate):\n"
                                   "    return round(subtotal_cents * (1 + tax_rate))\n"},
         head={"shop/checkout.py": "def parse_amount(text):\n    \"\"\"'12.34' -> 1234 (integer cents).\"\"\"\n"
                                   "    whole, _, frac = text.partition('.')\n    return int(whole) * 100 + int((frac + '00')[:2])\n"
                                   + _LONG_HELPERS +
                                   "\n\ndef total_cents(subtotal_cents, tax_rate, coupon_text=None):\n"
                                   "    discount_cents = parse_amount(coupon_text) if coupon_text else 0\n"
                                   "    discounted = max(subtotal_cents - discount_cents, 0)\n"
                                   "    return round(discounted * (1 + tax_rate))\n"}),
]


def _git(root, *a):
    return subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, text=True).stdout


def materialize(case) -> tuple[Path, str, str, str]:
    """(repo, base_ref, head_ref, intent) for a case."""
    if "sha" in case:
        sha = _git(CLICK, "rev-parse", case["sha"]).strip()
        msg = _git(CLICK, "show", "-s", "--format=%s%n%n%b", sha).strip()
        return CLICK, f"{sha}^", sha, msg
    root = WORK / case["id"]
    if not (root / ".git").exists():
        root.mkdir(parents=True, exist_ok=True)
        _git(root, "init", "-q")
        env = ["-c", "user.name=e", "-c", "user.email=e@e"]
        for files in (case["base"], case["head"]):
            for p, t in files.items():
                (root / p).parent.mkdir(parents=True, exist_ok=True)
                (root / p).write_text(t)
            _git(root, "add", "-A")
            _git(root, *env, "commit", "-qm", "c")
    return root, "HEAD~1", "HEAD", case["intent"]


def resolve_answers(case, repo, head) -> list[dict]:
    out = []
    for a in case.get("answers", []):
        text = _git(repo, "show", f"{head}:{a['file']}")

        def locate(find, nth, text=text):
            hits = [i + 1 for i, l in enumerate(text.splitlines()) if find in l]
            assert len(hits) > nth, (case["id"], find, hits)
            if nth == 0:
                assert len(hits) == 1, (case["id"], find, hits)
            return hits[nth]
        line = locate(a["find"], a["nth"])
        r = {"file": a["file"], "line": line, "line_end": line + a["span"], "key": a["key"],
             "keywords": a["keywords"], "keywords_any": a["keywords_any"], "alts": []}
        for alt in a["alts"]:
            al = locate(alt["find"], alt.get("nth", 0))
            r["alts"].append({"file": alt.get("file", a["file"]), "line": al, "line_end": al + alt.get("span", 0)})
        out.append(r)
    return out


CASES = REAL + SYN
