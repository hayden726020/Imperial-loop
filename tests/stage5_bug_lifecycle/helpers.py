"""Helpers for stage 5 bug lifecycle tests (never named test*)."""

from tests.stage1 import test_ledger as h
from tests.stage4_multimodule_ci import helpers as s4


def team(client):
    return s4.team(client)


def report(
    client,
    team_row,
    key,
    *,
    module_key="services-api",
    symptom="Login fails on staging build",
    error_signature="",
    target_env="staging",
    dedup_key="",
    token=None,
):
    return s4.post(
        client,
        token or team_row["tester_token"],
        f"/api/v1/projects/{team_row['project']['id']}/bug-reports",
        {
            "module_key": module_key,
            "symptom": symptom,
            "error_signature": error_signature,
            "target_env": target_env,
            "dedup_key": dedup_key,
        },
        f"{key}-report",
    )


def dispatch(
    client,
    team_row,
    case_id,
    key,
    *,
    expected_version,
    token=None,
    target_env="staging",
):
    return s4.post(
        client,
        token or team_row["agent_token"],
        f"/api/v1/bug-cases/{case_id}/fix-tasks",
        {
            "expected_version": expected_version,
            "priority": "P1",
            "difficulty": "D2",
            "target_env": target_env,
            "acceptance_criteria": ["retest on staging passes"],
            "constraints": ["keep module scope"],
        },
        f"{key}-dispatch",
    )


def get_case(client, team_row, case_id):
    return client.get(
        f"/api/v1/bug-cases/{case_id}", headers=h.auth(team_row["tester_token"])
    )


def merge_fix_task(client, team_row, fix_task, key):
    task = fix_task
    task = h.transition(
        client, team_row["developer_token"], task, "ready", "draft", f"{key}-ready"
    )
    lease = h.execution_lease(
        client, team_row, task, team_row["project"]["id"], key
    )
    task = h.transition(
        client,
        team_row["worker_token"],
        task,
        "start_execution",
        "ready",
        f"{key}-start",
    )
    task = h.transition(
        client,
        team_row["worker_token"],
        task,
        "execution_succeeded",
        "running",
        f"{key}-exec",
    )
    task = h.transition(
        client,
        team_row["tester_token"],
        task,
        "start_test",
        "awaiting_test",
        f"{key}-test",
    )
    delivery = s4.post(
        client,
        team_row["developer_token"],
        f"/api/v1/tasks/{task['id']}/git-deliveries",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": lease["attempt"]["id"],
            "base_sha": s4.BASE,
            "head_sha": s4.HEAD,
            "branch_name": "feat/stage5-bugfix",
            "worktree_ref": ".runtime/worktrees/stage5-bugfix",
            "changed_files": ["services/api/app.py"],
            "diff_summary": "stage5 bug fix delivery evidence",
        },
        f"{key}-delivery",
    )
    assert delivery.status_code == 200, delivery.text
    reviewed = s4.review(
        client, team_row, task, lease["attempt"]["id"], f"{key}-review"
    )
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    task = reviewed.json()["task"]
    merged = s4.merge(
        client,
        team_row["agent_token"],
        task,
        delivery.json()["delivery"],
        review_id,
        f"{key}-merge",
        level="M1",
        head=s4.HEAD,
    )
    assert merged.status_code == 200, merged.text
    task = h.transition(
        client,
        team_row["developer_token"],
        task,
        "begin_merge",
        "test_passed",
        f"{key}-begin",
    )
    task = h.transition(
        client,
        team_row["developer_token"],
        task,
        "merge",
        "merge_pending",
        f"{key}-done",
    )
    assert task["lifecycle_status"] == "merged"
    return task, s4.MERGE


def retest(
    client,
    team_row,
    case_id,
    key,
    *,
    fix_task_id,
    verdict="passed",
    target_env="staging",
    token=None,
):
    failure = "" if verdict == "passed" else "staging retest still fails"
    return s4.post(
        client,
        token or team_row["tester_token"],
        f"/api/v1/bug-cases/{case_id}/retests",
        {
            "fix_task_id": fix_task_id,
            "verified_head_sha": s4.MERGE,
            "target_env": target_env,
            "verdict": verdict,
            "evidence_ref": f"evidence/{key}",
            "evidence_sha256": s4.EVID,
            "failure_reason": failure,
        },
        f"{key}-retest",
    )


def close_case(
    client, team_row, case_id, key, *, version, fix_task_id, retest_id
):
    return s4.post(
        client,
        team_row["tester_token"],
        f"/api/v1/bug-cases/{case_id}/close",
        {
            "expected_version": version,
            "fix_task_id": fix_task_id,
            "retest_id": retest_id,
            "target_env": "staging",
        },
        f"{key}-close",
    )


def reopen_case(client, token, case_id, key, *, version):
    return s4.post(
        client,
        token,
        f"/api/v1/bug-cases/{case_id}/reopen",
        {"expected_version": version, "reason": "tester confirmed regression"},
        f"{key}-reopen",
    )