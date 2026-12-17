/*
 * Imperial Harness · View-Model 适配层
 * 契约依据：Plan/Imperial_Harness_GUI_4plus1_ViewModel契约与组件规范.md §2
 * 唯一已完成判据 lifecycle_status === "accepted"；test_passed/merged/built/
 * released/awaiting_acceptance 一律归「等你验收」，绝不冒充已完成/已交付。
 * 纯函数、零副作用，可被浏览器全局与 Node 测试同时加载。
 */
(function (root, factory) {
  'use strict';
  var api = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = api;
  } else {
    root.ImperialViewModel = api;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var PRIMARY_VIEWS = ['个人工作台', '团队群聊', '待我处理', '任务与交付', '系统控制台'];
  var FIVE_STEPS = ['规划', '开发', '验证', '交付', '验收'];
  var CONCLUSIONS = ['准备中', '正在做', '等你验收', '卡住了', '已完成', '已取消'];
  var LEGACY_NAMES = ['许愿台', '进度墙', '验成果', '待办中心', '更多与管理', '团队频道'];

  var SIX_DIM = [
    ['execution_status', '执行'],
    ['test_status', '测试'],
    ['merge_status', '合并'],
    ['build_status', '构建'],
    ['release_status', '发布'],
    ['acceptance_status', '用户验收']
  ];

  var CODE_ZH = {
    D1: '低风险改动，常规处理',
    D2: '中等风险，需常规复核',
    D3: '高风险改动，需资深复核',
    D4: '极高风险，需核心负责人把关',
    M1: '常规合并，自动门禁通过即可',
    M2: '需同行复查后合并',
    M3: '高风险合并，需管理员批准',
    R0: '草稿/未发布',
    R1: '内部验证版',
    R2: '灰度/预发布',
    R3: '正式发布',
    S1: 'Skill 候选',
    S2: 'Skill 审核中',
    S3: 'Skill 已发布'
  };

  function normalizeStatus(task) {
    var s = task && task.lifecycle_status;
    return s == null ? '' : String(s);
  }

  var BLOCKED_STATUSES = [
    'blocked', 'failed', 'test_failed', 'build_failed', 'acceptance_rejected', 'rejected'
  ];
  var DOING_STATUSES = [
    'running', 'in_progress', 'dispatched', 'awaiting_test', 'testing',
    'merge_pending', 'build_pending', 'release_pending'
  ];
  var DELIVERY_BAND_STATUSES = ['merge_pending', 'build_pending', 'release_pending'];

  function conclusionGroup(status) {
    if (status === 'accepted') return 'done';
    if (status === 'cancelled') return 'cancelled';
    if (status === 'paused') return 'paused';
    if (BLOCKED_STATUSES.indexOf(status) >= 0) return 'blocked';
    if (status === 'draft' || status === 'ready') return 'prepare';
    if (DOING_STATUSES.indexOf(status) >= 0) return 'doing';
    if (
      status === 'test_passed' ||
      status === 'merged' ||
      status === 'built' ||
      status === 'released' ||
      status === 'awaiting_acceptance'
    ) {
      return 'await_accept';
    }
    return 'prepare';
  }

  var GROUP_LABEL = {
    done: '已完成',
    cancelled: '已取消',
    blocked: '卡住了',
    prepare: '准备中',
    doing: '正在做',
    await_accept: '等你验收',
    paused: '已暂停'
  };

  function deriveConclusion(task) {
    var status = normalizeStatus(task);
    var group = conclusionGroup(status);
    return { label: GROUP_LABEL[group], group: group, lifecycle_status: status, isDone: group === 'done' };
  }

  var GROUP_DONE_STEPS = {
    prepare: 0,
    doing: 2,
    await_accept: 3,
    blocked: 2,
    done: 5,
    cancelled: 0,
    paused: 2
  };

  function fiveStepProgress(task) {
    var status = normalizeStatus(task);
    var group = conclusionGroup(status);
    var doingIndex = GROUP_DONE_STEPS[group];
    if (group === 'await_accept') {
      doingIndex = status === 'released' || status === 'awaiting_acceptance' ? 4 : 3;
    }
    if (group === 'doing' && DELIVERY_BAND_STATUSES.indexOf(status) >= 0) {
      doingIndex = 3;
    }
    return FIVE_STEPS.map(function (label, i) {
      var state;
      if (group === 'done') state = 'done';
      else if (group === 'cancelled') state = 'todo';
      else if (i < doingIndex) state = 'done';
      else if (i === doingIndex) state = 'doing';
      else state = 'todo';
      return { label: label, state: state };
    });
  }

  function dimState(value) {
    var v = value == null ? '' : String(value);
    if (['succeeded', 'passed', 'merged', 'built', 'released', 'accepted', 'ok', 'done'].indexOf(v) >= 0) return 'ok';
    if (['failed', 'rejected', 'test_failed', 'build_failed', 'blocked'].indexOf(v) >= 0) return 'danger';
    if (v === '' || v === 'pending' || v === 'unknown' || v === 'not_started') return 'todo';
    return 'warn';
  }

  var DIM_DISPLAY = {
    succeeded: '通过',
    passed: '通过',
    ok: '通过',
    done: '通过',
    accepted: '已通过',
    merged: '已合并',
    built: '已构建',
    released: '已发布',
    pending: '待处理',
    unknown: '未知',
    not_started: '待开始',
    not_applicable: '不适用',
    in_review: '复核中',
    running: '进行中',
    in_progress: '进行中',
    failed: '未通过',
    rejected: '已拒绝',
    test_failed: '未通过',
    build_failed: '未通过',
    blocked: '已阻塞'
  };

  function dimDisplay(value) {
    var v = value == null ? '' : String(value);
    return Object.prototype.hasOwnProperty.call(DIM_DISPLAY, v) ? DIM_DISPLAY[v] : v;
  }

  function sixDimStatus(task) {
    var t = task || {};
    return SIX_DIM.map(function (pair) {
      var raw = t[pair[0]];
      var isEmpty = raw == null || raw === '';
      return {
        key: pair[0],
        label: pair[1],
        value: isEmpty ? '待开始' : String(raw),
        display: isEmpty ? '待开始' : dimDisplay(raw),
        state: dimState(raw)
      };
    });
  }

  function codeNameZh(code) {
    if (code == null) return '';
    var c = String(code).trim().toUpperCase();
    return CODE_ZH[c] || String(code);
  }

  function tokenCell(value) {
    if (value == null || value === '' || value === 'unknown') return '待统计（未知）';
    return String(value);
  }

  function tokenAmount(value) {
    if (value == null || value === '' || value === 'unknown') return '待统计（未知）';
    if (typeof value === 'number') return isFinite(value) ? value : '待统计（未知）';
    var n = Number(value);
    if (!isFinite(n)) return '待统计（未知）';
    return value;
  }

  function tokenBreakdown(input) {
    var t = input || {};
    return {
      actual: tokenAmount(t.actual),
      estimated: tokenAmount(t.estimated),
      pending: tokenAmount(t.pending),
      estimatedIsLedger: false
    };
  }

  var WARN_SUSPENSIONS = {
    node_offline: '节点离线，等待节点恢复后自动继续',
    queue_wait: '队列等待空闲执行槽，轮到时自动开始',
    token_unknown: '用量暂不可观测，显示待统计（未知）',
    m3_pending: '高风险合并等待管理员上线审批',
    dependency_wait: '依赖任务未完成，等待中'
  };
  var DANGER_SUSPENSIONS = {
    test_failed: '测试未通过，需要处理',
    build_failed: '构建失败，需要处理',
    forbidden: '无权限操作，已阻断'
  };

  function suspension(kind) {
    var k = kind == null ? '' : String(kind);
    if (WARN_SUSPENSIONS[k]) {
      return { kind: k, tone: 'warn', title: '合法挂起', detail: WARN_SUSPENSIONS[k], needsUser: false };
    }
    if (DANGER_SUSPENSIONS[k]) {
      return { kind: k, tone: 'danger', title: '需要处理', detail: DANGER_SUSPENSIONS[k], needsUser: true };
    }
    return { kind: k, tone: 'warn', title: '等待', detail: k, needsUser: false };
  }

  var SUPREME_ROLES = ['SUPREME', 'SUPREME_GOVERNOR'];

  function normalizeRole(input) {
    if (input && typeof input === 'object') {
      return String(input.actor_type || input.role || '').toUpperCase();
    }
    return String(input == null ? '' : input).toUpperCase();
  }

  function isRestrictedCapSet(caps, role) {
    var list = Array.isArray(caps) ? caps : [];
    if (SUPREME_ROLES.indexOf(role) >= 0) return false;
    if (!list.length) return false;
    return list.every(function (c) { return String(c).indexOf('bug-') === 0; });
  }

  function capabilitiesFor(input) {
    var role;
    var caps = null;
    if (input && typeof input === 'object') {
      role = normalizeRole(input);
      caps = input.gui_capabilities || input.capabilities || null;
    } else {
      role = normalizeRole(input);
    }
    var restrictedByRole = role === 'TESTER' || role === 'RESTRICTED_TESTER';
    var restrictedByCaps = caps != null ? isRestrictedCapSet(caps, role) : false;
    var restricted = restrictedByRole || restrictedByCaps;
    if (restricted) {
      return {
        role: role,
        restricted: true,
        allowedViews: ['restricted'],
        hideRailOthers: true,
        hideProjectSwitch: true,
        hideSearch: true,
        hideHealth: true,
        hideNewItem: true
      };
    }
    return {
      role: role,
      restricted: false,
      allowedViews: PRIMARY_VIEWS.slice(),
      hideRailOthers: false,
      hideProjectSwitch: false,
      hideSearch: false,
      hideHealth: false,
      hideNewItem: false
    };
  }

  function isCleanName(name) {
    if (name == null) return true;
    return LEGACY_NAMES.indexOf(String(name)) < 0;
  }

  return {
    PRIMARY_VIEWS: PRIMARY_VIEWS,
    FIVE_STEPS: FIVE_STEPS,
    CONCLUSIONS: CONCLUSIONS,
    LEGACY_NAMES: LEGACY_NAMES,
    CODE_ZH: CODE_ZH,
    deriveConclusion: deriveConclusion,
    fiveStepProgress: fiveStepProgress,
    sixDimStatus: sixDimStatus,
    codeNameZh: codeNameZh,
    tokenCell: tokenCell,
    tokenBreakdown: tokenBreakdown,
    suspension: suspension,
    capabilitiesFor: capabilitiesFor,
    isCleanName: isCleanName
  };
});
