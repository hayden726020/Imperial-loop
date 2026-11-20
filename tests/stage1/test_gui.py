import contextlib
import sqlite3
from pathlib import Path

from tests.stage1.asgi_client import SyncASGIClient


def auth(token):
    return {"X-Actor-Token": token}


def test_test_10_gui_static_and_real_api_chain(client, db_url):
    root = client.get("/")
    assert root.status_code == 200
    assert "Imperial" in root.text

    styles = client.get("/assets/styles.css")
    assert styles.status_code == 200
    assert "--gold: #C4A052" in styles.text
    assert "--graphite: #202428" in styles.text
    assert "--porcelain: #F7F7F5" in styles.text
    assert "8px" in styles.text

    script = client.get("/assets/app.js")
    assert script.status_code == 200
    assert "fetch(" in script.text
    assert "innerHTML" not in script.text
    assert "mock" not in script.text.lower()

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["bootstrapped"] is False

    boot = client.post("/api/v1/auth/bootstrap", json={"name": "GUI Governor"})
    assert boot.status_code == 200, boot.text
    token = boot.json()["token"]
    headers = auth(token)

    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["actor_type"] == "supreme_governor"
    assert me.json()["memberships"] == []

    project = client.post(
        "/api/v1/projects",
        json={"name": "GUI Project", "description": ""},
        headers={**headers, "Idempotency-Key": "gui-project"},
    )
    assert project.status_code == 200, project.text
    project_id = project.json()["id"]

    task = client.post(
        "/api/v1/tasks",
        json={
            "project_id": project_id,
            "title": "GUI task",
            "goal": "Drive the real API",
            "priority": "P1",
            "difficulty": "D2",
            "acceptance_criteria": ["gui reads task"],
            "constraints": [],
        },
        headers={**headers, "Idempotency-Key": "gui-task"},
    )
    assert task.status_code == 200, task.text
    task_id = task.json()["task"]["id"]

    listed = client.get("/api/v1/tasks", params={"project_id": project_id}, headers=headers)
    assert listed.status_code == 200
    assert listed.json()[0]["id"] == task_id

    detail = client.get(f"/api/v1/tasks/{task_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["revision"]["revision_no"] == 1

    patched = client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"expected_revision_no": 1, "title": "GUI task v2"},
        headers={**headers, "Idempotency-Key": "gui-patch"},
    )
    assert patched.status_code == 200, patched.text
    task = patched.json()["task"]

    transition = client.post(
        f"/api/v1/tasks/{task_id}/transitions",
        json={
            "transition": "ready",
            "expected_lifecycle_status": "draft",
            "expected_version": task["version"],
            "payload": {},
        },
        headers={**headers, "Idempotency-Key": "gui-ready"},
    )
    assert transition.status_code == 200, transition.text
    assert transition.json()["task"]["lifecycle_status"] == "ready"

    revisions = client.get(f"/api/v1/tasks/{task_id}/revisions", headers=headers)
    assert [item["revision_no"] for item in revisions.json()] == [1, 2]

    events = client.get(f"/api/v1/tasks/{task_id}/events", headers=headers)
    assert any(item["event_type"] == "task.transition" for item in events.json())

    audit = client.get(
        "/api/v1/audit",
        params={"project_id": project_id, "object_id": task_id},
        headers=headers,
    )
    assert audit.status_code == 200
    assert audit.json()

    db_path = Path(db_url.removeprefix("sqlite:///"))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        row = connection.execute(
            "SELECT project_id, created_by, current_revision_no FROM tasks WHERE id=?",
            (task_id,),
        ).fetchone()
        revisions_count = connection.execute(
            "SELECT COUNT(*) FROM task_revisions WHERE task_id=?", (task_id,)
        ).fetchone()[0]
    assert row == (project_id, me.json()["id"], 2)
    assert revisions_count == 2