"""TR-P5-MIGRATION-ASSERTIONS-001：021 单份纯追加迁移 TDD 验收。

覆盖 P5-MIG-POS-01..02 / P5-MIG-NEG-01..02：全新库迁移、020→021 升级与
幂等重跑、4 张旁表列/16 个具名索引/不可变与单向触发器、
PRAGMA foreign_keys=1/journal_mode=wal/integrity_check/foreign_key_check、
001–020 原始字节零变化、021 零 ALTER/DROP 既有对象与 ORM 往返。
全部临时库隔离，零仓库写入。
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from control_plane import models
from control_plane.db import Database

_REPO_ROOT = Path(__file__).resolve().parents[1]
_MIGRATIONS = _REPO_ROOT / "migrations"
_TS = "2026-12-10T00:00:00+00:00"
_NEW_VERSION = "021_phase5_autonomy_selfhealing"
_LEGACY_LAST = "020_phase4_memory_context"
_MIGRATION_SHA256 = {
    "001_initial.sql": "46229244dbea461058cd7f16679b8c26b4106fc428938660332dad6ce1399d1e",
    "002_ledger_v01.sql": "1d29d99031d92e51020226a869c7752681cb014cbb0ff1bc91f80146b1776994",
    "003_worker_leases_v02.sql": "e4c25c95379bb88db8fc35c57178c7b3ab14c1526c37305d9f0d8221f1b02eea",
    "004_xingbu_acceptance.sql": "9d64cdc6f25fc536c19a4ceed6a2b159433999ddd470e70179e971498cf3c68a",
    "005_admission_dispatch.sql": "573985e197376bb69198fee6953046005f6e50041132d53f66648f706a710b38",
    "006_git_merge_cabinet.sql": "0bfb6b35b50df59a5098987566fc7794baa7b4b38578cf08efbc6eb9fb832c11",
    "007_worker_fencing_handoff.sql": "67373ca853d3808d1a6657455c42eb0c3b894b4316a5aec1724ae1568d9839b2",
    "008_worker_pool_queue.sql": "724cba39fd0719e0829b5a33a1e96896547c668b019dd6fe27495e44ca00bea4",
    "009_multimodule_ci_merge_tier.sql": "2c1e520b0b144c3da4c9b50708a17f69bef4a6cc68f894e2b6ded7d8ef620eb0",
    "010_bug_lifecycle_ledger.sql": "fc9c6b0a64b3ea60baa49def634f7ee6f5b87db6e6df028bceae16f39f056857",
    "011_release_rollback_ledger.sql": "edd4541a2b8f9b3c020240cc969d01f34628fd8a4086d4aeca9e155842cfb9cb",
    "012_org_governance_ledger.sql": "c23b9380eda6b687f26af9bd2493e52d9c67f39a128cbdb5c8c60425fb0e29bc",
    "013_knowledge_skill_ledger.sql": "192c9814275a5875978c792b3a90f1187a787485a2c7f9417a836f27dc7413a1",
    "014_phase1_d3d4_core_contracts.sql": "0c3f91cc315c9a14fc371dfa225954c49d17035c1dd4ea3025628e28b51aa2b4",
    "015_phase1_rbac_mandates.sql": "bad7ee90e1fbe5ed05d920e9efbfc181c40a327612f16322d512d1bc131bd5ba",
    "016_phase1_budget_engine.sql": "ff7d7b31e1f270ff26e0cebb2f2e0689a786b6c29fde91413c80567a709f4d99",
    "017_phase1_lifecycle_and_adr08.sql": "367fa9aa064b0f004ba1a61ad4a6982996723c8e8a1116dc595b8e44c26da80c",
    "018_phase2_runtime_router_gui.sql": "a40712c7994775839fdb5c29ea695ba3c64ea97d635e5f3b4212971dbdf63299",
    "019_phase3_event_communication.sql": "aa859821120a9b0a9dae59461386e2394b5ce13aff21d63645f94146d5f47292",
    "020_phase4_memory_context.sql": "cd4f8c2e5c74e9adc15ab9370667baa539cb25063429fe7ade42e15136ac6bd7",
}
_TABLES = {
    "node_lifecycle_states": (
        "node_id", "lifecycle_state", "share_paused", "share_paused_by",
        "share_paused_at", "share_pause_reason", "max_concurrent_slots_override",
        "hard_slot_limit", "last_state_reason", "updated_at", "version",
    ),
    "delegation_records": (
        "delegation_id", "project_id", "task_id", "revision_id",
        "parent_instance_id", "child_instance_id", "parent_mandate_id",
        "child_mandate_id", "depth", "status", "decision_code",
        "decision_sha256", "requested_budget_json", "granted_budget_json",
        "idempotency_key", "created_by", "created_at", "closed_at", "version",
    ),
    "watchdog_findings": (
        "finding_id", "project_id", "task_id", "agent_instance_id",
        "session_id", "async_tool_call_id", "target_key", "finding_kind",
        "status", "attempt_count", "max_retries", "last_error_code",
        "blocked_reason", "evidence_ref", "evidence_sha256",
        "semantic_diagnosis_ref", "idempotency_key", "detected_at",
        "updated_at", "version",
    ),
    "side_effect_checks": (
        "check_id", "project_id", "task_id", "async_tool_call_id",
        "agent_instance_id", "check_kind", "expected_state", "observed_state",
        "verdict", "evidence_ref", "evidence_sha256", "idempotency_key",
        "checked_by", "checked_at",
    ),
}
_INDEXES = (
    "idx_node_lifecycle_state",
    "uq_delegation_project_idem",
    "uq_delegation_child_instance",
    "uq_delegation_child_mandate",
    "idx_delegation_parent",
    "idx_delegation_task",
    "idx_delegation_status",
    "uq_watchdog_project_idem",
    "uq_active_watchdog_finding",
    "idx_watchdog_findings_status",
    "idx_watchdog_findings_task",
    "idx_watchdog_findings_async",
    "uq_side_effect_project_idem",
    "idx_side_effect_call",
    "idx_side_effect_task",
    "idx_side_effect_verdict",
)
_TRIGGERS = (
    "trg_node_lifecycle_states_immutable",
    "trg_delegation_records_immutable",
    "trg_delegation_records_no_delete",
    "trg_watchdog_findings_immutable",
    "trg_watchdog_findings_no_delete",
    "trg_side_effect_checks_no_update",
    "trg_side_effect_checks_no_delete",
)


def _columns(db_path: Path, table: str) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[1]: row for row in conn.execute(f"PRAGMA table_info({table})")}
    finally:
        conn.close()


def _indexes(db_path: Path) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[0]: row[1] for row in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'index'")}
    finally:
        conn.close()


def _triggers(db_path: Path) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[0]: row[1] for row in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'trigger'")}
    finally:
        conn.close()


def _scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _fk_actions(db_path: Path, table: str) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[0]: row[6] for row in conn.execute(
            f"PRAGMA foreign_key_list({table})")}
    finally:
        conn.close()


def _copy(dest: Path, stems: list[str]) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    for stem in stems:
        (dest / f"{stem}.sql").write_bytes((_MIGRATIONS / f"{stem}.sql").read_bytes())
    return dest


def _seed_legacy(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            f"""
            INSERT INTO agent_identities
              (id, name, kind, role, created_at, updated_at)
            VALUES ('AGT-L', 'Legacy', 'human', 'developer', '{_TS}', '{_TS}');
            INSERT INTO projects
              (id, name, description, status, created_at, updated_at, version)
            VALUES ('PRJ-L', 'Legacy', '', 'active', '{_TS}', '{_TS}', 1);
            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty,
               created_at, updated_at)
            VALUES ('TSK-L', 'PRJ-L', 'L', 'L', 'normal', 'easy',
                    '{_TS}', '{_TS}');
            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, created_by,
               created_at, content_hash)
            VALUES ('REV-L', 'TSK-L', 1, 'L', 'L', 'AGT-L', '{_TS}', '{"c" * 64}');
            UPDATE tasks SET current_revision_id = 'REV-L' WHERE id = 'TSK-L';
            INSERT INTO agent_profiles
              (id, project_id, profile_key, display_name, role_kind,
               created_by, created_at, updated_at)
            VALUES ('PRF-L', 'PRJ-L', 'legacy-profile', 'Legacy', 'coder',
                    'AGT-L', '{_TS}', '{_TS}');
            INSERT INTO workers (id, name, status, registered_at)
            VALUES ('WRK-L', 'LegacyWorker', 'online', '{_TS}');
            INSERT INTO worker_instances (instance_id, worker_id, boot_id, started_at)
            VALUES ('WRI-L', 'WRK-L', 'boot-l', '{_TS}');
            INSERT INTO task_mandates
              (id, project_id, task_id, revision_id, root_mandate_id,
               granted_by_actor_id, human_grantor_id, target_profile_id,
               allowed_actions_json, budget_envelope_json, status,
               created_at, updated_at)
            VALUES ('MND-P', 'PRJ-L', 'TSK-L', 'REV-L', 'MND-P', 'AGT-L',
                    'AGT-L', 'PRF-L', '["read"]', '{{}}', 'active',
                    '{_TS}', '{_TS}');
            INSERT INTO task_mandates
              (id, project_id, task_id, revision_id, parent_mandate_id,
               root_mandate_id, granted_by_actor_id, human_grantor_id,
               target_profile_id, allowed_actions_json, budget_envelope_json,
               status, created_at, updated_at)
            VALUES ('MND-C', 'PRJ-L', 'TSK-L', 'REV-L', 'MND-P', 'MND-P',
                    'AGT-L', 'AGT-L', 'PRF-L', '["read"]', '{{}}', 'active',
                    '{_TS}', '{_TS}');
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               created_by, created_at, updated_at)
            VALUES ('AGI-P', 'PRJ-L', 'PRF-L', 'WRK-L', 'WRI-L', 'AGT-L',
                    '{_TS}', '{_TS}');
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               parent_instance_id, created_by, created_at, updated_at)
            VALUES ('AGI-C', 'PRJ-L', 'PRF-L', 'WRK-L', 'WRI-L', 'AGI-P',
                    'AGT-L', '{_TS}', '{_TS}');
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, seq_no,
               executor_kind, opened_at)
            VALUES ('SES-L', 'PRJ-L', 'AGI-P', 'PRF-L', 1, 'local', '{_TS}');
            INSERT INTO router_inbox
              (event_id, event_type, seq_id, sender_actor_id, permission_source,
               project_id, task_id, scope_key, visibility_scope,
               conversation_ref, idempotency_key, payload_ref, payload_sha256,
               created_at, updated_at)
            VALUES ('EVT-L', 'control', 1, 'AGT-L', 'developer', 'PRJ-L',
                    'TSK-L', 'sk/PRJ-L/legacy', 'project_internal',
                    'conv:L', 'k-evt-l', 'mem://event',
                    '{"a" * 64}', '{_TS}', '{_TS}');
            INSERT INTO async_tool_calls
              (call_id, project_id, event_id, task_id, agent_instance_id,
               session_id, tool_name, request_ref, request_sha256,
               idempotency_key, created_at, updated_at)
            VALUES ('CALL-L', 'PRJ-L', 'EVT-L', 'TSK-L', 'AGI-P', 'SES-L',
                    'legacy-tool', 'mem://request', '{'d' * 64}',
                    'k-call-l', '{_TS}', '{_TS}');
            """
        )
        conn.commit()
    finally:
        conn.close()


class Phase5Migration021Test(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p5-mig021-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_p5_mig_pos_01_fresh_database_reaches_021(self) -> None:
        db_path = self.root / "fresh.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            self.assertEqual(
                database.schema_state(),
                {"migrations": 21, "schema_version": _NEW_VERSION},
            )
            self.assertEqual(
                _scalar(
                    db_path,
                    "SELECT checksum FROM schema_migrations WHERE version = ?",
                    (_NEW_VERSION,),
                ),
                hashlib.sha256(
                    (_MIGRATIONS / f"{_NEW_VERSION}.sql").read_bytes()
                ).hexdigest(),
            )
            for table, columns in _TABLES.items():
                present = _columns(db_path, table)
                for column in columns:
                    self.assertIn(column, present, f"{table}.{column}")
            indexes = _indexes(db_path)
            for index in _INDEXES:
                self.assertIn(index, indexes)
            triggers = _triggers(db_path)
            for trigger in _TRIGGERS:
                self.assertIn(trigger, triggers)
            for table in _TABLES:
                actions = _fk_actions(db_path, table)
                self.assertTrue(actions, f"{table} must declare foreign keys")
                for fk_id, action in actions.items():
                    self.assertEqual(action, "RESTRICT", f"{table} fk {fk_id}")
            self.assertEqual(_scalar(db_path, "PRAGMA integrity_check"), "ok")
            with database.engine.connect() as conn:
                self.assertEqual(
                    conn.exec_driver_sql("PRAGMA foreign_keys").scalar(), 1)
                self.assertEqual(
                    conn.exec_driver_sql("PRAGMA journal_mode").scalar(), "wal")
                self.assertEqual(
                    conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            database.dispose()

    def test_p5_mig_pos_02_upgrade_020_to_021_and_idempotent(self) -> None:
        db_path = self.root / "up.db"
        legacy_stems = [
            p.stem for p in sorted(_MIGRATIONS.glob("*.sql"))
            if p.stem <= _LEGACY_LAST
        ]
        legacy_dir = _copy(self.root / "legacy-migrations", legacy_stems)
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=legacy_dir)
            self.assertEqual(database.schema_state()["migrations"], 20)
            _seed_legacy(db_path)
            before = {
                name: _scalar(db_path, f"SELECT COUNT(*) FROM {name}")
                for name in (
                    "agent_identities", "projects", "tasks", "task_revisions",
                    "agent_profiles", "workers", "worker_instances",
                    "task_mandates", "agent_instances", "agent_sessions",
                    "router_inbox", "async_tool_calls",
                )
            }
            database.migrate(migrations_dir=_MIGRATIONS)
            self.assertEqual(
                database.schema_state(),
                {"migrations": 21, "schema_version": _NEW_VERSION},
            )
            after = {
                name: _scalar(db_path, f"SELECT COUNT(*) FROM {name}")
                for name in before
            }
            self.assertEqual(before, after)
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute(
                    "INSERT INTO node_lifecycle_states (node_id, updated_at)"
                    " VALUES ('WRK-L', ?)", (_TS,))
                conn.execute(
                    "INSERT INTO delegation_records (delegation_id, project_id,"
                    " task_id, revision_id, parent_instance_id, child_instance_id,"
                    " parent_mandate_id, child_mandate_id, depth, decision_sha256,"
                    " idempotency_key, created_by, created_at)"
                    " VALUES ('DLG-L','PRJ-L','TSK-L','REV-L','AGI-P','AGI-C',"
                    "'MND-P','MND-C',1,?,'k-dlg-l','AGT-L',?)",
                    ("a" * 64, _TS))
                conn.execute(
                    "INSERT INTO watchdog_findings (finding_id, project_id,"
                    " task_id, agent_instance_id, session_id, async_tool_call_id,"
                    " target_key, finding_kind, idempotency_key, detected_at,"
                    " updated_at)"
                    " VALUES ('WDF-L','PRJ-L','TSK-L','AGI-P','SES-L','CALL-L',"
                    "'instance:AGI-P','heartbeat_lost','k-wdf-l',?,?)",
                    (_TS, _TS))
                conn.execute(
                    "INSERT INTO side_effect_checks (check_id, project_id,"
                    " task_id, async_tool_call_id, agent_instance_id, check_kind,"
                    " expected_state, observed_state, verdict, evidence_ref,"
                    " evidence_sha256, idempotency_key, checked_by, checked_at)"
                    " VALUES ('SEC-L','PRJ-L','TSK-L','CALL-L','AGI-P',"
                    "'remote_state','running','terminated','safe_to_retry',"
                    "'mem://evidence',?,'k-sec-l','AGT-L',?)",
                    ("b" * 64, _TS))
                conn.commit()
                self.assertEqual(
                    conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            finally:
                conn.close()
            counts = {
                "node_lifecycle_states": 1,
                "delegation_records": 1,
                "watchdog_findings": 1,
                "side_effect_checks": 1,
            }
            database.migrate(migrations_dir=_MIGRATIONS)
            for table, expected in counts.items():
                self.assertEqual(
                    _scalar(db_path, f"SELECT COUNT(*) FROM {table}"), expected)
            self.assertEqual(_scalar(db_path, "PRAGMA integrity_check"), "ok")
        finally:
            database.dispose()

    def test_p5_mig_neg_01_legacy_bytes_and_pure_append(self) -> None:
        for name, digest in _MIGRATION_SHA256.items():
            self.assertEqual(
                hashlib.sha256((_MIGRATIONS / name).read_bytes()).hexdigest(),
                digest, name,
            )
        text = (_MIGRATIONS / f"{_NEW_VERSION}.sql").read_text(encoding="utf-8")
        lowered = text.lower()
        self.assertNotIn("alter table", lowered)
        self.assertIsNone(re.search(r"\bdrop\s+(table|index|trigger)\b", lowered))
        self.assertEqual(
            len(list(_MIGRATIONS.glob("*.sql"))), 21,
        )

    def test_p5_mig_neg_02_immutable_and_append_only_triggers(self) -> None:
        db_path = self.root / "trg.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            _seed_legacy(db_path)
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                conn.executescript(
                    f"""
                    INSERT INTO node_lifecycle_states
                      (node_id, lifecycle_state, updated_at)
                    VALUES ('WRK-L', 'online', '{_TS}');
                    INSERT INTO delegation_records
                      (delegation_id, project_id, task_id, revision_id,
                       parent_instance_id, child_instance_id, parent_mandate_id,
                       child_mandate_id, depth, decision_sha256,
                       idempotency_key, created_by, created_at)
                    VALUES ('DLG-1','PRJ-L','TSK-L','REV-L','AGI-P','AGI-C',
                            'MND-P','MND-C',1,'{"a" * 64}','k-dlg-1','AGT-L',
                            '{_TS}');
                    INSERT INTO watchdog_findings
                      (finding_id, project_id, task_id, agent_instance_id,
                       target_key, finding_kind, idempotency_key, detected_at,
                       updated_at)
                    VALUES ('WDF-1','PRJ-L','TSK-L','AGI-P','instance:AGI-P',
                            'heartbeat_lost','k-wdf-1','{_TS}','{_TS}');
                    INSERT INTO watchdog_findings
                      (finding_id, project_id, task_id, agent_instance_id,
                       target_key, finding_kind, idempotency_key, detected_at,
                       updated_at)
                    VALUES ('WDF-2','PRJ-L','TSK-L','AGI-P','instance:AGI-P',
                            'no_progress','k-wdf-2','{_TS}','{_TS}');
                    INSERT INTO side_effect_checks
                      (check_id, project_id, task_id, async_tool_call_id,
                       agent_instance_id, check_kind, expected_state,
                       observed_state, verdict, evidence_ref, evidence_sha256,
                       idempotency_key, checked_by, checked_at)
                    VALUES ('SEC-1','PRJ-L','TSK-L','CALL-L','AGI-P',
                            'remote_state','running','terminated',
                            'safe_to_retry','mem://e','{"b" * 64}','k-sec-1',
                            'AGT-L','{_TS}');
                    """
                )
                conn.commit()
                permitted = (
                    "UPDATE node_lifecycle_states SET lifecycle_state='draining',"
                    " last_state_reason='drain' WHERE node_id='WRK-L'",
                    "UPDATE node_lifecycle_states SET lifecycle_state='online',"
                    " last_state_reason='manual' WHERE node_id='WRK-L'",
                    "UPDATE node_lifecycle_states SET lifecycle_state='offline',"
                    " last_state_reason='heartbeat_timeout' WHERE node_id='WRK-L'",
                    "UPDATE node_lifecycle_states SET lifecycle_state='online',"
                    " last_state_reason='new_boot' WHERE node_id='WRK-L'",
                    "UPDATE node_lifecycle_states SET lifecycle_state='offline',"
                    " last_state_reason='manual' WHERE node_id='WRK-L'",
                    "UPDATE node_lifecycle_states SET share_paused=1,"
                    " share_paused_by='AGT-L', share_paused_at='%s'"
                    " WHERE node_id='WRK-L'" % _TS,
                    "UPDATE delegation_records SET status='closed',"
                    " decision_code='completed', closed_at='%s', version=2"
                    " WHERE delegation_id='DLG-1'" % _TS,
                    "UPDATE watchdog_findings SET status='recovering',"
                    " attempt_count=1, version=2 WHERE finding_id='WDF-1'",
                    "UPDATE watchdog_findings SET status='recovered',"
                    " version=3 WHERE finding_id='WDF-1'",
                    "UPDATE watchdog_findings SET status='blocked',"
                    " blocked_reason='mandate invalid', version=2"
                    " WHERE finding_id='WDF-2'",
                )
                for sql in permitted:
                    conn.execute(sql)
                conn.commit()
                violations = (
                    "UPDATE node_lifecycle_states SET node_id='WRK-X'"
                    " WHERE node_id='WRK-L'",
                    "UPDATE node_lifecycle_states SET lifecycle_state='broken'"
                    " WHERE node_id='WRK-L'",
                    "UPDATE node_lifecycle_states SET lifecycle_state='online',"
                    " last_state_reason='manual' WHERE node_id='WRK-L'",
                    "UPDATE node_lifecycle_states SET share_paused=1,"
                    " share_paused_by=NULL, share_paused_at=NULL"
                    " WHERE node_id='WRK-L'",
                )
                for sql in violations:
                    with self.assertRaises(sqlite3.IntegrityError, msg=sql):
                        conn.execute(sql)
                conn.rollback()
                delegation_violations = (
                    "UPDATE delegation_records SET status='granted'"
                    " WHERE delegation_id='DLG-1'",
                    "UPDATE delegation_records SET child_instance_id='AGI-X'"
                    " WHERE delegation_id='DLG-1'",
                    "UPDATE delegation_records SET decision_sha256='"
                    + "f" * 64 + "' WHERE delegation_id='DLG-1'",
                    "DELETE FROM delegation_records WHERE delegation_id='DLG-1'",
                )
                for sql in delegation_violations:
                    with self.assertRaises(sqlite3.IntegrityError, msg=sql):
                        conn.execute(sql)
                conn.rollback()
                watchdog_violations = (
                    "UPDATE watchdog_findings SET status='open'"
                    " WHERE finding_id='WDF-1'",
                    "UPDATE watchdog_findings SET target_key='task:TSK-L'"
                    " WHERE finding_id='WDF-1'",
                    "UPDATE watchdog_findings SET finding_kind='no_progress'"
                    " WHERE finding_id='WDF-1'",
                    "DELETE FROM watchdog_findings WHERE finding_id='WDF-1'",
                )
                for sql in watchdog_violations:
                    with self.assertRaises(sqlite3.IntegrityError, msg=sql):
                        conn.execute(sql)
                conn.rollback()
                side_effect_violations = (
                    "UPDATE side_effect_checks SET verdict='unsafe'"
                    " WHERE check_id='SEC-1'",
                    "DELETE FROM side_effect_checks WHERE check_id='SEC-1'",
                )
                for sql in side_effect_violations:
                    with self.assertRaises(sqlite3.IntegrityError, msg=sql):
                        conn.execute(sql)
                conn.rollback()
                conn.execute(
                    "INSERT INTO watchdog_findings (finding_id, project_id,"
                    " task_id, target_key, finding_kind, idempotency_key,"
                    " detected_at, updated_at)"
                    " VALUES ('WDF-3','PRJ-L','TSK-L','instance:AGI-P',"
                    "'repeated_call','k-wdf-3',?,?)", (_TS, _TS))
                conn.commit()
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(
                        "INSERT INTO watchdog_findings (finding_id, project_id,"
                        " task_id, target_key, finding_kind, idempotency_key,"
                        " detected_at, updated_at)"
                        " VALUES ('WDF-4','PRJ-L','TSK-L','instance:AGI-P',"
                        "'repeated_call','k-wdf-4',?,?)", (_TS, _TS))
                conn.rollback()
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(
                        "INSERT INTO watchdog_findings (finding_id, project_id,"
                        " target_key, finding_kind, idempotency_key, detected_at,"
                        " updated_at) VALUES ('WDF-5','PRJ-L','task:TSK-L',"
                        "'no_progress','k-wdf-5',?,?)", (_TS, _TS))
                conn.rollback()
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(
                        "UPDATE node_lifecycle_states SET"
                        " max_concurrent_slots_override=8, hard_slot_limit=4"
                        " WHERE node_id='WRK-L'")
                conn.rollback()
            finally:
                conn.close()
        finally:
            database.dispose()

    def test_orm_roundtrip(self) -> None:
        db_path = self.root / "orm.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        engine = create_engine(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            _seed_legacy(db_path)
            with Session(engine) as session:
                session.add(models.NodeLifecycleState(
                    node_id="WRK-L", lifecycle_state="online", share_paused=0,
                    share_paused_by=None, share_paused_at=None,
                    share_pause_reason=None,
                    max_concurrent_slots_override=None, hard_slot_limit=None,
                    last_state_reason=None, updated_at=_TS, version=1))
                session.add(models.DelegationRecord(
                    delegation_id="DLG-O", project_id="PRJ-L", task_id="TSK-L",
                    revision_id="REV-L", parent_instance_id="AGI-P",
                    child_instance_id="AGI-C", parent_mandate_id="MND-P",
                    child_mandate_id="MND-C", depth=1, status="granted",
                    decision_code=None, decision_sha256="a" * 64,
                    requested_budget_json="{}", granted_budget_json="{}",
                    idempotency_key="k-dlg-o", created_by="AGT-L",
                    created_at=_TS, closed_at=None, version=1))
                session.add(models.WatchdogFinding(
                    finding_id="WDF-O", project_id="PRJ-L", task_id="TSK-L",
                    agent_instance_id="AGI-P", session_id="SES-L",
                    async_tool_call_id="CALL-L", target_key="instance:AGI-P",
                    finding_kind="heartbeat_lost", status="open",
                    attempt_count=0, max_retries=3, last_error_code=None,
                    blocked_reason=None, evidence_ref=None, evidence_sha256=None,
                    semantic_diagnosis_ref=None, idempotency_key="k-wdf-o",
                    detected_at=_TS, updated_at=_TS, version=1))
                session.add(models.SideEffectCheck(
                    check_id="SEC-O", project_id="PRJ-L", task_id="TSK-L",
                    async_tool_call_id="CALL-L", agent_instance_id="AGI-P",
                    check_kind="remote_state", expected_state="running",
                    observed_state="terminated", verdict="safe_to_retry",
                    evidence_ref="mem://o", evidence_sha256="b" * 64,
                    idempotency_key="k-sec-o", checked_by="AGT-L",
                    checked_at=_TS))
                session.commit()
            with Session(engine) as session:
                self.assertEqual(
                    session.get(models.NodeLifecycleState, "WRK-L").lifecycle_state,
                    "online")
                self.assertEqual(
                    session.get(models.DelegationRecord, "DLG-O").depth, 1)
                self.assertEqual(
                    session.get(models.WatchdogFinding, "WDF-O").finding_kind,
                    "heartbeat_lost")
                self.assertEqual(
                    session.get(models.SideEffectCheck, "SEC-O").verdict,
                    "safe_to_retry")
        finally:
            engine.dispose()
            database.dispose()


if __name__ == "__main__":
    unittest.main()
