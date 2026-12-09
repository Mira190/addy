"""Thin, explicit wrappers around git. Every call names the ref it reads."""
from __future__ import annotations

import subprocess
from pathlib import Path


class GitError(RuntimeError):
    pass


def git(*args: str, cwd: str | Path = ".", check: bool = True, input: str | None = None) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace", input=input
    )
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def rev_parse(ref: str, cwd: str | Path = ".") -> str:
    return git("rev-parse", ref, cwd=cwd).strip()


def show_file(ref: str, path: str, cwd: str | Path = ".") -> str | None:
    """Read a file at a ref, or None if it does not exist there.

    Used to read rule files (REVIEW.md, CLAUDE.md, approvals policy,
    classifiers) from the *base* ref, never from the change under review:
    "If a change can modify the check that judges it, the check is broken."
    """
    proc = subprocess.run(
        ["git", "show", f"{ref}:{path}"], cwd=cwd, capture_output=True, text=True, errors="replace"
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def diff(base: str, head: str, cwd: str | Path = ".", context: int = 3) -> str:
    """Three-dot diff: what head adds relative to the merge base with base."""
    return git("diff", f"-U{context}", "--no-color", "--no-ext-diff", f"{base}...{head}", cwd=cwd)


def two_dot_diff(old: str, new: str, cwd: str | Path = ".", context: int = 3) -> str:
    return git("diff", f"-U{context}", "--no-color", "--no-ext-diff", f"{old}..{new}", cwd=cwd)


def staged_tree(cwd: str | Path = ".") -> str:
    """Hash of the index. Evidence is bound to exact content, not to a branch name."""
    return git("write-tree", cwd=cwd).strip()


def head_tree(cwd: str | Path = ".") -> str:
    return git("rev-parse", "HEAD^{tree}", cwd=cwd).strip()


def is_clean(cwd: str | Path = ".") -> bool:
    return git("status", "--porcelain", cwd=cwd).strip() == ""


def staged_paths(cwd: str | Path = ".") -> list[str]:
    out = git("diff", "--cached", "--name-only", cwd=cwd)
    return [p for p in out.splitlines() if p]


def file_line_count(ref: str, path: str, cwd: str | Path = ".") -> int | None:
    content = show_file(ref, path, cwd)
    if content is None:
        return None
    return content.count("\n") + (0 if content.endswith("\n") or not content else 1)


def worktree_tree(cwd: str | Path = ".", exclude: tuple[str, ...] = (".addyflow",)) -> str:
    """Tree hash of the working directory as it is now (tracked + untracked,
    respecting .gitignore), computed with a throwaway index so the user's real
    index is untouched. Verification evidence is keyed by this hash; at commit
    time the staged tree must equal it for the evidence to count."""
    import os
    import tempfile

    root = git("rev-parse", "--show-toplevel", cwd=cwd).strip()
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, "index"))
        add = ["add", "-A", "--", ".", *[f":(exclude){e}" for e in exclude]]
        for args in (["read-tree", "HEAD"], add, ["write-tree"]):
            proc = subprocess.run(["git", *args], cwd=root, env=env, capture_output=True, text=True)
            if proc.returncode != 0 and args[0] != "read-tree":  # no HEAD yet is fine
                raise GitError(proc.stderr.strip())
        return proc.stdout.strip()
