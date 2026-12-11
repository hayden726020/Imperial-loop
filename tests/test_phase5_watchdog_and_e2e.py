"""P5-S4（P5-WD）严格 TDD：独立 Watchdog、确定性恢复、副作用核验与跨节点接力。

覆盖 §7.3 `P5-WD-POS-01/02`、`P5-WD-NEG-01/02/03`、`P5-E2E-D-01/02`、
`P5-E2E-F-01/02`、`P5-ASYNC-MANDATE-02` 的 Watchdog 四分支、`drain_node`
超时三态推进、晚到终止回执二次放槽、`WORKER` `restricted_test` 404/列表隐藏、
`kernel_guard` 挂载与 6 条 HTTP 路由。单机多逻辑节点模拟仅证明控制面账本，
不冒充真实多物理机。全部使用临时库隔离，零仓库写入。
"""
from __future__ import annotations

import importlib
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from control_plane.api import create_app
from control_plane.db import Database
from control_plane.kernel_guard import (
    COMPONENT_TABLES,
    DEFAULT_REQUIRED_COMPONENTS,
    DEFERRED_STAGE_COMPONENTS,
    MandatoryKernelGuard,
    build_default_kernel_components,
)
from control_plane.service import ActorContext, DomainError, LedgerService
from tests.stage1.asgi_client import SyncASGIClient
from tests.test_phase5_autonomous_and_async_mandate import (
    _TOKENS,
    _TS,
    _rows,
    _scalar,
    _seed,
)

_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_SHA = "a" * 64
_NOW = "2026-12-10T02:00:00+00:00"

_PACKET = {
    "goal_acceptance_ref": "goal://relay",
    "git_sha": "deadbeef",
    "changed_refs": [],
    "evidence_refs": [],
    "unfinished": [],
    "environment": {},
    "knowledge_refs": [],
    "spill_refs": [],
    "pending_external_side_effects": [],
}

_EXTRA_SEED = f"""
INSERT INTO workers
  (id, name, status, capabilities_json, resource_limits_json,
   owner_actor_id, registered_at, last_seen_at, version)
VALUES
  ('W-2', 'Worker 2', 'online', '[]',
   '{{"cpu_percent":100,"memory_mb":1024,"disk_mb":4096,"slots":4}}',
   'AGT-DEV', '{_TS}', '{_TS}', 1);
INSERT INTO worker_instances
  (instance_id, worker_id, boot_id, status, capabilities_json,
   resource_limits_json, last_metrics_json, started_at,
   last_heartbeat_at, version)
VALUES
  ('WI-2', 'W-2', 'boot-2', 'online', '[]', '{{"slots":4}}',
   '{{"host_cpu_percent":10,"memory_mb":128,"disk_mb":128}}',
   '{_TS}', '{_NOW}', 1);
INSERT INTO node_lifecycle_states
  (node_id, lifecycle_state, share_paused, updated_at, version)
VALUES
  ('W-1', 'online', 0, '{_TS}', 1),
  ('W-2', 'online', 0, '{_TS}', 1);
UPDATE execution_leases
SET expires_at = '2026-12-10T01:00:00+00:00'
WHERE lease_id = 'L-A1';
INSERT INTO tasks
  (id, project_id, title, goal, priority, difficulty, lifecycle_status,
   execution_status, current_revision_id, current_revision_no, created_by,
   current_owner_id, origin_type, owner_version, created_at, updated_at,
   version)
VALUES
  ('TSK-NOPROG', 'PRJ-A', 'NP', 'NP', 'normal', 'easy', 'running',
   'running', 'REV-NOPROG', 1, 'AGT-DEV', 'AGT-DEV', 'human', 1,
   '{_TS}', '{_TS}', 1),
  ('TSK-RESTRICTED', 'PRJ-A', 'R', 'R', 'normal', 'easy', 'ready',
   'pending', 'REV-RESTRICTED', 1, 'AGT-DEV', NULL, 'human', 1,
   '{_TS}', '{_TS}', 1);
INSERT INTO task_revisions
  (id, task_id, revision_no, title, goal, created_by, created_at,
   content_hash)
VALUES
  ('REV-NOPROG', 'TSK-NOPROG', 1, 'NP', 'NP', 'AGT-DEV', '{_TS}',
   '{'1' * 64}'),
  ('REV-RESTRICTED', 'TSK-RESTRICTED', 1, 'R', 'R', 'AGT-DEV', '{_TS}',
   '{'2' * 64}');
INSERT INTO task_mandates
  (id, project_id, task_id, revision_id, parent_mandate_id,
   root_mandate_id, granted_by_actor_id, human_grantor_id,
   target_profile_id, allowed_actions_json, allowed_tools_json,
   allowed_executors_json, allowed_path_prefixes_json,
   max_merge_risk, max_release_risk, budget_envelope_json, status,
   mandate_version, expires_at, created_at, updated_at)
VALUES
  ('TM-NOPROG', 'PRJ-A', 'TSK-NOPROG', 'REV-NOPROG', NULL, 'TM-NOPROG',
   'AGT-GOV', 'AGT-GOV', 'PRF-CODER', '["task.read"]', '[]', '[]', '[]',
   'M1', 'R0', '{{}}', 'active', 1, NULL, '{_TS}', '{_TS}'),
  ('TM-RESTRICTED', 'PRJ-A', 'TSK-RESTRICTED', 'REV-RESTRICTED', NULL,
   'TM-RESTRICTED', 'AGT-GOV', 'AGT-GOV', 'PRF-CODER', '["task.read"]',
   '[]', '[]', '[]', 'M1', 'R0', '{{}}', 'active', 1, NULL,
   '{_TS}', '{_TS}');
INSERT INTO async_tool_calls
  (call_id, project_id, event_id, task_id, agent_instance_id, session_id,
   tool_name, status, request_ref, request_sha256, result_ref,
   result_sha256, fencing_token, idempotency_key, created_at, updated_at,
   version)
VALUES
  ('CALL-DUP1', 'PRJ-A', 'EV-OK', 'TSK-A1', 'AI-1', 'SES-A1',
   'read_file', 'completed', 'request://dup', '{_SHA}', 'result://dup1',
   '{_SHA}', 1, 'dup-1', '{_TS}', '{_TS}', 1),
('CALL-DUP2', 'PRJ-A', 'EV-OK', 'TSK-A1', 'AI-1', 'SES-A1',
    'read_file', 'completed', 'request://dup', '{_SHA}', 'result://dup2',
    '{_SHA}', 1, 'dup-2', '{_TS}', '{_TS}', 1),
  ('CALL-REPEAT', 'PRJ-A', 'EV-OK', 'TSK-A1', 'AI-1', 'SES-A1',
   'read_file', 'completed', 'request://repeat', '{_SHA}', 'result://repeat',
   '{_SHA}', 1, 'call-repeat', '{_TS}', '{_TS}', 1);
INSERT INTO agent_instances
  (id, project_id, profile_id, node_id, daemon_instance_id,
   parent_instance_id, bound_task_id, bound_mandate_id,
   current_session_id, lifecycle_status, created_by, created_at,
   updated_at, version)
VALUES
  ('AI-NOPROG', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', NULL, 'TSK-NOPROG',
   'TM-NOPROG', 'SES-NOPROG', 'idle', 'AGT-DEV', '{_TS}', '{_TS}', 1);
INSERT INTO agent_sessions
  (id, project_id, agent_instance_id, profile_id, task_id, mandate_id,
   seq_no, executor_kind, status, evidence_summary_json, opened_at, version)
VALUES
  ('SES-NOPROG', 'PRJ-A', 'AI-NOPROG', 'PRF-CODER', 'TSK-NOPROG',
   'TM-NOPROG', 1, 'local_deterministic', 'active', '{{}}', '{_TS}', 1);
INSERT INTO watchdog_findings
  (finding_id, project_id, task_id, agent_instance_id, session_id,
   async_tool_call_id, target_key, finding_kind, status, attempt_count,
   max_retries, last_error_code, blocked_reason, evidence_ref,
   evidence_sha256, semantic_diagnosis_ref, idempotency_key, detected_at,
   updated_at, version)
VALUES
  ('WF-SAFE', 'PRJ-A', 'TSK-A1', 'AI-1', 'SES-A1', 'CALL-OK',
   'call:CALL-OK', 'external_side_effect_unknown', 'open', 0, 3,
   NULL, NULL, 'evidence://wf-safe', '{_SHA}', NULL, 'wf-safe',
   '{_TS}', '{_TS}', 1),
  ('WF-APPLIED', 'PRJ-A', 'TSK-A1', 'AI-1', 'SES-A1', 'CALL-CANCEL',
   'call:CALL-CANCEL', 'external_side_effect_unknown', 'open', 0, 3,
   NULL, NULL, 'evidence://wf-applied', '{_SHA}', NULL, 'wf-applied',
   '{_TS}', '{_TS}', 1),
  ('WF-UNK', 'PRJ-A', 'TSK-A1', 'AI-1', 'SES-A1', 'CALL-EXP',
   'call:CALL-EXP', 'external_side_effect_unknown', 'open', 0, 3,
   NULL, NULL, 'evidence://wf-unk', '{_SHA}', NULL, 'wf-unk',
   '{_TS}', '{_TS}', 1),
  ('WF-UNSAFE', 'PRJ-A', 'TSK-A1', 'AI-1', 'SES-A1', 'CALL-REV',
   'call:CALL-REV', 'external_side_effect_unknown', 'open', 0, 3,
   NULL, NULL, 'evidence://wf-unsafe', '{_SHA}', NULL, 'wf-unsafe',
   '{_TS}', '{_TS}', 1),
  ('WF-NOCHECK', 'PRJ-A', 'TSK-A1', 'AI-1', 'SES-A1', 'CALL-UNBOUND',
   'call:CALL-UNBOUND', 'external_side_effect_unknown', 'open', 0, 3,
   NULL, NULL, 'evidence://wf-nocheck', '{_SHA}', NULL, 'wf-nocheck',
   '{_TS}', '{_TS}', 1),
  ('WF-MAX', 'PRJ-A', 'TSK-A1', 'AI-1', 'SES-A1', NULL,
   'instance:AI-1', 'external_side_effect_unknown', 'open', 3, 3,
   NULL, NULL, 'evidence://wf-max', '{_SHA}', NULL, 'wf-max',
   '{_TS}', '{_TS}', 1),
  ('WF-REV', 'PRJ-A', 'TSK-REV', 'AI-REV', 'SES-REV', NULL,
   'instance:AI-REV', 'mandate_invalid', 'open', 0, 3, NULL, NULL,
   'evidence://wf-rev', '{_SHA}', NULL, 'wf-rev', '{_TS}', '{_TS}', 1),
  ('WF-STOP', 'PRJ-A', 'TSK-A1', 'AI-1', 'SES-A1', NULL,
   'task:TSK-A1', 'no_progress', 'open', 0, 3, NULL, NULL,
   'evidence://wf-stop', '{_SHA}', NULL, 'wf-stop', '{_TS}', '{_TS}', 1),
  ('WF-RESTRICTED', 'PRJ-A', 'TSK-RESTRICTED', NULL, NULL, NULL,
   'task:TSK-RESTRICTED', 'no_progress', 'open', 0, 3, NULL, NULL,
   'evidence://wf-restricted', '{_SHA}', NULL, 'wf-restricted',
   '{_TS}', '{_TS}', 1),
  ('WF-B', 'PRJ-B', 'TSK-B', NULL, NULL, NULL, 'task:TSK-B',
   'no_progress', 'open', 0, 3, NULL, NULL, 'evidence://wf-b',
   '{_SHA}', NULL, 'wf-b', '{_TS}', '{_TS}', 1);
INSERT INTO memory_artifacts
  (artifact_id, project_id, task_id, session_id, event_id, artifact_kind,
   storage_mode, storage_ref, storage_sha256, raw_preserved, byte_size,
   token_estimate, measurement_kind, visibility_scope, retention_class,
   credential_scan, idempotency_key, created_by, created_at, version)
VALUES
  ('ART-RESTRICTED', 'PRJ-A', 'TSK-RESTRICTED', NULL, NULL, 'raw',
   'inline', 'mem://restricted', '{_SHA}', 1, 16, 4, 'unknown',
   'restricted_test', 'task', 'clean', 'art-restricted', 'AGT-DEV',
   '{_TS}', 1);
INSERT INTO audit_events
  (audit_id, actor_type, actor_id, action, object_type, object_id,
   project_id, payload_json, created_at)
VALUES
  ('AUD-REPEAT-SEED', 'agent_service', 'AGT-AGT', 'event.rejected',
   'async_tool', 'CALL-REPEAT', 'PRJ-A',
   json_object('attempted_action', 'event.async.complete',
               'reason', 'async_tool_result_stale'), '{_TS}');
"""


def _view(rows: list[tuple]) -> list[str]:
    return [str(row[0]) for row in rows]


class Phase5WatchdogAndE2ETest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p5-s4-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "p5s4.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
        self._exec(_EXTRA_SEED)
        self._exec(
            "UPDATE agent_profiles SET max_concurrent_instances=10 "
            "WHERE id='PRF-CODER'")
        self.service = LedgerService(self.database)
        self.governor = ActorContext(
            actor_id="AGT-GOV", actor_type="supreme_governor", name="Gov")
        self.developer = ActorContext(
            actor_id="AGT-DEV", actor_type="developer", name="Dev")
        self.agent = ActorContext(
            actor_id="AGT-AGT", actor_type="agent_service", name="Agt")
        self.worker = ActorContext(
            actor_id="AGT-WRK", actor_type="worker_service", name="Wrk")
        self.tester = ActorContext(
            actor_id="AGT-TST", actor_type="tester", name="Tst")

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    @staticmethod
    def _wd():
        return importlib.import_module("control_plane.watchdog")

    @staticmethod
    def _autonomy():
        return importlib.import_module("control_plane.autonomy")

    def _exec(self, script: str) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.executescript(script)
            conn.commit()
        finally:
            conn.close()

    def _count(self, table: str) -> int:
        return int(_scalar(self.db_path, f"SELECT COUNT(*) FROM {table}") or 0)

    def _audit_count(self, action: str) -> int:
        return int(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events WHERE action=?",
                    (action,)) or 0)

    def _assert_error(self, code: str, status: int, fn) -> DomainError:
        with self.assertRaises(DomainError) as ctx:
            fn()
        self.assertEqual(ctx.exception.code, code)
        self.assertEqual(ctx.exception.status_code, status)
        return ctx.exception

    def _cycle(self, **overrides):
        body = {
            "now": _NOW,
            "max_findings": 50,
            "dry_run": False,
            "idempotency_key": "cycle-1",
        }
        body.update(overrides)
        return self._wd().run_watchdog_cycle(
            self.service, self.developer, "PRJ-A", **body)

    def _recover(self, finding_id: str, action: str, key: str):
        return self._wd().recover_watchdog_finding(
            self.service, self.developer, finding_id, action=action,
            evidence_ref=f"evidence://{finding_id}", evidence_sha256=_SHA,
            idempotency_key=key)

    def _refresh_live_node(self) -> None:
        now_utc = datetime.now(timezone.utc).isoformat()
        expires = (
            datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        self._exec(
            "UPDATE worker_instances SET last_heartbeat_at="
            f"'{now_utc}' WHERE instance_id='WI-1'")
        self._exec(
            "UPDATE execution_leases SET expires_at="
            f"'{expires}' WHERE lease_id='L-A1'")

    def _drain_states(self) -> list[str]:
        payload = _scalar(
            self.db_path,
            "SELECT payload_json FROM audit_events "
            "WHERE action='autonomy.node.drain_expired' "
            "ORDER BY rowid DESC LIMIT 1")
        if payload is None:
            return []
        return sorted(json.loads(payload).get("cancellation_states") or [])

    def _assert_drain_states(self, *expected: str) -> None:
        self.assertEqual(self._drain_states(), sorted(expected))

    def _relay(self, instance_id: str, key: str, *, packet=None):
        body_packet = packet if packet is not None else json.loads(
            json.dumps(_PACKET))
        return self._wd().relay_instance(
            self.service, self.developer, instance_id,
            target_node_id="W-2", target_daemon_instance_id="WI-2",
            handoff_packet=body_packet, idempotency_key=key)

    def _verify(self, key: str, *, task_id: str = "TSK-A1", **overrides):
        body = {
            "task_id": task_id,
            "check_kind": "process_terminated",
            "expected_state": "running",
            "observed_state": "stopped",
            "verdict": "safe_to_retry",
            "evidence_ref": "evidence://verify",
            "evidence_sha256": _SHA,
            "idempotency_key": key,
        }
        body.update(overrides)
        return self._wd().verify_side_effect_state(
            self.service, self.developer, **body)

    # P5-WD-POS-01 ---------------------------------------------------
    def test_wd_pos_01_cycle_recovers_heartbeat_and_lease_blocks_no_progress(
        self,
    ) -> None:
        result = self._cycle()
        self.assertFalse(result["dry_run"])
        by_target = {
            (item["target_key"], item["finding_kind"]): item
            for item in result["findings"]
        }
        heartbeat = by_target[("instance:AI-1", "heartbeat_lost")]
        self.assertEqual(heartbeat["status"], "recovered")
        self.assertGreaterEqual(heartbeat["attempt_count"], 1)
        lease = by_target[("instance:AI-1", "lease_timeout")]
        self.assertEqual(lease["status"], "recovered")
        self.assertGreaterEqual(lease["attempt_count"], 1)
        no_progress = by_target[("task:TSK-NOPROG", "no_progress")]
        self.assertEqual(no_progress["status"], "recovering")
        self.assertEqual(no_progress["attempt_count"], 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_checkpoints "
                    "WHERE session_id='SES-NOPROG'"), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM tasks "
                    "WHERE id='TSK-NOPROG'"), "running")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_leases WHERE lease_id='L-A1'"),
            "revoked")
        self.assertEqual(
            _scalar(self.db_path, "SELECT status FROM workers WHERE id='W-1'"),
            "offline")
        self.assertGreaterEqual(
            self._count("watchdog_findings"),
            len({
                (item["target_key"], item["finding_kind"])
                for item in result["findings"]
            }),
        )
        second = self._cycle(idempotency_key="cycle-2")
        no_progress = next(
            item for item in second["findings"]
            if item["target_key"] == "task:TSK-NOPROG"
            and item["finding_kind"] == "no_progress")
        self.assertEqual(no_progress["status"], "blocked")
        self.assertTrue(no_progress["blocked_reason"])
        self.assertEqual(no_progress["attempt_count"], 2)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM tasks "
                    "WHERE id='TSK-NOPROG'"), "paused")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_checkpoints "
                    "WHERE session_id='SES-NOPROG'"), 1)

    def test_wd_pos_01_dry_run_is_read_only(self) -> None:
        findings_before = self._count("watchdog_findings")
        audits_before = self._count("audit_events")
        result = self._wd().run_watchdog_cycle(
            self.service, self.developer, "PRJ-A", now=_NOW, max_findings=50,
            dry_run=True, idempotency_key="dry-1")
        self.assertTrue(result["dry_run"])
        self.assertGreater(result["detected"], 0)
        self.assertTrue(all(item["status"] == "open" for item in result["findings"]))
        self.assertEqual(self._count("watchdog_findings"), findings_before)
        self.assertEqual(self._count("audit_events"), audits_before)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_leases WHERE lease_id='L-A1'"),
            "active")

    # P5-WD-POS-02 ---------------------------------------------------
    def test_wd_pos_02_safe_to_retry_and_already_applied(self) -> None:
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-SAFE', 'PRJ-A', 'TSK-A1', 'CALL-OK', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://safe', '{_SHA}', 'sec-safe', 'AGT-WRK', "
            f"'{_NOW}')")
        safe = self._recover("WF-SAFE", "retry", "recover-safe")
        self.assertEqual(safe["finding"]["status"], "recovering")
        self.assertEqual(safe["finding"]["attempt_count"], 1)
        self.assertEqual(safe["side_effect_verdict"], "safe_to_retry")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT result_ref FROM async_tool_calls "
                    "WHERE call_id='CALL-OK'"), None)
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                "AND object_id='WF-SAFE'") or 0),
            1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM budget_reservations "
                    "WHERE id='BR-UNCOMMITTED'"), "released")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM budget_reservations "
                    "WHERE id='BR-ACTUAL'"), "settled")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM budget_reservations "
                    "WHERE id='BR-UNKNOWN'"), "conservative_held")
        self._assert_error(
            "watchdog_retry_exhausted", 409,
            lambda: self._recover(
                "WF-SAFE", "retry", "recover-safe-second"))
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                "AND object_id='WF-SAFE'") or 0),
            1)
        retried = self._cycle(idempotency_key="pos-02-receipt-wait")
        item = next(
            f for f in retried["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(item["finding_id"], "WF-SAFE")
        self.assertEqual(item["status"], "blocked")
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                "AND object_id='WF-SAFE'") or 0),
            1)
        self.assertGreaterEqual(
            self._audit_count("watchdog.retry_exhausted"), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls "
                    "WHERE call_id='CALL-OK'"), "pending")

        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-APPLIED', 'PRJ-A', 'TSK-A1', 'CALL-CANCEL', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'already_applied', "
            f"'evidence://applied', '{_SHA}', 'sec-applied', 'AGT-WRK', "
            f"'{_NOW}')")
        applied = self._recover("WF-APPLIED", "retry", "recover-applied")
        self.assertEqual(applied["finding"]["status"], "recovered")
        self.assertEqual(applied["side_effect_verdict"], "already_applied")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls "
                    "WHERE call_id='CALL-CANCEL'"), "completed")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT result_ref FROM async_tool_calls "
                    "WHERE call_id='CALL-CANCEL'"), "evidence://applied")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT result_sha256 FROM async_tool_calls "
                    "WHERE call_id='CALL-CANCEL'"), _SHA)
        self.assertGreaterEqual(
            self._audit_count("watchdog.side_effect.converged"), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls "
                    "WHERE call_id='CALL-OK'"), "pending")

    # P5-WD-NEG-01 ---------------------------------------------------
    def test_wd_neg_01_retry_exhausted_blocks(self) -> None:
        self._assert_error(
            "watchdog_retry_exhausted", 409,
            lambda: self._recover("WF-MAX", "retry", "recover-max"))
        row = _rows(
            self.db_path,
            "SELECT status, blocked_reason FROM watchdog_findings "
            "WHERE finding_id='WF-MAX'")[0]
        self.assertEqual(row[0], "blocked")
        self.assertTrue(row[1])
        self.assertEqual(self._audit_count("watchdog.retry_exhausted"), 1)

    # P5-WD-NEG-02 / P5-ASYNC-MANDATE-02 -----------------------------
    def test_wd_neg_02_mandate_invalid_retry_relay_403_stop_block_pass(
        self,
    ) -> None:
        before = _rows(
            self.db_path,
            "SELECT status, version FROM watchdog_findings "
            "WHERE finding_id='WF-REV'")[0]
        self._assert_error(
            "async_mandate_invalid", 403,
            lambda: self._recover("WF-REV", "retry", "recover-rev-retry"))
        self._assert_error(
            "async_mandate_invalid", 403,
            lambda: self._recover("WF-REV", "relay", "recover-rev-relay"))
        after = _rows(
            self.db_path,
            "SELECT status, version FROM watchdog_findings "
            "WHERE finding_id='WF-REV'")[0]
        self.assertEqual(tuple(after), tuple(before))
        self.assertEqual(self._audit_count("async.mandate.rejected"), 2)
        stopped = self._recover("WF-REV", "stop", "recover-rev-stop")
        self.assertEqual(stopped["finding"]["status"], "blocked")
        blocked = self._recover("WF-STOP", "block", "recover-stop-block")
        self.assertEqual(blocked["finding"]["status"], "blocked")
        self.assertEqual(self._audit_count("async.mandate.rejected"), 2)

    # P5-WD-NEG-03 ---------------------------------------------------
    def test_wd_neg_03_side_effect_unknown_and_unsafe_block_retry(self) -> None:
        for check_id, call_id, verdict in (
            ("SEC-UNK", "CALL-EXP", "unknown"),
            ("SEC-UNSAFE", "CALL-REV", "unsafe"),
        ):
            self._exec(
                "INSERT INTO side_effect_checks "
                "(check_id, project_id, task_id, async_tool_call_id, "
                "agent_instance_id, check_kind, expected_state, "
                "observed_state, verdict, evidence_ref, evidence_sha256, "
                "idempotency_key, checked_by, checked_at) VALUES "
                f"('{check_id}', 'PRJ-A', 'TSK-A1', '{call_id}', 'AI-1', "
                "'process_terminated', 'running', 'stopped', "
                f"'{verdict}', 'evidence://{check_id}', '{_SHA}', "
                f"'{check_id}', 'AGT-WRK', '{_NOW}')")
        self._assert_error(
            "side_effect_verification_unknown", 409,
            lambda: self._recover("WF-UNK", "retry", "recover-unk"))
        self._assert_error(
            "side_effect_unsafe", 409,
            lambda: self._recover("WF-UNSAFE", "retry", "recover-unsafe"))
        self._assert_error(
            "side_effect_verification_required", 409,
            lambda: self._recover("WF-NOCHECK", "retry", "recover-nocheck"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM watchdog_findings "
                    "WHERE finding_id='WF-UNK'"), "open")

    # P5-E2E-D-01 ----------------------------------------------------
    def test_e2e_d_01_relay_single_host_multi_logical_node(self) -> None:
        self._exec(
            "UPDATE agent_profiles SET max_concurrent_instances=10 "
            "WHERE id='PRF-CODER'")
        result = self._wd().relay_instance(
            self.service, self.developer, "AI-1",
            target_node_id="W-2", target_daemon_instance_id="WI-2",
            handoff_packet=_PACKET, idempotency_key="relay-1")
        new_instance = result["new_instance_id"]
        new_session = result["new_session_id"]
        self.assertTrue(new_instance)
        self.assertTrue(new_session)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT node_id FROM agent_instances WHERE id=?",
                    (new_instance,)), "W-2")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM agent_instances WHERE id='AI-1'"),
            "stopped")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT stop_reason FROM agent_instances WHERE id='AI-1'"),
            "relayed")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM agent_sessions WHERE id='SES-A1'"),
            "rotated")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT previous_session_id FROM agent_sessions WHERE id=?",
                    (new_session,)), "SES-A1")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_leases WHERE lease_id='L-A1'"),
            "revoked")
        self.assertIn('"status": "revoked"', result["old_lease_end_proof"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT recovery_status FROM session_handoff_packets "
                    "WHERE handoff_id=?", (result["handoff_id"],)), "pending")
        self.assertEqual(self._count("lease_handoffs"), 0)
        recovered = self.service.recover_session(
            self.developer, result["handoff_id"],
            new_session_id=result["new_session_id"],
            idempotency_key="relay-recover-1")
        self.assertEqual(recovered["recovery_status"], "recovered")
        with self.assertRaises(DomainError) as ctx:
            self.service.renew_lease(
                self.governor, "L-A1", epoch=1, ttl_seconds=60,
                idempotency_key="renew-stale")
        self.assertEqual(ctx.exception.status_code, 409)

    # P5-E2E-D-02 ----------------------------------------------------
    def test_e2e_d_02_heartbeat_offline_and_new_boot(self) -> None:
        self._cycle(idempotency_key="cycle-offline")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_state FROM node_lifecycle_states "
                    "WHERE node_id='W-1'"), "offline")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_leases WHERE lease_id='L-A1'"),
            "revoked")
        self._exec(
            "UPDATE node_lifecycle_states SET lifecycle_state='online', "
            "last_state_reason='new_boot', updated_at="
            f"'{_NOW}', version=version+1 WHERE node_id='W-1'")
        self._exec(
            "INSERT INTO worker_instances "
            "(instance_id, worker_id, boot_id, status, capabilities_json, "
            "resource_limits_json, last_metrics_json, started_at, "
            "last_heartbeat_at, version) VALUES "
            "('WI-1B', 'W-1', 'boot-1b', 'online', '[]', '{\"slots\":4}', "
            "'{\"host_cpu_percent\":10,\"memory_mb\":128,\"disk_mb\":128}', "
            f"'{_NOW}', '{_NOW}', 1)")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_state FROM node_lifecycle_states "
                    "WHERE node_id='W-1'"), "online")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM node_lifecycle_states "
                    "WHERE node_id='W-1'"), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_leases WHERE lease_id='L-A1'"),
            "revoked")
        with self.assertRaises(DomainError) as ctx:
            self.service.renew_lease(
                self.governor, "L-A1", epoch=1, ttl_seconds=60,
                idempotency_key="renew-offline")
        self.assertEqual(ctx.exception.status_code, 409)

    # P5-E2E-F-01/02 -------------------------------------------------
    def test_e2e_f_02_unrecoverable_blocks_with_escalation_audit(self) -> None:
        first = self._cycle(idempotency_key="cycle-f2")
        by_target = {
            (item["target_key"], item["finding_kind"]): item
            for item in first["findings"]
        }
        mandate = by_target[("instance:AI-REV", "mandate_invalid")]
        self.assertEqual(mandate["status"], "blocked")
        self.assertEqual(mandate["attempt_count"], 0)
        self.assertTrue(mandate["blocked_reason"])
        unknown = by_target[("call:CALL-EXP", "external_side_effect_unknown")]
        self.assertEqual(unknown["status"], "open")
        self.assertEqual(unknown["attempt_count"], 0)
        second = self._cycle(idempotency_key="cycle-f2b")
        replay = next(
            item for item in second["findings"]
            if item["target_key"] == "call:CALL-EXP"
            and item["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(replay["finding_id"], unknown["finding_id"])
        self.assertEqual(replay["status"], "open")
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-F2-UNSAFE', 'PRJ-A', 'TSK-A1', 'CALL-EXP', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'unsafe', "
            f"'evidence://f2-unsafe', '{_SHA}', 'sec-f2-unsafe', 'AGT-WRK', "
            f"'{_NOW}')")
        third = self._cycle(idempotency_key="cycle-f2c")
        blocked = next(
            item for item in third["findings"]
            if item["target_key"] == "call:CALL-EXP"
            and item["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["blocked_reason"], "unsafe")
        self.assertGreaterEqual(self._audit_count("watchdog.finding.blocked"), 1)
        self.assertGreaterEqual(self._audit_count("watchdog.cycle"), 1)
        self.assertGreaterEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM cabinet_reports "
                    "WHERE task_id='TSK-A1'"), 1)
        self.assertIsNotNone(
            _scalar(self.db_path,
                    "SELECT status FROM unowned_claim_queue "
                    "WHERE task_id='TSK-A1'"))

    def test_e2e_f_01_deterministic_detection_has_expected_kinds(self) -> None:
        result = self._cycle(idempotency_key="cycle-f1")
        kinds = {item["finding_kind"] for item in result["findings"]}
        for kind in (
            "heartbeat_lost",
            "lease_timeout",
            "no_progress",
            "repeated_call",
            "external_side_effect_unknown",
            "mandate_invalid",
        ):
            self.assertIn(kind, kinds)
        repeated = [
            item for item in result["findings"]
            if item["finding_kind"] == "repeated_call"
        ]
        self.assertTrue(repeated)
        self.assertEqual(repeated[0]["status"], "recovered")

    # §2.4 drain timeout ---------------------------------------------
    def test_r2_drain_timeout_stops_then_terminates_with_receipt(self) -> None:
        self._refresh_live_node()
        self._exec(
            "UPDATE node_lifecycle_states SET lifecycle_state='draining', "
            f"last_state_reason='drain', updated_at='{_TS}' WHERE node_id='W-1'")
        self._exec(
            "UPDATE tasks SET lifecycle_status='running', "
            "execution_status='running' WHERE id='TSK-A1'")
        self._exec(
            "INSERT INTO audit_events "
            "(audit_id, actor_type, actor_id, action, object_type, object_id, "
            "project_id, payload_json, created_at) VALUES "
            "('AUD-DRAIN', 'developer', 'AGT-DEV', 'autonomy.node.drained', "
            "'node', 'W-1', 'PRJ-A', "
            "'{\"reason\":\"drain\",\"drain_timeout_seconds\":1,"
            "\"drain_deadline_at\":\"2026-12-10T00:00:30+00:00\"}', "
            f"'{_TS}')")
        first = self._cycle(idempotency_key="cycle-drain-1")
        self.assertIn("W-1", first["drain_advanced"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "cancel_requested")
        self.assertIsNotNone(
            _scalar(self.db_path,
                    "SELECT cancel_requested_at FROM tasks WHERE id='TSK-A1'"))
        self.assertIsNone(
            _scalar(self.db_path,
                    "SELECT cancel_terminated_at FROM tasks WHERE id='TSK-A1'"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_leases WHERE lease_id='L-A1'"),
            "active")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls WHERE call_id='CALL-OK'"),
            "pending")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM agent_instances WHERE id='AI-1'"),
            "running")
        self._assert_drain_states("cancel_requested")
        second = self._cycle(idempotency_key="cycle-drain-2")
        self.assertIn("W-1", second["drain_advanced"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "stopping")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_leases WHERE lease_id='L-A1'"),
            "revoked")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls WHERE call_id='CALL-OK'"),
            "cancelled")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM agent_instances WHERE id='AI-1'"),
            "paused")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT stop_reason FROM agent_instances WHERE id='AI-1'"),
            "drain_timeout")
        self._assert_drain_states("stopping")
        self.assertNotIn(
            ("instance:AI-1", "heartbeat_lost"),
            {(item["target_key"], item["finding_kind"])
             for item in second["findings"]})
        third = self._cycle(idempotency_key="cycle-drain-3")
        self.assertIn("W-1", third["drain_advanced"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "stopping")
        self.assertIsNone(
            _scalar(self.db_path,
                    "SELECT cancel_terminated_at FROM tasks WHERE id='TSK-A1'"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM budget_reservations "
                    "WHERE id='BR-ACTUAL'"), "reserved")
        self.assertEqual(self._drain_states(), [])
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-DRAIN', 'PRJ-A', 'TSK-A1', NULL, 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://drain', '{_SHA}', 'sec-drain', 'AGT-WRK', "
            f"'{_NOW}'), "
            "('SEC-DRAIN-OK2', 'PRJ-A', 'TSK-A1', NULL, 'AI-OK2', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://drain-ok2', '{_SHA}', 'sec-drain-ok2', 'AGT-WRK', "
            f"'{_NOW}'), "
            "('SEC-DRAIN-NULLMAND', 'PRJ-A', 'TSK-A1', NULL, 'AI-NULLMAND', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://drain-nullmand', '{_SHA}', 'sec-drain-nullmand', "
            f"'AGT-WRK', '{_NOW}')")
        fourth = self._cycle(idempotency_key="cycle-drain-4")
        self.assertIn("W-1", fourth["drain_advanced"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "terminated")
        self.assertIsNotNone(
            _scalar(self.db_path,
                    "SELECT cancel_terminated_at FROM tasks WHERE id='TSK-A1'"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT pause_reason FROM tasks WHERE id='TSK-A1'"),
            "drain_timeout")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT stop_reason FROM agent_instances WHERE id='AI-1'"),
            "drain_timeout")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM budget_reservations "
                    "WHERE id='BR-UNCOMMITTED'"), "released")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM budget_reservations "
                    "WHERE id='BR-ACTUAL'"), "settled")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM budget_reservations "
                    "WHERE id='BR-UNKNOWN'"), "conservative_held")
        self._assert_drain_states("terminated")
        self.assertEqual(self._audit_count("autonomy.node.drain_expired"), 4)

    def test_r2_advance_drains_before_detect(self) -> None:
        self._refresh_live_node()
        self._exec(
            "UPDATE node_lifecycle_states SET lifecycle_state='draining', "
            f"last_state_reason='drain', updated_at='{_TS}' WHERE node_id='W-1'")
        self._exec(
            "INSERT INTO audit_events "
            "(audit_id, actor_type, actor_id, action, object_type, object_id, "
            "project_id, payload_json, created_at) VALUES "
            "('AUD-DRAIN-2', 'developer', 'AGT-DEV', 'autonomy.node.drained', "
            "'node', 'W-1', 'PRJ-A', "
            "'{\"reason\":\"drain\",\"drain_timeout_seconds\":1,"
            "\"drain_deadline_at\":\"2026-12-10T00:00:30+00:00\"}', "
            f"'{_TS}')")
        first = self._cycle(idempotency_key="cycle-order")
        self.assertIn("W-1", first["drain_advanced"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "cancel_requested")
        second = self._cycle(idempotency_key="cycle-order-2")
        self.assertIn("W-1", second["drain_advanced"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "stopping")
        self.assertNotIn(
            ("instance:AI-1", "heartbeat_lost"),
            {(item["target_key"], item["finding_kind"])
             for item in second["findings"]})

    # late process receipt -------------------------------------------
    def test_late_process_receipt_releases_slot_without_settling_hold(self) -> None:
        self._exec(
            "UPDATE budget_reservations SET status='released', "
            "active_slot_held=0 WHERE id IN ('BR-UNCOMMITTED','BR-ACTUAL')")
        self._exec(
            "UPDATE budget_reservations SET status='conservative_held', "
            "usage_kind='unknown', held_calls=4, held_tokens=400, "
            "held_cost_micros=40, active_slot_held=1 WHERE id='BR-UNKNOWN'")
        self._exec(
            "UPDATE budget_pools SET active_slots_held=1, "
            "conservative_held_calls=4, conservative_held_tokens=400, "
            "conservative_held_cost_micros=40 WHERE id='P-1'")
        self._exec(
            "UPDATE task_budget_envelopes SET active_slots_held=1, "
            "conservative_held_calls=4, conservative_held_tokens=400, "
            "conservative_held_cost_micros=40 WHERE id='E-A1'")
        result = self._wd().verify_side_effect_state(
            self.service, self.developer, task_id="TSK-A1",
            check_kind="process_terminated", expected_state="running",
            observed_state="stopped", verdict="safe_to_retry",
            evidence_ref="evidence://late", evidence_sha256=_SHA,
            agent_instance_id="AI-1", idempotency_key="late-receipt-1")
        self.assertEqual(result["released_reservation_ids"], ["BR-UNKNOWN"])
        self.assertEqual(result["freed_slots"], 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slot_held FROM budget_reservations "
                    "WHERE id='BR-UNKNOWN'"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slots_held FROM budget_pools WHERE id='P-1'"),
            0)
        self.assertEqual(
            tuple(_rows(
                self.db_path,
                "SELECT conservative_held_calls, conservative_held_tokens, "
                "conservative_held_cost_micros FROM budget_pools "
                "WHERE id='P-1'")[0]), (4, 400, 40))
        replay = self._wd().verify_side_effect_state(
            self.service, self.developer, task_id="TSK-A1",
            check_kind="process_terminated", expected_state="running",
            observed_state="stopped", verdict="safe_to_retry",
            evidence_ref="evidence://late-2", evidence_sha256=_SHA,
            agent_instance_id="AI-1", idempotency_key="late-receipt-2")
        self.assertEqual(replay["released_reservation_ids"], [])

    # restricted_test WORKER hidden --------------------------------
    def test_worker_restricted_finding_hidden_404(self) -> None:
        self._assert_error(
            "watchdog_finding_not_found", 404,
            lambda: self._wd().get_watchdog_finding(
                self.service, self.worker, "WF-RESTRICTED"))
        listed = self._wd().list_watchdog_findings(
            self.service, self.worker, "PRJ-A")
        ids = {item["finding_id"] for item in listed["findings"]}
        self.assertNotIn("WF-RESTRICTED", ids)
        self.assertEqual(listed["count"], len(listed["findings"]))
        visible = self._wd().list_watchdog_findings(
            self.service, self.developer, "PRJ-A")
        self.assertIn(
            "WF-RESTRICTED",
            {item["finding_id"] for item in visible["findings"]})

    def test_cross_project_findings_404(self) -> None:
        self._assert_error(
            "watchdog_finding_not_found", 404,
            lambda: self._wd().get_watchdog_finding(
                self.service, self.developer, "WF-B"))
        self._assert_error(
            "not_found", 404,
            lambda: self._wd().list_watchdog_findings(
                self.service, self.developer, "PRJ-B"))
        self._assert_error(
            "forbidden", 403,
            lambda: self._wd().run_watchdog_cycle(
                self.service, self.worker, "PRJ-A", now=_NOW,
                max_findings=50, dry_run=True,
                idempotency_key="cycle-rbac"))

    # kernel guard ---------------------------------------------------
    def test_kernel_guard_mounts_watchdog(self) -> None:
        self.assertIn("watchdog", DEFAULT_REQUIRED_COMPONENTS)
        self.assertNotIn("watchdog", DEFERRED_STAGE_COMPONENTS)
        self.assertIn("event_engine", DEFERRED_STAGE_COMPONENTS)
        self.assertIn("memory_engine", DEFERRED_STAGE_COMPONENTS)
        self.assertEqual(COMPONENT_TABLES.get("watchdog"), "watchdog_findings")
        guard = MandatoryKernelGuard(
            self.database,
            components=build_default_kernel_components(self.database),
        )
        ready = guard.verify_ready()
        self.assertTrue(ready["ready"])
        self.assertEqual(ready["components"].get("watchdog"), "ok")

    # HTTP 6 routes --------------------------------------------------
    def test_http_routes_and_rbac(self) -> None:
        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        dev = {"Authorization": f"Bearer {_TOKENS['dev']}"}
        wrk = {"Authorization": f"Bearer {_TOKENS['wrk']}"}
        try:
            cycle = client.post(
                "/api/v1/projects/PRJ-A/watchdog/cycles",
                json={"now": _NOW, "max_findings": 50, "dry_run": True,
                      "idempotency_key": "http-cycle-1"},
                headers=dev)
            self.assertEqual(cycle.status_code, 200, cycle.text)
            self.assertTrue(cycle.json()["dry_run"])

            listed = client.get(
                "/api/v1/projects/PRJ-A/watchdog/findings", headers=dev)
            self.assertEqual(listed.status_code, 200, listed.text)
            self.assertIn("findings", listed.json())

            one = client.get(
                "/api/v1/watchdog/findings/WF-STOP", headers=dev)
            self.assertEqual(one.status_code, 200, one.text)

            recovered = client.post(
                "/api/v1/watchdog/findings/WF-STOP/recover",
                json={"action": "block", "evidence_ref": "evidence://http",
                      "evidence_sha256": _SHA, "idempotency_key": "http-recover-1"},
                headers=dev)
            self.assertEqual(recovered.status_code, 200, recovered.text)
            self.assertEqual(recovered.json()["finding"]["status"], "blocked")

            verified = client.post(
                "/api/v1/side-effects/verify",
                json={"task_id": "TSK-A1", "check_kind": "process_terminated",
                      "expected_state": "running", "observed_state": "stopped",
                      "verdict": "unknown", "evidence_ref": "evidence://http",
                      "evidence_sha256": _SHA, "idempotency_key": "http-verify-1"},
                headers=dev)
            self.assertEqual(verified.status_code, 200, verified.text)

            denied = client.post(
                "/api/v1/projects/PRJ-A/watchdog/cycles",
                json={"now": _NOW, "max_findings": 50, "dry_run": True,
                      "idempotency_key": "http-cycle-denied"},
                headers=wrk)
            self.assertEqual(denied.status_code, 403, denied.text)
        finally:
            app.state.database.dispose()

    def test_http_relay_route(self) -> None:
        self._exec(
            "UPDATE agent_profiles SET max_concurrent_instances=10 "
            "WHERE id='PRF-CODER'")
        heartbeat = datetime.now(timezone.utc).isoformat()
        self._exec(
            "UPDATE worker_instances SET last_heartbeat_at="
            f"'{heartbeat}' WHERE instance_id IN ('WI-1','WI-2')")
        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        dev = {"Authorization": f"Bearer {_TOKENS['dev']}"}
        try:
            relayed = client.post(
                "/api/v1/instances/AI-1/relay",
                json={"target_node_id": "W-2",
                      "target_daemon_instance_id": "WI-2",
                      "handoff_packet": _PACKET,
                      "idempotency_key": "http-relay-1"},
                headers=dev)
            self.assertEqual(relayed.status_code, 200, relayed.text)
            self.assertTrue(relayed.json()["new_session_id"])
        finally:
            app.state.database.dispose()


# ---- 2026-12-11 R2 预检整改矩阵 ---------------------------------
    def test_r2_dry_run_mandate_expiry_uses_cycle_now(self) -> None:
        self._exec(
            "UPDATE task_mandates SET expires_at='2026-12-10T03:00:00+00:00' "
            "WHERE id='TM-A1'")
        result = self._wd().run_watchdog_cycle(
            self.service, self.developer, "PRJ-A", now=_NOW,
            max_findings=50, dry_run=True, idempotency_key="r2-expiry")
        keys = {(item["target_key"], item["finding_kind"])
                for item in result["findings"]}
        self.assertNotIn(("instance:AI-1", "mandate_invalid"), keys)

    def test_r2_heartbeat_detection_only_running(self) -> None:
        self._exec(
            "UPDATE agent_instances SET lifecycle_status='paused' "
            "WHERE id='AI-1'")
        result = self._wd().run_watchdog_cycle(
            self.service, self.developer, "PRJ-A", now=_NOW,
            max_findings=50, dry_run=True, idempotency_key="r2-heartbeat")
        keys = {(item["target_key"], item["finding_kind"])
                for item in result["findings"]}
        self.assertNotIn(("instance:AI-1", "heartbeat_lost"), keys)

    def test_r2_resource_exceeded_node_hard_slot_limit(self) -> None:
        self._exec(
            "UPDATE node_lifecycle_states SET hard_slot_limit=1 "
            "WHERE node_id='W-1'")
        result = self._wd().run_watchdog_cycle(
            self.service, self.developer, "PRJ-A", now=_NOW,
            max_findings=50, dry_run=True, idempotency_key="r2-node-slots")
        keys = {(item["target_key"], item["finding_kind"])
                for item in result["findings"]}
        self.assertIn(("node:W-1", "resource_exceeded"), keys)

    def test_r2_external_side_effect_unknown_budget_reservation(self) -> None:
        result = self._wd().run_watchdog_cycle(
            self.service, self.developer, "PRJ-A", now=_NOW,
            max_findings=50, dry_run=True, idempotency_key="r2-budget-unknown")
        keys = {(item["target_key"], item["finding_kind"])
                for item in result["findings"]}
        self.assertIn(("task:TSK-A1", "external_side_effect_unknown"), keys)

    def test_r2_unrecoverable_kinds_block_without_recovering(self) -> None:
        result = self._cycle(idempotency_key="r2-block-escalate")
        by_target = {
            (item["target_key"], item["finding_kind"]): item
            for item in result["findings"]
        }
        revoked = by_target[("instance:AI-REV", "mandate_invalid")]
        self.assertEqual(revoked["status"], "blocked")
        self.assertEqual(revoked["attempt_count"], 0)
        self.assertTrue(revoked["blocked_reason"])
        self.assertGreaterEqual(
            self._audit_count("watchdog.finding.blocked"), 1)
        self.assertGreaterEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM cabinet_reports "
                "WHERE target_channel='group_chat'") or 0), 1)
        self.assertGreaterEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM unowned_claim_queue "
                "WHERE status='awaiting_claim'") or 0), 1)

    def test_r2_recover_terminal_stale_precedes_exhausted(self) -> None:
        self._exec(
            "UPDATE watchdog_findings SET status='blocked', "
            "blocked_reason='seeded', last_error_code='seeded' "
            "WHERE finding_id='WF-MAX'")
        self._assert_error(
            "watchdog_finding_stale", 409,
            lambda: self._recover("WF-MAX", "retry", "r2-stale"))
        self.assertEqual(self._audit_count("watchdog.retry_exhausted"), 0)

    def test_r2_recover_mandate_invalid_kind_always_403(self) -> None:
        self._exec(
            "INSERT INTO watchdog_findings "
            "(finding_id, project_id, task_id, agent_instance_id, session_id, "
            "async_tool_call_id, target_key, finding_kind, status, "
            "attempt_count, max_retries, last_error_code, blocked_reason, "
            "evidence_ref, evidence_sha256, semantic_diagnosis_ref, "
            "idempotency_key, detected_at, updated_at, version) VALUES "
            "('WF-REV2', 'PRJ-A', 'TSK-A1', 'AI-1', 'SES-A1', NULL, "
            "'instance:AI-1', 'mandate_invalid', 'open', 0, 3, NULL, NULL, "
            f"'evidence://wf-rev2', '{_SHA}', NULL, 'wf-rev2', '{_TS}', "
            f"'{_TS}', 1)")
        self._assert_error(
            "async_mandate_invalid", 403,
            lambda: self._recover("WF-REV2", "retry", "r2-rev-kind"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM watchdog_findings "
                    "WHERE finding_id='WF-REV2'"), "open")

    def test_r2_recover_cancelled_task_forbidden(self) -> None:
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-CANCELOK', 'PRJ-A', 'TSK-A1', 'CALL-OK', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://cancelok', '{_SHA}', 'sec-cancelok', 'AGT-WRK', "
            f"'{_NOW}')")
        self._exec(
            "UPDATE tasks SET cancellation_state='cancel_requested', "
            f"cancel_requested_at='{_NOW}' WHERE id='TSK-A1'")
        self._assert_error(
            "watchdog_recovery_forbidden", 409,
            lambda: self._recover("WF-SAFE", "retry", "r2-cancel"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM watchdog_findings "
                    "WHERE finding_id='WF-SAFE'"), "open")

    def test_r2_recover_stop_block_keeps_attempt_count(self) -> None:
        stopped = self._recover("WF-STOP", "stop", "r2-stop-attempt")
        self.assertEqual(stopped["finding"]["status"], "blocked")
        self.assertEqual(stopped["finding"]["attempt_count"], 0)

    def test_r2_latest_check_supports_remote_state_kind(self) -> None:
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-REMOTE', 'PRJ-A', 'TSK-A1', 'CALL-UNBOUND', 'AI-1', "
            "'remote_state', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://remote', '{_SHA}', 'sec-remote', 'AGT-WRK', "
            f"'{_NOW}')")
        result = self._recover("WF-NOCHECK", "retry", "r2-remote")
        self.assertEqual(result["finding"]["status"], "recovering")
        self.assertEqual(result["side_effect_verdict"], "safe_to_retry")
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                "AND object_id='WF-NOCHECK'") or 0),
            1)

    def test_r2_latest_check_respects_project_scope(self) -> None:
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-XPRJ', 'PRJ-B', 'TSK-A1', 'CALL-UNBOUND', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://xprj', '{_SHA}', 'sec-xprj', 'AGT-WRK', "
            f"'{_NOW}')")
        self._assert_error(
            "side_effect_verification_required", 409,
            lambda: self._recover("WF-NOCHECK", "retry", "r2-xprj"))

    def test_r2_verify_optional_binding_validation(self) -> None:
        self._assert_error(
            "agent_instance_not_found", 404,
            lambda: self._verify("r2-bind-inst", agent_instance_id="AI-NOPE"))
        self._assert_error(
            "validation_error", 422,
            lambda: self._verify(
                "r2-bind-call", task_id="TSK-REV",
                async_tool_call_id="CALL-OK"))

    def test_r2_verify_release_only_null_instance_slots(self) -> None:
        self._exec(
            "UPDATE budget_reservations SET status='released', "
            "active_slot_held=0 WHERE id IN ('BR-UNCOMMITTED','BR-ACTUAL')")
        self._exec(
            "UPDATE budget_reservations SET status='conservative_held', "
            "usage_kind='unknown', held_calls=4, held_tokens=400, "
            "held_cost_micros=40, active_slot_held=1 WHERE id='BR-UNKNOWN'")
        self._exec(
            "INSERT INTO budget_reservations "
            "(id, project_id, pool_id, envelope_id, root_envelope_id, task_id, "
            "mandate_id, lease_id, attempt_id, agent_instance_id, session_id, "
            "executor_kind, bound_enforcement_mode, status, "
            "dispatch_committed, active_slot_held, usage_kind, "
            "overrun_recorded, reserved_slots, reserved_calls, reserved_tokens, "
            "reserved_cost_micros, actual_calls, actual_tokens, "
            "actual_cost_micros, held_calls, held_tokens, held_cost_micros, "
            "reserve_idempotency_key, created_at, updated_at, version) VALUES "
            "('BR-NULLINST', 'PRJ-A', 'P-1', 'E-A1', 'E-A1', 'TSK-A1', "
            "'TM-A1', NULL, NULL, NULL, NULL, 'local_deterministic', "
            "'deterministic_local', 'conservative_held', 1, 1, 'unknown', 0, "
            "1, 1, 100, 10, 0, 0, 0, 1, 100, 10, 'br-nullinst', "
            f"'{_TS}', '{_TS}', 1)")
        self._exec(
            "UPDATE budget_pools SET active_slots_held=2 WHERE id='P-1'")
        self._exec(
            "UPDATE task_budget_envelopes SET active_slots_held=2 "
            "WHERE id='E-A1'")
        result = self._verify("r2-null-release", agent_instance_id=None)
        self.assertEqual(result["released_reservation_ids"], ["BR-NULLINST"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slot_held FROM budget_reservations "
                    "WHERE id='BR-UNKNOWN'"), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slots_held FROM budget_pools "
                    "WHERE id='P-1'"), 1)

    def test_r2_verify_project_scoped_idempotency_conflict(self) -> None:
        self._verify("r2-vdup")
        self._assert_error(
            "idempotency_conflict", 409,
            lambda: self._verify("r2-vdup", task_id="TSK-REV"))

    def test_r2_list_restricted_filtered_before_limit(self) -> None:
        self._exec(
            "INSERT INTO watchdog_findings "
            "(finding_id, project_id, task_id, agent_instance_id, session_id, "
            "async_tool_call_id, target_key, finding_kind, status, "
            "attempt_count, max_retries, last_error_code, blocked_reason, "
            "evidence_ref, evidence_sha256, semantic_diagnosis_ref, "
            "idempotency_key, detected_at, updated_at, version) VALUES "
            "('WF-LIMIT-R', 'PRJ-A', 'TSK-RESTRICTED', NULL, NULL, NULL, "
            "'task:TSK-RESTRICTED', 'lease_timeout', 'open', 0, 3, NULL, NULL, "
            f"'evidence://limit-r', '{_SHA}', NULL, 'wf-limit-r', "
            "'2026-12-10T06:00:00+00:00', '2026-12-10T06:00:00+00:00', 1), "
            "('WF-LIMIT-S1', 'PRJ-A', 'TSK-A1', NULL, NULL, NULL, "
            "'call:CALL-DUP1', 'repeated_call', 'open', 0, 3, NULL, NULL, "
            f"'evidence://limit-s1', '{_SHA}', NULL, 'wf-limit-s1', "
            "'2026-12-10T05:00:00+00:00', '2026-12-10T05:00:00+00:00', 1), "
            "('WF-LIMIT-S2', 'PRJ-A', 'TSK-A1', NULL, NULL, NULL, "
            "'call:CALL-DUP2', 'repeated_call', 'open', 0, 3, NULL, NULL, "
            f"'evidence://limit-s2', '{_SHA}', NULL, 'wf-limit-s2', "
            "'2026-12-10T04:00:00+00:00', '2026-12-10T04:00:00+00:00', 1)")
        listed = self._wd().list_watchdog_findings(
            self.service, self.worker, "PRJ-A", limit=2)
        ids = {item["finding_id"] for item in listed["findings"]}
        self.assertNotIn("WF-RESTRICTED", ids)
        self.assertEqual(listed["count"], 2)
        self.assertEqual(len(ids), 2)

    def test_r2_finding_restricted_by_async_call(self) -> None:
        self._exec(
            "INSERT INTO async_tool_calls "
            "(call_id, project_id, event_id, task_id, agent_instance_id, "
            "session_id, tool_name, status, request_ref, request_sha256, "
            "result_ref, result_sha256, fencing_token, idempotency_key, "
            "created_at, updated_at, version) VALUES "
            "('CALL-RESTRICTED', 'PRJ-A', 'EV-UNB', 'TSK-RESTRICTED', NULL, "
            "NULL, 'read_file', 'pending', 'request://restricted', "
            f"'{_SHA}', NULL, NULL, 1, 'call-restricted', '{_TS}', "
            f"'{_TS}', 1)")
        self._exec(
            "INSERT INTO watchdog_findings "
            "(finding_id, project_id, task_id, agent_instance_id, session_id, "
            "async_tool_call_id, target_key, finding_kind, status, "
            "attempt_count, max_retries, last_error_code, blocked_reason, "
            "evidence_ref, evidence_sha256, semantic_diagnosis_ref, "
            "idempotency_key, detected_at, updated_at, version) VALUES "
            "('WF-CALLREST', 'PRJ-A', NULL, NULL, NULL, 'CALL-RESTRICTED', "
            "'call:CALL-RESTRICTED', 'external_side_effect_unknown', 'open', "
            "0, 3, NULL, NULL, 'evidence://wf-callrest', "
            f"'{_SHA}', NULL, 'wf-callrest', '{_TS}', '{_TS}', 1)")
        self._assert_error(
            "watchdog_finding_not_found", 404,
            lambda: self._wd().get_watchdog_finding(
                self.service, self.worker, "WF-CALLREST"))

    def test_r2_relay_credential_scan_after_existence_404(self) -> None:
        secret_packet = json.loads(json.dumps(_PACKET))
        secret_packet["environment"] = {"api_key": "sk-0123456789abcdef"}
        self._assert_error(
            "agent_instance_not_found", 404,
            lambda: self._relay("AI-NOPE", "r2-sec-404",
                                packet=secret_packet))
        self.assertEqual(self._audit_count("memory.handoff.secret_rejected"), 0)

    def test_r2_relay_credential_audit_uses_real_project(self) -> None:
        secret_packet = json.loads(json.dumps(_PACKET))
        secret_packet["environment"] = {"api_key": "sk-0123456789abcdef"}
        self._assert_error(
            "session_handoff_credential_forbidden", 422,
            lambda: self._relay("AI-1", "r2-sec-project",
                                packet=secret_packet))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT project_id FROM audit_events "
                    "WHERE action='memory.handoff.secret_rejected'"),
            "PRJ-A")

    def test_r2_relay_rejects_old_lease_end_proof(self) -> None:
        packet = json.loads(json.dumps(_PACKET))
        packet["old_lease_end_proof"] = {"lease_id": "forged"}
        self._assert_error(
            "validation_error", 422,
            lambda: self._relay("AI-1", "r2-old-proof", packet=packet))

    def test_r2_relay_target_offline_returns_node_offline(self) -> None:
        self._exec(
            "UPDATE worker_instances SET status='offline' "
            "WHERE instance_id='WI-2'")
        self._assert_error(
            "node_offline", 409,
            lambda: self._relay("AI-1", "r2-node-offline"))

    def test_r2_relay_project_idempotency_conflict(self) -> None:
        self._relay("AI-1", "r2-relay-dup")
        self._assert_error(
            "idempotency_conflict", 409,
            lambda: self._relay("AI-OK2", "r2-relay-dup"))

    # R3 送审前预检 ---------------------------------------------------
    def test_r3_relay_cross_project_key_reuse_hides_source(self) -> None:
        self._exec(
            "INSERT INTO agent_identities "
            "(id, name, kind, role, status, actor_type, token_hash, "
            "created_at, updated_at, version) VALUES "
            "('AGT-DEV-B', 'DevB', 'human', 'developer', 'active', "
            f"'developer', '{'b' * 64}', '{_TS}', '{_TS}', 1)")
        self._exec(
            "INSERT INTO project_memberships "
            "(project_id, actor_id, project_role, granted_by, created_at) "
            f"VALUES ('PRJ-B', 'AGT-DEV-B', 'developer', 'AGT-GOV', '{_TS}')")
        dev_b = ActorContext(
            actor_id="AGT-DEV-B", actor_type="developer", name="DevB")
        first = self._relay("AI-1", "r3-cross-key")
        self.assertFalse(first["deduped"])
        self._assert_error(
            "agent_instance_not_found", 404,
            lambda: self._wd().relay_instance(
                self.service, dev_b, "AI-1",
                target_node_id="W-2", target_daemon_instance_id="WI-2",
                handoff_packet=json.loads(json.dumps(_PACKET)),
                idempotency_key="r3-cross-key"))

    def test_r3_relay_same_project_same_key_dedupes(self) -> None:
        first = self._relay("AI-1", "r3-dedupe")
        replay = self._relay("AI-1", "r3-dedupe")
        self.assertTrue(replay["deduped"])
        self.assertEqual(replay["new_instance_id"], first["new_instance_id"])

    def test_r3_relay_disjoint_capabilities_denied(self) -> None:
        self._exec(
            "UPDATE workers SET capabilities_json='[\"read_file\"]' "
            "WHERE id='W-2'")
        self._exec(
            "UPDATE worker_instances "
            "SET capabilities_json='[\"local_deterministic\"]' "
            "WHERE instance_id='WI-2'")
        self._assert_error(
            "capability_admission_denied", 403,
            lambda: self._relay("AI-1", "r3-caps-disjoint"))

    def test_r3_relay_daemon_only_caps_must_cover_profile(self) -> None:
        self._exec("UPDATE workers SET capabilities_json='[]' WHERE id='W-2'")
        self._exec(
            "UPDATE worker_instances "
            "SET capabilities_json='[\"local_deterministic\"]' "
            "WHERE instance_id='WI-2'")
        self._assert_error(
            "capability_admission_denied", 403,
            lambda: self._relay("AI-1", "r3-caps-daemon"))

    def test_r3_relay_ancestor_mandate_revoked_denied(self) -> None:
        self._assert_error(
            "mandate_revoked", 403,
            lambda: self._relay("AI-CHAIN", "r3-chain"))

    def test_r3_unowned_no_progress_escalates(self) -> None:
        self._exec(
            "INSERT INTO tasks "
            "(id, project_id, title, goal, priority, difficulty, "
            "lifecycle_status, execution_status, current_revision_id, "
            "current_revision_no, created_by, current_owner_id, origin_type, "
            "owner_version, created_at, updated_at, version) VALUES "
            "('TSK-UNOWNED', 'PRJ-A', 'U', 'U', 'normal', 'easy', 'running', "
            f"'running', 'REV-UNOWNED', 1, 'AGT-DEV', NULL, 'human', 1, "
            f"'{_TS}', '{_TS}', 1)")
        self._exec(
            "INSERT INTO task_revisions "
            "(id, task_id, revision_no, title, goal, created_by, created_at, "
            "content_hash) VALUES "
            f"('REV-UNOWNED', 'TSK-UNOWNED', 1, 'U', 'U', 'AGT-DEV', "
            f"'{_TS}', '{'3' * 64}')")
        self._exec(
            "INSERT INTO task_mandates "
            "(id, project_id, task_id, revision_id, parent_mandate_id, "
            "root_mandate_id, granted_by_actor_id, human_grantor_id, "
            "target_profile_id, allowed_actions_json, allowed_tools_json, "
            "allowed_executors_json, allowed_path_prefixes_json, "
            "max_merge_risk, max_release_risk, budget_envelope_json, status, "
            "mandate_version, expires_at, created_at, updated_at) VALUES "
            "('TM-UNOWNED', 'PRJ-A', 'TSK-UNOWNED', 'REV-UNOWNED', NULL, "
            "'TM-UNOWNED', 'AGT-GOV', 'AGT-GOV', 'PRF-CODER', "
            "'[\"task.read\"]', '[]', '[]', '[]', 'M1', 'R0', '{}', "
            f"'active', 1, NULL, '{_TS}', '{_TS}')")
        self._exec(
            "INSERT INTO agent_instances "
            "(id, project_id, profile_id, node_id, daemon_instance_id, "
            "parent_instance_id, bound_task_id, bound_mandate_id, "
            "current_session_id, lifecycle_status, created_by, created_at, "
            "updated_at, version) VALUES "
            "('AI-UNOWNED', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', NULL, "
            "'TSK-UNOWNED', 'TM-UNOWNED', 'SES-UNOWNED', 'idle', 'AGT-DEV', "
            f"'{_TS}', '{_TS}', 1)")
        self._exec(
            "INSERT INTO agent_sessions "
            "(id, project_id, agent_instance_id, profile_id, task_id, "
            "mandate_id, seq_no, executor_kind, status, "
            "evidence_summary_json, opened_at, version) VALUES "
            "('SES-UNOWNED', 'PRJ-A', 'AI-UNOWNED', 'PRF-CODER', "
            "'TSK-UNOWNED', 'TM-UNOWNED', 1, 'local_deterministic', "
            f"'active', '{{}}', '{_TS}', 1)")
        result = self._cycle(idempotency_key="r3-unowned")
        item = next(
            f for f in result["findings"]
            if f["target_key"] == "task:TSK-UNOWNED"
            and f["finding_kind"] == "no_progress")
        self.assertEqual(item["status"], "recovering")
        self.assertEqual(item["attempt_count"], 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_checkpoints "
                    "WHERE session_id='SES-UNOWNED'"), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM tasks "
                    "WHERE id='TSK-UNOWNED'"), "running")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM cabinet_reports "
                    "WHERE task_id='TSK-UNOWNED'"), 0)
        second = self._cycle(idempotency_key="r3-unowned-2")
        blocked = next(
            f for f in second["findings"]
            if f["target_key"] == "task:TSK-UNOWNED"
            and f["finding_kind"] == "no_progress")
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["attempt_count"], 2)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM tasks "
                    "WHERE id='TSK-UNOWNED'"), "paused")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM cabinet_reports "
                    "WHERE task_id='TSK-UNOWNED'"), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM unowned_claim_queue "
                    "WHERE task_id='TSK-UNOWNED'"), "awaiting_claim")

    def test_r3_drain_audit_reports_only_advanced_states(self) -> None:
        self._refresh_live_node()
        self._exec(
            "UPDATE node_lifecycle_states SET lifecycle_state='draining', "
            f"last_state_reason='drain', updated_at='{_TS}' WHERE node_id='W-1'")
        self._exec(
            "INSERT INTO audit_events "
            "(audit_id, actor_type, actor_id, action, object_type, object_id, "
            "project_id, payload_json, created_at) VALUES "
            "('AUD-DRAIN-R3', 'developer', 'AGT-DEV', "
            "'autonomy.node.drained', 'node', 'W-1', 'PRJ-A', "
            "'{\"reason\":\"drain\",\"drain_timeout_seconds\":1,"
            "\"drain_deadline_at\":\"2026-12-10T00:00:30+00:00\"}', "
            f"'{_TS}')")
        self._cycle(idempotency_key="r3-drain-1")
        self._assert_drain_states("cancel_requested")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "cancel_requested")
        self._cycle(idempotency_key="r3-drain-2")
        self._assert_drain_states("stopping")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "stopping")
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-AI1-UNKNOWN', 'PRJ-A', 'TSK-A1', NULL, 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'unknown', "
            f"'evidence://ai1-unknown', '{_SHA}', 'sec-ai1-unknown', "
            f"'AGT-WRK', '2026-12-10T00:10:00+00:00')")
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-NULL-SAFE', 'PRJ-A', 'TSK-A1', NULL, NULL, "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://null-safe', '{_SHA}', 'sec-null-safe', "
            f"'AGT-WRK', '{_NOW}')")
        self._cycle(idempotency_key="r3-drain-3")
        self._assert_drain_states()
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "stopping")
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-DRAIN-R3', 'PRJ-A', 'TSK-A1', NULL, 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://drain-r3', '{_SHA}', 'sec-drain-r3', 'AGT-WRK', "
            f"'{_NOW}'), "
            "('SEC-DRAIN-OK2-R3', 'PRJ-A', 'TSK-A1', NULL, 'AI-OK2', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://drain-ok2-r3', '{_SHA}', 'sec-drain-ok2-r3', "
            f"'AGT-WRK', '{_NOW}'), "
            "('SEC-DRAIN-NULLMAND-R3', 'PRJ-A', 'TSK-A1', NULL, "
            "'AI-NULLMAND', 'process_terminated', 'running', 'stopped', "
            f"'safe_to_retry', 'evidence://drain-nullmand-r3', '{_SHA}', "
            f"'sec-drain-nullmand-r3', 'AGT-WRK', '{_NOW}')")
        self._cycle(idempotency_key="r3-drain-4")
        self._assert_drain_states("terminated")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "terminated")

    # Grok R1 复审缺陷定向用例 -----------------------------------------
    def test_grok_no_progress_checkpoint_then_progress_recovers(self) -> None:
        first = self._cycle(idempotency_key="grok-np-1")
        item = next(
            f for f in first["findings"]
            if f["target_key"] == "task:TSK-NOPROG"
            and f["finding_kind"] == "no_progress")
        self.assertEqual(item["status"], "recovering")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_checkpoints "
                    "WHERE session_id='SES-NOPROG'"), 1)
        self._exec(
            "UPDATE tasks SET updated_at='2026-12-10T01:59:00+00:00', "
            "version=version+1 WHERE id='TSK-NOPROG'")
        second = self._cycle(idempotency_key="grok-np-2")
        recovered = next(
            f for f in second["findings"]
            if f["target_key"] == "task:TSK-NOPROG"
            and f["finding_kind"] == "no_progress")
        self.assertEqual(recovered["status"], "recovered")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM tasks "
                    "WHERE id='TSK-NOPROG'"), "running")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_checkpoints "
                    "WHERE session_id='SES-NOPROG'"), 1)

    def test_grok_no_progress_without_session_audits_skip(self) -> None:
        self._exec(
            "INSERT INTO tasks "
            "(id, project_id, title, goal, priority, difficulty, "
            "lifecycle_status, execution_status, current_revision_id, "
            "current_revision_no, created_by, current_owner_id, origin_type, "
            "owner_version, created_at, updated_at, version) VALUES "
            "('TSK-NOSESS', 'PRJ-A', 'N', 'N', 'normal', 'easy', 'running', "
            f"'running', 'REV-NOSESS', 1, 'AGT-DEV', 'AGT-DEV', 'human', 1, "
            f"'{_TS}', '{_TS}', 1)")
        self._exec(
            "INSERT INTO task_revisions "
            "(id, task_id, revision_no, title, goal, created_by, created_at, "
            "content_hash) VALUES "
            f"('REV-NOSESS', 'TSK-NOSESS', 1, 'N', 'N', 'AGT-DEV', "
            f"'{_TS}', '{'4' * 64}')")
        result = self._cycle(idempotency_key="grok-nosess")
        item = next(
            f for f in result["findings"]
            if f["target_key"] == "task:TSK-NOSESS"
            and f["finding_kind"] == "no_progress")
        self.assertEqual(item["status"], "recovering")
        self.assertGreaterEqual(
            self._audit_count("watchdog.no_progress.checkpoint_skipped"), 1)

    def test_grok_repeated_call_by_key_and_terminal_rejection(self) -> None:
        first = self._cycle(idempotency_key="grok-repeat-1")
        targets = {
            (item["target_key"], item["finding_kind"])
            for item in first["findings"]
        }
        self.assertNotIn(("call:CALL-DUP1", "repeated_call"), targets)
        self.assertIn(("call:CALL-REPEAT", "repeated_call"), targets)
        by_reject = next(
            f for f in first["findings"]
            if f["target_key"] == "call:CALL-REPEAT"
            and f["finding_kind"] == "repeated_call")
        self.assertEqual(by_reject["status"], "recovered")
        self._exec(
            "INSERT INTO audit_events "
            "(audit_id, actor_type, actor_id, action, object_type, object_id, "
            "project_id, payload_json, created_at) VALUES "
            "('AUD-REJ-1', 'agent_service', 'AGT-AGT', 'event.rejected', "
            "'async_tool', 'CALL-OK', 'PRJ-A', "
            "'{\"attempted_action\":\"event.async.complete\","
            "\"reason\":\"async_tool_result_stale\"}', "
            f"'{_NOW}')")
        second = self._cycle(idempotency_key="grok-repeat-2")
        by_reject = next(
            f for f in second["findings"]
            if f["target_key"] == "call:CALL-REPEAT"
            and f["finding_kind"] == "repeated_call")
        self.assertEqual(by_reject["status"], "recovered")

    def test_grok_heartbeat_proof_and_receipt_isolation(self) -> None:
        self._cycle(idempotency_key="grok-proof")
        payloads = [
            json.loads(row[0]) for row in _rows(
                self.db_path,
                "SELECT payload_json FROM audit_events WHERE "
                "action='watchdog.deterministic.recovered' "
                "ORDER BY rowid")
        ]
        proofs = [
            item["old_lease_end_proof"] for item in payloads
            if item.get("old_lease_end_proof")
        ]
        self.assertTrue(any(
            proof.get("lease_id") == "L-A1"
            and proof.get("status") == "revoked" for proof in proofs))
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-I-UNK', 'PRJ-A', 'TSK-A1', NULL, 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'unknown', "
            f"'evidence://i-unk', '{_SHA}', 'sec-i-unk', 'AGT-WRK', "
            "'2026-12-10T00:10:00+00:00'), "
            "('SEC-I-NULL', 'PRJ-A', 'TSK-A1', NULL, NULL, "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://i-null', '{_SHA}', 'sec-i-null', 'AGT-WRK', "
            f"'{_NOW}')")
        wd = self._wd()
        with self.database.session() as session:
            own = wd._latest_process_receipt(
                session, "PRJ-A", "TSK-A1", "AI-1")
            null = wd._latest_process_receipt(
                session, "PRJ-A", "TSK-A1", None)
        self.assertEqual(own.check_id, "SEC-I-UNK")
        self.assertEqual(null.check_id, "SEC-I-NULL")

    def test_grok_cycle_safe_to_retry_settles(self) -> None:
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-CYCLE-SAFE', 'PRJ-A', 'TSK-A1', 'CALL-OK', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://cycle-safe', '{_SHA}', 'sec-cycle-safe', 'AGT-WRK', "
            f"'{_NOW}')")
        first = self._cycle(idempotency_key="grok-cycle-safe")
        item = next(
            f for f in first["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(item["status"], "recovering")
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                f"AND object_id='{item['finding_id']}'") or 0),
            1)
        retried_after_first = self._audit_count("watchdog.retry_executed")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM budget_reservations "
                    "WHERE id='BR-UNCOMMITTED'"), "released")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM budget_reservations "
                    "WHERE id='BR-ACTUAL'"), "settled")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls "
                    "WHERE call_id='CALL-OK'"), "pending")
        second = self._cycle(idempotency_key="grok-cycle-safe-2")
        blocked = next(
            f for f in second["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(blocked["finding_id"], item["finding_id"])
        self.assertEqual(blocked["status"], "blocked")
        self.assertGreaterEqual(
            self._audit_count("watchdog.retry_exhausted"), 1)
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                f"AND object_id='{item['finding_id']}'") or 0),
            1)
        self.assertEqual(
            self._audit_count("watchdog.retry_executed"),
            retried_after_first)
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM watchdog_findings WHERE "
                "target_key='call:CALL-OK' AND "
                "finding_kind='external_side_effect_unknown'") or 0),
            1)
        third = self._cycle(idempotency_key="grok-cycle-safe-3")
        replay = next(
            f for f in third["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(replay["finding_id"], item["finding_id"])
        self.assertEqual(replay["status"], "blocked")
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM watchdog_findings WHERE "
                "target_key='call:CALL-OK' AND "
                "finding_kind='external_side_effect_unknown'") or 0),
            1)

    def test_grok_cycle_safe_to_retry_recovers_after_predicate_clears(
        self,
    ) -> None:
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-CLEAR-SAFE', 'PRJ-A', 'TSK-A1', 'CALL-OK', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://clear-safe', '{_SHA}', 'sec-clear-safe', "
            f"'AGT-WRK', '{_NOW}')")
        first = self._cycle(idempotency_key="grok-clear-1")
        item = next(
            f for f in first["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(item["status"], "recovering")
        self._exec(
            "UPDATE async_tool_calls SET status='completed', "
            "result_ref='result://ok', result_sha256="
            f"'{_SHA}', updated_at='{_NOW}', version=version+1 "
            "WHERE call_id='CALL-OK'")
        second = self._cycle(idempotency_key="grok-clear-2")
        recovered = next(
            f for f in second["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(recovered["finding_id"], item["finding_id"])
        self.assertEqual(recovered["status"], "recovered")
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                f"AND object_id='{item['finding_id']}'") or 0),
            1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM budget_reservations "
                    "WHERE id='BR-UNKNOWN'"), "conservative_held")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls "
                    "WHERE call_id='CALL-OK'"), "completed")

    def test_grok_cycle_waiting_already_applied_not_swallowed(
        self,
    ) -> None:
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-WAIT-SAFE', 'PRJ-A', 'TSK-A1', 'CALL-OK', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://wait-safe', '{_SHA}', 'sec-wait-safe', 'AGT-WRK', "
            f"'{_NOW}')")
        first = self._cycle(idempotency_key="grok-wait-applied-1")
        item = next(
            f for f in first["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(item["status"], "recovering")
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-WAIT-APPLIED', 'PRJ-A', 'TSK-A1', 'CALL-OK', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'already_applied', "
            f"'evidence://wait-applied', '{_SHA}', 'sec-wait-applied', "
            "'AGT-WRK', '2026-12-10T02:10:00+00:00')")
        second = self._cycle(idempotency_key="grok-wait-applied-2")
        call_rows = [
            f for f in second["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown"
        ]
        self.assertEqual(len(call_rows), 2)
        blocked = next(
            f for f in call_rows if f["finding_id"] == item["finding_id"])
        fresh = next(
            f for f in call_rows if f["finding_id"] != item["finding_id"])
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(fresh["status"], "recovered")
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                f"AND object_id='{item['finding_id']}'") or 0),
            1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls "
                    "WHERE call_id='CALL-OK'"), "completed")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT result_ref FROM async_tool_calls "
                    "WHERE call_id='CALL-OK'"), "evidence://wait-applied")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT result_sha256 FROM async_tool_calls "
                    "WHERE call_id='CALL-OK'"), _SHA)

    def test_grok_cycle_waiting_new_safe_to_retry_authorizes_once(
        self,
    ) -> None:
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-WAIT2-SAFE1', 'PRJ-A', 'TSK-A1', 'CALL-OK', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://wait2-safe1', '{_SHA}', 'sec-wait2-safe1', "
            f"'AGT-WRK', '{_NOW}')")
        first = self._cycle(idempotency_key="grok-wait-safe-1")
        item = next(
            f for f in first["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(item["status"], "recovering")
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-WAIT2-SAFE2', 'PRJ-A', 'TSK-A1', 'CALL-OK', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://wait2-safe2', '{_SHA}', 'sec-wait2-safe2', "
            "'AGT-WRK', '2026-12-10T02:10:00+00:00')")
        second = self._cycle(idempotency_key="grok-wait-safe-2")
        call_rows = [
            f for f in second["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown"
        ]
        self.assertEqual(len(call_rows), 2)
        blocked = next(
            f for f in call_rows if f["finding_id"] == item["finding_id"])
        fresh = next(
            f for f in call_rows if f["finding_id"] != item["finding_id"])
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(fresh["status"], "recovering")
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                f"AND object_id='{item['finding_id']}'") or 0),
            1)
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                f"AND object_id='{fresh['finding_id']}'") or 0),
            1)
        third = self._cycle(idempotency_key="grok-wait-safe-3")
        replay = next(
            f for f in third["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(replay["finding_id"], fresh["finding_id"])
        self.assertEqual(replay["status"], "blocked")
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM watchdog_findings WHERE "
                "target_key='call:CALL-OK' AND "
                "finding_kind='external_side_effect_unknown'") or 0),
            2)
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                f"AND object_id='{item['finding_id']}'") or 0),
            1)
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                f"AND object_id='{fresh['finding_id']}'") or 0),
            1)

    def test_grok_cycle_blocked_snapshot_reuses_row_and_new_check_reopens(
        self,
    ) -> None:
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-SNAP-1', 'PRJ-A', 'TSK-A1', 'CALL-OK', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://snap-1', '{_SHA}', 'sec-snap-1', 'AGT-WRK', "
            f"'{_NOW}')")
        first = self._cycle(idempotency_key="grok-snap-1")
        item = next(
            f for f in first["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(item["status"], "recovering")
        second = self._cycle(idempotency_key="grok-snap-2")
        blocked = next(
            f for f in second["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(blocked["finding_id"], item["finding_id"])
        self.assertEqual(blocked["status"], "blocked")
        third = self._cycle(idempotency_key="grok-snap-3")
        replay = next(
            f for f in third["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(replay["finding_id"], item["finding_id"])
        self.assertEqual(replay["status"], "blocked")
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM watchdog_findings WHERE "
                "target_key='call:CALL-OK' AND "
                "finding_kind='external_side_effect_unknown'") or 0),
            1)
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-SNAP-2', 'PRJ-A', 'TSK-A1', 'CALL-OK', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://snap-2', '{_SHA}', 'sec-snap-2', 'AGT-WRK', "
            "'2026-12-10T02:10:00+00:00')")
        fourth = self._cycle(idempotency_key="grok-snap-4")
        reopened = next(
            f for f in fourth["findings"]
            if f["target_key"] == "call:CALL-OK"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertNotEqual(reopened["finding_id"], item["finding_id"])
        self.assertEqual(reopened["status"], "recovering")
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM watchdog_findings WHERE "
                "target_key='call:CALL-OK' AND "
                "finding_kind='external_side_effect_unknown'") or 0),
            2)

    def test_r2_precheck_drain_waiting_receipts_leave_instances_untouched(
        self,
    ) -> None:
        self._refresh_live_node()
        self._exec(
            "UPDATE node_lifecycle_states SET lifecycle_state='draining', "
            f"last_state_reason='drain', updated_at='{_TS}' WHERE node_id='W-1'")
        self._exec(
            "INSERT INTO audit_events "
            "(audit_id, actor_type, actor_id, action, object_type, object_id, "
            "project_id, payload_json, created_at) VALUES "
            "('AUD-DRAIN-WAIT', 'developer', 'AGT-DEV', "
            "'autonomy.node.drained', 'node', 'W-1', 'PRJ-A', "
            "'{\"reason\":\"drain\",\"drain_timeout_seconds\":1,"
            "\"drain_deadline_at\":\"2026-12-10T00:00:30+00:00\"}', "
            f"'{_TS}')")
        self._cycle(idempotency_key="r2-wait-1")
        self._cycle(idempotency_key="r2-wait-2")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "stopping")
        before = _rows(
            self.db_path,
            "SELECT id, version, updated_at FROM agent_instances "
            "WHERE id IN ('AI-1','AI-OK2','AI-NULLMAND') ORDER BY id")
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-WAIT-AI1', 'PRJ-A', 'TSK-A1', NULL, 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://wait-ai1', '{_SHA}', 'sec-wait-ai1', 'AGT-WRK', "
            f"'{_NOW}')")
        third = self._cycle(idempotency_key="r2-wait-3")
        self.assertIn("W-1", third["drain_advanced"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "stopping")
        after = _rows(
            self.db_path,
            "SELECT id, version, updated_at FROM agent_instances "
            "WHERE id IN ('AI-1','AI-OK2','AI-NULLMAND') ORDER BY id")
        self.assertEqual(before, after)

    def test_grok_cycle_already_applied_converges(self) -> None:
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-CYCLE-APPLIED', 'PRJ-A', 'TSK-A1', 'CALL-CANCEL', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'already_applied', "
            f"'evidence://cycle-applied', '{_SHA}', 'sec-cycle-applied', "
            f"'AGT-WRK', '{_NOW}')")
        result = self._cycle(idempotency_key="grok-cycle-applied")
        item = next(
            f for f in result["findings"]
            if f["target_key"] == "call:CALL-CANCEL"
            and f["finding_kind"] == "external_side_effect_unknown")
        self.assertEqual(item["status"], "recovered")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls "
                    "WHERE call_id='CALL-CANCEL'"), "completed")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT result_ref FROM async_tool_calls "
                    "WHERE call_id='CALL-CANCEL'"), "evidence://cycle-applied")
        self.assertGreaterEqual(
            self._audit_count("watchdog.side_effect.converged"), 1)


# R2 送审前预检 ---------------------------------------------------
    def test_r2_precheck_drain_waits_for_all_instance_receipts(self) -> None:
        self._refresh_live_node()
        self._exec(
            "UPDATE node_lifecycle_states SET lifecycle_state='draining', "
            f"last_state_reason='drain', updated_at='{_TS}' WHERE node_id='W-1'")
        self._exec(
            "INSERT INTO audit_events "
            "(audit_id, actor_type, actor_id, action, object_type, object_id, "
            "project_id, payload_json, created_at) VALUES "
            "('AUD-DRAIN-ALL', 'developer', 'AGT-DEV', "
            "'autonomy.node.drained', 'node', 'W-1', 'PRJ-A', "
            "'{\"reason\":\"drain\",\"drain_timeout_seconds\":1,"
            "\"drain_deadline_at\":\"2026-12-10T00:00:30+00:00\"}', "
            f"'{_TS}')")
        self._cycle(idempotency_key="r2-all-1")
        self._cycle(idempotency_key="r2-all-2")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "stopping")
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-ALL-AI1', 'PRJ-A', 'TSK-A1', NULL, 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://all-ai1', '{_SHA}', 'sec-all-ai1', 'AGT-WRK', "
            f"'{_NOW}'), "
            "('SEC-ALL-NULLMAND', 'PRJ-A', 'TSK-A1', NULL, 'AI-NULLMAND', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://all-nullmand', '{_SHA}', 'sec-all-nullmand', "
            f"'AGT-WRK', '{_NOW}')")
        third = self._cycle(idempotency_key="r2-all-3")
        self.assertIn("W-1", third["drain_advanced"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "stopping")
        self.assertIsNone(
            _scalar(self.db_path,
                    "SELECT cancel_terminated_at FROM tasks WHERE id='TSK-A1'"))
        for instance_id in ("AI-1", "AI-OK2", "AI-NULLMAND"):
            self.assertNotEqual(
                _scalar(
                    self.db_path,
                    "SELECT lifecycle_status FROM agent_instances "
                    f"WHERE id='{instance_id}'"),
                "stopped")
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-ALL-OK2', 'PRJ-A', 'TSK-A1', NULL, 'AI-OK2', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://all-ok2', '{_SHA}', 'sec-all-ok2', 'AGT-WRK', "
            f"'{_NOW}')")
        fourth = self._cycle(idempotency_key="r2-all-4")
        self.assertIn("W-1", fourth["drain_advanced"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT cancellation_state FROM tasks WHERE id='TSK-A1'"),
            "terminated")
        for instance_id in ("AI-1", "AI-OK2", "AI-NULLMAND"):
            self.assertEqual(
                _scalar(
                    self.db_path,
                    "SELECT lifecycle_status FROM agent_instances "
                    f"WHERE id='{instance_id}'"),
                "stopped")

    def test_r2_precheck_mandate_revoked_blocks_auto_recovery(self) -> None:
        self._exec(
            "UPDATE task_mandates SET status='revoked' WHERE id='TM-A1'")
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-PRE-MANDATE', 'PRJ-A', 'TSK-A1', 'CALL-OK', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://pre-mandate', '{_SHA}', 'sec-pre-mandate', "
            f"'AGT-WRK', '{_NOW}')")
        result = self._cycle(idempotency_key="r2-pre-mandate")
        by_target = {
            (item["target_key"], item["finding_kind"]): item
            for item in result["findings"]
        }
        item = by_target[
            ("call:CALL-OK", "external_side_effect_unknown")]
        self.assertEqual(item["status"], "blocked")
        self.assertEqual(item["blocked_reason"], "async_mandate_invalid")
        self.assertEqual(self._audit_count("watchdog.retry_executed"), 0)

    def test_r2_precheck_retry_limit_blocks_auto_recovery(self) -> None:
        self._exec(
            "UPDATE watchdog_findings SET attempt_count=3, version=version+1 "
            "WHERE finding_id='WF-SAFE'")
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-PRE-MAX', 'PRJ-A', 'TSK-A1', 'CALL-OK', 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://pre-max', '{_SHA}', 'sec-pre-max', 'AGT-WRK', "
            f"'{_NOW}')")
        result = self._cycle(idempotency_key="r2-pre-max")
        by_target = {
            (item["target_key"], item["finding_kind"]): item
            for item in result["findings"]
        }
        item = by_target[
            ("call:CALL-OK", "external_side_effect_unknown")]
        self.assertEqual(item["status"], "blocked")
        self.assertEqual(item["blocked_reason"], "retry_limit_reached")
        self.assertEqual(self._audit_count("watchdog.retry_exhausted"), 1)
        self.assertEqual(
            int(_scalar(
                self.db_path,
                "SELECT COUNT(*) FROM audit_events WHERE "
                "action='watchdog.retry_executed' "
                "AND object_id='WF-SAFE'") or 0),
            0)

    def test_r2_precheck_heartbeat_records_all_lease_proofs(self) -> None:
        self._cycle(idempotency_key="r2-proofs")
        payloads = [
            json.loads(row[0]) for row in _rows(
                self.db_path,
                "SELECT payload_json FROM audit_events WHERE "
                "action='watchdog.deterministic.recovered' "
                "ORDER BY rowid")
        ]
        proofs = [
            item["old_lease_end_proofs"] for item in payloads
            if item.get("old_lease_end_proofs")
        ]
        self.assertTrue(any(
            isinstance(entries, list)
            and any(
                proof.get("lease_id") == "L-A1"
                and proof.get("status") == "revoked"
                for proof in entries)
            for entries in proofs))


if __name__ == "__main__":
    unittest.main()
