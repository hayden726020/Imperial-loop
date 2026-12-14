import sqlite3
import threading
from pathlib import Path

import pytest

from control_plane.service import DomainError
from tests.stage1 import test_ledger as h
from tests.stage3_worker_fencing import helpers as s3

ROOT = Path(__file__).resolve().parents[2]


def test_mig01_seven_migrations_and_schema_version(client):
    health = client.get("/health").json()
    stems = sorted(path.stem for path in (ROOT / "migrations").glob("*.sql"))
    assert stems == [
        "001_initial",
        "002_ledger_v01",
        "003_worker_leases_v02",
        "004_xingbu_acceptance",
        "005_admission_dispatch",
        "006_git_merge_cabinet",
        "007_worker_fencing_handoff",
        "008_worker_pool_queue",
        "009_multimodule_ci_merge_tier",
        "010_bug_lifecycle_ledger",
        "011_release_rollback_ledger",
        "012_org_governance_ledger",
        "013_knowledge_skill_ledger",
        "014_phase1_d3d4_core_contracts",
        "015_phase1_rbac_mandates",
        "016_phase1_budget_engine",
        "017_phase1_lifecycle_and_adr08",
        "018_phase2_runtime_router_gui",
        "019_phase3_event_communication",
        "020_phase4_memory_context",
        "021_phase5_autonomy_selfhealing",
        "022_phase6_governance_delivery",
        "023_phase7_gui_observability",
    ]
    assert health["migrations"] == 23
    assert health["schema_version"] == "023_phase7_gui_observability"


def test_fen01_token_is_monotonic_and_echoed(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "fen01")
    worker_id, instance_id = s3.spawn_worker(client, team, "fen01")

    first = s3.acquire_ok(client, team, task, worker_id, instance_id, "fen01-a")
    assert first["lease"]["fencing_token"] == 1
    assert first["lease"]["epoch"] == 1
    assert first["attempt"]["fencing_token"] == 1
    released = s3.post(
        client, team["worker_token"],
        f"/api/v1/leases/{first['lease']['lease_id']}/release",
        {"epoch": 1, "fencing_token": 1}, "fen01-release-a",
    )
    assert released.status_code == 200

    second = s3.acquire_ok(client, team, task, worker_id, instance_id, "fen01-b")
    assert second["lease"]["fencing_token"] == 2
    assert s3.sql_one(
        db_url,
        "SELECT fencing_token FROM execution_attempts WHERE id=?",
        (second["attempt"]["id"],),
    ) == 2


def test_fen02_fen03_unique_index_and_monotonic_trigger(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "fen02")
    worker_id, instance_id = s3.spawn_worker(client, team, "fen02")
    first = s3.acquire_ok(client, team, task, worker_id, instance_id, "fen02-a")
    with pytest.raises(sqlite3.IntegrityError):
        s3.sql_exec(
            db_url,
            "UPDATE execution_leases SET fencing_token=0 WHERE lease_id=?",
            (first["lease"]["lease_id"],),
        )


def test_fen04_fen05_fen06_old_credentials_and_attempts(client):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "fen04")
    worker_id, instance_id = s3.spawn_worker(client, team, "fen04")
    first = s3.acquire_ok(client, team, task, worker_id, instance_id, "fen04-a")
    lease = first["lease"]
    attempt = first["attempt"]

    stale = s3.post(
        client, team["worker_token"],
        f"/api/v1/leases/{lease['lease_id']}/renew",
        {"epoch": 1, "ttl_seconds": 300}, "fen04-renew-stale",
    )
    assert stale.status_code == 200

    stale_epoch = s3.post(
        client, team["worker_token"],
        f"/api/v1/leases/{lease['lease_id']}/renew",
        {"epoch": 99, "ttl_seconds": 300}, "fen04-renew-bad-epoch",
    )
    assert stale_epoch.status_code == 409
    assert stale_epoch.json()["error"]["code"] == "stale_epoch"

    token_mismatch = s3.post(
        client, team["worker_token"],
        f"/api/v1/leases/{lease['lease_id']}/renew",
        {"epoch": 1, "fencing_token": 2, "ttl_seconds": 300}, "fen04-renew-token-mismatch",
    )
    assert token_mismatch.status_code == 422

    revoked = s3.post(
        client, team["developer_token"],
        f"/api/v1/leases/{lease['lease_id']}/revoke",
        {"reason": "owner_pause"}, "fen04-revoke",
    )
    assert revoked.status_code == 200

    after_revoke = s3.post(
        client, team["worker_token"],
        f"/api/v1/leases/{lease['lease_id']}/renew",
        {"epoch": 1, "ttl_seconds": 300}, "fen04-renew-revoked",
    )
    assert after_revoke.status_code == 409
    assert after_revoke.json()["error"]["code"] == "lease_revoked"

    attempt_blocked = s3.attempt_transition(
        client, team["worker_token"], attempt["id"],
        {"expected_status": "running", "status": "succeeded", "evidence": {}},
        "fen04-attempt-revoked", lease_id=lease["lease_id"], epoch=1,
    )
    assert attempt_blocked.status_code == 409
    assert attempt_blocked.json()["error"]["code"] == "lease_revoked"


def test_fen06b_invalid_attempt_transition(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "fen06b")
    worker_id, instance_id = s3.spawn_worker(client, team, "fen06b")
    first = s3.acquire_ok(client, team, task, worker_id, instance_id, "fen06b-a")
    s3.sql_exec(
        db_url,
        "UPDATE execution_attempts SET status='failed' WHERE id=?",
        (first["attempt"]["id"],),
    )
    invalid = s3.attempt_transition(
        client, team["worker_token"], first["attempt"]["id"],
        {"expected_status": "running", "status": "succeeded", "evidence": {}},
        "fen06b-invalid", lease_id=first["lease"]["lease_id"], epoch=1,
    )
    assert invalid.status_code == 409
    assert invalid.json()["error"]["code"] == "invalid_attempt_transition"


def test_fen07_fen08_delivery_fencing_paths(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "fen07")
    worker_id, instance_id = s3.spawn_worker(client, team, "fen07")
    first = s3.acquire_ok(client, team, task, worker_id, instance_id, "fen07-a")
    task = s3.succeed_attempt(
        client, team, task, "fen07"
    )

    compatible = s3.deliver(client, team, task, first["attempt"]["id"], "fen07-plain")
    assert compatible.status_code == 200

    stale_token = s3.deliver(
        client, team, task, first["attempt"]["id"], "fen07-stale", token=99
    )
    assert stale_token.status_code == 409
    assert stale_token.json()["error"]["code"] == "stale_fencing_token"

    pending_task = s3.create_ready_task(client, team, "fen07-b")
    pending = s3.acquire_ok(client, team, pending_task, worker_id, instance_id, "fen07-b")
    not_ready = s3.deliver(
        client, team, pending_task, pending["attempt"]["id"], "fen07-pending", token=1
    )
    assert not_ready.status_code == 409
    assert not_ready.json()["error"]["code"] == "attempt_not_ready"


def _run_threads(count, target):
    barrier = threading.Barrier(count)
    results = []
    lock = threading.Lock()

    def worker(index):
        barrier.wait()
        try:
            target(index)
            outcome = "ok"
        except DomainError as exc:
            outcome = exc.code
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return results


def test_con01_same_task_single_winner(client, db_url):
    team = h.setup_team(client)
    task = s3.create_ready_task(client, team, "con01")
    worker_id, instance_id = s3.spawn_worker(client, team, "con01")
    service = s3.service_of(client)
    actor = service.authenticate(team["worker_token"])

    def run(index):
        service.acquire_lease(
            actor, task["id"], worker_id=worker_id, worker_instance_id=instance_id,
            revision_id=task["current_revision_id"], ttl_seconds=300,
            idempotency_key=f"con01-{index}",
        )

    results = _run_threads(4, run)
    assert results.count("ok") == 1, results
    assert all(code == "lease_conflict" for code in results if code != "ok"), results
    assert s3.sql_one(
        db_url,
        "SELECT count(*) FROM execution_leases WHERE task_id=? AND status='active'",
        (task["id"],),
    ) == 1
    assert s3.sql_one(
        db_url,
        "SELECT count(DISTINCT fencing_token) FROM execution_leases WHERE task_id=?",
        (task["id"],),
    ) == s3.sql_one(
        db_url,
        "SELECT count(*) FROM execution_leases WHERE task_id=?",
        (task["id"],),
    )


def test_con02_same_instance_single_winner(client, db_url):
    team = h.setup_team(client)
    first_task = s3.create_ready_task(client, team, "con02-a")
    second_task = s3.create_ready_task(client, team, "con02-b")
    worker_id, instance_id = s3.spawn_worker(client, team, "con02")
    service = s3.service_of(client)
    actor = service.authenticate(team["worker_token"])
    tasks = [first_task, second_task]

    def run(index):
        task = tasks[index]
        service.acquire_lease(
            actor, task["id"], worker_id=worker_id, worker_instance_id=instance_id,
            revision_id=task["current_revision_id"], ttl_seconds=300,
            idempotency_key=f"con02-{index}",
        )

    results = _run_threads(2, run)
    assert results.count("ok") == 1, results
    assert s3.sql_one(
        db_url,
        "SELECT count(*) FROM execution_leases WHERE worker_instance_id=? AND status='active'",
        (instance_id,),
    ) == 1


def test_con03_worker_never_oversells_slots(client, db_url):
    """单实例单在线不变量下，同 worker 新 boot 接管旧实例并回收旧租约。

    因此 worker 同时 active 租约恒 <= slots；本用例验证接管语义与 active<=1。
    """
    team = h.setup_team(client)
    service = s3.service_of(client)
    actor = service.authenticate(team["worker_token"])
    worker = service.create_worker(
        actor, name="w3-slots", capabilities=["git"],
        resource_limits={"cpu_percent": 80, "memory_mb": 8192, "disk_mb": 10240, "slots": 2},
        idempotency_key="con03-worker",
    )["worker"]
    first_instance = service.register_worker_instance(
        actor, worker["id"], boot_id="boot-con03-a", capabilities=["git"],
        resource_limits={"cpu_percent": 80, "memory_mb": 8192},
        idempotency_key="con03-instance-a",
    )["instance"]
    service.heartbeat_instance(
        actor, first_instance["instance_id"], status="online",
        metrics={"cpu_percent": 1, "memory_mb": 100, "disk_used_mb": 100},
        idempotency_key="con03-beat-a",
    )
    first_task = s3.create_ready_task(client, team, "con03-a")
    service.acquire_lease(
        actor, first_task["id"], worker_id=worker["id"],
        worker_instance_id=first_instance["instance_id"],
        revision_id=first_task["current_revision_id"], ttl_seconds=300,
        idempotency_key="con03-lease-a",
    )

    second_instance = service.register_worker_instance(
        actor, worker["id"], boot_id="boot-con03-b", capabilities=["git"],
        resource_limits={"cpu_percent": 80, "memory_mb": 8192},
        idempotency_key="con03-instance-b",
    )["instance"]
    service.heartbeat_instance(
        actor, second_instance["instance_id"], status="online",
        metrics={"cpu_percent": 1, "memory_mb": 100, "disk_used_mb": 100},
        idempotency_key="con03-beat-b",
    )
    assert s3.sql_one(
        db_url,
        "SELECT status FROM worker_instances WHERE instance_id=?",
        (first_instance["instance_id"],),
    ) == "offline"
    assert s3.sql_one(
        db_url,
        "SELECT revoked_reason FROM execution_leases WHERE task_id=?",
        (first_task["id"],),
    ) == "new_boot"

    second_task = s3.create_ready_task(client, team, "con03-b")
    service.acquire_lease(
        actor, second_task["id"], worker_id=worker["id"],
        worker_instance_id=second_instance["instance_id"],
        revision_id=second_task["current_revision_id"], ttl_seconds=300,
        idempotency_key="con03-lease-b",
    )
    assert s3.sql_one(
        db_url,
        "SELECT count(*) FROM execution_leases WHERE worker_id=? AND status='active'",
        (worker["id"],),
    ) == 1