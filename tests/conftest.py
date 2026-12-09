import os
import subprocess
from pathlib import Path

import pytest


def sh(cmd: str, cwd: Path, env: dict | None = None, check: bool = True) -> subprocess.CompletedProcess:
    e = dict(os.environ, **(env or {}))
    return subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, env=e, check=check)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    sh("git init -q -b main && git config user.email t@example.com && git config user.name T", r)
    return r


def commit_all(repo: Path, msg: str = "c") -> str:
    sh("git add -A", repo)
    sh(f"git -c core.hooksPath=/dev/null commit -q -m '{msg}'", repo)
    return sh("git rev-parse HEAD", repo).stdout.strip()
