import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx

from control_plane.api import create_app


async def run() -> None:
    with tempfile.TemporaryDirectory(prefix="imperial-stage1-api-") as directory:
        db_url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        app = create_app(db_url)
        try:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                health = await client.get("/health")
                assert health.status_code == 200, health.text

                project = await client.post(
                    "/api/v1/projects",
                    json={"name": "ASI Project", "description": ""},
                    headers={"Idempotency-Key": "api-p1"},
                )
                assert project.status_code == 200, project.text
                project_id = project.json()["id"]

                agent = await client.post(
                    "/api/v1/agents",
                    json={"name": "内阁", "kind": "agent", "role": "cabinet"},
                    headers={"Idempotency-Key": "api-a1"},
                )
                assert agent.status_code == 200, agent.text
                agent_id = agent.json()["id"]

                task = await client.post(
                    "/api/v1/tasks",
                    json={
                        "project_id": project_id,
                        "title": "API task",
                        "goal": "Verify routing",
                        "priority": "P1",
                        "difficulty": "D2",
                        "acceptance_criteria": ["read"],
                        "constraints": [],
                        "created_by": agent_id,
                    },
                    headers={"Idempotency-Key": "api-t1"},
                )
                assert task.status_code == 200, task.text
                task_id = task.json()["task"]["id"]

                stored = await client.get(f"/api/v1/tasks/{task_id}")
                assert stored.status_code == 200, stored.text
                assert stored.json()["current_revision_no"] == 1
        finally:
            app.state.database.dispose()
    print("PASS API health/project/agent/task/read")


if __name__ == "__main__":
    asyncio.run(run())