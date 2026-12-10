"""TR-P3-MIGRATION-ASSERTIONS-001：019 单份纯追加迁移 TDD 验收。

覆盖全新库/018→019 升级/幂等重跑、6 张旁表列索引入与触发器、
PRAGMA foreign_keys=1/integrity_check/foreign_key_check、
001–018 原始字节零变化与 ORM 往返。全部临时库隔离。
"""
from __future__ import annotations

import hashlib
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
_TS = "2026-12-08T00:00:00+00:00"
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
}
_TABLES = {
    "event_threads": (
        "thread_id", "project_id", "visibility_scope", "thread_kind",
        "thread_key", "created_at", "version",
    ),
    "event_thread_events": (
        "event_id", "thread_id", "project_id", "visibility_scope", "linked_at",
    ),
    "event_subscriptions": (
        "subscription_id", "thread_id", "subscriber_actor_id", "project_id",
        "visibility_scope", "mandate_id", "status", "created_by", "created_at",
        "updated_at", "version",
    ),
    "event_deliveries": (
        "delivery_id", "event_id", "subscription_id", "project_id", "status",
        "attempt_count", "idempotency_key", "claim_owner", "claim_at",
        "lease_expires_at", "next_retry_at", "fencing_token", "last_error_code",
        "created_at", "updated_at", "version",
    ),
    "event_references": (
        "ref_id", "project_id", "source_event_id", "source_object_type",
        "source_object_id", "target_object_type", "target_object_id",
        "relation", "created_at",
    ),
    "async_tool_calls": (
        "call_id", "project_id", "event_id", "task_id", "agent_instance_id",
        "session_id", "tool_name", "status", "request_ref", "request_sha256",
        "result_ref", "result_sha256", "cancel_requested_at", "fencing_token",
        "idempotency_key", "created_at", "updated_at", "version",
    ),
}
_UNIQUE_INDEXES = (
    "uq_event_threads_project_key",
    "uq_event_subscriptions_thread_actor",
    "uq_event_deliveries_subscription_event",
    "uq_event_references_edge",
    "uq_async_tool_calls_project_idem",
)
_QUERY_INDEXES = (
    "idx_event_deliveries_claim",
    "idx_event_deliveries_event",
    "idx_event_references_source",
    "idx_event_references_target",
    "idx_async_tool_calls_event",
    "idx_async_tool_calls_status",
)
_TRIGGERS = (
    "trg_event_threads_identity_immutable",
    "trg_event_thread_events_identity_immutable",
    "trg_event_subscriptions_identity_immutable",
    "trg_event_deliveries_identity_immutable",
    "trg_async_tool_calls_identity_immutable",
    "trg_event_references_append_only",
    "trg_event_references_no_delete",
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


class Phase3Migration019Test(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p3-mig019-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_new_database_reaches_019(self) -> None:
        db_path = self.root / "fresh.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            self.assertEqual(
                database.schema_state(),
                {"migrations": 21, "schema_version": _NEW_VERSION},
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
            with database.engine.connect() as _fk_conn:
                self.assertEqual(
                    _fk_conn.exec_driver_sql("PRAGMA foreign_keys").scalar(), 1)
                self.assertEqual(
                    _fk_conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            database.dispose()

    def test_upgrade_018_to_019_and_idempotent(self) -> None:
        db_path = self.root / "up.db"
        legacy_dir = _copy(
            self.root / "legacy-migrations",
            [p.stem for p in sorted(_MIGRATIONS.glob("*.sql"))
             if p.stem <= "018_phase2_runtime_router_gui"],
        )
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=legacy_dir)
            self.assertEqual(database.schema_state()["migrations"], 18)
            report = database.migrate_with_backup(
                backup_dir=self.root / "backup", migrations_dir=_MIGRATIONS)
            self.assertTrue(report["verification"]["ok"])
            self.assertEqual(report["verification"]["foreign_key_violations"], [])
            self.assertEqual(
                report["schema_state"],
                {"migrations": 21, "schema_version": _NEW_VERSION},
            )
            database.migrate(migrations_dir=_MIGRATIONS)
            self.assertEqual(_scalar(db_path, "SELECT COUNT(*) FROM event_threads"), 0)
            self.assertEqual(_scalar(db_path, "PRAGMA integrity_check"), "ok")
        finally:
            database.dispose()

    def test_001_018_bytes_unchanged(self) -> None:
        for name, digest in _MIGRATION_SHA256.items():
            self.assertEqual(
                hashlib.sha256((_MIGRATIONS / name).read_bytes()).hexdigest(),
                digest, name,
            )

    def test_identity_columns_immutable(self) -> None:
        db_path = self.root / "trg.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute(
                    "INSERT INTO agent_identities (id, name, kind, role, created_at, updated_at)"
                    " VALUES ('AGT-1','a','human','developer',?,?)", (_TS, _TS))
                conn.execute(
                    "INSERT INTO projects (id, name, description, status, created_at, updated_at, version)"
                    " VALUES ('PRJ-1','p','','active',?,?,1)", (_TS, _TS))
                conn.execute(
                    "INSERT INTO router_inbox (event_id, event_type, seq_id, sender_actor_id,"
                    " permission_source, project_id, reference_refs_json, scope_key,"
                    " visibility_scope, conversation_ref, idempotency_key, payload_ref,"
                    " payload_sha256, created_at, updated_at)"
                    " VALUES ('EVT-1','control',1,'AGT-1','developer','PRJ-1','[]',"
                    "'rk1/PRJ-1/channel:CHN-1/project_internal','project_internal',"
                    "'channel:CHN-1','k1','p',?,?,?)", ("a" * 64, _TS, _TS))
                conn.execute(
                    "INSERT INTO event_threads (thread_id, project_id, visibility_scope,"
                    " thread_kind, thread_key, created_at, version)"
                    " VALUES ('THR-1','PRJ-1','project_internal','channel','tk-1',?,1)",
                    (_TS,))
                conn.execute(
                    "INSERT INTO event_thread_events (event_id, thread_id, project_id,"
                    " visibility_scope, linked_at) VALUES ('EVT-1','THR-1','PRJ-1',"
                    "'project_internal',?)", (_TS,))
                conn.execute(
                    "INSERT INTO event_subscriptions (subscription_id, thread_id,"
                    " subscriber_actor_id, project_id, visibility_scope, mandate_id,"
                    " status, created_by, created_at, updated_at, version)"
                    " VALUES ('SUB-1','THR-1','AGT-1','PRJ-1','project_internal',NULL,"
                    "'active','AGT-1',?,?,1)", (_TS, _TS))
                conn.execute(
                    "INSERT INTO event_deliveries (delivery_id, event_id, subscription_id,"
                    " project_id, status, attempt_count, idempotency_key, claim_owner,"
                    " claim_at, lease_expires_at, next_retry_at, fencing_token,"
                    " last_error_code, created_at, updated_at, version)"
                    " VALUES ('DEL-1','EVT-1','SUB-1','PRJ-1','pending',0,'dk1',NULL,"
                    " NULL,NULL,NULL,0,NULL,?,?,1)", (_TS, _TS))
                conn.execute(
                    "INSERT INTO event_references (ref_id, project_id, source_event_id,"
                    " source_object_type, source_object_id, target_object_type,"
                    " target_object_id, relation, created_at)"
                    " VALUES ('REF-1','PRJ-1','EVT-1','event','EVT-1','thread','THR-1',"
                    "'thread',?)", (_TS,))
                conn.execute(
                    "INSERT INTO async_tool_calls (call_id, project_id, event_id, task_id,"
                    " agent_instance_id, session_id, tool_name, status, request_ref,"
                    " request_sha256, result_ref, result_sha256, cancel_requested_at,"
                    " fencing_token, idempotency_key, created_at, updated_at, version)"
                    " VALUES ('CALL-1','PRJ-1','EVT-1',NULL,NULL,NULL,'tool','pending',"
                    "'rq',?,NULL,NULL,NULL,1,'ck1',?,?,1)",
                    ("b" * 64, _TS, _TS))
                conn.commit()
                violations = (
                    "UPDATE event_threads SET project_id='PRJ-2' WHERE thread_id='THR-1'",
                    "UPDATE event_thread_events SET visibility_scope='channel_public'"
                    " WHERE event_id='EVT-1'",
                    "UPDATE event_subscriptions SET project_id='PRJ-2'"
                    " WHERE subscription_id='SUB-1'",
                    "UPDATE event_deliveries SET project_id='PRJ-2' WHERE delivery_id='DEL-1'",
                    "UPDATE async_tool_calls SET event_id='EVT-2' WHERE call_id='CALL-1'",
                    "UPDATE event_references SET relation='causal' WHERE ref_id='REF-1'",
                    "DELETE FROM event_references WHERE ref_id='REF-1'",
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
                session.add(models.Project(id="PRJ-O", name="O", created_at=_TS,
                                           updated_at=_TS))
                session.add(models.AgentIdentity(id="AGT-O", name="O", kind="human",
                                                 role="developer", created_at=_TS,
                                                 updated_at=_TS))
                session.flush()
                session.add(models.EventThread(
                    thread_id="THR-O", project_id="PRJ-O",
                    visibility_scope="project_internal", thread_kind="channel",
                    thread_key="tk-o", created_at=_TS, version=1))
                session.add(models.EventReference(
                    ref_id="REF-O", project_id="PRJ-O", source_event_id=None,
                    source_object_type="thread", source_object_id="THR-O",
                    target_object_type="task", target_object_id="TSK-O",
                    relation="thread", created_at=_TS))
                session.commit()
            with Session(engine) as session:
                self.assertEqual(
                    session.get(models.EventThread, "THR-O").thread_key, "tk-o")
                self.assertEqual(
                    session.get(models.EventReference, "REF-O").relation, "thread")
        finally:
            engine.dispose()
            database.dispose()


if __name__ == "__main__":
    unittest.main()
