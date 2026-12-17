# -*- coding: utf-8 -*-
"""R1 返工：app 装配层离线 Node 回归（真实加载 app.js + view_model.js）。"""
import json
import os
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.abspath(os.path.join(HERE, "..", "..", "control_plane", "web"))
NODE_TEST = os.path.join(HERE, "r1_app_wiring_node_test.js")
APP = os.path.join(WEB, "app.js")
INDEX = os.path.join(WEB, "index.html")


class R1AppWiringTest(unittest.TestCase):
    _out = None

    @classmethod
    def setUpClass(cls) -> None:
        proc = subprocess.run(
            ["node", NODE_TEST, APP],
            capture_output=True, text=True, encoding="utf-8", cwd=HERE,
        )
        if proc.returncode != 0:
            raise AssertionError("node harness failed: " + (proc.stderr or ""))
        data = json.loads(proc.stdout)
        if not data.get("ok"):
            raise AssertionError("harness error: " + str(data.get("error")))
        cls._out = data["out"]

    def test_p0_hidden_synced_with_class(self) -> None:
        self.assertTrue(self._out["hiddenFalse"], "setVisible(false) 必须同时置 hidden 属性与 .hidden 类")
        self.assertTrue(self._out["hiddenTrue"], "setVisible(true) 必须同时清 hidden 属性与 .hidden 类")

    def test_view_switch_sets_hidden_attribute(self) -> None:
        self.assertTrue(self._out["taskVisible"], "switchView('tasks') 后任务视图须真实可见")
        self.assertTrue(self._out["workbenchHiddenOnTasks"], "switchView('tasks') 后个人工作台须真实隐藏")

    def test_login_keeps_single_view_visible(self) -> None:
        self.assertEqual(self._out["loginVisibleCount"], 1,
                         "非受限 login() 结束后 7 个视图里必须恰有 1 个 hidden===false，不得多屏叠放")
        self.assertEqual(self._out["loginVisibleView"], "workbench",
                         "非受限 login() 结束后可见视图须为当前 state.view（workbench）")
        self.assertFalse(self._out["loginRestricted"], "普通身份不得被误判为受限测试员")
        self.assertEqual(self._out["restoreVisibleCount"], 1,
                         "受限→非受限恢复后仍须恰有 1 个视图可见")
        self.assertEqual(self._out["restoreVisibleView"], "workbench",
                         "受限恢复后受限专用视图须回退到个人工作台，不得停留 restricted")

    def test_restricted_isolation_hides_workbench(self) -> None:
        self.assertEqual(self._out["restrictedHiddenLen"], 7, "受限测试员须隐藏 7 个无关导航")
        self.assertTrue(self._out["restrictedTester"])
        self.assertTrue(self._out["workbenchHiddenOnRestricted"], "受限时个人工作台 section 必须隐藏")
        self.assertTrue(self._out["resNavVisible"], "受限时「待我复测」导航须显示")

    def test_acceptance_payload_matches_schema(self) -> None:
        self.assertTrue(self._out["payloadNull"], "缺证据时不得构造验收载荷")
        self.assertTrue(self._out["payloadMissingFieldsNull"],
                        "commands 每项缺 CommandEvidence 七字段任一须阻断返回 null（防 extra=forbid 422）")
        self.assertTrue(self._out["payloadOk"], "验收载荷须含 revision_id/revision_no/verdict=passed/commands")

    def test_bug_context_and_oneclick_wiring(self) -> None:
        self.assertTrue(self._out["fnSetActiveBugCase"], "须有 setActiveBugCase 赋值 Bug 上下文")
        self.assertEqual(self._out["bugActiveCaseId"], "CASE-1", "选择 Bug 案子须写入 activeBugCaseId")
        self.assertEqual(self._out["bugActiveRetestId"], "RT-1", "选择 Bug 案子须从真实 latest_retest.retest_id 写入 activeRetestId")
        self.assertEqual(self._out["activeRetestFromReal"], "RT-1", "真实 _retest_view 键名 retest_id 须自动回填 activeRetestId，不得手写状态")
        self.assertEqual(self._out["bugActiveVersion"], 3, "须记录案子版本用于 expected_version")
        self.assertTrue(self._out["bugCloseBlockedNoRetest"],
                        "缺 retest_id 时一键关闭须阻断且不发请求")
        self.assertTrue(self._out["bugCloseRequest"],
                        "合法一键关闭须发 POST /close 且载荷含 retest_id/fix_task_id/expected_version/target_env")
        self.assertTrue(self._out["bugReopenBlockedShortReason"],
                        "重开原因不足 8 字须阻断且不发请求")
        self.assertTrue(self._out["bugReopenRequest"],
                        "合法重开须发 POST /reopen 且 reason>=8 字")

    # ---------- 第 3/4 轮：P1-1 真实 _p7s6_delivery_item 接线验收与缺失阻断 ----------
    def test_loadtasks_wires_delivery_center_and_acceptance(self) -> None:
        self.assertTrue(self._out["loadTasksFetchesDelivery"],
                        "loadTasks() 必须真实请求 GET /projects/{id}/delivery-center")
        self.assertTrue(self._out["outcomeRenderedFromLoad"],
                        "loadTasks() 必须真实调用 renderOutcomes 把成果渲染进 #outcome-list")
        self.assertTrue(self._out["acceptFetchedGitDelivery"],
                        "真实 _p7s6_delivery_item 缺 attempt_id 时须查询 GET /git-deliveries/{id}")
        self.assertTrue(self._out["acceptFetchedAttempt"],
                        "真实 delivery 缺 commands 时须查询 GET /attempts/{attempt_id}")
        self.assertTrue(self._out["acceptOutcomeRequest"],
                        "点击真实成果条目「确认满意」须补齐真实 attempt_id/commands 并发合法 POST /acceptance-reviews")
        self.assertTrue(self._out["acceptMissingCmdBlocked"],
                        "真实 attempt 无合法 7 字段 commands 时须阻断提交且不发 POST /acceptance-reviews")
        self.assertTrue(self._out["acceptMissingCmdBanner"],
                        "缺少真实命令证据阻断时须通过 showError 给出明确中文提示")

    # ---------- 第 4 轮新增：P1-3 退回上一版真展开 & P2-2 新建报问题前置校验 ----------
    def test_outcome_rollback_opens_visible_panel(self) -> None:
        self.assertTrue(self._out["rollbackVisible"],
                        "点击「退回上一版」须用 setVisible 真展开 #outcome-rollback-detail（hidden===false 且无 .hidden）")
        self.assertTrue(self._out["rollbackOpen"],
                        "点击「退回上一版」同时须保持 open===true")

    def test_new_drawer_bug_report_prevalidates_symptom_length(self) -> None:
        self.assertTrue(self._out["newBugShortBlocked"],
                        "新建抽屉选「报问题」且说明不足 8 字时须拦截，不得发 POST /bug-reports")
        self.assertTrue(self._out["newBugShortBanner"],
                        "新建抽屉报问题说明过短拦截时须给出清晰中文错误提示")

    # ---------- 第 3 轮新增：P1-2 缺凭据/空报障非静默 ----------
    def test_bug_oneclick_non_silent_on_missing_credentials(self) -> None:
        self.assertTrue(self._out["bugCloseNegReturn"],
                        "缺修复任务/证据哈希时一键关闭须返回 false")
        self.assertTrue(self._out["bugCloseNegNoCall"],
                        "缺凭据时一键关闭不得发出 POST /close")
        self.assertTrue(self._out["bugCloseNegPanelOpen"],
                        "缺凭据时须用 setVisible 真展开 #bug-retest-pro-detail（hidden===false）")
        self.assertTrue(self._out["bugCloseNegBanner"],
                        "缺凭据时须 showError 显示清晰中文提示，不得静默")

    def test_submit_bug_report_prevalidates_before_request(self) -> None:
        self.assertTrue(self._out["reportNegReturn"],
                        "空表单提交报问题须返回 false")
        self.assertTrue(self._out["reportNegNoCall"],
                        "module_key<2 或 symptom<8 时须在发请求前阻断，不得 POST /bug-reports")
        self.assertTrue(self._out["reportNegBanner"],
                        "前置校验失败须 showError 给出中文提示，不得静默吞错")

    # ---------- 第 3 轮新增：P1-3 受限待我复测接 bug-center ----------
    def test_restricted_retest_loads_bug_center_and_backfills(self) -> None:
        self.assertTrue(self._out["restrictedBugCenterFetched"],
                        "受限登录进入「待我复测」须真实请求 GET /projects/{id}/bug-center")
        self.assertTrue(self._out["restrictedCaseRendered"],
                        "须把待复测案子渲染进 #restricted-case-list")
        self.assertTrue(self._out["restrictedEmptyHidden"],
                        "有案子时须隐藏 #restricted-empty 空态")
        self.assertTrue(self._out["resCaseIdFilled"],
                        "选中案子须把案子编号只读回填 #res-case-id，杜绝手填")
        self.assertTrue(self._out["resFixFilled"],
                        "选中案子须把修复任务只读回填 #res-fix-task")
        self.assertTrue(self._out["restrictedRetestRequest"],
                        "点击复测提交须发合法 POST /bug-cases/{id}/retests（verdict=passed）")

    # ---------- 第 3 轮新增：P2-4 inbox 空态/徽章同步与 later 诚实文案 ----------
    def test_inbox_empty_state_and_badge_synced(self) -> None:
        self.assertTrue(self._out["inboxEmptyHiddenWithItems"],
                        "有待办时须隐藏「都处理完了」空态 #inbox-empty")
        self.assertEqual(self._out["inboxBadgeWithItems"], "3",
                         "有待办时标题徽章须等于真实条数")
        self.assertTrue(self._out["inboxEmptyShownEmpty"],
                        "无待办时须显示空态 #inbox-empty")
        self.assertEqual(self._out["inboxBadgeEmpty"], "0",
                         "无待办时徽章须置 0")
        self.assertTrue(self._out["inboxLaterHonest"],
                        "「稍后处理」不得写假状态「已标记」，须诚实说明未提交状态变更")

    def test_bind_covers_bug_report_and_inbox_actions(self) -> None:
        self.assertTrue(self._out["bindBugReport"], "#bug-report-form 须绑定 submit → submitBugReport")
        self.assertTrue(self._out["bindInboxApprove"], "#inbox-approve 须绑定 click")
        self.assertTrue(self._out["bindInboxLater"], "#inbox-later 须绑定 click")

    def test_escape_closes_console_and_new_drawers(self) -> None:
        self.assertTrue(self._out["escapeConsoleHidden"],
                        "Escape 关闭控制台抽屉须走 setVisible 使 hidden===true")
        self.assertTrue(self._out["escapeConsoleFocusReturned"],
                        "Escape 关闭控制台抽屉须归还焦点给 opener")
        self.assertTrue(self._out["escapeNewHidden"],
                        "Escape 关闭新建抽屉须走 setVisible 使 hidden===true")
        self.assertTrue(self._out["escapeNewFocusReturned"],
                        "Escape 关闭新建抽屉须归还焦点给 opener")

    def test_canvas_empty_task_all_neutral(self) -> None:
        self.assertTrue(self._out["canvasEmptyAllNeutral"],
                        "无选中任务时画布五步须全部未开始中性态，不得把「规划/开发」画成已完成")

    def test_token_unknown_not_zero(self) -> None:
        self.assertEqual(self._out["tokenNull"], "待统计（未知）")
        self.assertEqual(self._out["tokenNum"], "1200")
        self.assertIn("待统计（未知）", self._out["accountsText"])
        self.assertIn("待统计（未知）", self._out["tokenBoardText"])

    def test_main_buttons_wired(self) -> None:
        for key in ("fnRunBug", "fnSubmitNew", "fnPause", "fnResume", "fnReassign"):
            self.assertTrue(self._out[key], f"{key} 必须存在真实实现")
        self.assertTrue(self._out["bindBugClose"], "一键关闭须绑定 click")
        self.assertTrue(self._out["bindBugReopen"], "一键重开须绑定 click")
        self.assertTrue(self._out["bindNewSubmit"], "新建提交须绑定 click")

    def test_three_drawers_mutually_exclusive(self) -> None:
        self.assertTrue(self._out["detailHiddenWhenConsole"], "打开控制台抽屉须关闭详情抽屉")
        self.assertTrue(self._out["consoleVisible"], "控制台抽屉须真实可见")
        self.assertTrue(self._out["consoleHiddenWhenNew"], "打开新建抽屉须关闭控制台抽屉")
        self.assertTrue(self._out["newVisible"], "新建抽屉须真实可见")

    def test_human_outcome_state_mapping(self) -> None:
        self.assertEqual(self._out["hoDoing"], "正在做")
        self.assertEqual(self._out["hoPrepare"], "准备中")
        self.assertEqual(self._out["hoPaused"], "已暂停")
        self.assertEqual(self._out["hoAwait"], "等你验收")
        self.assertEqual(self._out["hoAccepted"], "已完成")
        self.assertEqual(self._out["hoPassed"], "等你验收")


class R1AppWiringStaticContractTest(unittest.TestCase):
    """第 3 轮静态契约：静态成果卡清除、inbox 空态/徽章 id、受限空态 id、控制台安全页去写死运行事实。"""

    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        with open(INDEX, encoding="utf-8") as fh:
            cls.html = fh.read()

    def test_static_outcome_card_removed(self) -> None:
        self.assertIn('id="outcome-list"', self.html, "成果列表容器 #outcome-list 须保留")
        for banned in ("本次交付改了两个文件", "先看白话摘要，再决定"):
            self.assertNotIn(banned, self.html,
                             f"任务页静态写死成果卡须清除：{banned}")

    def test_inbox_empty_and_badge_ids(self) -> None:
        self.assertIn('id="inbox-empty"', self.html, "待我处理空态须带 id 以随内容隐藏")
        self.assertIn('id="inbox-badge"', self.html, "待我处理标题徽章须带 id 以同步真实条数")

    def test_restricted_empty_id(self) -> None:
        self.assertIn('id="restricted-empty"', self.html, "待我复测空态须带 id 以随案子显隐")

    def test_console_security_no_fake_runtime_facts(self) -> None:
        for banned in ("全部正常", "最近 1 小时 24 条", "今天 03:00 成功"):
            self.assertNotIn(banned, self.html,
                             f"控制台安全页不得写死已发生运行事实：{banned}")

    def test_inbox_has_real_todo_container(self) -> None:
        self.assertIn('id="inbox-todo-list"', self.html,
                      "待我处理须有真实待办渲染容器 #inbox-todo-list（铃铛进 inbox 可见真实待办）")

    def test_restricted_retest_view_self_contained(self) -> None:
        for dom_id in ("res-case-id", "res-fix-task", "res-sha", "res-env",
                       "res-evidence", "res-evidence-sha"):
            self.assertIn(f'id="{dom_id}"', self.html,
                          f"待我复测视图须自带复测凭据上下文 {dom_id}，不跨视图读隐藏任务页")
        self.assertRegex(
            self.html,
            r'<input[^>]*id="res-case-id"[^>]*\breadonly\b',
            "#res-case-id 必须 readonly 禁止手填",
        )
        self.assertRegex(
            self.html,
            r'<input[^>]*id="res-fix-task"[^>]*\breadonly\b',
            "#res-fix-task 必须 readonly 禁止手填修复任务 ID",
        )

    def test_empty_state_flags_present(self) -> None:
        self.assertIn('id="session-empty"', self.html, "会话空态须带 id 便于随内容隐藏")
        self.assertIn('id="tasks-empty"', self.html, "任务空态须带 id 便于随内容隐藏")

    def test_prototype_fake_data_removed(self) -> None:
        for banned in ("大家看下新版登录页", "窄屏更明显", 'data-inbox="merge"',
                       'data-inbox="accept"', 'data-inbox="retest"', 'data-res="login"'):
            self.assertNotIn(banned, self.html, f"原型写死假数据须清除：{banned}")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
