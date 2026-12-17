"""Phase 7 P7-S3 TDD 验收：团队群聊、唯一 AI 发言门禁、通知与已读水线。

覆盖冻结契约 §5.2 用例编号（12 条）：
- ``P7-CHAT-POS-01`` 人类发消息 + 引用 + @ + 附件（消息落 router_inbox，正文 memory_artifacts，引用边）
- ``P7-CHAT-POS-02`` 内阁 Router 发言（speaker_kind='cabinet'）
- ``P7-CHAT-NEG-01`` 工部/刑部 Agent 发言 → cabinet_speaker_forbidden 403 零入队
- ``P7-CHAT-NEG-02`` Worker 发言 → forbidden 403 零入队
- ``P7-CHAT-NEG-03`` 通知重复 dedupe_key → 既有通知 deduped，不重复提醒
- ``P7-CHAT-NEG-04`` 两个内阁 Router → cabinet_router_ambiguous 409
- ``P7-CHAT-NEG-05`` (scope_key, idempotency_key) 幂等：同键同载荷回放；同键异载荷 chat_message_conflict 409
- ``P7-BUG-NEG-03`` 受限测试员访问频道列表/详情/人类/内阁发言一律 404，router_inbox 零入队；
                 AGT-RT 多项目混合防探测对照与审计 project_id IS NULL
- ``P7-NOTIFY-POS-01`` pending→delivered→read 时间戳与状态一致
- ``P7-NOTIFY-POS-02`` 断线 after_seq 补拉
- ``P7-NOTIFY-NEG-01`` 水线回退 422 read_cursor_regression 原值保持
- ``P7-NOTIFY-NEG-02`` 他人通知已读 404

另含静态前端契约（团队视图 10 个 testid、幂等槽位、after_seq、Escape）与 HttpRoutesTest（11 路由）。
全部临时库 tempfile 隔离，零仓库写入。
"""
from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path

from control_plane.db import Database
from control_plane.service import (
    AGENT,
    DEVELOPER,
    SUPREME,
    TESTER,
    WORKER,
    ActorContext,
    DomainError,
    LedgerService,
)

_TS = "2026-12-14T00:00:00+00:00"
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_WEB = Path(__file__).resolve().parents[1] / "control_plane" / "web"


def _seed(db_path: Path) -> None:
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            f"""
            INSERT INTO agent_identities
              (id, name, kind, role, status, actor_type, token_hash, created_at, updated_at, version)
            VALUES
              ('AGT-GOV','Gov','human','supreme_governor','active','supreme_governor',NULL,'{_TS}','{_TS}',1),
              ('AGT-DEV','Dev','human','developer','active','developer',NULL,'{_TS}','{_TS}',1),
              ('AGT-TEST','Test','human','tester','active','tester',NULL,'{_TS}','{_TS}',1),
              ('AGT-WRK','Wrk','agent','worker_service','active','worker_service',NULL,'{_TS}','{_TS}',1),
              ('AGT-CAB','Cab','agent','agent_service','active','agent_service',NULL,'{_TS}','{_TS}',1),
              ('AGT-CAB2','Cab2','agent','agent_service','active','agent_service',NULL,'{_TS}','{_TS}',1),
              ('AGT-WORKS','Works','agent','agent_service','active','agent_service',NULL,'{_TS}','{_TS}',1),
              ('AGT-OUT','Out','human','developer','active','developer',NULL,'{_TS}','{_TS}',1),
              ('AGT-RT','RT','human','developer','active','developer',NULL,'{_TS}','{_TS}',1);
            INSERT INTO projects (id, name, description, status, created_at, updated_at, version)
            VALUES
              ('PRJ-A','A','','active','{_TS}','{_TS}',1),
              ('PRJ-B','B','','active','{_TS}','{_TS}',1);
            INSERT INTO project_memberships
              (project_id, actor_id, project_role, granted_by, created_at)
            VALUES
              ('PRJ-A','AGT-DEV','developer','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-TEST','tester','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-WRK','worker_service','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-CAB','agent_service','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-CAB2','agent_service','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-WORKS','agent_service','AGT-GOV','{_TS}'),
              ('PRJ-B','AGT-DEV','developer','AGT-GOV','{_TS}'),
              ('PRJ-B','AGT-OUT','developer','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-RT','tester','AGT-GOV','{_TS}'),
              ('PRJ-B','AGT-RT','developer','AGT-GOV','{_TS}');
            INSERT INTO org_departments
              (id, project_id, department_key, display_name, max_active_agents,
               allowed_tiers_json, status, created_by, created_at, updated_at, version)
            VALUES
              ('DEPT-CAB','PRJ-A','cabinet','内阁',5,'[]','active','AGT-GOV','{_TS}','{_TS}',1),
              ('DEPT-WORKS','PRJ-A','works','工部',5,'[]','active','AGT-GOV','{_TS}','{_TS}',1);
            INSERT INTO org_agent_rosters
              (id, project_id, department_id, agent_identity_id, instance_id, position_key,
               capability_tier, certification_status, certified_by, certified_at,
               created_by, created_at, updated_at, version)
            VALUES
              ('ROST-CAB','PRJ-A','DEPT-CAB','AGT-CAB',NULL,'cabinet_router','T3','certified','AGT-GOV','{_TS}','AGT-GOV','{_TS}','{_TS}',1),
              ('ROST-CAB2','PRJ-A','DEPT-CAB','AGT-CAB2',NULL,'cabinet_router','T3','certified','AGT-GOV','{_TS}','AGT-GOV','{_TS}','{_TS}',1),
              ('ROST-WORKS','PRJ-A','DEPT-WORKS','AGT-WORKS',NULL,'worker','T1','certified','AGT-GOV','{_TS}','AGT-GOV','{_TS}','{_TS}',1);
            INSERT INTO agent_profiles
              (id, project_id, profile_key, display_name, role_kind, agent_identity_id, roster_id,
               allowed_actions_json, allowed_tools_json, allowed_executors_json,
               allowed_path_prefixes_json, max_concurrent_instances, status,
               created_by, created_at, updated_at, version)
            VALUES
              ('PROF-CAB','PRJ-A','cabinet_router','内阁路由','router','AGT-CAB','ROST-CAB','[]','[]','[]','[]',1,'active','AGT-GOV','{_TS}','{_TS}',1),
              ('PROF-WORKS','PRJ-A','works_router','工部路由','router','AGT-WORKS','ROST-WORKS','[]','[]','[]','[]',1,'active','AGT-GOV','{_TS}','{_TS}',1);
            """
        )
        conn.commit()
    finally:
        conn.close()


def _count(db_path: Path, sql: str, params: tuple = ()) -> int:
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else 0
    finally:
        conn.close()


def _exec(db_path: Path, sql: str, params: tuple = ()) -> None:
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _fetchall(db_path: Path, sql: str, params: tuple = ()) -> list:
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


class _Base(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7s3-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "team.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
        self.service = LedgerService(self.database)
        self.gov = ActorContext("AGT-GOV", SUPREME, "Gov")
        self.dev = ActorContext("AGT-DEV", DEVELOPER, "Dev")
        self.tester = ActorContext("AGT-TEST", TESTER, "Test")
        self.worker = ActorContext("AGT-WRK", WORKER, "Wrk")
        self.cab = ActorContext("AGT-CAB", AGENT, "Cab")
        self.cab2 = ActorContext("AGT-CAB2", AGENT, "Cab2")
        self.works = ActorContext("AGT-WORKS", AGENT, "Works")
        self.out = ActorContext("AGT-OUT", DEVELOPER, "Out")
        self.rt = ActorContext("AGT-RT", DEVELOPER, "RT")
        self.team_chat = importlib.import_module("control_plane.team_chat")

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    def _create_channel(self, actor, project_id="PRJ-A", *, key="general",
                        name="综合频道", idem="ch-create-1"):
        return self.team_chat.create_team_channel(
            self.service, actor, project_id,
            payload={"channel_key": key, "display_name": name},
            idempotency_key=idem,
        )

    def _send_human(self, actor, channel_id, *, body="hello", key="msg-1",
                    references=None, mentions=None, attachments=None, task_id=None):
        return self.team_chat.post_channel_message_human(
            self.service, actor, channel_id,
            payload={
                "body": body,
                "reference_event_ids": references or [],
                "mention_actor_ids": mentions or [],
                "attachment_artifact_ids": attachments or [],
                "task_id": task_id,
            },
            idempotency_key=key,
        )

    def _seed_artifact(self, artifact_id="ART-1", project_id="PRJ-A"):
        _exec(
            self.db_path,
            "INSERT INTO memory_artifacts (artifact_id, project_id, task_id, session_id, "
            "event_id, artifact_kind, storage_mode, storage_ref, storage_sha256, raw_preserved, "
            "byte_size, token_estimate, measurement_kind, visibility_scope, retention_class, "
            "ttl_at, credential_scan, idempotency_key, created_by, created_at, version) "
            "VALUES (?, ?, NULL, NULL, NULL, 'raw', 'inline', 'inline:seed', ?, 1, 5, "
            "NULL, 'unknown', 'channel_public', 'project', NULL, 'clean', ?, 'AGT-GOV', ?, 1)",
            (artifact_id, project_id, "a" * 64, "seed-" + artifact_id, _TS),
        )


class TeamChatTest(_Base):
    def test_p7_chat_pos_01_human_message_reference_mention_attachment(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        self._seed_artifact("ART-ATTACH")
        first = self._send_human(self.dev, cid, body="第一条", key="msg-base")
        ref_event = first["message"]["event_id"]
        sent = self._send_human(
            self.dev, cid, body="带引用@附件", key="msg-rich",
            references=[ref_event], mentions=["AGT-TEST"],
            attachments=["ART-ATTACH"])
        self.assertFalse(sent.get("deduped"))
        msg = sent["message"]
        self.assertTrue(msg["event_id"].startswith("EVT-"))
        # 消息落 router_inbox，conversation_ref = channel:<id>
        inbox = _fetchall(
            self.db_path,
            "SELECT conversation_ref, visibility_scope, payload_ref, payload_sha256 "
            "FROM router_inbox WHERE event_id = ?", (msg["event_id"],))
        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0]["conversation_ref"], f"channel:{cid}")
        self.assertEqual(inbox[0]["visibility_scope"], "channel_public")
        # 正文落 memory_artifacts
        artifact = _fetchall(
            self.db_path,
            "SELECT storage_ref FROM memory_artifacts WHERE artifact_id = ?",
            (inbox[0]["payload_ref"],))
        self.assertEqual(len(artifact), 1)
        self.assertIn("带引用@附件", artifact[0]["storage_ref"])
        # 引用边
        refs = _count(
            self.db_path,
            "SELECT COUNT(*) FROM event_references WHERE source_event_id = ? "
            "AND target_object_id = ?", (msg["event_id"], ref_event))
        self.assertEqual(refs, 1)
        # @mention 产生通知
        notes = _count(
            self.db_path,
            "SELECT COUNT(*) FROM team_notifications WHERE recipient_actor_id = 'AGT-TEST'")
        self.assertGreaterEqual(notes, 1)

    def test_p7_chat_pos_02_cabinet_router_message(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        sent = self.team_chat.post_cabinet_message(
            self.service, self.cab, cid,
            payload={"body": "内阁正式发言", "reference_event_ids": [],
                     "mention_actor_ids": [], "attachment_artifact_ids": [],
                     "task_id": None},
            idempotency_key="cab-1")
        self.assertEqual(sent["message"]["speaker_kind"], "cabinet")
        artifact = _fetchall(
            self.db_path,
            "SELECT storage_ref FROM memory_artifacts WHERE artifact_id = ?",
            (sent["message"]["payload_ref"],))
        self.assertIn("cabinet", artifact[0]["storage_ref"])

    def test_p7_chat_neg_01_non_cabinet_agent_rejected(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        before = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        with self.assertRaises(DomainError) as ctx:
            self.team_chat.post_cabinet_message(
                self.service, self.works, cid,
                payload={"body": "工部越权", "reference_event_ids": [],
                         "mention_actor_ids": [], "attachment_artifact_ids": [],
                         "task_id": None},
                idempotency_key="works-1")
        self.assertEqual(ctx.exception.code, "cabinet_speaker_forbidden")
        self.assertEqual(ctx.exception.status_code, 403)
        after = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        self.assertEqual(before, after)

    def test_p7_chat_neg_02_worker_speak_rejected(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        before = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        with self.assertRaises(DomainError) as ctx:
            self._send_human(self.worker, cid, body="worker 发言", key="wrk-1")
        self.assertEqual(ctx.exception.code, "forbidden")
        self.assertEqual(ctx.exception.status_code, 403)
        after = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        self.assertEqual(before, after)

    def test_p7_chat_neg_03_notification_dedupe(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        event = self._send_human(self.dev, cid, body="触发", key="notify-base")["message"]
        first = self.team_chat.create_team_notification(
            self.service, self.dev, "PRJ-A",
            channel_id=cid, recipient_actor_id="AGT-TEST",
            event_id=event["event_id"], notification_kind="human_action_required",
            dedupe_key="dedupe-12345", idempotency_key="note-1")
        second = self.team_chat.create_team_notification(
            self.service, self.dev, "PRJ-A",
            channel_id=cid, recipient_actor_id="AGT-TEST",
            event_id=event["event_id"], notification_kind="human_action_required",
            dedupe_key="dedupe-12345", idempotency_key="note-2")
        self.assertFalse(first.get("deduped"))
        self.assertTrue(second.get("deduped"))
        total = _count(
            self.db_path,
            "SELECT COUNT(*) FROM team_notifications "
            "WHERE project_id = 'PRJ-A' AND recipient_actor_id = 'AGT-TEST' "
            "AND dedupe_key = 'dedupe-12345'")
        self.assertEqual(total, 1)

    def test_p7_chat_neg_04_cabinet_router_ambiguous(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        _exec(
            self.db_path,
            "INSERT INTO agent_profiles (id, project_id, profile_key, display_name, role_kind, "
            "agent_identity_id, roster_id, allowed_actions_json, allowed_tools_json, "
            "allowed_executors_json, allowed_path_prefixes_json, max_concurrent_instances, "
            "status, created_by, created_at, updated_at, version) "
            "VALUES ('PROF-CAB2','PRJ-A','cabinet_router2','内阁路由2','router','AGT-CAB2',"
            "'ROST-CAB2','[]','[]','[]','[]',1,'active','AGT-GOV',?,?,1)",
            (_TS, _TS))
        before = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        with self.assertRaises(DomainError) as ctx:
            self.team_chat.post_cabinet_message(
                self.service, self.cab, cid,
                payload={"body": "双内阁", "reference_event_ids": [],
                         "mention_actor_ids": [], "attachment_artifact_ids": [],
                         "task_id": None},
                idempotency_key="cab-amb")
        self.assertEqual(ctx.exception.code, "cabinet_router_ambiguous")
        self.assertEqual(ctx.exception.status_code, 409)
        after = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        self.assertEqual(before, after)

    def test_p7_chat_neg_05_message_idempotency(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        first = self._send_human(self.dev, cid, body="同载荷", key="idem-msg")
        self.assertFalse(first.get("deduped"))
        replay = self._send_human(self.dev, cid, body="同载荷", key="idem-msg")
        self.assertTrue(replay.get("deduped"))
        self.assertEqual(replay["message"]["event_id"], first["message"]["event_id"])
        inbox = _count(
            self.db_path,
            "SELECT COUNT(*) FROM router_inbox WHERE conversation_ref = ?",
            (f"channel:{cid}",))
        self.assertEqual(inbox, 1)
        with self.assertRaises(DomainError) as ctx:
            self._send_human(self.dev, cid, body="异载荷", key="idem-msg")
        self.assertEqual(ctx.exception.code, "chat_message_conflict")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_p7_bug_neg_03_restricted_tester_channel_isolation(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        before = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        calls = [
            lambda: self.team_chat.list_team_channels(self.service, self.tester, "PRJ-A"),
            lambda: self.team_chat.get_team_channel(self.service, self.tester, cid),
            lambda: self._send_human(self.tester, cid, body="t", key="t-send"),
            lambda: self.team_chat.post_cabinet_message(
                self.service, self.tester, cid,
                payload={"body": "t", "reference_event_ids": [], "mention_actor_ids": [],
                         "attachment_artifact_ids": [], "task_id": None},
                idempotency_key="t-cab"),
        ]
        for call in calls:
            with self.assertRaises(DomainError) as ctx:
                call()
            self.assertEqual(ctx.exception.code, "restricted_scope_forbidden")
            self.assertEqual(ctx.exception.status_code, 404)
        after = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        self.assertEqual(before, after)

    def test_p7_bug_neg_03_project_tester_role_indistinguishable(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        missing = "TCH-missing"
        null_before = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' AND project_id IS NULL")
        with self.assertRaises(DomainError) as exist_ctx:
            self.team_chat.get_team_channel(self.service, self.rt, cid)
        with self.assertRaises(DomainError) as missing_ctx:
            self.team_chat.get_team_channel(self.service, self.rt, missing)
        e1, e2 = exist_ctx.exception, missing_ctx.exception
        self.assertEqual(e1.status_code, 404)
        self.assertEqual(e2.status_code, 404)
        self.assertEqual(e1.code, e2.code)
        self.assertEqual(e1.message, e2.message)
        self.assertNotIn(channel["display_name"], e1.message or "")
        null_after = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' AND project_id IS NULL")
        self.assertEqual(null_after - null_before, 1)
        # 同一调用者 PRJ-B developer 正常建频道
        b = self._create_channel(self.rt, project_id="PRJ-B", key="rt-b", idem="rt-b-ch")
        self.assertTrue(b["channel"]["channel_id"].startswith("TCH"))


class NotificationTest(_Base):
    def _make_note(self, recipient="AGT-DEV", dedupe="note-key-001"):
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        event = self._send_human(self.dev, cid, body="触发", key="n-base")["message"]
        return cid, event["event_id"], self.team_chat.create_team_notification(
            self.service, self.dev, "PRJ-A",
            channel_id=cid, recipient_actor_id=recipient,
            event_id=event["event_id"], notification_kind="human_action_required",
            dedupe_key=dedupe, idempotency_key="mk-" + dedupe)["notification"]

    def test_p7_notify_pos_01_pending_delivered_read(self) -> None:
        cid, event_id, note = self._make_note(recipient="AGT-DEV", dedupe="pos00001")
        nid = note["notification_id"]
        self.assertEqual(
            _count(self.db_path,
                   "SELECT status FROM team_notifications WHERE notification_id = ?", (nid,)),
            "pending")
        result = self.team_chat.mark_notification_read(
            self.service, self.dev, nid,
            payload={"expected_version": note["version"]}, idempotency_key="read-1")
        self.assertEqual(result["notification"]["status"], "read")
        row = _fetchall(
            self.db_path,
            "SELECT status, delivered_at, read_at FROM team_notifications "
            "WHERE notification_id = ?", (nid,))[0]
        self.assertEqual(row["status"], "read")
        self.assertIsNotNone(row["delivered_at"])
        self.assertIsNotNone(row["read_at"])

    def test_p7_notify_pos_02_after_seq_replay(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        event = self._send_human(self.dev, cid, body="触发", key="seq-base")["message"]
        seqs = []
        for idx in range(1, 4):
            note = self.team_chat.create_team_notification(
                self.service, self.dev, "PRJ-A",
                channel_id=cid, recipient_actor_id="AGT-DEV",
                event_id=event["event_id"], notification_kind="human_action_required",
                dedupe_key=f"dedupe-seq-{idx}", idempotency_key=f"seq-{idx}")["notification"]
            seqs.append(note["seq_id"])
        delta = self.team_chat.list_notifications(
            self.service, self.dev, "PRJ-A", after_seq=seqs[0])
        got = [item["seq_id"] for item in delta["notifications"]]
        self.assertEqual(got, sorted([seqs[1], seqs[2]]))
        self.assertEqual(len(got), len(set(got)))

    def test_p7_notify_neg_01_cursor_regression(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        advanced = self.team_chat.advance_read_cursor(
            self.service, self.dev, "PRJ-A", cid,
            payload={"last_read_seq": 5, "expected_version": None},
            idempotency_key="cur-1")
        self.assertEqual(advanced["cursor"]["last_read_seq"], 5)
        with self.assertRaises(DomainError) as ctx:
            self.team_chat.advance_read_cursor(
                self.service, self.dev, "PRJ-A", cid,
                payload={"last_read_seq": 3, "expected_version": None},
                idempotency_key="cur-2")
        self.assertEqual(ctx.exception.code, "read_cursor_regression")
        self.assertEqual(ctx.exception.status_code, 422)
        row = _fetchall(
            self.db_path,
            "SELECT last_read_seq FROM notification_read_cursors "
            "WHERE project_id='PRJ-A' AND recipient_actor_id='AGT-DEV' AND channel_id=?", (cid,))[0]
        self.assertEqual(row["last_read_seq"], 5)

    def test_p7_notify_neg_02_other_recipient_read(self) -> None:
        cid, event_id, note = self._make_note(recipient="AGT-DEV", dedupe="neg00002")
        with self.assertRaises(DomainError) as ctx:
            self.team_chat.mark_notification_read(
                self.service, self.out, note["notification_id"],
                payload={"expected_version": note["version"]}, idempotency_key="read-out")
        self.assertEqual(ctx.exception.code, "notification_not_found")
        self.assertEqual(ctx.exception.status_code, 404)


class StaticFrontendTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self.html = (_WEB / "index.html").read_text(encoding="utf-8")
        self.css = (_WEB / "styles.css").read_text(encoding="utf-8")
        # R2-A1 模块化：团队群聊/待我处理逻辑拆入 team_inbox.js（经 /assets/team_inbox.js 挂载），
        # 静态契约按 R0 §4 同时核验 app.js 与 team_inbox.js。
        self.js = (_WEB / "app.js").read_text(encoding="utf-8") + "\n" + (
            _WEB / "team_inbox.js").read_text(encoding="utf-8")

    def test_p7_ui_pos_team_static_contract(self) -> None:
        for testid in [
            "team-channel-list", "team-channel-item", "team-message-list",
            "team-message-item", "team-composer", "team-send",
            "team-mention-picker", "team-attachment-picker",
            "team-notification-badge", "team-notification-panel",
        ]:
            self.assertIn(f'data-testid="{testid}"', self.html, testid)
        # 幂等 / 补拉 / 焦点归还
        self.assertIn("sessionStorage.removeItem", self.js)
        self.assertIn("crypto.randomUUID", self.js)
        self.assertIn("after_seq", self.js)
        self.assertIn("Escape", self.js)
        # 既有 V0.2 / P7-S2 关键点零回归
        for marker in ['data-testid="nav-team"', 'data-testid="workbench-session-sidebar"',
                       'data-testid="state-stale"', 'id="main-content"', 'class="skip-link"']:
            self.assertIn(marker, self.html, marker)
        # 禁用词红线（“团队群聊”按 R0 §4 反转：新架构一级入口即为团队群聊）
        self.assertIn("团队群聊", self.html)
        for banned in ['data-view="chat"', 'id="worker-panel"', 'id="chat-feed"']:
            self.assertNotIn(banned, self.html, banned)
        self.assertNotIn("http://", self.html)
        self.assertNotIn("https://", self.html)
        lowered = self.js.lower()
        for banned in ["innerhtml", "mock", "loadchat", "chat-feed", "leases", '"0".repeat(64)']:
            self.assertNotIn(banned.lower(), lowered, banned)

    def test_p7_ui_r2_notification_incremental_and_read_cursor(self) -> None:
        self.assertIn("teamNotifyAfterSeq", self.js)
        self.assertIn("/read-cursor", self.js)
        self.assertIn("/dismiss", self.js)
        self.assertIn("pending-notify-read-", self.js)
        self.assertIn("speaker_kind", self.js)
        self.assertIn("team-attachment-picker", self.js)
        self.assertIn("chan-form", self.js)
        self.assertIn("sendTeamMessage", self.js)
        self.assertIn("team-new-channel", self.js)
        self.assertTrue(self.js.endswith("\n"), "app.js must end with LF")
        self.assertFalse(self.js.endswith("\n\n"), "app.js must end with a single LF")


class R2RegressionTest(_Base):
    """P7-S3 总管 R2 预审 8 项缺陷的回归对照。"""

    def test_r2_channel_create_idempotent_replay_then_conflict(self) -> None:
        first = self._create_channel(self.dev, key="general", idem="same-key")
        replay = self._create_channel(self.dev, key="general", idem="same-key")
        self.assertFalse(first.get("deduped"))
        self.assertTrue(replay.get("deduped"))
        self.assertEqual(
            replay["channel"]["channel_id"], first["channel"]["channel_id"])
        with self.assertRaises(DomainError) as ctx:
            self._create_channel(self.dev, key="general", idem="other-key")
        self.assertEqual(ctx.exception.code, "chat_channel_conflict")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_r2_archived_channel_rejects_new_message(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        archived = self.team_chat.update_team_channel(
            self.service, self.dev, cid,
            payload={"status": "archived", "expected_version": channel["version"]},
            idempotency_key="archive-1")
        self.assertEqual(archived["channel"]["status"], "archived")
        before = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        with self.assertRaises(DomainError) as human_ctx:
            self._send_human(self.dev, cid, body="归档后人类", key="archived-human")
        self.assertEqual(human_ctx.exception.code, "chat_channel_conflict")
        self.assertEqual(human_ctx.exception.status_code, 409)
        with self.assertRaises(DomainError) as cab_ctx:
            self.team_chat.post_cabinet_message(
                self.service, self.cab, cid,
                payload={"body": "归档后内阁", "reference_event_ids": [],
                         "mention_actor_ids": [], "attachment_artifact_ids": [],
                         "task_id": None},
                idempotency_key="archived-cabinet")
        self.assertEqual(cab_ctx.exception.code, "chat_channel_conflict")
        self.assertEqual(cab_ctx.exception.status_code, 409)
        after = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        self.assertEqual(before, after)

    def test_r2_mention_cross_project_rejected(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        before_inbox = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        before_notes = _count(self.db_path, "SELECT COUNT(*) FROM team_notifications")
        with self.assertRaises(DomainError) as ctx:
            self._send_human(
                self.dev, cid, body="跨项目@", key="xproj-1", mentions=["AGT-OUT"])
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(ctx.exception.code, "not_found")
        self.assertEqual(before_inbox, _count(
            self.db_path, "SELECT COUNT(*) FROM router_inbox"))
        self.assertEqual(before_notes, _count(
            self.db_path, "SELECT COUNT(*) FROM team_notifications"))

    def test_r2_reference_event_validation(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        with self.assertRaises(DomainError) as prefix_ctx:
            self._send_human(
                self.dev, cid, body="坏引用", key="bad-ref",
                references=["NOT-EVT-1"])
        self.assertEqual(prefix_ctx.exception.status_code, 422)
        many = [f"EVT-{index:04d}" for index in range(21)]
        with self.assertRaises(DomainError) as count_ctx:
            self._send_human(
                self.dev, cid, body="太多引用", key="many-ref", references=many)
        self.assertEqual(count_ctx.exception.status_code, 422)
        with self.assertRaises(DomainError) as mention_ctx:
            self._send_human(
                self.dev, cid, body="太多@", key="many-mention",
                mentions=[f"AGT-{index:03d}" for index in range(21)])
        self.assertEqual(mention_ctx.exception.status_code, 422)

    def test_r2_duplicate_active_router_profile_ambiguous(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        _exec(
            self.db_path,
            "INSERT INTO agent_profiles (id, project_id, profile_key, display_name, role_kind, "
            "agent_identity_id, roster_id, allowed_actions_json, allowed_tools_json, "
            "allowed_executors_json, allowed_path_prefixes_json, max_concurrent_instances, "
            "status, created_by, created_at, updated_at, version) "
            "VALUES ('PROF-CAB-DUP','PRJ-A','cabinet_router_dup','内阁路由重复','router',"
            "'AGT-CAB','ROST-CAB','[]','[]','[]','[]',1,'active','AGT-GOV',?,?,1)",
            (_TS, _TS))
        before = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        with self.assertRaises(DomainError) as ctx:
            self.team_chat.post_cabinet_message(
                self.service, self.cab, cid,
                payload={"body": "同 actor 双 profile", "reference_event_ids": [],
                         "mention_actor_ids": [], "attachment_artifact_ids": [],
                         "task_id": None},
                idempotency_key="cab-dup")
        self.assertEqual(ctx.exception.code, "cabinet_router_ambiguous")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(before, _count(
            self.db_path, "SELECT COUNT(*) FROM router_inbox"))

    def test_r2_project_tester_cabinet_probe_indistinguishable(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        payload = {"body": "探测", "reference_event_ids": [], "mention_actor_ids": [],
                   "attachment_artifact_ids": [], "task_id": None}
        null_before = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' "
            "AND project_id IS NULL")
        before_inbox = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        with self.assertRaises(DomainError) as exist_ctx:
            self.team_chat.post_cabinet_message(
                self.service, self.rt, cid, payload=payload, idempotency_key="rt-cab-x")
        with self.assertRaises(DomainError) as missing_ctx:
            self.team_chat.post_cabinet_message(
                self.service, self.rt, "TCH-missing", payload=payload,
                idempotency_key="rt-cab-m")
        e1, e2 = exist_ctx.exception, missing_ctx.exception
        self.assertEqual(e1.status_code, 404)
        self.assertEqual(e2.status_code, 404)
        self.assertEqual(e1.code, e2.code)
        self.assertEqual(e1.message, e2.message)
        self.assertNotIn(channel["display_name"], e1.message or "")
        null_after = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' "
            "AND project_id IS NULL")
        self.assertEqual(null_after - null_before, 1)
        self.assertEqual(before_inbox, _count(
            self.db_path, "SELECT COUNT(*) FROM router_inbox"))

    def test_r2_advance_cursor_probe_and_first_version(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        with self.assertRaises(DomainError) as exist_ctx:
            self.team_chat.advance_read_cursor(
                self.service, self.out, "PRJ-A", cid,
                payload={"last_read_seq": 1, "expected_version": None},
                idempotency_key="out-cur-1")
        with self.assertRaises(DomainError) as missing_ctx:
            self.team_chat.advance_read_cursor(
                self.service, self.out, "PRJ-A", "TCH-missing",
                payload={"last_read_seq": 1, "expected_version": None},
                idempotency_key="out-cur-2")
        e1, e2 = exist_ctx.exception, missing_ctx.exception
        self.assertEqual(e1.status_code, 404)
        self.assertEqual(e2.status_code, 404)
        self.assertEqual(e1.code, "project_not_found")
        self.assertEqual(e2.code, "project_not_found")
        self.assertEqual(e1.message, e2.message)
        with self.assertRaises(DomainError) as first_ctx:
            self.team_chat.advance_read_cursor(
                self.service, self.dev, "PRJ-A", cid,
                payload={"last_read_seq": 3, "expected_version": 1},
                idempotency_key="dev-cur-first")
        self.assertEqual(first_ctx.exception.code, "stale_version")
        self.assertEqual(first_ctx.exception.status_code, 409)
        self.assertEqual(
            _count(self.db_path, "SELECT COUNT(*) FROM notification_read_cursors"), 0)

    def test_r2_list_channel_messages_projection(self) -> None:
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        self._send_human(self.dev, cid, body="正文可见", key="proj-1")
        data = self.team_chat.list_channel_messages(self.service, self.dev, cid)
        self.assertGreaterEqual(len(data["messages"]), 1)
        msg = data["messages"][-1]
        self.assertEqual(msg["speaker_kind"], "human")
        self.assertEqual(msg["body"], "正文可见")
        self.assertEqual(msg["mention_actor_ids"], [])
        self.assertEqual(msg["attachment_artifact_ids"], [])
        self.assertEqual(
            _count(self.db_path, "SELECT COUNT(*) FROM router_scope_sessions"), 1)

    def test_r3_advance_read_cursor_restricted_tester_indistinguishable(self) -> None:
        """R3 P1-1：受限测试员推进读游标不得通过 404 差异探测频道存在。"""
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        missing = "TCH-missing"
        payload = {"last_read_seq": 1, "expected_version": None}

        null_before = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' "
            "AND project_id IS NULL")
        nonnull_before = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' "
            "AND project_id IS NOT NULL")
        cursors_before = _count(
            self.db_path, "SELECT COUNT(*) FROM notification_read_cursors")

        probes = [
            (self.tester, cid, "r3-cur-test-exist"),
            (self.tester, missing, "r3-cur-test-missing"),
            (self.rt, cid, "r3-cur-rt-exist"),
            (self.rt, missing, "r3-cur-rt-missing"),
        ]
        results = []
        for actor, channel_id, idem in probes:
            with self.assertRaises(DomainError) as ctx:
                self.team_chat.advance_read_cursor(
                    self.service, actor, "PRJ-A", channel_id,
                    payload=payload, idempotency_key=idem)
            results.append(ctx.exception)

        for exc in results:
            self.assertEqual(exc.status_code, 404)
            self.assertEqual(exc.code, "restricted_scope_forbidden")
            self.assertEqual(
                exc.message, "restricted tester scope is isolated and not exposed")
        # 全局 tester 与项目 tester、已存在频道与缺失频道四种组合完全同码同文案
        self.assertEqual(
            len({(e.status_code, e.code, e.message) for e in results}), 1)
        self.assertNotIn(channel["display_name"], results[0].message or "")

        null_after = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' "
            "AND project_id IS NULL")
        nonnull_after = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' "
            "AND project_id IS NOT NULL")
        # 四次受限探测各落一条 project_id IS NULL 的 auth.forbidden 审计
        self.assertEqual(null_after - null_before, 4)
        # 受限路径绝不写带项目维度的 forbidden 审计
        self.assertEqual(nonnull_after - nonnull_before, 0)
        # 受限探测零游标插入
        self.assertEqual(
            cursors_before,
            _count(self.db_path, "SELECT COUNT(*) FROM notification_read_cursors"))

        # 同一 AGT-RT 在 PRJ-B（developer）正常推进游标不受误伤
        bchannel = self._create_channel(
            self.rt, project_id="PRJ-B", key="rt-b", idem="rt-b-ch")
        bcid = bchannel["channel"]["channel_id"]
        advanced = self.team_chat.advance_read_cursor(
            self.service, self.rt, "PRJ-B", bcid,
            payload={"last_read_seq": 7, "expected_version": None},
            idempotency_key="rt-b-cur")
        self.assertEqual(advanced["cursor"]["last_read_seq"], 7)
        self.assertEqual(advanced["cursor"]["recipient_actor_id"], "AGT-RT")
        self.assertEqual(advanced["cursor"]["channel_id"], bcid)
        self.assertEqual(
            _count(
                self.db_path,
                "SELECT COUNT(*) FROM notification_read_cursors "
                "WHERE project_id='PRJ-B' AND recipient_actor_id='AGT-RT' "
                "AND channel_id=? AND last_read_seq=7", (bcid,)),
            1)

    def test_r3_create_notification_project_tester_indistinguishable(self) -> None:
        """R3 P1-2：项目 tester 角色创建通知不得通过 404 差异探测频道存在。"""
        channel = self._create_channel(self.dev)["channel"]
        cid = channel["channel_id"]
        missing = "TCH-missing"
        event_id = self._send_human(
            self.dev, cid, body="触发", key="r3-note-base")["message"]["event_id"]

        null_before = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' "
            "AND project_id IS NULL")
        nonnull_before = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' "
            "AND project_id IS NOT NULL")
        notes_before = _count(
            self.db_path, "SELECT COUNT(*) FROM team_notifications")

        # AGT-RT（项目角色 tester）现有频道 vs 缺失频道：同 404 restricted_scope_forbidden
        rt_results = []
        for channel_id, idem in [
                (cid, "r3-note-rt-exist"), (missing, "r3-note-rt-missing")]:
            with self.assertRaises(DomainError) as ctx:
                self.team_chat.create_team_notification(
                    self.service, self.rt, "PRJ-A",
                    channel_id=channel_id, recipient_actor_id="AGT-DEV",
                    event_id=event_id, notification_kind="human_action_required",
                    dedupe_key="r3-dedupe-rt", idempotency_key=idem)
            rt_results.append(ctx.exception)
        for exc in rt_results:
            self.assertEqual(exc.status_code, 404)
            self.assertEqual(exc.code, "restricted_scope_forbidden")
            self.assertEqual(
                exc.message, "restricted tester scope is isolated and not exposed")
        self.assertEqual(
            len({(e.status_code, e.code, e.message) for e in rt_results}), 1)
        self.assertNotIn(channel["display_name"], rt_results[0].message or "")

        # AGT-TEST（全局 tester）现有频道 vs 缺失频道：同 403 forbidden
        test_results = []
        for channel_id, idem in [
                (cid, "r3-note-test-exist"), (missing, "r3-note-test-missing")]:
            with self.assertRaises(DomainError) as ctx:
                self.team_chat.create_team_notification(
                    self.service, self.tester, "PRJ-A",
                    channel_id=channel_id, recipient_actor_id="AGT-DEV",
                    event_id=event_id, notification_kind="human_action_required",
                    dedupe_key="r3-dedupe-test", idempotency_key=idem)
            test_results.append(ctx.exception)
        for exc in test_results:
            self.assertEqual(exc.status_code, 403)
            self.assertEqual(exc.code, "forbidden")
        self.assertEqual(
            len({(e.status_code, e.code) for e in test_results}), 1)

        # 零通知插入
        self.assertEqual(
            notes_before,
            _count(self.db_path, "SELECT COUNT(*) FROM team_notifications"))

        null_after = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' "
            "AND project_id IS NULL")
        nonnull_after = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden' "
            "AND project_id IS NOT NULL")
        # AGT-RT 两次受限探测各落一条 project_id IS NULL 审计
        self.assertEqual(null_after - null_before, 2)
        # AGT-TEST 两次走 _deny，落带 PRJ-A 维度的 forbidden 审计
        self.assertEqual(nonnull_after - nonnull_before, 2)

        # 同一 AGT-RT 在 PRJ-B（developer）正常创建通知不受误伤
        bchannel = self._create_channel(
            self.rt, project_id="PRJ-B", key="rt-b", idem="rt-b-n-ch")
        bcid = bchannel["channel"]["channel_id"]
        bevent_id = self._send_human(
            self.rt, bcid, body="触发B", key="r3-note-b-base")["message"]["event_id"]
        note = self.team_chat.create_team_notification(
            self.service, self.rt, "PRJ-B",
            channel_id=bcid, recipient_actor_id="AGT-DEV",
            event_id=bevent_id, notification_kind="human_action_required",
            dedupe_key="r3-dedupe-pb", idempotency_key="r3-note-pb")["notification"]
        self.assertEqual(note["status"], "pending")
        self.assertEqual(note["project_id"], "PRJ-B")
        self.assertEqual(note["recipient_actor_id"], "AGT-DEV")
        self.assertEqual(
            _count(
                self.db_path,
                "SELECT COUNT(*) FROM team_notifications WHERE notification_id = ?",
                (note["notification_id"],)),
            1)


class HttpRoutesTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7s3-http-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_url = f"sqlite:///{(self.root / 'http.db').as_posix()}"
        os.environ.pop("IMPERIAL_BOOTSTRAP_TOKEN", None)
        try:
            from control_plane.api import create_app
            from tests.stage1.asgi_client import SyncASGIClient
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"ASGI client unavailable: {exc}")
        self.app = create_app(self.db_url)
        self.client = SyncASGIClient(self.app)
        boot = self.client.post("/api/v1/auth/bootstrap", json={"name": "Http Gov"})
        assert boot.status_code == 200, boot.text
        self.token = boot.json()["token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}
        project = self.client.post(
            "/api/v1/projects", json={"name": "Http Project", "description": ""},
            headers={**self.headers, "Idempotency-Key": "http-project"})
        assert project.status_code == 200, project.text
        self.project_id = project.json()["id"]

    def tearDown(self) -> None:
        try:
            self.app.state.database.dispose()
        finally:
            self._tmp.cleanup()

    def test_http_team_routes(self) -> None:
        base = f"/api/v1/projects/{self.project_id}"
        created = self.client.post(
            f"{base}/team-channels",
            json={"channel_key": "general", "display_name": "综合"},
            headers={**self.headers, "Idempotency-Key": "http-ch"})
        self.assertEqual(created.status_code, 200, created.text)
        cid = created.json()["channel"]["channel_id"]
        self.assertTrue(cid.startswith("TCH"))

        listing = self.client.get(f"{base}/team-channels", headers=self.headers)
        self.assertEqual(listing.status_code, 200, listing.text)

        detail = self.client.get(f"/api/v1/team-channels/{cid}", headers=self.headers)
        self.assertEqual(detail.status_code, 200, detail.text)

        patched = self.client.patch(
            f"/api/v1/team-channels/{cid}",
            json={"display_name": "综合改", "expected_version": 1},
            headers={**self.headers, "Idempotency-Key": "http-upd"})
        self.assertEqual(patched.status_code, 200, patched.text)

        sent = self.client.post(
            f"/api/v1/team-channels/{cid}/messages",
            json={"body": "HTTP 消息"},
            headers={**self.headers, "Idempotency-Key": "http-msg"})
        self.assertEqual(sent.status_code, 200, sent.text)

        messages = self.client.get(
            f"/api/v1/team-channels/{cid}/messages", headers=self.headers)
        self.assertEqual(messages.status_code, 200, messages.text)
        self.assertIn("messages", messages.json())

        cursor = self.client.post(
            f"{base}/team-channels/{cid}/read-cursor",
            json={"last_read_seq": 0},
            headers={**self.headers, "Idempotency-Key": "http-cur"})
        self.assertEqual(cursor.status_code, 200, cursor.text)

        notes = self.client.get(f"{base}/notifications", headers=self.headers)
        self.assertEqual(notes.status_code, 200, notes.text)


if __name__ == "__main__":
    unittest.main()
