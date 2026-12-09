"""Review context: changed files plus unchanged call sites of changed symbols."""
import subprocess
from pathlib import Path

from addyflow.config import Config
from addyflow.context import build_context, changed_symbols, review_input_for
from addyflow.diff import parse


def git(root, *a):
    return subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, text=True).stdout


def make_repo(tmp_path: Path, base: dict, head: dict) -> tuple[Path, str]:
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "t@t")
    git(root, "config", "user.name", "t")
    for p, t in base.items():
        (root / p).parent.mkdir(parents=True, exist_ok=True)
        (root / p).write_text(t)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    for p, t in head.items():
        (root / p).parent.mkdir(parents=True, exist_ok=True)
        (root / p).write_text(t)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "head")
    return root, git(root, "diff", "-U3", "--no-color", "HEAD~1", "HEAD")


CORE_OLD = "def transfer(amount, from_acct, to_acct):\n    from_acct.debit(amount)\n    to_acct.credit(amount)\n"
CORE_NEW = "def transfer(from_acct, to_acct, amount):\n    from_acct.debit(amount)\n    to_acct.credit(amount)\n"
PAYROLL = ("from ledger.core import transfer\n\n\n" + "\n" * 30 +
           "def run_payroll(company, employees):\n    for emp in employees:\n"
           "        transfer(emp.salary_cents, company.account, emp.account)\n")
UNRELATED = "def transfer_ownership(x):\n    return x\n"


def test_unchanged_caller_of_a_changed_signature_is_in_the_context(tmp_path):
    root, raw = make_repo(tmp_path, {"ledger/core.py": CORE_OLD, "ledger/payroll.py": PAYROLL,
                                     "ledger/other.py": UNRELATED},
                          {"ledger/core.py": CORE_NEW})
    diff = parse(raw)
    syms = changed_symbols(diff)
    assert [s.name for s in syms] == ["transfer"] and syms[0].signature
    ctx = build_context("HEAD", diff, root)
    assert "=== ledger/core.py ===" in ctx                                  # changed file, in full
    assert "ledger/payroll.py (unchanged; refers to: transfer)" in ctx       # its caller
    assert "36:         transfer(emp.salary_cents, company.account, emp.account)" in ctx  # real line number
    assert "...\n" in ctx and "\n20: \n" not in ctx                          # only lines around each use
    assert "other.py" not in ctx                                             # -w: transfer_ownership is not a use
    assert "ledger/payroll.py" not in build_context("HEAD", diff, root, references=False)


def test_body_change_uses_the_hunk_header_and_ignored_paths_are_skipped(tmp_path):
    big = "def price(x):\n" + "".join(f"    a{i} = {i}\n" for i in range(20)) + "    return x * 2\n"
    root, raw = make_repo(tmp_path, {"shop/p.py": big, "shop/use.py": "from shop.p import price\nprice(3)\n",
                                     "vendor/use.py": "price(4)\n"},
                          {"shop/p.py": big.replace("return x * 2", "return x * 3")})
    diff = parse(raw)
    syms = changed_symbols(diff)
    assert [(s.name, s.signature) for s in syms] == [("price", False)]
    ctx = build_context("HEAD", diff, root, Config(ignore_paths=["vendor/**"]))
    assert "shop/use.py (unchanged; refers to: price)" in ctx and "vendor/use.py" not in ctx


def test_symbol_extraction_across_languages():
    raw = """diff --git a/a.js b/a.js
--- a/a.js
+++ b/a.js
@@ -1,3 +1,3 @@
-export async function loadUser(id) {
+export async function loadUser(id, opts) {
-const MAX_RETRIES = 3;
+const MAX_RETRIES = 5;
-const fetchAll = async (ids) => ids;
+const fetchAll = async (ids, n) => ids;
diff --git a/b.go b/b.go
--- a/b.go
+++ b/b.go
@@ -1 +1 @@
-func (s *Server) Handle(w http.ResponseWriter) {
+func (s *Server) Handle(w http.ResponseWriter, r *http.Request) {
"""
    assert {s.name for s in changed_symbols(parse(raw))} == {"loadUser", "MAX_RETRIES", "fetchAll", "Handle"}


def test_cli_and_eval_share_one_assembly(tmp_path):
    root, raw = make_repo(tmp_path, {"ledger/core.py": CORE_OLD, "ledger/payroll.py": PAYROLL},
                          {"ledger/core.py": CORE_NEW})
    inp = review_input_for(root, "HEAD~1", "HEAD", parse(raw), "reorder params", Config())
    assert "ledger/payroll.py (unchanged" in inp.files_context
    assert inp.head_line_count("ledger/payroll.py") == PAYROLL.count("\n")    # cited caller lines pass the filter


def test_body_change_below_a_context_def_line_is_attributed_to_that_function(tmp_path):
    store_old = ("class NotFound(Exception):\n    pass\n\n\n_U = {}\n\n\ndef find_user(uid):\n"
                 "    \"\"\"The user.\"\"\"\n    try:\n        return _U[uid]\n    except KeyError:\n"
                 "        raise NotFound(uid) from None\n")
    store_new = ("class NotFound(Exception):\n    pass\n\n\n_U = {}\n\n\ndef find_user(uid):\n"
                 "    \"\"\"The user, or None.\"\"\"\n    return _U.get(uid)\n")
    root, raw = make_repo(tmp_path, {"u/store.py": store_old,
                                     "u/notify.py": "from u.store import find_user\n\n\ndef email(uid):\n"
                                                    "    return find_user(uid)['email']\n"},
                          {"u/store.py": store_new})
    diff = parse(raw)
    assert [(s.name, s.signature) for s in changed_symbols(diff)] == [("find_user", False)]
    assert "u/notify.py (unchanged; refers to: find_user)" in build_context("HEAD", diff, root)


def test_budget_never_hides_a_changed_region_and_prefers_the_heavily_changed_source(tmp_path):
    """From the click eval: a huge file with a tiny change came first in the
    diff and used the whole budget, so the file holding the bug was omitted."""
    big_old = "".join(f"def f{i}():\n    return {i}\n\n" for i in range(3000))
    big_new = big_old.replace("    return 5\n", "    return 6\n")
    small_old = "".join(f"x{i} = {i}\n" for i in range(200))
    small_new = small_old.replace("x100 = 100\n", "x100 = 101\nx100b = 1\n").replace("x150 = 150\n", "x150 = 0\n")
    root, raw = make_repo(tmp_path, {"a_big.py": big_old, "z_small.py": small_old},
                          {"a_big.py": big_new, "z_small.py": small_new})
    diff = parse(raw)
    from addyflow.context import files_context
    ctx = files_context("HEAD", diff, root, budget=20_000)
    assert "=== z_small.py ===\n" in ctx                      # heavily changed file in full
    assert "=== a_big.py === (excerpt" in ctx                  # huge file: its changed region only
    assert "17:     return 6" in ctx                           # ...which includes the change
    assert "omitted" not in ctx
    assert len(ctx) <= 20_000 + 200
    # everything fits: unchanged behaviour, full files in diff order
    assert files_context("HEAD", diff, root, budget=10**7).startswith("=== a_big.py ===\n1: def f0():")


def test_cli_relay_backend_writes_requests_then_completes_from_answers(tmp_path, monkeypatch, capsys):
    """`addyflow review --backend relay` runs the real pipeline with an outside
    answerer: exit 4 while requests are open, a normal result once answered."""
    import json

    from addyflow.cli import main
    root, _ = make_repo(tmp_path, {"ledger/core.py": CORE_OLD}, {"ledger/core.py": CORE_NEW})
    monkeypatch.chdir(root)
    relay = root / "relay"
    argv = ["review", "--base", "HEAD~1", "--level", "quick", "--backend", "relay", "--relay-dir", str(relay)]
    for _ in range(5):
        code = main(argv)
        if code != 4:
            break
        for req in (relay / "requests").glob("*.json"):
            r = json.loads(req.read_text())
            ans = relay / "answers" / req.name
            if not ans.exists():
                ans.parent.mkdir(exist_ok=True)
                ans.write_text(json.dumps({"findings": []} if r["role"].startswith("finder")
                                          else {"valid": False, "reason": "-", "citations": []}))
    assert code == 0
    assert "waiting on model answers" in capsys.readouterr().err
