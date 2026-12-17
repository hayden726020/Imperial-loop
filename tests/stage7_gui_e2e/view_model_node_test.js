'use strict';

const assert = require('assert');
const path = require('path');

const VM = require(path.join(__dirname, '..', '..', 'control_plane', 'web', 'view_model.js'));

let passed = 0;
function ok(name, fn) {
  try {
    fn();
    passed += 1;
    console.log('PASS ' + name);
  } catch (err) {
    console.error('FAIL ' + name + ' :: ' + err.message);
    process.exitCode = 1;
  }
}

const FIVE = ['规划', '开发', '验证', '交付', '验收'];

ok('accepted 才可标已完成', function () {
  assert.strictEqual(VM.deriveConclusion({ lifecycle_status: 'accepted' }).label, '已完成');
});

ok('test_passed/merged/built/released/awaiting_acceptance 一律等你验收，绝不已完成/已交付', function () {
  ['test_passed', 'merged', 'built', 'released', 'awaiting_acceptance'].forEach(function (s) {
    const c = VM.deriveConclusion({ lifecycle_status: s });
    assert.strictEqual(c.label, '等你验收', s + ' 应为等你验收');
    assert.notStrictEqual(c.label, '已完成', s + ' 不得已完成');
    assert.notStrictEqual(c.label, '已交付', s + ' 不得已交付');
  });
});

ok('draft/ready→准备中，running/in_progress→正在做，blocked/failed→卡住了，cancelled→已取消', function () {
  ['draft', 'ready'].forEach(function (s) { assert.strictEqual(VM.deriveConclusion({ lifecycle_status: s }).label, '准备中'); });
  ['running', 'in_progress', 'dispatched'].forEach(function (s) { assert.strictEqual(VM.deriveConclusion({ lifecycle_status: s }).label, '正在做'); });
  ['blocked', 'failed'].forEach(function (s) { assert.strictEqual(VM.deriveConclusion({ lifecycle_status: s }).label, '卡住了'); });
  assert.strictEqual(VM.deriveConclusion({ lifecycle_status: 'cancelled' }).label, '已取消');
});

ok('主结论取值域固定六项', function () {
  const allowed = ['准备中', '正在做', '等你验收', '卡住了', '已完成', '已取消'];
  ['draft', 'running', 'test_passed', 'blocked', 'accepted', 'cancelled'].forEach(function (s) {
    assert.ok(allowed.indexOf(VM.deriveConclusion({ lifecycle_status: s }).label) >= 0, s);
  });
});

ok('5 步进度轴标签固定且顺序正确', function () {
  const p = VM.fiveStepProgress({ lifecycle_status: 'running' });
  assert.strictEqual(p.length, 5);
  assert.deepStrictEqual(p.map(function (x) { return x.label; }), FIVE);
});

ok('五步区分交付进行中(test_passed/merged/built)与验收进行中(released/awaiting_acceptance)', function () {
  const doingOf = function (p) { return p.findIndex(function (x) { return x.state === 'doing'; }); };
  ['test_passed', 'merged', 'built'].forEach(function (s) {
    assert.strictEqual(doingOf(VM.fiveStepProgress({ lifecycle_status: s })), 3, s + ' 应停在交付步');
  });
  ['released', 'awaiting_acceptance'].forEach(function (s) {
    assert.strictEqual(doingOf(VM.fiveStepProgress({ lifecycle_status: s })), 4, s + ' 应停在验收步');
  });
});

ok('六维补充中文展示文案，页面不裸露英文枚举', function () {
  const six = VM.sixDimStatus({ execution_status: 'succeeded', test_status: 'pending', merge_status: 'merged', build_status: 'failed' });
  const byKey = {};
  six.forEach(function (x) { byKey[x.key] = x; });
  assert.strictEqual(byKey.execution_status.display, '通过');
  assert.strictEqual(byKey.test_status.display, '待处理');
  assert.strictEqual(byKey.merge_status.display, '已合并');
  assert.strictEqual(byKey.build_status.display, '未通过');
  const joined = six.map(function (x) { return x.display; }).join(',');
  assert.ok(!/succeeded|pending|merged|failed/.test(joined), '不得裸露英文枚举: ' + joined);
});

ok('accepted 时 5 步全部 done', function () {
  const p = VM.fiveStepProgress({ lifecycle_status: 'accepted' });
  p.forEach(function (x) { assert.strictEqual(x.state, 'done'); });
});

ok('正在做时前段 done 且存在 doing，绝不全部 done', function () {
  const p = VM.fiveStepProgress({ lifecycle_status: 'running' });
  assert.ok(p.some(function (x) { return x.state === 'doing'; }));
  assert.ok(p.some(function (x) { return x.state === 'todo'; }));
  assert.ok(!p.every(function (x) { return x.state === 'done'; }));
});

ok('六维状态逐维输出中文标签', function () {
  const six = VM.sixDimStatus({ execution_status: 'succeeded', test_status: 'passed', merge_status: 'merged', build_status: 'built', release_status: 'released', acceptance_status: 'pending' });
  assert.strictEqual(six.length, 6);
  assert.deepStrictEqual(six.map(function (x) { return x.label; }), ['执行', '测试', '合并', '构建', '发布', '用户验收']);
});

ok('代号映射为中文短语义，不裸露字母', function () {
  assert.ok(VM.codeNameZh('M3').indexOf('高风险合并') >= 0);
  assert.ok(VM.codeNameZh('R3').indexOf('正式发布') >= 0);
  assert.ok(VM.codeNameZh('R0').indexOf('草稿') >= 0);
  assert.strictEqual(VM.codeNameZh('未知代号'), '未知代号');
});

ok('Token 明细：估算不算实账，未知显示待统计(未知)而非 0', function () {
  const t = VM.tokenBreakdown({ actual: 124000, estimated: 18000, pending: 1 });
  assert.strictEqual(t.actual, 124000);
  assert.strictEqual(t.estimated, 18000);
  assert.strictEqual(t.pending, 1);
  assert.strictEqual(t.estimatedIsLedger, false);
  assert.strictEqual(VM.tokenCell(null), '待统计（未知）');
  assert.strictEqual(VM.tokenCell(0), '0');
});

ok('Token 明细：空/unknown 收成待统计(未知)而非 0', function () {
  const z = VM.tokenBreakdown({});
  assert.strictEqual(z.actual, '待统计（未知）');
  assert.strictEqual(z.estimated, '待统计（未知）');
  assert.strictEqual(z.pending, '待统计（未知）');
  assert.strictEqual(z.estimatedIsLedger, false);
  const u = VM.tokenBreakdown({ actual: 'unknown', estimated: 'unknown', pending: '' });
  assert.strictEqual(u.actual, '待统计（未知）');
  assert.strictEqual(u.estimated, '待统计（未知）');
  assert.strictEqual(u.pending, '待统计（未知）');
  assert.strictEqual(VM.tokenBreakdown({ actual: 0 }).actual, 0, '0 是有效实际值应保留');
});

ok('真实生命周期枚举：awaiting_test/testing→正在做，失败类→卡住了', function () {
  ['awaiting_test', 'testing'].forEach(function (s) {
    assert.strictEqual(VM.deriveConclusion({ lifecycle_status: s }).label, '正在做', s);
  });
  ['test_failed', 'build_failed', 'acceptance_rejected'].forEach(function (s) {
    assert.strictEqual(VM.deriveConclusion({ lifecycle_status: s }).label, '卡住了', s);
  });
});

ok('交付带状态 merge/build/release_pending 停在交付步且不冒充完成/准备中', function () {
  ['merge_pending', 'build_pending', 'release_pending'].forEach(function (s) {
    const p = VM.fiveStepProgress({ lifecycle_status: s });
    const doingIdx = p.findIndex(function (x) { return x.state === 'doing'; });
    assert.strictEqual(doingIdx, 3, s + ' 应停在交付步(索引3)');
    const c = VM.deriveConclusion({ lifecycle_status: s }).label;
    assert.notStrictEqual(c, '已完成', s);
    assert.notStrictEqual(c, '准备中', s);
  });
});

ok('paused 不落入准备中', function () {
  assert.notStrictEqual(VM.deriveConclusion({ lifecycle_status: 'paused' }).label, '准备中');
  assert.strictEqual(VM.deriveConclusion({ lifecycle_status: 'paused' }).label, '已暂停');
});

ok('sixDimStatus 真实枚举中文：running/in_review/not_applicable 不裸露英文，空维度显示待开始', function () {
  const six = VM.sixDimStatus({ execution_status: 'running', test_status: 'in_review', merge_status: 'not_applicable' });
  const byKey = {};
  six.forEach(function (x) { byKey[x.key] = x; });
  assert.strictEqual(byKey.execution_status.display, '进行中');
  assert.strictEqual(byKey.test_status.display, '复核中');
  assert.strictEqual(byKey.merge_status.display, '不适用');
  const joined = JSON.stringify(six);
  six.forEach(function (x) {
    assert.ok(!/running|in_review|not_applicable/.test(x.display), x.key + ' display 不得裸露英文: ' + x.display);
  });
  assert.ok(joined.length > 0);
  const emptySix = VM.sixDimStatus({});
  emptySix.forEach(function (x) {
    assert.strictEqual(x.display, '待开始', x.key + ' 空维度 display 应为待开始');
  });
});

ok('受限隔离统一判据：识别 actor_type tester 与 gui_capabilities 纯 bug-*', function () {
  assert.strictEqual(VM.capabilitiesFor({ actor_type: 'tester', gui_capabilities: ['bug-center', 'bug-detail', 'bug-retest'] }).restricted, true);
  assert.strictEqual(VM.capabilitiesFor({ actor_type: 'developer', gui_capabilities: ['bug-center', 'bug-retest'] }).restricted, true);
  assert.strictEqual(VM.capabilitiesFor({ actor_type: 'supreme_governor', gui_capabilities: ['bug-center'] }).restricted, false);
  assert.strictEqual(VM.capabilitiesFor({ actor_type: 'developer', gui_capabilities: ['task', 'bug-center'] }).restricted, false);
  assert.strictEqual(VM.capabilitiesFor('TESTER').restricted, true);
  assert.strictEqual(VM.capabilitiesFor('DEVELOPER').restricted, false);
});

ok('合法挂起为琥珀(warn)，真实失败为danger', function () {
  ['node_offline', 'queue_wait', 'token_unknown', 'm3_pending', 'dependency_wait'].forEach(function (k) {
    assert.strictEqual(VM.suspension(k).tone, 'warn', k + ' 应温和琥珀');
  });
  ['test_failed', 'build_failed', 'forbidden'].forEach(function (k) {
    assert.strictEqual(VM.suspension(k).tone, 'danger', k + ' 应克制红');
  });
});

ok('受限测试员隔离：仅待我复测，隐藏其余入口', function () {
  const tester = VM.capabilitiesFor('TESTER');
  assert.strictEqual(tester.restricted, true);
  assert.deepStrictEqual(tester.allowedViews, ['restricted']);
  assert.strictEqual(tester.hideRailOthers, true);
  const dev = VM.capabilitiesFor('DEVELOPER');
  assert.strictEqual(dev.restricted, false);
  const sup = VM.capabilitiesFor('SUPREME');
  assert.strictEqual(sup.restricted, false);
});

ok('旧命名黑名单可用作静态断言（团队群聊合法、许愿台不合法）', function () {
  assert.ok(VM.LEGACY_NAMES.indexOf('许愿台') >= 0);
  assert.ok(VM.LEGACY_NAMES.indexOf('进度墙') >= 0);
  assert.ok(VM.LEGACY_NAMES.indexOf('验成果') >= 0);
  assert.strictEqual(VM.isCleanName('团队群聊'), true);
  assert.strictEqual(VM.isCleanName('许愿台'), false);
});

ok('4+1 一级导航固定五项', function () {
  assert.deepStrictEqual(VM.PRIMARY_VIEWS, ['个人工作台', '团队群聊', '待我处理', '任务与交付', '系统控制台']);
});

if (process.exitCode) {
  console.error('VIEW_MODEL_TEST EXIT=1 passed=' + passed);
} else {
  console.log('VIEW_MODEL_TEST ALL_PASS passed=' + passed);
}
