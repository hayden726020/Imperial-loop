import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

import control_plane.intent as intent_module
from control_plane.intent import classify_intent, extract_candidates, submit_intent
from control_plane.models import (
    AuditEvent,
    IdempotencyKey,
    ProjectMembership,
    Task,
    TaskEvent,
    TaskRevision,
)
from tests.stage1.asgi_client import SyncASGIClient


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def bootstrap(client: SyncASGIClient):
    response = client.post("/api/v1/auth/bootstrap", json={"name": "Governor"})
    assert response.status_code == 200, response.text
    body = response.json()
    return body["token"], body["actor"]


def create_actor(client, token, name, actor_type):
    response = client.post(
        "/api/v1/actors",
        json={"name": name, "actor_type": actor_type},
        headers={**auth(token), "Idempotency-Key": f"actor-{name}"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return body["token"], body["actor"]


def create_project(client, token, name):
    response = client.post(
        "/api/v1/projects",
        json={"name": name, "description": ""},
        headers={**auth(token), "Idempotency-Key": f"project-{name}"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def add_member(client, token, project_id, actor_id, role="developer"):
    response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"actor_id": actor_id, "project_role": role},
        headers={**auth(token), "Idempotency-Key": f"member-{project_id}-{actor_id}"},
    )
    assert response.status_code == 200, response.text


def post_intent(client, token, project_id, text, key=None):
    headers = auth(token)
    if key:
        headers["Idempotency-Key"] = key
    return client.post(
        "/api/v1/intents",
        json={"project_id": project_id, "intent_text": text},
        headers=headers,
    )


def task_count(client, token, project_id):
    response = client.get(f"/api/v1/tasks?project_id={project_id}", headers=auth(token))
    assert response.status_code == 200, response.text
    return len(response.json())


def test_command_is_atomic_with_revision_event_and_audit(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    response = post_intent(
        client,
        token,
        project["id"],
        "下旨：标题：修复登录；目标：修复 500；验收：返回 200",
        "intent-command-1",
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["classification"] == "command"
    assert body["status"] == "created"
    assert body["dispatch"] is False
    assert body["task"]["title"] == "修复登录"
    assert body["revision"]["revision_no"] == 1
    assert body["revision"]["goal"] == "修复 500"
    assert body["revision"]["acceptance_criteria"] == ["返回 200"]
    assert body["revision"]["content_hash"]

    task = client.get(f"/api/v1/tasks/{body['task']['id']}", headers=auth(token)).json()
    assert task["current_revision_no"] == 1
    assert task["current_revision_id"] == body["revision"]["id"]
    events = client.get(
        f"/api/v1/tasks/{body['task']['id']}/events", headers=auth(token)
    ).json()
    created = next(event for event in events if event["event_type"] == "task.created")
    assert created["payload"]["classification_code"] == "intent.command"
    assert created["payload"]["result_code"] == "created"
    audit_response = client.get(
        f"/api/v1/audit?project_id={project['id']}&object_type=task",
        headers=auth(token),
    )
    assert audit_response.status_code == 200
    audit_items = audit_response.json()
    assert any(
        item["action"] == "task.created" and item["object_id"] == body["task"]["id"]
        for item in audit_items
    )


def test_discussion_and_query_do_not_write_tasks(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    discussion = post_intent(client, token, project["id"], "我们讨论一下登录方案")
    assert discussion.status_code == 200
    assert discussion.json()["classification"] == "discussion"
    assert discussion.json()["task"] is None
    assert discussion.json()["status"] == "not_task"
    assert task_count(client, token, project["id"]) == 0

    empty_query = post_intent(client, token, project["id"], "为什么失败")
    assert empty_query.status_code == 200
    assert empty_query.json()["code"] == "answered_empty"
    assert empty_query.json()["read_objects"] == []
    assert task_count(client, token, project["id"]) == 0


def test_query_single_task_and_list(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    created = post_intent(
        client,
        token,
        project["id"],
        "下旨：标题：查询对象；目标：验证；验收：返回 200",
        "intent-command-2",
    ).json()
    task_id = created["task"]["id"]

    detail = post_intent(client, token, project["id"], f"帮我看看 {task_id} 现在到哪了？")
    assert detail.status_code == 200
    body = detail.json()
    assert body["code"] == "answered"
    assert body["read_objects"] == [{"type": "task", "id": task_id}]
    assert body["items"][0]["id"] == task_id
    assert body["items"][0]["revision"]["id"] == created["revision"]["id"]

    listing = post_intent(client, token, project["id"], "查询")
    assert listing.status_code == 200
    assert listing.json()["items"][0]["id"] == task_id


def test_query_invalid_multiple_and_not_found(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    valid = f"TASK-{uuid.uuid4()}"
    invalid = post_intent(client, token, project["id"], f"查询 {valid} 和 ATT-zzzz")
    assert invalid.status_code == 200
    assert invalid.json()["reason_code"] == "invalid_object_id"

    multiple = post_intent(client, token, project["id"], f"查询 {valid} 和 TASK-{uuid.uuid4()}")
    assert multiple.status_code == 200
    assert multiple.json()["reason_code"] == "multiple_object_ids"

    missing = post_intent(client, token, project["id"], "查询 TASK-12345678-1234-1234-1234-123456789abc")
    assert missing.status_code == 404
    body = missing.json()
    assert body == {
        "classification": "query",
        "task": None,
        "revision": None,
        "dispatch": False,
        "read_objects": [],
        "items": [],
        "code": "not_found",
    }


def test_validation_order_and_not_in_slice(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    all_missing = post_intent(client, token, project["id"], "下旨：")
    assert all_missing.status_code == 422
    assert all_missing.json()["reason_code"] == "missing_title"

    goal_missing = post_intent(client, token, project["id"], "下旨：标题：只有标题")
    assert goal_missing.status_code == 422
    assert goal_missing.json()["reason_code"] == "missing_goal"

    acceptance_missing = post_intent(client, token, project["id"], "下旨：标题：只有标题；目标：目标")
    assert acceptance_missing.status_code == 422
    assert acceptance_missing.json()["reason_code"] == "missing_acceptance"

    reserved = post_intent(client, token, project["id"], "派单：交给 Worker")
    assert reserved.status_code == 200
    assert reserved.json()["reason_code"] == "not_in_slice"
    assert task_count(client, token, project["id"]) == 0


def test_idempotency_replay_conflict_and_actor_isolation(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    text = "下旨：标题：幂等任务；目标：验证；验收：返回 200"
    first = post_intent(client, token, project["id"], text, "same-key")
    assert first.status_code == 200
    replay = post_intent(client, token, project["id"], text, "same-key")
    assert replay.json()["task"]["id"] == first.json()["task"]["id"]
    assert task_count(client, token, project["id"]) == 1

    conflict = post_intent(client, token, project["id"], text + "。", "same-key")
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"

    dev1_token, dev1 = create_actor(client, token, "dev-one", "developer")
    dev2_token, dev2 = create_actor(client, token, "dev-two", "developer")
    add_member(client, token, project["id"], dev1["id"])
    add_member(client, token, project["id"], dev2["id"])
    one = post_intent(client, dev1_token, project["id"], "下旨：标题：A；目标：A；验收：A", "actor-key")
    two = post_intent(client, dev2_token, project["id"], "下旨：标题：A；目标：A；验收：A", "actor-key")
    assert one.status_code == 200 and two.status_code == 200
    assert one.json()["task"]["id"] != two.json()["task"]["id"]
    assert task_count(client, token, project["id"]) == 3

    discussion = post_intent(client, dev1_token, project["id"], "讨论一下", "actor-key")
    assert discussion.status_code == 200
    assert discussion.json()["status"] == "not_task"
    assert task_count(client, token, project["id"]) == 3


def test_entry_project_forbidden_and_cross_project_object_404(client):
    token, _ = bootstrap(client)
    project_a = create_project(client, token, "A")
    project_b = create_project(client, token, "B")
    dev_token, dev = create_actor(client, token, "dev-a", "developer")
    add_member(client, token, project_a["id"], dev["id"])
    created_b = post_intent(
        client,
        token,
        project_b["id"],
        "下旨：标题：B；目标：B；验收：B",
        "b-task",
    ).json()

    forbidden = post_intent(client, dev_token, project_b["id"], "查询")
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "forbidden"

    cross = post_intent(client, dev_token, project_a["id"], f"查询 {created_b['task']['id']}")
    assert cross.status_code == 404
    assert cross.json()["code"] == "not_found"
    assert cross.json()["read_objects"] == []


def test_classifier_quotes_mixed_and_queries():
    assert classify_intent("下旨：标题：X；目标：Y；验收：Z").kind == "command"
    assert classify_intent("请开发登录").reason_code == "imperative_not_explicit"
    assert classify_intent("我想创建任务，标题：X").reason_code == "command_not_at_start"
    assert classify_intent("如果我说“下旨：标题：X”，会发生什么？").reason_code == "quoted_or_conditional_command"
    assert classify_intent("下旨：标题：X“").reason_code == "unbalanced_quote"
    assert classify_intent("我们讨论一下派单方案").kind == "discussion"
    assert classify_intent("状态").kind == "discussion"
    assert classify_intent("查询").query_scope == "list"
    assert classify_intent("查询 TASK-12345678-1234-1234-1234-123456789abc").query_scope == "detail"


def test_candidate_extraction_samples():
    valid = "TASK-12345678-1234-1234-1234-123456789abc"
    assert extract_candidates(f"帮我看看 {valid}") == [valid]
    assert extract_candidates(f"查询 {valid}") == [valid]
    assert extract_candidates(f"查询 {valid} 和 ATT-zzzz") == [valid, "ATT-zzzz"]
    assert extract_candidates("state-of-the-art design") == []


def test_permission_loss_prevents_replay(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    dev_token, dev = create_actor(client, token, "dev-loss", "developer")
    add_member(client, token, project["id"], dev["id"])
    text = "下旨：标题：权限；目标：权限；验收：权限"
    first = post_intent(client, dev_token, project["id"], text, "loss-key")
    assert first.status_code == 200, first.text

    with client.app.state.database.session() as session, session.begin():
        session.execute(
            delete(ProjectMembership).where(
                ProjectMembership.project_id == project["id"],
                ProjectMembership.actor_id == dev["id"],
            )
        )

    replay = post_intent(client, dev_token, project["id"], text, "loss-key")
    assert replay.status_code == 403
    assert replay.json()["error"]["code"] == "forbidden"
    assert task_count(client, token, project["id"]) == 1


def test_atomic_rollback_and_non_command_retry(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    text = "下旨：标题：原子；目标：原子；验收：原子"
    first = post_intent(client, token, project["id"], text, "atomic-key")
    assert first.status_code == 200
    task_id = first.json()["task"]["id"]
    before_events = client.get(f"/api/v1/tasks/{task_id}/events", headers=auth(token)).json()

    conflict = post_intent(client, token, project["id"], text + "。", "atomic-key")
    assert conflict.status_code == 409
    after_events = client.get(f"/api/v1/tasks/{task_id}/events", headers=auth(token)).json()
    assert len(after_events) == len(before_events)
    assert task_count(client, token, project["id"]) == 1

    post_intent(client, token, project["id"], "讨论一下原子性", "discuss-key")
    post_intent(client, token, project["id"], "讨论一下原子性", "discuss-key")
    assert task_count(client, token, project["id"]) == 1
    audit = client.get(
        f"/api/v1/audit?project_id={project['id']}&object_type=intent",
        headers=auth(token),
    ).json()
    assert len([item for item in audit if item["action"] == "intent.classified"]) >= 2


def test_concurrent_same_key_replays(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    service = client.app.state.service
    actor = service.authenticate(token)
    text = "下旨：标题：并发；目标：并发；验收：并发"

    def call(_):
        return submit_intent(service, actor, project["id"], text, "concurrent-key")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(call, range(2)))
    assert [status for status, _ in results] == [200, 200]
    ids = {body["task"]["id"] for _, body in results}
    assert len(ids) == 1
    assert task_count(client, token, project["id"]) == 1


def test_old_task_create_entry_still_works(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    response = client.post(
        "/api/v1/tasks",
        json={
            "project_id": project["id"],
            "title": "旧入口",
            "goal": "兼容",
            "priority": "P2",
            "difficulty": "D2",
            "acceptance_criteria": [],
            "constraints": [],
        },
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "old-task"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["task"]["title"] == "旧入口"
    assert response.json()["revision"]["revision_no"] == 1


def test_query_condition_and_please_list_paths(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    conditional = post_intent(client, token, project["id"], "如果我问任务在哪？")
    assert conditional.status_code == 200
    assert conditional.json()["code"] == "answered_empty"
    assert conditional.json()["read_objects"] == []

    listed = post_intent(client, token, project["id"], "请列出任务")
    assert listed.status_code == 200
    assert listed.json()["classification"] == "query"
    assert listed.json()["code"] == "answered_empty"
    assert listed.json()["read_objects"] == []
    assert listed.json()["items"] == []
    assert task_count(client, token, project["id"]) == 0

    plain_list = post_intent(client, token, project["id"], "列出任务")
    assert plain_list.status_code == 200
    assert plain_list.json()["code"] == "answered"


def test_quote_and_mixed_regressions(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    isolated = post_intent(client, token, project["id"], "这是孤立闭引号”")
    assert isolated.status_code == 200
    assert isolated.json()["reason_code"] == "unbalanced_quote"

    complete_with_condition = post_intent(
        client, token, project["id"],
        "下旨：标题：X；目标：Y；验收：Z。如果网络失败怎么办？",
    )
    assert complete_with_condition.status_code == 200
    assert complete_with_condition.json()["reason_code"] == "mixed_intent"

    missing_with_discussion = post_intent(
        client, token, project["id"], "下旨：标题：X。我们讨论一下风险"
    )
    assert missing_with_discussion.status_code == 200
    assert missing_with_discussion.json()["reason_code"] == "mixed_intent"
    assert task_count(client, token, project["id"]) == 0


def test_project_binding_and_revision_single_id(client):
    token, _ = bootstrap(client)
    project_a = create_project(client, token, "A")
    project_b = create_project(client, token, "B")
    dev_token, dev = create_actor(client, token, "both", "developer")
    add_member(client, token, project_a["id"], dev["id"])
    add_member(client, token, project_b["id"], dev["id"])
    created_b = post_intent(
        client, token, project_b["id"], "下旨：标题：B；目标：B；验收：B", "b-key"
    ).json()

    cross = post_intent(client, dev_token, project_a["id"], f"查询 {created_b['task']['id']}")
    assert cross.status_code == 404
    assert cross.json()["code"] == "not_found"

    revision = post_intent(
        client, token, project_a["id"], "查询 REV-12345678-1234-1234-1234-123456789abc"
    )
    assert revision.status_code == 200
    assert revision.json()["reason_code"] == "unsupported_object_id"


def test_real_mid_write_rollback(client, monkeypatch):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    service = client.app.state.service
    actor = service.authenticate(token)

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic mid-write failure")

    monkeypatch.setattr(service, "_task_event", fail)
    with pytest.raises(RuntimeError):
        submit_intent(
            service, actor, project["id"],
            "下旨：标题：回滚；目标：回滚；验收：回滚", "rollback-key",
        )
    assert task_count(client, token, project["id"]) == 0
    with client.app.state.database.session() as session:
        existing = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == f"intent.command:{project['id']}:{actor.actor_id}",
                IdempotencyKey.key == "rollback-key",
            )
        ).scalar_one_or_none()
        assert existing is None


def test_query_quoted_and_nonstart_command_questions(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    inputs = (
        "如果我说『下旨：标题：X』，会发生什么？",
        "我想创建任务？",
    )
    for text in inputs:
        response = post_intent(client, token, project["id"], text)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["classification"] == "query"
        assert body["code"] == "answered_empty"
        assert body["read_objects"] == []
        assert body["task"] is None
        assert body["revision"] is None
        assert task_count(client, token, project["id"]) == 0

    listed = post_intent(client, token, project["id"], "请列出任务")
    assert listed.status_code == 200
    assert listed.json()["classification"] == "query"


def _transition(client, token, task, name, expected, key):
    response = client.post(
        f"/api/v1/tasks/{task['id']}/transitions",
        json={
            "transition": name,
            "expected_lifecycle_status": expected,
            "expected_version": task["version"],
            "payload": {},
        },
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": key},
    )
    assert response.status_code == 200, response.text
    return response.json()["task"]


def _worker_lease(client, governor_token, worker_token, project_id, task):
    worker = client.post(
        "/api/v1/workers",
        json={
            "name": "query-worker",
            "capabilities": ["git"],
            "resource_limits": {
                "cpu_percent": 80, "memory_mb": 8192, "disk_mb": 10240, "slots": 1,
            },
        },
        headers={"Authorization": f"Bearer {worker_token}", "Idempotency-Key": "query-worker"},
    )
    assert worker.status_code == 200, worker.text
    worker_id = worker.json()["id"]
    instance = client.post(
        f"/api/v1/workers/{worker_id}/instances",
        json={
            "worker_id": worker_id,
            "boot_id": "query-boot",
            "capabilities": ["git"],
            "resource_limits": {"cpu_percent": 80, "memory_mb": 8192},
        },
        headers={"Authorization": f"Bearer {worker_token}", "Idempotency-Key": "query-instance"},
    )
    assert instance.status_code == 200, instance.text
    instance_id = instance.json()["instance_id"]
    beat = client.post(
        f"/api/v1/worker-instances/{instance_id}/heartbeats",
        json={"status": "online", "metrics": {"cpu_percent": 1, "memory_mb": 100, "disk_used_mb": 100}},
        headers={"Authorization": f"Bearer {worker_token}", "Idempotency-Key": "query-beat"},
    )
    assert beat.status_code == 200, beat.text
    lease = client.post(
        f"/api/v1/tasks/{task['id']}/leases",
        json={
            "worker_id": worker_id,
            "worker_instance_id": instance_id,
            "revision_id": task["current_revision_id"],
            "ttl_seconds": 300,
        },
        headers={"Authorization": f"Bearer {worker_token}", "Idempotency-Key": "query-lease"},
    )
    assert lease.status_code == 200, lease.text
    return lease.json()


def test_attempt_and_lease_projection_and_project_binding(client):
    token, _ = bootstrap(client)
    project_a = create_project(client, token, "A")
    project_b = create_project(client, token, "B")
    created = post_intent(
        client, token, project_a["id"], "下旨：标题：对象；目标：对象；验收：对象", "obj-task"
    ).json()
    task = _transition(client, token, created["task"], "ready", "draft", "obj-ready")
    worker_token, worker = create_actor(client, token, "query-worker-actor", "worker_service")
    add_member(client, token, project_a["id"], worker["id"], "worker_service")
    objects = _worker_lease(client, token, worker_token, project_a["id"], task)
    attempt = objects["attempt"]
    lease = objects["lease"]

    attempt_query = post_intent(client, token, project_a["id"], f"查询 {attempt['id']}")
    assert attempt_query.status_code == 200
    attempt_body = attempt_query.json()
    assert attempt_body["code"] == "answered"
    assert attempt_body["read_objects"] == [{"type": "attempt", "id": attempt["id"]}]
    assert set(attempt_body["items"][0]) == {
        "id", "task_id", "revision_id", "status", "attempt_no", "started_at", "finished_at",
    }
    assert "evidence" not in attempt_body["items"][0]

    lease_query = post_intent(client, token, project_a["id"], f"查询 {lease['lease_id']}")
    assert lease_query.status_code == 200
    lease_body = lease_query.json()
    assert lease_body["read_objects"] == [{"type": "lease", "id": lease["lease_id"]}]
    assert set(lease_body["items"][0]) == {
        "lease_id", "task_id", "revision_id", "attempt_id", "status",
        "epoch", "acquired_at", "expires_at", "version",
    }

    for object_id in (attempt["id"], lease["lease_id"]):
        cross = post_intent(client, token, project_b["id"], f"查询 {object_id}")
        assert cross.status_code == 404
        assert cross.json() == {
            "classification": "query", "task": None, "revision": None,
            "dispatch": False, "read_objects": [], "items": [], "code": "not_found",
        }
    missing = post_intent(client, token, project_a["id"], "查询 ATT-12345678-1234-1234-1234-123456789abc")
    assert missing.status_code == 404
    assert missing.json()["code"] == "not_found"


def _unique_idempotency_conflict():
    return IntegrityError(
        "INSERT INTO idempotency_keys",
        {},
        sqlite3.IntegrityError(
            "UNIQUE constraint failed: idempotency_keys.scope, idempotency_keys.key"
        ),
    )


def test_classifier_label_boundaries_trailing_sentences_and_quote_mismatch():
    boundary = classify_intent("下旨：标题：边界 目标：说明 验收：一，二")
    assert boundary.kind == "command"
    assert boundary.title == "边界"
    assert boundary.goal == "说明"
    assert boundary.acceptance == ("一", "二")

    quoted = classify_intent('下旨：标题：“目标:X”；目标：Y；验收：Z')
    assert quoted.kind == "command"
    assert quoted.title == "目标:X"

    assert classify_intent("下旨：标题：X；目标：Y；验收：讨论记录完整").kind == "command"
    assert classify_intent("下旨：标题：X 目标：Y 验收：").reason_code == "missing_acceptance"
    assert classify_intent("下旨：标题：X；目标：Y；验收：，，").reason_code == "missing_acceptance"
    assert classify_intent("下旨：标题：X；目标：Y；验收：Z。现在结果如何？").reason_code == "mixed_intent"
    assert classify_intent("这是“外层‘内层”错配").reason_code == "unbalanced_quote"


def test_label_boundary_and_quoted_marker_command(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    response = post_intent(
        client, token, project["id"],
        "下旨：标题：边界 目标：说明 验收：一，二", "label-key",
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["task"]["title"] == "边界"
    assert body["revision"]["goal"] == "说明"
    assert body["revision"]["acceptance_criteria"] == ["一", "二"]

    quoted = post_intent(
        client, token, project["id"],
        '下旨：标题：“目标:X”；目标：Y；验收：Z', "quoted-marker",
    )
    assert quoted.status_code == 200, quoted.text
    assert quoted.json()["task"]["title"] == "目标:X"
    assert task_count(client, token, project["id"]) == 2


def test_full_rollback_after_all_records_staged(client, monkeypatch):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    service = client.app.state.service
    actor = service.authenticate(token)
    original = service._idempotent

    def fail_after_staging(session, scope, key, payload, action):
        original(session, scope, key, payload, action)
        raise RuntimeError("synthetic failure after all records staged")

    monkeypatch.setattr(service, "_idempotent", fail_after_staging)
    with pytest.raises(RuntimeError):
        submit_intent(
            service, actor, project["id"],
            "下旨：标题：五类回滚；目标：五类；验收：五类", "staged-key",
        )

    with client.app.state.database.session() as session:
        tasks = session.execute(
            select(func.count()).select_from(Task).where(Task.project_id == project["id"])
        ).scalar_one()
        revisions = session.execute(select(func.count()).select_from(TaskRevision)).scalar_one()
        events = session.execute(select(func.count()).select_from(TaskEvent)).scalar_one()
        audits = session.execute(
            select(func.count()).select_from(AuditEvent).where(AuditEvent.object_type == "task")
        ).scalar_one()
        key_row = session.execute(
            select(IdempotencyKey).where(
                IdempotencyKey.scope == f"intent.command:{project['id']}:{actor.actor_id}",
                IdempotencyKey.key == "staged-key",
            )
        ).scalar_one_or_none()
    assert (tasks, revisions, events, audits) == (0, 0, 0, 0)
    assert key_row is None


def test_authorization_basis_records_project_role(client):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    dev_token, dev = create_actor(client, token, "basis-dev", "developer")
    add_member(client, token, project["id"], dev["id"])

    dev_created = post_intent(
        client, dev_token, project["id"],
        "下旨：标题：成员；目标：成员；验收：成员", "basis-dev-key",
    ).json()
    governor_created = post_intent(
        client, token, project["id"],
        "下旨：标题：总督；目标：总督；验收：总督", "basis-gov-key",
    ).json()

    audit = client.get(
        f"/api/v1/audit?project_id={project['id']}&object_type=task&limit=500",
        headers=auth(token),
    ).json()
    by_object = {item["object_id"]: item for item in audit if item["action"] == "task.created"}
    assert by_object[dev_created["task"]["id"]]["payload"]["authorization_basis"] == (
        "role:developer;project_role:developer"
    )
    assert by_object[governor_created["task"]["id"]]["payload"]["authorization_basis"] == (
        "role:supreme_governor"
    )


def test_recovery_replays_existing_key_after_conflict(client, monkeypatch):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    dev_token, dev = create_actor(client, token, "recover-dev", "developer")
    add_member(client, token, project["id"], dev["id"])
    real = intent_module._command_create

    def create_then_conflict(*args, **kwargs):
        real(*args, **kwargs)
        raise _unique_idempotency_conflict()

    monkeypatch.setattr(intent_module, "_command_create", create_then_conflict)
    response = post_intent(
        client, dev_token, project["id"],
        "下旨：标题：恢复；目标：恢复；验收：恢复", "recover-key",
    )
    assert response.status_code == 200, response.text
    assert response.json()["task"]["title"] == "恢复"
    assert task_count(client, token, project["id"]) == 1


def test_recovery_rechecks_authorization(client, monkeypatch):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    dev_token, _ = create_actor(client, token, "no-member", "developer")

    def conflict(*args, **kwargs):
        raise _unique_idempotency_conflict()

    monkeypatch.setattr(intent_module, "_command_create", conflict)
    response = post_intent(
        client, dev_token, project["id"],
        "下旨：标题：鉴权；目标：鉴权；验收：鉴权", "recover-key",
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    assert task_count(client, token, project["id"]) == 0


def test_unrelated_integrity_error_is_not_replayed(client, monkeypatch):
    token, _ = bootstrap(client)
    project = create_project(client, token, "S1")
    service = client.app.state.service
    actor = service.authenticate(token)

    def unrelated(*args, **kwargs):
        raise IntegrityError(
            "INSERT INTO tasks",
            {},
            Exception("UNIQUE constraint failed: tasks.id"),
        )

    monkeypatch.setattr(intent_module, "_command_create", unrelated)
    with pytest.raises(IntegrityError):
        submit_intent(
            service, actor, project["id"],
            "下旨：标题：其他；目标：其他；验收：其他", "other-key",
        )
    assert task_count(client, token, project["id"]) == 0
