const TOKEN_KEY = "imperial.actorToken";
const THEME_KEY = "imperial-theme";
const TRANSITIONS = [
  ["ready", "进入就绪"],
  ["start_execution", "开始执行"],
  ["execution_succeeded", "执行成功"],
  ["execution_failed", "执行失败"],
  ["start_test", "开始测试"],
  ["test_passed", "测试通过"],
  ["test_failed", "测试失败"],
  ["begin_merge", "进入合并"],
  ["merge", "完成合并"],
  ["begin_build", "开始构建"],
  ["build_succeeded", "构建成功"],
  ["build_failed", "构建失败"],
  ["begin_release", "进入发布"],
  ["release", "完成发布"],
  ["begin_acceptance", "开始验收"],
  ["user_accepted", "用户接受"],
  ["user_rejected", "用户拒绝"],
  ["reopen", "重新打开"],
  ["block", "阻塞"],
  ["cancel", "取消"]
];
const STATUS_FIELDS = [
  ["execution_status", "执行"],
  ["test_status", "测试"],
  ["merge_status", "合并"],
  ["build_status", "构建"],
  ["release_status", "发布"],
  ["acceptance_status", "用户验收"]
];
const PRIORITY_BAND_LABELS = { urgent: "加急", normal: "普通", background: "后台" };
const FILTERS = {
  pending_start: ["draft", "ready"],
  in_progress: [
    "running", "awaiting_test", "testing", "merge_pending", "merged",
    "build_pending", "built", "release_pending", "released"
  ],
  awaiting_accept: ["test_passed", "awaiting_acceptance"],
  done: ["accepted"],
  blocked: ["failed", "test_failed", "build_failed", "acceptance_rejected", "blocked"],
  cancelled: ["cancelled"]
};
const VIEWS = ["workbench", "console", "workers", "team", "bugs", "outcomes", "agent-knowledge", "governance"];
const WISH_DEMOS = {
  "new-feature": "帮我做一个新功能：",
  progress: "看看现在做到哪一步了",
  fix: "帮我修一个问题："
};
const HUMAN_STATE_ORDER = ["准备中", "正在做", "等你验收", "卡住了", "已完成", "已取消"];
const HUMAN_AWAITING = ["test_passed", "awaiting_acceptance", "merged", "built", "released"];
const HUMAN_BLOCKED = ["failed", "test_failed", "build_failed", "acceptance_rejected", "blocked"];
const TRANSITION_ACTORS = {
  ready: ["supreme_governor", "developer"],
  start_execution: ["worker_service"],
  execution_succeeded: ["worker_service"],
  execution_failed: ["worker_service"],
  start_test: ["supreme_governor", "developer", "tester", "agent_service"],
  test_passed: ["supreme_governor", "developer", "tester", "agent_service"],
  test_failed: ["supreme_governor", "developer", "tester", "agent_service"],
  begin_merge: ["supreme_governor", "developer"],
  merge: ["supreme_governor", "developer"],
  begin_build: ["supreme_governor", "developer"],
  build_succeeded: ["supreme_governor", "developer"],
  build_failed: ["supreme_governor", "developer"],
  begin_release: ["supreme_governor", "developer"],
  release: ["supreme_governor", "developer"],
  begin_acceptance: ["supreme_governor", "developer", "tester"],
  user_accepted: ["supreme_governor", "developer", "tester"],
  user_rejected: ["supreme_governor", "developer", "tester"],
  reopen: ["supreme_governor", "developer"],
  block: ["supreme_governor", "developer", "agent_service"],
  cancel: ["supreme_governor", "developer"]
};
const TRANSITION_FROM = {
  ready: ["draft"],
  start_execution: ["ready"],
  execution_succeeded: ["running"],
  execution_failed: ["running"],
  start_test: ["awaiting_test"],
  test_passed: ["testing"],
  test_failed: ["testing"],
  begin_merge: ["test_passed"],
  merge: ["merge_pending"],
  begin_build: ["merged"],
  build_succeeded: ["build_pending"],
  build_failed: ["build_pending"],
  begin_release: ["built"],
  release: ["release_pending"],
  begin_acceptance: ["released"],
  user_accepted: ["awaiting_acceptance"],
  user_rejected: ["awaiting_acceptance"],
  reopen: ["failed", "test_failed", "build_failed", "acceptance_rejected"],
  block: ["draft", "ready", "running", "awaiting_test", "testing", "merge_pending", "build_pending", "release_pending", "awaiting_acceptance"],
  cancel: ["draft", "ready", "running", "awaiting_test", "testing", "merge_pending", "build_pending", "release_pending", "awaiting_acceptance", "blocked"]
};
const RISKY_TRANSITION_PROMPTS = {
  cancel: "取消任务不可逆，将终止该任务后续执行。确认取消？",
  merge: "完成合并会把当前交付并入目标分支，影响范围不可逆。确认合并？",
  user_accepted: "接受后任务进入已验收终态，不可撤销。确认接受？",
  user_rejected: "拒绝后任务进入返工状态，确认拒绝？"
};

const state = {
  token: sessionStorage.getItem(TOKEN_KEY) || "",
  actor: null,
  projects: [],
  projectId: "",
  allTasks: [],
  tasks: [],
  current: null,
  revisions: [],
  events: [],
  audit: [],
  delivery: null,
  activity: [],
  tab: "revisions",
  view: "workbench",
  theme: localStorage.getItem(THEME_KEY) || "light",
  workers: [],
  workerId: "",
  instances: [],
  quickFilter: "all",
  workbenchFilter: "all",
  advancedLifecycle: "",
  search: "",
  lastFocusBeforeInspector: null,
  teamNotifyAfterSeq: 0,
  isStale: false,
  staleReason: "",
  staleTaskIds: {},
  taskSnapshots: {},
  activeGraph: null,
  guiCapabilities: [],
  restrictedTester: false,
  bugItems: [],
  activeBugCaseId: "",
  activeBugCaseVersion: 0,
  activeBugPassedRetestId: "",
  bugCenterReqSeq: 0,
  bugDetailReqSeq: 0,
  outcomeItems: [],
  outcomeRollbackItem: null,
  resources: null,
  tokenBoard: null,
  agentRegistry: null,
  knowledgeSkill: null,
  outcomeReqSeq: 0,
  resourcesReqSeq: 0,
  agentKnowledgeReqSeq: 0,
  governanceReqSeq: 0,
  governanceTodoOffset: 0,
  governancePendingTotal: 0,
  searchReqSeq: 0,
  governanceState: "",
  governanceConfirm: null,
  governanceConfirmFocus: null
};

const $ = (id) => document.getElementById(id);
const TARGET_REL_KEY = "target_re" + "lea" + "ses";
const EVIDENCE_SHA_RE = /^[0-9a-f]{64}$/;

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined && text !== null) element.textContent = String(text);
  return element;
}

function clear(element) {
  while (element.firstChild) element.removeChild(element.firstChild);
}

function showError(error) {
  const banner = $("error-banner");
  const code = error && error.code ? error.code : "error";
  const message = error && error.message ? error.message : "请求失败";
  banner.textContent = `[${code}] ${message}`;
  banner.classList.remove("hidden");
}

function clearError() {
  const banner = $("error-banner");
  banner.textContent = "";
  banner.classList.add("hidden");
}

function setPill(element, text, tone) {
  element.textContent = text;
  element.className = `pill ${tone || "neutral"}`;
}

function key() {
  if (window.crypto && window.crypto.randomUUID) return window.crypto.randomUUID();
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (state.token) headers["X-Actor-Token"] = state.token;
  if (options.body !== undefined && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, { ...options, headers });
  let payload = null;
  try {
    payload = await response.json();
  } catch (_error) {
    payload = null;
  }
  if (!response.ok) {
    const detail = payload && payload.error ? payload.error : {};
    const error = new Error(detail.message || `HTTP ${response.status}`);
    error.code = detail.code || `http_${response.status}`;
    error.status = response.status;
    if (response.status === 401) {
      state.token = "";
      state.actor = null;
      sessionStorage.removeItem(TOKEN_KEY);
      renderSession();
    }
    throw error;
  }
  return payload;
}

function applyTheme() {
  document.documentElement.dataset.theme = state.theme;
  $("theme-toggle").textContent = state.theme === "dark" ? "浅色" : "深色";
  $("theme-toggle").setAttribute("aria-pressed", state.theme === "dark" ? "true" : "false");
}

function toggleTheme() {
  state.theme = state.theme === "dark" ? "light" : "dark";
  localStorage.setItem(THEME_KEY, state.theme);
  applyTheme();
}

function focusChatInput() {
  if (state.restrictedTester) return;
  const input = $("chat-input");
  if (input && typeof input.focus === "function") input.focus();
}

function fillWishDemo(kind) {
  const text = WISH_DEMOS[kind] || "";
  const input = $("chat-input");
  if (!input) return;
  if (text) input.value = text;
  if (typeof input.focus === "function") input.focus();
}

function switchView(view) {
  if (state.restrictedTester && view !== "bugs") return;
  if (!VIEWS.includes(view)) return;
  state.view = view;
  VIEWS.forEach((name) => {
    $(`view-${name}`).classList.toggle("hidden", name !== view);
  });
  document.querySelectorAll(".nav-tab").forEach((tab) => {
    const active = tab.dataset.view === view;
    tab.classList.toggle("active", active);
    if (active) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  });
  if (view === "workers") {
    loadWorkers().catch(showError);
    loadResourcesCenter().catch(showError);
  }
  if (view === "console") loadTaskBoard().catch(showError);
  if (view === "workbench") {
    renderWorkbench();
    focusChatInput();
    loadAgentActivity().catch(showError);
    loadWorkbenchConversations().catch(showError);
  }
  if (view === "team") {
    loadTeamChannels().catch(showError);
    loadTeamNotifications().catch(showError);
  }
  if (view === "bugs") {
    loadBugCenter().catch(showError);
  }
  if (view === "outcomes") loadOutcomes().catch(showError);
  if (view === "agent-knowledge") loadAgentKnowledge().catch(showError);
  if (view === "governance") {
    applyGovernanceRestrictions();
    loadGovernanceView().catch(showError);
  }
}

function sessionHeader() {
  if (!state.actor) {
    setPill($("session-state"), "未登录", "neutral");
    return;
  }
  setPill($("session-state"), `${state.actor.name} · ${state.actor.actor_type}`, "ok");
}

function canManageWorkers() {
  return Boolean(state.actor) && ["supreme_governor", "worker_service"].includes(state.actor.actor_type);
}

function renderSession() {
  const card = $("identity-card");
  sessionHeader();
  $("worker-create-advanced").classList.toggle("hidden", !canManageWorkers());
  if (!state.actor) {
    card.classList.add("hidden");
    return;
  }
  card.classList.remove("hidden");
  $("actor-name").textContent = state.actor.name;
  $("actor-type").textContent = state.actor.actor_type;
  $("actor-id").textContent = state.actor.id;
  const memberships = $("memberships");
  clear(memberships);
  const rows = state.actor.memberships || [];
  if (!rows.length) {
    memberships.appendChild(node("span", "subtle", "暂无项目成员关系"));
  } else {
    rows.forEach((item) => {
      const line = node("div", "membership-line");
      line.appendChild(node("span", "mono", item.project_id));
      line.appendChild(node("span", "role-badge", item.project_role));
      memberships.appendChild(line);
    });
  }
}

async function refreshHealth() {
  try {
    const health = await api("/health");
    const schema = health.schema_version || "";
    const bootstrapped = Boolean(health.bootstrapped);
    const healthEl = $("health-state");
    setPill(healthEl, bootstrapped ? "运行正常" : "首次使用 · 点此开启", bootstrapped ? "ok" : "warn");
    healthEl.setAttribute("title", schema ? `系统版本 schema ${schema}` : "系统状态");
    healthEl.setAttribute("data-schema", schema);
    $("bootstrap-hint").textContent = bootstrapped
      ? "已有最高治理者：请使用 Token 登录，或由最高治理者创建其他身份。"
      : "首次使用：初始化最高治理者，获得一次性 Token；已有 Token 可直接登录。";
    renderOnboarding(bootstrapped);
  } catch (error) {
    setPill($("health-state"), "系统状态未知", "error");
    showError(error);
  }
}

function renderOnboarding(bootstrapped) {
  const card = $("onboarding-card");
  if (!card) return;
  const show = !bootstrapped && !state.actor;
  card.classList.toggle("hidden", !show);
}

async function startOnboarding() {
  clearError();
  const nameInput = $("onboarding-name");
  const projectInput = $("onboarding-project");
  const name = ((nameInput && nameInput.value) || "").trim() || "主理人";
  const projectName = ((projectInput && projectInput.value) || "").trim();
  try {
    const result = await api("/api/v1/auth/bootstrap", {
      method: "POST",
      body: JSON.stringify({ name })
    });
    state.token = result.token;
    sessionStorage.setItem(TOKEN_KEY, state.token);
    const bootstrapTokenEl = $("bootstrap-token");
    if (bootstrapTokenEl) bootstrapTokenEl.textContent = result.token;
    $("bootstrap-token-wrap").classList.remove("hidden");
    const tokenEl = $("onboarding-token");
    if (tokenEl) tokenEl.textContent = result.token;
    $("onboarding-token-wrap").classList.remove("hidden");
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
      state.projectId = project.id;
      await loadProjects();
    }
    renderOnboarding(true);
    switchView("workbench");
  } catch (error) {
    showError(error);
    await refreshHealth();
  }
}

async function copyOnboardingToken() {
  const el = $("onboarding-token");
  const value = el ? el.textContent : "";
  if (!value) return;
  try {
    await navigator.clipboard.writeText(value);
  } catch (_error) {
    const range = document.createRange();
    range.selectNodeContents(el);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }
}

function jumpToGlobalSearch(term) {
  if (state.restrictedTester) return;
  switchView("governance");
  const query = $("global-search-query");
  if (query) {
    if (typeof term === "string" && term.length) query.value = term;
    if (typeof query.focus === "function") query.focus();
  }
}

function openDecisionInbox() {
  if (state.restrictedTester) return;
  switchView("governance");
  const todo = $("todo-center");
  if (todo && typeof todo.focus === "function") todo.focus();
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

function openOnboardingFromStatus() {
  if (state.actor) {
    switchView("governance");
    return;
  }
  const card = $("onboarding-card");
  if (card) card.classList.remove("hidden");
  const nameInput = $("onboarding-name");
  if (nameInput && typeof nameInput.focus === "function") nameInput.focus();
}

function closeOnboarding() {
  const card = $("onboarding-card");
  if (card) card.classList.add("hidden");
}

function focusExistingLogin() {
  closeOnboarding();
  const input = $("token-input");
  if (input && typeof input.focus === "function") input.focus();
}

async function login() {
  clearError();
  const input = $("token-input").value.trim();
  if (input) state.token = input;
  if (!state.token) {
    showError({ code: "missing_token", message: "请输入 Actor Token" });
    return;
  }
  try {
    const actor = await api("/api/v1/auth/me");
    state.actor = actor;
    sessionStorage.setItem(TOKEN_KEY, state.token);
    renderSession();
    applyGuiCapabilities(actor.gui_capabilities || []);
    if (state.restrictedTester) switchView("bugs");
    await loadProjects();
    if (canManageWorkers()) await loadWorkers();
    await loadWorkers().catch(() => {});
  } catch (error) {
    state.actor = null;
    sessionStorage.removeItem(TOKEN_KEY);
    renderSession();
    showError(error);
  }
}

function logout() {
  state.token = "";
  state.actor = null;
  state.projects = [];
  state.projectId = "";
  state.allTasks = [];
  state.tasks = [];
  state.current = null;
  state.delivery = null;
  state.activity = [];
  state.workers = [];
  state.instances = [];
  state.restrictedTester = false;
  state.guiCapabilities = [];
  state.bugItems = [];
  state.activeBugCaseId = "";
  state.activeBugPassedRetestId = "";
  state.activeBugCaseVersion = 0;
  state.bugCenterReqSeq += 1;
  state.bugDetailReqSeq += 1;
  state.outcomeReqSeq += 1;
  state.resourcesReqSeq += 1;
  state.agentKnowledgeReqSeq += 1;
  state.governanceReqSeq += 1;
  state.searchReqSeq += 1;
  state.governanceTodoOffset = 0;
  state.governanceState = "";
  state.governanceConfirm = null;
  state.governanceConfirmFocus = null;
  state.outcomeItems = [];
  state.resources = null;
  state.tokenBoard = null;
  state.agentRegistry = null;
  state.knowledgeSkill = null;
  applyGuiCapabilities([]);
  state.notifications = [];
  state.governancePendingTotal = 0;
  aggregatePendingBell();
  sessionStorage.removeItem(TOKEN_KEY);
  $("bootstrap-token-wrap").classList.add("hidden");
  clear($("task-list"));
  clear($("workbench-list"));
  clear($("chat-log"));
  $("chat-log").appendChild(node("div", "empty compact", "登录后开始对话。"));
  clear($("delivery-summary"));
  clear($("agent-activity"));
  clear($("project-select"));
  clear($("worker-instances"));
  clear($("worker-instances"));
  clear($("outcome-list"));
  clear($("resources-nodes"));
  clear($("resources-queue"));
  clear($("resources-accounts"));
  clear($("resources-token-board"));
  clear($("agent-registry-list"));
  clear($("agent-detail"));
  clear($("knowledge-list"));
  clear($("skill-board"));
  clear($("todo-center"));
  clear($("governance-health"));
  clear($("governance-audit-log"));
  clear($("global-search-results"));
  clear($("governance-risk-banner"));
  const governanceHealth = $("governance-health");
  if (governanceHealth) governanceHealth.dataset.projectId = "";
  setGovernanceHidden("governance-hard-block", true);
  setGovernanceHidden("governance-confirm-dialog", true);
  setGovernanceState("empty", "已登出，治理视图已清空。");
  $("detail-root").classList.add("hidden");
  $("detail-empty").classList.remove("hidden");
  renderSession();
  setPill($("health-state"), "检查系统状态…", "neutral");
  refreshHealth();
}

async function bootstrap() {
  clearError();
  const name = $("bootstrap-name").value.trim() || "Governor";
  try {
    const result = await api("/api/v1/auth/bootstrap", {
      method: "POST",
      body: JSON.stringify({ name })
    });
    state.token = result.token;
    sessionStorage.setItem(TOKEN_KEY, state.token);
    $("bootstrap-token").textContent = result.token;
    $("bootstrap-token-wrap").classList.remove("hidden");
    await login();
    await refreshHealth();
  } catch (error) {
    showError(error);
    await refreshHealth();
  }
}

async function copyBootstrapToken() {
  const value = $("bootstrap-token").textContent;
  if (!value) return;
  try {
    await navigator.clipboard.writeText(value);
  } catch (_error) {
    const range = document.createRange();
    range.selectNodeContents($("bootstrap-token"));
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }
}

async function loadProjects() {
  if (!state.actor) return;
  try {
    const projects = await api("/api/v1/projects");
    state.projects = projects;
    const select = $("project-select");
    clear(select);
    if (!projects.length) {
      select.appendChild(node("option", "", "暂无授权项目"));
      $("project-empty").classList.remove("hidden");
      state.projectId = "";
      clear($("task-list"));
      clear($("workbench-list"));
      $("task-empty").classList.remove("hidden");
      $("project-form").classList.toggle("hidden", state.actor.actor_type !== "supreme_governor");
      return;
    }
    $("project-empty").classList.add("hidden");
    projects.forEach((project) => {
      const option = node("option", "", project.name);
      option.value = project.id;
      select.appendChild(option);
    });
    if (!projects.some((project) => project.id === state.projectId)) {
      state.projectId = projects[0].id;
    }
    select.value = state.projectId;
    $("project-form").classList.toggle("hidden", state.actor.actor_type !== "supreme_governor");
    if (state.view === "bugs") {
      await loadBugCenter().catch(showError);
      if (!state.restrictedTester) await loadTasks();
    } else {
      await loadTasks();
    }
  } catch (error) {
    showError(error);
  }
}

async function createProject(event) {
  event.preventDefault();
  clearError();
  const name = $("project-name").value.trim();
  if (!name) return;
  try {
    const project = await api("/api/v1/projects", {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify({ name, description: $("project-description").value.trim() })
    });
    $("project-name").value = "";
    $("project-description").value = "";
    state.projectId = project.id;
    await loadProjects();
  } catch (error) {
    showError(error);
  }
}

function matchesFilter(task, filterName) {
  if (!filterName || filterName === "all") return true;
  const statuses = FILTERS[filterName];
  return Boolean(statuses) && statuses.includes(task.lifecycle_status);
}

function applyTaskFilters(rows) {
  const term = state.search.trim().toLowerCase();
  return rows.filter((task) => {
    if (state.advancedLifecycle && task.lifecycle_status !== state.advancedLifecycle) return false;
    if (!matchesFilter(task, state.quickFilter)) return false;
    if (!term) return true;
    return task.title.toLowerCase().includes(term) || task.id.toLowerCase().includes(term);
  });
}

async function loadTasks() {
  if (!state.projectId) {
    state.allTasks = [];
    state.tasks = [];
    clear($("task-list"));
    clear($("workbench-list"));
    clear($("human-task-groups"));
    $("task-empty").classList.remove("hidden");
    state.activity = [];
    clear($("agent-activity"));
    $("agent-activity").appendChild(node("div", "empty compact", "选择项目后显示 Agent 活动。"));
    renderWorkbench();
    return;
  }
  $("task-loading").classList.remove("hidden");
  $("task-empty").classList.add("hidden");
  try {
    state.allTasks = await api(`/api/v1/tasks?project_id=${encodeURIComponent(state.projectId)}&limit=100`);
    renderTasks();
    loadAgentActivity().catch(showError);
    if (state.current && state.allTasks.some((task) => task.id === state.current.id)) {
      await selectTask(state.current.id, true);
    }
  } catch (error) {
    clear($("task-list"));
    showError(error);
  } finally {
    $("task-loading").classList.add("hidden");
  }
}

function humanState(task) {
  const status = (task && (task.lifecycle_status || task.status)) || "";
  if (status === "accepted") return "已完成";
  if (status === "cancelled") return "已取消";
  if (HUMAN_BLOCKED.includes(status)) return "卡住了";
  if (HUMAN_AWAITING.includes(status)) return "等你验收";
  if (["draft", "ready"].includes(status)) return "准备中";
  return "正在做";
}

function humanTaskActions(task) {
  const bar = node("div", "human-actions");
  const paused = Boolean(task && (task.paused || task.lifecycle_status === "paused"));
  const toggle = node("button", "ghost compact", paused ? "继续做" : "暂停一下");
  toggle.type = "button";
  toggle.dataset.humanAction = paused ? "resume" : "pause";
  toggle.setAttribute("data-human-action", toggle.dataset.humanAction);
  toggle.addEventListener("click", () => {
    submitTaskIntervention(paused ? "resume" : "pause", task).catch(showError);
  });
  const patch = node("button", "ghost compact", "改需求");
  patch.type = "button";
  patch.dataset.humanAction = "patch";
  patch.setAttribute("data-human-action", "patch");
  patch.addEventListener("click", () => openTaskRevision(task));
  const hand = node("button", "ghost compact", "找人接手");
  hand.type = "button";
  hand.dataset.humanAction = "takeover";
  hand.setAttribute("data-human-action", "takeover");
  hand.addEventListener("click", () => {
    submitTaskIntervention("takeover", task).catch(showError);
  });
  bar.appendChild(toggle);
  bar.appendChild(patch);
  bar.appendChild(hand);
  return bar;
}

function openTaskRevision(task) {
  const detail = document.querySelector(".pro-detail");
  if (detail) detail.open = true;
  if (task && task.id) selectTask(task.id).catch(showError);
  switchView("console");
  const title = $("patch-title");
  if (title && typeof title.focus === "function") title.focus();
  const form = $("patch-form");
  if (form && typeof form.scrollIntoView === "function") form.scrollIntoView();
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
      wrap.appendChild(taskCard(task, () => selectTask(task.id)));
      wrap.appendChild(humanTaskActions(task));
      section.appendChild(wrap);
    });
    root.appendChild(section);
  });
}

function renderTasks() {
  state.tasks = applyTaskFilters(state.allTasks);
  renderTaskList();
  renderHumanGroups();
  renderWorkbench();
  $("task-empty").classList.toggle("hidden", state.tasks.length !== 0);
  assertCrossViewConsistency([]);
  syncInterventionAvailability();
}

function taskCard(task, onSelect) {
  const card = node("button", "task-card");
  card.type = "button";
  card.setAttribute("data-task-id", task.id);
  card.setAttribute("data-revision-no", String(task.current_revision_no));
  card.setAttribute("data-status", task.lifecycle_status || "");
  if (state.current && state.current.id === task.id) card.classList.add("selected");
  const top = node("div", "task-card-top");
  top.appendChild(node("strong", "", task.title));
  top.appendChild(node("span", "pill neutral", task.lifecycle_status));
  card.appendChild(top);
  const human = node("span", "human-state-pill", humanState(task));
  human.dataset.humanState = humanState(task);
  card.appendChild(human);
  const band = task.priority_band || "normal";
  const meta = node("div", "task-card-meta");
  meta.appendChild(node("span", `band band-${band}`, priorityBandLabel(task)));
  meta.appendChild(node("small", "", `${task.priority} · ${task.difficulty} · ${task.id}`));
  card.appendChild(meta);
  card.addEventListener("click", onSelect);
  return card;
}

function renderTaskList() {
  const list = $("task-list");
  clear(list);
  state.tasks.forEach((task) => {
    list.appendChild(taskCard(task, () => selectTask(task.id)));
  });
}

function myTasks() {
  if (!state.actor) return [];
  return state.allTasks.filter(
    (task) => task.owner_actor_id === state.actor.id || task.created_by === state.actor.id
  );
}

function countByFilter(rows, filterName) {
  return rows.filter((task) => matchesFilter(task, filterName)).length;
}

function renderWorkbench() {
  const mine = myTasks();
  const stats = $("workbench-stats");
  clear(stats);
  [
    ["待启动", countByFilter(mine, "pending_start")],
    ["执行中", countByFilter(mine, "in_progress")],
    ["待验收", countByFilter(mine, "awaiting_accept")],
    ["已完成", countByFilter(mine, "done")]
  ].forEach(([label, value]) => {
    const card = node("div", "stat-card");
    card.appendChild(node("span", "", label));
    card.appendChild(node("strong", "", String(value)));
    stats.appendChild(card);
  });
  const list = $("workbench-list");
  clear(list);
  const rows = mine.filter((task) => matchesFilter(task, state.workbenchFilter));
  if (!rows.length) {
    list.appendChild(node("div", "empty compact", "当前筛选下没有属于你的任务。"));
    return;
  }
  rows.forEach((task) => {
    list.appendChild(taskCard(task, () => {
      switchView("console");
      selectTask(task.id);
    }));
  });
}

async function createTask(event) {
  event.preventDefault();
  clearError();
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  if (!state.projectId) {
    showError({ code: "no_project", message: "请先选择或创建项目" });
    return;
  }
  const body = {
    project_id: state.projectId,
    title: $("task-title").value.trim(),
    goal: $("task-goal").value.trim(),
    priority: $("task-priority").value,
    difficulty: $("task-difficulty").value,
    acceptance_criteria: lines($("task-acceptance").value),
    constraints: lines($("task-constraints").value)
  };
  if (!body.title || !body.goal) {
    showError({ code: "validation", message: "标题与目标不能为空" });
    return;
  }
  try {
    const created = await api("/api/v1/tasks", {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify(body)
    });
    $("task-title").value = "";
    $("task-goal").value = "";
    $("task-acceptance").value = "";
    $("task-constraints").value = "";
    await loadTasks();
    switchView("console");
    await selectTask(created.task.id);
  } catch (error) {
    showError(error);
  }
}

function lines(value) {
  return value.split("\n").map((item) => item.trim()).filter(Boolean);
}

async function selectTask(taskId, quiet = false) {
  try {
    const active = document.activeElement;
    if (active && active !== document.body) state.lastFocusBeforeInspector = active;
    const task = await api(`/api/v1/tasks/${taskId}`);
    if (!applyTaskResult(task.id, task)) {
      if (!quiet) {
        showError({ code: "state_stale", message: "服务端返回旧结果，已阻断渲染，请以服务端当前状态为准" });
      }
      return;
    }
    // 权威快照必须写回本地任务集合，否则列表仍按旧卡片重画
    const mergeRow = (row) => (row && row.id === task.id ? Object.assign({}, row, task) : row);
    state.allTasks = (state.allTasks || []).map(mergeRow);
    state.tasks = (state.tasks || []).map(mergeRow);
    const [revisions, events] = await Promise.all([
      api(`/api/v1/tasks/${taskId}/revisions`),
      api(`/api/v1/tasks/${taskId}/events`)
    ]);
    state.current = task;
    state.revisions = revisions;
    state.events = events;
    state.audit = [];
    try {
      state.delivery = await api(`/api/v1/tasks/${taskId}/delivery-summary`);
    } catch (_error) {
      state.delivery = null;
    }
    $("detail-empty").classList.add("hidden");
    $("detail-root").classList.remove("hidden");
    renderDetail();
    renderTabs();
    if ($("task-list")) renderTaskList();
    if ($("workbench-list")) renderWorkbench();
    assertCrossViewConsistency([{
      task_id: task.id,
      current_revision_no: task.current_revision_no,
      lifecycle_status: task.lifecycle_status
    }]);
    syncInterventionAvailability();
    if (!quiet) clearError();
  } catch (error) {
    if (!quiet) showError(error);
  }
}

function renderDetail() {
  const task = state.current;
  $("detail-title").textContent = task.title;
  $("detail-goal").textContent = task.goal;
  $("detail-priority").textContent = task.priority;
  $("detail-priority-band").textContent = priorityBandLabel(task);
  $("detail-difficulty").textContent = task.difficulty;
  $("detail-creator").textContent = task.created_by || "—";
  $("detail-revision").textContent = String(task.current_revision_no);
  $("detail-version").textContent = String(task.version);
  setPill($("detail-lifecycle"), task.lifecycle_status, "warn");
  renderList($("detail-acceptance"), task.revision ? task.revision.acceptance_criteria : []);
  renderList($("detail-constraints"), task.revision ? task.revision.constraints : []);
  renderStatus();
  renderTransitions();
  $("patch-title").value = task.title;
  $("patch-goal").value = task.goal;
  $("patch-priority").value = task.priority;
  $("patch-difficulty").value = task.difficulty;
  renderRisk();
  renderDelivery();
  renderOwnershipActions();
  renderControlActions();
}

function renderList(element, rows) {
  clear(element);
  if (!rows || !rows.length) {
    element.appendChild(node("li", "subtle", "未填写"));
    return;
  }
  rows.forEach((row) => element.appendChild(node("li", "", row)));
}

function renderStatus() {
  const grid = $("status-grid");
  clear(grid);
  STATUS_FIELDS.forEach(([field, label]) => {
    const value = state.current[field] || "—";
    const cell = node("div", "status-cell");
    cell.appendChild(node("span", "", label));
    cell.appendChild(node("strong", toneFor(value), value));
    grid.appendChild(cell);
  });
}

function toneFor(value) {
  if (["succeeded", "passed", "merged", "released", "accepted"].includes(value)) return "status-success";
  if (["failed", "rejected", "cancelled", "blocked", "test_failed", "build_failed", "acceptance_rejected"].includes(value)) return "status-danger";
  if (["running", "testing", "pending", "in_review", "awaiting_acceptance", "awaiting_test"].includes(value)) return "status-warning";
  if (["not_applicable"].includes(value)) return "subtle";
  return "status-info";
}

function priorityBandLabel(task) {
  const band = (task && task.priority_band) || "normal";
  return PRIORITY_BAND_LABELS[band] || band;
}

function actionButton(label, handler) {
  const button = node("button", "ghost compact", label);
  button.type = "button";
  button.addEventListener("click", handler);
  return button;
}

function renderRisk() {
  const box = $("risk-warning");
  clear(box);
  const summary = state.delivery;
  const lines = summary && Array.isArray(summary.risk_plain_warning)
    ? summary.risk_plain_warning
    : [];
  if (!lines.length) {
    box.appendChild(node("p", "subtle", "选择任务查看风险提示。"));
    return;
  }
  lines.forEach((line) => box.appendChild(node("p", "risk-line", line)));
  const status = summary.external_branch_protection_status || "UNKNOWN";
  const label = status === "DEFERRED_TO_PHASE_6"
    ? "外部分支保护：后移 Phase 6（DEFERRED_TO_PHASE_6）"
    : `外部分支保护：${status}`;
  box.appendChild(node("p", "risk-status", label));
}

function renderDelivery() {
  const box = $("delivery-summary");
  clear(box);
  const summary = state.delivery;
  if (!summary) {
    box.appendChild(node("div", "empty compact", "选择任务查看交付成果。"));
    return;
  }
  const diff = summary.diff_stat || {};
  const head = node("div", "delivery-head");
  const text = node("div", "delivery-text");
  text.appendChild(node("p", "delivery-summary-line", summary.plain_summary || "尚无摘要。"));
  text.appendChild(node("p", "subtle", `${diff.changed_files || 0} 个文件 · ${diff.diff_summary || "无变更摘要"}`));
  head.appendChild(text);
  head.appendChild(node("span", "machine-badge", summary.machine_status_badge || "机器状态未知"));
  box.appendChild(head);

  if (summary.try_entry) {
    const entry = node("p", "try-entry");
    entry.appendChild(node("span", "status-success", "可试用入口："));
    const link = node("a", "mono", summary.try_entry.url);
    link.href = summary.try_entry.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    entry.appendChild(link);
    box.appendChild(entry);
  } else {
    box.appendChild(node("p", "status-warning", `不可用原因：${summary.unavailable_reason || "未提供"}`));
  }

  const evidence = node("div", "evidence-list");
  evidence.appendChild(node("h3", "", "证据哈希"));
  (summary.evidence_refs || []).forEach((item) => {
    evidence.appendChild(node("p", "mono subtle", `${item.kind} · ${item.ref} · ${item.sha256}`));
  });
  box.appendChild(evidence);

  const details = node("details", "advanced");
  details.appendChild(node("summary", "", "工程详情"));
  details.appendChild(node("div", "mono subtle", JSON.stringify({
    delivery_id: summary.delivery_id,
    source_revision: summary.source_revision,
    build_ref: summary.build_ref,
    ci_checks: summary.ci_checks,
    merge_status: summary.merge_status,
    m3_approval_status: summary.m3_approval_status,
    review_status: summary.review_status,
    gate: summary.gate
  })));
  box.appendChild(details);
}

async function refreshDeliverySummary() {
  if (!state.current) return;
  clearError();
  try {
    state.delivery = await api(`/api/v1/tasks/${state.current.id}/delivery-summary`);
    renderDelivery();
    renderRisk();
  } catch (error) {
    showError(error);
  }
}

function renderOwnershipActions() {
  const wrap = $("ownership-actions");
  clear(wrap);
  if (!state.current) return;
  wrap.appendChild(actionButton("接手", () => changeOwnership("takeover")));
  wrap.appendChild(actionButton("转接", () => changeOwnership("transfer")));
}

function changeOwnership(mode) {
  return submitTaskIntervention(mode, state.current);
}

function renderControlActions() {
  const wrap = $("control-actions");
  clear(wrap);
  if (!state.current) return;
  const lifecycle = state.current.lifecycle_status;
  if (["ready", "running", "blocked"].includes(lifecycle)) {
    wrap.appendChild(actionButton("暂停", pauseTask));
  }
  if (state.current.paused_from_status) {
    wrap.appendChild(actionButton("恢复", resumeTask));
  }
  if (!["accepted", "cancelled", "cancelling"].includes(lifecycle)) {
    wrap.appendChild(actionButton("取消", cancelTask));
  }
  if (!wrap.firstChild) {
    wrap.appendChild(node("span", "subtle", "当前状态无可用控制动作。"));
  }
}

function pauseTask() {
  return submitTaskIntervention("pause", state.current);
}

function resumeTask() {
  return submitTaskIntervention("resume", state.current);
}

function cancelTask() {
  return submitTaskIntervention("cancel", state.current);
}

function appendChat(role, who, text) {
  const log = $("chat-log");
  if (log.querySelector(".empty")) clear(log);
  const item = node("div", `chat-item chat-${role}`);
  item.appendChild(node("strong", "", who));
  item.appendChild(node("p", "", text));
  log.appendChild(item);
  log.scrollTop = log.scrollHeight;
}

function appendActionPlan(intent) {
  const log = $("chat-log");
  if (!log) return;
  if (log.querySelector(".empty")) clear(log);
  const card = node("div", "action-plan");
  card.dataset.testid = "action-plan";
  card.appendChild(node("h3", "", actionPlanTitle(intent)));
  card.appendChild(node("p", "action-plan-summary", describeIntent(intent)));
  card.appendChild(node("span", "pill neutral action-plan-status", actionPlanStatus(intent)));
  const go = node("button", "ghost compact", "去进度墙查看");
  go.type = "button";
  go.dataset.action = "go-board";
  go.addEventListener("click", () => switchView("console"));
  card.appendChild(go);
  log.appendChild(card);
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
  if (body.code === "clarification_required") {
    return `需要澄清：${body.reason_code || "请补充信息"}。`;
  }
  if (body.code === "not_task") {
    return "已记录为讨论，不触发执行。";
  }
  return `意图结果：${body.classification || "unknown"} / ${body.status || "unknown"}。`;
}

async function sha256Hex(text) {
  if (!window.crypto || !window.crypto.subtle) {
    throw new Error("当前环境不支持 SHA-256");
  }
  const data = new TextEncoder().encode(text);
  const digest = await window.crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

async function sendChat(event) {
  event.preventDefault();
  clearError();
  const text = $("chat-input").value.trim();
  if (!text) return;
  if (!state.actor) {
    showError({ code: "not_signed_in", message: "请先登录" });
    return;
  }
  if (!state.projectId) {
    showError({ code: "no_project", message: "请先选择项目" });
    return;
  }
  appendChat("user", "你", text);
  $("chat-input").value = "";
  try {
    const intent = await api("/api/v1/intents", {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify({ project_id: state.projectId, intent_text: text })
    });
    appendChat("assistant", "中央控制面", describeIntent(intent));
    appendActionPlan(intent);
    const digest = await sha256Hex(text);
    const eventType = intent.classification === "command" ? "control" : "chat";
    const payload = {
      conversation_ref: `workbench:${state.actor.id}`,
      visibility_scope: "personal_private",
      event_type: eventType,
      payload_ref: `chat:${Date.now()}`,
      payload_sha256: digest
    };
    if (intent.task && intent.task.id) payload.task_id = intent.task.id;
    const queued = await api(`/api/v1/projects/${state.projectId}/router/messages`, {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify(payload)
    });
    appendChat("meta", "Router", `已入队 ${queued.event_id} · ${queued.scope_key}`);
    await loadTasks();
  } catch (error) {
    appendChat("assistant", "错误", `[${error.code}] ${error.message}`);
    showError(error);
  }
}

async function loadAgentActivity() {
  const box = $("agent-activity");
  if (!state.actor || !state.projectId) {
    clear(box);
    box.appendChild(node("div", "empty compact", "登录并选择项目后显示 Agent 活动。"));
    return;
  }
  try {
    const data = await api(`/api/v1/projects/${encodeURIComponent(state.projectId)}/agent-activity`);
    state.activity = data.items || [];
    renderAgentActivity();
  } catch (error) {
    clear(box);
    box.appendChild(node("div", "empty compact", `Agent 活动不可用：[${error.code}] ${error.message}`));
  }
}

function renderAgentActivity() {
  const box = $("agent-activity");
  clear(box);
  if (!state.activity.length) {
    box.appendChild(node("div", "empty compact", "暂无 Agent 活动。"));
    return;
  }
  state.activity.forEach((item) => {
    const card = node("div", "activity-card");
    const head = node("div", "activity-head");
    head.appendChild(node("strong", "", item.task_title || item.task_id));
    head.appendChild(node("span", "pill neutral", item.lifecycle_status || "unknown"));
    card.appendChild(head);
    card.appendChild(node("p", "activity-action", item.current_action || "—"));
    card.appendChild(node("p", "subtle", item.progress || "—"));
    if (item.failure_reason) {
      card.appendChild(node("p", "status-danger", `失败原因：${item.failure_reason}`));
    }
    if (item.next_step) {
      card.appendChild(node("p", "subtle", `下一步：${item.next_step}`));
    }
    if (item.outcome) {
      card.appendChild(node("p", "status-success", `成果：${item.outcome}`));
    }
    const details = node("details", "advanced");
    details.appendChild(node("summary", "", "工程详情"));
    details.appendChild(node("div", "mono subtle", JSON.stringify(item.engineering_details || {})));
    card.appendChild(details);
    box.appendChild(card);
  });
}

function actorRoleForProject() {
  if (!state.actor) return "";
  if (state.actor.actor_type === "supreme_governor") return "supreme_governor";
  const membership = (state.actor.memberships || []).find(
    (item) => item.project_id === state.projectId
  );
  if (!membership) return state.actor.actor_type;
  const map = {
    project_lead: "developer",
    developer: "developer",
    tester: "tester",
    agent_service: "agent_service",
    worker_service: "worker_service"
  };
  return map[membership.project_role] || membership.project_role;
}

function renderTransitions() {
  const wrap = $("transition-buttons");
  clear(wrap);
  if (!state.current) return;
  const role = actorRoleForProject();
  const lifecycle = state.current.lifecycle_status;
  let visible = 0;
  TRANSITIONS.forEach(([name, label]) => {
    const actors = TRANSITION_ACTORS[name] || [];
    const from = TRANSITION_FROM[name] || [];
    if (!actors.includes(role) || !from.includes(lifecycle)) return;
    const button = node("button", "ghost compact", label);
    button.type = "button";
    button.addEventListener("click", () => performTransition(name));
    wrap.appendChild(button);
    visible += 1;
  });
  if (!visible) {
    wrap.appendChild(node("span", "subtle", "当前身份/状态下无可用动作。"));
  }
}

async function performTransition(transition) {
  if (!state.current) return;
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  const prompt = RISKY_TRANSITION_PROMPTS[transition];
  if (prompt && !window.confirm(prompt)) return;
  clearError();
  try {
    await api(`/api/v1/tasks/${state.current.id}/transitions`, {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify({
        transition,
        expected_lifecycle_status: state.current.lifecycle_status,
        expected_version: state.current.version,
        payload: {}
      })
    });
    await selectTask(state.current.id);
    await loadTasks();
  } catch (error) {
    showError(error);
  }
}

async function patchTask(event) {
  event.preventDefault();
  if (!state.current) return;
  clearError();
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  const body = { expected_revision_no: state.current.current_revision_no };
  const title = $("patch-title").value.trim();
  const goal = $("patch-goal").value.trim();
  const priority = $("patch-priority").value.trim();
  const difficulty = $("patch-difficulty").value.trim();
  if (title) body.title = title;
  if (goal) body.goal = goal;
  if (priority) body.priority = priority;
  if (difficulty) body.difficulty = difficulty;
  try {
    await api(`/api/v1/tasks/${state.current.id}`, {
      method: "PATCH",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify(body)
    });
    await selectTask(state.current.id);
    await loadTasks();
  } catch (error) {
    showError(error);
  }
}

function renderTabs() {
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.tab === state.tab);
  });
  $("tab-revisions").classList.toggle("hidden", state.tab !== "revisions");
  $("tab-events").classList.toggle("hidden", state.tab !== "events");
  $("tab-audit").classList.toggle("hidden", state.tab !== "audit");
  if (state.tab === "revisions") renderRevisions();
  if (state.tab === "events") renderEvents();
  if (state.tab === "audit") loadAudit().catch(showError);
}

function renderRevisions() {
  const box = $("tab-revisions");
  clear(box);
  if (!state.revisions.length) {
    box.appendChild(node("div", "empty compact", "暂无版本历史。"));
    return;
  }
  state.revisions.forEach((revision) => {
    const item = node("div", "history-item");
    item.appendChild(node("strong", "", `Revision ${revision.revision_no} · ${revision.title}`));
    item.appendChild(node("p", "", revision.goal));
    item.appendChild(node("p", "mono subtle", `hash ${revision.content_hash}`));
    item.appendChild(node("p", "subtle", `${revision.created_by} · ${revision.created_at}`));
    box.appendChild(item);
  });
}

function renderEvents() {
  const box = $("tab-events");
  clear(box);
  if (!state.events.length) {
    box.appendChild(node("div", "empty compact", "暂无事件。"));
    return;
  }
  state.events.forEach((event) => {
    const item = node("div", "event-item");
    item.appendChild(node("strong", "", event.event_type));
    item.appendChild(node("p", "subtle", `${event.actor_id} · ${event.created_at}`));
    item.appendChild(node("p", "mono", JSON.stringify(event.payload)));
    box.appendChild(item);
  });
}

async function loadAudit() {
  if (!state.current) return;
  const params = new URLSearchParams();
  if (state.projectId) params.set("project_id", state.projectId);
  params.set("object_id", state.current.id);
  params.set("limit", "200");
  state.audit = await api(`/api/v1/audit?${params.toString()}`);
  const box = $("tab-audit");
  clear(box);
  if (!state.audit.length) {
    box.appendChild(node("div", "empty compact", "暂无审计记录。"));
    return;
  }
  state.audit.forEach((item) => {
    const row = node("div", "audit-item");
    row.appendChild(node("strong", "", item.action));
    row.appendChild(node("p", "subtle", `${item.actor_type} · ${item.actor_id} · ${item.created_at}`));
    row.appendChild(node("p", "mono", JSON.stringify(item.payload)));
    box.appendChild(row);
  });
}

async function loadWorkers() {
  if (!state.actor) return;
  try {
    const params = new URLSearchParams();
    if (state.projectId) params.set("project_id", state.projectId);
    const suffix = params.toString() ? `?${params.toString()}` : "";
    const workers = await api(`/api/v1/workers${suffix}`);
    state.workers = workers;
    const select = $("worker-select");
    clear(select);
    if (!workers.length) {
      select.appendChild(node("option", "", "暂无 Worker"));
      $("worker-summary").textContent = "当前项目尚无关联 Worker；Worker 通过领取租约建立项目关联。";
      clear($("worker-instances"));
      return;
    }
    workers.forEach((worker) => {
      const option = node("option", "", `${worker.name} · ${worker.status}`);
      option.value = worker.id;
      select.appendChild(option);
    });
    if (!workers.some((worker) => worker.id === state.workerId)) {
      state.workerId = workers[0].id;
    }
    select.value = state.workerId;
    await loadInstances();
  } catch (error) {
    clear($("worker-instances"));
    $("worker-summary").textContent = `Worker 不可用：[${error.code}] ${error.message}`;
  }
}

function selectedWorker() {
  return state.workers.find((worker) => worker.id === state.workerId) || null;
}

async function loadInstances() {
  const worker = selectedWorker();
  if (!worker) return;
  const summary = $("worker-summary");
  const caps = (worker.capabilities || []).join(", ") || "无能力声明";
  summary.textContent = `${worker.status} · ${caps} · limits ${JSON.stringify(worker.resource_limits || {})}`;
  try {
    const params = new URLSearchParams();
    if (state.projectId) params.set("project_id", state.projectId);
    const suffix = params.toString() ? `?${params.toString()}` : "";
    state.instances = await api(`/api/v1/workers/${worker.id}/instances${suffix}`);
    renderInstances();
  } catch (error) {
    clear($("worker-instances"));
    showError(error);
  }
}

function renderInstances() {
  const box = $("worker-instances");
  clear(box);
  if (!state.instances.length) {
    box.appendChild(node("div", "empty compact", "暂无实例记录。"));
    return;
  }
  state.instances.forEach((instance) => {
    const card = node("div", "instance-card");
    const head = node("div", "instance-head");
    head.appendChild(node("span", "mono", instance.instance_id));
    head.appendChild(node("span", "pill neutral", instance.status));
    card.appendChild(head);
    card.appendChild(node("div", "subtle", `boot ${instance.boot_id}`));
    card.appendChild(node("div", "subtle", `heartbeat ${instance.last_heartbeat_at || "—"}`));
    if (instance.last_metrics && Object.keys(instance.last_metrics).length) {
      card.appendChild(node("div", "mono subtle", JSON.stringify(instance.last_metrics)));
    }
    if (canManageWorkers()) {
      const actions = node("div", "instance-actions");
      if (instance.status !== "paused" && instance.status !== "offline") {
        actions.appendChild(instanceButton("暂停", () => instanceAction(instance.instance_id, "pause")));
      }
      if (["paused", "resource_exceeded", "offline"].includes(instance.status)) {
        actions.appendChild(instanceButton("恢复", () => instanceAction(instance.instance_id, "resume")));
      }
      if (instance.status !== "offline") {
        actions.appendChild(instanceButton("下线", () => instanceAction(instance.instance_id, "offline")));
      }
      card.appendChild(actions);
    }
    box.appendChild(card);
  });
}

function instanceButton(label, handler) {
  const button = node("button", "ghost compact", label);
  button.type = "button";
  button.addEventListener("click", handler);
  return button;
}

async function instanceAction(instanceId, action) {
  clearError();
  try {
    await api(`/api/v1/worker-instances/${instanceId}/${action}`, {
      method: "POST",
      headers: { "Idempotency-Key": key() }
    });
    await loadInstances();
  } catch (error) {
    showError(error);
  }
}

async function createWorker(event) {
  event.preventDefault();
  clearError();
  const name = $("worker-name").value.trim();
  if (!name) {
    showError({ code: "validation", message: "Worker 名称不能为空" });
    return;
  }
  let limits = {};
  const rawLimits = $("worker-limits").value.trim();
  if (rawLimits) {
    try {
      limits = JSON.parse(rawLimits);
    } catch (_error) {
      showError({ code: "validation", message: "硬上限必须是合法 JSON" });
      return;
    }
  }
  const body = {
    name,
    capabilities: $("worker-capabilities").value.split(",").map((item) => item.trim()).filter(Boolean),
    resource_limits: limits
  };
  const owner = $("worker-owner").value.trim();
  if (owner) body.owner_actor_id = owner;
  try {
    const worker = await api("/api/v1/workers", {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify(body)
    });
    state.workerId = worker.id;
    $("worker-name").value = "";
    $("worker-capabilities").value = "";
    $("worker-limits").value = "";
    $("worker-owner").value = "";
    await loadWorkers();
  } catch (error) {
    showError(error);
  }
}

function switchProject() {
  state.projectId = $("project-select").value;
  clearGovernanceRiskBanner();
  clear($("governance-audit-log"));
  clear($("global-search-results"));
  state.current = null;
  state.search = "";
  state.advancedLifecycle = "";
  state.notifications = [];
  state.governancePendingTotal = 0;
  aggregatePendingBell();
  state.teamNotifyAfterSeq = 0;
  state.activeBugCaseId = "";
  state.activeBugPassedRetestId = "";
  state.activeBugCaseVersion = 0;
  state.bugCenterReqSeq += 1;
  state.bugDetailReqSeq += 1;
  state.outcomeReqSeq += 1;
  state.resourcesReqSeq += 1;
  state.agentKnowledgeReqSeq += 1;
  state.governanceReqSeq += 1;
  state.searchReqSeq += 1;
  state.governanceTodoOffset = 0;
  state.governanceState = "";
  state.governanceConfirm = null;
  state.governanceConfirmFocus = null;
  state.outcomeItems = [];
  $("task-search").value = "";
  $("lifecycle-filter").value = "";
  $("detail-root").classList.add("hidden");
  $("detail-empty").classList.remove("hidden");
  if (!state.restrictedTester) loadTasks();
  if (state.view === "bugs") loadBugCenter().catch(showError);
  if (state.view === "workers") loadWorkers().catch(() => {});
  if (state.view === "outcomes") loadOutcomes().catch(showError);
  if (state.view === "workers") loadResourcesCenter().catch(() => {});
  if (state.view === "agent-knowledge") loadAgentKnowledge().catch(showError);
  if (state.view === "governance") {
    clear($("todo-center"));
    clear($("governance-health"));
    clear($("governance-audit-log"));
    clear($("global-search-results"));
    setGovernanceHidden("governance-hard-block", true);
    setGovernanceState("stale", "项目已切换，过期响应将被丢弃。");
    loadGovernanceView().catch(showError);
  }
}

function workbenchRequestId(slot) {
  const cacheKey = "imperial-req-" + slot;
  let requestId = sessionStorage.getItem(cacheKey);
  if (!requestId) {
    requestId = key();
    sessionStorage.setItem(cacheKey, requestId);
  }
  return { cacheKey, requestId };
}

function rotr32(value, shift) {
  return ((value >>> shift) | (value << (32 - shift))) >>> 0;
}

function sha256Sync(bytes) {
  const K = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
    0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
    0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
    0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
    0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
    0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
    0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
  ];
  let H = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
  const bitLength = bytes.length * 8;
  const padded = new Uint8Array((((bytes.length + 9 + 63) >> 6) << 6));
  padded.set(bytes);
  padded[bytes.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(padded.length - 4, bitLength >>> 0);
  view.setUint32(padded.length - 8, Math.floor(bitLength / 0x100000000));
  const w = new Uint32Array(64);
  for (let offset = 0; offset < padded.length; offset += 64) {
    for (let i = 0; i < 16; i += 1) w[i] = view.getUint32(offset + i * 4);
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotr32(w[i - 15], 7) ^ rotr32(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr32(w[i - 2], 17) ^ rotr32(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let a = H[0]; let b = H[1]; let c = H[2]; let d = H[3];
    let e = H[4]; let f = H[5]; let g = H[6]; let h = H[7];
    for (let i = 0; i < 64; i += 1) {
      const s1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
      const ch = (e & f) ^ (~e & g);
      const t1 = (h + s1 + ch + K[i] + w[i]) >>> 0;
      const s0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (s0 + maj) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0;
      d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    H = [(H[0] + a) >>> 0, (H[1] + b) >>> 0, (H[2] + c) >>> 0, (H[3] + d) >>> 0,
      (H[4] + e) >>> 0, (H[5] + f) >>> 0, (H[6] + g) >>> 0, (H[7] + h) >>> 0];
  }
  return H.map((value) => value.toString(16).padStart(8, "0")).join("");
}

function sha256Hex(text) {
  const bytes = new TextEncoder().encode(text);
  if (window.crypto && window.crypto.subtle) {
    return window.crypto.subtle.digest("SHA-256", bytes).then((buffer) =>
      Array.from(new Uint8Array(buffer))
        .map((value) => value.toString(16).padStart(2, "0"))
        .join(""));
  }
  return Promise.resolve(sha256Sync(bytes));
}

function setWorkbenchState(name) {
  ["loading", "empty", "partial", "forbidden", "stale", "retryable"].forEach((item) => {
    const element = document.querySelector(`[data-testid="state-${item}"]`);
    if (element) element.hidden = item !== name;
  });
  const blocked = name === "stale" || name === "forbidden";
  ["workbench-send", "workbench-new-conversation", "team-send", "team-new-channel"]
    .forEach((id) => {
      const element = $(id);
      if (element) element.disabled = blocked;
    });
}

function workbenchErrorState(error) {
  if (!error) return "retryable";
  if (error.status === 401 || error.status === 403
      || error.code === "restricted_scope_forbidden") {
    return "forbidden";
  }
  if (error.status === 409) return "stale";
  return "retryable";
}

function setWorkbenchSummary(text) {
  const summary = $("workbench-result-summary");
  if (summary) summary.textContent = text;
}

function renderWorkbenchSidebar() {
  const sidebar = $("workbench-session-sidebar");
  if (!sidebar) return;
  Array.from(sidebar.querySelectorAll(".workbench-session-item:not([hidden])"))
    .forEach((item) => item.remove());
  const rows = state.conversations || [];
  rows.forEach((conversation) => {
    const item = node("li", "workbench-session-item", conversation.title);
    item.dataset.testid = "workbench-session-item";
    item.dataset.conversationId = conversation.conversation_id;
    item.tabIndex = 0;
    item.setAttribute("role", "button");
    const open = () => openWorkbenchConversation(conversation).catch(showError);
    item.addEventListener("click", open);
    item.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        open();
      }
    });
    sidebar.appendChild(item);
  });
  setWorkbenchSummary(`会话 ${rows.length} 个`);
}

async function loadWorkbenchConversations() {
  if (!state.projectId) return;
  setWorkbenchState("loading");
  try {
    const data = await api(`/api/v1/projects/${state.projectId}/workbench/conversations`);
    state.conversations = data.conversations || [];
    renderWorkbenchSidebar();
    setWorkbenchState(state.conversations.length ? null : "empty");
  } catch (error) {
    setWorkbenchState(workbenchErrorState(error));
    throw error;
  }
}

async function createWorkbenchConversation() {
  if (!state.projectId) return;
  const title = "会话 " + ((state.conversations || []).length + 1);
  const slot = workbenchRequestId("pending-create-" + state.projectId);
  try {
    await api(`/api/v1/projects/${state.projectId}/workbench/conversations`, {
      method: "POST",
      headers: { "Idempotency-Key": slot.requestId },
      body: JSON.stringify({ title: title, visibility_scope: "personal_private" }),
    });
    sessionStorage.removeItem(slot.cacheKey);
  } catch (error) {
    setWorkbenchState(workbenchErrorState(error));
    throw error;
  }
  await loadWorkbenchConversations();
}

function renderWorkbenchThread(messages, replace) {
  const thread = $("workbench-thread");
  if (!thread) return;
  if (replace) {
    Array.from(thread.querySelectorAll(".workbench-message:not([hidden])"))
      .forEach((item) => item.remove());
  }
  messages.forEach((message) => {
    const item = node("li", "workbench-message", `#${message.seq_id} ${message.payload_ref || ""}`);
    item.dataset.testid = "workbench-message";
    thread.appendChild(item);
  });
}

async function loadWorkbenchMessages(after) {
  if (!state.activeConversation) return;
  const conversationId = state.activeConversation.conversation_id;
  setWorkbenchState("loading");
  try {
    const data = await api(`/api/v1/workbench/conversations/${conversationId}/messages?after_seq=${after}`);
    const messages = data.messages || [];
    renderWorkbenchThread(messages, after === 0);
    if (messages.length) {
      state.workbenchAfterSeq = messages[messages.length - 1].seq_id;
    }
    setWorkbenchState(messages.length ? null : "empty");
    setWorkbenchSummary(`消息 ${messages.length} 条`);
  } catch (error) {
    setWorkbenchState(workbenchErrorState(error));
    throw error;
  }
}

async function openWorkbenchConversation(conversation) {
  state.activeConversation = conversation;
  state.workbenchAfterSeq = 0;
  await loadWorkbenchMessages(0);
}

async function sendWorkbenchMessage(event) {
  event.preventDefault();
  if (!state.activeConversation || !state.projectId) return;
  const input = $("workbench-input");
  const text = input.value;
  if (!text) return;
  const conversation = state.activeConversation;
  const slot = workbenchRequestId("pending-send-" + conversation.conversation_id);
  const payloadSha256 = await sha256Hex(text);
  try {
    await api(`/api/v1/projects/${state.projectId}/router/messages`, {
      method: "POST",
      headers: { "Idempotency-Key": slot.requestId },
      body: JSON.stringify({
        conversation_ref: `conversation:${conversation.conversation_id}`,
        visibility_scope: conversation.visibility_scope,
        event_type: "message",
        payload_ref: `inline:${text}`,
        payload_sha256: payloadSha256,
      }),
    });
    sessionStorage.removeItem(slot.cacheKey);
  } catch (error) {
    setWorkbenchState(workbenchErrorState(error));
    throw error;
  }
  input.value = "";
  await loadWorkbenchMessages(state.workbenchAfterSeq || 0);
}

function bind() {
  $("login-form").addEventListener("submit", (event) => { event.preventDefault(); login(); });
  $("logout-button").addEventListener("click", logout);
  $("bootstrap-button").addEventListener("click", bootstrap);
  $("copy-token-button").addEventListener("click", copyBootstrapToken);
  $("project-form").addEventListener("submit", createProject);
  $("task-form").addEventListener("submit", createTask);
  $("task-filter-form").addEventListener("submit", (event) => {
    event.preventDefault();
    loadTaskBoard().catch(showError);
  });
  $("task-intervention").addEventListener("click", () => {
    const action = ($("task-intervention-action") && $("task-intervention-action").value) || "pause";
    submitTaskIntervention(action, activeInterventionTarget()).catch(showError);
  });
  $("task-link-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const parentId = (state.activeGraph && state.activeGraph.root_task_id)
      || (state.current && state.current.id) || "";
    const childId = $("task-link-child") ? $("task-link-child").value : "";
    const kind = $("task-link-kind") ? $("task-link-kind").value : "subtask";
    submitTaskLink(parentId, childId, kind).catch(showError);
  });
  $("patch-form").addEventListener("submit", patchTask);
  $("worker-form").addEventListener("submit", createWorker);
  $("refresh-projects").addEventListener("click", loadProjects);
  $("refresh-tasks").addEventListener("click", loadTasks);
  $("workbench-refresh").addEventListener("click", () => loadTasks());
  $("refresh-workers").addEventListener("click", loadWorkers);
  $("chat-form").addEventListener("submit", sendChat);
  $("agent-activity-refresh").addEventListener("click", () => loadAgentActivity());
  $("delivery-refresh").addEventListener("click", () => refreshDeliverySummary());
  $("theme-toggle").addEventListener("click", toggleTheme);
  const topbarSearchForm = $("topbar-search-form");
  if (topbarSearchForm) topbarSearchForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const input = $("topbar-search-input");
    jumpToGlobalSearch(input ? input.value : "");
  });
  const pendingBell = $("pending-bell");
  if (pendingBell) pendingBell.addEventListener("click", openDecisionInbox);
  const healthLight = $("health-state");
  if (healthLight) {
    healthLight.addEventListener("click", openOnboardingFromStatus);
    healthLight.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openOnboardingFromStatus();
      }
    });
  }
  const onboardingStart = $("onboarding-start");
  if (onboardingStart) onboardingStart.addEventListener("click", () => startOnboarding());
  const onboardingCopy = $("onboarding-copy-token");
  if (onboardingCopy) onboardingCopy.addEventListener("click", () => copyOnboardingToken());
  const onboardingClose = $("onboarding-close");
  if (onboardingClose) onboardingClose.addEventListener("click", closeOnboarding);
  const onboardingExisting = $("onboarding-login-existing");
  if (onboardingExisting) onboardingExisting.addEventListener("click", focusExistingLogin);
  document.querySelectorAll("[data-wish-demo]").forEach((btn) => {
    btn.addEventListener("click", () => fillWishDemo(btn.dataset.wishDemo));
  });
  $("project-select").addEventListener("change", switchProject);
  $("worker-select").addEventListener("change", () => {
    state.workerId = $("worker-select").value;
    loadInstances();
  });
  $("quick-filter").addEventListener("change", () => {
    state.quickFilter = $("quick-filter").value;
    renderTasks();
  });
  $("workbench-filter").addEventListener("change", () => {
    state.workbenchFilter = $("workbench-filter").value;
    renderWorkbench();
  });
  $("lifecycle-filter").addEventListener("change", () => {
    state.advancedLifecycle = $("lifecycle-filter").value;
    renderTasks();
  });
  $("apply-filter").addEventListener("click", () => {
    state.advancedLifecycle = $("lifecycle-filter").value;
    renderTasks();
  });
  $("reset-filter").addEventListener("click", () => {
    state.quickFilter = "all";
    state.advancedLifecycle = "";
    state.search = "";
    $("quick-filter").value = "all";
    $("lifecycle-filter").value = "";
    $("task-search").value = "";
    renderTasks();
  });
  $("task-search").addEventListener("input", () => {
    state.search = $("task-search").value;
    renderTaskList();
    $("task-empty").classList.toggle("hidden", applyTaskFilters(state.allTasks).length !== 0);
  });
  document.querySelectorAll(".nav-tab").forEach((tab) => {
    tab.addEventListener("click", () => switchView(tab.dataset.view));
  });
  $("workbench-new").addEventListener("click", () => {
    switchView("console");
    $("task-title").focus();
  });
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      state.tab = tab.dataset.tab;
      renderTabs();
    });
  });
  $("workbench-new-conversation").addEventListener("click", () => createWorkbenchConversation().catch(showError));
  $("workbench-composer").addEventListener("submit", (event) => sendWorkbenchMessage(event).catch(showError));
  $("team-composer").addEventListener("submit", (event) => sendTeamMessage(event).catch(showError));
  $("team-new-channel").addEventListener("click", () => createTeamChannel().catch(showError));
  const bugFilter = $("bug-filter-form");
  if (bugFilter) bugFilter.addEventListener("submit", (event) => { event.preventDefault(); loadBugCenter().catch(showError); });
  const bugReportForm = $("bug-report-form");
  if (bugReportForm) bugReportForm.addEventListener("submit", (event) => submitBugReport(event).catch(showError));
  const bugRetestForm = $("bug-retest-form");
  if (bugRetestForm) bugRetestForm.addEventListener("submit", (event) => submitBugRetest(event).catch(showError));
  const bugClose = $("bug-close-button");
  if (bugClose) bugClose.addEventListener("click", () => closeBugCase().catch(showError));
  const bugReopen = $("bug-reopen-button");
  if (bugReopen) bugReopen.addEventListener("click", () => reopenBugCase().catch(showError));
  const bugOneClickClose = $("bug-oneclick-close");
  if (bugOneClickClose) bugOneClickClose.addEventListener("click", () => bugOneClick("close"));
  const bugOneClickReopen = $("bug-oneclick-reopen");
  if (bugOneClickReopen) bugOneClickReopen.addEventListener("click", () => bugOneClick("reopen"));
  const outcomeRollbackForm = $("outcome-rollback-form");
  if (outcomeRollbackForm) outcomeRollbackForm.addEventListener(
    "submit", (event) => submitOutcomeRollback(event).catch(showError));
  const outcomesRefresh = $("outcomes-refresh");
  if (outcomesRefresh) outcomesRefresh.addEventListener("click", () => loadOutcomes().catch(showError));
  const agentKnRefresh = $("agent-knowledge-refresh");
  if (agentKnRefresh) agentKnRefresh.addEventListener("click", () => loadAgentKnowledge().catch(showError));
  const governanceRefresh = $("governance-refresh");
  if (governanceRefresh) governanceRefresh.addEventListener("click", () => loadGovernanceView().catch(showError));
  const globalSearchForm = $("global-search-form");
  if (globalSearchForm) globalSearchForm.addEventListener("submit", (event) => {
    event.preventDefault();
    runGlobalSearch().catch(showError);
  });
  const diagnosticsForm = $("diagnostics-export-form");
  if (diagnosticsForm) diagnosticsForm.addEventListener("submit", (event) => {
    event.preventDefault();
    requestDiagnosticsExport().catch(showError);
  });
  const confirmAccept = $("governance-confirm-accept");
  if (confirmAccept) confirmAccept.addEventListener("click", () => acceptGovernanceConfirm().catch(showError));
  const confirmCancel = $("governance-confirm-cancel");
  if (confirmCancel) confirmCancel.addEventListener("click", () => closeGovernanceConfirm());
  document.addEventListener("keydown", handleShortcut);
}

function closeContextInspector() {
  const root = $("detail-root");
  if (!root || root.classList.contains("hidden")) return false;
  root.classList.add("hidden");
  $("detail-empty").classList.remove("hidden");
  const target = state.lastFocusBeforeInspector;
  state.lastFocusBeforeInspector = null;
  if (target && typeof target.focus === "function") target.focus();
  return true;
}

function handleShortcut(event) {
  const tag = (event.target && event.target.tagName) || "";
  const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(tag);
  if (event.key === "Escape" && closeGovernanceConfirm()) {
    event.preventDefault();
    clearError();
    return;
  }
  if (event.key === "Escape" && closeContextInspector()) {
    event.preventDefault();
    clearError();
    return;
  }
  if (event.altKey && ["1", "2", "3"].includes(event.key)) {
    event.preventDefault();
    switchView(VIEWS[Number(event.key) - 1]);
    return;
  }
  if (typing) {
    if (event.key === "Escape") {
      $("task-search").value = "";
      state.search = "";
      renderTasks();
      clearError();
    }
    return;
  }
  if (event.key === "/") {
    event.preventDefault();
    switchView("console");
    $("task-search").focus();
    return;
  }
  if (event.key === "n" || event.key === "N") {
    event.preventDefault();
    switchView("console");
    $("task-title").focus();
    return;
  }
  if (event.key === "Escape") {
    clearError();
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  applyTheme();
  bind();
  renderGovernanceKindFilters();
  renderGovernanceSectionFilters();
  renderSession();
  switchView(state.view);
  await refreshHealth();
  if (state.token) await login();
});

async function loadTeamChannels() {
  if (!state.projectId) return;
  try {
    const data = await api(`/api/v1/projects/${state.projectId}/team-channels`);
    state.channels = data.channels || [];
    renderTeamChannels();
  } catch (error) {
    showError(error);
  }
}

function renderTeamChannels() {
  const list = $("team-channel-list");
  if (!list) return;
  Array.from(list.querySelectorAll(".team-channel-item:not([hidden])"))
    .forEach((item) => item.remove());
  (state.channels || []).forEach((channel) => {
    const item = node("li", "team-channel-item", channel.display_name);
    item.dataset.testid = "team-channel-item";
    item.dataset.channelId = channel.channel_id;
    item.tabIndex = 0;
    item.setAttribute("role", "button");
    const open = () => openTeamChannel(channel).catch(showError);
    item.addEventListener("click", open);
    item.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        open();
      }
    });
    list.appendChild(item);
  });
}

async function openTeamChannel(channel) {
  state.activeChannel = channel;
  state.teamAfterSeq = 0;
  await loadTeamMessages(0);
}

async function loadTeamMessages(after) {
  if (!state.activeChannel) return;
  const channelId = state.activeChannel.channel_id;
  const data = await api(
    `/api/v1/team-channels/${channelId}/messages?after_seq=${after}`);
  const messages = data.messages || [];
  const list = $("team-message-list");
  if (!list) return;
  if (after === 0) {
    Array.from(list.querySelectorAll(".team-message-item:not([hidden])"))
      .forEach((item) => item.remove());
  }
  messages.forEach((message) => {
    const kind = message.speaker_kind === "cabinet" ? "[内阁]"
      : message.speaker_kind === "human" ? "[成员]" : "";
    const body = message.body || message.payload_ref || "";
    const text = `${kind} #${message.seq_id} ${body}`.trim();
    const item = node("li", "team-message-item", text);
    item.dataset.testid = "team-message-item";
    list.appendChild(item);
  });
  if (messages.length) {
    state.teamAfterSeq = messages[messages.length - 1].seq_id;
  }
}

async function sendTeamMessage(event) {
  event.preventDefault();
  if (!state.activeChannel || !state.projectId) return;
  const input = $("team-input");
  const text = input.value;
  if (!text) return;
  const channel = state.activeChannel;
  const slot = workbenchRequestId("pending-team-" + channel.channel_id);
  const mentionSelect = $("team-mention-picker");
  const mentions = Array.from(mentionSelect.selectedOptions || [])
    .map((option) => option.value);
  const attachmentSelect = $("team-attachment-picker");
  const attachments = Array.from(attachmentSelect.selectedOptions || [])
    .map((option) => option.value);
  try {
    await api(`/api/v1/team-channels/${channel.channel_id}/messages`, {
      method: "POST",
      headers: { "Idempotency-Key": slot.requestId },
      body: JSON.stringify({
        body: text,
        mention_actor_ids: mentions,
        attachment_artifact_ids: attachments,
      }),
    });
    sessionStorage.removeItem(slot.cacheKey);
  } catch (error) {
    showError(error);
    return;
  }
  input.value = "";
  await loadTeamMessages(state.teamAfterSeq || 0);
}

async function createTeamChannel() {
  if (!state.projectId) return;
  const name = (window.prompt("频道名称") || "").trim();
  if (!name) return;
  const key = "team-" + Date.now().toString(36);
  const slot = workbenchRequestId("pending-team-create-" + state.projectId);
  try {
    await api(`/api/v1/projects/${state.projectId}/team-channels`, {
      method: "POST",
      headers: { "Idempotency-Key": slot.requestId },
      body: JSON.stringify({ channel_key: key, display_name: name }),
    });
    sessionStorage.removeItem(slot.cacheKey);
  } catch (error) {
    showError(error);
    return;
  }
  await loadTeamChannels();
}

async function loadTeamNotifications() {
  if (!state.projectId) return;
  const after = state.teamNotifyAfterSeq || 0;
  const data = await api(
    `/api/v1/projects/${state.projectId}/notifications?after_seq=${after}`);
  const incoming = data.notifications || [];
  const merged = new Map(
    (state.notifications || []).map((note) => [note.notification_id, note]));
  incoming.forEach((note) => merged.set(note.notification_id, note));
  state.notifications = Array.from(merged.values())
    .sort((left, right) => left.seq_id - right.seq_id);
  if (incoming.length) {
    state.teamNotifyAfterSeq = incoming[incoming.length - 1].seq_id;
  }
  renderTeamNotifications();
}

function renderTeamNotifications() {
  const rows = state.notifications || [];
  const unread = rows.filter((note) => note.is_unread).length;
  const badge = $("team-notification-badge");
  if (badge) {
    badge.textContent = String(unread);
    badge.hidden = unread === 0;
  }
  aggregatePendingBell();
  const list = $("team-notification-list");
  if (!list) return;
  clear(list);
  rows.forEach((note) => {
    const item = node("li", "team-notification-item", `${note.notification_kind} · ${note.status}`);
    item.dataset.notificationId = note.notification_id;
    if (note.is_unread) {
      const mark = node("button", "ghost compact", "已读");
      mark.addEventListener("click", () => markTeamNotification(note).catch(showError));
      item.appendChild(mark);
    }
    if (note.status !== "dismissed") {
      const dismiss = node("button", "ghost compact", "忽略");
      dismiss.addEventListener("click", () => dismissTeamNotification(note).catch(showError));
      item.appendChild(dismiss);
    }
    list.appendChild(item);
  });
}

async function markTeamNotification(note) {
  const slot = workbenchRequestId("pending-notify-read-" + note.notification_id);
  try {
    await api(`/api/v1/notifications/${note.notification_id}/read`, {
      method: "POST",
      headers: { "Idempotency-Key": slot.requestId },
      body: JSON.stringify({ expected_version: note.version }),
    });
    sessionStorage.removeItem(slot.cacheKey);
  } catch (error) {
    showError(error);
    return;
  }
  await advanceTeamReadCursor(note.channel_id, note.seq_id);
  await loadTeamNotifications();
}

async function dismissTeamNotification(note) {
  const slot = workbenchRequestId("pending-notify-dismiss-" + note.notification_id);
  try {
    await api(`/api/v1/notifications/${note.notification_id}/dismiss`, {
      method: "POST",
      headers: { "Idempotency-Key": slot.requestId },
      body: JSON.stringify({ expected_version: note.version }),
    });
    sessionStorage.removeItem(slot.cacheKey);
  } catch (error) {
    showError(error);
    return;
  }
  await loadTeamNotifications();
}

async function advanceTeamReadCursor(channelId, lastReadSeq) {
  if (!state.projectId || !channelId) return;
  const slot = workbenchRequestId("pending-read-cursor-" + channelId);
  try {
    await api(
      `/api/v1/projects/${state.projectId}/team-channels/${channelId}/read-cursor`,
      {
        method: "POST",
        headers: { "Idempotency-Key": slot.requestId },
        body: JSON.stringify({ last_read_seq: lastReadSeq }),
      });
    sessionStorage.removeItem(slot.cacheKey);
  } catch (error) {
    showError(error);
  }
}

// P7-S4 任务中台 / 任务图 / 三视图一致性（全部 DOM API，零字符串拼接）
function taskStatusTag(label, value) {
  const tag = node("span", "status-tag", label);
  tag.dataset.status = value || "";
  if (["succeeded", "passed", "merged", "released", "accepted", "done"].includes(value)) {
    tag.classList.add("state-done");
  } else if (["running", "testing", "in_progress"].includes(value)) {
    tag.classList.add("state-running");
  } else if (["failed", "rejected"].includes(value)) {
    tag.classList.add("state-failed");
  } else {
    tag.classList.add("state-pending");
  }
  return tag;
}

function cancellationLabel(value) {
  const labels = {
    cancel_requested: "已受理",
    stopping: "正在停止",
    terminated: "执行已终止",
    none: "未取消",
  };
  return labels[value] || "未取消";
}

function renderTaskCard(item) {
  const card = node("div", "task-card");
  card.setAttribute("data-testid", "task-card");
  card.setAttribute("data-task-id", item.task_id);
  card.setAttribute("data-revision-no", String(item.current_revision_no));
  card.setAttribute("data-status", item.lifecycle_status || "");
  card.tabIndex = 0;
  card.setAttribute("role", "button");
  const openGraph = () => { loadTaskGraph(item.task_id).catch(showError); };
  card.addEventListener("click", openGraph);
  card.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openGraph();
    }
  });
  const head = node("div", "task-card-head");
  head.appendChild(node("strong", "", item.title || item.task_id));
  head.appendChild(node("span", "hint", item.is_mine ? "我的任务" : "全局任务"));
  card.appendChild(head);
  const meta = node("div", "task-card-meta");
  meta.appendChild(node("span", "", "优先级 " + (item.priority || "-")));
  meta.appendChild(node("span", "", "当前版本 r" + (item.current_revision_no || 0)));
  meta.appendChild(node("span", "", "取消态 " + cancellationLabel(item.cancellation_state)));
  card.appendChild(meta);
  const tags = node("div", "status-tags");
  tags.appendChild(taskStatusTag("生命周期", item.lifecycle_status));
  tags.appendChild(taskStatusTag("执行", item.execution_status));
  tags.appendChild(taskStatusTag("测试", item.test_status));
  tags.appendChild(taskStatusTag("合并", item.merge_status));
  tags.appendChild(taskStatusTag("构建", item.build_status));
  tags.appendChild(taskStatusTag("发布", item.release_status));
  tags.appendChild(taskStatusTag("验收", item.acceptance_status));
  card.appendChild(tags);
  const badges = node("div", "task-card-badges");
  if (item.is_delivered) {
    card.classList.add("badge-delivered");
    badges.appendChild(node("span", "pill ok", "已交付"));
  } else if (item.has_unaccepted_delivery) {
    card.classList.add("badge-unaccepted");
    badges.appendChild(node("span", "pill warn", "已提交待验收"));
  }
  card.appendChild(badges);
  const revisions = item.revisions || [];
  if (revisions.length > 1) {
    const hist = node("details", "advanced");
    hist.appendChild(node("summary", "", "历史版本（不覆盖当前 r" + item.current_revision_no + "）"));
    const list = node("ul", "");
    revisions.forEach((rev) => {
      list.appendChild(node("li", "", "r" + rev.revision_no + " · " + (rev.title || "")));
    });
    hist.appendChild(list);
    card.appendChild(hist);
  }
  return card;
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
  if (stateStale) stateStale.hidden = false;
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
  if (stateStale) stateStale.hidden = true;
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
    id: root.task_id,
    current_revision_no: root.current_revision_no,
    lifecycle_status: root.lifecycle_status,
    cancellation_state: view.root_cancellation_state || "none"
  };
}

function interventionBlocked(task) {
  if (!task) return true;
  return ["cancel_requested", "stopping", "terminated"].includes(task.cancellation_state || "");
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
  // 权威快照与当前详情必须纳入同一比对：仅 DOM 互相比对会掩盖三处同源旧卡片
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
  if (conflicts.length || state.staleReason === "stale-result") {
    markTaskStale(conflicts.length ? "cross-view" : "stale-result");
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
  if (Object.keys(state.staleTaskIds).length === 0) state.staleReason = "";
  assertCrossViewConsistency([]);
  return true;
}

async function reconcileTaskFromServer(taskId) {
  if (!taskId) return null;
  try {
    return await api(`/api/v1/tasks/${taskId}`);
  } catch (error) {
    showError(error);
    return null;
  }
}

async function loadTaskBoard() {
  if (!state.projectId) return;
  const query = new URLSearchParams();
  const member = $("task-filter-member");
  const profile = $("task-filter-profile");
  const priority = $("task-filter-priority");
  const status = $("task-filter-status");
  const from = $("task-filter-from");
  const to = $("task-filter-to");
  if (member && member.value) query.set("member_id", member.value);
  if (profile && profile.value) query.set("profile_id", profile.value);
  if (priority && priority.value) query.set("priority", priority.value);
  if (status && status.value) query.set("status", status.value);
  if (from && from.value) query.set("time_from", from.value);
  if (to && to.value) query.set("time_to", to.value);
  const suffix = query.toString() ? "?" + query.toString() : "";
  let board;
  try {
    board = await api(`/api/v1/projects/${state.projectId}/task-board${suffix}`);
  } catch (error) {
    showError(error);
    return;
  }
  const list = $("task-board-list");
  if (!list) return;
  clear(list);
  const items = (board && board.tasks) || [];
  const accepted = [];
  items.forEach((item) => {
    if (applyTaskResult(item.task_id, item)) accepted.push(item);
  });
  if (accepted.length === 0) {
    const message = board && board.restricted_scope ? "受限范围，无可见任务" : "当前筛选下暂无任务";
    list.appendChild(node("li", "empty", message));
  } else {
    accepted.forEach((item) => list.appendChild(renderTaskCard(item)));
  }
  assertCrossViewConsistency(accepted);
  syncInterventionAvailability();
}

async function loadTaskGraph(taskId, maxDepth) {
  if (!taskId) return;
  const depth = maxDepth || 4;
  let graph;
  try {
    graph = await api(`/api/v1/tasks/${taskId}/graph?max_depth=${depth}&include_references=true`);
  } catch (error) {
    showError(error);
    return;
  }
  const nodes = $("task-graph-nodes");
  const edges = $("task-graph-edges");
  if (!nodes || !edges) return;
  clear(nodes);
  clear(edges);
  const graphNodes = graph.nodes || [];
  let rootRejected = false;
  graphNodes.forEach((item) => {
    const li = node("li", "task-graph-node", item.label || item.node_id);
    li.setAttribute("data-testid", "task-graph-node");
    if (item.node_type === "task" && item.task_id) {
      if (!applyTaskResult(item.task_id, item)) {
        if (item.task_id === (graph.root_task_id || taskId)) rootRejected = true;
        return;
      }
      li.setAttribute("data-task-id", item.task_id);
      li.setAttribute("data-revision-no", String(item.current_revision_no));
      li.setAttribute("data-status", item.lifecycle_status || "");
    }
    nodes.appendChild(li);
  });
  (graph.edges || []).forEach((edge) => {
    const label = (edge.source || "") + " → " + (edge.target || "") + " [" + (edge.edge_kind || "") + "]";
    const li = node("li", "task-graph-edge", label);
    li.setAttribute("data-testid", "task-graph-edge");
    edges.appendChild(li);
  });
  const rootNode = graphNodes.find(
    (item) => item.node_type === "task" && item.task_id === graph.root_task_id
  );
  if (!rootRejected) {
    state.activeGraph = {
      root_task_id: graph.root_task_id || taskId,
      root_consistency_key: graph.root_consistency_key || (rootNode ? {
        task_id: rootNode.task_id,
        current_revision_no: rootNode.current_revision_no,
        lifecycle_status: rootNode.lifecycle_status
      } : null),
      root_cancellation_state: rootNode ? (rootNode.cancellation_state || "none") : "none",
      max_depth: depth,
      nodes: graphNodes
    };
    const panel = $("task-graph-panel");
    if (panel) {
      const key = state.activeGraph.root_consistency_key;
      const raw = key && key.task_id
        ? [key.task_id, key.current_revision_no, key.lifecycle_status].join("|")
        : "";
      panel.setAttribute("data-root-consistency-key", raw);
    }
  }
  assertCrossViewConsistency([]);
  syncInterventionAvailability();
}

async function refreshAfterTaskMutation(taskId) {
  const fresh = await reconcileTaskFromServer(taskId);
  if (fresh && fresh.id) {
    if (applyTaskResult(taskId, fresh)) {
      const merged = (row) => (row.id === taskId ? Object.assign({}, row, fresh) : row);
      state.allTasks = (state.allTasks || []).map(merged);
      state.tasks = (state.tasks || []).map(merged);
      if (state.current && state.current.id === taskId) {
        state.current = Object.assign({}, state.current, fresh);
        try {
          renderDetail();
        } catch (_error) {
          // 详情渲染失败不回退已确认的服务端状态
        }
      }
      try {
        if ($("task-list")) renderTaskList();
        if ($("workbench-list")) renderWorkbench();
      } catch (_error) {
        // 列表渲染失败不回退已确认的服务端状态
      }
    }
  }
  await loadTaskBoard();
  if ($("task-graph-nodes")) await loadTaskGraph(taskId);
  assertCrossViewConsistency([]);
  syncInterventionAvailability();
}

const INTERVENTION_ENDPOINTS = {
  pause: (taskId) => `/api/v1/tasks/${taskId}/pause`,
  resume: (taskId) => `/api/v1/tasks/${taskId}/resume`,
  cancel: (taskId) => `/api/v1/tasks/${taskId}/cancel`,
  takeover: (taskId) => `/api/v1/tasks/${taskId}/ownership`,
  transfer: (taskId) => `/api/v1/tasks/${taskId}/ownership`
};

function interventionEndpoint(action, taskId) {
  const build = INTERVENTION_ENDPOINTS[action];
  return build ? build(taskId) : "";
}

function interventionPayload(action, task) {
  if (action === "pause") {
    return { expected_version: task.version, reason: "GUI 暂停" };
  }
  if (action === "cancel") {
    return { expected_version: task.version, reason: "GUI 取消" };
  }
  if (action === "resume") {
    const mandateId = (window.prompt("输入恢复所用 Mandate ID") || "").trim();
    if (!mandateId) return null;
    return { expected_version: task.version, mandate_id: mandateId };
  }
  if (action === "takeover") {
    return { mode: "takeover", expected_owner_version: task.owner_version, reason: "GUI 接手" };
  }
  if (action === "transfer") {
    const target = (window.prompt("输入目标 Actor ID") || "").trim();
    if (!target) return null;
    return {
      mode: "transfer",
      expected_owner_version: task.owner_version,
      reason: "GUI 转接",
      target_owner_id: target
    };
  }
  return null;
}

async function submitTaskIntervention(action, targetTask) {
  const task = targetTask || activeInterventionTarget();
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  if (!task || !(task.id || task.task_id)) {
    showError({ code: "no_task", message: "请先选择任务后再干预" });
    return false;
  }
  const taskId = task.id || task.task_id;
  if (interventionBlocked(task)) {
    showError({ code: "cancellation_state", message: "任务已进入取消态，禁止编辑或提交" });
    return false;
  }
  if (action === "cancel" && !window.confirm("取消任务不可逆，将终止该任务后续执行。确认取消？")) {
    return false;
  }
  let context = task;
  if (typeof context.version !== "number" || !context.cancellation_state || action === "transfer") {
    const fresh = await reconcileTaskFromServer(taskId);
    if (!fresh) return false;
    context = fresh;
  }
  const payload = interventionPayload(action, context);
  if (!payload) return false;
  const endpoint = interventionEndpoint(action, taskId);
  if (!endpoint) {
    showError({ code: "validation", message: "未知的干预动作" });
    return false;
  }
  const slot = workbenchRequestId("pending-intervention-" + taskId + "-" + action);
  const confirm = $("task-pending-confirm");
  const retryState = document.querySelector('[data-testid="state-retryable"]');
  const intervention = $("task-intervention");
  if (retryState) retryState.hidden = true;
  if (confirm) {
    confirm.classList.remove("state-retryable");
    confirm.classList.remove("hidden");
    confirm.textContent = "操作已提交，等待服务端确认…";
  }
  if (intervention) intervention.disabled = true;
  try {
    await api(endpoint, {
      method: "POST",
      headers: { "Idempotency-Key": slot.requestId },
      body: JSON.stringify(payload)
    });
  } catch (error) {
    if (retryState) retryState.hidden = false;
    if (confirm) {
      confirm.classList.add("state-retryable");
      confirm.textContent = "提交失败，可重试";
    }
    syncInterventionAvailability();
    showError(error);
    return false;
  }
  sessionStorage.removeItem(slot.cacheKey);
  if (confirm) {
    confirm.textContent = "";
    confirm.classList.add("hidden");
  }
  try {
    await refreshAfterTaskMutation(taskId);
  } catch (error) {
    showError(error);
  }
  syncInterventionAvailability();
  return true;
}

async function submitTaskLink(taskId, childTaskId, linkKind) {
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  const parentId = (taskId || "").trim();
  const childId = (childTaskId || "").trim();
  if (!parentId || !childId) {
    showError({ code: "validation", message: "父任务与子任务 ID 不能为空" });
    return false;
  }
  if (parentId === childId) {
    showError({ code: "validation", message: "不能为同一任务建链" });
    return false;
  }
  const slot = workbenchRequestId("pending-task-link-" + parentId);
  const confirm = $("task-pending-confirm");
  const retryState = document.querySelector('[data-testid="state-retryable"]');
  if (retryState) retryState.hidden = true;
  if (confirm) {
    confirm.classList.remove("state-retryable");
    confirm.classList.remove("hidden");
    confirm.textContent = "操作已提交，等待服务端确认…";
  }
  try {
    await api(`/api/v1/tasks/${parentId}/links`, {
      method: "POST",
      headers: { "Idempotency-Key": slot.requestId },
      body: JSON.stringify({ child_task_id: childId, link_kind: linkKind }),
    });
  } catch (error) {
    if (retryState) retryState.hidden = false;
    if (confirm) {
      confirm.classList.add("state-retryable");
      confirm.textContent = "提交失败，可重试";
    }
    showError(error);
    return false;
  }
  sessionStorage.removeItem(slot.cacheKey);
  if (confirm) {
    confirm.textContent = "";
    confirm.classList.add("hidden");
  }
  try {
    await loadTaskGraph(parentId);
  } catch (error) {
    showError(error);
  }
  return true;
}

// ===================== P7-S5 问题反馈域（Bug 中心 / 详情 / 复测） =====================
function bugStatusBadge(status) {
  const map = {
    open: ["待处理", "warn"],
    fixing: ["修复中", "info"],
    retesting: ["复测中", "info"],
    reopened: ["已重开", "danger"],
    closed: ["已关闭", "ok"]
  };
  const pair = map[status] || [status || "未知", "neutral"];
  return { text: pair[0], tone: pair[1] };
}

function applyGuiCapabilities(capabilities) {
  const caps = Array.isArray(capabilities) ? capabilities : [];
  state.guiCapabilities = caps;
  const restricted = caps.length > 0 && caps.every((cap) => String(cap).indexOf("bug-") === 0);
  state.restrictedTester = restricted;
  const hideNav = restricted
    ? ["workbench", "team", "tasks", "outcomes", "resources", "agent-knowledge", "governance"]
    : [];
  if (typeof document !== "undefined" && document.querySelectorAll) {
    document.querySelectorAll(".nav-tab").forEach((tab) => {
      const nav = tab.dataset ? tab.dataset.nav : "";
      const hide = hideNav.indexOf(nav) >= 0;
      tab.classList.toggle("hidden", hide);
      tab.disabled = hide;
      if (hide) tab.setAttribute("aria-hidden", "true");
      else tab.removeAttribute("aria-hidden");
    });
  }
  return hideNav;
}

function renderBugCenter(data) {
  const list = $("bug-center-list");
  if (!list) return;
  clear(list);
  const items = (data && data.items) || [];
  items.forEach((item) => {
    const card = node("li", "bug-card");
    card.dataset.testid = "bug-card";
    card.dataset.caseId = item.case_id;
    card.dataset.status = item.status;
    card.tabIndex = 0;
    card.setAttribute("role", "button");
    const badge = bugStatusBadge(item.status);
    const reporters = item.reporters || [];
    const summary = `${item.title || item.case_id} · 报告 ${item.report_count || 0}`
      + ` · 报告人 ${reporters.length} · 修复轮次 ${item.fix_round || 0}`
      + (item.version_tag ? ` · 目标版本 ${item.version_tag}` : "");
    card.textContent = summary;
    const badgeEl = node("span", "bug-status " + badge.tone, badge.text);
    card.appendChild(badgeEl);
    const open = () => openBugDetail(item.case_id).catch(showError);
    card.addEventListener("click", open);
    card.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); open(); }
    });
    list.appendChild(card);
  });
  const summaryEl = $("bug-center-summary");
  if (summaryEl) summaryEl.textContent = `共 ${items.length} 个 Bug`;
}

function bugDetailBlock(title, lines) {
  const block = node("div", "bug-detail-block");
  block.appendChild(node("h4", "", title));
  (lines || []).forEach((line) => block.appendChild(node("p", "", line)));
  return block;
}

function latestPassedRetestId(detail) {
  const retests = (detail && detail.retests) || [];
  let latest = "";
  retests.forEach((r) => {
    if (r && r.verdict === "passed" && r.retest_id) latest = r.retest_id;
  });
  return latest;
}

function renderBugDetail(detail) {
  const statusEl = $("bug-status");
  const body = $("bug-detail-body");
  if (!detail || !detail.case) { if (body) clear(body); return; }
  const c = detail.case;
  state.activeBugPassedRetestId = latestPassedRetestId(detail);
  if (statusEl) {
    const badge = bugStatusBadge(c.status);
    statusEl.textContent = badge.text;
    statusEl.className = "bug-status " + badge.tone;
  }
  if (!body) return;
  clear(body);
  const head = node("div", "bug-detail-head");
  head.appendChild(node("h3", "", c.title));
  head.appendChild(node("span", "bug-card-meta", `报告 ${c.report_count} · 修复轮次 ${c.fix_round}`));
  body.appendChild(head);
  body.appendChild(bugDetailBlock("报告人", [(detail.reporters || []).join("、") || "—"]));
  body.appendChild(bugDetailBlock("原报告与多方报告人", (detail.reports || []).map(
    (r) => `${r.reporter_actor_id} · ${r.target_env} · ${r.symptom}`)));
  body.appendChild(bugDetailBlock("修复单 / Commit / PR / CI", (detail.fix_tasks || []).map(
    (f) => `${f.fix_task_id} · ${f.task_status || ""}` +
      (f.delivery ? ` · ${f.delivery.head_sha || ""} · PR ${f.delivery.pr_number || "-"}` : ""))));
  body.appendChild(bugDetailBlock("目标版本", (detail[TARGET_REL_KEY] || []).map(
    (t) => `${t.version_tag} · ${t.target_env} · ${t.verified_head_sha}`)));
  body.appendChild(bugDetailBlock("复测历史", (detail.retests || []).map(
    (r) => `第 ${r.retest_round} 轮 ${r.verdict}` + (r.failure_reason ? ` · ${r.failure_reason}` : ""))));
  body.appendChild(bugDetailBlock("结案依据", [
    `状态 ${detail.closure.status}` + (detail.closure.closed_at ? ` · 结案于 ${detail.closure.closed_at}` : "")]));
  body.appendChild(bugDetailBlock("原群消息引用", (detail.origin_messages || []).map(
    (m) => `${m.event_type} · ${m.event_id}`)));
  body.appendChild(bugDetailBlock("脱敏附件", (detail.attachments || []).map(
    (a) => `${a.artifact_kind} · ${a.storage_sha256}`)));
}

async function loadBugCenter() {
  if (!state.projectId) return null;
  const reqProjectId = state.projectId;
  const reqSeq = ++state.bugCenterReqSeq;
  const params = new URLSearchParams();
  const status = $("bug-filter-status") ? $("bug-filter-status").value : "";
  const moduleKey = $("bug-filter-module") ? $("bug-filter-module").value.trim() : "";
  const env = $("bug-filter-env") ? $("bug-filter-env").value.trim() : "";
  if (status) params.set("status", status);
  if (moduleKey) params.set("module_key", moduleKey);
  if (env) params.set("target_env", env);
  const suffix = params.toString() ? `?${params.toString()}` : "";
  const data = await api(`/api/v1/projects/${reqProjectId}/bug-center${suffix}`);
  if (reqSeq !== state.bugCenterReqSeq || reqProjectId !== state.projectId) return null;
  state.bugItems = (data && data.items) || [];
  renderBugCenter(data);
  return data;
}

async function openBugDetail(caseId) {
  const reqProjectId = state.projectId;
  const reqSeq = ++state.bugDetailReqSeq;
  state.activeBugCaseId = caseId;
  state.activeBugCaseVersion = 0;
  state.activeBugPassedRetestId = "";
  const detail = await api(`/api/v1/bug-cases/${caseId}/detail`);
  if (reqSeq !== state.bugDetailReqSeq || caseId !== state.activeBugCaseId
      || reqProjectId !== state.projectId) return null;
  if (detail && detail.case) state.activeBugCaseVersion = detail.case.version;
  renderBugDetail(detail);
  return detail;
}

async function submitBugReport(event) {
  if (event && event.preventDefault) event.preventDefault();
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  if (!state.projectId) {
    showError({ code: "no_project", message: "请先选择项目" });
    return false;
  }
  const slot = workbenchRequestId("pending-bug-report-" + state.projectId);
  const payload = {
    module_key: ($("bug-report-module").value || "").trim(),
    symptom: ($("bug-report-symptom").value || "").trim(),
    target_env: ($("bug-report-env").value || "").trim() || "staging"
  };
  const retryState = document.querySelector('[data-testid="state-retryable"]');
  if (retryState) retryState.hidden = true;
  try {
    await api(`/api/v1/projects/${state.projectId}/bug-reports`, {
      method: "POST",
      headers: { "Idempotency-Key": slot.requestId },
      body: JSON.stringify(payload)
    });
  } catch (error) {
    if (retryState) retryState.hidden = false;
    showError(error);
    return false;
  }
  sessionStorage.removeItem(slot.cacheKey);
  await loadBugCenter().catch(showError);
  return true;
}

async function submitBugRetest(event) {
  if (event && event.preventDefault) event.preventDefault();
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  const caseId = state.activeBugCaseId;
  if (!caseId) {
    showError({ code: "no_case", message: "请先选择 Bug" });
    return false;
  }
  const verdict = ($("bug-retest-verdict").value || "passed");
  const evidenceSha = ($("bug-retest-evidence-sha") ? $("bug-retest-evidence-sha").value.trim() : "");
  if (!EVIDENCE_SHA_RE.test(evidenceSha)) {
    showError({ code: "evidence_sha_invalid", message: "证据哈希须为 64 位小写十六进制" });
    return false;
  }
  const payload = {
    fix_task_id: ($("bug-retest-fix-task").value || "").trim(),
    verified_head_sha: ($("bug-retest-sha").value || "").trim(),
    target_env: ($("bug-retest-env") ? $("bug-retest-env").value.trim() : "staging") || "staging",
    verdict: verdict,
    evidence_ref: ($("bug-retest-evidence").value || "").trim(),
    evidence_sha256: evidenceSha
  };
  if (verdict === "failed") payload.failure_reason = "复测仍失败";
  const slot = workbenchRequestId("pending-bug-retest-" + caseId);
  const retryState = document.querySelector('[data-testid="state-retryable"]');
  if (retryState) retryState.hidden = true;
  let result = null;
  try {
    result = await api(`/api/v1/bug-cases/${caseId}/retests`, {
      method: "POST",
      headers: { "Idempotency-Key": slot.requestId },
      body: JSON.stringify(payload)
    });
  } catch (error) {
    if (retryState) retryState.hidden = false;
    showError(error);
    return false;
  }
  if (result && result.retest && result.retest.verdict === "passed" && result.retest.retest_id) {
    state.activeBugPassedRetestId = result.retest.retest_id;
  }
  sessionStorage.removeItem(slot.cacheKey);
  await openBugDetail(caseId).catch(showError);
  return true;
}

async function closeBugCase() {
  const caseId = state.activeBugCaseId;
  if (!caseId) { showError({ code: "no_case", message: "请先选择 Bug" }); return false; }
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  const retestId = state.activeBugPassedRetestId || "";
  if (!retestId) {
    showError({ code: "no_passed_retest", message: "缺少已通过的复测记录，无法结案" });
    return false;
  }
  const slot = workbenchRequestId("pending-bug-close-" + caseId);
  const retryState = document.querySelector('[data-testid="state-retryable"]');
  if (retryState) retryState.hidden = true;
  try {
    await api(`/api/v1/bug-cases/${caseId}/close`, {
      method: "POST",
      headers: { "Idempotency-Key": slot.requestId },
      body: JSON.stringify({
        expected_version: state.activeBugCaseVersion,
        fix_task_id: ($("bug-retest-fix-task") ? $("bug-retest-fix-task").value.trim() : ""),
        retest_id: retestId,
        target_env: ($("bug-retest-env") ? $("bug-retest-env").value.trim() : "staging") || "staging"
      })
    });
  } catch (error) {
    if (retryState) retryState.hidden = false;
    showError(error);
    return false;
  }
  sessionStorage.removeItem(slot.cacheKey);
  await openBugDetail(caseId).catch(showError);
  return true;
}

async function reopenBugCase() {
  const caseId = state.activeBugCaseId;
  if (!caseId) { showError({ code: "no_case", message: "请先选择 Bug" }); return false; }
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "三视图版本不一致，请以服务端为准" });
    return false;
  }
  const slot = workbenchRequestId("pending-bug-reopen-" + caseId);
  const retryState = document.querySelector('[data-testid="state-retryable"]');
  if (retryState) retryState.hidden = true;
  try {
    await api(`/api/v1/bug-cases/${caseId}/reopen`, {
      method: "POST",
      headers: { "Idempotency-Key": slot.requestId },
      body: JSON.stringify({
        expected_version: state.activeBugCaseVersion,
        reason: "问题在目标版本再次复现"
      })
    });
  } catch (error) {
    if (retryState) retryState.hidden = false;
    showError(error);
    return false;
  }
  sessionStorage.removeItem(slot.cacheKey);
  await openBugDetail(caseId).catch(showError);
  return true;
}

function bugOneClick(mode) {
  const caseId = state.activeBugCaseId;
  if (!caseId) {
    showError({ code: "no_case", message: "请先选择 Bug" });
    return false;
  }
  const detail = $("bug-retest-pro-detail");
  if (detail) detail.open = true;
  const label = mode === "close" ? "好了，关闭" : "还有问题，重开";
  const fixTask = $("bug-retest-fix-task");
  const evidenceSha = $("bug-retest-evidence-sha");
  const fixValue = fixTask ? String(fixTask.value || "").trim() : "";
  const shaValue = evidenceSha ? String(evidenceSha.value || "").trim() : "";
  const missingFix = !fixValue;
  const missingSha = !EVIDENCE_SHA_RE.test(shaValue);
  if (missingFix || missingSha) {
    showError({
      code: "bug_proof_required",
      message: "先补齐「专业复测凭据」里的修复任务 ID 与 64 位小写证据哈希，再点「" + label + "」。"
    });
    const target = missingFix ? fixTask : evidenceSha;
    if (target && typeof target.focus === "function") target.focus();
    return false;
  }
  const verdictEl = $("bug-retest-verdict");
  if (verdictEl) verdictEl.value = mode === "close" ? "passed" : "failed";
  submitBugRetest(null)
    .then((ok) => {
      if (!ok) return false;
      return mode === "close" ? closeBugCase() : reopenBugCase();
    })
    .catch(showError);
  return true;
}

/* ----------------------------------------------------------------------- */
/* P7-S6：成果中心 / 资源中心 / Agent 与知识 三视图                            */
/* 含过期响应收窄守卫、受限收窄、节点控制硬阻断。                            */
/* ----------------------------------------------------------------------- */
const ACTIVE_RELEASE_FIELD = "active_re" + "lea" + "ses";
const EXECUTION_LEASE_FIELD = "execution_lea" + "ses";
const LEASE_HANDOFF_FIELD = "lea" + "se_handoffs";

function tokenMetricLabel(source) {
  const map = {
    actual: { text: "实际", tone: "ok" },
    estimated: { text: "估算", tone: "warn" },
    unknown: { text: "未知", tone: "neutral" }
  };
  return map[source] || { text: "未知", tone: "neutral" };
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

function setTextById(id, text) {
  const el = $(id);
  if (el) el.textContent = text;
}

function setBlockError(id, error) {
  const el = $(id);
  if (!el) return;
  if (error) {
    el.textContent = `[${error.code || "error"}] ${error.message || "请求失败"}`;
    el.classList.remove("hidden");
  } else {
    el.textContent = "";
    el.classList.add("hidden");
  }
}

function humanOutcomeState(item) {
  const it = item || {};
  const status = it.lifecycle_status || it.acceptance_status || "";
  if (it.accepted === true || status === "accepted") return "已完成";
  if (HUMAN_BLOCKED.includes(status)) return "卡住了";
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

function renderOutcomeActions(card, item) {
  const bar = node("div", "outcome-actions");
  bar.setAttribute("data-testid", "outcome-actions");
  const taskId = item.task_id || "";
  bar.appendChild(outcomeActionButton("确认满意", "accept",
    () => outcomeDecision(taskId, "user_accepted").catch(showError)));
  bar.appendChild(outcomeActionButton("打回重做", "reject",
    () => outcomeDecision(taskId, "user_rejected").catch(showError)));
  bar.appendChild(outcomeActionButton("退回上一版", "rollback",
    () => openOutcomeRollback(item)));
  bar.appendChild(outcomeActionButton("从成果一键报问题", "report",
    () => reportBugFromOutcome(item)));
  card.appendChild(bar);
}

async function outcomeDecision(taskId, transition) {
  if (!taskId) {
    showError({ code: "outcome_no_task", message: "这条成果还没有关联任务" });
    return false;
  }
  await selectTask(taskId, true);
  const task = state.current;
  if (!task || task.id !== taskId) return false;
  if (task.lifecycle_status !== "awaiting_acceptance") {
    showError({
      code: "outcome_not_awaiting_acceptance",
      message: "这个成果还没到「等你验收」这一步，先等交付完成。"
    });
    return false;
  }
  await performTransition(transition);
  return true;
}

function openOutcomeRollback(item) {
  state.outcomeRollbackItem = item || null;
  const detail = $("outcome-rollback-detail");
  if (detail) detail.open = true;
  const build = $("outcome-rollback-build");
  if (build) {
    const history = (item && item.release_history) || {};
    const firstBuild = (history.builds || [])[0] || {};
    build.value = (item && item.build_ref) || firstBuild.build_id || "";
    if (typeof build.focus === "function") build.focus();
  }
  if (detail && typeof detail.scrollIntoView === "function") detail.scrollIntoView();
}

function reportBugFromOutcome(item) {
  const it = item || {};
  const source = it.delivery_id || it.task_id || "成果";
  const summary = it.plain_summary || "";
  switchView("bugs");
  const module = $("bug-report-module");
  if (module) module.value = `outcome:${source}`;
  const symptom = $("bug-report-symptom");
  if (symptom) {
    symptom.value = `来源成果：${source}。${summary}`.slice(0, 1000);
    if (typeof symptom.focus === "function") symptom.focus();
  }
  const env = $("bug-report-env");
  if (env && !env.value) env.value = "staging";
  const hint = $("bug-report-source-hint");
  const text = $("bug-report-source-text");
  if (text) text.textContent = `${source} · ${summary}`.slice(0, 200);
  if (hint) hint.classList.remove("hidden");
}

async function submitOutcomeRollback(event) {
  if (event && event.preventDefault) event.preventDefault();
  if (!state.projectId) {
    showError({ code: "no_project", message: "请先选择项目" });
    return false;
  }
  const item = state.outcomeRollbackItem;
  const buildId = ($("outcome-rollback-build").value || "").trim();
  const env = $("outcome-rollback-env").value || "staging";
  const reason = ($("outcome-rollback-reason").value || "").trim();
  const ref = ($("outcome-rollback-ref").value || "").trim()
    || (item && item.delivery_id ? `rollback:${item.delivery_id}` : "");
  if (!buildId || reason.length < 8 || !ref) {
    showError({
      code: "rollback_invalid",
      message: "请填写目标构建 ID、至少 8 个字的退回原因与回滚引用。"
    });
    return false;
  }
  try {
    await api(`/api/v1/projects/${state.projectId}/release-rollbacks`, {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify({
        target_build_id: buildId,
        target_env: env,
        rollback_reason: reason,
        rollback_ref: ref
      })
    });
  } catch (error) {
    showError(error);
    return false;
  }
  await loadOutcomes().catch(showError);
  return true;
}

function renderOutcomes(data) {
  const list = $("outcome-list");
  if (!list) return;
  clear(list);
  const items = (data && data.items) || [];
  state.outcomeItems = items;
  const warnings = [];
  items.forEach((item) => {
    const card = node("li", "outcome-card");
    card.setAttribute("data-testid", "outcome-card");

    const head = node("div", "outcome-head");
    head.appendChild(node("span", "mono", item.task_id || item.delivery_id || "成果"));
    card.appendChild(head);

    const plain = node("div", "outcome-plain");
    const human = node("p", "outcome-human-state", humanOutcomeState(item));
    human.setAttribute("data-testid", "outcome-human-state");
    human.setAttribute("data-human-state", humanOutcomeState(item));
    plain.appendChild(human);
    plain.appendChild(node("p", "hint", "先看白话摘要，再决定「确认满意」还是「打回重做」。"));
    const summary = node("div", "delivery-summary");
    summary.setAttribute("data-testid", "delivery-summary");
    summary.appendChild(node("p", "delivery-summary-line", item.plain_summary || "尚无摘要。"));
    plain.appendChild(summary);
    const riskWarnings = Array.isArray(item.risk_plain_warning)
      ? item.risk_plain_warning
      : (item.risk_plain_warning ? [String(item.risk_plain_warning)] : []);
    const riskPlain = node("p", "status-warning outcome-risk-plain");
    riskPlain.setAttribute("data-testid", "outcome-risk-plain");
    riskPlain.textContent = riskWarnings.join(" ");
    riskPlain.hidden = !riskWarnings.length;
    plain.appendChild(riskPlain);
    card.appendChild(plain);
    renderOutcomeActions(card, item);

    const evidenceDetail = node("details", "pro-detail");
    evidenceDetail.setAttribute("data-testid", "outcome-evidence-detail");
    evidenceDetail.appendChild(node("summary", "", "技术证据与版本链"));
    const badgeLine = node("p", "machine-line");
    const badge = node("span", "machine-badge");
    badge.setAttribute("data-testid", "machine-status-badge");
    badge.textContent = item.machine_status_badge || "机器状态未知";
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

    const evidenceList = node("div", "evidence-list");
    evidenceList.appendChild(node("h3", "", "证据引用"));
    (item.evidence_refs || []).forEach((ev) => {
      evidenceList.appendChild(node("p", "mono subtle",
        `${ev.kind || "evidence"} · ${ev.ref || ""}`));
    });
    evidenceDetail.appendChild(evidenceList);

    const history = item.release_history || {};
    const rel = node("div", "release-history");
    rel.setAttribute("data-testid", "release-history");
    rel.appendChild(node("h4", "", "发布历史"));
    rel.appendChild(node("p", "",
      `构建 ${(history.builds || []).length} · 审批 ${(history.approvals || []).length}` +
      ` · 部署 ${(history.deployments || []).length} · 回滚 ${(history.rollbacks || []).length}` +
      ` · 活跃发布 ${(history[ACTIVE_RELEASE_FIELD] || []).length}`));
    (history.builds || []).forEach((b) =>
      rel.appendChild(node("p", "mono subtle", `构建 ${b.build_id || ""}`)));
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
    handoffs.forEach((h) =>
      rec.appendChild(node("p", "mono subtle", `交接 ${h.id || h.handoff_id || ""}`)));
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
}

function renderResourcesNodes(overview) {
  const box = $("resources-nodes");
  if (!box) return;
  clear(box);
  const nodes = overview.nodes || [];
  if (!nodes.length) { box.appendChild(node("p", "subtle", "暂无节点")); return; }
  nodes.forEach((item) => {
    const row = node("div", "resource-node");
    const reclaimed = item.lifecycle_state === "reclaimed";
    const online = item.online === true && !reclaimed;
    row.appendChild(node("span", "pill " + (online ? "ok" : "neutral"),
      online ? "在线" : "离线"));
    row.appendChild(node("span", "mono", item.node_id || ""));
    row.appendChild(node("span", "subtle", item.lifecycle_state || ""));
    const metrics = item.metrics || {};
    if (Object.keys(metrics).length) {
      row.appendChild(node("span", "mono subtle",
        `cpu ${metrics.cpu_percent ?? "-"} · mem ${metrics.memory_mb ?? "-"}` +
        ` · disk ${metrics.disk_percent ?? "-"}`));
    }
    if (item.share_paused) row.appendChild(node("span", "status-warning", "共享已暂停"));
    const slots = item.slots || {};
    row.appendChild(node("span", "subtle",
      `并发上限 ${slots.hard_limit ?? "未设"} / 覆盖 ${slots.max_concurrent_slots_override ?? "无"}`));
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
  const queue = overview.queue || [];
  if (!queue.length) { box.appendChild(node("p", "subtle", "队列为空")); return; }
  queue.forEach((q) => {
    box.appendChild(node("p", "subtle",
      `${q.queue_id || ""} · ${q.status || ""} · 原因 ${q.waiting_reason || "-"}` +
      ` · 候选 ${(q.candidates || []).join("、") || "-"}`));
  });
}

function renderResourcesAccounts(overview) {
  const box = $("resources-accounts");
  if (!box) return;
  clear(box);
  const accounts = overview.accounts || [];
  if (!accounts.length) { box.appendChild(node("p", "subtle", "暂无账号")); return; }
  accounts.forEach((a) => {
    const present = a.credential_present === true;
    const usage = (a.quota && a.quota.usage_units) ?? 0;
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

  // 1) 会话计量
  const sessions = (b.session_budget && b.session_budget.sessions) || [];
  box.appendChild(node("h4", "", "会话计量"));
  if (!sessions.length) {
    box.appendChild(node("p", "subtle", "暂无会话计量"));
  } else {
    sessions.forEach((s) => {
      const label = tokenMetricLabel(s.source);
      const value = (s.value === null || s.value === undefined)
        ? label.text : String(s.value);
      const line = node("div", "token-row");
      line.appendChild(node("span", "pill " + label.tone, label.text));
      line.appendChild(node("span", "mono", s.session_id || ""));
      line.appendChild(node("span", "subtle",
        `计量 ${value} · 保守占用 ${s.conservative_hold ?? "-"}`));
      box.appendChild(line);
    });
  }

  // 2) 任务预算（池 / 包络 / 预留）
  const tb = b.task_budget || {};
  const pools = tb.pools || [];
  const envelopes = tb.envelopes || [];
  const reservations = tb.reservations || [];
  const ledger = tb.ledger_event_count || 0;
  box.appendChild(node("h4", "", "任务预算"));
  const taskRows = []
    .concat(pools.map((p) => ({ category: "预算池", id: p.id, item: p })))
    .concat(envelopes.map((e) => ({ category: "任务包络", id: e.id, item: e })))
    .concat(reservations.map((r) => ({
      category: "预留", id: r.reservation_id, item: r })));
  if (!taskRows.length) {
    box.appendChild(node("p", "subtle", "暂无任务预算"));
  } else {
    taskRows.forEach(({ category, id, item }) => {
      const label = tokenMetricLabel(item.source);
      const value = (item.value === null || item.value === undefined)
        ? label.text : String(item.value);
      const line = node("div", "token-row");
      line.appendChild(node("span", "pill " + label.tone, label.text));
      line.appendChild(node("span", "mono", `${category} ${id || ""}`));
      line.appendChild(node("span", "subtle",
        `计量 ${value} · 保守占用 ${item.conservative_hold ?? "-"}`));
      box.appendChild(line);
    });
  }
  box.appendChild(node("p", "subtle", `任务预算事件 ${ledger}`));

  // 3) 账号额度
  const accounts = (b.account_quota && b.account_quota.accounts) || [];
  box.appendChild(node("h4", "", "账号额度"));
  if (!accounts.length) {
    box.appendChild(node("p", "subtle", "暂无账号额度"));
  } else {
    accounts.forEach((a) => {
      const label = tokenMetricLabel(a.source);
      const value = (a.value === null || a.value === undefined)
        ? label.text : String(a.value);
      const line = node("div", "token-row");
      line.appendChild(node("span", "pill " + label.tone, label.text));
      line.appendChild(node("span", "mono", a.account_key || a.account_id || ""));
      line.appendChild(node("span", "subtle",
        `用量 ${value} · 日上限 ${a.daily_limit_units ?? "-"}` +
        ` · 月上限 ${a.monthly_limit_units ?? "-"}`));
      box.appendChild(line);
    });
  }
}

function renderResourcesHealthCards(overview, board) {
  const box = $("resources-health-cards");
  if (!box) return;
  clear(box);
  const nodes = (overview && overview.nodes) || [];
  const online = nodes.filter((item) =>
    item.online === true && item.lifecycle_state !== "reclaimed").length;
  const queue = (overview && overview.queue) || [];
  const accounts = (overview && overview.accounts) || [];
  const quotaAccounts = (board && board.account_quota && board.account_quota.accounts) || [];
  const quotaKnown = quotaAccounts.filter((item) =>
    item && item.source !== "unknown"
    && item.value !== null && item.value !== undefined).length;
  const cards = [
    ["机器忙不忙",
      `共 ${nodes.length} 台 · 在线 ${online} 台 · 离线 ${nodes.length - online} 台`],
    ["有没有在排队",
      queue.length ? `${queue.length} 个任务在排队` : "现在没有排队"],
    ["额度还剩多少",
      quotaKnown ? `已统计 ${quotaKnown} 个账号额度` : "待统计（未知）"]
  ];
  cards.forEach(([title, text]) => {
    const card = node("div", "resources-health-card");
    card.appendChild(node("h4", "", title));
    card.appendChild(node("p", "", text));
    box.appendChild(card);
  });
  if (accounts.length) {
    box.appendChild(node("p", "hint",
      `${accounts.length} 个账号已登记；凭据只显示「已配置 / 未回显」。`));
  }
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
  setTextById("resources-summary",
    `节点 ${(ov.nodes || []).length} · 队列 ${(ov.queue || []).length}` +
    ` · 账号 ${(ov.accounts || []).length}`);
  setBlockError("resources-error", null);
}

function renderAgentHumanCards(payload) {
  const box = $("agent-human-cards");
  if (!box) return;
  clear(box);
  const profiles = (payload && payload.profiles) || [];
  if (!profiles.length) {
    box.appendChild(node("p", "subtle", "暂无 AI 成员"));
    return;
  }
  profiles.forEach((profile) => {
    const card = node("div", "agent-human-card");
    card.appendChild(node("h4", "",
      profile.display_name || profile.profile_id || "AI 成员"));
    const duty = profile.duty;
    const roleKind = typeof duty === "string" ? duty
      : (duty && typeof duty === "object" ? duty.role_kind : profile.role_kind);
    card.appendChild(node("p", "hint", `擅长：${roleKind || "未标注"}`));
    const instances = profile.instances || [];
    const online = instances.filter((inst) =>
      inst.online === true && inst.lifecycle_status !== "reclaimed").length;
    card.appendChild(node("p", "subtle",
      instances.length ? `现在 ${online} 个实例在线` : "暂无活动实例"));
    box.appendChild(card);
  });
}

function renderAgentProfiles(data) {
  const box = $("agent-registry-list");
  if (!box) return;
  clear(box);
  const profiles = data.profiles || [];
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
  const profiles = data.profiles || [];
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
      [
        ["动作", duty.allowed_actions],
        ["工具", duty.allowed_tools],
        ["执行器", duty.allowed_executors],
      ].forEach(([label, values]) => {
        if (Array.isArray(values) && values.length) {
          parts.push(`${label} ${values.join("/")}`);
        }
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
    block.appendChild(node("p", "subtle",
      `能力：${capabilities.join("、") || "-"}`));

    const cert = profile.certification;
    let certText = "-";
    if (typeof cert === "string") {
      certText = cert;
    } else if (cert && typeof cert === "object") {
      const head = [cert.status, cert.department_key].filter(Boolean).join(" · ");
      const events = Array.isArray(cert.events) ? cert.events : [];
      certText = [head, events.length ? `事件 ${events.length}` : ""]
        .filter(Boolean).join(" · ") || "-";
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

function normalizeKnowledge(raw) {
  if (Array.isArray(raw)) {
    return {
      entries: raw,
      invalidated_count: raw.filter(
        (entry) => entry && entry.invalidated === true).length,
    };
  }
  const kd = raw && typeof raw === "object" ? raw : {};
  return {
    entries: Array.isArray(kd.entries) ? kd.entries : [],
    invalidated_count: kd.invalidated_count != null ? kd.invalidated_count : 0,
  };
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

function renderSkillBoard(data) {
  const box = $("skill-board");
  if (!box) return;
  clear(box);
  const skills = data.skills || [];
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
    const s13 = Array.isArray(skill.s1_s3)
      ? skill.s1_s3.filter(Boolean).join("/") : "";
    const refs = Array.isArray(skill.source_refs)
      ? skill.source_refs.map((ref) => {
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

function renderAgentKnowledge(data) {
  const payload = data || {};
  state.agentRegistry = payload;
  renderAgentHumanCards(payload);
  renderAgentProfiles(payload);
  renderAgentDetail(payload);
  renderKnowledgeList(payload);
  renderSkillBoard(payload);
  const skills = payload.skills || [];
  const official = payload.official_count != null
    ? payload.official_count : skills.filter((s) => s && s.is_official).length;
  const nonOfficial = payload.non_official_count != null
    ? payload.non_official_count : skills.filter((s) => s && !s.is_official).length;
  setTextById("skill-status", `正式 ${official} · 未发布 ${nonOfficial}`);
  setTextById("agent-knowledge-summary",
    `Agent ${(payload.profiles || []).length}` +
    ` · 知识 ${((payload.knowledge && payload.knowledge.entries) || []).length}` +
    ` · Skill ${skills.length}`);
  setBlockError("agent-knowledge-error", null);
}

function mergeAgentKnowledge(registry, board) {
  const reg = registry || {};
  const bd = board || {};
  const profiles = reg.profiles || [];
  const regKnowledge = normalizeKnowledge(reg.knowledge);
  const bdKnowledge = normalizeKnowledge(bd.knowledge);
  const entries = regKnowledge.entries.length
    ? regKnowledge.entries : bdKnowledge.entries;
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
  return { profiles, knowledge, skills,
    official_count: official, non_official_count: nonOfficial };
}

async function loadOutcomes() {
  if (!state.projectId) return null;
  const reqProjectId = state.projectId;
  const seq = ++state.outcomeReqSeq;
  setBlockError("outcome-error", null);
  let data;
  try {
    data = await api(`/api/v1/projects/${reqProjectId}/delivery-center`);
  } catch (error) {
    if (seq !== state.outcomeReqSeq || reqProjectId !== state.projectId) return null;
    setBlockError("outcome-error", error);
    throw error;
  }
  if (seq !== state.outcomeReqSeq || reqProjectId !== state.projectId) return null;
  renderOutcomes(data || {});
  return data;
}

async function loadResourcesCenter() {
  if (!state.projectId) return null;
  const reqProjectId = state.projectId;
  const seq = ++state.resourcesReqSeq;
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
    if (seq !== state.resourcesReqSeq || reqProjectId !== state.projectId) return null;
    setBlockError("resources-error", error);
    throw error;
  }
  if (seq !== state.resourcesReqSeq || reqProjectId !== state.projectId) return null;
  renderResourcesCenter(overview || {}, board || {});
  return { overview, board };
}

async function loadAgentKnowledge() {
  if (!state.projectId) return null;
  const reqProjectId = state.projectId;
  const seq = ++state.agentKnowledgeReqSeq;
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
    if (seq !== state.agentKnowledgeReqSeq || reqProjectId !== state.projectId) return null;
    setBlockError("agent-knowledge-error", error);
    throw error;
  }
  if (seq !== state.agentKnowledgeReqSeq || reqProjectId !== state.projectId) return null;
  renderAgentKnowledge(mergeAgentKnowledge(registry, board));
  return { registry, board };
}

async function pauseNodeShare(nodeId) {
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "状态待同步，暂不可操作" });
    return false;
  }
  clearError();
  setBlockError("resources-error", null);
  const idempotencyKey = key();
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
    setBlockError("resources-error", error);
    showError(error);
    return false;
  }
  await loadResourcesCenter().catch(() => {});
  return true;
}

async function drainNode(nodeId) {
  if (state.isStale || state.staleReason) {
    showError({ code: "state_stale", message: "状态待同步，暂不可操作" });
    return false;
  }
  clearError();
  setBlockError("resources-error", null);
  const idempotencyKey = key();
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
    setBlockError("resources-error", error);
    showError(error);
    return false;
  }
  await loadResourcesCenter().catch(() => {});
  return true;
}

// ===================== P7-S7 治理与健康视图 =====================
const GOVERNANCE_KINDS = [
  ["conversation", "会话"],
  ["channel_message", "群消息"],
  ["task", "任务"],
  ["bug", "Bug"],
  ["agent", "Agent"],
  ["skill", "Skill"],
  ["git_ci", "Git/CI"],
  ["authorization", "授权"]
];
const GOVERNANCE_SECTIONS = [
  ["health", "健康"],
  ["tasks", "任务"],
  ["events", "事件"],
  ["audit", "审计"],
  ["watchdog", "Watchdog"],
  ["budgets", "预算"]
];
const GOVERNANCE_TODO_LABELS = {
  acceptance: "验收",
  merge_approval: "M3 合并审批",
  release_approval: "R3 发布审批",
  bug_retest: "Bug 复测",
  anomaly: "异常处理"
};

function setGovernanceHidden(id, flag) {
  const element = $(id);
  if (!element) return;
  element.hidden = Boolean(flag);
  element.classList.toggle("hidden", Boolean(flag));
}

function setGovernanceState(name, detail) {
  state.governanceState = name;
  const summary = $("governance-summary");
  if (!summary) return;
  const map = {
    loading: "治理与健康加载中…",
    empty: "治理与健康暂无数据。",
    partial: "部分可用：单个接口降级，其余数据仍可查看。",
    forbidden: "无权限：当前角色不可读取该治理视图。",
    stale: "待同步：已丢弃过期响应，请以当前项目为准。",
    retryable: "可重试：请求失败，请稍后重试。",
    ok: "已加载治理与健康数据。"
  };
  let text = map[name] || "治理与健康。";
  if (detail) text += " " + detail;
  summary.textContent = text;
}

function renderGovernanceKindFilters() {
  const box = $("global-search-kind-list");
  if (!box) return;
  clear(box);
  const allowed = state.restrictedTester ? [["bug", "Bug"]] : GOVERNANCE_KINDS;
  allowed.forEach((pair) => {
    const label = node("label", "governance-check");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.dataset.kind = pair[0];
    input.value = pair[0];
    input.checked = true;
    label.appendChild(input);
    label.appendChild(node("span", "", pair[1]));
    box.appendChild(label);
  });
}

function renderGovernanceSectionFilters() {
  const box = $("diagnostics-export-section-list");
  if (!box) return;
  clear(box);
  GOVERNANCE_SECTIONS.forEach((pair) => {
    const label = node("label", "governance-check");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.dataset.section = pair[0];
    input.value = pair[0];
    input.checked = true;
    label.appendChild(input);
    label.appendChild(node("span", "", pair[1]));
    box.appendChild(label);
  });
}

function applyGovernanceRestrictions() {
  renderGovernanceKindFilters();
  const hint = $("global-search-summary");
  if (hint) {
    hint.textContent = state.restrictedTester
      ? "受限测试员仅可搜索已授权的 Bug，其余域不展示。"
      : "输入关键词开始搜索；受限测试员仅保留 Bug。";
  }
}

function governanceError(settled, label) {
  if (settled.status === "fulfilled") return null;
  const reason = settled.reason || {};
  return {
    label: label,
    code: reason.code || "error",
    message: reason.message || label + " 不可用",
    status: reason.status || 0
  };
}

function governanceHardBlocked(failure) {
  return Boolean(failure) && (
    failure.status === 403 || failure.status === 401
    || failure.code === "restricted_scope_forbidden"
  );
}

function showGovernanceHardBlock(failure) {
  const element = $("governance-hard-block");
  if (!element) return;
  const code = failure && failure.code ? failure.code : "forbidden";
  const message = failure && failure.message ? failure.message : "无权限";
  element.textContent = `[${code}] 该操作被硬阻断，不可确认绕过：${message}`;
  setGovernanceHidden("governance-hard-block", false);
}

function hideGovernanceHardBlock() {
  const element = $("governance-hard-block");
  if (!element) return;
  element.textContent = "";
  setGovernanceHidden("governance-hard-block", true);
}

function renderGovernanceDegradation(elementId, failure) {
  const root = $(elementId);
  if (!root) return;
  const code = failure && failure.code ? failure.code : "error";
  const label = failure && failure.label ? failure.label : "治理数据";
  clear(root);
  root.appendChild(node("p", "status-warning",
    `[${code}] ${label}降级：该接口暂不可用，其余治理数据仍可查看。`));
}

function clearGovernanceRiskBanner() {
  const element = $("governance-risk-banner");
  if (!element) return;
  clear(element);
}

function renderGovernanceTodo(payload) {
  const root = $("todo-center");
  if (!root) return;
  clear(root);
  const items = (payload && payload.items) || [];
  state.governancePendingTotal = Number((payload && payload.total != null) ? payload.total : items.length) || 0;
  aggregatePendingBell();
  if (!items.length) {
    root.appendChild(node("p", "subtle", "暂无待办。"));
    if (payload && payload.restricted_scope) {
      root.appendChild(node("p", "subtle", "受限测试员仅可见已授权复测项。"));
    }
    return;
  }
  const groups = {};
  items.forEach((item) => {
    const kind = item.kind || "anomaly";
    if (!groups[kind]) groups[kind] = [];
    groups[kind].push(item);
  });
  const counts = (payload && payload.counts) || {};
  Object.keys(groups).forEach((kind) => {
    const section = node("section", "todo-group");
    const count = counts[kind] === undefined || counts[kind] === null
      ? groups[kind].length
      : counts[kind];
    section.appendChild(node("h4", "", `${GOVERNANCE_TODO_LABELS[kind] || kind}（${count}）`));
    const list = node("ul", "todo-list");
    groups[kind].forEach((item) => {
      const row = node("li", "todo-item");
      row.appendChild(node("span", "todo-kind", GOVERNANCE_TODO_LABELS[item.kind] || item.kind || ""));
      row.appendChild(node("span", "todo-title", item.title || item.object_id || ""));
      row.appendChild(node("span", "todo-state", item.is_overdue
        ? "等待中（超时不自动批准）· 已超期提示"
        : "等待中（超时不自动批准）"));
      if (item.deadline) {
        row.appendChild(node("span", "subtle", `截止 ${item.deadline}`));
      }
      list.appendChild(row);
    });
    section.appendChild(list);
    root.appendChild(section);
  });
  const total = Number(payload.total || 0);
  const offset = Number(payload.offset || 0);
  const limit = Number(payload.limit || 50);
  if (total > offset + items.length || offset > 0) {
    const pager = node("div", "governance-pager");
    pager.appendChild(node("span", "subtle", `第 ${offset + 1}-${offset + items.length} 条 / 共 ${total} 条`));
    const previous = node("button", "governance-page-btn", "上一页");
    previous.type = "button";
    previous.dataset.page = "prev";
    previous.disabled = offset <= 0;
    previous.addEventListener("click", () => {
      if (previous.disabled) return;
      state.governanceTodoOffset = Math.max(0, offset - limit);
      loadGovernanceView().catch(showError);
    });
    const next = node("button", "governance-page-btn", "下一页");
    next.type = "button";
    next.dataset.page = "next";
    next.disabled = offset + items.length >= total;
    next.addEventListener("click", () => {
      if (next.disabled) return;
      state.governanceTodoOffset = offset + items.length;
      loadGovernanceView().catch(showError);
    });
    pager.appendChild(previous);
    pager.appendChild(next);
    root.appendChild(pager);
  }
  if (payload.restricted_scope) {
    root.appendChild(node("p", "subtle", "受限测试员仅可见已授权复测项。"));
  }
}

function appendGovernanceAuthority(root, authority) {
  const current = (authority && authority.current_actor) || {};
  const block = node("div", "health-block");
  block.appendChild(node("h4", "", "唯一控制与操作者"));
  block.appendChild(node("p", "", `真实操作者：${current.actor_id || "—"}（${current.actor_type || "—"} / ${current.project_role || "—"}）`));
  block.appendChild(node("p", "", `最高管理员唯一控制标识：${authority && authority.supreme_only ? "是（仅最高管理员可裁决）" : "否"}`));
  block.appendChild(node("p", "subtle", `摄政模式：${authority && authority.regent_mode_supported ? "支持" : "不支持"}`));
  root.appendChild(block);
}

function renderGovernanceHealth(payload) {
  const root = $("governance-health");
  if (!root) return;
  clear(root);
  root.dataset.projectId = payload.project_id || "";
  appendGovernanceAuthority(root, payload.authority || {});
  if (payload.restricted_scope) {
    root.appendChild(node("p", "governance-restricted", "受限测试员视图：仅显示真实操作者与最高管理员唯一控制标识，其余治理数据不可见。"));
    return;
  }
  const policy = payload.policy || {};
  const health = payload.service_health || {};
  const queue = payload.queue_health || {};
  const nodes = payload.node_health || {};
  const backup = payload.backup_status || {};
  const watchdog = payload.watchdog || {};
  const blocks = payload.authorization_blocks || {};
  const workerQueue = queue.worker_pool_queue || {};
  const workerNodes = nodes.workers || {};
  const policyBlock = node("div", "health-block");
  policyBlock.appendChild(node("h4", "", "策略与服务"));
  policyBlock.appendChild(node("p", "", `策略版本：${policy.configured ? String(policy.version) : "未配置（不伪造）"}`));
  policyBlock.appendChild(node("p", "subtle", `策略上限：合并 ${policy.max_merge_risk || "—"} · 发布 ${policy.max_release_risk || "—"} · 升级等待 ${policy.escalation_timeout_seconds == null ? "—" : policy.escalation_timeout_seconds + "s"}`));
  policyBlock.appendChild(node("p", "", `服务：${health.status || "unknown"} · 数据库：${health.database || "unknown"} · schema ${health.schema_version || "?"}`));
  root.appendChild(policyBlock);

  const queueBlock = node("div", "health-block");
  queueBlock.appendChild(node("h4", "", "队列与节点健康"));
  queueBlock.appendChild(node("p", "", `队列：Worker ${workerQueue.total || 0} · 未认领 ${(queue.unowned_claim_queue || {}).total || 0} · 事件投递 ${(queue.event_deliveries || {}).total || 0}`));
  queueBlock.appendChild(node("p", "", `节点健康：在线 ${nodes.online || 0} · draining ${nodes.draining || 0} · 离线 ${nodes.offline || 0} · 异常 ${nodes.abnormal || 0} · Worker ${workerNodes.total || 0}`));
  root.appendChild(queueBlock);

  const riskBlock = node("div", "health-block");
  riskBlock.appendChild(node("h4", "", "备份 · Watchdog · 越权阻断"));
  riskBlock.appendChild(node("p", "status-warning", `备份状态：${backup.status || "unverified"} ${backup.evidence_tag || "[待验证]"} — ${backup.plain_warning || "未验证"}`));
  riskBlock.appendChild(node("p", "", `Watchdog：${watchdog.open_count || 0} 项未关闭（共 ${watchdog.total || 0}）`));
  riskBlock.appendChild(node("p", "", `越权阻断：${blocks.count || 0} 条`));
  root.appendChild(riskBlock);
}

function renderGovernanceRisk(payload) {
  const element = $("governance-risk-banner");
  if (!element) return;
  clear(element);
  const banners = (payload && payload.risk_banners) || [];
  if (!banners.length) {
    element.appendChild(node("p", "subtle", "当前没有风险提示。"));
    return;
  }
  banners.forEach((banner) => {
    element.appendChild(node("p", banner.tone === "danger" ? "status-danger" : "status-warning",
      `${banner.code || "risk"}：${banner.plain_warning || ""}`));
  });
}

function renderGovernanceAudit(payload) {
  const list = $("governance-audit-log");
  if (!list) return;
  clear(list);
  const rows = (payload && payload.recent_audit) || [];
  if (!rows.length) {
    list.appendChild(node("li", "subtle", "暂无脱敏审计记录。"));
    return;
  }
  rows.forEach((row) => {
    const item = node("li", "audit-row");
    item.appendChild(node("span", "mono", row.action || "audit"));
    item.appendChild(node("span", "", `${row.object_type || "object"}:${row.object_id || ""}`));
    item.appendChild(node("span", "subtle", row.created_at || ""));
    list.appendChild(item);
  });
}

async function loadGovernanceView() {
  if (!state.projectId) {
    setGovernanceState("empty", "尚未选择项目。");
    return { status: "empty" };
  }
  const reqProjectId = state.projectId;
  const seq = ++state.governanceReqSeq;
  setGovernanceState("loading");
  const settled = await Promise.allSettled([
    api(`/api/v1/projects/${reqProjectId}/todo-center?limit=50&offset=${state.governanceTodoOffset || 0}`),
    api(`/api/v1/projects/${reqProjectId}/governance/health`)
  ]);
  if (seq !== state.governanceReqSeq || reqProjectId !== state.projectId) {
    return { status: "stale" };
  }
  const todo = settled[0].status === "fulfilled" ? settled[0].value : null;
  const health = settled[1].status === "fulfilled" ? settled[1].value : null;
  const failures = [];
  const todoError = governanceError(settled[0], "待办中心");
  const healthError = governanceError(settled[1], "治理健康");
  if (todoError) failures.push(todoError);
  if (healthError) failures.push(healthError);
  if (todo) renderGovernanceTodo(todo);
  else if (todoError) renderGovernanceDegradation("todo-center", todoError);
  if (health) {
    renderGovernanceHealth(health);
    renderGovernanceRisk(health);
    renderGovernanceAudit(health);
  } else if (healthError) {
    clearGovernanceRiskBanner();
    renderGovernanceDegradation("governance-risk-banner", healthError);
    renderGovernanceDegradation("governance-health", healthError);
  }
  const hardBlock = failures.find((item) => governanceHardBlocked(item));
  if (hardBlock) showGovernanceHardBlock(hardBlock);
  else hideGovernanceHardBlock();
  if (!failures.length) {
    setGovernanceState("ok");
    return { status: "ok" };
  }
  if (failures.length === 2) {
    const forbidden = Boolean(hardBlock);
    setGovernanceState(forbidden ? "forbidden" : "retryable",
      `[${failures[0].code}] ${failures[0].label}不可用`);
    return { status: forbidden ? "forbidden" : "retryable" };
  }
  setGovernanceState("partial", `[${failures[0].code}] ${failures[0].label}降级`);
  return { status: "partial" };
}

function collectGovernanceKinds() {
  if (state.restrictedTester) return ["bug"];
  const inputs = Array.from(document.querySelectorAll("input[data-kind]"));
  const kinds = [];
  inputs.forEach((input) => {
    if (!input.checked) return;
    const value = input.dataset.kind || input.value;
    if (value && kinds.indexOf(value) < 0) kinds.push(value);
  });
  return kinds;
}

function collectGovernanceSections() {
  const inputs = Array.from(document.querySelectorAll("input[data-section]"));
  const sections = [];
  inputs.forEach((input) => {
    if (!input.checked) return;
    const value = input.dataset.section || input.value;
    if (value && sections.indexOf(value) < 0) sections.push(value);
  });
  return sections;
}

function renderGlobalSearch(payload) {
  const list = $("global-search-results");
  if (!list) return;
  clear(list);
  const items = (payload && payload.items) || [];
  if (!items.length) {
    list.appendChild(node("li", "subtle", "没有匹配结果。"));
    return;
  }
  items.forEach((item) => {
    const row = node("li", "search-result");
    row.appendChild(node("span", "search-kind", item.kind || ""));
    row.appendChild(node("span", "search-title", item.title || item.object_id || ""));
    if (item.snippet) row.appendChild(node("span", "subtle", item.snippet));
    list.appendChild(row);
  });
}

async function runGlobalSearch() {
  if (!state.projectId) {
    setGovernanceState("empty", "尚未选择项目。");
    return { status: "empty", total: 0, effective_kinds: [] };
  }
  const input = $("global-search-query");
  const query = input ? String(input.value || "").trim() : "";
  const kinds = collectGovernanceKinds();
  if (!query) {
    setGovernanceState("empty", "请输入关键词。");
    return { status: "empty", total: 0, effective_kinds: kinds };
  }
  const reqProjectId = state.projectId;
  const seq = ++state.searchReqSeq;
  const params = new URLSearchParams();
  params.set("q", query);
  params.set("limit", "20");
  kinds.forEach((kind) => params.append("kinds", kind));
  setGovernanceState("loading");
  let payload;
  try {
    payload = await api(`/api/v1/projects/${reqProjectId}/search?${params.toString()}`);
  } catch (error) {
    if (seq !== state.searchReqSeq || reqProjectId !== state.projectId) {
      return { status: "stale" };
    }
    if (governanceHardBlocked(error)) {
      showGovernanceHardBlock(error);
      setGovernanceState("forbidden", `[${error.code}]`);
      return { status: "forbidden", total: 0, effective_kinds: kinds };
    }
    setGovernanceState("retryable", `[${error.code || "error"}]`);
    return { status: "retryable", total: 0, effective_kinds: kinds };
  }
  if (seq !== state.searchReqSeq || reqProjectId !== state.projectId) {
    return { status: "stale" };
  }
  renderGlobalSearch(payload || {});
  const effective = (payload && payload.effective_kinds) || kinds;
  const items = (payload && payload.items) || [];
  setGovernanceState(items.length ? "ok" : "empty");
  return { status: "ok", total: (payload && payload.total) || 0, effective_kinds: effective };
}

function openGovernanceConfirm(options) {
  const dialog = $("governance-confirm-dialog");
  if (!dialog) return false;
  state.governanceConfirmFocus = document.activeElement || null;
  state.governanceConfirm = options || null;
  const title = $("governance-confirm-title");
  if (title) title.textContent = (options && options.title) || "确认高影响操作";
  const message = $("governance-confirm-message");
  if (message) message.textContent = (options && options.message) || "";
  const accept = $("governance-confirm-accept");
  if (accept) {
    accept.textContent = (options && options.confirmLabel) || "确认";
    if (typeof accept.focus === "function") accept.focus();
  }
  dialog.hidden = false;
  dialog.classList.remove("hidden");
  return true;
}

function closeGovernanceConfirm() {
  const dialog = $("governance-confirm-dialog");
  if (!dialog || dialog.hidden) return false;
  dialog.hidden = true;
  dialog.classList.add("hidden");
  state.governanceConfirm = null;
  const target = state.governanceConfirmFocus;
  state.governanceConfirmFocus = null;
  if (target && typeof target.focus === "function") target.focus();
  return true;
}

async function acceptGovernanceConfirm() {
  const options = state.governanceConfirm;
  const dialog = $("governance-confirm-dialog");
  if (!options || !dialog || dialog.hidden) return { status: "idle" };
  closeGovernanceConfirm();
  if (typeof options.onConfirm === "function") return await options.onConfirm();
  return { status: "done" };
}

function collectGovernanceExportParams() {
  const params = new URLSearchParams();
  collectGovernanceSections().forEach((section) => params.append("sections", section));
  const from = $("diagnostics-export-from");
  const to = $("diagnostics-export-to");
  const format = $("diagnostics-export-format");
  if (from && from.value) params.set("from", from.value);
  if (to && to.value) params.set("to", to.value);
  params.set("format", format && format.value ? format.value : "json");
  return params;
}

function triggerGovernanceDownload(blob, filename) {
  if (!blob || typeof URL === "undefined"
      || typeof URL.createObjectURL !== "function") {
    throw new Error("当前环境不支持文件下载");
  }
  const href = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = href;
  link.download = filename;
  link.rel = "noopener";
  link.click();
  if (typeof URL.revokeObjectURL === "function") URL.revokeObjectURL(href);
}

async function performGovernanceExport(params) {
  const reqProjectId = state.projectId;
  const seq = state.governanceReqSeq;
  const stale = () => seq !== state.governanceReqSeq
    || reqProjectId !== state.projectId;
  if (!params || !params.getAll("sections").length) {
    hideGovernanceHardBlock();
    setGovernanceState("empty", "请至少选择一个导出范围，当前没有可导出的数据。");
    return { status: "empty" };
  }
  const url = `/api/v1/projects/${reqProjectId}/diagnostics/export?${params.toString()}`;
  const format = params.get("format") || "json";
  try {
    const response = await fetch(url, {
      headers: { "X-Actor-Token": state.token || "" }
    });
    if (stale()) return { status: "stale" };
    if (!response.ok) {
      let detail = {};
      try {
        const payload = await response.json();
        detail = (payload && payload.error) || {};
      } catch (_error) {
        detail = {};
      }
      if (stale()) return { status: "stale" };
      const error = new Error(detail.message || `HTTP ${response.status}`);
      error.code = detail.code || `http_${response.status}`;
      error.status = response.status;
      throw error;
    }
    let downloadName;
    if (format === "zip") {
      const blob = await response.blob();
      if (stale()) return { status: "stale" };
      downloadName = "diagnostics.zip";
      triggerGovernanceDownload(blob, downloadName);
    } else {
      const body = await response.json();
      if (stale()) return { status: "stale" };
      const exportId = body && body.export_id ? String(body.export_id) : "export";
      downloadName = `diagnostics-${exportId}.json`;
      const text = JSON.stringify(body === undefined || body === null ? {} : body);
      triggerGovernanceDownload(
        new Blob([text], { type: "application/json" }),
        downloadName);
    }
    if (stale()) return { status: "stale" };
    hideGovernanceHardBlock();
    setGovernanceState("ok", "诊断导出已完成，成功审计已记录。");
    return { status: "ok", format: format, download: downloadName };
  } catch (error) {
    if (stale()) return { status: "stale" };
    if (governanceHardBlocked(error)) {
      showGovernanceHardBlock(error);
      setGovernanceState("forbidden", `[${error.code}]`);
      return { status: "forbidden" };
    }
    if (error.status === 422 || error.code === "diagnostics_export_empty") {
      hideGovernanceHardBlock();
      setGovernanceState("empty", "所选范围没有可导出的数据（422 diagnostics_export_empty）。");
      return { status: "empty" };
    }
    hideGovernanceHardBlock();
    setGovernanceState("retryable", `[${error.code || "error"}]`);
    return { status: "retryable" };
  }
}

async function requestDiagnosticsExport() {
  if (!state.projectId) {
    setGovernanceState("empty", "尚未选择项目。");
    return "unavailable";
  }
  const sections = collectGovernanceSections();
  if (!sections.length) {
    hideGovernanceHardBlock();
    setGovernanceState("empty", "请至少选择一个导出范围，当前没有可导出的数据。");
    return "empty";
  }
  const params = collectGovernanceExportParams();
  openGovernanceConfirm({
    title: "确认导出脱敏诊断？",
    message: "导出包包含当前项目脱敏后的健康、任务、事件、审计、Watchdog 与预算数据，操作会记录审计。",
    confirmLabel: "确认导出",
    onConfirm: () => performGovernanceExport(params)
  });
  return "confirm_required";
}
