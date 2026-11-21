import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
TOKEN = secrets.token_urlsafe(32)
STAGE = "init"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def start_server(db_url: str, port: int):
    env = os.environ.copy()
    env["IMPERIAL_DB_URL"] = db_url
    env["IMPERIAL_BOOTSTRAP_TOKEN"] = TOKEN
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "control_plane.api:create_app",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--log-level",
        "warning",
    ]
    return subprocess.Popen(
        command,
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def wait_health(port: int) -> None:
    url = f"http://127.0.0.1:{port}/health"
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            response = httpx.get(url, timeout=0.5)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise RuntimeError("uvicorn did not become healthy")


def stop_server(process) -> None:
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def run() -> None:
    global STAGE
    with tempfile.TemporaryDirectory(
        prefix="imperial-stage1-http-", ignore_cleanup_errors=True
    ) as directory:
        db_url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        headers = {"Authorization": f"Bearer {TOKEN}"}

        STAGE = "first-start"
        first_port = free_port()
        first = start_server(db_url, first_port)
        try:
            STAGE = "first-http"
            wait_health(first_port)
            base = f"http://127.0.0.1:{first_port}"
            project = httpx.post(
                f"{base}/api/v1/projects",
                json={"name": "HTTP Project", "description": ""},
                headers={**headers, "Idempotency-Key": "http-project"},
                timeout=10,
            )
            assert project.status_code == 200, project.text
            project_id = project.json()["id"]
            task = httpx.post(
                f"{base}/api/v1/tasks",
                json={
                    "project_id": project_id,
                    "title": "HTTP restart task",
                    "goal": "Survive uvicorn restart",
                    "priority": "P1",
                    "difficulty": "D2",
                    "acceptance_criteria": ["restart"],
                    "constraints": [],
                },
                headers={**headers, "Idempotency-Key": "http-task"},
                timeout=10,
            )
            assert task.status_code == 200, task.text
            task_id = task.json()["task"]["id"]
            transition = httpx.post(
                f"{base}/api/v1/tasks/{task_id}/transitions",
                json={
                    "transition": "ready",
                    "expected_lifecycle_status": "draft",
                    "expected_version": task.json()["task"]["version"],
                    "payload": {},
                },
                headers={**headers, "Idempotency-Key": "http-ready"},
                timeout=10,
            )
            assert transition.status_code == 200, transition.text
            before_events = httpx.get(
                f"{base}/api/v1/tasks/{task_id}/events", headers=headers, timeout=10
            ).json()
        finally:
            stop_server(first)

        STAGE = "second-start"
        second_port = free_port()
        second = start_server(db_url, second_port)
        try:
            STAGE = "second-verify"
            wait_health(second_port)
            base = f"http://127.0.0.1:{second_port}"
            stored = httpx.get(
                f"{base}/api/v1/tasks/{task_id}", headers=headers, timeout=10
            )
            assert stored.status_code == 200, stored.text
            assert stored.json()["lifecycle_status"] == "ready"
            events = httpx.get(
                f"{base}/api/v1/tasks/{task_id}/events", headers=headers, timeout=10
            ).json()
            assert events == before_events
            revisions = httpx.get(
                f"{base}/api/v1/tasks/{task_id}/revisions", headers=headers, timeout=10
            ).json()
            assert revisions[0]["revision_no"] == 1
            audit = httpx.get(
                f"{base}/api/v1/audit",
                params={"project_id": project_id},
                headers=headers,
                timeout=10,
            )
            assert audit.status_code == 200
            assert audit.json()
            me = httpx.get(f"{base}/api/v1/auth/me", headers=headers, timeout=10)
            assert me.status_code == 200
            assert me.json()["actor_type"] == "supreme_governor"
        finally:
            stop_server(second)

    print("PASS TEST-07 real uvicorn subprocess restart over HTTP")


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(f"FAIL TEST-07 real uvicorn at stage={STAGE}: {type(exc).__name__}")
        raise SystemExit(1)