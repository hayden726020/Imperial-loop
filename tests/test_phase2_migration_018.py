"""TR-P2-MIGRATION-ASSERTIONS-001：018 单份纯追加迁移 TDD 验收。

覆盖全新库/017→018 升级/幂等重跑、表列索引入与触发器、
PRAGMA foreign_keys=1/integrity_check/foreign_key_check、
001–017 原始字节零变化与 ORM 往返。全部临时库隔离。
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
_TS = "2026-12-07T00:00:00+00:00"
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
}
_INBOX_COLUMNS = (
    "event_id", "event_type", "seq_id", "sender_actor_id", "permission_source",
    "project_id", "task_id", "reference_refs_json", "scope_key",
    "visibility_scope", "conversation_ref", "idempotency_key", "payload_ref",
    "payload_sha256", "status", "claim_owner", "claim_at", "lease_expires_at",
    "fencing_token", "batch_id", "attempt_count", "last_error_code",
    "created_at", "updated_at", "version",
)
_SESSION_COLUMNS = (
    "router_session_id", "scope_key", "project_id", "visibility_scope",
    "created_at", "version",
)
_INDEXES = ("idx_router_inbox_claim", "idx_router_inbox_lease",
            "idx_router_inbox_batch")
_TRIGGERS = ("trg_router_inbox_identity_immutable",
             "trg_router_scope_sessions_identity_immutable")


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


class Phase2Migration018Test(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="imperial-p2-mig018-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_new_database_reaches_018(self) -> None:
        db_path = self.root / "fresh.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            self.assertEqual(database.schema_state(),
                             {"migrations": 21, "schema_version": _NEW_VERSION})
            inbox = _columns(db_path, "router_inbox")
            for column in _INBOX_COLUMNS:
                self.assertIn(column, inbox, column)
            sessions = _columns(db_path, "router_scope_sessions")
            for column in _SESSION_COLUMNS:
                self.assertIn(column, sessions, column)
            indexes = _objects(db_path, "index")
            for index in _INDEXES:
                self.assertIn(index, indexes)
            triggers = _objects(db_path, "trigger")
            for trigger in _TRIGGERS:
                self.assertIn(trigger, triggers)
            self.assertEqual(_scalar(db_path, "PRAGMA integrity_check"), "ok")
            with database.engine.connect() as _fk_conn:
                self.assertEqual(
                    _fk_conn.exec_driver_sql("PRAGMA foreign_keys").scalar(), 1
                )
                self.assertEqual(
                    _fk_conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall(), []
                )
        finally:
            database.dispose()

    def test_upgrade_017_to_018_and_idempotent(self) -> None:
        db_path = self.root / "up.db"
        legacy_dir = _copy(self.root / "legacy-migrations",
                           [p.stem for p in sorted(_MIGRATIONS.glob("*.sql"))
                            if p.stem <= "017_phase1_lifecycle_and_adr08"])
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=legacy_dir)
            self.assertEqual(database.schema_state()["migrations"], 17)
            report = database.migrate_with_backup(
                backup_dir=self.root / "backup", migrations_dir=_MIGRATIONS)
            self.assertTrue(report["verification"]["ok"])
            self.assertEqual(report["verification"]["foreign_key_violations"], [])
            self.assertEqual(report["schema_state"],
                             {"migrations": 21, "schema_version": _NEW_VERSION})
            database.migrate(migrations_dir=_MIGRATIONS)
            self.assertEqual(_scalar(db_path, "SELECT COUNT(*) FROM router_inbox"), 0)
            self.assertEqual(_scalar(db_path, "PRAGMA integrity_check"), "ok")
        finally:
            database.dispose()

    def test_001_017_bytes_unchanged(self) -> None:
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
                    "INSERT INTO router_scope_sessions (router_session_id, scope_key, project_id, visibility_scope, created_at)"
                    " VALUES ('RSESS-1','rk1/PRJ-1/workbench:AGT-1/personal_private','PRJ-1','personal_private',?)",
                    (_TS,))
                conn.execute(
                    "INSERT INTO router_inbox (event_id, event_type, seq_id, sender_actor_id, permission_source,"
                    " project_id, reference_refs_json, scope_key, visibility_scope, conversation_ref,"
                    " idempotency_key, payload_ref, payload_sha256, created_at, updated_at)"
                    " VALUES ('EVT-1','control',1,'AGT-1','developer','PRJ-1','[]',"
                    "'rk1/PRJ-1/workbench:AGT-1/personal_private','personal_private',"
                    "'workbench:AGT-1','k1','p',?,?,?)",
                    ("a" * 64, _TS, _TS))
                conn.commit()
                for sql in (
                    "UPDATE router_inbox SET event_id='EVT-2' WHERE event_id='EVT-1'",
                    "UPDATE router_inbox SET scope_key='x' WHERE event_id='EVT-1'",
                    "UPDATE router_inbox SET idempotency_key='k2' WHERE event_id='EVT-1'",
                    "UPDATE router_inbox SET created_at='x' WHERE event_id='EVT-1'",
                    "UPDATE router_scope_sessions SET router_session_id='RSESS-2' WHERE router_session_id='RSESS-1'",
                    "UPDATE router_scope_sessions SET scope_key='x' WHERE router_session_id='RSESS-1'",
                ):
                    with self.assertRaises(sqlite3.IntegrityError):
                        conn.execute(sql)
                conn.execute("UPDATE router_inbox SET status='done' WHERE event_id='EVT-1'")
                conn.commit()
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
                session.add(models.Project(id="PRJ-O", name="O", created_at=_TS, updated_at=_TS))
                session.add(models.AgentIdentity(id="AGT-O", name="O", kind="human",
                                                 role="developer", created_at=_TS, updated_at=_TS))
                session.flush()
                session.add(models.RouterScopeSession(
                    router_session_id="RSESS-O",
                    scope_key="rk1/PRJ-O/workbench:AGT-O/personal_private",
                    project_id="PRJ-O", visibility_scope="personal_private", created_at=_TS))
                session.add(models.RouterInbox(
                    event_id="EVT-O", event_type="control", seq_id=1,
                    sender_actor_id="AGT-O", permission_source="developer",
                    project_id="PRJ-O", reference_refs=[], scope_key="rk1/PRJ-O/workbench:AGT-O/personal_private",
                    visibility_scope="personal_private",
                    conversation_ref="workbench:AGT-O", idempotency_key="k1",
                    payload_ref="p", payload_sha256="a" * 64,
                    created_at=_TS, updated_at=_TS))
                session.commit()
            with Session(engine) as session:
                self.assertEqual(session.get(models.RouterInbox, "EVT-O").status, "pending")
                self.assertEqual(session.get(models.RouterScopeSession, "RSESS-O").version, 1)
        finally:
            engine.dispose()
            database.dispose()


if __name__ == "__main__":
    unittest.main()