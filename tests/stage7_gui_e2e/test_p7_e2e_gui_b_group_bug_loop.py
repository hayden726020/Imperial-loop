"""P7-S8 真实 E2E：``P7-E2E-GUI-B``（群内 Bug 全链）。

覆盖冻结契约 §5.2：``P7-E2E-GUI-B`` / ``P7-BUG-POS-01`` / ``P7-BUG-POS-02`` /
``P7-CHAT-POS-01`` / ``P7-CHAT-NEG-01`` / ``P7-CHAT-NEG-02`` / ``P7-CHAT-NEG-03`` /
``P7-NOTIFY-NEG-01``，以及契约 §3.6/§3.7 受限范围与内阁唯一 AI 发言门禁。

- 群聊频道创建 + 人类原消息真实落 ``router_inbox``（``conversation_ref=channel:<id>``）；
- 三份重复报告聚为单一 ``bug_case`` 并保留三方报告人；
- 单一 ``FixTask``（``bug_case_fix_tasks``），重复派单被 409 拒绝；
- 目标版本 ``bug_target_releases`` 绑定真实交付 SHA；
- 首次复测失败重开（``reopened`` / ``retest_fail_count``+1），修复后复测通过关闭（``closed``）；
- 群聊回奏与通知到达；
- 内阁唯一正式 AI 发言：非内阁 Agent / Worker 403 且 ``router_inbox`` 零入队；
- 通知同 ``dedupe_key`` 幂等；已读水线回退 422 ``read_cursor_regression``。

全部真实 SQLite ``001``→``023``、真实服务链路、真实 Git、``tempfile`` 隔离。
"""
from __future__ import annotations

import unittest

from control_plane.service import DomainError
from tests.stage7_gui_e2e._e2e_helpers import E2EBase, count_rows, scalar

_FIX_DISPATCH = {"fix.dispatch", "duplicate"}
_409_CODES_OLD = {"stale_revision", "stale_fencing_token", "attempt_not_ready"}


class P7E2EGuiBGroupBugLoopTest(E2EBase):
    """P7-E2E-GUI-B：群内 Bug 全链真实 E2E。"""

    # ------------------------------------------------------------------ #
    # 真实把 ``FixTask`` 驱动到 ``merged``（含 MergeRecord），供目标版本/复测使用
    # ------------------------------------------------------------------ #
    def _lease_for_task(self, task: dict, key: str) -> dict:
        worker = self.service.create_worker(
            self.worker, name=f"w-{key}", capabilities=["git"],
            resource_limits={"cpu_percent": 80, "memory_mb": 8192,
                             "disk_mb": 10240, "slots": 1},
            owner_actor_id=self.worker.actor_id,
            idempotency_key=f"{key}-worker",
        )["worker"]
        instance = self.service.register_worker_instance(
            self.worker, worker["id"], boot_id=f"boot-{key}",
            capabilities=["git"], resource_limits={"cpu_percent": 80, "memory_mb": 8192},
            idempotency_key=f"{key}-instance",
        )["instance"]
        self.service.heartbeat_instance(
            self.worker, instance["instance_id"], status="online",
            metrics={"cpu_percent": 1, "memory_mb": 100, "disk_mb": 100},
            idempotency_key=f"{key}-beat",
        )
        lease = self.service.acquire_lease(
            self.worker, task["id"], worker_id=worker["id"],
            worker_instance_id=instance["instance_id"],
            revision_id=task["current_revision_id"],
            ttl_seconds=300, idempotency_key=f"{key}-lease",
        )
        return lease

    def _drive_fix_to_merged(self, fix_task: dict, repo: dict, key: str) -> dict:
        task = self._transition(fix_task["id"], "ready", "draft", self.dev, f"{key}-ready")
        lease = self._lease_for_task(task, key)
        attempt_id = lease["attempt"]["id"]
        task = self._transition(task["id"], "start_execution", "ready",
                                self.worker, f"{key}-start")
        task = self._transition(task["id"], "execution_succeeded", "running",
                                self.worker, f"{key}-exec")
        task = self._transition(task["id"], "start_test", "awaiting_test",
                                self.tester, f"{key}-test")
        delivery = self.service.create_delivery(
            self.dev, task["id"],
            payload=self.delivery_payload(
                task, attempt_id, base_sha=repo["base"], head_sha=repo["head"],
                changed_files=repo["changed_files"], diff_summary=repo["diff_stat"]),
            idempotency_key=f"{key}-delivery",
        )["delivery"]
        reviewed = self.service.submit_acceptance_review(
            self.tester, task["id"],
            payload=self.review_payload(
                task, attempt_id, base_sha=repo["base"], head_sha=repo["head"]),
            idempotency_key=f"{key}-review",
        )
        reviewed_task = reviewed["task"]
        review_id = reviewed["review"]["review_id"]
        gate = self.service.check_merge_gate(
            self.tester, task["id"],
            expected_revision_no=reviewed_task["current_revision_no"],
            base_sha=repo["base"], head_sha=repo["head"],
        )
        self.assertTrue(gate["allowed"], gate)
        merge = self.service.create_merge(
            self.gov, task["id"],
            payload={
                "merge_level": "M1",
                "expected_revision_no": reviewed_task["current_revision_no"],
                "delivery_id": delivery["delivery_id"],
                "expected_base_sha": repo["base"],
                "head_sha": repo["head"],
                "merge_sha": repo["head"],
                "target_branch": "main",
                "xingbu_review_ref": review_id,
                "xingbu_verdict": "passed",
                "ci_check_summary": "unit-test passed",
            },
            idempotency_key=f"{key}-merge",
        )["merge"]
        task = self._transition(task["id"], "begin_merge", "test_passed",
                                self.dev, f"{key}-begin")
        task = self._transition(task["id"], "merge", "merge_pending",
                                self.dev, f"{key}-done")
        self.assertEqual(task["lifecycle_status"], "merged")
        return {"task": task, "delivery": delivery, "merge": merge}

    def _case_version(self, case_id: str, actor=None) -> int:
        return self.service.get_bug_case(actor or self.dev, case_id)["case"]["version"]

    # ------------------------------------------------------------------ #
    def test_p7_e2e_gui_b_group_bug_full_loop(self) -> None:
        """P7-E2E-GUI-B：原消息→Case 去重→FixTask→目标版本→复测关闭/重开→回奏。"""
        channel = self.team_chat.create_team_channel(
            self.service, self.dev, "PRJ-A",
            payload={"channel_key": "prj-a-bug", "display_name": "Bug 群聊"},
            idempotency_key="b-channel",
        )["channel"]
        channel_id = channel["channel_id"]
        original = self.team_chat.post_channel_message_human(
            self.service, self.dev, channel_id,
            payload={"body": "登录接口在 staging 反复失败",
                     "reference_event_ids": [], "mention_actor_ids": [],
                     "attachment_artifact_ids": []},
            idempotency_key="b-orig",
        )["message"]
        self.assertEqual(
            scalar(self.db_path,
                   "SELECT conversation_ref FROM router_inbox WHERE event_id = ?",
                   (original["event_id"],)),
            f"channel:{channel_id}",
            "人类原消息须真实落 router_inbox 且 conversation_ref 绑定频道",
        )

        # ---- 三份重复报告 → 单一 case，保留三方报告人 ----
        reports_payload = {
            "module_key": "services-api",
            "symptom": "登录接口在 staging 反复失败",
            "error_signature": "HTTP 500 login",
            "dedup_key": "staging-login-500",
            "target_env": "staging",
        }
        reporters = (self.dev, self.dev2, self.tester)
        case_ids = set()
        for idx, actor in enumerate(reporters):
            resp = self.service.create_bug_report(
                actor, "PRJ-A", payload=dict(reports_payload),
                idempotency_key=f"b-report-{idx}",
            )
            case_ids.add(resp["case"]["case_id"])
        self.assertEqual(len(case_ids), 1, "三份同指纹报告必须聚为同一个 bug_case")
        case_id = case_ids.pop()
        self.assertEqual(
            count_rows(self.db_path,
                       "SELECT COUNT(*) FROM bug_cases WHERE id = ?", (case_id,)), 1)
        detail = self.service.get_bug_case(self.dev, case_id)
        self.assertEqual(detail["case"]["report_count"], 3, "case 须累计 3 份报告")
        self.assertEqual({r["reporter_actor_id"] for r in detail["reports"]},
                         {"AGT-DEV", "AGT-DEV2", "AGT-TEST"},
                         "三方报告人必须全部保留")

        # ---- 单一 FixTask（bug_case_fix_tasks），重复派单 409 ----
        version = self._case_version(case_id)
        dispatched = self.service.dispatch_fix_task(
            self.agent, case_id,
            payload={"expected_version": version}, idempotency_key="b-dispatch")
        fix_task = dispatched["fix_task"]
        fix_task_id = fix_task["id"]
        self.assertEqual(dispatched["case"]["status"], "fixing")
        self.assertEqual(
            count_rows(self.db_path,
                       "SELECT COUNT(*) FROM bug_case_fix_tasks WHERE bug_case_id = ?",
                       (case_id,)), 1, "首轮只能有单条 FixTask 关联")
        with self.assertRaises(DomainError) as dup:
            self.service.dispatch_fix_task(
                self.agent, case_id,
                payload={"expected_version": self._case_version(case_id)},
                idempotency_key="b-dispatch-dup")
        self.assertEqual(dup.exception.status_code, 409)
        self.assertEqual(dup.exception.code, "duplicate_fix_task")

        # ---- 驱动 FixTask 到 merged，绑定目标版本（bug_target_releases） ----
        repo = self.make_git_repo("bug-b")
        merged = self._drive_fix_to_merged(fix_task, repo, "bug-b")
        delivery = merged["delivery"]
        bound = self.service.bind_bug_target_release(
            self.tester, case_id,
            payload={
                "expected_version": self._case_version(case_id),
                "fix_task_id": fix_task_id,
                "delivery_id": delivery["delivery_id"],
                "version_tag": "v1.0.0",
                "target_env": "staging",
                "verified_head_sha": repo["head"],
            },
            idempotency_key="b-target",
        )["target_release"]
        self.assertEqual(bound["version_tag"], "v1.0.0")
        self.assertEqual(
            count_rows(self.db_path,
                       "SELECT COUNT(*) FROM bug_target_releases WHERE bug_case_id = ?",
                       (case_id,)), 1, "目标版本须真实落 bug_target_releases")

        # ---- 首次复测失败 → 重开 ----
        failed = self.service.submit_bug_retest(
            self.tester, case_id,
            payload={
                "fix_task_id": fix_task_id,
                "delivery_id": delivery["delivery_id"],
                "verified_head_sha": repo["head"],
                "target_env": "staging",
                "verdict": "failed",
                "evidence_ref": "evidence/b-fail",
                "evidence_sha256": "a" * 64,
                "failure_reason": "staging 仍然复现",
            },
            idempotency_key="b-retest-fail",
        )
        self.assertEqual(failed["case"]["status"], "reopened", "复测失败须重开")
        self.assertEqual(failed["case"]["retest_fail_count"], 1)
        self.assertEqual(self._case_version(case_id), failed["case"]["version"])

        # ---- 修复后复测通过 → 关闭 ----
        fix2 = self.service.dispatch_fix_task(
            self.agent, case_id,
            payload={"expected_version": self._case_version(case_id)},
            idempotency_key="b-dispatch2",
        )["fix_task"]
        repo2 = self.make_git_repo("bug-b2")
        merged2 = self._drive_fix_to_merged(fix2, repo2, "bug-b2")
        passed = self.service.submit_bug_retest(
            self.tester, case_id,
            payload={
                "fix_task_id": fix2["id"],
                "delivery_id": merged2["delivery"]["delivery_id"],
                "verified_head_sha": repo2["head"],
                "target_env": "staging",
                "verdict": "passed",
                "evidence_ref": "evidence/b-pass",
                "evidence_sha256": "b" * 64,
                "failure_reason": "",
            },
            idempotency_key="b-retest-pass",
        )
        self.assertEqual(passed["case"]["status"], "retesting")
        closed = self.service.close_bug_case(
            self.tester, case_id,
            payload={
                "expected_version": self._case_version(case_id),
                "fix_task_id": fix2["id"],
                "retest_id": passed["retest"]["retest_id"],
                "target_env": "staging",
            },
            idempotency_key="b-close",
        )
        self.assertEqual(closed["case"]["status"], "closed", "通过复测后须关闭")

        # ---- 群聊回奏与通知到达 ----
        echo = self.team_chat.post_channel_message_human(
            self.service, self.dev, channel_id,
            payload={"body": "回奏：Bug 已修复并关闭", "reference_event_ids": [],
                     "mention_actor_ids": [], "attachment_artifact_ids": [],
                     "task_id": fix2["id"]},
            idempotency_key="b-echo",
        )["message"]
        self.assertEqual(
            scalar(self.db_path,
                   "SELECT task_id FROM router_inbox WHERE event_id = ?",
                   (echo["event_id"],)), fix2["id"])
        note = self.team_chat.create_team_notification(
            self.service, self.dev, "PRJ-A", channel_id=channel_id, recipient_actor_id="AGT-DEV",
            event_id=echo["event_id"], notification_kind="acceptance_or_merge",
            dedupe_key="b-notify-0001", idempotency_key="b-notify")["notification"]
        listed = self.team_chat.list_notifications(self.service, self.dev, "PRJ-A")
        self.assertTrue(
            any(n["notification_id"] == note["notification_id"]
                for n in listed["notifications"]),
            "回奏通知须到达开发者通知箱")
        read = self.team_chat.mark_notification_read(
            self.service, self.dev, note["notification_id"],
            payload={"expected_version": note["version"]},
            idempotency_key="b-notify-read")
        self.assertEqual(read["notification"]["status"], "read")

    # ------------------------------------------------------------------ #
    def test_p7_e2e_gui_b_cabinet_gate_and_notify_guards(self) -> None:
        """P7-E2E-GUI-B：内阁唯一发言门禁 + 通知幂等 + 已读水线回退 422。"""
        channel = self.team_chat.create_team_channel(
            self.service, self.dev, "PRJ-A",
            payload={"channel_key": "prj-a-guard", "display_name": "门禁群聊"},
            idempotency_key="bg-channel",
        )["channel"]
        channel_id = channel["channel_id"]
        inbox_before = count_rows(self.db_path, "SELECT COUNT(*) FROM router_inbox")

        # 非内阁 Agent（无 cabinet router 网格）→ 403 cabinet_speaker_forbidden
        with self.assertRaises(DomainError) as agent_cab:
            self.team_chat.post_cabinet_message(
                self.service, self.agent, channel_id,
                payload={"body": "works 越权发言"}, idempotency_key="bg-agent-cab")
        self.assertEqual(agent_cab.exception.status_code, 403)
        self.assertEqual(agent_cab.exception.code, "cabinet_speaker_forbidden")

        # Worker 任何群聊写 → 403，零入队
        for call, key in (
            (lambda: self.team_chat.post_channel_message_human(
                self.service, self.worker, channel_id,
                payload={"body": "worker 人类发言"}, idempotency_key="bg-worker-human"), "human"),
            (lambda: self.team_chat.post_cabinet_message(
                self.service, self.worker, channel_id,
                payload={"body": "worker 内阁发言"}, idempotency_key="bg-worker-cab"), "cabinet"),
        ):
            with self.assertRaises(DomainError) as denied:
                call()
            self.assertEqual(denied.exception.status_code, 403, key)
        self.assertEqual(
            count_rows(self.db_path, "SELECT COUNT(*) FROM router_inbox"),
            inbox_before, "越权发言必须零入队 router_inbox")

        # 通知同 dedupe_key 幂等：返回既有通知，不重复
        message = self.team_chat.post_channel_message_human(
            self.service, self.dev, channel_id,
            payload={"body": "负责人已受理", "reference_event_ids": [],
                     "mention_actor_ids": [], "attachment_artifact_ids": []},
            idempotency_key="bg-msg",
        )["message"]
        kwargs = dict(
            channel_id=channel_id, recipient_actor_id="AGT-DEV",
            event_id=message["event_id"], notification_kind="human_action_required",
            dedupe_key="bg-dedupe-0001",
        )
        first = self.team_chat.create_team_notification(
            self.service, self.dev, "PRJ-A", idempotency_key="bg-n1", **kwargs)
        replay = self.team_chat.create_team_notification(
            self.service, self.dev, "PRJ-A", idempotency_key="bg-n2", **kwargs)
        self.assertFalse(first["deduped"])
        self.assertTrue(replay["deduped"], "同 dedupe_key 重放须命中既有通知")
        self.assertEqual(
            first["notification"]["notification_id"],
            replay["notification"]["notification_id"])
        self.assertEqual(
            count_rows(self.db_path,
                       "SELECT COUNT(*) FROM team_notifications WHERE dedupe_key = ?",
                       ("bg-dedupe-0001",)), 1, "同 dedupe_key 不得重复落通知")

        # 已读水线回退 → 422 read_cursor_regression，原值保持
        self.team_chat.advance_read_cursor(
            self.service, self.dev, "PRJ-A", channel_id,
            payload={"last_read_seq": 5}, idempotency_key="bg-cursor-5")
        with self.assertRaises(DomainError) as regress:
            self.team_chat.advance_read_cursor(
                self.service, self.dev, "PRJ-A", channel_id,
                payload={"last_read_seq": 2}, idempotency_key="bg-cursor-2")
        self.assertEqual(regress.exception.status_code, 422)
        self.assertEqual(regress.exception.code, "read_cursor_regression")
        self.assertEqual(
            scalar(self.db_path,
                   "SELECT last_read_seq FROM notification_read_cursors "
                   "WHERE project_id = ? AND recipient_actor_id = ? AND channel_id = ?",
                   ("PRJ-A", "AGT-DEV", channel_id)),
            5, "回退被拒后水线原值须保持")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()