# -*- coding: utf-8 -*-
"""R2-A2 任务与交付 4 Tab + 任务中台异步门闩：离线 Node 回归。

真实加载 tasks_center.js + app.js（同一 vm context），fetch 桩按真实后端路由返回字段，
覆盖 4 Tab、下拉筛选 query、看板/流转图在途跨项目丢弃、干预在途换用户零回写、待验收面板过滤。
"""
import json
import os
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.abspath(os.path.join(HERE, "..", "..", "control_plane", "web"))
NODE_TEST = os.path.join(HERE, "r2_tasks_center_node_test.js")
APP = os.path.join(WEB, "app.js")
TASKS = os.path.join(WEB, "tasks_center.js")


class R2TasksCenterWiringTest(unittest.TestCase):
    maxDiff = None
    _out = None

    @classmethod
    def setUpClass(cls) -> None:
        proc = subprocess.run(
            ["node", NODE_TEST, APP, TASKS],
            capture_output=True, text=True, encoding="utf-8", cwd=HERE,
        )
        if proc.returncode != 0:
            raise AssertionError("node harness failed: " + (proc.stderr or ""))
        data = json.loads(proc.stdout)
        if not data.get("ok"):
            raise AssertionError("harness error: " + str(data.get("error")))
        cls._out = data["out"]

    def test_tabs_switch_real_panes(self) -> None:
        out = self._out
        self.assertTrue(out["tabDefaultAll"], "默认应停在「全部任务」并只显示对应面板")
        self.assertTrue(out["tabAccept"], "「待验收」Tab 须真实切换面板与 aria-selected")
        self.assertTrue(out["tabBug"], "「Bug 中心」Tab 须真实切换面板与 aria-selected")
        self.assertTrue(out["tabDelivery"], "「工程交付」Tab 须真实切换面板与 aria-selected")

    def test_filter_change_queries_task_board(self) -> None:
        out = self._out
        self.assertTrue(out["filterCalled"], "下拉筛选 change 须真实触发 task-board 查询")
        self.assertTrue(out["filterStatusQuery"], "状态筛选须以 status 查询参数下发")
        self.assertTrue(out["filterPriorityQuery"], "优先级筛选须以 priority 查询参数下发")

    def test_board_inflight_stale_dropped(self) -> None:
        out = self._out
        self.assertTrue(out["boardStaleNoState"], "切项目后旧看板回包不得写 state.boardTasks")
        self.assertTrue(out["boardStaleNoDom"], "切项目后旧看板回包不得渲染旧任务卡")

    def test_graph_inflight_stale_dropped(self) -> None:
        out = self._out
        self.assertTrue(out["graphStaleNoActive"], "切项目后旧图回包不得覆写 state.activeGraph")
        self.assertTrue(out["graphStaleNoRoot"], "切项目后旧图回包不得写回 data-root-consistency-key")
        self.assertTrue(out["graphStaleNoNode"], "切项目后旧图回包不得渲染旧节点")

    def test_intervention_inflight_user_switch_no_writeback(self) -> None:
        out = self._out
        self.assertTrue(out["pauseStaleReturn"], "换用户后旧干预 2xx 须返回 false")
        self.assertTrue(out["pauseStaleNoCurrent"], "换用户后旧干预 2xx 不得写回 state.current")
        self.assertTrue(out["pauseStaleNoAllTasks"], "换用户后旧干预 2xx 不得污染 allTasks")
        self.assertTrue(out["pauseStaleNoFollowup"], "换用户后旧干预 2xx 不得续发流转图等后续请求")

    def test_acceptance_pane_filters(self) -> None:
        out = self._out
        self.assertEqual(out["acceptCount"], 1, "待验收面板只允许 awaiting_acceptance/test_passed 进入")
        self.assertEqual(out["acceptStatus"], "awaiting_acceptance", "待验收卡须真实带生命周期状态")
        self.assertEqual(out["acceptRevision"], "2", "待验收卡须带当前版本号")
        self.assertTrue(out["acceptEmptyHidden"], "有待验收任务时不得显示空态")

    def test_load_tasks_and_board_seq_isolated(self) -> None:
        out = self._out
        self.assertTrue(out["concurrentTasksKept"],
                        "loadTasks 与 loadTaskBoard 并发时不得共用一个请求序号互杀，成果/人话分组应保留")
        self.assertTrue(out["concurrentBoardKept"], "并发后看板须保留自己的权威结果")

    def test_intervention_failure_after_user_switch_no_pollution(self) -> None:
        out = self._out
        self.assertTrue(out["interventionFailStaleReturn"], "换用户后旧干预失败须静默返回 false")
        self.assertTrue(out["interventionFailNoError"], "换用户后旧干预失败不得向新用户弹错误条")
        self.assertTrue(out["interventionFailNoRetry"], "换用户后旧干预失败不得亮可重试态")
        self.assertTrue(out["interventionFailNoConfirm"], "换用户后旧干预失败不得覆写确认文案")

    def test_task_link_failure_after_user_switch_no_pollution(self) -> None:
        out = self._out
        self.assertTrue(out["linkStaleReturn"], "换用户后旧建链失败须静默返回 false")
        self.assertTrue(out["linkStaleNoError"], "换用户后旧建链失败不得向新用户弹错误条")
        self.assertTrue(out["linkStaleNoRetry"], "换用户后旧建链失败不得亮可重试态")

    def test_render_guard_blocks_stale_card_clicks(self) -> None:
        out = self._out
        self.assertTrue(out["guardNoOldRequests"],
                        "切项目后点击残留任务卡/流转图按钮/待验收卡不得再发任何请求")

    def test_clear_cross_context_state(self) -> None:
        out = self._out
        self.assertTrue(out["clearAcceptEmptied"], "跨上下文清理须清空待验收区旧卡")
        self.assertTrue(out["clearAcceptEmptyShown"], "清空后须显示待验收空态")
        self.assertTrue(out["clearConfirmHidden"], "跨上下文清理须隐藏并复位待确认条")
        self.assertTrue(out["clearRetryHidden"], "跨上下文清理须隐藏可重试态")

    def test_select_task_race_keeps_latest(self) -> None:
        out = self._out
        self.assertTrue(out["selectRaceKeptFast"], "快速连点任务 A→B 时慢回包 A 不得覆写 B")

    def test_clear_cross_context_stale_dom(self) -> None:
        out = self._out
        self.assertTrue(out["clearStaleHidden"], "跨上下文清理须隐藏六态 stale 徽章")
        self.assertTrue(out["clearSummaryReset"], "跨上下文清理须复位看板摘要")
        self.assertTrue(out["clearTraceEmptied"], "跨上下文清理须清空流转图摘要")

    def test_drawer_trace_follows_active_graph_root(self) -> None:
        out = self._out
        self.assertTrue(out["traceClearedOnGraphMismatch"], "当前任务与图根不一致时须清空旧流转图摘要")
        self.assertTrue(out["traceKeptOnGraphMatch"], "当前任务与图根一致时可保留流转图摘要")

    def test_intervention_followup_blocked_after_project_switch(self) -> None:
        out = self._out
        self.assertTrue(out["interventionFollowupBlocked"],
                        "干预后 loadTaskBoard 在途切项目时不得续发旧任务流转图请求")

    def test_select_task_no_cross_task_field_bleed(self) -> None:
        out = self._out
        self.assertTrue(out["selectTaskNoBleed"],
                        "任务 A→B 切换不得把 A 的私有字段（version/cancellation_state）串写到 B")

    def test_transition_syncs_board_snapshot(self) -> None:
        out = self._out
        self.assertTrue(out["transitionBoardSynced"],
                        "生命周期转换后须同步 state.boardTasks 并重绘看板，避免旧卡与新版本不一致")

    def test_transition_success_clears_cross_view(self) -> None:
        out = self._out
        self.assertTrue(out["transitionClearsStale"],
                        "流转成功后须清掉渲染前序产生的 cross-view 锁定，isStale 必须为 false")
        self.assertTrue(out["transitionSecondPostAllowed"],
                        "流转成功后紧接着的下一次合法流转 POST 必须被放行")

    def test_patch_success_clears_cross_view(self) -> None:
        out = self._out
        self.assertTrue(out["patchClearsStale"],
                        "改需求成功后须清掉 cross-view 锁定，isStale 必须为 false")
        self.assertTrue(out["patchNextPostAllowed"],
                        "改需求成功后紧接着的下一次合法流转 POST 必须被放行")

    def test_select_task_syncs_board_and_clears_stale(self) -> None:
        out = self._out
        self.assertTrue(out["selectTaskClearsStale"],
                        "选中任务拿到权威快照后 isStale 必须为 false")
        self.assertTrue(out["selectTaskSyncsBoard"],
                        "选中任务须先同步 state.boardTasks 并重绘看板，再执行最终一致性复核")

    def test_graph_load_syncs_board_and_clears_stale(self) -> None:
        out = self._out
        self.assertTrue(out["graphClearsStale"],
                        "流转图加载后旧看板卡不得把整台锁进 cross-view，isStale 必须为 false")
        self.assertTrue(out["graphSyncsBoard"],
                        "流转图推进快照后须同步 state.boardTasks 对应行并重绘看板")

    def test_stale_board_result_dropped_from_acceptance(self) -> None:
        out = self._out
        self.assertTrue(out["staleBoardDropped"],
                        "被权威门闩拒绝的旧看板回包不得写入 state.boardTasks")
        self.assertTrue(out["staleBoardAcceptEmpty"],
                        "被拒绝的旧回包不得渲染进待验收面板")
        self.assertTrue(out["staleBoardReasonKept"],
                        "存在旧回包被拒时 staleReason 必须保持 stale-result，不得被后续复核误清")

    def test_transition_syncs_active_graph(self) -> None:
        out = self._out
        self.assertTrue(out["graphActiveSyncTransition"],
                        "已打开活跃流转图时流转须同步图根/图节点并清 cross-view")
        self.assertTrue(out["graphActiveTransitionSecondPost"],
                        "同步活跃图并清态后紧接着的下一次流转 POST 必须被放行")

    def test_patch_syncs_active_graph(self) -> None:
        out = self._out
        self.assertTrue(out["graphActiveSyncPatch"],
                        "已打开活跃流转图时改需求须同步图根并清 cross-view")
        self.assertTrue(out["graphActivePatchNextPost"],
                        "同步活跃图并清态后紧接着的下一次流转 POST 必须被放行")

    def test_graph_load_syncs_lists_and_current(self) -> None:
        out = self._out
        self.assertTrue(out["graphSyncListsCurrent"],
                        "流转图推进快照后须同步 allTasks/tasks/current 并重绘，避免工作台/列表旧卡误锁")
        self.assertTrue(out["graphEmptyBoardKept"],
                        "boardTasks 为空时 loadTaskGraph 不得无条件清空看板 DOM")

    def test_graph_mixed_nodes_no_cross_view(self) -> None:
        out = self._out
        self.assertTrue(out["graphMixedNodesNoCrossView"],
                        "生产嵌套流转图含 attempt/gate/agent_instance 节点时打开图不得误锁 cross-view")
        self.assertTrue(out["graphMixedNodesTypeAttrs"],
                        "非任务节点须写自身 data-node-type/data-node-id 且不得写 data-task-id")
        self.assertTrue(out["graphMixedNodesNextPost"],
                        "混合节点图对齐后紧接着的流转 POST 必须被放行，且非任务节点不得被涂成任务修订")

    def test_stale_result_preserved_through_mixed_and_select(self) -> None:
        out = self._out
        self.assertTrue(out["mixedBoardDropped"], "混合看板回包中被门闩拒绝的任务不得写入看板")
        self.assertTrue(out["mixedBoardAcceptEmpty"], "混合看板回包中被拒绝的任务不得进入待验收面板")
        self.assertTrue(out["mixedBoardStaleKept"],
                        "混合看板回包须保持 stale-result 锁定与 staleTaskIds，不得被改写或误清")
        self.assertTrue(out["mixedBoardNextPostBlocked"], "stale-result 锁定期间流转 POST 必须被拦截")
        self.assertTrue(out["lockSelectOtherKept"],
                        "stale-result 锁定期间切换其它任务不得清锁，须保持 stale-result 与 staleTaskIds")
        self.assertTrue(out["lockSelectOtherPostBlocked"], "stale-result 锁定期间切换任务后流转 POST 仍须拦截")
        self.assertTrue(out["cleanBoardRecovered"], "整板洁净全量回包须清锁恢复")
        self.assertTrue(out["cleanBoardNextPostAllowed"], "整板洁净恢复后流转 POST 必须被放行")

    def test_load_board_clean_omission_unlocks_filtered_keeps(self) -> None:
        out = self._out
        self.assertTrue(out["cleanOmitsUnlocks"],
                        "无筛选洁净回包遗漏原过期任务时须清锁（isStale=false, staleReason=''）")
        self.assertTrue(out["filteredOmitsLocked"],
                        "带筛选回包遗漏原过期任务时须保持 stale-result 锁定")

    def test_select_task_stale_reply_guarded(self) -> None:
        out = self._out
        self.assertTrue(out["selectStaleReturnsNull"], "selectTask 收到过期回包须返回 null")
        self.assertTrue(out["selectStaleNoOverwriteCurrent"], "selectTask 过期回包不得覆写 state.current")
        self.assertTrue(out["selectStaleNoOverwriteAll"], "selectTask 过期回包不得覆写 allTasks")
        self.assertTrue(out["selectStaleNoOverwriteBoard"], "selectTask 过期回包不得覆写 boardTasks")
        self.assertTrue(out["selectStaleKeepsLock"], "selectTask 过期回包须保持 stale-result 锁定")

    def test_submit_intervention_stale_reply_guarded(self) -> None:
        out = self._out
        self.assertTrue(out["intervStaleReturnsFalse"], "过期干预回包须返回 false")
        self.assertTrue(out["intervStaleCurrentRev5"], "过期干预回包不得覆写 state.current（rev/version 保持 5）")
        self.assertTrue(out["intervStaleAllVersion5"], "过期干预回包不得覆写 allTasks.version")
        self.assertTrue(out["intervStaleWorkbench5"], "过期干预回包不得覆写工作台 DOM（rev5/test_passed）")
        self.assertTrue(out["intervStaleReason"], "过期干预回包须保持 stale-result")
        self.assertTrue(out["intervIdemKept"], "过期干预回包不得清幂等键")
        self.assertTrue(out["intervNoFollowup"], "过期干预回包不得续发 loadTaskBoard/loadTaskGraph")
        self.assertTrue(out["intervStaleNextPostBlocked"], "过期干预锁定期间流转 POST 必须被拦截")
        self.assertTrue(out["intervStaleNextExpected5"], "过期暂停后洁净恢复，下一次流转 expected_version 必须为 5")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
