/*
 * Imperial Harness · R1-A 独立登录门禁 + 4+1 导航 + 受限测试员隔离（UMD）
 * 职责：门禁状态机、4+1 导航模型、TESTER 前端能力收敛。纯模型、无副作用。
 * 依赖：ImperialViewModel（角色/权限与旧名黑名单）。
 */
(function (root, factory) {
  'use strict';
  if (typeof module === 'object' && module.exports) {
    module.exports = factory(require('./view_model.js'));
  } else {
    root.ImperialShell = factory(root.ImperialViewModel);
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function (VM) {
  'use strict';

  var NAV_ITEMS = [
    { key: 'workbench', label: '个人工作台', icon: 'workbench' },
    { key: 'team', label: '团队群聊', icon: 'team' },
    { key: 'inbox', label: '待我处理', icon: 'inbox' },
    { key: 'tasks', label: '任务与交付', icon: 'tasks' },
    { key: 'console', label: '系统控制台', icon: 'console' }
  ];

  // 与 VM.capabilitiesFor 完全同一判据：识别 actor_type( tester/restricted_tester ) 与 gui_capabilities。
  function isRestricted(input) {
    return VM.capabilitiesFor(input).restricted;
  }

  function buildShellState(input) {
    input = input || {};
    var authenticated = !!input.authenticated;
    // 缺省视为未初始化：只有明确 bootstrapped === true 才算已有最高治理者。
    var bootstrapped = input.bootstrapped === true;
    var caps = VM.capabilitiesFor(input);
    var restricted = caps.restricted;
    var nav = restricted
      ? [{ key: 'restricted', label: '待我复测', icon: 'restricted' }]
      : NAV_ITEMS.slice();

    return {
      role: caps.role,
      authenticated: authenticated,
      authState: authenticated ? 'app' : 'gate',
      showGate: !authenticated,
      showApp: authenticated,
      showGovernorInit: bootstrapped === false,
      showFalseGreenBadge: false,
      restricted: restricted,
      caps: caps,
      nav: nav,
      hideProjectSwitch: caps.hideProjectSwitch,
      hideSearch: caps.hideSearch,
      hideHealth: caps.hideHealth,
      hideNewItem: caps.hideNewItem
    };
  }

  function gateReducer(state, event) {
    var s = Object.assign({}, state || {});
    if (event === 'login_success') {
      s.authenticated = true;
      s.authState = 'app';
      s.showGate = false;
      s.showApp = true;
    } else if (event === 'login_failure') {
      s.authenticated = false;
      s.authState = 'gate';
      s.showGate = true;
      s.showApp = false;
    } else if (event === 'logout') {
      s.authenticated = false;
      s.authState = 'gate';
      s.showGate = true;
      s.showApp = false;
    }
    return s;
  }

  function canLeaveRestricted(input, target) {
    if (isRestricted(input)) return target === 'restricted';
    return true;
  }

  return {
    NAV_ITEMS: NAV_ITEMS,
    isRestricted: isRestricted,
    buildShellState: buildShellState,
    gateReducer: gateReducer,
    canLeaveRestricted: canLeaveRestricted
  };
});
