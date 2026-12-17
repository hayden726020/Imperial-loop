'use strict';
/* R1 返工多轮 app 装配层 Node 回归：显隐同步、视图/受限切换、写操作入参守卫、抽屉真互斥、
 * 成果人话状态、Token 未知不记 0、主按钮绑定、单视图登录、CommandEvidence 七字段、
 * Bug 上下文/一键接线、Escape 还焦点、空任务五步中性态；
 * 第 3 轮新增：loadTasks 真实接 delivery-center + renderOutcomes 点击发验收；bugOneClick 缺凭据非静默；
 * submitBugReport 前置校验不发请求；受限登录接 bug-center 渲染并回填 res-*；inbox 空态/徽章同步与 later 诚实文案。
 * 纯离线，无网络。 */
const fs = require('fs');
const vm = require('vm');

const appPath = process.argv[2];
if (!appPath) { process.stdout.write(JSON.stringify({ ok: false, error: 'missing app.js path' })); process.exit(1); }
const vmPath = appPath.replace(/app\.js$/, 'view_model.js');

function makeEl(tag) {
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    _handlers: {},
    children: [],
    dataset: {},
    _attrs: {},
    hidden: false,
    value: '',
    textContent: '',
    _focused: false,
    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
    removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); return c; },
    get firstChild() { return this.children[0] || null; },
    setAttribute(k, v) { this._attrs[k] = String(v); if (k === 'id') this.id = String(v); },
    removeAttribute(k) { delete this._attrs[k]; },
    getAttribute(k) { return k in this._attrs ? this._attrs[k] : null; },
    addEventListener(ev, fn) { (this._handlers[ev] = this._handlers[ev] || []).push(fn); },
    dispatch(ev, arg) { (this._handlers[ev] || []).forEach((fn) => fn(arg || {})); },
    focus() { this._focused = true; }
  };
  const set = new Set();
  el.classList = {
    add(...c) { c.forEach((x) => set.add(x)); },
    remove(...c) { c.forEach((x) => set.delete(x)); },
    toggle(c, force) {
      if (force === undefined) { if (set.has(c)) { set.delete(c); return false; } set.add(c); return true; }
      if (force) { set.add(c); return true; } set.delete(c); return false;
    },
    contains(c) { return set.has(c); }
  };
  Object.defineProperty(el, 'className', {
    get() { return Array.from(set).join(' '); },
    set(v) { set.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((x) => set.add(x)); }
  });
  return el;
}

const els = {};
const INIT_HIDDEN = { 'detail-root': true, 'bug-retest-pro-detail': true, 'outcome-rollback-detail': true, 'pro-detail': true };
function getEl(id) {
  if (!els[id]) {
    const e = makeEl('div'); e.id = id;
    if (INIT_HIDDEN[id]) { e.hidden = true; e.classList.add('hidden'); }
    els[id] = e;
  }
  return els[id];
}

const VIEWS = {};
['workbench', 'team', 'inbox', 'tasks', 'console', 'restricted', 'governance'].forEach((k) => {
  const e = makeEl('section'); e.setAttribute('data-view', k); e.dataset.view = k; VIEWS[k] = e;
});
const NAVS = ['workbench', 'team', 'inbox', 'tasks', 'console'].map((k) => {
  const e = makeEl('button'); e.dataset.nav = k; e.dataset.view = k; e.setAttribute('data-nav', k); return e;
});
const DPANES = ['effect', 'code', 'trace'].map((k) => { const e = makeEl('section'); e.setAttribute('data-pane', k); return e; });
const CPANES = ['compute', 'agent', 'perm', 'sec'].map((k) => { const e = makeEl('section'); e.setAttribute('data-pane', k); return e; });

function storage() { const m = {}; return { getItem(k) { return k in m ? m[k] : null; }, setItem(k, v) { m[k] = String(v); }, removeItem(k) { delete m[k]; } }; }

const document = {
  getElementById: getEl,
  querySelector(sel) { return String(sel).indexOf('pro-detail') >= 0 ? getEl('pro-detail') : null; },
  querySelectorAll(sel) {
    if (sel === '.view[data-view]') return Object.keys(VIEWS).map((k) => VIEWS[k]);
    if (sel === '.nav-tab' || sel === '.nav-item[data-nav]' || sel === '[data-nav]') return NAVS;
    if (sel === '.drawer-pane') return DPANES;
    if (sel === '.cpane') return CPANES;
    return [];
  },
  createElement(t) { return makeEl(t); },
  documentElement: { dataset: {} },
  body: makeEl('body'),
  activeElement: makeEl('body'),
  addEventListener() {}
};

const sandbox = {
  console, JSON, Object, Array, Map, Set, String, Number, Boolean, Math, Date, Promise, Error,
  document, localStorage: storage(), sessionStorage: storage()
};
sandbox.window = sandbox; sandbox.globalThis = sandbox;
sandbox.getEl = getEl;
sandbox.VIEWS = VIEWS;
sandbox.getSelection = function () { return null; };
sandbox.confirm = function () { return true; };
sandbox.prompt = function () { return null; };
sandbox.navigator = {};
sandbox.fetch = function () { return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve({}); } }); };
vm.createContext(sandbox);

try {
  vm.runInContext(fs.readFileSync(vmPath, 'utf8'), sandbox, { filename: 'view_model.js' });
} catch (e) { /* view_model optional; fallbacks cover it */ }

const src = fs.readFileSync(appPath, 'utf8');
const checks = `
function textOf(el){ var s=''; function walk(n){ if(!n) return; s+=String(n.textContent||''); (n.children||[]).forEach(walk); } walk(el); return s; }
function findOutcome(el, action){ var hit=null; (function walk(n){ (n.children||[]).forEach(function(c){ if(c.dataset && c.dataset.outcomeAction===action) hit=c; walk(c); }); })(el); return hit; }
var __DELIVERY_ITEM = {
  delivery_id:'DELIV-1', project_id:'P1', task_id:'TASK-A',
  artifact_ref:'feat/x@hhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhh',
  build_ref:'BUILD-1',
  source_revision:{
    base_sha:'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
    head_sha:'hhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhh',
    revision_id:'REV-1', revision_no:1
  },
  plain_summary:'本次交付改了两个文件。',
  try_entry:{delivery_id:'DELIV-1', head_sha:'hhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhh'},
  unavailable_reason:null,
  risk_plain_warning:'',
  evidence_refs:[{kind:'delivery', ref:'sha-1'}],
  diff_stat:{changed_files:2, file_list:['a.py','b.py']},
  machine_status_badge:'2 个文件变更 · 自动检查 1/1 通过 · 合并门禁 待评估',
  delivery_detail:{
    branch_name:'feat/x', worktree_ref:'wt-1',
    base_sha:'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
    head_sha:'hhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhh',
    pr_number:null, pr_url:null, delivery_id:'DELIV-1'
  },
  review:{review_layer_results:[], acceptance_reviews:[]},
  ci:{checks:[], remote:[]},
  merge_gate:{approvals:[], records:[]},
  release_history:{builds:[{build_id:'BUILD-1'}],approvals:[],deployments:[],rollbacks:[],active_releases:[]},
  multimodule:{module_rules:[], delivery_snapshots:[]},
  recovery_chain:{lease_handoffs:[],session_handoff_packets:[],release_rollbacks:[]}
};
var __DELIVERY_NO_CMD = {
  delivery_id:'DELIV-NO-CMD', project_id:'P1', task_id:'TASK-B',
  source_revision:{
    base_sha:'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
    head_sha:'hhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhh',
    revision_id:'REV-2', revision_no:1
  },
  plain_summary:'缺少命令证据的交付。',
  try_entry:{delivery_id:'DELIV-NO-CMD', head_sha:'hhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhh'},
  delivery_detail:{branch_name:'feat/y', delivery_id:'DELIV-NO-CMD'}
};
var __CASE_ITEM = {
  case_id:'CASE-1', project_id:'P1', title:'登录页按钮错位', status:'retesting', module_key:'login',
  current_fix_task_id:'FIX-9', version:2, target_env:'staging',
  latest_retest:{retest_id:'RT-1', bug_case_id:'CASE-1', fix_task_id:'FIX-9', target_env:'staging', verdict:'failed'}
};
var __calls = [];
globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET'; __calls.push({path:p, method:m, body:o&&o.body});
  var body = {};
  if (p.indexOf('/auth/me')>=0) body = {actor_type:'governance_owner', name:'A', gui_capabilities:[]};
  else if (p.indexOf('/delivery-center')>=0) body = {items:[__DELIVERY_ITEM], total:1};
  else if (p.indexOf('/git-deliveries/DELIV-1')>=0) body = {delivery:{
    delivery_id:'DELIV-1', project_id:'P1', task_id:'TASK-A', revision_id:'REV-1', revision_no:1,
    attempt_id:'ATT-1', base_sha:'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
    head_sha:'hhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhh', branch_name:'feat/x'
  }};
  else if (p.indexOf('/git-deliveries/DELIV-NO-CMD')>=0) body = {delivery:{
    delivery_id:'DELIV-NO-CMD', project_id:'P1', task_id:'TASK-B', revision_id:'REV-2', revision_no:1,
    attempt_id:'ATT-NO-CMD', base_sha:'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
    head_sha:'hhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhhh', branch_name:'feat/y'
  }};
  else if (p.indexOf('/attempts/ATT-1')>=0) body = {
    id:'ATT-1', task_id:'TASK-A', revision_id:'REV-1', status:'succeeded',
    evidence:{commands:[{command:'npm test',working_dir:'/w',exit_code:0,output_summary:'ok',env_summary:'node20',started_at:'2026-12-17T00:00:00Z',finished_at:'2026-12-17T00:00:05Z'}]}
  };
  else if (p.indexOf('/attempts/ATT-NO-CMD')>=0) body = {
    id:'ATT-NO-CMD', task_id:'TASK-B', revision_id:'REV-2', status:'succeeded', evidence:{}
  };
  else if (p.indexOf('/bug-center')>=0) body = {items:[__CASE_ITEM], total:1};
  else if (p.indexOf('/todo-center')>=0) body = {items:[], total:0};
  else if (p.indexOf('/projects')>=0 && m==='GET') body = [];
  else if (p.indexOf('/bug-cases/')>=0 && p.indexOf('/retests')>=0) body = {retest_id:'RT-NEW'};
  else if (p.indexOf('/acceptance-reviews')>=0) body = {ok:true};
  return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve(body);}});
};
function callsBy(m,frag){ return __calls.filter(function(c){ return c.method===m && c.path.indexOf(frag)>=0; }); }
function ticks(n){ var p=Promise.resolve(); for (var i=0;i<n;i++) p=p.then(function(){}); return p; }
globalThis.__RUN = (async function(){
  var out = {};
  out.hiddenFalse = (function(){ var e=getEl('probe'); setVisible(e,false); return e.hidden===true && e.classList.contains('hidden'); })();
  out.hiddenTrue = (function(){ var e=getEl('probe2'); setVisible(e,true); return e.hidden===false && !e.classList.contains('hidden'); })();
  state.token = 'tok'; getEl('token-input').value = 'tok';
  await login();
  var visibleAfterLogin = Object.keys(VIEWS).filter(function(k){ return VIEWS[k].hidden===false; });
  out.loginVisibleCount = visibleAfterLogin.length;
  out.loginVisibleView = visibleAfterLogin[0];
  out.loginRestricted = state.restrictedTester;
  switchView('tasks');
  out.taskVisible = VIEWS.tasks.hidden===false && !VIEWS.tasks.classList.contains('hidden');
  out.workbenchHiddenOnTasks = VIEWS.workbench.hidden===true;
  var hiddenNav = applyGuiCapabilities(['bug-read']);
  out.restrictedHiddenLen = hiddenNav.length;
  out.restrictedTester = state.restrictedTester;
  out.workbenchHiddenOnRestricted = VIEWS.workbench.hidden===true;
  out.resNavVisible = getEl('nav-restricted').hidden===false;
  applyGuiCapabilities([]);
  var visRestore = Object.keys(VIEWS).filter(function(k){ return VIEWS[k].hidden===false; });
  out.restoreVisibleCount = visRestore.length;
  out.restoreVisibleView = visRestore[0];
  out.payloadNull = buildAcceptancePayload({id:'T'}, true) === null;
  var partial = buildAcceptancePayload({id:'T',revision_id:'R',revision_no:2,attempt_id:'A',base_sha:'b',head_sha:'h',branch_name:'br',commands:[{command:'x'}]}, true);
  out.payloadMissingFieldsNull = partial === null;
  var fullCmd = {command:'npm test',working_dir:'/w',exit_code:0,output_summary:'ok',env_summary:'node20',started_at:'t0',finished_at:'t1'};
  var p = buildAcceptancePayload({id:'T',revision_id:'R',revision_no:2,attempt_id:'A',base_sha:'b',head_sha:'h',branch_name:'br',commands:[fullCmd]}, true);
  out.payloadOk = !!(p && p.verdict==='passed' && p.commands.length===1 && p.commands[0].working_dir==='/w' && p.revision_no===2 && p.revision_id==='R');
  out.tokenNull = tokenText(null);
  out.tokenNum = tokenText(1200);
  out.fnRunBug = typeof runBugOneClick==='function';
  out.fnSubmitNew = typeof submitNewItem==='function';
  out.fnPause = typeof pauseTask==='function';
  out.fnResume = typeof resumeTask==='function';
  out.fnReassign = typeof doReassign==='function';
  out.fnSetActiveBugCase = typeof setActiveBugCase==='function';
  openDrawer({id:'T',title:'T'});
  openConsoleDrawer('token');
  out.detailHiddenWhenConsole = getEl('detail-root').hidden===true;
  out.consoleVisible = getEl('console-drawer').hidden===false;
  openNewDrawer();
  out.consoleHiddenWhenNew = getEl('console-drawer').hidden===true;
  out.newVisible = getEl('new-drawer').hidden===false;
  if (typeof closeNewDrawer==='function') closeNewDrawer();
  out.hoDoing = humanOutcomeState({lifecycle_status:'running'});
  out.hoPrepare = humanOutcomeState({lifecycle_status:'draft'});
  out.hoPaused = humanOutcomeState({lifecycle_status:'paused'});
  out.hoAwait = humanOutcomeState({lifecycle_status:'awaiting_acceptance'});
  out.hoAccepted = humanOutcomeState({lifecycle_status:'accepted'});
  out.hoPassed = humanOutcomeState({review:{acceptance_reviews:[{verdict:'passed'}]}});
  renderResourcesAccounts({accounts:[{account_id:'A',account_key:'a',status:'active',credential_present:false,quota:{}}]});
  out.accountsText = textOf(getEl('resources-accounts'));
  renderTokenBoard({session_budget:{sessions:[{session_id:'S',source:'unknown',value:null}]},account_quota:{accounts:[{account_key:'a',source:'unknown',value:null}]}});
  out.tokenBoardText = textOf(getEl('resources-token-board'));
  document.activeElement = getEl('opener-console');
  openConsoleDrawer('token');
  handleShortcut({key:'Escape'});
  out.escapeConsoleHidden = getEl('console-drawer').hidden===true && getEl('console-drawer').classList.contains('hidden');
  out.escapeConsoleFocusReturned = getEl('opener-console')._focused===true;
  document.activeElement = getEl('opener-new');
  openNewDrawer();
  handleShortcut({key:'Escape'});
  out.escapeNewHidden = getEl('new-drawer').hidden===true && getEl('new-drawer').classList.contains('hidden');
  out.escapeNewFocusReturned = getEl('opener-new')._focused===true;
  state.activeTask = null;
  renderCanvas();
  var axis = getEl('canvas-axis');
  out.canvasEmptyAllNeutral = axis.children.every(function(c){ var cn=String(c.className||''); return cn.indexOf('done')<0 && cn.indexOf('doing')<0; }) && axis.children.length===5;
  if (typeof setActiveBugCase==='function') {
    setActiveBugCase({case_id:'CASE-1', version:3, latest_retest:{retest_id:'RT-1', verdict:'passed'}});
    out.bugActiveCaseId = state.activeBugCaseId;
    out.bugActiveRetestId = state.activeRetestId;
    out.bugActiveVersion = state.activeBugCaseVersion;
  } else { out.bugActiveCaseId=''; out.bugActiveRetestId=''; out.bugActiveVersion=null; }

  /* ---------- P1-2(a) 缺凭据非静默：不预填隐藏输入 ---------- */
  state.projectId = 'P1';
  state.activeBugCaseId = 'CASE-1'; state.activeBugCaseVersion = 3; state.activeRetestId = 'RT-1';
  getEl('bug-retest-fix-task').value = '';
  getEl('bug-retest-evidence-sha').value = '';
  getEl('bug-retest-pro-detail').hidden = true; getEl('bug-retest-pro-detail').classList.add('hidden');
  clearError();
  var beforeNegClose = callsBy('POST','/close').length;
  var closeNeg = await runBugOneClick('close');
  out.bugCloseNegReturn = closeNeg === false;
  out.bugCloseNegNoCall = callsBy('POST','/close').length === beforeNegClose;
  out.bugCloseNegPanelOpen = getEl('bug-retest-pro-detail').hidden === false;
  out.bugCloseNegBanner = String(getEl('error-banner').textContent||'').trim().length > 0;

  /* ---------- P1-2(b) submitBugReport 前置校验 ---------- */
  getEl('bug-report-module').value = '';
  getEl('bug-report-symptom').value = '';
  clearError();
  var beforeReport = callsBy('POST','/bug-reports').length;
  var repNeg = await submitBugReport({preventDefault:function(){}});
  out.reportNegReturn = repNeg === false;
  out.reportNegNoCall = callsBy('POST','/bug-reports').length === beforeReport;
  out.reportNegBanner = String(getEl('error-banner').textContent||'').trim().length > 0;

  /* ---------- Bug 一键关闭/重开正向（完全通过 setActiveBugCase 读真实 retest_id，不手写 state.activeRetestId） ---------- */
  setActiveBugCase({case_id:'CASE-1', version:3, current_fix_task_id:'FIX-1', target_env:'staging', latest_retest:null});
  getEl('bug-retest-fix-task').value = 'FIX-1';
  getEl('bug-retest-evidence-sha').value = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
  getEl('bug-retest-env').value = 'staging';
  var beforeClose = callsBy('POST','/close').length;
  var closeNoRetest = await runBugOneClick('close');
  out.bugCloseBlockedNoRetest = (closeNoRetest===false) && (callsBy('POST','/close').length===beforeClose);
  setActiveBugCase(__CASE_ITEM);
  out.activeRetestFromReal = state.activeRetestId;
  var closeOk = await runBugOneClick('close');
  var closeCalls = callsBy('POST','/close');
  out.bugCloseRequest = closeOk===true && closeCalls.length===beforeClose+1 && (function(){ var b=JSON.parse(String(closeCalls[closeCalls.length-1].body||'{}')); return b.retest_id==='RT-1' && b.fix_task_id==='FIX-1' && typeof b.expected_version==='number' && !!b.target_env; })();
  getEl('bug-retest-evidence').value = '短';
  var beforeReopen = callsBy('POST','/reopen').length;
  var reopenShort = await runBugOneClick('reopen');
  out.bugReopenBlockedShortReason = (reopenShort===false) && (callsBy('POST','/reopen').length===beforeReopen);
  getEl('bug-retest-evidence').value = '这次修复仍然有问题需要继续改';
  var reopenOk = await runBugOneClick('reopen');
  var reopenCalls = callsBy('POST','/reopen');
  out.bugReopenRequest = reopenOk===true && reopenCalls.length===beforeReopen+1 && (function(){ var b=JSON.parse(String(reopenCalls[reopenCalls.length-1].body||'{}')); return typeof b.expected_version==='number' && String(b.reason).trim().length>=8; })();

  /* ---------- P1-1 真实 _p7s6_delivery_item 形状 loadTasks 接 delivery-center → git-deliveries → attempts → acceptance-reviews ---------- */
  state.projectId = 'P1';
  var beforeDC = callsBy('GET','/delivery-center').length;
  var beforeGD = callsBy('GET','/git-deliveries/DELIV-1').length;
  var beforeAtt = callsBy('GET','/attempts/ATT-1').length;
  await loadTasks();
  out.loadTasksFetchesDelivery = callsBy('GET','/delivery-center').length === beforeDC + 1;
  out.outcomeRenderedFromLoad = getEl('outcome-list').children.length >= 1;
  var acceptBtn = findOutcome(getEl('outcome-list'), 'accept');
  var beforeAccept = callsBy('POST','/acceptance-reviews').length;
  if (acceptBtn) acceptBtn.dispatch('click', {});
  await ticks(16);
  var acceptCalls = callsBy('POST','/acceptance-reviews');
  out.acceptFetchedGitDelivery = callsBy('GET','/git-deliveries/DELIV-1').length === beforeGD + 1;
  out.acceptFetchedAttempt = callsBy('GET','/attempts/ATT-1').length === beforeAtt + 1;
  out.acceptOutcomeRequest = acceptCalls.length===beforeAccept+1 && (function(){ var b=JSON.parse(String(acceptCalls[acceptCalls.length-1].body||'{}')); return b.verdict==='passed' && b.attempt_id==='ATT-1' && b.commands && b.commands.length===1 && b.commands[0].working_dir==='/w'; })();
  /* P1-1 负向：真实 delivery 对应的 attempt 无合法 commands 时阻断、不发验收、给错误提示 */
  clearError();
  var beforeNoCmdAccept = callsBy('POST','/acceptance-reviews').length;
  var noCmdRet = await submitOutcomeReview(__DELIVERY_NO_CMD, true);
  out.acceptMissingCmdBlocked = noCmdRet === null && callsBy('POST','/acceptance-reviews').length === beforeNoCmdAccept;
  out.acceptMissingCmdBanner = String(getEl('error-banner').textContent||'').trim().length > 0;

  /* ---------- P1-3 退回上一版真展开 #outcome-rollback-detail（hidden===false 且无 .hidden） ---------- */
  var rbDetail = getEl('outcome-rollback-detail');
  setVisible(rbDetail, false);
  rbDetail.open = false;
  var rbBtn = findOutcome(getEl('outcome-list'), 'rollback');
  if (rbBtn) rbBtn.dispatch('click', {});
  out.rollbackVisible = rbDetail.hidden === false && !rbDetail.classList.contains('hidden');
  out.rollbackOpen = rbDetail.open === true;

  /* ---------- P2-2 新建抽屉「报问题」前置 8 字校验，不发 422 ---------- */
  state.projectId = 'P1';
  getEl('new-kind').value = '报问题';
  getEl('new-desc').value = '按钮坏了';
  clearError();
  var beforeShortNew = callsBy('POST','/bug-reports').length;
  var shortNewRet = await submitNewItem();
  out.newBugShortBlocked = shortNewRet === false && callsBy('POST','/bug-reports').length === beforeShortNew;
  out.newBugShortBanner = String(getEl('error-banner').textContent||'').trim().length > 0;

  /* ---------- P1-3 受限登录接 bug-center 渲染并回填 res-* ---------- */
  state.projectId = 'P1';
  getEl('res-case-id').value = ''; getEl('res-fix-task').value = ''; getEl('res-sha').value = '';
  getEl('res-evidence').value = ''; getEl('res-evidence-sha').value = '';
  var beforeBC = callsBy('GET','/bug-center').length;
  applyGuiCapabilities(['bug-read']);
  switchView('restricted');
  await ticks(12);
  out.restrictedBugCenterFetched = callsBy('GET','/bug-center').length > beforeBC;
  out.restrictedCaseRendered = getEl('restricted-case-list').children.length >= 1;
  out.restrictedEmptyHidden = getEl('restricted-empty').hidden === true;
  out.resCaseIdFilled = String(getEl('res-case-id').value==='CASE-1');
  out.resFixFilled = String(getEl('res-fix-task').value==='FIX-9');
  getEl('res-sha').value = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
  getEl('res-evidence').value = 'evid-ref';
  getEl('res-evidence-sha').value = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
  var beforeRetest = callsBy('POST','/retests').length;
  var resOk = await resSubmit(true);
  var retestCalls = callsBy('POST','/retests');
  out.restrictedRetestRequest = resOk===true && retestCalls.length===beforeRetest+1 && (function(){ var b=JSON.parse(String(retestCalls[retestCalls.length-1].body||'{}')); return b.verdict==='passed' && b.fix_task_id==='FIX-9' && !!b.evidence_sha256; })();
  applyGuiCapabilities([]);

  /* ---------- P2-4 inbox 空态/徽章同步与 later 诚实文案 ---------- */
  renderGovernanceTodo({ items:[
    { kind:'approval', title:'a', object_id:'o1' },
    { kind:'approval', title:'b', object_id:'o2' },
    { kind:'approval', title:'c', object_id:'o3' } ], total:3 });
  out.inboxEmptyHiddenWithItems = getEl('inbox-empty').hidden === true;
  out.inboxBadgeWithItems = String(getEl('inbox-badge').textContent||'');
  renderGovernanceTodo({ items:[], total:0 });
  out.inboxEmptyShownEmpty = getEl('inbox-empty').hidden === false;
  out.inboxBadgeEmpty = String(getEl('inbox-badge').textContent||'');
  resolveInboxItem('later');
  var laterText = String(getEl('inbox-desc').textContent||'');
  out.inboxLaterHonest = laterText.indexOf('已标记') < 0 && laterText.indexOf('未提交') >= 0;

  bind();
  out.bindBugClose = (getEl('bug-oneclick-close')._handlers['click']||[]).length>0;
  out.bindBugReopen = (getEl('bug-oneclick-reopen')._handlers['click']||[]).length>0;
  out.bindNewSubmit = (getEl('new-submit')._handlers['click']||[]).length>0;
  out.bindBugReport = (getEl('bug-report-form')._handlers['submit']||[]).length>0;
  out.bindInboxApprove = (getEl('inbox-approve')._handlers['click']||[]).length>0;
  out.bindInboxLater = (getEl('inbox-later')._handlers['click']||[]).length>0;
  return out; })();
`;
try {
  vm.runInContext(src + checks, sandbox, { filename: 'app.js' });
  sandbox.__RUN.then(
    (out) => process.stdout.write(JSON.stringify({ ok: true, out })),
    (e) => process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }))
  );
} catch (e) {
  process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }));
}
