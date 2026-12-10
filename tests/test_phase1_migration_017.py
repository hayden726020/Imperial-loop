"""TR-P1-MIGRATION-ASSERTIONS-002 017 单份纯追加迁移 TDD 验收测试。

覆盖：全新库与含 P0–P3、人类/非人类任务及旧活跃租约的 001–016 旧库经
migrate_with_backup 无损升至 017 且幂等重跑；完整性/外键校验；全部新增列、
5 张新表、索引与触发器；存量回填；initiator 不可变；append-only 准入表；
自主策略数据库级硬 CHECK；无主待认领部分唯一索引；ORM 读写往返；
001–016 原始字节零变化。

全部临时库与备份用 tempfile 隔离，零仓库写入。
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
_TS = "2026-12-03T00:00:00+00:00"
_NEW_VERSION = "021_phase5_autonomy_selfhealing"
_NEW_TABLES = (
    "capability_evidence_records",
    "runtime_capability_admissions",
    "scheduler_fairness_states",
    "project_autonomous_policies",
    "unowned_claim_queue",
)
_TASK_NEW_COLUMNS = (
    "paused_from_status",
    "pause_reason",
    "cancellation_state",
    "cancel_requested_at",
    "cancel_terminated_at",
    "cancel_side_effects_json",
    "priority_band",
    "target_merge_risk",
    "target_release_risk",
    "initiator_id",
    "current_owner_id",
    "origin_type",
    "origin_ref",
    "owner_version",
)
_LEASE_NEW_COLUMNS = ("mandate_id", "budget_reservation_id")
_QUEUE_NEW_COLUMNS = ("priority_band", "starvation_promoted")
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
}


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


def _columns(db_path: Path, table: str) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {
            row[1]: row
            for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
    finally:
        conn.close()


def _objects(db_path: Path, kind: str) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {
            row[0]: row[1]
            for row in conn.execute(
                "SELECT name, sql FROM sqlite_master WHERE type = ?", (kind,)
            ).fetchall()
        }
    finally:
        conn.close()


def _legacy_stems() -> list[str]:
    return [
        path.stem
        for path in sorted(_MIGRATIONS.glob("*.sql"))
        if path.stem <= "016_phase1_budget_engine"
    ]


def _copy_migrations(dest: Path, stems: list[str]) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    for stem in stems:
        source = _MIGRATIONS / f"{stem}.sql"
        (dest / source.name).write_bytes(source.read_bytes())
    return dest


def _seed_legacy_rows(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            f"""
            INSERT INTO agent_identities (id, name, kind, role, created_at, updated_at)
            VALUES
              ('AGT-HUMAN', 'Human One', 'human', 'developer', '{_TS}', '{_TS}'),
              ('AGT-HUMAN2', 'Human Two', 'human', 'developer', '{_TS}', '{_TS}'),
              ('AGT-AGENT', 'Agent One', 'agent', 'agent_service', '{_TS}', '{_TS}');

            INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
            VALUES ('PRJ-LEGACY', 'Legacy Project', 'legacy', 'active', '{_TS}', '{_TS}', 1);

            INSERT INTO tasks
              (id, project_id, title, goal, priority, difficulty, lifecycle_status,
               execution_status, test_status, merge_status, release_status,
               current_revision_id, current_revision_no, version, created_at,
               updated_at, created_by, owner_actor_id)
            VALUES
              ('TSK-P0', 'PRJ-LEGACY', 'P0', 'goal', 'P0', 'D2', 'ready', 'pending',
               'pending', 'not_applicable', 'not_applicable', 'REV-P0', 1, 1,
               '{_TS}', '{_TS}', 'AGT-HUMAN', 'AGT-HUMAN'),
              ('TSK-P1', 'PRJ-LEGACY', 'P1', 'goal', 'P1', 'D2', 'ready', 'pending',
               'pending', 'not_applicable', 'not_applicable', 'REV-P1', 1, 1,
               '{_TS}', '{_TS}', 'AGT-HUMAN', 'AGT-HUMAN'),
              ('TSK-P2', 'PRJ-LEGACY', 'P2', 'goal', 'P2', 'D2', 'ready', 'pending',
               'pending', 'not_applicable', 'not_applicable', 'REV-P2', 1, 1,
               '{_TS}', '{_TS}', 'AGT-HUMAN', 'AGT-HUMAN'),
              ('TSK-P3', 'PRJ-LEGACY', 'P3', 'goal', 'P3', 'D2', 'ready', 'pending',
               'pending', 'not_applicable', 'not_applicable', 'REV-P3', 1, 1,
               '{_TS}', '{_TS}', 'AGT-HUMAN', 'AGT-HUMAN'),
              ('TSK-AGT', 'PRJ-LEGACY', 'AGENT', 'goal', 'P1', 'D2', 'ready',
               'pending', 'pending', 'not_applicable', 'not_applicable',
               'REV-AGT', 1, 1, '{_TS}', '{_TS}', 'AGT-AGENT', NULL),
              ('TSK-AGT-OWN', 'PRJ-LEGACY', 'AGENT OWNER', 'goal', 'P1', 'D2',
               'ready', 'pending', 'pending', 'not_applicable',
               'not_applicable', 'REV-AGT-OWN', 1, 1, '{_TS}', '{_TS}',
               'AGT-AGENT', 'AGT-HUMAN2');

            INSERT INTO task_revisions
              (id, task_id, revision_no, title, goal, constraints_json,
               acceptance_json, created_by, created_at, content_hash)
            VALUES
              ('REV-P0', 'TSK-P0', 1, 'P0', 'goal', '[]', '[]', 'AGT-HUMAN', '{_TS}', 'h-p0'),
              ('REV-P1', 'TSK-P1', 1, 'P1', 'goal', '[]', '[]', 'AGT-HUMAN', '{_TS}', 'h-p1'),
              ('REV-P2', 'TSK-P2', 1, 'P2', 'goal', '[]', '[]', 'AGT-HUMAN', '{_TS}', 'h-p2'),
              ('REV-P3', 'TSK-P3', 1, 'P3', 'goal', '[]', '[]', 'AGT-HUMAN', '{_TS}', 'h-p3'),
              ('REV-AGT', 'TSK-AGT', 1, 'AGENT', 'goal', '[]', '[]', 'AGT-AGENT', '{_TS}', 'h-ag'),
              ('REV-AGT-OWN', 'TSK-AGT-OWN', 1, 'AGENT OWNER', 'goal', '[]', '[]',
               'AGT-AGENT', '{_TS}', 'h-ag-own');

            INSERT INTO workers
              (id, name, status, capabilities_json, resource_limits_json,
               registered_at, last_seen_at, version)
            VALUES ('WRK-LEGACY', 'legacy-worker', 'offline', '[]', '{{}}',
                    '{_TS}', '{_TS}', 1);

            INSERT INTO worker_instances
              (instance_id, worker_id, boot_id, status, capabilities_json,
               resource_limits_json, last_metrics_json, started_at,
               last_heartbeat_at, stopped_at, version)
            VALUES ('INS-LEGACY', 'WRK-LEGACY', 'boot-legacy', 'offline', '[]',
                    '{{}}', '{{}}', '{_TS}', '{_TS}', NULL, 1);

            INSERT INTO execution_attempts
              (id, task_id, revision_id, worker_id, agent_id, lease_id, status,
               attempt_no, started_at, finished_at, evidence_json,
               idempotency_key, created_at)
            VALUES ('ATT-P0', 'TSK-P0', 'REV-P0', 'WRK-LEGACY', 'AGT-HUMAN',
                    'LSE-LEGACY', 'running', 1, '{_TS}', NULL, '{{}}',
                    'att-p0', '{_TS}');

            INSERT INTO execution_leases
              (lease_id, task_id, revision_id, attempt_id, worker_id,
               worker_instance_id, epoch, status, acquired_at, renewed_at,
               expires_at, released_at, revoked_at, revoked_reason, created_by,
               version)
            VALUES ('LSE-LEGACY', 'TSK-P0', 'REV-P0', 'ATT-P0', 'WRK-LEGACY',
                    'INS-LEGACY', 1, 'active', '{_TS}', NULL, '{_TS}', NULL,
                    NULL, NULL, 'AGT-HUMAN', 1);

            INSERT INTO worker_pool_queue
              (id, project_id, task_id, revision_id, revision_no, priority,
               status, enqueued_at, requeue_count, created_by, version)
            VALUES
              ('WQ-P0', 'PRJ-LEGACY', 'TSK-P1', 'REV-P1', 1, 'P0', 'queued',
               '{_TS}', 0, 'AGT-HUMAN', 1),
              ('WQ-P1', 'PRJ-LEGACY', 'TSK-P2', 'REV-P2', 1, 'P1', 'queued',
               '{_TS}', 0, 'AGT-HUMAN', 1),
              ('WQ-P2', 'PRJ-LEGACY', 'TSK-P3', 'REV-P3', 1, 'P2', 'queued',
               '{_TS}', 0, 'AGT-HUMAN', 1);
            """
        )
        conn.commit()
    finally:
        conn.close()


class Phase1Migration017Test(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p1-mig017-", ignore_cleanup_errors=True
        )
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _fresh_database(self, name: str = "fresh") -> tuple[Database, Path]:
        db_path = self.root / f"{name}.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        database.migrate(migrations_dir=_MIGRATIONS)
        return database, db_path

    def _upgraded_legacy_database(
        self, name: str = "legacy"
    ) -> tuple[Database, Path, dict]:
        db_path = self.root / f"{name}.db"
        legacy_dir = _copy_migrations(
            self.root / f"{name}-migrations", _legacy_stems()
        )
        database = Database(f"sqlite:///{db_path.as_posix()}")
        database.migrate(migrations_dir=legacy_dir)
        self.assertEqual(database.schema_state()["migrations"], 16)
        _seed_legacy_rows(db_path)
        report = database.migrate_with_backup(
            backup_dir=self.root / f"{name}-backup",
            migrations_dir=_MIGRATIONS,
        )
        return database, db_path, report

    def test_new_database_reaches_017_with_all_ddl(self) -> None:
        database, db_path = self._fresh_database()
        try:
            self.assertEqual(
                database.schema_state(),
                {"migrations": 21, "schema_version": _NEW_VERSION},
            )
            task_columns = _columns(db_path, "tasks")
            for column in _TASK_NEW_COLUMNS:
                self.assertIn(column, task_columns)
            lease_columns = _columns(db_path, "execution_leases")
            for column in _LEASE_NEW_COLUMNS:
                self.assertIn(column, lease_columns)
            queue_columns = _columns(db_path, "worker_pool_queue")
            for column in _QUEUE_NEW_COLUMNS:
                self.assertIn(column, queue_columns)

            tables = _objects(db_path, "table")
            for table in _NEW_TABLES:
                self.assertIn(table, tables)
            indexes = _objects(db_path, "index")
            for index in (
                "idx_cap_evidence_match",
                "idx_pool_queue_v2_band",
                "uq_active_unowned_claim_per_task",
            ):
                self.assertIn(index, indexes)
            triggers = _objects(db_path, "trigger")
            for trigger in (
                "trg_tasks_initiator_immutable",
                "trg_runtime_capability_admissions_no_update",
                "trg_runtime_capability_admissions_no_delete",
            ):
                self.assertIn(trigger, triggers)

            self.assertEqual(
                _scalar(db_path, "PRAGMA integrity_check"), "ok"
            )
            self.assertEqual(_rows(db_path, "PRAGMA foreign_key_check"), [])
        finally:
            database.dispose()

    def test_legacy_001_016_upgrade_preserves_rows_and_backfills(self) -> None:
        database, db_path, report = self._upgraded_legacy_database()
        try:
            self.assertEqual(
                report["schema_state"],
                {"migrations": 21, "schema_version": _NEW_VERSION},
            )
            self.assertTrue(report["verification"]["ok"])
            self.assertEqual(report["verification"]["foreign_key_violations"], [])
            self.assertIsNotNone(report["backup"])

            self.assertEqual(
                _scalar(db_path, "SELECT COUNT(*) FROM tasks"), 6
            )
            self.assertEqual(
                _scalar(
                    db_path, "SELECT title FROM tasks WHERE id = 'TSK-P0'"
                ),
                "P0",
            )
            self.assertEqual(
                _scalar(
                    db_path,
                    "SELECT priority FROM worker_pool_queue WHERE id = 'WQ-P0'",
                ),
                "P0",
            )

            bands = dict(
                _rows(db_path, "SELECT id, priority_band FROM tasks")
            )
            self.assertEqual(bands["TSK-P0"], "urgent")
            self.assertEqual(bands["TSK-P1"], "normal")
            self.assertEqual(bands["TSK-P2"], "normal")
            self.assertEqual(bands["TSK-P3"], "background")
            self.assertEqual(bands["TSK-AGT"], "normal")

            queue_bands = dict(
                _rows(
                    db_path,
                    "SELECT priority, priority_band FROM worker_pool_queue",
                )
            )
            self.assertEqual(queue_bands["P0"], "urgent")
            self.assertEqual(queue_bands["P1"], "normal")
            self.assertEqual(queue_bands["P2"], "normal")

            owners = {
                row[0]: row[1:]
                for row in _rows(
                    db_path,
                    "SELECT id, initiator_id, current_owner_id FROM tasks",
                )
            }
            self.assertEqual(owners["TSK-P0"], ("AGT-HUMAN", "AGT-HUMAN"))
            self.assertEqual(owners["TSK-AGT"], (None, None))
            self.assertEqual(
                owners["TSK-AGT-OWN"], (None, "AGT-HUMAN2")
            )

            self.assertEqual(
                _scalar(
                    db_path,
                    "SELECT mandate_id FROM execution_leases WHERE lease_id = 'LSE-LEGACY'",
                ),
                None,
            )
            self.assertEqual(
                _scalar(
                    db_path,
                    "SELECT cancellation_state FROM tasks WHERE id = 'TSK-P0'",
                ),
                "none",
            )
            self.assertEqual(
                _scalar(
                    db_path,
                    "SELECT origin_type FROM tasks WHERE id = 'TSK-P0'",
                ),
                "human",
            )
            self.assertEqual(
                _scalar(
                    db_path,
                    "SELECT owner_version FROM tasks WHERE id = 'TSK-P0'",
                ),
                1,
            )

            board = database.migrate(migrations_dir=_MIGRATIONS)
            self.assertIsNone(board)
            self.assertEqual(
                database.schema_state(),
                {"migrations": 21, "schema_version": _NEW_VERSION},
            )
            self.assertEqual(
                len(
                    [
                        column
                        for column in _columns(db_path, "tasks")
                        if column == "priority_band"
                    ]
                ),
                1,
            )
        finally:
            database.dispose()

    def test_001_016_bytes_unchanged(self) -> None:
        for name, digest in _MIGRATION_SHA256.items():
            self.assertEqual(
                hashlib.sha256((_MIGRATIONS / name).read_bytes()).hexdigest(),
                digest,
                name,
            )

    def test_initiator_immutable_trigger(self) -> None:
        database, db_path, _ = self._upgraded_legacy_database("trg")
        try:
            conn = sqlite3.connect(str(db_path))
            try:
                with self.assertRaises(sqlite3.IntegrityError) as ctx:
                    conn.execute(
                        "UPDATE tasks SET initiator_id = 'AGT-HUMAN2' "
                        "WHERE id = 'TSK-P0'"
                    )
                self.assertIn("initiator_id is immutable", str(ctx.exception))
                with self.assertRaises(sqlite3.IntegrityError) as ctx:
                    conn.execute(
                        "UPDATE tasks SET initiator_id = NULL "
                        "WHERE id = 'TSK-P0'"
                    )
                self.assertIn("initiator_id is immutable", str(ctx.exception))
                with self.assertRaises(sqlite3.IntegrityError) as ctx:
                    conn.execute(
                        "UPDATE tasks SET initiator_id = 'AGT-HUMAN' "
                        "WHERE id = 'TSK-AGT'"
                    )
                self.assertIn("initiator_id is immutable", str(ctx.exception))
                conn.execute(
                    "UPDATE tasks SET title = 'renamed' WHERE id = 'TSK-P0'"
                )
                conn.commit()
                self.assertEqual(
                    _scalar(
                        db_path,
                        "SELECT title FROM tasks WHERE id = 'TSK-P0'",
                    ),
                    "renamed",
                )
            finally:
                conn.close()
        finally:
            database.dispose()

    def test_runtime_capability_admissions_is_append_only(self) -> None:
        database, db_path = self._fresh_database("adm")
        try:
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute(
                    "INSERT INTO runtime_capability_admissions "
                    "(id, project_id, task_id, revision_id, profile_id, "
                    "agent_instance_id, mandate_id, executor_kind, model_id, "
                    "env_fingerprint, verdict, decision_sha256, created_by, "
                    "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        "RCA-1",
                        "PRJ-x",
                        "TSK-x",
                        "REV-x",
                        "PRF-x",
                        "AIN-x",
                        "MND-x",
                        "codex_cli",
                        "model-x",
                        "env-x",
                        "admitted",
                        "a" * 64,
                        "AGT-x",
                        _TS,
                    ),
                )
                conn.commit()
                with self.assertRaises(sqlite3.IntegrityError) as ctx:
                    conn.execute(
                        "UPDATE runtime_capability_admissions "
                        "SET verdict = 'denied' WHERE id = 'RCA-1'"
                    )
                self.assertIn("append-only", str(ctx.exception))
                with self.assertRaises(sqlite3.IntegrityError) as ctx:
                    conn.execute(
                        "DELETE FROM runtime_capability_admissions "
                        "WHERE id = 'RCA-1'"
                    )
                self.assertIn("append-only", str(ctx.exception))
            finally:
                conn.close()
        finally:
            database.dispose()

    def test_project_autonomous_policy_hard_checks(self) -> None:
        database, db_path = self._fresh_database("pap")
        try:
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute(
                    "INSERT INTO project_autonomous_policies "
                    "(id, project_id, max_calls, max_total_tokens, "
                    "approved_by_human_id, created_at, updated_at) "
                    "VALUES ('PAP-1', 'PRJ-x', 5, 1000, 'AGT-x', ?, ?)",
                    (_TS, _TS),
                )
                conn.commit()
                for column, value in (
                    ("max_difficulty", "D3"),
                    ("max_merge_risk", "M2"),
                    ("max_merge_risk", "M3"),
                    ("max_release_risk", "R2"),
                    ("max_release_risk", "R3"),
                ):
                    with self.assertRaises(sqlite3.IntegrityError):
                        conn.execute(
                            f"UPDATE project_autonomous_policies "
                            f"SET {column} = ? WHERE id = 'PAP-1'",
                            (value,),
                        )
                self.assertEqual(
                    _scalar(
                        db_path,
                        "SELECT max_difficulty || '/' || max_merge_risk || "
                        "'/' || max_release_risk "
                        "FROM project_autonomous_policies WHERE id = 'PAP-1'",
                    ),
                    "D2/M1/R0",
                )
            finally:
                conn.close()
        finally:
            database.dispose()

    def test_unowned_claim_partial_unique_index(self) -> None:
        database, db_path = self._fresh_database("ucq")
        try:
            conn = sqlite3.connect(str(db_path))
            try:
                insert = (
                    "INSERT INTO unowned_claim_queue "
                    "(id, project_id, task_id, revision_id, escalation_reason, "
                    "cabinet_report_id, status, escalated_at, timeout_at) "
                    "VALUES (?, 'PRJ-x', 'TSK-x', 'REV-x', 'task_blocked', "
                    "'CR-x', ?, ?, ?)"
                )
                conn.execute(insert, ("UCQ-1", "awaiting_claim", _TS, _TS))
                conn.commit()
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(insert, ("UCQ-2", "awaiting_claim", _TS, _TS))
                conn.execute(
                    "UPDATE unowned_claim_queue SET status = 'cancelled' "
                    "WHERE id = 'UCQ-1'"
                )
                conn.commit()
                conn.execute(insert, ("UCQ-3", "awaiting_claim", _TS, _TS))
                conn.commit()
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(
                        insert, ("UCQ-4", "timed_out_suspended", _TS, _TS)
                    )
            finally:
                conn.close()
        finally:
            database.dispose()

    def test_orm_roundtrip_for_new_columns_and_tables(self) -> None:
        database, db_path = self._fresh_database("orm")
        engine = create_engine(f"sqlite:///{db_path.as_posix()}")
        try:
            with Session(engine) as session:
                session.add(
                    models.Project(
                        id="PRJ-ORM",
                        name="ORM Project",
                        created_at=_TS,
                        updated_at=_TS,
                    )
                )
                session.flush()
                task = models.Task(
                    id="TSK-ORM",
                    project_id="PRJ-ORM",
                    title="ORM",
                    goal="roundtrip",
                    priority="P1",
                    difficulty="D2",
                    created_at=_TS,
                    updated_at=_TS,
                )
                session.add(task)
                session.flush()
                self.assertEqual(task.cancellation_state, "none")
                self.assertEqual(task.priority_band, "normal")
                self.assertEqual(task.target_merge_risk, "M1")
                self.assertEqual(task.target_release_risk, "R0")
                self.assertEqual(task.origin_type, "human")
                self.assertEqual(task.owner_version, 1)

                session.add(
                    models.SchedulerFairnessState(
                        project_id="PRJ-ORM", updated_at=_TS
                    )
                )
                session.add(
                    models.ProjectAutonomousPolicy(
                        id="PAP-ORM",
                        project_id="PRJ-ORM",
                        max_calls=5,
                        max_total_tokens=1000,
                        approved_by_human_id="AGT-x",
                        created_at=_TS,
                        updated_at=_TS,
                    )
                )
                session.add(
                    models.CapabilityEvidenceRecord(
                        id="CEV-ORM",
                        project_id="PRJ-ORM",
                        profile_id="PRF-x",
                        capability_key="code_edit",
                        executor_kind="codex_cli",
                        model_id="model-x",
                        env_fingerprint="env-x",
                        safety_test_passed=1,
                        evidence_ref="ref",
                        evidence_sha256="a" * 64,
                        verified_by="AGT-x",
                        verified_at=_TS,
                    )
                )
                session.add(
                    models.RuntimeCapabilityAdmission(
                        id="RCA-ORM",
                        project_id="PRJ-ORM",
                        task_id="TSK-ORM",
                        revision_id="REV-x",
                        profile_id="PRF-x",
                        agent_instance_id="AIN-x",
                        mandate_id="MND-x",
                        executor_kind="codex_cli",
                        model_id="model-x",
                        env_fingerprint="env-x",
                        verdict="admitted",
                        decision_sha256="b" * 64,
                        created_by="AGT-x",
                        created_at=_TS,
                    )
                )
                session.add(
                    models.UnownedClaimQueue(
                        id="UCQ-ORM",
                        project_id="PRJ-ORM",
                        task_id="TSK-ORM",
                        revision_id="REV-x",
                        escalation_reason="task_blocked",
                        cabinet_report_id="CR-x",
                        escalated_at=_TS,
                        timeout_at=_TS,
                    )
                )
                session.commit()

            with Session(engine) as session:
                self.assertEqual(
                    session.get(models.Task, "TSK-ORM").title, "ORM"
                )
                fairness = session.get(
                    models.SchedulerFairnessState, "PRJ-ORM"
                )
                self.assertEqual(fairness.max_non_background_streak, 4)
                self.assertEqual(
                    session.get(
                        models.ProjectAutonomousPolicy, "PAP-ORM"
                    ).max_merge_risk,
                    "M1",
                )
                self.assertEqual(
                    session.get(
                        models.CapabilityEvidenceRecord, "CEV-ORM"
                    ).status,
                    "verified",
                )
                self.assertEqual(
                    session.get(
                        models.RuntimeCapabilityAdmission, "RCA-ORM"
                    ).verdict,
                    "admitted",
                )
                self.assertEqual(
                    session.get(models.UnownedClaimQueue, "UCQ-ORM").status,
                    "awaiting_claim",
                )
        finally:
            engine.dispose()
            database.dispose()


if __name__ == "__main__":
    unittest.main()