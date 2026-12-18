'use strict';
/*
 * Imperial Harness · 系统控制台 4 Tab 编排层（console.js）
 * 只负责算力与配额 / Agent 与知识 两个 Tab 的切换联动，以及控制台详情抽屉的点击接线；
 * 数据加载、权威快照门闩与真实渲染全部复用 app.js（loadResourcesCenter / loadAgentKnowledge /
 * openConsoleDrawer），绝不重复实现，也不回退任何写死静态数组。
 * 浏览器按 /assets/console.js 加载；Node VM 单测只载入 app.js，故 app.js 保持自包含并有内联回退。
 */
(function (global) {
  var TABS = ["compute", "agent", "perm", "sec"];

  function setVisible(el, show) {
    if (!el) return;
    el.hidden = !show;
    if (el.classList && typeof el.classList.toggle === "function") {
      el.classList.toggle("hidden", !show);
    }
  }

  function consoleRestricted() {
    try {
      var center = global.IHTasksCenter;
      return !!(center && center.state && center.state.restrictedTester);
    } catch (_) { return false; }
  }

  function activateConsoleTab(tab) {
    if (consoleRestricted()) return null;
    if (typeof global.closeConsoleDrawer === "function") {
      try { global.closeConsoleDrawer(); } catch (_) { /* ignore */ }
    }
    var target = TABS.indexOf(tab) >= 0 ? tab : "compute";
    document.querySelectorAll("[data-console-tab]").forEach(function (btn) {
      var active = btn.getAttribute("data-console-tab") === target;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".cpane").forEach(function (pane) {
      setVisible(pane, pane.getAttribute("data-pane") === target);
    });
    if (target === "compute" && typeof global.loadResourcesCenter === "function") {
      global.loadResourcesCenter().catch(function () { /* 空态由算力面板展示 */ });
    }
    if (target === "agent" && typeof global.loadAgentKnowledge === "function") {
      global.loadAgentKnowledge().catch(function () { /* 空态由 Agent 面板展示 */ });
    }
    return target;
  }

  function bindConsoleCenter() {
    document.querySelectorAll("[data-console-tab]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        activateConsoleTab(btn.getAttribute("data-console-tab"));
      });
    });
    document.querySelectorAll("[data-console-detail]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (typeof global.openConsoleDrawer === "function") {
          global.openConsoleDrawer(btn.getAttribute("data-console-detail"));
        }
      });
    });
    if (!global.IConsoleCenter) global.IConsoleCenter = {};
    global.IConsoleCenter.activateConsoleTab = activateConsoleTab;
  }

  global.bindConsoleCenter = bindConsoleCenter;
  global.activateConsoleTab = activateConsoleTab;
})(typeof globalThis !== "undefined" ? globalThis : this);
