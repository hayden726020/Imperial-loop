from pathlib import Path

from control_plane.api import create_app
from tests.stage1.asgi_client import SyncASGIClient
from tests.stage1.test_ledger import (
    add_member,
    auth,
    bootstrap,
    create_actor,
    create_project,
    create_task,
)

ROOT = Path(__file__).resolve().parents[2]


def test_test_07_restart_persists_task_revision_event_audit(db_url, monkeypatch):
    monkeypatch.delenv("IMPERIAL_BOOTSTRAP_TOKEN", raising=False)
    first_app = create_app(db_url)
    try:
        first = SyncASGIClient(first_app)
        governor_token, governor = bootstrap(first)
        developer_token, developer = create_actor(first, governor_token, "Developer", "developer")
        project = create_project(first, governor_token, "Restart Project")
        add_member(first, governor_token, project["id"], developer["id"], "developer")
        task = create_task(first, developer_token, project["id"])["task"]
        event_snapshot = first.get(
            f"/api/v1/tasks/{task['id']}/events", headers=auth(developer_token)
        ).json()
        assert event_snapshot
    finally:
        first_app.state.database.dispose()

    second_app = create_app(db_url)
    try:
        second = SyncASGIClient(second_app)
        stored = second.get(f"/api/v1/tasks/{task['id']}", headers=auth(developer_token))
        assert stored.status_code == 200, stored.text
        assert stored.json()["current_revision_no"] == 1
        assert stored.json()["lifecycle_status"] == "draft"

        events = second.get(
            f"/api/v1/tasks/{task['id']}/events", headers=auth(developer_token)
        ).json()
        assert events == event_snapshot

        revisions = second.get(
            f"/api/v1/tasks/{task['id']}/revisions", headers=auth(developer_token)
        ).json()
        assert revisions[0]["revision_no"] == 1

        audit = second.get(
            "/api/v1/audit",
            params={"project_id": project["id"]},
            headers=auth(governor_token),
        )
        assert audit.status_code == 200
        assert audit.json()
        health = second.get("/health").json()
        migration_files = sorted((ROOT / "migrations").glob("*.sql"))
        assert health["migrations"] == len(migration_files)
        assert health["schema_version"] == migration_files[-1].stem
    finally:
        second_app.state.database.dispose()