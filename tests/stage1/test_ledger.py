import uuid

from control_plane.api import create_app
from tests.stage1.asgi_client import SyncASGIClient


def post(client, path, payload, key):
    return client.post(path, json=payload, headers={"Idempotency-Key": key})


def make_project(client, key="project-1", name="Imperial Demo"):
    response = post(client, "/api/v1/projects", {"name": name, "description": "demo"}, key)
    assert response.status_code == 200, response.text
    return response.json()


def make_agent(client, key="agent-1", name="内阁"):
    response = post(
        client,
        "/api/v1/agents",
        {"name": name, "kind": "agent", "role": "cabinet"},
        key,
    )
    assert response.status_code == 200, response.text
    return response.json()


def make_worker(client, key="worker-1", name="worker-a"):
    response = post(
        client,
        "/api/v1/workers",
        {"name": name, "capabilities": ["git"], "resource_limits": {"cpu": 2}},
        key,
    )
    assert response.status_code == 200, response.text
    return response.json()


def make_task(client, project_id, agent_id, key="task-1"):
    response = post(
        client,
        "/api/v1/tasks",
        {
            "project_id": project_id,
            "title": "Persist the ledger",
            "goal": "Create a durable task",
            "priority": "P1",
            "difficulty": "D2",
            "acceptance_criteria": ["restart keeps state"],
            "constraints": ["no model call"],
            "created_by": agent_id,
        },
        key,
    )
    assert response.status_code == 200, response.text
    return response.json()


def transition(client, task, transition_name, expected_status, expected_version, key):
    return post(
        client,
        f"/api/v1/tasks/{task['id']}/transitions",
        {
            "transition": transition_name,
            "expected_lifecycle_status": expected_status,
            "expected_version": expected_version,
            "payload": {},
        },
        key,
    )


def test_p1_a_project_agent_task_are_readable(client):
    project = make_project(client)
    agent = make_agent(client)
    task_body = make_task(client, project["id"], agent["id"])
    task = task_body["task"]

    assert client.get(f"/api/v1/projects/{project['id']}").json()["name"] == "Imperial Demo"
    assert client.get(f"/api/v1/agents/{agent['id']}").json()["role"] == "cabinet"
    stored = client.get(f"/api/v1/tasks/{task['id']}")
    assert stored.status_code == 200
    assert stored.json()["current_revision_no"] == 1
    assert stored.json()["lifecycle_status"] == "draft"


def test_p1_b_stable_task_id_and_idempotent_create(client):
    project = make_project(client)
    agent = make_agent(client)
    first = make_task(client, project["id"], agent["id"], key="same-task")
    second = make_task(client, project["id"], agent["id"], key="same-task")
    third = make_task(client, project["id"], agent["id"], key="other-task")

    task_id = first["task"]["id"]
    assert task_id.startswith("TASK-")
    parsed = uuid.UUID(task_id[5:])
    assert parsed.version == 7
    assert second["task"]["id"] == task_id
    assert third["task"]["id"] != task_id

    missing = client.post(
        "/api/v1/tasks",
        json={
            "project_id": project["id"],
            "title": "No key",
            "goal": "reject",
            "priority": "P2",
            "difficulty": "D1",
            "acceptance_criteria": [],
            "constraints": [],
            "created_by": agent["id"],
        },
    )
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "idempotency_key_required"


def test_p1_c_revision_optimistic_version_protection(client):
    project = make_project(client)
    agent = make_agent(client)
    task = make_task(client, project["id"], agent["id"])["task"]

    first = post(
        client,
        f"/api/v1/tasks/{task['id']}/revisions",
        {
            "expected_revision_no": 1,
            "title": "Revision two",
            "goal": "Add persistence evidence",
            "acceptance_criteria": ["restart"],
            "constraints": [],
            "created_by": agent["id"],
        },
        "revision-1",
    )
    assert first.status_code == 200, first.text
    assert first.json()["task"]["current_revision_no"] == 2

    stale = post(
        client,
        f"/api/v1/tasks/{task['id']}/revisions",
        {
            "expected_revision_no": 1,
            "title": "Stale revision",
            "goal": "Must not overwrite",
            "acceptance_criteria": [],
            "constraints": [],
            "created_by": agent["id"],
        },
        "revision-stale",
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "revision_conflict"


def test_p1_e_worker_heartbeat_is_idempotent(client):
    worker = make_worker(client)
    payload = {"status": "online", "metrics": {"cpu": 0.2}}
    first = post(client, f"/api/v1/workers/{worker['id']}/heartbeats", payload, "beat-1")
    second = post(client, f"/api/v1/workers/{worker['id']}/heartbeats", payload, "beat-1")
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["heartbeat"]["id"] == second.json()["heartbeat"]["id"]

    beats = client.get(f"/api/v1/workers/{worker['id']}/heartbeats")
    assert beats.status_code == 200
    assert len(beats.json()) == 1
    assert client.get(f"/api/v1/workers/{worker['id']}").json()["status"] == "online"


def test_p1_f_execution_attempt_and_status_preconditions(client):
    project = make_project(client)
    agent = make_agent(client)
    worker = make_worker(client)
    task = make_task(client, project["id"], agent["id"])["task"]
    ready = transition(client, task, "ready", "draft", 1, "ready-1")
    assert ready.status_code == 200, ready.text
    task = ready.json()["task"]

    created = post(
        client,
        f"/api/v1/tasks/{task['id']}/attempts",
        {"revision_id": task["current_revision_id"], "worker_id": worker["id"], "agent_id": agent["id"]},
        "attempt-1",
    )
    assert created.status_code == 200, created.text
    attempt = created.json()["attempt"]
    assert attempt["status"] == "pending"

    running = post(
        client,
        f"/api/v1/attempts/{attempt['id']}/transitions",
        {"expected_status": "pending", "status": "running", "evidence": {}},
        "attempt-running",
    )
    assert running.status_code == 200, running.text
    assert running.json()["attempt"]["status"] == "running"

    invalid = post(
        client,
        f"/api/v1/attempts/{attempt['id']}/transitions",
        {"expected_status": "pending", "status": "succeeded", "evidence": {}},
        "attempt-invalid",
    )
    assert invalid.status_code == 409
    assert invalid.json()["error"]["code"] == "invalid_attempt_transition"


def test_p1_g_execution_test_merge_release_are_distinct(client):
    project = make_project(client)
    agent = make_agent(client)
    task = make_task(client, project["id"], agent["id"])["task"]
    version = task["version"]

    steps = [
        ("ready", "draft", "ready"),
        ("start_execution", "ready", "running"),
        ("execution_succeeded", "running", "awaiting_test"),
        ("start_test", "awaiting_test", "testing"),
        ("test_passed", "testing", "test_passed"),
        ("begin_merge", "test_passed", "merge_pending"),
        ("merge", "merge_pending", "merged"),
        ("begin_release", "merged", "release_pending"),
        ("release", "release_pending", "released"),
    ]
    for index, (name, expected, target) in enumerate(steps):
        response = transition(client, task, name, expected, version, f"step-{index}")
        assert response.status_code == 200, response.text
        task = response.json()["task"]
        assert task["lifecycle_status"] == target
        version = task["version"]
        if target == "merged":
            assert task["merge_status"] == "merged"
        if target == "released":
            assert task["release_status"] == "released"

    assert task["execution_status"] == "succeeded"
    assert task["test_status"] == "passed"


def test_p1_h_idempotency_and_state_conflicts(client):
    project = make_project(client)
    agent = make_agent(client)
    task = make_task(client, project["id"], agent["id"], key="task-conflict")

    mismatched = post(
        client,
        "/api/v1/projects",
        {"name": "Another Project", "description": "different"},
        "project-1",
    )
    assert mismatched.status_code == 409
    assert mismatched.json()["error"]["code"] == "idempotency_conflict"

    wrong_version = transition(client, task["task"], "ready", "draft", 99, "ready-wrong-version")
    assert wrong_version.status_code == 409
    assert wrong_version.json()["error"]["code"] == "version_conflict"

    invalid = transition(client, task["task"], "release", "draft", 1, "release-invalid")
    assert invalid.status_code == 409
    assert invalid.json()["error"]["code"] == "invalid_transition"


def test_p1_i_read_contract_for_future_gui(client):
    project = make_project(client)
    agent = make_agent(client)
    task = make_task(client, project["id"], agent["id"])["task"]
    transition(client, task, "ready", "draft", 1, "ready-read")

    events = client.get(f"/api/v1/tasks/{task['id']}/events")
    assert events.status_code == 200
    assert any(item["event_type"] == "task.transition" for item in events.json())

    audit = client.get("/api/v1/audit", params={"object_type": "task", "object_id": task["id"]})
    assert audit.status_code == 200
    assert audit.json()

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["migrations"] >= 1


def test_p1_j_migration_replay_and_health(client, db_url):
    health = client.get("/health").json()
    assert health["schema_version"] == "001_initial"
    assert health["migrations"] == 1

    second_app = create_app(db_url)
    try:
        second_client = SyncASGIClient(second_app)
        second_health = second_client.get("/health").json()
        assert second_health["migrations"] == 1
    finally:
        second_app.state.database.dispose()