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


def _relay_review(main, argv, relay):
    import json
    for _ in range(6):
        code = main(argv)
        if code != 4:
            return code
        for req in (relay / "requests").glob("*.json"):
            r = json.loads(req.read_text())
            ans = relay / "answers" / req.name
            if not ans.exists():
                ans.parent.mkdir(exist_ok=True)
                ans.write_text(json.dumps({"findings": []} if r["role"].startswith("finder")
                                          else {"valid": False, "reason": "-", "citations": []}))
    return code


def test_rerunning_review_on_the_same_tree_does_not_spend_a_cycle(tmp_path, monkeypatch, capsys):
    """Session-board dogfood: re-running `review` on an unchanged tree counted a
    new cycle each time, so four commits hit the 3-cycle cap (exit 3)
    with nothing reviewed."""
    import json

    from addyflow.cli import main
    root, _ = make_repo(tmp_path, {"ledger/core.py": CORE_OLD}, {"ledger/core.py": CORE_NEW})
    monkeypatch.chdir(root)
    relay = root / "relay"
    argv = ["review", "--base", "HEAD~1", "--level", "quick", "--backend", "relay", "--relay-dir", str(relay)]
    assert _relay_review(main, argv, relay) == 0
    for _ in range(4):
        assert main(argv) == 0
    ledgers = list((root / ".addyflow" / "reviews").glob("*.json"))
    assert len(ledgers) == 1 and json.loads(ledgers[0].read_text())["cycles"] == 1
    assert "already reviewed in cycle 1" in capsys.readouterr().err


def test_detached_commits_get_separate_ledgers_and_never_diff_against_each_other(tmp_path, monkeypatch, capsys):
    """Session-board dogfood: reviewing several commits from one clone shared
    one ledger, and from cycle 2 the model was shown the diff between two
    unrelated commits as if this change had reverted upstream work."""
    import json

    from addyflow.cli import main
    root, _ = make_repo(tmp_path, {"ledger/core.py": CORE_OLD, "other.py": "x = 1\n"},
                        {"ledger/core.py": CORE_NEW})
    (root / "other.py").write_text("x = 2\n")
    git(root, "commit", "-qam", "second")
    relay = root / "relay"
    monkeypatch.chdir(root)
    revs = [git(root, "rev-parse", r).strip() for r in ("HEAD~1", "HEAD")]
    for rev in revs:
        git(root, "checkout", "-q", "--detach", rev)
        argv = ["review", "--base", "HEAD~1", "--level", "quick", "--backend", "relay", "--relay-dir", str(relay)]
        assert _relay_review(main, argv, relay) == 0
    ledgers = sorted((root / ".addyflow" / "reviews").glob("*.json"))
    assert len(ledgers) == 2 and all(p.name.startswith("detached-") for p in ledgers)
    assert all(json.loads(p.read_text())["cycles"] == 1 for p in ledgers)


def test_a_ledger_from_an_unrelated_change_is_not_used_for_an_incremental_diff(tmp_path, monkeypatch, capsys):
    from addyflow.cli import main
    root, _ = make_repo(tmp_path, {"ledger/core.py": CORE_OLD, "other.py": "x = 1\n"},
                        {"ledger/core.py": CORE_NEW})
    relay = root / "relay"
    monkeypatch.chdir(root)
    argv = ["review", "--base", "HEAD~1", "--level", "quick", "--backend", "relay", "--relay-dir", str(relay),
            "--pr", "7"]
    assert _relay_review(main, argv, relay) == 0
    # Same PR key, but the next state changes a file outside this change.
    git(root, "checkout", "-q", "-b", "elsewhere", "HEAD~1")
    (root / "other.py").write_text("x = 2\n")
    git(root, "commit", "-qam", "unrelated")
    assert _relay_review(main, argv, relay) == 0
    assert "from a different change" in capsys.readouterr().err


def test_line_numbers_follow_git_not_splitlines():
    """A form feed is one line to str.splitlines() but not to git."""
    from addyflow.diff import split_lines
    raw = ("diff --git a/f.py b/f.py\n--- a/f.py\n+++ b/f.py\n@@ -1,3 +1,3 @@\n"
           " a = 1\x0c\n-b = 2\n+b = 3\n c = 4\n")
    assert parse(raw).files[0].added == {2: "b = 3"}
    assert split_lines("a\x0cb\nc\n") == ["a\x0cb", "c"]


def test_deletion_window_is_placed_on_the_new_side(tmp_path):
    """Audit repro: 150 lines inserted at the top and old line 300 deleted.
    The window must cover the deletion site (new 450), not old line 300."""
    from addyflow.context import files_context
    old = "".join(f"line{i} = {i}\n" for i in range(1, 501))
    new_lines = [f"new{i} = {i}\n" for i in range(150)] + [
        l for i, l in enumerate(old.splitlines(keepends=True), 1) if i != 300]
    filler = {f"pad{i}.py": "z = 0\n" * 4000 for i in range(3)}
    root, raw = make_repo(tmp_path, {"a.py": old, **filler}, {"a.py": "".join(new_lines),
                          **{k: v + "y = 1\n" for k, v in filler.items()}})
    ctx = files_context("HEAD", parse(raw), root, budget=12_000)
    a = ctx.split("=== a.py ===")[1].split("\n=== ")[0]
    assert "excerpt" in a and "450: line301 = 301" in a


def test_context_budget_is_a_cap(tmp_path):
    from addyflow.context import files_context
    big = {f"src/m{i}.py": "".join(f"v{j} = {j}\n" for j in range(3000)) for i in range(6)}
    head = {p: t.replace("v10 = 10\n", "v10 = 11\n").replace("v2900 = 2900\n", "v2900 = 1\n")
            for p, t in big.items()}
    big["docs/x.md"] = "doc\n" * 3000
    head["docs/x.md"] = "doc\n" * 2999 + "changed\n"
    root, raw = make_repo(tmp_path, big, head)
    for budget in (3_000, 10_000, 30_000, 100_000):
        out = files_context("HEAD", parse(raw), root, budget=budget)
        assert len(out) <= budget, (budget, len(out))
    out = files_context("HEAD", parse(raw), root, budget=3_000)
    assert "=== docs/x.md === (omitted" in out  # docs give way before source
    assert out.count("11: v10 = 11") == 6 and out.count("2901: v2900 = 1") == 6  # every change still visible


def test_binary_rename_does_not_crash_context(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "t@t")
    git(root, "config", "user.name", "t")
    (root / "logo.png").write_bytes(bytes(range(256)) * 4)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    git(root, "mv", "logo.png", "logo2.png")
    git(root, "commit", "-qm", "rename")
    raw = git(root, "diff", "-U3", "--no-color", "-M", "HEAD~1", "HEAD")
    build_context("HEAD", parse(raw), root)  # must not raise UnicodeDecodeError
