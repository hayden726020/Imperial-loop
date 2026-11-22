from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".runtime" / "tmp"
RUNTIME.mkdir(parents=True, exist_ok=True)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def start_central(
    db_path: Path, log_path: Path, bootstrap_token: str, offline_seconds: str = "3600"
) -> tuple[subprocess.Popen, str, int]:
    port = free_port()
    env = {
        **os.environ,
        "IMPERIAL_DB_URL": f"sqlite:///{db_path.as_posix()}",
        "IMPERIAL_HOST": "127.0.0.1",
        "IMPERIAL_PORT": str(port),
        "IMPERIAL_BOOTSTRAP_TOKEN": bootstrap_token,
        "IMPERIAL_WORKER_OFFLINE_SECONDS": offline_seconds,
        "IMPERIAL_LEASE_TTL_SECONDS": "600",
        "PYTHONPATH": str(ROOT),
    }
    log = open(log_path, "ab")
    process = subprocess.Popen(
        [sys.executable, "-m", "control_plane"],
        cwd=ROOT,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    log.close()
    base_url = f"http://127.0.0.1:{port}"
    return process, base_url, port


def stop_central(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def wait_health(base_url: str, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    with httpx.Client(base_url=base_url, timeout=5) as client:
        while time.time() < deadline:
            try:
                if client.get("/health").status_code == 200:
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
    return False


def main() -> int:
    run_dir = RUNTIME / f"central-restart-{os.getpid()}-{int(time.time())}"
    run_dir.mkdir(parents=True, exist_ok=True)
    db_path = run_dir / "ledger.db"
    bootstrap_token = os.urandom(24).hex()
    summary: dict = {
        "scope": "independent central process stop/restart (same SQLite file)",
        "db": "temporary sqlite in project .runtime/tmp",
        "steps": [],
        "logs": [],
    }
    process = None
    try:
        process, base_url, port = start_central(db_path, run_dir / "central-1.log", bootstrap_token)
        summary["pids"] = [process.pid]
        summary["ports"] = [port]
        summary["logs"].append("central-1.log")
        if not wait_health(base_url):
            summary.update(status="failed", reason="central-1 did not become healthy")
            return 1
        headers = {"Authorization": f"Bearer {bootstrap_token}"}
        with httpx.Client(base_url=base_url, timeout=10) as client:
            service = client.post(
                "/api/v1/actors",
                json={"name": "restart-service", "actor_type": "worker_service"},
                headers={**headers, "Idempotency-Key": "restart-service"},
            )
            service.raise_for_status()
            service_token = service.json()["token"]
            service_id = service.json()["actor"]["id"]
            project = client.post(
                "/api/v1/projects",
                json={"name": "Restart", "description": ""},
                headers={**headers, "Idempotency-Key": "restart-project"},
            )
            project.raise_for_status()
            project_id = project.json()["id"]
            client.post(
                f"/api/v1/projects/{project_id}/members",
                json={"actor_id": service_id, "project_role": "worker_service"},
                headers={**headers, "Idempotency-Key": "restart-member"},
            ).raise_for_status()
            worker = client.post(
                "/api/v1/workers",
                json={
                    "name": "restart-worker",
                    "capabilities": ["python"],
                    "resource_limits": {"memory_mb": 65536, "cpu_percent": 100, "disk_mb": 10240, "slots": 1},
                    "owner_actor_id": service_id,
                },
                headers={**headers, "Idempotency-Key": "restart-worker"},
            )
            worker.raise_for_status()
            worker_id = worker.json()["id"]
            instance = client.post(
                f"/api/v1/workers/{worker_id}/instances",
                json={
                    "worker_id": worker_id,
                    "boot_id": "restart-boot-a",
                    "capabilities": ["python"],
                    "resource_limits": {"memory_mb": 65536, "cpu_percent": 100},
                },
                headers={
                    "Authorization": f"Bearer {service_token}",
                    "Idempotency-Key": "restart-instance-a",
                },
            )
            instance.raise_for_status()
            instance_id = instance.json()["instance_id"]
            client.post(
                f"/api/v1/worker-instances/{instance_id}/heartbeats",
                json={"status": "online", "metrics": {"memory_mb": 1, "cpu_percent": 1, "disk_used_mb": 100}},
                headers={
                    "Authorization": f"Bearer {service_token}",
                    "Idempotency-Key": "restart-heartbeat",
                },
            ).raise_for_status()
            task = client.post(
                "/api/v1/tasks",
                json={
                    "project_id": project_id,
                    "title": "Restart task",
                    "goal": "persist across process restart",
                    "priority": "P1",
                    "difficulty": "D2",
                    "acceptance_criteria": [],
                    "constraints": [],
                },
                headers={**headers, "Idempotency-Key": "restart-task"},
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
                headers={**headers, "Idempotency-Key": "restart-ready"},
            )
            ready.raise_for_status()
            lease = client.post(
                f"/api/v1/tasks/{task_id}/leases",
                json={
                    "worker_id": worker_id,
                    "worker_instance_id": instance_id,
                    "revision_id": revision_id,
                    "ttl_seconds": 600,
                },
                headers={
                    "Authorization": f"Bearer {service_token}",
                    "Idempotency-Key": "restart-lease",
                },
            )
            lease.raise_for_status()
            lease_id = lease.json()["lease"]["lease_id"]
            attempt_id = lease.json()["attempt"]["id"]
            summary["steps"].append("central-1 setup: worker/instance/lease/audit")
            summary["ids"] = {
                "worker": worker_id,
                "instance": instance_id,
                "task": task_id,
                "lease": lease_id,
            }
        stop_central(process)
        summary["steps"].append("central-1 stopped")

        process, base_url, port = start_central(db_path, run_dir / "central-2.log", bootstrap_token)
        summary["pids"].append(process.pid)
        summary["ports"].append(port)
        summary["logs"].append("central-2.log")
        if not wait_health(base_url):
            summary.update(status="failed", reason="central-2 did not become healthy")
            return 1
        with httpx.Client(base_url=base_url, timeout=10) as client:
            headers = {"Authorization": f"Bearer {bootstrap_token}"}
            stored_task = client.get(f"/api/v1/tasks/{task_id}", headers=headers)
            stored_task.raise_for_status()
            stored_lease = client.get(
                f"/api/v1/leases/{lease_id}",
                headers={"Authorization": f"Bearer {service_token}"},
            )
            stored_lease.raise_for_status()
            audit = client.get(
                "/api/v1/audit",
                params={"project_id": project_id, "limit": 200},
                headers=headers,
            )
            audit.raise_for_status()
            assert stored_task.json()["id"] == task_id
            assert stored_lease.json()["status"] == "active"
            assert any(item["action"] == "lease.acquired" for item in audit.json())
            summary["steps"].append("central-2 persisted task/worker/lease/audit")

            new_boot = client.post(
                f"/api/v1/workers/{worker_id}/instances",
                json={
                    "worker_id": worker_id,
                    "boot_id": "restart-boot-b",
                    "capabilities": ["python"],
                    "resource_limits": {"memory_mb": 65536, "cpu_percent": 100},
                },
                headers={
                    "Authorization": f"Bearer {service_token}",
                    "Idempotency-Key": "restart-instance-b",
                },
            )
            new_boot.raise_for_status()
            new_instance_id = new_boot.json()["instance_id"]
            client.post(
                f"/api/v1/worker-instances/{new_instance_id}/heartbeats",
                json={"status": "online", "metrics": {"memory_mb": 1, "cpu_percent": 1, "disk_used_mb": 100}},
                headers={"Authorization": f"Bearer {service_token}", "Idempotency-Key": "restart-new-beat"},
            ).raise_for_status()
            old_heartbeat = client.post(
                f"/api/v1/worker-instances/{instance_id}/heartbeats",
                json={"status": "online", "metrics": {"memory_mb": 1, "cpu_percent": 1}},
                headers={
                    "Authorization": f"Bearer {service_token}",
                    "Idempotency-Key": "restart-old-heartbeat",
                },
            )
            assert old_heartbeat.status_code == 409, old_heartbeat.text
            old_resume = client.post(
                f"/api/v1/worker-instances/{instance_id}/resume",
                headers={
                    "Authorization": f"Bearer {service_token}",
                    "Idempotency-Key": "restart-old-resume",
                },
            )
            assert old_resume.status_code == 409, old_resume.text
            old_lease_use = client.post(
                f"/api/v1/attempts/{attempt_id}/transitions",
                json={"expected_status": "pending", "status": "running", "evidence": {}},
                headers={
                    "Authorization": f"Bearer {service_token}",
                    "X-Lease-Id": lease_id,
                    "X-Lease-Epoch": "1",
                    "Idempotency-Key": "restart-old-lease",
                },
            )
            assert old_lease_use.status_code == 409, old_lease_use.text

            task2 = client.post(
                "/api/v1/tasks",
                json={
                    "project_id": project_id,
                    "title": "Restart timeout task",
                    "goal": "persist timeout semantics",
                    "priority": "P2",
                    "difficulty": "D2",
                    "acceptance_criteria": [],
                    "constraints": [],
                },
                headers={**headers, "Idempotency-Key": "restart-task-2"},
            )
            task2.raise_for_status()
            task2_id = task2.json()["task"]["id"]
            ready2 = client.post(
                f"/api/v1/tasks/{task2_id}/transitions",
                json={
                    "transition": "ready",
                    "expected_lifecycle_status": "draft",
                    "expected_version": task2.json()["task"]["version"],
                },
                headers={**headers, "Idempotency-Key": "restart-ready-2"},
            )
            ready2.raise_for_status()
            lease2 = client.post(
                f"/api/v1/tasks/{task2_id}/leases",
                json={
                    "worker_id": worker_id,
                    "worker_instance_id": new_instance_id,
                    "revision_id": task2.json()["revision"]["id"],
                    "ttl_seconds": 600,
                },
                headers={
                    "Authorization": f"Bearer {service_token}",
                    "Idempotency-Key": "restart-lease-2",
                },
            )
            lease2.raise_for_status()
            lease2_id = lease2.json()["lease"]["lease_id"]
            attempt2_id = lease2.json()["attempt"]["id"]
            summary["steps"].append("central-2 active lease for timeout scenario")
            revoked = client.get(
                f"/api/v1/leases/{lease_id}",
                headers={"Authorization": f"Bearer {service_token}"},
            )
            revoked.raise_for_status()
            assert revoked.json()["status"] == "revoked"
            summary["steps"].append("central-2 old-boot qualification rejected")
        stop_central(process)
        summary["steps"].append("central-2 stopped")

        process, base_url, port = start_central(
            db_path, run_dir / "central-3.log", bootstrap_token, offline_seconds="0"
        )
        summary["pids"].append(process.pid)
        summary["ports"].append(port)
        summary["logs"].append("central-3.log")
        if not wait_health(base_url):
            summary.update(status="failed", reason="central-3 did not become healthy")
            return 1
        with httpx.Client(base_url=base_url, timeout=10) as client:
            old = client.get(
                f"/api/v1/worker-instances/{instance_id}",
                headers={"Authorization": f"Bearer {service_token}"},
            )
            old.raise_for_status()
            assert old.json()["status"] == "offline"
            lease = client.get(
                f"/api/v1/leases/{lease_id}",
                headers={"Authorization": f"Bearer {service_token}"},
            )
            lease.raise_for_status()
            assert lease.json()["status"] == "revoked"
            timed_out = client.get(
                f"/api/v1/worker-instances/{new_instance_id}",
                headers={"Authorization": f"Bearer {service_token}"},
            )
            timed_out.raise_for_status()
            assert timed_out.json()["status"] == "offline"
            lease2 = client.get(
                f"/api/v1/leases/{lease2_id}",
                headers={"Authorization": f"Bearer {service_token}"},
            )
            lease2.raise_for_status()
            assert lease2.json()["status"] == "revoked"
            old2_write = client.post(
                f"/api/v1/attempts/{attempt2_id}/transitions",
                json={"expected_status": "pending", "status": "running", "evidence": {}},
                headers={
                    "Authorization": f"Bearer {service_token}",
                    "X-Lease-Id": lease2_id,
                    "X-Lease-Epoch": "1",
                    "Idempotency-Key": "restart-timeout-old",
                },
            )
            assert old2_write.status_code == 409, old2_write.text
            assert old2_write.json()["error"]["code"] == "lease_revoked", old2_write.text
            assert lease2.json()["revoked_reason"] == "worker_offline"
            audit = client.get(
                "/api/v1/audit",
                params={"limit": 300},
                headers={"Authorization": f"Bearer {bootstrap_token}"},
            )
            audit.raise_for_status()
            actions = {item["action"] for item in audit.json()}
            assert "lease.revoked" in actions
            assert "attempt.transition.rejected" in actions
            with sqlite3.connect(db_path) as connection:
                assert connection.execute(
                    "SELECT status, revoked_reason FROM execution_leases WHERE lease_id=?", (lease_id,)
                ).fetchone() == ("revoked", "new_boot")
                assert connection.execute(
                    "SELECT status, revoked_reason FROM execution_leases WHERE lease_id=?", (lease2_id,)
                ).fetchone() == ("revoked", "worker_offline")
                payloads = connection.execute(
                    "SELECT payload_json FROM audit_events WHERE action=? AND object_id=?",
                    ("attempt.transition.rejected", attempt2_id),
                ).fetchall()
                assert any(json.loads(row[0]).get("code") == "lease_revoked" for row in payloads)
        summary["steps"].append("central-3 persisted offline/revoked + rejection audit")
        summary["status"] = "ok"
        return 0
    except Exception as exc:  # noqa: BLE001 - script reports the failure verbatim
        summary["status"] = "failed"
        summary["reason"] = f"{type(exc).__name__}: {exc}"
        return 1
    finally:
        if process is not None:
            stop_central(process)
        print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit(main())
