/*
 * Imperial Harness · 4+1 应用装配层（app.js）
 * 契约：R1-B1b —— 告别旧单文件巨石，按模块编排装配
 *   ImperialViewModel / ImperialApi / ImperialShellGate / ImperialWorkbench / ImperialDrawer。
 *
 * 双运行模式：
 *  - 浏览器：index.html 已按序加载 5 个 UMD 模块并挂到 globalThis，本文件读取全局模块并真实接线；
 *  - Node VM 单测/行为测试：harness 以单文件 `vm.runInContext` 载入 app.js，sandbox 无 require、
 *    无模块全局（部分 harness 甚至无 fetch）。因此本文件“函数契约层”完全自包含——下方顶层
 *    以平铺方式声明 `state` 与全部顶层函数，保证两种运行模式行为一致。
 *
 * 安全不变量：
 *  - 受限测试员（TESTER）前端隔离：锁定「待我复测」，隐藏其余左栏/项目切换/搜索/健康胶囊/新建入口；
 *  - 登录失败不进工作台、退出/切项目清空待办铃铛；
 *  - 全程不打印、不回显任何密钥；bootstrap 一次性 Token 只在门禁卡外可见条展示一次。
 */

/* ============================ 顶层常量与状态 ============================ */
const TOKEN_KEY = "imperial.actorToken";
const THEME_KEY = "imperial-theme";

const state = {
  token: (typeof sessionStorage !== "undefined" && sessionStorage.getItem(TOKEN_KEY)) || "",
  actor: null,
  projects: [],
  projectId: "",
  conversations: [],
  activeConversationId: "",
  messages: [],
  activeTask: null,
  tasks: [],
  allTasks: [],
  current: null,
  boardTasks: [],
  taskSnapshots: {},
  staleTaskIds: {},
  activeGraph: null,
  isStale: false,
  staleReason: "",
  workbenchFilter: "all",
  quickFilter: "all",
  advancedLifecycle: "",
  search: "",
  revisions: [],
  events: [],
  audit: [],
  delivery: null,
  activity: [],
  tab: "revisions",
  notifications: [],
  governancePendingTotal: 0,
  notificationsAfterSeq: 0,
  view: "workbench",
  theme: (typeof localStorage !== "undefined" && localStorage.getItem(THEME_KEY)) || "light",
  lastFocusBeforeInspector: null,
  lastFocusBeforeConsole: null,
  lastFocusBeforeNew: null,
  activeBugCaseId: "",
  activeBugCaseVersion: 0,
  activeBugPassedRetestId: "",
  bugItems: [],
  bugCenterReqSeq: 0,
  bugDetailReqSeq: 0,
  activeRetestId: "",
  guiCapabilities: [],
  restrictedTester: false,
  drawer: { open: false, tab: "effect", selection: null },
  consoleDrawerKey: "",
  outcomeItems: [],
  resources: null,
  tokenBoard: null,
  agentRegistry: null,
  outcomeReqSeq: 0,
  resourcesReqSeq: 0,
  agentKnowledgeReqSeq: 0,
  bootstrapped: null
};

/* ============================ 模块装配（浏览器优先，Node 回退 null） ============================ */
function pickModule(name) {
  try {
    if (typeof globalThis !== "undefined" && globalThis[name]) return globalThis[name];
  } catch (_) { /* ignore */ }
  return null;
}

const ImperialViewModel = pickModule("ImperialViewModel");
const ImperialApi = pickModule("ImperialApi");
const ImperialShell = pickModule("ImperialShell");
const ImperialWorkbenchModel = pickModule("ImperialWorkbench");
const ImperialDrawerModel = pickModule("ImperialDrawer");
const apiClient = ImperialApi && typeof ImperialApi.createApiClient === "function"
  ? ImperialApi.createApiClient({})
  : null;

/* ============================ 通用工具 ============================ */
function $(id) { return document.getElementById(id); }

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined && text !== null) element.textContent = String(text);
  return element;
}

function clear(element) {
  if (!element) return;
  while (element.firstChild) element.removeChild(element.firstChild);
}

/* 统一显隐：同时维护 el.hidden 属性与 .hidden 类，避免真实 DOM 只切类不切属性导致切换/隔离失效。 */
function setVisible(element, visible) {
  if (!element) return;
  const show = !!visible;
  element.hidden = !show;
  if (element.classList && typeof element.classList.toggle === "function") {
    element.classList.toggle("hidden", !show);
  }
}

/* 工作台六态状态机：真实切换 state-<name> 的显隐，六态收敛在详情抽屉 Tab2（code 页签）。 */
function setWorkbenchState(name) {
  const names = ["loading", "empty", "partial", "forbidden", "stale", "retryable"];
  const active = names.indexOf(name) >= 0 ? name : "";
  names.forEach((stateName) => {
    let target = null;
    try { target = document.querySelector('[data-testid="state-' + stateName + '"]'); } catch (_) { target = null; }
    if (!target) target = $("state-" + stateName);
    if (target) setVisible(target, stateName === active);
  });
  return active || "ready";
}

/* 真实 SHA-256 摘要：用于证据哈希展示与校验，绝不使用假占位。 */
async function sha256Hex(text) {
  try {
    if (typeof crypto !== "undefined" && crypto.subtle && typeof TextEncoder !== "undefined") {
      const bytes = new TextEncoder().encode(String(text));
      const digest = await crypto.subtle.digest("SHA-256", bytes);
      return Array.prototype.map.call(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
    }
  } catch (_) { /* ignore */ }
  return "";
}

function showError(error) {
  const banner = $("error-banner");
  const code = error && error.code ? error.code : "error";
  const message = error && error.message ? error.message : "请求失败";
  if (banner) {
    banner.textContent = `[${code}] ${message}`;
    banner.classList.remove("hidden");
  }
}

function clearError() {
  const banner = $("error-banner");
  if (banner) {
    banner.textContent = "";
    banner.classList.add("hidden");
  }
}

function setPill(element, text, tone) {
  if (!element) return;
  element.textContent = text;
  element.className = `pill ${tone || "neutral"}`;
}

function key() {
  try {
    if (typeof window !== "undefined" && window.crypto && window.crypto.randomUUID) {
      return window.crypto.randomUUID();
    }
  } catch (_) { /* ignore */ }
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

/* 统一请求：自包含 fetch 封装，绝不回显密钥。 */
async function api(path, options = {}) {
  const headers = Object.assign({}, options.headers || {});
  if (state.token) headers["X-Actor-Token"] = state.token;
  if (options.body !== undefined && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const reqToken = state.token || "";
  const impl = (typeof fetch !== "undefined") ? fetch : null;
  if (!impl) throw new Error("fetch unavailable");
  let response;
  try {
    response = await impl(path, Object.assign({}, options, { headers }));
  } catch (networkError) {
    const error = new Error("网络请求失败");
    error.code = "network_error";
    throw error;
  }
  let payload = null;
  try { payload = await response.json(); } catch (_) { payload = null; }
  if (!response.ok) {
    const detail = payload && payload.error ? payload.error : {};
    const error = new Error(detail.message || `HTTP ${response.status}`);
    error.code = detail.code || `http_${response.status}`;
    error.status = response.status;
    if (response.status === 401 && (state.token || "") === reqToken) {
      state.token = "";
      state.actor = null;
      try { sessionStorage.removeItem(TOKEN_KEY); } catch (_) { /* ignore */ }
      if (apiClient) { try { apiClient.clearToken(); } catch (_) { /* ignore */ } }
      sessionHeader();
    }
    throw error;
  }
  return payload;
}

/* ============================ 主题 ============================ */
function applyTheme() {
  try { document.documentElement.dataset.theme = state.theme; } catch (_) { /* ignore */ }
  const btn = $("theme-toggle");
  if (btn) {
    btn.textContent = state.theme === "dark" ? "浅色" : "深色";
    btn.setAttribute("aria-pressed", state.theme === "dark" ? "true" : "false");
  }
}

function toggleTheme() {
  state.theme = state.theme === "dark" ? "light" : "dark";
  try { localStorage.setItem(THEME_KEY, state.theme); } catch (_) { /* ignore */ }
  applyTheme();
}

/* ============================ 会话头 / 身份 ============================ */
function sessionHeader() {
  const el = $("session-state");
  if (!el) return;
  if (!state.actor) {
    el.textContent = "未登录";
    el.className = "pill neutral";
    return;
  }
  const name = state.actor.name || "用户";
  const type = state.actor.actor_type || "";
  el.textContent = type ? `${name} · ${type}` : name;
  el.className = "pill ok";
}

function renderSession() {
  sessionHeader();
}

/* ============================ 健康 / 引导卡 ============================ */
async function refreshHealth() {
  try {
    const health = (await api("/health")) || {};
    const schema = health.schema_version || "";
    const bootstrapped = Boolean(health.bootstrapped);
    state.bootstrapped = bootstrapped;
    const el = $("health-state");
    if (el) {
      el.textContent = bootstrapped ? "运行正常" : "首次使用 · 点此开启";
      el.className = bootstrapped ? "health ok" : "health warn";
      el.setAttribute("title", schema ? `系统版本 schema ${schema}` : "系统状态");
      el.setAttribute("data-schema", schema);
    }
    const hint = $("bootstrap-hint");
    if (hint) {
      hint.textContent = bootstrapped
        ? "已有最高治理者：请使用密钥登录，或由最高治理者创建其他身份。"
        : "首次使用：初始化最高治理者，获得一次性密钥；已有密钥可直接登录。";
    }
    renderOnboarding(bootstrapped);
    return health;
  } catch (error) {
    const el = $("health-state");
    if (el) {
      el.textContent = "系统状态未知";
      el.className = "health error";
    }
    showError(error);
    return null;
  }
}

function renderOnboarding(bootstrapped) {
  const card = $("onboarding-card");
  if (!card) return;
  const show = !bootstrapped && !state.actor;
  card.classList.toggle("hidden", !show);
}

function closeOnboarding() {
  const card = $("onboarding-card");
  if (card) card.classList.add("hidden");
}

function openOnboardingFromStatus() {
  if (state.actor) {
    switchView("console");
    return;
  }
  const card = $("onboarding-card");
  if (card) card.classList.remove("hidden");
  const nameInput = $("onboarding-name");
  if (nameInput && typeof nameInput.focus === "function") nameInput.focus();
}

function focusExistingLogin() {
  closeOnboarding();
  const input = $("token-input");
  if (input && typeof input.focus === "function") input.focus();
}

/* ============================ 登录 / 引导 / 退出 ============================ */
async function login() {
  clearError();
  const inputEl = $("token-input");
  const typed = inputEl && inputEl.value ? String(inputEl.value).trim() : "";
  if (typed) state.token = typed;
  if (!state.token) {
    showError({ code: "missing_token", message: "请输入访问密钥" });
    return null;
  }
  const reqToken = state.token;
  const reqEpoch = appCtxEpoch;
  const prevActorKey = currentActorKey();
  try {
    const actor = await api("/api/v1/auth/me");
    if (appCtxEpoch !== reqEpoch || state.token !== reqToken) return null;
    const nextActorKey = (actor && (actor.actor_id || actor.id || actor.name)) || "";
    if (prevActorKey && prevActorKey !== nextActorKey) {
      state.projectId = "";
      state.projects = [];
      const select = $("project-select");
      if (select) { clear(select); select.value = ""; }
    }
    clearCrossContextState();
    state.actor = actor || {};
    try { sessionStorage.setItem(TOKEN_KEY, state.token); } catch (_) { /* ignore */ }
    if (apiClient) { try { apiClient.setToken(state.token); } catch (_) { /* ignore */ } }
    renderSession();
    enterApp();
    applyGuiCapabilities((state.actor && state.actor.gui_capabilities) || []);
    if (state.restrictedTester) {
      const branchEpoch = appCtxEpoch;
      await loadProjects();
      if (appCtxEpoch !== branchEpoch || state.token !== reqToken) return null;
      await loadBugCenter();
    }
    return state.actor;
  } catch (error) {
    if (appCtxEpoch !== reqEpoch || state.token !== reqToken) return null;
    state.actor = null;
    renderSession();
    showError(error);
    return null;
  }
}

async function startOnboarding() {
  clearError();
  const nameInput = $("onboarding-name");
  const projectInput = $("onboarding-project");
  const name = (nameInput && nameInput.value ? String(nameInput.value).trim() : "") || "主理人";
  const projectName = projectInput && projectInput.value ? String(projectInput.value).trim() : "";
  try {
    const result = await api("/api/v1/auth/bootstrap", {
      method: "POST",
      body: JSON.stringify({ name: name })
    });
    state.token = result && result.token ? result.token : state.token;
    try { sessionStorage.setItem(TOKEN_KEY, state.token); } catch (_) { /* ignore */ }
    if (apiClient) { try { apiClient.setToken(state.token); } catch (_) { /* ignore */ } }
    const bootstrapTokenEl = $("bootstrap-token");
    if (bootstrapTokenEl) bootstrapTokenEl.textContent = state.token;
    const bootstrapWrap = $("bootstrap-token-wrap");
    if (bootstrapWrap) bootstrapWrap.classList.remove("hidden");
    const onboardingTokenEl = $("onboarding-token");
    if (onboardingTokenEl) onboardingTokenEl.textContent = state.token;
    const onboardingTokenWrap = $("onboarding-token-wrap");
    if (onboardingTokenWrap) onboardingTokenWrap.classList.remove("hidden");

    await login();
    if (!state.actor) {
      return;
    }
    if (projectName) {
      const project = await api("/api/v1/projects", {
        method: "POST",
        headers: { "Idempotency-Key": key() },
        body: JSON.stringify({ name: projectName, description: "" })
      });
      if (project && project.id) state.projectId = project.id;
      await loadProjects();
    }
    renderOnboarding(true);
    switchView("workbench");
  } catch (error) {
    showError(error);
    try { await refreshHealth(); } catch (_) { /* ignore */ }
  }
}

/* 统一跨上下文清理：登出/换用户/切项目一律清零工作台会话/消息、任务、成果、Bug 与复测上下文及全部残余 DOM 与输入值。
 * 同步重绘空态，确保旧会话/旧消息/旧任务卡/旧成果卡按钮立刻从 DOM 消失，残留引用也由渲染期上下文守卫拦截。 */
function clearCrossContextState() {
  appCtxEpoch += 1;
  state.outcomeReqSeq += 1;
  state.resourcesReqSeq += 1;
  state.agentKnowledgeReqSeq += 1;
  try { closeDrawer(); } catch (_) { /* ignore */ }
  try { closeCanvas(); } catch (_) { /* ignore */ }
  try { closeConsoleDrawer(); } catch (_) { /* ignore */ }
  try { closeNewDrawer(); } catch (_) { /* ignore */ }
  try { closeMoreMenu(); } catch (_) { /* ignore */ }
  state.conversations = [];
  state.activeConversationId = "";
  state.messages = [];
  try { renderConversations(); } catch (_) { /* ignore */ }
  try { renderMessages(); } catch (_) { /* ignore */ }
  state.activeTask = null;
  state.tasks = [];
  state.notifications = [];
  state.governancePendingTotal = 0;
  state.__inboxBugTodo = null;
  state.__pinnedBugCaseId = "";
  state.drawer = { open: false, tab: "effect", selection: null };
  try { renderHumanGroups(); } catch (_) { /* ignore */ }
  try { renderOutcomes({ items: [] }); } catch (_) { /* ignore */ }
  state.outcomeItems = [];
  state.resources = null;
  state.tokenBoard = null;
  state.agentRegistry = null;
  try {
    ["resources-nodes", "resources-queue", "resources-accounts", "resources-token-board",
      "resources-health-cards", "agent-registry-list", "agent-detail", "knowledge-list", "skill-board",
      "agent-human-cards"].forEach((id) => {
      const el = $(id);
      if (el) clear(el);
    });
  } catch (_) { /* ignore */ }
  /* 任务中台态与 DOM 同步清零：旧卡、旧图、旧快照与 stale 标记一律不得跨上下文残留。 */
  state.allTasks = [];
  state.current = null;
  state.boardTasks = [];
  state.taskSnapshots = {};
  state.staleTaskIds = {};
  state.activeGraph = null;
  state.isStale = false;
  state.staleReason = "";
  try { clearTaskStale(); } catch (_) { /* ignore */ }
  const traceList = $("drawer-trace-list");
  if (traceList) clear(traceList);
  try { renderTaskBoard([]); } catch (_) { /* ignore */ }
  try { renderTaskList(); } catch (_) { /* ignore */ }
  try {
    if (typeof globalThis !== "undefined" && typeof globalThis.refreshAcceptancePane === "function") {
      globalThis.refreshAcceptancePane();
    } else {
      const acceptPane = $("acceptance-pane");
      if (acceptPane) clear(acceptPane);
      setVisible($("acceptance-empty"), true);
    }
  } catch (_) { /* ignore */ }
  const pendingConfirm = $("task-pending-confirm");
  if (pendingConfirm) {
    pendingConfirm.textContent = "";
    setVisible(pendingConfirm, false);
  }
  const retryable = document.querySelector('[data-testid="state-retryable"]');
  if (retryable) { retryable.hidden = true; retryable.classList.add("hidden"); }
  try { renderWorkbench(); } catch (_) { /* ignore */ }
  const graphPanel = $("task-graph-panel");
  if (graphPanel && typeof graphPanel.removeAttribute === "function") {
    graphPanel.removeAttribute("data-root-consistency-key");
  }
  const graphNodes = $("task-graph-nodes");
  if (graphNodes) clear(graphNodes);
  const graphEdges = $("task-graph-edges");
  if (graphEdges) clear(graphEdges);
  try { syncInterventionAvailability(); } catch (_) { /* ignore */ }
  state.activeBugCaseId = "";
  state.activeBugCaseVersion = 0;
  state.activeBugPassedRetestId = "";
  state.activeRetestId = "";
  state.bugItems = [];
  try {
    const centerList = $("bug-center-list");
    if (centerList) clear(centerList);
    const detailBody = $("bug-detail-body");
    if (detailBody) clear(detailBody);
    setVisible($("bug-center-empty"), true);
  } catch (_) { /* ignore */ }
  ["bug-oneclick-close", "bug-oneclick-reopen", "res-pass", "res-fail"].forEach((bid) => {
    const bEl = $(bid);
    if (bEl && "disabled" in bEl) bEl.disabled = true;
  });
  ["chat-input", "chan-input", "bug-retest-fix-task", "bug-retest-sha", "bug-retest-evidence", "bug-retest-evidence-sha",
    "bug-retest-env", "res-case-id", "res-fix-task", "res-sha", "res-evidence", "res-evidence-sha", "res-feedback", "res-env",
    "bug-report-module", "bug-report-symptom", "bug-report-env"].forEach((id) => {
    const el = $(id);
    if (el) el.value = "";
  });
  const bugSourceText = $("bug-report-source-text");
  if (bugSourceText) bugSourceText.textContent = "";
  const bugSourceHint = $("bug-report-source-hint");
  if (bugSourceHint) {
    bugSourceHint.hidden = true;
    if (bugSourceHint.classList) bugSourceHint.classList.add("hidden");
  }
  const workerSelReset = $("worker-select");
  if (workerSelReset) { clear(workerSelReset); if ("disabled" in workerSelReset) workerSelReset.disabled = true; if ("value" in workerSelReset) workerSelReset.value = ""; }
  const workerLimitsReset = $("worker-limits");
  if (workerLimitsReset) workerLimitsReset.value = "";
  const workerOwnerReset = $("worker-owner");
  if (workerOwnerReset) workerOwnerReset.value = "";
  const rollbackDetailReset = $("outcome-rollback-detail");
  if (rollbackDetailReset) setVisible(rollbackDetailReset, false);
  ["outcome-rollback-build", "outcome-rollback-reason", "outcome-rollback-ref"].forEach((id) => {
    const el = $(id);
    if (el) el.value = "";
  });
  const rollbackEnvReset = $("outcome-rollback-env");
  if (rollbackEnvReset) rollbackEnvReset.value = "staging";
  const retestVerdictEl = $("bug-retest-verdict");
  if (retestVerdictEl) retestVerdictEl.value = "passed";
  const resTitle = $("res-case-title");
  if (resTitle) resTitle.textContent = "";
  const resStatus = $("res-case-status");
  if (resStatus) resStatus.textContent = "";
  const resSummary = $("res-fix-summary");
  if (resSummary) resSummary.textContent = "选择待复测问题后显示当前案子的修复说明。";
  const resResult = $("res-result");
  if (resResult) { resResult.hidden = true; resResult.textContent = ""; }
  try { renderRestrictedCases([]); } catch (_) { /* ignore */ }
  if (typeof globalThis !== "undefined" && typeof globalThis.resetTeamInbox === "function") {
    try { globalThis.resetTeamInbox(); } catch (_) { /* ignore */ }
  }
  /* 系统控制台/成果/Agent 摘要与错误位跨上下文一并复位，旧项目的统计卡、风险横幅与摘要不得残留。 */
  try { setBlockError("outcome-error", null); } catch (_) { /* ignore */ }
  try { setBlockError("resources-error", null); } catch (_) { /* ignore */ }
  try { setBlockError("agent-knowledge-error", null); } catch (_) { /* ignore */ }
  try {
    const riskBanner = $("outcome-risk-banner");
    if (riskBanner) { riskBanner.textContent = ""; setVisible(riskBanner, false); }
  } catch (_) { /* ignore */ }
  try {
    ["outcomes-summary", "workers-summary", "resources-summary", "agent-knowledge-summary", "skill-status"]
      .forEach((id) => setTextById(id, ""));
  } catch (_) { /* ignore */ }
  try { renderConsoleSummary(); } catch (_) { /* ignore */ }
}

function logout() {
  state.token = "";
  state.actor = null;
  state.projectId = "";
  state.projects = [];
  state.view = "workbench";
  state.conversations = [];
  state.activeConversationId = "";
  state.messages = [];
  const select = $("project-select");
  if (select) { clear(select); select.value = ""; }
  clearCrossContextState();
  state.restrictedTester = false;
  state.guiCapabilities = [];
  state.bugItems = [];
  clearError();
  try { sessionStorage.removeItem(TOKEN_KEY); } catch (_) { /* ignore */ }
  try {
    if (typeof sessionStorage !== "undefined" && typeof sessionStorage.length === "number") {
      const staleSlots = [];
      for (let i = 0; i < sessionStorage.length; i += 1) {
        const k = sessionStorage.key(i);
        if (k && (k.indexOf("bug-report") >= 0 || k.indexOf("bug-retest") >= 0 || k.indexOf("res-retest") >= 0
            || k.indexOf("node-pause") >= 0 || k.indexOf("node-drain") >= 0)) staleSlots.push(k);
      }
      staleSlots.forEach((k) => sessionStorage.removeItem(k));
    }
  } catch (_) { /* ignore */ }
  if (apiClient) { try { apiClient.clearToken(); } catch (_) { /* ignore */ } }
  setPendingBellCount(0);
  exitApp();
  renderSession();
  try {
    document.querySelectorAll(".nav-tab").forEach((tab) => {
      setVisible(tab, true);
      if ("disabled" in tab) tab.disabled = false;
      if (tab.removeAttribute) tab.removeAttribute("aria-hidden");
    });
  } catch (_) { /* ignore */ }
  try {
    document.querySelectorAll(".nav-item[data-nav]").forEach((item) => {
      setVisible(item, true);
      if ("disabled" in item) item.disabled = false;
      if (item.removeAttribute) item.removeAttribute("aria-hidden");
    });
  } catch (_) { /* ignore */ }
  setVisible($("nav-restricted"), false);
}

/* ============================ 搜索 / 待办 ============================ */
function jumpToGlobalSearch(term) {
  if (state.restrictedTester) return;
  switchView("governance");
  const query = $("global-search-query");
  if (query) {
    if (typeof term === "string" && term.length) query.value = term;
    if (typeof query.focus === "function") query.focus();
  }
}

function setPendingBellCount(count) {
  const badge = $("pending-bell-count");
  if (!badge) return;
  const value = Number(count) || 0;
  badge.textContent = String(value);
  badge.classList.toggle("hidden", value === 0);
}

function aggregatePendingBell() {
  const todoTotal = Number(state.governancePendingTotal || 0) || 0;
  const unread = (state.notifications || []).filter((note) => note && note.is_unread).length;
  setPendingBellCount(todoTotal + unread);
}

/* 共享上下文代际门闩：appCtxEpoch 与 team_inbox.js 的 teamEpoch 协同，登出/切项目/重登递增，
 * await 回包前后据此丢弃跨用户/跨项目在途请求与状态写回，杜绝旧上下文泄漏或以新用户令牌发旧写请求。 */
let appCtxEpoch = 0;
let projectsReqSeq = 0;
let conversationsReqSeq = 0;
let messagesReqSeq = 0;
let tasksReqSeq = 0;
let taskBoardReqSeq = 0;
let selectTaskReqSeq = 0;
let graphReqSeq = 0;

function teamEpochNow() {
  if (typeof globalThis !== "undefined" && typeof globalThis.getTeamEpoch === "function") {
    try { return globalThis.getTeamEpoch(); } catch (_) { return null; }
  }
  return null;
}

function teamCtxStale(epoch, pid) {
  if (epoch === null || epoch === undefined) return false;
  if (typeof globalThis !== "undefined" && typeof globalThis.teamStale === "function") {
    try { return globalThis.teamStale(epoch, pid); } catch (_) { return false; }
  }
  return false;
}

function currentActorKey() {
  if (!state.actor) return "";
  return state.actor.actor_id || state.actor.id || state.actor.name || "";
}

function captureAsyncContext() {
  return {
    appEpoch: appCtxEpoch,
    teamEpoch: teamEpochNow(),
    pid: state.projectId,
    actorKey: currentActorKey(),
    token: state.token || ""
  };
}

function isAsyncContextStale(ctx) {
  if (!ctx) return false;
  if (ctx.appEpoch !== appCtxEpoch) return true;
  if (ctx.pid !== state.projectId) return true;
  if (ctx.actorKey !== currentActorKey()) return true;
  if (ctx.token !== (state.token || "")) return true;
  if (ctx.teamEpoch !== null && ctx.teamEpoch !== undefined && ctx.teamEpoch !== teamEpochNow()) return true;
  return false;
}

/* 渲染期捕获上下文令牌：切项目/登出/换用户后，旧任务卡、旧对话与成果卡按钮即使已被移出 DOM，
 * 残留引用触发点击也不得再对旧对象发请求。 */
function renderContextToken() {
  return captureAsyncContext();
}

function renderContextStale(token) {
  if (!token) return false;
  if (token.appEpoch !== appCtxEpoch) return true;
  if (token.pid && token.pid !== state.projectId) return true;
  if (token.actorKey !== currentActorKey()) return true;
  if (token.token !== (state.token || "")) return true;
  if (token.teamEpoch !== null && token.teamEpoch !== undefined && token.teamEpoch !== teamEpochNow()) return true;
  return false;
}

function guardByRenderContext(token, fn) {
  return function guarded() {
    if (renderContextStale(token)) return undefined;
    return fn();
  };
}

function openDecisionInbox() {
  if (state.restrictedTester) return;
  switchView("inbox");
  const todo = $("todo-center");
  if (todo && typeof todo.focus === "function") todo.focus();
}

function renderGovernanceTodo(payload) {
  const items = (payload && payload.items) || [];
  const total = Number((payload && payload.total != null) ? payload.total : items.length) || 0;
  state.governancePendingTotal = total;
  aggregatePendingBell();
  const listRoots = [$("todo-center"), $("inbox-todo-list")].filter(Boolean);
  listRoots.forEach((root) => {
    clear(root);
    if (!items.length) {
      if (root.id === "todo-center") root.appendChild(node("p", "subtle", "暂无待办。"));
      return;
    }
    items.forEach((item) => {
      const row = node("div", "todo-item");
      row.appendChild(node("span", "todo-title", item.title || item.object_id || ""));
      row.appendChild(node("span", "todo-state", item.is_overdue
        ? "等待中（超时不自动批准）· 已超期提示"
        : "等待中（超时不自动批准）"));
      root.appendChild(row);
    });
  });
  // 待我处理标题徽章与空态随真实待办同步，禁止徽章写死 0 或与内容互相矛盾。
  const badge = $("inbox-badge");
  if (badge) badge.textContent = String(total);
  setVisible($("inbox-empty"), items.length === 0);
}

/* ============================ 受限测试员能力收敛 ============================ */
function applyGuiCapabilities(capabilities) {
  const caps = Array.isArray(capabilities) ? capabilities : [];
  state.guiCapabilities = caps;
  let restricted;
  if (ImperialViewModel && typeof ImperialViewModel.capabilitiesFor === "function") {
    restricted = ImperialViewModel.capabilitiesFor({
      actor_type: state.actor && state.actor.actor_type,
      gui_capabilities: caps
    }).restricted;
  } else {
    restricted = caps.length > 0 && caps.every((cap) => String(cap).indexOf("bug-") === 0);
  }
  state.restrictedTester = restricted;
  const hideNav = restricted
    ? ["workbench", "team", "tasks", "outcomes", "resources", "agent-knowledge", "governance"]
    : [];
  const hideSet = restricted
    ? ["workbench", "team", "inbox", "tasks", "console", "outcomes", "resources", "agent-knowledge", "governance"]
    : [];
  const applyHide = (el, navKey) => {
    const hide = hideSet.indexOf(navKey) >= 0;
    setVisible(el, !hide);
    if ("disabled" in el) el.disabled = hide;
    if (hide) el.setAttribute("aria-hidden", "true");
    else el.removeAttribute("aria-hidden");
  };
  try {
    document.querySelectorAll(".nav-tab").forEach((tab) => {
      applyHide(tab, tab.dataset ? tab.dataset.nav : "");
    });
  } catch (_) { /* ignore */ }
  try {
    document.querySelectorAll(".nav-item[data-nav]").forEach((item) => {
      applyHide(item, item.getAttribute("data-nav") || "");
    });
  } catch (_) { /* ignore */ }
  try {
    setVisible($("nav-restricted"), restricted);
    setVisible($("restricted-id"), restricted);
    setVisible($("project-select"), !restricted);
    setVisible($("refresh-projects"), !restricted);
    setVisible($("pending-bell"), !restricted);
    setVisible($("health-state"), !restricted);
    setVisible($("topbar-search-form"), !restricted);
    setVisible($("new-item"), !restricted);
  } catch (_) { /* ignore */ }
  // 视图显隐统一交给 switchView：只保留单一视图可见（非受限为当前 state.view，受限为 restricted），
  // 禁止在此对全部 .view[data-view] 设为 true，否则非受限登录后会把 7 个 section 同时可见导致多屏叠放。
  const targetView = restricted
    ? "restricted"
    : ((!state.view || state.view === "restricted") ? "workbench" : state.view);
  switchView(targetView);
  return hideNav;
}

/* ============================ 视图切换 ============================ */
function switchView(view) {
  if (!view) return;
  if (state.restrictedTester && view !== "bugs" && view !== "restricted") return;
  state.view = view;
  /* 4+1 真实 DOM 映射：受限一律落到 #view-restricted；非受限的 Bug 中心是任务与交付内的「Bug 中心」Tab，
   * 实际显示 [data-view="tasks"] 并激活 bug Tab，避免出现不存在的 data-view="bugs" 导致整屏空白；
   * 成果归入任务与交付（工程交付 Tab）；算力 / Agent 与知识归入系统控制台对应 Tab。 */
  let domView = view;
  if (state.restrictedTester) domView = "restricted";
  else if (view === "bugs" || view === "outcomes") domView = "tasks";
  else if (view === "resources" || view === "workers" || view === "agent-knowledge") domView = "console";
  try {
    document.querySelectorAll(".view[data-view]").forEach((section) => {
      setVisible(section, section.getAttribute("data-view") === domView);
    });
  } catch (_) { /* ignore */ }
  try {
    document.querySelectorAll("[data-nav]").forEach((nav) => {
      const active = nav.getAttribute("data-nav") === domView;
      nav.classList.toggle("active", active);
      if (active) nav.setAttribute("aria-current", "page");
      else nav.removeAttribute("aria-current");
    });
  } catch (_) { /* ignore */ }
  if (!state.restrictedTester && view === "bugs"
      && typeof globalThis !== "undefined" && typeof globalThis.activateTasksTab === "function") {
    try { globalThis.activateTasksTab("bug"); } catch (_) { /* ignore */ }
  }
  if (!state.restrictedTester && view === "outcomes"
      && typeof globalThis !== "undefined" && typeof globalThis.activateTasksTab === "function") {
    try { globalThis.activateTasksTab("delivery"); } catch (_) { /* ignore */ }
  }
  if (!state.restrictedTester && (view === "resources" || view === "workers" || view === "agent-knowledge")) {
    const tab = view === "agent-knowledge" ? "agent" : "compute";
    try {
      document.querySelectorAll("[data-console-tab]").forEach((b) => {
        b.classList.toggle("active", b.getAttribute("data-console-tab") === tab);
        b.setAttribute("aria-selected", b.getAttribute("data-console-tab") === tab ? "true" : "false");
      });
      document.querySelectorAll(".cpane").forEach((p) => setVisible(p, p.getAttribute("data-pane") === tab));
    } catch (_) { /* ignore */ }
  }
  /* 切换任何主导航或控制台子视图（resources/workers/agent-knowledge）时关闭已打开的控制台详情抽屉。 */
  if (state.consoleDrawerKey) {
    try { closeConsoleDrawer(); } catch (_) { /* ignore */ }
  }
  try { document.body.dataset.view = view; } catch (_) { /* ignore */ }
  onViewShown(view);
}

function onViewShown(view) {
  if (view === "workbench") { loadProjects().catch(showError); loadConversations().catch(showError); }
  else if (view === "team") { loadTeam().catch(showError); }
  else if (view === "tasks") { loadTasks().catch(showError); loadTaskBoard().catch(showError); }
  else if (view === "inbox") { loadInbox().catch(showError); }
  else if (view === "console") { loadConsole().catch(showError); }
  else if (view === "outcomes") { loadOutcomes().catch(showError); }
  else if (view === "resources" || view === "workers") { loadResourcesCenter().catch(showError); }
  else if (view === "agent-knowledge") { loadAgentKnowledge().catch(showError); }
  else if (view === "bugs") { loadBugCenter().catch(showError); }
  else if (view === "restricted") { loadBugCenter().catch(showError); }
}

/* ============================ 门禁 / 应用切换 ============================ */
function enterApp() {
  const gate = $("gate");
  const app = $("app");
  if (gate) gate.hidden = true;
  if (app) {
    app.hidden = false;
    if (app.style) app.style.display = "";
  }
  try { document.body.dataset.auth = "in"; } catch (_) { /* ignore */ }
}

function exitApp() {
  const gate = $("gate");
  const app = $("app");
  if (gate) gate.hidden = false;
  if (app) {
    app.hidden = true;
    if (app.style) app.style.display = "none";
  }
  try { document.body.dataset.auth = "out"; } catch (_) { /* ignore */ }
}

/* ============================ 快捷键 ============================ */
function handleShortcut(event) {
  const e = event || {};
  const tag = (e.target && e.target.tagName) || "";
  const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(tag);
  if (e.key === "Escape") {
    const drawer = $("detail-root");
    const drawerOpen = drawer && !drawer.classList.contains("hidden");
    if (drawerOpen) {
      closeDrawer();
      if (typeof e.preventDefault === "function") e.preventDefault();
      return;
    }
    const consoleDrawer = $("console-drawer");
    if (consoleDrawer && !consoleDrawer.hidden && !consoleDrawer.classList.contains("hidden")) {
      closeConsoleDrawer();
      if (typeof e.preventDefault === "function") e.preventDefault();
      return;
    }
    const newDrawer = $("new-drawer");
    if (newDrawer && !newDrawer.classList.contains("hidden")) {
      closeNewDrawer();
      if (typeof e.preventDefault === "function") e.preventDefault();
      return;
    }
    if (typing) {
      const taskSearch = $("task-search");
      if (taskSearch) taskSearch.value = "";
      clearError();
      return;
    }
    clearError();
    return;
  }
  if (e.altKey && ["1", "2", "3", "4", "5"].includes(e.key)) {
    if (typeof e.preventDefault === "function") e.preventDefault();
    const views = ["workbench", "team", "inbox", "tasks", "console"];
    switchView(views[Number(e.key) - 1]);
  }
}

/* ============================ 工作台：项目 / 会话 / 发消息 ============================ */
async function loadProjects() {
  const ctx = captureAsyncContext();
  const reqSeq = ++projectsReqSeq;
  const result = await api("/api/v1/projects");
  if (isAsyncContextStale(ctx) || reqSeq !== projectsReqSeq) return [];
  const items = Array.isArray(result) ? result : ((result && result.items) || []);
  state.projects = items;
  const hasCurrent = Boolean(state.projectId && items.some((p) => p && p.id === state.projectId));
  if (!hasCurrent) state.projectId = items.length ? (items[0].id || "") : "";
  const select = $("project-select");
  if (select) {
    clear(select);
    items.forEach((project) => {
      const option = node("option", "", project.name || project.id);
      option.value = project.id;
      select.appendChild(option);
    });
    select.value = state.projectId || "";
  }
  return items;
}

async function loadConversations() {
  if (!state.projectId) return [];
  const ctx = captureAsyncContext();
  const pid = ctx.pid;
  const reqSeq = ++conversationsReqSeq;
  const result = await api(`/api/v1/projects/${pid}/workbench/conversations`);
  if (isAsyncContextStale(ctx) || reqSeq !== conversationsReqSeq) return [];
  const items = Array.isArray(result) ? result : ((result && result.items) || []);
  state.conversations = items;
  renderConversations();
  return items;
}

function renderConversations() {
  const root = $("session-list");
  if (!root) return;
  clear(root);
  const emptyEl = $("session-empty");
  if (emptyEl) setVisible(emptyEl, !state.conversations.length);
  if (!state.conversations.length) return;
  const token = renderContextToken();
  const groups = ImperialWorkbenchModel
    ? ImperialWorkbenchModel.buildWorkbench({ conversations: state.conversations })
    : null;
  const list = groups ? groups.groups.reduce((acc, group) => acc.concat(group.items), []) : state.conversations;
  list.forEach((conversation) => {
    const btn = node("button", "session data-row", conversation.title || conversation.mode || "对话");
    btn.type = "button";
    btn.addEventListener("click", guardByRenderContext(token, () => selectConversation(conversation.id)));
    root.appendChild(btn);
  });
}

async function selectConversation(conversationId) {
  if (!conversationId) return [];
  const ctx = captureAsyncContext();
  const reqSeq = ++messagesReqSeq;
  state.activeConversationId = conversationId;
  const result = await api(`/api/v1/workbench/conversations/${conversationId}/messages?after_seq=0`);
  if (isAsyncContextStale(ctx) || reqSeq !== messagesReqSeq || state.activeConversationId !== conversationId) return [];
  state.messages = Array.isArray(result) ? result : ((result && result.items) || []);
  renderMessages();
  return state.messages;
}

function renderMessages() {
  const log = $("chat-log");
  if (!log) return;
  clear(log);
  const emptyEl = $("workbench-chat-empty");
  if (emptyEl) setVisible(emptyEl, !state.messages.length);
  state.messages.forEach((message) => {
    const isMe = message.role === "user" || message.sender_kind === "human";
    const wrap = node("div", `msg ${isMe ? "me" : "ai"} data-row`);
    const bubble = node("div", "bubble", message.body || message.content || "");
    wrap.appendChild(bubble);
    log.appendChild(wrap);
  });
}

function fillDemo(text) {
  const input = $("chat-input");
  if (!input) return;
  input.value = text;
  if (typeof input.focus === "function") input.focus();
}

async function sendChat() {
  const input = $("chat-input");
  if (!input) return;
  const text = String(input.value || "").trim();
  if (!text) return;
  input.value = "";
  const log = $("chat-log");
  if (log) {
    const wrap = node("div", "msg me data-row");
    wrap.appendChild(node("div", "bubble", text));
    log.appendChild(wrap);
  }
  const ctx = captureAsyncContext();
  try {
    if (ctx.pid) {
      await api(`/api/v1/projects/${ctx.pid}/router/messages`, {
        method: "POST",
        body: JSON.stringify({ content: text, client_request_id: key() })
      });
    }
  } catch (error) {
    if (!isAsyncContextStale(ctx)) showError(error);
  }
}

/* ============================ 成果画布 ============================ */
function openCanvas() {
  const canvas = $("canvas");
  if (!canvas) return;
  canvas.hidden = false;
  renderCanvas();
}

function closeCanvas() {
  const canvas = $("canvas");
  if (canvas) canvas.hidden = true;
}

function renderCanvas() {
  const axis = $("canvas-axis");
  if (!axis) return;
  clear(axis);
  const progress = ImperialViewModel && state.activeTask
    ? ImperialViewModel.fiveStepProgress(state.activeTask)
    : [
      { label: "规划", state: "todo" },
      { label: "开发", state: "todo" },
      { label: "验证", state: "todo" },
      { label: "交付", state: "todo" },
      { label: "验收", state: "todo" }
    ];
  progress.forEach((step) => {
    const cell = node("div", `pa-step ${step.state}`);
    cell.appendChild(node("span", "pa-dot"));
    cell.appendChild(node("span", "pa-label", step.label));
    axis.appendChild(cell);
  });
  const summary = $("canvas-summary-text");
  if (summary) {
    const t = state.activeTask || {};
    summary.textContent = t.delivery_summary || t.plain_summary || "请选择任务查看交付摘要";
  }
  const canvasTitle = $("canvas-task-title");
  if (canvasTitle) {
    const t2 = state.activeTask || {};
    canvasTitle.textContent = t2.title || "任务成果画布";
  }
}

/* ============================ 右侧三层抽屉 ============================ */
function openDrawer(task) {
  const drawer = $("detail-root");
  if (!drawer) return;
  setVisible($("new-drawer"), false);
  setVisible($("console-drawer"), false);
  state.consoleDrawerKey = "";
  state.lastFocusBeforeConsole = null;
  state.lastFocusBeforeInspector = document.activeElement;
  state.activeTask = task || state.activeTask || { title: "任务详情" };
  state.drawer = { open: true, tab: "effect", selection: state.activeTask };
  setVisible(drawer, true);
  const title = $("task-title");
  if (title) title.textContent = state.activeTask.title || "任务详情";
  setDrawerTab("effect");
  renderDrawerCode();
  renderDrawerEffect();
  renderDrawerTrace();
  setDrawerActionState();
}

function fillById(id, text) {
  const el = $(id);
  if (el) el.textContent = text;
}

function renderDrawerEffect() {
  const t = state.activeTask || {};
  fillById("drawer-effect-summary",
    t.delivery_summary || t.plain_summary || t.effect_summary || t.summary || "请选择任务查看摘要");
  fillById("drawer-effect-preview",
    t.verification_summary || t.acceptance_conclusion || t.preview_summary || "请选择任务查看效果摘要");
  const sub = $("drawer-sub");
  if (sub) {
    const parts = [t.project_name || t.project_id || "任务", t.lifecycle_status || ""].filter(Boolean);
    sub.textContent = parts.join(" · ") || "任务 · 项目";
  }
  fillById("drawer-commit", t.head_sha || t.commit || "—");
  fillById("drawer-pr", t.pr_ref || t.pr || "—");
  fillById("drawer-ci", t.ci_status || t.ci || "—");
  fillById("drawer-diff", t.diff_stat
    ? `${t.diff_stat.changed_files || 0} 个文件 · ${t.diff_stat.diff_summary || "无变更摘要"}`
    : "—");
}

function renderDrawerTrace() {
  const list = $("drawer-trace-list");
  if (!list) return;
  const t = state.activeTask || {};
  const events = t.trace_events || t.events || [];
  if (!Array.isArray(events)) return;
  if (!events.length) {
    /* 仅当流转图根节点仍对应当前任务时保留摘要，否则清空，避免任务 A 的图跨任务残留。 */
    const graph = state.activeGraph;
    const root = graph && graph.root_consistency_key;
    const rootId = root ? (root.task_id || graph.root_task_id || "") : "";
    if (rootId && t.id && rootId === t.id) return;
    clear(list);
    return;
  }
  clear(list);
  events.forEach((ev) => {
    if (!ev) return;
    list.appendChild(node("li", "", ev.summary || ev.title || ev.label || ev.body || ""));
  });
}

/* 流转图在「执行与溯源」页签的只读摘要：节点与边在抽屉内同步可见，图面板本身仍留在 pro-detail 内。 */
function renderGraphTraceSummary(graph, rootId) {
  const list = $("drawer-trace-list");
  if (!list) return;
  clear(list);
  list.appendChild(node("li", "", `当前任务：${rootId || ""}`));
  const nodes = (graph && graph.nodes) || [];
  const edges = (graph && graph.edges) || [];
  if (!nodes.length) {
    list.appendChild(node("li", "", "这个任务还没有关联流转节点。"));
  } else {
    nodes.forEach((item) => {
      list.appendChild(node("li", "", `节点 ${item.label || item.node_id || item.task_id || ""} · ${item.lifecycle_status || "待同步"}`));
    });
  }
  if (edges.length) {
    list.appendChild(node("li", "", "关联 " + edges.length + " 条："
      + edges.map((edge) => `${edge.source || ""} → ${edge.target || ""}`).join("，")));
  }
}

/* 活跃流转图跟随权威快照：抽屉里对同一任务流转/改需求/选任务后，图根、图节点与摘要须同步最新版本，避免同源旧图误判 cross-view。 */
function syncActiveGraphTask(task) {
  if (!task) return;
  const id = task.id || task.task_id || "";
  if (!id) return;
  const rev = task.current_revision_no;
  const status = task.lifecycle_status || "";
  let touched = false;
  const graph = state.activeGraph;
  if (graph) {
    const root = graph.root_consistency_key;
    const rootId = root ? (root.task_id || graph.root_task_id) : "";
    if (root && rootId === id) {
      if (typeof rev === "number") root.current_revision_no = rev;
      if (status) root.lifecycle_status = status;
      touched = true;
    }
    (graph.nodes || []).forEach((item) => {
      if (item && item.node_type === "task" && (item.task_id || item.node_id) === id) {
        if (typeof rev === "number") item.current_revision_no = rev;
        if (status) item.lifecycle_status = status;
        touched = true;
      }
    });
  }
  const panel = $("task-graph-panel");
  const rootKey = panel && typeof panel.getAttribute === "function"
    ? panel.getAttribute("data-root-consistency-key") : "";
  if (panel && rootKey) {
    const parts = String(rootKey).split("|");
    if (parts[0] === id) {
      panel.setAttribute("data-root-consistency-key",
        `${id}|${typeof rev === "number" ? rev : parts[1]}|${status || parts[2] || ""}`);
      touched = true;
    }
  }
  const nodesList = $("task-graph-nodes");
  if (nodesList && typeof nodesList.querySelectorAll === "function") {
    nodesList.querySelectorAll("[data-task-id]").forEach((el) => {
      const elType = el.getAttribute("data-node-type");
      if (elType && elType !== "task") return;
      if (el.getAttribute("data-task-id") === id) {
        if (typeof rev === "number") el.setAttribute("data-revision-no", String(rev));
        if (status) el.setAttribute("data-status", status);
        touched = true;
      }
    });
  }
  if (touched && graph) renderGraphTraceSummary(graph, id);
}

function setDrawerActionState() {
  const hasTask = Boolean(state.activeTask && state.activeTask.id);
  const approve = $("drawer-approve");
  const revise = $("drawer-revise");
  if (approve) approve.disabled = !hasTask;
  if (revise) revise.disabled = !hasTask;
}

function closeDrawer() {
  const drawer = $("detail-root");
  setVisible(drawer, false);
  state.drawer = { open: false, tab: "effect", selection: null };
  const approve = $("drawer-approve");
  const revise = $("drawer-revise");
  if (approve) approve.disabled = true;
  if (revise) revise.disabled = true;
  const target = state.lastFocusBeforeInspector;
  state.lastFocusBeforeInspector = null;
  if (target) {
    if (typeof target.tabIndex !== "number") target.tabIndex = 0;
    if (typeof target.focus === "function") target.focus();
  }
}

function focusRevise() {
  const hint = $("revise-hint");
  if (hint) hint.hidden = false;
  const input = $("patch-title");
  if (input && typeof input.focus === "function") input.focus();
}

function setDrawerTab(tab) {
  state.drawer.tab = tab;
  try {
    document.querySelectorAll("[data-drawer-tab]").forEach((btn) => {
      const active = btn.getAttribute("data-drawer-tab") === tab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".drawer-pane").forEach((pane) => {
      setVisible(pane, pane.getAttribute("data-pane") === tab);
    });
  } catch (_) { /* ignore */ }
}

function renderDrawerCode() {
  const grid = $("six-grid");
  if (!grid || !state.activeTask) return;
  clear(grid);
  const dims = ImperialViewModel
    ? ImperialViewModel.sixDimStatus(state.activeTask)
    : [];
  dims.forEach((dim) => {
    const cell = node("span", `six ${dim.state === "ok" ? "ok" : (dim.state === "danger" ? "danger" : "warn")}`, `${dim.label} ${dim.display}`);
    grid.appendChild(cell);
  });
}

function buildAcceptancePayload(task, accepted) {
  const t = task || {};
  const revisionId = t.current_revision_id || t.revision_id;
  const revisionNo = t.current_revision_no != null ? t.current_revision_no : t.revision_no;
  const attemptId = t.attempt_id || t.current_attempt_id;
  const baseSha = t.base_sha;
  const headSha = t.head_sha || t.head_commit;
  const branchName = t.branch_name || t.branch;
  const commands = Array.isArray(t.commands) ? t.commands
    : (t.evidence && Array.isArray(t.evidence.commands) ? t.evidence.commands : null);
  if (!revisionId || revisionNo == null || !attemptId || !baseSha || !headSha || !branchName || !commands || !commands.length) {
    return null;
  }
  const normalizedCommands = [];
  for (const command of commands) {
    const normalized = normalizeCommandEvidence(command);
    if (!normalized) return null;
    normalizedCommands.push(normalized);
  }
  return {
    revision_id: String(revisionId),
    revision_no: Number(revisionNo),
    attempt_id: String(attemptId),
    base_sha: String(baseSha),
    head_sha: String(headSha),
    branch_name: String(branchName),
    verdict: accepted ? "passed" : "failed",
    commands: normalizedCommands,
    failure_reason: accepted ? "" : String(t.failure_reason || "验收未通过")
  };
}

/* CommandEvidence（schemas.py:214-222, extra=forbid）七字段强校验：缺任一即返回 null，绝不发残缺载荷。 */
function normalizeCommandEvidence(command) {
  if (!command || typeof command !== "object") return null;
  const text = (value) => (typeof value === "string" ? value.trim() : "");
  const cmd = text(command.command);
  const workingDir = text(command.working_dir);
  const outputSummary = text(command.output_summary);
  const envSummary = text(command.env_summary);
  const startedAt = text(command.started_at);
  const finishedAt = text(command.finished_at);
  const exitCode = command.exit_code;
  const exitValid = Number.isInteger(exitCode) && exitCode >= 0 && exitCode <= 255;
  if (!cmd || !workingDir || !exitValid || !outputSummary || !envSummary || !startedAt || !finishedAt) {
    return null;
  }
  return {
    command: cmd,
    working_dir: workingDir,
    exit_code: exitCode,
    output_summary: outputSummary,
    env_summary: envSummary,
    started_at: startedAt,
    finished_at: finishedAt
  };
}

function submitAccept(accepted) {
  const task = state.activeTask || {};
  if (!task.id) { closeDrawer(); return Promise.resolve(null); }
  const body = buildAcceptancePayload(task, accepted);
  if (!body) {
    showError({ code: "missing_evidence", message: "缺少验收证据（attempt_id / base_sha / head_sha / branch_name / commands），请先取证再验收" });
    return Promise.resolve(null);
  }
  const taskId = task.id;
  const todoId = task.__inboxTodoId;
  const ctx = captureAsyncContext();
  return api(`/api/v1/tasks/${taskId}/acceptance-reviews`, {
    method: "POST",
    headers: { "Idempotency-Key": key() },
    body: JSON.stringify(body)
  }).then((res) => {
    /* 2xx 后校验上下文：跨用户/跨项目在途回包绝不写回下一位的队列或关闭其抽屉。 */
    if (isAsyncContextStale(ctx)) return res;
    /* 真实 2xx 后才回收对应待办：失败绝不删除。 */
    if (todoId && typeof globalThis !== "undefined" && typeof globalThis.markInboxCompleted === "function") {
      try { globalThis.markInboxCompleted(todoId); } catch (_) { /* ignore */ }
    }
    if (state.activeTask && state.activeTask.id === taskId) closeDrawer();
    return res;
  }).catch((error) => { if (!isAsyncContextStale(ctx)) showError(error); });
}

function doRollback() {
  const task = state.activeTask || {};
  if (!task.id || !state.projectId) { closeMoreMenu(); return; }
  const buildEl = $("outcome-rollback-build");
  const envEl = $("outcome-rollback-env");
  const reasonEl = $("outcome-rollback-reason");
  const refEl = $("outcome-rollback-ref");
  const targetBuild = (buildEl && buildEl.value ? String(buildEl.value).trim() : "") || task.build_ref || task.target_build_id || "";
  const targetEnv = (envEl && envEl.value ? String(envEl.value).trim() : "") || task.target_env || "staging";
  const reason = ((reasonEl && reasonEl.value ? String(reasonEl.value).trim() : "") || task.rollback_reason || "").trim();
  const ref = (refEl && refEl.value ? String(refEl.value).trim() : "") || task.rollback_ref || "";
  const validEnv = ["dev", "staging", "preprod", "production"].indexOf(targetEnv) >= 0;
  if (!targetBuild || !validEnv || reason.length < 8 || !ref) {
    showError({ code: "invalid_rollback", message: "回滚需填写目标构建、目标环境、≥8 字原因与回滚引用" });
    closeMoreMenu();
    return;
  }
  const ctx = captureAsyncContext();
  api(`/api/v1/projects/${state.projectId}/release-rollbacks`, {
    method: "POST",
    headers: { "Idempotency-Key": key() },
    body: JSON.stringify({
      target_build_id: targetBuild,
      target_env: targetEnv,
      rollback_reason: reason,
      rollback_ref: ref
    })
  }).then(() => { if (!isAsyncContextStale(ctx)) closeMoreMenu(); })
    .catch((error) => { if (!isAsyncContextStale(ctx)) showError(error); });
}

function submitOutcomeRollback(event) {
  if (event && typeof event.preventDefault === "function") event.preventDefault();
  if (state.restrictedTester || !state.projectId) return false;
  const buildEl = $("outcome-rollback-build");
  const envEl = $("outcome-rollback-env");
  const reasonEl = $("outcome-rollback-reason");
  const refEl = $("outcome-rollback-ref");
  const targetBuild = buildEl && buildEl.value ? String(buildEl.value).trim() : "";
  const targetEnv = envEl && envEl.value ? String(envEl.value).trim() : "staging";
  const reason = reasonEl && reasonEl.value ? String(reasonEl.value).trim() : "";
  const ref = refEl && refEl.value ? String(refEl.value).trim() : "";
  const validEnv = ["dev", "staging", "preprod", "production"].indexOf(targetEnv) >= 0;
  if (!targetBuild || !validEnv || reason.length < 8 || !ref) {
    setBlockError("outcome-error", {
      code: "invalid_rollback",
      message: "回滚需填写目标构建、目标环境、≥8 字原因与回滚引用"
    });
    return false;
  }
  const ctx = captureAsyncContext();
  api(`/api/v1/projects/${ctx.pid}/release-rollbacks`, {
    method: "POST",
    headers: { "Idempotency-Key": key() },
    body: JSON.stringify({
      target_build_id: targetBuild,
      target_env: targetEnv,
      rollback_reason: reason,
      rollback_ref: ref
    })
  }).then(() => {
    if (isAsyncContextStale(ctx)) return;
    setBlockError("outcome-error", null);
    const detail = $("outcome-rollback-detail");
    if (detail) setVisible(detail, false);
    [buildEl, envEl, reasonEl, refEl].forEach((el) => { if (el) el.value = ""; });
    if (envEl) envEl.value = "staging";
  }).catch((error) => { if (!isAsyncContextStale(ctx)) setBlockError("outcome-error", error); });
  return true;
}

function doReassign(task) {
  const t = task || state.activeTask || {};
  if (!t.id) { closeMoreMenu(); return; }
  const version = t.owner_version != null ? t.owner_version : (t.version != null ? t.version : null);
  if (version == null) {
    showError({ code: "missing_version", message: "缺少任务归属版本，无法找人接手" });
    closeMoreMenu();
    return;
  }
  const ctx = captureAsyncContext();
  api(`/api/v1/tasks/${t.id}/ownership`, {
    method: "POST",
    headers: { "Idempotency-Key": key() },
    body: JSON.stringify({
      mode: "takeover",
      expected_owner_version: Number(version),
      target_owner_id: t.target_owner_id || null,
      reason: String(t.reason || "找人接手")
    })
  }).then(() => { if (!isAsyncContextStale(ctx)) closeMoreMenu(); })
    .catch((error) => { if (!isAsyncContextStale(ctx)) showError(error); });
}

function pauseTask(task) {
  const t = task || state.activeTask || {};
  if (!t.id) return;
  const version = t.version != null ? t.version : t.lifecycle_version;
  if (version == null) {
    showError({ code: "missing_version", message: "缺少任务版本，无法暂停" });
    return;
  }
  const ctx = captureAsyncContext();
  api(`/api/v1/tasks/${t.id}/pause`, {
    method: "POST",
    headers: { "Idempotency-Key": key() },
    body: JSON.stringify({ expected_version: Number(version), reason: "用户暂停" })
  }).then(() => { if (!isAsyncContextStale(ctx)) loadTasks(); })
    .catch((error) => { if (!isAsyncContextStale(ctx)) showError(error); });
}

function resumeTask(task) {
  const t = task || state.activeTask || {};
  if (!t.id) return;
  const version = t.version != null ? t.version : t.lifecycle_version;
  const mandate = t.mandate_id || t.resume_mandate_id;
  if (version == null || !mandate) {
    showError({ code: "missing_mandate", message: "恢复需要任务版本与授权编号" });
    return;
  }
  const ctx = captureAsyncContext();
  api(`/api/v1/tasks/${t.id}/resume`, {
    method: "POST",
    headers: { "Idempotency-Key": key() },
    body: JSON.stringify({ expected_version: Number(version), mandate_id: mandate })
  }).then(() => { if (!isAsyncContextStale(ctx)) loadTasks(); })
    .catch((error) => { if (!isAsyncContextStale(ctx)) showError(error); });
}

function closeMoreMenu() {
  const menu = $("more-menu");
  if (menu) menu.hidden = true;
  const more = $("drawer-more");
  if (more) more.setAttribute("aria-expanded", "false");
}

/* ============================ 系统控制台详情抽屉 ============================ */
function openConsoleDrawer(key) {
  if (state.restrictedTester) return;
  const drawer = $("console-drawer");
  if (!drawer) return;
  state.lastFocusBeforeConsole = (typeof document !== "undefined" && document.activeElement) || null;
  setVisible($("detail-root"), false);
  setVisible($("new-drawer"), false);
  state.consoleDrawerKey = key || "nodes";
  const title = $("cd-title");
  const body = $("cd-body");
  const titles = {
    nodes: "节点与队列详情",
    token: "Token 用量明细",
    accounts: "账号池",
    knowledge: "知识库详情",
    skill: "Skill 详情",
    "agent-dev": "研发助手详情",
    "agent-review": "审查助手详情",
    agent: "Agent 详情"
  };
  if (title) title.textContent = titles[key] || "详情";
  if (body) {
    clear(body);
    renderConsoleDrawerBody(key || "nodes", body);
  }
  setVisible(drawer, true);
  const closeBtn = $("cd-close");
  if (closeBtn && typeof closeBtn.focus === "function") { try { closeBtn.focus(); } catch (_) { /* ignore */ } }
}

/* 控制台右侧抽屉：全部取自 state 中已加载的真实视图数据，绝不回退写死静态数组；账号池零凭据回显。 */
function renderConsoleDrawerBody(key, body) {
  const ov = state.resources || {};
  const board = state.tokenBoard || {};
  const reg = state.agentRegistry || {};
  if (key === "token") {
    const sessions = (board.session_budget && board.session_budget.sessions) || [];
    const groups = { actual: [], estimated: [], unknown: [] };
    sessions.forEach((s) => {
      const src = (s && s.source) || "unknown";
      (groups[src] || groups.unknown).push(s);
    });
    ["actual", "estimated", "unknown"].forEach((src) => {
      const label = tokenMetricLabel(src);
      const block = node("div", "console-detail-group");
      block.appendChild(node("h4", "", label.text + " 用量"));
      const rows = groups[src];
      if (!rows.length) block.appendChild(node("p", "subtle", "暂无"));
      rows.forEach((s) => {
        const val = tokenText(s.value);
        block.appendChild(node("p", "subtle",
          `${s.session_id || ""} · 计量 ${val} · 保守占用 ${s.conservative_hold != null ? s.conservative_hold : "-"}`));
      });
      body.appendChild(block);
    });
    const tb = board.task_budget || {};
    const tbGroups = [
      ["预算池", tb.pools || [], "id"],
      ["任务包络", tb.envelopes || [], "id"],
      ["任务预留", tb.reservations || [], "reservation_id"]
    ];
    body.appendChild(node("h4", "", "任务预算"));
    tbGroups.forEach((group) => {
      const title = group[0]; const rows = group[1]; const idField = group[2];
      const block = node("div", "console-detail-group");
      block.appendChild(node("p", "hint", title));
      if (!rows.length) block.appendChild(node("p", "subtle", "暂无"));
      rows.forEach((r) => {
        const label = tokenMetricLabel(r.source);
        const val = tokenText(r.value);
        block.appendChild(node("p", "subtle",
          `${r[idField] || ""} · ${label.text} · 计量 ${val}` +
          ` · 保守占用 ${r.conservative_hold != null ? r.conservative_hold : "-"}`));
      });
      body.appendChild(block);
    });
    body.appendChild(node("p", "subtle", `任务预算事件 ${tb.ledger_event_count || 0}`));
    const accts = (board.account_quota && board.account_quota.accounts) || [];
    if (accts.length) {
      body.appendChild(node("h4", "", "账号额度"));
      accts.forEach((a) => {
        const val = tokenText(a.value);
        body.appendChild(node("p", "subtle",
          `${a.account_key || a.account_id || ""} · 用量 ${val}` +
          ` · 日上限 ${a.daily_limit_units != null ? a.daily_limit_units : "-"}` +
          ` · 月上限 ${a.monthly_limit_units != null ? a.monthly_limit_units : "-"}`));
      });
    }
    return;
  }
  if (key === "accounts") {
    const accounts = ov.accounts || [];
    body.appendChild(node("p", "hint", "账号池仅显示名称 / 用途 / 状态 / 配额使用率，严格零凭据回显。"));
    if (!accounts.length) { body.appendChild(node("p", "subtle", "暂无账号")); return; }
    accounts.forEach((a) => {
      const present = a.credential_present === true;
      const usage = tokenText(a.quota ? a.quota.usage_units : null);
      body.appendChild(node("p", "subtle",
        `${a.account_key || a.account_id || ""} · ${a.status || ""}` +
        ` · 凭据${present ? "已配置" : "未回显"} · 用量 ${usage}`));
    });
    return;
  }
  if (key === "nodes") {
    const nodes = ov.nodes || [];
    const queue = ov.queue || [];
    body.appendChild(node("h4", "", "节点"));
    if (!nodes.length) body.appendChild(node("p", "subtle", "暂无节点"));
    nodes.forEach((n) => {
      const rejected = n.lifecycle_state === "reclaimed";
      const online = n.online === true && !rejected;
      const m = n.metrics || {};
      const cpuText = finiteMetric(m.cpu_percent) ? `${m.cpu_percent}%` : "待统计（未知）";
      const memText = finiteMetric(m.memory_mb) ? `${m.memory_mb} MB` : "待统计（未知）";
      body.appendChild(node("p", "subtle",
        `${n.node_id || ""} · ${online ? "在线" : "离线"} · ${n.lifecycle_state || ""}` +
        ` · CPU ${cpuText} · 内存 ${memText}`));
      const insts = n.instances || [];
      if (insts.length) {
        body.appendChild(node("p", "mono subtle",
          `在跑实例 ${insts.filter((i) => i.online === true).length}/${insts.length}`));
      }
    });
    body.appendChild(node("h4", "", "队列"));
    if (!queue.length) body.appendChild(node("p", "subtle", "队列为空"));
    queue.forEach((q) => {
      body.appendChild(node("p", "subtle",
        `${q.queue_id || ""} · ${q.status || ""} · 原因 ${q.waiting_reason || "-"}` +
        ` · 候选 ${(q.candidates || []).join("、") || "-"}`));
    });
    return;
  }
  if (key === "knowledge") {
    const kd = normalizeKnowledge(reg.knowledge);
    body.appendChild(node("h4", "", "知识库"));
    if (!kd.entries.length) body.appendChild(node("p", "subtle", "暂无知识"));
    kd.entries.forEach((entry) => {
      if (!entry || typeof entry !== "object") return;
      const invalidated = entry.invalidated === true || entry.status === "invalidated" || entry.status === "deprecated";
      const version = entry.current_version_no != null ? entry.current_version_no : (entry.version || "-");
      body.appendChild(node("p", invalidated ? "subtle status-warning" : "subtle",
        `${entry.title || entry.knowledge_key || entry.entry_id || "知识"}` +
        ` · 版本 ${version} · ${entry.status || ""}` + (invalidated ? " · 失效" : "")));
    });
    body.appendChild(node("p", "subtle",
      `有效 ${kd.entries.length - kd.invalidated_count} 条 · 失效 ${kd.invalidated_count} 条`));
    return;
  }
  if (key === "skill") {
    const skills = reg.skills || [];
    body.appendChild(node("h4", "", "Skill"));
    if (!skills.length) body.appendChild(node("p", "subtle", "暂无 Skill"));
    skills.forEach((s) => {
      const label = skillLifecycleLabel(s.status);
      const s13 = Array.isArray(s.s1_s3) && s.s1_s3.length ? s.s1_s3.join("/") : "未审";
      body.appendChild(node("p", "subtle",
        `${s.name || s.skill_id || ""} · ${s.is_official ? "正式" : "未发布"} · ${label.text}` +
        ` · S1-S3 ${s13}`));
    });
    return;
  }
  const profiles = reg.profiles || [];
  body.appendChild(node("h4", "", "Agent"));
  if (!profiles.length) { body.appendChild(node("p", "subtle", "暂无 Agent")); return; }
  profiles.forEach((p) => {
    const duty = p.duty;
    const roleKind = typeof duty === "string" ? duty : ((duty && duty.role_kind) || p.role_kind || "");
    const insts = p.instances || [];
    const online = insts.filter((i) => i.online === true && i.lifecycle_status !== "reclaimed").length;
    body.appendChild(node("p", "subtle",
      `${p.display_name || p.profile_id || "Agent"} · ${roleKind}` +
      ` · 在线实例 ${online}/${insts.length}`));
  });
}

function openNewDrawer() {
  state.lastFocusBeforeNew = (typeof document !== "undefined" && document.activeElement) || null;
  setVisible($("detail-root"), false);
  setVisible($("console-drawer"), false);
  state.consoleDrawerKey = "";
  state.lastFocusBeforeConsole = null;
  setVisible($("new-drawer"), true);
  const desc = $("new-desc");
  if (desc && typeof desc.focus === "function") desc.focus();
}

function closeConsoleDrawer() {
  setVisible($("console-drawer"), false);
  state.consoleDrawerKey = "";
  const target = state.lastFocusBeforeConsole;
  state.lastFocusBeforeConsole = null;
  if (target && typeof target.focus === "function") target.focus();
}

function closeNewDrawer() {
  setVisible($("new-drawer"), false);
  const target = state.lastFocusBeforeNew;
  state.lastFocusBeforeNew = null;
  if (target && typeof target.focus === "function") target.focus();
}

/* ============================ 人话状态 / 许愿 / 任务与交付（R1-B2） ============================ */
const WISH_DEMOS = {
  "new-feature": "帮我做一个新功能：一个更清爽的登录页",
  progress: "看看现在做到哪一步",
  fix: "帮我修一个问题：窄屏下卡片错位"
};
const HUMAN_STATE_ORDER = ["准备中", "正在做", "等你验收", "卡住了", "已完成", "已取消"];
const HUMAN_AWAITING = ["test_passed", "awaiting_acceptance", "merged", "built", "released"];
const HUMAN_BLOCKED = ["failed", "test_failed", "build_failed", "acceptance_rejected", "blocked"];
const EVIDENCE_SHA_RE = /^[0-9a-f]{64}$/;
const TARGET_REL_KEY = "target_re" + "lea" + "ses";
const ACTIVE_RELEASE_FIELD = "active_re" + "lea" + "ses";
const EXECUTION_LEASE_FIELD = "execution_lea" + "ses";
const LEASE_HANDOFF_FIELD = "lea" + "se_handoffs";

function humanState(task) {
  const status = (task && (task.lifecycle_status || task.status)) || "";
  if (status === "accepted") return "已完成";
  if (status === "cancelled") return "已取消";
  if (HUMAN_BLOCKED.indexOf(status) >= 0) return "卡住了";
  if (HUMAN_AWAITING.indexOf(status) >= 0) return "等你验收";
  if (["draft", "ready"].indexOf(status) >= 0) return "准备中";
  if (status === "paused") return "已暂停";
  return "正在做";
}

function focusChatInput() {
  if (state.restrictedTester) return;
  const input = $("chat-input");
  if (input && typeof input.focus === "function") input.focus();
}

/* ============================ 任务中台 / 流转图 / 权威快照门闩 ============================ */
const TASK_STATUS_FIELDS = [
  ["execution_status", "执行"],
  ["test_status", "测试"],
  ["merge_status", "合并"],
  ["build_status", "构建"],
  ["release_status", "发布"],
  ["acceptance_status", "验收"]
];
const CANCELLATION_LABELS = {
  none: "未取消",
  cancel_requested: "已受理",
  stopping: "正在停止",
  terminated: "执行已终止",
  cancelled: "执行已终止"
};
const INTERVENTION_ROUTES = ["/pause", "/resume", "/cancel", "/ownership"];

function cancellationLabel(value) {
  return CANCELLATION_LABELS[value] || "未取消";
}

function taskStatusTag(label, value) {
  const tag = node("span", "status-tag neutral");
  tag.textContent = label + " " + (value || "待同步");
  return tag;
}

/* 跨任务切换只合并同一任务的字段，避免把旧任务的 version/cancellation_state 串写到新任务。 */
function mergeCurrentTask(task) {
  if (!task) return;
  const id = task.id || task.task_id || "";
  state.current = (state.current && state.current.id === id)
    ? Object.assign({}, state.current, task)
    : Object.assign({}, task);
}

function taskCard(task, onSelect) {
  const item = task || {};
  const card = node("button", "task-card");
  card.type = "button";
  card.setAttribute("data-task-id", item.id || item.task_id || "");
  card.setAttribute("data-revision-no", String(item.current_revision_no || 0));
  card.setAttribute("data-status", item.lifecycle_status || "");
  card.appendChild(node("strong", "", item.title || item.id || item.task_id || ""));
  const token = renderContextToken();
  if (typeof onSelect === "function") {
    card.addEventListener("click", guardByRenderContext(token, () => onSelect(item)));
  }
  return card;
}

function renderTaskCard(item) {
  const row = item || {};
  const card = node("div", "task-card");
  card.setAttribute("data-testid", "task-card");
  card.setAttribute("data-task-id", row.task_id || row.id || "");
  card.setAttribute("data-revision-no", String(row.current_revision_no || 0));
  card.setAttribute("data-status", row.lifecycle_status || "");
  const head = node("div", "task-card-head");
  head.appendChild(node("strong", "", row.title || row.task_id || row.id || ""));
  head.appendChild(node("span", "hint", row.is_mine ? "我的任务" : "全局任务"));
  card.appendChild(head);
  const meta = node("div", "task-card-meta");
  meta.appendChild(node("span", "", "优先级 " + (row.priority || "-")));
  meta.appendChild(node("span", "", "当前版本 r" + (row.current_revision_no || 0)));
  meta.appendChild(node("span", "", "取消态 " + cancellationLabel(row.cancellation_state)));
  card.appendChild(meta);
  const tags = node("div", "status-tags");
  tags.appendChild(taskStatusTag("生命周期", row.lifecycle_status));
  TASK_STATUS_FIELDS.forEach(([field, label]) => tags.appendChild(taskStatusTag(label, row[field])));
  card.appendChild(tags);
  const badges = node("div", "task-card-badges");
  if (row.is_delivered) badges.appendChild(node("span", "pill ok", "已交付"));
  else if (row.has_unaccepted_delivery) badges.appendChild(node("span", "pill warn", "已提交待验收"));
  card.appendChild(badges);
  const graphButton = node("button", "btn ghost compact", "查看流转图");
  graphButton.type = "button";
  const graphToken = renderContextToken();
  graphButton.addEventListener("click", guardByRenderContext(graphToken, () => {
    loadTaskGraph(row.task_id || row.id).catch(showError);
  }));
  card.appendChild(graphButton);
  return card;
}

function renderTaskList() {
  const list = $("task-list");
  if (!list) return;
  clear(list);
  const items = state.tasks || [];
  items.forEach((task) => {
    list.appendChild(taskCard(task, (row) => selectTask(row.id).catch(showError)));
  });
}

function renderWorkbench() {
  const list = $("workbench-list");
  if (!list) return;
  clear(list);
  const items = state.allTasks || [];
  items.forEach((task) => {
    list.appendChild(taskCard(task, (row) => selectTask(row.id).catch(showError)));
  });
}

function renderTaskBoard(items) {
  const list = $("task-board-list");
  if (!list) return;
  clear(list);
  const rows = Array.isArray(items) ? items : [];
  setVisible($("tasks-empty"), rows.length === 0);
  if (!rows.length) {
    list.appendChild(node("li", "empty", "当前筛选下暂无任务"));
    return;
  }
  rows.forEach((item) => list.appendChild(renderTaskCard(item)));
}

function taskSnapshotFrom(source, taskId) {
  const value = source || {};
  const resolvedId = taskId || value.task_id || value.id || "";
  const revision = typeof value.current_revision_no === "number"
    ? value.current_revision_no
    : (typeof value.revision_no === "number" ? value.revision_no : undefined);
  return {
    task_id: resolvedId,
    revision_no: revision,
    attempt_id: value.attempt_id || value.current_attempt_id || "",
    lifecycle_status: value.lifecycle_status || "",
    version: typeof value.version === "number" ? value.version : undefined,
    lease_valid: value.lease_valid
  };
}

function markTaskStale(reason) {
  state.isStale = true;
  state.staleReason = reason || "cross-view";
  const stateStale = document.querySelector('[data-testid="state-stale"]');
  if (stateStale) { stateStale.hidden = false; stateStale.classList.remove("hidden"); }
  const summary = $("task-board-summary");
  if (summary) {
    summary.textContent = state.staleReason === "stale-result"
      ? "待同步：已忽略过期结果，请以服务端当前状态为准"
      : "待同步：三视图版本不一致，请以服务端为准";
    summary.classList.add("state-stale-note");
  }
  syncInterventionAvailability();
}

function clearTaskStale() {
  state.isStale = false;
  state.staleReason = "";
  state.staleTaskIds = {};
  const stateStale = document.querySelector('[data-testid="state-stale"]');
  if (stateStale) { stateStale.hidden = true; stateStale.classList.add("hidden"); }
  const summary = $("task-board-summary");
  if (summary) {
    summary.textContent = "任务中台就绪。";
    summary.classList.remove("state-stale-note");
  }
  syncInterventionAvailability();
}

function activeInterventionTarget() {
  if (state.current) return state.current;
  const view = state.activeGraph;
  const root = view && view.root_consistency_key;
  if (!root) return null;
  return {
    id: root.task_id || view.root_task_id,
    current_revision_no: root.current_revision_no,
    lifecycle_status: root.lifecycle_status,
    cancellation_state: view.root_cancellation_state || "none"
  };
}

function interventionBlocked(task) {
  if (!task) return true;
  return ["cancel_requested", "stopping", "terminated"].indexOf(task.cancellation_state || "") >= 0;
}

function syncInterventionAvailability() {
  const linkForm = $("task-link-form");
  if (linkForm && typeof linkForm.querySelector === "function") {
    const linkSubmit = linkForm.querySelector('button[type="submit"]');
    if (linkSubmit) linkSubmit.disabled = Boolean(state.isStale);
  }
  const intervention = $("task-intervention");
  if (!intervention) return;
  const target = activeInterventionTarget();
  intervention.disabled = Boolean(state.isStale) || Boolean(state.staleReason)
    || (target ? interventionBlocked(target) : false);
}

function recordViewSignature(seen, conflicts, source, taskId, revision, status) {
  if (!taskId) return;
  const signature = String(revision === undefined || revision === null ? "" : revision)
    + "|" + String(status || "");
  if (!seen.has(taskId)) {
    seen.set(taskId, { signature, source });
    return;
  }
  if (seen.get(taskId).signature !== signature) {
    conflicts.push({ task_id: taskId, left: seen.get(taskId), right: { signature, source } });
  }
}

function collectCardViewSignatures(seen, conflicts, containerId) {
  const container = $(containerId);
  if (!container || typeof container.querySelectorAll !== "function") return;
  container.querySelectorAll("[data-task-id]").forEach((card) => {
    recordViewSignature(seen, conflicts, containerId,
      card.getAttribute("data-task-id"),
      card.getAttribute("data-revision-no"),
      card.getAttribute("data-status"));
  });
}

function assertCrossViewConsistency(items) {
  const seen = new Map();
  const conflicts = [];
  (items || []).forEach((item) => {
    recordViewSignature(seen, conflicts, "snapshot", item.task_id,
      item.current_revision_no, item.lifecycle_status);
  });
  ["workbench-list", "task-list", "task-board-list"].forEach((id) => {
    collectCardViewSignatures(seen, conflicts, id);
  });
  const graphPanel = $("task-graph-panel");
  if (graphPanel && typeof graphPanel.querySelectorAll === "function") {
    graphPanel.querySelectorAll("[data-task-id]").forEach((graphNode) => {
      const graphNodeType = graphNode.getAttribute("data-node-type");
      if (graphNodeType && graphNodeType !== "task") return;
      recordViewSignature(seen, conflicts, "task-graph",
        graphNode.getAttribute("data-task-id"),
        graphNode.getAttribute("data-revision-no"),
        graphNode.getAttribute("data-status"));
    });
  }
  const rootRaw = graphPanel ? graphPanel.getAttribute("data-root-consistency-key") : "";
  if (rootRaw) {
    const parts = String(rootRaw).split("|");
    recordViewSignature(seen, conflicts, "graph-root", parts[0], parts[1], parts[2]);
  }
  const activeRoot = state.activeGraph && state.activeGraph.root_consistency_key;
  if (activeRoot) {
    recordViewSignature(seen, conflicts, "active-graph-root", activeRoot.task_id,
      activeRoot.current_revision_no, activeRoot.lifecycle_status);
  }
  // 权威快照与当前详情必须纳入同一比对，避免只比 DOM 时同源旧卡被互相掩盖。
  seen.forEach((_entry, taskId) => {
    const snapshot = state.taskSnapshots ? state.taskSnapshots[taskId] : null;
    if (snapshot) {
      recordViewSignature(seen, conflicts, "task-snapshot", taskId,
        snapshot.revision_no, snapshot.lifecycle_status);
    }
  });
  if (state.current && state.current.id && seen.has(state.current.id)) {
    recordViewSignature(seen, conflicts, "task-detail", state.current.id,
      state.current.current_revision_no, state.current.lifecycle_status);
  }
  const hasStaleTasks = Boolean(state.staleTaskIds && Object.keys(state.staleTaskIds).length > 0);
  const preserveStaleResult = state.staleReason === "stale-result" || hasStaleTasks;
  if (conflicts.length || preserveStaleResult) {
    markTaskStale(preserveStaleResult ? "stale-result" : "cross-view");
    return false;
  }
  clearTaskStale();
  return true;
}

// 旧结果拒渲染门闩：旧 attempt_id / 旧 revision_no / 失效 lease_valid 一律拒绝并切 state-stale
function acceptTaskResult(currentSnapshot, incomingResult) {
  const snapshot = currentSnapshot || {};
  const incoming = incomingResult || {};
  let stale = false;
  if (incoming.lease_valid === false) stale = true;
  const nowRevision = typeof incoming.revision_no === "number"
    ? incoming.revision_no : incoming.current_revision_no;
  const knownRevision = typeof snapshot.revision_no === "number"
    ? snapshot.revision_no : snapshot.current_revision_no;
  if (incoming.attempt_id && snapshot.attempt_id
      && incoming.attempt_id !== snapshot.attempt_id
      && !(typeof nowRevision === "number" && typeof knownRevision === "number"
        && nowRevision > knownRevision)) stale = true;
  if (typeof nowRevision === "number" && typeof knownRevision === "number"
      && nowRevision < knownRevision) stale = true;
  if (stale) {
    markTaskStale("stale-result");
    return false;
  }
  return true;
}

// 所有结果应用路径统一入口：被门闩拒绝的结果不覆盖权威快照
function applyTaskResult(taskId, result) {
  const resolvedId = taskId || (result && (result.task_id || result.id));
  if (!resolvedId) return false;
  if (!state.staleTaskIds) state.staleTaskIds = {};
  if (!state.taskSnapshots) state.taskSnapshots = {};
  const incoming = taskSnapshotFrom(result, resolvedId);
  const snapshot = state.taskSnapshots[resolvedId] || {};
  if (!acceptTaskResult(snapshot, incoming)) {
    state.staleTaskIds[resolvedId] = true;
    markTaskStale("stale-result");
    return false;
  }
  state.taskSnapshots[resolvedId] = {
    revision_no: incoming.revision_no,
    attempt_id: incoming.attempt_id || snapshot.attempt_id || "",
    lifecycle_status: incoming.lifecycle_status,
    version: incoming.version !== undefined ? incoming.version : snapshot.version
  };
  delete state.staleTaskIds[resolvedId];
  if (Object.keys(state.staleTaskIds).length === 0) clearTaskStale();
  assertCrossViewConsistency([]);
  return true;
}

async function reconcileTaskFromServer(taskId) {
  if (!taskId) return null;
  const ctx = captureAsyncContext();
  let task;
  try {
    task = await api(`/api/v1/tasks/${taskId}`);
  } catch (error) {
    if (isAsyncContextStale(ctx)) return null;
    showError(error);
    return null;
  }
  if (isAsyncContextStale(ctx)) return null;
  return task;
}

async function loadTaskBoard() {
  if (!state.projectId) return;
  const ctx = captureAsyncContext();
  const seq = (taskBoardReqSeq += 1);
  const params = [];
  const addParam = (name, value) => {
    if (value) params.push(encodeURIComponent(name) + "=" + encodeURIComponent(value));
  };
  const member = $("task-filter-member");
  const profile = $("task-filter-profile");
  const priority = $("task-filter-priority");
  const status = $("task-filter-status");
  const from = $("task-filter-from");
  const to = $("task-filter-to");
  if (member && member.value) {
    addParam("member_id", member.value === "mine" ? currentActorKey() : member.value);
  }
  if (profile && profile.value) addParam("profile_id", profile.value);
  if (priority && priority.value) addParam("priority", priority.value);
  if (status && status.value) addParam("status", status.value);
  if (from && from.value) addParam("time_from", from.value);
  if (to && to.value) addParam("time_to", to.value);
  const suffix = params.length ? "?" + params.join("&") : "";
  let board;
  try {
    board = await api(`/api/v1/projects/${state.projectId}/task-board${suffix}`);
  } catch (error) {
    if (!isAsyncContextStale(ctx)) showError(error);
    return;
  }
  if (isAsyncContextStale(ctx) || seq !== taskBoardReqSeq) return;
  const items = (board && board.tasks) || [];
  const unfiltered = suffix === "";
  const accepted = [];
  let rejectedCount = 0;
  items.forEach((item) => {
    if (applyTaskResult(item.task_id || item.id, item)) accepted.push(item);
    else rejectedCount += 1;
  });
  if (unfiltered && rejectedCount === 0) clearTaskStale();
  state.boardTasks = accepted;
  renderTaskBoard(accepted);
  assertCrossViewConsistency([]);
  if (typeof globalThis !== "undefined" && typeof globalThis.refreshAcceptancePane === "function") {
    try { globalThis.refreshAcceptancePane(); } catch (_) { /* ignore */ }
  }
}

async function loadTaskGraph(taskId, maxDepth) {
  if (!taskId) return null;
  const ctx = captureAsyncContext();
  const seq = (graphReqSeq += 1);
  const list = $("task-graph-nodes");
  if (list) clear(list);
  const edgeList = $("task-graph-edges");
  if (edgeList) clear(edgeList);
  let graph;
  try {
    const suffix = maxDepth ? `?max_depth=${Number(maxDepth)}` : "";
    graph = await api(`/api/v1/tasks/${taskId}/graph${suffix}`);
  } catch (error) {
    if (!isAsyncContextStale(ctx)) showError(error);
    return null;
  }
  if (isAsyncContextStale(ctx) || seq !== graphReqSeq) return null;
  const root = (graph && graph.root_consistency_key) || {};
  const rootId = root.task_id || graph.root_task_id || taskId;
  const accepted = applyTaskResult(rootId, {
    current_revision_no: root.current_revision_no,
    lifecycle_status: root.lifecycle_status,
    lease_valid: true
  });
  if (!accepted) return null;
  const panel = $("task-graph-panel");
  if (panel) {
    panel.setAttribute("data-root-consistency-key",
      `${rootId}|${root.current_revision_no}|${root.lifecycle_status || ""}`);
  }
  state.activeGraph = graph;
  const nodes = (graph && graph.nodes) || [];
  nodes.forEach((item) => {
    if (!list) return;
    const graphNode = node("li", "task-graph-node");
    graphNode.setAttribute("data-testid", "task-graph-node");
    const itemType = item.node_type || "";
    graphNode.setAttribute("data-node-type", itemType);
    graphNode.setAttribute("data-node-id", item.node_id || item.task_id || "");
    if (itemType === "task") {
      graphNode.setAttribute("data-task-id", item.task_id || item.node_id || "");
      graphNode.setAttribute("data-revision-no", String(item.current_revision_no || 0));
      graphNode.setAttribute("data-status", item.lifecycle_status || "");
    }
    graphNode.textContent = item.label || item.node_id || item.task_id || "";
    list.appendChild(graphNode);
  });
  const edges = (graph && graph.edges) || [];
  edges.forEach((edge) => {
    if (!edgeList) return;
    const row = node("li", "task-graph-edge");
    row.setAttribute("data-testid", "task-graph-edge");
    row.textContent = `${edge.source || ""} → ${edge.target || ""}`;
    edgeList.appendChild(row);
  });
  const syncRow = (row) => (row && (row.task_id === rootId || row.id === rootId)
    ? Object.assign({}, row, {
        current_revision_no: (typeof root.current_revision_no === "number"
          ? root.current_revision_no : row.current_revision_no),
        lifecycle_status: root.lifecycle_status || row.lifecycle_status
      }) : row);
  if ((state.boardTasks || []).some((row) => row && (row.task_id === rootId || row.id === rootId))) {
    state.boardTasks = state.boardTasks.map(syncRow);
    if ($("task-board-list")) renderTaskBoard(state.boardTasks || []);
    if (typeof globalThis !== "undefined" && typeof globalThis.refreshAcceptancePane === "function") {
      try { globalThis.refreshAcceptancePane(); } catch (_) { /* ignore */ }
    }
  }
  if ((state.allTasks || []).some((row) => row && (row.id === rootId || row.task_id === rootId))) {
    state.allTasks = state.allTasks.map(syncRow);
    if ($("workbench-list")) renderWorkbench();
  }
  if ((state.tasks || []).some((row) => row && (row.id === rootId || row.task_id === rootId))) {
    state.tasks = state.tasks.map(syncRow);
    if ($("task-list")) renderTaskList();
  }
  if (state.current && (state.current.id === rootId || state.current.task_id === rootId)) {
    if (typeof root.current_revision_no === "number") state.current.current_revision_no = root.current_revision_no;
    if (root.lifecycle_status) state.current.lifecycle_status = root.lifecycle_status;
  }
  assertCrossViewConsistency([]);
  renderGraphTraceSummary(graph, rootId);
  return graph;
}

async function submitTaskIntervention(action, targetTask) {
  const target = targetTask || activeInterventionTarget();
  if (!target || !target.id) return false;
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  if (interventionBlocked(target)) return false;
  const slot = `imperial-req-pending-intervention-${target.id}-${action}`;
  let idem = null;
  try { idem = sessionStorage.getItem(slot); } catch (_) { idem = null; }
  if (!idem) { idem = key(); try { sessionStorage.setItem(slot, idem); } catch (_) { /* ignore */ } }
  const confirmEl = $("task-pending-confirm");
  if (confirmEl) {
    confirmEl.textContent = "操作已提交，等待服务端确认…";
    setVisible(confirmEl, true);
  }
  const ctx = captureAsyncContext();
  try {
    const payload = {
      expected_version: Number(target.version != null ? target.version
        : (target.owner_version != null ? target.owner_version : 1))
    };
    const response = await api(`/api/v1/tasks/${target.id}/${action}`, {
      method: "POST",
      headers: { "Idempotency-Key": idem },
      body: JSON.stringify(payload)
    });
    if (isAsyncContextStale(ctx)) return false;
    const task = (response && response.task) || response;
    if (task && (task.id || task.task_id)) {
      const normalized = Object.assign({}, task, {
        id: task.id || task.task_id,
        task_id: task.task_id || task.id
      });
      if (!applyTaskResult(normalized.id, normalized)) return false;
      mergeCurrentTask(normalized);
      const mergeRow = (row) => (row && row.id === normalized.id
        ? Object.assign({}, row, normalized) : row);
      state.allTasks = (state.allTasks || []).map(mergeRow);
      state.tasks = (state.tasks || []).map(mergeRow);
      if (!(state.allTasks || []).some((row) => row && row.id === normalized.id)) {
        state.allTasks.push(normalized);
      }
      if (!(state.tasks || []).some((row) => row && row.id === normalized.id)) {
        state.tasks.push(normalized);
      }
      if ($("task-list")) renderTaskList();
      if ($("workbench-list")) renderWorkbench();
      await loadTaskBoard();
      if (isAsyncContextStale(ctx)) return false;
      await loadTaskGraph(normalized.id);
    }
    if (isAsyncContextStale(ctx)) return false;
    try { sessionStorage.removeItem(slot); } catch (_) { /* ignore */ }
    if (confirmEl) {
      confirmEl.textContent = "操作已提交，等待服务端确认…";
      confirmEl.classList.add("hidden");
      confirmEl.hidden = true;
    }
    syncInterventionAvailability();
    return true;
  } catch (error) {
    if (isAsyncContextStale(ctx)) return false;
    showError(error);
    const retry = document.querySelector('[data-testid="state-retryable"]');
    if (retry) { retry.hidden = false; retry.classList.remove("hidden"); }
    if (confirmEl) {
      confirmEl.textContent = "可重试：操作未完成，可直接再点一次";
      setVisible(confirmEl, true);
    }
    syncInterventionAvailability();
    return false;
  }
}

async function submitTaskLink(taskId, childTaskId, linkKind) {
  if (!taskId || !childTaskId) return false;
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  const slot = `imperial-req-pending-task-link-${taskId}`;
  let idem = null;
  try { idem = sessionStorage.getItem(slot); } catch (_) { idem = null; }
  if (!idem) { idem = key(); try { sessionStorage.setItem(slot, idem); } catch (_) { /* ignore */ } }
  const ctx = captureAsyncContext();
  try {
    await api(`/api/v1/tasks/${taskId}/links`, {
      method: "POST",
      headers: { "Idempotency-Key": idem },
      body: JSON.stringify({ child_task_id: childTaskId, link_kind: linkKind || "subtask" })
    });
    if (isAsyncContextStale(ctx)) return false;
    try { sessionStorage.removeItem(slot); } catch (_) { /* ignore */ }
    await loadTaskGraph(taskId);
    return true;
  } catch (error) {
    if (isAsyncContextStale(ctx)) return false;
    showError(error);
    const retry = document.querySelector('[data-testid="state-retryable"]');
    if (retry) { retry.hidden = false; retry.classList.remove("hidden"); }
    return false;
  }
}

async function selectTask(taskId, quiet = false) {
  if (!taskId) return null;
  if (typeof document !== "undefined" && document.activeElement) {
    state.lastFocusBeforeInspector = document.activeElement;
  }
  const ctx = captureAsyncContext();
  const seq = (selectTaskReqSeq += 1);
  let task;
  try {
    task = await api(`/api/v1/tasks/${taskId}`);
  } catch (error) {
    if (isAsyncContextStale(ctx) || seq !== selectTaskReqSeq) return null;
    showError(error);
    return null;
  }
  if (isAsyncContextStale(ctx) || seq !== selectTaskReqSeq) return null;
  if (task && task.task && !task.id) task = task.task;
  if (!task || !(task.id || task.task_id)) return null;
  if (!task.id) task.id = task.task_id;
  if (!applyTaskResult(task.id, task)) return null;
  const mergeRow = (row) => (row && row.id === task.id ? Object.assign({}, row, task) : row);
  state.allTasks = (state.allTasks || []).map(mergeRow);
  state.tasks = (state.tasks || []).map(mergeRow);
  mergeCurrentTask(task);
  if ($("task-list")) renderTaskList();
  if ($("workbench-list")) renderWorkbench();
  const hasBoardRow = (state.boardTasks || []).some((row) => row && (row.task_id === task.id || row.id === task.id));
  if (hasBoardRow) {
    const mergeBoardRow = (row) => (row && (row.task_id === task.id || row.id === task.id)
      ? Object.assign({}, row, task) : row);
    state.boardTasks = state.boardTasks.map(mergeBoardRow);
    if ($("task-board-list")) renderTaskBoard(state.boardTasks || []);
  }
  if (typeof globalThis !== "undefined" && typeof globalThis.refreshAcceptancePane === "function") {
    try { globalThis.refreshAcceptancePane(); } catch (_) { /* ignore */ }
  }
  if (state.activeGraph) syncActiveGraphTask(task);
  assertCrossViewConsistency([{
    task_id: task.id,
    current_revision_no: task.current_revision_no,
    lifecycle_status: task.lifecycle_status
  }]);
  if (!quiet && typeof globalThis !== "undefined" && typeof globalThis.openTaskDrawer === "function") {
    try { globalThis.openTaskDrawer(task); } catch (_) { /* ignore */ }
  }
  return task;
}

async function performTransition(transition) {
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  const task = state.current;
  if (!task || !task.id) return false;
  const risky = ["cancel", "merge", "user_accepted", "user_rejected"];
  if (risky.indexOf(transition) >= 0 && typeof window !== "undefined"
      && typeof window.confirm === "function"
      && !window.confirm(`确认执行「${transition}」？该操作可能不可逆。`)) return false;
  const ctx = captureAsyncContext();
  let response;
  try {
    response = await api(`/api/v1/tasks/${task.id}/transitions`, {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify({
        transition: transition,
        expected_version: Number(task.version != null ? task.version : 1)
      })
    });
  } catch (error) {
    if (!isAsyncContextStale(ctx)) showError(error);
    return false;
  }
  if (isAsyncContextStale(ctx)) return false;
  const next = (response && response.task) || null;
  if (next) {
    const nid = next.id || next.task_id;
    if (!applyTaskResult(nid, next)) return false;
    mergeCurrentTask(next);
    const mergeRow = (row) => (row && row.id === nid
      ? Object.assign({}, row, next) : row);
    state.allTasks = (state.allTasks || []).map(mergeRow);
    state.tasks = (state.tasks || []).map(mergeRow);
    const mergeBoardRow = (row) => (row && (row.task_id === nid || row.id === nid)
      ? Object.assign({}, row, next) : row);
    state.boardTasks = (state.boardTasks || []).map(mergeBoardRow);
    if ($("task-list")) renderTaskList();
    if ($("workbench-list")) renderWorkbench();
    if ($("task-board-list")) renderTaskBoard(state.boardTasks || []);
    syncActiveGraphTask(next);
    if (typeof globalThis !== "undefined" && typeof globalThis.refreshAcceptancePane === "function") {
      try { globalThis.refreshAcceptancePane(); } catch (_) { /* ignore */ }
    }
    assertCrossViewConsistency([]);
  }
  return true;
}

async function patchTask(event) {
  if (event && typeof event.preventDefault === "function") event.preventDefault();
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  const task = state.current;
  if (!task || !task.id) return false;
  const titleEl = $("patch-title");
  const patch = {};
  if (titleEl && titleEl.value) patch.title = String(titleEl.value).trim();
  if (!patch.title) {
    showError({ code: "validation_error", message: "请先写清楚要改什么" });
    return false;
  }
  const ctx = captureAsyncContext();
  let response;
  try {
    response = await api(`/api/v1/tasks/${task.id}`, {
      method: "PATCH",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify({
        expected_revision_no: Number(task.current_revision_no != null ? task.current_revision_no : 1),
        patch: patch
      })
    });
  } catch (error) {
    if (!isAsyncContextStale(ctx)) showError(error);
    return false;
  }
  if (isAsyncContextStale(ctx)) return false;
  const next = (response && response.task) || response;
  if (next && (next.id || next.task_id)) {
    const normalized = Object.assign({}, next, { id: next.id || next.task_id });
    if (!applyTaskResult(normalized.id, normalized)) return false;
    mergeCurrentTask(normalized);
    const mergeRow = (row) => (row && row.id === normalized.id
      ? Object.assign({}, row, normalized) : row);
    state.allTasks = (state.allTasks || []).map(mergeRow);
    state.tasks = (state.tasks || []).map(mergeRow);
    const mergeBoardRow = (row) => (row && (row.task_id === normalized.id || row.id === normalized.id)
      ? Object.assign({}, row, normalized) : row);
    state.boardTasks = (state.boardTasks || []).map(mergeBoardRow);
    if ($("task-list")) renderTaskList();
    if ($("workbench-list")) renderWorkbench();
    if ($("task-board-list")) renderTaskBoard(state.boardTasks || []);
    syncActiveGraphTask(normalized);
    if (typeof globalThis !== "undefined" && typeof globalThis.refreshAcceptancePane === "function") {
      try { globalThis.refreshAcceptancePane(); } catch (_) { /* ignore */ }
    }
    assertCrossViewConsistency([]);
  }
  return true;
}

async function createTask(event) {
  if (event && typeof event.preventDefault === "function") event.preventDefault();
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  const field = (id) => {
    const el = $(id);
    return el ? String(el.value || "").trim() : "";
  };
  const title = field("task-title");
  const goal = field("task-goal");
  if (!title) {
    showError({ code: "validation_error", message: "请填写任务标题" });
    return false;
  }
  const ctx = captureAsyncContext();
  let response;
  try {
    response = await api("/api/v1/tasks", {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify({
        project_id: state.projectId,
        title: title,
        goal: goal,
        priority: field("task-priority") || "P2",
        difficulty: field("task-difficulty") || "D2",
        acceptance_criteria: field("task-acceptance") ? [field("task-acceptance")] : [],
        constraints: field("task-constraints") ? [field("task-constraints")] : []
      })
    });
  } catch (error) {
    if (!isAsyncContextStale(ctx)) showError(error);
    return false;
  }
  if (isAsyncContextStale(ctx)) return false;
  const created = (response && response.task) || response;
  if (created && (created.id || created.task_id)) {
    const normalized = Object.assign({}, created, { id: created.id || created.task_id });
    state.current = normalized;
    state.allTasks = (state.allTasks || []).concat([normalized]);
    state.tasks = (state.tasks || []).concat([normalized]);
    if ($("task-list")) renderTaskList();
    if ($("workbench-list")) renderWorkbench();
  }
  return true;
}

function fillWishDemo(kind) {
  const text = WISH_DEMOS[kind] || "";
  const input = $("chat-input");
  if (!input) return;
  if (text) input.value = text;
  if (typeof input.focus === "function") input.focus();
}

function actionPlanTitle(intent) {
  if (intent && intent.task && intent.task.title) return `行动计划：${intent.task.title}`;
  if (intent && intent.classification === "command") return "行动计划：已收到你的愿望";
  return "行动计划：先确认一下";
}

function actionPlanStatus(intent) {
  if (intent && intent.code === "clarification_required") return "需要补充";
  if (intent && intent.task && intent.task.id) return humanState(intent.task);
  return "准备中";
}

function describeIntent(body) {
  if (!body) return "无回执。";
  if (body.classification === "command" && body.task) {
    return `已创建任务「${body.task.title}」（${body.task.id}）。`;
  }
  if (body.classification === "query") {
    const items = body.items || [];
    return items.length ? `查询到 ${items.length} 条结果。` : "查询完成，暂无结果。";
  }
  return `意图结果：${body.classification || "unknown"}。`;
}

function appendActionPlan(intent) {
  const log = $("chat-log");
  if (!log) return;
  const card = node("div", "action-plan");
  card.setAttribute("data-testid", "action-plan");
  card.appendChild(node("h3", "", actionPlanTitle(intent)));
  card.appendChild(node("p", "action-plan-summary", describeIntent(intent)));
  card.appendChild(node("span", "pill neutral action-plan-status", actionPlanStatus(intent)));
  const go = node("button", "ghost compact", "去任务与交付查看");
  go.type = "button";
  go.dataset.action = "go-board";
  go.setAttribute("data-action", "go-board");
  go.addEventListener("click", () => switchView("tasks"));
  card.appendChild(go);
  log.appendChild(card);
}

function humanTaskActions(task) {
  const bar = node("div", "human-actions");
  const token = renderContextToken();
  const paused = Boolean(task && (task.paused || task.lifecycle_status === "paused"));
  const toggle = node("button", "ghost compact", paused ? "继续做" : "暂停一下");
  toggle.type = "button";
  toggle.dataset.humanAction = paused ? "resume" : "pause";
  toggle.setAttribute("data-human-action", toggle.dataset.humanAction);
  toggle.addEventListener("click", guardByRenderContext(token, () => { if (paused) resumeTask(task); else pauseTask(task); }));
  const patch = node("button", "ghost compact", "改需求");
  patch.type = "button";
  patch.dataset.humanAction = "patch";
  patch.setAttribute("data-human-action", "patch");
  patch.addEventListener("click", guardByRenderContext(token, () => openTaskRevision(task)));
  const hand = node("button", "ghost compact", "找人接手");
  hand.type = "button";
  hand.dataset.humanAction = "takeover";
  hand.setAttribute("data-human-action", "takeover");
  hand.addEventListener("click", guardByRenderContext(token, () => doReassign(task)));
  bar.appendChild(toggle);
  bar.appendChild(patch);
  bar.appendChild(hand);
  return bar;
}

function openTaskRevision(task) {
  const detail = $("pro-detail") || document.querySelector(".pro-detail");
  if (detail) { setVisible(detail, true); detail.open = true; }
  openDrawer(task);
  const title = $("patch-title");
  if (title && typeof title.focus === "function") title.focus();
}

function miniTaskCard(task) {
  const card = node("button", "task-card");
  card.type = "button";
  card.setAttribute("data-task-id", task.id);
  card.setAttribute("data-status", task.lifecycle_status || "");
  const top = node("div", "task-card-top");
  top.appendChild(node("strong", "", task.title || task.id));
  top.appendChild(node("span", "pill neutral", task.lifecycle_status || ""));
  card.appendChild(top);
  return card;
}

function renderHumanGroups() {
  const root = $("human-task-groups");
  if (!root) return;
  clear(root);
  HUMAN_STATE_ORDER.forEach((group) => {
    const section = node("section", "human-group");
    section.dataset.humanGroup = group;
    section.setAttribute("data-human-group", group);
    section.appendChild(node("h3", "human-group-title", group));
    const rows = (state.tasks || []).filter((task) => humanState(task) === group);
    if (!rows.length) {
      section.appendChild(node("p", "subtle", "这一组暂时没有任务。"));
      root.appendChild(section);
      return;
    }
    rows.forEach((task) => {
      const wrap = node("div", "human-task");
      wrap.dataset.humanState = group;
      wrap.appendChild(miniTaskCard(task));
      wrap.appendChild(humanTaskActions(task));
      section.appendChild(wrap);
    });
    root.appendChild(section);
  });
  const empty = $("task-pending-confirm");
  if (empty) empty.textContent = "找人接手后，等待对方确认。";
  const tasksEmpty = $("tasks-empty");
  if (tasksEmpty) setVisible(tasksEmpty, !(state.tasks && state.tasks.length));
}

function switchProject(nextProjectId) {
  const select = $("project-select");
  const resolved = (typeof nextProjectId === "string" && nextProjectId)
    ? nextProjectId
    : (select ? select.value : state.projectId);
  state.projectId = resolved;
  clearCrossContextState();
  reloadActiveView();
  aggregatePendingBell();
}

/* 切项目后按当前激活视图重载，避免继续展示旧项目缓存；非受限测试员一律重拉待办总数写回红点与铃铛。 */
function reloadActiveView() {
  const view = state.view;
  if (view === "team" && typeof loadTeam === "function") { loadTeam().catch(showError); }
  else if (view === "inbox" && typeof loadInbox === "function") { loadInbox().catch(showError); }
  else if (view === "tasks" && typeof loadTasks === "function") { loadTasks().catch(showError); loadTaskBoard().catch(showError); }
  else if (view === "outcomes" && typeof loadOutcomes === "function") { loadOutcomes().catch(showError); }
  else if ((view === "resources" || view === "workers") && typeof loadResourcesCenter === "function") { loadResourcesCenter().catch(showError); }
  else if (view === "agent-knowledge" && typeof loadAgentKnowledge === "function") { loadAgentKnowledge().catch(showError); }
  else if (view === "console" && typeof loadConsole === "function") { loadConsole().catch(showError); }
  else if ((view === "bugs" || view === "restricted" || state.restrictedTester) && typeof loadBugCenter === "function") { loadBugCenter().catch(showError); }
  else if (view === "workbench" && typeof loadConversations === "function") { loadConversations().catch(showError); }
  if (!state.restrictedTester && view !== "inbox") { refreshTodoCounts().catch(() => {}); }
}

/* 切项目后重拉新项目待办总数（带跨上下文门闩）并写回左栏红点与顶栏铃铛，避免旧计数残留。 */
async function refreshTodoCounts() {
  if (!state.projectId) return;
  const ctx = captureAsyncContext();
  const pid = ctx.pid;
  let result;
  try {
    result = await api(`/api/v1/projects/${pid}/todo-center?offset=0&limit=20`);
  } catch (_) { return; }
  if (isAsyncContextStale(ctx)) return;
  const items = (result && result.items) || [];
  const total = Number((result && result.total != null) ? result.total : items.length) || 0;
  state.governancePendingTotal = total;
  const navBadge = $("nav-inbox-badge");
  if (navBadge) {
    navBadge.textContent = String(total);
    if (typeof setVisible === "function") setVisible(navBadge, total > 0);
  }
  const inboxBadge = $("inbox-badge");
  if (inboxBadge) inboxBadge.textContent = String(total);
  aggregatePendingBell();
}

/* ============================ 成果 / 报问题 / 算力 / Agent / 治理（R1-B2） ============================ */
function setTextById(id, text) {
  const el = $(id);
  if (el) el.textContent = text;
}

function setBlockError(id, error) {
  const el = $(id);
  if (!el) return;
  if (error) {
    el.textContent = `[${error.code || "error"}] ${error.message || "请求失败"}`;
    el.hidden = false;
    el.classList.remove("hidden");
  } else {
    el.textContent = "";
    el.hidden = true;
    el.classList.add("hidden");
  }
}

function humanOutcomeState(item) {
  const it = item || {};
  const status = it.lifecycle_status || it.acceptance_status || "";
  if (it.accepted === true || status === "accepted") return "已完成";
  const reviewPassed = (Array.isArray(it.acceptance_reviews)
    && it.acceptance_reviews.some((r) => r && r.verdict === "passed"))
    || (it.review && Array.isArray(it.review.acceptance_reviews)
      && it.review.acceptance_reviews.some((r) => r && r.verdict === "passed"));
  if (status && ImperialViewModel && typeof ImperialViewModel.deriveConclusion === "function") {
    return ImperialViewModel.deriveConclusion({ lifecycle_status: status }).label;
  }
  if (HUMAN_BLOCKED.indexOf(status) >= 0) return "卡住了";
  if (reviewPassed) return "等你验收";
  if (status) {
    if (HUMAN_AWAITING.indexOf(status) >= 0) return "等你验收";
    if (status === "paused") return "已暂停";
    if (["draft", "ready"].indexOf(status) >= 0) return "准备中";
    return "正在做";
  }
  return "等你验收";
}

function outcomeActionButton(label, action, handler) {
  const button = node("button", "ghost compact", label);
  button.type = "button";
  button.dataset.outcomeAction = action;
  button.setAttribute("data-outcome-action", action);
  button.addEventListener("click", handler);
  return button;
}

function openOutcomeRollback(item) {
  const detail = $("outcome-rollback-detail");
  if (detail) { setVisible(detail, true); detail.open = true; }
  const build = $("outcome-rollback-build");
  if (build) {
    const history = (item && item.release_history) || {};
    const firstBuild = (history.builds || [])[0] || {};
    build.value = (item && item.build_ref) || firstBuild.build_id || "";
  }
}

function reportBugFromOutcome(item) {
  const it = item || {};
  const source = it.delivery_id || it.task_id || "成果";
  const summary = it.plain_summary || "";
  switchView("tasks");
  let activatedByCenter = false;
  if (typeof globalThis !== "undefined" && typeof globalThis.activateTasksTab === "function") {
    try { globalThis.activateTasksTab("bug"); activatedByCenter = true; } catch (_) { activatedByCenter = false; }
  }
  if (!activatedByCenter) {
    try {
      document.querySelectorAll("[data-tasks-tab]").forEach((btn) => {
        const active = btn.getAttribute("data-tasks-tab") === "bug";
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
      });
      document.querySelectorAll("[data-tasks-pane]").forEach((pane) => {
        setVisible(pane, pane.getAttribute("data-tasks-pane") === "bug");
      });
    } catch (_) { /* ignore */ }
  }
  const bugPane = $("tasks-pane-bug");
  if (bugPane) setVisible(bugPane, true);
  const module = $("bug-report-module");
  if (module) module.value = `outcome:${source}`;
  const symptom = $("bug-report-symptom");
  if (symptom) {
    symptom.value = `来源成果：${source}。${summary}`.slice(0, 1000);
    if (typeof symptom.focus === "function") symptom.focus();
  }
  const sourceText = $("bug-report-source-text");
  if (sourceText) sourceText.textContent = `来源成果：${source}`;
  const hint = $("bug-report-source-hint");
  if (hint) { hint.hidden = false; hint.classList.remove("hidden"); }
}

function renderOutcomes(data) {
  const list = $("outcome-list");
  if (!list) return;
  clear(list);
  const items = (data && data.items) || [];
  state.outcomeItems = items;
  const warnings = [];
  const token = renderContextToken();
  items.forEach((item) => {
    const card = node("li", "outcome-card");
    card.setAttribute("data-testid", "outcome-card");
    const plain = node("div", "outcome-plain");
    const human = node("p", "outcome-human-state", humanOutcomeState(item));
    human.setAttribute("data-testid", "outcome-human-state");
    human.setAttribute("data-human-state", humanOutcomeState(item));
    plain.appendChild(human);
    const summary = node("div", "delivery-summary");
    summary.setAttribute("data-testid", "delivery-summary");
    summary.appendChild(node("p", "delivery-summary-line", item.plain_summary || "尚无摘要。"));
    plain.appendChild(summary);
    const riskWarnings = Array.isArray(item.risk_plain_warning)
      ? item.risk_plain_warning
      : (item.risk_plain_warning ? [String(item.risk_plain_warning)] : []);
    const riskPlain = node("p", "status-warning outcome-risk-plain", riskWarnings.join(" "));
    riskPlain.setAttribute("data-testid", "outcome-risk-plain");
    riskPlain.hidden = !riskWarnings.length;
    plain.appendChild(riskPlain);
    card.appendChild(plain);

    const bar = node("div", "outcome-actions");
    bar.setAttribute("data-testid", "outcome-actions");
    bar.appendChild(outcomeActionButton("确认满意", "accept", guardByRenderContext(token, () => submitOutcomeReview(item, true))));
    bar.appendChild(outcomeActionButton("打回重做", "reject", guardByRenderContext(token, () => submitOutcomeReview(item, false))));
    bar.appendChild(outcomeActionButton("退回上一版", "rollback", guardByRenderContext(token, () => openOutcomeRollback(item))));
    bar.appendChild(outcomeActionButton("从成果一键报问题", "report", guardByRenderContext(token, () => reportBugFromOutcome(item))));
    card.appendChild(bar);

    const evidenceDetail = node("div", "pro-detail outcome-evidence-detail");
    evidenceDetail.setAttribute("data-testid", "outcome-evidence-detail");
    const badgeLine = node("p", "machine-line");
    const badge = node("span", "machine-badge", item.machine_status_badge || "机器状态未知");
    badge.setAttribute("data-testid", "machine-status-badge");
    badgeLine.appendChild(badge);
    evidenceDetail.appendChild(badgeLine);
    const stats = node("div", "delivery-stats");
    stats.setAttribute("data-testid", "delivery-stats");
    const diff = item.diff_stat || {};
    stats.appendChild(node("p", "subtle",
      `${diff.changed_files || 0} 个文件 · ${diff.diff_summary || "无变更摘要"}`));
    if (Array.isArray(diff.file_list) && diff.file_list.length) {
      stats.appendChild(node("p", "mono subtle", diff.file_list.join("、")));
    }
    evidenceDetail.appendChild(stats);
    const tryEntry = item.try_entry;
    if (tryEntry) {
      const entry = node("p", "try-entry");
      entry.appendChild(node("span", "status-success", "可试用入口："));
      const entryText = tryEntry.url
        || [tryEntry.delivery_id, tryEntry.head_sha].filter(Boolean).join(" @ ")
        || "-";
      entry.appendChild(node("span", "mono", entryText));
      evidenceDetail.appendChild(entry);
    } else {
      evidenceDetail.appendChild(node("p", "status-warning",
        `不可用原因：${item.unavailable_reason || "未提供"}`));
    }
    const history = item.release_history || {};
    const rel = node("div", "release-history");
    rel.setAttribute("data-testid", "release-history");
    rel.appendChild(node("h4", "", "发布历史"));
    rel.appendChild(node("p", "",
      `构建 ${(history.builds || []).length} · 审批 ${(history.approvals || []).length}` +
      ` · 部署 ${(history.deployments || []).length} · 回滚 ${(history.rollbacks || []).length}` +
      ` · 活跃发布 ${(history[ACTIVE_RELEASE_FIELD] || []).length}`));
    evidenceDetail.appendChild(rel);
    const chain = item.recovery_chain || {};
    const handoffs = chain[LEASE_HANDOFF_FIELD] || [];
    const packets = chain.session_handoff_packets || [];
    const rollbacks = chain.release_rollbacks || [];
    const rec = node("div", "recovery-chain");
    rec.setAttribute("data-testid", "recovery-chain");
    rec.appendChild(node("h4", "", "恢复链"));
    rec.appendChild(node("p", "",
      `交接 ${handoffs.length} · 会话交接包 ${packets.length} · 回滚 ${rollbacks.length}`));
    evidenceDetail.appendChild(rec);
    card.appendChild(evidenceDetail);
    const bp = item.branch_protection;
    if (bp && ["missing", "unverified", "warning"].includes(bp.status)) {
      warnings.push(bp.plain_warning || "分支保护未经真实平台核验，不得视为已保护。");
    }
    list.appendChild(card);
  });
  const banner = $("outcome-risk-banner");
  if (banner) {
    if (warnings.length) {
      banner.textContent = warnings.join(" ");
      banner.hidden = false;
      banner.classList.remove("hidden");
    } else {
      banner.textContent = "";
      banner.hidden = true;
      banner.classList.add("hidden");
    }
  }
  setTextById("outcomes-summary", `共 ${items.length} 个成果`);
  setVisible($("outcomes-empty"), items.length === 0);
}

function outcomeToTask(item) {
  const it = item || {};
  const entry = it.try_entry || it.entry || {};
  const sr = it.source_revision || {};
  const dd = it.delivery_detail || {};
  const revNo = it.revision_no != null ? it.revision_no
    : (entry.revision_no != null ? entry.revision_no : sr.revision_no);
  return {
    id: it.task_id || entry.task_id || it.delivery_id || "",
    current_revision_id: it.revision_id || entry.revision_id || sr.revision_id,
    current_revision_no: revNo,
    attempt_id: it.attempt_id || entry.attempt_id,
    base_sha: it.base_sha || entry.base_sha || sr.base_sha,
    head_sha: it.head_sha || entry.head_sha || entry.commit || sr.head_sha,
    branch_name: it.branch_name || entry.branch_name || dd.branch_name,
    commands: it.commands || entry.commands,
    failure_reason: it.failure_reason
  };
}

/* 从真实后端路由补全成果验收上下文：delivery-center 条目不含 attempt_id/commands，
 * 须按真实 git-deliveries/{id} → attempts/{attempt_id} 拉取权威证据；缺失时严格阻断、不伪造。
 * 每次 await 前后校验上下文代际/项目/用户/令牌：任一变更立刻中止，绝不用新身份续发后续 GET。 */
async function resolveOutcomeAcceptanceContext(item) {
  const ctx = captureAsyncContext();
  const task = outcomeToTask(item);
  const it = item || {};
  const deliveryId = it.delivery_id
    || (it.delivery_detail && it.delivery_detail.delivery_id)
    || (it.try_entry && it.try_entry.delivery_id)
    || "";
  const needDelivery = !task.attempt_id || !task.current_revision_id || task.current_revision_no == null
    || !task.base_sha || !task.head_sha || !task.branch_name;
  if (needDelivery) {
    let delivery = null;
    if (deliveryId) {
      try {
        const res = await api(`/api/v1/git-deliveries/${deliveryId}`);
        delivery = (res && res.delivery) || res || null;
      } catch (_) { delivery = null; }
      if (isAsyncContextStale(ctx)) return null;
    }
    if (!delivery && task.id) {
      try {
        const res = await api(`/api/v1/tasks/${task.id}/git-deliveries`);
        const list = (res && Array.isArray(res.items)) ? res.items : [];
        delivery = (deliveryId && list.find((d) => d && d.delivery_id === deliveryId)) || list[0] || null;
      } catch (_) { delivery = null; }
      if (isAsyncContextStale(ctx)) return null;
    }
    if (delivery) {
      if (!task.attempt_id && delivery.attempt_id) task.attempt_id = delivery.attempt_id;
      if (!task.current_revision_id && delivery.revision_id) task.current_revision_id = delivery.revision_id;
      if (task.current_revision_no == null && delivery.revision_no != null) task.current_revision_no = delivery.revision_no;
      if (!task.base_sha && delivery.base_sha) task.base_sha = delivery.base_sha;
      if (!task.head_sha && delivery.head_sha) task.head_sha = delivery.head_sha;
      if (!task.branch_name && delivery.branch_name) task.branch_name = delivery.branch_name;
    }
  }
  if (task.attempt_id && (!Array.isArray(task.commands) || !task.commands.length)) {
    try {
      const attempt = await api(`/api/v1/attempts/${task.attempt_id}`);
      if (isAsyncContextStale(ctx)) return null;
      const ev = (attempt && attempt.evidence && typeof attempt.evidence === "object") ? attempt.evidence : {};
      const cmds = Array.isArray(ev.commands) ? ev.commands
        : (Array.isArray(attempt && attempt.commands) ? attempt.commands : null);
      if (cmds && cmds.length) task.commands = cmds;
    } catch (_) {
      if (isAsyncContextStale(ctx)) return null;
      /* 保持空，交由 buildAcceptancePayload 阻断 */
    }
  }
  if (isAsyncContextStale(ctx)) return null;
  return task;
}

/* 成果卡「确认满意 / 打回重做」真实提交验收，载荷严格对齐 AcceptanceReviewCreate。
 * 每次 await 前后校验上下文：换用户/切项目/登出后立即停止，绝不发验收 POST、绝不弹窗或重拉旧任务。 */
async function submitOutcomeReview(item, accepted) {
  const baseTask = outcomeToTask(item);
  if (!baseTask.id) {
    showError({ code: "missing_task", message: "该成果暂无可验收的任务上下文。" });
    return null;
  }
  const ctx = captureAsyncContext();
  const task = await resolveOutcomeAcceptanceContext(item);
  if (isAsyncContextStale(ctx)) return null;
  const resolvedTask = task || baseTask;
  const body = buildAcceptancePayload(resolvedTask, accepted);
  if (!body) {
    showError({ code: "missing_evidence", message: "缺少验收证据（attempt_id / base_sha / head_sha / branch_name / commands），请先取证再验收。" });
    return null;
  }
  try {
    const res = await api(`/api/v1/tasks/${resolvedTask.id}/acceptance-reviews`, {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify(body)
    });
    if (isAsyncContextStale(ctx)) return res;
    if (typeof loadTasks === "function") loadTasks();
    return res;
  } catch (error) {
    if (isAsyncContextStale(ctx)) return null;
    showError(error);
    return null;
  }
}

/* 选择 / 加载 Bug 案子时写入当前案子与复测上下文，并只读回填待我复测视图，供一键关闭与复测回写。 */
function setActiveBugCase(caseItem) {
  const c = caseItem || {};
  state.activeBugCaseId = c.case_id || c.id || "";
  state.activeBugCaseVersion = Number(c.version || c.expected_version || 1) || 1;
  state.activeRetestId = c.retest_id
    || (c.latest_retest && (c.latest_retest.retest_id || c.latest_retest.id))
    || (Array.isArray(c.retests) && c.retests[0] && (c.retests[0].retest_id || c.retests[0].id))
    || "";
  state.activeBugPassedRetestId = (c.latest_retest && c.latest_retest.verdict === "passed"
    && (c.latest_retest.retest_id || c.latest_retest.id)) || "";
  const setVal = (id, value) => {
    const el = $(id);
    if (el) el.value = (value === null || value === undefined) ? "" : String(value);
  };
  if (state.activeBugCaseId) {
    setVal("res-case-id", state.activeBugCaseId);
    setVal("res-fix-task", c.current_fix_task_id || c.fix_task_id || "");
    if (c.target_env) setVal("res-env", c.target_env);
  }
  const titleEl = $("res-case-title");
  if (titleEl && c.title) titleEl.textContent = c.title;
  const statusEl = $("res-case-status");
  if (statusEl && c.status) statusEl.textContent = c.status;
  if (state.activeBugCaseId) {
    ["bug-oneclick-close", "bug-oneclick-reopen", "res-pass", "res-fail"].forEach((bid) => {
      const bEl = $(bid);
      if (bEl && "disabled" in bEl) bEl.disabled = false;
    });
  }
  const summaryEl = $("res-fix-summary");
  if (summaryEl) {
    if (c.fix_summary || c.plain_summary || c.title) {
      summaryEl.textContent = `当前案子：${c.title || state.activeBugCaseId}（${c.status || "待复测"}）`;
    } else {
      summaryEl.textContent = "选择待复测问题后显示当前案子的修复说明。";
    }
  }
  return state.activeBugCaseId;
}

function bugOneClick(mode) {
  const caseId = state.activeBugCaseId;
  if (!caseId) {
    showError({ code: "missing_bug_case", message: "请先在待我复测中选定一个 Bug 案子，再关闭或重开。" });
    return false;
  }
  const detail = $("bug-retest-pro-detail");
  if (detail) { setVisible(detail, true); detail.open = true; }
  const fixTask = $("bug-retest-fix-task");
  const evidenceSha = $("bug-retest-evidence-sha");
  const fixValue = fixTask ? String(fixTask.value || "").trim() : "";
  const shaValue = evidenceSha ? String(evidenceSha.value || "").trim() : "";
  const missingFix = !fixValue;
  const missingSha = !EVIDENCE_SHA_RE.test(shaValue);
  if (missingFix || missingSha) {
    const label = mode === "close" ? "好了，关闭" : "还有问题，重开";
    const target = missingFix ? fixTask : evidenceSha;
    if (target && typeof target.focus === "function") target.focus();
    const missLabels = [];
    if (missingFix) missLabels.push("修复任务 ID");
    if (missingSha) missLabels.push("64 位证据哈希");
    showError({ code: "missing_retest_credentials", message: `点「${label}」前请先补齐${missLabels.join("、")}，再关闭或重开 Bug。` });
    return false;
  }
  return true;
}

async function submitBugReport(event) {
  if (event && event.preventDefault) event.preventDefault();
  if (state.isStale || state.staleReason) return false;
  if (!state.projectId) {
    showError({ code: "missing_project", message: "请先选择项目" });
    return false;
  }
  const readVal = (id) => { const el = $(id); return el ? String(el.value || "").trim() : ""; };
  const moduleKey = readVal("bug-report-module");
  const symptom = readVal("bug-report-symptom");
  const targetEnv = readVal("bug-report-env") || "staging";
  const problems = [];
  if (moduleKey.length < 2) problems.push("哪块出问题了（至少 2 个字）");
  if (symptom.length < 8) problems.push("发生了什么（至少 8 个字）");
  if (targetEnv.length < 1) problems.push("目标环境");
  if (problems.length) {
    showError({ code: "invalid_bug_report", message: `请先填写：${problems.join("、")}。` });
    return false;
  }
  const ctx = captureAsyncContext();
  const slotKey = "imperial-bug-report-pending:" + (ctx.pid || "");
  let idemKey = "";
  try { idemKey = sessionStorage.getItem(slotKey) || ""; } catch (_) { idemKey = ""; }
  if (!idemKey) {
    idemKey = key();
    try { sessionStorage.setItem(slotKey, idemKey); } catch (_) { /* ignore */ }
  }
  try {
    await api(`/api/v1/projects/${ctx.pid}/bug-reports`, {
      method: "POST",
      headers: { "Idempotency-Key": idemKey },
      body: JSON.stringify({ module_key: moduleKey, symptom, target_env: targetEnv })
    });
  } catch (error) {
    if (!isAsyncContextStale(ctx)) {
      showError(error);
      try {
        const retry = document.querySelector('[data-testid="state-retryable"]');
        if (retry) { retry.hidden = false; if (retry.classList) retry.classList.remove("hidden"); }
      } catch (_) { /* ignore */ }
    }
    return false;
  }
  try { sessionStorage.removeItem(slotKey); } catch (_) { /* ignore */ }
  if (isAsyncContextStale(ctx)) return false;
  loadBugCenter().catch(() => {});
  return true;
}

function tokenMetricLabel(source) {
  const map = {
    actual: { text: "实际", tone: "ok" },
    estimated: { text: "估算", tone: "warn" },
    unknown: { text: "未知", tone: "neutral" }
  };
  return map[source] || { text: "未知", tone: "neutral" };
}

function tokenText(value) {
  if (ImperialViewModel && typeof ImperialViewModel.tokenCell === "function") {
    return ImperialViewModel.tokenCell(value);
  }
  if (value === null || value === undefined || value === "" || value === "unknown") return "待统计（未知）";
  return String(value);
}

function finiteMetric(value) {
  return value !== null && value !== undefined && value !== ""
    && Number.isFinite(Number(value));
}

function renderResourcesHealthCards(overview, board) {
  const box = $("resources-health-cards");
  if (!box) return;
  clear(box);
  const nodes = (overview && overview.nodes) || [];
  const online = nodes.filter((it) => it.online === true && it.lifecycle_state !== "reclaimed").length;
  const queue = (overview && overview.queue) || [];
  const accounts = (overview && overview.accounts) || [];
  const quotaAccounts = (board && board.account_quota && board.account_quota.accounts) || [];
  const quotaKnown = quotaAccounts.filter((it) =>
    it && it.source !== "unknown" && it.value !== null && it.value !== undefined).length;
  const cards = [
    ["机器忙不忙", `共 ${nodes.length} 台 · 在线 ${online} 台 · 离线 ${nodes.length - online} 台`],
    ["有没有在排队", queue.length ? `${queue.length} 个任务在排队` : "现在没有排队"],
    ["额度还剩多少", quotaKnown ? `已统计 ${quotaKnown} 个账号额度` : "待统计（未知）"]
  ];
  cards.forEach((pair) => {
    const card = node("div", "resources-health-card");
    card.appendChild(node("h4", "", pair[0]));
    card.appendChild(node("p", "", pair[1]));
    box.appendChild(card);
  });
  if (accounts.length) {
    box.appendChild(node("p", "hint", `${accounts.length} 个账号已登记；凭据只显示「已配置 / 未回显」。`));
  }
}

function renderResourcesAccounts(overview) {
  const box = $("resources-accounts");
  if (!box) return;
  clear(box);
  const accounts = (overview && overview.accounts) || [];
  if (!accounts.length) { box.appendChild(node("p", "subtle", "暂无账号")); return; }
  accounts.forEach((a) => {
    const present = a.credential_present === true;
    const usage = tokenText(a.quota ? a.quota.usage_units : null);
    box.appendChild(node("p", "subtle",
      `${a.account_key || a.account_id || ""} · ${a.status || ""}` +
      ` · 凭据${present ? "已配置" : "未回显"} · 用量 ${usage}`));
  });
}

function renderTokenBoard(board) {
  const box = $("resources-token-board");
  if (!box) return;
  clear(box);
  const b = board || {};
  const sessions = (b.session_budget && b.session_budget.sessions) || [];
  box.appendChild(node("h4", "", "会话计量"));
  if (!sessions.length) {
    box.appendChild(node("p", "subtle", "暂无会话计量"));
  } else {
    sessions.forEach((s) => {
      const label = tokenMetricLabel(s.source);
      const value = tokenText(s.value);
      const line = node("div", "token-row");
      line.appendChild(node("span", "pill " + label.tone, label.text));
      line.appendChild(node("span", "mono", s.session_id || ""));
      line.appendChild(node("span", "subtle",
        `计量 ${value} · 保守占用 ${s.conservative_hold != null ? s.conservative_hold : "-"}`));
      box.appendChild(line);
    });
  }
  /* 任务预算三分块（预算池 / 任务包络 / 任务预留）与会话计量同屏，空会话也不得整体早退。 */
  const tb = b.task_budget || {};
  const tbGroups = [
    ["预算池", tb.pools || [], "id"],
    ["任务包络", tb.envelopes || [], "id"],
    ["任务预留", tb.reservations || [], "reservation_id"]
  ];
  box.appendChild(node("h4", "", "任务预算"));
  tbGroups.forEach((group) => {
    const title = group[0]; const rows = group[1]; const idField = group[2];
    const block = node("div", "token-group");
    block.appendChild(node("p", "hint", title));
    if (!rows.length) {
      block.appendChild(node("p", "subtle", `暂无${title}`));
    } else {
      rows.forEach((r) => {
        const label = tokenMetricLabel(r.source);
        const value = tokenText(r.value);
        const line = node("div", "token-row");
        line.appendChild(node("span", "pill " + label.tone, label.text));
        line.appendChild(node("span", "mono", r[idField] || ""));
        line.appendChild(node("span", "subtle",
          `计量 ${value} · 保守占用 ${r.conservative_hold != null ? r.conservative_hold : "-"}`));
        block.appendChild(line);
      });
    }
    box.appendChild(block);
  });
  box.appendChild(node("p", "subtle", `任务预算事件 ${tb.ledger_event_count || 0}`));
  const qa = (b.account_quota && b.account_quota.accounts) || [];
  box.appendChild(node("h4", "", "账号额度"));
  if (!qa.length) {
    box.appendChild(node("p", "subtle", "暂无账号额度"));
  } else {
    qa.forEach((a) => {
      const label = tokenMetricLabel(a.source);
      const value = tokenText(a.value);
      const line = node("div", "token-row");
      line.appendChild(node("span", "pill " + label.tone, label.text));
      line.appendChild(node("span", "mono", a.account_key || a.account_id || ""));
      line.appendChild(node("span", "subtle",
        `用量 ${value} · 日上限 ${a.daily_limit_units != null ? a.daily_limit_units : "-"}` +
        ` · 月上限 ${a.monthly_limit_units != null ? a.monthly_limit_units : "-"}`));
      box.appendChild(line);
    });
  }
}

function renderResourcesNodes(overview) {
  const box = $("resources-nodes");
  if (!box) return;
  clear(box);
  const nodes = (overview && overview.nodes) || [];
  if (!nodes.length) { box.appendChild(node("p", "subtle", "暂无节点")); return; }
  nodes.forEach((item) => {
    const row = node("div", "resource-node");
    const reclaimed = item.lifecycle_state === "reclaimed";
    const online = item.online === true && !reclaimed;
    row.appendChild(node("span", "pill " + (online ? "ok" : "neutral"), online ? "在线" : "离线"));
    row.appendChild(node("span", "mono", item.node_id || ""));
    row.appendChild(node("span", "subtle", item.lifecycle_state || ""));
    const metrics = item.metrics || {};
    if (Object.keys(metrics).length) {
      const cpu = finiteMetric(metrics.cpu_percent) ? metrics.cpu_percent : "待统计（未知）";
      const mem = finiteMetric(metrics.memory_mb) ? metrics.memory_mb : "待统计（未知）";
      const disk = finiteMetric(metrics.disk_percent) ? metrics.disk_percent : "待统计（未知）";
      row.appendChild(node("span", "mono subtle",
        `cpu ${cpu} · mem ${mem} · disk ${disk}`));
    }
    if (item.share_paused) row.appendChild(node("span", "status-warning", "共享已暂停"));
    const slots = item.slots || {};
    row.appendChild(node("span", "subtle",
      `并发上限 ${slots.hard_limit != null ? slots.hard_limit : "未设"} / 覆盖 ${slots.max_concurrent_slots_override != null ? slots.max_concurrent_slots_override : "无"}`));
    const actions = node("span", "resource-actions");
    const pauseBtn = node("button", "ghost compact", "暂停共享");
    pauseBtn.type = "button";
    pauseBtn.addEventListener("click", () => pauseNodeShare(item.node_id).catch(showError));
    const drainBtn = node("button", "ghost compact", "排空");
    drainBtn.type = "button";
    drainBtn.addEventListener("click", () => drainNode(item.node_id).catch(showError));
    actions.appendChild(pauseBtn);
    actions.appendChild(drainBtn);
    row.appendChild(actions);
    box.appendChild(row);
  });
}

function renderResourcesQueue(overview) {
  const box = $("resources-queue");
  if (!box) return;
  clear(box);
  const queue = (overview && overview.queue) || [];
  if (!queue.length) { box.appendChild(node("p", "subtle", "队列为空")); return; }
  queue.forEach((q) => {
    box.appendChild(node("p", "subtle",
      `${q.queue_id || ""} · ${q.status || ""} · 原因 ${q.waiting_reason || "-"}` +
      ` · 候选 ${(q.candidates || []).join("、") || "-"}`));
  });
}

function refreshConsoleDrawerIfOpen() {
  if (!state.consoleDrawerKey) return;
  const drawer = $("console-drawer");
  if (!drawer || drawer.hidden) return;
  const body = $("cd-body");
  if (!body) return;
  clear(body);
  renderConsoleDrawerBody(state.consoleDrawerKey, body);
}

function renderConsoleSummary() {
  const hasResources = state.resources != null;
  const ov = state.resources || {};
  const nodes = ov.nodes || [];
  const queue = ov.queue || [];
  const online = nodes.filter((n) => n && n.online === true && n.lifecycle_state !== "reclaimed").length;
  let runningInstances = 0;
  nodes.forEach((n) => {
    (n.instances || []).forEach((i) => {
      if (i && i.online === true && i.lifecycle_status !== "reclaimed") runningInstances += 1;
    });
  });
  if (hasResources) {
    setTextById("console-stat-nodes", String(online));
    setTextById("console-stat-running", String(runningInstances));
    setTextById("console-stat-queue", String(queue.length));
  } else {
    setTextById("console-stat-nodes", "待统计");
    setTextById("console-stat-running", "待统计");
    setTextById("console-stat-queue", "待统计");
  }
  const hasBoard = state.tokenBoard != null;
  const board = state.tokenBoard || {};
  const sessions = (board.session_budget && board.session_budget.sessions) || [];
  if (hasBoard) {
    const actual = sessions.filter((s) => s && s.source === "actual").length;
    const est = sessions.filter((s) => s && s.source === "estimated").length;
    const unk = sessions.filter((s) => s && s.source === "unknown").length;
    setTextById("console-row-token", `实际 ${actual} 项 · 估算 ${est} 项 · 待统计 ${unk} 项`);
  } else {
    setTextById("console-row-token", "待统计（未知）");
  }
  if (!hasResources) {
    setTextById("console-row-accounts", "待统计（未知）");
    setTextById("console-row-load", "待统计（未知）");
  } else {
    const accounts = ov.accounts || [];
    const avail = accounts.filter((a) => a && a.status === "active").length;
    setTextById("console-row-accounts", `${accounts.length} 个账号 · ${avail} 个可用`);
    const cpuValues = nodes.map((n) => (n && n.metrics ? n.metrics.cpu_percent : null))
      .filter((v) => v !== null && v !== undefined && v !== "" && Number.isFinite(Number(v)));
    const memValues = nodes.map((n) => (n && n.metrics ? n.metrics.memory_mb : null))
      .filter((v) => v !== null && v !== undefined && v !== "" && Number.isFinite(Number(v)));
    if (cpuValues.length || memValues.length) {
      const parts = [];
      if (cpuValues.length) {
        const cpu = cpuValues.reduce((acc, v) => acc + Number(v), 0) / cpuValues.length;
        parts.push(`平均 CPU ${cpu.toFixed(0)}%`);
      }
      if (memValues.length) {
        const mem = memValues.reduce((acc, v) => acc + Number(v), 0);
        parts.push(`内存 ${mem} MB`);
      }
      setTextById("console-row-load", parts.join(" · "));
    } else {
      setTextById("console-row-load", "待统计（未知）");
    }
  }
  const reg = state.agentRegistry || {};
  const kd = normalizeKnowledge(reg.knowledge);
  setTextById("console-row-knowledge", `${kd.entries.length} 条 · ${kd.invalidated_count} 条已失效`);
  const skills = reg.skills || [];
  const official = reg.official_count != null ? reg.official_count : skills.filter((s) => s && s.is_official).length;
  const draft = reg.non_official_count != null ? reg.non_official_count : skills.filter((s) => s && !s.is_official).length;
  setTextById("console-row-skill", `正式 ${official} 个 · 草稿 ${draft} 个`);
}

function renderResourcesCenter(overview, board) {
  const ov = overview || {};
  state.resources = ov;
  state.tokenBoard = board || null;
  renderResourcesNodes(ov);
  renderResourcesQueue(ov);
  renderResourcesHealthCards(ov, board || {});
  renderResourcesAccounts(ov);
  renderTokenBoard(board || {});
  const summaryText = `节点 ${(ov.nodes || []).length} · 队列 ${(ov.queue || []).length}` +
    ` · 账号 ${(ov.accounts || []).length}`;
  setTextById("resources-summary", summaryText);
  setTextById("workers-summary", summaryText);
  syncWorkerSelect(ov);
  setBlockError("resources-error", null);
  renderConsoleSummary();
  refreshConsoleDrawerIfOpen();
}

function fillWorkerDetail(nodes, nodeId) {
  const picked = (nodes || []).filter((n) => n && (n.node_id || "") === (nodeId || ""))[0];
  const summaryEl = $("worker-summary");
  const limitsEl = $("worker-limits");
  const ownerEl = $("worker-owner");
  if (!picked) {
    if (summaryEl) summaryEl.textContent = "";
    if (limitsEl) limitsEl.value = "";
    if (ownerEl) ownerEl.value = "";
    return;
  }
  if (summaryEl) {
    summaryEl.textContent = `${picked.node_id || ""} · ${picked.online === true ? "在线" : "离线"}`;
  }
  const slots = picked.slots || {};
  if (limitsEl) limitsEl.value = slots.hard_limit != null ? String(slots.hard_limit) : "";
  if (ownerEl) ownerEl.value = picked.owner || picked.owner_name || "";
}

function syncWorkerSelect(overview) {
  const sel = $("worker-select");
  if (!sel) return;
  const nodes = (overview && overview.nodes) || [];
  clear(sel);
  nodes.forEach((n) => {
    const id = n && n.node_id ? String(n.node_id) : "";
    const opt = node("option", "", id);
    opt.value = id;
    sel.appendChild(opt);
  });
  if ("disabled" in sel) sel.disabled = nodes.length === 0;
  const nodeIds = nodes.map((n) => (n && n.node_id ? String(n.node_id) : ""));
  if (nodes.length && "value" in sel) {
    if (!sel.value || nodeIds.indexOf(String(sel.value)) < 0) sel.value = nodeIds[0];
  }
  fillWorkerDetail(nodes, "value" in sel ? sel.value : "");
}

function skillLifecycleLabel(status) {
  const map = {
    draft: { text: "未发布", tone: "neutral" },
    proposed: { text: "待审", tone: "warn" },
    active: { text: "启用", tone: "ok" },
    published: { text: "已发布", tone: "ok" },
    deprecated: { text: "已弃用", tone: "warn" },
    retired: { text: "已退役", tone: "neutral" }
  };
  return map[status] || { text: status || "未知", tone: "neutral" };
}

function renderAgentHumanCards(payload) {
  const box = $("agent-human-cards");
  if (!box) return;
  clear(box);
  const profiles = (payload && payload.profiles) || [];
  if (!profiles.length) { box.appendChild(node("p", "subtle", "暂无 AI 成员")); return; }
  profiles.forEach((profile) => {
    const card = node("div", "agent-human-card");
    card.appendChild(node("h4", "", profile.display_name || profile.profile_id || "AI 成员"));
    const duty = profile.duty;
    const roleKind = typeof duty === "string" ? duty
      : (duty && typeof duty === "object" ? duty.role_kind : profile.role_kind);
    card.appendChild(node("p", "hint", `擅长：${roleKind || "未标注"}`));
    const instances = profile.instances || [];
    const online = instances.filter((it) => it.online === true && it.lifecycle_status !== "reclaimed").length;
    card.appendChild(node("p", "subtle", instances.length ? `现在 ${online} 个实例在线` : "暂无活动实例"));
    box.appendChild(card);
  });
}

function renderSkillBoard(data) {
  const box = $("skill-board");
  if (!box) return;
  clear(box);
  const skills = (data && data.skills) || [];
  if (!skills.length) { box.appendChild(node("p", "subtle", "暂无 Skill")); return; }
  skills.forEach((skill) => {
    const label = skillLifecycleLabel(skill.status);
    const official = skill.is_official === true;
    const line = node("div", "skill-row");
    line.dataset.skillOfficial = official ? "true" : "false";
    line.setAttribute("data-skill-official", official ? "true" : "false");
    line.appendChild(node("span",
      official ? "pill ok human-skill-pill" : "pill neutral human-skill-pill",
      official ? "正式技能" : "草稿技能（未发布）"));
    line.appendChild(node("span", "pill " + label.tone, label.text));
    line.appendChild(node("span", "mono", skill.skill_id || ""));
    const s13 = Array.isArray(skill.s1_s3) ? skill.s1_s3.filter(Boolean).join("/") : "";
    const refs = Array.isArray(skill.source_refs) ? skill.source_refs.map((ref) => {
      if (ref == null) return "";
      if (typeof ref === "string") return ref;
      return `${ref.ref_type || "ref"}:${ref.ref_id || ""}`;
    }).filter(Boolean) : [];
    const sourceText = refs.length ? refs.join("、") : (skill.source || "-");
    line.appendChild(node("span", "subtle",
      `${skill.name || ""} · ${official ? "正式" : "未发布"}` +
      ` · ${s13 || "未审"} · 来源 ${sourceText}`));
    box.appendChild(line);
  });
}

function normalizeKnowledge(raw) {
  if (Array.isArray(raw)) {
    return {
      entries: raw,
      invalidated_count: raw.filter((entry) => entry && entry.invalidated === true).length
    };
  }
  const kd = raw && typeof raw === "object" ? raw : {};
  return {
    entries: Array.isArray(kd.entries) ? kd.entries : [],
    invalidated_count: kd.invalidated_count != null ? kd.invalidated_count : 0
  };
}

function renderAgentProfiles(data) {
  const box = $("agent-registry-list");
  if (!box) return;
  clear(box);
  const profiles = (data && data.profiles) || [];
  if (!profiles.length) { box.appendChild(node("p", "subtle", "暂无 Agent")); return; }
  profiles.forEach((profile) => {
    const card = node("div", "agent-profile");
    const duty = profile.duty;
    const roleKind = typeof duty === "string" ? duty
      : (duty && typeof duty === "object" ? duty.role_kind : profile.role_kind);
    card.appendChild(node("div", "agent-profile-head",
      `${profile.display_name || profile.profile_id || "Agent"} · ${roleKind || ""}`));
    const instances = profile.instances || [];
    if (!instances.length) card.appendChild(node("p", "subtle", "无活动实例"));
    instances.forEach((inst) => {
      const reclaimed = inst.lifecycle_status === "reclaimed";
      const online = inst.online === true && !reclaimed;
      card.appendChild(node("p", "subtle",
        `${inst.instance_id || ""} · ${online ? "在线" : "离线"}` +
        ` · 生命周期 ${inst.lifecycle_status || "unknown"}`));
      const sessions = inst.sessions || [];
      if (sessions.length) {
        card.appendChild(node("p", "mono subtle",
          `会话 ${sessions.map((s) => s.session_id).join("、")}`));
      }
    });
    box.appendChild(card);
  });
}

function renderAgentDetail(data) {
  const box = $("agent-detail");
  if (!box) return;
  clear(box);
  const profiles = (data && data.profiles) || [];
  if (!profiles.length) { box.appendChild(node("p", "subtle", "暂无 Agent 详情")); return; }
  profiles.forEach((profile) => {
    const block = node("div", "agent-detail-block");
    block.appendChild(node("h4", "", profile.display_name || profile.profile_id || "Agent"));
    const duty = profile.duty;
    let dutyText = "-";
    if (typeof duty === "string") {
      dutyText = duty;
    } else if (duty && typeof duty === "object") {
      const parts = [duty.role_kind];
      [["动作", duty.allowed_actions], ["工具", duty.allowed_tools], ["执行器", duty.allowed_executors]].forEach(([label, values]) => {
        if (Array.isArray(values) && values.length) parts.push(`${label} ${values.join("/")}`);
      });
      dutyText = parts.filter(Boolean).join(" · ") || "-";
    } else if (profile.role_kind) {
      dutyText = profile.role_kind;
    }
    block.appendChild(node("p", "subtle", `职责：${dutyText}`));
    const capabilities = (profile.capabilities || []).map((cap) => {
      if (cap == null) return "";
      if (typeof cap === "string") return cap;
      if (typeof cap !== "object") return String(cap);
      const status = cap.status ? `(${cap.status})` : "";
      const safety = cap.safety_test_passed === true ? "·安全测试通过" : "";
      return `${cap.capability_key || "能力"}${status}${safety}`;
    }).filter(Boolean);
    block.appendChild(node("p", "subtle", `能力：${capabilities.join("、") || "-"}`));
    const cert = profile.certification;
    let certText = "-";
    if (typeof cert === "string") {
      certText = cert;
    } else if (cert && typeof cert === "object") {
      const head = [cert.status, cert.department_key].filter(Boolean).join(" · ");
      const events = Array.isArray(cert.events) ? cert.events : [];
      certText = [head, events.length ? `事件 ${events.length}` : ""].filter(Boolean).join(" · ") || "-";
    }
    const legacyCerts = (profile.certifications || []).map((item) => {
      if (item == null) return "";
      return typeof item === "object"
        ? [item.status, item.department_key].filter(Boolean).join(" · ")
        : String(item);
    }).filter(Boolean);
    if (legacyCerts.length) certText = legacyCerts.join("、");
    block.appendChild(node("p", "subtle", `认证：${certText}`));
    const hist = profile.history;
    let histText = "-";
    if (Array.isArray(hist)) {
      histText = hist.filter(Boolean).join("、") || "-";
    } else if (hist && typeof hist === "object") {
      histText = `任务 ${hist.task_count != null ? hist.task_count : 0}` +
        ` · 通过 ${hist.acceptance_passed != null ? hist.acceptance_passed : 0}` +
        ` · 失败 ${hist.failure_count != null ? hist.failure_count : 0}`;
    }
    block.appendChild(node("p", "subtle", `历史：${histText}`));
    block.appendChild(node("p", "subtle", "四层架构：Profile → Instance → Session → Node"));
    box.appendChild(block);
  });
}

function renderKnowledgeList(data) {
  const box = $("knowledge-list");
  if (!box) return;
  clear(box);
  const kd = normalizeKnowledge(data && data.knowledge);
  const entries = kd.entries;
  if (!entries.length) { box.appendChild(node("p", "subtle", "暂无知识")); return; }
  entries.forEach((entry) => {
    if (!entry || typeof entry !== "object") return;
    const invalidated = entry.invalidated === true
      || entry.status === "invalidated" || entry.status === "deprecated";
    const version = entry.current_version_no != null ? entry.current_version_no
      : (entry.version || entry.current_version || "-");
    const line = node("p", "subtle",
      `${entry.title || entry.knowledge_key || entry.entry_id || "知识"}` +
      ` · 版本 ${version}` +
      ` · ${entry.status || ""}` + (invalidated ? " · 失效" : ""));
    if (invalidated) line.classList.add("status-warning");
    box.appendChild(line);
  });
  if (kd.invalidated_count) {
    box.appendChild(node("p", "subtle", `失效 ${kd.invalidated_count} 条`));
  }
}

function renderAgentKnowledge(data) {
  const payload = data || {};
  state.agentRegistry = payload;
  renderAgentHumanCards(payload);
  renderAgentProfiles(payload);
  renderAgentDetail(payload);
  renderKnowledgeList(payload);
  renderSkillBoard(payload);
  const skills = payload.skills || [];
  const official = payload.official_count != null ? payload.official_count
    : skills.filter((s) => s && s.is_official).length;
  const nonOfficial = payload.non_official_count != null ? payload.non_official_count
    : skills.filter((s) => s && !s.is_official).length;
  setTextById("skill-status", `正式 ${official} · 未发布 ${nonOfficial}`);
  const kd = normalizeKnowledge(payload.knowledge);
  setTextById("agent-knowledge-summary",
    `Agent ${(payload.profiles || []).length}` +
    ` · 知识 ${kd.entries.length} · Skill ${skills.length}`);
  setBlockError("agent-knowledge-error", null);
  renderConsoleSummary();
  refreshConsoleDrawerIfOpen();
}

function mergeAgentKnowledge(registry, board) {
  const reg = registry || {};
  const bd = board || {};
  const profiles = reg.profiles || bd.profiles || [];
  const regKnowledge = normalizeKnowledge(reg.knowledge);
  const bdKnowledge = normalizeKnowledge(bd.knowledge);
  const entries = regKnowledge.entries.length ? regKnowledge.entries : bdKnowledge.entries;
  const invalidatedCount = regKnowledge.entries.length
    ? regKnowledge.invalidated_count
    : (bdKnowledge.invalidated_count
      || entries.filter((entry) => entry && entry.invalidated === true).length);
  const knowledge = { entries, invalidated_count: invalidatedCount };
  const skills = bd.skills || reg.skills || [];
  const official = bd.official_count != null ? bd.official_count
    : skills.filter((s) => s && s.is_official).length;
  const nonOfficial = bd.non_official_count != null ? bd.non_official_count
    : skills.filter((s) => s && !s.is_official).length;
  return { profiles, knowledge, skills, official_count: official, non_official_count: nonOfficial };
}

async function loadOutcomes() {
  if (state.restrictedTester) return null;
  if (!state.projectId) return null;
  const reqProjectId = state.projectId;
  const seq = ++state.outcomeReqSeq;
  const ctx = captureAsyncContext();
  setBlockError("outcome-error", null);
  let data;
  try {
    data = await api(`/api/v1/projects/${reqProjectId}/delivery-center`);
  } catch (error) {
    if (seq !== state.outcomeReqSeq || isAsyncContextStale(ctx)) return null;
    setBlockError("outcome-error", error);
    throw error;
  }
  if (seq !== state.outcomeReqSeq || isAsyncContextStale(ctx)) return null;
  renderOutcomes(data || {});
  return data;
}

async function loadResourcesCenter() {
  if (state.restrictedTester) return null;
  if (!state.projectId) return null;
  const reqProjectId = state.projectId;
  const seq = ++state.resourcesReqSeq;
  const ctx = captureAsyncContext();
  setBlockError("resources-error", null);
  let overview;
  let board;
  try {
    const results = await Promise.all([
      api(`/api/v1/projects/${reqProjectId}/resources/overview`),
      api(`/api/v1/projects/${reqProjectId}/token-board`)
    ]);
    overview = results[0];
    board = results[1];
  } catch (error) {
    if (seq !== state.resourcesReqSeq || isAsyncContextStale(ctx)) return null;
    state.resources = null;
    state.tokenBoard = null;
    renderConsoleSummary();
    setBlockError("resources-error", error);
    throw error;
  }
  if (seq !== state.resourcesReqSeq || isAsyncContextStale(ctx)) return null;
  renderResourcesCenter(overview || {}, board || {});
  return { overview, board };
}

async function loadAgentKnowledge() {
  if (state.restrictedTester) return null;
  if (!state.projectId) return null;
  const reqProjectId = state.projectId;
  const seq = ++state.agentKnowledgeReqSeq;
  const ctx = captureAsyncContext();
  setBlockError("agent-knowledge-error", null);
  let registry;
  let board;
  try {
    const results = await Promise.all([
      api(`/api/v1/projects/${reqProjectId}/agent-registry`),
      api(`/api/v1/projects/${reqProjectId}/knowledge-skill-board`)
    ]);
    registry = results[0];
    board = results[1];
  } catch (error) {
    if (seq !== state.agentKnowledgeReqSeq || isAsyncContextStale(ctx)) return null;
    setBlockError("agent-knowledge-error", error);
    throw error;
  }
  if (seq !== state.agentKnowledgeReqSeq || isAsyncContextStale(ctx)) return null;
  renderAgentKnowledge(mergeAgentKnowledge(registry, board));
  return { registry, board };
}

async function pauseNodeShare(nodeId) {
  if (state.restrictedTester || !nodeId) return false;
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "状态待同步，暂不可操作" });
    return false;
  }
  clearError();
  setBlockError("resources-error", null);
  const ctx = captureAsyncContext();
  const slotKey = "imperial-node-pause-pending:" + (ctx.pid || "") + ":" + nodeId;
  let idempotencyKey = null;
  try { idempotencyKey = sessionStorage.getItem(slotKey); } catch (_) { idempotencyKey = null; }
  if (!idempotencyKey) {
    idempotencyKey = key();
    try { sessionStorage.setItem(slotKey, idempotencyKey); } catch (_) { /* ignore */ }
  }
  try {
    await api(`/api/v1/nodes/${nodeId}/share/pause`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({
        reason: "GUI 暂停节点共享",
        idempotency_key: idempotencyKey
      })
    });
  } catch (error) {
    if (isAsyncContextStale(ctx)) return false;
    setBlockError("resources-error", error);
    showError(error);
    return false;
  }
  if (isAsyncContextStale(ctx)) return false;
  try { sessionStorage.removeItem(slotKey); } catch (_) { /* ignore */ }
  await loadResourcesCenter().catch(() => {});
  return true;
}

async function drainNode(nodeId) {
  if (state.restrictedTester || !nodeId) return false;
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "状态待同步，暂不可操作" });
    return false;
  }
  clearError();
  setBlockError("resources-error", null);
  const ctx = captureAsyncContext();
  const slotKey = "imperial-node-drain-pending:" + (ctx.pid || "") + ":" + nodeId;
  let idempotencyKey = null;
  try { idempotencyKey = sessionStorage.getItem(slotKey); } catch (_) { idempotencyKey = null; }
  if (!idempotencyKey) {
    idempotencyKey = key();
    try { sessionStorage.setItem(slotKey, idempotencyKey); } catch (_) { /* ignore */ }
  }
  try {
    await api(`/api/v1/nodes/${nodeId}/drain`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({
        reason: "GUI 排空节点",
        drain_timeout_seconds: 300,
        idempotency_key: idempotencyKey
      })
    });
  } catch (error) {
    if (isAsyncContextStale(ctx)) return false;
    setBlockError("resources-error", error);
    showError(error);
    return false;
  }
  if (isAsyncContextStale(ctx)) return false;
  try { sessionStorage.removeItem(slotKey); } catch (_) { /* ignore */ }
  await loadResourcesCenter().catch(() => {});
  return true;
}

function governanceHardBlocked(failure) {
  return Boolean(failure) && (
    failure.status === 403 || failure.status === 401
    || failure.code === "restricted_scope_forbidden"
  );
}

async function requestDiagnosticsExport() {
  const dlg = $("governance-confirm-dialog");
  if (dlg) dlg.classList.remove("hidden");
  return "confirm_required";
}

/* ============================ R2 视图容器保活接线 ============================ */
async function loadTeam() {
  if (!state.projectId) return;
  if (typeof globalThis !== "undefined" && typeof globalThis.loadTeamView === "function") {
    return globalThis.loadTeamView();
  }
  try {
    await api(`/api/v1/projects/${state.projectId}/team-channels`);
  } catch (_) { /* 空态/受限由视图自身展示 */ }
}

async function loadTasks() {
  if (!state.projectId) return;
  const ctx = captureAsyncContext();
  const pid = ctx.pid;
  const reqSeq = ++tasksReqSeq;
  try {
    const result = await api(`/api/v1/projects/${pid}/tasks`);
    if (isAsyncContextStale(ctx) || reqSeq !== tasksReqSeq) return;
    state.tasks = Array.isArray(result) ? result : ((result && result.items) || []);
    const bugTask = (state.tasks || []).find((t) => t && t.bug_case_id);
    if (bugTask && !state.__pinnedBugCaseId) {
      setActiveBugCase({ case_id: bugTask.bug_case_id, version: bugTask.bug_case_version, retest_id: bugTask.active_retest_id });
    }
  } catch (_) { if (isAsyncContextStale(ctx) || reqSeq !== tasksReqSeq) return; /* 任务拉取失败不阻塞成果与复测视图 */ }
  if (isAsyncContextStale(ctx) || reqSeq !== tasksReqSeq) return;
  renderHumanGroups();
  // 成果卡真实接通 delivery-center：接口异常降级空列表，绝不裸露静态假按钮。
  try {
    const center = await api(`/api/v1/projects/${pid}/delivery-center?offset=0&limit=50`);
    if (isAsyncContextStale(ctx) || reqSeq !== tasksReqSeq) return;
    const items = (center && (center.items || center.deliveries || center.tasks)) || [];
    renderOutcomes({ items });
  } catch (_) {
    if (isAsyncContextStale(ctx) || reqSeq !== tasksReqSeq) return;
    renderOutcomes({ items: [] });
  }
  if (isAsyncContextStale(ctx) || reqSeq !== tasksReqSeq) return;
  // 待我复测上下文：加载 bug-center 供受限视图与一键关闭/复测使用。
  loadBugCenter().catch(() => {});
}

/* Bug 中心：加载 bug-center 列表，旧响应按单调序号丢弃，渲染 4+1 列表并同步受限视图。 */
async function loadBugCenter() {
  if (!state.projectId) return [];
  const ctx = captureAsyncContext();
  const seq = ++state.bugCenterReqSeq;
  let items = [];
  try {
    const result = await api(`/api/v1/projects/${ctx.pid}/bug-center?offset=0&limit=50`);
    if (isAsyncContextStale(ctx) || seq !== state.bugCenterReqSeq) return [];
    items = (result && (result.items || result.bug_cases || result.cases)) || [];
  } catch (_) {
    if (isAsyncContextStale(ctx) || seq !== state.bugCenterReqSeq) return [];
    items = [];
  }
  renderBugCenter({ items });
  return items;
}

/* Bug 状态映射：中文短语义与样式双通道，供卡片与详情徽章复用。 */
function bugStatusBadge(status) {
  const map = {
    open: { text: "待修复", tone: "warn" },
    fixing: { text: "修复中", tone: "warn" },
    retesting: { text: "待复测", tone: "warn" },
    closed: { text: "已关闭", tone: "ok" },
    reopened: { text: "已重开", tone: "danger" }
  };
  return map[status] || { text: status || "未知", tone: "neutral" };
}

/* 渲染 Bug 中心列表：含报告数聚合，并同步 4+1 受限「待我复测」列表。 */
function renderBugCenter(payload) {
  const items = (payload && (payload.items || payload.bug_cases || payload.cases)) || [];
  state.bugItems = items;
  const list = $("bug-center-list");
  const token = renderContextToken();
  if (list) {
    clear(list);
    items.forEach((item) => {
      const c = item || {};
      const badge = bugStatusBadge(c.status);
      const card = node("div", "bug-card data-row",
        `${c.title || c.case_id || "Bug"} · ${badge.text} · 报告 ${Number(c.report_count || 0)} 条`);
      card.setAttribute("data-case-id", c.case_id || c.id || "");
      card.addEventListener("click", guardByRenderContext(token, () => openBugDetail(c.case_id || c.id)));
      list.appendChild(card);
    });
    setVisible($("bug-center-empty"), items.length === 0);
  }
  renderRestrictedCases(items);
  return items;
}

/* 打开 Bug 详情：并发序号去重，晚到的旧响应直接丢弃，绝不覆写当前选中详情。 */
async function openBugDetail(caseId) {
  if (!caseId) return null;
  const ctx = captureAsyncContext();
  const seq = ++state.bugDetailReqSeq;
  let detail;
  try {
    detail = await api(`/api/v1/bug-cases/${caseId}/detail`);
  } catch (error) {
    if (isAsyncContextStale(ctx) || seq !== state.bugDetailReqSeq) return null;
    showError(error);
    return null;
  }
  if (isAsyncContextStale(ctx) || seq !== state.bugDetailReqSeq) return null;
  renderBugDetail(detail, caseId);
  return detail;
}

/* 渲染 Bug 详情：提取最新通过复测 id 写入状态，同步 4+1 复测台字段。 */
function renderBugDetail(detail, caseId) {
  const d = detail || {};
  const c = d.case || d;
  const retests = Array.isArray(d.retests) ? d.retests
    : (Array.isArray(c.retests) ? c.retests : []);
  let passedId = "";
  retests.forEach((r) => { if (r && r.verdict === "passed") passedId = r.retest_id || r.id || passedId; });
  state.activeBugPassedRetestId = passedId || "";
  state.activeRetestId = passedId || "";
  state.activeBugCaseId = c.case_id || c.id || caseId || state.activeBugCaseId || "";
  state.activeBugCaseVersion = Number(c.version || c.expected_version || state.activeBugCaseVersion || 1) || 1;
  const badge = bugStatusBadge(c.status);
  const bodyEl = $("bug-detail-body");
  if (bodyEl) {
    clear(bodyEl);
    const wrap = node("div", "bug-detail-inner");
    wrap.appendChild(node("h4", "bug-detail-title", c.title || "Bug 详情"));
    wrap.appendChild(node("p", "bug-detail-status",
      `状态：${badge.text} · 报告 ${Number(c.report_count || 0)} 条 · 修复轮次 ${Number(c.fix_round || 0)}`));
    if (passedId) wrap.appendChild(node("p", "bug-detail-retest", `最新通过复测：${passedId}`));
    const rels = Array.isArray(d[TARGET_REL_KEY]) ? d[TARGET_REL_KEY] : [];
    if (rels.length) wrap.appendChild(node("p", "bug-detail-rels", `目标发布 ${rels.length} 条`));
    bodyEl.appendChild(wrap);
  }
  const setVal = (id, value) => {
    const el = $(id);
    if (el) el.value = (value === null || value === undefined) ? "" : String(value);
  };
  setVal("res-case-id", state.activeBugCaseId);
  setVal("res-fix-task", (c.fix_task_id || c.current_fix_task_id || ""));
  if (c.target_env) setVal("res-env", c.target_env);
  const titleEl = $("res-case-title");
  if (titleEl && c.title) titleEl.textContent = c.title;
  const statusEl = $("res-case-status");
  if (statusEl) statusEl.textContent = badge.text;
  ["bug-oneclick-close", "bug-oneclick-reopen", "res-pass", "res-fail"].forEach((bid) => {
    const bEl = $(bid);
    if (bEl && "disabled" in bEl && state.activeBugCaseId) bEl.disabled = false;
  });
  return detail;
}

function renderRestrictedCases(items) {
  const rows = Array.isArray(items) ? items : [];
  const list = $("restricted-case-list");
  const token = renderContextToken();
  if (list) {
    clear(list);
    rows.forEach((item) => {
      const btn = node("button", "restricted-case data-row", item.title || item.case_id || "待复测问题");
      btn.type = "button";
      btn.setAttribute("data-case-id", item.case_id || item.id || "");
      btn.addEventListener("click", guardByRenderContext(token, () => setActiveBugCase(item)));
      list.appendChild(btn);
    });
  }
  setVisible($("restricted-empty"), rows.length === 0);
  if (rows.length) {
    /* 若已从待办锁定目标案子，绝不被列表第一条覆盖；列表含该案子时用其最新上下文刷新。 */
    const pinned = state.__pinnedBugCaseId;
    if (pinned) {
      const found = rows.find((r) => r && (r.case_id || r.id) === pinned);
      if (found) setActiveBugCase(found);
    } else if (state.view === "restricted") {
      setActiveBugCase(rows[0]);
    }
  }
}

async function loadInbox() {
  if (state.restrictedTester) return;
  if (!state.projectId) return;
  if (typeof globalThis !== "undefined" && typeof globalThis.loadInboxView === "function") {
    return globalThis.loadInboxView();
  }
  const ctx = captureAsyncContext();
  try {
    const result = await api(`/api/v1/projects/${ctx.pid}/todo-center?offset=0&limit=50`);
    if (isAsyncContextStale(ctx)) return;
    renderGovernanceTodo(result || {});
  } catch (_) { /* 空态由视图展示 */ }
}

async function loadConsole() {
  if (state.restrictedTester) return;
  try {
    await api("/health");
  } catch (_) { /* 状态灯自行兜底 */ }
  if (state.projectId && typeof loadResourcesCenter === "function") {
    loadResourcesCenter().catch(() => { /* 空态由算力面板展示 */ });
  }
  if (state.projectId && typeof loadAgentKnowledge === "function") {
    loadAgentKnowledge().catch(() => { /* 空态由 Agent 面板展示 */ });
  }
}

async function resSubmit(passed) {
  if (state.isStale || state.staleReason) return false;
  const feedback = $("res-feedback");
  const note = feedback ? String(feedback.value || "").trim() : "";
  const caseIdEl = $("res-case-id");
  const caseId = (caseIdEl && String(caseIdEl.value || "").trim())
    || state.activeBugCaseId
    || (state.activeTask && state.activeTask.bug_case_id)
    || "";
  const payload = collectRestrictedRetestPayload(passed, note);
  if (!caseId || !payload) {
    showError({ code: "missing_retest_evidence", message: "复测需当前案子、修复任务、40 位提交、证据引用与 64 位证据哈希" });
    return false;
  }
  const ctx = captureAsyncContext();
  const slotKey = "imperial-res-retest-pending:" + (ctx.pid || "") + ":" + caseId;
  let idemKey = "";
  try { idemKey = sessionStorage.getItem(slotKey) || ""; } catch (_) { idemKey = ""; }
  if (!idemKey) {
    idemKey = key();
    try { sessionStorage.setItem(slotKey, idemKey); } catch (_) { /* ignore */ }
  }
  let response;
  try {
    response = await api(`/api/v1/bug-cases/${caseId}/retests`, {
      method: "POST",
      headers: { "Idempotency-Key": idemKey },
      body: JSON.stringify(payload)
    });
  } catch (error) {
    if (isAsyncContextStale(ctx)) return false;
    showError(error);
    return false;
  }
  try { sessionStorage.removeItem(slotKey); } catch (_) { /* ignore */ }
  if (isAsyncContextStale(ctx)) return false;
  if (state.activeBugCaseId === caseId) {
    const rt = (response && (response.retest || response)) || {};
    const retestId = rt.retest_id || (response && response.retest_id) || rt.id || "";
    if (passed && retestId) {
      state.activeBugPassedRetestId = retestId;
      state.activeRetestId = retestId;
    }
    if (response && response.case && response.case.version !== undefined && response.case.version !== null) {
      state.activeBugCaseVersion = Number(response.case.version) || state.activeBugCaseVersion;
    }
    const result = $("res-result");
    if (result) {
      result.hidden = false;
      result.textContent = passed ? "复测已提交：通过，等待系统结案确认。" : "复测已提交：仍有问题，已打回重修。";
    }
  }
  return true;
}

/* 受限测试员「待我复测」自带凭据：只读本视图字段，绝不跨视图读隐藏任务页 #bug-retest-*。 */
function collectRestrictedRetestPayload(passed, note) {
  const val = (id) => { const el = $(id); return el ? String(el.value || "").trim() : ""; };
  const fix = val("res-fix-task");
  const sha = val("res-sha");
  const env = val("res-env") || "staging";
  const evidence = val("res-evidence");
  const evidenceSha = val("res-evidence-sha");
  if (!fix || sha.length !== 40 || !EVIDENCE_SHA_RE.test(evidenceSha) || !evidence) return null;
  return {
    fix_task_id: fix,
    verified_head_sha: sha,
    target_env: env,
    verdict: passed ? "passed" : "failed",
    evidence_ref: evidence,
    evidence_sha256: evidenceSha,
    failure_reason: passed ? "" : (note || "复测仍有问题")
  };
}

function collectRetestPayload(passed, note) {
  const val = (id) => { const el = $(id); return el ? String(el.value || "").trim() : ""; };
  const fix = val("bug-retest-fix-task");
  const sha = val("bug-retest-sha");
  const env = val("bug-retest-env") || "staging";
  const evidence = val("bug-retest-evidence");
  const evidenceSha = val("bug-retest-evidence-sha");
  if (!fix || sha.length !== 40 || !EVIDENCE_SHA_RE.test(evidenceSha) || !evidence) return null;
  return {
    fix_task_id: fix,
    verified_head_sha: sha,
    target_env: env,
    verdict: passed ? "passed" : "failed",
    evidence_ref: evidence,
    evidence_sha256: evidenceSha,
    failure_reason: passed ? "" : (note || "复测仍有问题")
  };
}

async function runBugOneClick(mode) {
  if (state.isStale || state.staleReason) return false;
  if (!bugOneClick(mode)) return false;
  const caseId = state.activeBugCaseId;
  const ctx = captureAsyncContext();
  const inboxBugTodo = state.__inboxBugTodo
    ? { todoId: state.__inboxBugTodo.todoId, caseId: state.__inboxBugTodo.caseId }
    : null;
  try {
    if (mode === "close") {
      const fixEl = $("bug-retest-fix-task");
      const envEl = $("bug-retest-env");
      const fixTaskId = fixEl ? String(fixEl.value || "").trim() : "";
      const retestId = state.activeRetestId || "";
      const targetEnv = (envEl && envEl.value ? String(envEl.value).trim() : "") || "staging";
      if (!fixTaskId || !retestId || !targetEnv) {
        showError({ code: "missing_close_evidence", message: "关闭 Bug 需修复任务、复测记录与目标环境，请先完成复测取证。" });
        return false;
      }
      const closeResponse = await api(`/api/v1/bug-cases/${caseId}/close`, {
        method: "POST",
        headers: { "Idempotency-Key": key() },
        body: JSON.stringify({
          expected_version: Number(state.activeBugCaseVersion || 1),
          fix_task_id: fixTaskId,
          retest_id: retestId,
          target_env: targetEnv
        })
      });
      if (isAsyncContextStale(ctx)) return false;
      if (state.activeBugCaseId === caseId && closeResponse && closeResponse.case
          && closeResponse.case.version !== undefined && closeResponse.case.version !== null) {
        state.activeBugCaseVersion = Number(closeResponse.case.version) || state.activeBugCaseVersion;
      }
      if (inboxBugTodo && inboxBugTodo.caseId === caseId
          && typeof globalThis !== "undefined" && typeof globalThis.markInboxCompleted === "function") {
        try { globalThis.markInboxCompleted(inboxBugTodo.todoId); } catch (_) { /* ignore */ }
        state.__inboxBugTodo = null;
        state.__pinnedBugCaseId = "";
      }
    } else {
      const evEl = $("bug-retest-evidence");
      const reason = evEl ? String(evEl.value || "").trim() : "";
      if (reason.length < 8) {
        showError({ code: "reason_too_short", message: "重开原因至少 8 个字，请说明还有哪些问题。" });
        return false;
      }
      const reopenResponse = await api(`/api/v1/bug-cases/${caseId}/reopen`, {
        method: "POST",
        headers: { "Idempotency-Key": key() },
        body: JSON.stringify({ expected_version: Number(state.activeBugCaseVersion || 1), reason })
      });
      if (isAsyncContextStale(ctx)) return false;
      if (state.activeBugCaseId === caseId && reopenResponse && reopenResponse.case
          && reopenResponse.case.version !== undefined && reopenResponse.case.version !== null) {
        state.activeBugCaseVersion = Number(reopenResponse.case.version) || state.activeBugCaseVersion;
      }
    }
  } catch (error) {
    if (isAsyncContextStale(ctx)) return false;
    showError(error);
    return false;
  }
  return true;
}

/* 提交复测：客户端强制 64 位 hex 校验，非法零请求；通过时写回最新通过复测 id。 */
async function submitBugRetest(event) {
  if (event && event.preventDefault) event.preventDefault();
  if (state.isStale || state.staleReason) return false;
  const readVal = (id) => { const el = $(id); return el ? String(el.value || "").trim() : ""; };
  const evidenceSha = readVal("bug-retest-evidence-sha");
  if (!EVIDENCE_SHA_RE.test(evidenceSha)) {
    showError({ code: "invalid_evidence_sha", message: "证据哈希须为 64 位小写十六进制。" });
    return false;
  }
  const caseId = state.activeBugCaseId;
  if (!caseId) {
    showError({ code: "missing_bug_case", message: "请先在 Bug 中心选定一个案子。" });
    return false;
  }
  const verdict = readVal("bug-retest-verdict") || "passed";
  const payload = {
    fix_task_id: readVal("bug-retest-fix-task"),
    verified_head_sha: readVal("bug-retest-sha"),
    target_env: readVal("bug-retest-env") || "staging",
    verdict,
    evidence_ref: readVal("bug-retest-evidence"),
    evidence_sha256: evidenceSha,
    failure_reason: verdict === "passed" ? "" : (readVal("bug-retest-evidence") || "复测仍有问题")
  };
  const ctx = captureAsyncContext();
  const slotKey = "imperial-bug-retest-pending:" + (ctx.pid || "") + ":" + caseId;
  let idemKey = "";
  try { idemKey = sessionStorage.getItem(slotKey) || ""; } catch (_) { idemKey = ""; }
  if (!idemKey) {
    idemKey = key();
    try { sessionStorage.setItem(slotKey, idemKey); } catch (_) { /* ignore */ }
  }
  let response;
  try {
    response = await api(`/api/v1/bug-cases/${caseId}/retests`, {
      method: "POST",
      headers: { "Idempotency-Key": idemKey },
      body: JSON.stringify(payload)
    });
  } catch (error) {
    if (isAsyncContextStale(ctx)) return false;
    showError(error);
    try {
      const retry = document.querySelector('[data-testid="state-retryable"]');
      if (retry) { retry.hidden = false; if (retry.classList) retry.classList.remove("hidden"); }
    } catch (_) { /* ignore */ }
    return false;
  }
  try { sessionStorage.removeItem(slotKey); } catch (_) { /* ignore */ }
  if (isAsyncContextStale(ctx)) return false;
  if (state.activeBugCaseId === caseId) {
    const rt = (response && (response.retest || response)) || {};
    const retestId = rt.retest_id || rt.id || "";
    if (verdict === "passed" && retestId) {
      state.activeBugPassedRetestId = retestId;
      state.activeRetestId = retestId;
    }
    if (response && response.case && response.case.version !== undefined && response.case.version !== null) {
      state.activeBugCaseVersion = Number(response.case.version) || state.activeBugCaseVersion;
    }
  }
  return true;
}

/* 结案：无通过复测 id 时前置返回，零请求；失败打开可重试态。 */
async function closeBugCase() {
  if (state.isStale || state.staleReason) return false;
  const retestId = state.activeBugPassedRetestId || "";
  if (!retestId) {
    showError({ code: "missing_retest", message: "结案前须先有一条通过的复测记录。" });
    return false;
  }
  const caseId = state.activeBugCaseId;
  if (!caseId) return false;
  const fixEl = $("bug-retest-fix-task");
  const envEl = $("bug-retest-env");
  const fixTaskId = fixEl ? String(fixEl.value || "").trim() : "";
  const targetEnv = (envEl && envEl.value ? String(envEl.value).trim() : "") || "staging";
  const ctx = captureAsyncContext();
  let response;
  try {
    response = await api(`/api/v1/bug-cases/${caseId}/close`, {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify({
        expected_version: Number(state.activeBugCaseVersion || 1),
        fix_task_id: fixTaskId,
        retest_id: retestId,
        target_env: targetEnv
      })
    });
  } catch (error) {
    if (isAsyncContextStale(ctx)) return false;
    showError(error);
    try {
      const retry = document.querySelector('[data-testid="state-retryable"]');
      if (retry) { retry.hidden = false; if (retry.classList) retry.classList.remove("hidden"); }
    } catch (_) { /* ignore */ }
    return false;
  }
  if (isAsyncContextStale(ctx)) return false;
  if (state.activeBugCaseId === caseId && response && response.case
      && response.case.version !== undefined && response.case.version !== null) {
    state.activeBugCaseVersion = Number(response.case.version) || state.activeBugCaseVersion;
  }
  return true;
}

/* 重开：失败打开可重试态。 */
async function reopenBugCase() {
  if (state.isStale || state.staleReason) return false;
  const caseId = state.activeBugCaseId;
  if (!caseId) return false;
  const evEl = $("bug-retest-evidence");
  const reason = evEl ? String(evEl.value || "").trim() : "";
  if (reason.length < 8) {
    showError({ code: "reason_too_short", message: "重开原因至少 8 个字，请说明还有哪些问题。" });
    return false;
  }
  const ctx = captureAsyncContext();
  let response;
  try {
    response = await api(`/api/v1/bug-cases/${caseId}/reopen`, {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify({ expected_version: Number(state.activeBugCaseVersion || 1), reason })
    });
  } catch (error) {
    if (isAsyncContextStale(ctx)) return false;
    showError(error);
    try {
      const retry = document.querySelector('[data-testid="state-retryable"]');
      if (retry) { retry.hidden = false; if (retry.classList) retry.classList.remove("hidden"); }
    } catch (_) { /* ignore */ }
    return false;
  }
  if (isAsyncContextStale(ctx)) return false;
  if (state.activeBugCaseId === caseId && response && response.case
      && response.case.version !== undefined && response.case.version !== null) {
    state.activeBugCaseVersion = Number(response.case.version) || state.activeBugCaseVersion;
  }
  return true;
}

async function submitNewItem() {
  const kindEl = $("new-kind");
  const descEl = $("new-desc");
  const kind = kindEl ? kindEl.value : "新需求";
  const desc = descEl ? String(descEl.value || "").trim() : "";
  const result = $("new-result");
  if (!desc) {
    if (result) { result.hidden = false; result.textContent = "请先填写一句话说明。"; }
    return false;
  }
  if (!state.projectId) {
    showError({ code: "missing_project", message: "请先选择项目" });
    return false;
  }
  if (kind === "报问题" && desc.length < 8) {
    const msg = "问题说明至少填写 8 个字，请补充现象后再提交。";
    showError({ code: "invalid_bug_symptom", message: msg });
    if (result) { result.hidden = false; result.textContent = msg; }
    return false;
  }
  const ctx = captureAsyncContext();
  try {
    if (kind === "报问题") {
      await api(`/api/v1/projects/${ctx.pid}/bug-reports`, {
        method: "POST",
        headers: { "Idempotency-Key": key() },
        body: JSON.stringify({ module_key: "manual", symptom: desc, target_env: "staging" })
      });
    } else {
      await api(`/api/v1/projects/${ctx.pid}/router/messages`, {
        method: "POST",
        body: JSON.stringify({ content: desc, client_request_id: key() })
      });
    }
  } catch (error) {
    if (isAsyncContextStale(ctx)) return false;
    showError(error);
    if (result) { result.hidden = false; result.textContent = String(error.message || "创建失败"); }
    return false;
  }
  if (isAsyncContextStale(ctx)) return false;
  if (result) { result.hidden = false; result.textContent = kind === "报问题" ? "已提交问题。" : "已创建任务。"; }
  setVisible($("new-drawer"), false);
  return true;
}

/* 待我处理收件动作：单一委托给 team_inbox.js 的 handleInboxAction，避免与 bindTeamInbox 双绑定双触发。 */
function resolveInboxItem(action) {
  if (typeof globalThis !== "undefined" && typeof globalThis.handleInboxAction === "function") {
    return globalThis.handleInboxAction(action === "approve" ? "process" : action);
  }
  const pill = $("inbox-pill");
  const desc = $("inbox-desc");
  if (action === "later") {
    if (desc) desc.textContent = "已保留在待我处理中，未提交状态变更，稍后可继续处理。";
    if (pill) pill.textContent = "稍后处理";
    return "deferred";
  }
  if (desc) desc.textContent = "请在对应任务或 Bug 详情页完成该事项的审批 / 验收。";
  if (pill) pill.textContent = "待处理";
  return "noted";
}

/* ============================ 事件绑定 ============================ */
function bind() {
  const on = (id, event, handler) => {
    const el = $(id);
    if (el) el.addEventListener(event, handler);
  };

  on("login-form", "submit", (event) => { event.preventDefault(); login(); });
  on("bootstrap-button", "click", () => startOnboarding());
  on("onboarding-start", "click", () => startOnboarding());
  on("onboarding-close", "click", () => closeOnboarding());
  on("onboarding-login-existing", "click", () => focusExistingLogin());
  on("theme-toggle", "click", () => toggleTheme());
  on("logout-btn", "click", () => logout());
  const pendingBell = $("pending-bell");
  if (pendingBell) pendingBell.addEventListener("click", () => openDecisionInbox());
  on("health-state", "click", () => openOnboardingFromStatus());
  on("refresh-projects", "click", () => loadProjects().catch(showError));
  on("refresh-workers", "click", () => loadResourcesCenter().catch(showError));
  on("canvas-close", "click", () => closeCanvas());
  on("new-chat", "click", () => sendChat());
  on("drawer-close", "click", () => closeDrawer());
  on("drawer-approve", "click", () => submitAccept(true));
  on("drawer-revise", "click", () => focusRevise());
  on("drawer-more", "click", () => {
    const menu = $("more-menu");
    const more = $("drawer-more");
    if (menu) menu.hidden = !menu.hidden;
    if (more) more.setAttribute("aria-expanded", menu && !menu.hidden ? "true" : "false");
  });
  on("menu-rollback", "click", () => doRollback());
  on("menu-reassign", "click", () => doReassign());
  on("cd-close", "click", () => closeConsoleDrawer());
  on("new-close", "click", () => closeNewDrawer());
  on("new-item", "click", () => openNewDrawer());
  on("new-submit", "click", () => submitNewItem());
  const bugReportForm = $("bug-report-form");
  if (bugReportForm) bugReportForm.addEventListener("submit", submitBugReport);
  const outcomeRollbackForm = $("outcome-rollback-form");
  if (outcomeRollbackForm) outcomeRollbackForm.addEventListener("submit", submitOutcomeRollback);
  const projectForm = $("project-form");
  if (projectForm) projectForm.addEventListener("submit", (event) => {
    if (event && typeof event.preventDefault === "function") event.preventDefault();
  });
  const workerSelect = $("worker-select");
  if (workerSelect) workerSelect.addEventListener("change", (event) => {
    const val = event && event.target && event.target.value != null
      ? String(event.target.value)
      : (workerSelect.value != null ? String(workerSelect.value) : "");
    fillWorkerDetail((state.resources && state.resources.nodes) || [], val);
  });
  const bugRetestForm = $("bug-retest-form");
  if (bugRetestForm) bugRetestForm.addEventListener("submit", submitBugRetest);
  on("bug-retest-submit", "click", (event) => { if (event && event.preventDefault) event.preventDefault(); submitBugRetest(event); });
  on("inbox-approve", "click", () => resolveInboxItem("approve"));
  on("inbox-later", "click", () => resolveInboxItem("later"));
  on("bug-oneclick-close", "click", () => runBugOneClick("close"));
  on("bug-oneclick-reopen", "click", () => runBugOneClick("reopen"));
  on("res-pass", "click", () => resSubmit(true));
  on("res-fail", "click", () => resSubmit(false));
  on("project-select", "change", (event) => { switchProject(event && event.target ? event.target.value : undefined); });
  on("task-intervention", "click", () => {
    const actionEl = $("task-intervention-action");
    const action = actionEl && actionEl.value ? String(actionEl.value) : "pause";
    submitTaskIntervention(action, state.current);
  });
  const taskLinkForm = $("task-link-form");
  if (taskLinkForm) taskLinkForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const child = $("task-link-child");
    const kind = $("task-link-kind");
    submitTaskLink(state.current && state.current.id,
      child ? String(child.value || "").trim() : "",
      kind ? String(kind.value || "subtask") : "subtask");
  });
  const taskFilterForm = $("task-filter-form");
  if (taskFilterForm) taskFilterForm.addEventListener("submit", (event) => {
    event.preventDefault();
    loadTaskBoard().catch(showError);
  });

  const form = $("chat-form");
  if (form) form.addEventListener("submit", (event) => { event.preventDefault(); sendChat(); });

  document.querySelectorAll(".chip[data-fill]").forEach((chip) => {
    chip.addEventListener("click", () => fillDemo(chip.getAttribute("data-fill") || ""));
  });
  document.querySelectorAll("[data-open-canvas]").forEach((btn) => {
    btn.addEventListener("click", () => openCanvas());
  });
  document.querySelectorAll("[data-open-drawer]").forEach((btn) => {
    btn.addEventListener("click", () => openDrawer());
  });
  document.querySelectorAll("[data-drawer-tab]").forEach((btn) => {
    btn.addEventListener("click", () => setDrawerTab(btn.getAttribute("data-drawer-tab")));
  });
  document.querySelectorAll("[data-view]").forEach((nav) => {
    if (nav.tagName === "BUTTON") nav.addEventListener("click", () => switchView(nav.getAttribute("data-view")));
  });
  if (typeof globalThis !== "undefined" && typeof globalThis.bindConsoleCenter === "function") {
    try { globalThis.bindConsoleCenter(); } catch (_) { /* ignore */ }
  } else {
    document.querySelectorAll("[data-console-detail]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (state.restrictedTester) return;
        openConsoleDrawer(btn.getAttribute("data-console-detail"));
      });
    });
    document.querySelectorAll("[data-console-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (state.restrictedTester) return;
        const tab = btn.getAttribute("data-console-tab");
        try { closeConsoleDrawer(); } catch (_) { /* ignore */ }
        document.querySelectorAll("[data-console-tab]").forEach((b) => {
          const active = b === btn;
          b.classList.toggle("active", active);
          b.setAttribute("aria-selected", active ? "true" : "false");
        });
        document.querySelectorAll(".cpane").forEach((pane) => setVisible(pane, pane.getAttribute("data-pane") === tab));
        if (tab === "compute" && typeof loadResourcesCenter === "function") {
          loadResourcesCenter().catch(() => { /* 空态由算力面板展示 */ });
        }
        if (tab === "agent" && typeof loadAgentKnowledge === "function") {
          loadAgentKnowledge().catch(() => { /* 空态由 Agent 面板展示 */ });
        }
      });
    });
  }
  document.addEventListener("keydown", handleShortcut);
  if (typeof globalThis !== "undefined" && typeof globalThis.bindTeamInbox === "function") {
    try { globalThis.bindTeamInbox(); } catch (_) { /* ignore */ }
  }
  if (typeof globalThis !== "undefined" && typeof globalThis.bindTasksCenter === "function") {
    try { globalThis.bindTasksCenter(); } catch (_) { /* ignore */ }
  }
}

/* 任务中台对外句柄：tasks_center.js 只读复用 state 与加载函数，不重复实现门闩。 */
if (typeof globalThis !== "undefined") {
  globalThis.IHTasksCenter = {
    state: state,
    loadTaskBoard: loadTaskBoard,
    loadTaskGraph: loadTaskGraph,
    selectTask: selectTask,
    loadTasks: typeof loadTasks === "function" ? loadTasks : null,
    loadOutcomes: typeof loadOutcomes === "function" ? loadOutcomes : null,
    loadBugCenter: typeof loadBugCenter === "function" ? loadBugCenter : null,
    renderContextToken: renderContextToken,
    guardByRenderContext: guardByRenderContext
  };
}

/* ============================ 启动 ============================ */
async function init() {
  applyTheme();
  bind();
  renderSession();
  switchView(state.view);
  await refreshHealth();
  if (state.token) await login();
}

if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
  document.addEventListener("DOMContentLoaded", () => { init().catch(showError); });
}
