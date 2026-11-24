import subprocess
import sys
from pathlib import Path

import pytest

from control_plane import git_adapter as adapter
from tests.stage4_multimodule_e2e import helpers as e2e


def _git_common_dir(worktree):
    """Resolve the shared common ``.git`` directory of ``worktree``."""

    completed = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=str(worktree),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if completed.returncode == 0 and completed.stdout.strip():
        return Path(completed.stdout.strip()).resolve()
    completed = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"],
        cwd=str(worktree),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    candidate = Path(completed.stdout.strip())
    if not candidate.is_absolute():
        candidate = Path(worktree) / candidate
    return candidate.resolve()


def _host_main_worktree(worktree):
    """Return the host main worktree that owns the shared common dir."""

    return _git_common_dir(worktree).parent


def test_adapt_01_inspect_delivery_diff(git_repo):
    repo = git_repo["repo"]
    head = e2e.commit(git_repo["worktree"], "docs/guide.md", "v2 docs\n", "docs v2")
    diff = adapter.inspect_delivery_diff(repo, git_repo["base_sha"], head)
    assert diff["base_sha"] == git_repo["base_sha"]
    assert diff["head_sha"] == head
    assert diff["changed_files"] == ["docs/guide.md"]
    assert len(diff["diff_sha256"]) == 64
    assert diff["diff_summary"]
    assert adapter.inspect_delivery_diff(repo, git_repo["base_sha"], head) == diff


def test_adapt_02_reject_unsafe_inputs(git_repo):
    repo = git_repo["repo"]
    head = e2e.commit(git_repo["worktree"], "docs/guide.md", "v2 docs\n", "docs v2")
    for bad in ("-x", "..", "a..b", "/absolute", "bad ref"):
        with pytest.raises(adapter.GitAdapterError) as exc:
            adapter.inspect_delivery_diff(repo, bad, head)
        assert exc.value.code == "invalid_ref"
    with pytest.raises(adapter.GitAdapterError) as exc:
        adapter.inspect_delivery_diff("relative/repo", "HEAD", head)
    assert exc.value.code == "invalid_repo_path"
    host = Path(adapter.__file__).resolve().parents[1]
    with pytest.raises(adapter.GitAdapterError) as exc:
        adapter.inspect_delivery_diff(host, "HEAD", "HEAD")
    assert exc.value.code == "forbidden_repo"
    with pytest.raises(adapter.GitAdapterError) as exc:
        adapter.run_local_module_check(repo, [], timeout_seconds=30)
    assert exc.value.code == "invalid_argv"
    with pytest.raises(adapter.GitAdapterError) as exc:
        adapter.run_local_module_check(repo, ["python", "a\0b"], timeout_seconds=30)
    assert exc.value.code == "invalid_argv"
    with pytest.raises(adapter.GitAdapterError) as exc:
        adapter.run_local_module_check(repo, ["python"], timeout_seconds=0)
    assert exc.value.code == "invalid_timeout"


def test_adapt_03_check_merge_clean_read_only(git_repo):
    repo = git_repo["repo"]
    head = e2e.commit(git_repo["worktree"], "docs/added.md", "added\n", "add docs")
    before = e2e.git(repo, "status", "--porcelain")
    result = adapter.check_merge_clean(repo, "main", head)
    assert result["clean"] is True
    assert result["conflict_files"] == []
    assert result["method"] == "merge-tree-write-tree"
    assert e2e.git(repo, "status", "--porcelain") == before
    assert e2e.git(repo, "rev-parse", "HEAD") == git_repo["base_sha"]


def test_adapt_04_conflict_detection(git_repo):
    repo = git_repo["repo"]
    e2e.commit(repo, "migrations/001_init.sql", "main change\n", "main change")
    head = e2e.commit(
        git_repo["worktree"],
        "migrations/001_init.sql",
        "feature change\n",
        "feature change",
    )
    result = adapter.check_merge_clean(repo, "main", head)
    assert result["clean"] is False
    assert "migrations/001_init.sql" in result["conflict_files"]
    assert all(not adapter.SHA40_RE.fullmatch(item) for item in result["conflict_files"])


def test_adapt_05_controlled_merge(git_repo):
    repo = git_repo["repo"]
    head = e2e.commit(git_repo["worktree"], "docs/added.md", "added\n", "add docs")
    result = adapter.execute_controlled_merge(
        repo,
        "main",
        head,
        expected_base_sha=git_repo["base_sha"],
        message="Merge docs fast path",
    )
    assert adapter.SHA40_RE.fullmatch(result["merge_sha"])
    assert result["merge_sha"] not in {git_repo["base_sha"], head}
    assert e2e.git(repo, "rev-parse", "HEAD") == result["merge_sha"]
    parents = e2e.git(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()
    assert len(parents) == 3
    assert (repo / "docs/added.md").read_text(encoding="utf-8") == "added\n"


def test_adapt_06_merge_preconditions(git_repo):
    repo = git_repo["repo"]
    dirty = repo / "dirty.txt"
    dirty.write_text("x", encoding="utf-8")
    with pytest.raises(adapter.GitAdapterError) as exc:
        adapter.execute_controlled_merge(
            repo,
            "main",
            "HEAD",
            expected_base_sha=git_repo["base_sha"],
            message="dirty merge",
        )
    assert exc.value.code == "dirty_worktree"
    dirty.unlink()
    with pytest.raises(adapter.GitAdapterError) as exc:
        adapter.execute_controlled_merge(
            repo,
            "main",
            "HEAD",
            expected_base_sha="0" * 40,
            message="drifted merge",
        )
    assert exc.value.code == "base_sha_drift"
    main_sha = e2e.commit(
        repo, "migrations/001_init.sql", "main change\n", "main change"
    )
    head = e2e.commit(
        git_repo["worktree"],
        "migrations/001_init.sql",
        "feature change\n",
        "feature change",
    )
    with pytest.raises(adapter.GitAdapterError) as exc:
        adapter.execute_controlled_merge(
            repo,
            "main",
            head,
            expected_base_sha=main_sha,
            message="conflicting merge",
        )
    assert exc.value.code == "merge_conflict"
    assert e2e.git(repo, "status", "--porcelain") == ""
    assert e2e.git(repo, "rev-parse", "HEAD") == main_sha
    merge_head = subprocess.run(
        ["git", "rev-parse", "--verify", "MERGE_HEAD"],
        cwd=str(repo),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert merge_head.returncode != 0
    e2e.git(repo, "checkout", "-q", "-b", "side-branch")
    with pytest.raises(adapter.GitAdapterError) as exc:
        adapter.execute_controlled_merge(
            repo,
            "main",
            "HEAD",
            expected_base_sha=main_sha,
            message="wrong branch merge",
        )
    assert exc.value.code == "not_on_target_branch"
    assert e2e.git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "side-branch"
    assert e2e.git(repo, "rev-parse", "HEAD") == main_sha
    assert e2e.git(repo, "status", "--porcelain") == ""


def test_adapt_07_local_check_and_ci_mapping(git_repo):
    worktree = git_repo["worktree"]
    head = git_repo["base_sha"]
    ok = adapter.run_local_module_check(
        worktree, [sys.executable, "-c", "print('unit ok')"], timeout_seconds=30
    )
    assert ok["exit_code"] == 0
    assert ok["timed_out"] is False
    assert len(ok["evidence_sha256"]) == 64
    payload = adapter.ci_check_payload(
        ok, check_name="unit", head_sha=head, run_ref="local/base/unit"
    )
    assert payload["status"] == "passed" and payload["exit_code"] == 0
    assert adapter.run_local_module_check(
        worktree, [sys.executable, "-c", "print('unit ok')"], timeout_seconds=30
    )["evidence_sha256"] == ok["evidence_sha256"]
    failed = adapter.run_local_module_check(
        worktree,
        [sys.executable, "-c", "import sys; print('boom'); sys.exit(3)"],
        timeout_seconds=30,
    )
    assert failed["exit_code"] == 3
    failed_payload = adapter.ci_check_payload(
        failed, check_name="unit", head_sha=head, run_ref="local/base/unit-fail"
    )
    assert failed_payload["status"] == "failed" and failed_payload["exit_code"] == 3
    timed = adapter.run_local_module_check(
        worktree,
        [sys.executable, "-c", "import time; time.sleep(2)"],
        timeout_seconds=1,
    )
    assert timed["timed_out"] is True and timed["exit_code"] == -1
    timed_payload = adapter.ci_check_payload(
        timed, check_name="unit", head_sha=head, run_ref="local/base/unit-timeout"
    )
    assert timed_payload["status"] == "failed" and timed_payload["exit_code"] == 124
    big = adapter.run_local_module_check(
        worktree, [sys.executable, "-c", "print('x' * 70000)"], timeout_seconds=60
    )
    assert big["truncated"] is True
    assert len(big["output_summary"]) <= adapter.MAX_OUTPUT_BYTES
    secret = adapter.run_local_module_check(
        worktree,
        [sys.executable, "-c", "print('Bearer ' + 'a' * 30)"],
        timeout_seconds=30,
    )
    assert "<redacted>" in secret["output_summary"]
    assert "a" * 30 not in secret["output_summary"]


def test_neg_4a_host_isolation(git_repo):
    repo = git_repo["repo"]
    host = Path(adapter.__file__).resolve().parents[1]
    host_main = _host_main_worktree(host)
    host_common = _git_common_dir(host_main)
    assert host_common == _git_common_dir(host), (
        "host main worktree must share the adapter git-common-dir"
    )
    before = e2e.git(host_main, "status", "--porcelain")
    head = e2e.commit(git_repo["worktree"], "docs/guide.md", "v2 docs\n", "docs v2")
    adapter.inspect_delivery_diff(repo, git_repo["base_sha"], head)
    adapter.check_merge_clean(repo, "main", head)
    assert e2e.git(host_main, "status", "--porcelain") == before
    host_head = e2e.git(host_main, "rev-parse", "HEAD")
    forbidden_calls = (
        lambda: adapter.inspect_delivery_diff(host_main, host_head, host_head),
        lambda: adapter.check_merge_clean(host_main, "main", host_head),
        lambda: adapter.execute_controlled_merge(
            host_main,
            "main",
            host_head,
            expected_base_sha=host_head,
            message="forbidden host merge",
        ),
    )
    for call in forbidden_calls:
        with pytest.raises(adapter.GitAdapterError) as exc:
            call()
        assert exc.value.code == "forbidden_repo"
    assert e2e.git(host_main, "status", "--porcelain") == before
    assert e2e.git(host_main, "rev-parse", "HEAD") == host_head
    with pytest.raises(adapter.GitAdapterError) as exc:
        adapter.inspect_delivery_diff(host, "HEAD", "HEAD")
    assert exc.value.code == "forbidden_repo"