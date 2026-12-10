"""P4-S3 严格 TDD：Session 上下文状态、计量与 016 预算协同。

覆盖 P4-BUDGET-POS-02 / P4-BUDGET-NEG-02 / P4-BUDGET-NEG-03 的
Session 上下文部分：按需原子初始化、actual/estimated/unknown 计量、
软/硬阈值状态机、单调与不可降级、CAS、幂等、跨项目 404、016 不重复
扣费、DB 不可变触发器与 2 条 HTTP 路由。全部使用临时库隔离，零仓库写入。
"""
from __future__ import annotations

import hashlib
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from control_plane import models
from control_plane.db import Database
from control_plane.service import ActorContext, DomainError, LedgerService

_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_TS = "2026-12-09T00:00:00+00:00"
_TOKENS = {
    "gov": "p4s3-gov-token",
    "dev": "p4s3-dev-token",
    "agt": "p4s3-agt-token",
    "wrk": "p4s3-wrk-token",
    "tst": "p4s3-tst-token",
}
_HASHES = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in _TOKENS.items()}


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
               current_revision_id, created_at, updated_at)
            VALUES
              ('TSK-A1', 'PRJ-A', 'A1', 'A1', 'normal', 'easy', 'REV-A1',
               '{_TS}', '{_TS}'),
              ('TSK-A2', 'PRJ-A', 'A2', 'A2', 'normal', 'easy', NULL,
               '{_TS}', '{_TS}');
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by,
               created_at, content_hash)
            VALUES
              ('REV-A1', 'TSK-A1', 1, 'A1', 'A1', 'AGT-DEV', '{_TS}', 'a' * 64);
            INSERT INTO agent_profiles
              (id, project_id, profile_key, display_name, role_kind,
               created_by, created_at, updated_at)
            VALUES
              ('PRF-ROUTER', 'PRJ-A', 'router-1', 'Router', 'router',
               'AGT-DEV', '{_TS}', '{_TS}'),
              ('PRF-CODER', 'PRJ-A', 'coder-1', 'Coder', 'coder',
               'AGT-DEV', '{_TS}', '{_TS}'),
              ('PRF-PLANNER', 'PRJ-A', 'planner-1', 'Planner', 'planner',
               'AGT-DEV', '{_TS}', '{_TS}'),
              ('PRF-B', 'PRJ-B', 'router-b', 'RouterB', 'router',
               'AGT-DEV', '{_TS}', '{_TS}');
            INSERT INTO workers
              (id, name, status, capabilities_json, resource_limits_json,
               registered_at, version)
            VALUES
              ('W-1', 'Worker 1', 'online', '[]', '{{}}', '{_TS}', 1);
            INSERT INTO worker_instances
              (instance_id, worker_id, boot_id, status, capabilities_json,
               resource_limits_json, last_metrics_json, started_at, version)
            VALUES
              ('WI-1', 'W-1', 'boot-1', 'online', '[]', '{{}}', '{{}}',
               '{_TS}', 1);
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               lifecycle_status, created_by, created_at, updated_at, version)
            VALUES
              ('AI-1', 'PRJ-A', 'PRF-ROUTER', 'W-1', 'WI-1', 'running',
               'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('AI-2', 'PRJ-A', 'PRF-ROUTER', 'W-1', 'WI-1', 'idle',
               'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('AI-B', 'PRJ-B', 'PRF-B', 'W-1', 'WI-1', 'idle',
               'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, task_id,
               seq_no, executor_kind, status, evidence_summary_json,
               opened_at, version)
            VALUES
              ('SES-A1', 'PRJ-A', 'AI-1', 'PRF-ROUTER', 'TSK-A1', 1,
               'cli', 'active', '{{}}', '{_TS}', 1),
              ('SES-NOTASK', 'PRJ-A', 'AI-2', 'PRF-ROUTER', NULL, 1,
               'cli', 'active', '{{}}', '{_TS}', 1),
              ('SES-B', 'PRJ-B', 'AI-B', 'PRF-B', NULL, 1,
               'cli', 'active', '{{}}', '{_TS}', 1);
            INSERT INTO context_assessments
              (assessment_id, project_id, task_id, revision_id, scope_score,
               dependency_score, clarity_score, verification_score, difficulty,
               evidence_complete, policy_version, idempotency_key, created_by,
               created_at, version)
            VALUES
              ('ASM-1', 'PRJ-A', 'TSK-A1', 'REV-A1', 3, 3, 3, 3, 'D4', 1,
               'pv-local-1', 'asm-1', 'AGT-DEV', '{_TS}', 1);
            """
        )
        conn.commit()
    finally:
        conn.close()


class Phase4S3ContextBudgetTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p4-s3-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "s3.db"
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

    def _state(self, session_id="SES-NOTASK", actor=None):
        return self._memory().get_session_context_state(
            self.service, actor or self.developer, session_id)

    def _record(self, session_id="SES-NOTASK", *, used_tokens=None,
                measurement_kind="actual", upper=None, expected_version=None,
                key="use-1", actor=None):
        return self._memory().record_context_usage(
            self.service, actor or self.developer, session_id,
            used_tokens=used_tokens, measurement_kind=measurement_kind,
            conservative_upper_bound_tokens=upper,
            expected_version=expected_version, idempotency_key=key)

    def _exec(self, script: str) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.executescript(script)
            conn.commit()
        finally:
            conn.close()

    def _rows(self, sql: str):
        conn = sqlite3.connect(str(self.db_path))
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()

    # P4-BUDGET-POS-02：初始化取 active 评估难度 + 默认矩阵
    def test_state_initializes_from_active_assessment(self) -> None:
        view = self._state("SES-A1")
        self.assertEqual(view["difficulty"], "D4")
        self.assertEqual(view["config_id"], None)
        self.assertEqual(view["context_capacity_tokens"], 98304)
        self.assertEqual(view["output_reserve_tokens"], 12288)
        self.assertEqual(view["soft_compress_tokens"], 98304 * 60 // 100)
        self.assertEqual(view["hard_rotate_tokens"], 98304 * 85 // 100)
        self.assertEqual(view["used_tokens"], 0)
        self.assertEqual(view["measurement_kind"], "unknown")
        self.assertEqual(view["state"], "normal")
        self.assertEqual(view["version"], 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_context_states "
                    "WHERE session_id='SES-A1'"), 1)
        again = self._state("SES-A1")
        self.assertEqual(again["version"], 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_context_states"), 1)

    def test_state_without_task_defaults_d3(self) -> None:
        view = self._state("SES-NOTASK")
        self.assertEqual(view["difficulty"], "D3")
        self.assertEqual(view["context_capacity_tokens"], 65536)
        self.assertEqual(view["output_reserve_tokens"], 8192)
        self.assertEqual(view["soft_compress_tokens"], 39321)
        self.assertEqual(view["hard_rotate_tokens"], 55705)

    def test_state_uses_latest_configured_budget(self) -> None:
        sheet = (
            "INSERT INTO session_budget_configs "
            "(config_id, project_id, profile_id, difficulty, "
            " context_capacity_tokens, output_reserve_tokens, "
            " soft_compress_ratio, hard_rotate_ratio, policy_version, "
            " created_by, created_at, updated_at, version) VALUES "
            "('SBC-OLD','PRJ-A','PRF-ROUTER','D3',40000,4000,50,80,"
            "'pv-old','AGT-DEV','2026-12-08T00:00:00+00:00',"
            "'2026-12-08T00:00:00+00:00',1),"
            "('SBC-NEW','PRJ-A','PRF-ROUTER','D3',50000,5000,55,90,"
            "'pv-new','AGT-DEV','2026-12-09T00:00:00+00:00',"
            "'2026-12-09T00:00:00+00:00',1);"
        )
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.executescript(sheet)
            conn.commit()
        finally:
            conn.close()
        view = self._state("SES-NOTASK")
        self.assertEqual(view["config_id"], "SBC-NEW")
        self.assertEqual(view["context_capacity_tokens"], 50000)
        self.assertEqual(view["output_reserve_tokens"], 5000)
        self.assertEqual(view["soft_compress_tokens"], 27500)
        self.assertEqual(view["hard_rotate_tokens"], 45000)

    def test_state_missing_and_cross_project_404(self) -> None:
        with self.assertRaises(DomainError) as missing:
            self._state("SES-MISSING")
        self.assertEqual(missing.exception.code, "session_not_found")
        self.assertEqual(missing.exception.status_code, 404)
        with self.assertRaises(DomainError) as cross:
            self._state("SES-B", self.developer)
        self.assertEqual(cross.exception.code, "session_not_found")
        self.assertEqual(cross.exception.status_code, 404)
        supreme = self._state("SES-B", self.governor)
        self.assertEqual(supreme["difficulty"], "D3")

    def test_state_role_precheck_403(self) -> None:
        intruder = ActorContext(
            actor_id="AGT-DEV", actor_type="intruder", name="X")
        with self.assertRaises(DomainError) as ctx:
            self._state("SES-NOTASK", intruder)
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)

    def test_first_initialization_savepoint_conflict_converges(self) -> None:
        def competitor(session, sess):
            session.add(models.SessionContextState(
                session_id=sess.id, project_id=sess.project_id,
                profile_id=sess.profile_id, difficulty="D1", config_id=None,
                context_capacity_tokens=32768, output_reserve_tokens=4096,
                soft_compress_tokens=19660, hard_rotate_tokens=27852,
                used_tokens=0, conservative_upper_bound_tokens=None,
                measurement_kind="unknown", state="normal",
                last_checkpoint_id=None, updated_at=_TS, version=1))
            session.flush()
            return "D3"

        with mock.patch.object(
                self._memory(), "_resolve_difficulty_for_session", competitor):
            view = self._state("SES-A1")
        self.assertEqual(view["difficulty"], "D1")
        self.assertEqual(view["context_capacity_tokens"], 32768)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_context_states "
                    "WHERE session_id='SES-A1'"), 1)

    # P4-BUDGET-POS-02：actual 推进软/硬阈值状态机
    def test_record_actual_progresses_soft_then_hard(self) -> None:
        first = self._record(used_tokens=100, key="a-100")
        self.assertEqual(first["used_tokens"], 100)
        self.assertEqual(first["measurement_kind"], "actual")
        self.assertIsNone(first["conservative_upper_bound_tokens"])
        self.assertEqual(first["state"], "normal")
        self.assertEqual(first["version"], 2)

        soft = self._record(used_tokens=39321, key="a-soft")
        self.assertEqual(soft["state"], "compress_pending")
        self.assertEqual(soft["version"], 3)

        hard = self._record(used_tokens=55705, key="a-hard")
        self.assertEqual(hard["state"], "rotation_required")
        self.assertEqual(hard["version"], 4)

        with self.assertRaises(DomainError) as blocked:
            self._record(used_tokens=56000, key="a-after-hard")
        self.assertEqual(blocked.exception.code, "context_budget_exceeded")
        self.assertEqual(blocked.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT used_tokens FROM session_context_states "
                    "WHERE session_id='SES-NOTASK'"), 55705)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events "
                    "WHERE action='memory.context.usage_recorded'"), 3)

    def test_record_actual_monotonic_and_measurement_downgrade(self) -> None:
        self._record(used_tokens=1000, key="mono-1")
        with self.assertRaises(DomainError) as back:
            self._record(used_tokens=900, key="mono-back")
        self.assertEqual(back.exception.code, "validation_error")
        self.assertEqual(back.exception.status_code, 422)

        with self.assertRaises(DomainError) as est:
            self._record(used_tokens=1200, measurement_kind="estimated",
                         key="mono-est")
        self.assertEqual(est.exception.code, "validation_error")

        with self.assertRaises(DomainError) as unk:
            self._record(measurement_kind="unknown", upper=2000, key="mono-unk")
        self.assertEqual(unk.exception.code, "validation_error")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT used_tokens FROM session_context_states "
                    "WHERE session_id='SES-NOTASK'"), 1000)

    def test_record_estimated_ceiling_applies_once(self) -> None:
        first = self._record(used_tokens=100, measurement_kind="estimated",
                             key="est-1")
        self.assertEqual(first["used_tokens"], 110)
        second = self._record(used_tokens=200, measurement_kind="estimated",
                              key="est-2")
        self.assertEqual(second["used_tokens"], 220)
        third = self._record(used_tokens=150, measurement_kind="estimated",
                             key="est-3")
        self.assertEqual(third["used_tokens"], 220)
        self.assertEqual(third["measurement_kind"], "estimated")
        self.assertIsNone(third["conservative_upper_bound_tokens"])

    def test_record_unknown_requires_upper_and_is_monotonic(self) -> None:
        with self.assertRaises(DomainError) as missing:
            self._record(measurement_kind="unknown", key="unk-none")
        self.assertEqual(missing.exception.code, "context_budget_unknown")
        self.assertEqual(missing.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_context_states "
                    "WHERE session_id='SES-NOTASK'"), 0)

        first = self._record(measurement_kind="unknown", upper=5000,
                             key="unk-1")
        self.assertEqual(first["used_tokens"], 5000)
        self.assertEqual(first["conservative_upper_bound_tokens"], 5000)
        self.assertEqual(first["measurement_kind"], "unknown")

        with self.assertRaises(DomainError) as lower:
            self._record(measurement_kind="unknown", upper=4000, key="unk-2")
        self.assertEqual(lower.exception.code, "validation_error")
        self.assertEqual(lower.exception.status_code, 422)

        with self.assertRaises(DomainError) as over:
            self._record(measurement_kind="unknown", used_tokens=6000,
                         upper=5000, key="unk-3")
        self.assertEqual(over.exception.code, "validation_error")

        grown = self._record(measurement_kind="unknown", upper=7000,
                             key="unk-4")
        self.assertEqual(grown["used_tokens"], 7000)
        self.assertEqual(grown["conservative_upper_bound_tokens"], 7000)

    def test_record_unknown_to_actual_clears_upper_bound(self) -> None:
        self._record(measurement_kind="unknown", upper=5000, key="ua-1")
        upgraded = self._record(used_tokens=5000, measurement_kind="actual",
                                key="ua-2")
        self.assertEqual(upgraded["used_tokens"], 5000)
        self.assertIsNone(upgraded["conservative_upper_bound_tokens"])
        self.assertEqual(upgraded["measurement_kind"], "actual")

    def test_record_capacity_overrun_zero_dirty_write(self) -> None:
        self._state("SES-NOTASK")
        with self.assertRaises(DomainError) as over:
            self._record(used_tokens=70000, key="over-1")
        self.assertEqual(over.exception.code, "context_usage_overrun")
        self.assertEqual(over.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT used_tokens FROM session_context_states "
                    "WHERE session_id='SES-NOTASK'"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT version FROM session_context_states "
                    "WHERE session_id='SES-NOTASK'"), 1)

    def test_record_expected_version_cas(self) -> None:
        first = self._record(used_tokens=100, expected_version=1, key="cas-1")
        self.assertEqual(first["version"], 2)
        with self.assertRaises(DomainError) as stale:
            self._record(used_tokens=200, expected_version=1, key="cas-2")
        self.assertEqual(stale.exception.code, "session_context_stale")
        self.assertEqual(stale.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT used_tokens FROM session_context_states "
                    "WHERE session_id='SES-NOTASK'"), 100)
        second = self._record(used_tokens=200, expected_version=2, key="cas-3")
        self.assertEqual(second["version"], 3)
        self.assertEqual(second["used_tokens"], 200)

    def test_record_idempotency_dedupe_conflict_and_required(self) -> None:
        with self.assertRaises(DomainError) as missing:
            self._record(used_tokens=100, key="")
        self.assertEqual(missing.exception.code, "idempotency_key_required")
        self.assertEqual(missing.exception.status_code, 422)

        first = self._record(used_tokens=100, key="idem-1")
        self.assertEqual(first["version"], 2)
        replay = self._record(used_tokens=100, key="idem-1")
        self.assertTrue(replay["deduped"])
        self.assertEqual(replay["version"], 2)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT version FROM session_context_states "
                    "WHERE session_id='SES-NOTASK'"), 2)

        with self.assertRaises(DomainError) as conflict:
            self._record(used_tokens=200, key="idem-1")
        self.assertEqual(conflict.exception.code, "idempotency_conflict")
        self.assertEqual(conflict.exception.status_code, 409)

    def test_idempotency_conflict_precedes_business_rejection(self) -> None:
        first = self._record(used_tokens=100, key="pre-1")
        self.assertEqual(first["version"], 2)
        with self.assertRaises(DomainError) as downgrade:
            self._record(measurement_kind="unknown", upper=50, key="pre-1")
        self.assertEqual(downgrade.exception.code, "idempotency_conflict")
        self.assertEqual(downgrade.exception.status_code, 409)
        with self.assertRaises(DomainError) as overrun:
            self._record(used_tokens=70000, key="pre-1")
        self.assertEqual(overrun.exception.code, "idempotency_conflict")
        self.assertEqual(overrun.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT used_tokens FROM session_context_states "
                    "WHERE session_id='SES-NOTASK'"), 100)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT version FROM session_context_states "
                    "WHERE session_id='SES-NOTASK'"), 2)

    def test_record_estimated_to_unknown_rejected(self) -> None:
        first = self._record(used_tokens=100, measurement_kind="estimated",
                             key="eu-1")
        self.assertEqual(first["used_tokens"], 110)
        with self.assertRaises(DomainError) as downgrade:
            self._record(measurement_kind="unknown", upper=500, key="eu-2")
        self.assertEqual(downgrade.exception.code, "validation_error")
        self.assertEqual(downgrade.exception.status_code, 422)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT measurement_kind FROM session_context_states "
                    "WHERE session_id='SES-NOTASK'"), "estimated")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT used_tokens FROM session_context_states "
                    "WHERE session_id='SES-NOTASK'"), 110)

    def test_record_form_validation(self) -> None:
        cases = (
            dict(used_tokens=100, measurement_kind="bogus"),
            dict(used_tokens=-1),
            dict(used_tokens=True),
            dict(used_tokens=None, measurement_kind="actual"),
            dict(used_tokens=None, measurement_kind="estimated"),
            dict(measurement_kind="unknown", upper=-1),
            dict(used_tokens=100, expected_version=0),
            dict(used_tokens=100, expected_version=True),
        )
        for index, kwargs in enumerate(cases):
            with self.assertRaises(DomainError) as ctx:
                self._record(key=f"form-{index}", **kwargs)
            self.assertEqual(ctx.exception.code, "validation_error",
                             kwargs)
            self.assertEqual(ctx.exception.status_code, 422, kwargs)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_context_states"), 0)

    def test_record_missing_session_and_role_precheck(self) -> None:
        with self.assertRaises(DomainError) as missing:
            self._record(session_id="SES-MISSING", used_tokens=1, key="m-1")
        self.assertEqual(missing.exception.code, "session_not_found")
        self.assertEqual(missing.exception.status_code, 404)

        with self.assertRaises(DomainError) as cross:
            self._record(session_id="SES-B", used_tokens=1, key="m-2")
        self.assertEqual(cross.exception.code, "session_not_found")

        with self.assertRaises(DomainError) as role:
            self._record(used_tokens=1, key="m-3", actor=self.tester)
        self.assertEqual(role.exception.code, "forbidden")
        self.assertEqual(role.exception.status_code, 403)

    # 016 协同：Session 上下文只判定阈值，不重复占用/计费 Task/Account 预算
    def test_016_budget_not_charged_twice(self) -> None:
        self._record(measurement_kind="unknown", upper=1000, key="s016-1")
        self._record(measurement_kind="unknown", upper=2000, key="s016-2")
        for table in ("task_budget_envelopes", "budget_reservations",
                      "budget_ledger_events"):
            self.assertEqual(
                _scalar(self.db_path, f"SELECT COUNT(*) FROM {table}"), 0,
                table)

    def test_record_rejects_inactive_session(self) -> None:
        self._exec(
            f"""
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               lifecycle_status, created_by, created_at, updated_at, version)
            VALUES
              ('AI-R1', 'PRJ-A', 'PRF-ROUTER', 'W-1', 'WI-1', 'idle',
               'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('AI-R2', 'PRJ-A', 'PRF-ROUTER', 'W-1', 'WI-1', 'idle',
               'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, task_id,
               seq_no, executor_kind, status, evidence_summary_json,
               opened_at, version)
            VALUES
              ('SES-ROTATED', 'PRJ-A', 'AI-R1', 'PRF-ROUTER', 'TSK-A1', 1,
               'cli', 'rotated', '{{}}', '{_TS}', 1),
              ('SES-CLOSED', 'PRJ-A', 'AI-R2', 'PRF-ROUTER', 'TSK-A1', 1,
               'cli', 'closed', '{{}}', '{_TS}', 1);
            """
        )
        for index, session_id in enumerate(("SES-ROTATED", "SES-CLOSED")):
            with self.assertRaises(DomainError) as ctx:
                self._record(session_id=session_id, used_tokens=10,
                             key=f"inactive-{index}")
            self.assertEqual(ctx.exception.code, "context_budget_exceeded")
            self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM session_context_states"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM idempotency_keys"), 0)

    def test_state_difficulty_revision_isolation(self) -> None:
        h_b, h_c, h_d = "b" * 64, "c" * 64, "d" * 64
        self._exec(
            f"""
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty,
               current_revision_id, created_at, updated_at)
            VALUES
              ('TSK-A3', 'PRJ-A', 'A3', 'A3', 'normal', 'easy', 'REV-NEW',
               '{_TS}', '{_TS}'),
              ('TSK-A4', 'PRJ-A', 'A4', 'A4', 'normal', 'easy', 'REV-A4',
               '{_TS}', '{_TS}');
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by,
               created_at, content_hash)
            VALUES
              ('REV-OLD', 'TSK-A3', 1, 'A3', 'A3', 'AGT-DEV', '{_TS}', '{h_b}'),
              ('REV-NEW', 'TSK-A3', 2, 'A3', 'A3', 'AGT-DEV', '{_TS}', '{h_c}'),
              ('REV-A4', 'TSK-A4', 1, 'A4', 'A4', 'AGT-DEV', '{_TS}', '{h_d}');
            INSERT INTO context_assessments
              (assessment_id, project_id, task_id, revision_id, scope_score,
               dependency_score, clarity_score, verification_score, difficulty,
               evidence_complete, policy_version, superseded_by,
               idempotency_key, created_by, created_at, version)
            VALUES
              ('ASM-OLDREV', 'PRJ-A', 'TSK-A3', 'REV-OLD', 0, 0, 0, 0, 'D1', 1,
               'pv-local-1', NULL, 'asm-oldrev', 'AGT-DEV', '{_TS}', 1),
              ('ASM-SUPOLD', 'PRJ-A', 'TSK-A4', 'REV-A4', 0, 0, 0, 0, 'D1', 1,
               'pv-local-1', 'ASM-SUPNEW', 'asm-supold', 'AGT-DEV',
               '{_TS}', 1),
              ('ASM-SUPNEW', 'PRJ-A', 'TSK-A4', 'REV-A4', 2, 2, 2, 2, 'D2', 1,
               'pv-local-1', NULL, 'asm-supnew', 'AGT-DEV', '{_TS}', 1);
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               lifecycle_status, created_by, created_at, updated_at, version)
            VALUES
              ('AI-M1', 'PRJ-A', 'PRF-ROUTER', 'W-1', 'WI-1', 'idle',
               'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('AI-M2', 'PRJ-A', 'PRF-ROUTER', 'W-1', 'WI-1', 'idle',
               'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('AI-M3', 'PRJ-A', 'PRF-ROUTER', 'W-1', 'WI-1', 'idle',
               'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, task_id,
               seq_no, executor_kind, status, evidence_summary_json,
               opened_at, version)
            VALUES
              ('SES-MULTI-OLD', 'PRJ-A', 'AI-M1', 'PRF-ROUTER', 'TSK-A3', 1,
               'cli', 'active', '{{}}', '{_TS}', 1),
              ('SES-NULLREV', 'PRJ-A', 'AI-M2', 'PRF-ROUTER', 'TSK-A2', 1,
               'cli', 'active', '{{}}', '{_TS}', 1),
              ('SES-SUPER', 'PRJ-A', 'AI-M3', 'PRF-ROUTER', 'TSK-A4', 1,
               'cli', 'active', '{{}}', '{_TS}', 1);
            """
        )
        self.assertEqual(self._state("SES-MULTI-OLD")["difficulty"], "D3")
        self.assertEqual(self._state("SES-NULLREV")["difficulty"], "D3")
        self.assertEqual(self._state("SES-SUPER")["difficulty"], "D2")

    def test_016_existing_envelope_and_reservation_unchanged(self) -> None:
        self._exec(
            f"""
            INSERT INTO budget_pools
              (id, project_id, pool_key, account_entry_id, max_concurrent_slots,
               max_calls, max_total_tokens, max_cost_micros, created_by,
               created_at, updated_at)
            VALUES
              ('BP-1', 'PRJ-A', 'pool-a', NULL, 4, 100, 100000, 1000000,
               'AGT-GOV', '{_TS}', '{_TS}');
            INSERT INTO task_mandates
              (id, project_id, task_id, revision_id, parent_mandate_id,
               root_mandate_id, granted_by_actor_id, human_grantor_id,
               allowed_actions_json, budget_envelope_json, created_at,
               updated_at)
            VALUES
              ('TM-1', 'PRJ-A', 'TSK-A1', 'REV-A1', NULL, 'TM-1', 'AGT-GOV',
               'AGT-GOV', '[]', '{{}}', '{_TS}', '{_TS}');
            INSERT INTO task_budget_envelopes
              (id, project_id, pool_id, task_id, mandate_id,
               parent_envelope_id, root_envelope_id, max_concurrent_slots,
               max_calls, max_total_tokens, max_cost_micros,
               reserved_tokens, settled_tokens, conservative_held_tokens,
               created_at, updated_at)
            VALUES
              ('ENV-1', 'PRJ-A', 'BP-1', 'TSK-A1', 'TM-1', NULL, 'ENV-1',
               4, 100, 100000, 1000000, 2500, 1000, 500, '{_TS}', '{_TS}');
            INSERT INTO budget_reservations
              (id, project_id, pool_id, envelope_id, root_envelope_id, task_id,
               mandate_id, session_id, executor_kind, bound_enforcement_mode,
               status, reserved_tokens, actual_tokens, held_tokens,
               reserve_idempotency_key, created_at, updated_at)
            VALUES
              ('RES-1', 'PRJ-A', 'BP-1', 'ENV-1', 'ENV-1', 'TSK-A1', 'TM-1',
               'SES-A1', 'cli', 'deterministic_local', 'reserved', 3000, 0, 0,
               'res-1', '{_TS}', '{_TS}');
            INSERT INTO budget_ledger_events
              (id, reservation_id, project_id, pool_id, envelope_id,
               event_kind, actor_type, actor_id, created_at)
            VALUES
              ('BLE-1', 'RES-1', 'PRJ-A', 'BP-1', 'ENV-1', 'reserve',
               'developer', 'AGT-DEV', '{_TS}');
            """
        )
        tables = ("task_budget_envelopes", "budget_reservations",
                  "budget_ledger_events")
        before = {
            table: self._rows(f"SELECT * FROM {table} ORDER BY id")
            for table in tables
        }
        self._record(session_id="SES-A1", measurement_kind="unknown",
                     upper=1000, key="s16-unknown")
        self._record(session_id="SES-A1", used_tokens=1200,
                     measurement_kind="estimated", key="s16-estimated")
        self._record(session_id="SES-A1", used_tokens=1400,
                     measurement_kind="actual", key="s16-actual")
        after = {
            table: self._rows(f"SELECT * FROM {table} ORDER BY id")
            for table in tables
        }
        self.assertEqual(before, after)
        self.assertEqual(len(after["budget_reservations"]), 1)
        self.assertEqual(len(after["budget_ledger_events"]), 1)

    def test_context_state_budget_columns_immutable(self) -> None:
        self._state("SES-NOTASK")
        conn = sqlite3.connect(str(self.db_path))
        try:
            for sql in (
                "UPDATE session_context_states SET difficulty='D1' "
                "WHERE session_id='SES-NOTASK'",
                "UPDATE session_context_states SET context_capacity_tokens=32768 "
                "WHERE session_id='SES-NOTASK'",
                "UPDATE session_context_states SET hard_rotate_tokens=27852 "
                "WHERE session_id='SES-NOTASK'",
            ):
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(sql)
                conn.rollback()
        finally:
            conn.close()

    def test_http_routes_s3(self) -> None:
        from control_plane.api import create_app
        from tests.stage1.asgi_client import SyncASGIClient

        live = datetime.now(timezone.utc).isoformat()
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.execute(
                "UPDATE worker_instances SET last_heartbeat_at=?, started_at=?, "
                "status='online' WHERE instance_id='WI-1'", (live, live))
            conn.commit()
        finally:
            conn.close()
        self._exec(
            f"""
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               lifecycle_status, created_by, created_at, updated_at, version)
            VALUES
              ('AI-HTTP-R', 'PRJ-A', 'PRF-ROUTER', 'W-1', 'WI-1', 'idle',
               'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, task_id,
               seq_no, executor_kind, status, evidence_summary_json,
               opened_at, version)
            VALUES
              ('SES-HTTP-ROTATED', 'PRJ-A', 'AI-HTTP-R', 'PRF-ROUTER',
               'TSK-A1', 1, 'cli', 'rotated', '{{}}', '{_TS}', 1);
            """
        )
        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        dev = {"Authorization": f"Bearer {_TOKENS['dev']}"}
        try:
            state = client.get(
                "/api/v1/sessions/SES-A1/context-state", headers=dev)
            self.assertEqual(state.status_code, 200, state.text)
            self.assertEqual(state.json()["difficulty"], "D4")
            self.assertEqual(state.json()["state"], "normal")

            recorded = client.post(
                "/api/v1/sessions/SES-A1/context-usage",
                json={"measurement_kind": "actual", "used_tokens": 100},
                headers={**dev, "Idempotency-Key": "http-s3-1"})
            self.assertEqual(recorded.status_code, 200, recorded.text)
            self.assertEqual(recorded.json()["used_tokens"], 100)

            inactive = client.post(
                "/api/v1/sessions/SES-HTTP-ROTATED/context-usage",
                json={"measurement_kind": "actual", "used_tokens": 10},
                headers={**dev, "Idempotency-Key": "http-s3-inactive"})
            self.assertEqual(inactive.status_code, 409, inactive.text)
            self.assertEqual(
                inactive.json()["error"]["code"], "context_budget_exceeded")
            self.assertEqual(
                _scalar(self.db_path,
                        "SELECT COUNT(*) FROM session_context_states "
                        "WHERE session_id='SES-HTTP-ROTATED'"), 0)

            unknown = client.post(
                "/api/v1/sessions/SES-A1/context-usage",
                json={"measurement_kind": "unknown"},
                headers={**dev, "Idempotency-Key": "http-s3-2"})
            self.assertEqual(unknown.status_code, 422, unknown.text)
            self.assertEqual(
                unknown.json()["error"]["code"], "context_budget_unknown")

            missing = client.get(
                "/api/v1/sessions/SES-MISSING/context-state", headers=dev)
            self.assertEqual(missing.status_code, 404, missing.text)
            self.assertEqual(
                missing.json()["error"]["code"], "session_not_found")
        finally:
            app.state.database.dispose()


if __name__ == "__main__":
    unittest.main()