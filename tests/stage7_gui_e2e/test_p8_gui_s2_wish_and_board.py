"""GUI-S2 自明性重构第二片验收：许愿台合一 + 进度墙人话改造。

严格 TDD 先红后绿：本文件先于实现落地并预期红灯，实现后转绿。

覆盖本片原子目标：

- **许愿台合一**：首屏单一许愿/对话入口（复用 ``#chat-form`` / ``#chat-input`` /
  ``#chat-log`` 为默认焦点，完整保留 ``#workbench-*``），3 个示范愿望按钮，自然语言
  提交后渲染白话《行动计划卡》（含「去进度墙查看」快捷按钮），多会话历史与个人统计
  收进可折叠渐进区，旁边保留「Agent 正在做什么」活动播报。
- **进度墙人话改造**：5 个人话状态分组（准备中/正在做/等你验收/卡住了/已完成，
  另保留已取消）；**硬红线**未 ``accepted``（含 ``test_passed``/``merged``/``built``/
  ``released``/``awaiting_acceptance``）绝不标「已完成」「已交付」，必须归「等你验收」
  或进行中；每张卡片 3 个快捷动作（暂停一下/继续做、改需求、找人接手），保留
  ``#task-pending-confirm``；检查器专业详情收进「查看专业详情」折叠抽屉。
- **S1 非阻断闭环**：``logout()`` / ``switchProject()`` 铃铛角标归零。

真实 Node 运行 ``control_plane/web/app.js``（真实子进程、``encoding="utf-8"``），
真实读取 ``index.html`` / ``styles.css``；不 Mock 静态契约。
"""
from __future__ import annotations

import re
import unittest

from tests.stage7_gui_e2e._e2e_helpers import (
    APP_JS,
    E2EBase,
    INDEX_HTML,
    STYLES_CSS,
)

_HUMAN_STATES = ("准备中", "正在做", "等你验收", "卡住了", "已完成", "已取消")
_TASK_ACTIONS = ("暂停一下", "继续做", "改需求", "找人接手")


class GuiS2StaticContractTest(unittest.TestCase):
    """GUI-S2 静态契约：许愿台、人话分组、快捷动作、专业详情折叠。"""

    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.html = INDEX_HTML.read_text(encoding="utf-8")
        cls.css = STYLES_CSS.read_text(encoding="utf-8")
        cls.js = APP_JS.read_text(encoding="utf-8")

    def test_three_wish_demo_buttons(self) -> None:
        testids = re.findall(r'data-testid="(wish-demo[^"]*)"', self.html)
        self.assertEqual(len(testids), 3, f"示范愿望按钮应恰 3 个，实际 {testids}")
        self.assertIn("帮我做一个新功能", self.html)
        self.assertIn("看看现在做到哪一步", self.html)
        self.assertIn("帮我修一个问题", self.html)

    def test_single_wish_entry_reuses_chat_ids(self) -> None:
        for dom_id in ("chat-form", "chat-input", "chat-log"):
            self.assertIn(f'id="{dom_id}"', self.html, f"许愿主入口须复用 {dom_id}")
        for dom_id in ("workbench-thread", "workbench-composer", "workbench-input",
                       "workbench-send", "workbench-session-sidebar", "workbench-stats"):
            self.assertIn(f'id="{dom_id}"', self.html, f"既有工作台 DOM 不得移除: {dom_id}")
        self.assertIn("function focusChatInput(", self.js, "缺少许愿入口默认聚焦")
        self.assertIn("function fillWishDemo(", self.js, "缺少示范愿望填充")
        self.assertIn("function appendActionPlan(", self.js, "缺少行动计划卡渲染")
        self.assertIn("去进度墙查看", self.js, "行动计划卡缺少「去进度墙查看」")

    def test_human_board_groups_and_actions(self) -> None:
        self.assertIn('id="human-task-groups"', self.html, "缺少人话状态分组容器")
        for label in _HUMAN_STATES:
            self.assertIn(label, self.js, f"缺少人话状态: {label}")
        self.assertIn("data-human-group", self.js, "缺少人话分组标记")
        for label in _TASK_ACTIONS:
            self.assertIn(label, self.js, f"缺少快捷动作: {label}")
        self.assertIn("data-human-action", self.js, "缺少快捷动作标记")
        self.assertIn("task-pending-confirm", self.js, "找人接手须保留等待确认状态")
        self.assertIn("function humanState(", self.js)
        self.assertIn("function renderHumanGroups(", self.js)

    def test_professional_details_collapsed(self) -> None:
        self.assertIn("查看专业详情", self.html, "检查器须有「查看专业详情」折叠抽屉")
        self.assertIn("<details", self.html)
        for dom_id in ("status-grid", "transition-buttons", "patch-form",
                       "tab-revisions", "tab-events", "tab-audit"):
            self.assertIn(f'id="{dom_id}"', self.html, f"专业详情内容不得丢失: {dom_id}")

    def _pro_detail_bounds(self) -> tuple[int, int]:
        opener = re.search(r'<details[^>]*class="pro-detail"[^>]*>', self.html)
        self.assertIsNotNone(opener, '缺少 <details class="pro-detail"> 抽屉')
        tag = re.compile(r"<details\b|</details>")
        depth, pos = 1, opener.end()
        while depth:
            found = tag.search(self.html, pos)
            self.assertIsNotNone(found, "pro-detail 抽屉未闭合")
            depth += -1 if found.group(0) == "</details>" else 1
            pos = found.end()
        return opener.start(), found.start()

    def test_advanced_panels_live_inside_pro_detail(self) -> None:
        start, end = self._pro_detail_bounds()
        for dom_id in ("task-graph-panel", "task-link-form", "lifecycle-filter",
                       "apply-filter", "reset-filter"):
            marker = f'id="{dom_id}"'
            self.assertEqual(self.html.count(marker), 1, f"{dom_id} 应恰出现一次")
            at = self.html.index(marker)
            self.assertTrue(start < at < end,
                            f"{dom_id} 必须在 pro-detail 抽屉内，实际露在抽屉外")

    def test_supporting_styles_present(self) -> None:
        for selector in (".wish-hero", ".wish-demo", ".action-plan", ".human-group",
                         ".human-actions", ".pro-detail"):
            self.assertIn(selector, self.css, f"styles.css 缺少样式: {selector}")


# --------------------------------------------------------------------------- #
# 真实 Node 运行 app.js：示范愿望、行动计划卡、人话分组红线、快捷动作、铃铛清零
# --------------------------------------------------------------------------- #
_NODE_HARNESS = r"""
const fs = require('fs'); const vm = require('vm');
const appPath = process.argv[2];
let cls0; let attrs0 = {};
function makeEl() {
  var self = {}; var attrs = {}; var cls = new Set(); var handlers = {};
  self.dataset = {}; self.style = {}; self.children = []; self._className = '';
  self.textContent = ''; self.value = ''; self.disabled = false; self.hidden = false;
  self.tabIndex = 0; self._focused = false; self.scrollTop = 0; self.scrollHeight = 0;
  Object.defineProperty(self, 'firstChild', { get: function () {
    return self.children.length ? self.children[0] : null; } });
  Object.defineProperty(self, 'className', {
    get: function () { return self._className; },
    set: function (v) { self._className = String(v); } });
  self.classList = {
    add: function (c) { cls.add(c); }, remove: function (c) { cls.delete(c); },
    contains: function (c) { return cls.has(c); },
    toggle: function (c, f) { if (f === undefined) { cls.has(c) ? cls.delete(c) : cls.add(c); }
      else if (f) { cls.add(c); } else { cls.delete(c); } },
  };
  self.setAttribute = function (k, v) { attrs[k] = String(v); };
  self.removeAttribute = function (k) { delete attrs[k]; };
  self.getAttribute = function (k) { return (k in attrs ? attrs[k] : null); };
  self.appendChild = function (c) { self.children.push(c); return c; };
  self.removeChild = function (c) { var i = self.children.indexOf(c); if (i >= 0) { self.children.splice(i, 1); } return c; };
  self.addEventListener = function (ev, fn) { (handlers[ev] = handlers[ev] || []).push(fn); };
  self.dispatch = function (ev, arg) { (handlers[ev] || []).forEach(function (fn) { fn(arg || {}); }); };
  self.focus = function () { self._focused = true; };
  self.scrollIntoView = function () {};
  self.querySelector = function (sel) {
    if (sel && sel.charAt(0) === '.') {
      var name = sel.slice(1);
      for (var i = 0; i < self.children.length; i++) {
        var c = self.children[i];
        if (c.classList && c.classList.contains(name)) return c;
        if (String(c.className || '').split(' ').indexOf(name) >= 0) return c;
      }
      return null;
    }
    return null;
  };
  self.querySelectorAll = function () { return []; };
  return self;
}
var els = {};
function getEl(id) {
  if (!els[id]) {
    var el = makeEl();
    ["onboarding-card", "bootstrap-token-wrap", "onboarding-token-wrap", "detail-root",
     "task-loading", "task-empty", "task-pending-confirm"].forEach(function (hid) {
      if (hid === id) { el.classList.add('hidden'); }
    });
    els[id] = el;
  }
  return els[id];
}
var NAV = [];
[["workbench","workbench"],["console","tasks"],["outcomes","outcomes"],["bugs","bugs"],
 ["team","team"],["workers","resources"],["agent-knowledge","agent-knowledge"],
 ["governance","governance"]].forEach(function (pair) {
  var el = makeEl(); el.dataset.view = pair[0]; el.dataset.nav = pair[1];
  NAV.push(el);
});
function storage() { var m = {}; return {
  getItem: function (k) { return (k in m ? m[k] : null); },
  setItem: function (k, v) { m[k] = String(v); }, removeItem: function (k) { delete m[k]; } }; }
var localStorage = storage(); var sessionStorage = storage();
function resp(body, status) { return { ok: status >= 200 && status < 300, status: status,
  json: function () { return Promise.resolve(body); } }; }
var sandbox = {
  console: console, JSON: JSON, Object: Object, Array: Array, Map: Map, Set: Set,
  String: String, Number: Number, Boolean: Boolean, Math: Math, Date: Date,
  Promise: Promise, Error: Error,
  document: {
    getElementById: getEl,
    querySelector: function (sel) { return String(sel).indexOf('pro-detail') >= 0 ? getEl('pro-detail') : null; },
    querySelectorAll: function (sel) { if (sel === ".nav-tab") { return NAV; } return []; },
    createElement: function () { return makeEl(); },
    documentElement: { dataset: {} }, body: makeEl(), activeElement: makeEl(),
    addEventListener: function () {},
  },
  localStorage: localStorage, sessionStorage: sessionStorage,
};
sandbox.fetch = function (path) {
  var p = String(path);
  if (p.indexOf('/health') >= 0) return Promise.resolve(resp({ bootstrapped: true, schema_version: '023' }, 200));
  if (p.indexOf('/api/v1/tasks') >= 0) return Promise.resolve(resp([], 200));
  if (p.indexOf('/api/v1/projects/') >= 0 || p.indexOf('/api/v1/projects') >= 0) {
    return Promise.resolve(resp([], 200));
  }
  return Promise.resolve(resp({ items: [] }, 200));
};
sandbox.window = sandbox; sandbox.globalThis = sandbox;
sandbox.getSelection = function () { return null; };
sandbox.confirm = function () { return true; }; sandbox.prompt = function () { return null; };
sandbox.navigator = {};
sandbox.__calls = [];
sandbox.idsInGroup = idsInGroup;
sandbox.countHumanActions = countHumanActions;
vm.createContext(sandbox);
var src = fs.readFileSync(appPath, 'utf8');
function idsInGroup(root, name) {
  var ids = [];
  root.children.forEach(function (sec) {
    if (!sec.dataset || sec.dataset.humanGroup !== name) return;
    sec.children.forEach(function (wrap) {
      if (String(wrap.className || '').indexOf('human-task') < 0) return;
      wrap.children.forEach(function (child) {
        var id = child.getAttribute ? child.getAttribute('data-task-id') : null;
        if (id) ids.push(id);
      });
    });
  });
  return ids;
}
function countHumanActions(root) {
  var n = 0;
  function walk(el) {
    if (!el || !el.children) return;
    el.children.forEach(function (child) {
      if (child.dataset && child.dataset.humanAction) n += 1;
      walk(child);
    });
  }
  root.children.forEach(function (sec) {
    sec.children.forEach(function (wrap) {
      if (String(wrap.className || '').indexOf('human-task') >= 0) walk(wrap);
    });
  });
  return n;
}
src += "\n;function lastPlanStatus() { var log = document.getElementById('chat-log'); var plan = null; log.children.forEach(function (c) { if (String(c.className || '').indexOf('action-plan') >= 0) plan = c; }); if (!plan) return ''; var pill = null; plan.children.forEach(function (c) { if (String(c.className || '').indexOf('action-plan-status') >= 0) pill = c; }); return pill ? String(pill.textContent || '') : ''; }";
src += "\n;globalThis.__RUN = (async function(){ var out = {};"
  + " out.demoNew = (function(){ fillWishDemo('new-feature'); return { value: document.getElementById('chat-input').value, focused: !!document.getElementById('chat-input')._focused }; })();"
  + " out.demoProgress = (function(){ fillWishDemo('progress'); return { value: document.getElementById('chat-input').value, focused: !!document.getElementById('chat-input')._focused }; })();"
  + " out.demoFix = (function(){ fillWishDemo('fix'); return { value: document.getElementById('chat-input').value, focused: !!document.getElementById('chat-input')._focused }; })();"
  + " state.view = 'workbench';"
  + " appendActionPlan({ classification: 'command', task: { id: 'T1', title: '登录页' } });"
  + " var log = document.getElementById('chat-log'); var plan = null; var go = null;"
  + " log.children.forEach(function (c) { if (String(c.className || '').indexOf('action-plan') >= 0) { plan = c; } });"
  + " if (plan) { plan.children.forEach(function (c) { if (c.dataset && c.dataset.action === 'go-board') { go = c; } }); }"
  + " out.hasPlan = !!plan;"
  + " out.planText = plan ? plan.children.map(function (c) { return String(c.textContent || ''); }).join('|') : '';"
  + " if (go) { go.dispatch('click', {}); }"
  + " out.planView = state.view;"
  + " state.tasks = ["
  + "  { id: 'A', title: 'A', lifecycle_status: 'test_passed' },"
  + "  { id: 'B', title: 'B', lifecycle_status: 'accepted' },"
  + "  { id: 'C', title: 'C', lifecycle_status: 'merged' },"
  + "  { id: 'D', title: 'D', lifecycle_status: 'ready' },"
  + "  { id: 'E', title: 'E', lifecycle_status: 'blocked' },"
  + "  { id: 'F', title: 'F', lifecycle_status: 'cancelled' } ];"
  + " out.state_test_passed = humanState(state.tasks[0]);"
  + " out.state_accepted = humanState(state.tasks[1]);"
  + " out.state_merged = humanState(state.tasks[2]);"
  + " out.state_ready = humanState(state.tasks[3]);"
  + " out.state_blocked = humanState(state.tasks[4]);"
  + " out.state_cancelled = humanState(state.tasks[5]);"
  + " renderHumanGroups();"
  + " var root = document.getElementById('human-task-groups');"
  + " out.groupNames = root.children.map(function (c) { return c.dataset.humanGroup; });"
  + " out.awaitingIds = idsInGroup(root, '等你验收');"
  + " out.doneIds = idsInGroup(root, '已完成');"
  + " out.readyIds = idsInGroup(root, '准备中');"
  + " out.blockedIds = idsInGroup(root, '卡住了');"
  + " out.cancelledIds = idsInGroup(root, '已取消');"
  + " out.actionButtons = countHumanActions(root);"
  + " state.notifications = [ { is_unread: true } ]; state.governancePendingTotal = 2;"
  + " aggregatePendingBell();"
  + " out.bellBefore = document.getElementById('pending-bell-count').textContent;"
  + " state.actor = { id: 'AG1', name: 'X', actor_type: 'developer' };"
  + " logout();"
  + " out.bellAfter = document.getElementById('pending-bell-count').textContent;"
  + " out.bellAfterHidden = document.getElementById('pending-bell-count').classList.contains('hidden');"
  + " out.notificationsAfter = (state.notifications || []).length;"
  + " state.notifications = []; state.governancePendingTotal = 4; aggregatePendingBell();"
  + " out.switchBefore = document.getElementById('pending-bell-count').textContent;"
  + " document.getElementById('project-select').value = 'P2';"
  + " switchProject();"
  + " out.switchAfter = document.getElementById('pending-bell-count').textContent;"
  + " out.switchAfterHidden = document.getElementById('pending-bell-count').classList.contains('hidden');"
  + " out.switchTotal = state.governancePendingTotal;"
  + " appendActionPlan({ classification: 'command', task: { id: 'T2', title: '草稿任务', lifecycle_status: 'draft' } });"
  + " out.planDraftStatus = lastPlanStatus();"
  + " appendActionPlan({ classification: 'command', task: { id: 'T3', title: '跑着的任务', lifecycle_status: 'running' } });"
  + " out.planRunningStatus = lastPlanStatus();"
  + " state.tasks = [ { id: 'R', title: 'R', lifecycle_status: 'ready' } ];"
  + " renderHumanGroups();"
  + " var root2 = document.getElementById('human-task-groups'); var patchBtn = null;"
  + " function findPatch(el) { if (!el || !el.children) return; el.children.forEach(function (c) { if (c.dataset && c.dataset.humanAction === 'patch') patchBtn = c; findPatch(c); }); }"
  + " root2.children.forEach(function (sec) { findPatch(sec); });"
  + " if (patchBtn) patchBtn.dispatch('click', {});"
  + " var proDetail = document.querySelector('.pro-detail');"
  + " out.patchOpen = !!(proDetail && proDetail.open);"
  + " out.patchFocused = !!document.getElementById('patch-title')._focused;"
  + " return out; })();";
try {
  vm.runInContext(src, sandbox, { filename: 'app.js' });
  sandbox.__RUN.then(function (out) {
    process.stdout.write(JSON.stringify({ ok: true, out: out }));
  }, function (e) {
    process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }));
  });
} catch (e) {
  process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }));
}
"""


class GuiS2BehaviorTest(E2EBase):
    """GUI-S2：真实 Node 运行 app.js 验证许愿台与人话进度墙行为。"""

    def test_wish_demo_buttons_fill_and_focus(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s2"})
        self.assertIn("新功能", out["demoNew"]["value"], "「新功能」示范应填入自然语言")
        self.assertTrue(out["demoNew"]["focused"], "示范愿望点击后应聚焦输入框")
        self.assertIn("做到哪一步", out["demoProgress"]["value"], "「进度」示范应填入自然语言")
        self.assertTrue(out["demoProgress"]["focused"], "示范愿望点击后应聚焦输入框")
        self.assertIn("修一个问题", out["demoFix"]["value"], "「修问题」示范应填入自然语言")
        self.assertTrue(out["demoFix"]["focused"], "示范愿望点击后应聚焦输入框")

    def test_action_plan_card_rendered_with_board_shortcut(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s2"})
        self.assertTrue(out["hasPlan"], "意图提交后应在对话流渲染《行动计划卡》")
        self.assertIn("行动计划", out["planText"], "行动计划卡须有白话标题")
        self.assertIn("去进度墙查看", out["planText"], "行动计划卡须有「去进度墙查看」")
        self.assertEqual(out["planView"], "console", "「去进度墙查看」须跳到进度墙")

    def test_unaccepted_never_marked_done(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s2"})
        self.assertEqual(out["state_accepted"], "已完成", "只有 accepted 才算已完成")
        for key in ("state_test_passed", "state_merged"):
            self.assertEqual(out[key], "等你验收",
                             f"{key} 机器已跑完但未验收，必须归「等你验收」")
            self.assertNotEqual(out[key], "已完成", f"{key} 绝不能标「已完成」")
        self.assertEqual(out["state_ready"], "准备中")
        self.assertEqual(out["state_blocked"], "卡住了")
        self.assertEqual(out["state_cancelled"], "已取消")

    def test_human_groups_render_five_states_and_actions(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s2"})
        for name in _HUMAN_STATES:
            self.assertIn(name, out["groupNames"], f"缺少人话分组: {name}")
        self.assertEqual(out["awaitingIds"], ["A", "C"],
                         "test_passed/merged 应归「等你验收」")
        self.assertEqual(out["doneIds"], ["B"], "accepted 应归「已完成」")
        self.assertEqual(out["readyIds"], ["D"])
        self.assertEqual(out["blockedIds"], ["E"])
        self.assertEqual(out["cancelledIds"], ["F"])
        self.assertGreaterEqual(out["actionButtons"], 18,
                                "每张任务卡须提供 3 个快捷动作（6 卡≥18）")

    def test_action_plan_status_follows_human_state(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s2"})
        self.assertEqual(out["planDraftStatus"], "准备中",
                         "新建任务尚非运行态，行动计划卡不得写死「正在做」")
        self.assertEqual(out["planRunningStatus"], "正在做",
                         "运行中任务应显示进行中态")

    def test_patch_action_opens_professional_details(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s2"})
        self.assertTrue(out["patchOpen"], "点「改需求」后 .pro-detail 必须展开")
        self.assertTrue(out["patchFocused"], "展开后焦点应落在 #patch-title")

    def test_bell_cleared_on_logout_and_switch_project(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s2"})
        self.assertEqual(out["bellBefore"], "3", "初始角标应为待办 2 + 未读 1")
        self.assertEqual(out["bellAfter"], "0", "退出登录须清零铃铛角标")
        self.assertTrue(out["bellAfterHidden"], "退出登录后角标应隐藏")
        self.assertEqual(out["notificationsAfter"], 0, "退出登录须清空通知")
        self.assertEqual(out["switchBefore"], "4", "切换前角标应为待办 4")
        self.assertEqual(out["switchAfter"], "0", "切换项目须清零铃铛角标")
        self.assertTrue(out["switchAfterHidden"], "切换项目后角标应隐藏")
        self.assertEqual(out["switchTotal"], 0, "切换项目须把待办总数归零")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
