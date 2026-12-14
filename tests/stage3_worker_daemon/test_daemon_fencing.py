import sqlite3
import threading
import time

import pytest

from control_plane.worker.client import WorkerClientError
from control_plane.worker.daemon import WorkerDaemon
from tests.stage1 import test_ledger as h
from tests.stage3_worker_daemon import helpers as s3


def test_daemon01_normal_cycle(client, db_url):
    team = s3.team(client)
    task = s3.ready_task(client, team, "d01")
    daemon = s3.make_daemon(client, team, "d01")
    daemon.start()
    daemon.beat()
    claim = daemon.claim(task["id"], revision_id=task["current_revision_id"], ttl_seconds=300)
    assert claim["ok"], claim
    lease = claim["lease"]
    attempt = claim["attempt"]
    assert lease["fencing_token"] == lease["epoch"] == 1

    renewed = daemon.client.renew_lease(
        lease["lease_id"], epoch=1, ttl_seconds=300, fencing_token=1,
        idempotency_key="d01-renew",
    )
    assert renewed["status"] == "active"
    assert renewed["fencing_token"] == 1

    assert daemon.execute(lambda abort: {"ran": True})["ok"]
    assert daemon.finish_success({"summary": "done"})["ok"]
    assert daemon.active_lease is None
    assert s3.sql_one(
        db_url, "SELECT status FROM execution_attempts WHERE id=?", (attempt["id"],)
    ) == "succeeded"
    assert s3.sql_one(
        db_url, "SELECT status FROM execution_leases WHERE lease_id=?", (lease["lease_id"],)
    ) == "released"

    delivered = s3.submit_delivery(
        client, team["developer_token"], task, attempt["id"], 1, "d01-delivery"
    )
    assert delivered["delivery"]["delivery_id"]


def test_daemon02_brain_split_handoff_and_self_abort(client, db_url):
    team = s3.team(client)
    task = s3.ready_task(client, team, "d02")
    worker_a = s3.make_daemon(client, team, "d02-a")
    worker_a.start()
    worker_a.beat()
    claim_a = worker_a.claim(
        task["id"], revision_id=task["current_revision_id"], ttl_seconds=300
    )
    assert claim_a["ok"], claim_a
    assert worker_a.execute(lambda abort: None)["ok"]

    s3.make_stale(db_url, worker_a.instance_id)
    s3.service_of(client).sweep_state()
    try:
        worker_a.beat()
    except WorkerClientError:
        pass
    assert worker_a.abort_event.is_set()
    assert worker_a.abort_count == 1
    assert worker_a.active_lease is None
    assert worker_a.last_abort["code"] in {"worker_offline", "lease_revoked"}
    assert s3.sql_one(
        db_url, "SELECT lifecycle_status FROM tasks WHERE id=?", (task["id"],)
    ) == "ready"

    with pytest.raises(WorkerClientError) as renew_error:
        worker_a.client.renew_lease(
            claim_a["lease"]["lease_id"], epoch=1, ttl_seconds=300,
            fencing_token=1, idempotency_key="d02-a-renew",
        )
    assert renew_error.value.code == "lease_revoked"
    with pytest.raises(WorkerClientError) as transition_error:
        worker_a.client.transition_attempt(
            claim_a["attempt"]["id"],
            lease_id=claim_a["lease"]["lease_id"],
            lease_epoch=1,
            expected_status="running",
            status="succeeded",
            evidence={},
            fencing_token=1,
            idempotency_key="d02-a-transition",
        )
    assert transition_error.value.code == "lease_revoked"
    with pytest.raises(WorkerClientError) as old_delivery:
        s3.submit_delivery(
            client, team["developer_token"], task, claim_a["attempt"]["id"], 1,
            "d02-a-old-delivery",
        )
    assert old_delivery.value.code in {"attempt_not_ready", "attempt_superseded"}

    worker_b = s3.make_daemon(client, team, "d02-b")
    worker_b.start()
    worker_b.beat()
    refreshed = s3.get_task(client, team["developer_token"], task["id"])
    claim_b = worker_b.claim(
        refreshed["id"], revision_id=refreshed["current_revision_id"], ttl_seconds=300
    )
    assert claim_b["ok"], claim_b
    assert claim_b["lease"]["fencing_token"] == 2
    assert worker_b.execute(lambda abort: None)["ok"]
    assert worker_b.finish_success({})["ok"]
    delivered = s3.submit_delivery(
        client, team["developer_token"], refreshed, claim_b["attempt"]["id"], 2,
        "d02-b-delivery",
    )
    assert delivered["delivery"]["delivery_id"]

    handoffs = s3.worker_client(
        client, team["tester_token"]
    ).list_lease_handoffs(task["id"])["items"]
    assert len(handoffs) == 1, handoffs
    assert handoffs[0]["from_fencing_token"] == 1
    assert handoffs[0]["to_fencing_token"] == 2
    assert handoffs[0]["handoff_reason"] == "worker_offline"


def test_daemon03_resource_exceeded_and_recovery(client, db_url):
    team = s3.team(client)
    task = s3.ready_task(client, team, "d03")
    metrics = {"cpu_percent": 1, "memory_mb": 100, "disk_used_mb": 10}
    limits = {"cpu_percent": 10, "memory_mb": 2048, "disk_mb": 2048, "slots": 1}
    worker_a = s3.make_daemon(
        client, team, "d03-a", limits=limits,
        metrics_provider=lambda _limits: dict(metrics),
    )
    worker_a.start()
    worker_a.beat()
    claim = worker_a.claim(task["id"], revision_id=task["current_revision_id"], ttl_seconds=300)
    assert claim["ok"], claim
    assert worker_a.execute(lambda abort: None)["ok"]

    metrics["cpu_percent"] = 99
    response = worker_a.beat()
    assert response["instance"]["status"] == "resource_exceeded"
    assert worker_a.abort_event.is_set()
    assert worker_a.can_claim() is False
    assert s3.sql_one(
        db_url, "SELECT status FROM execution_leases WHERE lease_id=?",
        (claim["lease"]["lease_id"],),
    ) == "revoked"
    assert s3.sql_one(
        db_url, "SELECT lifecycle_status FROM tasks WHERE id=?", (task["id"],)
    ) == "ready"

    metrics["cpu_percent"] = 1
    worker_a.client.resume(worker_a.instance_id, idempotency_key="d03-resume")
    worker_a.beat()
    assert worker_a.can_claim() is True

    refreshed = s3.get_task(client, team["developer_token"], task["id"])
    claim_b = worker_a.claim(
        refreshed["id"], revision_id=refreshed["current_revision_id"], ttl_seconds=300
    )
    assert claim_b["ok"], claim_b
    assert claim_b["lease"]["fencing_token"] == 2
    assert worker_a.execute(lambda abort: None)["ok"]
    assert worker_a.finish_success({})["ok"]
    s3.submit_delivery(
        client, team["developer_token"], refreshed, claim_b["attempt"]["id"], 2,
        "d03-delivery",
    )


def test_daemon04_two_daemons_concurrent_claim(client, db_url):
    team = s3.team(client)
    task = s3.ready_task(client, team, "d04")
    daemon_a = s3.make_daemon(client, team, "d04-a")
    daemon_b = s3.make_daemon(client, team, "d04-b")
    daemon_a.start()
    daemon_a.beat()
    daemon_b.start()
    daemon_b.beat()
    barrier = threading.Barrier(2)
    results = []
    lock = threading.Lock()

    def run(daemon, key):
        barrier.wait()
        outcome = daemon.claim(
            task["id"], revision_id=task["current_revision_id"], ttl_seconds=300,
            idempotency_key=f"d04-{key}",
        )
        with lock:
            results.append(outcome)

    threads = [
        threading.Thread(target=run, args=(daemon_a, "a")),
        threading.Thread(target=run, args=(daemon_b, "b")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    wins = [item for item in results if item.get("ok")]
    losses = [item for item in results if not item.get("ok")]
    assert len(wins) == 1, results
    assert [item["code"] for item in losses] == ["lease_conflict"], results
    assert not daemon_a.abort_event.is_set()
    assert not daemon_b.abort_event.is_set()
    assert s3.sql_one(
        db_url,
        "SELECT count(*) FROM execution_leases WHERE task_id=? AND status='active'",
        (task["id"],),
    ) == 1


def test_neg_d1_lease_expired_triggers_abort(client, db_url):
    team = s3.team(client)
    task = s3.ready_task(client, team, "negd1")
    daemon = s3.make_daemon(client, team, "negd1")
    daemon.start()
    daemon.beat()
    claim = daemon.claim(task["id"], revision_id=task["current_revision_id"], ttl_seconds=300)
    assert claim["ok"]
    assert daemon.execute(lambda abort: None)["ok"]
    s3.make_lease_expired(db_url, claim["lease"]["lease_id"])
    s3.service_of(client).sweep_state()
    with pytest.raises(WorkerClientError) as excinfo:
        daemon.client.renew_lease(
            claim["lease"]["lease_id"], epoch=1, ttl_seconds=300,
            fencing_token=1, idempotency_key="negd1-renew",
        )
    assert excinfo.value.code == "lease_expired"
    assert daemon.notify_loss(excinfo.value.code) is not None
    assert daemon.abort_event.is_set()


def test_neg_d2_stale_epoch_and_stale_fencing(client, db_url):
    team = s3.team(client)
    task = s3.ready_task(client, team, "negd2")
    daemon = s3.make_daemon(client, team, "negd2")
    daemon.start()
    daemon.beat()
    claim = daemon.claim(task["id"], revision_id=task["current_revision_id"], ttl_seconds=300)
    assert claim["ok"]
    with pytest.raises(WorkerClientError) as stale_epoch:
        daemon.client.renew_lease(
            claim["lease"]["lease_id"], epoch=99, ttl_seconds=300,
            fencing_token=99, idempotency_key="negd2-renew",
        )
    assert stale_epoch.value.code == "stale_epoch"
    with pytest.raises(WorkerClientError) as stale_token:
        daemon.client.transition_attempt(
            claim["attempt"]["id"],
            lease_id=claim["lease"]["lease_id"],
            lease_epoch=1,
            expected_status="pending",
            status="running",
            evidence={},
            fencing_token=2,
            idempotency_key="negd2-transition",
        )
    assert stale_token.value.code == "fencing_mismatch"
    assert daemon.notify_loss("stale_epoch") is not None
    assert daemon.abort_event.is_set()


def test_neg_d3_attempt_superseded_delivery_and_abort(client, db_url):
    team = s3.team(client)
    task = s3.ready_task(client, team, "negd3")
    daemon = s3.make_daemon(client, team, "negd3")
    daemon.start()
    daemon.beat()
    claim = daemon.claim(task["id"], revision_id=task["current_revision_id"], ttl_seconds=300)
    assert claim["ok"]
    assert daemon.execute(lambda abort: None)["ok"]
    assert daemon.finish_success({})["ok"]

    revoked = client.post(
        f"/api/v1/leases/{claim['lease']['lease_id']}/revoke",
        json={"reason": "owner_pause"},
        headers={**h.auth(team["developer_token"]), "Idempotency-Key": "negd3-revoke"},
    )
    assert revoked.status_code == 200

    reopened = s3.get_task(client, team["developer_token"], task["id"])
    assert reopened["lifecycle_status"] == "ready"
    worker_b = s3.make_daemon(client, team, "negd3-b")
    worker_b.start()
    worker_b.beat()
    claim_b = worker_b.claim(
        reopened["id"], revision_id=reopened["current_revision_id"], ttl_seconds=300
    )
    assert claim_b["ok"], claim_b
    assert claim_b["lease"]["fencing_token"] == 2

    with pytest.raises(WorkerClientError) as superseded:
        s3.submit_delivery(
            client, team["developer_token"], reopened, claim["attempt"]["id"], 1,
            "negd3-old-delivery",
        )
    assert superseded.value.code == "attempt_superseded"
    event = daemon.notify_loss(superseded.value.code)
    assert event is not None
    assert daemon.abort_event.is_set()
    assert daemon.last_abort["code"] == "attempt_superseded"


class _SlotClient:
    def acquire_lease(self, *args, **kwargs):
        raise WorkerClientError(409, "resource_slot_exceeded", "no slots")


def test_neg_d4_resource_slot_exceeded_is_structured():
    daemon = WorkerDaemon(_SlotClient(), worker_name="slot")
    daemon.worker_id = "WRK-SLOT"
    daemon.instance_id = "INS-SLOT"
    result = daemon.claim("TSK-SLOT", revision_id="REV-SLOT")
    assert result["ok"] is False
    assert result["code"] == "resource_slot_exceeded"
    assert daemon.abort_event.is_set() is False
    assert daemon.abort_count == 0


def test_neg_d5_not_ready_paths(client):
    team = s3.team(client)
    task = s3.ready_task(client, team, "negd5")
    daemon = s3.make_daemon(client, team, "negd5")
    daemon.start()
    daemon.beat()
    daemon._paused.set()
    assert daemon.can_claim() is False
    assert daemon.claim(
        task["id"], revision_id=task["current_revision_id"], ttl_seconds=300
    )["code"] == "not_ready"
    daemon._paused.clear()
    claim = daemon.claim(task["id"], revision_id=task["current_revision_id"], ttl_seconds=300)
    assert claim["ok"]
    again = daemon.claim(task["id"], revision_id=task["current_revision_id"], ttl_seconds=300)
    assert again["code"] == "not_ready"


def test_neg_d6_worker_delivery_forbidden(client):
    team = s3.team(client)
    task = s3.ready_task(client, team, "negd6")
    worker = s3.worker_client(client, team["worker_token"])
    with pytest.raises(WorkerClientError) as forbidden:
        worker.submit_git_delivery(
            task["id"],
            revision_id=task["current_revision_id"],
            revision_no=task["current_revision_no"],
            attempt_id="ATT-unknown",
            base_sha=s3.BASE,
            head_sha=s3.HEAD,
            branch_name=s3.BRANCH,
            worktree_ref=s3.WORKTREE_REF,
            changed_files=["control_plane/worker/daemon.py"],
            diff_summary="worker delivery must be forbidden",
            fencing_token=1,
            idempotency_key="negd6",
        )
    assert forbidden.value.code == "forbidden"
    assert forbidden.value.status_code == 403


class _AbortClient:
    def acquire_lease(self, *args, **kwargs):
        raise WorkerClientError(409, "lease_revoked", "lease vanished")


def test_lock01_abort_callback_runs_outside_claim_lock():
    observed = []
    daemon = WorkerDaemon(_AbortClient(), worker_name="lock01")
    daemon.worker_id = "WRK-LOCK"
    daemon.instance_id = "INS-LOCK"

    def on_abort(event):
        started = time.monotonic()
        claimable = daemon.can_claim()
        observed.append((event["code"], claimable, time.monotonic() - started))

    daemon.on_abort = on_abort
    result = {}
    thread = threading.Thread(
        target=lambda: result.update(
            daemon.claim("TSK-LOCK", revision_id="REV-LOCK")
        )
    )
    thread.start()
    thread.join(timeout=3)
    assert not thread.is_alive(), "on_abort ran while _claim_lock was held"
    assert result["ok"] is False
    assert result["code"] == "lease_revoked"
    assert observed and observed[0][0] == "lease_revoked"
    assert observed[0][1] is True
    assert observed[0][2] < 1.0
    assert daemon.abort_event.is_set()
    assert daemon.abort_count == 1


def test_lock01b_heartbeat_not_blocked_by_abort_callback(client):
    team = s3.team(client)
    entered = threading.Event()
    release = threading.Event()

    def on_abort(event):
        entered.set()
        release.wait(2)

    daemon = s3.make_daemon(client, team, "lock01b", on_abort=on_abort)
    daemon.start()
    daemon.beat()
    task = s3.ready_task(client, team, "lock01b")
    claim = daemon.claim(task["id"], revision_id=task["current_revision_id"], ttl_seconds=300)
    assert claim["ok"]

    thread = threading.Thread(target=lambda: daemon.notify_loss("lease_revoked"))
    thread.start()
    assert entered.wait(2)
    started = time.monotonic()
    daemon.beat()
    assert daemon.can_claim() is True
    assert time.monotonic() - started < 1.0
    release.set()
    thread.join(timeout=3)
    assert not thread.is_alive()


def test_daemon05_health_and_legacy_fake_client(client, db_url):
    health = client.get("/health").json()
    assert health["migrations"] == 23
    assert health["schema_version"] == "023_phase7_gui_observability"
    assert "009_multimodule_ci_merge_tier" in {row[0] for row in sqlite3.connect(db_url.removeprefix("sqlite:///")).execute("SELECT version FROM schema_migrations")}
    assert "010_bug_lifecycle_ledger" in {row[0] for row in sqlite3.connect(db_url.removeprefix("sqlite:///")).execute("SELECT version FROM schema_migrations")}
    assert "011_release_rollback_ledger" in {row[0] for row in sqlite3.connect(db_url.removeprefix("sqlite:///")).execute("SELECT version FROM schema_migrations")}
    assert "012_org_governance_ledger" in {row[0] for row in sqlite3.connect(db_url.removeprefix("sqlite:///")).execute("SELECT version FROM schema_migrations")}
    assert "013_knowledge_skill_ledger" in {row[0] for row in sqlite3.connect(db_url.removeprefix("sqlite:///")).execute("SELECT version FROM schema_migrations")}
    assert "020_phase4_memory_context" in {row[0] for row in sqlite3.connect(db_url.removeprefix("sqlite:///")).execute("SELECT version FROM schema_migrations")}
    assert "021_phase5_autonomy_selfhealing" in {row[0] for row in sqlite3.connect(db_url.removeprefix("sqlite:///")).execute("SELECT version FROM schema_migrations")}
    assert "022_phase6_governance_delivery" in {row[0] for row in sqlite3.connect(db_url.removeprefix("sqlite:///")).execute("SELECT version FROM schema_migrations")}
    assert "023_phase7_gui_observability" in {row[0] for row in sqlite3.connect(db_url.removeprefix("sqlite:///")).execute("SELECT version FROM schema_migrations")}

    from control_plane.worker.resources import host_limits_exceeded

    assert host_limits_exceeded({}, {}) is False
    assert host_limits_exceeded({"cpu_percent": 99}, {"cpu_percent": 50}) is True
    assert host_limits_exceeded({"cpu_percent": None}, {"cpu_percent": 50}) is False

    class FakeClient:
        def __init__(self):
            self.calls = []
            self.heartbeat_error = WorkerClientError(409, "worker_paused", "paused")

        def create_worker(self, **kwargs):
            self.calls.append("create_worker")
            return {"id": "WRK-1"}

        def register_instance(self, worker_id, **kwargs):
            self.calls.append("register_instance")
            return {"instance_id": "INS-1", "status": "online"}

        def heartbeat(self, instance_id, **kwargs):
            self.calls.append("heartbeat")
            raise self.heartbeat_error

        def offline(self, instance_id, **kwargs):
            self.calls.append("offline")
            return {"instance": {"status": "offline"}}

    daemon = WorkerDaemon(FakeClient(), worker_name="fake", heartbeat_interval=1)
    daemon.boot_id = "boot-fake"
    assert daemon.start()["instance_id"] == "INS-1"
    daemon.run(max_iterations=1)
    assert daemon._paused.is_set()
    daemon.stop()
    assert daemon.status == "offline"