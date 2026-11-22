from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

try:
    import psutil
except ImportError:  # pragma: no cover - isolation environment should have psutil
    psutil = None

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".runtime" / "tmp"
RUNTIME.mkdir(parents=True, exist_ok=True)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_http(client: httpx.Client, path: str, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            response = client.get(path)
            if response.status_code in {200, 401}:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    return False


def main() -> int:
    run_dir = RUNTIME / f"worker-e2e-{os.getpid()}-{int(time.time())}"
    run_dir.mkdir(parents=True, exist_ok=True)
    db_path = run_dir / "ledger.db"
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    bootstrap_token = os.urandom(24).hex()
    central_log = open(run_dir / "central.log", "wb")
    daemon_log = open(run_dir / "daemon.log", "wb")
    central = None
    daemon = None
    summary: dict = {
        "scope": "independent central process + independent worker daemon process",
        "base_url": base_url,
        "db": "temporary sqlite in project .runtime/tmp",
        "logs": {"central": "central.log", "daemon": "daemon.log"},
        "steps": [],
    }
    try:
        env = {
            **os.environ,
            "IMPERIAL_DB_URL": f"sqlite:///{db_path.as_posix()}",
            "IMPERIAL_HOST": "127.0.0.1",
            "IMPERIAL_PORT": str(port),
            "IMPERIAL_BOOTSTRAP_TOKEN": bootstrap_token,
            "PYTHONPATH": str(ROOT),
        }
        central = subprocess.Popen(
            [sys.executable, "-m", "control_plane"],
            cwd=ROOT,
            env=env,
            stdout=central_log,
            stderr=subprocess.STDOUT,
        )
        summary["central_pid"] = central.pid
        with httpx.Client(base_url=base_url, timeout=10) as client:
            if not wait_http(client, "/health"):
                summary["status"] = "failed"
                summary["reason"] = "central process did not become healthy"
                return 1
            summary["steps"].append("central process healthy")

            governor = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {bootstrap_token}"},
            )
            governor.raise_for_status()
            governor_id = governor.json()["id"]
            service = client.post(
                "/api/v1/actors",
                json={"name": "worker-service", "actor_type": "worker_service"},
                headers={
                    "Authorization": f"Bearer {bootstrap_token}",
                    "Idempotency-Key": "e2e-service",
                },
            )
            service.raise_for_status()
            service_token = service.json()["token"]
            service_id = service.json()["actor"]["id"]

            project = client.post(
                "/api/v1/projects",
                json={"name": "E2E", "description": ""},
                headers={
                    "Authorization": f"Bearer {bootstrap_token}",
                    "Idempotency-Key": "e2e-project",
                },
            )
            project.raise_for_status()
            project_id = project.json()["id"]
            membership = client.post(
                f"/api/v1/projects/{project_id}/members",
                json={"actor_id": service_id, "project_role": "worker_service"},
                headers={
                    "Authorization": f"Bearer {bootstrap_token}",
                    "Idempotency-Key": "e2e-member",
                },
            )
            membership.raise_for_status()
            summary["steps"].append("governor+worker_service+project")

            if psutil is None:
                raise RuntimeError("host capacity measurement unavailable")
            memory = psutil.virtual_memory()
            if memory.available < 512 * 1024 * 1024:
                raise RuntimeError("insufficient available memory for isolated process test")
            memory_limit = int(memory.total / (1024 * 1024))
            summary["isolation_memory_limit_mb"] = memory_limit
            daemon_env = {
                **env,
                "IMPERIAL_API_URL": base_url,
                "IMPERIAL_WORKER_TOKEN": service_token,
                "IMPERIAL_WORKER_NAME": "e2e-daemon",
                "IMPERIAL_WORKER_CAPABILITIES": "python",
                "IMPERIAL_LIMIT_MEMORY_MB": str(memory_limit),
                "IMPERIAL_LIMIT_CPU_PERCENT": "100",
                "IMPERIAL_LIMIT_DISK_MB": str(int(psutil.disk_usage(tempfile.gettempdir()).total / (1024 * 1024))),
                "IMPERIAL_LIMIT_SLOTS": "1",
                "IMPERIAL_HEARTBEAT_SECONDS": "1",
                "IMPERIAL_WORKER_OFFLINE_SECONDS": "2",
            }
            daemon = subprocess.Popen(
                [sys.executable, "-m", "control_plane.worker"],
                cwd=ROOT,
                env=daemon_env,
                stdout=daemon_log,
                stderr=subprocess.STDOUT,
            )
            summary["daemon_pid"] = daemon.pid

            workers: list = []
            deadline = time.time() + 20
            while time.time() < deadline:
                response = client.get(
                    "/api/v1/workers",
                    headers={"Authorization": f"Bearer {bootstrap_token}"},
                )
                response.raise_for_status()
                workers = response.json()
                if workers:
                    break
                time.sleep(0.2)
            if not workers:
                summary["status"] = "failed"
                summary["reason"] = "daemon did not register a worker"
                return 1
            worker = workers[0]
            worker_id = worker["id"]
            instances = client.get(
                f"/api/v1/workers/{worker_id}/instances",
                headers={"Authorization": f"Bearer {bootstrap_token}"},
            )
            instances.raise_for_status()
            if not instances.json():
                summary["status"] = "failed"
                summary["reason"] = "daemon did not register an instance"
                return 1
            instance_id = instances.json()[0]["instance_id"]
            summary["worker_id"] = worker_id
            summary["instance_id"] = instance_id
            summary["steps"].append("daemon process registered worker+instance")

            heartbeat_seen = False
            deadline = time.time() + 15
            while time.time() < deadline:
                row = client.get(
                    f"/api/v1/worker-instances/{instance_id}",
                    headers={"Authorization": f"Bearer {service_token}"},
                )
                row.raise_for_status()
                if row.json().get("last_metrics") and row.json().get("last_heartbeat_at"):
                    heartbeat_seen = True
                    break
                time.sleep(0.3)
            if not heartbeat_seen:
                summary["status"] = "failed"
                summary["reason"] = "daemon did not heartbeat"
                return 1
            summary["steps"].append("daemon process heartbeat visible")

            task = client.post(
                "/api/v1/tasks",
                json={
                    "project_id": project_id,
                    "title": "E2E lease",
                    "goal": "independent process lease",
                    "priority": "P1",
                    "difficulty": "D2",
                    "acceptance_criteria": [],
                    "constraints": [],
                },
                headers={
                    "Authorization": f"Bearer {bootstrap_token}",
                    "Idempotency-Key": "e2e-task",
                },
            )
            task.raise_for_status()
            task_id = task.json()["task"]["id"]
            revision_id = task.json()["revision"]["id"]
            ready = client.post(
                f"/api/v1/tasks/{task_id}/transitions",
                json={
                    "transition": "ready",
                    "expected_lifecycle_status": "draft",
                    "expected_version": task.json()["task"]["version"],
                },
                headers={
                    "Authorization": f"Bearer {bootstrap_token}",
                    "Idempotency-Key": "e2e-ready",
                },
            )
            ready.raise_for_status()
            lease = client.post(
                f"/api/v1/tasks/{task_id}/leases",
                json={
                    "worker_id": worker_id,
                    "worker_instance_id": instance_id,
                    "revision_id": revision_id,
                    "ttl_seconds": 30,
                },
                headers={
                    "Authorization": f"Bearer {service_token}",
                    "Idempotency-Key": "e2e-lease",
                },
            )
            lease.raise_for_status()
            lease_row = lease.json()["lease"]
            attempt_id = lease.json()["attempt"]["id"]
            summary["steps"].append("lease acquired over HTTP")

            headers = {
                "Authorization": f"Bearer {service_token}",
                "X-Lease-Id": lease_row["lease_id"],
                "X-Lease-Epoch": str(lease_row["epoch"]),
                "Idempotency-Key": "e2e-attempt-run",
            }
            running = client.post(
                f"/api/v1/attempts/{attempt_id}/transitions",
                json={"expected_status": "pending", "status": "running", "evidence": {}},
                headers=headers,
            )
            running.raise_for_status()
            headers["Idempotency-Key"] = "e2e-attempt-done"
            done = client.post(
                f"/api/v1/attempts/{attempt_id}/transitions",
                json={"expected_status": "running", "status": "succeeded", "evidence": {}},
                headers=headers,
            )
            done.raise_for_status()
            released = client.get(
                f"/api/v1/leases/{lease_row['lease_id']}",
                headers={"Authorization": f"Bearer {service_token}"},
            )
            released.raise_for_status()
            summary["lease_status"] = released.json()["status"]
            summary["steps"].append("attempt transition+lease release over HTTP")

            offline = client.post(
                f"/api/v1/worker-instances/{instance_id}/offline",
                headers={
                    "Authorization": f"Bearer {service_token}",
                    "Idempotency-Key": "e2e-offline",
                },
            )
            offline.raise_for_status()
            summary["instance_offline"] = offline.json()["instance"]["status"]
            summary["steps"].append("instance offline over HTTP")
            if summary["instance_offline"] != "offline":
                summary["status"] = "failed"
                return 1
            daemon.terminate()
            daemon.wait(timeout=10)
            daemon_env["IMPERIAL_WORKER_ID"] = worker_id
            daemon_env["IMPERIAL_LIMIT_MEMORY_MB"] = "1"
            daemon = subprocess.Popen(
                [sys.executable, "-m", "control_plane.worker"], cwd=ROOT,
                env=daemon_env, stdout=daemon_log, stderr=subprocess.STDOUT,
            )
            summary["overlimit_daemon_pid"] = daemon.pid
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                rows = client.get(f"/api/v1/workers/{worker_id}/instances",
                    headers={"Authorization": f"Bearer {service_token}"})
                rows.raise_for_status()
                if any(row["instance_id"] != instance_id and row["status"] == "resource_exceeded"
                       for row in rows.json()):
                    break
                time.sleep(0.2)
            else:
                raise AssertionError("real daemon memory limit 1 did not trigger resource_exceeded")
            summary["steps"].append("real daemon memory limit 1 rejected")
        summary["status"] = "ok"
        return 0
    except Exception as exc:  # noqa: BLE001 - script reports the failure verbatim
        summary["status"] = "failed"
        summary["reason"] = f"{type(exc).__name__}: {exc}"
        return 1
    finally:
        for process in (daemon, central):
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
        central_log.close()
        daemon_log.close()
        summary["processes_stopped"] = all(p is None or p.poll() is not None for p in (daemon, central))
        print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit(main())
