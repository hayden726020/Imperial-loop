import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from control_plane.api import create_app
from tests.stage1.asgi_client import SyncASGIClient


def run() -> None:
    with tempfile.TemporaryDirectory(
        prefix="imperial-stage1-api-", ignore_cleanup_errors=True
    ) as directory:
        db_url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        app = create_app(db_url)
        try:
            client = SyncASGIClient(app)
            health = client.get("/health")
            assert health.status_code == 200, health.text

            boot = client.post("/api/v1/auth/bootstrap", json={"name": "Governor"})
            assert boot.status_code == 200, boot.text
            token = boot.json()["token"]
            headers = {"Authorization": f"Bearer {token}"}

            project = client.post(
                "/api/v1/projects",
                json={"name": "ASI Project", "description": ""},
                headers={**headers, "Idempotency-Key": "api-p1"},
            )
            assert project.status_code == 200, project.text
            project_id = project.json()["id"]

            task = client.post(
                "/api/v1/tasks",
                json={
                    "project_id": project_id,
                    "title": "API task",
                    "goal": "Verify routing",
                    "priority": "P1",
                    "difficulty": "D2",
                    "acceptance_criteria": ["read"],
                    "constraints": [],
                },
                headers={**headers, "Idempotency-Key": "api-t1"},
            )
            assert task.status_code == 200, task.text
            task_id = task.json()["task"]["id"]

            stored = client.get(f"/api/v1/tasks/{task_id}", headers=headers)
            assert stored.status_code == 200, stored.text
            assert stored.json()["current_revision_no"] == 1
        finally:
            app.state.database.dispose()
    print("PASS API auth/project/task/read")


if __name__ == "__main__":
    run()