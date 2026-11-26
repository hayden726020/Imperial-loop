import contextlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy.exc import OperationalError

from control_plane.models import TaskRevision
from control_plane.service import LedgerService
from tests.stage1.asgi_client import SyncASGIClient


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def post_auth(client, token, path, payload, key):
    return client.post(
        path,
        json=payload,
        headers={**auth(token), "Idempotency-Key": key},
    )


def bootstrap(client):
    response = client.post("/api/v1/auth/bootstrap", json={"name": "Governor"})
    assert response.status_code == 200, response.text
    return response.json()["token"], response.json()["actor"]


def create_actor(client, token, name, actor_type):
    response = client.post(
        "/api/v1/actors",
        json={"name": name, "actor_type": actor_type},
        headers={**auth(token), "Idempotency-Key": f"actor-{name}"},
    )
    assert response.status_code == 200, response.text
    return response.json()["token"], response.json()["actor"]


def create_project(client, token, name="P0 Project"):
    response = post_auth(client, token, "/api/v1/projects", {"name": name, "description": ""}, f"project-{name}")
    assert response.status_code == 200, response.text
    return response.json()


def add_member(client, token, project_id, actor_id, role):
    response = post_auth(
        client,
        token,
        f"/api/v1/projects/{project_id}/members",
        {"actor_id": actor_id, "project_role": role},
        f"member-{actor_id}-{project_id}",
    )
    assert response.status_code == 200, response.text


def create_task(client, token, project_id, key="task-1", title="P0 task"):
    response = post_auth(
        client,
        token,
        "/api/v1/tasks",
        {
            "project_id": project_id,
            "title": title,
            "goal": "Persist and transition",
            "priority": "P1",
            "difficulty": "D2",
            "acceptance_criteria": ["state survives"],
            "constraints": [],
        },
        key,
    )
    assert response.status_code == 200, response.text
    return response.json()


def transition(client, token, task, name, expected, key):
    response = post_auth(
        client,
        token,
        f"/api/v1/tasks/{task['id']}/transitions",
        {
            "transition": name,
            "expected_lifecycle_status": expected,
            "expected_version": task["version"],
            "payload": {},
        },
        key,
    )
    assert response.status_code == 200, response.text
    return response.json()["task"]


def execution_lease(client, team, task, project_id, key_prefix):
    worker = post_auth(
        client,
        team["worker_token"],
        "/api/v1/workers",
        {
            "name": f"exec-worker-{key_prefix}-{project_id}",
            "capabilities": ["git"],
            "resource_limits": {"cpu_percent": 80, "memory_mb": 8192, "disk_mb": 10240, "slots": 1},
        },
        f"{key_prefix}-worker",
    )
    assert worker.status_code == 200, worker.text
    worker_id = worker.json()["id"]
    instance = post_auth(
        client,
        team["worker_token"],
        f"/api/v1/workers/{worker_id}/instances",
        {
            "worker_id": worker_id,
            "boot_id": f"boot-{key_prefix}-{project_id}",
            "capabilities": ["git"],
            "resource_limits": {"cpu_percent": 80, "memory_mb": 8192},
        },
        f"{key_prefix}-instance",
    )
    assert instance.status_code == 200, instance.text
    beat = post_auth(client, team["worker_token"],
        f"/api/v1/worker-instances/{instance.json()['instance_id']}/heartbeats",
        {"status": "online", "metrics": {"cpu_percent": 1, "memory_mb": 100, "disk_used_mb": 100}},
        f"{key_prefix}-beat")
    assert beat.status_code == 200, beat.text
    lease = post_auth(
        client,
        team["worker_token"],
        f"/api/v1/tasks/{task['id']}/leases",
        {
            "worker_id": worker_id,
            "worker_instance_id": instance.json()["instance_id"],
            "revision_id": task["current_revision_id"],
            "ttl_seconds": 300,
        },
        f"{key_prefix}-lease",
    )
    assert lease.status_code == 200, lease.text
    return lease.json()


FORMAL_BASE_SHA = "a" * 40
FORMAL_HEAD_SHA = "b" * 40
FORMAL_MERGE_SHA = "c" * 40


def formal_merge_evidence(client, team, task, attempt_id, key_prefix):
    task = transition(client, team["tester_token"], task, "start_test", "awaiting_test", f"{key_prefix}-test")
    delivery = post_auth(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{task['id']}/git-deliveries",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": attempt_id,
            "base_sha": FORMAL_BASE_SHA,
            "head_sha": FORMAL_HEAD_SHA,
            "branch_name": "feat/stage1-lifecycle",
            "worktree_ref": ".runtime/worktrees/stage1-lifecycle",
            "changed_files": ["control_plane/service.py"],
            "diff_summary": "stage1 lifecycle formal merge evidence",
        },
        f"{key_prefix}-delivery",
    )
    assert delivery.status_code == 200, delivery.text
    reviewed = post_auth(
        client,
        team["tester_token"],
        f"/api/v1/tasks/{task['id']}/acceptance-reviews",
        {
            "revision_id": task["current_revision_id"],
            "revision_no": task["current_revision_no"],
            "attempt_id": attempt_id,
            "base_sha": FORMAL_BASE_SHA,
            "head_sha": FORMAL_HEAD_SHA,
            "branch_name": "feat/stage1-lifecycle",
            "verdict": "passed",
            "commands": [
                {
                    "command": "python -m pytest tests/stage1 -q",
                    "working_dir": ".",
                    "exit_code": 0,
                    "output_summary": "stage1 lifecycle probe passed",
                    "env_summary": "Python 3.14 / temp SQLite",
                    "started_at": "2026-11-25T00:00:00+00:00",
                    "finished_at": "2026-11-25T00:01:00+00:00",
                }
            ],
            "failure_reason": "",
        },
        f"{key_prefix}-review",
    )
    assert reviewed.status_code == 200, reviewed.text
    merged = post_auth(
        client,
        team["agent_token"],
        f"/api/v1/tasks/{task['id']}/merge-records",
        {
            "expected_revision_no": task["current_revision_no"],
            "delivery_id": delivery.json()["delivery"]["delivery_id"],
            "merge_level": "M1",
            "target_branch": "main",
            "expected_base_sha": FORMAL_BASE_SHA,
            "head_sha": FORMAL_HEAD_SHA,
            "merge_sha": FORMAL_MERGE_SHA,
            "xingbu_review_ref": reviewed.json()["review"]["review_id"],
            "xingbu_verdict": "passed",
            "ci_check_summary": "stage1 checks and lifecycle probe passed",
        },
        f"{key_prefix}-merge",
    )
    assert merged.status_code == 200, merged.text
    return reviewed.json()["task"]


def setup_team(client):
    governor_token, governor = bootstrap(client)
    developer_token, developer = create_actor(client, governor_token, "Developer", "developer")
    tester_token, tester = create_actor(client, governor_token, "Tester", "tester")
    agent_token, agent = create_actor(client, governor_token, "Agent", "agent_service")
    worker_token, worker = create_actor(client, governor_token, "Worker", "worker_service")
    project = create_project(client, governor_token)
    other_project = create_project(client, governor_token, "Other Project")
    for actor, _ in [
        (developer, developer_token),
        (tester, tester_token),
        (agent, agent_token),
        (worker, worker_token),
    ]:
        add_member(client, governor_token, project["id"], actor["id"], actor["actor_type"])
    return {
        "governor_token": governor_token,
        "governor": governor,
        "developer_token": developer_token,
        "developer": developer,
        "tester_token": tester_token,
        "tester": tester,
        "agent_token": agent_token,
        "agent": agent,
        "worker_token": worker_token,
        "worker": worker,
        "project": project,
        "other_project": other_project,
    }


def test_test_01_task_creation_and_sqlite_persistence(client, db_url):
    team = setup_team(client)
    created = create_task(client, team["developer_token"], team["project"]["id"])
    task = created["task"]
    assert task["project_id"] == team["project"]["id"]
    assert task["created_by"] == team["developer"]["id"]
    assert task["current_revision_no"] == 1

    db_path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        row = connection.execute(
            "SELECT project_id, created_by, current_revision_no FROM tasks WHERE id=?",
            (task["id"],),
        ).fetchone()
    assert row == (team["project"]["id"], team["developer"]["id"], 1)


def test_test_02_task_version_increment_and_history(client):
    team = setup_team(client)
    task = create_task(client, team["developer_token"], team["project"]["id"])["task"]

    patched = client.patch(
        f"/api/v1/tasks/{task['id']}",
        json={"expected_revision_no": 1, "title": "Task v2", "goal": "Goal v2"},
        headers={**auth(team["developer_token"]), "Idempotency-Key": "patch-1"},
    )
    assert patched.status_code == 200, patched.text
    task = patched.json()["task"]
    assert task["title"] == "Task v2"
    assert task["current_revision_no"] == 2

    revision = post_auth(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{task['id']}/revisions",
        {
            "expected_revision_no": 2,
            "title": "Task v3",
            "goal": "Goal v3",
            "acceptance_criteria": [],
            "constraints": [],
        },
        "revision-3",
    )
    assert revision.status_code == 200, revision.text
    assert revision.json()["task"]["current_revision_no"] == 3

    history = client.get(f"/api/v1/tasks/{task['id']}/revisions", headers=auth(team["developer_token"]))
    assert history.status_code == 200
    assert [item["revision_no"] for item in history.json()] == [1, 2, 3]
    assert history.json()[2]["title"] == "Task v3"


def test_test_03_stale_and_concurrent_revision_protection(client):
    team = setup_team(client)
    task = create_task(client, team["developer_token"], team["project"]["id"])["task"]

    stale = client.patch(
        f"/api/v1/tasks/{task['id']}",
        json={"expected_revision_no": 99, "title": "stale"},
        headers={**auth(team["developer_token"]), "Idempotency-Key": "stale"},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "revision_conflict"

    app = client.app

    def concurrent(index):
        worker_client = SyncASGIClient(app)
        response = worker_client.patch(
            f"/api/v1/tasks/{task['id']}",
            json={"expected_revision_no": 1, "title": f"Concurrent {index}"},
            headers={**auth(team["developer_token"]), "Idempotency-Key": f"concurrent-{index}"},
        )
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(concurrent, range(5)))
    assert sum(1 for status, _ in results if status == 200) == 1, results
    assert sum(1 for status, _ in results if status == 409) == 4, results
    current = client.get(f"/api/v1/tasks/{task['id']}", headers=auth(team["developer_token"]))
    assert current.json()["current_revision_no"] == 2


def test_test_04_idempotency(client):
    team = setup_team(client)
    first = create_task(client, team["developer_token"], team["project"]["id"], key="same")
    second = create_task(client, team["developer_token"], team["project"]["id"], key="same")
    assert first["task"]["id"] == second["task"]["id"]

    mismatch = post_auth(
        client,
        team["developer_token"],
        "/api/v1/tasks",
        {
            "project_id": team["project"]["id"],
            "title": "Different",
            "goal": "Different",
            "priority": "P1",
            "difficulty": "D2",
            "acceptance_criteria": [],
            "constraints": [],
        },
        "same",
    )
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "idempotency_conflict"

    missing = client.post(
        "/api/v1/tasks",
        json={
            "project_id": team["project"]["id"],
            "title": "No key",
            "goal": "No key",
            "priority": "P2",
            "difficulty": "D1",
            "acceptance_criteria": [],
            "constraints": [],
        },
        headers=auth(team["developer_token"]),
    )
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "idempotency_key_required"


def test_test_05_authentication_rbac_and_project_isolation(client):
    team = setup_team(client)
    task = create_task(client, team["developer_token"], team["project"]["id"])["task"]

    assert client.get("/api/v1/tasks").status_code == 401

    tester_create = post_auth(
        client,
        team["tester_token"],
        "/api/v1/tasks",
        {
            "project_id": team["project"]["id"],
            "title": "Tester task",
            "goal": "No",
            "acceptance_criteria": [],
            "constraints": [],
        },
        "tester-task",
    )
    assert tester_create.status_code == 403

    tester_merge = post_auth(
        client,
        team["tester_token"],
        f"/api/v1/tasks/{task['id']}/transitions",
        {
            "transition": "merge",
            "expected_lifecycle_status": "draft",
            "expected_version": task["version"],
            "payload": {},
        },
        "tester-merge",
    )
    assert tester_merge.status_code == 403

    assert client.get(
        f"/api/v1/projects/{team['other_project']['id']}",
        headers=auth(team["developer_token"]),
    ).status_code == 403

    audit = client.get(
        "/api/v1/audit",
        params={"object_type": "auth"},
        headers=auth(team["governor_token"]),
    )
    assert audit.status_code == 200
    assert any(item["action"] == "auth.forbidden" and item["actor_id"] == team["tester"]["id"] for item in audit.json())


def test_test_05_project_role_and_auth_order(client):
    team = setup_team(client)
    create_task(client, team["developer_token"], team["project"]["id"], key="auth-order")

    forbidden_same_key = post_auth(
        client,
        team["tester_token"],
        "/api/v1/tasks",
        {
            "project_id": team["project"]["id"],
            "title": "Same key must not leak",
            "goal": "must be forbidden before idempotency",
            "priority": "P2",
            "difficulty": "D2",
            "acceptance_criteria": [],
            "constraints": [],
        },
        "auth-order",
    )
    assert forbidden_same_key.status_code == 403, forbidden_same_key.text

    invalid_role = post_auth(
        client,
        team["governor_token"],
        f"/api/v1/projects/{team['project']['id']}/members",
        {"actor_id": team["developer"]["id"], "project_role": "owner"},
        "invalid-role",
    )
    assert invalid_role.status_code == 422
    assert invalid_role.json()["error"]["code"] == "invalid_project_role"

    role_project = create_project(client, team["governor_token"], "Role Project")
    add_member(client, team["governor_token"], role_project["id"], team["developer"]["id"], "tester")
    add_member(client, team["governor_token"], role_project["id"], team["agent"]["id"], "agent_service")
    add_member(client, team["governor_token"], role_project["id"], team["worker"]["id"], "worker_service")
    role_task = create_task(client, team["governor_token"], role_project["id"], "role-task", "Role task")["task"]
    role_task = transition(client, team["governor_token"], role_task, "ready", "draft", "role-ready")
    execution_lease(client, team, role_task, role_project["id"], "role")
    role_task = transition(client, team["worker_token"], role_task, "start_execution", "ready", "role-run")
    role_task = transition(client, team["worker_token"], role_task, "execution_succeeded", "running", "role-done")

    assert post_auth(
        client,
        team["developer_token"],
        "/api/v1/tasks",
        {
            "project_id": role_project["id"],
            "title": "No elevation",
            "goal": "developer joined as tester",
            "priority": "P2",
            "difficulty": "D2",
            "acceptance_criteria": [],
            "constraints": [],
        },
        "role-create",
    ).status_code == 403
    role_test = post_auth(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{role_task['id']}/transitions",
        {
            "transition": "start_test",
            "expected_lifecycle_status": "awaiting_test",
            "expected_version": role_task["version"],
            "payload": {},
        },
        "role-test",
    )
    assert role_test.status_code == 200, role_test.text

    me = client.get("/api/v1/auth/me", headers=auth(team["developer_token"]))
    assert me.status_code == 200
    assert any(
        item["project_id"] == role_project["id"] and item["project_role"] == "tester"
        for item in me.json()["memberships"]
    )

    role_project2 = create_project(client, team["governor_token"], "Role Project 2")
    add_member(client, team["governor_token"], role_project2["id"], team["tester"]["id"], "developer")
    add_member(client, team["governor_token"], role_project2["id"], team["agent"]["id"], "agent_service")
    add_member(client, team["governor_token"], role_project2["id"], team["worker"]["id"], "worker_service")
    role_task2 = create_task(client, team["governor_token"], role_project2["id"], "role-task-2", "Role task 2")["task"]
    role_task2 = transition(client, team["governor_token"], role_task2, "ready", "draft", "role2-ready")
    execution_lease(client, team, role_task2, role_project2["id"], "role2")
    role_task2 = transition(client, team["worker_token"], role_task2, "start_execution", "ready", "role2-run")
    role_task2 = transition(client, team["worker_token"], role_task2, "execution_succeeded", "running", "role2-done")
    assert post_auth(
        client,
        team["tester_token"],
        "/api/v1/tasks",
        {
            "project_id": role_project2["id"],
            "title": "Tester must not elevate",
            "goal": "no developer capability",
            "priority": "P2",
            "difficulty": "D2",
            "acceptance_criteria": [],
            "constraints": [],
        },
        "tester-create-2",
    ).status_code == 403
    role_test2 = post_auth(
        client,
        team["tester_token"],
        f"/api/v1/tasks/{role_task2['id']}/transitions",
        {
            "transition": "start_test",
            "expected_lifecycle_status": "awaiting_test",
            "expected_version": role_task2["version"],
            "payload": {},
        },
        "role2-test",
    )
    assert role_test2.status_code == 200, role_test2.text


def test_test_05_attempt_concurrency(client):
    team = setup_team(client)
    worker = post_auth(
        client,
        team["worker_token"],
        "/api/v1/workers",
        {"name": "attempt-worker", "capabilities": ["git"], "resource_limits": {"cpu_percent": 80, "memory_mb": 8192, "disk_mb": 10240, "slots": 1}},
        "attempt-worker",
    ).json()
    created = create_task(client, team["developer_token"], team["project"]["id"], "attempt-concurrency-task")
    task = transition(client, team["developer_token"], created["task"], "ready", "draft", "attempt-ready")
    instance = post_auth(
        client,
        team["worker_token"],
        f"/api/v1/workers/{worker['id']}/instances",
        {
            "worker_id": worker["id"],
            "boot_id": "attempt-boot",
            "capabilities": ["git"],
            "resource_limits": {"cpu_percent": 80},
        },
        "attempt-instance",
    )
    assert instance.status_code == 200, instance.text
    instance_id = instance.json()["instance_id"]
    beat = post_auth(client, team["worker_token"],
        f"/api/v1/worker-instances/{instance_id}/heartbeats",
        {"status": "online", "metrics": {"cpu_percent": 1, "memory_mb": 100, "disk_used_mb": 100}},
        "attempt-initial-beat")
    assert beat.status_code == 200, beat.text
    lease = post_auth(
        client,
        team["worker_token"],
        f"/api/v1/tasks/{task['id']}/leases",
        {
            "worker_id": worker["id"],
            "worker_instance_id": instance_id,
            "revision_id": task["current_revision_id"],
            "ttl_seconds": 30,
        },
        "attempt-lease",
    )
    assert lease.status_code == 200, lease.text
    attempt = lease.json()["attempt"]
    lease_row = lease.json()["lease"]

    legacy = post_auth(
        client,
        team["agent_token"],
        f"/api/v1/tasks/{task['id']}/attempts",
        {
            "revision_id": task["current_revision_id"],
            "worker_id": worker["id"],
            "lease_id": "attempt-lease",
        },
        "attempt-legacy",
    )
    assert legacy.status_code == 409
    assert legacy.json()["error"]["code"] == "lease_required"

    app = client.app

    def concurrent(index):
        worker_client = SyncASGIClient(app)
        response = worker_client.post(
            f"/api/v1/attempts/{attempt['id']}/transitions",
            json={"expected_status": "pending", "status": "running", "evidence": {}},
            headers={
                **auth(team["worker_token"]),
                "Idempotency-Key": f"attempt-concurrent-{index}",
                "X-Lease-Id": lease_row["lease_id"],
                "X-Lease-Epoch": str(lease_row["epoch"]),
            },
        )
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(concurrent, range(5)))
    assert sum(1 for status, _ in results if status == 200) == 1, results
    assert sum(1 for status, _ in results if status == 409) == 4, results
    stored = client.get(f"/api/v1/attempts/{attempt['id']}", headers=auth(team["agent_token"]))
    assert stored.status_code == 200
    assert stored.json()["status"] == "running"


def test_test_06_six_state_lifecycle_and_illegal_transitions(client):
    team = setup_team(client)
    task = create_task(client, team["developer_token"], team["project"]["id"])["task"]
    task = transition(client, team["developer_token"], task, "ready", "draft", "s1")
    lease = execution_lease(client, team, task, team["project"]["id"], "six")
    task = transition(client, team["worker_token"], task, "start_execution", "ready", "s2")
    task = transition(client, team["worker_token"], task, "execution_succeeded", "running", "s3")
    task = formal_merge_evidence(client, team, task, lease["attempt"]["id"], "s4")
    task = transition(client, team["developer_token"], task, "begin_merge", "test_passed", "s6")
    task = transition(client, team["developer_token"], task, "merge", "merge_pending", "s7")
    task = transition(client, team["developer_token"], task, "begin_build", "merged", "s8")
    task = transition(client, team["developer_token"], task, "build_succeeded", "build_pending", "s9")
    task = transition(client, team["developer_token"], task, "begin_release", "built", "s10")
    task = transition(client, team["developer_token"], task, "release", "release_pending", "s11")
    task = transition(client, team["tester_token"], task, "begin_acceptance", "released", "s12")
    task = transition(client, team["tester_token"], task, "user_accepted", "awaiting_acceptance", "s13")

    assert task["execution_status"] == "succeeded"
    assert task["test_status"] == "passed"
    assert task["merge_status"] == "merged"
    assert task["build_status"] == "succeeded"
    assert task["release_status"] == "released"
    assert task["acceptance_status"] == "accepted"

    illegal = create_task(client, team["developer_token"], team["project"]["id"], "illegal", "Illegal")
    response = post_auth(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{illegal['task']['id']}/transitions",
        {
            "transition": "merge",
            "expected_lifecycle_status": "draft",
            "expected_version": illegal["task"]["version"],
            "payload": {},
        },
        "illegal-merge",
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_transition"

    failed = create_task(client, team["developer_token"], team["project"]["id"], "reopen-api", "Reopen")
    failed = transition(client, team["developer_token"], failed["task"], "ready", "draft", "reopen-ready")
    execution_lease(client, team, failed, team["project"]["id"], "reopen")
    failed = transition(client, team["worker_token"], failed, "start_execution", "ready", "reopen-run")
    failed = transition(client, team["worker_token"], failed, "execution_failed", "running", "reopen-fail")
    assert failed["execution_status"] == "failed"
    failed = transition(client, team["developer_token"], failed, "reopen", "failed", "reopen")
    assert failed["lifecycle_status"] == "ready"
    assert failed["execution_status"] == "pending"
    assert failed["test_status"] == "pending"
    assert failed["build_status"] == "not_applicable"
    assert failed["acceptance_status"] == "pending"

    ready = create_task(client, team["developer_token"], team["project"]["id"], "ready-illegal", "Ready illegal")["task"]
    ready = transition(client, team["developer_token"], ready, "ready", "draft", "ready-illegal-ready")
    for name, key in [("begin_release", "ready-release"), ("begin_acceptance", "ready-accept")]:
        bad = post_auth(
            client,
            team["developer_token"],
            f"/api/v1/tasks/{ready['id']}/transitions",
            {
                "transition": name,
                "expected_lifecycle_status": "ready",
                "expected_version": ready["version"],
                "payload": {},
            },
            key,
        )
        assert bad.status_code == 409
        assert bad.json()["error"]["code"] == "invalid_transition"

    merged = create_task(client, team["developer_token"], team["project"]["id"], "merged-illegal", "Merged illegal")["task"]
    merged = transition(client, team["developer_token"], merged, "ready", "draft", "m1")
    lease = execution_lease(client, team, merged, team["project"]["id"], "merged")
    merged = transition(client, team["worker_token"], merged, "start_execution", "ready", "m2")
    merged = transition(client, team["worker_token"], merged, "execution_succeeded", "running", "m3")
    merged = formal_merge_evidence(client, team, merged, lease["attempt"]["id"], "m4")
    for name, expected, key, token in [
        ("begin_merge", "test_passed", "m6", team["developer_token"]),
        ("merge", "merge_pending", "m7", team["developer_token"]),
    ]:
        merged = transition(client, token, merged, name, expected, key)
    bad = post_auth(
        client,
        team["developer_token"],
        f"/api/v1/tasks/{merged['id']}/transitions",
        {
            "transition": "begin_release",
            "expected_lifecycle_status": "merged",
            "expected_version": merged["version"],
            "payload": {},
        },
        "merged-release",
    )
    assert bad.status_code == 409
    assert bad.json()["error"]["code"] == "invalid_transition"

    built = merged
    built = transition(client, team["developer_token"], built, "begin_build", "merged", "b1")
    built = transition(client, team["developer_token"], built, "build_succeeded", "build_pending", "b2")
    bad = post_auth(
        client,
        team["tester_token"],
        f"/api/v1/tasks/{built['id']}/transitions",
        {
            "transition": "begin_acceptance",
            "expected_lifecycle_status": "built",
            "expected_version": built["version"],
            "payload": {},
        },
        "built-accept",
    )
    assert bad.status_code == 409
    assert bad.json()["error"]["code"] == "invalid_transition"


def test_test_08_event_and_audit_consistency(client):
    team = setup_team(client)
    task = create_task(client, team["developer_token"], team["project"]["id"])["task"]
    task = transition(client, team["developer_token"], task, "ready", "draft", "e1")
    execution_lease(client, team, task, team["project"]["id"], "events")
    task = transition(client, team["worker_token"], task, "start_execution", "ready", "e2")
    task = transition(client, team["worker_token"], task, "execution_succeeded", "running", "e3")

    stored = client.get(f"/api/v1/tasks/{task['id']}", headers=auth(team["developer_token"]))
    assert stored.status_code == 200
    assert stored.json()["current_revision_no"] == 1
    assert stored.json()["revision"]["revision_no"] == 1

    events = client.get(f"/api/v1/tasks/{task['id']}/events", headers=auth(team["developer_token"]))
    assert events.status_code == 200
    assert any(item["event_type"] == "task.transition" for item in events.json())

    audit = client.get(
        "/api/v1/audit",
        params={"project_id": team["project"]["id"]},
        headers=auth(team["developer_token"]),
    )
    assert audit.status_code == 200
    assert any(item["action"] == "task.transition" for item in audit.json())


def test_test_09_errors_and_not_found(client, monkeypatch):
    team = setup_team(client)
    missing = client.get("/api/v1/tasks/TASK-missing", headers=auth(team["developer_token"]))
    assert missing.status_code == 404

    invalid = client.post(
        "/api/v1/tasks",
        json={"project_id": team["project"]["id"], "title": ""},
        headers={**auth(team["developer_token"]), "Idempotency-Key": "invalid"},
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"

    task = create_task(client, team["developer_token"], team["project"]["id"])["task"]

    def failing_new_revision(self, session, actor, task_row, **kwargs):
        session.add(
            TaskRevision(
                id="REV-simulated-failure",
                task_id=task_row.id,
                revision_no=99,
                title="failure",
                goal="failure",
                constraints=[],
                acceptance_criteria=[],
                created_by=actor.actor_id,
                created_at="2026-11-21T00:00:00+00:00",
                content_hash="simulated",
            )
        )
        session.flush()
        raise OperationalError("INSERT", {}, Exception("simulated database failure"))

    monkeypatch.setattr(LedgerService, "_new_revision", failing_new_revision)
    response = client.patch(
        f"/api/v1/tasks/{task['id']}",
        json={"expected_revision_no": 1, "title": "Must roll back"},
        headers={**auth(team["developer_token"]), "Idempotency-Key": "db-failure"},
    )
    assert response.status_code == 500, response.text
    assert response.json()["error"]["code"] == "internal_error"
    assert "Traceback" not in response.text
    assert "E:\\" not in response.text
    assert "C:\\" not in response.text

    history = client.get(
        f"/api/v1/tasks/{task['id']}/revisions",
        headers=auth(team["developer_token"]),
    )
    assert [item["revision_no"] for item in history.json()] == [1]
    stored = client.get(f"/api/v1/tasks/{task['id']}", headers=auth(team["developer_token"]))
    assert stored.json()["current_revision_no"] == 1
