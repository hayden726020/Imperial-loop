"""RW-03: voluntary lease release must recover the task and requeue once."""

from tests.stage1 import test_ledger as h
from tests.stage3_worker_fencing import helpers as s3f
from tests.stage3_worker_pool_queue import helpers as s3


def release(client, team, lease, key, *, epoch=None, fencing=None):
    body = {"epoch": lease["epoch"] if epoch is None else epoch}
    token = lease["fencing_token"] if fencing is None else fencing
    if token is not None:
        body["fencing_token"] = token
    return s3.post(
        client,
        team["worker_token"],
        f"/api/v1/leases/{lease['lease_id']}/release",
        body,
        key,
    )


def queue_items(client, team):
    response = client.get(
        f"/api/v1/projects/{team['project']['id']}/worker-queue",
        headers=h.auth(team["tester_token"]),
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def claimed_task(client, team, key):
    task = s3.make_queueable(client, team, key)
    entry = s3.enqueue(client, team, task, key).json()["entry"]
    daemon = s3.make_daemon(client, team, key)
    claimed = daemon.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert claimed["ok"], claimed
    return task, entry, daemon, claimed


def test_rw03_01_release_running_requeues_and_recovers(client, db_url):
    team = s3.team(client)
    task, entry, daemon, claimed = claimed_task(client, team, "rw31")
    lease = claimed["lease"]
    attempt = claimed["attempt"]
    current = s3.get_task(client, team["developer_token"], task["id"])
    s3.transition(client, team, current, "start_execution", "ready", "rw31", actor="worker_token")

    released = release(client, team, lease, "rw31-release")
    assert released.status_code == 200, released.text
    assert released.json()["status"] == "released"
    assert released.json()["released_at"]

    assert s3.sql_one(
        db_url, "SELECT status FROM execution_attempts WHERE id=?", (attempt["id"],)
    ) == "failed"
    evidence = s3.sql_one(
        db_url, "SELECT evidence_json FROM execution_attempts WHERE id=?", (attempt["id"],)
    )
    assert "interrupted" in evidence
    assert "voluntary_release" in evidence
    assert s3.sql_one(
        db_url, "SELECT lifecycle_status FROM tasks WHERE id=?", (task["id"],)
    ) == "ready"
    assert s3.sql_one(
        db_url, "SELECT execution_status FROM tasks WHERE id=?", (task["id"],)
    ) == "pending"

    items = queue_items(client, team)
    assert len(items) == 1
    assert items[0]["status"] == "queued"
    assert items[0]["requeue_count"] == 1
    assert items[0]["last_requeue_reason"] == "voluntary_release"
    assert items[0]["enqueued_at"] == entry["enqueued_at"]

    events = client.get(
        f"/api/v1/tasks/{task['id']}/events", headers=h.auth(team["developer_token"])
    ).json()
    types = [item["event_type"] for item in events]
    assert "lease.handoff_reclaimed" in types
    assert "worker.pool.requeued" in types
    assert s3.sql_one(
        db_url,
        "SELECT count(*) FROM audit_events WHERE action='lease.released' AND object_id=?",
        (lease["lease_id"],),
    ) == 1

    second_daemon = s3.make_daemon(client, team, "rw31b")
    second = second_daemon.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert second["ok"], second
    assert second["lease"]["fencing_token"] == 2
    assert second["lease"]["task_id"] == task["id"]


def test_rw03_02_release_replay_is_idempotent(client):
    team = s3.team(client)
    task, entry, daemon, claimed = claimed_task(client, team, "rw32")
    lease = claimed["lease"]
    first = release(client, team, lease, "rw32-release")
    assert first.status_code == 200, first.text

    replay = release(client, team, lease, "rw32-release")
    assert replay.status_code == 200, replay.text
    assert replay.json()["lease_id"] == lease["lease_id"]
    assert replay.json()["released_at"] == first.json()["released_at"]
    items = queue_items(client, team)
    assert len(items) == 1
    assert items[0]["requeue_count"] == 1

    again = release(client, team, lease, "rw32-release-again")
    assert again.status_code == 409, again.text
    assert again.json()["error"]["code"] == "lease_expired"
    assert len(queue_items(client, team)) == 1


def test_rw03_03_stale_epoch_and_fencing_rejected(client, db_url):
    team = s3.team(client)
    task, entry, daemon, claimed = claimed_task(client, team, "rw33")
    lease = claimed["lease"]
    attempt = claimed["attempt"]
    current = s3.get_task(client, team["developer_token"], task["id"])
    running = s3.transition(
        client, team, current, "start_execution", "ready", "rw33", actor="worker_token"
    )

    bad_fence = release(
        client, team, lease, "rw33-fence", fencing=lease["fencing_token"] + 1
    )
    assert bad_fence.status_code == 422, bad_fence.text
    assert bad_fence.json()["error"]["code"] == "validation_error"

    stale = release(
        client,
        team,
        lease,
        "rw33-epoch",
        epoch=lease["epoch"] + 1,
        fencing=lease["epoch"] + 1,
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "stale_epoch"

    assert s3.sql_one(
        db_url, "SELECT status FROM execution_leases WHERE lease_id=?", (lease["lease_id"],)
    ) == "active"
    assert s3.sql_one(
        db_url, "SELECT status FROM execution_attempts WHERE id=?", (attempt["id"],)
    ) == "running"
    assert s3.get_task(
        client, team["developer_token"], task["id"]
    )["lifecycle_status"] == "running"
    assert queue_items(client, team) == []


def test_rw03_04_release_before_start_requeues(client, db_url):
    team = s3.team(client)
    task, entry, daemon, claimed = claimed_task(client, team, "rw34")
    lease = claimed["lease"]
    attempt = claimed["attempt"]
    assert s3.get_task(client, team["developer_token"], task["id"])["lifecycle_status"] == "ready"

    released = release(client, team, lease, "rw34-release")
    assert released.status_code == 200, released.text
    assert s3.sql_one(
        db_url, "SELECT status FROM execution_attempts WHERE id=?", (attempt["id"],)
    ) == "failed"
    assert s3.sql_one(
        db_url, "SELECT lifecycle_status FROM tasks WHERE id=?", (task["id"],)
    ) == "ready"
    items = queue_items(client, team)
    assert len(items) == 1
    assert items[0]["last_requeue_reason"] == "voluntary_release"
    assert items[0]["requeue_count"] == 1


def test_rw03_05_direct_lease_release_does_not_enqueue(client, db_url):
    team = s3.team(client)
    task = s3f.create_ready_task(client, team, "rw35")
    worker_id, instance_id = s3f.spawn_worker(client, team, "rw35")
    bundle = s3f.acquire_ok(client, team, task, worker_id, instance_id, "rw35")
    lease = bundle["lease"]
    attempt = bundle["attempt"]

    released = release(client, team, lease, "rw35-release")
    assert released.status_code == 200, released.text
    assert s3.sql_one(
        db_url, "SELECT status FROM execution_attempts WHERE id=?", (attempt["id"],)
    ) == "failed"
    assert s3.sql_one(
        db_url, "SELECT lifecycle_status FROM tasks WHERE id=?", (task["id"],)
    ) == "ready"
    assert queue_items(client, team) == []
    assert s3.sql_one(
        db_url, "SELECT count(*) FROM worker_pool_queue WHERE task_id=?", (task["id"],)
    ) == 0


def test_rw03_06_daemon_abandon_recovers_and_reclaims(client, db_url):
    team = s3.team(client)
    task, entry, daemon, claimed = claimed_task(client, team, "rw36")
    current = s3.get_task(client, team["developer_token"], task["id"])
    s3.transition(client, team, current, "start_execution", "ready", "rw36", actor="worker_token")

    abandoned = daemon.abandon()
    assert abandoned["ok"], abandoned
    assert daemon.active_lease is None
    assert s3.sql_one(
        db_url, "SELECT lifecycle_status FROM tasks WHERE id=?", (task["id"],)
    ) == "ready"
    items = queue_items(client, team)
    assert len(items) == 1
    assert items[0]["last_requeue_reason"] == "voluntary_release"

    reclaimed = daemon.poll_once(project_id=team["project"]["id"], ttl_seconds=300)
    assert reclaimed["ok"], reclaimed
    assert reclaimed["lease"]["fencing_token"] == 2
    assert reclaimed["entry"]["entry_id"] == items[0]["entry_id"]
