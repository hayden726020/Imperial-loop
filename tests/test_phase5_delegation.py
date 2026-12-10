"""P5-S2 严格 TDD：动态扩缩、受控递归委派、能力准入与节点共享/排空。

覆盖 P5-DELEG-POS-01/02、P5-DELEG-NEG-01/02/03，以及契约 §5.1–§5.2
节点共享暂停/恢复、drain/resume、实例排空、旧 fencing/旧 version 409
零脏写、``WORKER`` 的 ``restricted_test`` 隐藏、§6.6 固定校验顺序与幂等
回放，并在独立用例中覆盖 9 条 HTTP 路由。全部使用临时库隔离，零仓库写入。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from control_plane.db import Database
from control_plane.events import EventRuntimeService
from control_plane.service import ActorContext, DomainError, LedgerService

_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_TS = "2026-12-01T00:00:00+00:00"
_TOKENS = {
    "gov": "p5s2-gov-token",
    "dev": "p5s2-dev-token",
    "dev2": "p5s2-dev2-token",
    "agt": "p5s2-agt-token",
    "wrk": "p5s2-wrk-token",
    "tst": "p5s2-tst-token",
}
_HASHES = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in _TOKENS.items()}
_SHA = "a" * 64


def _scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _rows(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def _spawn_kwargs(**overrides) -> dict:
    kwargs = {
        "profile_id": "PRF-CHILD",
        "node_id": "W-2",
        "daemon_instance_id": "WI-2",
        "task_id": "TSK-A1",
        "revision_id": "REV-A1",
        "requested_actions": ["task.read", "code.write"],
        "requested_tools": ["read_file"],
        "requested_executors": ["local_deterministic"],
        "requested_path_prefixes": ["control_plane/"],
        "requested_budget": {
            "max_concurrent_slots": 1,
            "max_calls": 5,
            "max_total_tokens": 5000,
            "max_cost_micros": 500,
        },
        "max_merge_risk": "M1",
        "max_release_risk": "R0",
        "required_capabilities": ["code.edit"],
        "executor_kind": "local_deterministic",
        "model_id": "m1",
        "env_fingerprint": "env-1",
        "idempotency_key": "dlg-1",
    }
    kwargs.update(overrides)
    return kwargs


def _seed(db_path: Path, *, live: str, expires: str, old: str) -> None:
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
              ('AGT-DEV2', 'Dev2', 'human', 'developer', 'active',
               'developer', '{_HASHES['dev2']}', '{_TS}', '{_TS}', 1),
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
              ('PRJ-A', 'AGT-DEV2', 'developer', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-AGT', 'agent_service', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-WRK', 'worker_service', 'AGT-GOV', '{_TS}'),
              ('PRJ-A', 'AGT-TST', 'tester', 'AGT-GOV', '{_TS}');
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty, priority_band,
               lifecycle_status, execution_status, current_revision_id,
               current_revision_no, owner_actor_id, created_at, updated_at, version)
            VALUES
              ('TSK-A1', 'PRJ-A', 'A1', 'A1', 'normal', 'easy', 'normal',
               'ready', 'pending', 'REV-A1', 1, 'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('TSK-URG', 'PRJ-A', 'U', 'U', 'urgent', 'easy', 'urgent',
               'running', 'running', 'REV-URG', 1, 'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('TSK-BG', 'PRJ-A', 'B', 'B', 'background', 'easy', 'background',
               'ready', 'pending', 'REV-BG', 1, 'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('TSK-B', 'PRJ-B', 'B', 'B', 'normal', 'easy', 'normal',
               'ready', 'pending', 'REV-B', 1, 'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by,
               created_at, content_hash)
            VALUES
              ('REV-A1', 'TSK-A1', 1, 'A1', 'A1', 'AGT-DEV', '{_TS}', '{'a' * 64}'),
              ('REV-URG', 'TSK-URG', 1, 'U', 'U', 'AGT-DEV', '{_TS}', '{'b' * 64}'),
              ('REV-BG', 'TSK-BG', 1, 'B', 'B', 'AGT-DEV', '{_TS}', '{'c' * 64}'),
              ('REV-B', 'TSK-B', 1, 'B', 'B', 'AGT-DEV', '{_TS}', '{'d' * 64}');
            INSERT INTO agent_profiles
              (id, project_id, profile_key, display_name, role_kind,
               allowed_actions_json, allowed_tools_json, allowed_executors_json,
               allowed_path_prefixes_json, max_concurrent_instances, status,
               created_by, created_at, updated_at, version)
            VALUES
              ('PRF-PARENT', 'PRJ-A', 'parent', 'Parent', 'coder',
               '["task.read","code.write","code.review"]',
               '["read_file","write_file"]', '["local_deterministic"]',
               '["control_plane/"]', 3, 'active', 'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('PRF-CHILD', 'PRJ-A', 'child', 'Child', 'coder',
               '["task.read","code.write"]', '["read_file"]',
               '["local_deterministic"]', '["control_plane/"]', 5, 'active',
               'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('PRF-B', 'PRJ-B', 'coder-b', 'CoderB', 'coder',
               '[]', '[]', '[]', '[]', 2, 'active', 'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO task_mandates
              (id, project_id, task_id, revision_id, parent_mandate_id,
               root_mandate_id, granted_by_actor_id, human_grantor_id,
               target_profile_id, allowed_actions_json, allowed_tools_json,
               allowed_executors_json, allowed_path_prefixes_json,
               max_merge_risk, max_release_risk, budget_envelope_json, status,
               created_at, updated_at)
            VALUES
              ('TM-ROOT', 'PRJ-A', 'TSK-A1', 'REV-A1', NULL, 'TM-ROOT',
               'AGT-GOV', 'AGT-GOV', NULL,
               '["task.read","code.write","code.review"]',
               '["read_file","write_file"]', '["local_deterministic"]',
               '["control_plane/"]', 'M2', 'R1',
               '{{"max_concurrent_slots":2,"max_calls":10,"max_total_tokens":10000,"max_cost_micros":1000}}',
               'active', '{_TS}', '{_TS}'),
              ('TM-PARENT', 'PRJ-A', 'TSK-A1', 'REV-A1', 'TM-ROOT', 'TM-ROOT',
               'AGT-DEV', 'AGT-GOV', NULL,
               '["task.read","code.write","code.review"]',
               '["read_file","write_file"]', '["local_deterministic"]',
               '["control_plane/"]', 'M2', 'R1',
               '{{"max_concurrent_slots":2,"max_calls":10,"max_total_tokens":10000,"max_cost_micros":1000}}',
               'active', '{_TS}', '{_TS}'),
              ('TM-URG', 'PRJ-A', 'TSK-URG', 'REV-URG', NULL, 'TM-URG',
               'AGT-GOV', 'AGT-GOV', NULL, '["task.read"]', '["read_file"]',
               '["local_deterministic"]', '["control_plane/"]', 'M1', 'R0',
               '{{}}', 'active', '{_TS}', '{_TS}'),
              ('TM-BG', 'PRJ-A', 'TSK-BG', 'REV-BG', NULL, 'TM-BG',
               'AGT-GOV', 'AGT-GOV', NULL, '["task.read"]', '["read_file"]',
               '["local_deterministic"]', '["control_plane/"]', 'M1', 'R0',
               '{{}}', 'active', '{_TS}', '{_TS}'),
              ('TM-B', 'PRJ-B', 'TSK-B', 'REV-B', NULL, 'TM-B',
               'AGT-GOV', 'AGT-GOV', NULL, '["task.read"]', '["read_file"]',
               '["local_deterministic"]', '[]', 'M1', 'R0', '{{}}', 'active',
               '{_TS}', '{_TS}');
            INSERT INTO workers
              (id, name, status, capabilities_json, resource_limits_json,
               owner_actor_id, registered_at, last_seen_at, version)
            VALUES
              ('W-1', 'Worker 1', 'online', '[]',
               '{{"cpu_percent":100,"memory_mb":1024,"disk_mb":4096,"slots":4}}',
               'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('W-2', 'Worker 2', 'online', '[]',
               '{{"cpu_percent":100,"memory_mb":1024,"disk_mb":4096,"slots":4}}',
               'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('W-3', 'Worker 3', 'online', '[]',
               '{{"cpu_percent":100,"memory_mb":1024,"disk_mb":4096,"slots":4}}',
               'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO worker_instances
              (instance_id, worker_id, boot_id, status, capabilities_json,
               resource_limits_json, last_metrics_json, started_at,
               last_heartbeat_at, version)
            VALUES
              ('WI-1', 'W-1', 'boot-1', 'online', '[]',
               '{{"slots":4}}',
               '{{"host_cpu_percent":10,"memory_mb":128,"disk_mb":128}}',
               '{live}', '{live}', 1),
              ('WI-2', 'W-2', 'boot-2', 'online', '[]',
               '{{"slots":4}}',
               '{{"host_cpu_percent":10,"memory_mb":128,"disk_mb":128}}',
               '{live}', '{live}', 1),
              ('WI-3', 'W-3', 'boot-3', 'online', '[]',
               '{{"slots":4}}',
               '{{"host_cpu_percent":10,"memory_mb":128,"disk_mb":128}}',
               '{live}', '{live}', 1);
            INSERT INTO node_lifecycle_states
              (node_id, lifecycle_state, share_paused, hard_slot_limit,
               updated_at, version)
            VALUES
              ('W-1', 'online', 0, 4, '{_TS}', 1),
              ('W-2', 'online', 0, 4, '{_TS}', 1),
              ('W-3', 'online', 0, 4, '{_TS}', 1);
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               parent_instance_id, bound_task_id, bound_mandate_id,
               current_session_id, lifecycle_status, created_by, created_at,
               updated_at, version)
            VALUES
              ('AI-PARENT', 'PRJ-A', 'PRF-PARENT', 'W-1', 'WI-1', NULL,
               'TSK-A1', 'TM-PARENT', 'SES-P', 'running', 'AGT-DEV',
               '{_TS}', '{_TS}', 1),
              ('AI-URG', 'PRJ-A', 'PRF-PARENT', 'W-1', 'WI-1', NULL,
               'TSK-URG', 'TM-URG', 'SES-URG', 'running', 'AGT-DEV',
               '{_TS}', '{_TS}', 1),
              ('AI-BG', 'PRJ-A', 'PRF-CHILD', 'W-3', 'WI-3', NULL,
               'TSK-BG', 'TM-BG', 'SES-BG', 'idle', 'AGT-DEV',
               '{_TS}', '{_TS}', 1),
              ('AI-B', 'PRJ-B', 'PRF-B', 'W-1', 'WI-1', NULL, 'TSK-B',
               'TM-B', 'SES-B', 'idle', 'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, task_id,
               mandate_id, seq_no, executor_kind, status,
               evidence_summary_json, opened_at, version)
            VALUES
              ('SES-P', 'PRJ-A', 'AI-PARENT', 'PRF-PARENT', 'TSK-A1',
               'TM-PARENT', 1, 'local_deterministic', 'active', '{{}}',
               '{_TS}', 1),
              ('SES-URG', 'PRJ-A', 'AI-URG', 'PRF-PARENT', 'TSK-URG',
               'TM-URG', 1, 'local_deterministic', 'active', '{{}}',
               '{_TS}', 1),
              ('SES-BG', 'PRJ-A', 'AI-BG', 'PRF-CHILD', 'TSK-BG',
               'TM-BG', 1, 'local_deterministic', 'active', '{{}}',
               '{_TS}', 1),
              ('SES-B', 'PRJ-B', 'AI-B', 'PRF-B', 'TSK-B', 'TM-B', 1,
               'local_deterministic', 'active', '{{}}', '{_TS}', 1);
            INSERT INTO execution_attempts
              (id, task_id, revision_id, worker_id, agent_id, lease_id,
               worker_instance_id, lease_epoch, fencing_token, agent_instance_id,
               session_id, status, attempt_no, started_at, evidence_json,
               idempotency_key, created_at)
            VALUES
              ('AT-URG', 'TSK-URG', 'REV-URG', 'W-1', 'AGT-WRK', 'L-URG',
               'WI-1', 1, 1, 'AI-URG', 'SES-URG', 'running', 1, '{live}',
               '{{}}', 'at-urg', '{live}'),
              ('AT-PAR', 'TSK-A1', 'REV-A1', 'W-1', 'AGT-WRK', 'L-PAR',
               'WI-1', 1, 1, 'AI-PARENT', 'SES-P', 'running', 2, '{live}',
               '{{}}', 'at-par', '{live}');
            INSERT INTO execution_leases
              (lease_id, task_id, revision_id, attempt_id, worker_id,
               worker_instance_id, agent_instance_id, session_id, mandate_id,
               epoch, fencing_token, status, acquired_at, expires_at,
               created_by, version)
            VALUES
              ('L-URG', 'TSK-URG', 'REV-URG', 'AT-URG', 'W-1', 'WI-1',
               'AI-URG', 'SES-URG', 'TM-URG', 1, 1, 'active', '{live}',
               '{expires}', 'AGT-WRK', 1),
              ('L-PAR', 'TSK-A1', 'REV-A1', 'AT-PAR', 'W-1', 'WI-1',
               'AI-PARENT', 'SES-P', 'TM-PARENT', 1, 1, 'active', '{live}',
               '{expires}', 'AGT-WRK', 1);
            INSERT INTO capability_evidence_records
              (id, project_id, profile_id, capability_key, executor_kind,
               model_id, env_fingerprint, verified_tools_json,
               safety_test_passed, evidence_ref, evidence_sha256, status,
               verified_by, verified_at, expires_at, version)
            VALUES
              ('CE-1', 'PRJ-A', 'PRF-CHILD', 'code.edit',
               'local_deterministic', 'm1', 'env-1', '["read_file"]', 1,
               'evidence://p5s2/ce-1', '{_SHA}', 'verified', 'AGT-DEV',
               '{_TS}', '2030-01-01T00:00:00+00:00', 1);
            INSERT INTO budget_pools
              (id, project_id, pool_key, max_concurrent_slots, max_calls,
               max_total_tokens, max_cost_micros, enforce_token_cap,
               enforce_cost_cap, created_by, created_at, updated_at, version)
            VALUES
              ('P-1', 'PRJ-A', 'default', 8, 100, 100000, 10000, 1, 0,
               'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO task_budget_envelopes
              (id, project_id, pool_id, task_id, mandate_id,
               parent_envelope_id, root_envelope_id, max_concurrent_slots,
               max_calls, max_total_tokens, max_cost_micros, created_at,
               updated_at, version)
            VALUES
              ('E-ROOT', 'PRJ-A', 'P-1', 'TSK-A1', 'TM-ROOT', NULL, 'E-ROOT',
               8, 100, 100000, 10000, '{_TS}', '{_TS}', 1),
              ('E-BG', 'PRJ-A', 'P-1', 'TSK-BG', 'TM-BG', NULL, 'E-BG',
               8, 100, 100000, 10000, '{_TS}', '{_TS}', 1),
              ('E-URG', 'PRJ-A', 'P-1', 'TSK-URG', 'TM-URG', NULL, 'E-URG',
               4, 100, 100000, 10000, '{_TS}', '{_TS}', 1);
            INSERT INTO scheduler_fairness_states
              (project_id, consecutive_non_background_dispatches,
               max_non_background_streak, background_max_wait_seconds,
               updated_at, version)
            VALUES
              ('PRJ-A', 0, 4, 300, '{_TS}', 1);
            INSERT INTO worker_pool_queue
              (id, project_id, task_id, revision_id, revision_no, priority,
               priority_band, starvation_promoted, status, enqueued_at,
               created_by, version)
            VALUES
              ('Q-BG', 'PRJ-A', 'TSK-BG', 'REV-BG', 1, 'P3',
               'background', 0, 'queued', '{old}', 'AGT-DEV', 1);
            INSERT INTO memory_artifacts
              (artifact_id, project_id, task_id, artifact_kind, storage_mode,
               storage_ref, storage_sha256, raw_preserved, byte_size,
               measurement_kind, visibility_scope, retention_class,
               credential_scan, idempotency_key, created_by, created_at,
               version)
            VALUES
              ('MA-R', 'PRJ-A', 'TSK-A1', 'raw', 'inline', 'artifact://r',
               '{_SHA}', 1, 4, 'actual', 'restricted_test', 'task', 'clean',
               'ma-r', 'AGT-DEV', '{_TS}', 1);
            """
        )
        conn.commit()
    finally:
        conn.close()


class Phase5DelegationTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p5-s2-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "p5s2.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        self.live = now.isoformat()
        self.expires = (now + timedelta(hours=1)).isoformat()
        self.old = (now - timedelta(seconds=400)).isoformat()
        _seed(self.db_path, live=self.live, expires=self.expires,
              old=self.old)
        self.service = LedgerService(self.database)
        self.governor = ActorContext(
            actor_id="AGT-GOV", actor_type="supreme_governor", name="Gov")
        self.developer = ActorContext(
            actor_id="AGT-DEV", actor_type="developer", name="Dev")
        self.developer2 = ActorContext(
            actor_id="AGT-DEV2", actor_type="developer", name="Dev2")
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
    def _autonomy():
        from control_plane import autonomy

        return autonomy

    def _exec(self, script: str) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.executescript(script)
            conn.commit()
        finally:
            conn.close()

    def _count(self, table: str) -> int:
        return int(_scalar(self.db_path, f"SELECT COUNT(*) FROM {table}") or 0)

    def _assert_error(self, code: str, status: int, fn) -> DomainError:
        with self.assertRaises(DomainError) as ctx:
            fn()
        self.assertEqual(ctx.exception.code, code)
        self.assertEqual(ctx.exception.status_code, status)
        return ctx.exception

    def _spawn(self, **overrides):
        kwargs = _spawn_kwargs(**overrides)
        return self._autonomy().delegate_spawn(
            self.service, self.developer, "AI-PARENT", **kwargs)

    def _activate(self, instance_id: str, mandate_id: str) -> None:
        session_id = f"SES-{instance_id[-8:]}"
        self._exec(
            f"""
            UPDATE agent_instances SET lifecycle_status='running',
              current_session_id='{session_id}' WHERE id='{instance_id}';
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, task_id,
               mandate_id, seq_no, executor_kind, status,
               evidence_summary_json, opened_at, version)
            VALUES
              ('{session_id}', 'PRJ-A', '{instance_id}', 'PRF-CHILD',
               'TSK-A1', '{mandate_id}', 1, 'local_deterministic', 'active',
               '{{}}', '{self.live}', 1);
            """)

    def _seed_drain_resources(self) -> None:
        self._exec(
            f"""
            INSERT INTO router_inbox
              (event_id, event_type, seq_id, sender_actor_id,
               permission_source, project_id, task_id, reference_refs_json,
               scope_key, visibility_scope, conversation_ref, idempotency_key,
               payload_ref, payload_sha256, status, created_at, updated_at,
               version)
            VALUES
              ('EV-BG', 'tool.requested', 1, 'AGT-DEV', 'developer:AGT-DEV',
               'PRJ-A', 'TSK-URG', '[]', 'scope-bg', 'project_internal',
               'conv-bg', 'ev-bg', 'payload://bg', '{_SHA}', 'pending',
               '{self.live}', '{self.live}', 1);
            INSERT INTO async_tool_calls
              (call_id, project_id, event_id, task_id, agent_instance_id,
               session_id, tool_name, status, request_ref, request_sha256,
               fencing_token, idempotency_key, created_at, updated_at,
               version)
            VALUES
              ('AC-PENDING', 'PRJ-A', 'EV-BG', 'TSK-URG', 'AI-URG', 'SES-URG',
               'read_file', 'pending', 'request://p', '{_SHA}', 1, 'ac-p',
               '{self.live}', '{self.live}', 1),
              ('AC-RUNNING', 'PRJ-A', 'EV-BG', 'TSK-URG', 'AI-URG', 'SES-URG',
               'read_file', 'running', 'request://r', '{_SHA}', 2, 'ac-r',
               '{self.live}', '{self.live}', 3);
            INSERT INTO budget_reservations
              (id, project_id, pool_id, envelope_id, root_envelope_id,
               task_id, mandate_id, lease_id, attempt_id, agent_instance_id,
               session_id, executor_kind, bound_enforcement_mode, status,
               dispatch_committed, active_slot_held, usage_kind,
               reserved_slots, reserved_calls, reserved_tokens,
               reserved_cost_micros, actual_calls, actual_tokens,
               actual_cost_micros, held_calls, held_tokens, held_cost_micros,
               overrun_recorded, reserve_idempotency_key, created_at,
               updated_at, version)
            VALUES
              ('BR-UNCOMMITTED', 'PRJ-A', 'P-1', 'E-URG', 'E-URG', 'TSK-URG',
               'TM-URG', 'L-URG', 'AT-URG', 'AI-URG', 'SES-URG',
               'local_deterministic', 'deterministic_local', 'reserved', 0,
               1, 'pending', 1, 2, 100, 10, 0, 0, 0, 0, 0, 0, 0, 'br-u',
               '{self.live}', '{self.live}', 1),
              ('BR-ACTUAL', 'PRJ-A', 'P-1', 'E-URG', 'E-URG', 'TSK-URG',
               'TM-URG', 'L-URG', 'AT-URG', 'AI-URG', 'SES-URG',
               'local_deterministic', 'deterministic_local', 'reserved', 1,
               1, 'actual', 1, 3, 300, 30, 2, 200, 20, 0, 0, 0, 0, 'br-a',
               '{self.live}', '{self.live}', 1),
              ('BR-UNKNOWN', 'PRJ-A', 'P-1', 'E-URG', 'E-URG', 'TSK-URG',
               'TM-URG', NULL, NULL, 'AI-URG', 'SES-URG',
               'local_deterministic', 'deterministic_local', 'reserved', 1,
               1, 'unknown', 1, 4, 400, 40, 0, 0, 0, 0, 0, 0, 0, 'br-k',
               '{self.live}', '{self.live}', 1);
            UPDATE budget_pools SET active_slots_held=3, reserved_calls=9,
              reserved_tokens=800, reserved_cost_micros=80 WHERE id='P-1';
            UPDATE task_budget_envelopes SET active_slots_held=3,
              reserved_calls=9, reserved_tokens=800,
              reserved_cost_micros=80 WHERE id='E-URG';
            """
        )

    # P5-DELEG-POS-01 ---------------------------------------------------
    def test_deleg_pos_01_child_mandate_subset_and_ledger(self) -> None:
        result = self._spawn()
        self.assertFalse(result["deduped"])
        delegation = result["delegation"]
        self.assertEqual(delegation["depth"], 1)
        self.assertEqual(delegation["status"], "granted")
        mandate = result["child_mandate"]
        self.assertEqual(mandate["parent_mandate_id"], "TM-PARENT")
        self.assertEqual(mandate["root_mandate_id"], "TM-ROOT")
        self.assertEqual(mandate["allowed_actions"],
                         ["task.read", "code.write"])
        self.assertEqual(mandate["allowed_tools"], ["read_file"])
        self.assertEqual(mandate["allowed_executors"],
                         ["local_deterministic"])
        self.assertEqual(mandate["allowed_path_prefixes"],
                         ["control_plane/"])
        self.assertEqual(mandate["max_merge_risk"], "M1")
        self.assertEqual(mandate["max_release_risk"], "R0")
        self.assertEqual(
            mandate["budget_envelope"]["max_total_tokens"], 5000)
        self.assertEqual(self._count("delegation_records"), 1)
        child = result["child_instance"]
        self.assertEqual(child["parent_instance_id"], "AI-PARENT")
        self.assertEqual(child["bound_task_id"], "TSK-A1")
        self.assertEqual(child["bound_mandate_id"], mandate["id"])
        self.assertEqual(child["node_id"], "W-2")
        self.assertEqual(child["daemon_instance_id"], "WI-2")
        self.assertIsNone(child["current_session_id"])
        # 委派本身不重复预留预算
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slots_held FROM budget_pools WHERE id='P-1'"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slots_held FROM task_budget_envelopes "
                    "WHERE id='E-ROOT'"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM budget_reservations"), 0)

    def test_deleg_pos_01_nested_depth_two(self) -> None:
        first = self._spawn()
        self._activate(first["child_instance"]["id"],
                       first["child_mandate"]["id"])
        second = self._autonomy().delegate_spawn(
            self.service, self.developer, first["child_instance"]["id"],
            **_spawn_kwargs(
                node_id="W-2", daemon_instance_id="WI-2",
                idempotency_key="dlg-2",
                requested_budget={
                    "max_concurrent_slots": 1, "max_calls": 2,
                    "max_total_tokens": 2000, "max_cost_micros": 200}))
        self.assertEqual(second["delegation"]["depth"], 2)
        self.assertEqual(
            second["child_mandate"]["parent_mandate_id"],
            first["child_mandate"]["id"])
        self.assertEqual(
            second["child_mandate"]["root_mandate_id"], "TM-ROOT")

    # P5-DELEG-POS-02 ---------------------------------------------------
    def test_deleg_pos_02_background_starvation_not_preempt_urgent(self) -> None:
        self._exec(
            f"""
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty, priority_band,
               lifecycle_status, execution_status, current_revision_id,
               current_revision_no, created_at, updated_at, version)
            VALUES
              ('TSK-U2', 'PRJ-A', 'U2', 'U2', 'urgent', 'easy', 'urgent',
               'ready', 'pending', 'REV-U2', 1, '{_TS}', '{_TS}', 1);
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by,
               created_at, content_hash)
            VALUES
              ('REV-U2', 'TSK-U2', 1, 'U2', 'U2', 'AGT-DEV', '{_TS}',
               '{'e' * 64}');
            INSERT INTO worker_pool_queue
              (id, project_id, task_id, revision_id, revision_no, priority,
               priority_band, starvation_promoted, status, enqueued_at,
               created_by, version)
            VALUES
              ('Q-URG', 'PRJ-A', 'TSK-U2', 'REV-U2', 1, 'P0',
               'urgent', 0, 'queued', '{self.old}', 'AGT-DEV', 1),
              ('Q-NRM', 'PRJ-A', 'TSK-A1', 'REV-A1', 1, 'P2',
               'normal', 0, 'queued', '{self.old}', 'AGT-DEV', 1);
            """)
        claimed = self.service.claim_next_v2(
            self.governor, "WI-3", project_id="PRJ-A", ttl_seconds=300,
            max_candidates=None, idempotency_key="bg-claim")
        self.assertEqual(
            claimed["claimed"]["entry"]["task_id"], "TSK-BG")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT starvation_promoted FROM worker_pool_queue "
                    "WHERE id='Q-BG'"), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT priority_band FROM worker_pool_queue "
                    "WHERE id='Q-BG'"), "background")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM worker_pool_queue WHERE id='Q-URG'"),
            "queued")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM worker_pool_queue WHERE id='Q-NRM'"),
            "queued")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_leases WHERE lease_id='L-URG'"),
            "active")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM tasks WHERE id='TSK-URG'"),
            "running")
        lease_id = claimed["claimed"]["lease"]["lease_id"]
        self.service.revoke_lease(
            self.governor, lease_id, reason="worker_offline",
            idempotency_key="bg-revoke")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT starvation_promoted FROM worker_pool_queue "
                    "WHERE id='Q-BG'"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT starvation_promoted FROM worker_pool_queue "
                    "WHERE task_id='TSK-BG' AND status='queued'"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT priority_band FROM worker_pool_queue "
                    "WHERE id='Q-BG'"), "background")

    # P5-DELEG-NEG-01 ---------------------------------------------------
    def test_deleg_neg_01_scope_exceeded(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self._spawn(requested_actions=["task.read", "admin.delete"])
        self.assertEqual(ctx.exception.code, "delegation_scope_exceeded")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(self._count("delegation_records"), 0)
        self.assertEqual(self._count("task_mandates"), 5)

    def test_deleg_neg_01_budget_and_risk_exceeded(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self._spawn(requested_budget={
                "max_concurrent_slots": 3, "max_calls": 5,
                "max_total_tokens": 5000, "max_cost_micros": 500})
        self.assertEqual(ctx.exception.code, "delegation_scope_exceeded")
        with self.assertRaises(DomainError) as risk:
            self._spawn(idempotency_key="dlg-risk", max_merge_risk="M3")
        self.assertEqual(risk.exception.code, "delegation_scope_exceeded")
        self.assertEqual(self._count("delegation_records"), 0)

    def test_deleg_neg_01_revoked_chain(self) -> None:
        self._exec(
            "UPDATE task_mandates SET status='revoked' WHERE id='TM-ROOT'")
        with self.assertRaises(DomainError) as ctx:
            self._spawn()
        self.assertEqual(ctx.exception.code, "mandate_revoked")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(self._count("delegation_records"), 0)

    def test_deleg_neg_01_depth_exceeded(self) -> None:
        first = self._spawn(max_depth=2)
        self._activate(first["child_instance"]["id"],
                       first["child_mandate"]["id"])
        second = self._autonomy().delegate_spawn(
            self.service, self.developer, first["child_instance"]["id"],
            **_spawn_kwargs(node_id="W-2", daemon_instance_id="WI-2",
                             idempotency_key="dlg-d2", max_depth=2))
        self._activate(second["child_instance"]["id"],
                       second["child_mandate"]["id"])
        with self.assertRaises(DomainError) as ctx:
            self._autonomy().delegate_spawn(
                self.service, self.developer, second["child_instance"]["id"],
                **_spawn_kwargs(node_id="W-2", daemon_instance_id="WI-2",
                                 idempotency_key="dlg-d3", max_depth=2))
        self.assertEqual(ctx.exception.code, "delegation_depth_exceeded")
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(self._count("delegation_records"), 2)

    # P5-DELEG-NEG-02 ---------------------------------------------------
    def test_deleg_neg_02_task_layer_concurrency(self) -> None:
        self._exec(
            "UPDATE agent_profiles SET max_concurrent_instances=1 "
            "WHERE id='PRF-PARENT'")
        self._spawn()
        with self.assertRaises(DomainError) as ctx:
            self._spawn(idempotency_key="dlg-t2")
        self.assertEqual(ctx.exception.code, "delegation_concurrency_exceeded")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(ctx.exception.details["layer"], "task")
        self.assertEqual(self._count("delegation_records"), 1)

    def test_deleg_neg_02_project_layer_concurrency(self) -> None:
        self._exec(
            "UPDATE budget_pools SET max_concurrent_slots=1 WHERE id='P-1'")
        with self.assertRaises(DomainError) as ctx:
            self._spawn()
        self.assertEqual(ctx.exception.code, "delegation_concurrency_exceeded")
        self.assertEqual(ctx.exception.details["layer"], "project")
        self.assertEqual(self._count("delegation_records"), 0)

    def test_deleg_neg_02_project_layer_unowned_policy_cap(self) -> None:
        self._exec(
            f"""
            INSERT INTO project_autonomous_policies
              (id, project_id, status, allowed_event_sources_json,
               allowed_actions_json, allowed_tools_json,
               allowed_executors_json, allowed_path_prefixes_json,
               max_difficulty, max_merge_risk, max_release_risk,
               max_concurrent_slots, max_calls, max_total_tokens,
               max_cost_micros, escalation_timeout_seconds,
               approved_by_human_id, created_at, updated_at, version)
            VALUES
              ('PAP-A', 'PRJ-A', 'active', '[]', '["task.read"]',
               '["read_file"]', '["local_deterministic"]', '[]', 'D2',
               'M1', 'R0', 1, 100, 100000, 10000, 900, 'AGT-GOV',
               '{_TS}', '{_TS}', 1);
            """)
        with self.assertRaises(DomainError) as ctx:
            self._spawn()
        self.assertEqual(ctx.exception.code, "delegation_concurrency_exceeded")
        self.assertEqual(ctx.exception.details["layer"], "project")
        self.assertEqual(ctx.exception.details["limit"], 1)
        self.assertEqual(self._count("delegation_records"), 0)
        self._exec(
            "UPDATE tasks SET current_owner_id='AGT-DEV' WHERE id='TSK-A1'")
        result = self._spawn(idempotency_key="dlg-owned")
        self.assertEqual(result["delegation"]["status"], "granted")
        self.assertEqual(self._count("delegation_records"), 1)

    def test_deleg_neg_02_node_layer_concurrency(self) -> None:
        self._exec(
            f"""
            UPDATE node_lifecycle_states SET hard_slot_limit=1
              WHERE node_id='W-2';
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               bound_task_id, bound_mandate_id, current_session_id,
               lifecycle_status, created_by, created_at, updated_at, version)
            VALUES
              ('AI-FILL', 'PRJ-A', 'PRF-CHILD', 'W-2', 'WI-2', 'TSK-BG',
               'TM-BG', 'SES-BG', 'running', 'AGT-DEV', '{_TS}', '{_TS}', 1);
            """)
        with self.assertRaises(DomainError) as ctx:
            self._spawn()
        self.assertEqual(ctx.exception.code, "delegation_concurrency_exceeded")
        self.assertEqual(ctx.exception.details["layer"], "node")
        self.assertEqual(self._count("delegation_records"), 0)

    # P5-DELEG-NEG-03 ---------------------------------------------------
    def test_deleg_neg_03_capability_missing_and_expired(self) -> None:
        baseline = {
            table: self._count(table)
            for table in (
                "delegation_records",
                "task_mandates",
                "agent_instances",
                "runtime_capability_admissions",
            )
        }
        self._exec("DELETE FROM capability_evidence_records WHERE id='CE-1'")
        with self.assertRaises(DomainError) as missing:
            self._spawn()
        self.assertEqual(missing.exception.code, "capability_evidence_missing")
        self.assertEqual(missing.exception.status_code, 403)
        for table, expected in baseline.items():
            self.assertEqual(self._count(table), expected, table)

        self._exec(
            f"""
            INSERT INTO capability_evidence_records
              (id, project_id, profile_id, capability_key, executor_kind,
               model_id, env_fingerprint, verified_tools_json,
               safety_test_passed, evidence_ref, evidence_sha256, status,
               verified_by, verified_at, expires_at, version)
            VALUES
              ('CE-2', 'PRJ-A', 'PRF-CHILD', 'code.edit',
               'local_deterministic', 'm1', 'env-1', '["read_file"]', 1,
               'evidence://p5s2/ce-2', '{_SHA}', 'verified', 'AGT-DEV',
               '2020-01-01T00:00:00+00:00', '2021-01-01T00:00:00+00:00', 1);
            """)
        with self.assertRaises(DomainError) as expired:
            self._spawn(idempotency_key="dlg-exp")
        self.assertEqual(
            expired.exception.code, "capability_evidence_revoked_or_expired")
        self.assertEqual(expired.exception.status_code, 403)
        for table, expected in baseline.items():
            self.assertEqual(self._count(table), expected, table)

    def test_deleg_neg_03_node_draining_offline_and_share_paused(self) -> None:
        self._exec(
            "UPDATE node_lifecycle_states SET lifecycle_state='draining' "
            "WHERE node_id='W-2'")
        with self.assertRaises(DomainError) as draining:
            self._spawn()
        self.assertEqual(draining.exception.code, "node_draining")
        self.assertEqual(draining.exception.status_code, 409)

        self._exec(
            "UPDATE node_lifecycle_states SET lifecycle_state='offline' "
            "WHERE node_id='W-2'")
        with self.assertRaises(DomainError) as offline:
            self._spawn(idempotency_key="dlg-off")
        self.assertEqual(offline.exception.code, "node_offline")

        self._exec(
            f"""
            UPDATE node_lifecycle_states SET lifecycle_state='online',
              share_paused=1, share_paused_by='AGT-DEV',
              share_paused_at='{_TS}' WHERE node_id='W-2';
            """)
        with self.assertRaises(DomainError) as paused:
            self._spawn(idempotency_key="dlg-paused")
        self.assertEqual(paused.exception.code, "node_share_paused")
        self.assertEqual(paused.exception.status_code, 409)
        self.assertEqual(self._count("delegation_records"), 0)

    # 节点共享与生命周期 ------------------------------------------------
    def test_pause_and_resume_node_share_owner_guard(self) -> None:
        paused = self._autonomy().pause_node_share(
            self.service, self.developer, "W-1",
            reason="maintenance", idempotency_key="ns-1")
        self.assertTrue(paused["share_paused"])
        self.assertFalse(paused["deduped"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT share_paused_by FROM node_lifecycle_states "
                    "WHERE node_id='W-1'"), "AGT-DEV")

        replay = self._autonomy().pause_node_share(
            self.service, self.developer, "W-1",
            reason="maintenance", idempotency_key="ns-1")
        self.assertTrue(replay["deduped"])
        self._assert_error(
            "idempotency_conflict", 409,
            lambda: self._autonomy().pause_node_share(
                self.service, self.developer, "W-1",
                reason="other", idempotency_key="ns-1"))

        self._assert_error(
            "node_owner_mismatch", 403,
            lambda: self._autonomy().pause_node_share(
                self.service, self.developer2, "W-1",
                reason="not owner", idempotency_key="ns-2"))
        self._assert_error(
            "forbidden", 403,
            lambda: self._autonomy().pause_node_share(
                self.service, self.agent, "W-1",
                reason="agent denied", idempotency_key="ns-3"))

        supreme = self._autonomy().resume_node_share(
            self.service, self.governor, "W-1",
            reason="owner override", idempotency_key="ns-4")
        self.assertFalse(supreme["share_paused"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT share_paused FROM node_lifecycle_states "
                    "WHERE node_id='W-1'"), 0)

    def test_drain_and_resume_node_rules(self) -> None:
        drained = self._autonomy().drain_node(
            self.service, self.developer, "W-2",
            reason="hardware refresh", drain_timeout_seconds=60,
            idempotency_key="dn-1")
        self.assertEqual(drained["lifecycle_state"], "draining")
        drain_audit = _rows(
            self.db_path,
            "SELECT created_at, payload_json FROM audit_events "
            "WHERE action='autonomy.node.drained' AND object_id='W-2'")[-1]
        drain_payload = json.loads(drain_audit[1])
        self.assertIn("drain_deadline_at", drain_payload)
        deadline_delta = (
            datetime.fromisoformat(drain_payload["drain_deadline_at"])
            - datetime.fromisoformat(drain_audit[0]))
        self.assertAlmostEqual(deadline_delta.total_seconds(), 60, delta=0.01)
        resumed = self._autonomy().resume_node(
            self.service, self.developer, "W-2",
            reason="refresh done", idempotency_key="dn-2")
        self.assertEqual(resumed["lifecycle_state"], "online")

        self._assert_error(
            "validation_error", 422,
            lambda: self._autonomy().resume_node(
                self.service, self.developer, "W-1",
                reason="not draining", idempotency_key="dn-3"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_state FROM node_lifecycle_states "
                    "WHERE node_id='W-1'"), "online")

        self._autonomy().drain_node(
            self.service, self.developer, "W-2",
            reason="again", drain_timeout_seconds=60,
            idempotency_key="dn-4")
        self._exec(
            f"""
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               bound_task_id, bound_mandate_id, lifecycle_status, stop_reason,
               created_by, created_at, updated_at, version)
            VALUES
              ('AI-DRAIN', 'PRJ-A', 'PRF-CHILD', 'W-2', 'WI-2', 'TSK-BG',
               'TM-BG', 'paused', 'draining', 'AGT-DEV', '{_TS}', '{_TS}', 1);
            """)
        self._assert_error(
            "validation_error", 422,
            lambda: self._autonomy().resume_node(
                self.service, self.developer, "W-2",
                reason="active draining instance", idempotency_key="dn-5"))

    def test_get_node_lifecycle_read(self) -> None:
        view = self._autonomy().get_node_lifecycle(
            self.service, self.worker, "W-1")
        self.assertEqual(view["node_id"], "W-1")
        self.assertEqual(view["lifecycle_state"], "online")
        self.assertFalse(view["share_paused"])
        self.assertEqual(view["hard_slot_limit"], 4)
        self._assert_error(
            "node_not_found", 404,
            lambda: self._autonomy().get_node_lifecycle(
                self.service, self.worker, "W-MISSING"))

    def test_drain_agent_instance_revokes_lease(self) -> None:
        result = self._autonomy().drain_agent_instance(
            self.service, self.developer, "AI-PARENT",
            reason="scale in", idempotency_key="di-1")
        self.assertEqual(
            result["agent_instance"]["lifecycle_status"], "paused")
        self.assertEqual(
            result["agent_instance"]["stop_reason"], "scale in")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_leases "
                    "WHERE lease_id='L-PAR'"), "revoked")
        self._assert_error(
            "agent_instance_stale", 409,
            lambda: self._autonomy().drain_agent_instance(
                self.service, self.developer, "AI-PARENT",
                reason="repeat", idempotency_key="di-2"))

    def test_drain_agent_instance_cancels_async_and_settles_budget(self) -> None:
        self._seed_drain_resources()
        result = self._autonomy().drain_agent_instance(
            self.service, self.developer, "AI-URG",
            reason="scale in", idempotency_key="di-async")
        self.assertEqual(sorted(result["cancelled_async_call_ids"]),
                         ["AC-PENDING", "AC-RUNNING"])
        settlement = result["resource_settlement"]
        self.assertEqual(settlement["released"], ["BR-UNCOMMITTED"])
        self.assertEqual(settlement["settled"], ["BR-ACTUAL"])
        self.assertEqual(settlement["conservative_held"], ["BR-UNKNOWN"])

        calls = {
            row[0]: row[1:]
            for row in _rows(
                self.db_path,
                "SELECT call_id, status, fencing_token, version, result_ref "
                "FROM async_tool_calls")
        }
        self.assertEqual(calls["AC-PENDING"], ("cancelled", 2, 2, None))
        self.assertEqual(calls["AC-RUNNING"], ("cancelled", 3, 4, None))

        expected_ledger = (0, 0, 0, 0, 2, 200, 20, 4, 400, 40)
        columns = (
            "active_slots_held, reserved_calls, reserved_tokens, "
            "reserved_cost_micros, settled_calls, settled_tokens, "
            "settled_cost_micros, conservative_held_calls, "
            "conservative_held_tokens, conservative_held_cost_micros")
        self.assertEqual(
            tuple(_rows(self.db_path,
                        f"SELECT {columns} FROM budget_pools WHERE id='P-1'")[0]),
            expected_ledger)
        self.assertEqual(
            tuple(_rows(self.db_path,
                        f"SELECT {columns} FROM task_budget_envelopes "
                        "WHERE id='E-URG'")[0]),
            expected_ledger)

        reservations = {
            row[0]: row[1:]
            for row in _rows(
                self.db_path,
                "SELECT id, status, active_slot_held, usage_kind, held_calls, "
                "held_tokens, held_cost_micros, settled_at "
                "FROM budget_reservations")
        }
        self.assertEqual(reservations["BR-UNCOMMITTED"][:4],
                         ("released", 0, "pending", 0))
        self.assertEqual(reservations["BR-ACTUAL"][:4],
                         ("settled", 0, "actual", 0))
        self.assertIsNotNone(reservations["BR-ACTUAL"][6])
        self.assertEqual(reservations["BR-UNKNOWN"][:4],
                         ("conservative_held", 0, "unknown", 4))
        self.assertEqual(reservations["BR-UNKNOWN"][3:6], (4, 400, 40))
        self.assertIsNone(reservations["BR-UNKNOWN"][6])

        audit_payload = json.loads(_rows(
            self.db_path,
            "SELECT payload_json FROM audit_events "
            "WHERE action='autonomy.instance.drained' AND object_id='AI-URG'"
        )[0][0])
        self.assertEqual(sorted(audit_payload["cancelled_async_call_ids"]),
                         ["AC-PENDING", "AC-RUNNING"])
        self.assertEqual(
            audit_payload["resource_settlement"]["conservative_held"],
            ["BR-UNKNOWN"])
        self.assertEqual(self._count("lease_handoffs"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_leases "
                    "WHERE lease_id='L-URG'"), "revoked")

        events = EventRuntimeService(self.database)
        self._assert_error(
            "async_tool_cancelled", 409,
            lambda: events.complete_async_tool_call(
                self.developer, "AC-PENDING", fencing_token=2,
                result_ref="result://late", result_sha256=_SHA,
                expected_version=2, idempotency_key="ac-complete"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls "
                    "WHERE call_id='AC-PENDING'"), "cancelled")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT version FROM async_tool_calls "
                    "WHERE call_id='AC-PENDING'"), 2)
        self.assertIsNone(
            _scalar(self.db_path,
                    "SELECT result_ref FROM async_tool_calls "
                    "WHERE call_id='AC-PENDING'"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM router_inbox "
                    "WHERE event_type='tool.result'"), 0)

    def test_cross_task_sibling_mandate_expired_zero_write(self) -> None:
        self._exec(
            f"""
            INSERT INTO task_mandates
              (id, project_id, task_id, revision_id, parent_mandate_id,
               root_mandate_id, granted_by_actor_id, human_grantor_id,
               target_profile_id, allowed_actions_json, allowed_tools_json,
               allowed_executors_json, allowed_path_prefixes_json,
               max_merge_risk, max_release_risk, budget_envelope_json, status,
               expires_at, created_at, updated_at)
            VALUES
              ('TM-SIB', 'PRJ-A', 'TSK-BG', 'REV-BG', 'TM-ROOT', 'TM-ROOT',
               'AGT-GOV', 'AGT-GOV', NULL, '["task.read","code.write"]',
               '["read_file"]', '["local_deterministic"]',
               '["control_plane/"]', 'M2', 'R1', '{{}}', 'active',
               '2021-01-01T00:00:00+00:00', '{_TS}', '{_TS}');
            """)
        baseline = {
            table: self._count(table)
            for table in (
                "delegation_records",
                "task_mandates",
                "agent_instances",
                "runtime_capability_admissions",
            )
        }
        with self.assertRaises(DomainError) as ctx:
            self._spawn(task_id="TSK-BG", revision_id="REV-BG",
                        idempotency_key="dlg-sib")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.code, "mandate_revoked")
        for table, expected in baseline.items():
            self.assertEqual(self._count(table), expected, table)

    def test_spawn_agent_instance_respects_node_lifecycle(self) -> None:
        base = self._count("agent_instances")

        def spawn(node: str, daemon: str, key: str):
            return self.service.spawn_agent_instance(
                self.developer, "PRJ-A", profile_id="PRF-CHILD",
                node_id=node, daemon_instance_id=daemon,
                bound_task_id="TSK-A1", bound_mandate_id="TM-ROOT",
                idempotency_key=key)

        self._exec(
            "UPDATE node_lifecycle_states SET lifecycle_state='draining' "
            "WHERE node_id='W-2'")
        self._assert_error(
            "node_draining", 409,
            lambda: spawn("W-2", "WI-2", "spawn-draining"))
        self._exec(
            "UPDATE node_lifecycle_states SET lifecycle_state='offline' "
            "WHERE node_id='W-2'")
        self._assert_error(
            "node_offline", 409,
            lambda: spawn("W-2", "WI-2", "spawn-offline"))
        self._exec(
            f"""
            UPDATE node_lifecycle_states SET lifecycle_state='online',
              share_paused=1, share_paused_by='AGT-DEV',
              share_paused_at='{_TS}' WHERE node_id='W-2';
            """)
        self._assert_error(
            "node_share_paused", 409,
            lambda: spawn("W-2", "WI-2", "spawn-paused"))
        self.assertEqual(self._count("agent_instances"), base)
        self._exec(
            "DELETE FROM node_lifecycle_states WHERE node_id='W-3'")
        created = spawn("W-3", "WI-3", "spawn-no-lifecycle-row")
        self.assertEqual(created["agent_instance"]["node_id"], "W-3")
        self.assertEqual(self._count("agent_instances"), base + 1)

    def test_stale_fencing_token_and_version_zero_dirty_write(self) -> None:
        self._exec(
            f"""
            INSERT INTO execution_attempts
              (id, task_id, revision_id, worker_id, agent_id, lease_id,
               worker_instance_id, lease_epoch, fencing_token, agent_instance_id,
               session_id, status, attempt_no, started_at, evidence_json,
               idempotency_key, created_at)
            VALUES
              ('AT-OLD', 'TSK-URG', 'REV-URG', 'W-1', 'AGT-WRK', 'L-OLD',
               'WI-1', 3, 3, 'AI-URG', 'SES-URG', 'failed', 3, '{self.live}',
               '{{}}', 'at-old', '{self.live}');
            INSERT INTO execution_leases
              (lease_id, task_id, revision_id, attempt_id, worker_id,
               worker_instance_id, agent_instance_id, session_id, mandate_id,
               epoch, fencing_token, status, acquired_at, expires_at,
               created_by, version)
            VALUES
              ('L-OLD', 'TSK-URG', 'REV-URG', 'AT-OLD', 'W-1', 'WI-1',
               'AI-URG', 'SES-URG', 'TM-URG', 3, 3, 'revoked',
               '{self.live}', '{self.expires}', 'AGT-WRK', 1);
            """)
        self._assert_error(
            "stale_fencing_token", 409,
            lambda: self.service.transition_attempt(
                self.governor, "AT-URG", expected_status="running",
                status="succeeded", evidence={}, lease_id="L-URG",
                lease_epoch=1, idempotency_key="old-fence-attempt"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_leases WHERE lease_id='L-URG'"),
            "active")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT version FROM execution_leases WHERE lease_id='L-URG'"),
            1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_attempts WHERE id='AT-URG'"),
            "running")
        self._assert_error(
            "version_conflict", 409,
            lambda: self.service.transition_agent_instance(
                self.governor, "AI-PARENT", target_status="paused",
                expected_version=0, idempotency_key="old-instance-version"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT version FROM agent_instances WHERE id='AI-PARENT'"),
            1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM agent_instances "
                    "WHERE id='AI-PARENT'"), "running")
        self._assert_error(
            "stale_epoch", 409,
            lambda: self.service.release_lease(
                self.governor, "L-URG", epoch=99,
                idempotency_key="old-fence"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM execution_leases WHERE lease_id='L-URG'"),
            "active")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT version FROM execution_leases WHERE lease_id='L-URG'"),
            1)
        self._autonomy().drain_agent_instance(
            self.service, self.developer, "AI-URG", reason="stale check",
            idempotency_key="stale-drain-1")
        version_after = _scalar(
            self.db_path,
            "SELECT version FROM agent_instances WHERE id='AI-URG'")
        self._assert_error(
            "agent_instance_stale", 409,
            lambda: self._autonomy().drain_agent_instance(
                self.service, self.developer, "AI-URG",
                reason="repeat", idempotency_key="stale-drain-2"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT version FROM agent_instances WHERE id='AI-URG'"),
            version_after)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM agent_instances "
                    "WHERE id='AI-URG'"), "paused")

    # restricted_test 隐藏 ----------------------------------------------
    def test_worker_cannot_read_restricted_delegation(self) -> None:
        result = self._spawn()
        delegation_id = result["delegation"]["delegation_id"]
        self.assertEqual(
            self._autonomy().get_delegation(
                self.service, self.developer, delegation_id)["delegation_id"],
            delegation_id)
        self._assert_error(
            "delegation_not_found", 404,
            lambda: self._autonomy().get_delegation(
                self.service, self.worker, delegation_id))
        self.assertEqual(
            self._autonomy().list_delegations(
                self.service, self.worker, "PRJ-A")["items"], [])
        self.assertEqual(
            len(self._autonomy().list_delegations(
                self.service, self.developer, "PRJ-A")["items"]), 1)

    def test_worker_cannot_read_session_bound_restricted_delegation(self) -> None:
        self._exec(
            f"""
            INSERT INTO delegation_records
              (delegation_id, project_id, task_id, revision_id,
               parent_instance_id, child_instance_id, parent_mandate_id,
               child_mandate_id, depth, status, decision_code,
               decision_sha256, requested_budget_json, granted_budget_json,
               idempotency_key, created_by, created_at, version)
            VALUES
              ('DLG-S', 'PRJ-A', 'TSK-BG', 'REV-BG', 'AI-BG', 'AI-BG',
               'TM-BG', 'TM-BG', 1, 'granted', NULL, '{_SHA}', '{{}}',
               '{{}}', 'dlg-s-seed', 'AGT-DEV', '{_TS}', 1);
            INSERT INTO memory_artifacts
              (artifact_id, project_id, task_id, session_id, artifact_kind,
               storage_mode, storage_ref, storage_sha256, raw_preserved,
               byte_size, measurement_kind, visibility_scope, retention_class,
               credential_scan, idempotency_key, created_by, created_at,
               version)
            VALUES
              ('MA-S2', 'PRJ-A', NULL, 'SES-BG', 'raw', 'inline',
               'artifact://s2', '{_SHA}', 1, 4, 'actual', 'restricted_test',
               'session', 'clean', 'ma-s2', 'AGT-DEV', '{_TS}', 1);
            """)
        self._assert_error(
            "delegation_not_found", 404,
            lambda: self._autonomy().get_delegation(
                self.service, self.worker, "DLG-S"))
        items = self._autonomy().list_delegations(
            self.service, self.worker, "PRJ-A")["items"]
        self.assertNotIn("DLG-S", [item["delegation_id"] for item in items])
        self.assertEqual(
            self._autonomy().get_delegation(
                self.service, self.developer, "DLG-S")["delegation_id"],
            "DLG-S")

    def test_worker_cannot_read_handoff_bound_restricted_delegation(self) -> None:
        self._exec(
            f"""
            INSERT INTO memory_artifacts
              (artifact_id, project_id, task_id, session_id, artifact_kind,
               storage_mode, storage_ref, storage_sha256, raw_preserved,
               byte_size, measurement_kind, visibility_scope, retention_class,
               credential_scan, idempotency_key, created_by, created_at,
               version)
            VALUES
              ('ART-H', 'PRJ-A', NULL, NULL, 'raw', 'inline',
               'artifact://h', '{_SHA}', 1, 4, 'actual', 'restricted_test',
               'session', 'clean', 'art-h', 'AGT-DEV', '{_TS}', 1);
            INSERT INTO session_handoff_packets
              (handoff_id, project_id, task_id, revision_id, mandate_id,
               previous_session_id, new_session_id, old_lease_end_proof,
               goal_acceptance_ref, git_sha, changed_refs_json,
               evidence_refs_json, unfinished_json, environment_json,
               knowledge_refs_json, spill_refs_json,
               pending_external_side_effects_json, credential_scan,
               recovery_status, idempotency_key, created_by, created_at,
               updated_at, version)
            VALUES
              ('HOP-U', 'PRJ-A', 'TSK-URG', 'REV-URG', 'TM-URG', 'SES-URG',
               'SES-BG', '{{"lease_id":null,"status":"absent"}}', 'goal://u',
               'gitsha-u', '[]', '[]', '[]', '{{}}', '[]',
               '["ART-H"]', '[]', 'clean', 'pending', 'hop-u-seed',
               'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO delegation_records
              (delegation_id, project_id, task_id, revision_id,
               parent_instance_id, child_instance_id, parent_mandate_id,
               child_mandate_id, depth, status, decision_code,
               decision_sha256, requested_budget_json, granted_budget_json,
               idempotency_key, created_by, created_at, version)
            VALUES
              ('DLG-H', 'PRJ-A', 'TSK-URG', 'REV-URG', 'AI-URG', 'AI-URG',
               'TM-URG', 'TM-URG', 1, 'granted', NULL, '{_SHA}', '{{}}',
               '{{}}', 'dlg-h-seed', 'AGT-DEV', '{_TS}', 1);
            """)
        self._assert_error(
            "delegation_not_found", 404,
            lambda: self._autonomy().get_delegation(
                self.service, self.worker, "DLG-H"))
        items = self._autonomy().list_delegations(
            self.service, self.worker, "PRJ-A")["items"]
        self.assertNotIn("DLG-H", [item["delegation_id"] for item in items])
        self.assertEqual(
            self._autonomy().get_delegation(
                self.service, self.developer, "DLG-H")["delegation_id"],
            "DLG-H")

    def test_get_delegation_cross_project_not_found(self) -> None:
        self._exec(
            f"""
            INSERT INTO delegation_records
              (delegation_id, project_id, task_id, revision_id,
               parent_instance_id, child_instance_id, parent_mandate_id,
               child_mandate_id, depth, status, decision_code,
               decision_sha256, requested_budget_json, granted_budget_json,
               idempotency_key, created_by, created_at, version)
            VALUES
              ('DLG-B', 'PRJ-B', 'TSK-B', 'REV-B', 'AI-B', 'AI-B', 'TM-B',
               'TM-B', 1, 'granted', NULL, '{_SHA}', '{{}}', '{{}}',
               'dlg-b-seed', 'AGT-DEV', '{_TS}', 1);
            """)
        self._assert_error(
            "delegation_not_found", 404,
            lambda: self._autonomy().get_delegation(
                self.service, self.developer, "DLG-B"))
        self._assert_error(
            "delegation_not_found", 404,
            lambda: self._autonomy().get_delegation(
                self.service, self.tester, "DLG-B"))
        self.assertEqual(
            self._autonomy().get_delegation(
                self.service, self.governor, "DLG-B")["delegation_id"],
            "DLG-B")

    # §6.6 固定顺序与幂等 ----------------------------------------------
    def test_fixed_order_precheck_and_form_before_existence(self) -> None:
        self._assert_error(
            "forbidden", 403,
            lambda: self._autonomy().delegate_spawn(
                self.service, self.worker, "AI-MISSING",
                **_spawn_kwargs()))
        self._assert_error(
            "idempotency_key_required", 422,
            lambda: self._autonomy().delegate_spawn(
                self.service, self.developer, "AI-MISSING",
                **_spawn_kwargs(idempotency_key="")))
        self._assert_error(
            "validation_error", 422,
            lambda: self._spawn(max_depth=9))
        self.assertEqual(self._count("delegation_records"), 0)

    def test_idempotent_replay_same_and_conflict(self) -> None:
        first = self._spawn(idempotency_key="dlg-idem")
        self.assertFalse(first["deduped"])
        replay = self._spawn(idempotency_key="dlg-idem")
        self.assertTrue(replay["deduped"])
        self.assertEqual(
            replay["delegation"]["delegation_id"],
            first["delegation"]["delegation_id"])
        self.assertEqual(self._count("delegation_records"), 1)
        self._assert_error(
            "idempotency_conflict", 409,
            lambda: self._spawn(idempotency_key="dlg-idem", node_id="W-1",
                                 daemon_instance_id="WI-1"))

    def test_parent_inactive(self) -> None:
        self._exec(
            "UPDATE agent_instances SET lifecycle_status='stopped' "
            "WHERE id='AI-PARENT'")
        self._assert_error(
            "delegation_parent_inactive", 409, lambda: self._spawn())
        self.assertEqual(self._count("delegation_records"), 0)

    # HTTP 9 路由 -------------------------------------------------------
    def test_http_routes_deleg(self) -> None:
        from control_plane.api import create_app
        from tests.stage1.asgi_client import SyncASGIClient

        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        dev = {"Authorization": f"Bearer {_TOKENS['dev']}"}
        body = _spawn_kwargs(idempotency_key="http-dlg")
        try:
            created = client.post(
                "/api/v1/instances/AI-PARENT/delegations", json=body,
                headers=dev)
            self.assertEqual(created.status_code, 200, created.text)
            delegation_id = created.json()["delegation"]["delegation_id"]

            listed = client.get(
                "/api/v1/projects/PRJ-A/delegations", headers=dev)
            self.assertEqual(listed.status_code, 200, listed.text)
            self.assertEqual(listed.json()["count"], 1)

            detail = client.get(
                f"/api/v1/delegations/{delegation_id}", headers=dev)
            self.assertEqual(detail.status_code, 200, detail.text)

            paused = client.post(
                "/api/v1/nodes/W-1/share/pause",
                json={"reason": "http pause", "idempotency_key": "http-ns-1"},
                headers=dev)
            self.assertEqual(paused.status_code, 200, paused.text)
            self.assertTrue(paused.json()["share_paused"])

            resumed = client.post(
                "/api/v1/nodes/W-1/share/resume",
                json={"reason": "http resume", "idempotency_key": "http-ns-2"},
                headers=dev)
            self.assertEqual(resumed.status_code, 200, resumed.text)
            self.assertFalse(resumed.json()["share_paused"])

            drained = client.post(
                "/api/v1/nodes/W-2/drain",
                json={"reason": "http drain", "drain_timeout_seconds": 60,
                      "idempotency_key": "http-dn-1"}, headers=dev)
            self.assertEqual(drained.status_code, 200, drained.text)
            self.assertEqual(
                drained.json()["lifecycle_state"], "draining")

            self._exec(
                "UPDATE agent_instances SET lifecycle_status='stopped' "
                "WHERE node_id='W-2'")
            node_resumed = client.post(
                "/api/v1/nodes/W-2/resume",
                json={"reason": "http node resume",
                      "idempotency_key": "http-dn-2"}, headers=dev)
            self.assertEqual(node_resumed.status_code, 200, node_resumed.text)
            self.assertEqual(
                node_resumed.json()["lifecycle_state"], "online")

            lifecycle = client.get(
                "/api/v1/nodes/W-1/lifecycle", headers=dev)
            self.assertEqual(lifecycle.status_code, 200, lifecycle.text)
            self.assertEqual(lifecycle.json()["node_id"], "W-1")

            instance_drained = client.post(
                "/api/v1/instances/AI-URG/drain",
                json={"reason": "http instance drain",
                      "idempotency_key": "http-di-1"}, headers=dev)
            self.assertEqual(instance_drained.status_code, 200,
                             instance_drained.text)
            self.assertEqual(
                instance_drained.json()["agent_instance"]["lifecycle_status"],
                "paused")
        finally:
            app.state.database.dispose()


if __name__ == "__main__":
    unittest.main()
