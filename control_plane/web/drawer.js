/*
 * Imperial Harness · R1-A 右侧通用三层详情抽屉状态与渲染模型（UMD）
 * 职责：三页签（效果与决策 / 代码与验证 / 执行与溯源）、两键验收 + ··· 回滚/接手、
 * 六维中文交付、节点下钻与事件流；三抽屉互斥、Escape 归还焦点、无选中禁裸露按钮。
 * 依赖：ImperialViewModel（六维中文展示）。
 */
(function (root, factory) {
  'use strict';
  if (typeof module === 'object' && module.exports) {
    module.exports = factory(require('./view_model.js'));
  } else {
    root.ImperialDrawer = factory(root.ImperialViewModel);
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function (VM) {
  'use strict';

  var TABS = [
    { key: 'effect', label: '效果与决策' },
    { key: 'code', label: '代码与验证' },
    { key: 'trace', label: '执行与溯源' }
  ];

  var ACCEPT_ACTIONS = ['满意，通过', '还要改改'];
  var MENU_ACTIONS = ['回滚到上一版本', '找人接手'];

  function createState() {
    return { open: false, tab: 'effect', selection: null, focusReturn: null, openDrawers: [] };
  }

  function effectSummary(selection) {
    var s = selection || {};
    if (s.delivery_summary) return String(s.delivery_summary);
    if (s.summary) return String(s.summary);
    if (s.effect_summary) return String(s.effect_summary);
    if (s.title) return '本次交付：' + String(s.title);
    return '暂无交付摘要';
  }

  function open(state, selection, opener) {
    var others = state && Array.isArray(state.openDrawers) ? state.openDrawers.slice() : [];
    if (!selection) {
      return {
        open: false,
        tab: (state && state.tab) || 'effect',
        selection: null,
        nakedActions: false,
        actionCount: 0,
        closedOthers: false,
        closedDrawers: [],
        focusReturn: null
      };
    }
    var returnTarget = opener != null ? opener : (state && state.focusReturn != null ? state.focusReturn : null);
    return {
      open: true,
      tab: 'effect',
      selection: selection,
      closedOthers: others.length > 0,
      closedDrawers: others,
      nakedActions: false,
      actionCount: ACCEPT_ACTIONS.length,
      focusInto: 'tab-effect',
      focusReturn: returnTarget
    };
  }

  function setTab(state, key) {
    if (!state || !state.open) return state;
    if (!TABS.some(function (t) { return t.key === key; })) return state;
    var s = Object.assign({}, state);
    s.tab = key;
    return s;
  }

  function closeByEscape(state) {
    var target = state ? state.focusReturn : null;
    var hasTarget = target != null && target !== '';
    return {
      open: false,
      focusReturned: hasTarget,
      focusReturn: hasTarget ? target : null
    };
  }

  function paneModel(state) {
    if (!state || !state.selection) {
      return { available: false, actions: [], menu: [], sixDim: [], nodes: [], events: [] };
    }
    if (state.tab === 'effect') {
      return {
        available: true,
        summary: effectSummary(state.selection),
        actions: ACCEPT_ACTIONS.slice(),
        menu: MENU_ACTIONS.slice()
      };
    }
    if (state.tab === 'code') {
      var sel = state.selection;
      return {
        available: true,
        sixDim: VM.sixDimStatus(sel),
        commit: sel.commit || '—',
        pr: sel.pr || '—',
        ci: sel.ci || '—'
      };
    }
    return {
      available: true,
      nodes: [
        { key: 'start', label: '立案' },
        { key: 'dev', label: '研发助手' },
        { key: 'verify', label: '验证' },
        { key: 'accept', label: '验收' }
      ],
      events: state.selection.events || []
    };
  }

  return {
    TABS: TABS,
    ACCEPT_ACTIONS: ACCEPT_ACTIONS,
    MENU_ACTIONS: MENU_ACTIONS,
    createState: createState,
    open: open,
    setTab: setTab,
    closeByEscape: closeByEscape,
    paneModel: paneModel
  };
});
