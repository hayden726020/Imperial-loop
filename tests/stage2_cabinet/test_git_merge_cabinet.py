import contextlib
import json
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError as SQLAlchemyIntegrityError

from control_plane import cabinet
from tests.stage1 import test_ledger as h

ROOT = Path(__file__).resolve().parents[2]
BASE = "a" * 40
HEAD = "b" * 40
HEAD_REWORK = "c" * 40
MERGE_SHA = "c" * 40
ACR = "ACR-01234567-89ab-cdef-0123-456789abcdef"
UNKNOWN_ACR = "ACR-ffffffff-ffff-ffff-ffff-ffffffffffff"
SECRET = "sk-" + "A" * 24


def create_task(client, token, project_id, key):
    return h.create_task(
        client, token, project_id, key=f"{key}-task", title=key
    )["task"]


def ready_task(client, team, key, token=None, project_id=None):
    token = token or team["developer_token"]
    task = create_task(client, token, project_id or team["project"]["id"], key)
    return h.transition(client, token, task, "ready", "draft", f"{key}-ready")


def succeeded_attempt(client, team, key):
    task = ready_task(client, team, key)
    lease = h.execution_lease(client, team, task, team["project"]["id"], key)
    task = h.transition(
        client, team["worker_token"], task, "start_execution", "ready", f"{key}-start"
    )
    task = h.transition(
        client, team["worker_token"], task, "execution_succeeded", "running", f"{key}-exec"
    )
    return task, lease["attempt"]["id"]


def prepare_testing_task(client, team, key):
    task, attempt_id = succeeded_attempt(client, team, key)
    task = h.transition(
        client, team["tester_token"], task, "start_test", "awaiting_test", f"{key}-test"
    )
    return task, attempt_id


def delivery_body(task, attempt_id, **overrides):
    body = {
        "revision_id": task["current_revision_id"],
        "revision_no": task["current_revision_no"],
        "attempt_id": attempt_id,
        "base_sha": BASE,
        "head_sha": HEAD,
        "branch_name": "feat/s4-delivery",
        "worktree_ref": ".runtime/worktrees/s4",
        "changed_files": ["control_plane/cabinet.py"],
        "diff_summary": "add controlled git delivery ledger",
    }
    body.update(overrides)
    return body


def post_delivery(client, token, task, attempt_id, key, **overrides):
    return client.post(
        f"/api/v1/tasks/{task['id']}/git-deliveries",
        json=delivery_body(task, attempt_id, **overrides),
        headers={**h.auth(token), "Idempotency-Key": key},
    )


def commands(exit_code=0, output="25 tests passed in 18.63s"):
    return [
        {
            "command": "python -m pytest tests/stage1 -q",
            "working_dir": ".",
            "exit_code": exit_code,
            "output_summary": output,
            "env_summary": "Python 3.14 / SQLite / temp workspace",
            "started_at": "2026-11-23T00:00:00+00:00",
            "finished_at": "2026-11-23T00:01:00+00:00",
        }
    ]


def review_body(
    task,
    attempt_id,
    *,
    verdict="passed",
    base_sha=BASE,
    head_sha=HEAD,
    command_list=None,
    failure_reason="",
    branch_name="feat/stage2-s2-xingbu-acceptance",
):
    return {
        "revision_id": task["current_revision_id"],
        "revision_no": task["current_revision_no"],
        "attempt_id": attempt_id,
        "base_sha": base_sha,
        "head_sha": head_sha,
        "branch_name": branch_name,
        "verdict": verdict,
        "commands": command_list if command_list is not None else commands(),
        "failure_reason": failure_reason,
    }


def post_review(client, token, task, attempt_id, key, **kwargs):
    return client.post(
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        json=review_body(task, attempt_id, **kwargs),
        headers={**h.auth(token), "Idempotency-Key": key},
    )


def mergeable(client, team, key, submitter="developer_token"):
    task, attempt_id = prepare_testing_task(client, team, key)
    delivery = post_delivery(
        client, team[submitter], task, attempt_id, f"{key}-delivery"
    ).json()["delivery"]
    reviewed = post_review(
        client, team["tester_token"], task, attempt_id, f"{key}-review"
    )
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    assert reviewed.json()["task"]["lifecycle_status"] == "test_passed"
    return reviewed.json()["task"], delivery, review_id


def merge_body(delivery, review_ref, **overrides):
    body = {
        "expected_revision_no": delivery["revision_no"],
        "delivery_id": delivery["delivery_id"],
        "merge_level": "M1",
        "target_branch": "main",
        "expected_base_sha": delivery["base_sha"],
        "head_sha": delivery["head_sha"],
        "merge_sha": MERGE_SHA,
        "xingbu_review_ref": review_ref,
        "xingbu_verdict": "passed",
        "ci_check_summary": "stage1 checks and cabinet tests passed",
    }
    body.update(overrides)
    return body


def post_merge(client, token, task, delivery, key, review_ref=ACR, **overrides):
    return client.post(
        f"/api/v1/tasks/{task['id']}/merge-records",
        json=merge_body(delivery, review_ref, **overrides),
        headers={**h.auth(token), "Idempotency-Key": key},
    )


def count_merges(db_url, task_id):
    db_path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        return connection.execute(
            "SELECT COUNT(*) FROM merge_records WHERE task_id=?", (task_id,)
        ).fetchone()[0]


def audit_payloads(db_url, action, object_id):
    db_path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        rows = connection.execute(
            "SELECT payload_json FROM audit_events WHERE action=? AND object_id=? ORDER BY id",
            (action, object_id),
        ).fetchall()
    return [json.loads(row[0]) for row in rows]


def report_body(task, **overrides):
    body = {
        "expected_revision_no": task["current_revision_no"],
        "report_type": "progress",
        "target_channel": "group_chat",
        "summary": "当前任务按账本状态推进，等待后续受控执行",
        "related_object_refs": [
            {"object_type": "task", "object_id": task["id"]},
            {"object_type": "revision", "object_id": task["current_revision_id"]},
        ],
    }
    body.update(overrides)
    return body


def post_report(client, token, task, key, **overrides):
    return client.post(
        f"/api/v1/tasks/{task['id']}/cabinet-reports",
        json=report_body(task, **overrides),
        headers={**h.auth(token), "Idempotency-Key": key},
    )


def test_a05_delivery_happy_attempt_rules_and_immutability(client, db_url):
    team = h.setup_team(client)
    task, attempt = succeeded_attempt(client, team, "delivery")
    created = post_delivery(client, team["developer_token"], task, attempt, "delivery-ok")
    assert created.status_code == 200, created.text
    delivery = created.json()["delivery"]
    assert delivery["submitted_by"] == team["developer"]["id"]

    listed = client.get(
        f"/api/v1/tasks/{task['id']}/git-deliveries",
        headers=h.auth(team["tester_token"]),
    )
    assert listed.status_code == 200 and len(listed.json()["items"]) == 1
    detail = client.get(
        f"/api/v1/git-deliveries/{delivery['delivery_id']}",
        headers=h.auth(team["tester_token"]),
    )
    assert detail.status_code == 200

    missing = post_delivery(
        client, team["developer_token"], task, "ATT-missing", "delivery-missing"
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    other_task, other_attempt = succeeded_attempt(client, team, "delivery-other")
    cross_attempt = post_delivery(
        client, team["developer_token"], task, other_attempt, "delivery-cross"
    )
    assert cross_attempt.status_code == 404
    assert cross_attempt.json()["error"]["code"] == "not_found"

    pending_task = ready_task(client, team, "delivery-pending")
    pending_lease = h.execution_lease(
        client, team, pending_task, team["project"]["id"], "delivery-pending"
    )
    pending = post_delivery(
        client,
        team["developer_token"],
        pending_task,
        pending_lease["attempt"]["id"],
        "delivery-pending",
    )
    assert pending.status_code == 409
    assert pending.json()["error"]["code"] == "attempt_not_ready"

    db_path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE git_deliveries SET diff_summary='changed' WHERE id=?",
                (delivery["delivery_id"],),
            )
            connection.commit()
        connection.rollback()
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "DELETE FROM git_deliveries WHERE id=?", (delivery["delivery_id"],)
            )
            connection.commit()


def test_a05_rules_roles_and_idempotency(client):
    team = h.setup_team(client)
    task, attempt = succeeded_attempt(client, team, "rules")
    protected = post_delivery(
        client, team["developer_token"], task, attempt, "rules-main", branch_name="main"
    )
    assert protected.status_code == 422
    assert protected.json()["error"]["code"] == "protected_branch_forbidden"

    empty = post_delivery(
        client, team["developer_token"], task, attempt, "rules-empty", head_sha=BASE
    )
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "validation_error"

    plan = post_delivery(
        client,
        team["developer_token"],
        task,
        attempt,
        "rules-plan",
        changed_files=["Plan/secret.docx"],
    )
    assert plan.status_code == 422
    assert plan.json()["error"]["code"] == "invalid_changed_file"

    absolute = post_delivery(
        client,
        team["developer_token"],
        task,
        attempt,
        "rules-absolute",
        worktree_ref="/abs/worktree",
    )
    assert absolute.status_code == 422
    assert absolute.json()["error"]["code"] == "invalid_worktree_ref"

    vague = post_delivery(
        client,
        team["developer_token"],
        task,
        attempt,
        "rules-vague",
        diff_summary="ok",
    )
    assert vague.status_code == 422
    assert vague.json()["error"]["code"] == "evidence_insufficient"

    secret = post_delivery(
        client,
        team["developer_token"],
        task,
        attempt,
        "rules-secret",
        diff_summary=SECRET + " diff",
    )
    assert secret.status_code == 422
    assert secret.json()["error"]["code"] == "secret_detected"

    for token in (team["tester_token"], team["worker_token"]):
        denied = post_delivery(client, token, task, attempt, f"rules-{token[:4]}")
        assert denied.status_code == 403

    first = post_delivery(client, team["developer_token"], task, attempt, "rules-idem")
    assert first.status_code == 200
    replay = post_delivery(client, team["developer_token"], task, attempt, "rules-idem")
    assert replay.status_code == 200
    assert replay.json()["delivery"]["delivery_id"] == first.json()["delivery"]["delivery_id"]
    conflict = post_delivery(
        client,
        team["developer_token"],
        task,
        attempt,
        "rules-idem",
        head_sha="d" * 40,
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"


def test_a07_merge_levels_self_m3_xingbu_and_duplicate(client):
    team = h.setup_team(client)
    task, delivery, review_id = mergeable(client, team, "merge")
    merged = post_merge(
        client, team["agent_token"], task, delivery, "merge-m1", review_ref=review_id
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["merge"]["merge_level"] == "M1"
    assert merged.json()["merge"]["xingbu_review_ref"] == review_id

    duplicate = post_merge(
        client, team["agent_token"], task, delivery, "merge-m1-duplicate", review_ref=review_id
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_merge_record"

    self_task, self_delivery, self_review = mergeable(
        client, team, "merge-self", submitter="agent_token"
    )
    self_merge = post_merge(
        client,
        team["agent_token"],
        self_task,
        self_delivery,
        "merge-self",
        review_ref=self_review,
    )
    assert self_merge.status_code == 403
    assert self_merge.json()["error"]["code"] == "self_merge_forbidden"

    m3_task, m3_delivery, m3_review = mergeable(client, team, "merge-m3")
    denied = post_merge(
        client,
        team["agent_token"],
        m3_task,
        m3_delivery,
        "merge-m3-agent",
        review_ref=m3_review,
        merge_level="M3",
        m3_approval_ref="OWNER-APPROVAL-1",
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "m3_requires_governor"
    missing_ref = post_merge(
        client,
        team["governor_token"],
        m3_task,
        m3_delivery,
        "merge-m3-missing-ref",
        review_ref=m3_review,
        merge_level="M3",
    )
    assert missing_ref.status_code == 422
    allowed = post_merge(
        client,
        team["governor_token"],
        m3_task,
        m3_delivery,
        "merge-m3-governor",
        review_ref=m3_review,
        merge_level="M3",
        m3_approval_ref="OWNER-APPROVAL-1",
    )
    assert allowed.status_code == 200, allowed.text

    xing_task, xing_delivery, xing_review = mergeable(client, team, "merge-xingbu")
    bad_ref = post_merge(
        client,
        team["agent_token"],
        xing_task,
        xing_delivery,
        "merge-xingbu-ref",
        review_ref="XBR-01234567-89ab-cdef-0123-456789abcdef",
    )
    assert bad_ref.status_code == 422
    assert bad_ref.json()["error"]["code"] == "validation_error"
    failed = post_merge(
        client,
        team["agent_token"],
        xing_task,
        xing_delivery,
        "merge-xingbu-failed",
        review_ref=xing_review,
        xingbu_verdict="failed",
    )
    assert failed.status_code == 409
    assert failed.json()["error"]["code"] == "xingbu_not_passed"

    missing = client.post(
        f"/api/v1/tasks/{xing_task['id']}/merge-records",
        json={
            "expected_revision_no": xing_task["current_revision_no"],
            "delivery_id": "DLV-missing",
            "merge_level": "M1",
            "target_branch": "main",
            "expected_base_sha": BASE,
            "head_sha": HEAD,
            "merge_sha": MERGE_SHA,
            "xingbu_review_ref": xing_review,
            "xingbu_verdict": "passed",
            "ci_check_summary": "stage1 checks and cabinet tests passed",
        },
        headers={**h.auth(team["agent_token"]), "Idempotency-Key": "merge-missing"},
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    developer_merge = post_merge(
        client, team["developer_token"], task, delivery, "merge-developer", review_ref=review_id
    )
    assert developer_merge.status_code == 403


def test_s2b01_acceptance_review_lookup_is_bound_to_task(client, db_url):
    team = h.setup_team(client)
    task, delivery, review_id = mergeable(client, team, "bind")
    unknown = post_merge(
        client, team["agent_token"], task, delivery, "bind-unknown", review_ref=UNKNOWN_ACR
    )
    assert unknown.status_code == 404
    assert unknown.json()["error"] == {
        "code": "not_found",
        "message": "acceptance review not found",
    }

    other_task, other_delivery, _ = mergeable(client, team, "bind-other")
    cross_task = post_merge(
        client,
        team["agent_token"],
        other_task,
        other_delivery,
        "bind-cross",
        review_ref=review_id,
    )
    assert cross_task.status_code == 404
    assert cross_task.json()["error"] == {
        "code": "not_found",
        "message": "acceptance review not found",
    }
    assert count_merges(db_url, task["id"]) == 0
    assert count_merges(db_url, other_task["id"]) == 0


def test_s2b02_stale_acceptance_revision_rejects_before_verdict(client, db_url):
    team = h.setup_team(client)
    task, attempt = prepare_testing_task(client, team, "stale")
    failed = post_review(
        client,
        team["tester_token"],
        task,
        attempt,
        "stale-fail",
        verdict="failed",
        command_list=commands(exit_code=1, output="1 failed"),
        failure_reason="ledger assertion failed",
    )
    assert failed.status_code == 200, failed.text
    review_id = failed.json()["review"]["review_id"]
    task = failed.json()["task"]
    assert task["lifecycle_status"] == "test_failed"

    task = h.transition(
        client, team["developer_token"], task, "reopen", "test_failed", "stale-reopen"
    )
    revised = h.post_auth(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{task['id']}/revisions",
        {
            "expected_revision_no": 1,
            "title": "stale v2",
            "goal": "advance revision",
            "acceptance_criteria": [],
            "constraints": [],
        },
        "stale-rev2",
    )
    assert revised.status_code == 200, revised.text
    task = revised.json()["task"]
    assert task["current_revision_no"] == 2

    lease = h.execution_lease(client, team, task, team["project"]["id"], "stale-rev2")
    task = h.transition(
        client, team["worker_token"], task, "start_execution", "ready", "stale-rev2-start"
    )
    task = h.transition(
        client, team["worker_token"], task, "execution_succeeded", "running", "stale-rev2-exec"
    )
    delivery = post_delivery(
        client, team["developer_token"], task, lease["attempt"]["id"], "stale-rev2-delivery"
    ).json()["delivery"]
    stale = post_merge(
        client, team["agent_token"], task, delivery, "stale-merge", review_ref=review_id
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "stale_acceptance_revision"
    assert count_merges(db_url, task["id"]) == 0


def test_s2b03_verdict_checks_run_after_lookup(client, db_url):
    team = h.setup_team(client)
    task, delivery, review_id = mergeable(client, team, "verdict")
    absent = post_merge(
        client,
        team["agent_token"],
        task,
        delivery,
        "verdict-absent",
        review_ref=UNKNOWN_ACR,
        xingbu_verdict="failed",
    )
    assert absent.status_code == 404
    assert absent.json()["error"]["code"] == "not_found"

    not_passed = post_merge(
        client,
        team["agent_token"],
        task,
        delivery,
        "verdict-request",
        review_ref=review_id,
        xingbu_verdict="failed",
    )
    assert not_passed.status_code == 409
    assert not_passed.json()["error"]["code"] == "xingbu_not_passed"

    fail_task, fail_attempt = prepare_testing_task(client, team, "verdict-db")
    failed = post_review(
        client,
        team["tester_token"],
        fail_task,
        fail_attempt,
        "verdict-db-fail",
        verdict="failed",
        command_list=commands(exit_code=1, output="1 failed"),
        failure_reason="ledger assertion failed",
    )
    assert failed.status_code == 200, failed.text
    failed_review = failed.json()["review"]["review_id"]
    fail_task = failed.json()["task"]
    fail_delivery = post_delivery(
        client, team["developer_token"], fail_task, fail_attempt, "verdict-db-delivery"
    ).json()["delivery"]
    db_not_passed = post_merge(
        client,
        team["agent_token"],
        fail_task,
        fail_delivery,
        "verdict-db-merge",
        review_ref=failed_review,
    )
    assert db_not_passed.status_code == 409
    assert db_not_passed.json()["error"]["code"] == "xingbu_not_passed"
    assert count_merges(db_url, task["id"]) == 0
    assert count_merges(db_url, fail_task["id"]) == 0


def test_s2b04_acceptance_sha_mismatch(client, db_url):
    team = h.setup_team(client)
    task, attempt = prepare_testing_task(client, team, "sha")
    delivery = post_delivery(
        client, team["developer_token"], task, attempt, "sha-delivery"
    ).json()["delivery"]
    reviewed = post_review(
        client, team["tester_token"], task, attempt, "sha-review", head_sha=HEAD_REWORK
    )
    assert reviewed.status_code == 200, reviewed.text
    review_id = reviewed.json()["review"]["review_id"]
    task = reviewed.json()["task"]
    mismatch = post_merge(
        client, team["agent_token"], task, delivery, "sha-merge", review_ref=review_id
    )
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "acceptance_sha_mismatch"
    assert count_merges(db_url, task["id"]) == 0


def test_s2b05b_passed_then_blocked_merge_gate_denied(client, db_url):
    team = h.setup_team(client)
    task, delivery, review_id = mergeable(client, team, "blocked")
    task = h.transition(
        client, team["developer_token"], task, "block", "test_passed", "blocked-block"
    )
    assert task["lifecycle_status"] == "blocked"
    denied = post_merge(
        client, team["agent_token"], task, delivery, "blocked-merge", review_ref=review_id
    )
    assert denied.status_code == 409
    error = denied.json()["error"]
    assert error["code"] == "merge_gate_denied"
    assert error["message"] == "merge gate denied"
    assert "reasons" in error["details"]
    reason_codes = [item["code"] for item in error["details"]["reasons"]]
    assert "task_blocked" in reason_codes
    assert all(item["message"] for item in error["details"]["reasons"])
    assert count_merges(db_url, task["id"]) == 0

    payloads = audit_payloads(db_url, "merge.gate_rejected", task["id"])
    assert payloads
    assert payloads[-1]["task_id"] == task["id"]
    assert payloads[-1]["delivery_id"] == delivery["delivery_id"]
    assert payloads[-1]["xingbu_review_ref"] == review_id
    assert payloads[-1]["reason_codes"] == reason_codes


def test_a08_cabinet_reports_state_roles_refs_and_immutability(client, db_url):
    team = h.setup_team(client)
    task, delivery, review_id = mergeable(client, team, "report")
    merge = post_merge(
        client, team["agent_token"], task, delivery, "report-merge", review_ref=review_id
    ).json()["merge"]

    progress = post_report(client, team["agent_token"], task, "report-progress")
    assert progress.status_code == 200, progress.text
    merged = post_report(
        client,
        team["agent_token"],
        task,
        "report-merged",
        report_type="merged",
    )
    assert merged.status_code == 200, merged.text

    delivered_before = post_report(
        client,
        team["agent_token"],
        task,
        "report-delivered-before",
        report_type="delivered",
    )
    assert delivered_before.status_code == 409
    assert delivered_before.json()["error"]["code"] == "status_mismatch"

    db_path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        connection.execute(
            "UPDATE tasks SET acceptance_status='accepted' WHERE id=?", (task["id"],)
        )
        connection.commit()
    delivered = post_report(
        client,
        team["agent_token"],
        task,
        "report-delivered",
        report_type="delivered",
        related_object_refs=[
            {"object_type": "task", "object_id": task["id"]},
            {"object_type": "revision", "object_id": task["current_revision_id"]},
            {"object_type": "delivery", "object_id": delivery["delivery_id"]},
            {"object_type": "merge", "object_id": merge["merge_id"]},
        ],
    )
    assert delivered.status_code == 200, delivered.text

    blocked = post_report(
        client,
        team["agent_token"],
        task,
        "report-blocked-before",
        report_type="blocked",
    )
    assert blocked.status_code == 409
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        connection.execute(
            "UPDATE tasks SET lifecycle_status='blocked' WHERE id=?", (task["id"],)
        )
        connection.commit()
    blocked_ok = post_report(
        client, team["agent_token"], task, "report-blocked", report_type="blocked"
    )
    assert blocked_ok.status_code == 200

    old_merge_task = ready_task(client, team, "report-old-merge")
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        connection.execute(
            "UPDATE tasks SET merge_status='merged' WHERE id=?", (old_merge_task["id"],)
        )
        connection.commit()
    false_merge = post_report(
        client,
        team["agent_token"],
        old_merge_task,
        "report-old-merge",
        report_type="merged",
    )
    assert false_merge.status_code == 409
    assert false_merge.json()["error"]["code"] == "status_mismatch"

    for token in (team["developer_token"], team["tester_token"], team["worker_token"]):
        denied = post_report(client, token, task, f"report-{token[:4]}")
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "cabinet_only_reporting"

    bad_refs = post_report(
        client,
        team["agent_token"],
        task,
        "report-bad-refs",
        related_object_refs=[
            {"object_type": "task", "object_id": task["id"]},
        ],
    )
    assert bad_refs.status_code == 422
    assert bad_refs.json()["error"]["code"] == "invalid_related_ref"

    secret = post_report(
        client,
        team["agent_token"],
        task,
        "report-secret",
        summary=SECRET + " report",
    )
    assert secret.status_code == 422
    assert secret.json()["error"]["code"] == "secret_detected"

    report_id = progress.json()["report"]["report_id"]
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "UPDATE cabinet_reports SET summary='changed' WHERE id=?", (report_id,)
            )
            connection.commit()


def test_cross_project_roles_idempotency_and_dynamic_migration(client):
    team = h.setup_team(client)
    task, delivery, review_id = mergeable(client, team, "cross")
    merge = post_merge(
        client, team["agent_token"], task, delivery, "cross-merge", review_ref=review_id
    ).json()["merge"]
    report = post_report(
        client, team["agent_token"], task, "cross-report"
    ).json()["report"]

    outsider_token, _ = h.create_actor(
        client, team["governor_token"], "Outsider", "tester"
    )
    assert post_delivery(
        client, outsider_token, task, "ATT-outsider", "cross-outsider-delivery"
    ).status_code == 403
    assert post_report(
        client, outsider_token, task, "cross-outsider-report"
    ).status_code == 403
    assert client.get(
        f"/api/v1/git-deliveries/{delivery['delivery_id']}",
        headers=h.auth(outsider_token),
    ).status_code == 404
    assert client.get(
        f"/api/v1/merge-records/{merge['merge_id']}",
        headers=h.auth(outsider_token),
    ).status_code == 404
    assert client.get(
        f"/api/v1/cabinet-reports/{report['report_id']}",
        headers=h.auth(outsider_token),
    ).status_code == 404

    service = client.app.state.service
    actor = service.authenticate(team["developer_token"])
    scope = f"git.delivery:{team['project']['id']}:{actor.actor_id}:{task['id']}"
    missing = SQLAlchemyIntegrityError(
        "stmt", {}, sqlite3.IntegrityError(cabinet.IDEMPOTENCY_UNIQUE)
    )
    with pytest.raises(SQLAlchemyIntegrityError):
        cabinet._recover_idempotency(
            service,
            actor,
            team["project"]["id"],
            "git.delivery.create",
            scope,
            "missing-key",
            {"task_id": task["id"], "actor_id": actor.actor_id, "payload": {}},
            missing,
        )
    unrelated = SQLAlchemyIntegrityError(
        "stmt", {}, sqlite3.IntegrityError("UNIQUE constraint failed: tasks.id")
    )
    with pytest.raises(SQLAlchemyIntegrityError):
        cabinet._recover_idempotency(
            service,
            actor,
            team["project"]["id"],
            "git.delivery.create",
            scope,
            "unrelated",
            {},
            unrelated,
        )

    health = client.get("/health").json()
    migration_files = sorted((ROOT / "migrations").glob("*.sql"))
    assert [path.stem for path in migration_files] == [
        "001_initial",
        "002_ledger_v01",
        "003_worker_leases_v02",
        "004_xingbu_acceptance",
        "005_admission_dispatch",
        "006_git_merge_cabinet",
        "007_worker_fencing_handoff",
        "008_worker_pool_queue",
        "009_multimodule_ci_merge_tier",
        "010_bug_lifecycle_ledger",
        "011_release_rollback_ledger",
        "012_org_governance_ledger",
        "013_knowledge_skill_ledger",
        "014_phase1_d3d4_core_contracts",
        "015_phase1_rbac_mandates",
        "016_phase1_budget_engine",
        "017_phase1_lifecycle_and_adr08",
        "018_phase2_runtime_router_gui",
        "019_phase3_event_communication",
        "020_phase4_memory_context",
        "021_phase5_autonomy_selfhealing",
        "022_phase6_governance_delivery",
        "023_phase7_gui_observability",
    ]
    assert health["migrations"] == 23
    assert health["schema_version"] == "023_phase7_gui_observability"