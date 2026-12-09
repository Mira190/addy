"""Diff parsing and glob matching - property tests (invariants) plus examples."""
import difflib

from hypothesis import given, settings
from hypothesis import strategies as st

from addyflow.config import glob_match
from addyflow.diff import parse

lines = st.lists(st.sampled_from(["a", "b", "c", "x = 1", "return y", ""]), max_size=25)


def make_diff(old: list[str], new: list[str], path: str = "src/f.py") -> str:
    body = "".join(
        l if l.endswith("\n") else l + "\n"
        for l in difflib.unified_diff(old, new, f"a/{path}", f"b/{path}", lineterm="", n=2)
    )
    return f"diff --git a/{path} b/{path}\n" + body


@settings(max_examples=300)
@given(lines, lines)
def test_added_and_removed_line_numbers_point_at_the_right_text(old, new):
    d = parse(make_diff(old, new))
    if old == new:
        assert d.files == [] or d.files[0].changed_line_count == 0
        return
    f = d.files[0]
    # invariant: every parsed added line is the text at that line of the new file
    for n, text in f.added.items():
        assert new[n - 1] == text
    for n, text in f.removed.items():
        assert old[n - 1] == text
    # invariant: counts match difflib's own opcodes
    sm = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    ins = sum(j2 - j1 for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag in ("insert", "replace"))
    assert len(f.added) == ins


def test_git_headers_new_deleted_renamed():
    raw = (
        "diff --git a/new.py b/new.py\nnew file mode 100644\n--- /dev/null\n+++ b/new.py\n@@ -0,0 +1,2 @@\n+x\n+y\n"
        "diff --git a/gone.py b/gone.py\ndeleted file mode 100644\n--- a/gone.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-z\n"
        "diff --git a/old.py b/moved.py\nsimilarity index 100%\nrename from old.py\nrename to moved.py\n"
    )
    d = parse(raw)
    assert [(f.path, f.status) for f in d.files] == [("new.py", "added"), ("gone.py", "deleted"), ("moved.py", "renamed")]
    assert d.files[0].added == {1: "x", 2: "y"}
    assert "old.py" in d.paths  # rename keeps the old path visible to path rules


@given(st.from_regex(r"[a-z]{1,5}(/[a-z]{1,5}){0,3}\.py", fullmatch=True))
def test_literal_pattern_matches_itself(path):
    assert glob_match(path, path)
    assert glob_match(path, "**/*.py")
    assert glob_match(path, "**")


def test_glob_semantics():
    assert glob_match(".github/workflows/ci.yml", ".github/workflows/**")
    assert glob_match("a/b/auth/x.py", "**/auth/**")
    assert glob_match("auth/x.py", "**/auth/**")
    assert not glob_match("src/author.py", "**/auth/**")
    assert glob_match("src/a.py", "src/*.py")
    assert not glob_match("src/deep/a.py", "src/*.py")
    assert glob_match("CLAUDE.md", "**/CLAUDE.md")
