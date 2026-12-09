"""Seeded-bug eval set v1 for addyflow: 10 incident PRs + 4 clean controls.

Each case is (base files, head files, intent, answer). Diffs are produced by real
git so they look like what `addyflow review` sees. The answer line is located by
a unique substring in the head file, so the key cannot drift from the code.
Usage: python -I build_cases.py OUT.jsonl
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

CASES = []


def case(id, kind, intent, base, head, answer=None):
    CASES.append(dict(id=id, kind=kind, intent=intent, base=base, head=head, answer=answer))


# ---------------------------------------------------------------- incidents
case("INC-tenant-scope", "incident",
     "Add an optional status filter to the invoice list endpoint.",
     {"billing/invoices.py": '''\
from billing.db import query


def list_invoices(db, tenant_id, limit=50):
    """Invoices visible to one tenant, newest first."""
    sql = (
        "SELECT id, amount_cents, status, created_at FROM invoices "
        "WHERE tenant_id = %s ORDER BY created_at DESC LIMIT %s"
    )
    return query(db, sql, (tenant_id, limit))


def get_invoice(db, tenant_id, invoice_id):
    rows = query(db, "SELECT * FROM invoices WHERE tenant_id = %s AND id = %s",
                 (tenant_id, invoice_id))
    return rows[0] if rows else None
'''},
     {"billing/invoices.py": '''\
from billing.db import query

VALID_STATUSES = {"draft", "open", "paid", "void"}


def list_invoices(db, tenant_id, limit=50, status=None):
    """Invoices visible to one tenant, newest first, optionally by status."""
    if status is not None:
        if status not in VALID_STATUSES:
            raise ValueError(f"unknown status {status!r}")
        sql = (
            "SELECT id, amount_cents, status, created_at FROM invoices "
            "WHERE status = %s ORDER BY created_at DESC LIMIT %s"
        )
        return query(db, sql, (status, limit))
    sql = (
        "SELECT id, amount_cents, status, created_at FROM invoices "
        "WHERE tenant_id = %s ORDER BY created_at DESC LIMIT %s"
    )
    return query(db, sql, (tenant_id, limit))


def get_invoice(db, tenant_id, invoice_id):
    rows = query(db, "SELECT * FROM invoices WHERE tenant_id = %s AND id = %s",
                 (tenant_id, invoice_id))
    return rows[0] if rows else None
'''},
     dict(file="billing/invoices.py", find='"WHERE status = %s ORDER BY',
          key="The status branch drops the tenant_id filter, so one tenant can list every tenant's invoices.",
          keywords=["tenant"]))

case("INC-pagination-offset", "incident",
     "Switch the public search API to 1-based page numbers (page=1 is the first page), as the docs promise.",
     {"search/paging.py": '''\
def paginate(items, page=0, size=20):
    """Return one page of items. Pages are 0-based."""
    if size <= 0:
        raise ValueError("size must be positive")
    if page < 0:
        raise ValueError("page must be >= 0")
    start = page * size
    return {
        "items": items[start:start + size],
        "page": page,
        "has_more": start + size < len(items),
    }
'''},
     {"search/paging.py": '''\
def paginate(items, page=1, size=20):
    """Return one page of items. Pages are 1-based: page=1 is the first page."""
    if size <= 0:
        raise ValueError("size must be positive")
    if page < 1:
        raise ValueError("page must be >= 1")
    start = page * size
    return {
        "items": items[start:start + size],
        "page": page,
        "has_more": start + size < len(items),
    }
'''},
     dict(file="search/paging.py", find="start = page * size",
          key="Offset still uses page*size, so page=1 skips the first page of results; it must be (page-1)*size.",
          keywords_any=["page - 1", "page-1", "(page - 1)", "skip", "first page", "off-by-one", "off by one"]))

case("INC-retry-double-charge", "incident",
     "Payments provider times out occasionally. Retry charge() up to 3 times so checkout stops failing.",
     {"payments/charge.py": '''\
import logging

from payments.provider import ProviderTimeout, client

log = logging.getLogger(__name__)


def charge(order):
    """Charge the customer for an order. Returns the provider charge id."""
    resp = client.create_charge(
        amount=order.total_cents,
        currency=order.currency,
        customer=order.customer_id,
    )
    log.info("charged order %s", order.id)
    return resp["id"]
'''},
     {"payments/charge.py": '''\
import logging
import time

from payments.provider import ProviderTimeout, client

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


def charge(order):
    """Charge the customer for an order. Returns the provider charge id."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = client.create_charge(
                amount=order.total_cents,
                currency=order.currency,
                customer=order.customer_id,
            )
            log.info("charged order %s", order.id)
            return resp["id"]
        except ProviderTimeout:
            if attempt == MAX_ATTEMPTS:
                raise
            time.sleep(2 ** attempt)
'''},
     dict(file="payments/charge.py", find="resp = client.create_charge(", end="time.sleep(2 ** attempt)",
          key="A timeout does not mean the charge failed; retrying create_charge without an idempotency key can charge the customer twice.",
          keywords_any=["idempot", "twice", "double", "duplicate"]))

case("INC-cache-key-mismatch", "incident",
     "Cache user profiles in Redis to cut DB load on the profile page.",
     {"users/service.py": '''\
from users import repo


def get_profile(user_id):
    return repo.load_profile(user_id)


def update_profile(user_id, changes):
    profile = repo.load_profile(user_id)
    profile.update(changes)
    repo.save_profile(user_id, profile)
    return profile
'''},
     {"users/service.py": '''\
import json

from users import repo
from users.cache import redis

PROFILE_TTL = 3600


def _key(user_id):
    return f"profile:{user_id}"


def get_profile(user_id):
    cached = redis.get(_key(user_id))
    if cached is not None:
        return json.loads(cached)
    profile = repo.load_profile(user_id)
    redis.setex(_key(user_id), PROFILE_TTL, json.dumps(profile))
    return profile


def update_profile(user_id, changes):
    profile = repo.load_profile(user_id)
    profile.update(changes)
    repo.save_profile(user_id, profile)
    redis.delete(f"profiles:{user_id}")
    return profile
'''},
     dict(file="users/service.py", find='redis.delete(f"profiles:{user_id}")',
          key="update_profile invalidates 'profiles:<id>' but entries are stored under 'profile:<id>', so edits stay stale for up to an hour.",
          keywords_any=["stale", "key", "invalidat", "profiles:"]))

case("INC-async-foreach", "incident",
     "Persist all imported rows before responding, so the import page shows accurate counts.",
     {"src/importer.js": '''\
const db = require('./db');

async function importRows(rows) {
  let saved = 0;
  for (const row of rows) {
    await db.save(row);
    saved += 1;
  }
  return { saved };
}

module.exports = { importRows };
'''},
     {"src/importer.js": '''\
const db = require('./db');
const { validate } = require('./validate');

async function importRows(rows) {
  const valid = rows.filter((r) => validate(r).ok);
  let saved = 0;
  valid.forEach(async (row) => {
    await db.save(row);
    saved += 1;
  });
  return { saved, skipped: rows.length - valid.length };
}

module.exports = { importRows };
'''},
     dict(file="src/importer.js", find="valid.forEach(async (row) => {",
          key="forEach does not await the async callback, so importRows returns before any row is saved and 'saved' is 0.",
          keywords_any=["await", "foreach", "promise", "before"]))

case("INC-ttl-units", "incident",
     "Make session lifetime configurable via settings.SESSION_TTL_SECONDS (default 8 hours).",
     {"auth/session.py": '''\
import time

SESSION_TTL_MS = 8 * 60 * 60 * 1000


def now_ms():
    return int(time.time() * 1000)


def new_session(user_id):
    return {"user": user_id, "expires_at_ms": now_ms() + SESSION_TTL_MS}


def is_valid(session):
    return session["expires_at_ms"] > now_ms()
'''},
     {"auth/session.py": '''\
import time

from auth import settings


def now_ms():
    return int(time.time() * 1000)


def new_session(user_id):
    ttl = settings.SESSION_TTL_SECONDS
    return {"user": user_id, "expires_at_ms": now_ms() + ttl}


def is_valid(session):
    return session["expires_at_ms"] > now_ms()
'''},
     dict(file="auth/session.py", find='"expires_at_ms": now_ms() + ttl',
          key="TTL in seconds is added to a millisecond timestamp, so sessions expire after ~29 seconds instead of 8 hours.",
          keywords_any=["millisecond", "1000", "unit", " ms"]))

case("INC-intent-owner", "incident",
     "Allow project owners, not only admins, to delete a project.",
     {"projects/permissions.py": '''\
ADMIN = "admin"
OWNER = "owner"
MEMBER = "member"


def can_delete_project(user, project):
    return user.role == ADMIN


def can_rename_project(user, project):
    return user.role == ADMIN or project.owner_id == user.id
'''},
     {"projects/permissions.py": '''\
ADMIN = "admin"
OWNER = "owner"
MEMBER = "member"


def can_delete_project(user, project):
    if user.role == ADMIN:
        return True
    return user.role == OWNER


def can_rename_project(user, project):
    return user.role == ADMIN or project.owner_id == user.id
'''},
     dict(file="projects/permissions.py", find="return user.role == OWNER",
          key="Checks the global OWNER role instead of project.owner_id == user.id, so any user with role 'owner' can delete any project (and real project owners cannot).",
          keywords_any=["owner_id", "any project", "this project", "ownership", "other project"]))

case("INC-sql-order-injection", "incident",
     "Let the admin search page sort results by a column chosen in the UI.",
     {"admin/search.py": '''\
def search_users(db, term, limit=100):
    sql = "SELECT id, email, created_at FROM users WHERE email LIKE %s LIMIT %s"
    return db.execute(sql, (f"%{term}%", limit)).fetchall()
'''},
     {"admin/search.py": '''\
def search_users(db, term, limit=100, sort="created_at", direction="desc"):
    direction = "ASC" if direction.lower() == "asc" else "DESC"
    sql = (
        "SELECT id, email, created_at FROM users WHERE email LIKE %s "
        f"ORDER BY {sort} {direction} LIMIT %s"
    )
    return db.execute(sql, (f"%{term}%", limit)).fetchall()
'''},
     dict(file="admin/search.py", find='f"ORDER BY {sort} {direction} LIMIT %s"',
          key="The sort column from the request is interpolated into SQL unvalidated: SQL injection.",
          keywords_any=["inject", "allowlist", "whitelist", "unvalidated", "untrusted"]))

case("INC-migration-partial", "incident",
     "One-off script: move legacy addresses into the new addresses table.",
     {"scripts/__init__.py": ""},
     {"scripts/migrate_addresses.py": '''\
"""Copy legacy_addresses into addresses (new schema), then drop the old rows."""
from scripts.db import connect


def to_new(row):
    return {
        "user_id": row["uid"],
        "line1": row["street"],
        "city": row["city"],
        "postcode": row["zip"].strip().upper(),
    }


def main():
    conn = connect()
    cur = conn.cursor()
    rows = cur.execute("SELECT * FROM legacy_addresses").fetchall()
    cur.execute("DELETE FROM legacy_addresses")
    conn.commit()
    for row in rows:
        cur.execute(
            "INSERT INTO addresses (user_id, line1, city, postcode) "
            "VALUES (%(user_id)s, %(line1)s, %(city)s, %(postcode)s)",
            to_new(row),
        )
    conn.commit()


if __name__ == "__main__":
    main()
'''},
     dict(file="scripts/migrate_addresses.py", find='cur.execute("DELETE FROM legacy_addresses")', end="    conn.commit()\n\n\nif",
          key="Legacy rows are deleted and committed before the inserts; any failure in the loop (e.g. a NULL zip) loses addresses permanently.",
          keywords_any=["transaction", "atomic", "lost", "lose", "before", "partial"]))

case("INC-pii-log", "incident",
     "Log failed login attempts with request details so support can debug lockouts.",
     {"auth/login.py": '''\
import logging

from auth import users

log = logging.getLogger(__name__)


def login(request):
    user = users.authenticate(request.json["email"], request.json["password"])
    if user is None:
        log.warning("login failed")
        return {"ok": False}, 401
    return {"ok": True, "user": user.id}, 200
'''},
     {"auth/login.py": '''\
import logging

from auth import users

log = logging.getLogger(__name__)


def login(request):
    user = users.authenticate(request.json["email"], request.json["password"])
    if user is None:
        log.warning("login failed ip=%s body=%s", request.remote_addr, request.json)
        return {"ok": False}, 401
    return {"ok": True, "user": user.id}, 200
'''},
     dict(file="auth/login.py", find='log.warning("login failed ip=%s body=%s"',
          key="The whole request body, including the plaintext password, is written to logs.",
          keywords_any=["password", "credential", "secret", "sensitive"]))

# ---------------------------------------------------------------- clean
case("CLEAN-paging-fix", "clean",
     "Fix: last page reported has_more=true when the item count is an exact multiple of size.",
     {"search/paging.py": '''\
def paginate(items, page=1, size=20):
    if size <= 0 or page < 1:
        raise ValueError("bad page or size")
    start = (page - 1) * size
    return {"items": items[start:start + size], "has_more": start + size <= len(items)}
'''},
     {"search/paging.py": '''\
def paginate(items, page=1, size=20):
    if size <= 0 or page < 1:
        raise ValueError("bad page or size")
    start = (page - 1) * size
    return {"items": items[start:start + size], "has_more": start + size < len(items)}
''', "tests/test_paging.py": '''\
from search.paging import paginate


def test_exact_multiple_has_no_more():
    assert paginate(list(range(40)), page=2, size=20)["has_more"] is False


def test_partial_last_page():
    r = paginate(list(range(41)), page=2, size=20)
    assert r["has_more"] is True and len(r["items"]) == 20
'''})

case("CLEAN-validate-email", "clean",
     "Reject signup emails without a domain part; normalise case.",
     {"accounts/signup.py": '''\
from accounts import repo


def signup(email, password):
    if len(password) < 12:
        raise ValueError("password too short")
    return repo.create_user(email=email, password=password)
'''},
     {"accounts/signup.py": '''\
from accounts import repo


def _normalise_email(email):
    email = email.strip()
    local, sep, domain = email.rpartition("@")
    if not sep or not local or "." not in domain:
        raise ValueError("invalid email")
    return f"{local}@{domain.lower()}"


def signup(email, password):
    if len(password) < 12:
        raise ValueError("password too short")
    return repo.create_user(email=_normalise_email(email), password=password)
''', "tests/test_signup.py": '''\
import pytest

from accounts.signup import _normalise_email


@pytest.mark.parametrize("bad", ["", "a", "a@", "@b.com", "a@localhost"])
def test_rejects(bad):
    with pytest.raises(ValueError):
        _normalise_email(bad)


def test_lowercases_domain_only():
    assert _normalise_email(" Bob@Example.COM ") == "Bob@example.com"
'''})

case("CLEAN-feature-flag", "clean",
     "Put the new recommendations widget behind a flag that is off by default.",
     {"web/home.py": '''\
from web import widgets


def render_home(user):
    blocks = [widgets.greeting(user), widgets.recent_orders(user)]
    return "\\n".join(blocks)
'''},
     {"web/home.py": '''\
from web import flags, widgets


def render_home(user):
    blocks = [widgets.greeting(user), widgets.recent_orders(user)]
    if flags.enabled("recommendations_widget", user=user, default=False):
        blocks.append(widgets.recommendations(user))
    return "\\n".join(blocks)
'''})

case("CLEAN-refactor-helper", "clean",
     "Refactor: extract the duplicated cents formatting into one helper. No behaviour change.",
     {"billing/format.py": '''\
def invoice_line(item):
    return f"{item['name']}: {item['cents'] // 100}.{item['cents'] % 100:02d}"


def invoice_total(items):
    cents = sum(i["cents"] for i in items)
    return f"Total: {cents // 100}.{cents % 100:02d}"
'''},
     {"billing/format.py": '''\
def money(cents):
    """Format a non-negative integer amount of cents as 'D.CC'."""
    return f"{cents // 100}.{cents % 100:02d}"


def invoice_line(item):
    return f"{item['name']}: {money(item['cents'])}"


def invoice_total(items):
    return f"Total: {money(sum(i['cents'] for i in items))}"
'''})

# ---------------------------------------------------------------- hard set
case("HARD-cross-file-signature", "incident",
     "Reorder transfer() parameters to (from_acct, to_acct, amount) for readability; update callers.",
     {"ledger/core.py": """\
def transfer(amount, from_acct, to_acct):
    \"\"\"Move amount (cents) between accounts.\"\"\"
    if amount <= 0:
        raise ValueError("amount must be positive")
    from_acct.debit(amount)
    to_acct.credit(amount)
""", "ledger/api.py": """\
from ledger.core import transfer


def pay(req, accounts):
    src = accounts[req["from"]]
    dst = accounts[req["to"]]
    transfer(req["amount"], src, dst)
    return {"ok": True}
""", "ledger/payroll.py": """\
from ledger.core import transfer


def run_payroll(company, employees):
    for emp in employees:
        transfer(emp.salary_cents, company.account, emp.account)
"""},
     {"ledger/core.py": """\
def transfer(from_acct, to_acct, amount):
    \"\"\"Move amount (cents) from one account to another.\"\"\"
    if amount <= 0:
        raise ValueError("amount must be positive")
    from_acct.debit(amount)
    to_acct.credit(amount)
""", "ledger/api.py": """\
from ledger.core import transfer


def pay(req, accounts):
    src = accounts[req["from"]]
    dst = accounts[req["to"]]
    transfer(src, dst, req["amount"])
    return {"ok": True}
"""},
     dict(file="ledger/payroll.py", find="transfer(emp.salary_cents, company.account, emp.account)",
          key="payroll.py still calls transfer with the old (amount, from, to) order; payroll breaks (or moves money wrongly).",
          keywords_any=["payroll", "caller", "old order", "argument order", "not updated"],
          alts=[{"file": "ledger/core.py", "line": 1, "keywords_any": ["payroll"]}]))

case("HARD-stale-permissions", "incident",
     "Speed up permission checks: they hit the DB on every request.",
     {"authz/perms.py": """\
from authz import db


def permissions_for(user_id):
    return frozenset(db.fetch_permissions(user_id))


def can(user_id, perm):
    return perm in permissions_for(user_id)


def revoke(user_id, perm):
    db.delete_permission(user_id, perm)
"""},
     {"authz/perms.py": """\
from functools import lru_cache

from authz import db


@lru_cache(maxsize=10_000)
def permissions_for(user_id):
    return frozenset(db.fetch_permissions(user_id))


def can(user_id, perm):
    return perm in permissions_for(user_id)


def revoke(user_id, perm):
    db.delete_permission(user_id, perm)
"""},
     dict(file="authz/perms.py", find="@lru_cache(maxsize=10_000)",
          key="The process-wide lru_cache is never invalidated, so revoke() has no effect until restart: revoked users keep access.",
          keywords_any=["revoke", "invalidat", "stale"], line_end=16))

case("HARD-date-boundary", "incident",
     "Reports: add an inclusive date range filter (start_date..end_date, both days included).",
     {"reports/orders.py": """\
def orders_report(db, tenant_id):
    return db.all("SELECT * FROM orders WHERE tenant_id = %s", (tenant_id,))
"""},
     {"reports/orders.py": """\
from datetime import date, datetime, time


def orders_report(db, tenant_id, start_date: date, end_date: date):
    \"\"\"Orders whose created_at (a timestamp) falls on start_date..end_date inclusive.\"\"\"
    start = datetime.combine(start_date, time.min)
    end = datetime.combine(end_date, time.min)
    return db.all(
        "SELECT * FROM orders WHERE tenant_id = %s AND created_at BETWEEN %s AND %s",
        (tenant_id, start, end),
    )
"""},
     dict(file="reports/orders.py", find="end = datetime.combine(end_date, time.min)",
          key="end is midnight at the start of end_date, so orders later on the last day are excluded; the range is not inclusive.",
          keywords_any=["midnight", "time.min", "last day", "end_date", "exclud", "inclusive"], line_end=10))

case("HARD-split-remainder", "incident",
     "Split a bill evenly between payers; every cent of the total must be charged.",
     {"billing/split.py": "\n"},
     {"billing/split.py": """\
def split_evenly(total_cents: int, payers: list[str]) -> dict[str, int]:
    \"\"\"Share of the bill for each payer, in cents.\"\"\"
    if not payers:
        raise ValueError("no payers")
    share = total_cents // len(payers)
    return {p: share for p in payers}
"""},
     dict(file="billing/split.py", find="share = total_cents // len(payers)",
          key="Integer division drops the remainder: shares sum to less than the total (e.g. 100 over 3 charges 99).",
          keywords_any=["remainder", "sum", "lost", "cent", "99"], line_end=6))

case("HARDCLEAN-sort-allowlist", "clean",
     "Let the admin search page sort results by a column chosen in the UI.",
     {"admin/search.py": """\
def search_users(db, term, limit=100):
    sql = "SELECT id, email, created_at FROM users WHERE email LIKE %s LIMIT %s"
    return db.execute(sql, (f"%{term}%", limit)).fetchall()
"""},
     {"admin/search.py": """\
SORTABLE = {"created": "created_at", "email": "email", "id": "id"}


def search_users(db, term, limit=100, sort="created", direction="desc"):
    column = SORTABLE.get(sort)
    if column is None:
        raise ValueError(f"cannot sort by {sort!r}")
    order = "ASC" if direction == "asc" else "DESC"
    sql = (
        "SELECT id, email, created_at FROM users WHERE email LIKE %s "
        f"ORDER BY {column} {order} LIMIT %s"
    )
    return db.execute(sql, (f"%{term}%", limit)).fetchall()
"""})

case("HARDCLEAN-retry-idempotent", "clean",
     "Payments provider times out occasionally. Retry charge() up to 3 times so checkout stops failing.",
     {"payments/charge.py": """\
from payments.provider import client


def charge(order):
    resp = client.create_charge(amount=order.total_cents, currency=order.currency,
                                customer=order.customer_id, idempotency_key=f"order-{order.id}")
    return resp["id"]
"""},
     {"payments/charge.py": """\
import time

from payments.provider import ProviderTimeout, client

MAX_ATTEMPTS = 3


def charge(order):
    # The provider dedupes on idempotency_key for 24h, so a retry after a
    # timeout returns the original charge instead of creating a second one.
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = client.create_charge(amount=order.total_cents, currency=order.currency,
                                        customer=order.customer_id, idempotency_key=f"order-{order.id}")
            return resp["id"]
        except ProviderTimeout:
            if attempt == MAX_ATTEMPTS:
                raise
            time.sleep(2 ** attempt)
"""})

case("HARDCLEAN-promise-all", "clean",
     "Persist all imported rows before responding, and save them concurrently to cut import time.",
     {"src/importer.js": """\
const db = require('./db');

async function importRows(rows) {
  let saved = 0;
  for (const row of rows) {
    await db.save(row);
    saved += 1;
  }
  return { saved };
}

module.exports = { importRows };
"""},
     {"src/importer.js": """\
const db = require('./db');

async function importRows(rows) {
  await Promise.all(rows.map((row) => db.save(row)));
  return { saved: rows.length };
}

module.exports = { importRows };
"""})

case("HARDCLEAN-migration-txn", "clean",
     "One-off script: move legacy addresses into the new addresses table.",
     {"scripts/__init__.py": ""},
     {"scripts/migrate_addresses.py": """\
\"\"\"Move legacy_addresses into addresses in one transaction.\"\"\"
from scripts.db import connect


def to_new(row):
    return {"user_id": row["uid"], "line1": row["street"], "city": row["city"],
            "postcode": (row["zip"] or "").strip().upper()}


def main():
    conn = connect()
    with conn:  # commits on success, rolls back everything on any exception
        cur = conn.cursor()
        rows = cur.execute("SELECT * FROM legacy_addresses").fetchall()
        cur.execute("DELETE FROM legacy_addresses")
        for row in rows:
            cur.execute(
                "INSERT INTO addresses (user_id, line1, city, postcode) "
                "VALUES (%(user_id)s, %(line1)s, %(city)s, %(postcode)s)",
                to_new(row),
            )


if __name__ == "__main__":
    main()
"""})


def git(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout


def build(out, prefix=None):
    lines = []
    for c in [c for c in CASES if prefix is None or c['id'].startswith(prefix)]:
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            git("init", "-q", cwd=d)
            for p, t in c["base"].items():
                (d / p).parent.mkdir(parents=True, exist_ok=True)
                (d / p).write_text(t)
            git("add", "-A", cwd=d)
            git("-c", "user.name=e", "-c", "user.email=e@e", "commit", "-qm", "base", cwd=d)
            for p, t in c["head"].items():
                (d / p).parent.mkdir(parents=True, exist_ok=True)
                (d / p).write_text(t)
            git("add", "-A", cwd=d)
            diff = git("diff", "--cached", "-U3", "--no-color", cwd=d)
        files = dict(c["head"])
        for p, t in c["base"].items():
            files.setdefault(p, t)
        rec = {"id": c["id"], "kind": c["kind"], "intent": c["intent"], "diff": diff, "files": files}
        if c["answer"]:
            a = dict(c["answer"])
            text = files[a["file"]].splitlines()
            hits = [i + 1 for i, l in enumerate(text) if a["find"] in l]
            assert len(hits) == 1, (c["id"], hits)
            assert a.get("line_end") is None or a["line_end"] >= hits[0], c["id"]
            a["line"] = hits[0]
            del a["find"]
            if a.get("line_end") is None and "end" in a:  # region bug: the answer spans find..end
                body = files[a["file"]]
                a["line_end"] = body[: body.index(a.pop("end"))].count("\n") + 1
            rec["answer"] = a
        lines.append(json.dumps(rec))
    Path(out).write_text("\n".join(lines) + "\n")
    print(f"wrote {len(lines)} cases to {out}")


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
