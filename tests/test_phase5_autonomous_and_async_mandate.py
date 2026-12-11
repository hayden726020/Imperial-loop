"""P5-S3（P5-AUTO）严格 TDD：主动事件立案、无主超时扫描与异步 Mandate 收口。

覆盖 §7.3 `P5-AUTO-POS-01/02`、`P5-AUTO-NEG-01/02`、`P5-ASYNC-MANDATE-01/02`、
两条 HTTP 路由、RBAC 403、同键异载荷 409、重复事件幂等、三分类结算与
`takeover` 认领、`recover_session` 失效 Mandate 403 零脏写与锁外
`async.mandate.rejected`、`cancel_async_tool_call` 放行、无绑定调用放行。
全部使用临时库隔离，零仓库写入。
"""
from __future__ import annotations

import hashlib
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from control_plane.api import create_app
from control_plane.db import Database
from control_plane.events import EventRuntimeService
from control_plane.service import ActorContext, DomainError, LedgerService
from tests.stage1.asgi_client import SyncASGIClient

_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_TS = "2026-12-10T00:00:00+00:00"
_TOKENS = {
    "gov": "p5s3-gov-token",
    "dev": "p5s3-dev-token",
    "agt": "p5s3-agt-token",
    "wrk": "p5s3-wrk-token",
    "tst": "p5s3-tst-token",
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


def _body(**overrides) -> dict:
    body = {
        "title": "Autonomous fix",
        "goal": "Fix the failing build",
        "priority_band": "background",
        "difficulty": "D1",
        "target_profile_id": "PRF-CODER",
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
        "acceptance_criteria": ["build passes"],
        "constraints": ["no new sql"],
        "idempotency_key": "auto-1",
    }
    body.update(overrides)
    return body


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
               current_revision_no, created_by, current_owner_id, origin_type,
               owner_version, created_at, updated_at, version)
            VALUES
              ('TSK-A1', 'PRJ-A', 'A1', 'A1', 'normal', 'easy', 'ready',
               'pending', 'REV-A1', 1, 'AGT-DEV', NULL, 'human', 1,
               '{_TS}', '{_TS}', 1),
              ('TSK-OWNED', 'PRJ-A', 'O', 'O', 'normal', 'easy', 'ready',
               'pending', 'REV-OWNED', 1, 'AGT-DEV', 'AGT-DEV', 'human', 1,
               '{_TS}', '{_TS}', 1),
              ('TSK-REV', 'PRJ-A', 'R', 'R', 'normal', 'easy', 'ready',
               'pending', 'REV-REV', 1, 'AGT-DEV', NULL, 'human', 1,
               '{_TS}', '{_TS}', 1),
              ('TSK-EXP', 'PRJ-A', 'E', 'E', 'normal', 'easy', 'ready',
               'pending', 'REV-EXP', 1, 'AGT-DEV', NULL, 'human', 1,
               '{_TS}', '{_TS}', 1),
              ('TSK-B', 'PRJ-B', 'B', 'B', 'normal', 'easy', 'ready',
               'pending', 'REV-B', 1, 'AGT-DEV', NULL, 'human', 1,
               '{_TS}', '{_TS}', 1);
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by, created_at,
               content_hash)
            VALUES
              ('REV-A1', 'TSK-A1', 1, 'A1', 'A1', 'AGT-DEV', '{_TS}', '{'a' * 64}'),
              ('REV-OWNED', 'TSK-OWNED', 1, 'O', 'O', 'AGT-DEV', '{_TS}', '{'b' * 64}'),
              ('REV-REV', 'TSK-REV', 1, 'R', 'R', 'AGT-DEV', '{_TS}', '{'c' * 64}'),
              ('REV-EXP', 'TSK-EXP', 1, 'E', 'E', 'AGT-DEV', '{_TS}', '{'d' * 64}'),
              ('REV-B', 'TSK-B', 1, 'B', 'B', 'AGT-DEV', '{_TS}', '{'e' * 64}');
            INSERT INTO task_mandates
              (id, project_id, task_id, revision_id, parent_mandate_id,
               root_mandate_id, granted_by_actor_id, human_grantor_id,
               target_profile_id, allowed_actions_json, allowed_tools_json,
               allowed_executors_json, allowed_path_prefixes_json,
               max_merge_risk, max_release_risk, budget_envelope_json, status,
               mandate_version, expires_at, created_at, updated_at)
            VALUES
              ('TM-A1', 'PRJ-A', 'TSK-A1', 'REV-A1', NULL, 'TM-A1', 'AGT-GOV',
               'AGT-GOV', 'PRF-CODER', '["task.read","code.write"]',
               '["read_file"]', '["local_deterministic"]', '["control_plane/"]',
               'M1', 'R0',
               '{{"max_concurrent_slots":2,"max_calls":100,"max_total_tokens":100000,"max_cost_micros":10000}}',
               'active', 1, NULL, '{_TS}', '{_TS}'),
              ('TM-OWNED', 'PRJ-A', 'TSK-OWNED', 'REV-OWNED', NULL, 'TM-OWNED',
               'AGT-GOV', 'AGT-GOV', 'PRF-CODER', '["task.read"]', '[]', '[]',
               '[]', 'M1', 'R0', '{{}}', 'active', 1, NULL, '{_TS}', '{_TS}'),
              ('TM-REV', 'PRJ-A', 'TSK-REV', 'REV-REV', NULL, 'TM-REV', 'AGT-GOV',
               'AGT-GOV', 'PRF-CODER', '["task.read"]', '[]', '[]', '[]',
               'M1', 'R0', '{{}}', 'revoked', 1, NULL, '{_TS}', '{_TS}'),
              ('TM-EXP', 'PRJ-A', 'TSK-EXP', 'REV-EXP', NULL, 'TM-EXP', 'AGT-GOV',
               'AGT-GOV', 'PRF-CODER', '["task.read"]', '[]', '[]', '[]',
               'M1', 'R0', '{{}}', 'active', 1,
               '2021-01-01T00:00:00+00:00', '{_TS}', '{_TS}'),
              ('TM-B', 'PRJ-B', 'TSK-B', 'REV-B', NULL, 'TM-B', 'AGT-GOV',
               'AGT-GOV', 'PRF-B', '["task.read"]', '[]', '[]', '[]',
               'M1', 'R0', '{{}}', 'active', 1, NULL, '{_TS}', '{_TS}');
            INSERT INTO agent_profiles
              (id, project_id, profile_key, display_name, role_kind,
               allowed_actions_json, allowed_tools_json,
               allowed_executors_json, allowed_path_prefixes_json,
               max_concurrent_instances, created_by, created_at, updated_at,
               version)
            VALUES
              ('PRF-CODER', 'PRJ-A', 'coder-1', 'Coder', 'coder',
               '["task.read","code.write"]', '["read_file"]',
               '["local_deterministic"]', '["control_plane/"]', 3,
               'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('PRF-B', 'PRJ-B', 'coder-b', 'CoderB', 'coder',
               '["task.read"]', '[]', '[]', '[]', 2, 'AGT-DEV',
               '{_TS}', '{_TS}', 1);
            INSERT INTO workers
              (id, name, status, capabilities_json, resource_limits_json,
               owner_actor_id, registered_at, last_seen_at, version)
            VALUES
              ('W-1', 'Worker 1', 'online', '[]',
               '{{"cpu_percent":100,"memory_mb":1024,"disk_mb":4096,"slots":4}}',
               'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO worker_instances
              (instance_id, worker_id, boot_id, status, capabilities_json,
               resource_limits_json, last_metrics_json, started_at,
               last_heartbeat_at, version)
            VALUES
              ('WI-1', 'W-1', 'boot-1', 'online', '[]', '{{"slots":4}}',
               '{{"host_cpu_percent":10,"memory_mb":128,"disk_mb":128}}',
               '{_TS}', '{_TS}', 1);
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               parent_instance_id, bound_task_id, bound_mandate_id,
               current_session_id, lifecycle_status, created_by, created_at,
               updated_at, version)
            VALUES
              ('AI-1', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', NULL, 'TSK-A1',
               'TM-A1', 'SES-A1', 'running', 'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('AI-REV', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', NULL, 'TSK-REV',
               'TM-REV', 'SES-REV', 'idle', 'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('AI-EXP', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', NULL, 'TSK-EXP',
               'TM-EXP', 'SES-EXP', 'idle', 'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('AI-REV2', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', NULL, 'TSK-REV',
               'TM-REV', 'SES-REV2', 'idle', 'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('AI-OK2', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', NULL, 'TSK-A1',
               'TM-A1', 'SES-A1B', 'idle', 'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('AI-B', 'PRJ-B', 'PRF-B', 'W-1', 'WI-1', NULL, 'TSK-B', 'TM-B',
               'SES-B', 'idle', 'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, task_id,
               mandate_id, seq_no, executor_kind, status,
               evidence_summary_json, opened_at, version)
            VALUES
              ('SES-A1', 'PRJ-A', 'AI-1', 'PRF-CODER', 'TSK-A1', 'TM-A1', 1,
               'local_deterministic', 'active', '{{}}', '{_TS}', 1),
              ('SES-REV', 'PRJ-A', 'AI-REV', 'PRF-CODER', 'TSK-REV', 'TM-REV', 1,
               'local_deterministic', 'active', '{{}}', '{_TS}', 1),
              ('SES-EXP', 'PRJ-A', 'AI-EXP', 'PRF-CODER', 'TSK-EXP', 'TM-EXP', 1,
               'local_deterministic', 'active', '{{}}', '{_TS}', 1),
              ('SES-REV2', 'PRJ-A', 'AI-REV2', 'PRF-CODER', 'TSK-REV', 'TM-REV',
               1, 'local_deterministic', 'active', '{{}}', '{_TS}', 1),
              ('SES-A1B', 'PRJ-A', 'AI-OK2', 'PRF-CODER', 'TSK-A1', 'TM-A1', 1,
               'local_deterministic', 'active', '{{}}', '{_TS}', 1),
              ('SES-B', 'PRJ-B', 'AI-B', 'PRF-B', 'TSK-B', 'TM-B', 1,
               'local_deterministic', 'active', '{{}}', '{_TS}', 1);
            INSERT INTO project_autonomous_policies
              (id, project_id, status, allowed_event_sources_json,
               allowed_actions_json, allowed_tools_json,
               allowed_executors_json, allowed_path_prefixes_json,
               max_difficulty, max_merge_risk, max_release_risk,
               max_concurrent_slots, max_calls, max_total_tokens,
               max_cost_micros, escalation_timeout_seconds,
               approved_by_human_id, created_at, updated_at, version)
            VALUES
              ('PAP-A', 'PRJ-A', 'active', '["control"]',
               '["task.read","code.write"]', '["read_file"]',
               '["local_deterministic"]', '["control_plane/"]', 'D2', 'M1',
               'R0', 2, 100, 100000, 10000, 1, 'AGT-GOV', '{_TS}', '{_TS}', 1);
            INSERT INTO budget_pools
              (id, project_id, pool_key, max_concurrent_slots, max_calls,
               max_total_tokens, max_cost_micros, enforce_token_cap,
               enforce_cost_cap, created_by, created_at, updated_at, version)
            VALUES
              ('P-1', 'PRJ-A', 'default', 8, 100, 100000, 10000, 1, 0,
               'AGT-DEV', '{_TS}', '{_TS}', 1),
              ('P-B', 'PRJ-B', 'default', 8, 100, 100000, 10000, 1, 0,
               'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO task_budget_envelopes
              (id, project_id, pool_id, task_id, mandate_id, parent_envelope_id,
               root_envelope_id, max_concurrent_slots, max_calls,
               max_total_tokens, max_cost_micros, created_at, updated_at,
               version)
            VALUES
              ('E-A1', 'PRJ-A', 'P-1', 'TSK-A1', 'TM-A1', NULL, 'E-A1', 2,
               100, 100000, 10000, '{_TS}', '{_TS}', 1),
              ('E-B', 'PRJ-B', 'P-B', 'TSK-B', 'TM-B', NULL, 'E-B', 2, 100,
               100000, 10000, '{_TS}', '{_TS}', 1);
            INSERT INTO worker_pool_queue
              (id, project_id, task_id, revision_id, revision_no, priority,
               priority_band, starvation_promoted, status, enqueued_at,
               created_by, version)
            VALUES
              ('Q-A1', 'PRJ-A', 'TSK-A1', 'REV-A1', 1, 'P2', 'normal', 0,
               'queued', '2026-12-10T00:00:00+00:00', 'AGT-DEV', 1);
            INSERT INTO execution_attempts
              (id, task_id, revision_id, worker_id, agent_id, lease_id,
               worker_instance_id, lease_epoch, fencing_token, agent_instance_id,
               session_id, status, attempt_no, started_at, evidence_json,
               idempotency_key, created_at)
            VALUES
              ('AT-A1', 'TSK-A1', 'REV-A1', 'W-1', 'AGT-WRK', 'L-A1', 'WI-1',
               1, 1, 'AI-1', 'SES-A1', 'running', 1, '{_TS}', '{{}}',
               'at-a1', '{_TS}');
            INSERT INTO execution_leases
              (lease_id, task_id, revision_id, attempt_id, worker_id,
               worker_instance_id, agent_instance_id, session_id, mandate_id,
               epoch, fencing_token, status, acquired_at, expires_at,
               created_by, version)
            VALUES
              ('L-A1', 'TSK-A1', 'REV-A1', 'AT-A1', 'W-1', 'WI-1', 'AI-1',
               'SES-A1', 'TM-A1', 1, 1, 'active', '{_TS}',
               '2030-01-01T00:00:00+00:00', 'AGT-WRK', 1);
            INSERT INTO budget_reservations
              (id, project_id, pool_id, envelope_id, root_envelope_id, task_id,
               mandate_id, lease_id, attempt_id, agent_instance_id, session_id,
               executor_kind, bound_enforcement_mode, status,
               dispatch_committed, active_slot_held, usage_kind,
               overrun_recorded, reserved_slots, reserved_calls, reserved_tokens,
               reserved_cost_micros, actual_calls, actual_tokens,
               actual_cost_micros, held_calls, held_tokens, held_cost_micros,
               reserve_idempotency_key, created_at, updated_at, version)
            VALUES
              ('BR-UNCOMMITTED', 'PRJ-A', 'P-1', 'E-A1', 'E-A1', 'TSK-A1',
               'TM-A1', 'L-A1', 'AT-A1', 'AI-1', 'SES-A1',
               'local_deterministic', 'deterministic_local', 'reserved', 0,
               1, 'pending', 0, 1, 2, 100, 10, 0, 0, 0, 0, 0, 0, 'br-u',
               '{_TS}', '{_TS}', 1),
              ('BR-ACTUAL', 'PRJ-A', 'P-1', 'E-A1', 'E-A1', 'TSK-A1', 'TM-A1',
               'L-A1', 'AT-A1', 'AI-1', 'SES-A1', 'local_deterministic',
               'deterministic_local', 'reserved', 1, 1, 'actual', 0, 1, 3,
               300, 30, 2, 200, 20, 0, 0, 0, 'br-a', '{_TS}', '{_TS}', 1),
              ('BR-UNKNOWN', 'PRJ-A', 'P-1', 'E-A1', 'E-A1', 'TSK-A1', 'TM-A1',
               'L-A1', 'AT-A1', 'AI-1', 'SES-A1', 'local_deterministic',
               'deterministic_local', 'reserved', 1, 1, 'unknown', 0, 1, 4,
               400, 40, 0, 0, 0, 0, 0, 0, 'br-k', '{_TS}', '{_TS}', 1);
            UPDATE budget_pools SET active_slots_held=3, reserved_calls=9,
              reserved_tokens=800, reserved_cost_micros=80 WHERE id='P-1';
            UPDATE task_budget_envelopes SET active_slots_held=3,
              reserved_calls=9, reserved_tokens=800, reserved_cost_micros=80
              WHERE id='E-A1';
            INSERT INTO router_inbox
              (event_id, event_type, seq_id, sender_actor_id,
               permission_source, project_id, task_id, reference_refs_json,
               scope_key, visibility_scope, conversation_ref, idempotency_key,
               payload_ref, payload_sha256, status, fencing_token,
               attempt_count, created_at, updated_at, version)
            VALUES
              ('EV-OK', 'tool.requested', 1, 'AGT-DEV', 'developer', 'PRJ-A',
               NULL, '[]', 'scope-ok', 'project_internal', 'conv-ok', 'ev-ok',
               'payload://ok', '{_SHA}', 'pending', 0, 0, '{_TS}', '{_TS}', 1),
              ('EV-REV', 'tool.requested', 2, 'AGT-DEV', 'developer', 'PRJ-A',
               NULL, '[]', 'scope-rev', 'project_internal', 'conv-rev',
               'ev-rev', 'payload://rev', '{_SHA}', 'pending', 0, 0,
               '{_TS}', '{_TS}', 1),
              ('EV-EXP', 'tool.requested', 3, 'AGT-DEV', 'developer', 'PRJ-A',
               NULL, '[]', 'scope-exp', 'project_internal', 'conv-exp',
               'ev-exp', 'payload://exp', '{_SHA}', 'pending', 0, 0,
               '{_TS}', '{_TS}', 1),
              ('EV-UNB', 'tool.requested', 4, 'AGT-DEV', 'developer', 'PRJ-A',
               NULL, '[]', 'scope-unb', 'project_internal', 'conv-unb',
               'ev-unb', 'payload://unb', '{_SHA}', 'pending', 0, 0,
               '{_TS}', '{_TS}', 1),
              ('EV-CANCEL', 'tool.requested', 5, 'AGT-DEV', 'developer',
               'PRJ-A', NULL, '[]', 'scope-cancel', 'project_internal',
               'conv-cancel', 'ev-cancel', 'payload://cancel', '{_SHA}',
               'pending', 0, 0, '{_TS}', '{_TS}', 1),
              ('EV-WHITE', 'control', 6, 'AGT-DEV', 'developer', 'PRJ-A',
               NULL, '[]', 'scope-white', 'project_internal', 'conv-white',
               'ev-white', 'payload://white', '{_SHA}', 'pending', 0, 0,
               '{_TS}', '{_TS}', 1),
              ('EV-SUB', 'chat', 7, 'AGT-DEV', 'developer', 'PRJ-A', NULL,
               '[]', 'scope-sub', 'project_internal', 'conv-sub', 'ev-sub',
               'payload://sub', '{_SHA}', 'pending', 0, 0, '{_TS}', '{_TS}', 1),
              ('EV-BAD', 'chat', 8, 'AGT-DEV', 'developer', 'PRJ-A', NULL,
               '[]', 'scope-bad', 'project_internal', 'conv-bad', 'ev-bad',
               'payload://bad', '{_SHA}', 'pending', 0, 0, '{_TS}', '{_TS}', 1);
            INSERT INTO event_threads
              (thread_id, project_id, visibility_scope, thread_kind, thread_key,
               created_at, version)
            VALUES
              ('THR-SUB', 'PRJ-A', 'project_internal', 'channel', 'thr-sub',
               '{_TS}', 1);
            INSERT INTO event_thread_events
              (event_id, thread_id, project_id, visibility_scope, linked_at)
            VALUES
              ('EV-SUB', 'THR-SUB', 'PRJ-A', 'project_internal', '{_TS}');
            INSERT INTO event_subscriptions
              (subscription_id, thread_id, subscriber_actor_id, project_id,
               visibility_scope, mandate_id, status, created_by, created_at,
               updated_at, version)
            VALUES
              ('SUB-1', 'THR-SUB', 'AGT-DEV', 'PRJ-A', 'project_internal',
               'TM-A1', 'active', 'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO async_tool_calls
              (call_id, project_id, event_id, task_id, agent_instance_id,
               session_id, tool_name, status, request_ref, request_sha256,
               fencing_token, idempotency_key, created_at, updated_at, version)
            VALUES
              ('CALL-OK', 'PRJ-A', 'EV-OK', 'TSK-A1', 'AI-1', 'SES-A1',
               'read_file', 'pending', 'request://ok', '{_SHA}', 1, 'call-ok',
               '{_TS}', '{_TS}', 1),
              ('CALL-CANCEL', 'PRJ-A', 'EV-CANCEL', 'TSK-A1', 'AI-1', 'SES-A1',
               'read_file', 'pending', 'request://cancel', '{_SHA}', 1,
               'call-cancel', '{_TS}', '{_TS}', 1),
              ('CALL-REV', 'PRJ-A', 'EV-REV', 'TSK-REV', 'AI-REV', 'SES-REV',
               'read_file', 'pending', 'request://rev', '{_SHA}', 1, 'call-rev',
               '{_TS}', '{_TS}', 1),
              ('CALL-EXP', 'PRJ-A', 'EV-EXP', 'TSK-EXP', 'AI-EXP', 'SES-EXP',
               'read_file', 'pending', 'request://exp', '{_SHA}', 1, 'call-exp',
               '{_TS}', '{_TS}', 1),
              ('CALL-UNBOUND', 'PRJ-A', 'EV-UNB', NULL, NULL, NULL,
               'read_file', 'pending', 'request://unb', '{_SHA}', 1, 'call-unb',
               '{_TS}', '{_TS}', 1);
            INSERT INTO session_handoff_packets
              (handoff_id, project_id, task_id, revision_id, mandate_id,
               previous_session_id, new_session_id, old_lease_end_proof,
               goal_acceptance_ref, git_sha, recovery_status, idempotency_key,
               created_by, created_at, updated_at, version)
            VALUES
              ('HP-REV', 'PRJ-A', 'TSK-REV', 'REV-REV', 'TM-REV', 'SES-REV',
               'SES-REV2', '{{"lease_id":null,"status":"absent"}}',
               'goal://rev', 'deadbeef', 'pending', 'hp-rev', 'AGT-DEV',
               '{_TS}', '{_TS}', 1),
              ('HP-OK', 'PRJ-A', 'TSK-A1', 'REV-A1', 'TM-A1', 'SES-A1',
               'SES-A1B', '{{"lease_id":null,"status":"absent"}}',
               'goal://ok', 'deadbeef', 'pending', 'hp-ok', 'AGT-DEV',
               '{_TS}', '{_TS}', 1);
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty,
               lifecycle_status, execution_status, current_revision_id,
               current_revision_no, created_by, current_owner_id, origin_type,
               owner_version, created_at, updated_at, version)
            VALUES
              ('TSK-CHAIN', 'PRJ-A', 'C', 'C', 'normal', 'easy', 'ready',
               'pending', 'REV-CHAIN', 1, 'AGT-DEV', NULL, 'human', 1,
               '{_TS}', '{_TS}', 1);
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by, created_at,
               content_hash)
            VALUES
              ('REV-CHAIN', 'TSK-CHAIN', 1, 'C', 'C', 'AGT-DEV', '{_TS}',
               '{'f' * 64}');
            INSERT INTO task_mandates
              (id, project_id, task_id, revision_id, parent_mandate_id,
               root_mandate_id, granted_by_actor_id, human_grantor_id,
               target_profile_id, allowed_actions_json, allowed_tools_json,
               allowed_executors_json, allowed_path_prefixes_json,
               max_merge_risk, max_release_risk, budget_envelope_json, status,
               mandate_version, expires_at, created_at, updated_at)
            VALUES
              ('TM-ROOT', 'PRJ-A', 'TSK-CHAIN', 'REV-CHAIN', NULL, 'TM-ROOT',
               'AGT-GOV', 'AGT-GOV', 'PRF-CODER', '["task.read"]', '[]', '[]',
               '[]', 'M1', 'R0', '{{}}', 'active', 1, NULL, '{_TS}', '{_TS}'),
              ('TM-MID', 'PRJ-A', 'TSK-CHAIN', 'REV-CHAIN', 'TM-ROOT',
               'TM-ROOT', 'AGT-GOV', 'AGT-GOV', 'PRF-CODER', '["task.read"]',
               '[]', '[]', '[]', 'M1', 'R0', '{{}}', 'revoked', 1, NULL,
               '{_TS}', '{_TS}'),
              ('TM-CHILD', 'PRJ-A', 'TSK-CHAIN', 'REV-CHAIN', 'TM-MID',
               'TM-ROOT', 'AGT-GOV', 'AGT-GOV', 'PRF-CODER', '["task.read"]',
               '[]', '[]', '[]', 'M1', 'R0', '{{}}', 'active', 1, NULL,
               '{_TS}', '{_TS}');
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               parent_instance_id, bound_task_id, bound_mandate_id,
               current_session_id, lifecycle_status, created_by, created_at,
               updated_at, version)
            VALUES
              ('AI-CHAIN', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', NULL,
               'TSK-CHAIN', 'TM-CHILD', 'SES-CHAIN', 'idle', 'AGT-DEV',
               '{_TS}', '{_TS}', 1);
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, task_id,
               mandate_id, seq_no, executor_kind, status,
               evidence_summary_json, opened_at, version)
            VALUES
              ('SES-CHAIN', 'PRJ-A', 'AI-CHAIN', 'PRF-CODER', 'TSK-CHAIN',
               'TM-CHILD', 1, 'local_deterministic', 'active', '{{}}',
               '{_TS}', 1);
            INSERT INTO router_inbox
              (event_id, event_type, seq_id, sender_actor_id,
               permission_source, project_id, task_id, reference_refs_json,
               scope_key, visibility_scope, conversation_ref, idempotency_key,
               payload_ref, payload_sha256, status, fencing_token,
               attempt_count, created_at, updated_at, version)
            VALUES
              ('EV-CHAIN', 'tool.requested', 9, 'AGT-DEV', 'developer',
               'PRJ-A', NULL, '[]', 'scope-chain', 'project_internal',
               'conv-chain', 'ev-chain', 'payload://chain',
               '{_SHA}', 'pending', 0, 0, '{_TS}', '{_TS}', 1),
              ('EV-SUB-WRK', 'chat', 10, 'AGT-DEV', 'developer', 'PRJ-A',
               NULL, '[]', 'scope-sub-wrk', 'project_internal',
               'conv-sub-wrk', 'ev-sub-wrk', 'payload://sub-wrk',
               '{_SHA}', 'pending', 0, 0, '{_TS}', '{_TS}', 1),
              ('EV-SUB-AGT', 'chat', 11, 'AGT-DEV', 'developer', 'PRJ-A',
               NULL, '[]', 'scope-sub-agt', 'project_internal',
               'conv-sub-agt', 'ev-sub-agt', 'payload://sub-agt',
               '{_SHA}', 'pending', 0, 0, '{_TS}', '{_TS}', 1);
            INSERT INTO async_tool_calls
              (call_id, project_id, event_id, task_id, agent_instance_id,
               session_id, tool_name, status, request_ref, request_sha256,
               fencing_token, idempotency_key, created_at, updated_at, version)
            VALUES
              ('CALL-CHAIN', 'PRJ-A', 'EV-CHAIN', 'TSK-CHAIN', 'AI-CHAIN',
               'SES-CHAIN', 'read_file', 'pending', 'request://chain',
               '{_SHA}', 1, 'call-chain', '{_TS}', '{_TS}', 1);
            INSERT INTO session_handoff_packets
              (handoff_id, project_id, task_id, revision_id, mandate_id,
               previous_session_id, new_session_id, old_lease_end_proof,
               goal_acceptance_ref, git_sha, recovery_status, idempotency_key,
               created_by, created_at, updated_at, version)
            VALUES
              ('HP-CHAIN', 'PRJ-A', 'TSK-CHAIN', 'REV-CHAIN', 'TM-CHILD',
               'SES-A1', 'SES-CHAIN',
               '{{"lease_id":null,"status":"absent"}}',
               'goal://chain', 'deadbeef', 'pending', 'hp-chain', 'AGT-DEV',
               '{_TS}', '{_TS}', 1),
              ('HP-PKT', 'PRJ-A', 'TSK-A1', 'REV-A1', 'TM-REV', 'SES-A1',
               'SES-A1B', '{{"lease_id":null,"status":"absent"}}',
               'goal://pkt', 'deadbeef', 'pending', 'hp-pkt', 'AGT-DEV',
               '{_TS}', '{_TS}', 1);
            INSERT INTO router_inbox
              (event_id, event_type, seq_id, sender_actor_id,
               permission_source, project_id, task_id, reference_refs_json,
               scope_key, visibility_scope, conversation_ref, idempotency_key,
               payload_ref, payload_sha256, status, fencing_token,
               attempt_count, created_at, updated_at, version)
            VALUES
              ('EV-PRJ-B', 'control', 12, 'AGT-DEV', 'developer', 'PRJ-B',
               NULL, '[]', 'scope-prj-b', 'project_internal', 'conv-prj-b',
               'ev-prj-b', 'payload://prj-b', '{_SHA}', 'pending', 0, 0,
               '{_TS}', '{_TS}', 1),
              ('EV-NULLSES', 'tool.requested', 13, 'AGT-DEV', 'developer',
               'PRJ-A', NULL, '[]', 'scope-nullses', 'project_internal',
               'conv-nullses', 'ev-nullses', 'payload://nullses',
               '{_SHA}', 'pending', 0, 0, '{_TS}', '{_TS}', 1),
              ('EV-NULLINST', 'tool.requested', 14, 'AGT-DEV', 'developer',
               'PRJ-A', NULL, '[]', 'scope-nullinst', 'project_internal',
               'conv-nullinst', 'ev-nullinst', 'payload://nullinst',
               '{_SHA}', 'pending', 0, 0, '{_TS}', '{_TS}', 1);
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               parent_instance_id, bound_task_id, bound_mandate_id,
               current_session_id, lifecycle_status, created_by, created_at,
               updated_at, version)
            VALUES
              ('AI-NULLMAND', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', NULL,
               'TSK-A1', NULL, 'SES-NULL', 'idle', 'AGT-DEV',
               '{_TS}', '{_TS}', 1),
              ('AI-CLOSED', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', NULL,
               'TSK-REV', 'TM-REV', 'SES-CLOSED', 'idle', 'AGT-DEV',
               '{_TS}', '{_TS}', 1);
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, task_id,
               mandate_id, seq_no, executor_kind, status,
               evidence_summary_json, opened_at, version)
            VALUES
              ('SES-NULL', 'PRJ-A', 'AI-NULLMAND', 'PRF-CODER', 'TSK-REV',
               NULL, 1, 'local_deterministic', 'active', '{{}}',
               '{_TS}', 1),
              ('SES-CLOSED', 'PRJ-A', 'AI-CLOSED', 'PRF-CODER', 'TSK-REV',
               'TM-REV', 1, 'local_deterministic', 'closed', '{{}}',
               '{_TS}', 1);
            INSERT INTO async_tool_calls
              (call_id, project_id, event_id, task_id, agent_instance_id,
               session_id, tool_name, status, request_ref, request_sha256,
               fencing_token, idempotency_key, created_at, updated_at, version)
            VALUES
              ('CALL-NULLSES', 'PRJ-A', 'EV-NULLSES', NULL, NULL,
               'SES-NULL', 'read_file', 'pending', 'request://nullses',
               '{_SHA}', 1, 'call-nullses', '{_TS}', '{_TS}', 1),
              ('CALL-NULLINST', 'PRJ-A', 'EV-NULLINST', NULL, 'AI-NULLMAND',
               NULL, 'read_file', 'pending', 'request://nullinst',
               '{_SHA}', 1, 'call-nullinst', '{_TS}', '{_TS}', 1);
            INSERT INTO session_handoff_packets
              (handoff_id, project_id, task_id, revision_id, mandate_id,
               previous_session_id, new_session_id, old_lease_end_proof,
               goal_acceptance_ref, git_sha, recovery_status, idempotency_key,
               created_by, created_at, updated_at, version)
            VALUES
              ('HP-CLOSED', 'PRJ-A', 'TSK-REV', 'REV-REV', 'TM-REV',
               'SES-REV', 'SES-CLOSED',
               '{{"lease_id":null,"status":"absent"}}',
               'goal://closed', 'deadbeef', 'pending', 'hp-closed',
               'AGT-DEV', '{_TS}', '{_TS}', 1);
            INSERT INTO event_threads
              (thread_id, project_id, visibility_scope, thread_kind, thread_key,
               created_at, version)
            VALUES
              ('THR-WRK', 'PRJ-A', 'project_internal', 'channel', 'thr-wrk',
               '{_TS}', 1),
              ('THR-AGT', 'PRJ-A', 'project_internal', 'channel', 'thr-agt',
               '{_TS}', 1);
            INSERT INTO event_thread_events
              (event_id, thread_id, project_id, visibility_scope, linked_at)
            VALUES
              ('EV-SUB-WRK', 'THR-WRK', 'PRJ-A', 'project_internal', '{_TS}'),
              ('EV-SUB-AGT', 'THR-AGT', 'PRJ-A', 'project_internal', '{_TS}');
            INSERT INTO event_subscriptions
              (subscription_id, thread_id, subscriber_actor_id, project_id,
               visibility_scope, mandate_id, status, created_by, created_at,
               updated_at, version)
            VALUES
              ('SUB-WRK', 'THR-WRK', 'AGT-WRK', 'PRJ-A', 'project_internal',
               NULL, 'active', 'AGT-WRK', '{_TS}', '{_TS}', 1),
              ('SUB-AGT', 'THR-AGT', 'AGT-AGT', 'PRJ-A', 'project_internal',
               NULL, 'active', 'AGT-AGT', '{_TS}', '{_TS}', 1);
            """
        )
        conn.commit()
    finally:
        conn.close()


class Phase5AutonomousTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p5-s3-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "p5s3.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
        self.service = LedgerService(self.database)
        self.events = EventRuntimeService(self.database)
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
    def _autonomy():
        from control_plane import autonomy

        return autonomy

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

    def _count(self, table: str) -> int:
        return int(_scalar(self.db_path, f"SELECT COUNT(*) FROM {table}") or 0)

    def _create(self, event_id: str = "EV-WHITE", **overrides):
        return self._autonomy().create_autonomous_task_from_event(
            self.service, self.developer, event_id, **_body(**overrides))

    def _assert_error(self, code: str, status: int, fn) -> DomainError:
        with self.assertRaises(DomainError) as ctx:
            fn()
        self.assertEqual(ctx.exception.code, code)
        self.assertEqual(ctx.exception.status_code, status)
        return ctx.exception

    def _audit_count(self, action: str) -> int:
        return int(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM audit_events WHERE action=?",
                    (action,)) or 0)

    # P5-AUTO-POS-01 ------------------------------------------------
    def test_auto_pos_01_whitelisted_event_creates_unowned_task(self) -> None:
        baseline = self._count("tasks")
        envelope_baseline = self._count("task_budget_envelopes")
        created = self._create(event_id="EV-WHITE", idempotency_key="auto-1")
        self.assertFalse(created["deduped"])
        task = created["task"]
        self.assertEqual(task["origin_type"], "agent_event")
        self.assertEqual(task["origin_ref"], "EV-WHITE")
        self.assertIsNone(task["initiator_id"])
        self.assertIsNone(task["current_owner_id"])
        self.assertEqual(task["priority_band"], "background")
        mandate = created["mandate"]
        self.assertIsNone(mandate["parent_mandate_id"])
        self.assertEqual(mandate["human_grantor_id"], "AGT-GOV")
        self.assertEqual(mandate["allowed_actions"],
                         ["task.read", "code.write"])
        self.assertEqual(mandate["target_profile_id"], "PRF-CODER")
        self.assertLessEqual(
            mandate["budget_envelope"]["max_total_tokens"], 100000)
        self.assertEqual(self._count("tasks"), baseline + 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT initiator_id FROM tasks WHERE origin_ref='EV-WHITE'"),
            None)

        # Same key + same payload: idempotent replay.
        replay = self._create(event_id="EV-WHITE", idempotency_key="auto-1")
        self.assertTrue(replay["deduped"])
        self.assertEqual(replay["task"]["id"], task["id"])
        # Same event + different key: origin_ref replay, no second task.
        origin_replay = self._create(
            event_id="EV-WHITE", idempotency_key="auto-2")
        self.assertTrue(origin_replay["deduped"])
        self.assertEqual(origin_replay["task"]["id"], task["id"])
        self.assertEqual(self._count("tasks"), baseline + 1)
        self.assertEqual(
            self._count("task_budget_envelopes"), envelope_baseline + 1)
        self._assert_error(
            "idempotency_conflict", 409,
            lambda: self._create(event_id="EV-WHITE", idempotency_key="auto-1",
                                 title="different"))

    def test_auto_pos_01_subscription_authorizes_non_whitelisted_event(self) -> None:
        created = self._create(event_id="EV-SUB", idempotency_key="sub-1")
        self.assertEqual(created["task"]["origin_ref"], "EV-SUB")
        self.assertEqual(created["task"]["origin_type"], "agent_event")
        self.assertIsNone(created["task"]["initiator_id"])

    # P5-AUTO-NEG-01 ------------------------------------------------
    def test_auto_neg_01_forged_initiator_ceiling_and_source_zero_write(self) -> None:
        baseline = {
            table: self._count(table)
            for table in ("tasks", "task_mandates", "task_budget_envelopes")
        }
        self._assert_error(
            "autonomous_origin_forbidden", 403,
            lambda: self._create(
                event_id="EV-WHITE", initiator_id="AGT-GOV",
                idempotency_key="bad-initiator"))
        self._assert_error(
            "autonomous_policy_ceiling_exceeded", 403,
            lambda: self._create(
                event_id="EV-WHITE", difficulty="D3",
                idempotency_key="bad-difficulty"))
        self._assert_error(
            "autonomous_policy_ceiling_exceeded", 403,
            lambda: self._create(
                event_id="EV-WHITE", requested_merge_risk="M2",
                idempotency_key="bad-merge"))
        self._assert_error(
            "autonomous_policy_ceiling_exceeded", 403,
            lambda: self._create(
                event_id="EV-WHITE", requested_actions=["task.read", "admin"],
                idempotency_key="bad-actions"))
        self._assert_error(
            "unauthorized_autonomous_event_source", 403,
            lambda: self._create(event_id="EV-BAD", idempotency_key="bad-source"))
        for table, expected in baseline.items():
            self.assertEqual(self._count(table), expected, table)

    def test_auto_neg_02_policy_missing_or_disabled(self) -> None:
        self._exec("UPDATE project_autonomous_policies SET status='disabled' "
                   "WHERE id='PAP-A'")
        self._assert_error(
            "autonomous_policy_missing_or_disabled", 403,
            lambda: self._create(event_id="EV-WHITE", idempotency_key="pap-off"))
        self._exec("DELETE FROM project_autonomous_policies WHERE id='PAP-A'")
        self._assert_error(
            "autonomous_policy_missing_or_disabled", 403,
            lambda: self._create(event_id="EV-WHITE", idempotency_key="pap-miss"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM tasks WHERE origin_ref='EV-WHITE'"), 0)

    # P5-AUTO-POS-02 ------------------------------------------------
    def test_auto_pos_02_escalation_sweep_three_class_and_takeover(self) -> None:
        escalated = self.service.escalate_unowned_task(
            self.developer, "TSK-A1", escalation_reason="task_blocked",
            summary="blocked on human goal", idempotency_key="esc-1")
        claim_id = escalated["claim_entry"]["id"]
        self.assertEqual(escalated["cabinet_report"]["target_channel"],
                         "group_chat")
        self.assertEqual(escalated["cabinet_report"]["report_type"], "blocked")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM unowned_claim_queue WHERE id=?",
                    (claim_id,)), "awaiting_claim")

        self._assert_error(
            "claim_timeout_not_reached", 409,
            lambda: self.service.suspend_timed_out_unowned_task(
                self.developer, claim_id, process_terminated_verified=True,
                idempotency_key="suspend-early"))
        self.assertEqual(
            _scalar(self.db_path, "SELECT lifecycle_status FROM tasks "
                    "WHERE id='TSK-A1'"), "ready")

        future = (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()
        swept = self._autonomy().sweep_unowned_escalations(
            self.service, self.developer, "PRJ-A", now=future,
            limit=50, idempotency_key="sweep-1")
        self.assertFalse(swept["deduped"])
        self.assertEqual(swept["scanned"], 1)
        self.assertEqual(len(swept["suspended"]), 1)
        self.assertEqual(swept["suspended"][0]["claim_entry_id"], claim_id)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM unowned_claim_queue WHERE id=?",
                    (claim_id,)), "timed_out_suspended")
        self.assertEqual(
            _scalar(self.db_path, "SELECT lifecycle_status FROM tasks "
                    "WHERE id='TSK-A1'"), "paused")
        self.assertEqual(
            _scalar(self.db_path, "SELECT pause_reason FROM tasks "
                    "WHERE id='TSK-A1'"), "unowned_escalation_timeout")
        self.assertEqual(
            _scalar(self.db_path, "SELECT status FROM execution_leases "
                    "WHERE lease_id='L-A1'"), "revoked")
        self.assertNotEqual(
            _scalar(self.db_path,
                    "SELECT status FROM worker_pool_queue WHERE id='Q-A1'"),
            "queued")
        self.assertEqual(
            _scalar(self.db_path, "SELECT lifecycle_status FROM agent_instances "
                    "WHERE id='AI-1'"), "paused")

        expected_ledger = (1, 0, 0, 0, 2, 200, 20, 4, 400, 40)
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
                        "WHERE id='E-A1'")[0]), expected_ledger)
        states = dict(
            (row[0], row[1])
            for row in _rows(
                self.db_path,
                "SELECT id, status FROM budget_reservations"))
        self.assertEqual(states["BR-UNCOMMITTED"], "released")
        self.assertEqual(states["BR-ACTUAL"], "settled")
        self.assertEqual(states["BR-UNKNOWN"], "conservative_held")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slot_held FROM budget_reservations "
                    "WHERE id='BR-UNKNOWN'"), 1)
        self.assertEqual(
            swept["suspended"][0]["resource_settlement"]["freed_slots"], 2)
        self.assertFalse(
            swept["suspended"][0]["resource_settlement"]
            ["process_terminated_verified"])

        takeover = self.service.change_task_ownership(
            self.developer, "TSK-A1", mode="takeover",
            expected_owner_version=1, reason="human takeover",
            idempotency_key="own-1")
        self.assertEqual(takeover["current_owner_id"], "AGT-DEV")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM unowned_claim_queue WHERE id=?",
                    (claim_id,)), "claimed")
        self.assertEqual(
            _scalar(self.db_path, "SELECT current_owner_id FROM tasks "
                    "WHERE id='TSK-A1'"), "AGT-DEV")

        replay = self._autonomy().sweep_unowned_escalations(
            self.service, self.developer, "PRJ-A", now=future,
            limit=50, idempotency_key="sweep-1")
        self.assertTrue(replay["deduped"])
        self.assertEqual(
            self._count("unowned_claim_queue"), 1)

    def test_auto_pos_02_sweep_with_receipt_releases_unknown_slot(self) -> None:
        escalated = self.service.escalate_unowned_task(
            self.developer, "TSK-A1", escalation_reason="task_blocked",
            summary="blocked", idempotency_key="esc-receipt")
        claim_id = escalated["claim_entry"]["id"]
        self._exec(
            "UPDATE unowned_claim_queue SET timeout_at="
            f"'2020-01-01T00:00:00+00:00' WHERE id='{claim_id}'")
        self._exec(
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            "('SEC-1', 'PRJ-A', 'TSK-A1', NULL, 'AI-1', "
            "'process_terminated', 'running', 'stopped', 'safe_to_retry', "
            f"'evidence://stop', '{_SHA}', 'sec-1', 'AGT-WRK', '{_TS}')")
        swept = self._autonomy().sweep_unowned_escalations(
            self.service, self.developer, "PRJ-A", now=None,
            limit=50, idempotency_key="sweep-receipt")
        self.assertEqual(swept["scanned"], 1)
        settlement = swept["suspended"][0]["resource_settlement"]
        self.assertTrue(settlement["process_terminated_verified"])
        self.assertEqual(settlement["freed_slots"], 3)
        columns = (
            "active_slots_held, reserved_calls, reserved_tokens, "
            "reserved_cost_micros, settled_calls, settled_tokens, "
            "settled_cost_micros, conservative_held_calls, "
            "conservative_held_tokens, conservative_held_cost_micros")
        expected_ledger = (0, 0, 0, 0, 2, 200, 20, 4, 400, 40)
        self.assertEqual(
            tuple(_rows(self.db_path,
                        f"SELECT {columns} FROM budget_pools WHERE id='P-1'")[0]),
            expected_ledger)
        self.assertEqual(
            tuple(_rows(self.db_path,
                        f"SELECT {columns} FROM task_budget_envelopes "
                        "WHERE id='E-A1'")[0]), expected_ledger)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slot_held FROM budget_reservations "
                    "WHERE id='BR-UNKNOWN'"), 0)

    def test_auto_neg_01_path_prefix_boundary(self) -> None:
        self._exec(
            "UPDATE project_autonomous_policies SET "
            "allowed_path_prefixes_json='[\"/repo\"]' WHERE id='PAP-A'")
        baseline = self._count("tasks")
        self._assert_error(
            "autonomous_policy_ceiling_exceeded", 403,
            lambda: self._create(
                event_id="EV-WHITE", idempotency_key="path-bad",
                requested_path_prefixes=["/repo2"]))
        self.assertEqual(self._count("tasks"), baseline)
        ok = self._create(
            event_id="EV-WHITE", idempotency_key="path-ok",
            requested_path_prefixes=["/repo"])
        self.assertEqual(ok["task"]["origin_ref"], "EV-WHITE")
        ok2 = self._create(
            event_id="EV-SUB", idempotency_key="path-ok2",
            requested_path_prefixes=["/repo/a.py"])
        self.assertEqual(ok2["task"]["origin_ref"], "EV-SUB")
        self.assertEqual(self._count("tasks"), baseline + 2)

    def test_auto_neg_01_cross_project_event_404(self) -> None:
        baseline = self._count("tasks")
        self._assert_error(
            "not_found", 404,
            lambda: self._create(
                event_id="EV-PRJ-B", idempotency_key="cross-prj"))
        self.assertEqual(self._count("tasks"), baseline)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM tasks WHERE origin_ref='EV-PRJ-B'"), 0)

    def test_async_mandate_02_null_pointer_blocks(self) -> None:
        rejected_before = self._audit_count("async.mandate.rejected")
        self._assert_error(
            "async_mandate_invalid", 403,
            lambda: self.events.complete_async_tool_call(
                self.developer, "CALL-NULLSES", fencing_token=1,
                result_ref="result://nullses", result_sha256=_SHA,
                idempotency_key="complete-nullses"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls "
                    "WHERE call_id='CALL-NULLSES'"), "pending")
        self.assertEqual(
            self._audit_count("async.mandate.rejected"), rejected_before + 1)
        self._assert_error(
            "async_mandate_invalid", 403,
            lambda: self.events.complete_async_tool_call(
                self.developer, "CALL-NULLINST", fencing_token=1,
                result_ref="result://nullinst", result_sha256=_SHA,
                idempotency_key="complete-nullinst"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls "
                    "WHERE call_id='CALL-NULLINST'"), "pending")
        self.assertEqual(
            self._audit_count("async.mandate.rejected"), rejected_before + 2)

    def test_async_mandate_02_recover_closed_target_with_revoked_mandate(
            self) -> None:
        rejected_before = self._audit_count("async.mandate.rejected")
        self._assert_error(
            "async_mandate_invalid", 403,
            lambda: self._memory().recover_session(
                self.service, self.developer, "HP-CLOSED",
                idempotency_key="rec-closed"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT recovery_status FROM session_handoff_packets "
                    "WHERE handoff_id='HP-CLOSED'"), "pending")
        self.assertEqual(
            self._audit_count("async.mandate.rejected"), rejected_before + 1)
        self.assertEqual(self._audit_count("session_recovery_blocked"), 0)

    def test_auto_neg_02_owned_task_escalation_rejected(self) -> None:
        baseline = self._count("unowned_claim_queue")
        self._assert_error(
            "task_not_unowned", 409,
            lambda: self.service.escalate_unowned_task(
                self.developer, "TSK-OWNED", escalation_reason="task_blocked",
                summary="owned", idempotency_key="esc-owned"))
        self.assertEqual(self._count("unowned_claim_queue"), baseline)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM cabinet_reports "
                    "WHERE reported_by='AGT-DEV' AND task_id='TSK-OWNED'"), 0)

    # P5-ASYNC-MANDATE-01 -------------------------------------------
    def test_async_mandate_01_valid_complete_and_cancel(self) -> None:
        rechecks = self._audit_count("async.mandate.recheck")
        completed = self.events.complete_async_tool_call(
            self.developer, "CALL-OK", fencing_token=1,
            result_ref="result://ok", result_sha256=_SHA,
            idempotency_key="complete-ok")
        self.assertEqual(completed["status"], "completed")
        self.assertGreater(self._audit_count("async.mandate.recheck"), rechecks)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM router_inbox "
                    "WHERE event_type='tool.result'"), 1)

        cancelled = self.events.cancel_async_tool_call(
            self.developer, "CALL-CANCEL", reason="drain",
            idempotency_key="cancel-ok")
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(self._audit_count("async.mandate.rejected"), 0)

    def test_async_mandate_02_revoked_complete_blocks_and_cancel_passes(self) -> None:
        before = _rows(
            self.db_path,
            "SELECT status, fencing_token, version FROM async_tool_calls "
            "WHERE call_id='CALL-REV'")[0]
        rejected_before = self._audit_count("async.mandate.rejected")
        self._assert_error(
            "async_mandate_invalid", 403,
            lambda: self.events.complete_async_tool_call(
                self.developer, "CALL-REV", fencing_token=1,
                result_ref="result://late", result_sha256=_SHA,
                idempotency_key="complete-rev"))
        after = _rows(
            self.db_path,
            "SELECT status, fencing_token, version, result_ref "
            "FROM async_tool_calls WHERE call_id='CALL-REV'")[0]
        self.assertEqual(after[0], "pending")
        self.assertEqual(after[1], before[1])
        self.assertEqual(after[2], before[2])
        self.assertIsNone(after[3])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT COUNT(*) FROM router_inbox "
                    "WHERE event_type='tool.result'"), 0)
        self.assertEqual(
            self._audit_count("async.mandate.rejected"), rejected_before + 1)
        self.assertEqual(self._audit_count("event.rejected"), 0)

        cancelled = self.events.cancel_async_tool_call(
            self.developer, "CALL-REV", reason="safe stop",
            idempotency_key="cancel-rev")
        self.assertEqual(cancelled["status"], "cancelled")

    def test_async_mandate_02_expired_and_unbound(self) -> None:
        self._assert_error(
            "async_mandate_invalid", 403,
            lambda: self.events.complete_async_tool_call(
                self.developer, "CALL-EXP", fencing_token=1,
                result_ref="result://exp", result_sha256=_SHA,
                idempotency_key="complete-exp"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM async_tool_calls "
                    "WHERE call_id='CALL-EXP'"), "pending")

        unbound = self.events.complete_async_tool_call(
            self.developer, "CALL-UNBOUND", fencing_token=1,
            result_ref="result://unb", result_sha256=_SHA,
            idempotency_key="complete-unb")
        self.assertEqual(unbound["status"], "completed")

    def test_async_mandate_02_recover_session_revoked_blocks(self) -> None:
        rejected_before = self._audit_count("async.mandate.rejected")
        self._assert_error(
            "async_mandate_invalid", 403,
            lambda: self._memory().recover_session(
                self.service, self.developer, "HP-REV",
                idempotency_key="rec-rev"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT recovery_status FROM session_handoff_packets "
                    "WHERE handoff_id='HP-REV'"), "pending")
        self.assertEqual(
            self._audit_count("async.mandate.rejected"), rejected_before + 1)

        recovered = self._memory().recover_session(
            self.service, self.developer, "HP-OK",
            idempotency_key="rec-ok")
        self.assertEqual(recovered["recovery_status"], "recovered")
        self.assertGreater(
            self._audit_count("async.mandate.recheck"), 0)

    def test_async_mandate_02_ancestor_revoked_chain_translated(self) -> None:
        rejected_before = self._audit_count("async.mandate.rejected")
        before = _rows(
            self.db_path,
            "SELECT status, fencing_token, version, result_ref "
            "FROM async_tool_calls WHERE call_id='CALL-CHAIN'")[0]
        self._assert_error(
            "async_mandate_invalid", 403,
            lambda: self.events.complete_async_tool_call(
                self.developer, "CALL-CHAIN", fencing_token=1,
                result_ref="result://chain", result_sha256=_SHA,
                idempotency_key="complete-chain"))
        after = _rows(
            self.db_path,
            "SELECT status, fencing_token, version, result_ref "
            "FROM async_tool_calls WHERE call_id='CALL-CHAIN'")[0]
        self.assertEqual(after[0], "pending")
        self.assertEqual(after[1], before[1])
        self.assertEqual(after[2], before[2])
        self.assertIsNone(after[3])
        self.assertEqual(
            self._audit_count("async.mandate.rejected"), rejected_before + 1)
        self.assertEqual(self._audit_count("event.rejected"), 0)

        self._assert_error(
            "async_mandate_invalid", 403,
            lambda: self._memory().recover_session(
                self.service, self.developer, "HP-CHAIN",
                idempotency_key="rec-chain"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT recovery_status FROM session_handoff_packets "
                    "WHERE handoff_id='HP-CHAIN'"), "pending")
        self.assertEqual(
            self._audit_count("async.mandate.rejected"), rejected_before + 2)
        self.assertEqual(self._audit_count("session_recovery_blocked"), 0)

    def test_async_mandate_02_packet_mandate_expired_blocks(self) -> None:
        rejected_before = self._audit_count("async.mandate.rejected")
        self._assert_error(
            "async_mandate_invalid", 403,
            lambda: self._memory().recover_session(
                self.service, self.developer, "HP-PKT",
                idempotency_key="rec-pkt"))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT recovery_status FROM session_handoff_packets "
                    "WHERE handoff_id='HP-PKT'"), "pending")
        self.assertEqual(
            self._audit_count("async.mandate.rejected"), rejected_before + 1)
        self.assertEqual(self._audit_count("session_recovery_blocked"), 0)

    def test_auto_neg_03_subscription_role_boundary(self) -> None:
        baseline = {
            table: self._count(table)
            for table in ("tasks", "task_mandates", "task_budget_envelopes")
        }
        self._assert_error(
            "unauthorized_autonomous_event_source", 403,
            lambda: self._create(
                event_id="EV-SUB-WRK", idempotency_key="sub-wrk"))
        for table, expected in baseline.items():
            self.assertEqual(self._count(table), expected, table)
        created = self._create(
            event_id="EV-SUB-AGT", idempotency_key="sub-agt")
        self.assertEqual(created["task"]["origin_ref"], "EV-SUB-AGT")
        self.assertEqual(self._count("tasks"), baseline["tasks"] + 1)

    def test_auto_pos_02_sweep_now_none_idempotent_replay(self) -> None:
        escalated = self.service.escalate_unowned_task(
            self.developer, "TSK-A1", escalation_reason="task_blocked",
            summary="blocked", idempotency_key="esc-none")
        claim_id = escalated["claim_entry"]["id"]
        self._exec(
            "UPDATE unowned_claim_queue SET timeout_at="
            f"'2020-01-01T00:00:00+00:00' WHERE id='{claim_id}'")
        first = self._autonomy().sweep_unowned_escalations(
            self.service, self.developer, "PRJ-A", now=None,
            limit=50, idempotency_key="sweep-none-1")
        self.assertFalse(first["deduped"])
        self.assertEqual(first["scanned"], 1)
        self.assertEqual(first["suspended"][0]["claim_entry_id"], claim_id)
        second = self._autonomy().sweep_unowned_escalations(
            self.service, self.developer, "PRJ-A", now=None,
            limit=50, idempotency_key="sweep-none-1")
        self.assertTrue(second["deduped"])
        self.assertEqual(second["scanned"], first["scanned"])
        self._assert_error(
            "idempotency_conflict", 409,
            lambda: self._autonomy().sweep_unowned_escalations(
                self.service, self.developer, "PRJ-A", now=None,
                limit=10, idempotency_key="sweep-none-1"))

    # §6.6 fixed order: idempotency 409 before business 403 ---------
    def test_fixed_order_idempotency_before_business_rejection(self) -> None:
        self._create(event_id="EV-WHITE", idempotency_key="order-1")
        self._assert_error(
            "idempotency_conflict", 409,
            lambda: self._create(
                event_id="EV-WHITE", idempotency_key="order-1",
                initiator_id="AGT-GOV"))

    # HTTP 2 routes + RBAC 403 --------------------------------------
    def test_http_routes_and_rbac(self) -> None:
        app = create_app(self.database.url, migrations_dir=_MIGRATIONS)
        client = SyncASGIClient(app)
        dev = {"Authorization": f"Bearer {_TOKENS['dev']}"}
        wrk = {"Authorization": f"Bearer {_TOKENS['wrk']}"}
        tst = {"Authorization": f"Bearer {_TOKENS['tst']}"}
        try:
            created = client.post(
                "/api/v1/events/EV-WHITE/autonomous-tasks",
                json=_body(idempotency_key="http-auto-1"), headers=dev)
            self.assertEqual(created.status_code, 200, created.text)
            self.assertEqual(
                created.json()["task"]["origin_type"], "agent_event")

            swept = client.post(
                "/api/v1/projects/PRJ-A/unowned/sweep",
                json={"limit": 50, "idempotency_key": "http-sweep-1"},
                headers=dev)
            self.assertEqual(swept.status_code, 200, swept.text)
            self.assertIn("scanned", swept.json())

            for headers in (wrk, tst):
                denied = client.post(
                    "/api/v1/events/EV-WHITE/autonomous-tasks",
                    json=_body(idempotency_key="http-denied-1"),
                    headers=headers)
                self.assertEqual(denied.status_code, 403, denied.text)
                denied_sweep = client.post(
                    "/api/v1/projects/PRJ-A/unowned/sweep",
                    json={"limit": 50, "idempotency_key": "http-denied-2"},
                    headers=headers)
                self.assertEqual(denied_sweep.status_code, 403, denied_sweep.text)
        finally:
            app.state.database.dispose()

    # P5-AUTO-POS-02 R4: 逐条进程终止回执判定（P2 整改）--------------
    @staticmethod
    def _termination_receipt_sql(
        check_id: str,
        agent_instance_id: str | None,
        verdict: str,
        checked_at: str,
    ) -> str:
        agent_value = (
            "NULL" if agent_instance_id is None
            else f"'{agent_instance_id}'")
        return (
            "INSERT INTO side_effect_checks "
            "(check_id, project_id, task_id, async_tool_call_id, "
            "agent_instance_id, check_kind, expected_state, observed_state, "
            "verdict, evidence_ref, evidence_sha256, idempotency_key, "
            "checked_by, checked_at) VALUES "
            f"('{check_id}', 'PRJ-A', 'TSK-A1', NULL, {agent_value}, "
            "'process_terminated', 'running', 'stopped', "
            f"'{verdict}', 'evidence://{check_id}', '{_SHA}', "
            f"'{check_id}', 'AGT-WRK', '{checked_at}')"
        )

    def _escalate_and_expire(self, idempotency_key: str) -> str:
        escalated = self.service.escalate_unowned_task(
            self.developer, "TSK-A1", escalation_reason="task_blocked",
            summary="blocked", idempotency_key=idempotency_key)
        claim_id = escalated["claim_entry"]["id"]
        self._exec(
            "UPDATE unowned_claim_queue SET timeout_at="
            f"'2020-01-01T00:00:00+00:00' WHERE id='{claim_id}'")
        return claim_id

    def test_auto_pos_02_sweep_ignores_superseded_safe_receipt(self) -> None:
        claim_id = self._escalate_and_expire("esc-superseded")
        self._exec(self._termination_receipt_sql(
            "SEC-OLD", "AI-1", "safe_to_retry", "2026-12-10T00:00:00+00:00"))
        self._exec(self._termination_receipt_sql(
            "SEC-NEW", "AI-1", "unknown", "2026-12-10T01:00:00+00:00"))
        swept = self._autonomy().sweep_unowned_escalations(
            self.service, self.developer, "PRJ-A", now=None,
            limit=50, idempotency_key="sweep-superseded")
        self.assertEqual(swept["scanned"], 1)
        settlement = swept["suspended"][0]["resource_settlement"]
        self.assertFalse(settlement["process_terminated_verified"])
        self.assertEqual(settlement["freed_slots"], 2)
        self.assertEqual(
            settlement["conservative_held_reservation_ids"], ["BR-UNKNOWN"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slots_held FROM budget_pools "
                    "WHERE id='P-1'"), 1)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slot_held FROM budget_reservations "
                    "WHERE id='BR-UNKNOWN'"), 1)
        self.assertEqual(
            tuple(_rows(
                self.db_path,
                "SELECT held_calls, held_tokens, held_cost_micros "
                "FROM budget_reservations WHERE id='BR-UNKNOWN'")[0]),
            (4, 400, 40))
        self.assertEqual(
            tuple(_rows(
                self.db_path,
                "SELECT conservative_held_calls, conservative_held_tokens, "
                "conservative_held_cost_micros FROM budget_pools "
                "WHERE id='P-1'")[0]),
            (4, 400, 40))
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM unowned_claim_queue WHERE id=?",
                    (claim_id,)), "timed_out_suspended")
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT lifecycle_status FROM tasks WHERE id='TSK-A1'"),
            "paused")

    def test_auto_pos_02_sweep_per_instance_receipt_isolation(self) -> None:
        claim_id = self._escalate_and_expire("esc-instances")
        self._exec(
            "INSERT INTO agent_instances "
            "(id, project_id, profile_id, node_id, daemon_instance_id, "
            "parent_instance_id, bound_task_id, bound_mandate_id, "
            "current_session_id, lifecycle_status, created_by, created_at, "
            "updated_at, version) VALUES "
            "('AI-2', 'PRJ-A', 'PRF-CODER', 'W-1', 'WI-1', NULL, 'TSK-A1', "
            f"'TM-A1', 'SES-A2', 'running', 'AGT-DEV', '{_TS}', '{_TS}', 1)")
        self._exec(
            "INSERT INTO agent_sessions "
            "(id, project_id, agent_instance_id, profile_id, task_id, "
            "mandate_id, seq_no, executor_kind, status, evidence_summary_json, "
            "opened_at, version) VALUES "
            "('SES-A2', 'PRJ-A', 'AI-2', 'PRF-CODER', 'TSK-A1', 'TM-A1', 1, "
            f"'local_deterministic', 'active', '{{}}', '{_TS}', 1)")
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
            "('BR-UNKNOWN-2', 'PRJ-A', 'P-1', 'E-A1', 'E-A1', 'TSK-A1', "
            "'TM-A1', 'L-A1', 'AT-A1', 'AI-2', 'SES-A2', "
            "'local_deterministic', 'deterministic_local', 'reserved', 1, 1, "
            "'unknown', 0, 1, 5, 500, 50, 0, 0, 0, 0, 0, 0, 'br-k2', "
            f"'{_TS}', '{_TS}', 1)")
        self._exec(
            "UPDATE budget_pools SET active_slots_held=4, reserved_calls=14, "
            "reserved_tokens=1300, reserved_cost_micros=130 WHERE id='P-1'")
        self._exec(
            "UPDATE task_budget_envelopes SET active_slots_held=4, "
            "reserved_calls=14, reserved_tokens=1300, "
            "reserved_cost_micros=130 WHERE id='E-A1'")
        self._exec(self._termination_receipt_sql(
            "SEC-AI1", "AI-1", "safe_to_retry", "2026-12-10T01:00:00+00:00"))
        swept = self._autonomy().sweep_unowned_escalations(
            self.service, self.developer, "PRJ-A", now=None,
            limit=50, idempotency_key="sweep-instances")
        settlement = swept["suspended"][0]["resource_settlement"]
        self.assertFalse(settlement["process_terminated_verified"])
        self.assertEqual(settlement["freed_slots"], 3)
        self.assertEqual(
            sorted(settlement["conservative_held_reservation_ids"]),
            ["BR-UNKNOWN", "BR-UNKNOWN-2"])
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slot_held FROM budget_reservations "
                    "WHERE id='BR-UNKNOWN'"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slot_held FROM budget_reservations "
                    "WHERE id='BR-UNKNOWN-2'"), 1)
        expected_held = (9, 900, 90)
        held_columns = (
            "conservative_held_calls, conservative_held_tokens, "
            "conservative_held_cost_micros")
        self.assertEqual(
            tuple(_rows(self.db_path,
                        f"SELECT {held_columns} FROM budget_pools "
                        "WHERE id='P-1'")[0]), expected_held)
        self.assertEqual(
            tuple(_rows(self.db_path,
                        f"SELECT {held_columns} FROM task_budget_envelopes "
                        "WHERE id='E-A1'")[0]), expected_held)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT status FROM unowned_claim_queue WHERE id=?",
                    (claim_id,)), "timed_out_suspended")

    def test_auto_pos_02_sweep_null_instance_uses_task_latest_verdict(
        self,
    ) -> None:
        self._escalate_and_expire("esc-null-latest")
        self._exec(
            "UPDATE budget_reservations SET agent_instance_id=NULL "
            "WHERE id='BR-UNKNOWN'")
        self._exec(self._termination_receipt_sql(
            "SEC-NULL-OLD", None, "safe_to_retry",
            "2026-12-10T00:00:00+00:00"))
        self._exec(self._termination_receipt_sql(
            "SEC-NULL-NEW", None, "unsafe", "2026-12-10T02:00:00+00:00"))
        swept = self._autonomy().sweep_unowned_escalations(
            self.service, self.developer, "PRJ-A", now=None,
            limit=50, idempotency_key="sweep-null-latest")
        settlement = swept["suspended"][0]["resource_settlement"]
        self.assertFalse(settlement["process_terminated_verified"])
        self.assertEqual(settlement["freed_slots"], 2)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slot_held FROM budget_reservations "
                    "WHERE id='BR-UNKNOWN'"), 1)
        self.assertEqual(
            tuple(_rows(
                self.db_path,
                "SELECT conservative_held_calls, conservative_held_tokens, "
                "conservative_held_cost_micros FROM budget_pools "
                "WHERE id='P-1'")[0]),
            (4, 400, 40))

    def test_auto_pos_02_sweep_null_instance_latest_safe_releases(self) -> None:
        self._escalate_and_expire("esc-null-safe")
        self._exec(
            "UPDATE budget_reservations SET agent_instance_id=NULL "
            "WHERE id='BR-UNKNOWN'")
        self._exec(self._termination_receipt_sql(
            "SEC-NULL-EARLY", None, "unknown", "2026-12-10T00:00:00+00:00"))
        self._exec(self._termination_receipt_sql(
            "SEC-NULL-SAFE", None, "already_applied",
            "2026-12-10T02:00:00+00:00"))
        swept = self._autonomy().sweep_unowned_escalations(
            self.service, self.developer, "PRJ-A", now=None,
            limit=50, idempotency_key="sweep-null-safe")
        settlement = swept["suspended"][0]["resource_settlement"]
        self.assertTrue(settlement["process_terminated_verified"])
        self.assertEqual(settlement["freed_slots"], 3)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slots_held FROM budget_pools "
                    "WHERE id='P-1'"), 0)
        self.assertEqual(
            _scalar(self.db_path,
                    "SELECT active_slot_held FROM budget_reservations "
                    "WHERE id='BR-UNKNOWN'"), 0)
        self.assertEqual(
            tuple(_rows(
                self.db_path,
                "SELECT conservative_held_calls, conservative_held_tokens, "
                "conservative_held_cost_micros FROM budget_pools "
                "WHERE id='P-1'")[0]),
            (4, 400, 40))


    def test_auto_pos_02_suspend_idempotency_payload_mode_isolated(self) -> None:
        claim_id = self._escalate_and_expire("esc-idem-mode")
        first = self.service.suspend_timed_out_unowned_task(
            self.developer, claim_id, process_terminated_verified=False,
            now_override="2026-12-10T00:00:00+00:00",
            idempotency_key="suspend-mode")
        self.assertEqual(first["claim_entry"]["status"], "timed_out_suspended")
        self.assertFalse(
            first["claim_entry"]["resource_settlement"]
            ["process_terminated_verified"])
        replay = self.service.suspend_timed_out_unowned_task(
            self.developer, claim_id, process_terminated_verified=False,
            now_override="2026-12-10T00:00:00+00:00",
            idempotency_key="suspend-mode")
        self.assertEqual(replay["claim_entry"]["id"], claim_id)
        self.assertEqual(replay["claim_entry"]["status"], "timed_out_suspended")
        self._assert_error(
            "idempotency_conflict", 409,
            lambda: self.service.suspend_timed_out_unowned_task(
                self.developer, claim_id,
                process_terminated_verified=False,
                now_override="2026-12-10T00:00:00+00:00",
                idempotency_key="suspend-mode",
                verify_per_reservation=True))


if __name__ == "__main__":
    unittest.main()
