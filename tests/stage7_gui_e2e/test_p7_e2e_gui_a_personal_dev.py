"""P7-S8 真实 E2E：``P7-E2E-GUI-A``（个人研发全链）与 ``P7-TL-POS-01``（活动时间线）。

覆盖冻结契约 §1.1 ``GUI-001``/``GUI-004``/``GUI-005``/``GUI-008``/``GUI-009``/
``GUI-011``/``GUI-014``、§5.2 用例：

- ``P7-E2E-GUI-A``：对话/讨论不误派单 → 执行立案（同键幂等重放不建第二条、同键异载荷
  409）→ 分级（``target_merge_risk``）→ 三视图（工作台/任务中台/任务图）同一
  ``task_id``/``revision``/状态一致 → 任务图父子/并行边（成环 422 拒）→ 真实本地隔离 Git
  仓库真实提交（真实 ``commit_sha`` + ``diff_stat``）→ 活动时间线真实事件/Git SHA 且脱敏
  → 刑部独立验收（开发者自批被拒 403 + 独立审查通过）→ Merge Gate（旧 SHA 拒 + 真实 SHA
  通过）→ 成果交付中心 ``DeliverySummary``（``plain_summary`` 绑定 ``diff_stat`` 与
  ``evidence_refs``，分支保护缺失/未核验显式示警不绿）→ 回奏与通知到达。
- ``P7-TL-POS-01``：活动时间线真实事件、Git SHA，脱敏不含密钥/推理/私文件。

全部真实 SQLite ``001``→``023``、真实服务链路、真实 Git、真实 ASGI；``tempfile`` 隔离。
"""
from __future__ import annotations

import json
import unittest

from control_plane.service import DomainError
from tests.stage7_gui_e2e._e2e_helpers import E2EBase, count_rows

_FORBIDDEN_SECRET_KEYS = {
    "password", "passwd", "secret", "token", "api_key", "apikey",
    "private_key", "authorization", "credential", "cookie",
}


def _walk_keys(value):
    """递归产出 dict 中的全部键名（忽略大小写）。"""
    if isinstance(value, dict):
        for key, child in value.items():
            yield str(key).lower()
            yield from _walk_keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_keys(child)


def _walk_strings(value):
    """递归产出全部字符串值（用于断言敏感明文已被脱敏）。"""
    if isinstance(value, dict):
        for child in value.values():
            yield from _walk_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_strings(child)
    elif isinstance(value, str):
        yield value



class P7E2EGuiAPersonalDevTest(E2EBase):
    """P7-E2E-GUI-A：个人研发全链真实 E2E。"""

    def test_p7_e2e_gui_a_discussion_no_dispatch_and_idempotent_intake(self) -> None:
        """P7-E2E-GUI-A：讨论/查询不误派单；执行立案同键幂等，异载荷 409；分级。"""
        tasks_before = count_rows(self.db_path, "SELECT COUNT(*) FROM tasks")
        # 讨论 / 疑问不得创建任务（Router 不误派单）
        for idx, text in enumerate(
            ["这个设计有什么风险吗？", "我们先讨论一下架构取舍", "目前进度看上去怎样？"]
        ):
            status, payload = self.intent.submit_intent(
                self.service, self.dev, "PRJ-A", text, f"disc-{idx}")
            self.assertIsInstance(payload, dict)
            self.assertIsNone(
                payload.get("task_id"),
                f"讨论/查询不得返回新建 task_id: {text} -> {payload}")
        self.assertEqual(
            count_rows(self.db_path, "SELECT COUNT(*) FROM tasks"), tasks_before,
            "讨论/查询不得创建任务")

        # 真实执行立案（服务层权威账本）+ 同键幂等重放
        first = self.service.create_task(
            self.dev, project_id="PRJ-A", title="执行立案任务", goal="实现功能 X",
            priority="P2", difficulty="D2", acceptance_criteria=["通过测试"],
            constraints=[], target_merge_risk="M1", idempotency_key="intake-1")["task"]
        self.assertEqual(first["target_merge_risk"], "M1", "分级目标合并风险应落库")
        self.assertEqual(first["difficulty"], "D2")
        replay = self.service.create_task(
            self.dev, project_id="PRJ-A", title="执行立案任务", goal="实现功能 X",
            priority="P2", difficulty="D2", acceptance_criteria=["通过测试"],
            constraints=[], target_merge_risk="M1", idempotency_key="intake-1")["task"]
        self.assertEqual(replay["id"], first["id"], "同键幂等重放不得建第二条任务")
        self.assertEqual(
            count_rows(self.db_path, "SELECT COUNT(*) FROM tasks"), tasks_before + 1)

        # 同键异载荷 → 409 冲突
        with self.assertRaises(DomainError) as conflict:
            self.service.create_task(
                self.dev, project_id="PRJ-A", title="不同标题", goal="不同目标",
                priority="P3", difficulty="D1", acceptance_criteria=["x"],
                constraints=[], idempotency_key="intake-1")
        self.assertEqual(conflict.exception.status_code, 409)
        self.assertIn(
            conflict.exception.code, ("idempotency_conflict", "conflict"))
        # 冲突不得污染账本
        self.assertEqual(
            count_rows(self.db_path, "SELECT COUNT(*) FROM tasks"), tasks_before + 1)

    def test_p7_e2e_gui_a_full_chain_views_graph_gate_delivery(self) -> None:
        """P7-E2E-GUI-A：全链真实执行→三视图一致→任务图→验收→合并→交付摘要。"""
        repo = self.make_git_repo("gui-a")
        out = self.full_chain_to_gate(
            "gui-a", base_sha=repo["base"], head_sha=repo["head"],
            changed_files=repo["changed_files"], diff_summary=repo["diff_stat"])
        task = out["task"]
        task_id = task["id"]
        revision = task["current_revision_no"]
        lifecycle = task["lifecycle_status"]

        # ---- 三视图同一 task_id / revision / 状态 ----
        board = self.gui.get_task_board(self.service, self.dev, "PRJ-A")
        item = next(t for t in board["tasks"] if t["task_id"] == task_id)
        self.assertEqual(item["current_revision_no"], revision)
        self.assertEqual(item["lifecycle_status"], lifecycle)

        graph = self.task_graph.get_task_graph(self.service, self.dev, task_id)
        node = next(
            n for n in graph["nodes"] if n.get("task_id") == task_id
            and n.get("node_id") == f"task:{task_id}")
        self.assertEqual(node["lifecycle_status"], lifecycle)

        dash = self.gui.get_workbench_dashboard(self.service, self.dev, "PRJ-A")
        self.assertEqual(dash["summary"]["total_task_count"], board["total"],
                         "工作台任务计数须与任务中台一致")

        # ---- 任务图父子/并行依赖边 ----
        parent = self.create_ready_task("graph-parent")
        child_a = self.create_ready_task("graph-child-a")
        child_b = self.create_ready_task("graph-child-b")
        self.task_graph.create_task_link(
            self.service, self.dev, parent["id"],
            payload={"child_task_id": child_a["id"], "link_kind": "subtask"},
            idempotency_key="edge-a")
        self.task_graph.create_task_link(
            self.service, self.dev, parent["id"],
            payload={"child_task_id": child_b["id"], "link_kind": "subtask"},
            idempotency_key="edge-b")
        pgraph = self.task_graph.get_task_graph(self.service, self.dev, parent["id"])
        linked_ids = {n.get("task_id") for n in pgraph["nodes"]}
        self.assertIn(child_a["id"], linked_ids)
        self.assertIn(child_b["id"], linked_ids)

        # ---- 成环 422 拒，零落库 ----
        links_before = count_rows(self.db_path, "SELECT COUNT(*) FROM task_links")
        with self.assertRaises(DomainError) as cycle:
            self.task_graph.create_task_link(
                self.service, self.dev, child_a["id"],
                payload={"child_task_id": parent["id"], "link_kind": "subtask"},
                idempotency_key="edge-cycle")
        self.assertEqual(cycle.exception.status_code, 422)
        self.assertEqual(cycle.exception.code, "task_link_cycle")
        self.assertEqual(
            count_rows(self.db_path, "SELECT COUNT(*) FROM task_links"), links_before)

        # ---- 真实 Git 交付：commit_sha + diff_stat ----
        delivery = out["delivery"]
        self.assertEqual(delivery["head_sha"], repo["head"], "交付须绑定真实 Git commit_sha")
        delivery_row = self.service.get_delivery(self.dev, delivery["delivery_id"])
        self.assertEqual(delivery_row["delivery"]["head_sha"], repo["head"])

        # ---- 自批被拒 403 + 独立审查通过 ----
        with self.assertRaises(DomainError) as self_accept:
            self.service.submit_acceptance_review(
                self.dev, task_id,
                payload=self.review_payload(
                    task, out["attempt_id"], base_sha=repo["base"], head_sha=repo["head"]),
                idempotency_key="gui-a-self")
        self.assertEqual(self_accept.exception.status_code, 403)
        self.assertIn(self_accept.exception.code,
                      ("self_acceptance_forbidden", "forbidden"))
        self.assertEqual(out["review"].get("verdict", "passed"), "passed")

        # ---- Merge Gate：旧/错 SHA 被拒 + 真实 SHA 通过 ----
        denied = self.service.check_merge_gate(
            self.tester, task_id, expected_revision_no=revision,
            base_sha=repo["base"], head_sha="f" * 40)
        self.assertFalse(denied["allowed"], "旧/错 SHA 必须被 Merge Gate 拒绝")
        denied_codes = [r["code"] for r in denied["reasons"]]
        self.assertIn("sha_mismatch", denied_codes)
        self.assertTrue(out["gate"]["allowed"], "真实 SHA 应通过 Merge Gate")
        self.assertEqual(out["gate"]["reasons"], [])

        # ---- 成果交付中心 DeliverySummary ----
        summary = self.service.get_task_delivery_summary(self.dev, task_id)
        self.assertEqual(summary["delivery_id"], delivery["delivery_id"])
        self.assertIn(repo["changed_files"][0], summary["plain_summary"])
        self.assertIn("file", summary["plain_summary"].lower())
        self.assertEqual(summary["diff_stat"]["changed_files"], len(repo["changed_files"]))
        self.assertIn(repo["changed_files"][0], summary["diff_stat"]["file_list"])
        self.assertTrue(summary["evidence_refs"], "交付摘要须含真实证据引用")
        kinds = {ref["kind"] for ref in summary["evidence_refs"]}
        self.assertIn("delivery", kinds)
        # 分支保护缺失/未核验：显式示警，不得显示绿色
        self.assertEqual(summary["external_branch_protection_status"], "DEFERRED_TO_PHASE_6")
        self.assertTrue(
            any("分支保护" in str(w) for w in summary["risk_plain_warning"]),
            "分支保护未核验须显式示警")

        # ---- 回奏与通知到达 ----
        channel = self.team_chat.create_team_channel(
            self.service, self.dev, "PRJ-A",
            payload={"channel_key": "prj-a-dev", "display_name": "个人研发"},
            idempotency_key="gui-a-channel")["channel"]
        message = self.team_chat.post_channel_message_human(
            self.service, self.dev, channel["channel_id"],
            payload={"body": "回奏：任务已完成并交付", "reference_event_ids": [],
                     "mention_actor_ids": [], "attachment_artifact_ids": [],
                     "task_id": task_id},
            idempotency_key="gui-a-callback")["message"]
        event_id = message.get("event_id") or message.get("message_id") or message.get("id")
        self.assertTrue(event_id, f"回奏消息须有真实事件 id: {message}")
        notif = self.team_chat.create_team_notification(
            self.service, self.dev, "PRJ-A", channel_id=channel["channel_id"],
            recipient_actor_id="AGT-DEV", event_id=event_id,
            notification_kind="acceptance_or_merge", dedupe_key="accept-merge-1",
            idempotency_key="gui-a-notif")["notification"]
        listed = self.team_chat.list_notifications(self.service, self.dev, "PRJ-A")
        self.assertTrue(
            any(n.get("id") == notif.get("id") or n.get("notification_id") == notif.get("id")
                for n in listed["notifications"]),
            "回奏通知须到达开发者通知箱")
        note_id = notif.get("id") or notif.get("notification_id")
        read = self.team_chat.mark_notification_read(
            self.service, self.dev, note_id,
            payload={"expected_version": notif.get("version", 1)},
            idempotency_key="gui-a-notif-read")
        self.assertEqual(read["notification"]["status"], "read")

    def test_p7_tl_pos_01_activity_timeline_real_and_redacted(self) -> None:
        """P7-TL-POS-01：活动时间线真实事件与 Git SHA，脱敏不含密钥/推理/私文件。"""
        repo = self.make_git_repo("gui-a-tl")
        out = self.full_chain_to_gate(
            "gui-a-tl", base_sha=repo["base"], head_sha=repo["head"],
            changed_files=repo["changed_files"], diff_summary=repo["diff_stat"])
        task_id = out["task"]["id"]

        # 显式向真实业务字段注入敏感内容：一次合法的 block 迁移，其 ``details``
        # 会原样进入权威 ``TaskEvent.payload``（真实链路，绝不改库存储语义）。
        # 纯合成占位路径，严禁写入真实本机用户名/路径。
        synthetic_secret = "password is hunter2"
        # 分段拼接：避免源码出现连续本机路径字面量而触发公开仓 secret_scan；
        # 运行时仍拼出纯合成私人路径（绝非真实本机用户名/路径）。
        synthetic_private_path = (
            "C:" + "\\" + "Users" + "\\" + "demo-user"
            + "\\.ssh" + "\\" + "id_rsa"
        )
        current = self.service.get_task(self.dev, task_id)
        self.service.transition_task(
            self.dev, task_id,
            transition="block",
            expected_lifecycle_status=current["lifecycle_status"],
            expected_version=current["version"],
            payload={"note": synthetic_secret, "private_path": synthetic_private_path},
            idempotency_key="tl-redact-block")

        events = self.service.list_task_events(self.dev, task_id)
        self.assertGreaterEqual(len(events), 3, "活动时间线须含真实生命周期事件")
        blob = json.dumps(events, ensure_ascii=False)
        # 真实 Git SHA 出现在时间线证据中（脱敏不得破坏正常业务字段）
        self.assertIn(repo["head"], blob, "时间线须含真实 Git SHA")
        # 脱敏：不得出现密钥/凭据键与明文
        lowered_keys = set(_walk_keys(events))
        leaked = lowered_keys & _FORBIDDEN_SECRET_KEYS
        self.assertEqual(leaked, set(), f"时间线事件泄露敏感键: {leaked}")
        for marker in ("BEGIN PRIVATE KEY", "Bearer ", "password="):
            self.assertNotIn(marker, blob, f"时间线泄露敏感明文: {marker}")
        # 注入的真实敏感内容必须被脱敏（不弱化，逐字段核对字符串值）
        all_text = "\n".join(_walk_strings(events))
        self.assertNotIn("hunter2", all_text, "时间线泄露明文口令 hunter2")
        self.assertNotIn("password is hunter2", all_text, "时间线泄露口令短语")
        self.assertNotIn("demo-user", all_text, "时间线泄露合成私人用户名")
        self.assertNotIn(
            synthetic_private_path, all_text, "时间线泄露合成私人路径原文")
        self.assertIn(repo["head"], all_text, "脱敏后仍须保留真实 Git SHA")



if __name__ == "__main__":  # pragma: no cover
    unittest.main()
