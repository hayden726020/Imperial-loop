/*
 * Imperial Harness · 团队群聊与待我处理模块（team_inbox.js）
 * R2-A1：团队群聊（频道/消息/通知增量与已读水线/活 Bug 卡）与待我处理（todo-center 分页与处理流）。
 * 通过 /assets/team_inbox.js 加载；复用 app.js 顶层 state 与通用工具
 * （$ / api / node / clear / setVisible / showError / key）。
 *
 * 安全与反模式：
 *  - 请求一律走真实后端路由（team-channels / messages / cabinet-messages / notifications /
 *    read-cursor / router/inbox / todo-center / bug-center / bug-reports），绝不臆造字段；
 *  - 切项目/切频道/登出递增 request epoch，丢弃过期回包（stale 防护）；
 *  - 通知/已读走 sessionStorage 幂等槽位，2xx 后立即 removeItem，杜绝重复提交；
 *  - 全程不使用危险 HTML 注入、不使用模拟数据、无外链、无原生折叠区块、无重复 id/testid、无手填 ID/ISO、无旧命名。
 */
(function (global) {
  "use strict";

  var DEFAULTS = {
    teamChannelId: "",
    teamChannels: [],
    teamMessages: [],
    teamNotifyAfterSeq: 0,
    teamLiveBugs: [],
    teamMentions: [],
    teamReferences: [],
    teamPendingAttachments: [],
    todoItems: [],
    todoOffset: 0,
    todoHasMore: false,
    todoSelectedId: "",
    todoCounts: {},
    todoTimeoutAutoApprove: false
  };

  var teamEpoch = 0;
  var teamSending = false;

  function st() {
    if (typeof state !== "undefined" && state) {
      for (var k in DEFAULTS) {
        if (typeof state[k] === "undefined") state[k] = DEFAULTS[k];
      }
      return state;
    }
    if (!global.__teamState) global.__teamState = Object.assign({}, DEFAULTS);
    return global.__teamState;
  }

  function teamUuid() {
    try {
      if (typeof crypto !== "undefined" && crypto.randomUUID) return crypto.randomUUID();
    } catch (_) { /* ignore */ }
    return "team-" + Date.now() + "-" + Math.random().toString(16).slice(2);
  }

  /* 幂等槽位：同一次操作复用同一 UUID，成功 2xx 后立即清除。 */
  function teamOnceKey(slot) {
    try {
      if (typeof sessionStorage !== "undefined") {
        var existing = sessionStorage.getItem(slot);
        if (!existing) { existing = teamUuid(); sessionStorage.setItem(slot, existing); }
        return existing;
      }
    } catch (_) { /* ignore */ }
    if (!global.__teamKeys) global.__teamKeys = {};
    if (!global.__teamKeys[slot]) global.__teamKeys[slot] = teamUuid();
    return global.__teamKeys[slot];
  }

  function clearOnceKey(slot) {
    try {
      if (typeof sessionStorage !== "undefined") sessionStorage.removeItem(slot);
    } catch (_) { /* ignore */ }
    if (global.__teamKeys) delete global.__teamKeys[slot];
  }

  /* 统一在途回包门闩：epoch 变化（登出/切项目/重登）或身份丢失或项目漂移即视为过期。 */
  function teamStale(epoch, pid) {
    var s = st();
    return epoch !== teamEpoch || !s.actor || s.projectId !== pid;
  }

  function resetTeamInbox() {
    teamEpoch += 1;
    teamSending = false;
    var s = st();
    s.teamChannelId = "";
    s.teamChannels = [];
    s.teamMessages = [];
    s.teamNotifyAfterSeq = 0;
    s.teamLiveBugs = [];
    s.teamMentions = [];
    s.teamReferences = [];
    s.teamPendingAttachments = [];
    s.notifications = [];
    s.todoItems = [];
    s.todoOffset = 0;
    s.todoHasMore = false;
    s.todoSelectedId = "";
    s.todoSelected = null;
    s.todoCounts = {};
    s.todoTimeoutAutoApprove = false;
    s.governancePendingTotal = 0;
    s.__inboxBugTodo = null;
    s.__pinnedBugCaseId = "";
    redrawEmptyTeamInbox();
  }

  /* resetTeamInbox 清空后立即重绘空态：频道/消息/通知/活 Bug/待办/详情全空，红点与铃铛归 0 并隐藏。 */
  function redrawEmptyTeamInbox() {
    try {
      renderTeamChannels([]);
      renderTeamMessages([]);
      renderNotificationPanel();
      renderBugLiveCards([]);
      renderInboxQueue([], {}, true, false);
      renderInboxDetail(null);
      var navBadge = $("nav-inbox-badge");
      if (navBadge) { navBadge.textContent = "0"; if (typeof setVisible === "function") setVisible(navBadge, false); }
      var badge = $("inbox-badge");
      if (badge) badge.textContent = "0";
      var noteBadge = $("team-notification-badge");
      if (noteBadge) { noteBadge.textContent = "0"; if (typeof setVisible === "function") setVisible(noteBadge, false); }
      var bar = $("team-live-bug-count");
      if (bar) bar.textContent = "0";
      if (typeof setPendingBellCount === "function") setPendingBellCount(0);
    } catch (_) { /* DOM 不存在时忽略 */ }
  }

  function hideIf(id, hide) {
    if (typeof setVisible === "function") setVisible(typeof $ === "function" ? $(id) : null, !hide);
  }

  /* ============================ 团队群聊 ============================ */
  async function loadTeamView() {
    var s = st();
    if (!s.projectId || s.restrictedTester) return;
    var epoch = teamEpoch;
    var pid = s.projectId;
    await loadTeamChannels();
    if (teamStale(epoch, pid)) return;
    await pullTeamNotifications();
    if (teamStale(epoch, pid)) return;
    await loadBugLiveCards();
  }

  async function loadTeamChannels() {
    var s = st();
    if (!s.projectId) return;
    var projectId = s.projectId;
    var epoch = teamEpoch;
    var result;
    try {
      result = await api("/api/v1/projects/" + projectId + "/team-channels");
    } catch (error) {
      if (teamStale(epoch, projectId)) return;
      renderTeamChannels([]);
      return;
    }
    if (teamStale(epoch, projectId)) return;
    var channels = (result && (result.channels || result.items)) || [];
    s.teamChannels = channels;
    renderTeamChannels(channels);
    if (!s.teamChannelId && channels.length) {
      await selectTeamChannel(channels[0].channel_id);
    }
  }

  function renderTeamChannels(channels) {
    var root = $("team-channel-list");
    if (!root) return;
    clear(root);
    var s = st();
    var epoch = teamEpoch;
    var pid = s.projectId;
    var list = Array.isArray(channels) ? channels : [];
    list.forEach(function (ch) {
      var btn = node("button", "team-channel-item", ch.display_name || ch.channel_key || ch.channel_id);
      btn.type = "button";
      btn.setAttribute("data-testid", "team-channel-item");
      btn.setAttribute("data-channel-id", ch.channel_id || "");
      btn.classList.toggle("active", ch.channel_id === st().teamChannelId);
      btn.addEventListener("click", function () {
        if (epoch !== teamEpoch || st().projectId !== pid) return;
        selectTeamChannel(ch.channel_id).catch(showError);
      });
      root.appendChild(btn);
    });
    hideIf("team-channels-empty", list.length > 0);
  }

  async function selectTeamChannel(channelId) {
    var s = st();
    if (!channelId) return;
    s.teamChannelId = channelId;
    renderTeamChannels(s.teamChannels || []);
    var pid = s.projectId;
    var epoch = teamEpoch;
    var result;
    try {
      result = await api("/api/v1/team-channels/" + channelId + "/messages?after_seq=0");
    } catch (error) {
      if (teamStale(epoch, pid)) return;
      renderTeamMessages([]);
      return;
    }
    if (teamStale(epoch, pid) || s.teamChannelId !== channelId) return;
    var messages = (result && result.messages) || [];
    s.teamMessages = messages;
    renderTeamMessages(messages);
    var maxSeq = messages.reduce(function (m, item) { return Math.max(m, Number(item.seq_id) || 0); }, 0);
    if (maxSeq > 0) await advanceTeamReadCursor(channelId, maxSeq);
  }

  function speakerLabel(kind) {
    if (kind === "cabinet" || kind === "ai" || kind === "agent") return "内阁";
    return "成员";
  }

  function renderTeamMessages(messages) {
    var root = $("team-message-list") || $("chan-log");
    if (!root) return;
    clear(root);
    var list = Array.isArray(messages) ? messages : [];
    list.forEach(function (msg) {
      var row = node("div", "team-message-item");
      row.setAttribute("data-testid", "team-message-item");
      row.setAttribute("data-seq-id", String(msg.seq_id || ""));
      row.appendChild(node("span", "msg-kind", speakerLabel(msg.speaker_kind)));
      row.appendChild(node("span", "msg-sender", msg.sender_actor_id || ""));
      row.appendChild(node("span", "msg-body", msg.body || msg.payload_ref || ""));
      var quote = node("button", "link", "引用");
      quote.type = "button";
      quote.addEventListener("click", function () { quoteTeamMessage(msg.event_id); });
      row.appendChild(quote);
      root.appendChild(row);
    });
    hideIf("team-messages-empty", list.length > 0);
  }

  function quoteTeamMessage(eventId) {
    if (!eventId) return;
    var s = st();
    s.teamReferences = (s.teamReferences || []).filter(function (id) { return id !== eventId; });
    s.teamReferences.push(eventId);
    var input = $("chan-input");
    if (input && typeof input.focus === "function") input.focus();
  }

  function pickTeamMention() {
    var input = $("chan-input");
    if (input) {
      input.value = String(input.value || "") + "@";
      if (typeof input.focus === "function") input.focus();
    }
  }

  function pickTeamAttachment() {
    var hint = $("team-attachment-hint");
    if (hint) {
      hint.hidden = false;
      hint.textContent = "附件走真实 memory-artifacts 上传；当前无可用附件时不会伪造 ID。";
    }
  }

  async function sendTeamMessage() {
    var s = st();
    if (teamSending) return false;
    var input = $("chan-input");
    var body = input ? String(input.value || "").trim() : "";
    if (!body) return false;
    if (!s.teamChannelId) { showError({ code: "missing_channel", message: "请先选择频道再发送。" }); return false; }
    teamSending = true;
    var channelId = s.teamChannelId;
    var pid = s.projectId;
    var epoch = teamEpoch;
    var slot = "team-send-" + channelId;
    try {
      await api("/api/v1/team-channels/" + channelId + "/messages", {
        method: "POST",
        headers: { "Idempotency-Key": teamOnceKey(slot) },
        body: JSON.stringify({
          body: body,
          reference_event_ids: (s.teamReferences || []).slice(0, 20),
          mention_actor_ids: (s.teamMentions || []).slice(0, 20),
          attachment_artifact_ids: (s.teamPendingAttachments || []).slice(0, 10),
          task_id: null
        })
      });
    } catch (error) {
      if (!teamStale(epoch, pid)) showError(error);
      return false;
    } finally {
      teamSending = false;
    }
    clearOnceKey(slot);
    if (teamStale(epoch, pid)) return false;
    s.teamMentions = [];
    s.teamReferences = [];
    s.teamPendingAttachments = [];
    if (input) input.value = "";
    await selectTeamChannel(channelId);
    return true;
  }

  async function createTeamChannel() {
    var s = st();
    if (!s.projectId) return false;
    var keyInput = $("team-new-channel-key");
    var nameInput = $("team-new-channel-name");
    var channelKey = keyInput ? String(keyInput.value || "").trim() : "";
    var displayName = nameInput ? String(nameInput.value || "").trim() : "";
    if (!/^[a-z0-9][a-z0-9._-]{1,63}$/.test(channelKey)) {
      showError({ code: "invalid_channel_key", message: "频道标识需 2-64 位小写字母/数字/._-，且以字母或数字开头。" });
      return false;
    }
    if (!displayName) { showError({ code: "invalid_channel_name", message: "请填写频道名称。" }); return false; }
    var pid = s.projectId;
    var epoch = teamEpoch;
    var slot = "team-new-channel-" + channelKey;
    try {
      await api("/api/v1/projects/" + pid + "/team-channels", {
        method: "POST",
        headers: { "Idempotency-Key": teamOnceKey(slot) },
        body: JSON.stringify({ channel_key: channelKey, display_name: displayName })
      });
    } catch (error) {
      if (!teamStale(epoch, pid)) showError(error);
      return false;
    }
    clearOnceKey(slot);
    if (teamStale(epoch, pid)) return false;
    if (keyInput) keyInput.value = "";
    if (nameInput) nameInput.value = "";
    await loadTeamChannels();
    return true;
  }

  async function advanceTeamReadCursor(channelId, lastReadSeq) {
    var s = st();
    if (!s.projectId || !channelId) return;
    var slot = "team-read-cursor-" + channelId;
    try {
      await api("/api/v1/projects/" + s.projectId + "/team-channels/" + channelId + "/read-cursor", {
        method: "POST",
        headers: { "Idempotency-Key": teamOnceKey(slot) },
        body: JSON.stringify({ last_read_seq: Math.max(0, Number(lastReadSeq) || 0), expected_version: null })
      });
      clearOnceKey(slot);
    } catch (_) { /* 已读水线失败不阻塞消息展示 */ }
  }

  async function viewRouterEvent(eventId) {
    if (!eventId) return null;
    var s = st();
    var query = s.projectId ? ("?project_id=" + encodeURIComponent(s.projectId)) : "";
    return api("/api/v1/router/inbox/" + encodeURIComponent(eventId) + query);
  }

  /* ============================ 通知增量与已读水线 ============================ */
  async function pullTeamNotifications() {
    var s = st();
    if (!s.projectId) return;
    var projectId = s.projectId;
    var epoch = teamEpoch;
    var after = Number(s.teamNotifyAfterSeq || 0);
    var result;
    try {
      result = await api("/api/v1/projects/" + projectId + "/notifications?after_seq=" + after + "&limit=50");
    } catch (error) {
      if (teamStale(epoch, projectId)) return;
      renderNotificationPanel();
      return;
    }
    if (teamStale(epoch, projectId)) return;
    var notes = (result && (result.notifications || result.items)) || [];
    mergeNotifications(notes);
    var maxSeq = notes.reduce(function (m, n) { return Math.max(m, Number(n.seq_id) || 0); }, after);
    s.teamNotifyAfterSeq = maxSeq;
    renderNotificationPanel();
    if (typeof aggregatePendingBell === "function") aggregatePendingBell();
  }

  /* 按 notification_id 合并去重并重算未读（增量补拉不产生重复条目）。 */
  function mergeNotifications(notes) {
    var s = st();
    var byId = {};
    (s.notifications || []).forEach(function (n) { if (n && n.notification_id) byId[n.notification_id] = n; });
    (notes || []).forEach(function (n) { if (n && n.notification_id) byId[n.notification_id] = n; });
    var list = Object.keys(byId).map(function (k) { return byId[k]; });
    list.forEach(function (n) {
      var lastRead = Number(n.last_read_seq || 0);
      n.is_unread = (n.status === "pending" || n.status === "delivered") && (Number(n.seq_id) || 0) > lastRead;
    });
    list.sort(function (a, b) { return (Number(a.seq_id) || 0) - (Number(b.seq_id) || 0); });
    s.notifications = list;
  }

  function unreadNotifications() {
    var s = st();
    return (s.notifications || []).filter(function (n) { return n && n.is_unread; });
  }

  function renderNotificationPanel() {
    var s = st();
    var unread = unreadNotifications().length;
    var badge = $("team-notification-badge");
    if (badge) {
      badge.textContent = String(unread);
      if (typeof setVisible === "function") setVisible(badge, unread > 0);
    }
    var panel = $("team-notification-panel");
    if (!panel) return;
    clear(panel);
    var epoch = teamEpoch;
    var pid = s.projectId;
    var all = s.notifications || [];
    all.forEach(function (n) {
      var row = node("div", "team-notification-item");
      row.setAttribute("data-testid", "team-notification-item");
      row.appendChild(node("span", "note-kind", n.notification_kind || "通知"));
      row.appendChild(node("span", "note-title", n.event_id || n.notification_id || ""));
      if (n.is_unread) {
        var readBtn = node("button", "link", "标记已读");
        readBtn.type = "button";
        readBtn.addEventListener("click", function () {
          if (epoch !== teamEpoch || st().projectId !== pid) return;
          readTeamNotification(n).catch(showError);
        });
        row.appendChild(readBtn);
      }
      var dismissBtn = node("button", "link", "忽略");
      dismissBtn.type = "button";
      dismissBtn.addEventListener("click", function () {
        if (epoch !== teamEpoch || st().projectId !== pid) return;
        dismissTeamNotification(n).catch(showError);
      });
      row.appendChild(dismissBtn);
      panel.appendChild(row);
    });
    hideIf("team-notifications-empty", all.length > 0);
  }

  async function readTeamNotification(note) {
    if (!note || !note.notification_id) return false;
    var s = st();
    var pid = s.projectId;
    var epoch = teamEpoch;
    var slot = "pending-notify-read-" + note.notification_id;
    try {
      await api("/api/v1/notifications/" + note.notification_id + "/read", {
        method: "POST",
        headers: { "Idempotency-Key": teamOnceKey(slot) },
        body: JSON.stringify({ expected_version: Number(note.version) || 1 })
      });
    } catch (error) {
      if (!teamStale(epoch, pid)) showError(error);
      return false;
    }
    clearOnceKey(slot);
    if (teamStale(epoch, pid)) return false;
    note.is_unread = false;
    note.status = "read";
    renderNotificationPanel();
    if (typeof aggregatePendingBell === "function") aggregatePendingBell();
    return true;
  }

  async function dismissTeamNotification(note) {
    if (!note || !note.notification_id) return false;
    var s = st();
    var pid = s.projectId;
    var epoch = teamEpoch;
    var slot = "pending-notify-dismiss-" + note.notification_id;
    try {
      await api("/api/v1/notifications/" + note.notification_id + "/dismiss", {
        method: "POST",
        headers: { "Idempotency-Key": teamOnceKey(slot) },
        body: JSON.stringify({ expected_version: Number(note.version) || 1 })
      });
    } catch (error) {
      if (!teamStale(epoch, pid)) showError(error);
      return false;
    }
    clearOnceKey(slot);
    if (teamStale(epoch, pid)) return false;
    s.notifications = (s.notifications || []).filter(function (n) {
      return n.notification_id !== note.notification_id;
    });
    renderNotificationPanel();
    if (typeof aggregatePendingBell === "function") aggregatePendingBell();
    return true;
  }

  /* ============================ 本群活跃 Bug 卡 ============================ */
  async function loadBugLiveCards() {
    var s = st();
    if (!s.projectId) return;
    var projectId = s.projectId;
    var epoch = teamEpoch;
    var items = [];
    try {
      var result = await api("/api/v1/projects/" + projectId + "/bug-center?offset=0&limit=50");
      items = (result && (result.items || result.bug_cases || result.cases)) || [];
    } catch (_) { items = []; }
    if (teamStale(epoch, projectId)) return;
    var active = items.filter(function (it) {
      return it && ["fixing", "retesting", "reopened", "reported"].indexOf(String(it.status)) >= 0;
    });
    s.teamLiveBugs = active;
    renderBugLiveCards(active);
  }

  /* 同一模块的重复上报并入同一根问题，保留来源计数（去重）。 */
  function dedupeBugGroups(cases) {
    var groups = {};
    (cases || []).forEach(function (it) {
      var keyPart = it.module_key || it.case_id || it.id || "unknown";
      if (!groups[keyPart]) {
        groups[keyPart] = {
          key: String(keyPart),
          caseId: it.case_id || it.id || "",
          title: it.title || it.module_key || "未命名问题",
          status: it.status || "fixing",
          targetEnv: it.target_env || "staging",
          sources: 0
        };
      }
      groups[keyPart].sources += 1;
    });
    return Object.keys(groups).map(function (k) { return groups[k]; });
  }

  var BUG_STATUS_TEXT = { reported: "待排查", fixing: "修复中", retesting: "待复测", reopened: "已重开", awaiting_acceptance: "待验收", closed: "已结案" };
  function bugStatusText(status) { return BUG_STATUS_TEXT[status] || "处理中"; }

  var BUG_STEPS = ["立案", "研发", "验证", "验收", "结案"];
  function bugStepIndex(status) {
    var map = { reported: 1, fixing: 2, retesting: 3, reopened: 2, awaiting_acceptance: 4, closed: 5 };
    return map[status] || 1;
  }

  function renderBugProgress(status) {
    var wrap = node("div", "bug-live-steps");
    var reach = bugStepIndex(status);
    BUG_STEPS.forEach(function (label, idx) {
      var step = node("span", "bug-live-step", label);
      if (idx < reach) step.classList.add("done");
      else if (idx === reach) step.classList.add("doing");
      wrap.appendChild(step);
    });
    return wrap;
  }

  function renderBugLiveCards(cases) {
    var s = st();
    var bar = $("team-live-bug-count");
    if (bar) bar.textContent = String((cases || []).length);
    var root = $("team-live-bugs");
    if (!root) return;
    clear(root);
    var epoch = teamEpoch;
    var pid = s.projectId;
    var groups = dedupeBugGroups(cases);
    groups.forEach(function (group) {
      var card = node("div", "bug-live-card");
      card.setAttribute("data-testid", "bug-live-card");
      card.setAttribute("data-bug-key", group.key);
      card.appendChild(node("p", "bug-live-plain", group.title + " · " + bugStatusText(group.status)));
      card.appendChild(renderBugProgress(group.status));
      card.appendChild(node("span", "bug-live-sources", "来源 " + group.sources + " 处"));
      var btn = node("button", "btn ghost", "报为 Bug");
      btn.type = "button";
      btn.setAttribute("data-testid", "report-live-bug");
      btn.addEventListener("click", function () {
        if (epoch !== teamEpoch || st().projectId !== pid) return;
        reportLiveBug(group).catch(showError);
      });
      card.appendChild(btn);
      root.appendChild(card);
    });
    hideIf("team-live-bugs-empty", groups.length > 0);
  }

  /* 一键报为 Bug：先按 BugReportCreate 契约（module_key>=2 / symptom>=8 / target_env>=1）前置校验，
   * 不满足直接 showError 且不发请求，绝不触发 422。 */
  async function reportLiveBug(group) {
    var s = st();
    if (!s.projectId) { showError({ code: "missing_project", message: "请先选择项目。" }); return false; }
    var moduleKey = String(group.module_key || group.moduleKey || group.key || "").trim();
    var symptom = String(group.title || "").trim();
    var targetEnv = String(group.targetEnv || group.target_env || "staging").trim();
    if (moduleKey.length < 2 || symptom.length < 8 || targetEnv.length < 1) {
      showError({ code: "invalid_bug_report", message: "报为 Bug 需模块标识≥2 字、问题描述≥8 字、目标环境非空。" });
      return false;
    }
    var pid = s.projectId;
    var epoch = teamEpoch;
    var slot = "team-report-bug-" + group.key;
    try {
      await api("/api/v1/projects/" + pid + "/bug-reports", {
        method: "POST",
        headers: { "Idempotency-Key": teamOnceKey(slot) },
        body: JSON.stringify({ module_key: moduleKey, symptom: symptom, target_env: targetEnv })
      });
    } catch (error) {
      if (!teamStale(epoch, pid)) showError(error);
      return false;
    }
    clearOnceKey(slot);
    if (teamStale(epoch, pid)) return false;
    await loadBugLiveCards();
    return true;
  }

  /* ============================ 待我处理 ============================ */
  var TODO_KIND_LABEL = {
    acceptance: "验收确认",
    merge_approval: "合并审批",
    release_approval: "发布审批",
    bug_retest: "Bug 复测",
    anomaly: "异常处理"
  };

  function inboxKindLabel(kind) { return TODO_KIND_LABEL[kind] || "待处理"; }

  function inboxImpact(kind) {
    var map = {
      acceptance: "影响：任务能否算完成",
      merge_approval: "影响：代码能否合入",
      release_approval: "影响：能否发布上线",
      bug_retest: "影响：问题能否结案",
      anomaly: "影响：异常能否恢复"
    };
    return map[kind] || "影响：待确认";
  }

  async function loadInboxView() {
    var s = st();
    if (s.restrictedTester || !s.projectId) return;
    var projectId = s.projectId;
    var epoch = teamEpoch;
    s.todoOffset = 0;
    s.todoItems = [];
    var result;
    try {
      result = await api("/api/v1/projects/" + projectId + "/todo-center?offset=0&limit=20");
    } catch (error) {
      if (teamStale(epoch, projectId)) return;
      renderInboxQueue([], {}, true);
      return;
    }
    if (teamStale(epoch, projectId)) return;
    var items = (result && result.items) || [];
    var total = Number((result && result.total != null) ? result.total : items.length);
    s.todoItems = items;
    s.todoOffset = items.length;
    s.todoHasMore = items.length < total;
    s.todoCounts = Object.assign({}, (result && result.counts) || {}, { total: total });
    s.todoTimeoutAutoApprove = Boolean(result && result.timeout_auto_approve === true);
    s.governancePendingTotal = total;
    renderInboxQueue(s.todoItems, s.todoCounts, s.todoTimeoutAutoApprove, s.todoHasMore);
    if (typeof aggregatePendingBell === "function") aggregatePendingBell();
    else if (typeof setPendingBellCount === "function") setPendingBellCount(total);
  }

  async function loadMoreInbox() {
    var s = st();
    if (!s.projectId || !s.todoHasMore) return;
    var projectId = s.projectId;
    var epoch = teamEpoch;
    var offset = Number(s.todoOffset || 0);
    var result;
    try {
      result = await api("/api/v1/projects/" + projectId + "/todo-center?offset=" + offset + "&limit=20");
    } catch (error) {
      if (teamStale(epoch, projectId)) return;
      showError(error);
      return;
    }
    if (teamStale(epoch, projectId)) return;
    var items = (result && result.items) || [];
    var total = Number((result && result.total != null) ? result.total : (offset + items.length));
    s.todoItems = (s.todoItems || []).concat(items);
    s.todoOffset = offset + items.length;
    s.todoHasMore = s.todoOffset < total;
    renderInboxQueue(s.todoItems, s.todoCounts, s.todoTimeoutAutoApprove, s.todoHasMore);
  }

  function renderInboxQueue(items, counts, noAutoApprove, hasMore) {
    var s = st();
    var list = Array.isArray(items) ? items : [];
    var epoch = teamEpoch;
    var pid = s.projectId;
    var root = $("inbox-todo-list");
    if (root) {
      clear(root);
      list.forEach(function (item) {
        var row = node("button", "inbox-todo-item");
        row.type = "button";
        row.setAttribute("data-testid", "inbox-todo-item");
        row.setAttribute("data-todo-id", item.todo_id || "");
        row.classList.toggle("active", item.todo_id === s.todoSelectedId);
        row.appendChild(node("span", "todo-kind", inboxKindLabel(item.kind)));
        row.appendChild(node("span", "todo-title", item.title || item.object_id || ""));
        if (item.is_overdue) row.appendChild(node("span", "todo-overdue", "已超期提示"));
        row.addEventListener("click", function () {
          if (epoch !== teamEpoch || st().projectId !== pid) return;
          selectInboxItem(item.todo_id);
        });
        root.appendChild(row);
      });
    }
    var badgeValue = String(Number((counts && counts.total) || list.length) || list.length);
    var badge = $("inbox-badge");
    if (badge) badge.textContent = badgeValue;
    var navBadge = $("nav-inbox-badge");
    if (navBadge) {
      navBadge.textContent = badgeValue;
      if (typeof setVisible === "function") setVisible(navBadge, Number(badgeValue) > 0);
    }
    hideIf("inbox-empty", list.length > 0);
    var more = $("inbox-load-more");
    if (more) { more.hidden = !hasMore; }
    if (!s.todoSelectedId && list.length) selectInboxItem(list[0].todo_id);
    else renderInboxDetail();
  }

  function selectInboxItem(todoId) {
    var s = st();
    s.todoSelectedId = todoId || "";
    var item = (s.todoItems || []).filter(function (it) { return it.todo_id === todoId; })[0] || null;
    s.todoSelected = item;
    try {
      var rows = document.querySelectorAll("[data-todo-id]");
      rows.forEach(function (row) {
        row.classList.toggle("active", row.getAttribute("data-todo-id") === todoId);
      });
    } catch (_) { /* ignore */ }
    renderInboxDetail(item);
  }

  function renderInboxDetail(item) {
    var s = st();
    var entry = item || s.todoSelected || null;
    var title = $("inbox-title");
    var pill = $("inbox-pill");
    var desc = $("inbox-desc");
    if (!entry) {
      if (title) title.textContent = "待我处理";
      if (pill) pill.textContent = "请选择一项";
      if (desc) desc.textContent = "从左侧选择一条待办，查看详情与可执行操作。";
      return;
    }
    if (title) title.textContent = entry.title || entry.object_id || "待办";
    if (pill) pill.textContent = inboxKindLabel(entry.kind);
    var parts = [inboxImpact(entry.kind)];
    if (entry.deadline) parts.push("截止 " + entry.deadline);
    parts.push("超时不会自动批准");
    if (desc) desc.textContent = parts.join(" · ");
  }

  /* 处理：按类别导航到真实业务页；"去处理"在拿到后端 2xx 前不删除待办、不归零计数，
   * 仅跳转对应业务页并保留该项（真实完成后由 markInboxCompleted 移除）。
   * "稍后处理"只更新诚实提示，绝不删除条目或减少计数/铃铛。
   * 一律在 await 前后用 teamStale 捕获 epoch/projectId：过期绝不 openDrawer / setActiveBugCase / 写 state.view。 */
  async function handleInboxAction(action) {
    var s = st();
    var entry = s.todoSelected;
    if (!entry) return "none";
    if (action === "later") {
      var desc = $("inbox-desc");
      if (desc) desc.textContent = "已保留在待我处理中，未提交状态变更，稍后可继续处理。";
      return "deferred";
    }
    var kind = entry.kind;
    var epoch = teamEpoch;
    var projectId = s.projectId;

    if (kind === "acceptance" || kind === "merge_approval" || kind === "release_approval") {
      var task = { id: entry.task_id || "", title: entry.title || "任务详情" };
      if (typeof resolveOutcomeAcceptanceContext === "function") {
        try {
          task = await resolveOutcomeAcceptanceContext({ task_id: entry.task_id, delivery_id: entry.delivery_id });
        } catch (_) { task = { id: entry.task_id || "", title: entry.title || "任务详情" }; }
      }
      if (teamStale(epoch, projectId)) return "stale";
      if (!task || !task.id) task = { id: entry.task_id || "", title: entry.title || "任务详情" };
      task.title = task.title || entry.title || "任务详情";
      /* P2-1：取证后按完整权威证据校验；缺 attempt_id / commands 等绝不开抽屉，直接缺证据错误并保留待办。 */
      var bp = (typeof buildAcceptancePayload === "function") ? buildAcceptancePayload : global.buildAcceptancePayload;
      var payload = (typeof bp === "function") ? bp(task, true) : null;
      if (!payload) {
        if (typeof showError === "function") {
          showError({ code: "missing_evidence", message: "缺少验收证据（attempt_id / base_sha / head_sha / branch_name / commands），请先取证再验收" });
        }
        return "missing_evidence";
      }
      task.__inboxTodoId = entry.todo_id;
      if (typeof switchView === "function") switchView("tasks");
      if (typeof openDrawer === "function") openDrawer(task);
      return "routed";
    }

    if (kind === "bug_retest") {
      var caseId = entry.case_id || entry.object_id || "";
      var caseDetail = null;
      if (caseId && typeof api === "function") {
        try {
          caseDetail = await api("/api/v1/bug-cases/" + caseId + "/detail");
        } catch (_) { caseDetail = null; }
      }
      if (teamStale(epoch, projectId)) return "stale";
      if (!caseDetail) {
        if (typeof showError === "function") {
          showError({ code: "missing_bug_case", message: "无法读取该 Bug 案子详情，请稍后重试。" });
        }
        return "missing_case";
      }
      var c = caseDetail.case || caseDetail || {};
      var realCaseId = c.case_id || c.id || caseId;
      var retests = Array.isArray(caseDetail.retests) ? caseDetail.retests : [];
      var latestRetest = retests.length ? retests[retests.length - 1] : {};
      if (typeof state !== "undefined") {
        state.__inboxBugTodo = { todoId: entry.todo_id, caseId: realCaseId };
        state.__pinnedBugCaseId = realCaseId;
      }
      if (typeof setActiveBugCase === "function") {
        setActiveBugCase({
          case_id: realCaseId,
          title: c.title || entry.title,
          status: c.status,
          version: c.version,
          retest_id: (latestRetest && (latestRetest.retest_id || latestRetest.id)) || entry.retest_id
        });
      }
      if (typeof switchView === "function") switchView("tasks");
      return "routed";
    }

    /* 其它类别（anomaly 等）仅导航到业务页；真实完成前不删除待办。 */
    if (typeof switchView === "function") switchView("tasks");
    return "routed";
  }

  /* 真实完成后由业务页回调：移除该项并把 counts.total 递减（Math.max(0, total-1)），
   * 绝不用当前页 s.todoItems.length 覆盖分页总数。 */
  function markInboxCompleted(doneId) {
    var s = st();
    if (!doneId) return false;
    var before = (s.todoItems || []).length;
    s.todoItems = (s.todoItems || []).filter(function (it) { return it.todo_id !== doneId; });
    var removed = before - s.todoItems.length;
    if (removed > 0) {
      var total = Number((s.todoCounts && s.todoCounts.total) || 0) || before;
      s.todoCounts = Object.assign({}, s.todoCounts || {}, { total: Math.max(0, total - removed) });
      s.todoOffset = Math.max(0, Number(s.todoOffset || 0) - removed);
    }
    if (s.todoSelectedId === doneId) { s.todoSelectedId = ""; s.todoSelected = null; }
    renderInboxQueue(s.todoItems, s.todoCounts, s.todoTimeoutAutoApprove, s.todoHasMore);
    var newTotal = Number((s.todoCounts && s.todoCounts.total) || 0);
    s.governancePendingTotal = newTotal;
    if (typeof aggregatePendingBell === "function") aggregatePendingBell();
    else if (typeof setPendingBellCount === "function") setPendingBellCount(newTotal);
    return removed > 0;
  }

  /* ============================ 事件绑定 ============================ */
  function bindTeamInbox() {
    if (bindTeamInbox.__bound) return;
    bindTeamInbox.__bound = true;
    var on = function (id, ev, fn) {
      var el = typeof $ === "function" ? $(id) : null;
      if (el) el.addEventListener(ev, fn);
    };
    on("team-new-channel", "click", function () { createTeamChannel().catch(showError); });
    on("team-mention-picker", "click", function () { pickTeamMention(); });
    on("team-attachment-picker", "click", function () { pickTeamAttachment(); });
    on("chan-form", "submit", function (e) { if (e && e.preventDefault) e.preventDefault(); sendTeamMessage().catch(showError); });
    on("inbox-load-more", "click", function () { loadMoreInbox().catch(showError); });
  }

  var api_ = {
    loadTeamView: loadTeamView,
    loadTeamChannels: loadTeamChannels,
    renderTeamChannels: renderTeamChannels,
    selectTeamChannel: selectTeamChannel,
    renderTeamMessages: renderTeamMessages,
    sendTeamMessage: sendTeamMessage,
    createTeamChannel: createTeamChannel,
    advanceTeamReadCursor: advanceTeamReadCursor,
    viewRouterEvent: viewRouterEvent,
    pullTeamNotifications: pullTeamNotifications,
    mergeNotifications: mergeNotifications,
    renderNotificationPanel: renderNotificationPanel,
    readTeamNotification: readTeamNotification,
    dismissTeamNotification: dismissTeamNotification,
    unreadNotifications: unreadNotifications,
    loadBugLiveCards: loadBugLiveCards,
    renderBugLiveCards: renderBugLiveCards,
    dedupeBugGroups: dedupeBugGroups,
    reportLiveBug: reportLiveBug,
    loadInboxView: loadInboxView,
    loadMoreInbox: loadMoreInbox,
    renderInboxQueue: renderInboxQueue,
    selectInboxItem: selectInboxItem,
    handleInboxAction: handleInboxAction,
    markInboxCompleted: markInboxCompleted,
    resetTeamInbox: resetTeamInbox,
    getTeamEpoch: function () { return teamEpoch; },
    teamStale: teamStale,
    bindTeamInbox: bindTeamInbox
  };

  for (var name in api_) { if (Object.prototype.hasOwnProperty.call(api_, name)) global[name] = api_[name]; }
  global.ImperialTeamInbox = api_;
})(typeof globalThis !== "undefined" ? globalThis : this);
