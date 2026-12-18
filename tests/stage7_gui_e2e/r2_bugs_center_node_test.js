/*
 * R2-A3 Bug 中心全链路 + 受限测试员联动 运行时行为校验。
 * 单文件 vm 载入 control_plane/web/app.js，桩 DOM 真实执行：
 *   - bugStatusBadge 中文双通道、renderBugCenter 报告数聚合、renderBugDetail 通过复测提取；
 *   - submitBugRetest 64 位 hex 客户端校验、通过回写 retest_id；
 *   - closeBugCase 无通过复测前置零请求、结案/重开失败打开可重试态；
 *   - openBugDetail / loadBugCenter 并发旧响应丢弃（切项目不覆写）；
 *   - applyGuiCapabilities 受限导航隐藏、logout 复原、login 真实加载 bug-center。
 * 输出一行 JSON：{ ok: true, results: { ... } }，全部布尔须为 true。
 */
const fs = require("fs");
const vm = require("vm");
const appPath = process.argv[2];
const src = fs.readFileSync(appPath, "utf8");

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
    if (n.startsWith("data-")) {
      const camel = n.slice(5).replace(/-([a-z])/g, (m, ch) => ch.toUpperCase());
      this.dataset[camel] = t;
    }
  }
  getAttribute(n) { return Object.prototype.hasOwnProperty.call(this.attributes, n) ? this.attributes[n] : null; }
  removeAttribute(n) { delete this.attributes[n]; }
  addEventListener(t, h) { (this.listeners[t] = this.listeners[t] || []).push(h); }
  dispatch(t, e) { (this.listeners[t] || []).forEach((h) => h(e)); }
  focus() {}
  querySelectorAll(sel) { const out = []; const walk = (r) => { (r.children || []).forEach((c) => {
    if (matches(c, sel)) out.push(c); walk(c); }); }; walk(this); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
function matches(el, sel) {
  if (!sel) return false;
  const m = sel.match(/^\[data-testid="([^"]+)"\]$/);
  if (m) return el.attributes["data-testid"] === m[1];
  return false;
}
const registry = {};
function element(id) { if (!registry[id]) { const c = new El("div"); c.id = id; registry[id] = c; } return registry[id]; }
const testids = {};
function testidEl(name) { if (!testids[name]) { const c = new El("span"); c.setAttribute("data-testid", name); testids[name] = c; } return testids[name]; }
const navTabs = ["workbench", "team", "tasks", "outcomes", "resources", "agent-knowledge", "governance", "bugs"].map((nav) => {
  const el = new El("button"); el.dataset.nav = nav; el.setAttribute("data-nav", nav); return el;
});
const viewSections = ["workbench", "team", "inbox", "tasks", "console", "restricted", "governance"].map((v) => {
  const el = new El("section"); el.setAttribute("data-view", v); el.hidden = true; return el;
});
const sessionStore = new Map(); const localStore = new Map();
const documentStub = {
  getElementById: element, createElement: (t) => new El(t), addEventListener() {},
  documentElement: new El("html"), body: new El("body"), activeElement: null,
  querySelector(sel) { const m = sel.match(/^\[data-testid="([^"]+)"\]$/); return m ? testidEl(m[1]) : null; },
  querySelectorAll(sel) {
    if (sel === ".nav-tab") return navTabs;
    if (sel === ".view[data-view]") return viewSections;
    return [];
  }
};
const runtime = { calls: [], handler: null };
function jsonResp(p) { return { ok: true, status: 200, json: async () => p }; }
const windowStub = { crypto: { randomUUID: () => "req-" + Math.random().toString(16).slice(2) },
  confirm: () => true, prompt: () => "", setTimeout, clearTimeout };
const sandbox = {
  document: documentStub, window: windowStub,
  sessionStorage: (() => {
    const handle = {
      getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
      setItem: (k, v) => sessionStore.set(k, String(v)),
      removeItem: (k) => sessionStore.delete(k),
      key: (i) => { const keys = Array.from(sessionStore.keys()); return i >= 0 && i < keys.length ? keys[i] : null; }
    };
    Object.defineProperty(handle, "length", { get: () => sessionStore.size });
    return handle;
  })(),
  localStorage: { getItem: (k) => (localStore.has(k) ? localStore.get(k) : null),
    setItem: (k, v) => localStore.set(k, String(v)), removeItem: (k) => localStore.delete(k) },
  fetch: async (url, options) => { runtime.calls.push({ url, options });
    if (!runtime.handler) return jsonResp({}); return runtime.handler(url, options); },
  URLSearchParams, console, setTimeout, clearTimeout, Math, Date, JSON, Map, Set, Promise,
  Uint8Array, Uint32Array, DataView
};
sandbox.globalThis = sandbox;
const wrapped = src + "\n;globalThis.__app = { state, bugStatusBadge, renderBugCenter, renderBugDetail, "
  + "openBugDetail, submitBugRetest, submitBugReport, closeBugCase, reopenBugCase, "
  + "applyGuiCapabilities, login, logout, switchProject, switchView, clearCrossContextState, "
  + "runBugOneClick, resSubmit, loadBugCenter };\n";
vm.runInNewContext(wrapped, sandbox, { filename: "app.js" });
const app = sandbox.__app;
let tasksTabActivated = "";
sandbox.activateTasksTab = (tab) => { tasksTabActivated = tab; return tab; };
function visibleViews() { return viewSections.filter((s) => !s.hidden).map((s) => s.dataset.view); }

const out = {};
function setVal(id, v) { element(id).value = v; }
function delay(ms) { return new Promise((r) => setTimeout(r, ms)); }
function centerCalls() { return runtime.calls.filter((c) => c.url.indexOf("/bug-center") >= 0); }
function lastPost(frag) {
  const list = runtime.calls.filter((c) => (c.options && String(c.options.method || "").toUpperCase() === "POST")
    && c.url.indexOf(frag) >= 0);
  return list.length ? list[list.length - 1] : null;
}

async function run() {
  // A. 状态徽章中文双通道
  out.badge_closed = app.bugStatusBadge("closed").text === "已关闭";
  out.badge_reopened = app.bugStatusBadge("reopened").text === "已重开";

  // B. 渲染 Bug 中心列表：报告数聚合
  app.state.view = "bugs";
  element("bug-center-list").children = [];
  app.renderBugCenter({ items: [
    { case_id: "C1", title: "登录失败", status: "open", report_count: 3 },
    { case_id: "C2", title: "支付异常", status: "closed", report_count: 1 }] });
  out.center_cards = element("bug-center-list").children.length === 2;
  out.center_report_count = element("bug-center-list").children[0].textContent.indexOf("3") >= 0;

  // C. renderBugDetail 提取最新通过复测 + 同步状态
  app.state.activeBugPassedRetestId = "";
  app.state.activeBugCaseVersion = 0;
  app.renderBugDetail({ case: { case_id: "C1", title: "登录失败", status: "retesting", version: 4, report_count: 1 },
    retests: [{ retest_id: "RT-OLD", verdict: "failed" }, { retest_id: "RT-9", verdict: "passed" }] });
  out.detail_passed = app.state.activeBugPassedRetestId === "RT-9";
  out.detail_version = app.state.activeBugCaseVersion === 4;
  const bodyEl = element("bug-detail-body");
  out.detail_title = (bodyEl.children.length && bodyEl.children[0].children.length)
    ? bodyEl.children[0].children[0].textContent === "登录失败" : false;

  // D. 复测非法 64 位 hex → 客户端拦截零请求
  app.state.projectId = "PRJ-A";
  app.state.activeBugCaseId = "C1";
  app.state.isStale = false; app.state.staleReason = "";
  setVal("bug-retest-fix-task", "FIX-1");
  setVal("bug-retest-sha", "b".repeat(40));
  setVal("bug-retest-env", "staging");
  setVal("bug-retest-evidence", "evidence://log");
  setVal("bug-retest-verdict", "passed");
  setVal("bug-retest-evidence-sha", "not-hex");
  runtime.calls = [];
  out.retest_bad_return = (await app.submitBugRetest({ preventDefault() {} })) === false;
  out.retest_bad_posts = runtime.calls.length === 0;

  // E. 复测合法 64 hex → 真实提交并回写 retest_id
  setVal("bug-retest-evidence-sha", "a".repeat(64));
  app.state.activeBugPassedRetestId = "";
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/retests") >= 0 && method === "POST")
      return jsonResp({ retest: { retest_id: "RT-9", verdict: "passed" }, case: { version: 4 } });
    return jsonResp({});
  };
  runtime.calls = [];
  out.retest_ok_return = (await app.submitBugRetest({ preventDefault() {} })) === true;
  const retestPost = lastPost("/retests");
  out.retest_path = !!retestPost && retestPost.url.indexOf("/retests") >= 0;
  out.retest_sha = !!retestPost && JSON.parse(retestPost.options.body).evidence_sha256 === "a".repeat(64);
  out.retest_passed = app.state.activeBugPassedRetestId === "RT-9";

  // F. 结案：无通过复测 → 前置 false 零请求
  app.state.activeBugPassedRetestId = "";
  runtime.calls = [];
  out.close_empty_return = (await app.closeBugCase()) === false;
  out.close_empty_posts = runtime.calls.length === 0;

  // G. 结案：携带真实 retest_id
  app.state.activeBugPassedRetestId = "RT-9";
  app.state.activeBugCaseId = "C1";
  setVal("bug-retest-fix-task", "FIX-1");
  setVal("bug-retest-env", "staging");
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/close") >= 0 && method === "POST") return jsonResp({ case: { status: "closed", version: 5 } });
    return jsonResp({});
  };
  runtime.calls = [];
  out.close_ok_return = (await app.closeBugCase()) === true;
  const closePost = lastPost("/close");
  out.close_retest_id = !!closePost && JSON.parse(closePost.options.body).retest_id === "RT-9";

  // H. 结案失败 → 打开可重试态
  const retry = documentStub.querySelector('[data-testid="state-retryable"]');
  retry.hidden = true;
  app.state.activeBugPassedRetestId = "RT-9";
  runtime.handler = (url) => { if (url.indexOf("/close") >= 0) throw new Error("network"); return jsonResp({}); };
  out.close_fail_return = (await app.closeBugCase()) === false;
  out.close_retryable = retry.hidden === false;

  // I. 重开失败 → 打开可重试态
  retry.hidden = true;
  app.state.activeBugCaseId = "C1";
  setVal("bug-retest-evidence", "这次修复仍然存在问题需要继续处理");
  runtime.handler = (url) => { if (url.indexOf("/reopen") >= 0) throw new Error("network"); return jsonResp({}); };
  out.reopen_fail_return = (await app.reopenBugCase()) === false;
  out.reopen_retryable = retry.hidden === false;

  // J. 详情竞态：A 挂起、B 先返回，晚到 A 必须丢弃
  let resolveDetailA = null;
  const pendingDetailA = new Promise((res) => { resolveDetailA = res; });
  runtime.handler = (url) => {
    if (url.indexOf("/bug-cases/CASE-A/detail") >= 0)
      return pendingDetailA.then(() => jsonResp({ case: { case_id: "CASE-A", version: 11, status: "open", title: "A" } }));
    if (url.indexOf("/bug-cases/CASE-B/detail") >= 0)
      return jsonResp({ case: { case_id: "CASE-B", version: 22, status: "open", title: "B" } });
    return jsonResp({});
  };
  app.state.projectId = "PRJ-A";
  app.state.bugDetailReqSeq = 0;
  app.state.activeBugCaseId = "";
  app.state.activeBugCaseVersion = 0;
  const pDetailA = app.openBugDetail("CASE-A");
  await delay(10);
  const pDetailB = app.openBugDetail("CASE-B");
  await pDetailB;
  resolveDetailA();
  await pDetailA;
  await delay(10);
  out.detail_race_kept = app.state.activeBugCaseId === "CASE-B" && app.state.activeBugCaseVersion === 22
    && (bodyEl.children.length && bodyEl.children[0].children.length
      ? bodyEl.children[0].children[0].textContent === "B" : false);

  // K. 列表竞态：切项目后 PRJ-A 旧响应晚到必须丢弃
  let resolveCenterA = null;
  const pendingCenterA = new Promise((res) => { resolveCenterA = res; });
  runtime.handler = (url) => {
    if (url.indexOf("/bug-center") >= 0) {
      if (url.indexOf("PRJ-A") >= 0)
        return pendingCenterA.then(() => jsonResp({ items: [{ case_id: "CASE-A1", title: "A1", status: "open", report_count: 1 }] }));
      if (url.indexOf("PRJ-B") >= 0)
        return jsonResp({ items: [{ case_id: "CASE-B1", title: "B1", status: "open", report_count: 1 }] });
    }
    if (url.indexOf("/api/v1/tasks") >= 0) return jsonResp([]);
    if (url.indexOf("/task-board") >= 0) return jsonResp({ tasks: [] });
    return jsonResp({});
  };
  app.state.restrictedTester = true;
  app.state.view = "bugs";
  app.state.projectId = "PRJ-A";
  app.state.bugCenterReqSeq = 0;
  app.state.bugItems = [];
  runtime.calls = [];
  const pCenterA = app.loadBugCenter();
  await delay(10);
  element("project-select").value = "PRJ-B";
  app.switchProject();
  await delay(40);
  resolveCenterA();
  await pCenterA;
  await delay(10);
  out.center_race_kept = app.state.bugItems.length === 1 && app.state.bugItems[0].case_id === "CASE-B1";

  // L. 受限导航隐藏 / 全权恢复
  const hidden = app.applyGuiCapabilities(["bug-center", "bug-detail", "bug-retest"]);
  out.restricted_flag = app.state.restrictedTester === true;
  out.restricted_hidden = ["workbench", "team", "tasks", "outcomes", "resources", "agent-knowledge", "governance"]
    .every((nav) => hidden.indexOf(nav) >= 0);
  const fullHidden = app.applyGuiCapabilities(["workbench-conversation", "chat-channel-read", "task-create",
    "bug-center", "bug-detail", "bug-retest"]);
  out.full_hidden = Array.isArray(fullHidden) && fullHidden.length === 0;

  // M. 登出复原导航与状态
  app.applyGuiCapabilities(["bug-center", "bug-detail", "bug-retest"]);
  app.logout();
  out.logout_restored = navTabs.every((t) => !t.classList.contains("hidden"))
    && app.state.restrictedTester === false
    && app.state.guiCapabilities.length === 0
    && app.state.bugItems.length === 0
    && app.state.activeBugPassedRetestId === "";

  // N. 受限登录真实加载 bug-center 并渲染
  runtime.handler = (url) => {
    if (url.indexOf("/auth/me") >= 0)
      return jsonResp({ id: "AGT-TEST", name: "Test", actor_type: "tester",
        gui_capabilities: ["bug-center", "bug-detail", "bug-retest"], memberships: [] });
    if (url.indexOf("/bug-center") >= 0)
      return jsonResp({ items: [{ case_id: "CASE-A1", title: "A1", status: "open", report_count: 2 }], total: 1 });
    if (url.indexOf("/api/v1/projects") >= 0) return jsonResp([{ id: "PRJ-A", name: "A" }]);
    if (url.indexOf("/api/v1/tasks") >= 0) return jsonResp([]);
    return jsonResp({});
  };
  element("token-input").value = "tok-restricted";
  runtime.calls = [];
  await app.login();
  out.login_restricted = app.state.restrictedTester === true;
  out.login_project = app.state.projectId === "PRJ-A";
  out.login_center_calls = centerCalls().length >= 1;
  out.login_bug_items = app.state.bugItems.length >= 1;
  out.login_rendered = element("bug-center-list").children.length >= 1;
  out.login_no_tasks = runtime.calls.filter((c) => c.url.indexOf("/api/v1/tasks") >= 0).length === 0;

  // ================= R2-A3 第 2 轮：宿主预审 5 项真实运行时缺陷红灯 =================
  // O. 缺陷1a：非受限 switchView("bugs") 显示 tasks 区并激活 bug Tab（不整屏空白）
  app.state.restrictedTester = false;
  app.state.view = "workbench";
  tasksTabActivated = "";
  viewSections.forEach((s) => { s.hidden = false; });
  app.switchView("bugs");
  out.fix1_switch_bugs_state = app.state.view === "bugs";
  out.fix1_switch_bugs_dom = JSON.stringify(visibleViews()) === JSON.stringify(["tasks"]);
  out.fix1_switch_bugs_tab = tasksTabActivated === "bug";

  // P. 缺陷1b：受限 switchView("bugs") 显示 restricted 区（不覆写为不存在的 bugs 视图）
  app.state.restrictedTester = true;
  app.state.view = "restricted";
  viewSections.forEach((s) => { s.hidden = false; });
  app.switchView("bugs");
  out.fix1_restricted_bugs_dom = JSON.stringify(visibleViews()) === JSON.stringify(["restricted"]);
  app.state.restrictedTester = false;

  // P2. 缺陷1c：受限登录后保持 restricted 视图（不再覆写为不存在的 bugs 视图，杜绝真实浏览器白屏）
  app.state.restrictedTester = false;
  app.state.token = "";
  app.state.isStale = false; app.state.staleReason = "";
  element("token-input").value = "tok-restricted-2";
  runtime.handler = (url) => {
    if (url.indexOf("/auth/me") >= 0)
      return jsonResp({ id: "AGT-R2", name: "R2", actor_type: "tester",
        gui_capabilities: ["bug-center", "bug-detail", "bug-retest"], memberships: [] });
    if (url.indexOf("/bug-center") >= 0)
      return jsonResp({ items: [{ case_id: "CASE-Z", title: "Z", status: "open", report_count: 1 }] });
    if (url.indexOf("/api/v1/projects") >= 0) return jsonResp([{ id: "PRJ-A", name: "A" }]);
    return jsonResp({});
  };
  runtime.calls = [];
  await app.login();
  out.fix1_login_view_restricted = app.state.view === "restricted";
  out.fix1_login_center = app.state.bugItems.length >= 1;

  // Q. 缺陷2：openBugDetail 请求失败不提前覆写 activeBugCaseId / 版本
  app.state.projectId = "PRJ-A";
  app.state.activeBugCaseId = "CASE-A";
  app.state.activeBugCaseVersion = 11;
  app.state.bugDetailReqSeq = 0;
  runtime.handler = (url) => {
    if (url.indexOf("/bug-cases/CASE-B/detail") >= 0) throw new Error("500");
    return jsonResp({});
  };
  runtime.calls = [];
  const failedDetail = await app.openBugDetail("CASE-B");
  out.fix2_open_fail_null = failedDetail === null;
  out.fix2_open_fail_kept_case = app.state.activeBugCaseId === "CASE-A";
  out.fix2_open_fail_kept_version = app.state.activeBugCaseVersion === 11;

  // R. 缺陷3：renderBugDetail 跨案子清空 activeRetestId（无通过复测的 B 不残留 A 的 RT-A）
  app.state.activeRetestId = "";
  app.renderBugDetail({ case: { case_id: "CASE-A", version: 5, status: "retesting" },
    retests: [{ retest_id: "RT-A", verdict: "passed" }] });
  const retestAfterA = app.state.activeRetestId;
  app.renderBugDetail({ case: { case_id: "CASE-B", version: 6, status: "retesting" },
    retests: [{ retest_id: "RT-B", verdict: "failed" }] });
  out.fix3_retest_a = retestAfterA === "RT-A";
  out.fix3_retest_cleared_on_b = app.state.activeRetestId === "";
  out.fix3_passed_cleared_on_b = app.state.activeBugPassedRetestId === "";

  // S. 缺陷4a：上报幂等槽按项目隔离（A 项目失败槽键含 PRJ-A，不串到 B 项目）
  app.state.restrictedTester = false;
  app.state.isStale = false; app.state.staleReason = "";
  app.state.projectId = "PRJ-A";
  setVal("bug-report-module", "services-api");
  setVal("bug-report-symptom", "症状足够长的描述用于提交");
  setVal("bug-report-env", "staging");
  Array.from(sessionStore.keys()).filter((k) => k.indexOf("bug-report") >= 0).forEach((k) => sessionStore.delete(k));
  runtime.handler = () => { throw new Error("network down"); };
  runtime.calls = [];
  await app.submitBugReport({ preventDefault() {} });
  const slotKeys = Array.from(sessionStore.keys()).filter((k) => k.indexOf("bug-report") >= 0);
  out.fix4_slot_project_scoped = slotKeys.length === 1 && slotKeys[0].indexOf("PRJ-A") >= 0;

  // T. 缺陷4b：logout 清理含 bug-report 的残留待重发槽
  app.state.token = "tok-s";
  app.state.projectId = "PRJ-A";
  sessionStore.set("imperial-bug-report-pending:PRJ-A", "idem-x");
  app.logout();
  out.fix4_logout_cleared_slot = !Array.from(sessionStore.keys()).some((k) => k.indexOf("bug-report") >= 0);

  // U. 缺陷4c：submitBugReport 2xx 后上下文失效（途中换项目）返回 false 且不拉 bug-center
  app.state.restrictedTester = false;
  app.state.isStale = false; app.state.staleReason = "";
  app.state.projectId = "PRJ-A";
  setVal("bug-report-module", "services-api");
  setVal("bug-report-symptom", "症状足够长的描述用于提交");
  setVal("bug-report-env", "staging");
  runtime.calls = [];
  runtime.handler = () => { app.state.projectId = "PRJ-B"; return jsonResp({}); };
  const staleReport = await app.submitBugReport({ preventDefault() {} });
  out.fix4_report_stale_false = staleReport === false;
  out.fix4_report_stale_no_center = runtime.calls.filter((c) => c.url.indexOf("/bug-center") >= 0).length === 0;
  await delay(20);

  // V. 缺陷5a：clearCrossContextState 清空 Bug 列表/详情 DOM 并显示空态
  app.state.projectId = "PRJ-A";
  app.state.view = "workbench";
  app.renderBugCenter({ items: [{ case_id: "CASE-X", title: "残留", status: "open", report_count: 1 }] });
  app.renderBugDetail({ case: { case_id: "CASE-X", title: "残留", status: "open", version: 1 }, retests: [] });
  out.fix5_dom_before_clear = element("bug-center-list").children.length >= 1
    && element("bug-detail-body").children.length >= 1;
  app.clearCrossContextState();
  out.fix5_dom_list_cleared = element("bug-center-list").children.length === 0;
  out.fix5_dom_detail_cleared = element("bug-detail-body").children.length === 0;
  out.fix5_dom_empty_shown = element("bug-center-empty").hidden === false;

  // W. 缺陷5b：写门闩 staleReason 阻断 + 2xx 版本同步
  app.state.isStale = false; app.state.staleReason = "stale-result";
  app.state.projectId = "PRJ-A";
  app.state.activeBugCaseId = "CASE-A";
  app.state.activeRetestId = "RT-A";
  app.state.activeBugPassedRetestId = "RT-A";
  setVal("bug-retest-fix-task", "FIX-1");
  setVal("bug-retest-sha", "b".repeat(40));
  setVal("bug-retest-env", "staging");
  setVal("bug-retest-evidence", "evidence://log");
  setVal("bug-retest-evidence-sha", "a".repeat(64));
  setVal("bug-retest-verdict", "passed");
  runtime.handler = () => jsonResp({});
  runtime.calls = [];
  out.fix5_retest_stale_blocked = (await app.submitBugRetest({ preventDefault() {} })) === false;
  out.fix5_retest_stale_no_post = runtime.calls.filter((c) => (c.options && String(c.options.method).toUpperCase() === "POST")
    && c.url.indexOf("/retests") >= 0).length === 0;
  runtime.calls = [];
  out.fix5_close_stale_blocked = (await app.closeBugCase()) === false;
  out.fix5_close_stale_no_post = runtime.calls.filter((c) => (c.options && String(c.options.method).toUpperCase() === "POST")
    && c.url.indexOf("/close") >= 0).length === 0;
  runtime.calls = [];
  out.fix5_reopen_stale_blocked = (await app.reopenBugCase()) === false;
  out.fix5_reopen_stale_no_post = runtime.calls.filter((c) => (c.options && String(c.options.method).toUpperCase() === "POST")
    && c.url.indexOf("/reopen") >= 0).length === 0;
  setVal("res-case-id", "CASE-A");
  setVal("res-fix-task", "FIX-1");
  setVal("res-sha", "b".repeat(40));
  setVal("res-evidence", "evidence://log");
  setVal("res-evidence-sha", "a".repeat(64));
  runtime.calls = [];
  out.fix5_oneclick_stale_blocked = (await app.runBugOneClick("close")) === false;
  out.fix5_oneclick_stale_no_post = runtime.calls.filter((c) => (c.options && String(c.options.method).toUpperCase() === "POST")
    && c.url.indexOf("/close") >= 0).length === 0;
  runtime.calls = [];
  out.fix5_ressubmit_stale_blocked = (await app.resSubmit(true)) === false;
  out.fix5_ressubmit_stale_no_post = runtime.calls.filter((c) => (c.options && String(c.options.method).toUpperCase() === "POST")
    && c.url.indexOf("/retests") >= 0).length === 0;
  app.state.staleReason = "";
  app.state.isStale = false;
  app.state.activeBugCaseVersion = 1;
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/retests") >= 0 && method === "POST")
      return jsonResp({ retest: { retest_id: "RT-7", verdict: "passed" }, case: { version: 7 } });
    return jsonResp({});
  };
  runtime.calls = [];
  out.fix5_retest_version_ok = (await app.submitBugRetest({ preventDefault() {} })) === true;
  out.fix5_retest_version_value = app.state.activeBugCaseVersion === 7;

  // ============ R2-A3 返工：grok 独立审查 4 项检出（P1=2, P2=2）红灯 ============
  // X. P1-1：runBugOneClick 同步服务端新版本，一键关闭后版本递进并用于一键重开
  app.state.isStale = false; app.state.staleReason = "";
  app.state.projectId = "PRJ-A";
  app.state.activeBugCaseId = "CASE-OC";
  app.state.activeBugCaseVersion = 5;
  app.state.activeRetestId = "RT-1";
  app.state.activeBugPassedRetestId = "RT-1";
  app.state.__inboxBugTodo = null;
  setVal("bug-retest-fix-task", "FIX-1");
  setVal("bug-retest-env", "staging");
  setVal("bug-retest-evidence", "一键关闭后版本需要递进到六");
  setVal("bug-retest-evidence-sha", "a".repeat(64));
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/close") >= 0 && method === "POST") return jsonResp({ case: { status: "closed", version: 6 } });
    if (url.indexOf("/reopen") >= 0 && method === "POST") return jsonResp({ case: { status: "reopened", version: 7 } });
    return jsonResp({});
  };
  runtime.calls = [];
  out.fix1_oneclick_close_ok = (await app.runBugOneClick("close")) === true;
  out.fix1_oneclick_close_version = app.state.activeBugCaseVersion === 6;
  runtime.calls = [];
  app.state.activeBugCaseId = "CASE-OC";
  out.fix1_oneclick_reopen_ok = (await app.runBugOneClick("reopen")) === true;
  const reopenPost = lastPost("/reopen");
  out.fix1_oneclick_reopen_expected = !!reopenPost
    && JSON.parse(reopenPost.options.body).expected_version === 6;
  out.fix1_oneclick_reopen_version = app.state.activeBugCaseVersion === 7;

  // Y. P1-2：4 处写回包在途切到别的案子时不得串写版本/复测 id
  // Y1. submitBugRetest
  app.state.isStale = false; app.state.staleReason = "";
  app.state.projectId = "PRJ-A";
  app.state.activeBugCaseId = "CASE-A";
  app.state.activeBugCaseVersion = 2;
  app.state.activeBugPassedRetestId = "";
  app.state.activeRetestId = "";
  setVal("bug-retest-fix-task", "FIX-1");
  setVal("bug-retest-sha", "b".repeat(40));
  setVal("bug-retest-env", "staging");
  setVal("bug-retest-evidence", "evidence://log");
  setVal("bug-retest-evidence-sha", "a".repeat(64));
  setVal("bug-retest-verdict", "passed");
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/retests") >= 0 && method === "POST") {
      app.state.activeBugCaseId = "CASE-B";
      return jsonResp({ retest: { retest_id: "RT-A2", verdict: "passed" }, case: { version: 9 } });
    }
    return jsonResp({});
  };
  runtime.calls = [];
  out.fix2_retest_ok = (await app.submitBugRetest({ preventDefault() {} })) === true;
  out.fix2_retest_no_version_leak = app.state.activeBugCaseVersion === 2;
  out.fix2_retest_no_passed_leak = app.state.activeBugPassedRetestId === "";
  out.fix2_retest_no_retest_leak = app.state.activeRetestId === "";

  // Y2. closeBugCase
  app.state.isStale = false; app.state.staleReason = "";
  app.state.activeBugCaseId = "CASE-A";
  app.state.activeBugCaseVersion = 2;
  app.state.activeBugPassedRetestId = "RT-A";
  app.state.activeRetestId = "RT-A";
  setVal("bug-retest-fix-task", "FIX-1");
  setVal("bug-retest-env", "staging");
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/close") >= 0 && method === "POST") {
      app.state.activeBugCaseId = "CASE-B";
      return jsonResp({ case: { status: "closed", version: 9 } });
    }
    return jsonResp({});
  };
  runtime.calls = [];
  out.fix2_close_ok = (await app.closeBugCase()) === true;
  out.fix2_close_no_version_leak = app.state.activeBugCaseVersion === 2;

  // Y3. reopenBugCase
  app.state.isStale = false; app.state.staleReason = "";
  app.state.activeBugCaseId = "CASE-A";
  app.state.activeBugCaseVersion = 2;
  setVal("bug-retest-evidence", "这次还需要重新打开继续处理");
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/reopen") >= 0 && method === "POST") {
      app.state.activeBugCaseId = "CASE-B";
      return jsonResp({ case: { status: "reopened", version: 9 } });
    }
    return jsonResp({});
  };
  runtime.calls = [];
  out.fix2_reopen_ok = (await app.reopenBugCase()) === true;
  out.fix2_reopen_no_version_leak = app.state.activeBugCaseVersion === 2;

  // Y4. resSubmit（在途切案不得串写）
  app.state.isStale = false; app.state.staleReason = "";
  app.state.activeBugCaseId = "CASE-A";
  app.state.activeBugCaseVersion = 2;
  app.state.activeBugPassedRetestId = "";
  app.state.activeRetestId = "";
  setVal("res-case-id", "CASE-A");
  setVal("res-fix-task", "FIX-1");
  setVal("res-sha", "b".repeat(40));
  setVal("res-env", "staging");
  setVal("res-evidence", "evidence://log");
  setVal("res-evidence-sha", "a".repeat(64));
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/retests") >= 0 && method === "POST") {
      app.state.activeBugCaseId = "CASE-B";
      return jsonResp({ retest: { retest_id: "RT-A3", verdict: "passed" }, retest_id: "RT-A3", case: { version: 9 } });
    }
    return jsonResp({});
  };
  runtime.calls = [];
  out.fix2_ressubmit_ok = (await app.resSubmit(true)) === true;
  out.fix2_ressubmit_no_version_leak = app.state.activeBugCaseVersion === 2;
  out.fix2_ressubmit_no_passed_leak = app.state.activeBugPassedRetestId === "";
  out.fix2_ressubmit_no_retest_leak = app.state.activeRetestId === "";
  // Y5. resSubmit 正常路径（案子匹配）版本递进 + 写回通过复测 id
  app.state.activeBugCaseId = "CASE-A";
  app.state.activeBugCaseVersion = 2;
  app.state.activeBugPassedRetestId = "";
  app.state.activeRetestId = "";
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/retests") >= 0 && method === "POST")
      return jsonResp({ retest: { retest_id: "RT-A9", verdict: "passed" }, case: { version: 3 } });
    return jsonResp({});
  };
  runtime.calls = [];
  out.fix2_ressubmit_ok_match = (await app.resSubmit(true)) === true;
  out.fix2_ressubmit_version_sync = app.state.activeBugCaseVersion === 3
    && app.state.activeBugPassedRetestId === "RT-A9";

  // Z. P2-1：clearCrossContextState 复位复测/报障输入，verdict 复位 passed
  setVal("bug-retest-env", "prod-a");
  setVal("res-env", "prod-a");
  setVal("bug-retest-verdict", "failed");
  setVal("bug-report-module", "mod-x");
  setVal("bug-report-symptom", "symptom-x");
  setVal("bug-report-env", "prod-a");
  app.clearCrossContextState();
  out.fix2_clear_bug_retest_env = element("bug-retest-env").value === "";
  out.fix2_clear_res_env = element("res-env").value === "";
  out.fix2_clear_verdict = element("bug-retest-verdict").value === "passed";
  out.fix2_clear_report_module = element("bug-report-module").value === "";
  out.fix2_clear_report_symptom = element("bug-report-symptom").value === "";
  out.fix2_clear_report_env = element("bug-report-env").value === "";

  // AA. P2-2：submitBugRetest/resSubmit 按案子持久化幂等槽 + 登出清理
  Array.from(sessionStore.keys()).filter((k) => k.indexOf("bug-retest") >= 0 || k.indexOf("res-retest") >= 0)
    .forEach((k) => sessionStore.delete(k));
  app.state.isStale = false; app.state.staleReason = "";
  app.state.projectId = "PRJ-A";
  app.state.activeBugCaseId = "CASE-A";
  app.state.activeBugCaseVersion = 2;
  setVal("bug-retest-fix-task", "FIX-1");
  setVal("bug-retest-sha", "b".repeat(40));
  setVal("bug-retest-env", "staging");
  setVal("bug-retest-evidence", "evidence://log");
  setVal("bug-retest-evidence-sha", "a".repeat(64));
  setVal("bug-retest-verdict", "passed");
  runtime.handler = () => { throw new Error("network down"); };
  runtime.calls = [];
  await app.submitBugRetest({ preventDefault() {} });
  const rk1 = lastPost("/retests") && lastPost("/retests").options.headers["Idempotency-Key"];
  await app.submitBugRetest({ preventDefault() {} });
  const rk2 = lastPost("/retests") && lastPost("/retests").options.headers["Idempotency-Key"];
  out.fix2_retest_idem_reused = !!rk1 && rk1 === rk2;
  out.fix2_retest_slot_persisted = Array.from(sessionStore.keys())
    .filter((k) => k.indexOf("bug-retest") >= 0).length === 1;
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/retests") >= 0 && method === "POST")
      return jsonResp({ retest: { retest_id: "RT-OK", verdict: "passed" }, case: { version: 3 } });
    return jsonResp({});
  };
  runtime.calls = [];
  await app.submitBugRetest({ preventDefault() {} });
  out.fix2_retest_slot_cleared = Array.from(sessionStore.keys())
    .filter((k) => k.indexOf("bug-retest") >= 0).length === 0;

  Array.from(sessionStore.keys()).filter((k) => k.indexOf("res-retest") >= 0).forEach((k) => sessionStore.delete(k));
  app.state.isStale = false; app.state.staleReason = "";
  app.state.projectId = "PRJ-A";
  app.state.activeBugCaseId = "CASE-A";
  setVal("res-case-id", "CASE-A");
  setVal("res-fix-task", "FIX-1");
  setVal("res-sha", "b".repeat(40));
  setVal("res-env", "staging");
  setVal("res-evidence", "evidence://log");
  setVal("res-evidence-sha", "a".repeat(64));
  runtime.handler = () => { throw new Error("network down"); };
  runtime.calls = [];
  await app.resSubmit(true);
  const sk1 = lastPost("/retests") && lastPost("/retests").options.headers["Idempotency-Key"];
  await app.resSubmit(true);
  const sk2 = lastPost("/retests") && lastPost("/retests").options.headers["Idempotency-Key"];
  out.fix2_ressubmit_idem_reused = !!sk1 && sk1 === sk2;
  out.fix2_ressubmit_slot_persisted = Array.from(sessionStore.keys())
    .filter((k) => k.indexOf("res-retest") >= 0).length === 1;
  runtime.handler = (url, options) => {
    const method = (options && options.method) || "GET";
    if (url.indexOf("/retests") >= 0 && method === "POST")
      return jsonResp({ retest: { retest_id: "RT-OK2", verdict: "passed" }, case: { version: 3 } });
    return jsonResp({});
  };
  runtime.calls = [];
  await app.resSubmit(true);
  out.fix2_ressubmit_slot_cleared = Array.from(sessionStore.keys())
    .filter((k) => k.indexOf("res-retest") >= 0).length === 0;
  sessionStore.set("imperial-bug-retest-pending:PRJ-A:CASE-A", "k1");
  sessionStore.set("imperial-res-retest-pending:PRJ-A:CASE-A", "k2");
  app.logout();
  out.fix2_logout_cleared_retest_slots = !Array.from(sessionStore.keys())
    .some((k) => k.indexOf("bug-retest") >= 0 || k.indexOf("res-retest") >= 0);

  // 汇总
  const failed = Object.keys(out).filter((k) => out[k] !== true);
  out.__failed = failed;
  console.log(JSON.stringify({ ok: failed.length === 0, results: out }));
}
run().catch((e) => { console.error(e && e.stack ? e.stack : String(e)); process.exit(1); });
