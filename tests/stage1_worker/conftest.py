import socket
import tempfile
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

from control_plane.api import create_app
from control_plane.worker import WorkerClient, WorkerDaemon


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ServerHandle:
    def __init__(self, app, port: int):
        self.app = app
        self.port = port
        self.config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            lifespan="off",
        )
        self.server = uvicorn.Server(self.config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self):
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started and time.time() < deadline:
            if not self.thread.is_alive():
                raise RuntimeError("uvicorn server thread exited during startup")
            time.sleep(0.02)
        if not self.server.started:
            raise RuntimeError("uvicorn server did not start in time")
        return self

    def __exit__(self, *exc):
        self.server.should_exit = True
        self.thread.join(timeout=10)
        self.app.state.database.dispose()


class Api:
    def __init__(self, base_url: str):
        self.base_url = base_url
        self.client = httpx.Client(base_url=base_url, timeout=10.0)

    def request(self, method, path, *, token=None, body=None, key=None, headers=None):
        merged = dict(headers or {})
        if token:
            merged["Authorization"] = f"Bearer {token}"
        if key:
            merged["Idempotency-Key"] = key
        return self.client.request(method, path, json=body, headers=merged)

    def get(self, path, **kwargs):
        return self.request("GET", path, **kwargs)

    def post(self, path, **kwargs):
        return self.request("POST", path, **kwargs)

    def close(self):
        self.client.close()


class Stage1WorkerEnv:
    def __init__(self, base_url: str, db_url: str):
        self.base_url = base_url
        self.db_url = db_url
        self.api = Api(base_url)
        self.governor_token = ""
        self.governor_id = ""
        self.service_token = ""
        self.service_id = ""
        self.project_id = ""
        self.worker_id = ""
        self.instance_id = ""
        self.task_id = ""
        self.revision_id = ""

    def setup(self):
        response = self.api.post(
            "/api/v1/auth/bootstrap",
            body={"name": "test-governor"},
            key="bootstrap-1",
        )
        assert response.status_code == 200, response.text
        self.governor_token = response.json()["token"]
        self.governor_id = response.json()["actor"]["id"]

        response = self.api.post(
            "/api/v1/actors",
            token=self.governor_token,
            body={"name": "worker-service", "actor_type": "worker_service"},
            key="actor-1",
        )
        assert response.status_code == 200, response.text
        self.service_token = response.json()["token"]
        self.service_id = response.json()["actor"]["id"]

        response = self.api.post(
            "/api/v1/projects",
            token=self.governor_token,
            body={"name": "Worker Batch", "description": "stage1 worker/lease"},
            key="project-1",
        )
        assert response.status_code == 200, response.text
        self.project_id = response.json()["id"]

        response = self.api.post(
            f"/api/v1/projects/{self.project_id}/members",
            token=self.governor_token,
            body={"actor_id": self.service_id, "project_role": "worker_service"},
            key="member-1",
        )
        assert response.status_code == 200, response.text

        response = self.api.post(
            "/api/v1/workers",
            token=self.governor_token,
            body={
                "name": "worker-01",
                "capabilities": ["python"],
                "resource_limits": {"memory_mb": 65536, "cpu_percent": 100, "disk_mb": 1048576, "slots": 1},
                "owner_actor_id": self.service_id,
            },
            key="worker-1",
        )
        assert response.status_code == 200, response.text
        self.worker_id = response.json()["id"]

        response = self.api.post(
            f"/api/v1/tasks",
            token=self.governor_token,
            body={
                "project_id": self.project_id,
                "title": "Lease task",
                "goal": "verify leases",
                "priority": "high",
                "difficulty": "medium",
                "acceptance_criteria": ["lease works"],
                "constraints": [],
            },
            key="task-1",
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        self.task_id = payload["task"]["id"]
        self.revision_id = payload["revision"]["id"]
        response = self.api.post(
            f"/api/v1/tasks/{self.task_id}/transitions",
            token=self.governor_token,
            body={
                "transition": "ready",
                "expected_lifecycle_status": "draft",
                "expected_version": payload["task"]["version"],
            },
            key="task-ready-1",
        )
        assert response.status_code == 200, response.text

    def register_instance(self, boot_id: str = "boot-a", key: str = "reg-1"):
        response = self.api.post(
            f"/api/v1/workers/{self.worker_id}/instances",
            token=self.service_token,
            body={
                "worker_id": self.worker_id,
                "boot_id": boot_id,
                "capabilities": ["python"],
                "resource_limits": {"memory_mb": 65536, "cpu_percent": 100},
            },
            key=key,
        )
        assert response.status_code == 200, response.text
        self.instance_id = response.json()["instance_id"]
        beat = self.api.post(
            f"/api/v1/worker-instances/{self.instance_id}/heartbeats",
            token=self.service_token,
            body={"status": "online", "metrics": {"cpu_percent": 1, "memory_mb": 100, "disk_used_mb": 100}},
            key=f"{key}-initial-beat",
        )
        assert beat.status_code == 200, beat.text
        return response.json()

    def acquire(self, key: str = "lease-1", ttl: int = 5, instance_id: str | None = None):
        response = self.api.post(
            f"/api/v1/tasks/{self.task_id}/leases",
            token=self.service_token,
            body={
                "worker_id": self.worker_id,
                "worker_instance_id": instance_id or self.instance_id,
                "revision_id": self.revision_id,
                "ttl_seconds": ttl,
            },
            key=key,
        )
        assert response.status_code == 200, response.text
        return response.json()

    def worker_daemon(self, *, worker_id=None, boot_id="daemon-boot") -> WorkerDaemon:
        client = WorkerClient(self.base_url, self.service_token)
        daemon = WorkerDaemon(
            client,
            worker_id=worker_id or self.worker_id,
            worker_name="daemon-worker",
            capabilities=["python"],
            resource_limits={"memory_mb": 65536},
            heartbeat_interval=1.0,
        )
        daemon.boot_id = boot_id
        return daemon


@pytest.fixture
def env(monkeypatch):
    with tempfile.TemporaryDirectory(
        prefix="imperial-stage1-worker-", ignore_cleanup_errors=True
    ) as directory:
        db_url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        monkeypatch.setenv("IMPERIAL_WORKER_OFFLINE_SECONDS", "1")
        monkeypatch.setenv("IMPERIAL_LEASE_TTL_SECONDS", "5")
        monkeypatch.delenv("IMPERIAL_BOOTSTRAP_TOKEN", raising=False)
        app = create_app(db_url)
        with ServerHandle(app, _free_port()) as server:
            state = Stage1WorkerEnv(server.base_url, db_url)
            state.setup()
            state.app = app
            state.server_handle = server
            try:
                yield state
            finally:
                state.api.close()
