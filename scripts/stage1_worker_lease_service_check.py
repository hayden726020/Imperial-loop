from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from control_plane.db import Database  # noqa: E402
from control_plane.service import DomainError, LedgerService  # noqa: E402


def expect_error(code: str, func) -> None:
    try:
        func()
    except DomainError as exc:
        assert exc.code == code, f"expected {code}, got {exc.code}"
    else:
        raise AssertionError(f"expected DomainError {code}")


def main() -> int:
    with tempfile.TemporaryDirectory(
        prefix="imperial-worker-service-", ignore_cleanup_errors=True
    ) as directory:
        database = Database(f"sqlite:///{(Path(directory) / 'ledger.db').as_posix()}")
        database.migrate()
        service = LedgerService(database, offline_seconds=1, lease_ttl_seconds=5)
        try:
            governor_payload, governor_token = service.bootstrap_actor("checks-governor")
            governor = service.authenticate(governor_token)
            worker_token = service.create_actor(
                governor, name="Worker", actor_type="worker_service"
            )["token"]
            worker = service.authenticate(worker_token)
            agent = service.authenticate(
                service.create_actor(governor, name="Agent", actor_type="agent_service")["token"]
            )
            developer = service.authenticate(
                service.create_actor(governor, name="Dev", actor_type="developer")["token"]
            )

            project = service.create_project(
                governor, name="P", description="", idempotency_key="p"
            )["project"]
            for actor in (worker, agent, developer):
                service.add_member(
                    governor,
                    project["id"],
                    actor_id=actor.actor_id,
                    project_role=actor.actor_type,
                    idempotency_key=f"m-{actor.actor_id}",
                )
            worker_row = service.create_worker(
                worker,
                name="worker-a",
                capabilities=["python"],
                resource_limits={"memory_mb": 8192},
                idempotency_key="w",
            )["worker"]
            instance = service.register_worker_instance(
                worker,
                worker_row["id"],
                boot_id="boot-a",
                capabilities=["python"],
                resource_limits={"memory_mb": 8192},
                idempotency_key="i",
            )["instance"]
            again = service.register_worker_instance(
                worker,
                worker_row["id"],
                boot_id="boot-a",
                capabilities=["python"],
                resource_limits={"memory_mb": 8192},
                idempotency_key="i2",
            )["instance"]
            assert again["instance_id"] == instance["instance_id"]
            print("PASS instance registration idempotent")

            beat = service.heartbeat_instance(
                worker,
                instance["instance_id"],
                status="online",
                metrics={"memory_mb": 128, "cpu_percent": 1},
                idempotency_key="b1",
            )
            assert beat["instance"]["last_metrics"]["memory_mb"] == 128
            print("PASS instance heartbeat")

            task = service.create_task(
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
            task = service.transition_task(
                developer,
                task["task"]["id"],
                transition="ready",
                expected_lifecycle_status="draft",
                expected_version=task["task"]["version"],
                payload={},
                idempotency_key="t-ready",
            )["task"]

            bundle = service.acquire_lease(
                worker,
                task["id"],
                worker_id=worker_row["id"],
                worker_instance_id=instance["instance_id"],
                revision_id=task["current_revision_id"],
                ttl_seconds=5,
                idempotency_key="l1",
            )
            lease = bundle["lease"]
            attempt = bundle["attempt"]
            assert lease["epoch"] == 1 and attempt["status"] == "pending"
            print("PASS lease acquire creates pending attempt")

            expect_error(
                "lease_conflict",
                lambda: service.acquire_lease(
                    worker,
                    task["id"],
                    worker_id=worker_row["id"],
                    worker_instance_id=instance["instance_id"],
                    revision_id=task["current_revision_id"],
                    ttl_seconds=5,
                    idempotency_key="l2",
                ),
            )
            print("PASS duplicate active lease rejected")

            expect_error(
                "lease_required",
                lambda: service.transition_attempt(
                    worker,
                    attempt["id"],
                    expected_status="pending",
                    status="running",
                    evidence={},
                    lease_id=None,
                    lease_epoch=None,
                    idempotency_key="tr-missing",
                ),
            )
            expect_error(
                "stale_epoch",
                lambda: service.transition_attempt(
                    agent,
                    attempt["id"],
                    expected_status="pending",
                    status="running",
                    evidence={},
                    lease_id=lease["lease_id"],
                    lease_epoch=99,
                    idempotency_key="tr-stale",
                ),
            )
            print("PASS missing/stale lease rejected")

            renamed = service.patch_task(
                developer,
                task["id"],
                expected_revision_no=1,
                title="T2",
                goal=None,
                priority=None,
                difficulty=None,
                acceptance_criteria=None,
                constraints=None,
                idempotency_key="patch",
            )["task"]
            revoked = service.get_lease(worker, lease["lease_id"])
            assert revoked["status"] == "revoked"
            assert revoked["revoked_reason"] == "revision_superseded"
            print("PASS revision update revokes lease")

            task = service.transition_task(
                developer,
                renamed["id"],
                transition="cancel",
                expected_lifecycle_status="ready",
                expected_version=renamed["version"],
                payload={},
                idempotency_key="cancel",
            )["task"]
            print("PASS task still readable after superseded lease")

            task2 = service.create_task(
                developer,
                project_id=project["id"],
                title="T2",
                goal="limits",
                priority="P1",
                difficulty="D2",
                acceptance_criteria=[],
                constraints=[],
                idempotency_key="t2",
            )
            task2 = service.transition_task(
                developer,
                task2["task"]["id"],
                transition="ready",
                expected_lifecycle_status="draft",
                expected_version=task2["task"]["version"],
                payload={},
                idempotency_key="t2-ready",
            )["task"]
            bundle2 = service.acquire_lease(
                worker,
                task2["id"],
                worker_id=worker_row["id"],
                worker_instance_id=instance["instance_id"],
                revision_id=task2["current_revision_id"],
                ttl_seconds=5,
                idempotency_key="l3",
            )
            limited = service.heartbeat_instance(
                worker,
                instance["instance_id"],
                status="online",
                metrics={"memory_mb": 99999},
                idempotency_key="b-limit",
            )
            assert limited["instance"]["status"] == "resource_exceeded"
            assert service.get_lease(worker, bundle2["lease"]["lease_id"])["revoked_reason"] == "resource_exceeded"
            print("PASS hard limit revokes lease")

            expect_error(
                "resource_exceeded",
                lambda: service.heartbeat_instance(
                    worker,
                    instance["instance_id"],
                    status="online",
                    metrics={},
                    idempotency_key="b-limit-2",
                ),
            )
            service.resume_worker_instance(worker, instance["instance_id"], idempotency_key="resume")
            print("PASS resource_exceeded requires resume")

            service.heartbeat_instance(
                worker,
                instance["instance_id"],
                status="online",
                metrics={},
                idempotency_key="b-resume",
            )
            time.sleep(1.2)
            service.sweep_state()
            old = service.get_worker_instance(worker, instance["instance_id"])
            assert old["status"] == "offline", old
            print("PASS silent instance sweeps to offline")
            print(json.dumps({"status": "ok"}, ensure_ascii=False))
            return 0
        finally:
            database.dispose()


if __name__ == "__main__":
    raise SystemExit(main())