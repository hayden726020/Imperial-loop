import sqlite3

import pytest

from tests.stage1 import test_ledger as h
from tests.stage3_worker_fencing import helpers as s3


def _reclaimed_lease(db_url, task_id):
    return s3.sql_one(
        db_url,
        "SELECT lease_id FROM execution_leases WHERE task_id=? AND status='revoked' "
        "ORDER BY epoch DESC",
        (task_id,),
    )


def test_hof01_sweep_reclaims_and_resets_task(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "hof01")
    worker_id, instance_id = s3.spawn_worker(client, team, "hof01")
    first = s3.acquire_ok(client, team, task, worker_id, instance_id, "hof01-a")
    task = s3.transition(client, team, task, "start_execution", "ready", "hof01", actor="worker_token")

    s3.make_stale(db_url, instance_id)
    s3.service_of(client).sweep_state()

    lease_id = first["lease"]["lease_id"]
    attempt_id = first["attempt"]["id"]
    assert s3.sql_one(db_url, "SELECT status FROM execution_leases WHERE lease_id=?", (lease_id,)) == "revoked"
    assert s3.sql_one(db_url, "SELECT status FROM execution_attempts WHERE id=?", (attempt_id,)) == "failed"
    assert s3.sql_one(db_url, "SELECT lifecycle_status FROM tasks WHERE id=?", (task["id"],)) == "ready"
    assert s3.sql_one(db_url, "SELECT execution_status FROM tasks WHERE id=?", (task["id"],)) == "pending"
    evidence = s3.sql_one(db_url, "SELECT evidence_json FROM execution_attempts WHERE id=?", (attempt_id,))
    assert "interrupted" in evidence and "worker_offline" in evidence
    assert s3.sql_one(
        db_url,
        "SELECT count(*) FROM audit_events WHERE action='lease.handoff_reclaimed' AND object_id=?",
        (lease_id,),
    ) == 1
    assert s3.sql_one(
        db_url,
        "SELECT count(*) FROM task_events WHERE task_id=? AND event_type='lease.handoff_reclaimed'",
        (task["id"],),
    ) == 1


def test_hof02_pause_reclaims_and_handoff(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "hof02")
    worker_id, instance_id = s3.spawn_worker(client, team, "hof02")
    first = s3.acquire_ok(client, team, task, worker_id, instance_id, "hof02-a")
    task = s3.transition(client, team, task, "start_execution", "ready", "hof02", actor="worker_token")

    paused = s3.post(
        client, team["worker_token"], f"/api/v1/worker-instances/{instance_id}/pause", {}, "hof02-pause"
    )
    assert paused.status_code == 200
    assert s3.sql_one(
        db_url, "SELECT revoked_reason FROM execution_leases WHERE lease_id=?",
        (first["lease"]["lease_id"],),
    ) == "worker_paused"

    second_worker, second_instance = s3.spawn_worker(client, team, "hof02-b")
    refreshed = s3.get_task(client, team["developer_token"], task["id"])
    second = s3.acquire_ok(client, team, refreshed, second_worker, second_instance, "hof02-b")
    assert second["lease"]["fencing_token"] == 2
    rows = s3.list_handoffs(client, team["tester_token"], task["id"]).json()["items"]
    assert len(rows) == 1
    assert rows[0]["handoff_reason"] == "worker_paused"


def test_hof04_ttl_expiration_reclaims(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "hof04")
    worker_id, instance_id = s3.spawn_worker(client, team, "hof04")
    first = s3.acquire_ok(client, team, task, worker_id, instance_id, "hof04-a")
    task = s3.transition(client, team, task, "start_execution", "ready", "hof04", actor="worker_token")
    s3.make_lease_expired(db_url, first["lease"]["lease_id"])
    s3.service_of(client).sweep_state()

    assert s3.sql_one(
        db_url, "SELECT status FROM execution_leases WHERE lease_id=?",
        (first["lease"]["lease_id"],),
    ) == "expired"
    assert s3.sql_one(
        db_url, "SELECT revoked_reason FROM execution_leases WHERE lease_id=?",
        (first["lease"]["lease_id"],),
    ) == "lease_expired"
    assert s3.sql_one(db_url, "SELECT status FROM execution_attempts WHERE id=?", (first["attempt"]["id"],)) == "failed"
    assert s3.sql_one(db_url, "SELECT lifecycle_status FROM tasks WHERE id=?", (task["id"],)) == "ready"


def test_hof05_handoff_fields_and_queries(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "hof05")
    worker_id, instance_id = s3.spawn_worker(client, team, "hof05")
    first = s3.acquire_ok(client, team, task, worker_id, instance_id, "hof05-a")
    task = s3.transition(client, team, task, "start_execution", "ready", "hof05", actor="worker_token")
    s3.make_stale(db_url, instance_id)
    s3.service_of(client).sweep_state()

    worker2, instance2 = s3.spawn_worker(client, team, "hof05-b")
    refreshed = s3.get_task(client, team["developer_token"], task["id"])
    second = s3.acquire_ok(client, team, refreshed, worker2, instance2, "hof05-b")
    listed = s3.list_handoffs(client, team["tester_token"], task["id"])
    assert listed.status_code == 200
    row = listed.json()["items"][0]
    assert row["from_lease_id"] == first["lease"]["lease_id"]
    assert row["from_attempt_id"] == first["attempt"]["id"]
    assert row["from_fencing_token"] == 1
    assert row["to_lease_id"] == second["lease"]["lease_id"]
    assert row["to_attempt_id"] == second["attempt"]["id"]
    assert row["to_fencing_token"] == 2
    assert row["handoff_reason"] == "worker_offline"
    assert row["reclaimed_at"] and row["handed_off_at"]
    detail = client.get(f"/api/v1/lease-handoffs/{row['handoff_id']}", headers=h.auth(team["tester_token"]))
    assert detail.status_code == 200
    assert detail.json()["handoff_id"] == row["handoff_id"]
    state = s3.handoff_state(client, team["tester_token"], task["id"])
    assert state.status_code == 200
    assert state.json()["latest_fencing_token"] == 2
    assert state.json()["last_handoff_id"] == row["handoff_id"]
    assert state.json()["active_lease_id"] == second["lease"]["lease_id"]
    assert state.json()["waiting_reason"] == "active_lease"


def test_hof06_hof12_superseded_boundary(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "hof06")
    worker_id, instance_id = s3.spawn_worker(client, team, "hof06")
    first = s3.acquire_ok(client, team, task, worker_id, instance_id, "hof06-a")
    task = s3.succeed_attempt(client, team, task, "hof06")
    assert s3.sql_one(
        db_url, "SELECT status FROM execution_leases WHERE lease_id=?",
        (first["lease"]["lease_id"],),
    ) == "released"

    revoked = s3.post(
        client, team["developer_token"],
        f"/api/v1/leases/{first['lease']['lease_id']}/revoke",
        {"reason": "owner_pause"}, "hof06-revoke",
    )
    assert revoked.status_code == 200

    before_handoff = s3.deliver(client, team, task, first["attempt"]["id"], "hof06-before")
    assert before_handoff.status_code == 200

    blocked = s3.transition(client, team, task, "block", "awaiting_test", "hof06-block")
    ready = s3.transition(client, team, blocked, "reopen", "blocked", "hof06-reopen")
    worker2, instance2 = s3.spawn_worker(client, team, "hof06-b")
    second = s3.acquire_ok(client, team, ready, worker2, instance2, "hof06-b")
    rows = s3.list_handoffs(client, team["tester_token"], task["id"]).json()["items"]
    assert len(rows) == 1
    assert rows[0]["handoff_reason"] == "manual_revoke"
    assert rows[0]["handoff_reason_detail"] == "owner_pause"

    after_handoff = s3.deliver(client, team, ready, first["attempt"]["id"], "hof06-after", token=1)
    assert after_handoff.status_code == 409
    assert after_handoff.json()["error"]["code"] == "attempt_superseded"
    assert second["lease"]["fencing_token"] == 2


def test_hof11_manual_revoke_resets_running_task(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "hof11")
    worker_id, instance_id = s3.spawn_worker(client, team, "hof11")
    first = s3.acquire_ok(client, team, task, worker_id, instance_id, "hof11-a")
    task = s3.transition(
        client, team, task, "start_execution", "ready", "hof11-run", actor="worker_token"
    )
    previous_version = task["version"]
    revoked = s3.post(
        client, team["developer_token"],
        f"/api/v1/leases/{first['lease']['lease_id']}/revoke",
        {"reason": "owner_pause"}, "hof11-revoke",
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["status"] == "revoked"
    assert revoked.json()["revoked_reason"] == "owner_pause"
    assert s3.sql_one(
        db_url, "SELECT status FROM execution_attempts WHERE id=?",
        (first["attempt"]["id"],),
    ) == "failed"

    refreshed = s3.get_task(client, team["developer_token"], task["id"])
    assert refreshed["lifecycle_status"] == "ready"
    assert refreshed["execution_status"] == "pending"
    assert refreshed["version"] == previous_version + 1

    worker2, instance2 = s3.spawn_worker(client, team, "hof11-b")
    second = s3.acquire_ok(client, team, refreshed, worker2, instance2, "hof11-b")
    assert second["lease"]["fencing_token"] == 2
    rows = s3.list_handoffs(client, team["tester_token"], task["id"]).json()["items"]
    assert len(rows) == 1
    assert rows[0]["handoff_reason"] == "manual_revoke"
    assert rows[0]["handoff_reason_detail"] == "owner_pause"


def test_hof09_new_boot_reclaims_old_instance(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "hof09")
    worker_id, instance_id = s3.spawn_worker(client, team, "hof09")
    first = s3.acquire_ok(client, team, task, worker_id, instance_id, "hof09-a")
    task = s3.transition(client, team, task, "start_execution", "ready", "hof09", actor="worker_token")

    service = s3.service_of(client)
    actor = service.authenticate(team["worker_token"])
    service.register_worker_instance(
        actor, worker_id, boot_id="boot-hof09-second", capabilities=["git"],
        resource_limits={"cpu_percent": 80, "memory_mb": 8192},
        idempotency_key="hof09-second",
    )
    assert s3.sql_one(
        db_url, "SELECT status FROM worker_instances WHERE instance_id=?", (instance_id,)
    ) == "offline"
    assert s3.sql_one(
        db_url, "SELECT revoked_reason FROM execution_leases WHERE lease_id=?",
        (first["lease"]["lease_id"],),
    ) == "new_boot"
    assert s3.sql_one(db_url, "SELECT lifecycle_status FROM tasks WHERE id=?", (task["id"],)) == "ready"


def test_hof10_hof13_non_whitelist_reasons_do_not_reset_task(client, db_url):
    team = h.setup_team(client)
    blocked_task = s3.create_ready_task(client, team, "hof10")
    worker_id, instance_id = s3.spawn_worker(client, team, "hof10")
    lease = s3.acquire_ok(client, team, blocked_task, worker_id, instance_id, "hof10-a")
    blocked_task = s3.transition(
        client, team, blocked_task, "start_execution", "ready", "hof10-run", actor="worker_token"
    )
    version_before = blocked_task["version"]
    blocked = s3.transition(
        client, team, blocked_task, "block", "running", "hof10-block"
    )
    assert blocked["lifecycle_status"] == "blocked"
    assert blocked["version"] == version_before + 1
    assert s3.sql_one(
        db_url, "SELECT revoked_reason FROM execution_leases WHERE lease_id=?",
        (lease["lease"]["lease_id"],),
    ) == "task_transition"

    revised_task = s3.create_ready_task(client, team, "hof13")
    worker2, instance2 = s3.spawn_worker(client, team, "hof13")
    lease2 = s3.acquire_ok(client, team, revised_task, worker2, instance2, "hof13-a")
    revised_task = s3.transition(
        client, team, revised_task, "start_execution", "ready", "hof13-run", actor="worker_token"
    )
    version2 = revised_task["version"]
    revised = h.post_auth(
        client, team["developer_token"], f"/api/v1/tasks/{revised_task['id']}/revisions",
        {
            "expected_revision_no": 1,
            "title": "hof13 v2",
            "goal": "advance revision",
            "acceptance_criteria": [],
            "constraints": [],
        },
        "hof13-rev2",
    )
    assert revised.status_code == 200, revised.text
    assert revised.json()["task"]["current_revision_no"] == 2
    assert revised.json()["task"]["lifecycle_status"] == "running"
    assert revised.json()["task"]["version"] == version2 + 1
    assert s3.sql_one(
        db_url, "SELECT revoked_reason FROM execution_leases WHERE lease_id=?",
        (lease2["lease"]["lease_id"],),
    ) == "revision_superseded"


def test_hof07_handoff_ledger_is_append_only(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "hof07")
    worker_id, instance_id = s3.spawn_worker(client, team, "hof07")
    s3.acquire_ok(client, team, task, worker_id, instance_id, "hof07-a")
    task = s3.transition(client, team, task, "start_execution", "ready", "hof07", actor="worker_token")
    s3.make_stale(db_url, instance_id)
    s3.service_of(client).sweep_state()
    worker2, instance2 = s3.spawn_worker(client, team, "hof07-b")
    refreshed = s3.get_task(client, team["developer_token"], task["id"])
    s3.acquire_ok(client, team, refreshed, worker2, instance2, "hof07-b")
    assert s3.sql_one(db_url, "SELECT count(*) FROM lease_handoffs") == 1
    with pytest.raises(sqlite3.IntegrityError):
        s3.sql_exec(db_url, "UPDATE lease_handoffs SET handoff_reason='new_boot'")
    with pytest.raises(sqlite3.IntegrityError):
        s3.sql_exec(db_url, "DELETE FROM lease_handoffs")


def test_auth01_handoff_read_scope(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "auth01")
    worker_id, instance_id = s3.spawn_worker(client, team, "auth01")
    s3.acquire_ok(client, team, task, worker_id, instance_id, "auth01-a")
    task = s3.transition(client, team, task, "start_execution", "ready", "auth01", actor="worker_token")
    s3.make_stale(db_url, instance_id)
    s3.service_of(client).sweep_state()
    worker2, instance2 = s3.spawn_worker(client, team, "auth01-b")
    refreshed = s3.get_task(client, team["developer_token"], task["id"])
    s3.acquire_ok(client, team, refreshed, worker2, instance2, "auth01-b")
    handoff_id = s3.list_handoffs(client, team["tester_token"], task["id"]).json()["items"][0]["handoff_id"]

    outsider_token, _ = h.create_actor(client, team["governor_token"], "Outsider", "tester")
    denied = s3.list_handoffs(client, outsider_token, task["id"])
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "forbidden"
    hidden = client.get(f"/api/v1/lease-handoffs/{handoff_id}", headers=h.auth(outsider_token))
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "not_found"
    missing = client.get("/api/v1/lease-handoffs/HOF-missing", headers=h.auth(team["tester_token"]))
    assert missing.status_code == 404
    assert client.get(
        f"/api/v1/tasks/{task['id']}/lease-handoffs", headers=h.auth(team["governor_token"])
    ).status_code == 200
    assert client.get(
        "/api/v1/tasks/TASK-missing/execution-handoff-state",
        headers=h.auth(team["developer_token"]),
    ).status_code == 404


def test_int01_intent_idempotency_is_precise(client):
    team = h.setup_team(client)
    body = {
        "project_id": team["project"]["id"],
        "intent_text": "下旨：标题：幂等测试；目标：验证幂等；验收：通过",
    }
    first = s3.post(client, team["developer_token"], "/api/v1/intents", body, "int01-key")
    assert first.status_code == 200
    replay = s3.post(client, team["developer_token"], "/api/v1/intents", body, "int01-key")
    assert replay.status_code == 200
    assert replay.json()["task"]["id"] == first.json()["task"]["id"]
    conflict = s3.post(
        client, team["developer_token"], "/api/v1/intents",
        {**body, "intent_text": "下旨：标题：另一任务；目标：验证幂等；验收：通过"},
        "int01-key",
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
