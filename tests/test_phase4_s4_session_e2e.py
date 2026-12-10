"""P4-S4 严格 TDD：检查点、强制轮转、交接包、恢复与 E2E-E 收口。

覆盖 P4-SESS-POS-01/02、P4-SESS-NEG-01/02/03、P4-E2E-01/02、
§5.6 固定校验顺序、并发轮转、独立事务 ``blocked`` 落库、
``WORKER`` 的 ``restricted_test`` 404 隐藏与 5 条 HTTP 路由。
全部使用临时库隔离，零仓库写入。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from control_plane.db import Database
from control_plane.service import ActorContext, DomainError, LedgerService

_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_TS = "2026-12-09T00:00:00+00:00"
_TOKENS = {
    "gov": "p4s4-gov-token",
    "dev": "p4s4-dev-token",
    "agt": "p4s4-agt-token",
    "wrk": "p4s4-wrk-token",
    "tst": "p4s4-tst-token",
}
_HASHES = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in _TOKENS.items()}
_SHA_A = "a" * 64
_SHA_B = "b" * 64


def _scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _seed(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            f"""
            INSERT INTO agent_identities
              (id, name, kind, role, status, actor_type, token_hash,
               created_at, updated_at, version)
            VALUES
              ('AGT-GOV', 'Gov', 'human', 'supreme_governor', 'active',
               'supreme_governor', '{_HASHES['gov']}', '{_TS}', '{_TS}', 1),
              ('AGT-DEV', 'Dev', 'human', 'developer', 'active',
               'developer', '{_HASHES['dev']}', '{_TS}', '{_TS}', 1),
              ('AGT-AGT', 'Agt', 'agent', 'agent_service', 'active',
               'agent_service', '{_HASHES['agt']}', '{_TS}', '{_TS}', 1),
              ('AGT-WRK', 'Wrk', 'agent', 'worker_service', 'active',
               'worker_service', '{_HASHES['wrk']}', '{_TS}', '{_TS}', 1),
              ('AGT-TST', 'Tst', 'human', 'tester', 'active',
               'tester', '{_HASHES['tst']}', '{_TS}', '{_TS}', 1);
            INSERT INTO projects
              (id, name, description, status, created_at, updated_at, version)
            VALUES
              ('PRJ-A', 'A', '', 'active', '{_TS}', '{_TS}', 1),
              ('PRJ-B', 'B', '', 'active', '{_TS}', '{_TS}', 1);
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES
              ('PRJ-A', 'AGT-DEV', 'developer', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-AGT', 'agent_service', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-WRK', 'worker_service', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-TST', 'tester', 'AGT-GOV', '{_TS}');
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty,
               lifecycle_status, execution_status, current_revision_id,
               current_revision_no, created_at, updated_at)
            VALUES
              ('TSK-A1', 'PRJ-A', 'A1', 'A1', 'normal', 'easy', 'active',
               'running', 'REV-A1', 1, '{_TS}', '{_TS}');
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by,
               created_at, content_hash)
            VALUES
              ('REV-A1', 'TSK-A1', 1, 'A1', 'A1', 'AGT-DEV', '{_TS}', 'a' * 64);
            INSERT INTO task_mandates
              (id, project_id, task_id, revision_id, parent_mandate_id,
               root_mandate_id, granted_by_actor_id, human_grantor_id,
               allowed_actions_json, budget_envelope_json, created_at,
               updated_at)
            VALUES
              ('TM-A1', 'PRJ-A', 'TSK-A1', 'REV-A1', NULL, 'TM-A1', 'AGT-GOV',
               'AGT-GOV', '[]', '{{}}', '{_TS}', '{_TS}');
            INSERT INTO agent_profiles
              (id, project_id, profile_key, display_name, role_kind,
               created_by, created_at, updated_at)
            VALUES
              ('PRF-CODER', 'PRJ-A', 'coder-1', 'Coder', 'coder',
               'AGT-DEV', '{_TS}', '{_TS}'),
              ('PRF-B', 'PRJ-B', 'coder-b', 'CoderB', 'coder',
               'AGT-DEV', '{_TS}', '{_TS}');
            INSERT INTO workers
              (id, name, status, capabilities_json, resource_limits_json,
               registered_at, version)
            VALUES
              ('W-1', 'Worker 1', 'online', '[]', '{{}}', '{_TS}', 1);
            INSERT INTO worker_instances
              (instance_id, worker_id, boot_id, status, capabilities_json,
               resource_limits_json, last_metrics_json, started_at,
               last_heartbeat_at, version)
            VALUES
              ('WI-1', 'W-1', 'boot-1', 'online', '[]', '{{}}', '{{}}',
               '{_TS}', '{_TS}', 1);
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               lifecycle_status, current_session_id, created_by, created_at,
               updated_at, version)
            VALUES
              ('AI-1', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', 'running',
               'SES-A1', 'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('AI-2', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', 'idle',
               'SES-LEASE', 'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('AI-B', 'PRJ-B', 'PRF-B', 'W-1', 'WI-1', 'idle',
               'SES-B', 'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, task_id,
               mandate_id, seq_no, executor_kind, status,
               evidence_summary_json, opened_at, version)
            VALUES
              ('SES-A1', 'PRJ-A', 'AI-1', 'PRF-CODER', 'TSK-A1', 'TM-A1', 1,
               'cli', 'active', '{{}}', '{_TS}', 1),
              ('SES-LEASE', 'PRJ-A', 'AI-2', 'PRF-CODER', 'TSK-A1', 'TM-A1',
               1, 'cli', 'active', '{{}}', '{_TS}', 1),
              ('SES-B', 'PRJ-B', 'AI-B', 'PRF-B', NULL, NULL, 1, 'cli',
               'active', '{{}}', '{_TS}', 1);
            INSERT INTO context_assessments
              (assessment_id, project_id, task_id, revision_id, scope_score,
               dependency_score, clarity_score, verification_score, difficulty,
               evidence_complete, policy_version, idempotency_key, created_by,
               created_at, version)
            VALUES
              ('ASM-A1', 'PRJ-A', 'TSK-A1', 'REV-A1', 2, 2, 2, 2, 'D3', 1,
               'pv-local-1', 'asm-a1', 'AGT-DEV', '{_TS}', 1);
            """
        )
        conn.commit()
    finally:
        conn.close()


def _packet(**overrides) -> dict:
    packet = {
        "goal_acceptance_ref": "goal://p4s4/acceptance",
        "git_sha": "c" * 40,
        "changed_refs": ["path:control_plane/memory.py"],
        "evidence_refs": ["sha256:" + _SHA_A],
        "unfinished": ["P4-S4 remaining verification"],
        "environment": {"os": "win32", "python": "3.14"},
        "knowledge_refs": ["knowledge:K-1"],
        "spill_refs": [],
        "pending_external_side_effects": [],
    }
    packet.update(overrides)
    return packet


class Phase4S4SessionE2ETest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p4-s4-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "s4.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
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
    def _memory():
        from control_plane import memory

        return memory

    def _exec(self, script: str) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.executescript(script)
            conn.commit()
        finally:
            conn.close()

    def _rows(self, sql: str, params: tuple = ()):
        conn = sqlite3.connect(str(self.db_path))
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def _record(self, used_tokens=58982, session_id="SES-A1", key="usage-1"):
        return self.service.record_context_usage(
            self.developer, session_id, used_tokens=used_tokens,
            measurement_kind="actual", idempotency_key=key)

    def _persist_big(self, session_id="SES-A1", key="raw-big"):
        return self.service.persist_memory_artifact(
            self.developer, "PRJ-A",
            session_id=session_id, artifact_kind="raw",
            storage_ref="artifact://p4s4/big", storage_sha256=_SHA_A,
            byte_size=70000, token_estimate=20000,
            measurement_kind="actual", visibility_scope="project_internal",
            retention_class="session", inline_budget_bytes=2097152,
            idempotency_key=key)

    def _persist_restricted(self, session_id="SES-A1", key="raw-restricted"):
        return self.service.persist_memory_artifact(
            self.developer, "PRJ-A",
            session_id=session_id, artifact_kind="raw",
            storage_ref="artifact://p4s4/restricted", storage_sha256=_SHA_B,
            byte_size=10, token_estimate=1, measurement_kind="actual",
            visibility_scope="restricted_test", retention_class="session",
            idempotency_key=key)

    def _checkpoint(self, session_id="SES-A1", *, key="cp-1",
                    ref="checkpoint://p4s4/1", sha=_SHA_A, actor=None):
        return self.service.checkpoint_session(
            actor or self.developer, session_id,
            checkpoint_ref=ref, checkpoint_sha256=sha,
            idempotency_key=key)

    def _list(self, session_id="SES-A1", *, limit=50, actor=None):
        return self.service.list_session_checkpoints(
            actor or self.developer, session_id, limit=limit)

    def _rotate(self, session_id="SES-A1", *, key="rot-1", packet=None,
                reason="hard threshold rotation", actor=None):
        return self.service.rotate_session(
            actor or self.developer, session_id, reason=reason,
            handoff_packet=packet or _packet(),
            idempotency_key=key)

    def _handoff(self, handoff_id, actor=None):
        return self.service.get_session_handoff(
            actor or self.developer, handoff_id)

    def _recover(self, handoff_id, *, key="rec-1", new_session_id=None,
                 actor=None):
        return self.service.recover_session(
            actor or self.developer, handoff_id,
            new_session_id=new_session_id, idempotency_key=key)

    # P4-SESS-POS-01：达软阈值自动压缩
    def test_checkpoint_at_soft_threshold_creates_artifact_and_spills(self):
        state = self._record()
        self.assertEqual(state["state"], "compress_pending")
        raw = self._persist_big()
        self.assertEqual(raw["artifact"]["storage_mode"], "inline")

        result = self._checkpoint()
        self.assertFalse(result["deduped"])
        checkpoint = result["checkpoint"]
        self.assertEqual(checkpoint["session_id"], "SES-A1")
        self.assertEqual(checkpoint["artifact_id"], result["artifact"]["artifact_id"])
        self.assertEqual(result["artifact"]["artifact_kind"], "checkpoint")
        self.assertEqual(result["spills"], [raw["artifact"]["artifact_id"]])

        refreshed = self.service.get_session_context_state(
            self.developer, "SES-A1")
        self.assertEqual(refreshed["last_checkpoint_id"],
                         checkpoint["checkpoint_id"])
        self.assertEqual(refreshed["version"], 3)

        raw_after = self.service.get_memory_artifact(
            self.developer, raw["artifact"]["artifact_id"])
        self.assertEqual(raw_after["storage_mode"], "spill")
        self.assertEqual(raw_after["raw_preserved"], 1)
        self.assertEqual(raw_after["storage_sha256"], _SHA_A)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM memory_artifacts "
                    "WHERE artifact_kind='spill'"), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM memory_references "
                    "WHERE relation='spill_of' AND target_object_id=?",
                    (raw["artifact"]["artifact_id"],)), 1)

    def test_checkpoint_idempotency_replay_and_conflict(self):
        self._checkpoint()
        replay = self._checkpoint()
        self.assertTrue(replay["deduped"])
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM session_checkpoints"), 1)
        with self.assertRaises(DomainError) as conflict:
            self._checkpoint(sha=_SHA_B)
        self.assertEqual(conflict.exception.code, "idempotency_conflict")
        self.assertEqual(conflict.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM session_checkpoints"), 1)
        self.assertNotIn("hidden", json.dumps(conflict.exception.message))

    # P4-SESS-NEG-01 / §5.6：形式校验与 WORKER restricted 隐藏
    def test_list_checkpoints_limit_and_worker_restricted_hidden(self):
        self._checkpoint()
        listed = self._list()
        self.assertEqual(listed["count"], 1)
        self.assertEqual(listed["checkpoints"][0]["checkpoint_seq"], 1)
        self.assertEqual(self._list(actor=self.tester)["count"], 1)
        for bad in (0, 201, True, "50"):
            with self.assertRaises(DomainError) as ctx:
                self._list(limit=bad)
            self.assertEqual(ctx.exception.code, "validation_error", bad)

        self._persist_restricted()
        with self.assertRaises(DomainError) as hidden:
            self._list(actor=self.worker)
        self.assertEqual(hidden.exception.code, "session_not_found")
        self.assertEqual(hidden.exception.status_code, 404)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_checkpoints"), 1)

    def test_checkpoint_role_precheck_and_form_before_existence(self):
        with self.assertRaises(DomainError) as role:
            self._checkpoint(actor=self.tester)
        self.assertEqual(role.exception.code, "forbidden")
        self.assertEqual(role.exception.status_code, 403)

        with self.assertRaises(DomainError) as form:
            self.service.checkpoint_session(
                self.developer, "SES-MISSING",
                checkpoint_ref="checkpoint://x", checkpoint_sha256="bad",
                idempotency_key="cp-form")
        self.assertEqual(form.exception.code, "validation_error")
        self.assertEqual(form.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM session_checkpoints"), 0)

    # P4-SESS-POS-02：达硬阈值强制轮转
    def test_rotate_creates_new_session_packet_and_context_state(self):
        old_state = self.service.get_session_context_state(
            self.developer, "SES-A1")
        result = self._rotate()
        self.assertEqual(result["previous_session_id"], "SES-A1")
        new_id = result["new_session_id"]
        self.assertNotEqual(new_id, "SES-A1")
        self.assertTrue(result["handoff_id"])
        self.assertEqual(result["handoff"]["recovery_status"], "pending")
        self.assertEqual(result["handoff"]["new_session_id"], new_id)

        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM agent_sessions WHERE id='SES-A1'"),
            "rotated")
        self.assertIsNotNone(
            _scalar(self.db_path,
                    "SELECT closed_at FROM agent_sessions WHERE id='SES-A1'"))
        row = self._rows(
            "SELECT seq_no, previous_session_id, status, task_id, mandate_id "
            "FROM agent_sessions WHERE id=?", (new_id,))[0]
        self.assertEqual(row[0], 2)
        self.assertEqual(row[1], "SES-A1")
        self.assertEqual(row[2], "active")
        self.assertEqual(row[3], "TSK-A1")
        self.assertEqual(row[4], "TM-A1")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT current_session_id FROM agent_instances "
                    "WHERE id='AI-1'"), new_id)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT state FROM session_context_states "
                    "WHERE session_id='SES-A1'"), "rotated")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT version FROM session_context_states "
                    "WHERE session_id='SES-A1'"), old_state["version"] + 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT state FROM session_context_states "
                    "WHERE session_id=?", (new_id,)), "normal")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT handoff_ref FROM agent_sessions WHERE id='SES-A1'"),
            result["handoff_id"])
        self.assertEqual(result["handoff"]["task_id"], "TSK-A1")
        self.assertEqual(result["handoff"]["revision_id"], "REV-A1")
        self.assertEqual(result["handoff"]["mandate_id"], "TM-A1")
        self.assertIn("absent", result["handoff"]["old_lease_end_proof"])

    def test_rotate_conflicts_on_inactive_session_and_active_lease(self):
        first = self._rotate()
        sessions_before = _scalar(
            self.db_path, "SELECT COUNT(*) FROM agent_sessions")
        with self.assertRaises(DomainError) as repeat:
            self._rotate(key="rot-2")
        self.assertEqual(repeat.exception.code, "session_rotation_conflict")
        self.assertEqual(repeat.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM agent_sessions"),
            sessions_before)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_handoff_packets"), 1)
        self.assertEqual(first["new_session_id"], _scalar(
            self.db_path,
            "SELECT current_session_id FROM agent_instances WHERE id='AI-1'"))

        self._exec(
            f"""
            INSERT INTO execution_attempts
              (id, task_id, revision_id, worker_id, agent_id, lease_id,
               worker_instance_id, lease_epoch, fencing_token,
               agent_instance_id, session_id, status, attempt_no, started_at,
               finished_at, evidence_json, idempotency_key, created_at)
            VALUES
              ('ATT-1', 'TSK-A1', 'REV-A1', 'W-1', 'AGT-DEV', 'LSE-1', 'WI-1',
               1, 1, 'AI-2', 'SES-LEASE', 'running', 1, '{_TS}', NULL, '{{}}',
               'att-1', '{_TS}');
            INSERT INTO execution_leases
              (lease_id, task_id, revision_id, attempt_id, worker_id,
               worker_instance_id, agent_instance_id, session_id, mandate_id,
               budget_reservation_id, epoch, fencing_token, status, acquired_at,
               renewed_at, expires_at, released_at, revoked_at, revoked_reason,
               created_by, version)
            VALUES
              ('LSE-1', 'TSK-A1', 'REV-A1', 'ATT-1', 'W-1', 'WI-1', 'AI-2',
               'SES-LEASE', 'TM-A1', NULL, 1, 1, 'active', '{_TS}', NULL,
               '2099-01-01T00:00:00+00:00', NULL, NULL, NULL, 'AGT-DEV', 1);
            """
        )
        with self.assertRaises(DomainError) as lease:
            self._rotate("SES-LEASE", key="rot-lease")
        self.assertEqual(lease.exception.code, "session_rotation_conflict")
        self.assertEqual(lease.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM agent_sessions WHERE id='SES-LEASE'"),
            "active")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT current_session_id FROM agent_instances "
                    "WHERE id='AI-2'"), "SES-LEASE")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_handoff_packets"), 1)

    # P4-SESS-NEG-02：必含字段缺失 / 长期凭据 / new_session_id 禁止
    def test_rotate_handoff_incomplete_and_new_session_id_rejected(self):
        missing = _packet()
        del missing["git_sha"]
        sessions_before = _scalar(
            self.db_path, "SELECT COUNT(*) FROM agent_sessions")
        with self.assertRaises(DomainError) as incomplete:
            self._rotate(key="rot-missing", packet=missing)
        self.assertEqual(incomplete.exception.code, "session_handoff_incomplete")
        self.assertEqual(incomplete.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM agent_sessions"),
            sessions_before)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_handoff_packets"), 0)

        with self.assertRaises(DomainError) as injected:
            self._rotate(key="rot-injected",
                         packet=_packet(new_session_id="SES-HIJACK"))
        self.assertEqual(injected.exception.code, "validation_error")
        self.assertEqual(injected.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM agent_sessions"),
            sessions_before)

    def test_rotate_handoff_credential_forbidden_with_audit(self):
        sessions_before = _scalar(
            self.db_path, "SELECT COUNT(*) FROM agent_sessions")
        with self.assertRaises(DomainError) as forbidden:
            self._rotate(
                key="rot-secret",
                packet=_packet(goal_acceptance_ref="token: abcdef123456"))
        self.assertEqual(forbidden.exception.code,
                         "session_handoff_credential_forbidden")
        self.assertEqual(forbidden.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_handoff_packets"), 0)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM agent_sessions"),
            sessions_before)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events "
                    "WHERE action='memory.handoff.secret_rejected'"), 1)

    def test_rotate_role_precheck_403_before_not_found(self):
        with self.assertRaises(DomainError) as tester:
            self._rotate("SES-MISSING", key="rot-tester", actor=self.tester)
        self.assertEqual(tester.exception.code, "forbidden")
        self.assertEqual(tester.exception.status_code, 403)
        with self.assertRaises(DomainError) as worker:
            self.service.rotate_session(
                self.worker, "SES-MISSING", reason="worker try",
                handoff_packet=_packet(), idempotency_key="rot-worker")
        self.assertEqual(worker.exception.code, "forbidden")
        self.assertEqual(worker.exception.status_code, 403)

        with self.assertRaises(DomainError) as empty_reason:
            self._rotate("SES-MISSING", key="rot-empty", reason="")
        self.assertEqual(empty_reason.exception.code, "validation_error")
        self.assertEqual(empty_reason.exception.status_code, 422)

    # 交接包读取与 WORKER restricted 隐藏
    def test_get_handoff_not_found_cross_project_and_worker_restricted(self):
        result = self._rotate()
        view = self._handoff(result["handoff_id"])
        self.assertEqual(view["handoff_id"], result["handoff_id"])
        self.assertEqual(view["recovery_status"], "pending")
        self.assertEqual(
            view["goal_acceptance_ref"], "goal://p4s4/acceptance")

        with self.assertRaises(DomainError) as missing:
            self._handoff("HND-MISSING")
        self.assertEqual(missing.exception.code, "session_handoff_not_found")
        self.assertEqual(missing.exception.status_code, 404)

        self._exec(
            f"""
            INSERT INTO session_handoff_packets
              (handoff_id, project_id, task_id, revision_id, mandate_id,
               previous_session_id, new_session_id, old_lease_end_proof,
               goal_acceptance_ref, git_sha, recovery_status, idempotency_key,
               created_by, created_at, updated_at, version)
            VALUES
              ('HND-B', 'PRJ-B', NULL, NULL, NULL, 'SES-B', 'SES-B',
               '{{"lease_id":null,"status":"absent"}}', 'goal://b',
               '{(chr(100) * 40)}', 'pending', 'hnd-b', 'AGT-DEV',
               '{_TS}', '{_TS}', 1);
            """
        )
        with self.assertRaises(DomainError) as cross:
            self._handoff("HND-B")
        self.assertEqual(cross.exception.code, "session_handoff_not_found")

        self._persist_restricted()
        with self.assertRaises(DomainError) as hidden:
            self._handoff(result["handoff_id"], actor=self.worker)
        self.assertEqual(hidden.exception.code, "session_handoff_not_found")
        self.assertEqual(hidden.exception.status_code, 404)

    # P4-SESS-NEG-03：恢复成功、重复幂等与独立事务 blocked
    def test_recover_success_and_repeat_idempotent(self):
        rotated = self._rotate()
        recovered = self._recover(rotated["handoff_id"])
        self.assertEqual(recovered["recovery_status"], "recovered")
        self.assertFalse(recovered["deduped"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT recovery_status FROM session_handoff_packets "
                    "WHERE handoff_id=?", (rotated["handoff_id"],)),
            "recovered")

        replay = self._recover(rotated["handoff_id"])
        self.assertTrue(replay["deduped"])
        self.assertEqual(replay["recovery_status"], "recovered")
        again = self._recover(rotated["handoff_id"], key="rec-2")
        self.assertEqual(again["recovery_status"], "recovered")
        self.assertEqual(again["handoff_id"], rotated["handoff_id"])

        pending = self._rotate("SES-LEASE", key="rot-lease-rec")
        with self.assertRaises(DomainError) as mismatch:
            self._recover(pending["handoff_id"], key="rec-mismatch",
                          new_session_id="SES-OTHER")
        self.assertEqual(mismatch.exception.code, "session_recovery_blocked")
        self.assertEqual(mismatch.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT recovery_status FROM session_handoff_packets "
                    "WHERE handoff_id=?", (pending["handoff_id"],)),
            "blocked")

    def test_recover_blocked_persists_in_independent_transaction(self):
        rotated = self._rotate()
        self._exec(
            "UPDATE agent_sessions SET status='closed' "
            f"WHERE id='{rotated['new_session_id']}';"
        )
        with self.assertRaises(DomainError) as blocked:
            self._recover(rotated["handoff_id"])
        self.assertEqual(blocked.exception.code, "session_recovery_blocked")
        self.assertEqual(blocked.exception.status_code, 409)
        row = self._rows(
            "SELECT recovery_status, blocked_reason FROM session_handoff_packets "
            "WHERE handoff_id=?", (rotated["handoff_id"],))[0]
        self.assertEqual(row[0], "blocked")
        self.assertTrue(row[1])
        self.assertIn("active", row[1])

        with self.assertRaises(DomainError) as again:
            self._recover(rotated["handoff_id"], key="rec-blocked-2")
        self.assertEqual(again.exception.code, "session_recovery_blocked")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT recovery_status FROM session_handoff_packets "
                    "WHERE handoff_id=?", (rotated["handoff_id"],)),
            "blocked")

    # P4-E2E-01：轮转后任务状态与引用不丢
    def test_e2e_rotate_keeps_task_and_recall_references(self):
        artifact = self.service.persist_memory_artifact(
            self.developer, "PRJ-A", session_id="SES-A1", task_id="TSK-A1",
            artifact_kind="raw", storage_ref="artifact://p4s4/keep",
            storage_sha256=_SHA_A, byte_size=12, token_estimate=2,
            measurement_kind="actual", visibility_scope="project_internal",
            retention_class="session", idempotency_key="e2e-raw")
        task_before = self._rows(
            "SELECT lifecycle_status, execution_status, current_revision_id "
            "FROM tasks WHERE id='TSK-A1'")[0]
        rotated = self._rotate(packet=_packet(
            spill_refs=[artifact["artifact"]["artifact_id"]]))
        task_after = self._rows(
            "SELECT lifecycle_status, execution_status, current_revision_id "
            "FROM tasks WHERE id='TSK-A1'")[0]
        self.assertEqual(task_before, task_after)
        recalled = self.service.recall_memory(
            self.developer, "PRJ-A",
            anchor_object_type="memory_artifact",
            anchor_object_id=artifact["artifact"]["artifact_id"],
            max_hops=2, max_artifacts=16, max_bytes=65536)
        self.assertIn(artifact["artifact"]["artifact_id"],
                      {item["artifact_id"]
                       for item in recalled["artifacts"]})
        state = self.service.get_session_context_state(
            self.developer, rotated["new_session_id"])
        self.assertEqual(state["state"], "normal")
        self.assertEqual(state["used_tokens"], 0)
        recovered = self._recover(rotated["handoff_id"])
        self.assertEqual(recovered["recovery_status"], "recovered")

    # P4-E2E-02：越权召回拒绝 + 无可靠引用恢复阻断
    def test_e2e_worker_restricted_and_incomplete_spill_reference_blocked(self):
        restricted = self._persist_restricted()
        with self.assertRaises(DomainError) as denied:
            self.service.get_memory_artifact(
                self.worker, restricted["artifact"]["artifact_id"])
        self.assertEqual(denied.exception.code, "memory_artifact_not_found")
        self.assertEqual(denied.exception.status_code, 404)

        rotated = self._rotate(packet=_packet(spill_refs=["ART-MISSING"]))
        with self.assertRaises(DomainError) as blocked:
            self._recover(rotated["handoff_id"])
        self.assertEqual(blocked.exception.code, "session_recovery_blocked")
        self.assertEqual(blocked.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT recovery_status FROM session_handoff_packets "
                    "WHERE handoff_id=?", (rotated["handoff_id"],)),
            "blocked")

    def test_http_routes_s4(self) -> None:
        from control_plane.api import create_app
        from tests.stage1.asgi_client import SyncASGIClient

        live = datetime.now(timezone.utc).isoformat()
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.execute(
                "UPDATE worker_instances SET last_heartbeat_at=?, started_at=?, "
                "status='online' WHERE instance_id='WI-1'", (live, live))
            conn.execute(
                "UPDATE agent_instances SET current_session_id='SES-A1' "
                "WHERE id='AI-1'")
            conn.commit()
        finally:
            conn.close()
        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        dev = {"Authorization": f"Bearer {_TOKENS['dev']}"}
        try:
            created = client.post(
                "/api/v1/sessions/SES-A1/checkpoints",
                json={"checkpoint_ref": "checkpoint://http/1",
                      "checkpoint_sha256": _SHA_A},
                headers={**dev, "Idempotency-Key": "http-cp-1"})
            self.assertEqual(created.status_code, 200, created.text)
            self.assertEqual(
                created.json()["artifact"]["artifact_kind"], "checkpoint")

            listed = client.get(
                "/api/v1/sessions/SES-A1/checkpoints", headers=dev)
            self.assertEqual(listed.status_code, 200, listed.text)
            self.assertEqual(listed.json()["count"], 1)

            rotated = client.post(
                "/api/v1/sessions/SES-A1/rotate",
                json={"reason": "http rotation",
                      "handoff_packet": _packet()},
                headers={**dev, "Idempotency-Key": "http-rot-1"})
            self.assertEqual(rotated.status_code, 200, rotated.text)
            handoff_id = rotated.json()["handoff_id"]

            handoff = client.get(
                f"/api/v1/session-handoffs/{handoff_id}", headers=dev)
            self.assertEqual(handoff.status_code, 200, handoff.text)
            self.assertEqual(handoff.json()["recovery_status"], "pending")

            recovered = client.post(
                f"/api/v1/session-handoffs/{handoff_id}/recover",
                json={},
                headers={**dev, "Idempotency-Key": "http-rec-1"})
            self.assertEqual(recovered.status_code, 200, recovered.text)
            self.assertEqual(
                recovered.json()["recovery_status"], "recovered")

            missing = client.get(
                "/api/v1/session-handoffs/HND-MISSING", headers=dev)
            self.assertEqual(missing.status_code, 404, missing.text)
            self.assertEqual(
                missing.json()["error"]["code"], "session_handoff_not_found")
        finally:
            app.state.database.dispose()

    # ------------------------------------------------------------------
    # R2 加固：交接包必含字段、跨 Session 幂等、检查点守卫与审计
    # ------------------------------------------------------------------
    def test_rotate_requires_all_nine_caller_fields(self):
        fields = (
            "changed_refs", "evidence_refs", "unfinished", "environment",
            "knowledge_refs", "spill_refs", "pending_external_side_effects",
        )
        for name in fields:
            packet = _packet()
            del packet[name]
            with self.assertRaises(DomainError) as ctx:
                self._rotate(key=f"rot-miss-{name}", packet=packet)
            self.assertEqual(
                ctx.exception.code, "session_handoff_incomplete", name)
            self.assertEqual(ctx.exception.status_code, 422, name)

        for name in ("changed_refs", "environment"):
            with self.assertRaises(DomainError) as ctx:
                self._rotate(key=f"rot-none-{name}",
                             packet=_packet(**{name: None}))
            self.assertEqual(
                ctx.exception.code, "session_handoff_incomplete", name)

        for name, bad in (
                ("changed_refs", "x"), ("environment", []),
                ("evidence_refs", [123])):
            with self.assertRaises(DomainError) as ctx:
                self._rotate(key=f"rot-type-{name}",
                             packet=_packet(**{name: bad}))
            self.assertEqual(ctx.exception.code, "validation_error", name)
            self.assertEqual(ctx.exception.status_code, 422, name)

        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM session_handoff_packets"), 0)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM agent_sessions"), 3)

        ok = self._rotate(
            key="rot-empty-ok",
            packet=_packet(changed_refs=[], evidence_refs=[], unfinished=[],
                           environment={}, knowledge_refs=[], spill_refs=[],
                           pending_external_side_effects=[]))
        self.assertTrue(ok["handoff_id"])

    def test_rotate_cross_session_idempotency_conflict(self):
        first = self._rotate("SES-A1", key="dup-key")
        self.assertTrue(first["handoff_id"])
        with self.assertRaises(DomainError) as ctx:
            self._rotate("SES-LEASE", key="dup-key")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM agent_sessions WHERE id='SES-LEASE'"),
            "active")
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM session_handoff_packets"), 1)

    def test_checkpoint_rejects_inactive_and_secret(self):
        self._exec(
            "UPDATE agent_sessions SET status='rotated' WHERE id='SES-A1'")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_context_states "
                    "WHERE session_id='SES-A1'"), 0)
        with self.assertRaises(DomainError) as ctx:
            self._checkpoint("SES-A1", key="cp-inactive")
        self.assertEqual(ctx.exception.code, "context_budget_exceeded")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_context_states "
                    "WHERE session_id='SES-A1'"), 0)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM session_checkpoints"), 0)

        with self.assertRaises(DomainError) as secret:
            self._checkpoint("SES-LEASE", key="cp-secret",
                             ref="token: abcdef123456")
        self.assertEqual(secret.exception.code, "memory_secret_forbidden")
        self.assertEqual(secret.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM session_checkpoints"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events "
                    "WHERE action='memory.artifact.secret_rejected'"), 1)

    def test_rotate_version_cas_conflict_uses_rotation_code(self):
        from control_plane.models import AgentInstance

        stale = AgentInstance(
            id="AI-1", project_id="PRJ-A", profile_id="PRF-CODER",
            node_id="W-1", daemon_instance_id="WI-1",
            lifecycle_status="running", current_session_id="SES-A1",
            bound_task_id=None, bound_mandate_id=None, created_by="AGT-DEV",
            created_at=_TS, updated_at=_TS, version=99)
        with self.database.session() as session:
            with self.assertRaises(DomainError) as ctx:
                with session.begin():
                    self.service._rotate_session_in_tx(
                        session, self.developer, stale,
                        expected_session_id="SES-A1",
                        close_reason="cas conflict",
                        version_conflict_code="session_rotation_conflict")
        self.assertEqual(ctx.exception.code, "session_rotation_conflict")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM agent_sessions WHERE id='SES-A1'"),
            "active")
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM agent_sessions"), 3)

    def test_rotate_lease_proof_ignores_caller_and_reports_released(self):
        forged = _packet(
            old_lease_end_proof='{"lease_id":"FAKE","status":"absent"}')
        result = self._rotate("SES-A1", key="rot-forged", packet=forged)
        proof = json.loads(result["handoff"]["old_lease_end_proof"])
        self.assertNotEqual(proof.get("lease_id"), "FAKE")
        self.assertEqual(proof["status"], "absent")

        self._exec(
            f"""
            INSERT INTO execution_attempts
              (id, task_id, revision_id, worker_id, agent_id, lease_id,
               worker_instance_id, lease_epoch, fencing_token,
               agent_instance_id, session_id, status, attempt_no, started_at,
               finished_at, evidence_json, idempotency_key, created_at)
            VALUES
              ('ATT-R', 'TSK-A1', 'REV-A1', 'W-1', 'AGT-DEV', 'LSE-R', 'WI-1',
               1, 1, 'AI-2', 'SES-LEASE', 'running', 1, '{_TS}', NULL, '{{}}',
               'att-r', '{_TS}');
            INSERT INTO execution_leases
              (lease_id, task_id, revision_id, attempt_id, worker_id,
               worker_instance_id, agent_instance_id, session_id, mandate_id,
               budget_reservation_id, epoch, fencing_token, status, acquired_at,
               renewed_at, expires_at, released_at, revoked_at, revoked_reason,
               created_by, version)
            VALUES
              ('LSE-R', 'TSK-A1', 'REV-A1', 'ATT-R', 'W-1', 'WI-1', 'AI-2',
               'SES-LEASE', 'TM-A1', NULL, 1, 1, 'released', '{_TS}', NULL,
               '2099-01-01T00:00:00+00:00', '2026-12-09T01:00:00+00:00', NULL,
               NULL, 'AGT-DEV', 7);
            """
        )
        second = self._rotate("SES-LEASE", key="rot-released")
        released = json.loads(second["handoff"]["old_lease_end_proof"])
        self.assertEqual(released["lease_id"], "LSE-R")
        self.assertEqual(released["status"], "released")
        self.assertEqual(released["version"], 7)
        self.assertEqual(released["ended_at"], "2026-12-09T01:00:00+00:00")

    # ------------------------------------------------------------------
    # R2 加固：恢复语义、独立事务 blocked 快照与 Phase 3 订阅连续性
    # ------------------------------------------------------------------
    def test_recover_recovered_mismatch_blocks_without_state_change(self):
        rotated = self._rotate()
        self.assertEqual(
            self._recover(rotated["handoff_id"])["recovery_status"],
            "recovered")
        with self.assertRaises(DomainError) as ctx:
            self._recover(rotated["handoff_id"], key="rec-mismatch-2",
                          new_session_id="SES-OTHER")
        self.assertEqual(ctx.exception.code, "session_recovery_blocked")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT recovery_status FROM session_handoff_packets "
                    "WHERE handoff_id=?", (rotated["handoff_id"],)),
            "recovered")

    def test_recover_blocked_returns_snapshot_in_details(self):
        rotated = self._rotate()
        self._exec(
            "UPDATE agent_sessions SET status='closed' "
            f"WHERE id='{rotated['new_session_id']}'")
        with self.assertRaises(DomainError) as ctx:
            self._recover(rotated["handoff_id"])
        self.assertEqual(ctx.exception.code, "session_recovery_blocked")
        self.assertEqual(ctx.exception.details["recovery_status"], "blocked")
        self.assertEqual(
            ctx.exception.details["blocked_reason"], ctx.exception.message)

        with self.assertRaises(DomainError) as again:
            self._recover(rotated["handoff_id"], key="rec-blocked-2")
        self.assertEqual(again.exception.details["recovery_status"], "blocked")

    def test_recover_blocked_when_phase3_subscription_inactive(self):
        rotated = self._rotate()
        self._exec(
            f"""
            INSERT INTO event_threads
              (thread_id, project_id, visibility_scope, thread_kind, thread_key,
               created_at, version)
            VALUES
              ('THR-SUB', 'PRJ-A', 'channel_public', 'channel', 'sub-key',
               '{_TS}', 1);
            INSERT INTO event_subscriptions
              (subscription_id, thread_id, subscriber_actor_id, project_id,
               visibility_scope, mandate_id, status, created_by, created_at,
               updated_at, version)
            VALUES
              ('SUB-X', 'THR-SUB', 'AGT-WRK', 'PRJ-A', 'channel_public', 'TM-A1',
               'revoked', 'AGT-DEV', '{_TS}', '{_TS}', 1);
            """
        )
        with self.assertRaises(DomainError) as ctx:
            self._recover(rotated["handoff_id"])
        self.assertEqual(ctx.exception.code, "session_recovery_blocked")
        self.assertIn("subscription", ctx.exception.message)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT recovery_status FROM session_handoff_packets "
                    "WHERE handoff_id=?", (rotated["handoff_id"],)),
            "blocked")

    def test_handoff_evidence_refs_restricted_hidden_for_worker(self):
        restricted = self._persist_restricted(
            session_id="SES-LEASE", key="raw-res-ev")
        rotated = self._rotate(
            "SES-A1", key="rot-ev",
            packet=_packet(
                evidence_refs=[restricted["artifact"]["artifact_id"]]))
        with self.assertRaises(DomainError) as ctx:
            self._handoff(rotated["handoff_id"], actor=self.worker)
        self.assertEqual(ctx.exception.code, "session_handoff_not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(
            self._handoff(rotated["handoff_id"])["handoff_id"],
            rotated["handoff_id"])

    # ------------------------------------------------------------------
    # P4-SESS-NEG-01 与 P4-E2E 收口
    # ------------------------------------------------------------------
    def test_sess_neg_01_hard_threshold_and_repeat_rotation(self):
        state = self.service.get_session_context_state(self.developer, "SES-A1")
        hard = state["hard_rotate_tokens"]
        recorded = self.service.record_context_usage(
            self.developer, "SES-A1", used_tokens=hard,
            measurement_kind="actual", idempotency_key="hard-1")
        self.assertEqual(recorded["state"], "rotation_required")
        with self.assertRaises(DomainError) as ctx:
            self.service.record_context_usage(
                self.developer, "SES-A1", used_tokens=hard + 1,
                measurement_kind="actual", idempotency_key="hard-2")
        self.assertEqual(ctx.exception.code, "context_budget_exceeded")
        self.assertEqual(ctx.exception.status_code, 409)
        self._rotate("SES-A1", key="rot-hard")
        with self.assertRaises(DomainError) as repeat:
            self._rotate("SES-A1", key="rot-hard-2")
        self.assertEqual(repeat.exception.code, "session_rotation_conflict")

    def test_e2e_01_phase3_lifecycle_survives_rotation_and_recovery(self):
        from control_plane.events import EventRuntimeService
        from control_plane.router_runtime import RouterRuntimeService

        events = EventRuntimeService(self.database)
        router = RouterRuntimeService(self.database)
        thread_id = events.create_event_thread(
            self.governor, "PRJ-A", thread_key="p4s4-th",
            thread_kind="channel", visibility_scope="channel_public",
            idempotency_key="e2e-th")["thread_id"]
        event_id = router.enqueue_router_event(
            self.governor, project_id="PRJ-A",
            conversation_ref="channel:CHN-1", visibility_scope="channel_public",
            event_type="control", payload_ref="p", payload_sha256=_SHA_A,
            idempotency_key="e2e-ev")["event_id"]
        replay = router.enqueue_router_event(
            self.governor, project_id="PRJ-A",
            conversation_ref="channel:CHN-1", visibility_scope="channel_public",
            event_type="control", payload_ref="p", payload_sha256=_SHA_A,
            idempotency_key="e2e-ev")
        self.assertEqual(replay["event_id"], event_id)
        events.link_event_thread(
            self.governor, event_id, thread_id, idempotency_key="e2e-ln")
        subscription = events.subscribe_thread(
            self.developer, thread_id, subscriber_actor_id="AGT-WRK",
            mandate_id="TM-A1", idempotency_key="e2e-sub")
        events.route_event(self.developer, event_id, idempotency_key="e2e-rt")
        call = events.start_async_tool_call(
            self.developer, event_id, tool_name="long.build",
            request_ref="req-1", request_sha256=_SHA_A, task_id="TSK-A1",
            agent_instance_id="AI-1", session_id="SES-A1",
            idempotency_key="e2e-start")
        cancelled = events.cancel_async_tool_call(
            self.developer, call["call_id"], reason="user cancelled",
            idempotency_key="e2e-cancel")
        self.assertEqual(cancelled["status"], "cancelled")

        artifact = self.service.persist_memory_artifact(
            self.developer, "PRJ-A", session_id="SES-A1", task_id="TSK-A1",
            artifact_kind="raw", storage_ref="artifact://p4s4/e2e",
            storage_sha256=_SHA_B, byte_size=8, token_estimate=1,
            measurement_kind="actual", visibility_scope="project_internal",
            retention_class="session", idempotency_key="e2e-raw")
        artifact_id = artifact["artifact"]["artifact_id"]
        rotated = self._rotate(
            "SES-A1", key="e2e-rot",
            packet=_packet(spill_refs=[artifact_id]))
        recovered = self._recover(rotated["handoff_id"], key="e2e-rec")
        self.assertEqual(recovered["recovery_status"], "recovered")
        recalled = self.service.recall_memory(
            self.developer, "PRJ-A", anchor_object_type="memory_artifact",
            anchor_object_id=artifact_id, max_hops=2, max_artifacts=16,
            max_bytes=65536)
        self.assertIn(
            artifact_id,
            {item["artifact_id"] for item in recalled["artifacts"]})

        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_threads WHERE thread_id=?",
                    (thread_id,)), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_subscriptions "
                    "WHERE subscription_id=?",
                    (subscription["subscription_id"],)), 1)
        self.assertGreaterEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM event_deliveries WHERE event_id=?",
                    (event_id,)), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls WHERE call_id=?",
                    (call["call_id"],)), "cancelled")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM tasks WHERE id='TSK-A1'"),
            "active")

    def test_e2e_02_worker_recall_unknown_and_missing_spill(self):
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM session_context_states"), 0)
        with self.assertRaises(DomainError) as unknown:
            self.service.record_context_usage(
                self.developer, "SES-A1", measurement_kind="unknown",
                idempotency_key="unk-1")
        self.assertEqual(unknown.exception.code, "context_budget_unknown")
        self.assertEqual(unknown.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path, "SELECT COUNT(*) FROM session_context_states"), 0)

        with self.assertRaises(DomainError) as denied:
            self.service.recall_memory(
                self.worker, "PRJ-B", anchor_object_type="memory_artifact",
                anchor_object_id="ART-X", max_hops=1, max_artifacts=4,
                max_bytes=1024)
        self.assertEqual(denied.exception.code, "not_found")
        self.assertEqual(denied.exception.status_code, 404)

        rotated = self._rotate(
            "SES-A1", key="e2e2-rot",
            packet=_packet(spill_refs=["ART-MISSING"]))
        with self.assertRaises(DomainError) as blocked:
            self._recover(rotated["handoff_id"], key="e2e2-rec")
        self.assertEqual(blocked.exception.code, "session_recovery_blocked")
        self.assertEqual(blocked.exception.status_code, 409)
        self.assertEqual(blocked.exception.details["recovery_status"], "blocked")


if __name__ == "__main__":
    unittest.main()