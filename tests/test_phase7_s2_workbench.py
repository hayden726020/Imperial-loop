"""Phase 7 P7-S2 TDD 验收：工作台会话、控制投影与 Imperial Minimal 六态骨架。

覆盖冻结契约 §5.2 用例：
- ``P7-WB-POS-01`` 建会话 + 发消息单调刷新 + 侧栏可见
- ``P7-WB-POS-02`` 重连 after_seq 补拉无重复无遗漏
- ``P7-WB-NEG-01`` 跨项目/他人私有/WORKER 私有 404；受限测试员全栈 404；非所有者 403
- ``P7-WB-NEG-02`` 同键同载荷幂等、同键异载荷 409、expected_version 过期 409
- ``P7-UI-POS-01`` 静态 DOM/CSS/JS 契约（data-testid/六态/可访问性/幂等提交/补拉）

服务层、静态契约在同一进程真实执行；HTTP 路由类使用进程内 ASGI TestClient
（若沙箱拒绝 loopback 需由总管原生补跑）。全部临时库使用 tempfile 隔离，零仓库写入。
"""
from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path

from control_plane.db import Database
from control_plane.router_runtime import RouterRuntimeService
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
              ('AGT-AGT','Ag','agent','agent_service','active','agent_service',NULL,'{_TS}','{_TS}',1),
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
              ('PRJ-A','AGT-AGT','agent_service','AGT-GOV','{_TS}'),
              ('PRJ-B','AGT-DEV','developer','AGT-GOV','{_TS}'),
              ('PRJ-B','AGT-OUT','developer','AGT-GOV','{_TS}'),
              ('PRJ-A','AGT-RT','tester','AGT-GOV','{_TS}'),
              ('PRJ-B','AGT-RT','developer','AGT-GOV','{_TS}');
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


class _WorkbenchBase(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7s2-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "workbench.db"
        self.database = Database(f"sqlite:///{self.db_path.as_posix()}")
        self.database.migrate(migrations_dir=_MIGRATIONS)
        _seed(self.db_path)
        self.service = LedgerService(self.database)
        self.runtime = RouterRuntimeService(self.database)
        self.gov = ActorContext("AGT-GOV", SUPREME, "Gov")
        self.dev = ActorContext("AGT-DEV", DEVELOPER, "Dev")
        self.tester = ActorContext("AGT-TEST", TESTER, "Test")
        self.worker = ActorContext("AGT-WRK", WORKER, "Wrk")
        self.agent = ActorContext("AGT-AGT", AGENT, "Ag")
        self.out = ActorContext("AGT-OUT", DEVELOPER, "Out")
        self.rt = ActorContext("AGT-RT", DEVELOPER, "RT")
        self.team_chat = importlib.import_module("control_plane.team_chat")
        self.gui_views = importlib.import_module("control_plane.gui_views")

    def tearDown(self) -> None:
        self.database.dispose()
        self._tmp.cleanup()

    def _create(self, actor, project_id="PRJ-A", *, title="会话", scope="personal_private",
                key="create-1"):
        return self.team_chat.create_workbench_conversation(
            self.service, actor, project_id,
            payload={"title": title, "visibility_scope": scope},
            idempotency_key=key,
        )

    def _send(self, actor, conversation_id, *, key, project_id="PRJ-A",
              scope="personal_private", payload_ref="inline:one"):
        return self.runtime.enqueue_router_event(
            actor, project_id=project_id,
            conversation_ref=f"conversation:{conversation_id}",
            visibility_scope=scope, event_type="message",
            payload_ref=payload_ref, payload_sha256="a" * 64,
            idempotency_key=key,
        )

    def _conv_row(self, conversation_id):
        from control_plane.models import WorkbenchConversation
        with self.database.session() as session:
            return session.get(WorkbenchConversation, conversation_id)


class WorkbenchServiceTest(_WorkbenchBase):
    def test_p7_wb_pos_01_create_and_send_monotonic(self) -> None:
        created = self._create(self.dev, title="需求沟通")
        conv = created["conversation"]
        self.assertTrue(conv["conversation_id"].startswith("WBC-"))
        self.assertEqual(conv["owner_actor_id"], "AGT-DEV")
        self.assertEqual(conv["visibility_scope"], "personal_private")

        listing = self.team_chat.list_workbench_conversations(
            self.service, self.dev, "PRJ-A")
        ids = [item["conversation_id"] for item in listing["conversations"]]
        self.assertIn(conv["conversation_id"], ids)

        self._send(self.dev, conv["conversation_id"], key="m-1")
        first = self._conv_row(conv["conversation_id"])
        self.assertEqual(first.last_message_seq, 1)
        self.assertEqual(first.version, 2)
        self.assertIsNotNone(first.last_message_at)

        self._send(self.dev, conv["conversation_id"], key="m-2", payload_ref="inline:two")
        second = self._conv_row(conv["conversation_id"])
        self.assertEqual(second.last_message_seq, 2)
        self.assertEqual(second.version, 3)

    def test_p7_wb_pos_02_after_seq_replay(self) -> None:
        conv = self._create(self.dev)["conversation"]
        cid = conv["conversation_id"]
        for idx in range(1, 4):
            self._send(self.dev, cid, key=f"msg-{idx}", payload_ref=f"inline:{idx}")
        delta = self.team_chat.list_conversation_messages(
            self.service, self.dev, cid, after_seq=1)
        seqs = [item["seq_id"] for item in delta["messages"]]
        self.assertEqual(seqs, [2, 3])
        self.assertEqual(len(seqs), len(set(seqs)))
        full = self.team_chat.list_conversation_messages(self.service, self.dev, cid)
        self.assertEqual([item["seq_id"] for item in full["messages"]], [1, 2, 3])

    def test_p7_wb_neg_01_cross_project_and_private_404(self) -> None:
        conv_b = self._create(self.gov, project_id="PRJ-B", title="B 会话",
                              key="cb")["conversation"]
        with self.assertRaises(DomainError) as ctx:
            self.team_chat.update_workbench_conversation(
                self.service, self.dev, conv_b["conversation_id"],
                payload={"title": "越权", "expected_version": 1},
                idempotency_key="u-cross")
        self.assertEqual(ctx.exception.code, "conversation_not_found")
        self.assertEqual(ctx.exception.status_code, 404)
        with self.assertRaises(DomainError) as ctx2:
            self.team_chat.list_conversation_messages(
                self.service, self.dev, conv_b["conversation_id"])
        self.assertEqual(ctx2.exception.code, "conversation_not_found")

        private = self._create(self.gov, title="Gov 私有",
                               scope="personal_private", key="cp")["conversation"]
        with self.assertRaises(DomainError) as ctx3:
            self.team_chat.list_conversation_messages(
                self.service, self.dev, private["conversation_id"])
        self.assertEqual(ctx3.exception.code, "conversation_not_found")

        with self.assertRaises(DomainError) as ctx4:
            self.team_chat.list_conversation_messages(
                self.service, self.worker, private["conversation_id"])
        self.assertEqual(ctx4.exception.code, "conversation_not_found")

    def test_p7_wb_neg_01_non_owner_project_internal_403(self) -> None:
        shared = self._create(self.gov, title="共享", scope="project_internal",
                              key="ci")["conversation"]
        with self.assertRaises(DomainError) as ctx:
            self.team_chat.update_workbench_conversation(
                self.service, self.dev, shared["conversation_id"],
                payload={"title": "改", "expected_version": 1},
                idempotency_key="u-shared")
        self.assertEqual(ctx.exception.code, "conversation_owner_required")
        self.assertEqual(ctx.exception.status_code, 403)

    def test_p7_wb_neg_01_restricted_tester_404_and_audit(self) -> None:
        dev_conv = self._create(self.dev)["conversation"]
        cid = dev_conv["conversation_id"]
        inbox_before = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")

        calls = [
            lambda: self._create(self.tester, key="t-create"),
            lambda: self.team_chat.list_workbench_conversations(
                self.service, self.tester, "PRJ-A"),
            lambda: self.team_chat.update_workbench_conversation(
                self.service, self.tester, cid,
                payload={"title": "x", "expected_version": 1},
                idempotency_key="t-update"),
            lambda: self.team_chat.list_conversation_messages(
                self.service, self.tester, cid),
            lambda: self._send(self.tester, cid, key="t-send"),
        ]
        for call in calls:
            with self.assertRaises(DomainError) as ctx:
                call()
            self.assertEqual(ctx.exception.code, "restricted_scope_forbidden")
            self.assertEqual(ctx.exception.status_code, 404)

        inbox_after = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        self.assertEqual(inbox_before, inbox_after)
        forbidden = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events WHERE action='auth.forbidden'")
        self.assertGreaterEqual(forbidden, len(calls))

    def test_p7_wb_neg_02_idempotent_replay(self) -> None:
        first = self._create(self.dev, key="idem-1")
        replay = self._create(self.dev, key="idem-1")
        self.assertEqual(
            first["conversation"]["conversation_id"],
            replay["conversation"]["conversation_id"])
        self.assertTrue(replay.get("deduped"))

    def test_p7_wb_neg_02_idempotency_conflict(self) -> None:
        self._create(self.dev, title="原", key="idem-2")
        with self.assertRaises(DomainError) as ctx:
            self._create(self.dev, title="异载荷", key="idem-2")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_p7_wb_neg_02_stale_version(self) -> None:
        conv = self._create(self.dev, key="upd-1")["conversation"]
        cid = conv["conversation_id"]
        updated = self.team_chat.update_workbench_conversation(
            self.service, self.dev, cid,
            payload={"title": "新标题", "expected_version": 1},
            idempotency_key="u-ok")
        self.assertEqual(updated["conversation"]["version"], 2)
        with self.assertRaises(DomainError) as ctx:
            self.team_chat.update_workbench_conversation(
                self.service, self.dev, cid,
                payload={"title": "再次", "expected_version": 1},
                idempotency_key="u-stale")
        self.assertEqual(ctx.exception.code, "stale_version")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_p7_wb_neg_02_update_replay_conflict_and_stale_order(self) -> None:
        conv = self._create(self.dev, key="upd-order")["conversation"]
        cid = conv["conversation_id"]
        first = self.team_chat.update_workbench_conversation(
            self.service, self.dev, cid,
            payload={"title": "改一", "expected_version": 1},
            idempotency_key="u-once")
        self.assertEqual(first["conversation"]["version"], 2)
        replay = self.team_chat.update_workbench_conversation(
            self.service, self.dev, cid,
            payload={"title": "改一", "expected_version": 1},
            idempotency_key="u-once")
        self.assertTrue(replay.get("deduped"))
        self.assertEqual(replay["conversation"]["version"], 2)
        with self.assertRaises(DomainError) as ctx:
            self.team_chat.update_workbench_conversation(
                self.service, self.dev, cid,
                payload={"title": "改二", "expected_version": 1},
                idempotency_key="u-once")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(DomainError) as ctx2:
            self.team_chat.update_workbench_conversation(
                self.service, self.dev, cid,
                payload={"title": "全新键", "expected_version": 1},
                idempotency_key="u-fresh")
        self.assertEqual(ctx2.exception.code, "stale_version")
        self.assertEqual(ctx2.exception.status_code, 409)

    def test_p7_wb_neg_01_restricted_tester_missing_conversation_404(self) -> None:
        missing = "WBC-does-not-exist"
        null_before = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events "
            "WHERE action='auth.forbidden' AND project_id IS NULL")
        calls = [
            lambda: self.team_chat.update_workbench_conversation(
                self.service, self.tester, missing,
                payload={"title": "x", "expected_version": 1},
                idempotency_key="t-miss-update"),
            lambda: self.team_chat.list_conversation_messages(
                self.service, self.tester, missing),
            lambda: self.runtime.enqueue_router_event(
                self.tester, project_id="PRJ-A",
                conversation_ref=f"conversation:{missing}",
                visibility_scope="personal_private", event_type="message",
                payload_ref="inline:miss", payload_sha256="a" * 64,
                idempotency_key="t-miss-send"),
        ]
        for call in calls:
            with self.assertRaises(DomainError) as ctx:
                call()
            self.assertEqual(ctx.exception.code, "restricted_scope_forbidden")
            self.assertEqual(ctx.exception.status_code, 404)
        null_after = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events "
            "WHERE action='auth.forbidden' AND project_id IS NULL")
        self.assertEqual(null_after - null_before, len(calls))

    def test_p7_wb_neg_01_project_tester_role_update_indistinguishable(self) -> None:
        conv = self._create(self.dev, title="RT 探测目标", key="rt-upd-target")["conversation"]
        cid = conv["conversation_id"]
        missing = "WBC-missing-rt-upd"
        null_before = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events "
            "WHERE action='auth.forbidden' AND project_id IS NULL")
        with self.assertRaises(DomainError) as exist_ctx:
            self.team_chat.update_workbench_conversation(
                self.service, self.rt, cid,
                payload={"title": "改", "expected_version": 1},
                idempotency_key="rt-upd-exist")
        with self.assertRaises(DomainError) as missing_ctx:
            self.team_chat.update_workbench_conversation(
                self.service, self.rt, missing,
                payload={"title": "改", "expected_version": 1},
                idempotency_key="rt-upd-missing")
        exist_exc = exist_ctx.exception
        missing_exc = missing_ctx.exception
        self.assertEqual(exist_exc.status_code, 404)
        self.assertEqual(missing_exc.status_code, 404)
        self.assertEqual(exist_exc.code, "conversation_not_found")
        self.assertEqual(exist_exc.code, missing_exc.code)
        self.assertEqual(exist_exc.message, missing_exc.message)
        self.assertNotIn(conv["title"], exist_exc.message or "")
        self.assertNotIn(conv["title"], missing_exc.message or "")
        null_after = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events "
            "WHERE action='auth.forbidden' AND project_id IS NULL")
        self.assertEqual(null_after - null_before, 1)
        rt_b = self._create(
            self.rt, project_id="PRJ-B", title="RT B 自有", key="rt-upd-b-create")
        rt_b_conv = rt_b["conversation"]
        updated = self.team_chat.update_workbench_conversation(
            self.service, self.rt, rt_b_conv["conversation_id"],
            payload={"title": "RT B 改", "expected_version": 1},
            idempotency_key="rt-upd-b")
        self.assertEqual(updated["conversation"]["version"], 2)

    def test_p7_wb_neg_01_project_tester_role_list_messages_indistinguishable(self) -> None:
        conv = self._create(self.dev, title="RT 读到标题", key="rt-read-target")["conversation"]
        cid = conv["conversation_id"]
        missing = "WBC-missing-rt-read"
        null_before = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events "
            "WHERE action='auth.forbidden' AND project_id IS NULL")
        with self.assertRaises(DomainError) as exist_ctx:
            self.team_chat.list_conversation_messages(self.service, self.rt, cid)
        with self.assertRaises(DomainError) as missing_ctx:
            self.team_chat.list_conversation_messages(self.service, self.rt, missing)
        exist_exc = exist_ctx.exception
        missing_exc = missing_ctx.exception
        self.assertEqual(exist_exc.status_code, 404)
        self.assertEqual(missing_exc.status_code, 404)
        self.assertEqual(exist_exc.code, "conversation_not_found")
        self.assertEqual(exist_exc.code, missing_exc.code)
        self.assertEqual(exist_exc.message, missing_exc.message)
        self.assertNotIn(conv["title"], exist_exc.message or "")
        self.assertNotIn(conv["title"], missing_exc.message or "")
        null_after = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events "
            "WHERE action='auth.forbidden' AND project_id IS NULL")
        self.assertEqual(null_after - null_before, 1)
        rt_b = self._create(
            self.rt, project_id="PRJ-B", title="RT B 读", key="rt-read-b-create")
        rt_b_conv = rt_b["conversation"]
        delta = self.team_chat.list_conversation_messages(
            self.service, self.rt, rt_b_conv["conversation_id"])
        self.assertEqual(delta["conversation_id"], rt_b_conv["conversation_id"])
        self.assertEqual(delta["messages"], [])

    def test_p7_wb_neg_01_worker_and_agent_write_forbidden(self) -> None:
        cid = self._create(self.dev, key="wrk-base")["conversation"]["conversation_id"]
        calls = [
            lambda: self._create(self.worker, key="w-create"),
            lambda: self._create(self.agent, key="a-create"),
            lambda: self.team_chat.update_workbench_conversation(
                self.service, self.worker, cid,
                payload={"title": "w", "expected_version": 1},
                idempotency_key="w-update"),
            lambda: self.team_chat.update_workbench_conversation(
                self.service, self.agent, cid,
                payload={"title": "a", "expected_version": 1},
                idempotency_key="a-update"),
        ]
        for call in calls:
            with self.assertRaises(DomainError) as ctx:
                call()
            self.assertEqual(ctx.exception.code, "forbidden")
            self.assertEqual(ctx.exception.status_code, 403)

    def test_p7_wb_neg_02_expected_version_bool_rejected(self) -> None:
        cid = self._create(self.dev, key="bool-base")["conversation"]["conversation_id"]
        cases = [
            {"title": "x", "expected_version": True},
            {"title": "x", "expected_version": 1, "pinned": "yes"},
            {"title": "x", "expected_version": 1, "archived": 1},
        ]
        for payload in cases:
            with self.assertRaises(DomainError) as ctx:
                self.team_chat.update_workbench_conversation(
                    self.service, self.dev, cid, payload=payload,
                    idempotency_key="bool-" + str(len(payload)))
            self.assertEqual(ctx.exception.code, "validation_error")
            self.assertEqual(ctx.exception.status_code, 422)

    def test_gui_capabilities_tiering(self) -> None:
        from control_plane.service import GUI_CAPABILITIES

        self.assertEqual(
            self.service.me(self.gov)["gui_capabilities"],
            list(GUI_CAPABILITIES))
        developer = self.service.me(self.dev)["gui_capabilities"]
        self.assertEqual(developer, [
            "workbench-conversation", "chat-channel-read", "task-create",
            "mandate-edit", "bug-center", "bug-detail", "bug-retest"])
        self.assertNotIn("merge-approve", developer)
        self.assertNotIn("workbench-admin", developer)
        for actor in (self.worker, self.agent):
            self.assertEqual(
                self.service.me(actor)["gui_capabilities"],
                ["chat-channel-read", "bug-center", "bug-detail"])
        self.assertEqual(
            self.service.me(self.tester)["gui_capabilities"],
            ["bug-center", "bug-detail", "bug-retest"])

    def test_gui_capabilities_restricted(self) -> None:
        tester_me = self.service.me(self.tester)
        self.assertEqual(
            tester_me["gui_capabilities"],
            ["bug-center", "bug-detail", "bug-retest"])
        gov_me = self.service.me(self.gov)
        self.assertIn("bug-center", gov_me["gui_capabilities"])
        self.assertIn("workbench-conversation", gov_me["gui_capabilities"])
        # 保留既有返回字段
        self.assertEqual(tester_me["actor_type"], TESTER)
        self.assertIn("memberships", tester_me)

    def test_workbench_dashboard_readonly(self) -> None:
        self._create(self.dev, key="dash-1")
        audit_before = _count(self.db_path, "SELECT COUNT(*) FROM audit_events")
        dashboard = self.gui_views.get_workbench_dashboard(
            self.service, self.dev, "PRJ-A")
        self.assertIsInstance(dashboard, dict)
        self.assertIn("conversations", dashboard)
        audit_after = _count(self.db_path, "SELECT COUNT(*) FROM audit_events")
        self.assertEqual(audit_before, audit_after)

        def _no_secret(obj):
            if isinstance(obj, dict):
                for key_name, value in obj.items():
                    self.assertNotIn("credential_ref", key_name)
                    _no_secret(value)
            elif isinstance(obj, list):
                for item in obj:
                    _no_secret(item)

        _no_secret(dashboard)

        with self.assertRaises(DomainError) as ctx:
            self.gui_views.get_workbench_dashboard(self.service, self.agent, "PRJ-B")
        self.assertEqual(ctx.exception.code, "project_not_found")
        self.assertEqual(ctx.exception.status_code, 404)


class RouterConversationBridgeTest(_WorkbenchBase):
    def test_enqueue_missing_wbc_404(self) -> None:
        with self.assertRaises(DomainError) as ctx:
            self.runtime.enqueue_router_event(
                self.dev, project_id="PRJ-A",
                conversation_ref="conversation:WBC-NOPE",
                visibility_scope="personal_private", event_type="message",
                payload_ref="inline:x", payload_sha256="a" * 64,
                idempotency_key="missing-1")
        self.assertEqual(ctx.exception.code, "conversation_not_found")

    def test_enqueue_project_mismatch_404(self) -> None:
        conv = self._create(self.dev)["conversation"]
        with self.assertRaises(DomainError) as ctx:
            self.runtime.enqueue_router_event(
                self.gov, project_id="PRJ-B",
                conversation_ref=f"conversation:{conv['conversation_id']}",
                visibility_scope="personal_private", event_type="message",
                payload_ref="inline:y", payload_sha256="a" * 64,
                idempotency_key="mismatch-1")
        self.assertEqual(ctx.exception.code, "conversation_not_found")

    def test_enqueue_idempotent_conflict_409(self) -> None:
        conv = self._create(self.dev)["conversation"]
        cid = conv["conversation_id"]
        self._send(self.dev, cid, key="dup-1", payload_ref="inline:p1")
        with self.assertRaises(DomainError) as ctx:
            self._send(self.dev, cid, key="dup-1", payload_ref="inline:p2")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_enqueue_non_member_cross_project_404(self) -> None:
        shared = self._create(self.gov, title="共享", scope="project_internal",
                              key="ci-out")["conversation"]
        with self.assertRaises(DomainError) as ctx:
            self.runtime.enqueue_router_event(
                self.out, project_id="PRJ-A",
                conversation_ref=f"conversation:{shared['conversation_id']}",
                visibility_scope="project_internal", event_type="message",
                payload_ref="inline:out", payload_sha256="a" * 64,
                idempotency_key="out-1")
        self.assertEqual(ctx.exception.code, "conversation_not_found")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_enqueue_restricted_tester_zero_enqueue_404(self) -> None:
        conv = self._create(self.dev)["conversation"]
        before = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        with self.assertRaises(DomainError) as ctx:
            self._send(self.tester, conv["conversation_id"], key="restricted-1")
        self.assertEqual(ctx.exception.code, "restricted_scope_forbidden")
        self.assertEqual(ctx.exception.status_code, 404)
        after = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        self.assertEqual(before, after)

    def test_enqueue_project_tester_role_indistinguishable(self) -> None:
        conv = self._create(self.dev, title="RT 发送目标", key="rt-send-target")["conversation"]
        cid = conv["conversation_id"]
        thread_id = conv["thread_id"]
        missing = "WBC-missing-rt-send"
        inbox_before = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        null_before = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events "
            "WHERE action='auth.forbidden' AND project_id IS NULL")
        scenarios = [
            (cid, thread_id, "rt-send-exists"),
            (missing, "THR-missing-rt", "rt-send-missing"),
        ]
        exceptions = []
        for conv_ref_id, th_id, key in scenarios:
            with self.assertRaises(DomainError) as ctx:
                self.runtime.enqueue_router_event(
                    self.rt, project_id="PRJ-A",
                    conversation_ref=f"conversation:{conv_ref_id}",
                    visibility_scope="personal_private", event_type="message",
                    payload_ref="inline:rt", payload_sha256="a" * 64,
                    idempotency_key=key, thread_id=th_id)
            exceptions.append(ctx.exception)
        for exc in exceptions:
            self.assertEqual(exc.status_code, 404)
            self.assertEqual(exc.code, "restricted_scope_forbidden")
        self.assertEqual(exceptions[0].code, exceptions[1].code)
        self.assertEqual(exceptions[0].message, exceptions[1].message)
        self.assertNotIn(conv["title"], exceptions[0].message or "")
        inbox_after = _count(self.db_path, "SELECT COUNT(*) FROM router_inbox")
        self.assertEqual(inbox_before, inbox_after)
        null_after = _count(
            self.db_path,
            "SELECT COUNT(*) FROM audit_events "
            "WHERE action='auth.forbidden' AND project_id IS NULL")
        self.assertEqual(null_after - null_before, len(scenarios))


class StaticFrontendContractTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self.html = (_WEB / "index.html").read_text(encoding="utf-8")
        self.css = (_WEB / "styles.css").read_text(encoding="utf-8")
        self.js = (_WEB / "app.js").read_text(encoding="utf-8")

    def test_p7_ui_pos_01_static_contract(self) -> None:
        # 按 R0 §4 演进：旧 8 导航 → 4+1 五入口（个人工作台/团队群聊/待我处理/任务与交付/系统控制台）。
        for testid in [
            "nav-workbench", "nav-team", "nav-inbox", "nav-tasks", "nav-console",
            "state-loading", "state-empty", "state-partial", "state-forbidden",
            "state-stale", "state-retryable",
            "workbench-session-sidebar", "workbench-session-item", "workbench-thread",
            "workbench-message", "workbench-composer", "workbench-send",
            "workbench-new-conversation",
        ]:
            self.assertIn(f'data-testid="{testid}"', self.html, testid)
        for nav in ["workbench", "team", "inbox", "tasks", "console"]:
            self.assertIn(f'data-nav="{nav}"', self.html, nav)
        self.assertIn('aria-current="page"', self.html)
        self.assertIn('class="skip-link"', self.html)
        self.assertIn('href="#main-content"', self.html)
        self.assertIn('id="main-content"', self.html)
        self.assertIn('aria-live="polite"', self.html)
        self.assertIn('role="alert"', self.html)
        self.assertIn("<aside", self.html)
        self.assertIn("aria-label", self.html)
        self.assertIn("imperial-theme", self.js)
        self.assertIn("aria-pressed", self.html + self.js)
        # 六态对应样式类
        for cls in ["state-loading", "state-empty", "state-partial",
                    "state-forbidden", "state-stale", "state-retryable"]:
            self.assertIn(cls, self.css)
        # 六态默认隐藏，由 app.js 真实切换
        for name in ["loading", "empty", "partial", "forbidden", "stale", "retryable"]:
            self.assertIn(f'data-testid="state-{name}" hidden', self.html, name)
        self.assertIn("setWorkbenchState", self.js)
        # 幂等提交与断线补拉
        self.assertIn("crypto.randomUUID", self.js)
        self.assertIn("sessionStorage", self.js)
        self.assertIn("sessionStorage.removeItem", self.js)
        self.assertIn("after_seq", self.js)
        self.assertIn("after_seq", self.html + self.js)
        # 真实 SHA-256 与检查器焦点归还
        self.assertNotIn('"0".repeat(64)', self.js)
        self.assertIn("crypto.subtle", self.js)
        self.assertIn("tabIndex", self.js)
        self.assertIn("lastFocusBeforeInspector", self.js)
        # 无外链、无危险渲染
        self.assertNotIn("http://", self.html)
        self.assertNotIn("https://", self.html)
        lowered = self.js.lower()
        self.assertNotIn("innerhtml", lowered)
        self.assertNotIn("mock", lowered)
        self.assertNotIn("loadchat", lowered)
        self.assertNotIn("chat-feed", lowered)
        # 保留既有 V0.2 品牌与 4+1 实际容器关键点（旧 8 视图 id 按 R0 §4 演进为 4+1 容器）
        self.assertIn("V0.2", self.html)
        for marker in ['id="view-workbench"', 'id="view-console"',
                       'id="lifecycle-filter"', 'id="theme-toggle"',
                       'data-testid="topbar-search"', 'data-testid="nav-inbox"',
                       'data-view="team"', 'data-view="tasks"']:
            self.assertIn(marker, self.html, marker)


class HttpRoutesTest(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="imperial-p7s2-http-", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name)
        self.db_url = f"sqlite:///{(self.root / 'http.db').as_posix()}"
        os.environ.pop("IMPERIAL_BOOTSTRAP_TOKEN", None)
        try:
            from control_plane.api import create_app
            from tests.stage1.asgi_client import SyncASGIClient
        except Exception as exc:  # pragma: no cover - 沙箱/导入异常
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

    def test_http_workbench_routes(self) -> None:
        created = self.client.post(
            f"/api/v1/projects/{self.project_id}/workbench/conversations",
            json={"title": "HTTP 会话", "visibility_scope": "personal_private"},
            headers={**self.headers, "Idempotency-Key": "http-conv"})
        self.assertEqual(created.status_code, 200, created.text)
        body = created.json()
        cid = body.get("conversation", {}).get("conversation_id") or body.get("conversation_id")
        self.assertTrue(cid.startswith("WBC-"))

        listing = self.client.get(
            f"/api/v1/projects/{self.project_id}/workbench/conversations",
            headers=self.headers)
        self.assertEqual(listing.status_code, 200, listing.text)
        self.assertTrue(any(
            item["conversation_id"] == cid
            for item in listing.json().get("conversations", [])))

        patched = self.client.patch(
            f"/api/v1/workbench/conversations/{cid}",
            json={"title": "HTTP 会话改", "expected_version": 1},
            headers={**self.headers, "Idempotency-Key": "http-update"})
        self.assertEqual(patched.status_code, 200, patched.text)

        messages = self.client.get(
            f"/api/v1/workbench/conversations/{cid}/messages",
            headers=self.headers)
        self.assertEqual(messages.status_code, 200, messages.text)
        self.assertIn("messages", messages.json())

        dashboard = self.client.get(
            f"/api/v1/projects/{self.project_id}/workbench-dashboard",
            headers=self.headers)
        self.assertEqual(dashboard.status_code, 200, dashboard.text)

        me = self.client.get("/api/v1/auth/me", headers=self.headers)
        self.assertEqual(me.status_code, 200, me.text)
        self.assertIn("gui_capabilities", me.json())


if __name__ == "__main__":
    unittest.main()
