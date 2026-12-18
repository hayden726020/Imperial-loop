/*
 * R2-B1 系统控制台详情抽屉与三视图运行时行为校验。
 * 单文件 vm 载入 control_plane/web/app.js 真实执行：
 *   - 算力与配额 / Agent 与知识 详情抽屉取自 state 已加载的真实数据，绝不回退写死数组；
 *   - Token 详情按 实际 / 估算 / 待统计 分列，未知不记 0；
 *   - 账号池详情严格零凭据回显；
 *   - 节点与队列、知识库、Skill、Agent 真实字段渲染，无 [object Object]/undefined/NaN 泄漏；
 *   - 三抽屉互斥；Escape / 切项目 / 登出自动关闭并归还焦点。
 * R2-B1 返工（第 2–7 项红灯）追加：
 *   - 受限测试员打开控制台抽屉被拒、切主导航/切 Tab/openDrawer/openNewDrawer 自动关闭并清 key；
 *   - 只读 loader + loadConsole 受限零请求、在途切项目 ctx 守卫；
 *   - 节点管控 pause/drain 受限与空 nodeId 守卫、按 pid:nodeId 幂等槽失败保留/重试复用/2xx 清槽、logout 清槽；
 *   - 工程交付 Tab 走 loadOutcomes、IHTasksCenter 暴露 loadOutcomes；
 *   - #workers-summary 摘要对齐、clearCrossContextState 完整清零、负载未知不记 0、控制台抽屉热刷新。
 * 输出一行 JSON：{ ok: true, results: { ... } }，全部布尔须为 true。
 */
const fs = require("fs");
const vm = require("vm");
const path = require("path");
const appPath = process.argv[2];
const src = fs.readFileSync(appPath, "utf8");
const dir = path.dirname(path.resolve(appPath));
const consoleSrc = fs.readFileSync(path.join(dir, "console.js"), "utf8");
const tasksSource = fs.readFileSync(path.join(dir, "tasks_center.js"), "utf8");

function classListOf(el) {
  return {
    add(...n) { n.forEach((x) => { if (!el._classes.includes(x)) el._classes.push(x); }); },
    remove(...n) { el._classes = el._classes.filter((x) => !n.includes(x)); },
    contains(x) { return el._classes.includes(x); },
    toggle(x, force) {
      const has = el._classes.includes(x);
      const want = force === undefined ? !has : Boolean(force);
      if (want && !has) el._classes.push(x);
      if (!want && has) el._classes = el._classes.filter((i) => i !== x);
      return want;
    }
  };
}
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase(); this.id = ""; this.children = [];
    this.parentNode = null; this._classes = []; this.className = ""; this.textContent = "";
    this.attributes = {}; this.dataset = {}; this.hidden = false; this.disabled = false;
    this.listeners = {}; this.value = ""; this.classList = classListOf(this);
  }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  removeChild(c) { this.children = this.children.filter((i) => i !== c); return c; }
  get firstChild() { return this.children.length ? this.children[0] : null; }
  setAttribute(n, v) {
    const t = String(v); this.attributes[n] = t;
    if (n === "data-testid") this.testid = t;
    if (n === "disabled") this.disabled = true;
    if (n === "hidden") this.hidden = true;
    if (n.startsWith("data-")) {
      const camel = n.slice(5).replace(/-([a-z])/g, (m, ch) => ch.toUpperCase());
      this.dataset[camel] = t;
    }
  }
  getAttribute(n) { return Object.prototype.hasOwnProperty.call(this.attributes, n) ? this.attributes[n] : null; }
  removeAttribute(n) { delete this.attributes[n]; }
  addEventListener(t, h) { (this.listeners[t] = this.listeners[t] || []).push(h); }
  dispatch(t, e) { (this.listeners[t] || []).forEach((h) => h(e)); }
  focus() { sandbox.__focus = this.id; }
  querySelectorAll() { return []; }
  querySelector() { return null; }
}
const registry = {};
function element(id) { if (!registry[id]) { const c = new El("div"); c.id = id; registry[id] = c; } return registry[id]; }
const sessionStore = new Map(); const localStore = new Map();
const runtime = { response: null, calls: 0, gate: null, urls: [] };
const documentStub = {
  getElementById: element, createElement: (t) => new El(t), addEventListener() {},
  documentElement: new El("html"), body: new El("body"), activeElement: null,
  querySelector() { return null; }, querySelectorAll() { return []; }
};
const windowStub = { crypto: { randomUUID: () => "req-" + Math.random().toString(16).slice(2) },
  confirm: () => true, prompt: () => "", setTimeout, clearTimeout };
const sandbox = {
  document: documentStub, window: windowStub,
  sessionStorage: { get length() { return sessionStore.size; },
    key: (i) => { const ks = Array.from(sessionStore.keys()); return i < ks.length ? ks[i] : null; },
    getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
    setItem: (k, v) => sessionStore.set(k, String(v)), removeItem: (k) => sessionStore.delete(k) },
  localStorage: { getItem: (k) => (localStore.has(k) ? localStore.get(k) : null),
    setItem: (k, v) => localStore.set(k, String(v)), removeItem: (k) => localStore.delete(k) },
  fetch: async (url) => {
    runtime.calls += 1;
    runtime.urls.push(url);
    if (runtime.gate) { await runtime.gate; }
    if (runtime.response) return runtime.response;
    return { ok: true, status: 200, json: async () => ({}) };
  },
  URLSearchParams, console, setTimeout, clearTimeout, Math, Date, JSON, Map, Set, Promise,
  Uint8Array, Uint32Array, DataView
};
sandbox.globalThis = sandbox;
let activateTaskTabCalls = [];
sandbox.activateTasksTab = (tab) => { activateTaskTabCalls.push(tab); };
const wrapped = src + "\n;globalThis.__app = { state, openConsoleDrawer, closeConsoleDrawer, "
  + "renderConsoleDrawerBody, handleShortcut, switchProject, switchView, logout, "
  + "renderResourcesCenter, renderAgentKnowledge, renderTokenBoard, mergeAgentKnowledge, "
  + "tokenMetricLabel, loadOutcomes, loadResourcesCenter, loadAgentKnowledge, loadConsole, "
  + "pauseNodeShare, drainNode, clearCrossContextState, renderConsoleSummary, openDrawer, openNewDrawer, bind, "
  + "setBlockError, reportBugFromOutcome, submitOutcomeRollback };\n";
vm.runInNewContext(wrapped, sandbox, { filename: "app.js" });
vm.runInNewContext(consoleSrc, sandbox, { filename: "console.js" });
const app = sandbox.__app;

function textOf(el) {
  let out = (el && el.textContent) || "";
  (el && el.children ? el.children : []).forEach((c) => { out += " " + textOf(c); });
  return out;
}
function drawerText() { return textOf(element("cd-body")); }

const out = {};
async function run() {
  // A. Token 详情：实际 / 估算 / 待统计 分列，未知不记 0
  app.state.projectId = "PRJ-A";
  app.state.tokenBoard = { session_budget: { sessions: [
    { session_id: "SES-ACT", source: "actual", value: 300, conservative_hold: 300 },
    { session_id: "SES-EST", source: "estimated", value: null, conservative_hold: 4200 },
    { session_id: "SES-UNK", source: "unknown", value: null, conservative_hold: 9000 }
  ] }, account_quota: { accounts: [] } };
  app.openConsoleDrawer("token");
  const tt = drawerText();
  out.token_actual = tt.indexOf("实际") >= 0;
  out.token_estimated = tt.indexOf("估算") >= 0;
  out.token_unknown = tt.indexOf("待统计（未知）") >= 0;
  out.token_actual_value = tt.indexOf("300") >= 0;
  out.token_no_zero_for_unknown = tt.indexOf("计量 0") < 0;
  out.token_no_leak = !/undefined|\[object Object\]|NaN/.test(tt);

  // B. 账号池零凭据：即使数据带敏感字段也不得回显
  app.state.resources = { nodes: [], queue: [], accounts: [
    { account_id: "ACC-1", account_key: "acct-1", status: "active", credential_present: true,
      token: "SECRET-TOKEN", secret: "SECRET-VAL", api_key: "KEY-VAL",
      password: "PW-VAL", cookie: "CK-VAL", quota: { usage_units: 1200 } } ] };
  app.openConsoleDrawer("accounts");
  const at = drawerText();
  out.accounts_key = at.indexOf("acct-1") >= 0 && at.indexOf("active") >= 0;
  out.accounts_credential_present = at.indexOf("已配置") >= 0;
  out.accounts_no_secret_values = ["SECRET-TOKEN", "SECRET-VAL", "KEY-VAL", "PW-VAL", "CK-VAL"]
    .every((s) => at.indexOf(s) < 0);
  out.accounts_no_secret_field_names = !/token|secret|api_key|password|cookie/i.test(at);

  // C. 节点与队列详情
  app.state.resources = { nodes: [
    { node_id: "NODE-1", online: true, lifecycle_state: "online",
      metrics: { cpu_percent: 12.5, memory_mb: 900 }, instances: [{ instance_id: "I1", online: true }] },
    { node_id: "NODE-2", online: false, lifecycle_state: "offline", metrics: {}, instances: [] } ],
    queue: [{ queue_id: "Q-1", status: "waiting", waiting_reason: "no_matching_capability", candidates: ["NODE-1"] }],
    accounts: [] };
  app.openConsoleDrawer("nodes");
  const nt = drawerText();
  out.nodes_online = nt.indexOf("NODE-1") >= 0 && nt.indexOf("在线") >= 0;
  out.nodes_offline = nt.indexOf("NODE-2") >= 0 && nt.indexOf("离线") >= 0;
  out.nodes_metrics = nt.indexOf("CPU 12.5%") >= 0 && nt.indexOf("内存 900 MB") >= 0;
  out.nodes_queue = nt.indexOf("Q-1") >= 0 && nt.indexOf("no_matching_capability") >= 0;

  // D. 知识库 / Skill / Agent 详情
  app.state.agentRegistry = {
    profiles: [{ profile_id: "PROF-1", display_name: "研发一号",
      duty: { role_kind: "developer_agent" },
      instances: [{ instance_id: "AI-1", online: true, lifecycle_status: "running" }] }],
    knowledge: { entries: [
      { entry_id: "KN-1", title: "架构决策", status: "active", current_version_no: 3, invalidated: false },
      { entry_id: "KN-2", knowledge_key: "legacy/rule", status: "deprecated", current_version_no: 1, invalidated: true }
    ], invalidated_count: 1 },
    skills: [
      { skill_id: "SKL-1", name: "知识技能", status: "active", is_official: true, s1_s3: ["S1", "S2", "S3"] },
      { skill_id: "SKL-2", name: "草稿技能", status: "draft", is_official: false, s1_s3: [] }
    ], official_count: 1, non_official_count: 1 };
  app.openConsoleDrawer("knowledge");
  const kt = drawerText();
  out.knowledge_rendered = kt.indexOf("架构决策") >= 0 && kt.indexOf("legacy/rule") >= 0 && kt.indexOf("失效") >= 0;
  app.openConsoleDrawer("skill");
  const st = drawerText();
  out.skill_rendered = st.indexOf("未发布") >= 0 && st.indexOf("S1/S2/S3") >= 0 && st.indexOf("未审") >= 0;
  app.openConsoleDrawer("agent");
  const agt = drawerText();
  out.agent_rendered = agt.indexOf("研发一号") >= 0 && agt.indexOf("developer_agent") >= 0
    && agt.indexOf("在线实例 1/1") >= 0;

  // E. 三抽屉互斥：打开控制台抽屉必须关闭 detail/new
  element("detail-root").hidden = false;
  element("new-drawer").hidden = false;
  element("console-drawer").hidden = true;
  app.openConsoleDrawer("nodes");
  out.excl_detail_hidden = element("detail-root").hidden === true;
  out.excl_new_hidden = element("new-drawer").hidden === true;
  out.excl_console_open = element("console-drawer").hidden === false;

  // F. Escape 关闭并归还焦点
  const focusSrc = element("focus-src");
  documentStub.activeElement = focusSrc;
  app.openConsoleDrawer("nodes");
  out.esc_open = element("console-drawer").hidden === false;
  sandbox.__focus = "";
  app.handleShortcut({ key: "Escape", target: { tagName: "BUTTON" }, preventDefault() {} });
  out.esc_closed = element("console-drawer").hidden === true;
  out.esc_focus_restored = sandbox.__focus === "focus-src";
  documentStub.activeElement = null;

  // G. 切项目自动关闭
  app.state.projectId = "PRJ-A";
  element("console-drawer").hidden = true;
  app.openConsoleDrawer("nodes");
  out.switch_before_open = element("console-drawer").hidden === false;
  app.switchProject();
  out.switch_closed = element("console-drawer").hidden === true;

  // H. 登出自动关闭
  app.state.projectId = "PRJ-A";
  app.openConsoleDrawer("nodes");
  out.logout_before_open = element("console-drawer").hidden === false;
  app.logout();
  out.logout_closed = element("console-drawer").hidden === true;

  // I. 视图映射：非受限 outcomes→tasks、resources→console，受限直访被拒
  app.state.restrictedTester = false;
  app.state.projectId = "PRJ-A";
  app.switchView("outcomes");
  out.map_outcomes = app.state.view === "outcomes";
  app.switchView("resources");
  out.map_resources = app.state.view === "resources";
  app.switchView("agent-knowledge");
  out.map_agent = app.state.view === "agent-knowledge";
  app.state.restrictedTester = true;
  app.state.view = "bugs";
  app.switchView("outcomes");
  out.restricted_reject = app.state.view === "bugs";
  app.state.restrictedTester = false;

  // J. 三抽屉互斥与自动关闭（第 2 项）
  app.state.projectId = "PRJ-A";
  // J1. 受限测试员不得打开控制台抽屉
  app.state.restrictedTester = true;
  element("console-drawer").hidden = true;
  app.openConsoleDrawer("nodes");
  out.j_console_restricted = element("console-drawer").hidden === true;
  app.state.restrictedTester = false;
  // J2. 切主导航离开控制台自动关闭抽屉并清 key
  element("console-drawer").hidden = true;
  app.openConsoleDrawer("nodes");
  out.j_switchview_before = element("console-drawer").hidden === false;
  app.switchView("tasks");
  out.j_switchview_closes = element("console-drawer").hidden === true && app.state.consoleDrawerKey === "";
  // J3. openDrawer 关闭 console-drawer 并清 key
  app.state.projectId = "PRJ-A";
  app.openConsoleDrawer("nodes");
  app.openDrawer({ title: "任务" });
  out.j_opendrawer_closes = element("console-drawer").hidden === true && app.state.consoleDrawerKey === "";
  // J4. openNewDrawer 同理
  app.openConsoleDrawer("nodes");
  app.openNewDrawer();
  out.j_opennew_closes = element("console-drawer").hidden === true && app.state.consoleDrawerKey === "";

  // K. 工程交付 Tab 真实接线（第 3 项）
  out.k_tasks_exposes_outcomes = typeof sandbox.IHTasksCenter.loadOutcomes === "function";
  out.k_delivery_uses_outcomes = tasksSource.indexOf("loadOutcomes") >= 0;

  // L. 只读 loader + loadConsole 受限阻断与 ctx 守卫（第 4 项）
  await new Promise((resolve) => setTimeout(resolve, 0));
  app.state.restrictedTester = true;
  app.state.projectId = "PRJ-A";
  const beforeCalls = runtime.calls;
  const rOut = await app.loadOutcomes();
  const rRes = await app.loadResourcesCenter();
  const rAg = await app.loadAgentKnowledge();
  const rConsole = await app.loadConsole();
  out.l_loaders_restricted_zero_calls = runtime.calls === beforeCalls;
  out.l_loaders_restricted_null = rOut === null && rRes === null && rAg === null;
  out.l_loadconsole_restricted = rConsole === undefined;
  app.state.restrictedTester = false;
  // L2. 在途切项目：loadOutcomes 因 ctx stale 返回 null 且不渲染
  app.state.projectId = "PRJ-A";
  runtime.response = null;
  let releaseGate;
  runtime.gate = new Promise((res) => { releaseGate = res; });
  const pending = app.loadOutcomes();
  app.state.projectId = "PRJ-B";
  const resume = releaseGate; runtime.gate = null; resume();
  const ctxRes = await pending;
  out.l_loader_ctx_guard = ctxRes === null;
  app.state.projectId = "PRJ-A";

  // M. 节点管控守卫与按节点幂等槽（第 5 项）
  app.state.projectId = "PRJ-A";
  app.state.isStale = false; app.state.staleReason = "";
  runtime.gate = null; runtime.response = null;
  app.state.restrictedTester = true;
  out.m_pause_restricted = (await app.pauseNodeShare("NODE-X")) === false;
  app.state.restrictedTester = false;
  out.m_pause_empty_node = (await app.pauseNodeShare("")) === false;
  // M2. 失败保留槽、重试复用同 key、2xx 清槽
  sessionStore.clear();
  runtime.response = { ok: false, status: 403, json: async () => ({ error: { code: "forbidden", message: "no" } }) };
  await app.pauseNodeShare("NODE-X");
  const pauseKey = "imperial-node-pause-pending:PRJ-A:NODE-X";
  out.m_pause_fail_keeps_slot = sessionStore.has(pauseKey);
  const pauseSlot1 = sessionStore.get(pauseKey);
  await app.pauseNodeShare("NODE-X");
  out.m_pause_retry_same_key = !!pauseSlot1 && pauseSlot1 === sessionStore.get(pauseKey);
  runtime.response = { ok: true, status: 200, json: async () => ({}) };
  await app.pauseNodeShare("NODE-X");
  out.m_pause_success_clears_slot = !sessionStore.has(pauseKey);
  // M3. drain 同样按节点槽
  sessionStore.clear();
  runtime.response = { ok: false, status: 500, json: async () => ({ error: { code: "boom", message: "x" } }) };
  await app.drainNode("NODE-D");
  const drainKey = "imperial-node-drain-pending:PRJ-A:NODE-D";
  out.m_drain_fail_keeps_slot = sessionStore.has(drainKey);
  runtime.response = { ok: true, status: 200, json: async () => ({}) };
  await app.drainNode("NODE-D");
  out.m_drain_success_clears_slot = !sessionStore.has(drainKey);
  // M4. logout 清理 node 幂等槽
  sessionStore.clear();
  sessionStore.set("imperial-node-pause-pending:PRJ-A:NODE-X", "k1");
  sessionStore.set("imperial-node-drain-pending:PRJ-A:NODE-D", "k2");
  runtime.response = null;
  app.state.projectId = "PRJ-A";
  app.logout();
  out.m_logout_clears_node_slots = !sessionStore.has("imperial-node-pause-pending:PRJ-A:NODE-X")
    && !sessionStore.has("imperial-node-drain-pending:PRJ-A:NODE-D");

  // N. #workers-summary 对齐 + clearCrossContextState 完整清零（第 6 项）
  app.state.projectId = "PRJ-A";
  app.state.restrictedTester = false;
  app.renderResourcesCenter({ nodes: [], queue: [], accounts: [] },
    { session_budget: { sessions: [] },
      task_budget: { pools: [], envelopes: [], reservations: [], ledger_event_count: 0 },
      account_quota: { accounts: [] } });
  out.n_workers_summary_written = element("workers-summary").textContent.indexOf("节点 0") >= 0;
  element("outcomes-summary").textContent = "X";
  element("workers-summary").textContent = "X";
  element("resources-summary").textContent = "X";
  element("agent-knowledge-summary").textContent = "X";
  element("skill-status").textContent = "X";
  element("outcome-risk-banner").textContent = "RISK";
  element("outcome-risk-banner").hidden = false;
  element("outcome-error").textContent = "ERR";
  app.clearCrossContextState();
  out.n_clear_resets_summaries = ["outcomes-summary", "workers-summary", "resources-summary",
    "agent-knowledge-summary", "skill-status"].every((id) => element(id).textContent === "");
  out.n_clear_resets_risk = element("outcome-risk-banner").textContent === ""
    && element("outcome-risk-banner").hidden === true;
  out.n_clear_resets_error = element("outcome-error").textContent === "";

  // O. 负载未知不记 0（第 7 项）
  app.state.resources = { nodes: [{ node_id: "N1", online: true, metrics: {} }], queue: [], accounts: [] };
  app.state.tokenBoard = { session_budget: { sessions: [] },
    task_budget: { pools: [], envelopes: [], reservations: [], ledger_event_count: 0 },
    account_quota: { accounts: [] } };
  app.state.agentRegistry = {};
  app.renderConsoleSummary();
  out.o_load_unknown_not_zero = element("console-row-load").textContent === "待统计（未知）";

  // P. 控制台抽屉热刷新（第 7 项）
  app.state.projectId = "PRJ-A";
  app.state.resources = { nodes: [{ node_id: "NODE-HR", online: true, lifecycle_state: "online",
    metrics: { cpu_percent: 1, memory_mb: 1 }, instances: [] }], queue: [], accounts: [] };
  app.state.tokenBoard = {};
  app.openConsoleDrawer("nodes");
  out.p_hot_before = drawerText().indexOf("NODE-HR") >= 0;
  app.renderResourcesCenter({ nodes: [{ node_id: "NODE-HR2", online: true, lifecycle_state: "online",
    metrics: { cpu_percent: 2, memory_mb: 2 }, instances: [] }], queue: [], accounts: [] },
    { session_budget: { sessions: [] },
      task_budget: { pools: [], envelopes: [], reservations: [], ledger_event_count: 0 },
      account_quota: { accounts: [] } });
  out.p_hot_refresh = drawerText().indexOf("NODE-HR2") >= 0;

  // Z. console.js activateConsoleTab 受限守卫 + 切换自动关闭（第 2 项）
  app.state.restrictedTester = true;
  out.z_console_tab_restricted = sandbox.activateConsoleTab("agent") === null;
  app.state.restrictedTester = false;
  app.state.projectId = "PRJ-A";
  app.openConsoleDrawer("nodes");
  out.z_console_tab_before_open = element("console-drawer").hidden === false;
  sandbox.activateConsoleTab("compute");
  out.z_console_tab_autoclose = element("console-drawer").hidden === true && app.state.consoleDrawerKey === "";

  // Q. R2-B1 第 3 轮：DOM id 接线 / 跨子视图关闭 / 数值健壮 / 清健康卡 / Escape 判定
  // Q1. #refresh-workers 绑定后点击应触发 loadResourcesCenter（fetch 计数增加）
  app.state.restrictedTester = false;
  app.state.projectId = "PRJ-A";
  runtime.gate = null; runtime.response = null; runtime.calls = 0;
  app.bind();
  element("refresh-workers").dispatch("click");
  await new Promise((resolve) => setTimeout(resolve, 0));
  out.q_refresh_workers_bound = runtime.calls > 0;
  // Q2. 跨控制台子视图切换（resources → agent-knowledge）自动关闭抽屉
  app.state.consoleDrawerKey = "";
  element("console-drawer").hidden = true;
  app.switchView("resources");
  app.openConsoleDrawer("nodes");
  out.q_subview_before = element("console-drawer").hidden === false;
  app.switchView("agent-knowledge");
  out.q_subview_closes = element("console-drawer").hidden === true && app.state.consoleDrawerKey === "";
  // Q3. 非数值负载不得产出 NaN%，应回退「待统计（未知）」
  app.state.resources = { nodes: [{ node_id: "NB", online: true,
    metrics: { cpu_percent: "unknown", memory_mb: "n/a" } }], queue: [], accounts: [] };
  app.state.tokenBoard = { session_budget: { sessions: [] },
    task_budget: { pools: [], envelopes: [], reservations: [], ledger_event_count: 0 },
    account_quota: { accounts: [] } };
  app.state.agentRegistry = {};
  app.renderConsoleSummary();
  out.q_load_no_nan = element("console-row-load").textContent === "待统计（未知）";
  // Q4. clearCrossContextState 必须清空健康卡与 AI 成员卡（clear() 清子节点）
  const hCardEl = element("resources-health-cards");
  while (hCardEl.firstChild) hCardEl.removeChild(hCardEl.firstChild);
  hCardEl.appendChild(documentStub.createElement("div"));
  const aiCardEl = element("agent-human-cards");
  while (aiCardEl.firstChild) aiCardEl.removeChild(aiCardEl.firstChild);
  aiCardEl.appendChild(documentStub.createElement("div"));
  app.clearCrossContextState();
  out.q_clear_health_cards = hCardEl.children.length === 0 && aiCardEl.children.length === 0;
  // Q5. Escape 仅当 console-drawer 真正可见（hidden 属性与类都非隐藏）才关闭
  app.state.consoleDrawerKey = "nodes";
  app.state.lastFocusBeforeConsole = element("focus-x");
  const cdEl = element("console-drawer");
  cdEl.hidden = true; cdEl._classes = [];
  const detailEl = element("detail-root");
  detailEl.hidden = true; detailEl._classes = ["hidden"];
  const newEl = element("new-drawer");
  newEl.hidden = true; newEl._classes = ["hidden"];
  sandbox.__focus = "";
  app.handleShortcut({ key: "Escape", target: { tagName: "BUTTON" }, preventDefault() {} });
  out.q_escape_hidden_only = sandbox.__focus === "" && app.state.consoleDrawerKey === "nodes";

  // R. R2-B1 第 4 轮 grok 9 项（P1-1..P1-5, P2-2..P2-4）
  app.state.restrictedTester = false;
  // R1 (P1-1a) 切项目后系统控制台重拉 /resources/overview /token-board /agent-registry /knowledge-skill-board
  app.state.view = "console"; app.state.projectId = "PRJ-A";
  runtime.gate = null; runtime.response = null; runtime.calls = 0; runtime.urls = [];
  app.switchProject("PRJ-B");
  await new Promise((r) => setTimeout(r, 0));
  await new Promise((r) => setTimeout(r, 0));
  const urlStr = runtime.urls.map((u) => String(u)).join(" ");
  out.r_p1_1_console_reload = urlStr.indexOf("/resources/overview") >= 0
    && urlStr.indexOf("/token-board") >= 0
    && urlStr.indexOf("/agent-registry") >= 0
    && urlStr.indexOf("/knowledge-skill-board") >= 0;
  // R2 (P1-1b) 请求失败后三张统计卡不留 0
  app.state.projectId = "PRJ-A"; app.state.view = "console";
  app.state.resources = { nodes: [], queue: [], accounts: [] };
  app.renderConsoleSummary();
  runtime.response = { ok: false, status: 500, json: async () => ({ error: { code: "boom", message: "x" } }) };
  try { await app.loadResourcesCenter(); } catch (_) { /* expected */ }
  out.r_p1_1_failure_not_zero = element("console-stat-nodes").textContent !== "0"
    && element("console-stat-running").textContent !== "0"
    && element("console-stat-queue").textContent !== "0";
  runtime.response = null;

  // R3 (P1-2) 错误条真实可见：hidden 属性与 class 联动
  const errRes = element("resources-error"); errRes.hidden = true; errRes._classes = ["hidden"];
  app.setBlockError("resources-error", { code: "boom", message: "overview failed" });
  out.r_p1_2_error_visible = errRes.hidden === false
    && errRes.classList.contains("hidden") === false
    && errRes.textContent.indexOf("overview failed") >= 0;
  app.setBlockError("resources-error", null);
  out.r_p1_2_error_hidden = errRes.hidden === true && errRes.classList.contains("hidden") === true;

  // R4 (P1-3) 从成果一键报问题切到任务与交付并激活 Bug Tab、回填来源
  app.state.restrictedTester = false; app.state.projectId = "PRJ-A"; app.state.view = "outcomes";
  const hintEl = element("bug-report-source-hint"); hintEl.hidden = true; hintEl._classes = ["hidden"];
  element("bug-report-source-text").textContent = "";
  const bugPaneEl = element("tasks-pane-bug"); bugPaneEl.hidden = true;
  activateTaskTabCalls = [];
  app.reportBugFromOutcome({ delivery_id: "DLV-1", plain_summary: "按钮没了" });
  out.r_p1_3_switch_tasks = app.state.view === "tasks";
  out.r_p1_3_activate_bug = activateTaskTabCalls.filter((t) => t === "bug").length >= 1;
  out.r_p1_3_bug_pane_visible = bugPaneEl.hidden === false;
  out.r_p1_3_source_text = element("bug-report-source-text").textContent.indexOf("DLV-1") >= 0;
  out.r_p1_3_hint_visible = hintEl.hidden === false && hintEl.classList.contains("hidden") === false;

  // R5 (P1-4) 退回上一版表单真实提交 release-rollbacks
  app.state.projectId = "PRJ-A"; app.state.view = "outcomes";
  element("outcome-rollback-build").value = "BUILD-9";
  element("outcome-rollback-env").value = "production";
  element("outcome-rollback-reason").value = "回退到稳定版本吧";
  element("outcome-rollback-ref").value = "ref-abc";
  runtime.calls = 0; runtime.urls = []; runtime.response = { ok: true, status: 200, json: async () => ({}) };
  let rollbackPrevented = false;
  element("outcome-rollback-form").dispatch("submit", { preventDefault() { rollbackPrevented = true; } });
  await new Promise((r) => setTimeout(r, 0));
  out.r_p1_4_rollback_submits = rollbackPrevented === true
    && runtime.urls.some((u) => String(u).indexOf("release-rollbacks") >= 0);
  out.r_rollback_env_reset = element("outcome-rollback-env").value === "staging";

  // R6 (P1-5) 创建项目表单被拦截，不原生 GET 刷新整页
  let projPrevented = false;
  element("project-form").dispatch("submit", { preventDefault() { projPrevented = true; } });
  out.r_p1_5_project_form_prevented = projPrevented === true;

  // R7 (P2-2) 节点抽屉非有限数值不拼 %/MB
  app.state.resources = { nodes: [{ node_id: "NB", online: true, lifecycle_state: "online",
    metrics: { cpu_percent: "unknown", memory_mb: "n/a" }, instances: [] }], queue: [], accounts: [] };
  app.openConsoleDrawer("nodes");
  const ntxt = drawerText();
  out.r_p2_2_no_bad_unit = ntxt.indexOf("unknown%") < 0 && ntxt.indexOf("unknown MB") < 0
    && ntxt.indexOf("n/a MB") < 0 && ntxt.indexOf("n/a%") < 0;

  // R8 (P2-3) Token 抽屉空任务预算仍渲染三组，与看板一致
  app.state.tokenBoard = { session_budget: { sessions: [] },
    task_budget: { pools: [], envelopes: [], reservations: [], ledger_event_count: 0 },
    account_quota: { accounts: [] } };
  app.openConsoleDrawer("token");
  const ttxt = drawerText();
  out.r_p2_3_budget_always = ttxt.indexOf("任务预算") >= 0 && ttxt.indexOf("预算池") >= 0
    && ttxt.indexOf("任务包络") >= 0 && ttxt.indexOf("任务预留") >= 0;

  // R9 (P2-4) worker-select 同步节点列表，空节点禁用清空；选中回填摘要
  app.state.projectId = "PRJ-A";
  app.renderResourcesCenter({ nodes: [{ node_id: "NODE-S1", online: true, lifecycle_state: "online",
    metrics: {}, instances: [], slots: {} }], queue: [], accounts: [] },
    { session_budget: { sessions: [] },
      task_budget: { pools: [], envelopes: [], reservations: [], ledger_event_count: 0 },
      account_quota: { accounts: [] } });
  const selEl = element("worker-select");
  out.r_p2_4_select_synced = selEl.disabled === false && selEl.children.length >= 1;
  selEl.value = "NODE-S1";
  selEl.dispatch("change", {});
  out.r_p2_4_select_change_fills = element("worker-summary").textContent.indexOf("NODE-S1") >= 0;
  app.renderResourcesCenter({ nodes: [], queue: [], accounts: [] },
    { session_budget: { sessions: [] },
      task_budget: { pools: [], envelopes: [], reservations: [], ledger_event_count: 0 },
      account_quota: { accounts: [] } });
  out.r_p2_4_select_empty_disabled = selEl.disabled === true && selEl.children.length === 0;

  // R10 (第 3 处补口) 回滚受限阻断 + clearCrossContextState 复位 + 节点下拉陈旧值兜底
  app.state.restrictedTester = true; app.state.projectId = "PRJ-A";
  runtime.calls = 0; runtime.urls = [];
  element("outcome-rollback-build").value = "BUILD-R";
  element("outcome-rollback-env").value = "staging";
  element("outcome-rollback-reason").value = "回退到稳定版本吧";
  element("outcome-rollback-ref").value = "ref-r";
  app.submitOutcomeRollback({ preventDefault() {} });
  out.r_rollback_restricted_blocked = runtime.urls.length === 0;
  app.state.restrictedTester = false;
  // clearCrossContextState 复位回滚表单
  element("outcome-rollback-detail").hidden = false;
  element("outcome-rollback-build").value = "X";
  element("outcome-rollback-reason").value = "Y";
  element("outcome-rollback-ref").value = "Z";
  element("outcome-rollback-env").value = "production";
  app.clearCrossContextState();
  out.r_rollback_clear_reset = element("outcome-rollback-detail").hidden === true
    && element("outcome-rollback-build").value === ""
    && element("outcome-rollback-reason").value === ""
    && element("outcome-rollback-ref").value === ""
    && element("outcome-rollback-env").value === "staging";
  // 节点下拉陈旧值兜底：旧值不在新节点列表内自动切到 nodes[0]
  app.state.projectId = "PRJ-A";
  app.renderResourcesCenter({ nodes: [{ node_id: "NODE-A", online: true, lifecycle_state: "online",
    metrics: {}, instances: [], slots: {} }], queue: [], accounts: [] },
    { session_budget: { sessions: [] },
      task_budget: { pools: [], envelopes: [], reservations: [], ledger_event_count: 0 },
      account_quota: { accounts: [] } });
  element("worker-select").value = "NODE-OLD";
  app.renderResourcesCenter({ nodes: [{ node_id: "NODE-B", online: true, lifecycle_state: "online",
    metrics: {}, instances: [], slots: {} }], queue: [], accounts: [] },
    { session_budget: { sessions: [] },
      task_budget: { pools: [], envelopes: [], reservations: [], ledger_event_count: 0 },
      account_quota: { accounts: [] } });
  out.r_worker_select_stale_fallback = element("worker-select").value === "NODE-B";

  const failed = Object.keys(out).filter((k) => out[k] !== true);
  out.__failed = failed;
  console.log(JSON.stringify({ ok: failed.length === 0, results: out }));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
