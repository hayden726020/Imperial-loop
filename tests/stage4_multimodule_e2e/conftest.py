import subprocess
import tempfile
from pathlib import Path

import pytest

from control_plane.api import create_app
from tests.stage1.asgi_client import SyncASGIClient


def _git(cwd, *args):
    completed = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert completed.returncode == 0, (args, completed.stdout, completed.stderr)
    return completed.stdout.strip()


@pytest.fixture
def db_url():
    with tempfile.TemporaryDirectory(
        prefix="imperial-stage4-e2e-", ignore_cleanup_errors=True
    ) as directory:
        yield f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"


@pytest.fixture
def client(db_url, monkeypatch):
    monkeypatch.delenv("IMPERIAL_BOOTSTRAP_TOKEN", raising=False)
    app = create_app(db_url)
    try:
        yield SyncASGIClient(app)
    finally:
        app.state.database.dispose()


@pytest.fixture
def git_repo():
    with tempfile.TemporaryDirectory(
        prefix="imperial-stage4-git-", ignore_cleanup_errors=True
    ) as directory:
        root = Path(directory)
        repo = root / "repo"
        worktree = root / "worktree"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _git(repo, "config", "--local", "user.name", "Stage4 E2E")
        _git(repo, "config", "--local", "user.email", "stage4-e2e@example.invalid")
        _git(repo, "config", "--local", "commit.gpgsign", "false")
        for relative, content in (
            ("docs/guide.md", "base docs\n"),
            ("services/api/app.py", "VALUE = 1\n"),
            ("migrations/001_init.sql", "CREATE TABLE t (id INTEGER);\n"),
        ):
            path = repo / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        _git(repo, "add", "--", ".")
        _git(repo, "commit", "-q", "-m", "base")
        base_sha = _git(repo, "rev-parse", "HEAD")
        _git(repo, "worktree", "add", "-q", "-b", "feat/e2e-regression", str(worktree))
        yield {
            "root": root,
            "repo": repo,
            "worktree": worktree,
            "branch": "feat/e2e-regression",
            "base_sha": base_sha,
        }