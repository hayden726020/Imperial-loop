/*
 * Imperial Harness · R1-A 个人工作台三栏状态与渲染模型（UMD）
 * 职责：会话分组、自然语言示范 chip、任务成果画布（五步进度 + 交付摘要 +
 * 两枚次按钮 + 每屏至多 1 主按钮）。纯模型，交由外壳渲染。
 * 依赖：ImperialViewModel（五步进度 / 主结论，仅 accepted 算完成）。
 */
(function (root, factory) {
  'use strict';
  if (typeof module === 'object' && module.exports) {
    module.exports = factory(require('./view_model.js'));
  } else {
    root.ImperialWorkbench = factory(root.ImperialViewModel);
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function (VM) {
  'use strict';

  var CHIPS = ['帮我做一个新功能', '看看现在做到哪一步', '帮我修一个问题'];

  function canvasFor(task) {
    if (!task) {
      return {
        visible: false,
        conclusion: null,
        fiveStep: [],
        summary: '',
        secondaryActions: [],
        primaryActionCount: 0
      };
    }
    return {
      visible: true,
      conclusion: VM.deriveConclusion(task).label,
      fiveStep: VM.fiveStepProgress(task),
      summary: task.delivery_summary || '等待交付摘要',
      secondaryActions: ['预览效果', '查看详情'],
      primaryActionCount: 1
    };
  }

  function buildWorkbench(input) {
    input = input || {};
    var convs = input.conversations || [];
    var inProgress = [];
    var free = [];
    convs.forEach(function (c) {
      if (c && c.mode === 'task') inProgress.push(c);
      else free.push(c);
    });
    return {
      groups: [
        { key: 'in_progress', title: '推进中任务', items: inProgress },
        { key: 'free', title: '自由对话', items: free }
      ],
      chips: CHIPS.slice(),
      canvas: canvasFor(input.activeTask),
      newChatLabel: '+ 新建对话'
    };
  }

  return { CHIPS: CHIPS, buildWorkbench: buildWorkbench, canvasFor: canvasFor };
});
