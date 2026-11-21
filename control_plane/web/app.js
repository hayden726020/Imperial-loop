const TOKEN_KEY = "imperial.actorToken";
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

const state = {
  token: sessionStorage.getItem(TOKEN_KEY) || "",
  actor: null,
  projects: [],
  projectId: "",
  tasks: [],
  current: null,
  revisions: [],
  events: [],
  audit: [],
  tab: "revisions"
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

function sessionHeader() {
  if (!state.actor) {
    setPill($("session-state"), "未登录", "neutral");
    return;
  }
  setPill($("session-state"), `${state.actor.name} · ${state.actor.actor_type}`, "ok");
}

function renderSession() {
  const card = $("identity-card");
  sessionHeader();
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
  state.tasks = [];
  state.current = null;
  sessionStorage.removeItem(TOKEN_KEY);
  $("bootstrap-token-wrap").classList.add("hidden");
  clear($("task-list"));
  clear($("project-select"));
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

function taskQuery() {
  const params = new URLSearchParams();
  if (state.projectId) params.set("project_id", state.projectId);
  const lifecycle = $("lifecycle-filter").value;
  if (lifecycle) params.set("lifecycle_status", lifecycle);
  params.set("limit", "100");
  return params.toString();
}

async function loadTasks() {
  if (!state.projectId) {
    clear($("task-list"));
    $("task-empty").classList.remove("hidden");
    return;
  }
  $("task-loading").classList.remove("hidden");
  $("task-empty").classList.add("hidden");
  try {
    state.tasks = await api(`/api/v1/tasks?${taskQuery()}`);
    renderTaskList();
    if (state.tasks.length === 0) {
      $("task-empty").classList.remove("hidden");
    } else if (state.current && state.tasks.some((task) => task.id === state.current.id)) {
      await selectTask(state.current.id, true);
    }
  } catch (error) {
    clear($("task-list"));
    showError(error);
  } finally {
    $("task-loading").classList.add("hidden");
  }
}

function renderTaskList() {
  const list = $("task-list");
  clear(list);
  state.tasks.forEach((task) => {
    const card = node("button", "task-card");
    card.type = "button";
    if (state.current && state.current.id === task.id) card.classList.add("selected");
    const top = node("div", "task-card-top");
    top.appendChild(node("strong", "", task.title));
    top.appendChild(node("span", "pill neutral", task.lifecycle_status));
    card.appendChild(top);
    card.appendChild(node("small", "", `${task.priority} · ${task.difficulty} · ${task.id}`));
    card.addEventListener("click", () => selectTask(task.id));
    list.appendChild(card);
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
    const task = await api(`/api/v1/tasks/${taskId}`);
    const [revisions, events] = await Promise.all([
      api(`/api/v1/tasks/${taskId}/revisions`),
      api(`/api/v1/tasks/${taskId}/events`)
    ]);
    state.current = task;
    state.revisions = revisions;
    state.events = events;
    state.audit = [];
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
}

function renderList(element, rows) {
  clear(element);
  if (!rows || !rows.length) {
    const item = node("li", "subtle", "未填写");
    element.appendChild(item);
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
  if (["succeeded", "passed", "merged", "succeeded", "released", "accepted"].includes(value)) return "status-success";
  if (["failed", "rejected", "cancelled", "blocked"].includes(value)) return "status-danger";
  if (["running", "testing", "pending", "in_review", "awaiting_acceptance"].includes(value)) return "status-warning";
  if (["not_applicable"].includes(value)) return "subtle";
  return "status-info";
}

function renderTransitions() {
  const wrap = $("transition-buttons");
  clear(wrap);
  TRANSITIONS.forEach(([name, label]) => {
    const button = node("button", "ghost compact", label);
    button.type = "button";
    button.addEventListener("click", () => performTransition(name));
    wrap.appendChild(button);
  });
}

async function performTransition(transition) {
  if (!state.current) return;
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

function switchProject() {
  state.projectId = $("project-select").value;
  state.current = null;
  $("detail-root").classList.add("hidden");
  $("detail-empty").classList.remove("hidden");
  loadTasks();
}

function bind() {
  $("login-form").addEventListener("submit", (event) => { event.preventDefault(); login(); });
  $("logout-button").addEventListener("click", logout);
  $("bootstrap-button").addEventListener("click", bootstrap);
  $("copy-token-button").addEventListener("click", copyBootstrapToken);
  $("project-form").addEventListener("submit", createProject);
  $("task-form").addEventListener("submit", createTask);
  $("patch-form").addEventListener("submit", patchTask);
  $("refresh-projects").addEventListener("click", loadProjects);
  $("refresh-tasks").addEventListener("click", loadTasks);
  $("apply-filter").addEventListener("click", loadTasks);
  $("project-select").addEventListener("change", switchProject);
  $("lifecycle-filter").addEventListener("change", loadTasks);
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      state.tab = tab.dataset.tab;
      renderTabs();
    });
  });
}

document.addEventListener("DOMContentLoaded", async () => {
  bind();
  renderSession();
  await refreshHealth();
  if (state.token) await login();
});