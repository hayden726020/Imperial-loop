"""Shared helpers for stage 3 worker pool queue tests (never named test*)."""

import contextlib
import sqlite3
from pathlib import Path

from control_plane.worker.client import WorkerClient
from control_plane.worker.daemon import WorkerDaemon
from tests.stage1 import test_ledger as h

BASE = "a" * 40
HEAD = "b" * 40
BRANCH = "feat/stage3-pool"
WORKTREE_REF = ".runtime/worktrees/stage3-pool"
DOC_SHA = "c" * 64
DEFAULT_LIMITS = {
    "cpu_percent": 80,
    "memory_mb": 2048,
    "disk_mb": 2048,
    "slots": 1,
}


def healthy_metrics(_limits=None):
    return {
        "cpu_percent": 5,
        "memory_mb": 128,
        "disk_used_mb": 128,
        "slots": 1,
    }


def asgi_transport(client):
    def transport(method, path, body, headers):
        response = client.request(
            method, path, json=body if body is not None else None, headers=headers
        )
        payload = response.json() if response.content else {}
        return response.status_code, payload

    return transport


def worker_client(client, token):
    return WorkerClient("asgi://control-plane", token, transport=asgi_transport(client))


def team(client):
    return h.setup_team(client)


def post(client, token, path, body, key=None):
    headers = dict(h.auth(token))
    if key:
        headers["Idempotency-Key"] = key
    return client.post(path, json=body, headers=headers)


def ready_task(client, team_row, key):
    task = h.create_task(
        client, team_row["developer_token"], team_row["project"]["id"],
        key=f"{key}-task", title=key,
    )["task"]
    return h.transition(
        client, team_row["developer_token"], task, "ready", "draft", f"{key}-ready"
    )


def make_queueable(client, team_row, key):
    task = ready_task(client, team_row, key)
    channel = post(
        client,
        team_row["developer_token"],
        f"/api/v1/projects/{team_row['project']['id']}/channels",
        {
            "name": f"ch-{key}",
            "channel_type": "cli",
            "provider": "local-cli",
            "model_tier": "D1",
            "license_mode": "free_local",
            "quota_status": "available",
            "remaining_units": 10,
            "owner_approved": True,
            "status": "active",
        },
        f"ch-{key}",
    )
    assert channel.status_code == 200, channel.text
    decision = post(
        client,
        team_row["developer_token"],
        f"/api/v1/tasks/{task['id']}/admission-decisions",
        {"expected_revision_no": task["current_revision_no"]},
        f"adm-{key}",
    )
    assert decision.status_code == 200, decision.text
    assert decision.json()["decision"]["decision"] == "admitted"
    subprd = post(
        client,
        team_row["developer_token"],
        f"/api/v1/tasks/{task['id']}/sub-prd-admissions",
        {
            "expected_revision_no": task["current_revision_no"],
            "core_ids": ["CORE-006", "CORE-014"],
            "goal": "queue integration",
            "non_goals": ["no real model"],
            "inherited_constraints": ["no new roles"],
            "acceptance_criteria": ["queue works"],
            "doc_path": "docs/plans/stage3-s3-worker-pool-queue-sub-prd.md",
            "doc_sha256": DOC_SHA,
        },
        f"sp-{key}",
    )
    assert subprd.status_code == 200, subprd.text
    return task


def enqueue(client, team_row, task, key, priority=None):
    body = {"expected_revision_no": task["current_revision_no"]}
    if priority is not None:
        body["priority"] = priority
    return post(
        client,
        team_row["developer_token"],
        f"/api/v1/tasks/{task['id']}/worker-queue",
        body,
        f"enq-{key}",
    )


def claim_next(client, token, instance_id, project_id, key):
    return post(
        client,
        token,
        f"/api/v1/worker-instances/{instance_id}/claim-next",
        {"project_id": project_id},
        f"claim-{key}",
    )


def make_daemon(client, team_row, key, *, limits=None, metrics_provider=None, on_abort=None):
    daemon = WorkerDaemon(
        worker_client(client, team_row["worker_token"]),
        worker_name=f"pool-{key}",
        capabilities=["git"],
        resource_limits=dict(limits or DEFAULT_LIMITS),
        heartbeat_interval=60.0,
        on_abort=on_abort,
        metrics_provider=metrics_provider or healthy_metrics,
    )
    daemon.boot_id = f"boot-{key}"
    daemon.start()
    daemon.beat()
    return daemon


def get_task(client, token, task_id):
    return client.get(f"/api/v1/tasks/{task_id}", headers=h.auth(token)).json()


def transition(client, team_row, task, name, expected, key, actor="developer_token"):
    return h.transition(client, team_row[actor], task, name, expected, f"{key}-{name}")


def submit_delivery(client, token, task, attempt_id, fencing_token, key):
    return worker_client(client, token).submit_git_delivery(
        task["id"],
        revision_id=task["current_revision_id"],
        revision_no=task["current_revision_no"],
        attempt_id=attempt_id,
        base_sha=BASE,
        head_sha=HEAD,
        branch_name=BRANCH,
        worktree_ref=WORKTREE_REF,
        changed_files=["control_plane/service.py"],
        diff_summary="stage3 pool queue delivery evidence",
        fencing_token=fencing_token,
        idempotency_key=f"{key}-delivery",
    )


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


def make_stale(db_url, instance_id):
    sql_exec(
        db_url,
        "UPDATE worker_instances SET last_heartbeat_at=? WHERE instance_id=?",
        ("2020-01-01T00:00:00+00:00", instance_id),
    )