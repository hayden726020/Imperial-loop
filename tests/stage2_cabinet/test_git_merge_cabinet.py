import contextlib
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError as SQLAlchemyIntegrityError

from control_plane import cabinet
from tests.stage1 import test_ledger as h

ROOT = Path(__file__).resolve().parents[2]
BASE = "a" * 40
HEAD = "b" * 40
MERGE_SHA = "c" * 40
ACR = "ACR-01234567-89ab-cdef-0123-456789abcdef"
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


def merge_body(delivery, **overrides):
    body = {
        "expected_revision_no": delivery["revision_no"],
        "delivery_id": delivery["delivery_id"],
        "merge_level": "M1",
        "target_branch": "main",
        "expected_base_sha": delivery["base_sha"],
        "head_sha": delivery["head_sha"],
        "merge_sha": MERGE_SHA,
        "xingbu_review_ref": ACR,
        "xingbu_verdict": "passed",
        "ci_check_summary": "stage1 checks and cabinet tests passed",
    }
    body.update(overrides)
    return body


def post_merge(client, token, task, delivery, key, **overrides):
    return client.post(
        f"/api/v1/tasks/{task['id']}/merge-records",
        json=merge_body(delivery, **overrides),
        headers={**h.auth(token), "Idempotency-Key": key},
    )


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
    task, attempt = succeeded_attempt(client, team, "merge")
    delivery = post_delivery(
        client, team["developer_token"], task, attempt, "merge-delivery"
    ).json()["delivery"]
    merged = post_merge(client, team["agent_token"], task, delivery, "merge-m1")
    assert merged.status_code == 200, merged.text
    assert merged.json()["merge"]["merge_level"] == "M1"

    duplicate = post_merge(
        client, team["agent_token"], task, delivery, "merge-m1-duplicate"
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_merge_record"

    self_task, self_attempt = succeeded_attempt(client, team, "merge-self")
    self_delivery = post_delivery(
        client, team["agent_token"], self_task, self_attempt, "merge-self"
    ).json()["delivery"]
    self_merge = post_merge(
        client, team["agent_token"], self_task, self_delivery, "merge-self"
    )
    assert self_merge.status_code == 403
    assert self_merge.json()["error"]["code"] == "self_merge_forbidden"

    m3_task, m3_attempt = succeeded_attempt(client, team, "merge-m3")
    m3_delivery = post_delivery(
        client, team["developer_token"], m3_task, m3_attempt, "merge-m3"
    ).json()["delivery"]
    denied = post_merge(
        client,
        team["agent_token"],
        m3_task,
        m3_delivery,
        "merge-m3-agent",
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
        merge_level="M3",
    )
    assert missing_ref.status_code == 422
    allowed = post_merge(
        client,
        team["governor_token"],
        m3_task,
        m3_delivery,
        "merge-m3-governor",
        merge_level="M3",
        m3_approval_ref="OWNER-APPROVAL-1",
    )
    assert allowed.status_code == 200, allowed.text

    xing_task, xing_attempt = succeeded_attempt(client, team, "merge-xingbu")
    xing_delivery = post_delivery(
        client, team["developer_token"], xing_task, xing_attempt, "merge-xingbu"
    ).json()["delivery"]
    bad_ref = post_merge(
        client,
        team["agent_token"],
        xing_task,
        xing_delivery,
        "merge-xingbu-ref",
        xingbu_review_ref="XBR-01234567-89ab-cdef-0123-456789abcdef",
    )
    assert bad_ref.status_code == 422
    assert bad_ref.json()["error"]["code"] == "validation_error"
    failed = post_merge(
        client,
        team["agent_token"],
        xing_task,
        xing_delivery,
        "merge-xingbu-failed",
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
            "xingbu_review_ref": ACR,
            "xingbu_verdict": "passed",
            "ci_check_summary": "stage1 checks and cabinet tests passed",
        },
        headers={**h.auth(team["agent_token"]), "Idempotency-Key": "merge-missing"},
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    developer_merge = post_merge(
        client, team["developer_token"], task, delivery, "merge-developer"
    )
    assert developer_merge.status_code == 403


def test_a08_cabinet_reports_state_roles_refs_and_immutability(client, db_url):
    team = h.setup_team(client)
    task, attempt = succeeded_attempt(client, team, "report")
    delivery = post_delivery(
        client, team["developer_token"], task, attempt, "report-delivery"
    ).json()["delivery"]
    merge = post_merge(
        client, team["agent_token"], task, delivery, "report-merge"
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
    task, attempt = succeeded_attempt(client, team, "cross")
    delivery = post_delivery(
        client, team["developer_token"], task, attempt, "cross-delivery"
    ).json()["delivery"]
    merge = post_merge(
        client, team["agent_token"], task, delivery, "cross-merge"
    ).json()["merge"]
    report = post_report(
        client, team["agent_token"], task, "cross-report"
    ).json()["report"]

    outsider_token, _ = h.create_actor(
        client, team["governor_token"], "Outsider", "tester"
    )
    assert post_delivery(
        client, outsider_token, task, attempt, "cross-outsider-delivery"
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
    assert health["migrations"] == len(migration_files)
    assert health["schema_version"] == migration_files[-1].stem