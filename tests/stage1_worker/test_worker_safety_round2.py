import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from control_plane.db import Database
from control_plane.service import DomainError, LedgerService
from tests.stage1_worker.test_worker_service import acquire, bootstrap


@pytest.fixture
def service():
    with tempfile.TemporaryDirectory(
        prefix="imperial-worker-safety-", ignore_cleanup_errors=True
    ) as directory:
        database = Database(f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}")
        database.migrate()
        ledger = LedgerService(database, offline_seconds=30, lease_ttl_seconds=5)
        try:
            yield ledger
        finally:
            database.dispose()


def _audit_actions(ledger, actor):
    return [
        item["action"]
        for item in ledger.list_audit(
            actor,
            project_id=None,
            object_type=None,
            object_id=None,
            actor_id=None,
            limit=500,
        )
    ]


def test_invalid_worker_limits_are_rejected_and_audited(service):
    env = bootstrap(service)
    before = len(service.list_workers(env["governor"]))
    invalid_values = [
        {},
        None,
        {"cpu_percent": 80},
        {"memory_mb": float("nan")},
        {"memory_mb": float("inf")},
        {"memory_mb": -5},
        {"memory_mb": "many"},
        {"memory_mb": True},
        {"cpu_percent": 101},
        {"unknown_key": 1},
    ]
    for index, limits in enumerate(invalid_values):
        with pytest.raises(DomainError) as excinfo:
            service.create_worker(
                env["worker"],
                name=f"invalid-{index}",
                capabilities=[],
                resource_limits=limits,
                idempotency_key=f"invalid-{index}",
            )
        assert excinfo.value.code == "invalid_resource_limit", limits
        assert excinfo.value.status_code == 422
    assert len(service.list_workers(env["governor"])) == before
    assert _audit_actions(service, env["governor"]).count("worker.resource_limit.rejected") >= 10


def test_memory_only_worker_gets_finite_cpu_default_and_inherits(service):
    env = bootstrap(service)
    worker = service.create_worker(
        env["worker"],
        name="memory-only",
        capabilities=[],
        resource_limits={"memory_mb": 100},
        idempotency_key="memory-only-worker",
    )["worker"]
    assert worker["resource_limits"]["memory_mb"] == 100
    assert worker["resource_limits"]["cpu_percent"] == 100

    instance = service.register_worker_instance(
        env["worker"],
        worker["id"],
        boot_id="memory-only-boot",
        capabilities=[],
        resource_limits={},
        idempotency_key="memory-only-instance",
    )["instance"]
    assert instance["resource_limits"]["memory_mb"] == 100
    assert instance["resource_limits"]["cpu_percent"] == 100

    exceeded = service.heartbeat_instance(
        env["worker"],
        instance["instance_id"],
        status="online",
        metrics={"host_memory_used_mb": 99999, "host_cpu_percent": 1},
        idempotency_key="memory-only-over",
    )
    assert exceeded["instance"]["status"] == "resource_exceeded"


def test_instance_limits_only_tighten_authoritative_worker(service):
    env = bootstrap(service)
    worker = service.create_worker(
        env["worker"],
        name="inherit-worker",
        capabilities=[],
        resource_limits={"memory_mb": 128, "cpu_percent": 50},
        idempotency_key="inherit-worker",
    )["worker"]
    instance = service.register_worker_instance(
        env["worker"],
        worker["id"],
        boot_id="inherit-boot",
        capabilities=[],
        resource_limits={"memory_mb": 999999, "cpu_percent": 90},
        idempotency_key="inherit-instance",
    )["instance"]
    assert instance["resource_limits"]["memory_mb"] == 128
    assert instance["resource_limits"]["cpu_percent"] == 50


def test_invalid_instance_limits_are_rejected_without_half_write(service):
    env = bootstrap(service)
    worker = service.create_worker(
        env["worker"],
        name="strict-instance",
        capabilities=[],
        resource_limits={"memory_mb": 100},
        idempotency_key="strict-instance-worker",
    )["worker"]
    with pytest.raises(DomainError) as excinfo:
        service.register_worker_instance(
            env["worker"],
            worker["id"],
            boot_id="strict-boot",
            capabilities=[],
            resource_limits={"memory_mb": -1},
            idempotency_key="strict-instance",
        )
    assert excinfo.value.code == "invalid_resource_limit"
    assert service.list_worker_instances(env["worker"], worker["id"]) == []
    assert "worker.instance.resource_limit.rejected" in _audit_actions(
        service, env["governor"]
    )


def test_zero_limit_is_valid_and_strict(service):
    env = bootstrap(service)
    worker = service.create_worker(
        env["worker"],
        name="zero-limit",
        capabilities=[],
        resource_limits={"memory_mb": 0},
        idempotency_key="zero-worker",
    )["worker"]
    instance = service.register_worker_instance(
        env["worker"],
        worker["id"],
        boot_id="zero-boot",
        capabilities=[],
        resource_limits={"memory_mb": 0},
        idempotency_key="zero-instance",
    )["instance"]
    online = service.heartbeat_instance(
        env["worker"],
        instance["instance_id"],
        status="online",
        metrics={"host_memory_used_mb": 0, "host_cpu_percent": 0},
        idempotency_key="zero-beat",
    )
    assert online["instance"]["status"] == "online"
    exceeded = service.heartbeat_instance(
        env["worker"],
        instance["instance_id"],
        status="online",
        metrics={"host_memory_used_mb": 1, "host_cpu_percent": 0},
        idempotency_key="zero-beat-over",
    )
    assert exceeded["instance"]["status"] == "resource_exceeded"


def test_direct_renew_rejected_after_offline_and_persisted():
    with tempfile.TemporaryDirectory(
        prefix="imperial-renew-offline-", ignore_cleanup_errors=True
    ) as directory:
        db_url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        first = Database(db_url)
        first.migrate()
        ledger = LedgerService(first, offline_seconds=1, lease_ttl_seconds=60)
        env = bootstrap(ledger)
        bundle = acquire(ledger, env)
        time.sleep(1.2)
        with pytest.raises(DomainError) as excinfo:
            ledger.renew_lease(
                env["worker"],
                bundle["lease"]["lease_id"],
                epoch=bundle["lease"]["epoch"],
                ttl_seconds=60,
                idempotency_key="direct-renew-offline",
            )
        assert excinfo.value.code in {"lease_revoked", "worker_offline"}
        first.dispose()

        second = Database(db_url)
        try:
            reopened = LedgerService(second, offline_seconds=1, lease_ttl_seconds=60)
            instance = reopened.get_worker_instance(
                env["worker"], env["instance"]["instance_id"]
            )
            assert instance["status"] == "offline"
            lease = reopened.get_lease(env["worker"], bundle["lease"]["lease_id"])
            assert lease["status"] == "revoked"
            actions = _audit_actions(reopened, env["governor"])
            assert "worker.instance.offline" in actions
            assert "lease.revoked" in actions
            assert "lease.renew.rejected" in actions
        finally:
            second.dispose()


def test_direct_attempt_write_rejected_after_offline_and_persisted():
    with tempfile.TemporaryDirectory(
        prefix="imperial-write-offline-", ignore_cleanup_errors=True
    ) as directory:
        db_url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        first = Database(db_url)
        first.migrate()
        ledger = LedgerService(first, offline_seconds=1, lease_ttl_seconds=60)
        env = bootstrap(ledger)
        bundle = acquire(ledger, env)
        time.sleep(1.2)
        with pytest.raises(DomainError) as excinfo:
            ledger.transition_attempt(
                env["worker"],
                bundle["attempt"]["id"],
                expected_status="pending",
                status="running",
                evidence={},
                lease_id=bundle["lease"]["lease_id"],
                lease_epoch=bundle["lease"]["epoch"],
                idempotency_key="direct-write-offline",
            )
        assert excinfo.value.code in {"lease_revoked", "worker_offline"}
        first.dispose()

        second = Database(db_url)
        try:
            reopened = LedgerService(second, offline_seconds=1, lease_ttl_seconds=60)
            assert reopened.get_lease(
                env["worker"], bundle["lease"]["lease_id"]
            )["status"] == "revoked"
            actions = _audit_actions(reopened, env["governor"])
            assert "attempt.transition.rejected" in actions
        finally:
            second.dispose()


def test_superseded_instance_cannot_resume_or_heartbeat(service):
    env = bootstrap(service)
    bundle = acquire(service, env)
    new = service.register_worker_instance(
        env["worker"],
        env["worker_row"]["id"],
        boot_id="newer-boot",
        capabilities=[],
        resource_limits={"memory_mb": 65536},
        idempotency_key="newer-boot",
    )["instance"]
    assert new["status"] == "online"

    with pytest.raises(DomainError) as excinfo:
        service.resume_worker_instance(
            env["worker"], env["instance"]["instance_id"], idempotency_key="resume-old"
        )
    assert excinfo.value.code == "instance_superseded"
    assert excinfo.value.status_code == 409

    with pytest.raises(DomainError) as excinfo:
        service.heartbeat_instance(
            env["worker"],
            env["instance"]["instance_id"],
            status="online",
            metrics={"memory_mb": 1},
            idempotency_key="heartbeat-old",
        )
    assert excinfo.value.code == "worker_offline"

    instances = service.list_worker_instances(env["worker"], env["worker_row"]["id"])
    assert [row["status"] for row in instances if row["status"] == "online"] == ["online"]
    assert service.get_lease(env["worker"], bundle["lease"]["lease_id"])["status"] == "revoked"
    assert "worker.instance.status.rejected" in _audit_actions(service, env["governor"])


def test_concurrent_heartbeat_cannot_revive_superseded_instance(service):
    env = bootstrap(service)
    old_instance_id = env["instance"]["instance_id"]
    barrier = threading.Barrier(3)

    def beat(index):
        barrier.wait(timeout=10)
        try:
            return service.heartbeat_instance(
                env["worker"],
                old_instance_id,
                status="online",
                metrics={"host_memory_used_mb": 1, "host_cpu_percent": 1, "disk_used_mb": 100},
                idempotency_key=f"race-heartbeat-{index}",
            )
        except DomainError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(beat, index) for index in range(3)]
        new = service.register_worker_instance(
            env["worker"],
            env["worker_row"]["id"],
            boot_id="race-new",
            capabilities=[],
            resource_limits={"memory_mb": 65536, "cpu_percent": 100},
            idempotency_key="race-new",
        )["instance"]
        results = [future.result(timeout=20) for future in futures]
    assert new["status"] == "online"
    instances = service.list_worker_instances(env["worker"], env["worker_row"]["id"])
    online = [row for row in instances if row["status"] == "online"]
    assert len(online) == 1
    assert online[0]["instance_id"] == new["instance_id"]
    assert any(
        isinstance(result, str)
        and result in {"worker_offline", "instance_superseded", "instance_state_conflict"}
        for result in results
    )
