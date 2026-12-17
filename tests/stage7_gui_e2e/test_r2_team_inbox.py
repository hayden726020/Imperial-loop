# -*- coding: utf-8 -*-
"""R2-A1 团队群聊 + 活 Bug 卡 + 待我处理：模块装配层离线 Node 回归。

真实加载 app.js + team_inbox.js（同一 vm context），fetch 桩按真实后端路由返回字段，
覆盖频道/消息/通知增量与已读水线/活 Bug 卡去重与报 Bug 前置校验/待我处理分页与处理流/stale 丢弃。
"""
import json
import os
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.abspath(os.path.join(HERE, "..", "..", "control_plane", "web"))
NODE_TEST = os.path.join(HERE, "r2_team_inbox_node_test.js")
APP = os.path.join(WEB, "app.js")
TEAM = os.path.join(WEB, "team_inbox.js")


class R2TeamInboxWiringTest(unittest.TestCase):
    maxDiff = None
    _out = None

    @classmethod
    def setUpClass(cls) -> None:
        proc = subprocess.run(
            ["node", NODE_TEST, APP, TEAM],
            capture_output=True, text=True, encoding="utf-8", cwd=HERE,
        )
        if proc.returncode != 0:
            raise AssertionError("node harness failed: " + (proc.stderr or ""))
        data = json.loads(proc.stdout)
        if not data.get("ok"):
            raise AssertionError("harness error: " + str(data.get("error")))
        cls._out = data["out"]

    def test_team_channels_and_messages(self) -> None:
        self.assertTrue(self._out["channelsRendered"], "团队群聊须真实渲染频道列表")
        self.assertTrue(self._out["channelItemTestid"], "频道项须带 data-testid=team-channel-item")
        self.assertTrue(self._out["messagesRendered"], "选中频道须真实渲染消息列表")
        self.assertTrue(self._out["speakerCabinetLabel"], "内阁消息须显示 [内阁] 标识（speaker_kind 投影）")
        self.assertTrue(self._out["readCursorPosted"], "进入频道须推进 read-cursor 已读水线")

    def test_notifications_incremental_read_dismiss(self) -> None:
        self.assertEqual(self._out["notifCount"], 2, "通知增量须合并进 state.notifications 无重复")
        self.assertEqual(self._out["notifUnread"], 2, "两条未读通知须正确计为未读")
        self.assertEqual(self._out["notifBadge"], "2", "通知徽章须等于未读数")
        self.assertTrue(self._out["notifReadOk"], "标记已读须成功")
        self.assertTrue(self._out["notifReadPosted"], "标记已读须发 POST /notifications/{id}/read")
        self.assertTrue(self._out["notifReadCleared"], "标记已读成功后须清除 pending-notify-read- 幂等槽位")
        self.assertEqual(self._out["notifUnreadAfterRead"], 1, "标记已读后未读数须减一")
        self.assertTrue(self._out["notifDismissOk"], "忽略通知须成功")
        self.assertTrue(self._out["notifDismissPosted"], "忽略须发 POST /notifications/{id}/dismiss")
        self.assertTrue(self._out["notifRemoved"], "忽略后该通知须从列表移除")

    def test_live_bug_cards_dedup_and_steps(self) -> None:
        self.assertEqual(self._out["liveBugCount"], "3", "本群活跃 Bug 条数须为真实活跃数")
        self.assertEqual(self._out["liveBugCards"], 2, "同模块重复上报须并入同一根问题（login×2 + pay×1 → 2 卡）")
        self.assertTrue(self._out["liveBugDedup"], "活 Bug 卡须显示去重来源数（来源 2 处）")
        self.assertTrue(self._out["liveBugSteps"], "活 Bug 卡须含 5 步进度")

    def test_report_live_bug_prevalidates(self) -> None:
        self.assertTrue(self._out["reportShortBlocked"], "symptom<8 字须前置阻断且不发 POST /bug-reports")
        self.assertTrue(self._out["reportShortBanner"], "前置校验失败须 showError 明确中文提示")
        self.assertTrue(self._out["reportOk"], "合法一键报为 Bug 须发真实 POST /bug-reports（module_key/symptom/target_env）")

    def test_send_message_carries_mentions_and_refs(self) -> None:
        self.assertTrue(self._out["sendPosted"], "发送消息须发 POST /team-channels/{id}/messages")
        self.assertTrue(self._out["sendMentions"], "发送消息须携带 mention_actor_ids")
        self.assertTrue(self._out["sendRefs"], "发送消息须携带 reference_event_ids")

    def test_inbox_pagination_and_flow(self) -> None:
        self.assertTrue(self._out["inboxRendered"], "待我处理须真实渲染 todo-center 队列")
        self.assertEqual(self._out["inboxBadge"], "3", "标题徽章须等于 todo-center 真实总数")
        self.assertTrue(self._out["inboxHasMore"], "未加载完须显示「加载更多」")
        self.assertEqual(self._out["inboxBell"], "3", "顶栏铃铛须同步真实待办总数")
        self.assertTrue(self._out["inboxNoAutoApprove"], "详情须提示「超时不会自动批准」")
        self.assertTrue(self._out["inboxAppended"], "加载更多须按 offset 追加下一页")
        self.assertTrue(self._out["inboxLaterKept"], "「稍后处理」须保留该项在队列中，不得删除")
        self.assertTrue(self._out["inboxLaterHonest"], "「稍后处理」须保留诚实提示文案")
        self.assertEqual(self._out["inboxLaterBadge"], "3", "「稍后处理」不得减少标题徽章计数")
        self.assertEqual(self._out["inboxLaterBell"], "3", "「稍后处理」不得减少铃铛计数")
        self.assertTrue(self._out["inboxProcessKept"], "「去处理」真实完成前须保留待办在队列（禁止假删除）")
        self.assertEqual(self._out["inboxProcessBadge"], "3", "「去处理」真实完成前不得归零计数")
        self.assertTrue(self._out["inboxCompleteRemoved"], "真实完成后 markInboxCompleted 须移除该项")
        self.assertEqual(self._out["inboxCompleteBadge"], "2", "完成后标题徽章须按 total-1 递减")
        self.assertEqual(self._out["inboxCompleteTotal"], 2, "完成后 counts.total 须递减，而非用当前页条数覆盖")
        self.assertEqual(self._out["inboxCompleteBell"], "2", "完成后铃铛须同步剩余条数")

    def test_composer_single_submit(self) -> None:
        self.assertTrue(
            self._out["chanFormSinglePost"],
            "点击发送按钮（click+submit）只允许发一次 POST /team-channels/{id}/messages",
        )

    def test_logout_discards_stale(self) -> None:
        self.assertTrue(self._out["logoutStaleDropped"], "logout() 须触发 resetTeamInbox，登出后旧频道回包须丢弃")

    def test_login_clears_previous_user(self) -> None:
        self.assertTrue(self._out["loginTodoEmpty"], "login() 切新用户前须清空旧用户待办")
        self.assertTrue(self._out["loginNoteEmpty"], "login() 须清空旧用户通知")
        self.assertTrue(self._out["loginChannelEmpty"], "login() 须清空旧用户频道")
        self.assertTrue(self._out["loginBugEmpty"], "login() 须清空旧用户活 Bug")
        self.assertEqual(self._out["loginBell"], "0", "login() 后顶栏铃铛须归零")
        self.assertEqual(self._out["loginNavBadge"], "0", "login() 后左栏红点须归零")

    def test_logout_discards_all_inflight(self) -> None:
        self.assertEqual(self._out["afterLogoutTodoIds"], [], "logout 后挂起的待办回包不得写回状态")
        self.assertEqual(self._out["afterLogoutNoteIds"], [], "logout 后挂起的通知回包不得写回状态")
        self.assertFalse(self._out["afterLogoutChannelLeak"], "logout 后挂起的频道回包不得写回 DOM")
        self.assertEqual(self._out["afterLogoutBugCards"], 0, "logout 后挂起的活 Bug 回包不得写回 DOM")
        self.assertEqual(self._out["afterLogoutBell"], "0", "logout 后顶栏铃铛须为 0")
        self.assertEqual(self._out["afterLogoutNavBadge"], "0", "logout 后左栏红点须为 0")
        self.assertEqual(self._out["afterLogoutInboxBadge"], "0", "logout 后待办徽章须为 0")

    def test_switch_project_clears_and_reloads(self) -> None:
        self.assertTrue(self._out["switchProjectOldCleared"], "切项目后旧频道 DOM 须立即清空")
        self.assertTrue(self._out["switchProjectReloaded"], "切项目后当前激活视图须自动重载新项目数据")

    def test_process_acceptance_full_chain(self) -> None:
        self.assertTrue(self._out["acceptanceRouted"], "去处理须成功路由到验收链路")
        self.assertEqual(self._out["acceptanceDrawerTaskId"], "T1", "去处理须用完整权威任务上下文打开抽屉")
        self.assertTrue(self._out["acceptancePosted"], "去处理验收须真实发出 POST /acceptance-reviews（恰一次）")
        self.assertTrue(self._out["acceptanceTodoEmpty"], "验收 2xx 后须 markInboxCompleted 移除对应待办")
        self.assertEqual(self._out["acceptanceBell"], "0", "验收 2xx 后顶栏铃铛须归零")
        self.assertEqual(self._out["acceptanceTotal"], 0, "验收 2xx 后 counts.total 须精确减到 0")

    def test_stale_response_dropped(self) -> None:
        self.assertTrue(self._out["staleDropped"], "切项目后过期频道回包须丢弃，不得渲染进新项目")

    def test_p11_process_and_loadtasks_stale_after_logout(self) -> None:
        out = self._out
        self.assertTrue(out["p11TasksClean"], "logout 后挂起的 loadTasks 回包不得写 state.tasks")
        self.assertTrue(out["p11NoDrawer"], "logout 后去处理的在途回包不得 openDrawer/写 activeTask")
        self.assertTrue(out["p11ProcStale"], "去处理在途回包过期须返回 stale")
        self.assertTrue(out["p11LoginDrawerClosed"], "下一用户 login() 须关闭抽屉")
        self.assertTrue(out["p11LoginTaskCleared"], "下一用户 login() 须清空 activeTask/tasks")

    def test_p12_accept_2xx_not_leak_to_next_user(self) -> None:
        out = self._out
        self.assertTrue(out["p12YiTodoKept"], "甲挂起验收 2xx 放行后不得删除乙的待办")
        self.assertEqual(out["p12YiTotal"], 1, "甲 2xx 不得改变乙的 todo total")
        self.assertTrue(out["p12YiDrawerOpen"], "甲 2xx 不得关闭乙的抽屉")

    def test_p13_project_select_change_closes_drawer_no_old_post(self) -> None:
        out = self._out
        self.assertTrue(out["p13DrawerClosed"], "真实派发 project-select change 须关闭抽屉")
        self.assertTrue(out["p13ActiveTaskCleared"], "切项目须清空 activeTask")
        self.assertTrue(out["p13NoOldPost"], "切项目后 submitAccept 不得对旧任务 POST 验收")

    def test_p21_missing_evidence_no_drawer(self) -> None:
        out = self._out
        self.assertTrue(out["p21NotOpened"], "取证 404/缺证据绝不开抽屉且 activeTask 保持空")
        self.assertTrue(out["p21Banner"], "缺证据须 showError missing_evidence 中文提示")
        self.assertTrue(out["p21Kept"], "缺证据须保留待办")
        self.assertTrue(out["p21ProcMissing"], "缺证据去处理须返回 missing_evidence")

    def test_p22_bug_retest_detail_and_case_binding(self) -> None:
        out = self._out
        self.assertTrue(out["p22DetailBound"], "bug_retest 去处理须拉 detail 并锁定 CASE-B")
        self.assertTrue(out["p22NotOverridden"], "锁定后列表首条 CASE-OTHER 不得覆盖目标案子")
        self.assertTrue(out["p22WrongCloseKept"], "关闭错案子不得销对应待办")
        self.assertTrue(out["p22Closed"], "关闭正确案子须成功")
        self.assertTrue(out["p22TodoRemoved"], "关闭正确案子 2xx 才回收待办")

    def test_p23_team_view_refreshes_todo_counts(self) -> None:
        out = self._out
        self.assertTrue(out["p23TodoRequested"], "team 视图切项目须重拉 todo-center")
        self.assertEqual(out["p23NavBadge"], "4", "切项目后左栏红点须写回真实总数")
        self.assertEqual(out["p23Bell"], "4", "切项目后顶栏铃铛须写回真实总数")
        self.assertTrue(out["p23Channel"], "切项目后频道须重载新项目")

    def test_p31_tasks_view_project_switch_zero_residue(self) -> None:
        out = self._out
        self.assertTrue(out["p31ButtonsBefore"], "夹具须先在 tasks 视图画出旧任务「暂停/改需求」与旧成果「确认满意」按钮")
        self.assertTrue(out["p31OldButtonsAfter"], "切项目后旧任务卡与成果卡按钮须同步从 DOM 清零")
        self.assertTrue(out["p31NoOldPosts"], "切项目后残留按钮引用与 submitAccept 均不得对旧任务发 /pause 或 /acceptance-reviews")
        self.assertTrue(out["p31DrawerClosed"], "切项目后旧任务不得重新打开抽屉或恢复 activeTask")
        self.assertTrue(out["p31TasksRequested"], "tasks 视图切项目须自动拉取新项目任务")

    def test_p32_bug_case_context_cleared_across_contexts(self) -> None:
        out = self._out
        self.assertTrue(out["p32BoundBefore"], "夹具须先锁定 CASE-A/RT-A 并写入修复任务与 64 位证据哈希")
        self.assertTrue(out["p32ProjectCleared"], "切项目须清零 activeBugCaseId/activeRetestId 与 res-*/bug-retest-* 已写值")
        self.assertTrue(out["p32CloseNoPost"], "切项目后不得对旧案子发 POST /bug-cases/CASE-A/close")
        self.assertTrue(out["p32LogoutCleared"], "logout() 须清零 Bug 与复测上下文")
        self.assertTrue(out["p32LoginCleared"], "换用户 login() 后 Bug 与复测上下文须仍为空")
        self.assertTrue(out["p32LoginCloseNoPost"], "乙登录后不得对甲锁定的旧案子发关闭请求")

    def test_p41_inflight_outcome_review_blocks_after_user_or_project_switch(self) -> None:
        out = self._out
        self.assertTrue(out["p41DeliveryPaused"], "夹具须在 GET /git-deliveries/DEL-OLD（tok-jia）处暂停")
        self.assertTrue(out["p41NoFollowupAttempt"], "换用户后放行 git-deliveries，不得再发后续 GET /attempts/ATT-OLD")
        self.assertTrue(out["p41NoAcceptPost"], "换用户后放行 git-deliveries，不得以乙的身份发 POST /acceptance-reviews")
        self.assertTrue(out["p41NoStaleReload"], "换用户后放行 git-deliveries，不得触发旧项目 loadTasks()")
        self.assertTrue(out["p41NoErrorBanner"], "换用户后在途验收静默中止，不得向乙弹出误报错误条")
        self.assertTrue(out["p41BAttemptPaused"], "场景 B 须在 GET /attempts/ATT-OLD 处暂停")
        self.assertTrue(out["p41BNoAcceptPost"], "在途 attempts 返回前切项目，不得再发 POST /acceptance-reviews")
        self.assertTrue(out["p41BNoErrorBanner"], "切项目后在途验收静默中止，不得弹出误报错误条")

    def test_p51_logout_clears_workbench_dom_and_blocks_inflight_conversations(self) -> None:
        out = self._out
        self.assertTrue(out["p51DomBefore"], "夹具须先在工作台画出甲的旧对话与秘密内容")
        self.assertTrue(out["p51LogoutDomCleared"], "logout() 须同步清空会话数组与工作台 #session-list/#chat-log DOM")
        self.assertTrue(out["p51YiNoOldConvLeak"], "乙登录后在途旧 loadConversations 回包不得把甲的对话写回状态或 DOM")
        self.assertTrue(out["p51YiNoOldMsgLeak"], "乙登录后在途旧 selectConversation 回包不得把甲的秘密消息写回状态或 DOM")
        self.assertTrue(out["p51YiNoOldConvGet"], "乙登录后点击残留旧对话按钮不得以 tok-yi 发出旧会话 GET")

    def test_p52_inflight_load_projects_does_not_overwrite_new_user_project(self) -> None:
        out = self._out
        self.assertTrue(out["p52BothProjectsPaused"], "夹具须同时挂起甲(tok-jia)与乙(tok-yi)的两条 GET /api/v1/projects")
        self.assertTrue(out["p52ProjectsOnlyYi"], "旧项目列表先放行、乙回包后放行，state.projects 须仅含 P-YI")
        self.assertTrue(out["p52ProjectIdIsYi"], "旧项目列表回包不得把乙的 state.projectId 写成 P-OLD")
        self.assertTrue(out["p52NoOldTasksGet"], "switchView('tasks') 严禁以 tok-yi 请求 GET /api/v1/projects/P-OLD/tasks")
        self.assertTrue(out["p52YiTasksRequested"], "switchView('tasks') 须正确请求 GET /api/v1/projects/P-YI/tasks")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
