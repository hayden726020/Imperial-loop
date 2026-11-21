import contextlib
import os
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
TOKEN = secrets.token_urlsafe(32)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def start_server(db_url: str, port: int):
    env = os.environ.copy()
    env["IMPERIAL_DB_URL"] = db_url
    env["IMPERIAL_BOOTSTRAP_TOKEN"] = TOKEN
    return subprocess.Popen(
        [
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
        ],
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
            if httpx.get(url, timeout=0.5).status_code == 200:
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
    browser = shutil.which("msedge") or shutil.which("chrome") or shutil.which("chromium")
    browser_note = "HTTP client only; no headless browser harness detected" if not browser else "HTTP client + browser binary detected (browser automation not used)"
    with tempfile.TemporaryDirectory(
        prefix="imperial-stage1-gui-", ignore_cleanup_errors=True
    ) as directory:
        db_path = Path(directory) / "ledger.db"
        db_url = f"sqlite:///{db_path.as_posix()}"
        headers = {"X-Actor-Token": TOKEN}
        port = free_port()
        process = start_server(db_url, port)
        try:
            wait_health(port)
            base = f"http://127.0.0.1:{port}"
            root = httpx.get(f"{base}/", timeout=10)
            assert root.status_code == 200 and "Imperial" in root.text
            styles = httpx.get(f"{base}/assets/styles.css", timeout=10)
            assert styles.status_code == 200 and "#C4A052" in styles.text
            app_js = httpx.get(f"{base}/assets/app.js", timeout=10)
            assert app_js.status_code == 200 and "fetch(" in app_js.text

            me = httpx.get(f"{base}/api/v1/auth/me", headers=headers, timeout=10)
            assert me.status_code == 200, me.text
            project = httpx.post(
                f"{base}/api/v1/projects",
                json={"name": "GUI E2E", "description": ""},
                headers={**headers, "Idempotency-Key": "gui-e2e-project"},
                timeout=10,
            )
            assert project.status_code == 200, project.text
            project_id = project.json()["id"]
            task = httpx.post(
                f"{base}/api/v1/tasks",
                json={
                    "project_id": project_id,
                    "title": "GUI E2E task",
                    "goal": "Real HTTP GUI path",
                    "priority": "P1",
                    "difficulty": "D2",
                    "acceptance_criteria": ["read"],
                    "constraints": [],
                },
                headers={**headers, "Idempotency-Key": "gui-e2e-task"},
                timeout=10,
            )
            assert task.status_code == 200, task.text
            task_id = task.json()["task"]["id"]
            patched = httpx.patch(
                f"{base}/api/v1/tasks/{task_id}",
                json={"expected_revision_no": 1, "title": "GUI E2E task v2"},
                headers={**headers, "Idempotency-Key": "gui-e2e-patch"},
                timeout=10,
            )
            assert patched.status_code == 200, patched.text
            version = patched.json()["task"]["version"]
            ready = httpx.post(
                f"{base}/api/v1/tasks/{task_id}/transitions",
                json={
                    "transition": "ready",
                    "expected_lifecycle_status": "draft",
                    "expected_version": version,
                    "payload": {},
                },
                headers={**headers, "Idempotency-Key": "gui-e2e-ready"},
                timeout=10,
            )
            assert ready.status_code == 200, ready.text
            assert httpx.get(f"{base}/api/v1/tasks/{task_id}/revisions", headers=headers, timeout=10).status_code == 200
            assert httpx.get(f"{base}/api/v1/tasks/{task_id}/events", headers=headers, timeout=10).status_code == 200
            assert httpx.get(
                f"{base}/api/v1/audit", params={"project_id": project_id}, headers=headers, timeout=10
            ).status_code == 200
        finally:
            stop_server(process)

        with contextlib.closing(sqlite3.connect(db_path)) as connection:
            assert connection.execute(
                "SELECT current_revision_no FROM tasks WHERE id=?", (task_id,)
            ).fetchone()[0] == 2
            assert connection.execute(
                "SELECT COUNT(*) FROM task_revisions WHERE task_id=?", (task_id,)
            ).fetchone()[0] == 2

    print(f"PASS TEST-10 GUI static + real HTTP chain; BROWSER: {browser_note}")


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(f"FAIL TEST-10 GUI E2E: {type(exc).__name__}")
        raise SystemExit(1)