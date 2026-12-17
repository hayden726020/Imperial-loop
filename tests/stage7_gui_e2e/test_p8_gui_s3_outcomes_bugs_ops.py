"""GUI-S3 自明性重构第三片验收：验成果/报问题/团队/算力/Agent/设置六页自明化。

严格 TDD 先红后绿：本文件先于实现落地并预期红灯，实现后转绿。

覆盖本片原子目标：

- **验成果**：白话变更摘要与风险横幅 + 三个主按钮（确认满意/打回重做/退回上一版）+
  「从成果一键报问题」预填；机器状态、diff、发布/回滚/交接链收进「技术证据与版本链」
  ``<details>``。**红线**：非 ``accepted`` 绝不标「已完成 / 已交付」。
- **报问题**：两格白话提单（哪块出问题了 / 发生了什么）；复测一键「好了，关闭」
  「还有问题，重开」；修复任务 ID、40 位 Commit、目标环境、证据引用、64 位 SHA-256
  收进「专业复测凭据」``<details>``。受限测试员全栈隔离 100% 保持。
- **团队频道**：白话引导、@ 提及与附件折叠、频道管理折叠、铃铛联动；严禁「团队群聊」。
- **算力与 Worker**：顶部通俗卡片（节点忙闲/排队/额度），Token 未知标注「待统计/未知」；
  JSON 硬上限与账号池收进「专业配置」``<details>``，账号池零凭据回显。
- **Agent 与知识**：人话卡片与正式/草稿技能标签；四层架构、知识版本、Skill 状态收进
  「专业架构与版本详情」``<details>``。
- **设置与安全**：白话引导、待办「超时不自动批准」、schema 体检、脱敏审计、导出二次确认
  与 403 硬阻断全部保留。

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

_OUTCOME_ACTION_LABELS = ("确认满意", "打回重做", "退回上一版", "从成果一键报问题")
_BUG_ONECLICK_LABELS = ("好了，关闭", "还有问题，重开")
_FROZEN_GOVERNANCE_TESTIDS = (
    "risk-banner", "hard-block-banner", "confirm-dialog", "todo-center",
    "governance-health", "audit-log", "global-search", "diagnostics-export",
)


class GuiS3StaticContractTest(unittest.TestCase):
    """GUI-S3 静态契约：六页人话层、渐进折叠与冻结标记。"""

    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.html = INDEX_HTML.read_text(encoding="utf-8")
        cls.css = STYLES_CSS.read_text(encoding="utf-8")
        cls.js = APP_JS.read_text(encoding="utf-8")

    def _details_bounds(self, marker: str) -> tuple[int, int]:
        opener = re.search(r"<(details|div)\b[^>]*" + re.escape(marker) + r"[^>]*>", self.html)
        self.assertIsNotNone(opener, f"缺少容器抽屉标记 {marker}")
        tag_name = opener.group(1)
        tag = re.compile(r"<" + tag_name + r"\b|</" + tag_name + r">")
        depth, pos = 1, opener.end()
        while depth:
            found = tag.search(self.html, pos)
            self.assertIsNotNone(found, f"{marker} 抽屉未闭合")
            depth += -1 if found.group(0).startswith("</") else 1
            pos = found.end()
        return opener.start(), found.start()

    def _assert_inside(self, marker: str, needles: tuple[str, ...]) -> None:
        start, end = self._details_bounds(marker)
        for needle in needles:
            at = self.html.index(needle)
            self.assertTrue(start < at < end, f"{needle} 必须在 {marker} 抽屉内")

    def _assert_outside(self, marker: str, needles: tuple[str, ...]) -> None:
        start, end = self._details_bounds(marker)
        for needle in needles:
            at = self.html.index(needle)
            self.assertFalse(start < at < end, f"{needle} 必须在 {marker} 抽屉外")

    def test_outcome_plain_actions_and_evidence_drawer(self) -> None:
        for label in _OUTCOME_ACTION_LABELS:
            self.assertIn(label, self.js, f"成果页缺少主按钮：{label}")
        self.assertIn('data-testid="outcome-human-state"', self.html)
        self._assert_outside(
            'data-testid="outcome-evidence-detail"',
            ('data-testid="delivery-summary"', 'data-testid="outcome-risk-plain"'),
        )
        self._assert_inside(
            'data-testid="outcome-evidence-detail"',
            ('data-testid="machine-status-badge"', 'data-testid="delivery-stats"',
             'data-testid="release-history"', 'data-testid="recovery-chain"'),
        )
        for dom_id in ("outcome-rollback-form", "outcome-rollback-build",
                       "outcome-rollback-env", "outcome-rollback-reason",
                       "outcome-rollback-ref"):
            self.assertIn(f'id="{dom_id}"', self.html, f"退回上一版缺少 {dom_id}")
        self.assertIn('data-testid="outcome-rollback-detail"', self.html)

    def test_bug_two_field_report_and_retest_drawer(self) -> None:
        self.assertIn("哪块出问题了", self.html)
        self.assertIn("发生了什么", self.html)
        form = re.search(r'<form[^>]*id="bug-report-form"[^>]*>(.*?)</form>', self.html, re.S)
        self.assertIsNotNone(form, "缺少 #bug-report-form")
        for dom_id in ("bug-report-module", "bug-report-symptom", "bug-report-env"):
            self.assertIn(f'id="{dom_id}"', form.group(1), f"提单表单缺少 {dom_id}")
        env = re.search(r'<input[^>]*id="bug-report-env"[^>]*>', form.group(1))
        self.assertIsNotNone(env, "缺少 #bug-report-env")
        self.assertNotIn("required", env.group(0),
                         "两格提单不得被隐藏的环境 required 拦截")
        self.assertIn('id="bug-report-source-hint"', form.group(1),
                      "成果一键报问题需要来源提示位")
        self._assert_inside(
            'data-testid="bug-retest-pro-detail"',
            ('id="bug-retest-fix-task"', 'id="bug-retest-sha"',
             'id="bug-retest-env"', 'id="bug-retest-evidence"',
             'id="bug-retest-evidence-sha"'),
        )
        for label in _BUG_ONECLICK_LABELS:
            self.assertIn(label, self.js, f"复测缺少一键操作：{label}")
        for dom_id in ("bug-oneclick-close", "bug-oneclick-reopen"):
            self.assertIn(f'id="{dom_id}"', self.html)

    def test_team_plain_and_collapsed_manage(self) -> None:
        self._assert_inside(
            'data-testid="team-extras"',
            ('id="team-mention-picker"', 'id="team-attachment-picker"'),
        )
        self._assert_inside(
            'data-testid="team-manage-detail"', ('id="team-new-channel"',))
        self.assertIn('id="team-plain-guide"', self.html)
        for banned in ("data-view=\"chat\"", 'id="chat-feed"'):
            self.assertNotIn(banned, self.html, f"命中冻结禁用标记 {banned}")

    def test_resources_plain_cards_and_pro_config(self) -> None:
        self.assertIn('data-testid="resources-health-cards"', self.html)
        self._assert_inside(
            'data-testid="worker-pro-config"',
            ('id="worker-limits"', 'id="worker-owner"'),
        )
        self.assertIn("待统计", self.js, "Token 未知必须标注待统计/未知")
        self.assertIn('id="resources-plain-guide"', self.html)

    def test_agent_plain_cards_and_pro_detail(self) -> None:
        self.assertIn('data-testid="agent-human-cards"', self.html)
        self._assert_inside(
            'data-testid="agent-pro-detail"',
            ('id="agent-detail"', 'id="knowledge-list"',
             'id="skill-board"', 'id="skill-status"'),
        )
        self.assertIn("正式技能", self.js)
        self.assertIn("草稿技能", self.js)

    def test_governance_plain_guide_and_single_live(self) -> None:
        self.assertIn('id="governance-human-guide"', self.html)
        block = self.html[self.html.index('<div id="view-governance"'):]
        self.assertEqual(block.count('aria-live="polite"'), 1,
                         "设置页必须保持单一 polite 摘要区")
        self.assertNotIn('aria-live="assertive"', block)
        for name in _FROZEN_GOVERNANCE_TESTIDS:
            marker = f'data-testid="{name}"'
            self.assertEqual(block.count(marker), 1, f"冻结 testid 必须恰一次: {name}")
        self.assertIn("超时不自动批准", self.js)

    def test_no_duplicate_ids_testids_no_external_links(self) -> None:
        ids = re.findall(r'\bid="([^"]+)"', self.html)
        testids = re.findall(r'data-testid="([^"]+)"', self.html)
        self.assertEqual(len(ids), len(set(ids)), "index.html 存在重复 id")
        self.assertEqual(len(testids), len(set(testids)), "index.html 存在重复 testid")
        for bad in ("http://", "https://"):
            self.assertNotIn(bad, self.html, f"index.html 出现外链 {bad}")
            self.assertNotIn(bad, self.css, f"styles.css 出现外链 {bad}")

    def test_styles_present(self) -> None:
        for selector in (".outcome-plain", ".outcome-actions", ".bug-oneclick",
                         ".resources-health-cards", ".agent-human-cards",
                         ".human-skill-pill", ".governance-human-guide"):
            self.assertIn(selector, self.css, f"styles.css 缺少样式: {selector}")


# --------------------------------------------------------------------------- #
# 真实 Node 运行 app.js：六页宣话行为、红线与折叠交互
# --------------------------------------------------------------------------- #
_NODE_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const appPath = process.argv[2];
var els = {};
function makeEl() {
  var self = {}; var attrs = {}; var cls = new Set(); var handlers = {};
  self.dataset = {}; self.style = {}; self.children = []; self._className = '';
  self.textContent = ''; self.value = ''; self.disabled = false; self.hidden = false;
  self.open = false; self.tabIndex = 0; self._focused = false;
  self.selectedOptions = [];
  self.scrollTop = 0; self.scrollHeight = 0; self.checked = false;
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
  self.setAttribute = function (k, v) { attrs[k] = String(v);
    if (k.indexOf('data-') === 0) {
      var key = k.slice(5).replace(/-([a-z])/g, function (m, c) { return c.toUpperCase(); });
      self.dataset[key] = String(v);
    }
  };
  self.removeAttribute = function (k) { delete attrs[k]; };
  self.getAttribute = function (k) { return (k in attrs ? attrs[k] : null); };
  self.appendChild = function (c) { self.children.push(c); return c; };
  self.removeChild = function (c) { var i = self.children.indexOf(c);
    if (i >= 0) { self.children.splice(i, 1); } return c; };
  self.addEventListener = function (ev, fn) { (handlers[ev] = handlers[ev] || []).push(fn); };
  self.dispatch = function (ev, arg) { (handlers[ev] || []).forEach(function (fn) { fn(arg || {}); }); };
  self.focus = function () { self._focused = true; };
  self.scrollIntoView = function () {};
  self.querySelector = function (sel) { return findClass(self, sel); };
  self.querySelectorAll = function () { return []; };
  return self;
}
function findClass(root, sel) {
  if (!sel || sel.charAt(0) !== '.') return null;
  var name = sel.slice(1);
  var stack = [root]; var found = null;
  while (stack.length && !found) {
    var cur = stack.shift();
    (cur.children || []).forEach(function (c) {
      if (String(c.className || '').split(' ').indexOf(name) >= 0) { found = c; }
      stack.push(c);
    });
  }
  return found;
}
function getEl(id) {
  if (!els[id]) { els[id] = makeEl(); }
  return els[id];
}
var NAV = [];
[["workbench","workbench"],["console","tasks"],["outcomes","outcomes"],["bugs","bugs"],
 ["team","team"],["workers","resources"],["agent-knowledge","agent-knowledge"],
 ["governance","governance"]].forEach(function (pair) {
  var el = makeEl(); el.dataset.view = pair[0]; el.dataset.nav = pair[1]; NAV.push(el);
});
function storage() { var m = {}; return {
  getItem: function (k) { return (k in m ? m[k] : null); },
  setItem: function (k, v) { m[k] = String(v); }, removeItem: function (k) { delete m[k]; } }; }
var sectionInputs = [];
["health","tasks","events","audit","watchdog","budgets"].forEach(function (name) {
  var el = makeEl(); el.dataset.section = name; el.value = name; el.checked = true;
  sectionInputs.push(el);
});
var kindInputs = [];
["task","bug"].forEach(function (name) {
  var el = makeEl(); el.dataset.kind = name; el.value = name; el.checked = true;
  kindInputs.push(el);
});
function resp(body, status) { return { ok: status >= 200 && status < 300, status: status,
  json: function () { return Promise.resolve(body); }, blob: function () { return Promise.resolve(null); } }; }
var sandbox = {
  console: console, JSON: JSON, Object: Object, Array: Array, Map: Map, Set: Set,
  String: String, Number: Number, Boolean: Boolean, Math: Math, Date: Date,
  Promise: Promise, Error: Error, URLSearchParams: URLSearchParams, Blob: Blob,
  setTimeout: setTimeout, clearTimeout: clearTimeout,
  document: {
    getElementById: getEl,
    querySelector: function (sel) {
      var s = String(sel);
      if (s.indexOf('pro-detail') >= 0 && s.indexOf('bug') >= 0) return getEl('bug-retest-pro-detail');
      if (s.indexOf('outcome-rollback-detail') >= 0) return getEl('outcome-rollback-detail');
      if (s.indexOf('pro-detail') >= 0) return getEl('pro-detail');
      return null;
    },
    querySelectorAll: function (sel) {
      if (sel === '.nav-tab') return NAV;
      if (sel === 'input[data-section]') return sectionInputs;
      if (sel === 'input[data-kind]') return kindInputs;
      return [];
    },
    createElement: function () { return makeEl(); },
    documentElement: { dataset: {} }, body: makeEl(), activeElement: makeEl(),
    addEventListener: function () {},
  },
  localStorage: storage(), sessionStorage: storage(),
};
sandbox.fetch = function (path, opts) {
  var p = String(path);
  if (opts && String(opts.method || '').toUpperCase() === 'POST'
      && p.indexOf('/bug-reports') >= 0 && opts.body) {
    sandbox.__bugPayload = JSON.parse(String(opts.body));
  }
  if (p.indexOf('/health') >= 0) return Promise.resolve(resp({ bootstrapped: true, schema_version: '023' }, 200));
  if (p.indexOf('/api/v1/tasks') >= 0) return Promise.resolve(resp([], 200));
  return Promise.resolve(resp({ items: [] }, 200));
};
sandbox.window = sandbox; sandbox.globalThis = sandbox;
sandbox.confirm = function () { return true; }; sandbox.prompt = function () { return null; };
sandbox.navigator = {};
sandbox.URL = { createObjectURL: function () { return 'blob:x'; },
  revokeObjectURL: function () {} };
sandbox.getSelection = function () { return null; };
sandbox.textOf = textOf;
sandbox.findAction = findAction;
sandbox.findSkillRow = findSkillRow;
sandbox.findTestid = findTestid;
sandbox.insideSubtree = insideSubtree;
vm.createContext(sandbox);
var src = fs.readFileSync(appPath, 'utf8');
function textOf(root) {
  var out = [];
  function walk(el) { if (!el) return; out.push(String(el.textContent || ''));
    (el.children || []).forEach(walk); }
  walk(root);
  return out.join('|');
}
function findAction(root, name) {
  var found = null;
  function walk(el) { (el.children || []).forEach(function (c) {
    if (c.dataset && c.dataset.outcomeAction === name) found = c;
    walk(c); }); }
  walk(root);
  return found;
}
function findSkillRow(root, id) {
  var found = null;
  function walk(el) { (el.children || []).forEach(function (c) {
    if (c.dataset && c.dataset.skillOfficial !== undefined
        && textOf(c).indexOf(id) >= 0) found = c;
    walk(c); }); }
  walk(root);
  return found;
}
function insideSubtree(root, node) {
  var hit = false;
  function walk(el) { if (el === node) { hit = true; return; }
    (el.children || []).forEach(walk); }
  walk(root);
  return hit;
}
function findTestid(root, name) {
  if (root.dataset && root.dataset.testid === name) return root;
  for (var i = 0; i < (root.children || []).length; i += 1) {
    var hit = findTestid(root.children[i], name);
    if (hit) return hit;
  }
  return null;
}
src += "\n;globalThis.__RUN = (async function(){ var out = {};"
  + " out.statePassed = humanOutcomeState({ review: { acceptance_reviews: [{ verdict: 'passed' }] } });"
  + " out.stateAccepted = humanOutcomeState({ accepted: true });"
  + " out.stateLifecycle = humanOutcomeState({ lifecycle_status: 'accepted' });"
  + " out.stateAwait = humanOutcomeState({ lifecycle_status: 'awaiting_acceptance' });"
  + " renderOutcomes({ items: [{ delivery_id: 'DELIV-A', task_id: 'T-A',"
  + "   plain_summary: '本次交付改了两个文件。', diff_stat: { changed_files: 2, diff_summary: '2 files changed' },"
  + "   machine_status_badge: '2 个文件变更 · 自动检查 1/1 通过 · 合并门禁 待评估',"
  + "   try_entry: { delivery_id: 'DELIV-A', head_sha: 'abc' },"
  + "   risk_plain_warning: ['权威合并门禁未通过：ci'],"
  + "   evidence_refs: [{ kind: 'delivery', ref: 'DELIV-A' }],"
  + "   release_history: { builds: [{ build_id: 'BUILD-A' }], approvals: [], deployments: [], rollbacks: [], active_releases: [] },"
  + "   recovery_chain: { lease_handoffs: [], session_handoff_packets: [], release_rollbacks: [] } }] });"
  + " var card = document.getElementById('outcome-list').children[0];"
  + " out.outcomeText = textOf(card);"
  + " var drawer = findTestid(card, 'outcome-evidence-detail');"
  + " var summaryNode = findTestid(card, 'delivery-summary');"
  + " var riskNode = findTestid(card, 'outcome-risk-plain');"
  + " var badgeNode = findTestid(card, 'machine-status-badge');"
  + " out.summaryText = textOf(summaryNode || card);"
  + " out.riskText = textOf(riskNode || card);"
  + " out.summaryOutsideDrawer = !!drawer && !!summaryNode && !insideSubtree(drawer, summaryNode);"
  + " out.riskOutsideDrawer = !!drawer && !!riskNode && !insideSubtree(drawer, riskNode);"
  + " out.badgeInsideDrawer = !!drawer && !!badgeNode && insideSubtree(drawer, badgeNode);"
  + " out.hasActions = !!(findAction(card, 'accept') && findAction(card, 'reject') && findAction(card, 'rollback') && findAction(card, 'report'));"
  + " state.projectId = 'PRJ-A';"
  + " var reportBtn = findAction(card, 'report'); if (reportBtn) reportBtn.dispatch('click', {});"
  + " out.viewAfterReport = state.view;"
  + " out.symptomPrefill = document.getElementById('bug-report-symptom').value;"
  + " out.modulePrefill = document.getElementById('bug-report-module').value;"
  + " out.sourceHintShown = !document.getElementById('bug-report-source-hint').classList.contains('hidden');"
  + " out.symptomFocused = !!document.getElementById('bug-report-symptom')._focused;"
  + " state.view = 'outcomes';"
  + " var rbEl = document.getElementById('outcome-rollback-detail'); rbEl.hidden = true; rbEl.classList.add('hidden');"
  + " var rollbackBtn = findAction(card, 'rollback'); if (rollbackBtn) rollbackBtn.dispatch('click', {});"
  + " out.rollbackOpen = !!rbEl.open;"
  + " out.rollbackHidden = !!rbEl.hidden || rbEl.classList.contains('hidden');"
  + " out.rollbackBuild = document.getElementById('outcome-rollback-build').value;"
  + " state.activeBugCaseId = 'CASE-A';"
  + " out.oneClickClose = bugOneClick('close');"
  + " out.oneClickOpen = !!document.getElementById('bug-retest-pro-detail').open;"
  + " out.oneClickShaFocused = !!document.getElementById('bug-retest-evidence-sha')._focused;"
  + " out.oneClickFixFocused = !!document.getElementById('bug-retest-fix-task')._focused;"
  + " document.getElementById('bug-report-module').value = '登录页';"
  + " document.getElementById('bug-report-symptom').value = '点登录按钮没有反应';"
  + " document.getElementById('bug-report-env').value = '';"
  + " state.isStale = false; state.staleReason = ''; state.projectId = 'PRJ-A';"
  + " out.bugReportReturn = await submitBugReport({ preventDefault() {} });"
  + " out.bugTargetEnv = globalThis.__bugPayload ? globalThis.__bugPayload.target_env : '';"
  + " out.bugModule = globalThis.__bugPayload ? globalThis.__bugPayload.module_key : '';"
  + " renderResourcesCenter({ nodes: [{ node_id: 'NODE-1', online: true, lifecycle_state: 'online', share_paused: false, metrics: {}, slots: {} }], queue: [{ queue_id: 'Q-1', status: 'waiting', waiting_reason: 'none', candidates: [] }], accounts: [{ account_id: 'ACC-1', account_key: 'acct-1', status: 'active', credential_present: false, quota: { usage_units: 1200 } }] }, { session_budget: { sessions: [{ session_id: 'SES-UNK', source: 'unknown', value: null, conservative_hold: 9000 }] }, task_budget: { pools: [], reservations: [], ledger_event_count: 0 }, account_quota: { accounts: [{ account_key: 'acct-1', source: 'unknown', value: null, daily_limit_units: null, monthly_limit_units: null }] } });"
  + " out.healthCardsText = textOf(document.getElementById('resources-health-cards'));"
  + " out.tokenText = textOf(document.getElementById('resources-token-board'));"
  + " out.accountsText = textOf(document.getElementById('resources-accounts'));"
  + " renderAgentKnowledge({ profiles: [{ profile_id: 'PROF-1', display_name: '研发小助手', role_kind: 'developer_agent', instances: [{ instance_id: 'AI-1', online: true, lifecycle_status: 'active', sessions: [] }] }], knowledge: { entries: [{ entry_id: 'KN-1', title: '架构决策', current_version_no: 2, status: 'active' }], invalidated_count: 0 }, skills: [{ skill_id: 'SKL-1', name: '草稿技能甲', status: 'draft', is_official: false }, { skill_id: 'SKL-2', name: '正式技能乙', status: 'active', is_official: true }], official_count: 1, non_official_count: 1 });"
  + " out.humanCardsText = textOf(document.getElementById('agent-human-cards'));"
  + " var skillBox = document.getElementById('skill-board'); out.skillText = textOf(skillBox);"
  + " var row1 = findSkillRow(skillBox, 'SKL-1'); var row2 = findSkillRow(skillBox, 'SKL-2');"
  + " out.skill1Official = row1 && row1.dataset ? row1.dataset.skillOfficial : '';"
  + " out.skill2Official = row2 && row2.dataset ? row2.dataset.skillOfficial : '';"
  + " out.restrictedHidden = applyGuiCapabilities(['bug-center', 'bug-detail', 'bug-retest']);"
  + " state.view = 'bugs'; switchView('outcomes'); out.restrictedView = state.view;"
  + " applyGuiCapabilities([]);"
  + " renderGovernanceTodo({ items: [{ kind: 'acceptance', title: '待验收任务', status: 'waiting', is_overdue: false }], counts: { acceptance: 1 }, total: 1, limit: 50, offset: 0, restricted_scope: false });"
  + " out.todoText = textOf(document.getElementById('todo-center'));"
  + " out.hardBlock403 = governanceHardBlocked({ status: 403, code: 'forbidden' });"
  + " state.projectId = 'PRJ-A';"
  + " out.exportConfirm = await requestDiagnosticsExport();"
  + " out.confirmShown = !document.getElementById('governance-confirm-dialog').classList.contains('hidden');"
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


class GuiS3BehaviorTest(E2EBase):
    """GUI-S3：真实 Node 运行 app.js 验证六页自明化行为与安全红线。"""

    def test_outcome_never_marks_unaccepted_done(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s3"})
        self.assertEqual(out["stateAccepted"], "已完成",
                         "只有 accepted 才可标已完成")
        self.assertEqual(out["stateLifecycle"], "已完成")
        for key in ("statePassed", "stateAwait"):
            self.assertEqual(out[key], "等你验收",
                             f"{key} 未验收必须归「等你验收」")
            self.assertNotEqual(out[key], "已完成", f"{key} 绝不能标已完成")
        self.assertIn("等你验收", out["outcomeText"])
        self.assertNotIn("已交付", out["outcomeText"])

    def test_outcome_summary_and_risk_outside_machine_badge_inside(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s3"})
        self.assertTrue(out["summaryOutsideDrawer"],
                        "白话摘要必须在技术证据抽屉外直接可见")
        self.assertIn("本次交付改了两个文件", out["summaryText"])
        self.assertTrue(out["riskOutsideDrawer"],
                        "条目风险提示必须在技术证据抽屉外直接可见")
        self.assertIn("权威合并门禁未通过", out["riskText"])
        self.assertTrue(out["badgeInsideDrawer"],
                        "机器状态徽标必须收进技术证据抽屉")

    def test_bug_two_field_report_defaults_staging_env(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s3"})
        self.assertTrue(out["bugReportReturn"], "只填模块与症状也必须能提交")
        self.assertEqual(out["bugModule"], "登录页")
        self.assertEqual(out["bugTargetEnv"], "staging",
                         "环境留空时提交载荷必须默认 staging")

    def test_outcome_actions_report_prefill_and_rollback_drawer(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s3"})
        self.assertTrue(out["hasActions"], "成果卡须有四个主按钮")
        self.assertEqual(out["viewAfterReport"], "tasks", "一键报问题须跳到任务与交付的报问题区")
        self.assertIn("DELIV-A", out["symptomPrefill"], "症状须预填来源成果")
        self.assertTrue(out["modulePrefill"], "模块须预填来源标记")
        self.assertTrue(out["sourceHintShown"], "须显示来源提示")
        self.assertTrue(out["symptomFocused"], "跳转后须聚焦症状输入")
        self.assertTrue(out["rollbackOpen"], "退回上一版须展开抽屉")
        self.assertFalse(out["rollbackHidden"], "退回上一版须同步清除 hidden 与 .hidden 真实可见")
        self.assertEqual(out["rollbackBuild"], "BUILD-A", "须预填目标构建")

    def test_bug_oneclick_requires_proof_and_opens_drawer(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s3"})
        self.assertFalse(out["oneClickClose"], "缺专业凭据时不得提交一键关闭")
        self.assertTrue(out["oneClickOpen"], "缺凭据须自动展开专业复测凭据")
        self.assertTrue(out["oneClickShaFocused"] or out["oneClickFixFocused"],
                        "须聚焦首个缺失的专业凭据输入")

    def test_token_unknown_not_zero_and_no_credential_echo(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s3"})
        self.assertIn("待统计", out["healthCardsText"])
        self.assertNotIn("0 tokens", out["tokenText"])
        self.assertNotIn("credential_ref", out["accountsText"])
        self.assertNotIn("credential_ref", out["healthCardsText"])
        self.assertIn("未回显", out["accountsText"])

    def test_agent_human_cards_and_official_skill_split(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s3"})
        self.assertIn("研发小助手", out["humanCardsText"])
        self.assertIn("草稿技能", out["skillText"])
        self.assertIn("正式技能", out["skillText"])
        self.assertIn("未发布", out["skillText"])
        self.assertEqual(out["skill1Official"], "false")
        self.assertEqual(out["skill2Official"], "true")

    def test_restricted_tester_isolation_preserved(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s3"})
        self.assertEqual(len(out["restrictedHidden"]), 7,
                         "受限测试员须隐藏 7 个无关导航")
        self.assertEqual(out["restrictedView"], "bugs",
                         "受限测试员不得切出 bugs")

    def test_governance_timeout_and_export_confirmation(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s3"})
        self.assertIn("超时不自动批准", out["todoText"])
        self.assertTrue(out["hardBlock403"], "403 必须识别为硬阻断")
        self.assertEqual(out["exportConfirm"], "confirm_required",
                         "导出必须先二次确认")
        self.assertTrue(out["confirmShown"], "须真实弹出确认对话框")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
