from control_plane.api import create_app
from tests.stage1.asgi_client import SyncASGIClient


def post(client, path, payload, key):
    return client.post(path, json=payload, headers={"Idempotency-Key": key})


def bootstrap(client):
    project = post(client, "/api/v1/projects", {"name": "Restart Project"}, "p-1").json()
    agent = post(
        client,
        "/api/v1/agents",
        {"name": "吏部", "kind": "agent", "role": "personnel"},
        "a-1",
    ).json()
    task_body = post(
        client,
        "/api/v1/tasks",
        {
            "project_id": project["id"],
            "title": "Restart evidence",
            "goal": "Keep task state after restart",
            "priority": "P1",
            "difficulty": "D2",
            "acceptance_criteria": ["state survives"],
            "constraints": [],
            "created_by": agent["id"],
        },
        "t-1",
    ).json()
    task = task_body["task"]
    ready = post(
        client,
        f"/api/v1/tasks/{task['id']}/transitions",
        {
            "transition": "ready",
            "expected_lifecycle_status": "draft",
            "expected_version": task["version"],
            "payload": {},
        },
        "ready-1",
    )
    assert ready.status_code == 200, ready.text
    return task["id"]


def test_p1_d_restart_keeps_task_and_events(db_url):
    first_app = create_app(db_url)
    try:
        first_client = SyncASGIClient(first_app)
        task_id = bootstrap(first_client)
        before = first_client.get(f"/api/v1/tasks/{task_id}").json()
        events_before = first_client.get(f"/api/v1/tasks/{task_id}/events").json()
        assert before["lifecycle_status"] == "ready"
        assert len(events_before) >= 2
    finally:
        first_app.state.database.dispose()

    second_app = create_app(db_url)
    try:
        second_client = SyncASGIClient(second_app)
        after = second_client.get(f"/api/v1/tasks/{task_id}")
        assert after.status_code == 200
        assert after.json()["lifecycle_status"] == "ready"
        events = second_client.get(f"/api/v1/tasks/{task_id}/events").json()
        assert events == events_before
        assert second_client.get("/health").json()["migrations"] == 1
    finally:
        second_app.state.database.dispose()