"""TR-P4-MIGRATION-ASSERTIONS-001：020 单份纯追加迁移 TDD 验收。

覆盖 P4-MIG-POS-01..02 / P4-MIG-NEG-01..02：全新库迁移、019→020 升级与
幂等重跑、7 张旁表列/8 唯一索引/5 查询索引/不可变与 append-only 触发器、
PRAGMA foreign_keys=1/journal_mode=wal/integrity_check/foreign_key_check、
001–019 原始字节零变化、020 零 ALTER/DROP 既有对象与 ORM 往返。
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
_TS = "2026-12-09T00:00:00+00:00"
_NEW_VERSION = "021_phase5_autonomy_selfhealing"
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
}
_TABLES = {
    "memory_artifacts": (
        "artifact_id", "project_id", "task_id", "session_id", "event_id",
        "artifact_kind", "storage_mode", "storage_ref", "storage_sha256",
        "raw_preserved", "byte_size", "token_estimate", "measurement_kind",
        "visibility_scope", "retention_class", "ttl_at", "credential_scan",
        "idempotency_key", "created_by", "created_at", "version",
    ),
    "memory_references": (
        "mem_ref_id", "project_id", "source_artifact_id", "target_object_type",
        "target_object_id", "relation", "created_at",
    ),
    "context_assessments": (
        "assessment_id", "project_id", "task_id", "revision_id",
        "scope_score", "dependency_score", "clarity_score",
        "verification_score", "difficulty", "evidence_complete",
        "policy_version", "superseded_by", "idempotency_key", "created_by",
        "created_at", "version",
    ),
    "session_budget_configs": (
        "config_id", "project_id", "profile_id", "difficulty",
        "context_capacity_tokens", "output_reserve_tokens",
        "soft_compress_ratio", "hard_rotate_ratio", "policy_version",
        "created_by", "created_at", "updated_at", "version",
    ),
    "session_context_states": (
        "session_id", "project_id", "profile_id", "difficulty", "config_id",
        "context_capacity_tokens", "output_reserve_tokens",
        "soft_compress_tokens", "hard_rotate_tokens", "used_tokens",
        "conservative_upper_bound_tokens", "measurement_kind", "state",
        "last_checkpoint_id", "updated_at", "version",
    ),
    "session_checkpoints": (
        "checkpoint_id", "project_id", "session_id", "artifact_id",
        "checkpoint_seq", "idempotency_key", "created_by", "created_at",
        "version",
    ),
    "session_handoff_packets": (
        "handoff_id", "project_id", "task_id", "revision_id", "mandate_id",
        "previous_session_id", "new_session_id", "old_lease_end_proof",
        "goal_acceptance_ref", "git_sha", "changed_refs_json",
        "evidence_refs_json", "unfinished_json", "environment_json",
        "knowledge_refs_json", "spill_refs_json",
        "pending_external_side_effects_json", "credential_scan",
        "recovery_status", "blocked_reason", "idempotency_key", "created_by",
        "created_at", "updated_at", "version",
    ),
}
_UNIQUE_INDEXES = (
    "uq_memory_artifacts_project_idem",
    "uq_memory_references_edge",
    "uq_context_assessments_project_idem",
    "uq_active_assessment_per_task_rev",
    "uq_session_budget_configs_profile_difficulty_policy",
    "uq_session_checkpoints_session_seq",
    "uq_session_checkpoints_project_idem",
    "uq_session_handoff_packets_project_idem",
)
_QUERY_INDEXES = (
    "idx_memory_artifacts_scope",
    "idx_memory_artifacts_task",
    "idx_memory_artifacts_session",
    "idx_memory_references_source",
    "idx_memory_references_target",
)
_TRIGGERS = (
    "trg_memory_artifacts_immutable",
    "trg_memory_artifacts_delete_guard",
    "trg_memory_references_immutable",
    "trg_memory_references_no_delete",
    "trg_context_assessments_immutable",
    "trg_session_budget_configs_immutable",
    "trg_session_context_states_immutable",
    "trg_session_checkpoints_immutable",
    "trg_session_checkpoints_no_delete",
    "trg_session_handoff_packets_immutable",
    "trg_session_handoff_packets_no_delete",
)


def _columns(db_path: Path, table: str) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[1]: row for row in conn.execute(f"PRAGMA table_info({table})")}
    finally:
        conn.close()


def _objects(db_path: Path, kind: str) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[0]: row[1] for row in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = ?", (kind,))}
    finally:
        conn.close()


def _scalar(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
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
            VALUES ('REV-L', 'TSK-L', 1, 'L', 'L', 'AGT-L', '{_TS}', 'c' * 64);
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
            INSERT INTO agent_instances
              (id, project_id, profile_id, node_id, daemon_instance_id,
               created_by, created_at, updated_at)
            VALUES ('AGI-L', 'PRJ-L', 'PRF-L', 'WRK-L', 'WRI-L', 'AGT-L',
                    '{_TS}', '{_TS}');
            INSERT INTO agent_sessions
              (id, project_id, agent_instance_id, profile_id, seq_no,
               executor_kind, opened_at)
            VALUES ('SES-L', 'PRJ-L', 'AGI-L', 'PRF-L', 1, 'local', '{_TS}');
            INSERT INTO router_inbox
              (event_id, event_type, seq_id, sender_actor_id, permission_source,
               project_id, task_id, scope_key, visibility_scope,
               conversation_ref, idempotency_key, payload_ref, payload_sha256,
               created_at, updated_at)
            VALUES ('EVT-L', 'control', 1, 'AGT-L', 'developer', 'PRJ-L',
                    'TSK-L', 'sk/PRJ-L/legacy', 'project_internal',
                    'conv:L', 'k-evt-l', 'mem://event',
                    '{"a" * 64}', '{_TS}', '{_TS}');
            """
        )
        conn.commit()
    finally:
        conn.close()


class Phase4Migration020Test(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p4-mig020-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_new_database_reaches_020(self) -> None:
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
            indexes = _objects(db_path, "index")
            for index in _UNIQUE_INDEXES + _QUERY_INDEXES:
                self.assertIn(index, indexes)
            triggers = _objects(db_path, "trigger")
            for trigger in _TRIGGERS:
                self.assertIn(trigger, triggers)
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

    def test_upgrade_019_to_020_and_idempotent(self) -> None:
        db_path = self.root / "up.db"
        legacy_dir = _copy(
            self.root / "legacy-migrations",
            [p.stem for p in sorted(_MIGRATIONS.glob("*.sql"))
             if p.stem <= "019_phase3_event_communication"],
        )
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=legacy_dir)
            self.assertEqual(database.schema_state()["migrations"], 19)
            _seed_legacy(db_path)
            report = database.migrate_with_backup(
                backup_dir=self.root / "backup", migrations_dir=_MIGRATIONS)
            self.assertTrue(report["verification"]["ok"])
            self.assertEqual(report["verification"]["foreign_key_violations"], [])
            self.assertEqual(
                report["schema_state"],
                {"migrations": 21, "schema_version": _NEW_VERSION},
            )
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute(
                    "INSERT INTO memory_artifacts (artifact_id, project_id,"
                    " task_id, session_id, event_id, artifact_kind, storage_mode,"
                    " storage_ref, storage_sha256, byte_size, measurement_kind,"
                    " visibility_scope, retention_class, idempotency_key,"
                    " created_by, created_at)"
                    " VALUES ('ART-L','PRJ-L','TSK-L','SES-L','EVT-L','raw',"
                    "'inline','mem://legacy',?,16,'estimated','project_internal',"
                    "'task','idem-l','AGT-L',?)", ("d" * 64, _TS))
                conn.execute(
                    "INSERT INTO memory_references (mem_ref_id, project_id,"
                    " source_artifact_id, target_object_type, target_object_id,"
                    " relation, created_at)"
                    " VALUES ('MREF-L','PRJ-L','ART-L','agent_session','SES-L',"
                    "'derived_from',?)", (_TS,))
                conn.execute(
                    "INSERT INTO memory_references (mem_ref_id, project_id,"
                    " source_artifact_id, target_object_type, target_object_id,"
                    " relation, created_at)"
                    " VALUES ('MREF-L2','PRJ-L','ART-L','revision','REV-L',"
                    "'derived_from',?)", (_TS,))
                conn.commit()
                self.assertEqual(
                    conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            finally:
                conn.close()
            fk_targets = {
                row[2] for row in sqlite3.connect(str(db_path)).execute(
                    "PRAGMA foreign_key_list(memory_artifacts)")
            }
            self.assertTrue({"agent_sessions", "router_inbox", "tasks"} <= fk_targets)
            database.migrate(migrations_dir=_MIGRATIONS)
            self.assertEqual(
                _scalar(db_path, "SELECT COUNT(*) FROM memory_artifacts"), 1)
            self.assertEqual(_scalar(db_path, "PRAGMA integrity_check"), "ok")
        finally:
            database.dispose()

    def test_001_019_bytes_unchanged(self) -> None:
        for name, digest in _MIGRATION_SHA256.items():
            self.assertEqual(
                hashlib.sha256((_MIGRATIONS / name).read_bytes()).hexdigest(),
                digest, name,
            )

    def test_020_is_pure_append(self) -> None:
        text = (_MIGRATIONS / f"{_NEW_VERSION}.sql").read_text(encoding="utf-8")
        lowered = text.lower()
        self.assertNotIn("alter table", lowered)
        self.assertIsNone(re.search(r"\bdrop\s+(table|index|trigger)\b", lowered))

    def test_immutable_and_append_only_triggers(self) -> None:
        db_path = self.root / "trg.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            conn = sqlite3.connect(str(db_path))
            try:
                conn.executescript(
                    f"""
                    INSERT INTO memory_artifacts (artifact_id, project_id,
                      artifact_kind, storage_mode, storage_ref, storage_sha256,
                      byte_size, visibility_scope, retention_class,
                      idempotency_key, created_by, created_at)
                    VALUES ('ART-1','PRJ-1','raw','inline','mem://a',?,10,
                      'project_internal','task','k-a','AGT-1','{_TS}');
                    INSERT INTO memory_artifacts (artifact_id, project_id,
                      artifact_kind, storage_mode, storage_ref, storage_sha256,
                      byte_size, visibility_scope, retention_class,
                      idempotency_key, created_by, created_at)
                    VALUES ('ART-R','PRJ-1','recall_view','inline','mem://r',?,
                      10,'project_internal','ephemeral','k-r','AGT-1','{_TS}');
                    INSERT INTO memory_references (mem_ref_id, project_id,
                      source_artifact_id, target_object_type, target_object_id,
                      relation, created_at)
                    VALUES ('MREF-1','PRJ-1','ART-1','task','TSK-1',
                      'derived_from','{_TS}');
                    INSERT INTO context_assessments (assessment_id, project_id,
                      task_id, scope_score, dependency_score, clarity_score,
                      verification_score, difficulty, evidence_complete,
                      policy_version, idempotency_key, created_by, created_at)
                    VALUES ('ASM-1','PRJ-1','TSK-1',1,1,1,1,'D2',1,'pv-1',
                      'k-asm','AGT-1','{_TS}');
                    INSERT INTO session_budget_configs (config_id, project_id,
                      profile_id, difficulty, context_capacity_tokens,
                      output_reserve_tokens, soft_compress_ratio,
                      hard_rotate_ratio, policy_version, created_by,
                      created_at, updated_at)
                    VALUES ('SBC-1','PRJ-1','PRF-1','D2',65536,8192,60,85,
                      'pv-1','AGT-1','{_TS}','{_TS}');
                    INSERT INTO session_checkpoints (checkpoint_id, project_id,
                      session_id, artifact_id, checkpoint_seq, idempotency_key,
                      created_by, created_at)
                    VALUES ('CKP-1','PRJ-1','SES-1','ART-1',1,'k-ckp','AGT-1',
                      '{_TS}');
                    INSERT INTO session_context_states (session_id, project_id,
                      profile_id, difficulty, context_capacity_tokens,
                      output_reserve_tokens, soft_compress_tokens,
                      hard_rotate_tokens, updated_at)
                    VALUES ('SES-1','PRJ-1','PRF-1','D2',65536,8192,39321,
                      55705,'{_TS}');
                    INSERT INTO session_handoff_packets (handoff_id, project_id,
                      previous_session_id, new_session_id, old_lease_end_proof,
                      goal_acceptance_ref, git_sha, idempotency_key,
                      created_by, created_at, updated_at)
                    VALUES ('HND-1','PRJ-1','SES-1','SES-2','lease:none',
                      'goal:1','deadbeef','k-hnd','AGT-1','{_TS}','{_TS}');
                    INSERT INTO session_handoff_packets (handoff_id, project_id,
                      previous_session_id, new_session_id, old_lease_end_proof,
                      goal_acceptance_ref, git_sha, idempotency_key,
                      created_by, created_at, updated_at)
                    VALUES ('HND-2','PRJ-1','SES-1','SES-2','lease:none',
                      'goal:1','deadbeef','k-hnd-2','AGT-1','{_TS}','{_TS}');
                    """.replace("?", "'" + "e" * 64 + "'")
                )
                conn.commit()
                permitted = (
                    "UPDATE memory_artifacts SET storage_mode='spill'"
                    " WHERE artifact_id='ART-1'",
                    "SELECT 1",
                    "UPDATE context_assessments SET superseded_by='ASM-2'"
                    " WHERE assessment_id='ASM-1'",
                    "UPDATE session_context_states SET used_tokens=10"
                    " WHERE session_id='SES-1'",
                    "UPDATE session_handoff_packets SET recovery_status='recovered'"
                    " WHERE handoff_id='HND-1'",
                    "UPDATE session_handoff_packets SET recovery_status='blocked',"
                    " blocked_reason='restore failed' WHERE handoff_id='HND-2'",
                    "DELETE FROM memory_artifacts WHERE artifact_id='ART-R'",
                )
                for sql in permitted:
                    conn.execute(sql)
                conn.commit()
                violations = (
                    "UPDATE memory_artifacts SET storage_mode='inline'"
                    " WHERE artifact_id='ART-1'",
                    "UPDATE memory_artifacts SET project_id='PRJ-2'"
                    " WHERE artifact_id='ART-1'",
                    "UPDATE memory_artifacts SET storage_sha256='"
                    + "f" * 64 + "' WHERE artifact_id='ART-1'",
                    "DELETE FROM memory_artifacts WHERE artifact_id='ART-1'",
                    "UPDATE memory_references SET relation='recall'"
                    " WHERE mem_ref_id='MREF-1'",
                    "DELETE FROM memory_references WHERE mem_ref_id='MREF-1'",
                    "UPDATE context_assessments SET difficulty='D4'"
                    " WHERE assessment_id='ASM-1'",
                    "UPDATE context_assessments SET superseded_by='ASM-3'"
                    " WHERE assessment_id='ASM-1'",
                    "UPDATE context_assessments SET superseded_by=NULL"
                    " WHERE assessment_id='ASM-1'",
                    "UPDATE session_budget_configs SET policy_version='pv-2'"
                    " WHERE config_id='SBC-1'",
                    "UPDATE session_context_states SET context_capacity_tokens=2048"
                    " WHERE session_id='SES-1'",
                    "UPDATE session_context_states SET difficulty='D1'"
                    " WHERE session_id='SES-1'",
                    "UPDATE session_checkpoints SET checkpoint_seq=2"
                    " WHERE checkpoint_id='CKP-1'",
                    "DELETE FROM session_checkpoints WHERE checkpoint_id='CKP-1'",
                    "UPDATE session_handoff_packets SET recovery_status='pending'"
                    " WHERE handoff_id='HND-1'",
                    "UPDATE session_handoff_packets SET new_session_id='SES-9'"
                    " WHERE handoff_id='HND-1'",
                    "DELETE FROM session_handoff_packets WHERE handoff_id='HND-1'",
                )
                for sql in violations:
                    with self.assertRaises(sqlite3.IntegrityError, msg=sql):
                        conn.execute(sql)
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
            with Session(engine) as session:
                session.add(models.MemoryArtifact(
                    artifact_id="ART-O", project_id="PRJ-O", task_id=None,
                    session_id=None, event_id=None, artifact_kind="raw",
                    storage_mode="inline", storage_ref="mem://o",
                    storage_sha256="a" * 64, raw_preserved=1, byte_size=4,
                    token_estimate=None, measurement_kind="unknown",
                    visibility_scope="project_internal", retention_class="task",
                    ttl_at=None, credential_scan="clean", idempotency_key="k-o",
                    created_by="AGT-O", created_at=_TS, version=1))
                session.add(models.MemoryReference(
                    mem_ref_id="MREF-O", project_id="PRJ-O",
                    source_artifact_id="ART-O", target_object_type="task",
                    target_object_id="TSK-O", relation="derived_from",
                    created_at=_TS))
                session.add(models.ContextAssessment(
                    assessment_id="ASM-O", project_id="PRJ-O", task_id="TSK-O",
                    revision_id=None, scope_score=1, dependency_score=1,
                    clarity_score=1, verification_score=1, difficulty="D2",
                    evidence_complete=1, policy_version="pv-o",
                    superseded_by=None, idempotency_key="k-asm-o",
                    created_by="AGT-O", created_at=_TS, version=1))
                session.add(models.SessionBudgetConfig(
                    config_id="SBC-O", project_id="PRJ-O", profile_id="PRF-O",
                    difficulty="D2", context_capacity_tokens=65536,
                    output_reserve_tokens=8192, soft_compress_ratio=60,
                    hard_rotate_ratio=85, policy_version="pv-o",
                    created_by="AGT-O", created_at=_TS, updated_at=_TS,
                    version=1))
                session.add(models.SessionCheckpoint(
                    checkpoint_id="CKP-O", project_id="PRJ-O",
                    session_id="SES-O", artifact_id="ART-O", checkpoint_seq=1,
                    idempotency_key="k-ckp-o", created_by="AGT-O",
                    created_at=_TS, version=1))
                session.add(models.SessionContextState(
                    session_id="SES-O", project_id="PRJ-O", profile_id="PRF-O",
                    difficulty="D2", config_id=None,
                    context_capacity_tokens=65536, output_reserve_tokens=8192,
                    soft_compress_tokens=39321, hard_rotate_tokens=55705,
                    used_tokens=0, conservative_upper_bound_tokens=None,
                    measurement_kind="unknown", state="normal",
                    last_checkpoint_id="CKP-O", updated_at=_TS, version=1))
                session.add(models.SessionHandoffPacket(
                    handoff_id="HND-O", project_id="PRJ-O", task_id=None,
                    revision_id=None, mandate_id=None,
                    previous_session_id="SES-O", new_session_id="SES-P",
                    old_lease_end_proof="lease:absent", goal_acceptance_ref="g",
                    git_sha="deadbeef", changed_refs_json="[]",
                    evidence_refs_json="[]", unfinished_json="[]",
                    environment_json="{}", knowledge_refs_json="[]",
                    spill_refs_json="[]", pending_external_side_effects_json="[]",
                    credential_scan="clean", recovery_status="pending",
                    blocked_reason=None, idempotency_key="k-hnd-o",
                    created_by="AGT-O", created_at=_TS, updated_at=_TS,
                    version=1))
                session.commit()
            with Session(engine) as session:
                self.assertEqual(
                    session.get(models.MemoryArtifact, "ART-O").storage_ref,
                    "mem://o")
                self.assertEqual(
                    session.get(models.MemoryReference, "MREF-O").relation,
                    "derived_from")
                self.assertEqual(
                    session.get(models.ContextAssessment, "ASM-O").difficulty,
                    "D2")
                self.assertEqual(
                    session.get(models.SessionContextState, "SES-O").state,
                    "normal")
                self.assertEqual(
                    session.get(models.SessionHandoffPacket, "HND-O").git_sha,
                    "deadbeef")
        finally:
            engine.dispose()
            database.dispose()


if __name__ == "__main__":
    unittest.main()