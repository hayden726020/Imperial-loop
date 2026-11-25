"""Shared helpers for stage 3 worker daemon tests (never named test*)."""

import contextlib
import sqlite3
from pathlib import Path

from tests.stage1 import test_ledger as h

BASE = "a" * 40
HEAD = "b" * 40
BRANCH = "feat/stage3-daemon"
WORKTREE_REF = ".runtime/worktrees/stage3-daemon"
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
    from control_plane.worker.client import WorkerClient

    return WorkerClient("asgi://control-plane", token, transport=asgi_transport(client))


def daemon_for(
    client,
    team,
    key,
    *,
    limits=None,
    metrics_provider=None,
    on_abort=None,
):
    from control_plane.worker.daemon import WorkerDaemon

    return WorkerDaemon(
        worker_client(client, team["worker_token"]),
        worker_name=f"daemon-{key}",
        capabilities=["git"],
        resource_limits=dict(limits or DEFAULT_LIMITS),
        heartbeat_interval=60.0,
        on_abort=on_abort,
        metrics_provider=metrics_provider or healthy_metrics,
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


def make_lease_expired(db_url, lease_id):
    sql_exec(
        db_url,
        "UPDATE execution_leases SET expires_at=? WHERE lease_id=?",
        ("2020-01-01T00:00:00+00:00", lease_id),
    )


def ready_task(client, team, key):
    task = h.create_task(
        client, team["developer_token"], team["project"]["id"],
        key=f"{key}-task", title=key,
    )["task"]
    return h.transition(
        client, team["developer_token"], task, "ready", "draft", f"{key}-ready"
    )


def get_task(client, token, task_id):
    return client.get(f"/api/v1/tasks/{task_id}", headers=h.auth(token)).json()


def submit_delivery(
    client, token, task, attempt_id, fencing_token, key, *, base_sha=BASE, head_sha=HEAD
):
    return worker_client(client, token).submit_git_delivery(
        task["id"],
        revision_id=task["current_revision_id"],
        revision_no=task["current_revision_no"],
        attempt_id=attempt_id,
        base_sha=base_sha,
        head_sha=head_sha,
        branch_name=BRANCH,
        worktree_ref=WORKTREE_REF,
        changed_files=["control_plane/worker/daemon.py"],
        diff_summary="stage3 worker daemon fencing delivery evidence",
        fencing_token=fencing_token,
        idempotency_key=key,
    )


def transition(client, team, task, name, expected, key, actor="developer_token"):
    return h.transition(client, team[actor], task, name, expected, f"{key}-{name}")


def team(client):
    return h.setup_team(client)


def make_daemon(client, team_row, key, *, limits=None, metrics_provider=None, on_abort=None):
    return daemon_for(
        client,
        team_row,
        key,
        limits=limits,
        metrics_provider=metrics_provider,
        on_abort=on_abort,
    )