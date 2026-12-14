"""TR-P7-MIGRATION-ASSERTIONS-001：023 单份纯追加迁移 TDD 验收。

覆盖 P7-MIG-POS-01..03 / P7-MIG-NEG-01..05：全新库 001→023、022→023 升级与
幂等重跑、5 张新表 ORM 往返、001–022 原始字节零变化、约束与 22 个触发器
负向、ON DELETE RESTRICT、023 零 ALTER/DROP 且与契约 §2.3 围栏逐字节一致。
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
_CONTRACT = _REPO_ROOT / "docs/contracts/phase7-gui-system-acceptance-contracts.md"
_TS = "2026-12-13T00:00:00+00:00"
_NEW_VERSION = "023_phase7_gui_observability"
_LEGACY_LAST = "022_phase6_governance_delivery"
_CONTRACT_SHA256 = (
    "84f5dd54e154a9778315a9c79d1d2f367af577f689705eefcfcf215288af348d"
)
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
    "021_phase5_autonomy_selfhealing.sql": "d04620d9832958faee9aba1448adff5c14f42286317d0bb3fc5d78fe53fa80d5",
    "022_phase6_governance_delivery.sql": "aba301e58c8920e538fa5d9b4b8f4c868184b77746d9c88485ae3fc9368ff6a4",
}
_TABLES = {
    "workbench_conversations": (
        "conversation_id", "project_id", "thread_id", "owner_actor_id", "title",
        "visibility_scope", "pinned", "archived", "last_message_seq",
        "last_message_at", "created_at", "updated_at", "version",
    ),
    "team_channels": (
        "channel_id", "project_id", "thread_id", "channel_key", "display_name",
        "visibility_scope", "status", "created_by", "created_at", "updated_at",
        "version",
    ),
    "team_notifications": (
        "notification_id", "project_id", "channel_id", "recipient_actor_id",
        "event_id", "notification_kind", "dedupe_key", "seq_id", "status",
        "created_at", "delivered_at", "read_at", "version",
    ),
    "notification_read_cursors": (
        "project_id", "recipient_actor_id", "channel_id", "last_read_seq",
        "updated_at", "version",
    ),
    "task_links": (
        "link_id", "project_id", "parent_task_id", "child_task_id", "link_kind",
        "created_by", "created_at",
    ),
}
_INDEXES = (
    "idx_workbench_conversations_sidebar",
    "idx_team_channels_project",
    "idx_team_notifications_inbox",
    "idx_team_notifications_event",
    "idx_notification_read_cursors_channel",
    "idx_task_links_parent",
    "idx_task_links_child",
)
_TRIGGERS = (
    "trg_workbench_conversations_immutable",
    "trg_workbench_conversations_version_monotonic",
    "trg_workbench_conversations_last_msg_monotonic",
    "trg_workbench_conversations_no_delete",
    "trg_workbench_conversations_thread_integrity",
    "trg_team_channels_immutable",
    "trg_team_channels_version_monotonic",
    "trg_team_channels_thread_integrity",
    "trg_team_channels_no_delete",
    "trg_team_notifications_immutable",
    "trg_team_notifications_insert_guard",
    "trg_team_notifications_status_forward",
    "trg_team_notifications_version_monotonic",
    "trg_team_notifications_no_delete",
    "trg_team_notifications_timestamps_immutable",
    "trg_read_cursor_immutable",
    "trg_read_cursor_monotonic",
    "trg_read_cursor_version_monotonic",
    "trg_read_cursor_no_delete",
    "trg_task_links_no_update",
    "trg_task_links_no_delete",
    "trg_task_links_project_integrity",
)
_INTERNAL_TABLES = {"sqlite_sequence", "schema_migrations"}
_LEGACY_STEMS = [name.removesuffix(".sql") for name in _MIGRATION_SHA256]
_ALL_STEMS = _LEGACY_STEMS + [_NEW_VERSION]


def _columns(db_path: Path, table: str) -> tuple[str, ...]:
    conn = sqlite3.connect(str(db_path))
    try:
        return tuple(row[1] for row in conn.execute(f"PRAGMA table_info({table})"))
    finally:
        conn.close()


def _index_names(db_path: Path) -> set[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        return {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
            )
        }
    finally:
        conn.close()


def _trigger_names(db_path: Path) -> set[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        return {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            )
        }
    finally:
        conn.close()


def _stats(db_path: Path) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        triggers = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            )
        }
        indexes = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
            )
        }
    finally:
        conn.close()
    return {
        "business": len(tables - _INTERNAL_TABLES),
        "tables_all": len(tables),
        "triggers": len(triggers),
        "named_indexes": len(indexes),
        "tables": tables,
        "trigger_names": triggers,
        "index_names": indexes,
    }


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
        return {
            row[0]: row[6]
            for row in conn.execute(f"PRAGMA foreign_key_list({table})")
        }
    finally:
        conn.close()


def _raw_db(db_path: Path, stems: list[str]) -> Path:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        for stem in stems:
            conn.executescript(
                (_MIGRATIONS / f"{stem}.sql").read_text(encoding="utf-8")
            )
        conn.commit()
    finally:
        conn.close()
    return db_path


def _copy(dest: Path, stems: list[str]) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    for stem in stems:
        (dest / f"{stem}.sql").write_bytes(
            (_MIGRATIONS / f"{stem}.sql").read_bytes()
        )
    return dest


def _seed_legacy(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        for actor_id, name in (("AGT-L", "Legacy"), ("AGT-X", "Other")):
            conn.execute(
                "INSERT INTO agent_identities"
                " (id, name, kind, role, created_at, updated_at)"
                " VALUES (?, ?, 'human', 'developer', ?, ?)",
                (actor_id, name, _TS, _TS),
            )
        for project_id in ("PRJ-L", "PRJ-O"):
            conn.execute(
                "INSERT INTO projects"
                " (id, name, description, status, created_at, updated_at, version)"
                " VALUES (?, ?, '', 'active', ?, ?, 1)",
                (project_id, project_id, _TS, _TS),
            )
        for task_id, project_id in (
            ("TSK-L", "PRJ-L"), ("TSK-L2", "PRJ-L"), ("TSK-O", "PRJ-O"),
        ):
            conn.execute(
                "INSERT INTO tasks"
                " (id, project_id, title, goal, priority, difficulty,"
                "  created_at, updated_at)"
                " VALUES (?, ?, 'T', 'G', 'normal', 'easy', ?, ?)",
                (task_id, project_id, _TS, _TS),
            )
        threads = (
            ("ETH-C1", "PRJ-L", "project_internal", "conversation", "conv-c1"),
            ("ETH-C2", "PRJ-L", "personal_private", "conversation", "conv-c2"),
            ("ETH-H1", "PRJ-L", "channel_public", "channel", "chan-h1"),
            ("ETH-OV", "PRJ-O", "channel_public", "channel", "chan-ov"),
        )
        for thread_id, project_id, scope, kind, key in threads:
            conn.execute(
                "INSERT INTO event_threads"
                " (thread_id, project_id, visibility_scope, thread_kind,"
                "  thread_key, created_at, version)"
                " VALUES (?, ?, ?, ?, ?, ?, 1)",
                (thread_id, project_id, scope, kind, key, _TS),
            )
        events = (
            ("EVT-L", 1, "PRJ-L", "project_internal", "evt-l"),
            ("EVT-O", 2, "PRJ-O", "project_internal", "evt-o"),
        )
        for event_id, seq_id, project_id, scope, key in events:
            conn.execute(
                "INSERT INTO router_inbox"
                " (event_id, event_type, seq_id, sender_actor_id,"
                "  permission_source, project_id, scope_key, visibility_scope,"
                "  conversation_ref, idempotency_key, payload_ref,"
                "  payload_sha256, created_at, updated_at)"
                " VALUES (?, 'message', ?, 'AGT-L', 'human', ?, ?, ?,"
                "         'workbench:AGT-L', ?, 'inline:seed', ?, ?, ?)",
                (
                    event_id, seq_id, project_id,
                    f"rk1/{project_id}/workbench:AGT-L/{scope}",
                    scope, key, "a" * 64, _TS, _TS,
                ),
            )
        conn.commit()
    finally:
        conn.close()


def _insert_new_rows(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO workbench_conversations"
        " (conversation_id, project_id, thread_id, owner_actor_id, title,"
        "  visibility_scope, created_at, updated_at)"
        " VALUES ('WBC-1','PRJ-L','ETH-C1','AGT-L','Sidebar',"
        " 'project_internal',?,?)",
        (_TS, _TS),
    )
    conn.execute(
        "INSERT INTO workbench_conversations"
        " (conversation_id, project_id, thread_id, owner_actor_id, title,"
        "  visibility_scope, created_at, updated_at)"
        " VALUES ('WBC-2','PRJ-L','ETH-C2','AGT-L','Private',"
        " 'personal_private',?,?)",
        (_TS, _TS),
    )
    conn.execute(
        "INSERT INTO team_channels"
        " (channel_id, project_id, thread_id, channel_key, display_name,"
        "  created_by, created_at, updated_at)"
        " VALUES ('CH-L','PRJ-L','ETH-H1','general','General','AGT-L',?,?)",
        (_TS, _TS),
    )
    conn.execute(
        "INSERT INTO team_channels"
        " (channel_id, project_id, thread_id, channel_key, display_name,"
        "  created_by, created_at, updated_at)"
        " VALUES ('CH-O','PRJ-O','ETH-OV','general','General','AGT-L',?,?)",
        (_TS, _TS),
    )
    conn.execute(
        "INSERT INTO team_notifications"
        " (notification_id, project_id, channel_id, recipient_actor_id,"
        "  event_id, notification_kind, dedupe_key, seq_id, created_at)"
        " VALUES ('NTF-1','PRJ-L','CH-L','AGT-L','EVT-L','handoff',"
        " 'dedupe-key-1',1,?)",
        (_TS,),
    )
    conn.execute(
        "INSERT INTO team_notifications"
        " (notification_id, project_id, channel_id, recipient_actor_id,"
        "  event_id, notification_kind, dedupe_key, seq_id, created_at)"
        " VALUES ('NTF-2','PRJ-L','CH-L','AGT-X','EVT-L','handoff',"
        " 'dedupe-key-2',2,?)",
        (_TS,),
    )
    conn.execute(
        "INSERT INTO notification_read_cursors"
        " (project_id, recipient_actor_id, channel_id, last_read_seq,"
        "  updated_at, version) VALUES ('PRJ-L','AGT-L','CH-L',5,?,1)",
        (_TS,),
    )
    conn.execute(
        "INSERT INTO task_links"
        " (link_id, project_id, parent_task_id, child_task_id, link_kind,"
        "  created_by, created_at)"
        " VALUES ('TL-1','PRJ-L','TSK-L','TSK-L2','subtask','AGT-L',?)",
        (_TS,),
    )


def _reject(
    test: unittest.TestCase,
    conn: sqlite3.Connection,
    sql: str,
    params: tuple = (),
    token: str | None = None,
) -> None:
    with test.assertRaises(sqlite3.IntegrityError, msg=sql) as caught:
        conn.execute(sql, params)
    if token is not None:
        test.assertIn(token, str(caught.exception), msg=sql)
    conn.rollback()


class Phase7Migration023Test(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7-mig023-", ignore_cleanup_errors=True
        )
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_p7_mig_pos_01_fresh_database_reaches_023(self) -> None:
        """P7-MIG-POS-01：全新库 001→023、5 表/7 索引/22 触发器、三套表计数。"""
        legacy_raw = _stats(_raw_db(self.root / "raw-legacy.db", _LEGACY_STEMS))
        full_raw = _stats(_raw_db(self.root / "raw-full.db", _ALL_STEMS))
        self.assertEqual(legacy_raw["business"], 89)
        self.assertEqual(legacy_raw["tables_all"], 90)
        self.assertEqual(legacy_raw["triggers"], 96)
        self.assertEqual(legacy_raw["named_indexes"], 151)
        self.assertEqual(full_raw["business"], 94)
        self.assertEqual(full_raw["tables_all"], 95)
        self.assertEqual(full_raw["triggers"], 118)
        self.assertEqual(full_raw["named_indexes"], 158)

        db_path = self.root / "fresh.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            self.assertEqual(
                database.schema_state(),
                {"migrations": 23, "schema_version": _NEW_VERSION},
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
            stats = _stats(db_path)
            self.assertEqual(stats["business"], 94)
            self.assertEqual(stats["tables_all"], 96)
            self.assertEqual(stats["triggers"], 118)
            self.assertEqual(stats["named_indexes"], 158)
            for table, expected in _TABLES.items():
                self.assertEqual(_columns(db_path, table), expected, table)
            self.assertTrue(set(_INDEXES) <= stats["index_names"])
            self.assertTrue(set(_TRIGGERS) <= stats["trigger_names"])
            self.assertEqual(
                stats["trigger_names"] - legacy_raw["trigger_names"],
                set(_TRIGGERS),
            )
            for table in _TABLES:
                actions = _fk_actions(db_path, table)
                self.assertTrue(actions, f"{table} must declare foreign keys")
                for fk_id, action in actions.items():
                    self.assertEqual(action, "RESTRICT", f"{table} fk {fk_id}")
            self.assertEqual(_scalar(db_path, "PRAGMA integrity_check"), "ok")
            with database.engine.connect() as conn:
                self.assertEqual(
                    conn.exec_driver_sql("PRAGMA foreign_keys").scalar(), 1
                )
                self.assertEqual(
                    conn.exec_driver_sql("PRAGMA journal_mode").scalar(), "wal"
                )
                self.assertEqual(
                    conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall(),
                    [],
                )
        finally:
            database.dispose()

    def test_p7_mig_pos_02_upgrade_022_to_023_and_idempotent(self) -> None:
        """P7-MIG-POS-02：022→023 在线升级、幂等重跑、备份/恢复往返。"""
        db_path = self.root / "up.db"
        legacy_dir = _copy(self.root / "legacy-migrations", _LEGACY_STEMS)
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=legacy_dir)
            self.assertEqual(database.schema_state()["migrations"], 22)
            _seed_legacy(db_path)
            before = {
                name: _scalar(db_path, f"SELECT COUNT(*) FROM {name}")
                for name in (
                    "agent_identities", "projects", "tasks", "event_threads",
                    "router_inbox",
                )
            }
            report = database.migrate_with_backup(
                backup_dir=self.root / "backups", migrations_dir=_MIGRATIONS
            )
            self.assertTrue(report["verification"]["ok"])
            self.assertEqual(report["verification"]["schema_version"], _NEW_VERSION)
            self.assertEqual(
                report["schema_state"],
                {"migrations": 23, "schema_version": _NEW_VERSION},
            )
            after = {
                name: _scalar(db_path, f"SELECT COUNT(*) FROM {name}")
                for name in before
            }
            self.assertEqual(before, after)
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                _insert_new_rows(conn)
                conn.commit()
                self.assertEqual(
                    conn.execute("PRAGMA foreign_key_check").fetchall(), []
                )
            finally:
                conn.close()
            database.migrate(migrations_dir=_MIGRATIONS)
            for table in _TABLES:
                expected = 2 if table in (
                    "workbench_conversations", "team_channels",
                    "team_notifications",
                ) else 1
                self.assertEqual(
                    _scalar(db_path, f"SELECT COUNT(*) FROM {table}"), expected
                )
            self.assertEqual(_scalar(db_path, "PRAGMA integrity_check"), "ok")
            upgraded_counts = {
                name: _scalar(db_path, f"SELECT COUNT(*) FROM {name}")
                for name in before
            }
            self.assertEqual(upgraded_counts, before)
            backup_path = Path(report["backup"]["backup_path"])
            database.dispose()
            restored = Database(f"sqlite:///{db_path.as_posix()}")
            try:
                result = restored.restore_database_from_backup(
                    backup_path=backup_path,
                    target_db_path=db_path,
                    expected_sha256=report["backup"]["sha256"],
                    migrations_dir=_MIGRATIONS,
                )
                self.assertTrue(result["verification"]["ok"])
                self.assertEqual(
                    result["verification"]["schema_version"], _LEGACY_LAST
                )
                self.assertEqual(
                    {
                        name: _scalar(db_path, f"SELECT COUNT(*) FROM {name}")
                        for name in before
                    },
                    before,
                )
            finally:
                restored.dispose()
        finally:
            database.dispose()

    def test_p7_mig_pos_03_orm_roundtrip(self) -> None:
        """P7-MIG-POS-03：5 张新表 ORM 插入/查询/可变列更新往返。"""
        db_path = self.root / "orm.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        engine = create_engine(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            _seed_legacy(db_path)
            with Session(engine) as session:
                session.add(models.WorkbenchConversation(
                    conversation_id="WBC-O", project_id="PRJ-L",
                    thread_id="ETH-C1", owner_actor_id="AGT-L",
                    title="Sidebar", visibility_scope="project_internal",
                    pinned=0, archived=0, last_message_seq=0,
                    last_message_at=None, created_at=_TS, updated_at=_TS,
                    version=1))
                session.add(models.TeamChannel(
                    channel_id="CH-O1", project_id="PRJ-L", thread_id="ETH-H1",
                    channel_key="general", display_name="General",
                    visibility_scope="channel_public", status="active",
                    created_by="AGT-L", created_at=_TS, updated_at=_TS,
                    version=1))
                session.commit()
            with Session(engine) as session:
                session.add(models.TeamNotification(
                    notification_id="NTF-O", project_id="PRJ-L",
                    channel_id="CH-O1", recipient_actor_id="AGT-L",
                    event_id="EVT-L", notification_kind="handoff",
                    dedupe_key="orm-dedupe-key", seq_id=1, status="pending",
                    created_at=_TS, delivered_at=None, read_at=None, version=1))
                session.add(models.NotificationReadCursor(
                    project_id="PRJ-L", recipient_actor_id="AGT-L",
                    channel_id="CH-O1", last_read_seq=0, updated_at=_TS,
                    version=1))
                session.add(models.TaskLink(
                    link_id="TL-O", project_id="PRJ-L", parent_task_id="TSK-L",
                    child_task_id="TSK-L2", link_kind="subtask",
                    created_by="AGT-L", created_at=_TS))
                session.commit()
            with Session(engine) as session:
                conversation = session.get(models.WorkbenchConversation, "WBC-O")
                conversation.title = "Renamed"
                conversation.pinned = 1
                conversation.last_message_seq = 4
                conversation.last_message_at = _TS
                conversation.updated_at = _TS
                conversation.version = 2
                channel = session.get(models.TeamChannel, "CH-O1")
                channel.display_name = "Renamed"
                channel.status = "archived"
                channel.updated_at = _TS
                channel.version = 2
                notification = session.get(models.TeamNotification, "NTF-O")
                notification.status = "delivered"
                notification.delivered_at = _TS
                notification.version = 2
                cursor = session.get(
                    models.NotificationReadCursor,
                    ("PRJ-L", "AGT-L", "CH-O1"),
                )
                cursor.last_read_seq = 9
                cursor.updated_at = _TS
                cursor.version = 2
                session.commit()
            with Session(engine) as session:
                self.assertEqual(
                    session.get(models.WorkbenchConversation, "WBC-O").title,
                    "Renamed",
                )
                channel = session.get(models.TeamChannel, "CH-O1")
                self.assertEqual(channel.status, "archived")
                self.assertEqual(
                    session.get(models.TeamNotification, "NTF-O").status,
                    "delivered",
                )
                cursor = session.get(
                    models.NotificationReadCursor,
                    ("PRJ-L", "AGT-L", "CH-O1"),
                )
                self.assertEqual(cursor.last_read_seq, 9)
                self.assertIsNotNone(session.get(models.TaskLink, "TL-O"))
        finally:
            engine.dispose()
            database.dispose()

    def test_p7_mig_neg_01_legacy_bytes_and_append_only(self) -> None:
        """P7-MIG-NEG-01：001–022 原始字节 SHA-256 零变化、目录恰 23 份。"""
        for name, digest in _MIGRATION_SHA256.items():
            self.assertEqual(
                hashlib.sha256((_MIGRATIONS / name).read_bytes()).hexdigest(),
                digest, name,
            )
        self.assertEqual(len(list(_MIGRATIONS.glob("*.sql"))), 23)
        self.assertTrue((_MIGRATIONS / f"{_NEW_VERSION}.sql").exists())

    def test_p7_mig_neg_02_constraints(self) -> None:
        """P7-MIG-NEG-02：唯一/枚举/自环/跨项目复合外键约束全部拒绝。"""
        db_path = self.root / "neg2.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            _seed_legacy(db_path)
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                _insert_new_rows(conn)
                conn.commit()
                channel_sql = (
                    "INSERT INTO team_channels (channel_id, project_id,"
                    " thread_id, channel_key, display_name, created_by,"
                    " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)"
                )
                _reject(self, conn, channel_sql,
                        ("CH-DUP", "PRJ-L", "ETH-H1", "general", "Dup",
                         "AGT-L", _TS, _TS))
                for bad_key in (".hidden", "-bad", "_bad", "has space",
                                "Upper", "x"):
                    self.assertNotEqual(bad_key, "general")
                    _reject(
                        self, conn, channel_sql,
                        (f"CH-{bad_key}", "PRJ-L", "ETH-H1", bad_key, "Bad",
                         "AGT-L", _TS, _TS),
                        token=None,
                    )
                conv_sql = (
                    "INSERT INTO workbench_conversations (conversation_id,"
                    " project_id, thread_id, owner_actor_id, title,"
                    " visibility_scope, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?)"
                )
                _reject(self, conn, conv_sql,
                        ("WBC-BAD", "PRJ-L", "ETH-C3", "AGT-L", "Bad",
                         "channel_public", _TS, _TS))
                notify_sql = (
                    "INSERT INTO team_notifications (notification_id,"
                    " project_id, channel_id, recipient_actor_id, event_id,"
                    " notification_kind, dedupe_key, seq_id, created_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?)"
                )
                _reject(self, conn, notify_sql,
                        ("NTF-BAD", "PRJ-L", "CH-L", "AGT-L", "EVT-L",
                         "unknown_kind", "dedupe-bad-1", 9, _TS))
                _reject(self, conn, notify_sql,
                        ("NTF-XP", "PRJ-L", "CH-O", "AGT-L", "EVT-L",
                         "handoff", "dedupe-bad-2", 10, _TS))
                _reject(self, conn, notify_sql,
                        ("NTF-EV", "PRJ-L", "CH-L", "AGT-L", "EVT-O",
                         "handoff", "dedupe-bad-3", 11, _TS),
                        token="team_notification_insert_guard")
                link_sql = (
                    "INSERT INTO task_links (link_id, project_id,"
                    " parent_task_id, child_task_id, link_kind, created_by,"
                    " created_at) VALUES (?,?,?,?,?,?,?)"
                )
                _reject(self, conn, link_sql,
                        ("TL-SELF", "PRJ-L", "TSK-L", "TSK-L", "subtask",
                         "AGT-L", _TS))
                _reject(self, conn, link_sql,
                        ("TL-BAD", "PRJ-L", "TSK-L", "TSK-L2", "unknown_kind",
                         "AGT-L", _TS))
                _reject(self, conn, channel_sql,
                        ("CH-BADST", "PRJ-L", "ETH-H1", "badstatus", "Bad",
                         "AGT-L", _TS, _TS))
                _reject(self, conn,
                        "UPDATE team_channels SET status='deleted', version=2"
                        " WHERE channel_id='CH-L'",
                        token="CHECK constraint failed")
            finally:
                conn.close()
        finally:
            database.dispose()

    def test_p7_mig_neg_03_triggers(self) -> None:
        """P7-MIG-NEG-03：22 个触发器负向全覆盖。"""
        db_path = self.root / "neg3.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            _seed_legacy(db_path)
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                _insert_new_rows(conn)
                conn.commit()
                self._workbench_trigger_rules(conn)
                self._channel_trigger_rules(conn)
                self._notification_trigger_rules(conn)
                self._cursor_trigger_rules(conn)
                self._task_link_trigger_rules(conn)
            finally:
                conn.close()
        finally:
            database.dispose()

    def _workbench_trigger_rules(self, conn: sqlite3.Connection) -> None:
        _reject(self, conn,
                "UPDATE workbench_conversations SET owner_actor_id='AGT-X',"
                " version=2 WHERE conversation_id='WBC-1'",
                token="workbench_conversation_immutable_field")
        _reject(self, conn,
                "UPDATE workbench_conversations SET title='x', version=1"
                " WHERE conversation_id='WBC-1'",
                token="workbench_conversation_version_not_advanced")
        conn.execute(
            "UPDATE workbench_conversations SET last_message_seq=3,"
            " last_message_at=?, updated_at=?, version=2"
            " WHERE conversation_id='WBC-1'", (_TS, _TS))
        conn.commit()
        _reject(self, conn,
                "UPDATE workbench_conversations SET last_message_seq=2,"
                " version=3 WHERE conversation_id='WBC-1'",
                token="workbench_conversation_last_message_seq_regression")
        _reject(self, conn,
                "DELETE FROM workbench_conversations WHERE conversation_id='WBC-1'",
                token="workbench_conversation_archive_only")
        conv_sql = (
            "INSERT INTO workbench_conversations (conversation_id, project_id,"
            " thread_id, owner_actor_id, title, visibility_scope,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)"
        )
        _reject(self, conn, conv_sql,
                ("WBC-BAD1", "PRJ-L", "ETH-H1", "AGT-L", "Bad",
                 "project_internal", _TS, _TS),
                token="workbench_conversation_thread_invalid")
        _reject(self, conn, conv_sql,
                ("WBC-BAD2", "PRJ-L", "ETH-OV", "AGT-L", "Bad",
                 "channel_public", _TS, _TS),
                token="workbench_conversation_thread_invalid")
        _reject(self, conn, conv_sql,
                ("WBC-BAD3", "PRJ-L", "ETH-C2", "AGT-L", "Bad",
                 "project_internal", _TS, _TS),
                token="workbench_conversation_thread_invalid")

    def _channel_trigger_rules(self, conn: sqlite3.Connection) -> None:
        _reject(self, conn,
                "UPDATE team_channels SET channel_key='other', version=2"
                " WHERE channel_id='CH-L'",
                token="team_channel_immutable_field")
        _reject(self, conn,
                "UPDATE team_channels SET display_name='x', version=1"
                " WHERE channel_id='CH-L'",
                token="team_channel_version_not_advanced")
        conn.execute(
            "UPDATE team_channels SET display_name='Renamed', version=2"
            " WHERE channel_id='CH-L'")
        conn.execute(
            "UPDATE team_channels SET status='archived', version=3"
            " WHERE channel_id='CH-L'")
        conn.commit()
        _reject(self, conn,
                "DELETE FROM team_channels WHERE channel_id='CH-L'",
                token="team_channel_archive_only")
        channel_sql = (
            "INSERT INTO team_channels (channel_id, project_id, thread_id,"
            " channel_key, display_name, created_by, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?)"
        )
        _reject(self, conn, channel_sql,
                ("CH-BAD1", "PRJ-L", "ETH-C1", "bad1", "Bad", "AGT-L", _TS, _TS),
                token="team_channel_thread_invalid")
        _reject(self, conn, channel_sql,
                ("CH-BAD2", "PRJ-L", "ETH-C2", "bad2", "Bad", "AGT-L", _TS, _TS),
                token="team_channel_thread_invalid")
        _reject(self, conn, channel_sql,
                ("CH-BAD3", "PRJ-L", "ETH-OV", "bad3", "Bad", "AGT-L", _TS, _TS),
                token="team_channel_thread_invalid")

    def _notification_trigger_rules(self, conn: sqlite3.Connection) -> None:
        _reject(self, conn,
                "UPDATE team_notifications SET seq_id=9, version=2"
                " WHERE notification_id='NTF-1'",
                token="team_notification_immutable_field")
        notify_sql = (
            "INSERT INTO team_notifications (notification_id, project_id,"
            " channel_id, recipient_actor_id, event_id, notification_kind,"
            " dedupe_key, seq_id, status, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)"
        )
        _reject(self, conn, notify_sql,
                ("NTF-DIRECT", "PRJ-L", "CH-L", "AGT-L", "EVT-L", "handoff",
                 "dedupe-direct", 20, "read", _TS),
                token="team_notification_insert_guard")
        conn.execute(
            "UPDATE team_notifications SET status='delivered',"
            " delivered_at=?, version=2 WHERE notification_id='NTF-1'", (_TS,))
        conn.commit()
        _reject(self, conn,
                "UPDATE team_notifications SET status='delivered', version=3"
                " WHERE notification_id='NTF-1'",
                token="team_notification_invalid_status_transition")
        conn.execute(
            "UPDATE team_notifications SET status='read', read_at=?,"
            " version=3 WHERE notification_id='NTF-1'", (_TS,))
        conn.commit()
        _reject(self, conn,
                "UPDATE team_notifications SET read_at=NULL, version=4"
                " WHERE notification_id='NTF-1'",
                token="team_notification_timestamp_immutable")
        _reject(self, conn,
                "UPDATE team_notifications SET delivered_at='2026-12-13T01:00:00+00:00',"
                " version=4 WHERE notification_id='NTF-1'",
                token="team_notification_timestamp_immutable")
        _reject(self, conn,
                "UPDATE team_notifications SET notification_kind='bug_closed',"
                " version=4 WHERE notification_id='NTF-1'",
                token="team_notification_immutable_field")
        _reject(self, conn,
                "UPDATE team_notifications SET version=3 WHERE notification_id='NTF-1'",
                token="team_notification_version_not_advanced")
        conn.execute(
            "UPDATE team_notifications SET status='dismissed', version=2"
            " WHERE notification_id='NTF-2'")
        conn.commit()
        _reject(self, conn,
                "DELETE FROM team_notifications WHERE notification_id='NTF-1'",
                token="team_notification_append_only")

    def _cursor_trigger_rules(self, conn: sqlite3.Connection) -> None:
        _reject(self, conn,
                "UPDATE notification_read_cursors SET recipient_actor_id='AGT-X',"
                " version=2 WHERE project_id='PRJ-L' AND recipient_actor_id='AGT-L'",
                token="notification_read_cursor_immutable_field")
        conn.execute(
            "UPDATE notification_read_cursors SET last_read_seq=7,"
            " updated_at=?, version=2 WHERE project_id='PRJ-L'"
            " AND recipient_actor_id='AGT-L'", (_TS,))
        conn.commit()
        _reject(self, conn,
                "UPDATE notification_read_cursors SET last_read_seq=6, version=3"
                " WHERE project_id='PRJ-L' AND recipient_actor_id='AGT-L'",
                token="notification_read_cursor_regression")
        _reject(self, conn,
                "UPDATE notification_read_cursors SET last_read_seq=8, version=2"
                " WHERE project_id='PRJ-L' AND recipient_actor_id='AGT-L'",
                token="notification_read_cursor_version_not_advanced")
        _reject(self, conn,
                "DELETE FROM notification_read_cursors WHERE project_id='PRJ-L'"
                " AND recipient_actor_id='AGT-L'",
                token="notification_read_cursor_no_delete")

    def _task_link_trigger_rules(self, conn: sqlite3.Connection) -> None:
        _reject(self, conn,
                "UPDATE task_links SET link_kind='dependency' WHERE link_id='TL-1'",
                token="task_links_append_only")
        _reject(self, conn,
                "DELETE FROM task_links WHERE link_id='TL-1'",
                token="task_links_append_only")
        link_sql = (
            "INSERT INTO task_links (link_id, project_id, parent_task_id,"
            " child_task_id, link_kind, created_by, created_at)"
            " VALUES (?,?,?,?,?,?,?)"
        )
        _reject(self, conn, link_sql,
                ("TL-XP1", "PRJ-L", "TSK-O", "TSK-L2", "dependency",
                 "AGT-L", _TS),
                token="task_link_cross_project_forbidden")
        _reject(self, conn, link_sql,
                ("TL-XP2", "PRJ-L", "TSK-L", "TSK-O", "dependency",
                 "AGT-L", _TS),
                token="task_link_cross_project_forbidden")

    def test_p7_mig_neg_04_on_delete_restrict(self) -> None:
        """P7-MIG-NEG-04：外键 ON DELETE RESTRICT 阻断删除被引用对象。"""
        db_path = self.root / "neg4.db"
        database = Database(f"sqlite:///{db_path.as_posix()}")
        try:
            database.migrate(migrations_dir=_MIGRATIONS)
            _seed_legacy(db_path)
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                _insert_new_rows(conn)
                conn.commit()
                _reject(self, conn, "DELETE FROM projects WHERE id='PRJ-L'",
                        token="FOREIGN KEY")
                _reject(self, conn,
                        "DELETE FROM event_threads WHERE thread_id='ETH-C1'",
                        token="FOREIGN KEY")
                _reject(self, conn,
                        "DELETE FROM event_threads WHERE thread_id='ETH-H1'",
                        token="FOREIGN KEY")
                _reject(self, conn, "DELETE FROM tasks WHERE id='TSK-L'",
                        token="FOREIGN KEY")
                _reject(self, conn, "DELETE FROM tasks WHERE id='TSK-L2'",
                        token="FOREIGN KEY")
                # team_channels 被通知引用时，BEFORE DELETE 归档触发器先于
                # 复合外键 RESTRICT 拒绝删除，同样保证被引用频道不可硬删。
                _reject(self, conn,
                        "DELETE FROM team_channels WHERE channel_id='CH-L'",
                        token="team_channel_archive_only")
            finally:
                conn.close()
        finally:
            database.dispose()

    def test_p7_mig_neg_05_pure_append_and_contract_bytes(self) -> None:
        """P7-MIG-NEG-05：023 零 ALTER/DROP 且与契约 §2.3 围栏逐字节一致。"""
        path = _MIGRATIONS / f"{_NEW_VERSION}.sql"
        data = path.read_bytes()
        self.assertEqual(len(data), 12061)
        self.assertEqual(hashlib.sha256(data).hexdigest(), _CONTRACT_SHA256)
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(data.count(b"\r\n"), 0)
        self.assertTrue(data.endswith(b"\n") and not data.endswith(b"\n\n"))
        text = data.decode("utf-8")
        lowered = text.lower()
        self.assertNotIn("alter table", lowered)
        self.assertIsNone(re.search(r"\bdrop\s+(table|index|trigger)\b", lowered))
        contract = _CONTRACT.read_text(encoding="utf-8")
        blocks = re.findall(r"```sql\n(.*?)```", contract, re.S)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].encode("utf-8"), data)
        self.assertIn(
            "docs/contracts/phase7-gui-system-acceptance-contracts.md §2.3", text
        )


if __name__ == "__main__":
    unittest.main()
