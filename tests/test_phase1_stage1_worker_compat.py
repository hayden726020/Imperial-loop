"""阶段 1 worker 向后兼容回归单测（legacy difficulty 规范化 + transition_attempt 校验顺序）。

覆盖两部分行为：
1. create_task / patch_task 对 Stage 1 英文难度别名的规范化，同时保留跨维混填
   (dmr_dimension_conflation_rejected) 与非法值 (invalid_difficulty) 的既有拒绝语义。
2. transition_attempt 的校验顺序：被 patch_task 撤销的旧租约返回 lease_revoked；
   活跃租约若对应过期修订仍返回 revision_mismatch。
"""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from control_plane.db import Database
from control_plane.models import Task, TaskRevision
from control_plane.service import DomainError, LedgerService


def _prepare(ledger):
    _, token = ledger.bootstrap_actor("svc-governor")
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
        worker,
        instance["instance_id"],
        status="online",
        metrics={"host_cpu_percent": 1, "host_memory_used_mb": 100, "disk_used_mb": 100},
        idempotency_key="beat",
    )
    return {
        "governor": governor,
        "worker": worker,
        "agent": agent,
        "developer": developer,
        "project": project,
        "worker_row": worker_row,
        "instance": instance,
    }


def _create_task(ledger, env, difficulty, key="task"):
    return ledger.create_task(
        env["developer"],
        project_id=env["project"]["id"],
        title="T",
        goal="g",
        priority="P1",
        difficulty=difficulty,
        acceptance_criteria=[],
        constraints=[],
        idempotency_key=key,
    )


def _create_ready_task(ledger, env, difficulty="D2"):
    task = _create_task(ledger, env, difficulty, key="task-ready")
    return ledger.transition_task(
        env["developer"],
        task["task"]["id"],
        transition="ready",
        expected_lifecycle_status="draft",
        expected_version=task["task"]["version"],
        payload={},
        idempotency_key="task-ready-transition",
    )["task"]


def _acquire(ledger, env, task):
    return ledger.acquire_lease(
        env["worker"],
        task["id"],
        worker_id=env["worker_row"]["id"],
        worker_instance_id=env["instance"]["instance_id"],
        revision_id=task["current_revision_id"],
        ttl_seconds=60,
        idempotency_key="lease-1",
    )


class Stage1WorkerCompatTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p1-compat-", ignore_cleanup_errors=True
        )
        self.addCleanup(self._tmp.cleanup)
        database = Database(
            f"sqlite:///{(Path(self._tmp.name) / 'ledger.db').as_posix()}"
        )
        database.migrate()
        self.addCleanup(database.dispose)
        self.service = LedgerService(database, offline_seconds=30, lease_ttl_seconds=5)
        self.env = _prepare(self.service)

    def test_create_task_normalizes_legacy_difficulty(self):
        mapping = [
            ("low", "D1"),
            ("easy", "D1"),
            ("medium", "D2"),
            ("normal", "D2"),
            ("high", "D3"),
            ("hard", "D4"),
        ]
        for alias, expected in mapping:
            with self.subTest(alias=alias):
                result = _create_task(
                    self.service, self.env, alias, key=f"task-{alias}"
                )
                self.assertEqual(result["task"]["difficulty"], expected)
                with self.service.database.session() as session:
                    stored = session.get(Task, result["task"]["id"])
                    self.assertEqual(stored.difficulty, expected)

    def test_create_task_keeps_standard_difficulty(self):
        for standard in ("D1", "D2", "D3", "D4"):
            with self.subTest(standard=standard):
                result = _create_task(
                    self.service, self.env, standard, key=f"std-{standard}"
                )
                self.assertEqual(result["task"]["difficulty"], standard)

    def test_patch_task_normalizes_legacy_difficulty(self):
        task = _create_ready_task(self.service, self.env)
        result = self.service.patch_task(
            self.env["developer"],
            task["id"],
            expected_revision_no=1,
            title=None,
            goal=None,
            priority=None,
            difficulty="high",
            acceptance_criteria=None,
            constraints=None,
            idempotency_key="patch-diff",
        )
        self.assertEqual(result["task"]["difficulty"], "D3")
        with self.service.database.session() as session:
            stored = session.get(Task, task["id"])
            self.assertEqual(stored.difficulty, "D3")

    def test_create_task_cross_dimension_difficulty_rejected(self):
        for bad in ("M1", "M2", "M3", "R0", "R1", "R2", "R3"):
            with self.subTest(bad=bad):
                with self.assertRaises(DomainError) as ctx:
                    _create_task(self.service, self.env, bad)
                self.assertEqual(
                    ctx.exception.code, "dmr_dimension_conflation_rejected"
                )
                self.assertEqual(ctx.exception.status_code, 422)

    def test_create_task_invalid_difficulty_rejected(self):
        for bad in ("T1", "bogus", "D5"):
            with self.subTest(bad=bad):
                with self.assertRaises(DomainError) as ctx:
                    _create_task(self.service, self.env, bad)
                self.assertEqual(ctx.exception.code, "invalid_difficulty")
                self.assertEqual(ctx.exception.status_code, 422)

    def test_patch_task_cross_dimension_difficulty_rejected(self):
        task = _create_ready_task(self.service, self.env)
        with self.assertRaises(DomainError) as ctx:
            self.service.patch_task(
                self.env["developer"],
                task["id"],
                expected_revision_no=1,
                title=None,
                goal=None,
                priority=None,
                difficulty="M2",
                acceptance_criteria=None,
                constraints=None,
                idempotency_key="patch-bad",
            )
        self.assertEqual(ctx.exception.code, "dmr_dimension_conflation_rejected")
        self.assertEqual(ctx.exception.status_code, 422)

    def test_transition_attempt_revoked_lease_returns_lease_revoked(self):
        task = _create_ready_task(self.service, self.env)
        bundle = _acquire(self.service, self.env, task)
        lease = bundle["lease"]
        attempt = bundle["attempt"]
        self.service.patch_task(
            self.env["developer"],
            task["id"],
            expected_revision_no=1,
            title="T2",
            goal=None,
            priority=None,
            difficulty=None,
            acceptance_criteria=None,
            constraints=None,
            idempotency_key="patch-revoke",
        )
        revoked = self.service.get_lease(self.env["worker"], lease["lease_id"])
        self.assertEqual(revoked["status"], "revoked")
        self.assertEqual(revoked["revoked_reason"], "revision_superseded")
        with self.assertRaises(DomainError) as ctx:
            self.service.transition_attempt(
                self.env["worker"],
                attempt["id"],
                expected_status="pending",
                status="running",
                evidence={},
                lease_id=lease["lease_id"],
                lease_epoch=lease["epoch"],
                idempotency_key="tr-revoked",
            )
        self.assertEqual(ctx.exception.code, "lease_revoked")

    def test_transition_attempt_active_lease_stale_revision_returns_revision_mismatch(self):
        task = _create_ready_task(self.service, self.env)
        bundle = _acquire(self.service, self.env, task)
        lease = bundle["lease"]
        attempt = bundle["attempt"]
        ts = datetime.now(timezone.utc).isoformat()
        with self.service.database.session() as session, session.begin():
            current = session.get(Task, task["id"])
            rev2 = TaskRevision(
                id="REV-manual-stale-2",
                task_id=current.id,
                revision_no=2,
                title=current.title,
                goal=current.goal,
                constraints=[],
                acceptance_criteria=[],
                created_by=current.created_by,
                created_at=ts,
                content_hash="manual-stale-revision",
            )
            session.add(rev2)
            session.flush()
            current.current_revision_id = rev2.id
            current.current_revision_no = 2
        with self.assertRaises(DomainError) as ctx:
            self.service.transition_attempt(
                self.env["worker"],
                attempt["id"],
                expected_status="pending",
                status="running",
                evidence={},
                lease_id=lease["lease_id"],
                lease_epoch=lease["epoch"],
                idempotency_key="tr-stale-rev",
            )
        self.assertEqual(ctx.exception.code, "revision_mismatch")
        self.assertEqual(ctx.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
