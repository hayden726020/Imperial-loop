"""Phase 1 切片 A TDD 验收：Task/Agent 生命周期、旧租约门禁与认领补偿。

覆盖 P1-LC-POS-01、P1-LC-NEG-01、P1-LC-NEG-02、P1-LC-NEG-03、
P1-MIG-NEG-03、暂停/恢复门禁，以及 ADR-08 §7 认领外部执行器回调异常
后的独立 T2 补偿（禁止遗留悬挂租约/队列/预留）。

全部临时库使用 tempfile 隔离，零仓库写入。
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from control_plane.adapters.boundaries import (
    build_adapter_registry,
    build_default_adapter_registry,
)
from control_plane.db import Database
from control_plane.service import DomainError, LedgerService

_TS = "2026-12-04T00:00:00+00:00"
_BUDGET_ENVELOPE = {
    "max_concurrent_slots": 2,
    "max_calls": 10,
    "max_total_tokens": 20000,
    "max_cost_micros": 0,
}


class _FailExecutor:
    """外部执行器能力探测确定性抛错，用于验证认领补偿。"""

    def probe_capabilities(self):
        raise RuntimeError("executor capability probe failed")

    def start_turn(self, req):
        raise RuntimeError("not used")

    def cancel_turn(self, handle):
        raise RuntimeError("not used")

    def collect_usage(self, handle):
        raise RuntimeError("not used")


def _scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _execute(db_path: Path, sql: str, params: tuple = ()) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _build(tmp: Path) -> dict:
    db_path = tmp / "lifecycle.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    database = Database(db_url)
    database.migrate()
    service = LedgerService(database, offline_seconds=30.0, lease_ttl_seconds=120)

    _, gov_token = service.bootstrap_actor("Governor")
    governor = service.authenticate(gov_token)
    developer = service.authenticate(
        service.create_actor(governor, name="Dev", actor_type="developer")["token"]
    )
    agent = service.authenticate(
        service.create_actor(governor, name="Agent", actor_type="agent_service")["token"]
    )
    worker = service.authenticate(
        service.create_actor(governor, name="Worker", actor_type="worker_service")[
            "token"
        ]
    )

    project = service.create_project(
        governor, name="Lifecycle Project", description="lifecycle", idempotency_key="prj"
    )["project"]
    for member, role in (
        (developer, "developer"),
        (agent, "agent_service"),
        (worker, "worker_service"),
    ):
        service.add_member(
            governor,
            project["id"],
            actor_id=member.actor_id,
            project_role=role,
            idempotency_key=f"mem-{member.actor_id}",
        )

    def make_node(tag: str) -> tuple[dict, str]:
        row = service.create_worker(
            worker,
            name=f"wrk-{tag}",
            capabilities=["git"],
            resource_limits={
                "cpu_percent": 80,
                "memory_mb": 8192,
                "disk_mb": 10240,
                "slots": 2,
            },
            idempotency_key=f"wrk-{tag}",
        )["worker"]
        daemon = service.register_worker_instance(
            worker,
            row["id"],
            boot_id=f"boot-{tag}",
            capabilities=["git"],
            resource_limits={"cpu_percent": 80, "memory_mb": 8192, "slots": 2},
            idempotency_key=f"ins-{tag}",
        )["instance"]
        service.heartbeat_instance(
            worker,
            daemon["instance_id"],
            status="online",
            metrics={"cpu_percent": 5.0, "memory_mb": 256, "disk_used_mb": 200},
            idempotency_key=f"beat-{tag}",
        )
        return row, daemon["instance_id"]

    worker1, daemon1 = make_node("one")
    worker2, daemon2 = make_node("two")

    created = service.create_task(
        developer,
        project_id=project["id"],
        title="Lifecycle Task",
        goal="lifecycle",
        priority="P1",
        difficulty="D3",
        acceptance_criteria=["assert"],
        constraints=["scope"],
        idempotency_key="task",
    )["task"]
    task = service.transition_task(
        developer,
        created["id"],
        transition="ready",
        expected_lifecycle_status="draft",
        expected_version=created["version"],
        payload={},
        idempotency_key="task-ready",
    )["task"]

    profile = service.create_agent_profile(
        developer,
        project["id"],
        profile_key="prf",
        display_name="Profile",
        role_kind="coder",
        allowed_actions=["task.read"],
        allowed_tools=["read_file"],
        allowed_executors=["codex_cli"],
        allowed_path_prefixes=["control_plane/"],
        max_concurrent_instances=2,
        idempotency_key="prf",
    )["profile"]
    mandate = service.issue_task_mandate(
        developer,
        task["id"],
        revision_id=task["current_revision_id"],
        allowed_actions=["task.read"],
        allowed_tools=["read_file"],
        allowed_executors=["codex_cli"],
        allowed_path_prefixes=["control_plane/"],
        budget_envelope=_BUDGET_ENVELOPE,
        idempotency_key="mnd",
    )["mandate"]
    pool = service.create_budget_pool(
        developer,
        project["id"],
        pool_key="pool",
        max_concurrent_slots=2,
        max_calls=10,
        max_total_tokens=10000,
        max_cost_micros=0,
        enforce_token_cap=True,
        enforce_cost_cap=False,
        idempotency_key="pool",
    )["pool"]
    envelope = service.allocate_task_budget_envelope(
        developer,
        task["id"],
        pool_id=pool["id"],
        mandate_id=mandate["id"],
        parent_envelope_id=None,
        max_concurrent_slots=2,
        max_calls=5,
        max_total_tokens=3000,
        max_cost_micros=0,
        idempotency_key="env",
    )["envelope"]
    agent_instance = service.spawn_agent_instance(
        developer,
        project["id"],
        profile_id=profile["id"],
        node_id=worker1["id"],
        daemon_instance_id=daemon1,
        bound_task_id=task["id"],
        bound_mandate_id=mandate["id"],
        idempotency_key="spawn",
    )["agent_instance"]
    session = service.open_agent_session(
        worker,
        agent_instance["id"],
        executor_kind="codex_cli",
        task_id=task["id"],
        mandate_id=mandate["id"],
        idempotency_key="open",
    )["session"]

    entry_id = "WPQ-seed"
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA busy_timeout=15000")
    try:
        conn.execute(
            "INSERT INTO worker_pool_queue (id, project_id, task_id, revision_id, "
            "revision_no, priority, status, enqueued_at, claimed_lease_id, "
            "claimed_by_worker_id, cancel_reason, requeue_count, last_requeue_reason, "
            "last_requeue_at, created_by, version) VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                entry_id,
                project["id"],
                task["id"],
                task["current_revision_id"],
                task["current_revision_no"],
                "P1",
                "queued",
                _TS,
                None,
                None,
                None,
                0,
                None,
                None,
                developer.actor_id,
                1,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "tmp": tmp,
        "db_path": db_path,
        "database": database,
        "service": service,
        "governor": governor,
        "developer": developer,
        "agent": agent,
        "worker": worker,
        "project": project,
        "task": task,
        "profile": profile,
        "mandate": mandate,
        "pool": pool,
        "envelope": envelope,
        "agent_instance": agent_instance,
        "session": session,
        "worker1": worker1,
        "daemon1": daemon1,
        "worker2": worker2,
        "daemon2": daemon2,
        "entry_id": entry_id,
    }


def _claim_budget(sc: dict, instance: dict, session: dict, key: str) -> dict:
    return {
        "envelope_id": sc["envelope"]["id"],
        "mandate_id": sc["mandate"]["id"],
        "expected_mandate_version": sc["mandate"]["mandate_version"],
        "agent_instance_id": instance["id"],
        "session_id": session["id"],
        "executor_kind": "codex_cli",
        "bound_enforcement_mode": "native_hard_cap",
        "slots": 1,
        "calls": 1,
        "bound_tokens": 1000,
        "bound_cost_micros": 0,
    }


class Phase1LifecycleTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.sc = _build(Path(self._tmp.name))
        self.addCleanup(self.sc["database"].dispose)

    # ---------- helpers ----------
    def _claim(self, *, budget: dict | None = None, instance=None, key="claim") -> dict:
        sc = self.sc
        inst = instance or sc["agent_instance"]
        return sc["service"].claim_next_v2(
            sc["worker"],
            sc["daemon1"] if inst is sc["agent_instance"] else sc["daemon2"],
            project_id=sc["project"]["id"],
            ttl_seconds=120,
            max_candidates=5,
            idempotency_key=key,
            budget=budget,
        )

    def _task_row(self, task_id: str) -> dict:
        conn = sqlite3.connect(str(self.sc["db_path"]))
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            return dict(row) if row is not None else {}
        finally:
            conn.close()

    def _lease_row(self, lease_id: str) -> dict:
        conn = sqlite3.connect(str(self.sc["db_path"]))
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT * FROM execution_leases WHERE lease_id = ?", (lease_id,)
            ).fetchone()
            return dict(row) if row is not None else {}
        finally:
            conn.close()

    # ---------- 暂停 / 恢复 ----------
    def test_pause_and_resume_guards(self):
        sc = self.sc
        service = sc["service"]
        paused = service.pause_task(
            sc["developer"],
            sc["task"]["id"],
            expected_version=sc["task"]["version"],
            reason="operator pause",
            idempotency_key="pause",
        )
        self.assertEqual(paused["task"]["lifecycle_status"], "paused")
        self.assertEqual(paused["task"]["paused_from_status"], "ready")
        self.assertEqual(paused["task"]["pause_reason"], "operator pause")
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT status FROM worker_pool_queue WHERE id = ?",
                (sc["entry_id"],),
            ),
            "cancelled",
        )

        with self.assertRaises(DomainError) as acquire_ctx:
            service.acquire_lease(
                sc["worker"],
                sc["task"]["id"],
                worker_id=sc["worker1"]["id"],
                worker_instance_id=sc["daemon1"],
                revision_id=sc["task"]["current_revision_id"],
                ttl_seconds=60,
                idempotency_key="paused-acquire",
            )
        self.assertEqual(acquire_ctx.exception.code, "task_paused")
        self.assertEqual(acquire_ctx.exception.status_code, 409)

        with self.assertRaises(DomainError) as queue_ctx:
            service.enqueue_task(
                sc["developer"],
                sc["task"]["id"],
                expected_revision_no=sc["task"]["current_revision_no"],
                priority=None,
                idempotency_key="paused-enqueue",
            )
        self.assertEqual(queue_ctx.exception.code, "task_paused")
        self.assertEqual(queue_ctx.exception.status_code, 409)

        resumed = service.resume_task(
            sc["developer"],
            sc["task"]["id"],
            expected_version=paused["task"]["version"],
            mandate_id=sc["mandate"]["id"],
            idempotency_key="resume",
        )
        self.assertEqual(resumed["task"]["lifecycle_status"], "ready")
        self.assertEqual(resumed["task"]["execution_status"], "pending")

    # ---------- 取消三态 ----------
    def test_cancel_three_states_and_confirm(self):
        sc = self.sc
        service = sc["service"]
        claimed = self._claim(budget=_claim_budget(sc, sc["agent_instance"], sc["session"], "budget"))
        lease_id = claimed["claimed"]["lease"]["lease_id"]
        reservation_id = claimed["claimed"]["budget"]["reservation"]["id"]
        service.mark_reservation_dispatched(
            sc["developer"],
            reservation_id,
            external_request_ref="ext-1",
            idempotency_key="dispatch",
        )

        cancelled = service.request_task_cancel(
            sc["developer"],
            sc["task"]["id"],
            expected_version=self._task_row(sc["task"]["id"])["version"],
            reason="stop",
            idempotency_key="cancel",
        )
        self.assertEqual(cancelled["task"]["cancellation_state"], "cancel_requested")
        self.assertEqual(cancelled["task"]["lifecycle_status"], "cancelling")
        self.assertEqual(self._lease_row(lease_id)["status"], "revoked")

        attempt_id = claimed["claimed"]["attempt"]["id"]
        with self.assertRaises(DomainError) as writeback_ctx:
            service.transition_attempt(
                sc["worker"],
                attempt_id,
                expected_status="pending",
                status="running",
                evidence={},
                lease_id=lease_id,
                lease_epoch=claimed["claimed"]["lease"]["epoch"],
                idempotency_key="old-writeback",
            )
        self.assertIn(
            writeback_ctx.exception.code,
            {"task_cancelled_or_stopping", "lease_revoked"},
        )
        self.assertEqual(writeback_ctx.exception.status_code, 409)

        with self.assertRaises(DomainError) as residual_ctx:
            service.confirm_task_cancel_terminated(
                sc["developer"],
                sc["task"]["id"],
                expected_version=self._task_row(sc["task"]["id"])["version"],
                terminated_pids=[],
                residual_pids=[9999],
                idempotency_key="confirm-residual",
            )
        self.assertEqual(residual_ctx.exception.code, "cancel_termination_unverified")
        self.assertEqual(residual_ctx.exception.status_code, 422)
        self.assertEqual(
            self._task_row(sc["task"]["id"])["cancellation_state"], "cancel_requested"
        )

        done = service.confirm_task_cancel_terminated(
            sc["developer"],
            sc["task"]["id"],
            expected_version=self._task_row(sc["task"]["id"])["version"],
            terminated_pids=[4242],
            residual_pids=[],
            irreversible_side_effects=[{"kind": "process_tree_terminated"}],
            idempotency_key="confirm-ok",
        )
        self.assertEqual(done["task"]["cancellation_state"], "terminated")
        self.assertEqual(done["task"]["lifecycle_status"], "cancelled")
        self.assertIsNotNone(done["task"]["cancel_side_effects_json"])
        self.assertEqual(
            json.loads(done["task"]["cancel_side_effects_json"]),
            [{"kind": "process_tree_terminated"}],
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT status FROM budget_reservations WHERE id = ?",
                (reservation_id,),
            ),
            "conservative_held",
        )

        # 无活跃租约与未结派发预留的任务直接终结（旧兼容）。
        plain = sc["service"].create_task(
            sc["developer"],
            project_id=sc["project"]["id"],
            title="Plain Task",
            goal="plain",
            priority="P2",
            difficulty="D1",
            acceptance_criteria=["a"],
            constraints=["c"],
            idempotency_key="plain-task",
        )["task"]
        plain = sc["service"].transition_task(
            sc["developer"],
            plain["id"],
            transition="ready",
            expected_lifecycle_status="draft",
            expected_version=plain["version"],
            payload={},
            idempotency_key="plain-ready",
        )["task"]
        direct = sc["service"].request_task_cancel(
            sc["developer"],
            plain["id"],
            expected_version=plain["version"],
            reason="no lease",
            idempotency_key="plain-cancel",
        )
        self.assertEqual(direct["task"]["cancellation_state"], "terminated")
        self.assertEqual(direct["task"]["lifecycle_status"], "cancelled")

    # ---------- 修订失效 ----------
    def test_revision_supersedes_lease_and_mandate(self):
        sc = self.sc
        service = sc["service"]
        claimed = self._claim()
        lease = claimed["claimed"]["lease"]
        attempt_id = claimed["claimed"]["attempt"]["id"]
        service.transition_attempt(
            sc["worker"],
            attempt_id,
            expected_status="pending",
            status="running",
            evidence={},
            lease_id=lease["lease_id"],
            lease_epoch=lease["epoch"],
            idempotency_key="run",
        )

        service.create_revision(
            sc["developer"],
            sc["task"]["id"],
            expected_revision_no=sc["task"]["current_revision_no"],
            title="Lifecycle Task v2",
            goal="lifecycle v2",
            acceptance_criteria=["assert"],
            constraints=["scope"],
            idempotency_key="rev2",
        )
        self.assertEqual(self._lease_row(lease["lease_id"])["status"], "revoked")
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT status FROM task_mandates WHERE id = ?",
                (sc["mandate"]["id"],),
            ),
            "superseded",
        )
        with self.assertRaises(DomainError) as ctx:
            service.transition_attempt(
                sc["worker"],
                attempt_id,
                expected_status="running",
                status="succeeded",
                evidence={},
                lease_id=lease["lease_id"],
                lease_epoch=lease["epoch"],
                idempotency_key="stale-writeback",
            )
        self.assertIn(
            ctx.exception.code,
            {"lease_revoked", "revision_mismatch", "stale_fencing_token"},
        )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT current_revision_no FROM tasks WHERE id = ?",
                (sc["task"]["id"],),
            ),
            2,
        )

    # ---------- 节点失联接力 ----------
    def test_node_offline_handoff_and_session_evidence(self):
        sc = self.sc
        service = sc["service"]
        claimed = self._claim()
        lease1 = claimed["claimed"]["lease"]["lease_id"]
        service.transition_task(
            sc["worker"],
            sc["task"]["id"],
            transition="start_execution",
            expected_lifecycle_status="ready",
            expected_version=self._task_row(sc["task"]["id"])["version"],
            payload={},
            idempotency_key="start",
        )

        _execute(
            sc["db_path"],
            "UPDATE worker_instances SET last_heartbeat_at = ? WHERE instance_id = ?",
            ("2020-01-01T00:00:00+00:00", sc["daemon1"]),
        )
        service.sweep_state()

        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT lifecycle_status FROM agent_instances WHERE id = ?",
                (sc["agent_instance"]["id"],),
            ),
            "failed",
        )
        self.assertEqual(self._lease_row(lease1)["status"], "revoked")
        self.assertEqual(self._task_row(sc["task"]["id"])["lifecycle_status"], "ready")

        parent = sc["agent_instance"]["id"]
        instance2 = service.spawn_agent_instance(
            sc["developer"],
            sc["project"]["id"],
            profile_id=sc["profile"]["id"],
            node_id=sc["worker2"]["id"],
            daemon_instance_id=sc["daemon2"],
            parent_instance_id=parent,
            bound_task_id=sc["task"]["id"],
            bound_mandate_id=sc["mandate"]["id"],
            idempotency_key="spawn-2",
        )["agent_instance"]
        session2 = service.open_agent_session(
            sc["worker"],
            instance2["id"],
            executor_kind="codex_cli",
            task_id=sc["task"]["id"],
            mandate_id=sc["mandate"]["id"],
            idempotency_key="open-2",
        )["session"]
        claimed2 = service.claim_next_v2(
            sc["worker"],
            sc["daemon2"],
            project_id=sc["project"]["id"],
            ttl_seconds=120,
            max_candidates=5,
            idempotency_key="claim-2",
            budget=_claim_budget(sc, instance2, session2, "budget-2"),
        )
        lease2 = claimed2["claimed"]["lease"]
        self.assertGreater(lease2["fencing_token"], claimed["claimed"]["lease"]["fencing_token"])
        handoffs = service.list_lease_handoffs(sc["developer"], sc["task"]["id"])["items"]
        self.assertTrue(
            any(
                item["from_lease_id"] == lease1 and item["to_lease_id"] == lease2["lease_id"]
                for item in handoffs
            )
        )
        sessions = service.list_agent_sessions(sc["developer"], parent)
        self.assertTrue(
            any(item["id"] == sc["session"]["id"] for item in sessions)
        )

    # ---------- 旧租约双轨门禁 ----------
    def test_legacy_lease_new_runtime_gate_and_legacy_release(self):
        sc = self.sc
        service = sc["service"]
        bundle = service.acquire_lease(
            sc["worker"],
            sc["task"]["id"],
            worker_id=sc["worker1"]["id"],
            worker_instance_id=sc["daemon1"],
            revision_id=sc["task"]["current_revision_id"],
            ttl_seconds=120,
            idempotency_key="legacy-acquire",
            agent_instance_id=sc["agent_instance"]["id"],
            session_id=sc["session"]["id"],
        )
        lease = bundle["lease"]
        self.assertIsNone(lease["mandate_id"])
        self.assertIsNone(lease["budget_reservation_id"])

        with self.assertRaises(DomainError) as ctx:
            service.authorize_execution_point(
                sc["worker"],
                mandate_id=sc["mandate"]["id"],
                expected_mandate_version=sc["mandate"]["mandate_version"],
                agent_instance_id=sc["agent_instance"]["id"],
                session_id=sc["session"]["id"],
                project_id=sc["project"]["id"],
                action="task.read",
                tool_name="read_file",
                target_path="control_plane/service.py",
                executor_kind="codex_cli",
            )
        self.assertEqual(ctx.exception.code, "legacy_lease_upgrade_required")
        self.assertEqual(ctx.exception.status_code, 409)

        released = service.release_lease(
            sc["worker"],
            lease["lease_id"],
            epoch=lease["epoch"],
            idempotency_key="legacy-release",
        )
        self.assertEqual(released["lease"]["status"], "released")

    # ---------- Agent 九态与离线派发 ----------
    def test_agent_instance_nine_state_and_offline_spawn(self):
        sc = self.sc
        service = sc["service"]
        inst = service.spawn_agent_instance(
            sc["developer"],
            sc["project"]["id"],
            profile_id=sc["profile"]["id"],
            node_id=sc["worker1"]["id"],
            daemon_instance_id=sc["daemon1"],
            bound_task_id=sc["task"]["id"],
            bound_mandate_id=sc["mandate"]["id"],
            idempotency_key="spawn-nine",
        )["agent_instance"]
        version = inst["version"]
        inst = service.transition_agent_instance(
            sc["developer"],
            inst["id"],
            target_status="starting",
            expected_version=version,
            reason="start",
            idempotency_key="st-start",
        )["agent_instance"]
        inst = service.transition_agent_instance(
            sc["developer"],
            inst["id"],
            target_status="running",
            expected_version=inst["version"],
            reason="run",
            idempotency_key="st-run",
        )["agent_instance"]

        with self.assertRaises(DomainError) as ctx:
            service.transition_agent_instance(
                sc["developer"],
                inst["id"],
                target_status="recycled",
                expected_version=inst["version"],
                reason="illegal",
                idempotency_key="st-illegal",
            )
        self.assertEqual(ctx.exception.code, "invalid_agent_lifecycle_transition")
        self.assertEqual(ctx.exception.status_code, 409)

        inst = service.transition_agent_instance(
            sc["developer"],
            inst["id"],
            target_status="stopped",
            expected_version=inst["version"],
            reason="stop",
            idempotency_key="st-stop",
        )["agent_instance"]
        inst = service.transition_agent_instance(
            sc["developer"],
            inst["id"],
            target_status="recycled",
            expected_version=inst["version"],
            reason="recycle",
            idempotency_key="st-recycle",
        )["agent_instance"]
        self.assertEqual(inst["lifecycle_status"], "recycled")

        with self.assertRaises(DomainError) as recycled_ctx:
            service.transition_agent_instance(
                sc["developer"],
                inst["id"],
                target_status="resuming",
                expected_version=inst["version"],
                reason="revive",
                idempotency_key="st-revive",
            )
        self.assertEqual(
            recycled_ctx.exception.code, "invalid_agent_lifecycle_transition"
        )

        # 暂停态绑定 Mandate 被撤销后恢复必须重验失败。
        paused = service.spawn_agent_instance(
            sc["developer"],
            sc["project"]["id"],
            profile_id=sc["profile"]["id"],
            node_id=sc["worker1"]["id"],
            daemon_instance_id=sc["daemon1"],
            bound_task_id=sc["task"]["id"],
            bound_mandate_id=sc["mandate"]["id"],
            idempotency_key="spawn-paused",
        )["agent_instance"]
        paused = service.transition_agent_instance(
            sc["developer"],
            paused["id"],
            target_status="starting",
            expected_version=paused["version"],
            idempotency_key="p-start",
        )["agent_instance"]
        paused = service.transition_agent_instance(
            sc["developer"],
            paused["id"],
            target_status="running",
            expected_version=paused["version"],
            idempotency_key="p-run",
        )["agent_instance"]
        paused = service.transition_agent_instance(
            sc["developer"],
            paused["id"],
            target_status="paused",
            expected_version=paused["version"],
            idempotency_key="p-pause",
        )["agent_instance"]
        service.revoke_task_mandate(
            sc["developer"],
            sc["mandate"]["id"],
            expected_mandate_version=sc["mandate"]["mandate_version"],
            reason="revoked for test",
            idempotency_key="revoke-mandate",
        )
        with self.assertRaises(DomainError) as resuming_ctx:
            service.transition_agent_instance(
                sc["developer"],
                paused["id"],
                target_status="resuming",
                expected_version=paused["version"],
                reason="resume",
                mandate_id=sc["mandate"]["id"],
                idempotency_key="p-resume",
            )
        self.assertEqual(resuming_ctx.exception.code, "mandate_revoked")
        self.assertEqual(resuming_ctx.exception.status_code, 403)

        _execute(
            sc["db_path"],
            "UPDATE worker_instances SET status = 'offline' WHERE instance_id = ?",
            (sc["daemon1"],),
        )
        with self.assertRaises(DomainError) as offline_ctx:
            service.spawn_agent_instance(
                sc["developer"],
                sc["project"]["id"],
                profile_id=sc["profile"]["id"],
                node_id=sc["worker1"]["id"],
                daemon_instance_id=sc["daemon1"],
                idempotency_key="spawn-offline",
            )
        self.assertEqual(offline_ctx.exception.code, "worker_offline")
        self.assertEqual(offline_ctx.exception.status_code, 409)

    # ---------- claim 回调异常 T2 补偿 ----------
    def test_claim_executor_failure_compensates(self):
        sc = self.sc
        service = sc["service"]
        default = build_default_adapter_registry(service)
        registry = build_adapter_registry(
            executors={"codex_cli": _FailExecutor()},
            tool_mcp=default.tool_mcp,
            skills=default.skills,
            git_ci=default.git_ci,
            model_clients=default.model_clients,
        )
        service.adapters = registry

        with self.assertRaises(RuntimeError):
            service.claim_next_v2(
                sc["worker"],
                sc["daemon1"],
                project_id=sc["project"]["id"],
                ttl_seconds=120,
                max_candidates=5,
                idempotency_key="claim-fail",
                budget=_claim_budget(
                    sc, sc["agent_instance"], sc["session"], "budget-fail"
                ),
            )

        self.assertEqual(
            _scalar(sc["db_path"], "SELECT COUNT(*) FROM execution_leases WHERE status = 'active'"),
            0,
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT status FROM worker_pool_queue WHERE id = ?",
                (sc["entry_id"],),
            ),
            "queued",
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT active_slots_held FROM budget_pools WHERE id = ?",
                (sc["pool"]["id"],),
            ),
            0,
        )
        self.assertEqual(
            _scalar(
                sc["db_path"],
                "SELECT COUNT(*) FROM idempotency_keys WHERE key = ?",
                ("claim-fail",),
            ),
            0,
        )

    # ---------- 交付错误码顺序（fix1 回归） ----------
    def _delivery_payload(self, attempt: dict, fencing_token: int) -> dict:
        return {
            "revision_id": self.sc["task"]["current_revision_id"],
            "revision_no": self.sc["task"]["current_revision_no"],
            "attempt_id": attempt["id"],
            "base_sha": "a" * 40,
            "head_sha": "b" * 40,
            "branch_name": "feat/phase1-lifecycle",
            "worktree_ref": ".runtime/worktrees/v22-migration",
            "changed_files": ["control_plane/service.py"],
            "diff_summary": "phase1 lifecycle delivery",
            "fencing_token": fencing_token,
        }

    def _finish_attempt(self, claimed: dict, key: str) -> None:
        sc = self.sc
        lease = claimed["claimed"]["lease"]
        attempt = claimed["claimed"]["attempt"]
        sc["service"].transition_attempt(
            sc["worker"],
            attempt["id"],
            expected_status="pending",
            status="running",
            evidence={},
            lease_id=lease["lease_id"],
            lease_epoch=lease["epoch"],
            idempotency_key=f"{key}-run",
        )
        sc["service"].transition_attempt(
            sc["worker"],
            attempt["id"],
            expected_status="running",
            status="succeeded",
            evidence={},
            lease_id=lease["lease_id"],
            lease_epoch=lease["epoch"],
            idempotency_key=f"{key}-succeeded",
        )

    def test_create_delivery_handoff_keeps_attempt_superseded(self):
        sc = self.sc
        service = sc["service"]
        first = self._claim(
            budget=_claim_budget(sc, sc["agent_instance"], sc["session"], "budget-handoff")
        )
        self._finish_attempt(first, "handoff-1")
        first_attempt = first["claimed"]["attempt"]
        first_lease = first["claimed"]["lease"]

        service.revoke_lease(
            sc["developer"],
            first_lease["lease_id"],
            reason="owner_pause",
            idempotency_key="handoff-revoke",
        )
        self.assertEqual(self._task_row(sc["task"]["id"])["lifecycle_status"], "ready")

        second_lease = service.acquire_lease(
            sc["worker"],
            sc["task"]["id"],
            worker_id=sc["worker1"]["id"],
            worker_instance_id=sc["daemon1"],
            revision_id=sc["task"]["current_revision_id"],
            ttl_seconds=120,
            idempotency_key="handoff-acquire-2",
            agent_instance_id=sc["agent_instance"]["id"],
            session_id=sc["session"]["id"],
        )["lease"]
        self.assertEqual(second_lease["fencing_token"], 2)
        self.assertEqual(first_lease["fencing_token"], 1)
        handoffs = service.list_lease_handoffs(sc["developer"], sc["task"]["id"])["items"]
        self.assertTrue(
            any(item["from_attempt_id"] == first_attempt["id"] for item in handoffs)
        )

        with self.assertRaises(DomainError) as ctx:
            service.create_delivery(
                sc["developer"],
                sc["task"]["id"],
                payload=self._delivery_payload(first_attempt, 1),
                idempotency_key="handoff-old-delivery",
            )
        self.assertEqual(ctx.exception.code, "attempt_superseded")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_create_delivery_stale_fencing_token_without_handoff(self):
        sc = self.sc
        service = sc["service"]
        first = self._claim(
            budget=_claim_budget(sc, sc["agent_instance"], sc["session"], "budget-stale")
        )
        self._finish_attempt(first, "stale-1")
        first_attempt = first["claimed"]["attempt"]
        first_lease = first["claimed"]["lease"]

        self.assertEqual(self._lease_row(first_lease["lease_id"])["status"], "released")

        second = service.acquire_lease(
            sc["worker"],
            sc["task"]["id"],
            worker_id=sc["worker1"]["id"],
            worker_instance_id=sc["daemon1"],
            revision_id=sc["task"]["current_revision_id"],
            ttl_seconds=120,
            idempotency_key="stale-acquire-2",
            agent_instance_id=sc["agent_instance"]["id"],
            session_id=sc["session"]["id"],
        )["lease"]
        self.assertEqual(second["fencing_token"], 2)
        self.assertEqual(
            service.list_lease_handoffs(sc["developer"], sc["task"]["id"])["items"], []
        )

        with self.assertRaises(DomainError) as ctx:
            service.create_delivery(
                sc["developer"],
                sc["task"]["id"],
                payload=self._delivery_payload(first_attempt, 1),
                idempotency_key="stale-old-delivery",
            )
        self.assertEqual(ctx.exception.code, "stale_fencing_token")
        self.assertEqual(ctx.exception.status_code, 409)

    # ---------- 取消慢路径不得被重复请求越过确认（rework 1） ----------
    def test_request_cancel_repeat_does_not_bypass_confirm(self):
        sc = self.sc
        service = sc["service"]
        claimed = self._claim()
        lease_id = claimed["claimed"]["lease"]["lease_id"]

        first = service.request_task_cancel(
            sc["developer"],
            sc["task"]["id"],
            expected_version=self._task_row(sc["task"]["id"])["version"],
            reason="stop",
            idempotency_key="repeat-cancel-1",
        )["task"]
        self.assertEqual(first["cancellation_state"], "cancel_requested")
        self.assertEqual(first["lifecycle_status"], "cancelling")
        self.assertIsNone(first["cancel_terminated_at"])
        self.assertEqual(self._lease_row(lease_id)["status"], "revoked")

        second = service.request_task_cancel(
            sc["developer"],
            sc["task"]["id"],
            expected_version=first["version"],
            reason="stop again",
            idempotency_key="repeat-cancel-2",
        )["task"]
        self.assertEqual(second["cancellation_state"], "cancel_requested")
        self.assertEqual(second["lifecycle_status"], "cancelling")
        self.assertIsNone(second["cancel_terminated_at"])
        row = self._task_row(sc["task"]["id"])
        self.assertEqual(row["cancellation_state"], "cancel_requested")
        self.assertEqual(row["lifecycle_status"], "cancelling")
        self.assertIsNone(row["cancel_terminated_at"])

        _execute(
            sc["db_path"],
            "UPDATE tasks SET cancellation_state = 'stopping', version = version + 1 "
            "WHERE id = ?",
            (sc["task"]["id"],),
        )
        stopping = self._task_row(sc["task"]["id"])
        self.assertEqual(stopping["cancellation_state"], "stopping")

        for key in ("repeat-stopping-1", "repeat-stopping-2"):
            repeated = service.request_task_cancel(
                sc["developer"],
                sc["task"]["id"],
                expected_version=stopping["version"],
                reason="stop stopping",
                idempotency_key=key,
            )["task"]
            self.assertEqual(repeated["cancellation_state"], "stopping")
            self.assertEqual(repeated["lifecycle_status"], "cancelling")
            self.assertIsNone(repeated["cancel_terminated_at"])

        done = service.confirm_task_cancel_terminated(
            sc["developer"],
            sc["task"]["id"],
            expected_version=stopping["version"],
            terminated_pids=[4242],
            residual_pids=[],
            irreversible_side_effects=[{"kind": "process_tree_terminated"}],
            idempotency_key="repeat-confirm",
        )
        self.assertEqual(done["task"]["cancellation_state"], "terminated")
        self.assertEqual(done["task"]["lifecycle_status"], "cancelled")


if __name__ == "__main__":
    unittest.main()