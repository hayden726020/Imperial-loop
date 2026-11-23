import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from control_plane.db import Database
from control_plane.service import DomainError, LedgerService

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def service():
    with tempfile.TemporaryDirectory(
        prefix="imperial-worker-service-", ignore_cleanup_errors=True
    ) as directory:
        database = Database(f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}")
        database.migrate()
        ledger = LedgerService(database, offline_seconds=30, lease_ttl_seconds=5)
        try:
            yield ledger
        finally:
            database.dispose()


def bootstrap(ledger):
    _, token = ledger.bootstrap_actor("service-governor")
    governor = ledger.authenticate(token)
    worker = ledger.authenticate(
        ledger.create_actor(governor, name="Worker", actor_type="worker_service")["token"]
    )
    agent = ledger.authenticate(
        ledger.create_actor(governor, name="Agent", actor_type="agent_service")["token"]
    )
    developer = ledger.authenticate(
        ledger.create_actor(governor, name="Dev", actor_type="developer")["token"]
    )
    project = ledger.create_project(
        governor, name="P", description="", idempotency_key="p"
    )["project"]
    for actor in (worker, agent, developer):
        ledger.add_member(
            governor,
            project["id"],
            actor_id=actor.actor_id,
            project_role=actor.actor_type,
            idempotency_key=f"m-{actor.actor_id}",
        )
    worker_row = ledger.create_worker(
        worker,
        name="worker-a",
        capabilities=["python"],
        resource_limits={"memory_mb": 8192, "disk_mb": 10240, "slots": 1},
        idempotency_key="w",
    )["worker"]
    instance = ledger.register_worker_instance(
        worker,
        worker_row["id"],
        boot_id="boot-a",
        capabilities=["python"],
        resource_limits={"memory_mb": 8192},
        idempotency_key="i",
    )["instance"]
    ledger.heartbeat_instance(
        worker, instance["instance_id"], status="online",
        metrics={"host_cpu_percent": 1, "host_memory_used_mb": 100,
                 "disk_used_mb": 100}, idempotency_key="initial-beat",
    )
    task = ledger.create_task(
        developer,
        project_id=project["id"],
        title="T",
        goal="lease",
        priority="P1",
        difficulty="D2",
        acceptance_criteria=[],
        constraints=[],
        idempotency_key="t",
    )
    task = ledger.transition_task(
        developer,
        task["task"]["id"],
        transition="ready",
        expected_lifecycle_status="draft",
        expected_version=task["task"]["version"],
        payload={},
        idempotency_key="t-ready",
    )["task"]
    return {
        "governor": governor,
        "worker": worker,
        "agent": agent,
        "developer": developer,
        "project": project,
        "worker_row": worker_row,
        "instance": instance,
        "task": task,
    }


def acquire(ledger, env, key="lease-1"):
    return ledger.acquire_lease(
        env["worker"],
        env["task"]["id"],
        worker_id=env["worker_row"]["id"],
        worker_instance_id=env["instance"]["instance_id"],
        revision_id=env["task"]["current_revision_id"],
        ttl_seconds=5,
        idempotency_key=key,
    )


@pytest.mark.parametrize("missing", ["disk_mb", "slots", "cpu_percent", "memory_mb"])
def test_legacy_incomplete_limits_cannot_acquire(service, missing):
    from control_plane.models import Worker
    env = bootstrap(service)
    with service.database.session() as session, session.begin():
        row = session.get(Worker, env["worker_row"]["id"])
        row.resource_limits = {k: v for k, v in row.resource_limits.items() if k != missing}
    with pytest.raises(DomainError):
        acquire(service, env)


def test_zero_slots_cannot_acquire(service):
    from control_plane.models import Worker
    env = bootstrap(service)
    with service.database.session() as session, session.begin():
        row = session.get(Worker, env["worker_row"]["id"])
        row.resource_limits = {**row.resource_limits, "slots": 0}
    with pytest.raises(DomainError) as error:
        acquire(service, env)
    assert error.value.code == "resource_slot_exceeded"


@pytest.mark.parametrize("metrics", [{}, {"cpu_percent": 101, "memory_mb": 1, "disk_used_mb": 1},
    {"cpu_percent": 1, "memory_mb": 99999, "disk_used_mb": 1},
    {"cpu_percent": 1, "memory_mb": 1, "disk_used_mb": 99999}])
def test_latest_resources_must_allow_lease(service, metrics):
    from control_plane.models import WorkerInstance, ExecutionLease
    from sqlalchemy import select, func
    env = bootstrap(service)
    with service.database.session() as session, session.begin():
        row = session.get(WorkerInstance, env["instance"]["instance_id"])
        row.last_metrics = metrics
    with pytest.raises(DomainError) as error:
        acquire(service, env)
    assert error.value.code == "resource_exceeded"
    with service.database.session() as session:
        assert session.scalar(select(func.count()).select_from(ExecutionLease)) == 0


@pytest.mark.parametrize("extra", [{"disk_mb": 1000000000}, {"slots": 50}])
def test_instance_cannot_add_undeclared_resource(service, extra):
    env = bootstrap(service)
    worker = service.create_worker(env["worker"], name="incomplete", capabilities=[],
        resource_limits={"memory_mb": 100}, idempotency_key="incomplete")["worker"]
    with pytest.raises(DomainError) as error:
        service.register_worker_instance(env["worker"], worker["id"], boot_id="extra",
            capabilities=[], resource_limits=extra, idempotency_key="extra")
    assert error.value.code == "invalid_resource_limit"


def test_instance_registration_is_idempotent(service):
    env = bootstrap(service)
    again = service.register_worker_instance(
        env["worker"],
        env["worker_row"]["id"],
        boot_id="boot-a",
        capabilities=["python"],
        resource_limits={"memory_mb": 8192},
        idempotency_key="i-2",
    )["instance"]
    assert again["instance_id"] == env["instance"]["instance_id"]
    assert len(service.list_worker_instances(env["worker"], env["worker_row"]["id"])) == 1


def test_lease_is_single_primary_and_creates_attempt(service):
    env = bootstrap(service)
    bundle = acquire(service, env)
    assert bundle["lease"]["epoch"] == 1
    assert bundle["attempt"]["status"] == "pending"
    with pytest.raises(DomainError) as excinfo:
        acquire(service, env, key="lease-2")
    assert excinfo.value.code == "lease_conflict"


def test_attempt_transition_requires_live_lease(service):
    env = bootstrap(service)
    bundle = acquire(service, env)
    lease = bundle["lease"]
    with pytest.raises(DomainError) as excinfo:
        service.transition_attempt(
            env["worker"],
            bundle["attempt"]["id"],
            expected_status="pending",
            status="running",
            evidence={},
            lease_id=None,
            lease_epoch=None,
            idempotency_key="tr-1",
        )
    assert excinfo.value.code == "lease_required"

    transitioned = service.transition_attempt(
        env["worker"],
        bundle["attempt"]["id"],
        expected_status="pending",
        status="running",
        evidence={},
        lease_id=lease["lease_id"],
        lease_epoch=lease["epoch"],
        idempotency_key="tr-2",
    )["attempt"]
    assert transitioned["status"] == "running"

    done = service.transition_attempt(
        env["worker"],
        bundle["attempt"]["id"],
        expected_status="running",
        status="succeeded",
        evidence={},
        lease_id=lease["lease_id"],
        lease_epoch=lease["epoch"],
        idempotency_key="tr-3",
    )["attempt"]
    assert done["status"] == "succeeded"
    assert service.get_lease(env["worker"], lease["lease_id"])["status"] == "released"


def test_revision_update_revokes_active_lease(service):
    env = bootstrap(service)
    bundle = acquire(service, env)
    service.patch_task(
        env["developer"],
        env["task"]["id"],
        expected_revision_no=1,
        title="T2",
        goal=None,
        priority=None,
        difficulty=None,
        acceptance_criteria=None,
        constraints=None,
        idempotency_key="patch",
    )
    lease = service.get_lease(env["worker"], bundle["lease"]["lease_id"])
    assert lease["status"] == "revoked"
    assert lease["revoked_reason"] == "revision_superseded"
    with pytest.raises(DomainError) as excinfo:
        service.transition_attempt(
            env["worker"],
            bundle["attempt"]["id"],
            expected_status="pending",
            status="running",
            evidence={},
            lease_id=lease["lease_id"],
            lease_epoch=lease["epoch"],
            idempotency_key="tr-superseded",
        )
    assert excinfo.value.code == "lease_revoked"


def test_hard_limit_revokes_lease_and_requires_resume(service):
    env = bootstrap(service)
    acquire(service, env)
    beat = service.heartbeat_instance(
        env["worker"],
        env["instance"]["instance_id"],
        status="online",
        metrics={"memory_mb": 99999},
        idempotency_key="beat-limit",
    )
    assert beat["instance"]["status"] == "resource_exceeded"
    with pytest.raises(DomainError) as excinfo:
        service.heartbeat_instance(
            env["worker"],
            env["instance"]["instance_id"],
            status="online",
            metrics={},
            idempotency_key="beat-limit-2",
        )
    assert excinfo.value.code == "resource_exceeded"
    resumed = service.resume_worker_instance(
        env["worker"], env["instance"]["instance_id"], idempotency_key="resume"
    )["instance"]
    assert resumed["status"] == "online"


def test_legacy_attempt_entry_is_closed(service):
    env = bootstrap(service)
    with pytest.raises(DomainError) as excinfo:
        service.create_attempt(
            env["worker"],
            env["task"]["id"],
            revision_id=env["task"]["current_revision_id"],
            worker_id=env["worker_row"]["id"],
            lease_id=None,
            idempotency_key="legacy",
        )
    assert excinfo.value.code == "lease_required"


def test_concurrent_lease_acquire_has_single_winner(service):
    env = bootstrap(service)
    barrier = threading.Barrier(4)

    def attempt(index):
        barrier.wait(timeout=10)
        try:
            acquire(service, env, key=f"lease-concurrent-{index}")
            return "ok", None
        except DomainError as exc:
            return "error", exc.code

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))

    assert sum(1 for kind, _ in results if kind == "ok") == 1, results
    assert all(
        code in {"lease_conflict", "resource_slot_exceeded"}
        for kind, code in results if kind == "error"
    ), results
    leases = [bundle for kind, bundle in results if kind == "ok"]
    assert leases


def test_expired_lease_rejects_transition_then_sweeps(service):
    env = bootstrap(service)
    bundle = service.acquire_lease(
        env["worker"],
        env["task"]["id"],
        worker_id=env["worker_row"]["id"],
        worker_instance_id=env["instance"]["instance_id"],
        revision_id=env["task"]["current_revision_id"],
        ttl_seconds=2,
        idempotency_key="lease-short",
    )
    time.sleep(2.2)
    with pytest.raises(DomainError) as excinfo:
        service.transition_attempt(
            env["worker"],
            bundle["attempt"]["id"],
            expected_status="pending",
            status="running",
            evidence={},
            lease_id=bundle["lease"]["lease_id"],
            lease_epoch=bundle["lease"]["epoch"],
            idempotency_key="tr-expired",
        )
    assert excinfo.value.code == "lease_expired"
    service.sweep_state()
    assert service.get_lease(env["worker"], bundle["lease"]["lease_id"])["status"] == "expired"


def test_restart_preserves_leases_and_audit():
    with tempfile.TemporaryDirectory(
        prefix="imperial-worker-restart-", ignore_cleanup_errors=True
    ) as directory:
        db_url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        first = Database(db_url)
        first.migrate()
        ledger = LedgerService(first, offline_seconds=30, lease_ttl_seconds=60)
        env = bootstrap(ledger)
        bundle = acquire(ledger, env)
        first.dispose()

        second = Database(db_url)
        try:
            ledger2 = LedgerService(second, offline_seconds=30, lease_ttl_seconds=60)
            lease = ledger2.get_lease(env["worker"], bundle["lease"]["lease_id"])
            assert lease["status"] == "active"
            assert lease["epoch"] == 1
            attempt = ledger2.get_attempt(env["worker"], bundle["attempt"]["id"])
            assert attempt["status"] == "pending"
            events = ledger2.list_audit(
                env["governor"],
                project_id=env["project"]["id"],
                object_type=None,
                object_id=None,
                actor_id=None,
                limit=200,
            )
            assert any(item["action"] == "lease.acquired" for item in events)
            migration_files = sorted((ROOT / "migrations").glob("*.sql"))
            state = second.schema_state()
            assert state["schema_version"] == migration_files[-1].stem
            assert state["migrations"] == len(migration_files)
        finally:
            second.dispose()


def test_cross_project_lease_is_forbidden(service):
    env = bootstrap(service)
    other = service.create_project(
        env["governor"], name="Other", description="", idempotency_key="other-project"
    )["project"]
    task = service.create_task(
        env["governor"],
        project_id=other["id"],
        title="Other task",
        goal="cross project",
        priority="P2",
        difficulty="D2",
        acceptance_criteria=[],
        constraints=[],
        idempotency_key="other-task",
    )
    task = service.transition_task(
        env["governor"],
        task["task"]["id"],
        transition="ready",
        expected_lifecycle_status="draft",
        expected_version=task["task"]["version"],
        payload={},
        idempotency_key="other-ready",
    )["task"]
    with pytest.raises(DomainError) as excinfo:
        service.acquire_lease(
            env["worker"],
            task["id"],
            worker_id=env["worker_row"]["id"],
            worker_instance_id=env["instance"]["instance_id"],
            revision_id=task["current_revision_id"],
            ttl_seconds=30,
            idempotency_key="cross-lease",
        )
    assert excinfo.value.code == "forbidden"
    assert excinfo.value.status_code == 403


def test_attempt_transition_rejects_other_project_actor(service):
    env = bootstrap(service)
    bundle = acquire(service, env)
    with pytest.raises(DomainError) as excinfo:
        service.transition_attempt(
            env["agent"],
            bundle["attempt"]["id"],
            expected_status="pending",
            status="running",
            evidence={},
            lease_id=bundle["lease"]["lease_id"],
            lease_epoch=bundle["lease"]["epoch"],
            idempotency_key="stolen-lease",
        )
    assert excinfo.value.code == "forbidden"
    assert excinfo.value.status_code == 403


def test_worker_level_heartbeat_is_closed(service):
    env = bootstrap(service)
    with pytest.raises(DomainError) as excinfo:
        service.heartbeat(
            env["worker"],
            env["worker_row"]["id"],
            status="online",
            metrics={},
            idempotency_key="legacy-heartbeat",
        )
    assert excinfo.value.code == "worker_heartbeat_deprecated"
    assert excinfo.value.status_code == 409


def test_instance_cannot_raise_authoritative_limits(service):
    env = bootstrap(service)
    limited = service.create_worker(
        env["worker"],
        name="limited",
        capabilities=[],
        resource_limits={"memory_mb": 100, "cpu_percent": 50, "slots": 2},
        idempotency_key="limited-worker",
    )["worker"]
    instance = service.register_worker_instance(
        env["worker"],
        limited["id"],
        boot_id="limited-boot",
        capabilities=[],
        resource_limits={"memory_mb": 999999, "cpu_percent": 100, "slots": 1},
        idempotency_key="limited-instance",
    )["instance"]
    assert instance["resource_limits"]["memory_mb"] == 100
    assert instance["resource_limits"]["cpu_percent"] == 50
    beat = service.heartbeat_instance(
        env["worker"],
        instance["instance_id"],
        status="online",
        metrics={"memory_mb": 5000, "cpu_percent": 10},
        idempotency_key="raise-limit-beat",
    )
    assert beat["instance"]["status"] == "resource_exceeded"


def test_heartbeat_missing_and_invalid_metrics_are_conservative(service):
    env = bootstrap(service)
    limited = service.create_worker(
        env["worker"],
        name="metrics-limited",
        capabilities=[],
        resource_limits={"memory_mb": 100},
        idempotency_key="metrics-worker",
    )["worker"]
    instance = service.register_worker_instance(
        env["worker"],
        limited["id"],
        boot_id="metrics-boot",
        capabilities=[],
        resource_limits={"memory_mb": 100},
        idempotency_key="metrics-instance",
    )["instance"]

    missing = service.heartbeat_instance(
        env["worker"],
        instance["instance_id"],
        status="online",
        metrics={},
        idempotency_key="missing-metrics",
    )
    assert missing["instance"]["status"] == "resource_exceeded"

    for index, value in enumerate([-1, float("nan"), float("inf"), "8"]):
        service.resume_worker_instance(
            env["worker"], instance["instance_id"], idempotency_key=f"resume-{index}"
        )
        beat = service.heartbeat_instance(
            env["worker"],
            instance["instance_id"],
            status="online",
            metrics={"memory_mb": value},
            idempotency_key=f"invalid-metrics-{index}",
        )
        assert beat["instance"]["status"] == "resource_exceeded", value


def test_instance_slots_are_clamped_to_worker_limit(service):
    env = bootstrap(service)
    slotted = service.create_worker(
        env["worker"],
        name="slotted",
        capabilities=[],
        resource_limits={"memory_mb": 100, "cpu_percent": 100, "slots": 1},
        idempotency_key="slots-worker",
    )["worker"]
    instance = service.register_worker_instance(
        env["worker"],
        slotted["id"],
        boot_id="slots-boot",
        capabilities=[],
        resource_limits={"slots": 2},
        idempotency_key="slots-instance",
    )["instance"]
    assert instance["resource_limits"]["slots"] == 1


def test_new_boot_offlines_old_instance_and_revokes_lease(service):
    env = bootstrap(service)
    bundle = acquire(service, env)
    new_instance = service.register_worker_instance(
        env["worker"],
        env["worker_row"]["id"],
        boot_id="boot-b",
        capabilities=["python"],
        resource_limits={"memory_mb": 8192},
        idempotency_key="boot-b",
    )["instance"]
    assert new_instance["status"] == "online"
    old = service.get_worker_instance(env["worker"], env["instance"]["instance_id"])
    assert old["status"] == "offline"
    lease = service.get_lease(env["worker"], bundle["lease"]["lease_id"])
    assert lease["status"] == "revoked"
    assert lease["revoked_reason"] == "new_boot"
    with pytest.raises(DomainError) as excinfo:
        service.heartbeat_instance(
            env["worker"],
            env["instance"]["instance_id"],
            status="online",
            metrics={"memory_mb": 100},
            idempotency_key="old-boot-revive",
        )
    assert excinfo.value.code == "worker_offline"


def test_concurrent_instance_registration_keeps_one_online(service):
    env = bootstrap(service)
    barrier = threading.Barrier(2)

    def register(index):
        barrier.wait(timeout=10)
        try:
            service.register_worker_instance(
                env["worker"],
                env["worker_row"]["id"],
                boot_id=f"race-boot-{index}",
                capabilities=[],
                resource_limits={"memory_mb": 8192},
                idempotency_key=f"race-{index}",
            )
            return "ok"
        except DomainError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(register, range(2)))
    assert "ok" in results, results

    instances = service.list_worker_instances(env["worker"], env["worker_row"]["id"])
    online = [row for row in instances if row["status"] == "online"]
    assert len(online) == 1, instances


def test_sweep_persists_offline_and_renew_rejects_after_reopen():
    with tempfile.TemporaryDirectory(
        prefix="imperial-worker-sweep-", ignore_cleanup_errors=True
    ) as directory:
        db_url = f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}"
        first = Database(db_url)
        first.migrate()
        ledger = LedgerService(first, offline_seconds=1, lease_ttl_seconds=60)
        env = bootstrap(ledger)
        bundle = acquire(ledger, env)
        time.sleep(1.2)
        instances = ledger.list_worker_instances(
            env["worker"], env["worker_row"]["id"]
        )
        assert instances[0]["status"] == "offline"
        assert ledger.get_lease(env["worker"], bundle["lease"]["lease_id"])["status"] == "revoked"
        first.dispose()

        second = Database(db_url)
        try:
            ledger2 = LedgerService(second, offline_seconds=1, lease_ttl_seconds=60)
            stored = ledger2.get_worker_instance(env["worker"], env["instance"]["instance_id"])
            assert stored["status"] == "offline"
            with pytest.raises(DomainError) as excinfo:
                ledger2.renew_lease(
                    env["worker"],
                    bundle["lease"]["lease_id"],
                    epoch=bundle["lease"]["epoch"],
                    ttl_seconds=60,
                    idempotency_key="renew-after-offline",
                )
            assert excinfo.value.code == "lease_revoked"
        finally:
            second.dispose()


def test_task_execution_transition_requires_lease_owner(service):
    env = bootstrap(service)
    task = env["task"]
    with pytest.raises(DomainError) as excinfo:
        service.transition_task(
            env["agent"],
            task["id"],
            transition="start_execution",
            expected_lifecycle_status="ready",
            expected_version=task["version"],
            payload={},
            idempotency_key="agent-direct-run",
        )
    assert excinfo.value.code == "lease_required"

    bundle = acquire(service, env)
    with pytest.raises(DomainError) as excinfo:
        service.transition_task(
            env["agent"],
            task["id"],
            transition="start_execution",
            expected_lifecycle_status="ready",
            expected_version=task["version"],
            payload={},
            idempotency_key="agent-leased-run",
        )
    assert excinfo.value.code == "forbidden"

    for label, actor in (("developer", env["developer"]), ("supreme", env["governor"])):
        with pytest.raises(DomainError) as excinfo:
            service.transition_task(
                actor,
                task["id"],
                transition="start_execution",
                expected_lifecycle_status="ready",
                expected_version=task["version"],
                payload={},
                idempotency_key=f"{label}-leased-run",
            )
        assert excinfo.value.code == "forbidden", label

    running = service.transition_task(
        env["worker"],
        task["id"],
        transition="start_execution",
        expected_lifecycle_status="ready",
        expected_version=task["version"],
        payload={},
        idempotency_key="worker-start",
    )["task"]
    assert running["execution_status"] == "running"
    attempt = service.get_attempt(env["worker"], bundle["attempt"]["id"])
    assert attempt["status"] == "running"

    finished = service.transition_task(
        env["worker"],
        task["id"],
        transition="execution_succeeded",
        expected_lifecycle_status="running",
        expected_version=running["version"],
        payload={},
        idempotency_key="worker-done",
    )["task"]
    assert finished["execution_status"] == "succeeded"
    assert service.get_lease(env["worker"], bundle["lease"]["lease_id"])["status"] == "released"


def test_revision_supersede_blocks_task_execution(service):
    env = bootstrap(service)
    task = env["task"]
    acquire(service, env)
    patched = service.patch_task(
        env["developer"],
        task["id"],
        expected_revision_no=1,
        title="T2",
        goal=None,
        priority=None,
        difficulty=None,
        acceptance_criteria=None,
        constraints=None,
        idempotency_key="supersede-patch",
    )["task"]
    with pytest.raises(DomainError) as excinfo:
        service.transition_task(
            env["developer"],
            task["id"],
            transition="start_execution",
            expected_lifecycle_status="ready",
            expected_version=patched["version"],
            payload={},
            idempotency_key="supersede-run",
        )
    assert excinfo.value.code == "lease_required"


def test_worker_visibility_is_project_scoped(service):
    env = bootstrap(service)
    acquire(service, env)
    visible = service.list_workers(env["developer"], env["project"]["id"])
    assert [row["id"] for row in visible] == [env["worker_row"]["id"]]

    other = service.create_project(
        env["governor"], name="Empty", description="", idempotency_key="empty-project"
    )["project"]
    service.add_member(
        env["governor"],
        other["id"],
        actor_id=env["developer"].actor_id,
        project_role="developer",
        idempotency_key="empty-member",
    )
    assert service.list_workers(env["developer"], other["id"]) == []
    with pytest.raises(DomainError) as excinfo:
        service.list_workers(env["developer"])
    assert excinfo.value.code == "forbidden"
