"""Helpers for stage 4 S2 local multimodule E2E tests (never named test*)."""

import subprocess
import sys
from pathlib import Path

from control_plane import git_adapter as adapter
from tests.stage1 import test_ledger as h
from tests.stage4_multimodule_ci import helpers as s4


def git(cwd, *args):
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


def commit(worktree, relative, content, message):
    path = Path(worktree) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    git(worktree, "add", "--", relative)
    git(worktree, "commit", "-q", "-m", message)
    return git(worktree, "rev-parse", "HEAD")


def transition(client, token, task, name, expected, key):
    return h.transition(client, token, task, name, expected, key)


def prepare_task(client, team, key):
    task = h.create_task(
        client,
        team["developer_token"],
        team["project"]["id"],
        key=f"{key}-task",
        title=key,
    )["task"]
    task = transition(client, team["developer_token"], task, "ready", "draft", f"{key}-ready")
    lease = h.execution_lease(client, team, task, team["project"]["id"], key)
    task = transition(
        client, team["worker_token"], task, "start_execution", "ready", f"{key}-start"
    )
    task = transition(
        client,
        team["worker_token"],
        task,
        "execution_succeeded",
        "running",
        f"{key}-exec",
    )
    task = transition(
        client, team["tester_token"], task, "start_test", "awaiting_test", f"{key}-test"
    )
    return task, lease["attempt"]["id"]


def deliver(client, team, task, attempt_id, diff, key):
    response = s4.post(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{task['id']}/git-deliveries",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": attempt_id,
            "base_sha": diff["base_sha"],
            "head_sha": diff["head_sha"],
            "branch_name": "feat/e2e-regression",
            "worktree_ref": ".runtime/worktrees/stage4-s2-e2e",
            "changed_files": diff["changed_files"],
            "diff_summary": diff["diff_summary"],
        },
        f"{key}-delivery",
    )
    assert response.status_code == 200, response.text
    return response.json()["delivery"]


def review(client, team, task, attempt_id, diff, key, *, verdict="passed", token=None):
    return s4.post(
        client,
        token or team["tester_token"],
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": attempt_id,
            "base_sha": diff["base_sha"],
            "head_sha": diff["head_sha"],
            "branch_name": "feat/e2e-regression",
            "verdict": verdict,
            "commands": [
                {
                    "command": "python -m pytest tests/stage4_multimodule_e2e -q",
                    "working_dir": ".",
                    "exit_code": 0,
                    "output_summary": "stage4 s2 e2e probe passed cleanly",
                    "env_summary": "Python 3.14 / temp SQLite / local git",
                    "started_at": "2026-11-24T00:00:00+00:00",
                    "finished_at": "2026-11-24T00:01:00+00:00",
                }
            ],
            "failure_reason": "",
        },
        f"{key}-review",
    )


def record_ci(client, token, delivery_id, key, payload):
    response = s4.post(
        client,
        token,
        f"/api/v1/git-deliveries/{delivery_id}/ci-checks",
        payload,
        f"{key}-ci",
    )
    assert response.status_code == 200, response.text
    return response.json()["ci_check"]


def local_payload(worktree, script, *, check_name, head_sha, key):
    result = adapter.run_local_module_check(
        worktree, [sys.executable, "-c", script], timeout_seconds=60
    )
    payload = adapter.ci_check_payload(
        result,
        check_name=check_name,
        head_sha=head_sha,
        run_ref=f"local/{head_sha[:12]}/{check_name}/{key}",
    )
    return result, payload


def layer(
    client,
    token,
    review_id,
    layer_name,
    key,
    *,
    head,
    verdict="passed",
    failure_reason="",
):
    return s4.layer(
        client,
        token,
        review_id,
        layer_name,
        key,
        head=head,
        verdict=verdict,
        failure_reason=failure_reason,
    )


def m3_approval(client, token, task, delivery, key, *, head):
    return s4.m3_approval(client, token, task, delivery, key, head=head)


def merge(
    client,
    token,
    task,
    delivery,
    review_id,
    key,
    *,
    level,
    base,
    head,
    merge_sha,
    **overrides,
):
    body = {
        "expected_revision_no": task["current_revision_no"],
        "delivery_id": delivery["delivery_id"],
        "merge_level": level,
        "target_branch": "main",
        "expected_base_sha": base,
        "head_sha": head,
        "merge_sha": merge_sha,
        "xingbu_review_ref": review_id,
        "xingbu_verdict": "passed",
        "ci_check_summary": "module CI checks and review layers passed in local e2e",
    }
    body.update(overrides)
    return s4.post(client, token, f"/api/v1/tasks/{task['id']}/merge-records", body, f"{key}-merge")


def merge_main_with_conflict(worktree, relative, resolved_content):
    completed = subprocess.run(
        ["git", "merge", "main"],
        cwd=str(worktree),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert completed.returncode != 0, "expected a real merge conflict"
    path = Path(worktree) / relative
    path.write_text(resolved_content, encoding="utf-8")
    git(worktree, "add", "--", relative)
    git(worktree, "commit", "-q", "-m", "resolve main conflict")
    return git(worktree, "rev-parse", "HEAD")


def gate_with_base(client, token, task, *, base, head):
    return s4.post(
        client,
        token,
        f"/api/v1/tasks/{task['id']}/merge-gate-check",
        {
            "expected_revision_no": task["current_revision_no"],
            "base_sha": base,
            "head_sha": head,
        },
        None,
    )


def rework(client, team, task, key):
    task = transition(
        client, team["developer_token"], task, "block", "test_passed", f"{key}-block"
    )
    task = transition(
        client, team["developer_token"], task, "reopen", "blocked", f"{key}-reopen"
    )
    lease = h.execution_lease(
        client, team, task, team["project"]["id"], f"{key}-rework"
    )
    task = transition(
        client,
        team["worker_token"],
        task,
        "start_execution",
        "ready",
        f"{key}-rework-start",
    )
    task = transition(
        client,
        team["worker_token"],
        task,
        "execution_succeeded",
        "running",
        f"{key}-rework-exec",
    )
    return task, lease["attempt"]["id"]


def report(client, token, task, key, report_type="merged"):
    return s4.post(
        client,
        token,
        f"/api/v1/tasks/{task['id']}/cabinet-reports",
        {
            "expected_revision_no": task["current_revision_no"],
            "report_type": report_type,
            "target_channel": "group_chat",
            "summary": "stage4 s2 local e2e merge checkpoint recorded",
            "related_object_refs": [
                {"object_type": "task", "object_id": task["id"]},
                {"object_type": "revision", "object_id": task["current_revision_id"]},
            ],
        },
        f"{key}-report",
    )