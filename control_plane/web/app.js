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
  teamNotifyAfterSeq: 0
};

const $ = (id) => document.getElementById(id);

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

function switchView(view) {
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
  if (view === "workers") loadWorkers().catch(showError);
  if (view === "workbench") {
    renderWorkbench();
    loadAgentActivity().catch(showError);
    loadWorkbenchConversations().catch(showError);
  }
  if (view === "team") {
    loadTeamChannels().catch(showError);
    loadTeamNotifications().catch(showError);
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
    const label = health.bootstrapped ? "系统已初始化" : "系统未初始化";
    setPill($("health-state"), `${label} · schema ${health.schema_version || "?"}`, health.bootstrapped ? "ok" : "warn");
    $("bootstrap-hint").textContent = health.bootstrapped
      ? "已有最高治理者：请使用 Token 登录，或由最高治理者创建其他身份。"
      : "首次使用：初始化最高治理者，获得一次性 Token；已有 Token 可直接登录。";
  } catch (error) {
    setPill($("health-state"), "系统状态未知", "error");
    showError(error);
  }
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
    await loadTasks();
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

function renderTasks() {
  state.tasks = applyTaskFilters(state.allTasks);
  renderTaskList();
  renderWorkbench();
  $("task-empty").classList.toggle("hidden", state.tasks.length !== 0);
}

function taskCard(task, onSelect) {
  const card = node("button", "task-card");
  card.type = "button";
  if (state.current && state.current.id === task.id) card.classList.add("selected");
  const top = node("div", "task-card-top");
  top.appendChild(node("strong", "", task.title));
  top.appendChild(node("span", "pill neutral", task.lifecycle_status));
  card.appendChild(top);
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
    renderTaskList();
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

async function changeOwnership(mode) {
  if (!state.current) return;
  clearError();
  const body = {
    mode,
    expected_owner_version: state.current.owner_version,
    reason: `GUI ${mode}`
  };
  if (mode === "transfer") {
    const target = (window.prompt("输入目标 Actor ID") || "").trim();
    if (!target) return;
    body.target_owner_id = target;
  }
  try {
    await api(`/api/v1/tasks/${state.current.id}/ownership`, {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify(body)
    });
    await selectTask(state.current.id);
    await loadTasks();
  } catch (error) {
    showError(error);
  }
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

async function pauseTask() {
  if (!state.current) return;
  clearError();
  try {
    await api(`/api/v1/tasks/${state.current.id}/pause`, {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify({ expected_version: state.current.version, reason: "GUI 暂停" })
    });
    await selectTask(state.current.id);
    await loadTasks();
  } catch (error) {
    showError(error);
  }
}

async function resumeTask() {
  if (!state.current) return;
  const mandateId = (window.prompt("输入恢复所用 Mandate ID") || "").trim();
  if (!mandateId) return;
  clearError();
  try {
    await api(`/api/v1/tasks/${state.current.id}/resume`, {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify({ expected_version: state.current.version, mandate_id: mandateId })
    });
    await selectTask(state.current.id);
    await loadTasks();
  } catch (error) {
    showError(error);
  }
}

async function cancelTask() {
  if (!state.current) return;
  if (!window.confirm("取消任务不可逆，将终止该任务后续执行。确认取消？")) return;
  clearError();
  try {
    await api(`/api/v1/tasks/${state.current.id}/cancel`, {
      method: "POST",
      headers: { "Idempotency-Key": key() },
      body: JSON.stringify({ expected_version: state.current.version, reason: "GUI 取消" })
    });
    await selectTask(state.current.id);
    await loadTasks();
  } catch (error) {
    showError(error);
  }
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
  state.current = null;
  state.search = "";
  state.advancedLifecycle = "";
  state.notifications = [];
  state.teamNotifyAfterSeq = 0;
  $("task-search").value = "";
  $("lifecycle-filter").value = "";
  $("detail-root").classList.add("hidden");
  $("detail-empty").classList.remove("hidden");
  loadTasks();
  if (state.view === "workers") loadWorkers().catch(() => {});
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
