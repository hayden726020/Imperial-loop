'use strict';

const assert = require('assert');
const path = require('path');

const WEB = path.join(__dirname, '..', '..', 'control_plane', 'web');
const VM = require(path.join(WEB, 'view_model.js'));
const Api = require(path.join(WEB, 'api_client.js'));
const Shell = require(path.join(WEB, 'shell_gate.js'));
const WB = require(path.join(WEB, 'workbench.js'));
const Drawer = require(path.join(WEB, 'drawer.js'));

let passed = 0;

function resp(status, data) {
  return {
    ok: status >= 200 && status < 300,
    status: status,
    json: function () { return Promise.resolve(data); },
    text: function () { return Promise.resolve(JSON.stringify(data)); }
  };
}

function fakeFetch(handler) {
  const calls = [];
  const fn = function (url, opts) {
    calls.push({ url: url, opts: opts });
    return Promise.resolve(handler(url, opts));
  };
  fn.calls = calls;
  return fn;
}

async function ok(name, fn) {
  try {
    await fn();
    passed += 1;
    console.log('PASS ' + name);
  } catch (err) {
    console.error('FAIL ' + name + ' :: ' + err.message);
    process.exitCode = 1;
  }
}

async function main() {
  // ---------- shell_gate ----------
  await ok('未登录仅门禁：不进入工作台、不亮假绿标', function () {
    const s = Shell.buildShellState({ role: 'DEVELOPER', authenticated: false, bootstrapped: true });
    assert.strictEqual(s.authState, 'gate');
    assert.strictEqual(s.showApp, false);
    assert.strictEqual(s.showGate, true);
    assert.strictEqual(s.showFalseGreenBadge, false);
  });

  await ok('仅 bootstrapped===false 开放首次初始化 Governor', function () {
    assert.strictEqual(Shell.buildShellState({ role: 'DEVELOPER', authenticated: false, bootstrapped: false }).showGovernorInit, true);
    assert.strictEqual(Shell.buildShellState({ role: 'DEVELOPER', authenticated: false, bootstrapped: true }).showGovernorInit, false);
  });

  await ok('受限测试员隔离：仅待我复测，隐藏其余入口', function () {
    const s = Shell.buildShellState({ role: 'TESTER', authenticated: true, bootstrapped: true });
    assert.strictEqual(s.restricted, true);
    assert.strictEqual(s.nav.length, 1);
    assert.strictEqual(s.nav[0].label, '待我复测');
    assert.strictEqual(s.hideProjectSwitch, true);
    assert.strictEqual(s.hideSearch, true);
    assert.strictEqual(s.hideHealth, true);
    assert.strictEqual(s.hideNewItem, true);
  });

  await ok('常规用户导航为 4+1 五项', function () {
    const s = Shell.buildShellState({ role: 'DEVELOPER', authenticated: true, bootstrapped: true });
    assert.deepStrictEqual(s.nav.map(function (n) { return n.label; }), ['个人工作台', '团队群聊', '待我处理', '任务与交付', '系统控制台']);
  });

  await ok('登录失败保留门禁不跳转，登录成功才进工作台', function () {
    const base = Shell.buildShellState({ role: 'DEVELOPER', authenticated: false, bootstrapped: true });
    const afterFail = Shell.gateReducer(base, 'login_failure');
    assert.strictEqual(afterFail.authState, 'gate');
    assert.strictEqual(afterFail.showApp, false);
    const afterOk = Shell.gateReducer(base, 'login_success');
    assert.strictEqual(afterOk.authState, 'app');
    assert.strictEqual(afterOk.showApp, true);
  });

  await ok('受限测试员不可离开待我复测', function () {
    assert.strictEqual(Shell.canLeaveRestricted('TESTER', 'workbench'), false);
    assert.strictEqual(Shell.canLeaveRestricted('TESTER', 'restricted'), true);
    assert.strictEqual(Shell.canLeaveRestricted('DEVELOPER', 'workbench'), true);
  });

  await ok('bootstrapped 缺省视为未初始化，仅明确 true 才关闭首次初始化入口', function () {
    assert.strictEqual(Shell.buildShellState({ role: 'DEVELOPER', authenticated: false }).showGovernorInit, true);
    assert.strictEqual(Shell.buildShellState({ role: 'DEVELOPER', authenticated: false, bootstrapped: undefined }).showGovernorInit, true);
    assert.strictEqual(Shell.buildShellState({ role: 'DEVELOPER', authenticated: false, bootstrapped: true }).showGovernorInit, false);
    assert.strictEqual(Shell.buildShellState({ role: 'DEVELOPER', authenticated: false, bootstrapped: false }).showGovernorInit, true);
  });

  await ok('受限判据统一：canLeaveRestricted 识别 actor_type tester 与 gui_capabilities 纯 bug-*', function () {
    assert.strictEqual(Shell.canLeaveRestricted({ actor_type: 'tester' }, 'workbench'), false);
    assert.strictEqual(Shell.canLeaveRestricted({ actor_type: 'tester', gui_capabilities: ['bug-center'] }, 'restricted'), true);
    assert.strictEqual(Shell.canLeaveRestricted({ actor_type: 'developer', gui_capabilities: ['bug-center', 'bug-retest'] }, 'workbench'), false);
    assert.strictEqual(Shell.canLeaveRestricted('DEVELOPER', 'workbench'), true);
    assert.strictEqual(Shell.buildShellState({ role: 'TESTER', authenticated: true, bootstrapped: true }).restricted, true);
    assert.strictEqual(Shell.buildShellState({ actor_type: 'tester', gui_capabilities: ['bug-center', 'bug-retest'], authenticated: true, bootstrapped: true }).restricted, true);
  });

  // ---------- workbench ----------
  await ok('自然语言示范 chip 固定三项', function () {
    assert.deepStrictEqual(WB.CHIPS, ['帮我做一个新功能', '看看现在做到哪一步', '帮我修一个问题']);
  });

  await ok('无选中任务时成果画布收起', function () {
    const m = WB.buildWorkbench({ conversations: [], activeTask: null });
    assert.strictEqual(m.canvas.visible, false);
    assert.strictEqual(m.canvas.primaryActionCount, 0);
  });

  await ok('成果画布：五步进度、交付摘要、两枚次按钮、每屏至多 1 主按钮', function () {
    const m = WB.buildWorkbench({ conversations: [], activeTask: { lifecycle_status: 'running', delivery_summary: '单栏布局 · 待验证' } });
    assert.strictEqual(m.canvas.visible, true);
    assert.deepStrictEqual(m.canvas.fiveStep.map(function (x) { return x.label; }), VM.FIVE_STEPS);
    assert.deepStrictEqual(m.canvas.secondaryActions, ['预览效果', '查看详情']);
    assert.ok(m.canvas.primaryActionCount <= 1);
    assert.strictEqual(m.canvas.conclusion, '正在做');
  });

  await ok('仅 accepted 算已完成（画布结论不冒充）', function () {
    assert.strictEqual(WB.canvasFor({ lifecycle_status: 'accepted' }).conclusion, '已完成');
    assert.strictEqual(WB.canvasFor({ lifecycle_status: 'released' }).conclusion, '等你验收');
    assert.strictEqual(WB.canvasFor({ lifecycle_status: 'built' }).conclusion, '等你验收');
  });

  await ok('会话按推进中任务/自由对话分组', function () {
    const m = WB.buildWorkbench({ conversations: [
      { id: 1, title: 'A', mode: 'task' }, { id: 2, title: 'B', mode: 'free' }, { id: 3, title: 'C', mode: 'task' }
    ], activeTask: null });
    assert.strictEqual(m.groups[0].title, '推进中任务');
    assert.strictEqual(m.groups[0].items.length, 2);
    assert.strictEqual(m.groups[1].title, '自由对话');
    assert.strictEqual(m.groups[1].items.length, 1);
  });

  // ---------- drawer ----------
  await ok('三层抽屉页签固定三项', function () {
    assert.deepStrictEqual(Drawer.TABS.map(function (t) { return t.label; }), ['效果与决策', '代码与验证', '执行与溯源']);
  });

  await ok('无选中上下文严禁裸露操作按钮', function () {
    const r = Drawer.open(Drawer.createState(), null);
    assert.strictEqual(r.open, false);
    assert.strictEqual(r.nakedActions, false);
    assert.strictEqual(r.actionCount, 0);
    const pm = Drawer.paneModel(Drawer.createState());
    assert.deepStrictEqual(pm.actions, []);
  });

  await ok('选中后效果页两键验收 + ··· 收纳回滚/接手 + 真实三抽屉互斥', function () {
    const st = Object.assign(Drawer.createState(), { openDrawers: ['new-drawer', 'console-drawer'] });
    const r = Drawer.open(st, { id: 9, lifecycle_status: 'released' });
    assert.strictEqual(r.open, true);
    assert.strictEqual(r.closedOthers, true, '存在其他打开的抽屉时须关闭它们');
    assert.deepStrictEqual(r.closedDrawers, ['new-drawer', 'console-drawer']);
    const solo = Drawer.open(Drawer.createState(), { id: 9 });
    assert.strictEqual(solo.closedOthers, false, '无其他抽屉打开时不得谎称关闭');
    const pm = Drawer.paneModel(Object.assign(Drawer.createState(), r));
    assert.deepStrictEqual(pm.actions, ['满意，通过', '还要改改']);
    assert.deepStrictEqual(pm.menu, ['回滚到上一版本', '找人接手']);
  });

  await ok('效果页白话摘要从选中任务动态取值，不写死占位', function () {
    const st = Object.assign(Drawer.createState(), { open: true, tab: 'effect', selection: { id: 1, delivery_summary: '登录页单栏布局 · 3/3 自测通过' } });
    const pm = Drawer.paneModel(st);
    assert.strictEqual(pm.summary, '登录页单栏布局 · 3/3 自测通过');
    const st2 = Object.assign(Drawer.createState(), { open: true, tab: 'effect', selection: { id: 2, title: '支付回调修复' } });
    assert.notStrictEqual(Drawer.paneModel(st2).summary, '白话摘要：本次交付改了什么、效果如何', '不得写死占位摘要');
    assert.ok(Drawer.paneModel(st2).summary.indexOf('支付回调修复') >= 0);
  });

  await ok('代码与验证页输出六维中文交付状态', function () {
    const sel = { id: 9, execution_status: 'succeeded', test_status: 'pending', merge_status: 'merged', build_status: 'built', release_status: 'released', acceptance_status: 'pending' };
    const st = Object.assign(Drawer.createState(), { open: true, tab: 'code', selection: sel });
    const pm = Drawer.paneModel(st);
    assert.strictEqual(pm.sixDim.length, 6);
    assert.strictEqual(pm.sixDim[0].display, '通过');
    assert.strictEqual(pm.sixDim[1].display, '待处理');
  });

  await ok('Escape 关闭并归还焦点（open 记录 opener，空目标不假称归还）', function () {
    const opened = Drawer.open(Drawer.createState(), { id: 1 }, 'row-1');
    assert.strictEqual(opened.focusReturn, 'row-1', 'open 须显式记录 opener');
    const r = Drawer.closeByEscape(Object.assign(Drawer.createState(), opened));
    assert.strictEqual(r.open, false);
    assert.strictEqual(r.focusReturned, true);
    assert.strictEqual(r.focusReturn, 'row-1');
    const empty = Drawer.closeByEscape(Drawer.createState());
    assert.strictEqual(empty.focusReturned, false, '无归还目标时不得假称归还成功');
    assert.strictEqual(empty.focusReturn, null);
  });

  // ---------- api_client ----------
  await ok('health 走根 /health 而非 /api/v1/health', async function () {
    const f = fakeFetch(function () { return resp(200, { bootstrapped: true }); });
    const api = Api.createApiClient({ fetch: f, token: 'tk' });
    const r = await api.health();
    assert.strictEqual(r.ok, true);
    assert.ok(f.calls[0].url.endsWith('/health'));
    assert.ok(!/\/api\/v1\/health$/.test(f.calls[0].url));
  });

  await ok('me 带 X-Actor-Token 头且 token 不进 URL', async function () {
    const f = fakeFetch(function () { return resp(200, { role: 'DEVELOPER' }); });
    const api = Api.createApiClient({ fetch: f, token: 'secret-tk' });
    const r = await api.me();
    assert.strictEqual(r.data.role, 'DEVELOPER');
    assert.ok(f.calls[0].url.endsWith('/api/v1/auth/me'));
    assert.strictEqual(f.calls[0].opts.headers['X-Actor-Token'], 'secret-tk');
    assert.strictEqual(f.calls[0].opts.headers['Authorization'], undefined, '鉴权头必须是 X-Actor-Token 而非 Bearer');
    assert.ok(f.calls[0].url.indexOf('secret-tk') < 0, 'token 不得出现在 URL');
  });

  await ok('Token 登录为验证式：设 token 调 /auth/me，成功保留失败还原', async function () {
    const okFetch = fakeFetch(function () { return resp(200, { role: 'DEVELOPER' }); });
    const api1 = Api.createApiClient({ fetch: okFetch });
    const r1 = await api1.loginWithToken('typed-tk');
    assert.strictEqual(r1.ok, true);
    assert.strictEqual(api1.getToken(), 'typed-tk');
    assert.ok(okFetch.calls[0].url.endsWith('/api/v1/auth/me'));
    assert.strictEqual(okFetch.calls[0].opts.headers['X-Actor-Token'], 'typed-tk');

    const badFetch = fakeFetch(function () { return resp(401, { error: 'bad' }); });
    const api2 = Api.createApiClient({ fetch: badFetch, token: 'keep-tk' });
    const r2 = await api2.loginWithToken('wrong');
    assert.strictEqual(r2.ok, false);
    assert.strictEqual(api2.getToken(), 'keep-tk');
  });

  await ok('不存在 /auth/login：login 绝不 POST /auth/login', async function () {
    const f = fakeFetch(function () { return resp(200, { role: 'DEVELOPER' }); });
    const api = Api.createApiClient({ fetch: f });
    await api.loginWithToken('tk');
    assert.ok(f.calls.every(function (c) { return !/\/auth\/login$/.test(c.url); }), '不得调用不存在的 /auth/login');
  });

  await ok('bootstrap 走 POST /api/v1/auth/bootstrap 并写入 token', async function () {
    const f = fakeFetch(function () { return resp(200, { actor: { id: 'a1' }, token: 'boot-tk' }); });
    const api = Api.createApiClient({ fetch: f });
    const r = await api.bootstrap('gov');
    assert.strictEqual(r.ok, true);
    assert.ok(f.calls[0].url.endsWith('/api/v1/auth/bootstrap'));
    assert.strictEqual(f.calls[0].opts.method, 'POST');
    assert.strictEqual(api.getToken(), 'boot-tk');
  });

  await ok('立案 POST /api/v1/intents（非 /projects/{id}/intents）', async function () {
    const f = fakeFetch(function () { return resp(200, { task: { id: 't1' } }); });
    const api = Api.createApiClient({ fetch: f, token: 'tk' });
    await api.createIntent('P-1', '帮我做个功能');
    assert.ok(/\/api\/v1\/intents$/.test(f.calls[0].url), '立案必须 POST /intents');
    assert.ok(f.calls[0].url.indexOf('/projects/P-1/intents') < 0);
    const body = JSON.parse(f.calls[0].opts.body);
    assert.strictEqual(body.project_id, 'P-1');
    assert.strictEqual(body.intent_text, '帮我做个功能');
  });

  await ok('发消息 POST /api/v1/projects/{id}/router/messages', async function () {
    const f = fakeFetch(function () { return resp(200, { event_id: 'EVT-1' }); });
    const api = Api.createApiClient({ fetch: f, token: 'tk' });
    await api.sendMessage('P-1', { conversation_ref: 'c1', visibility_scope: 'personal_private', event_type: 'chat', payload_ref: 'chat:1', payload_sha256: 'abc' });
    assert.ok(/\/api\/v1\/projects\/P-1\/router\/messages$/.test(f.calls[0].url));
    assert.strictEqual(f.calls[0].opts.method, 'POST');
  });

  await ok('会话消息 GET /api/v1/workbench/conversations/{id}/messages?after_seq=', async function () {
    const f = fakeFetch(function () { return resp(200, { messages: [] }); });
    const api = Api.createApiClient({ fetch: f, token: 'tk' });
    await api.listMessages('C-9', 5);
    assert.ok(/\/api\/v1\/workbench\/conversations\/C-9\/messages\?after_seq=5$/.test(f.calls[0].url));
    assert.strictEqual(f.calls[0].opts.method, 'GET');
  });

  await ok('验收 POST /api/v1/tasks/{id}/acceptance-reviews 透传 CommandEvidence 全字段', async function () {
    const f = fakeFetch(function () { return resp(200, { review_id: 'R-1' }); });
    const api = Api.createApiClient({ fetch: f, token: 'tk' });
    const evidence = {
      command: 'pytest', exit_code: 0, working_dir: '.',
      output_summary: '128 passed', env_summary: 'Python 3.14 / SQLite',
      started_at: '2026-01-01T00:00:00+00:00', finished_at: '2026-01-01T00:00:05+00:00'
    };
    await api.submitAcceptance('T-1', { revision_id: 'r', revision_no: 1, attempt_id: 'a', base_sha: 'b', head_sha: 'h', branch_name: 'br', verdict: 'passed', commands: [evidence] });
    assert.ok(/\/api\/v1\/tasks\/T-1\/acceptance-reviews$/.test(f.calls[0].url));
    assert.strictEqual(f.calls[0].opts.method, 'POST');
    const body = JSON.parse(f.calls[0].opts.body);
    const cmd = body.commands[0];
    assert.strictEqual(cmd.command, 'pytest');
    assert.strictEqual(cmd.exit_code, 0);
    assert.strictEqual(cmd.working_dir, '.');
    assert.strictEqual(cmd.output_summary, '128 passed');
    assert.strictEqual(cmd.env_summary, 'Python 3.14 / SQLite');
    assert.strictEqual(cmd.started_at, '2026-01-01T00:00:00+00:00');
    assert.strictEqual(cmd.finished_at, '2026-01-01T00:00:05+00:00');
  });

  await ok('loginWithToken 验证期间不提前写全局 token（防并发串 token）', async function () {
    let during = null;
    let api;
    const f = fakeFetch(function () { during = api.getToken(); return resp(200, { role: 'DEVELOPER' }); });
    api = Api.createApiClient({ fetch: f, token: 'existing-tk' });
    const r = await api.loginWithToken('new-tk');
    assert.strictEqual(r.ok, true);
    assert.strictEqual(during, 'existing-tk', '请求验证期间全局 token 不得被提前改写');
    assert.strictEqual(api.getToken(), 'new-tk', '验证成功后才提交新 token');
  });

  await ok('回滚 POST /api/v1/projects/{id}/release-rollbacks', async function () {
    const f = fakeFetch(function () { return resp(200, { rollback_id: 'RB-1' }); });
    const api = Api.createApiClient({ fetch: f, token: 'tk' });
    await api.rollback('P-1', { target_build_id: 'B-1', target_env: 'staging', rollback_reason: '原因足够长八个字', rollback_ref: 'ref:1' });
    assert.ok(/\/api\/v1\/projects\/P-1\/release-rollbacks$/.test(f.calls[0].url));
    assert.ok(f.calls[0].url.indexOf('/tasks/T') < 0);
  });

  await ok('找人接手 POST /api/v1/tasks/{id}/ownership', async function () {
    const f = fakeFetch(function () { return resp(200, { ok: true }); });
    const api = Api.createApiClient({ fetch: f, token: 'tk' });
    await api.reassign('T-1', { mode: 'transfer', expected_owner_version: 2, target_owner_id: 'A-2', reason: '转交' });
    assert.ok(/\/api\/v1\/tasks\/T-1\/ownership$/.test(f.calls[0].url));
  });

  await ok('任务图谱 GET /api/v1/tasks/{id}/graph', async function () {
    const f = fakeFetch(function () { return resp(200, { nodes: [] }); });
    const api = Api.createApiClient({ fetch: f, token: 'tk' });
    await api.taskGraph('T-1', { maxDepth: 4, includeReferences: true });
    assert.ok(/\/api\/v1\/tasks\/T-1\/graph\?max_depth=4&include_references=true$/.test(f.calls[0].url));
  });

  await ok('请求过程不把 token 打印到控制台', async function () {
    const f = fakeFetch(function () { return resp(200, { ok: true }); });
    const api = Api.createApiClient({ fetch: f, token: 'leak-check-tk' });
    const orig = console.log;
    const logged = [];
    console.log = function () { logged.push(Array.prototype.slice.call(arguments).join(' ')); };
    try { await api.me(); } finally { console.log = orig; }
    assert.ok(logged.every(function (x) { return String(x).indexOf('leak-check-tk') < 0; }), '控制台不得出现 token');
  });

  await ok('HTTP 错误不抛异常，返回结构化 ok=false', async function () {
    const f = fakeFetch(function () { return resp(403, { error: 'forbidden' }); });
    const api = Api.createApiClient({ fetch: f, token: 'tk' });
    const r = await api.taskEvents('t1');
    assert.strictEqual(r.ok, false);
    assert.strictEqual(r.status, 403);
  });

  if (process.exitCode) {
    console.error('R1_MODULES_TEST EXIT=1 passed=' + passed);
  } else {
    console.log('R1_MODULES_TEST ALL_PASS passed=' + passed);
  }
}

main().catch(function (err) {
  console.error('R1_MODULES_TEST CRASH :: ' + (err && err.stack || err));
  process.exitCode = 1;
});
