"""GUI-S1 自明性重构首片验收：极简顶栏 + 分层左侧导航 + 空库《欢迎开启》引导卡 + 温和状态灯。

严格 TDD 先红后绿：本文件先于实现落地并预期红灯，实现后转绿。

覆盖本片四项原子目标（对标群目标 GUI-S1）：

- **顶栏极简化**：项目切换器 + 顶部全局搜索快捷框（``data-testid="topbar-search"``）
  + 聚合待办/通知的「等你拍板」铃铛（``data-testid="pending-bell"``）+ 温和状态灯
  （``#health-state``）+ 深浅色切换仍在。
- **左侧分层导航**：主区 4 项（许愿台/进度墙/验成果/报问题）+ 默认折叠的「更多与管理」
  4 项（团队频道/算力与 Worker/Agent 与知识/设置与安全），**完整保留 8 个冻结
  ``data-testid`` 与 ``data-nav`` 属性**，受限测试员（仅 ``bugs``）权限收敛逻辑不变。
- **空库《欢迎开启》一键引导卡**：``/health`` 返回 ``bootstrapped=false`` 时在主区域
  显示引导卡（填称呼 + 首个项目名，一键 bootstrap→登录→建首个项目→进许愿台；
  一次性 Token 放安全复制条不阻断主路径），同时保留 ``#login-form`` /
  ``#bootstrap-button`` / ``#project-form`` / ``#bootstrap-name`` 兼容老账号。
- **温和状态灯**：``#health-state`` 默认显示大白话（``首次使用 · 点此开启`` / ``运行正常``），
  ``schema`` 收进 ``title`` 与 ``data-schema`` 属性，不直接甩在小白首屏。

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

# 8 个冻结导航 data-testid（缺一不可，全片只允许保留这 8 个且各 1 个）
_FROZEN_NAV_TESTIDS = (
    "nav-workbench", "nav-tasks", "nav-resources", "nav-team",
    "nav-bugs", "nav-outcomes", "nav-agent-knowledge", "nav-governance",
)
_FROZEN_NAV_DATA_NAVS = (
    "workbench", "tasks", "resources", "team",
    "bugs", "outcomes", "agent-knowledge", "governance",
)
# 主区 4 项与「更多与管理」4 项的自明性中文标签
_PRIMARY_LABELS = ("许愿台", "进度墙", "验成果", "报问题")
_MORE_LABELS = ("团队频道", "算力与 Worker", "Agent 与知识", "设置与安全")
# 老账号兼容：这些既有 DOM id 必须保留
_LEGACY_IDS = (
    "login-form", "bootstrap-button", "bootstrap-name", "project-form",
    "project-select", "refresh-projects", "health-state", "session-state",
    "theme-toggle", "global-search-query",
)


class GuiS1ShellStaticContractTest(unittest.TestCase):
    """GUI-S1 静态契约：``index.html`` / ``styles.css`` 结构与自明性标签。"""

    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.html = INDEX_HTML.read_text(encoding="utf-8")
        cls.css = STYLES_CSS.read_text(encoding="utf-8")

    # ---- 冻结基线不回退 -------------------------------------------------- #
    def test_gui_s1_preserves_eight_frozen_nav_testids(self) -> None:
        for testid in _FROZEN_NAV_TESTIDS:
            self.assertIn(f'data-testid="{testid}"', self.html, f"缺少冻结导航 {testid}")
        self.assertEqual(
            sum(1 for n in _FROZEN_NAV_TESTIDS if f'data-testid="{n}"' in self.html), 8)
        for nav in _FROZEN_NAV_DATA_NAVS:
            self.assertIn(f'data-nav="{nav}"', self.html, f"缺少 data-nav={nav}")
        # 8 个 nav-* testid 各恰 1 个，不得重复
        all_nav = re.findall(r'data-testid="(nav-[a-z-]+)"', self.html)
        self.assertEqual(sorted(all_nav), sorted(_FROZEN_NAV_TESTIDS),
                         f"nav-* testid 集合应为冻结 8 项，实际 {sorted(all_nav)}")

    def test_gui_s1_legacy_entry_ids_retained(self) -> None:
        for dom_id in _LEGACY_IDS:
            self.assertIn(f'id="{dom_id}"', self.html, f"老账号兼容 DOM id 缺失: {dom_id}")

    # ---- 目标 1：顶栏极简 ------------------------------------------------- #
    def test_gui_s1_topbar_simplified_elements(self) -> None:
        self.assertIn('data-testid="topbar-search"', self.html, "缺少顶部全局搜索快捷框")
        self.assertIn('id="topbar-search-input"', self.html, "缺少顶部搜索输入框")
        self.assertIn('data-testid="pending-bell"', self.html, "缺少「等你拍板」铃铛")
        self.assertIn('id="pending-bell-count"', self.html, "缺少铃铛待办角标")

    # ---- 目标 2：左侧分层导航 -------------------------------------------- #
    def test_gui_s1_layered_sidebar_nav(self) -> None:
        self.assertIn('class="side-nav"', self.html, "缺少左侧分层导航容器 .side-nav")
        for label in _PRIMARY_LABELS:
            self.assertIn(label, self.html, f"主区导航缺自明标签: {label}")
        self.assertIn("更多与管理", self.html, "缺少折叠「更多与管理」分组")
        self.assertIn('data-testid="side-nav-more"', self.html, "缺少「更多与管理」折叠控件")
        for label in _MORE_LABELS:
            self.assertIn(label, self.html, f"折叠区导航缺自明标签: {label}")

    # ---- 目标 3：空库《欢迎开启》引导卡 ---------------------------------- #
    def test_gui_s1_onboarding_card_present(self) -> None:
        self.assertIn('data-testid="onboarding-card"', self.html, "缺少《欢迎开启》引导卡")
        for dom_id in ("onboarding-name", "onboarding-project", "onboarding-start"):
            self.assertIn(f'id="{dom_id}"', self.html, f"引导卡缺少 {dom_id}")
        self.assertIn('id="onboarding-token-wrap"', self.html, "缺少引导卡一次性 Token 安全条")
        self.assertIn('id="onboarding-token"', self.html, "缺少引导卡 Token 展示位")

    # ---- 目标 4：温和状态灯（schema 收进 title/data-schema） -------------- #
    def test_gui_s1_status_light_hides_raw_schema_on_first_screen(self) -> None:
        match = re.search(r'<span[^>]*id="health-state"[^>]*>', self.html)
        self.assertIsNotNone(match, "缺少 #health-state 状态灯元素")
        tag = match.group(0)
        self.assertIn("data-schema", tag, "状态灯须带 data-schema 属性收纳技术版本")
        self.assertIn("title=", tag, "状态灯须带 title 悬停暴露技术版本")
        # 首屏可见文案不得直接甩出 "schema 023"
        self.assertNotIn("schema 023", self.html,
                         "首屏不得直接显示原始 schema 版本串")
        self.assertIn("首次使用", self.html, "状态灯须支持大白话文案「首次使用」")

    # ---- 配套样式 -------------------------------------------------------- #
    def test_gui_s1_supporting_styles_present(self) -> None:
        for selector in (".side-nav", ".topbar-search", ".onboarding-card"):
            self.assertIn(selector, self.css, f"styles.css 缺少样式: {selector}")
        # 保留既有冻结令牌与断点，不回退
        for token in ("#C4A052", "#202428", "#F7F7F5", "#E7E8E6", "#D6B36A", "#171A1D", "#8D918F"):
            self.assertIn(token, self.css, f"缺少 Imperial Minimal 冻结令牌 {token}")
        for bp in ("1180px", "900px", "560px"):
            self.assertIn(f"@media (max-width: {bp})", self.css, f"缺少断点 {bp}")


# --------------------------------------------------------------------------- #
# 真实 Node 运行 app.js：状态灯大白话、引导卡显隐、搜索跳转、受限导航收敛
# --------------------------------------------------------------------------- #
_NODE_HARNESS = r"""
const fs = require('fs'); const vm = require('vm');
const appPath = process.argv[2];
function makeEl() {
  var self = {}; var attrs = {}; var cls = new Set();
  self.dataset = {}; self.style = {}; self.children = [];
  self.textContent = ''; self.value = ''; self.disabled = false; self.hidden = true;
  self.tabIndex = 0; self._focused = false;
  self.classList = {
    add: function (c) { cls.add(c); }, remove: function (c) { cls.delete(c); },
    contains: function (c) { return cls.has(c); },
    toggle: function (c, f) { if (f === undefined) { cls.has(c) ? cls.delete(c) : cls.add(c); }
      else if (f) { cls.add(c); } else { cls.delete(c); } },
  };
  self.setAttribute = function (k, v) { attrs[k] = String(v); };
  self.removeAttribute = function (k) { delete attrs[k]; };
  self.getAttribute = function (k) { return (k in attrs ? attrs[k] : null); };
  self.appendChild = function () {}; self.removeChild = function () {};
  self.addEventListener = function () {};
  self.focus = function () { self._focused = true; };
  self.querySelector = function () { return makeEl(); };
  self.querySelectorAll = function () { return []; };
  return self;
}
const els = {};
const getEl = function (id) { if (!els[id]) { els[id] = makeEl(); } return els[id]; };
var NAV = [];
[["workbench","workbench"],["console","tasks"],["outcomes","outcomes"],["bugs","bugs"],
 ["team","team"],["workers","resources"],["agent-knowledge","agent-knowledge"],
 ["governance","governance"]].forEach(function (pair) {
  var el = makeEl(); el.dataset.view = pair[0]; el.dataset.nav = pair[1]; el.hidden = false;
  NAV.push(el);
});
function storage() { var m = {}; return {
  getItem: function (k) { return (k in m ? m[k] : null); },
  setItem: function (k, v) { m[k] = String(v); }, removeItem: function (k) { delete m[k]; } }; }
var localStorage = storage(); var sessionStorage = storage();
var document = {
  getElementById: getEl, querySelector: function () { return null; },
  querySelectorAll: function (sel) { if (sel === ".nav-tab") { return NAV; } return []; },
  createElement: function () { return makeEl(); },
  documentElement: { dataset: {} }, body: makeEl(), activeElement: makeEl(),
  addEventListener: function () {},
};
var sandbox = {
  console: console, JSON: JSON, Object: Object, Array: Array, Map: Map, Set: Set,
  String: String, Number: Number, Boolean: Boolean, Math: Math, Date: Date,
  Promise: Promise, Error: Error, document: document, localStorage: localStorage,
  sessionStorage: sessionStorage,
};
sandbox.fetch = function (path) {
  var body = (String(path).indexOf('/health') >= 0) ? (sandbox.__HEALTH || {})
    : { items: [] };
  return Promise.resolve({ ok: true, status: 200,
    json: function () { return Promise.resolve(body); } });
};
sandbox.window = sandbox; sandbox.globalThis = sandbox;
sandbox.getSelection = function () { return null; };
sandbox.confirm = function () { return true; }; sandbox.prompt = function () { return null; };
sandbox.navigator = {};
vm.createContext(sandbox);
var src = fs.readFileSync(appPath, 'utf8');
src += "\n;globalThis.__OUTP = (async function(){"
  + " var out = {};"
  + " globalThis.__HEALTH = { bootstrapped:false, schema_version:'023_phase7_gui_observability' };"
  + " await refreshHealth();"
  + " var hs = document.getElementById('health-state');"
  + " out.notBoot = { text: hs.textContent, title: hs.getAttribute('title'),"
  + "   schema: hs.getAttribute('data-schema'),"
  + "   onboardingHidden: document.getElementById('onboarding-card').classList.contains('hidden') };"
  + " globalThis.__HEALTH = { bootstrapped:true, schema_version:'023_phase7_gui_observability' };"
  + " await refreshHealth();"
  + " out.boot = { text: hs.textContent, schema: hs.getAttribute('data-schema'),"
  + "   onboardingHidden: document.getElementById('onboarding-card').classList.contains('hidden') };"
  + " state.actor = { name:'X', actor_type:'supreme_governor' }; state.restrictedTester = false;"
  + " jumpToGlobalSearch('登录');"
  + " out.search = { view: state.view,"
  + "   value: document.getElementById('global-search-query').value,"
  + "   focused: !!document.getElementById('global-search-query')._focused };"
  + " state.actor = null;"
  + " applyGuiCapabilities(['bug-read']);"
  + " var tabs = document.querySelectorAll('.nav-tab'); var byNav = {};"
  + " for (var i = 0; i < tabs.length; i++) { byNav[tabs[i].dataset.nav] = tabs[i]; }"
  + " out.restricted = { restrictedTester: state.restrictedTester,"
  + "   bugsHidden: byNav['bugs'].classList.contains('hidden'),"
  + "   workbenchHidden: byNav['workbench'].classList.contains('hidden') };"
  + " return out; })();";
try {
  vm.runInContext(src, sandbox, { filename: 'app.js' });
  sandbox.__OUTP.then(function (out) {
    process.stdout.write(JSON.stringify({ ok: true, out: out }));
  }, function (e) {
    process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }));
  });
} catch (e) {
  process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }));
}
"""


class GuiS1ShellBehaviorTest(E2EBase):
    """GUI-S1：真实 Node 运行 ``app.js`` 验证四项自明性行为。"""

    def test_gui_s1_status_onboarding_search_and_restricted_nav(self) -> None:
        out = self.run_node_harness(_NODE_HARNESS, {"op": "gui-s1"})

        not_boot = out["notBoot"]
        self.assertIn("首次使用", not_boot["text"], "空库状态灯应显示「首次使用 · 点此开启」")
        self.assertIn("点此开启", not_boot["text"], "空库状态灯应提示点此开启")
        self.assertNotIn("schema 023", not_boot["text"], "状态灯可见文案不得直接甩出 schema 版本")
        self.assertEqual(not_boot["schema"], "023_phase7_gui_observability",
                         "状态灯 data-schema 属性须收纳技术版本")
        self.assertIn("023_phase7_gui_observability", not_boot["title"] or "",
                      "状态灯 title 悬停须暴露技术版本")
        self.assertFalse(not_boot["onboardingHidden"],
                         "空库（bootstrapped=false）应显示《欢迎开启》引导卡")

        boot = out["boot"]
        self.assertEqual(boot["text"], "运行正常", "已初始化后状态灯应显示「运行正常」")
        self.assertEqual(boot["schema"], "023_phase7_gui_observability",
                         "已初始化后 data-schema 仍须保留技术版本")
        self.assertTrue(boot["onboardingHidden"],
                        "已初始化（bootstrapped=true）应隐藏《欢迎开启》引导卡")

        search = out["search"]
        self.assertEqual(search["view"], "governance", "顶栏搜索应跳转到治理与健康（全局搜索）视图")
        self.assertEqual(search["value"], "登录", "顶栏搜索词应带入全局搜索框")
        self.assertTrue(search["focused"], "跳转后应聚焦全局搜索输入框")

        restricted = out["restricted"]
        self.assertTrue(restricted["restrictedTester"], "受限测试员须进入受限态")
        self.assertFalse(restricted["bugsHidden"], "受限测试员须保留「报问题」（bugs）入口")
        self.assertTrue(restricted["workbenchHidden"], "受限测试员须隐藏「许愿台」（workbench）入口")


# --------------------------------------------------------------------------- #
# R2 返工静态契约（grok 审查 P1/P2 点名项）
# --------------------------------------------------------------------------- #
class GuiS1ReworkStaticContractTest(unittest.TestCase):
    """R2 返工静态契约：铃铛提示、状态灯可点、引导卡登录/关闭入口、密钥复制条位置。"""

    maxDiff = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.html = INDEX_HTML.read_text(encoding="utf-8")
        cls.js = APP_JS.read_text(encoding="utf-8")

    def test_pending_bell_hints_no_auto_approve(self) -> None:
        match = re.search(r'<button[^>]*id="pending-bell"[^>]*>', self.html)
        self.assertIsNotNone(match, "缺少 #pending-bell 铃铛")
        self.assertIn("超时不自动批准", match.group(0),
                      "「等你拍板」铃铛须提示「超时不自动批准」")

    def test_status_light_is_clickable(self) -> None:
        match = re.search(r'<span[^>]*id="health-state"[^>]*>', self.html)
        self.assertIsNotNone(match, "缺少 #health-state 状态灯")
        tag = match.group(0)
        self.assertIn('role="button"', tag, "状态灯须可点击（role=button）")
        self.assertIn("tabindex=", tag, "状态灯须键盘可达（tabindex）")

    def test_onboarding_has_existing_login_and_close(self) -> None:
        self.assertIn('id="onboarding-login-existing"', self.html,
                      "引导卡须提供「用已有密钥登录」入口")
        self.assertIn('id="onboarding-close"', self.html, "引导卡须可关闭")

    def test_onboarding_project_name_optional_hint(self) -> None:
        self.assertIn("可留空", self.html,
                      "首个项目名须说明可留空（将跳过建项，稍后新建）")

    def test_bootstrap_token_wrap_outside_onboarding_card(self) -> None:
        card_start = self.html.index('id="onboarding-card"')
        card_end = self.html.index("</section>", card_start)
        self.assertNotIn("bootstrap-token-wrap", self.html[card_start:card_end],
                         "密钥复制条 #bootstrap-token-wrap 必须在引导卡之外（卡片收起后仍可见）")
        self.assertIn('id="bootstrap-token-wrap"', self.html)

    def test_status_and_bell_bound_in_app_js(self) -> None:
        self.assertIn("pendingBell", self.js, "app.js 缺少铃铛接线")
        self.assertIn("openDecisionInbox", self.js, "app.js 铃铛须跳待办中心")
        self.assertIn("openOnboardingFromStatus", self.js,
                      "app.js 状态灯须接线打开引导卡")
        self.assertIn("超时不自动批准", self.html,
                      "铃铛/待办须出现「超时不自动批准」提示")


# --------------------------------------------------------------------------- #
# R2 返工真实 Node 行为：一键引导密钥可见性、登录失败不放行、铃铛聚合、状态灯点击
# --------------------------------------------------------------------------- #
_NODE_REWORK = r"""
const fs = require('fs'); const vm = require('vm');
const appPath = process.argv[2];
const scenario = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
function makeEl() {
  var self = {}; var attrs = {}; var cls = new Set(); var handlers = {};
  self.dataset = {}; self.style = {}; self.children = [];
  self.textContent = ''; self.value = ''; self.disabled = false; self.hidden = true;
  self.tabIndex = 0; self._focused = false;
  Object.defineProperty(self, 'firstChild', { get: function () {
    return self.children.length ? self.children[0] : null; } });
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
  self.querySelector = function () { return makeEl(); };
  self.querySelectorAll = function () { return []; };
  return self;
}
var INIT_HIDDEN = { 'onboarding-card': true, 'bootstrap-token-wrap': true, 'onboarding-token-wrap': true };
var els = {};
function getEl(id) {
  if (!els[id]) { var el = makeEl(); if (INIT_HIDDEN[id]) { el.classList.add('hidden'); } els[id] = el; }
  return els[id];
}
var NAV = [];
[["workbench","workbench"],["console","tasks"],["outcomes","outcomes"],["bugs","bugs"],
 ["team","team"],["workers","resources"],["agent-knowledge","agent-knowledge"],
 ["governance","governance"]].forEach(function (pair) {
  var el = makeEl(); el.dataset.view = pair[0]; el.dataset.nav = pair[1]; el.hidden = false;
  NAV.push(el);
});
function storage() { var m = {}; return {
  getItem: function (k) { return (k in m ? m[k] : null); },
  setItem: function (k, v) { m[k] = String(v); }, removeItem: function (k) { delete m[k]; } }; }
var localStorage = storage(); var sessionStorage = storage();
var calls = [];
var document = {
  getElementById: getEl, querySelector: function () { return null; },
  querySelectorAll: function (sel) { if (sel === ".nav-tab") { return NAV; } return []; },
  createElement: function () { return makeEl(); },
  documentElement: { dataset: {} }, body: makeEl(), activeElement: makeEl(),
  addEventListener: function () {},
};
function resp(body, status) { return { ok: status >= 200 && status < 300, status: status,
  json: function () { return Promise.resolve(body); } }; }
var sandbox = {
  console: console, JSON: JSON, Object: Object, Array: Array, Map: Map, Set: Set,
  String: String, Number: Number, Boolean: Boolean, Math: Math, Date: Date,
  Promise: Promise, Error: Error, document: document, localStorage: localStorage,
  sessionStorage: sessionStorage,
};
sandbox.fetch = function (path, opts) {
  var p = String(path); var method = (opts && opts.method) || 'GET';
  calls.push({ path: p, method: method });
  if (p.indexOf('/health') >= 0) return Promise.resolve(resp(sandbox.__HEALTH || {}, 200));
  if (p.indexOf('/api/v1/auth/bootstrap') >= 0) return Promise.resolve(resp({ token: scenario.token || 'TOK-1' }, 200));
  if (p.indexOf('/api/v1/auth/me') >= 0) {
    if (scenario.meStatus && scenario.meStatus !== 200) {
      return Promise.resolve(resp({ error: { code: 'unauthorized', message: 'no session' } }, scenario.meStatus));
    }
    return Promise.resolve(resp(scenario.me || {}, 200));
  }
  if (p.indexOf('/api/v1/projects') >= 0 && method === 'POST') {
    return Promise.resolve(resp({ id: 'PRJ-1', name: 'X' }, 200));
  }
  if (p.indexOf('/api/v1/projects') >= 0) return Promise.resolve(resp([], 200));
  return Promise.resolve(resp({ items: [] }, 200));
};
sandbox.window = sandbox; sandbox.globalThis = sandbox;
sandbox.getSelection = function () { return null; };
sandbox.confirm = function () { return true; }; sandbox.prompt = function () { return null; };
sandbox.navigator = {};
sandbox.__OP = scenario.op; sandbox.__CALLS = calls;
vm.createContext(sandbox);
var src = fs.readFileSync(appPath, 'utf8');
function callsBy(m, frag) { return calls.filter(function (c) {
  return c.method === m && c.path.indexOf(frag) >= 0; }).length; }
sandbox.__callsBy = callsBy;
src += "\n;globalThis.__RUN = (async function(){ var out = {}; var op = __OP;"
  + " function cb(m, f){ return __callsBy(m, f); }"
  + " if (op === 'onboarding_success' || op === 'onboarding_login_fail' || op === 'onboarding_login_fail_no_project') {"
  + "   state.token = ''; state.actor = null; state.view = 'workbench'; state.restrictedTester = false;"
  + "   document.getElementById('onboarding-name').value = '主理人';"
  + "   document.getElementById('onboarding-project').value = (op === 'onboarding_login_fail_no_project') ? '' : '我的应用';"
  + "   document.getElementById('onboarding-card').classList.remove('hidden');"
  + "   await startOnboarding();"
  + "   out.actor = !!state.actor;"
  + "   out.view = state.view;"
  + "   out.bootstrapWrapHidden = document.getElementById('bootstrap-token-wrap').classList.contains('hidden');"
  + "   out.bootstrapToken = document.getElementById('bootstrap-token').textContent;"
  + "   out.onboardingCardHidden = document.getElementById('onboarding-card').classList.contains('hidden');"
  + "   out.projectPostCount = cb('POST', '/api/v1/projects');"
  + " } else if (op === 'pending_bell') {"
  + "   state.actor = { name: 'X', actor_type: 'developer' }; state.restrictedTester = false; state.projectId = 'P1';"
  + "   state.notifications = [ { notification_id: 'n1', is_unread: true, seq_id: 1 },"
  + "     { notification_id: 'n2', is_unread: false, seq_id: 2 } ];"
  + "   renderGovernanceTodo({ total: 3, offset: 0, limit: 50, items: ["
  + "     { kind: 'approval', title: 'a', object_id: 'o1' },"
  + "     { kind: 'approval', title: 'b', object_id: 'o2' },"
  + "     { kind: 'approval', title: 'c', object_id: 'o3' } ] });"
  + "   out.badge = document.getElementById('pending-bell-count').textContent;"
  + "   out.badgeHidden = document.getElementById('pending-bell-count').classList.contains('hidden');"
  + "   state.view = 'workbench'; openDecisionInbox(); out.view = state.view;"
  + " } else if (op === 'status_light_click') {"
  + "   state.actor = null; state.restrictedTester = false;"
  + "   document.getElementById('onboarding-card').classList.add('hidden');"
  + "   openOnboardingFromStatus();"
  + "   out.cardHidden = document.getElementById('onboarding-card').classList.contains('hidden');"
  + "   out.focused = !!document.getElementById('onboarding-name')._focused;"
  + " } else if (op === 'onboarding_existing_login') {"
  + "   state.actor = null; state.restrictedTester = false;"
  + "   document.getElementById('onboarding-card').classList.remove('hidden');"
  + "   focusExistingLogin();"
  + "   out.tokenFocused = !!document.getElementById('token-input')._focused;"
  + "   out.cardHidden = document.getElementById('onboarding-card').classList.contains('hidden');"
  + " }"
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


class GuiS1ReworkBehaviorTest(E2EBase):
    """R2 返工真实 Node 行为：密钥可见性、登录失败不放行、铃铛聚合、状态灯/登录入口。"""

    def test_onboarding_success_keeps_token_visible_outside_card(self) -> None:
        out = self.run_node_harness(_NODE_REWORK, {"op": "onboarding_success", "token": "TOK-SUCCESS"})
        self.assertTrue(out["actor"], "一键引导成功后应已登录")
        self.assertEqual(out["view"], "workbench", "一键引导成功后应进入许愿台")
        self.assertTrue(out["onboardingCardHidden"], "一键引导成功后引导卡应收起")
        self.assertFalse(out["bootstrapWrapHidden"],
                         "一键引导成功后密钥复制条须可见（卡片外）")
        self.assertEqual(out["bootstrapToken"], "TOK-SUCCESS",
                         "可见密钥复制条须持有一次性 Token")
        self.assertEqual(out["projectPostCount"], 1, "填了项目名应建 1 个项目")

    def test_onboarding_login_failure_keeps_token_and_does_not_enter(self) -> None:
        out = self.run_node_harness(
            _NODE_REWORK, {"op": "onboarding_login_fail", "token": "TOK-401", "meStatus": 401})
        self.assertFalse(out["actor"], "登录失败后不应残留登录态")
        self.assertFalse(out["onboardingCardHidden"],
                         "登录失败时引导卡不应收起（用户仍未登录）")
        self.assertFalse(out["bootstrapWrapHidden"],
                         "登录失败时密钥复制条仍须可见")
        self.assertEqual(out["bootstrapToken"], "TOK-401",
                         "登录失败时可见复制条仍须持有 Token")
        self.assertEqual(out["projectPostCount"], 0,
                         "登录失败后不得继续建项")

    def test_onboarding_login_failure_no_project_stays_on_card(self) -> None:
        out = self.run_node_harness(
            _NODE_REWORK,
            {"op": "onboarding_login_fail_no_project", "token": "TOK-401B", "meStatus": 401})
        self.assertFalse(out["actor"], "登录失败后不应残留登录态")
        self.assertFalse(out["onboardingCardHidden"],
                         "登录失败且未填项目时引导卡仍须显示，不得放行进许愿台")
        self.assertEqual(out["bootstrapToken"], "TOK-401B",
                         "登录失败时可见复制条仍须持有 Token")
        self.assertEqual(out["projectPostCount"], 0, "未填项目不应建项")

    def test_pending_bell_aggregates_todo_and_unread_and_opens_inbox(self) -> None:
        out = self.run_node_harness(_NODE_REWORK, {"op": "pending_bell"})
        self.assertEqual(out["badge"], "4", "铃铛角标须聚合 3 条待办 + 1 条未读通知")
        self.assertFalse(out["badgeHidden"], "角标非零时须显示")
        self.assertEqual(out["view"], "governance", "点击铃铛须跳转到待办中心所在治理视图")

    def test_status_light_click_opens_onboarding(self) -> None:
        out = self.run_node_harness(_NODE_REWORK, {"op": "status_light_click"})
        self.assertFalse(out["cardHidden"], "点击状态灯（未登录）须打开引导卡")
        self.assertTrue(out["focused"], "打开引导卡后须聚焦称呼输入框")

    def test_onboarding_existing_login_focuses_token_input(self) -> None:
        out = self.run_node_harness(_NODE_REWORK, {"op": "onboarding_existing_login"})
        self.assertTrue(out["tokenFocused"], "「用已有密钥登录」须把焦点送到 Token 登录框")
        self.assertTrue(out["cardHidden"], "「用已有密钥登录」须收起引导卡露出登录框")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
