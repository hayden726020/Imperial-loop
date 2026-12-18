'use strict';
/*
 * Imperial Harness · 任务与交付 4 Tab 编排层（tasks_center.js）
 * 只负责视图编排：Tab 切换、下拉筛选联动、待验收面板与流转图下钻；
 * 数据加载、权威快照门闩与写请求全部复用 app.js 的任务中台契约，绝不重复实现。
 */
(function () {
  var TABS = ["all", "accept", "bug", "delivery"];
  var FILTER_IDS = ["task-filter-member", "task-filter-status", "task-filter-priority"];

  function byId(id) {
    return document.getElementById(id);
  }

  function setVisible(el, show) {
    if (!el) return;
    el.hidden = !show;
    if (el.classList && typeof el.classList.toggle === "function") {
      el.classList.toggle("hidden", !show);
    }
  }

  function tasksState() {
    var center = typeof globalThis !== "undefined" ? globalThis.IHTasksCenter : null;
    return center && center.state ? center.state : null;
  }

  function activateTab(tab) {
    var target = TABS.indexOf(tab) >= 0 ? tab : "all";
    document.querySelectorAll("[data-tasks-tab]").forEach(function (btn) {
      var active = btn.getAttribute("data-tasks-tab") === target;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll("[data-tasks-pane]").forEach(function (pane) {
      setVisible(pane, pane.getAttribute("data-tasks-pane") === target);
    });
    loadForTab(target);
    return target;
  }

  function loadForTab(tab) {
    if (tab === "accept") {
      refreshAcceptancePane();
    }
    if ((tab === "all" || tab === "accept") && typeof globalThis.loadTaskBoard === "function") {
      globalThis.loadTaskBoard().catch(function () { /* 状态由任务中台横幅呈现 */ });
    } else if (tab === "bug" && typeof globalThis.loadBugCenter === "function") {
      globalThis.loadBugCenter().catch(function () { /* 空态由 Bug 中心展示 */ });
    } else if (tab === "delivery") {
      if (typeof globalThis.loadOutcomes === "function") {
        globalThis.loadOutcomes().catch(function () { /* 空态由成果列表展示 */ });
      } else if (typeof globalThis.IHTasksCenter !== "undefined"
          && typeof globalThis.IHTasksCenter.loadOutcomes === "function") {
        globalThis.IHTasksCenter.loadOutcomes().catch(function () { /* 空态由成果列表展示 */ });
      } else if (typeof globalThis.loadTasks === "function") {
        globalThis.loadTasks().catch(function () { /* 空态由成果列表展示 */ });
      }
    }
  }

  function refreshAcceptancePane() {
    var pane = byId("acceptance-pane");
    var empty = byId("acceptance-empty");
    if (!pane) return [];
    while (pane.firstChild) pane.removeChild(pane.firstChild);
    var state = tasksState();
    var center = typeof globalThis !== "undefined" ? globalThis.IHTasksCenter : null;
    var token = center && typeof center.renderContextToken === "function" ? center.renderContextToken() : null;
    var rows = ((state && state.boardTasks) || []).filter(function (task) {
      if (!task) return false;
      var status = task.lifecycle_status || "";
      return status === "awaiting_acceptance" || status === "test_passed";
    });
    rows.forEach(function (task) {
      var card = document.createElement("button");
      card.type = "button";
      card.className = "task-card";
      card.setAttribute("data-task-id", task.task_id || task.id || "");
      card.setAttribute("data-revision-no", String(task.current_revision_no || 0));
      card.setAttribute("data-status", task.lifecycle_status || "");
      card.textContent = task.title || task.task_id || "待验收任务";
      var select = function () {
        if (typeof globalThis.selectTask === "function") {
          globalThis.selectTask(task.task_id || task.id).catch(function () { /* 错误条统一呈现 */ });
        }
      };
      card.addEventListener("click", center && typeof center.guardByRenderContext === "function"
        ? center.guardByRenderContext(token, select) : select);
      pane.appendChild(card);
    });
    setVisible(empty, rows.length === 0);
    return rows;
  }

  function openTaskDrawer(task) {
    if (!task) return;
    if (typeof globalThis.openDrawer === "function") {
      try { globalThis.openDrawer(task); } catch (_) { /* 抽屉不可用时仅加载图 */ }
    }
    if (typeof globalThis.loadTaskGraph === "function") {
      globalThis.loadTaskGraph(task.id || task.task_id).catch(function () { /* 图空态由面板呈现 */ });
    }
    if (typeof globalThis.setDrawerTab === "function") {
      try { globalThis.setDrawerTab("trace"); } catch (_) { /* ignore */ }
    }
  }

  function bindTasksCenter() {
    document.querySelectorAll("[data-tasks-tab]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        activateTab(btn.getAttribute("data-tasks-tab"));
      });
    });
    FILTER_IDS.forEach(function (id) {
      var el = byId(id);
      if (!el) return;
      el.addEventListener("change", function () {
        if (typeof globalThis.loadTaskBoard === "function") {
          globalThis.loadTaskBoard().catch(function () { /* 状态由任务中台横幅呈现 */ });
        }
      });
    });
    if (typeof globalThis !== "undefined") {
      globalThis.refreshAcceptancePane = refreshAcceptancePane;
      globalThis.openTaskDrawer = openTaskDrawer;
    }
    activateTab("all");
  }

  if (typeof globalThis !== "undefined") {
    globalThis.bindTasksCenter = bindTasksCenter;
    globalThis.activateTasksTab = activateTab;
    globalThis.refreshAcceptancePane = refreshAcceptancePane;
    globalThis.openTaskDrawer = openTaskDrawer;
  }
})();
