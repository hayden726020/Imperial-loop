"""Phase 1 §5.2 兼容迁移与故障恢复 TDD 验收测试。

覆盖 P1-MIG-POS-01（001–013 含未 checkpoint WAL 升级至 016）、
P1-MIG-NEG-01（历史迁移篡改阻断）、P1-MIG-NEG-02（多语句迁移中途
失败脏 DDL 捕获 + backup() 精确恢复 + 错 SHA 拒绝，含异地与原地恢复）。

全部临时库、备份与合成迁移均用 tempfile.TemporaryDirectory 隔离，零仓库写入。
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from control_plane.api import create_app
from control_plane.db import Database, MigrationFailureError
from control_plane.service import ActorContext, LedgerService

_REPO_ROOT = Path(__file__).resolve().parents[1]
_MIGRATIONS = _REPO_ROOT / "migrations"
_TS = "2026-11-01T00:00:00+00:00"

_LEGACY_TABLES = (
    "projects",
    "tasks",
    "task_revisions",
    "workers",
    "worker_instances",
    "execution_attempts",
    "execution_leases",
    "lease_handoffs",
    "quota_policies",
)


def _copy_migrations(dest: Path, stems: list[str] | None = None) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    for source in sorted(_MIGRATIONS.glob("*.sql")):
        if stems is not None and source.stem not in stems:
            continue
        (dest / source.name).write_bytes(source.read_bytes())
    return dest


def _seed_legacy_rows(conn: sqlite3.Connection) -> None:
    """在 001–013 库上预置跨表历史记录（项目/任务/租约/交接/配额）。"""
    cur = conn.cursor()
    cur.executescript(
        f"""
        INSERT INTO agent_identities (id, name, kind, role, created_at, updated_at)
        VALUES ('AGT-legacy-owner', 'LegacyOwner', 'human', 'owner', '{_TS}', '{_TS}');

        INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
        VALUES ('PRJ-legacy', 'Legacy Project', 'pre-upgrade data', 'active', '{_TS}', '{_TS}', 1);

        INSERT INTO tasks (id, project_id, title, goal, priority, difficulty,
            lifecycle_status, execution_status, test_status, merge_status,
            release_status, current_revision_id, current_revision_no, version,
            created_at, updated_at)
        VALUES ('TSK-legacy', 'PRJ-legacy', 'Legacy task', 'migrate safely',
            'P1', 'D2', 'ready', 'running', 'pending', 'not_applicable',
            'not_applicable', NULL, 0, 1, '{_TS}', '{_TS}');

        INSERT INTO task_revisions (id, task_id, revision_no, title, goal,
            constraints_json, acceptance_json, created_by, created_at, content_hash)
        VALUES ('REV-legacy', 'TSK-legacy', 1, 'Legacy task', 'migrate safely',
            '[]', '[]', 'AGT-legacy-owner', '{_TS}', 'deadbeefcafebabe');

        INSERT INTO workers (id, name, status, capabilities_json,
            resource_limits_json, registered_at, last_seen_at, version)
        VALUES ('WRK-legacy', 'legacy-worker', 'offline', '[]', '{{}}', '{_TS}', '{_TS}', 1);

        INSERT INTO worker_instances (instance_id, worker_id, boot_id, status,
            capabilities_json, resource_limits_json, last_metrics_json,
            started_at, last_heartbeat_at, stopped_at, version)
        VALUES ('INS-legacy', 'WRK-legacy', 'boot-legacy', 'online', '[]', '{{}}', '{{}}',
            '{_TS}', '{_TS}', NULL, 1);

        INSERT INTO execution_attempts (id, task_id, revision_id, worker_id,
            agent_id, lease_id, status, attempt_no, started_at, finished_at,
            evidence_json, idempotency_key, created_at)
        VALUES ('ATT-legacy', 'TSK-legacy', 'REV-legacy', 'WRK-legacy',
            'AGT-legacy-owner', NULL, 'running', 1, '{_TS}', NULL, '{{}}',
            'att-legacy', '{_TS}');

        INSERT INTO execution_leases (lease_id, task_id, revision_id, attempt_id,
            worker_id, worker_instance_id, epoch, status, acquired_at, renewed_at,
            expires_at, released_at, revoked_at, revoked_reason, created_by, version)
        VALUES ('LSE-legacy', 'TSK-legacy', 'REV-legacy', 'ATT-legacy',
            'WRK-legacy', 'INS-legacy', 1, 'expired', '{_TS}', NULL,
            '{_TS}', NULL, NULL, NULL, 'AGT-legacy-owner', 1);

        INSERT INTO lease_handoffs (id, project_id, task_id, revision_id,
            from_lease_id, from_attempt_id, from_fencing_token, to_lease_id,
            to_attempt_id, to_fencing_token, handoff_reason, handoff_reason_detail,
            reclaimed_at, handed_off_at, created_by)
        VALUES ('LHO-legacy', 'PRJ-legacy', 'TSK-legacy', 'REV-legacy',
            NULL, NULL, NULL, 'LSE-legacy', 'ATT-legacy', 7, 'worker_offline',
            NULL, NULL, '{_TS}', 'AGT-legacy-owner');

        INSERT INTO quota_policies (id, project_id, department_key,
            daily_limit_units, monthly_limit_units, warn_ratio_pct,
            allowed_tiers_json, status, created_by, created_at, updated_by,
            updated_at, version)
        VALUES ('QPL-legacy', 'PRJ-legacy', NULL, 100, 1000, 80, '["tier1"]',
            'active', 'AGT-legacy-owner', '{_TS}', 'AGT-legacy-owner', '{_TS}', 1);
        """
    )
    conn.commit()


def _table_counts(db_path: Path) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        return {
            table: conn.execute(
                f"SELECT COUNT(*) FROM {table}"  # noqa: S608 - 表名来自固定白名单
            ).fetchone()[0]
            for table in _LEGACY_TABLES
        }
    finally:
        conn.close()


def _query_one(db_path: Path, sql: str, params: tuple = ()) -> object:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def _dump_sha(db_path: Path) -> str:
    conn = sqlite3.connect(str(db_path))
    try:
        payload = "\n".join(conn.iterdump())
    finally:
        conn.close()
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Phase1MigrationRecoveryTest(unittest.TestCase):
    """§5.2 兼容迁移与故障恢复契约（P1-MIG-POS-01 / NEG-01 / NEG-02）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p1-mig-recovery-", ignore_cleanup_errors=True
        )
        self.base = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _open_legacy_db(self, name: str) -> tuple[Database, Path, Path, list[str]]:
        """构造仅应用 001–013 的旧库；返回 (db, db_path, partial_dir, applied_stems)。"""
        partial_dir = _copy_migrations(
            self.base / f"{name}-partial", stems=[p.stem for p in sorted(_MIGRATIONS.glob("*.sql"))[:13]]
        )
        db_path = self.base / f"{name}.db"
        db = Database(f"sqlite:///{db_path.as_posix()}")
        db.migrate(migrations_dir=partial_dir)
        state = db.schema_state()
        self.assertEqual(state["migrations"], 13)
        return db, db_path, partial_dir, [p.stem for p in sorted(partial_dir.glob("*.sql"))]

    def test_p1_mig_pos_01_legacy_upgrade_with_wal_backup(self) -> None:
        """P1-MIG-POS-01: 001–013 旧库（含未 checkpoint WAL 提交）升级至 016，
        备份捕获 WAL 数据、历史行 100% 完好、001–013 校验和零变化。"""
        db, db_path, _partial, _stems = self._open_legacy_db("pos01")
        seed_conn: sqlite3.Connection | None = None
        try:
            seed_conn = sqlite3.connect(str(db_path))
            seed_conn.execute("PRAGMA busy_timeout=15000")
            _seed_legacy_rows(seed_conn)
            wal_path = Path(str(db_path) + "-wal")
            self.assertTrue(wal_path.exists(), "WAL 提交应尚未 checkpoint")
            dump_before = _dump_sha(db_path)
            legacy_counts = _table_counts(db_path)
            self.assertTrue(all(count == 1 for count in legacy_counts.values()))

            backup_dir = self.base / "pos01-backup"
            report = db.migrate_with_backup(backup_dir=backup_dir)

            self.assertIn("backup", report)
            backup_info = report["backup"]
            self.assertIsNotNone(backup_info)
            self.assertEqual(
                set(backup_info),
                {"backup_path", "sha256", "size_bytes"},
            )
            self.assertEqual(
                backup_info["sha256"],
                _file_sha(Path(backup_info["backup_path"])),
            )
            self.assertGreater(backup_info["size_bytes"], 0)
            # 备份快照必须包含未 checkpoint 的 WAL 提交（逻辑内容等于升级前转储）
            self.assertEqual(_dump_sha(Path(backup_info["backup_path"])), dump_before)

            verification = report["verification"]
            self.assertTrue(verification["ok"])
            self.assertEqual(verification["integrity"], "ok")
            self.assertEqual(verification["foreign_key_violations"], [])
            self.assertEqual(verification["checksum_mismatches"], [])
            self.assertEqual(verification["schema_version"], "021_phase5_autonomy_selfhealing")
            self.assertEqual(
                report["schema_state"],
                {"migrations": 21, "schema_version": "021_phase5_autonomy_selfhealing"},
            )

            # 历史数据行数与主键内容 100% 完好
            self.assertEqual(_table_counts(db_path), legacy_counts)
            self.assertEqual(
                _query_one(
                    db_path,
                    "SELECT status, epoch FROM execution_leases "
                    "WHERE lease_id='LSE-legacy'",
                ),
                ("expired", 1),
            )
            self.assertEqual(
                _query_one(
                    db_path,
                    "SELECT to_fencing_token FROM lease_handoffs "
                    "WHERE id='LHO-legacy'",
                )[0],
                7,
            )
            self.assertEqual(
                _query_one(
                    db_path,
                    "SELECT daily_limit_units FROM quota_policies "
                    "WHERE id='QPL-legacy'",
                )[0],
                100,
            )

            # 迁移后完整核验复跑仍全绿（001–013 校验和零变化）
            self.assertTrue(db.verify_database_integrity()["ok"])

            # P2 服务层读写验证：升级后的旧库服务层通畅（无需 HTTP 端口）
            actor = ActorContext(
                actor_id="AGT-legacy-owner",
                actor_type="supreme_governor",
                name="LegacyOwner",
            )
            service = LedgerService(db)
            # 读：旧任务可读
            task_view = service.get_task(actor, "TSK-legacy")
            self.assertEqual(task_view["id"], "TSK-legacy")
            self.assertEqual(task_view["project_id"], "PRJ-legacy")
            self.assertEqual(task_view["title"], "Legacy task")
            # 读：历史配额策略可读（org_governance 服务层读接口）
            policies = service.list_quota_policies(actor, "PRJ-legacy")
            self.assertIn(
                "QPL-legacy", {item["policy_id"] for item in policies["items"]}
            )
            # 写：旧项目下创建新任务
            created = service.create_task(
                actor,
                project_id="PRJ-legacy",
                title="Post-upgrade task",
                goal="service-layer write check",
                priority="P2",
                difficulty="D1",
                acceptance_criteria=["write ok"],
                constraints=[],
                idempotency_key="p1-mig-p2-create-task",
            )
            self.assertNotEqual(created["task"]["id"], "TSK-legacy")
            self.assertEqual(created["task"]["project_id"], "PRJ-legacy")
            # 写：新任务创建修订（新任务 current_revision_no=1 → 新版本 2）
            revision = service.create_revision(
                actor,
                created["task"]["id"],
                expected_revision_no=1,
                title="Post-upgrade revision",
                goal="service-layer write check",
                acceptance_criteria=["write ok"],
                constraints=[],
                idempotency_key="p1-mig-p2-create-revision",
            )
            self.assertEqual(revision["revision"]["revision_no"], 2)
            # org_governance 服务层写：建部门 + 登记花名册 + 查询花名册
            department = service.create_org_department(
                actor,
                "PRJ-legacy",
                payload={
                    "department_key": "cabinet",
                    "display_name": "Post Upgrade Cabinet",
                    "max_active_agents": 3,
                    "allowed_tiers": ["D1", "D2"],
                },
                idempotency_key="p1-mig-p2-create-department",
            )
            self.assertEqual(department["department"]["department_key"], "cabinet")
            roster = service.register_org_roster(
                actor,
                "PRJ-legacy",
                payload={
                    "department_id": department["department"]["department_id"],
                    "agent_identity_id": "AGT-legacy-owner",
                    "position_key": "post-upgrade-roster",
                    "capability_tier": "T2",
                },
                idempotency_key="p1-mig-p2-register-roster",
            )
            self.assertEqual(roster["roster"]["certification_status"], "pending")
            rosters = service.list_org_rosters(actor, "PRJ-legacy")
            self.assertIn(
                roster["roster"]["roster_id"],
                {item["roster_id"] for item in rosters["items"]},
            )
        finally:
            if seed_conn is not None:
                seed_conn.close()
            db.dispose()

    def test_p1_mig_neg_01_tampered_checksum_blocks(self) -> None:
        """P1-MIG-NEG-01: 已应用迁移文件字节被篡改后，migrate 与
        migrate_with_backup 均确定性抛 RuntimeError 阻断，不跳过校验。"""
        tamper_target = "005_admission_dispatch"
        partial_dir = _copy_migrations(
            self.base / "neg01-dir",
            stems=[p.stem for p in sorted(_MIGRATIONS.glob("*.sql"))[:13]],
        )
        db_path = self.base / "neg01.db"
        db = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            db.migrate(migrations_dir=partial_dir)
            self.assertEqual(db.schema_state()["migrations"], 13)

            # 篡改已应用版本 005 的磁盘副本（追加注释行改变字节）
            target = partial_dir / f"{tamper_target}.sql"
            target.write_bytes(target.read_bytes() + b"\n-- tampered\n")

            with self.assertRaises(RuntimeError) as ctx:
                db.migrate(migrations_dir=partial_dir)
            self.assertIn("migration checksum mismatch", str(ctx.exception))
            self.assertIn(tamper_target, str(ctx.exception))

            # migrate_with_backup 同样透传校验和篡改错误，且备份已先行保留
            backup_dir = self.base / "neg01-backup"
            with self.assertRaises(RuntimeError) as ctx2:
                db.migrate_with_backup(backup_dir=backup_dir, migrations_dir=partial_dir)
            self.assertIn("migration checksum mismatch", str(ctx2.exception))
            backups = list(backup_dir.glob("*.bak"))
            self.assertEqual(len(backups), 1)

            # 篡改阻断禁止跳过校验继续应用任何后续迁移
            self.assertEqual(db.schema_state()["migrations"], 13)
        finally:
            db.dispose()

    def test_p1_mig_neg_02_dirty_schema_backup_and_restore(self) -> None:
        """P1-MIG-NEG-02: 合成迁移第 2 句失败 → 脏 DDL 残留且报
        migration_failed_dirty_schema；错 SHA 拒绝恢复；backup() 快照
        异地与原地恢复后逻辑转储 SHA 均严格等于升级前 H0。"""
        db, db_path, _partial, _stems = self._open_legacy_db("neg02")
        backup_sha: str | None = None
        dump_h0: str | None = None
        try:
            seed_conn = sqlite3.connect(str(db_path))
            seed_conn.execute("PRAGMA busy_timeout=15000")
            _seed_legacy_rows(seed_conn)
            dump_h0 = _dump_sha(db_path)
            legacy_counts = _table_counts(db_path)

            backup_path = self.base / "neg02-h0.bak"
            backup_info = db.create_consistent_backup(backup_path)
            backup_sha = backup_info["sha256"]
            self.assertEqual(backup_sha, _file_sha(backup_path))
            self.assertEqual(_dump_sha(backup_path), dump_h0)
            seed_conn.close()

            # 注入合成 015：第 1 句 CREATE 成功（脏 DDL 残留），第 2 句报错
            fail_dir = _copy_migrations(
                self.base / "neg02-fail",
                stems=[p.stem for p in sorted(_MIGRATIONS.glob("*.sql"))[:13]],
            )
            (fail_dir / "015_dirty_probe.sql").write_text(
                "CREATE TABLE mig_neg02_dirty_marker ("
                "id INTEGER PRIMARY KEY, note TEXT NOT NULL);\n"
                "INSERT INTO projects_nonexistent_table VALUES (1);\n",
                encoding="utf-8",
            )
            fail_backup_dir = self.base / "neg02-fail-backup"
            with self.assertRaises(MigrationFailureError) as ctx:
                db.migrate_with_backup(
                    backup_dir=fail_backup_dir, migrations_dir=fail_dir
                )
            self.assertEqual(ctx.exception.code, "migration_failed_dirty_schema")
            self.assertTrue(list(fail_backup_dir.glob("*.bak")))

            # 忠实捕获污染态：第 1 句 DDL 残留、schema_migrations 无新版本记录
            self.assertEqual(
                _query_one(
                    db_path,
                    "SELECT COUNT(*) FROM sqlite_master "
                    "WHERE type='table' AND name='mig_neg02_dirty_marker'",
                )[0],
                1,
            )
            self.assertEqual(db.schema_state()["migrations"], 13)

            # 错 SHA 恢复拒绝：目标路径不得被触碰
            wrong_target = self.base / "neg02-restored-wrong.db"
            with self.assertRaises(MigrationFailureError) as ctx_wrong:
                db.restore_database_from_backup(
                    backup_path=backup_path,
                    target_db_path=wrong_target,
                    expected_sha256="0" * 64,
                )
            self.assertEqual(ctx_wrong.exception.code, "backup_checksum_mismatch")
            self.assertFalse(wrong_target.exists())

            # 异地恢复：恢复库逻辑转储严格等于 H0，历史行零丢失
            restored_path = self.base / "neg02-restored-good.db"
            restored_report = db.restore_database_from_backup(
                backup_path=backup_path,
                target_db_path=restored_path,
                expected_sha256=backup_sha,
            )
            self.assertTrue(restored_report["verification"]["ok"])
            self.assertEqual(restored_report["backup_sha256"], backup_sha)
            self.assertEqual(_dump_sha(restored_path), dump_h0)
            self.assertEqual(_table_counts(restored_path), legacy_counts)

            # 原地恢复：覆盖脏库后 H0 与历史数据完好，脏 marker 表消失
            db.restore_database_from_backup(
                backup_path=backup_path,
                target_db_path=db_path,
                expected_sha256=backup_sha,
            )
            self.assertEqual(_dump_sha(db_path), dump_h0)
            self.assertEqual(_table_counts(db_path), legacy_counts)
            self.assertEqual(
                _query_one(
                    db_path,
                    "SELECT COUNT(*) FROM sqlite_master "
                    "WHERE type='table' AND name='mig_neg02_dirty_marker'",
                )[0],
                0,
            )
        finally:
            db.dispose()

    def test_p1_mig_pos_app_backup_on_startup_explicit_dir(self) -> None:
        """契约 §5.2 第 757 行：文件型 SQLite 调 create_app 启动必须先经
        migrate_with_backup 落一致性备份（显式目录，仓库外），未 checkpoint
        的 WAL 提交进入备份，迁移报告挂 app.state.migration_report。"""
        db, db_path, _partial, _stems = self._open_legacy_db("posapp")
        try:
            seed_conn = sqlite3.connect(str(db_path))
            seed_conn.execute("PRAGMA busy_timeout=15000")
            _seed_legacy_rows(seed_conn)
            dump_h0 = _dump_sha(db_path)
            seed_conn.close()
            full_dir = _copy_migrations(self.base / "posapp-full")
            backup_dir = self.base / "posapp-backup"

            app = create_app(
                f"sqlite:///{db_path.as_posix()}",
                migration_backup_dir=backup_dir,
                migrations_dir=full_dir,
            )
            try:
                report = app.state.migration_report
                self.assertIsNotNone(report)
                backup_info = report["backup"]
                self.assertEqual(
                    set(backup_info), {"backup_path", "sha256", "size_bytes"}
                )
                backup_path = Path(backup_info["backup_path"])
                self.assertIn(backup_dir, backup_path.parents)
                self.assertEqual(backup_info["sha256"], _file_sha(backup_path))
                # 备份必须包含未 checkpoint 的 WAL 提交（逻辑转储 == 升级前 H0）
                self.assertEqual(_dump_sha(backup_path), dump_h0)
                self.assertTrue(report["verification"]["ok"])
                self.assertEqual(
                    report["schema_state"],
                    {"migrations": 21, "schema_version": "021_phase5_autonomy_selfhealing"},
                )
            finally:
                app.state.database.dispose()
        finally:
            db.dispose()

    def test_p1_mig_pos_app_backup_default_dir_outside_repo(self) -> None:
        """未显式传 migration_backup_dir 时，备份落默认目录
        tempfile.gettempdir()/imperial-control-plane-backups/<sha256[:16]>，
        且严格位于仓库追踪树之外。"""
        db, db_path, _partial, _stems = self._open_legacy_db("posappdef")
        try:
            seed_conn = sqlite3.connect(str(db_path))
            seed_conn.execute("PRAGMA busy_timeout=15000")
            _seed_legacy_rows(seed_conn)
            dump_h0 = _dump_sha(db_path)
            seed_conn.close()
            full_dir = _copy_migrations(self.base / "posappdef-full")

            env_key = "IMPERIAL_MIGRATION_BACKUP_DIR"
            saved_env = os.environ.pop(env_key, None)
            digest = hashlib.sha256(
                str(db_path.resolve()).encode("utf-8")
            ).hexdigest()[:16]
            expected_dir = (
                Path(tempfile.gettempdir())
                / "imperial-control-plane-backups"
                / digest
            )
            try:
                app = create_app(
                    f"sqlite:///{db_path.as_posix()}",
                    migrations_dir=full_dir,
                )
                try:
                    report = app.state.migration_report
                    self.assertIsNotNone(report)
                    backup_path = Path(report["backup"]["backup_path"])
                    self.assertEqual(backup_path.parent, expected_dir)
                    # 默认目录严禁落入仓库追踪树（跨盘安全判断）
                    self.assertFalse(expected_dir.is_relative_to(_REPO_ROOT))
                    self.assertFalse(_REPO_ROOT.is_relative_to(expected_dir))
                    self.assertEqual(_dump_sha(backup_path), dump_h0)
                finally:
                    app.state.database.dispose()
            finally:
                shutil.rmtree(expected_dir, ignore_errors=True)
                if saved_env is not None:
                    os.environ[env_key] = saved_env
        finally:
            db.dispose()

    def test_p1_mig_neg_app_dirty_schema_blocks_startup(self) -> None:
        """注入中途失败的合成迁移后调 create_app：必须抛
        MigrationFailureError(code="migration_failed_dirty_schema")、不返回 app、
        备份已留存且可恢复，库保持忠实污染态。"""
        db, db_path, _partial, _stems = self._open_legacy_db("negapp")
        try:
            seed_conn = sqlite3.connect(str(db_path))
            seed_conn.execute("PRAGMA busy_timeout=15000")
            _seed_legacy_rows(seed_conn)
            dump_h0 = _dump_sha(db_path)
            seed_conn.close()

            fail_dir = _copy_migrations(
                self.base / "negapp-fail",
                stems=[p.stem for p in sorted(_MIGRATIONS.glob("*.sql"))[:13]],
            )
            (fail_dir / "015_dirty_probe.sql").write_text(
                "CREATE TABLE mig_negapp_dirty_marker ("
                "id INTEGER PRIMARY KEY, note TEXT NOT NULL);\n"
                "INSERT INTO projects_nonexistent_table VALUES (1);\n",
                encoding="utf-8",
            )
            backup_dir = self.base / "negapp-backup"

            with self.assertRaises(MigrationFailureError) as ctx:
                create_app(
                    f"sqlite:///{db_path.as_posix()}",
                    migration_backup_dir=backup_dir,
                    migrations_dir=fail_dir,
                )
            self.assertEqual(ctx.exception.code, "migration_failed_dirty_schema")
            # 备份已先行留存且可恢复
            backups = list(backup_dir.glob("*.bak"))
            self.assertEqual(len(backups), 1)
            restored_path = self.base / "negapp-restored.db"
            restore_db = Database(f"sqlite:///{restored_path.as_posix()}")
            try:
                restore_report = restore_db.restore_database_from_backup(
                    backup_path=backups[0],
                    target_db_path=restored_path,
                    expected_sha256=_file_sha(backups[0]),
                )
                self.assertTrue(restore_report["verification"]["ok"])
                self.assertEqual(_dump_sha(restored_path), dump_h0)
            finally:
                restore_db.dispose()
            # 启动被阻断：库忠实保留第 1 句 DDL 的污染态，不谎称回滚
            self.assertEqual(
                _query_one(
                    db_path,
                    "SELECT COUNT(*) FROM sqlite_master "
                    "WHERE type='table' AND name='mig_negapp_dirty_marker'",
                )[0],
                1,
            )
        finally:
            db.dispose()

    def test_p1_mig_neg_app_tampered_checksum_blocks_startup(self) -> None:
        """篡改已应用迁移校验和后调 create_app：必须原样抛
        RuntimeError("migration checksum mismatch: ...")（严禁改写为
        migration_failed_dirty_schema），备份先行留存，启动被阻断。"""
        partial_dir = _copy_migrations(
            self.base / "negappchk",
            stems=[p.stem for p in sorted(_MIGRATIONS.glob("*.sql"))[:13]],
        )
        db_path = self.base / "negappchk.db"
        db = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            db.migrate(migrations_dir=partial_dir)
            self.assertEqual(db.schema_state()["migrations"], 13)
            target = partial_dir / "005_admission_dispatch.sql"
            target.write_bytes(target.read_bytes() + b"\n-- tampered\n")

            backup_dir = self.base / "negappchk-backup"
            with self.assertRaises(RuntimeError) as ctx:
                create_app(
                    f"sqlite:///{db_path.as_posix()}",
                    migration_backup_dir=backup_dir,
                    migrations_dir=partial_dir,
                )
            # 校验和错误原样透传，不得改写成 MigrationFailureError
            self.assertNotIsInstance(ctx.exception, MigrationFailureError)
            self.assertIn("migration checksum mismatch", str(ctx.exception))
            self.assertIn("005_admission_dispatch", str(ctx.exception))
            # 备份已先行保留；迁移进度未推进
            self.assertEqual(len(list(backup_dir.glob("*.bak"))), 1)
            self.assertEqual(db.schema_state()["migrations"], 13)
        finally:
            db.dispose()


if __name__ == "__main__":
    unittest.main()
