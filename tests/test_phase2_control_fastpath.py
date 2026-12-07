"""Phase 2 P2-S2 TDD 验收：确定性控制快路径与三态取消。

覆盖 P2-CTL-POS-01..03 / NEG-01..04：
- 三态取消 cancel_requested -> stopping -> terminated 与外部 cancel_turn 回执；
- 自然接手 / 转接、修订并接手、纯修订，以及并发双接手一胜一败；
- 取消优先于未生效修订、残留进程非空保持 stopping、越权/跨项目零状态变更；
- 5 条控制快路径 HTTP 路由与既有 revisions / patch 的接手扩展。

全部临时库使用 tempfile 隔离，零仓库写入。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from control_plane.adapters.boundaries import (
    CancelTerminationReceipt,
    build_adapter_registry,
    build_default_adapter_registry,
)
from control_plane.api import (
    change_task_ownership as api_change_ownership,
    confirm_task_cancel_terminated as api_confirm_terminated,
    create_app,
    create_revision as api_create_revision,
    patch_task as api_patch_task,
    pause_task as api_pause_task,
    request_task_cancel as api_request_cancel,
    resume_task as api_resume_task,
)
from control_plane.db import Database
from control_plane.schemas import (
    RevisionCreate,
    TaskCancelRequest,
    TaskCancelTerminatedRequest,
    TaskOwnershipRequest,
    TaskPatch,
    TaskPauseRequest,
    TaskResumeRequest,
)
from control_plane.service import ActorContext, DomainError, LedgerService
from tests.stage1.asgi_client import SyncASGIClient

_TS = "2026-12-07T00:00:00+00:00"
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_HUM_TOKEN = "hum-token"
_HUM_TOKEN_HASH = hashlib.sha256(_HUM_TOKEN.encode()).hexdigest()
_TEST_TOKEN = "test-token"
_TEST_TOKEN_HASH = hashlib.sha256(_TEST_TOKEN.encode()).hexdigest()
_WRK_TOKEN = "wrk-token"
_WRK_TOKEN_HASH = hashlib.sha256(_WRK_TOKEN.encode()).hexdigest()
_HASH = "c" * 64
_EMPTY_JSON = "{}"
_MAND_ALLOWED_ACTIONS = '["task.read", "task.cancel"]'
_MAND_BUDGET = '{"max_calls": 10}'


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


def _seed(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            f"""
            INSERT INTO agent_identities
              (id, name, kind, role, status, actor_type, token_hash, created_at, updated_at, version)
            VALUES
              ('AGT-HUM', 'Hum', 'human', 'developer', 'active', 'developer', '{_HUM_TOKEN_HASH}', '{_TS}', '{_TS}', 1),
              ('AGT-TEST', 'Tes', 'human', 'tester', 'active', 'tester', '{_TEST_TOKEN_HASH}', '{_TS}', '{_TS}', 1),
              ('AGT-WRK', 'Wrk', 'agent', 'worker_service', 'active', 'worker_service', '{_WRK_TOKEN_HASH}', '{_TS}', '{_TS}', 1),
              ('AGT-AGENT', 'Age', 'agent', 'agent_service', 'active', 'agent_service', NULL, '{_TS}', '{_TS}', 1),
              ('AGT-OTHER', 'Oth', 'human', 'developer', 'active', 'developer', NULL, '{_TS}', '{_TS}', 1);
            INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
            VALUES
              ('PRJ-A', 'A', '', 'active', '{_TS}', '{_TS}', 1),
              ('PRJ-B', 'B', '', 'active', '{_TS}', '{_TS}', 1);
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES
              ('PRJ-A', 'AGT-HUM', 'developer', 'AGT-HUM', '{_TS}'),
              ('PRJ-A', 'AGT-TEST', 'tester', 'AGT-HUM', '{_TS}'),
              ('PRJ-A', 'AGT-WRK', 'worker_service', 'AGT-HUM', '{_TS}'),
              ('PRJ-A', 'AGT-AGENT', 'agent_service', 'AGT-HUM', '{_TS}'),
              ('PRJ-A', 'AGT-OTHER', 'developer', 'AGT-HUM', '{_TS}'),
              ('PRJ-B', 'AGT-OTHER', 'developer', 'AGT-OTHER', '{_TS}');
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty, lifecycle_status,
               execution_status, current_revision_id, current_revision_no, version,
               owner_actor_id, current_owner_id, owner_version, cancellation_state,
               cancel_requested_at, created_at, updated_at)
            VALUES
              ('TASK-STOP', 'PRJ-A', 'stop', 'g', 'P1', 'D1', 'cancelling',
               'pending', 'REV-STOP', 1, 3, NULL, NULL, 1, 'cancel_requested',
               '{_TS}', '{_TS}', '{_TS}'),
              ('TASK-COORD', 'PRJ-A', 'coord', 'g', 'P1', 'D1', 'cancelling',
               'pending', 'REV-COORD', 1, 2, NULL, NULL, 1, 'cancel_requested',
               '{_TS}', '{_TS}', '{_TS}'),
              ('TASK-RESID', 'PRJ-A', 'resid', 'g', 'P1', 'D1', 'cancelling',
               'pending', 'REV-RESID', 1, 2, NULL, NULL, 1, 'cancel_requested',
               '{_TS}', '{_TS}', '{_TS}'),
              ('TASK-PREEMPT', 'PRJ-A', 'preempt', 'g', 'P1', 'D1', 'cancelled',
               'cancelled', 'REV-PREEMPT', 1, 5, NULL, NULL, 1, 'terminated',
               '{_TS}', '{_TS}', '{_TS}'),
              ('TASK-REV', 'PRJ-A', 'rev', 'g', 'P1', 'D1', 'running',
               'pending', 'REV-REV', 1, 1, 'AGT-OTHER', 'AGT-OTHER', 1, 'none',
               NULL, '{_TS}', '{_TS}'),
              ('TASK-OWN', 'PRJ-A', 'own', 'g', 'P1', 'D1', 'running',
               'pending', 'REV-OWN', 1, 2, 'AGT-OTHER', 'AGT-OTHER', 1, 'none',
               NULL, '{_TS}', '{_TS}'),
              ('TASK-RACE', 'PRJ-A', 'race', 'g', 'P1', 'D1', 'running',
               'pending', 'REV-RACE', 1, 1, 'AGT-OTHER', 'AGT-OTHER', 1, 'none',
               NULL, '{_TS}', '{_TS}'),
              ('TASK-HTTP', 'PRJ-A', 'http', 'g', 'P1', 'D1', 'running',
               'pending', 'REV-HTTP', 1, 1, 'AGT-OTHER', 'AGT-OTHER', 1, 'none',
               NULL, '{_TS}', '{_TS}'),
              ('TASK-HTTP2', 'PRJ-A', 'http2', 'g', 'P1', 'D1', 'cancelling',
               'pending', 'REV-HTTP2', 1, 2, NULL, NULL, 1, 'cancel_requested',
               '{_TS}', '{_TS}', '{_TS}'),
              ('TASK-HTTP3', 'PRJ-A', 'http3', 'g', 'P1', 'D1', 'running',
               'pending', 'REV-HTTP3', 1, 1, 'AGT-OTHER', 'AGT-OTHER', 1, 'none',
               NULL, '{_TS}', '{_TS}'),
              ('TASK-B1', 'PRJ-B', 'b1', 'g', 'P1', 'D1', 'running',
               'pending', 'REV-B1', 1, 1, NULL, NULL, 1, 'none',
               NULL, '{_TS}', '{_TS}'),
              ('TASK-FLOW', 'PRJ-A', 'flow', 'g', 'P1', 'D1', 'running',
               'pending', 'REV-FLOW', 1, 1, 'AGT-OTHER', 'AGT-OTHER', 1, 'none',
               NULL, '{_TS}', '{_TS}'),
              ('TASK-NOCOMF', 'PRJ-A', 'nocomf', 'g', 'P1', 'D1', 'cancelling',
               'pending', 'REV-NOCOMF', 1, 2, NULL, NULL, 1, 'cancel_requested',
               '{_TS}', '{_TS}', '{_TS}');
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, constraints_json,
               acceptance_json, created_by, created_at, content_hash)
            VALUES
              ('REV-STOP', 'TASK-STOP', 1, 'stop', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}'),
              ('REV-COORD', 'TASK-COORD', 1, 'coord', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}'),
              ('REV-RESID', 'TASK-RESID', 1, 'resid', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}'),
              ('REV-PREEMPT', 'TASK-PREEMPT', 1, 'pre', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}'),
              ('REV-REV', 'TASK-REV', 1, 'rev', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}'),
              ('REV-OWN', 'TASK-OWN', 1, 'own', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}'),
              ('REV-RACE', 'TASK-RACE', 1, 'race', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}'),
              ('REV-HTTP', 'TASK-HTTP', 1, 'http', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}'),
              ('REV-HTTP2', 'TASK-HTTP2', 1, 'http2', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}'),
              ('REV-HTTP3', 'TASK-HTTP3', 1, 'http3', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}'),
              ('REV-B1', 'TASK-B1', 1, 'b1', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}'),
              ('REV-FLOW', 'TASK-FLOW', 1, 'flow', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}'),
              ('REV-NOCOMF', 'TASK-NOCOMF', 1, 'nocomf', 'g', '[]', '[]', 'AGT-HUM', '{_TS}', '{_HASH}');
            INSERT INTO workers
              (id, name, status, capabilities_json, resource_limits_json,
               registered_at, last_seen_at, version, owner_actor_id)
            VALUES
              ('WRK-FLOW', 'wrk-flow', 'online', '[]', '{_EMPTY_JSON}', '{_TS}', '{_TS}', 1, 'AGT-HUM'),
              ('WRK-OWN', 'wrk-own', 'online', '[]', '{_EMPTY_JSON}', '{_TS}', '{_TS}', 1, 'AGT-HUM');
            INSERT INTO worker_instances
              (instance_id, worker_id, boot_id, status, capabilities_json,
               resource_limits_json, last_metrics_json, started_at,
               last_heartbeat_at, stopped_at, version)
            VALUES
              ('WI-FLOW', 'WRK-FLOW', 'boot-flow', 'online', '[]', '{_EMPTY_JSON}',
               '{_EMPTY_JSON}', '{_TS}', '{_TS}', NULL, 1),
              ('WI-OWN', 'WRK-OWN', 'boot-own', 'online', '[]', '{_EMPTY_JSON}',
               '{_EMPTY_JSON}', '{_TS}', '{_TS}', NULL, 1);
            INSERT INTO execution_attempts
              (id, task_id, revision_id, worker_id, agent_id, lease_id, status,
               attempt_no, started_at, finished_at, evidence_json,
               idempotency_key, created_at, worker_instance_id, lease_epoch,
               fencing_token, agent_instance_id, session_id)
            VALUES
              ('AT-FLOW', 'TASK-FLOW', 'REV-FLOW', 'WRK-FLOW', 'AGT-WRK', NULL,
               'running', 1, '{_TS}', NULL, '{_EMPTY_JSON}', 'at-flow', '{_TS}',
               'WI-FLOW', 1, 1, NULL, NULL),
              ('AT-OWN', 'TASK-OWN', 'REV-OWN', 'WRK-OWN', 'AGT-WRK', NULL,
               'running', 1, '{_TS}', NULL, '{_EMPTY_JSON}', 'at-own', '{_TS}',
               'WI-OWN', 1, 1, NULL, NULL);
            INSERT INTO execution_leases
              (lease_id, task_id, revision_id, attempt_id, worker_id,
               worker_instance_id, epoch, status, acquired_at, renewed_at,
               expires_at, released_at, revoked_at, revoked_reason, created_by,
               version, fencing_token, agent_instance_id, session_id, mandate_id,
               budget_reservation_id)
            VALUES
              ('LEASE-FLOW', 'TASK-FLOW', 'REV-FLOW', 'AT-FLOW', 'WRK-FLOW',
               'WI-FLOW', 1, 'active', '{_TS}', NULL, '2027-12-31T00:00:00+00:00',
               NULL, NULL, NULL, 'AGT-HUM', 1, 1, NULL, NULL, NULL, NULL),
              ('LEASE-OWN', 'TASK-OWN', 'REV-OWN', 'AT-OWN', 'WRK-OWN',
               'WI-OWN', 1, 'active', '{_TS}', NULL, '2027-12-31T00:00:00+00:00',
               NULL, NULL, NULL, 'AGT-HUM', 1, 1, NULL, NULL, NULL, NULL);
            INSERT INTO task_mandates
              (id, project_id, task_id, revision_id, parent_mandate_id,
               root_mandate_id, granted_by_actor_id, human_grantor_id,
               target_profile_id, allowed_actions_json, allowed_tools_json,
               allowed_executors_json, allowed_path_prefixes_json,
               max_merge_risk, max_release_risk, budget_envelope_json,
               status, mandate_version, expires_at, revoked_by, revoked_at,
               revoke_reason, created_at, updated_at)
            VALUES
              ('MAND-OWN', 'PRJ-A', 'TASK-OWN', 'REV-OWN', NULL, 'MAND-OWN',
               'AGT-HUM', 'AGT-HUM', NULL, '{_MAND_ALLOWED_ACTIONS}', '[]', '[]',
               '[]', 'M1', 'R0', '{_MAND_BUDGET}', 'active', 1, NULL, NULL, NULL,
               NULL, '{_TS}', '{_TS}'),
              ('MAND-HTTP', 'PRJ-A', 'TASK-HTTP', 'REV-HTTP', NULL, 'MAND-HTTP',
               'AGT-HUM', 'AGT-HUM', NULL, '{_MAND_ALLOWED_ACTIONS}', '[]', '[]',
               '[]', 'M1', 'R0', '{_MAND_BUDGET}', 'active', 1, NULL, NULL, NULL,
               NULL, '{_TS}', '{_TS}');
            """
        )
        conn.commit()
    finally:
        conn.close()


class _FakeCancelExecutor:
    def __init__(self, receipt: CancelTerminationReceipt):
        self.receipt = receipt
        self.handles: list = []

    def probe_capabilities(self):
        return None

    def start_turn(self, req):
        raise RuntimeError("not used")

    def cancel_turn(self, handle):
        self.handles.append(handle)
        return self.receipt

    def collect_usage(self, handle):
        raise RuntimeError("not used")


class ControlFastPathTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p2-ctl-", ignore_cleanup_errors=True
        )
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "control.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
        self.service = LedgerService(
            self.database, offline_seconds=30.0, lease_ttl_seconds=120
        )
        self.human = ActorContext("AGT-HUM", "developer", "Hum")
        self.tester = ActorContext("AGT-TEST", "tester", "Tes")
        self.worker = ActorContext("AGT-WRK", "worker_service", "Wrk")
        self.agent = ActorContext("AGT-AGENT", "agent_service", "Age")
        self.other = ActorContext("AGT-OTHER", "developer", "Oth")

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    def _task_row(self, task_id: str) -> dict:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            return dict(row) if row is not None else {}
        finally:
            conn.close()

    def _lease_row(self, lease_id: str) -> dict:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT * FROM execution_leases WHERE lease_id = ?", (lease_id,)
            ).fetchone()
            return dict(row) if row is not None else {}
        finally:
            conn.close()

    def _mandate_row(self, mandate_id: str) -> dict:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT * FROM task_mandates WHERE id = ?", (mandate_id,)
            ).fetchone()
            return dict(row) if row is not None else {}
        finally:
            conn.close()

    def _bind_fake(self, receipt: CancelTerminationReceipt) -> _FakeCancelExecutor:
        default = build_default_adapter_registry(self.service)
        executor = _FakeCancelExecutor(receipt)
        registry = build_adapter_registry(
            executors={"fake": executor},
            tool_mcp=default.tool_mcp,
            skills=default.skills,
            git_ci=default.git_ci,
            model_clients=default.model_clients,
        )
        self.service.adapters = registry
        return executor

    # ---------------------------------------------------------------- POS-01
    def test_pos_01_three_state_cancel_and_external_receipt(self) -> None:
        stopped = self.service.mark_task_cancel_stopping(
            self.human,
            "TASK-STOP",
            expected_version=3,
            turn_id="TURN-STOP",
            idempotency_key="mark-stop",
        )
        self.assertEqual(stopped["task"]["cancellation_state"], "stopping")
        self.assertEqual(stopped["task"]["lifecycle_status"], "cancelling")
        self.assertEqual(stopped["task"]["version"], 4)
        events = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM task_events WHERE task_id = ? AND event_type = ?",
            ("TASK-STOP", "task.cancel_stopping"),
        )
        self.assertGreaterEqual(events, 1)
        _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE object_id = ? AND action = ?",
            ("TASK-STOP", "task.cancel_stopping"),
        )

        replay = self.service.mark_task_cancel_stopping(
            self.human,
            "TASK-STOP",
            expected_version=3,
            turn_id="TURN-STOP",
            idempotency_key="mark-stop",
        )
        self.assertEqual(replay["task"], stopped["task"])

        again = self.service.mark_task_cancel_stopping(
            self.human,
            "TASK-STOP",
            expected_version=4,
            turn_id="TURN-STOP",
            idempotency_key="mark-stop-2",
        )
        self.assertEqual(again["task"]["cancellation_state"], "stopping")
        self.assertEqual(again["task"]["version"], 4)

        with self.assertRaises(DomainError) as ctx:
            self.service.mark_task_cancel_stopping(
                self.human,
                "TASK-STOP",
                expected_version=3,
                turn_id="TURN-STOP",
                idempotency_key="mark-stale",
            )
        self.assertEqual(ctx.exception.code, "version_conflict")
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(DomainError) as ctx:
            self.service.mark_task_cancel_stopping(
                self.human,
                "TASK-STOP",
                expected_version=4,
                turn_id="   ",
                idempotency_key="mark-empty-turn",
            )
        self.assertEqual(ctx.exception.code, "validation_error")
        self.assertEqual(ctx.exception.status_code, 422)

        executor = self._bind_fake(
            CancelTerminationReceipt(
                turn_id="TURN-COORD",
                terminated=True,
                terminated_pids=(101, 102),
                residual_pids=(),
                external_side_effects=("file_written:out.txt",),
            )
        )
        done = self.service.cancel_task_with_executor(
            self.human,
            "TASK-COORD",
            expected_version=2,
            turn_id="TURN-COORD",
            executor_kind="fake",
            idempotency_key="coord",
        )
        self.assertEqual(done["task"]["cancellation_state"], "terminated")
        self.assertEqual(done["task"]["lifecycle_status"], "cancelled")
        self.assertEqual(done["task"]["version"], 4)
        self.assertEqual(executor.handles[0].turn_id, "TURN-COORD")
        self.assertEqual(executor.handles[0].project_id, "PRJ-A")
        side_effects = json.loads(_scalar(
            self.db_path,
            "SELECT cancel_side_effects_json FROM tasks WHERE id = ?",
            ("TASK-COORD",),
        ))
        self.assertIn("file_written:out.txt", side_effects)
        conn = sqlite3.connect(str(self.db_path))
        try:
            event_types = [
                row[0]
                for row in conn.execute(
                    "SELECT event_type FROM task_events WHERE task_id = ? ORDER BY id",
                    ("TASK-COORD",),
                ).fetchall()
            ]
        finally:
            conn.close()
        self.assertIn("task.cancel_stopping", event_types)
        self.assertIn("task.cancel_terminated", event_types)
        audited = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE object_id = ? AND action = ?",
            ("TASK-STOP", "task.cancel_stopping"),
        )
        self.assertGreaterEqual(audited, 1)

        cancelled = self.service.request_task_cancel(
            self.human,
            "TASK-FLOW",
            expected_version=1,
            reason="stop",
            idempotency_key="flow-cancel",
        )
        self.assertEqual(cancelled["task"]["cancellation_state"], "cancel_requested")
        self.assertEqual(cancelled["task"]["lifecycle_status"], "cancelling")
        self.assertEqual(cancelled["task"]["version"], 2)
        lease = self._lease_row("LEASE-FLOW")
        self.assertEqual(lease["status"], "revoked")
        self.assertEqual(lease["revoked_reason"], "task_cancel_requested")
        self.assertIsNotNone(lease["revoked_at"])

        marked = self.service.mark_task_cancel_stopping(
            self.human,
            "TASK-FLOW",
            expected_version=2,
            turn_id="TURN-FLOW",
            idempotency_key="flow-mark",
        )
        self.assertEqual(marked["task"]["cancellation_state"], "stopping")
        self.assertEqual(marked["task"]["version"], 3)

        executor = self._bind_fake(
            CancelTerminationReceipt(
                turn_id="TURN-FLOW",
                terminated=True,
                terminated_pids=(301,),
                residual_pids=(),
                external_side_effects=("flow_done",),
            )
        )
        final = self.service.cancel_task_with_executor(
            self.human,
            "TASK-FLOW",
            expected_version=3,
            turn_id="TURN-FLOW",
            executor_kind="fake",
            idempotency_key="flow-exec",
        )
        self.assertEqual(final["task"]["cancellation_state"], "terminated")
        self.assertEqual(final["task"]["lifecycle_status"], "cancelled")
        self.assertEqual(final["task"]["version"], 4)
        self.assertIsNotNone(final["task"]["cancel_requested_at"])
        self.assertEqual(executor.handles[0].turn_id, "TURN-FLOW")
        self.assertEqual(executor.handles[0].project_id, "PRJ-A")
        flow_effects = json.loads(
            _scalar(
                self.db_path,
                "SELECT cancel_side_effects_json FROM tasks WHERE id = ?",
                ("TASK-FLOW",),
            )
        )
        self.assertIn("flow_done", flow_effects)

    # ---------------------------------------------------------------- NEG-02
    def test_neg_02_residual_pids_keep_stopping(self) -> None:
        self._bind_fake(
            CancelTerminationReceipt(
                turn_id="TURN-RESID",
                terminated=False,
                terminated_pids=(201,),
                residual_pids=(999,),
                external_side_effects=(),
            )
        )
        with self.assertRaises(DomainError) as ctx:
            self.service.cancel_task_with_executor(
                self.human,
                "TASK-RESID",
                expected_version=2,
                turn_id="TURN-RESID",
                executor_kind="fake",
                idempotency_key="resid",
            )
        self.assertEqual(ctx.exception.code, "cancel_termination_unverified")
        self.assertEqual(ctx.exception.status_code, 422)
        row = self._task_row("TASK-RESID")
        self.assertEqual(row["cancellation_state"], "stopping")
        self.assertEqual(row["lifecycle_status"], "cancelling")
        self.assertEqual(row["version"], 3)
        self.assertIsNone(row["cancel_terminated_at"])
        self.assertIsNone(row["cancel_side_effects_json"])
        rejected = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE object_id = ? AND action = ?",
            ("TASK-RESID", "task.cancel.confirm.rejected"),
        )
        self.assertGreaterEqual(rejected, 1)

        self._bind_fake(
            CancelTerminationReceipt(
                turn_id="TURN-NOCOMF",
                terminated=False,
                terminated_pids=(),
                residual_pids=(),
                external_side_effects=(),
            )
        )
        with self.assertRaises(DomainError) as ctx:
            self.service.cancel_task_with_executor(
                self.human,
                "TASK-NOCOMF",
                expected_version=2,
                turn_id="TURN-NOCOMF",
                executor_kind="fake",
                idempotency_key="nocomf",
            )
        self.assertEqual(ctx.exception.code, "cancel_termination_unverified")
        self.assertEqual(ctx.exception.status_code, 422)
        nocomf = self._task_row("TASK-NOCOMF")
        self.assertEqual(nocomf["cancellation_state"], "stopping")
        self.assertEqual(nocomf["lifecycle_status"], "cancelling")
        self.assertEqual(nocomf["version"], 3)
        self.assertIsNone(nocomf["cancel_terminated_at"])
        self.assertIsNone(nocomf["cancel_side_effects_json"])
        nocomf_rejected = _scalar(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE object_id = ? AND action = ?",
            ("TASK-NOCOMF", "task.cancel.confirm.rejected"),
        )
        self.assertGreaterEqual(nocomf_rejected, 1)

    # ---------------------------------------------------------------- NEG-01
    def test_neg_01_cancel_preempts_revision_and_patch(self) -> None:
        before = _scalar(
            self.db_path, "SELECT COUNT(*) FROM task_revisions WHERE task_id = ?", ("TASK-STOP",)
        )
        with self.assertRaises(DomainError) as ctx:
            self.service.create_revision(
                self.human,
                "TASK-STOP",
                expected_revision_no=1,
                title="new",
                goal="new",
                acceptance_criteria=[],
                constraints=[],
                idempotency_key="rev-preempt",
            )
        self.assertEqual(ctx.exception.code, "task_cancel_preempts_revision")
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(DomainError) as ctx:
            self.service.patch_task(
                self.human,
                "TASK-STOP",
                expected_revision_no=1,
                title="patch",
                goal=None,
                priority=None,
                difficulty=None,
                acceptance_criteria=None,
                constraints=None,
                idempotency_key="patch-preempt",
            )
        self.assertEqual(ctx.exception.code, "task_cancel_preempts_revision")
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(DomainError) as ctx:
            self.service.create_revision(
                self.human,
                "TASK-PREEMPT",
                expected_revision_no=1,
                title="new",
                goal="new",
                acceptance_criteria=[],
                constraints=[],
                idempotency_key="rev-terminated",
            )
        self.assertEqual(ctx.exception.code, "task_cancel_preempts_revision")
        after = _scalar(
            self.db_path, "SELECT COUNT(*) FROM task_revisions WHERE task_id = ?", ("TASK-STOP",)
        )
        self.assertEqual(after, before)
        self.assertEqual(self._task_row("TASK-STOP")["current_revision_no"], 1)

    # ---------------------------------------------------------------- POS-03
    def test_pos_03_revision_with_ownership_and_pure_revision(self) -> None:
        claimed = self.service.create_revision(
            self.human,
            "TASK-REV",
            expected_revision_no=1,
            title="rev-2",
            goal="g2",
            acceptance_criteria=[],
            constraints=[],
            claim_ownership=True,
            expected_owner_version=1,
            idempotency_key="rev-own",
        )
        self.assertEqual(claimed["revision"]["revision_no"], 2)
        self.assertEqual(claimed["task"]["current_owner_id"], "AGT-HUM")
        self.assertEqual(claimed["task"]["owner_version"], 2)
        self.assertEqual(claimed["task"]["lifecycle_status"], "running")

        pure = self.service.create_revision(
            self.human,
            "TASK-REV",
            expected_revision_no=2,
            title="rev-3",
            goal="g3",
            acceptance_criteria=[],
            constraints=[],
            claim_ownership=False,
            idempotency_key="rev-pure",
        )
        self.assertEqual(pure["revision"]["revision_no"], 3)
        self.assertEqual(pure["task"]["current_owner_id"], "AGT-HUM")
        self.assertEqual(pure["task"]["owner_version"], 2)

        patched = self.service.patch_task(
            self.human,
            "TASK-REV",
            expected_revision_no=3,
            title="rev-4",
            goal=None,
            priority=None,
            difficulty=None,
            acceptance_criteria=None,
            constraints=None,
            claim_ownership=False,
            idempotency_key="patch-pure",
        )
        self.assertEqual(patched["task"]["current_owner_id"], "AGT-HUM")
        self.assertEqual(patched["task"]["owner_version"], 2)

        owned_patch = self.service.patch_task(
            self.human,
            "TASK-REV",
            expected_revision_no=4,
            title="rev-5",
            goal=None,
            priority=None,
            difficulty=None,
            acceptance_criteria=None,
            constraints=None,
            claim_ownership=True,
            expected_owner_version=2,
            idempotency_key="patch-own",
        )
        self.assertEqual(owned_patch["task"]["current_owner_id"], "AGT-HUM")
        self.assertEqual(owned_patch["task"]["owner_version"], 3)

    # ---------------------------------------------------------------- POS-02
    def test_pos_02_takeover_and_transfer_do_not_interrupt_execution(self) -> None:
        before = self._task_row("TASK-OWN")
        before_lease = self._lease_row("LEASE-OWN")
        before_mandate = self._mandate_row("MAND-OWN")
        self.assertEqual(before["lifecycle_status"], "running")
        self.assertEqual(before_lease["status"], "active")
        self.assertEqual(before_mandate["status"], "active")
        self.assertEqual(before_mandate["budget_envelope_json"], _MAND_BUDGET)
        self.assertEqual(before_mandate["mandate_version"], 1)
        taken = self.service.change_task_ownership(
            self.human,
            "TASK-OWN",
            mode="takeover",
            expected_owner_version=1,
            idempotency_key="own-take",
        )
        self.assertEqual(taken["current_owner_id"], "AGT-HUM")
        self.assertEqual(taken["task"]["owner_version"], 2)
        self.assertEqual(taken["task"]["lifecycle_status"], "running")
        after_take = self._lease_row("LEASE-OWN")
        self.assertEqual(after_take["status"], "active")
        self.assertIsNone(after_take["revoked_at"])
        self.assertIsNone(after_take["released_at"])
        self.assertEqual(after_take["version"], before_lease["version"])

        transferred = self.service.change_task_ownership(
            self.human,
            "TASK-OWN",
            mode="transfer",
            expected_owner_version=2,
            target_owner_id="AGT-OTHER",
            idempotency_key="own-transfer",
        )
        self.assertEqual(transferred["current_owner_id"], "AGT-OTHER")
        self.assertEqual(transferred["task"]["owner_version"], 3)
        self.assertEqual(transferred["task"]["lifecycle_status"], "running")
        after_transfer = self._lease_row("LEASE-OWN")
        self.assertEqual(after_transfer["status"], "active")
        self.assertIsNone(after_transfer["revoked_at"])
        self.assertIsNone(after_transfer["released_at"])
        self.assertEqual(after_transfer["version"], before_lease["version"])
        self.assertEqual(self._mandate_row("MAND-OWN"), before_mandate)

    # ---------------------------------------------------------------- NEG-03
    def test_neg_03_concurrent_takeover_exactly_one_winner(self) -> None:
        barrier = threading.Barrier(2)
        results: list[tuple[str, object]] = []

        def attempt(key: str) -> None:
            barrier.wait()
            try:
                row = self.service.change_task_ownership(
                    self.human,
                    "TASK-RACE",
                    mode="takeover",
                    expected_owner_version=1,
                    idempotency_key=key,
                )
                results.append(("ok", row))
            except DomainError as exc:
                results.append(("err", exc))

        threads = [
            threading.Thread(target=attempt, args=(f"race-{i}",)) for i in range(2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        winners = [item for item in results if item[0] == "ok"]
        losers = [item for item in results if item[0] == "err"]
        self.assertEqual(len(winners), 1, results)
        self.assertEqual(len(losers), 1, results)
        loser = losers[0][1]
        self.assertIsInstance(loser, DomainError)
        self.assertEqual(loser.code, "ownership_version_conflict")
        self.assertEqual(loser.status_code, 409)
        self.assertEqual(self._task_row("TASK-RACE")["owner_version"], 2)

    # ---------------------------------------------------------------- NEG-04
    def test_neg_04_rbac_cross_project_and_zero_state_change(self) -> None:
        snapshots = {
            task_id: self._task_row(task_id)["version"]
            for task_id in ("TASK-REV", "TASK-B1")
        }
        with self.assertRaises(DomainError) as ctx:
            self.service.pause_task(
                self.human,
                "TASK-B1",
                expected_version=1,
                reason="cross",
                idempotency_key="rbac-cross",
            )
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(DomainError) as ctx:
            self.service.pause_task(
                self.tester,
                "TASK-REV",
                expected_version=1,
                reason="tester",
                idempotency_key="rbac-test",
            )
        self.assertEqual(ctx.exception.code, "forbidden")
        with self.assertRaises(DomainError) as ctx:
            self.service.request_task_cancel(
                self.worker,
                "TASK-REV",
                expected_version=1,
                reason="worker",
                idempotency_key="rbac-wrk",
            )
        self.assertEqual(ctx.exception.code, "forbidden")
        with self.assertRaises(DomainError) as ctx:
            self.service.request_task_cancel(
                self.agent,
                "TASK-REV",
                expected_version=1,
                reason="agent",
                idempotency_key="rbac-agent",
            )
        self.assertEqual(ctx.exception.code, "forbidden")
        with self.assertRaises(DomainError) as ctx:
            self.service.confirm_task_cancel_terminated(
                self.tester,
                "TASK-STOP",
                expected_version=3,
                terminated_pids=[],
                residual_pids=[999],
                idempotency_key="rbac-confirm",
            )
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)
        untouched = self._task_row("TASK-STOP")
        self.assertEqual(untouched["cancellation_state"], "cancel_requested")
        self.assertEqual(untouched["version"], 3)
        with self.assertRaises(DomainError) as ctx:
            self.service.pause_task(
                self.human,
                "TASK-NOPE",
                expected_version=1,
                reason="missing",
                idempotency_key="rbac-missing",
            )
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        for task_id, version in snapshots.items():
            self.assertEqual(self._task_row(task_id)["version"], version)
        self.assertGreaterEqual(
            _scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE action = ?",
                ("auth.forbidden",),
            ),
            3,
        )

    # ------------------------------------------------------------ POS-04
    def test_pos_04_http_route_functions_wire_service(self) -> None:
        paused = api_pause_task(
            "TASK-HTTP",
            TaskPauseRequest(expected_version=1, reason="pause"),
            "route-pause",
            self.human,
            self.service,
        )
        self.assertEqual(paused["task"]["lifecycle_status"], "paused")
        with self.assertRaises(DomainError) as ctx:
            api_resume_task(
                "TASK-HTTP",
                TaskResumeRequest(
                    expected_version=paused["task"]["version"],
                    mandate_id="MAND-NOPE",
                ),
                "route-resume",
                self.human,
                self.service,
            )
        self.assertEqual(ctx.exception.code, "not_found")

        taken = api_change_ownership(
            "TASK-HTTP",
            TaskOwnershipRequest(
                mode="takeover", expected_owner_version=1, reason="take"
            ),
            "route-own",
            self.human,
            self.service,
        )
        self.assertEqual(taken["current_owner_id"], "AGT-HUM")

        cancelled = api_request_cancel(
            "TASK-HTTP",
            TaskCancelRequest(
                expected_version=taken["task"]["version"], reason="cancel"
            ),
            "route-cancel",
            self.human,
            self.service,
        )
        self.assertEqual(cancelled["task"]["cancellation_state"], "terminated")

        confirmed = api_confirm_terminated(
            "TASK-HTTP2",
            TaskCancelTerminatedRequest(
                expected_version=2,
                terminated_pids=[777],
                residual_pids=[],
                irreversible_side_effects=["file_written:out.txt", {"kind": "file"}],
            ),
            "route-confirm",
            self.human,
            self.service,
        )
        self.assertEqual(confirmed["task"]["cancellation_state"], "terminated")
        side_effects = json.loads(
            _scalar(
                self.db_path,
                "SELECT cancel_side_effects_json FROM tasks WHERE id = ?",
                ("TASK-HTTP2",),
            )
        )
        self.assertIn("file_written:out.txt", side_effects)
        self.assertIn({"kind": "file"}, side_effects)

        patched = api_patch_task(
            "TASK-HTTP3",
            TaskPatch(
                expected_revision_no=1,
                title="patched",
                claim_ownership=True,
                expected_owner_version=1,
            ),
            "route-patch",
            self.human,
            self.service,
        )
        self.assertEqual(patched["task"]["current_owner_id"], "AGT-HUM")

        revised = api_create_revision(
            "TASK-HTTP3",
            RevisionCreate(
                expected_revision_no=2,
                title="revised",
                goal="g",
                claim_ownership=False,
            ),
            "route-rev",
            self.human,
            self.service,
        )
        self.assertEqual(revised["task"]["current_owner_id"], "AGT-HUM")

    # ------------------------------------------------------------------ HTTP
    def test_http_control_fastpath_routes(self) -> None:
        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        headers = {
            "Authorization": f"Bearer {_HUM_TOKEN}",
            "Idempotency-Key": "http-1",
        }
        try:
            paused = client.post(
                "/api/v1/tasks/TASK-HTTP/pause",
                json={"expected_version": 1, "reason": "pause"},
                headers=headers,
            )
            self.assertEqual(paused.status_code, 200, paused.text)
            self.assertEqual(paused.json()["task"]["lifecycle_status"], "paused")
            paused_version = paused.json()["task"]["version"]

            missing = client.post(
                "/api/v1/tasks/TASK-HTTP/resume",
                json={"expected_version": paused_version, "mandate_id": "MAND-NOPE"},
                headers={**headers, "Idempotency-Key": "http-resume"},
            )
            self.assertEqual(missing.status_code, 404, missing.text)
            self.assertEqual(missing.json()["error"]["code"], "not_found")

            resumed = client.post(
                "/api/v1/tasks/TASK-HTTP/resume",
                json={"expected_version": paused_version, "mandate_id": "MAND-HTTP"},
                headers={**headers, "Idempotency-Key": "http-resume-ok"},
            )
            self.assertEqual(resumed.status_code, 200, resumed.text)
            self.assertEqual(resumed.json()["task"]["lifecycle_status"], "ready")

            taken = client.post(
                "/api/v1/tasks/TASK-HTTP/ownership",
                json={
                    "mode": "takeover",
                    "expected_owner_version": 1,
                    "reason": "take",
                },
                headers={**headers, "Idempotency-Key": "http-own"},
            )
            self.assertEqual(taken.status_code, 200, taken.text)
            self.assertEqual(taken.json()["current_owner_id"], "AGT-HUM")

            cancelled = client.post(
                "/api/v1/tasks/TASK-HTTP/cancel",
                json={
                    "expected_version": taken.json()["task"]["version"],
                    "reason": "cancel",
                },
                headers={**headers, "Idempotency-Key": "http-cancel"},
            )
            self.assertEqual(cancelled.status_code, 200, cancelled.text)
            self.assertEqual(
                cancelled.json()["task"]["cancellation_state"], "terminated"
            )

            confirmed = client.post(
                "/api/v1/tasks/TASK-HTTP2/cancel/terminated",
                json={
                    "expected_version": 2,
                    "terminated_pids": [777],
                    "residual_pids": [],
                    "irreversible_side_effects": [{"kind": "file"}],
                },
                headers={**headers, "Idempotency-Key": "http-confirm"},
            )
            self.assertEqual(confirmed.status_code, 200, confirmed.text)
            self.assertEqual(
                confirmed.json()["task"]["cancellation_state"], "terminated"
            )

            preempt_rev = client.post(
                "/api/v1/tasks/TASK-HTTP2/revisions",
                json={
                    "expected_revision_no": 1,
                    "title": "late",
                    "goal": "g",
                    "acceptance_criteria": [],
                    "constraints": [],
                },
                headers={**headers, "Idempotency-Key": "http-preempt-rev"},
            )
            self.assertEqual(preempt_rev.status_code, 409, preempt_rev.text)
            self.assertEqual(
                preempt_rev.json()["error"]["code"], "task_cancel_preempts_revision"
            )

            preempt_patch = client.patch(
                "/api/v1/tasks/TASK-HTTP2",
                json={"expected_revision_no": 1, "title": "late"},
                headers={**headers, "Idempotency-Key": "http-preempt-patch"},
            )
            self.assertEqual(preempt_patch.status_code, 409, preempt_patch.text)
            self.assertEqual(
                preempt_patch.json()["error"]["code"], "task_cancel_preempts_revision"
            )

            worker_headers = {"Authorization": f"Bearer {_WRK_TOKEN}"}
            worker_pause = client.post(
                "/api/v1/tasks/TASK-HTTP3/pause",
                json={"expected_version": 1, "reason": "x"},
                headers={**worker_headers, "Idempotency-Key": "http-worker-pause"},
            )
            self.assertEqual(worker_pause.status_code, 403, worker_pause.text)
            self.assertEqual(worker_pause.json()["error"]["code"], "forbidden")
            worker_cancel = client.post(
                "/api/v1/tasks/TASK-HTTP3/cancel",
                json={"expected_version": 1, "reason": "x"},
                headers={**worker_headers, "Idempotency-Key": "http-worker-cancel"},
            )
            self.assertEqual(worker_cancel.status_code, 403, worker_cancel.text)
            self.assertEqual(worker_cancel.json()["error"]["code"], "forbidden")

            patched = client.patch(
                "/api/v1/tasks/TASK-HTTP3",
                json={
                    "expected_revision_no": 1,
                    "title": "patched",
                    "claim_ownership": True,
                    "expected_owner_version": 1,
                },
                headers={**headers, "Idempotency-Key": "http-patch"},
            )
            self.assertEqual(patched.status_code, 200, patched.text)
            self.assertEqual(patched.json()["task"]["current_owner_id"], "AGT-HUM")

            revised = client.post(
                "/api/v1/tasks/TASK-HTTP3/revisions",
                json={
                    "expected_revision_no": 2,
                    "title": "revised",
                    "goal": "g",
                    "acceptance_criteria": [],
                    "constraints": [],
                    "claim_ownership": False,
                },
                headers={**headers, "Idempotency-Key": "http-rev"},
            )
            self.assertEqual(revised.status_code, 200, revised.text)
            self.assertEqual(revised.json()["task"]["current_owner_id"], "AGT-HUM")

            tester_headers = {"Authorization": f"Bearer {_TEST_TOKEN}"}
            denied = client.post(
                "/api/v1/tasks/TASK-HTTP3/pause",
                json={"expected_version": 1, "reason": "x"},
                headers={**tester_headers, "Idempotency-Key": "http-tester"},
            )
            self.assertEqual(denied.status_code, 403, denied.text)
            self.assertEqual(denied.json()["error"]["code"], "forbidden")

            cross = client.post(
                "/api/v1/tasks/TASK-B1/pause",
                json={"expected_version": 1, "reason": "x"},
                headers={**headers, "Idempotency-Key": "http-cross"},
            )
            self.assertEqual(cross.status_code, 403, cross.text)

            invalid = client.post(
                "/api/v1/tasks/TASK-HTTP3/pause",
                json={"reason": "no-version"},
                headers={**headers, "Idempotency-Key": "http-invalid"},
            )
            self.assertEqual(invalid.status_code, 422, invalid.text)
        finally:
            app.state.database.dispose()


if __name__ == "__main__":
    unittest.main()
