"""Shared fixtures helpers for stage 3 worker fencing tests (never named test*)."""

import contextlib
import sqlite3
from pathlib import Path

from tests.stage1 import test_ledger as h

BASE = "a" * 40
HEAD = "b" * 40
BRANCH = "feat/stage3-fencing"
WORKTREE_REF = ".runtime/worktrees/stage3-fencing"


def service_of(client):
    return client.app.state.service


def db_path(db_url):
    return Path(db_url.removeprefix("sqlite:///"))


def sql_one(db_url, statement, params=()):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        return connection.execute(statement, params).fetchone()[0]


def sql_exec(db_url, statement, params=()):
    with contextlib.closing(sqlite3.connect(db_path(db_url))) as connection:
        connection.execute(statement, params)
        connection.commit()


def post(client, token, path, body, key):
    return client.post(
        path, json=body, headers={**h.auth(token), "Idempotency-Key": key}
    )


def create_ready_task(client, team, key):
    task = h.create_task(
        client, team["developer_token"], team["project"]["id"],
        key=f"{key}-task", title=key,
    )["task"]
    return h.transition(client, team["developer_token"], task, "ready", "draft", f"{key}-ready")


def spawn_worker(client, team, key, slots=1):
    worker = post(
        client, team["worker_token"], "/api/v1/workers",
        {
            "name": f"w3-{key}",
            "capabilities": ["git"],
            "resource_limits": {
                "cpu_percent": 80, "memory_mb": 8192, "disk_mb": 10240, "slots": slots,
            },
        },
        f"{key}-worker",
    )
    assert worker.status_code == 200, worker.text
    worker_id = worker.json()["id"]
    instance = post(
        client, team["worker_token"], f"/api/v1/workers/{worker_id}/instances",
        {
            "worker_id": worker_id,
            "boot_id": f"boot-{key}",
            "capabilities": ["git"],
            "resource_limits": {"cpu_percent": 80, "memory_mb": 8192},
        },
        f"{key}-instance",
    )
    assert instance.status_code == 200, instance.text
    instance_id = instance.json()["instance_id"]
    beat = post(
        client, team["worker_token"], f"/api/v1/worker-instances/{instance_id}/heartbeats",
        {"status": "online", "metrics": {"cpu_percent": 1, "memory_mb": 100, "disk_used_mb": 100}},
        f"{key}-beat",
    )
    assert beat.status_code == 200, beat.text
    return worker_id, instance_id


def acquire(client, team, task, worker_id, instance_id, key, ttl=300):
    return post(
        client, team["worker_token"], f"/api/v1/tasks/{task['id']}/leases",
        {
            "worker_id": worker_id,
            "worker_instance_id": instance_id,
            "revision_id": task["current_revision_id"],
            "ttl_seconds": ttl,
        },
        f"{key}-lease",
    )


def acquire_ok(client, team, task, worker_id, instance_id, key, ttl=300):
    response = acquire(client, team, task, worker_id, instance_id, key, ttl)
    assert response.status_code == 200, response.text
    return response.json()


def transition(client, team, task, name, expected, key, actor="developer_token"):
    return h.transition(client, team[actor], task, name, expected, f"{key}-{name}")


def make_stale(db_url, instance_id):
    sql_exec(
        db_url,
        "UPDATE worker_instances SET last_heartbeat_at=? WHERE instance_id=?",
        ("2020-01-01T00:00:00+00:00", instance_id),
    )


def make_lease_expired(db_url, lease_id):
    sql_exec(
        db_url,
        "UPDATE execution_leases SET expires_at=? WHERE lease_id=?",
        ("2020-01-01T00:00:00+00:00", lease_id),
    )


def delivery_payload(task, attempt_id, token=None):
    body = {
        "revision_id": task["current_revision_id"],
        "revision_no": task["current_revision_no"],
        "attempt_id": attempt_id,
        "base_sha": BASE,
        "head_sha": HEAD,
        "branch_name": BRANCH,
        "worktree_ref": WORKTREE_REF,
        "changed_files": ["control_plane/service.py"],
        "diff_summary": "stage3 fencing delivery evidence",
    }
    if token is not None:
        body["fencing_token"] = token
    return body


def deliver(client, team, task, attempt_id, key, token=None):
    return post(
        client, team["developer_token"], f"/api/v1/tasks/{task['id']}/git-deliveries",
        delivery_payload(task, attempt_id, token), f"{key}-delivery",
    )


def succeed_attempt(client, team, task, key):
    task = transition(client, team, task, "start_execution", "ready", key, actor="worker_token")
    return transition(
        client, team, task, "execution_succeeded", "running", key, actor="worker_token"
    )


def list_handoffs(client, token, task_id):
    return client.get(f"/api/v1/tasks/{task_id}/lease-handoffs", headers=h.auth(token))


def get_task(client, token, task_id):
    return client.get(f"/api/v1/tasks/{task_id}", headers=h.auth(token)).json()


def attempt_transition(client, token, attempt_id, body, key, *, lease_id=None, epoch=None):
    headers = {**h.auth(token), "Idempotency-Key": key}
    if lease_id is not None:
        headers["X-Lease-Id"] = lease_id
    if epoch is not None:
        headers["X-Lease-Epoch"] = str(epoch)
    return client.post(
        f"/api/v1/attempts/{attempt_id}/transitions", json=body, headers=headers
    )


def handoff_state(client, token, task_id):
    return client.get(
        f"/api/v1/tasks/{task_id}/execution-handoff-state", headers=h.auth(token)
    )