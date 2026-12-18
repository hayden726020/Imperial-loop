'use strict';
/* R2-A2 任务与交付 4 Tab + 任务中台异步门闩离线 Node 回归。
 * 真实加载 tasks_center.js + app.js（同一 vm context），fetch 桩按真实后端路由返回字段。
 * 覆盖：4 Tab 切换、下拉筛选 query、看板/流转图在途跨项目丢弃、干预在途换用户零回写、
 * 待验收面板过滤与跨视图 stale 门闩连通。纯离线，无网络。 */
const fs = require('fs');
const vm = require('vm');

const appPath = process.argv[2];
const tasksPath = process.argv[3];
if (!appPath || !tasksPath) {
  process.stdout.write(JSON.stringify({ ok: false, error: 'missing app.js/tasks_center.js path' }));
  process.exit(1);
}

class El {
  constructor(tag) {
    this.tagName = String(tag || 'div').toUpperCase();
    this.id = '';
    this.children = [];
    this.parentNode = null;
    this._classes = [];
    this.className = '';
    this.textContent = '';
    this.attributes = {};
    this.dataset = {};
    this.hidden = false;
    this.disabled = false;
    this.value = '';
    this.listeners = {};
    this.classList = {
      add: (...names) => { names.forEach((n) => { if (!this._classes.includes(n)) this._classes.push(n); }); },
      remove: (...names) => { this._classes = this._classes.filter((n) => !names.includes(n)); },
      contains: (n) => this._classes.includes(n),
      toggle: (n, force) => {
        const has = this._classes.includes(n);
        const want = force === undefined ? !has : Boolean(force);
        if (want && !has) this._classes.push(n);
        if (!want && has) this._classes = this._classes.filter((x) => x !== n);
        return want;
      }
    };
  }
  appendChild(child) { this.children.push(child); child.parentNode = this; return child; }
  removeChild(child) { this.children = this.children.filter((x) => x !== child); child.parentNode = null; return child; }
  get firstChild() { return this.children.length ? this.children[0] : null; }
  setAttribute(name, value) {
    const text = String(value);
    this.attributes[name] = text;
    if (name === 'data-testid') this.testid = text;
    if (name.startsWith('data-')) {
      const camel = name.slice(5).replace(/-([a-z])/g, (m, c) => c.toUpperCase());
      this.dataset[camel] = text;
    }
    if (name === 'id') this.id = text;
  }
  getAttribute(name) { return Object.prototype.hasOwnProperty.call(this.attributes, name) ? this.attributes[name] : null; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(type, handler) { (this.listeners[type] = this.listeners[type] || []).push(handler); }
  dispatch(type, event) { (this.listeners[type] || []).forEach((fn) => fn(event || {})); }
  focus() { this._focused = true; }
  querySelectorAll(selector) {
    const out = [];
    const walk = (root) => { (root.children || []).forEach((child) => { if (matches(child, selector)) out.push(child); walk(child); }); };
    walk(this);
    return out;
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

function matches(el, selector) {
  if (!selector) return false;
  if (selector.startsWith('#')) return el.id === selector.slice(1);
  const parsed = selector.match(/^(?:([a-zA-Z]+))?\[([a-z-]+)(?:="([^"]*)")?\]$/);
  if (!parsed) return false;
  if (parsed[1] && el.tagName !== parsed[1].toUpperCase()) return false;
  if (!Object.prototype.hasOwnProperty.call(el.attributes, parsed[2])) return false;
  if (parsed[3] !== undefined && el.attributes[parsed[2]] !== parsed[3]) return false;
  return true;
}

const els = {};
function byId(id) { if (!els[id]) { const e = new El('div'); e.id = id; els[id] = e; } return els[id]; }
const testids = {};
function byTestId(name) { if (!testids[name]) { const e = new El('span'); e.setAttribute('data-testid', name); testids[name] = e; } return testids[name]; }

const tabs = ['all', 'accept', 'bug', 'delivery'].map((key) => {
  const btn = new El('button');
  btn.setAttribute('data-tasks-tab', key);
  return btn;
});
const panes = ['all', 'accept', 'bug', 'delivery'].map((key) => {
  const pane = new El('section');
  pane.setAttribute('data-tasks-pane', key);
  return pane;
});

const documentStub = {
  getElementById: byId,
  createElement: (tag) => new El(tag),
  addEventListener() {},
  documentElement: new El('html'),
  body: new El('body'),
  activeElement: null,
  querySelector(selector) {
    const parsed = String(selector).match(/^\[data-testid="([^"]+)"\]$/);
    return parsed ? byTestId(parsed[1]) : null;
  },
  querySelectorAll(selector) {
    if (selector === '[data-tasks-tab]') return tabs;
    if (selector === '[data-tasks-pane]') return panes;
    return [];
  }
};

const sessionStore = new Map();
const runtime = { fetch: null };
const sandbox = {
  document: documentStub,
  sessionStorage: {
    getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
    setItem: (k, v) => sessionStore.set(k, String(v)),
    removeItem: (k) => sessionStore.delete(k),
    clear: () => sessionStore.clear()
  },
  localStorage: {
    getItem: () => null,
    setItem() {},
    removeItem() {}
  },
  fetch: (url, options) => runtime.fetch(url, options),
  URLSearchParams,
  console, setTimeout, clearTimeout, Math, Date, JSON, Map, Set, Promise,
  Uint8Array, Uint32Array, DataView, TextEncoder
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
sandbox.crypto = { randomUUID: () => 'req-' + Math.random().toString(16).slice(2) };
vm.createContext(sandbox);

const appSrc = fs.readFileSync(appPath, 'utf8');
const tasksSrc = fs.readFileSync(tasksPath, 'utf8');

const checks = `
function visible(el){ return el && el.hidden === false; }
function tabSelected(key){ var t=tabsFor(key); return t && t.getAttribute('aria-selected')==='true'; }
function tabsFor(key){ var out=null; document.querySelectorAll('[data-tasks-tab]').forEach(function(b){ if(b.getAttribute('data-tasks-tab')===key) out=b; }); return out; }
function paneFor(key){ var out=null; document.querySelectorAll('[data-tasks-pane]').forEach(function(p){ if(p.getAttribute('data-tasks-pane')===key) out=p; }); return out; }
function cardsUnder(id){ return document.getElementById(id).querySelectorAll('[data-task-id]'); }
function resetCenter(){
  ['task-list','workbench-list','task-board-list','task-graph-nodes','task-graph-edges','acceptance-pane'].forEach(function(id){ var e=document.getElementById(id); if(e){ clear(e); } });
  var gp=document.getElementById('task-graph-panel'); if(gp){ gp.removeAttribute('data-root-consistency-key'); }
  var ss=document.querySelector('[data-testid="state-stale"]'); if(ss){ ss.hidden=true; ss.classList.add('hidden'); }
  var sm=document.getElementById('task-board-summary'); if(sm){ sm.textContent='任务中台就绪。'; }
  state.token='tok'; state.projectId='P1'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'}; state.view='tasks';
  state.activeGraph=null; state.current=null; state.taskSnapshots={}; state.staleTaskIds={};
  state.isStale=false; state.staleReason=''; state.allTasks=[]; state.tasks=[]; state.boardTasks=[];
}

globalThis.__RUN = (async function(){
  var out = {};
  state.token='tok'; state.projectId='P1'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'}; state.view='tasks';
  state.restrictedTester=false; state.boardTasks=[]; state.taskSnapshots={}; state.staleTaskIds={};
  state.isStale=false; state.staleReason=''; state.current=null; state.allTasks=[]; state.tasks=[]; state.activeGraph=null;

  /* 1. 4 Tab：默认全部任务，逐个切换真实联动 pane 与 aria-selected */
  bindTasksCenter();
  out.tabDefaultAll = visible(paneFor('all')) && !visible(paneFor('accept')) && tabSelected('all');
  paneFor('accept').hidden = true;
  tabsFor('accept').dispatch('click', {});
  out.tabAccept = visible(paneFor('accept')) && !visible(paneFor('all')) && tabSelected('accept');
  tabsFor('bug').dispatch('click', {});
  out.tabBug = visible(paneFor('bug')) && !visible(paneFor('accept')) && tabSelected('bug');
  tabsFor('delivery').dispatch('click', {});
  out.tabDelivery = visible(paneFor('delivery')) && !visible(paneFor('bug')) && tabSelected('delivery');
  tabsFor('all').dispatch('click', {});

  /* 2. 下拉筛选：change 真实触发 task-board 查询并携带 query */
  var filterCalls = [];
  var realFetch = globalThis.fetch;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/task-board')>=0){ filterCalls.push(p); return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({tasks:[]});}}); }
    return realFetch(u,o);
  };
  document.getElementById('task-filter-status').value='running';
  document.getElementById('task-filter-status').dispatch('change', {});
  await new Promise(function(r){setTimeout(r,30);});
  document.getElementById('task-filter-priority').value='urgent';
  document.getElementById('task-filter-priority').dispatch('change', {});
  await new Promise(function(r){setTimeout(r,30);});
  out.filterCalled = filterCalls.length >= 2;
  out.filterStatusQuery = filterCalls.some(function(p){ return p.indexOf('status=running')>=0; });
  out.filterPriorityQuery = filterCalls.some(function(p){ return p.indexOf('priority=urgent')>=0; });

  /* 3. 看板在途跨项目：旧回包不得写 state/DOM */
  var boardRelease = null;
  var boardGate = new Promise(function(r){ boardRelease = r; });
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/projects/P-OLD/task-board')>=0) return boardGate.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve({tasks:[{task_id:'TASK-OLD',title:'旧项目任务',current_revision_no:1,lifecycle_status:'running'}]});}}; });
    if(p.indexOf('/task-board')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({tasks:[]});}});
    if(p.indexOf('/todo-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[],counts:{},total:0,timeout_auto_approve:false});}});
    return realFetch(u,o);
  };
  state.projectId='P-OLD';
  state.view='inbox';
  var pendingBoard = loadTaskBoard();
  switchProject('P-B');
  boardRelease();
  await pendingBoard;
  out.boardStaleNoState = (state.boardTasks||[]).length === 0;
  out.boardStaleNoDom = cardsUnder('task-board-list').length === 0;

  /* 4. 流转图在途跨项目：旧图根不得覆写 activeGraph/root key */
  var graphRelease = null;
  var graphGate = new Promise(function(r){ graphRelease = r; });
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/graph')>=0) return graphGate.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve({root_task_id:'TASK-OLD',root_consistency_key:{task_id:'TASK-OLD',current_revision_no:1,lifecycle_status:'running'},nodes:[{node_type:'task',task_id:'TASK-OLD',current_revision_no:1,lifecycle_status:'running'}],edges:[]});}}; });
    if(p.indexOf('/task-board')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({tasks:[]});}});
    if(p.indexOf('/todo-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[],counts:{},total:0,timeout_auto_approve:false});}});
    return realFetch(u,o);
  };
  state.projectId='P-OLD'; state.activeGraph=null; state.view='inbox';
  state.isStale=false; state.staleReason=''; state.taskSnapshots={};
  var pendingGraph = loadTaskGraph('TASK-OLD');
  switchProject('P-C');
  graphRelease();
  await pendingGraph;
  out.graphStaleNoActive = state.activeGraph === null;
  out.graphStaleNoRoot = !document.getElementById('task-graph-panel').getAttribute('data-root-consistency-key');
  out.graphStaleNoNode = cardsUnder('task-graph-nodes').length === 0;

  /* 5. 干预在途换用户：2xx 不得写回新用户，也不得续发图请求 */
  var pauseRelease = null;
  var pauseGate = new Promise(function(r){ pauseRelease = r; });
  var afterPauseCalls = [];
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/pause')>=0) return pauseGate.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-OLD',task_id:'TASK-OLD',current_revision_no:2,lifecycle_status:'paused',version:2,cancellation_state:'none'}});}}; });
    afterPauseCalls.push(p);
    return realFetch(u,o);
  };
  state.token='tok-jia'; state.projectId='P-OLD'; state.actor={actor_id:'AGT-JIA',actor_type:'developer'};
  state.isStale=false; state.staleReason=''; state.current={id:'TASK-OLD',version:1,current_revision_no:1,lifecycle_status:'running',cancellation_state:'none'};
  state.taskSnapshots={}; state.staleTaskIds={}; state.allTasks=[]; state.tasks=[]; state.boardTasks=[];
  sessionStorage.clear();
  var pendingPause = submitTaskIntervention('pause', state.current);
  logout();
  state.token='tok-yi'; state.actor={actor_id:'AGT-YI',actor_type:'developer'}; state.projectId='P-YI';
  pauseRelease();
  var pauseRet = await pendingPause;
  out.pauseStaleReturn = pauseRet === false;
  out.pauseStaleNoCurrent = state.current === null;
  out.pauseStaleNoAllTasks = (state.allTasks||[]).length === 0;
  out.pauseStaleNoFollowup = afterPauseCalls.length === 0;

  /* 6. 待验收面板：仅 awaiting_acceptance/test_passed 进入，其余过滤 */
  state.boardTasks=[{task_id:'T-A',title:'待验收甲',current_revision_no:2,lifecycle_status:'awaiting_acceptance'},
                    {task_id:'T-B',title:'进行中乙',current_revision_no:1,lifecycle_status:'running'}];
  refreshAcceptancePane();
  var acceptCards = cardsUnder('acceptance-pane');
  out.acceptCount = acceptCards.length;
  out.acceptStatus = acceptCards.length ? acceptCards[0].getAttribute('data-status') : '';
  out.acceptEmptyHidden = document.getElementById('acceptance-empty').hidden === true;
  out.acceptRevision = acceptCards.length ? acceptCards[0].getAttribute('data-revision-no') : '';

  /* 7. loadTasks 与 loadTaskBoard 并发：各自请求序号不得互杀 */
  var tasksRelease = null;
  var tasksGate = new Promise(function(r){ tasksRelease = r; });
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/projects/P1/tasks')>=0) return tasksGate.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve([{id:'TASK-A',title:'甲',current_revision_no:1,lifecycle_status:'running'},{id:'TASK-B',title:'乙',current_revision_no:1,lifecycle_status:'running'}]);}}; });
    if(p.indexOf('/delivery-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    if(p.indexOf('/bug-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    if(p.indexOf('/task-board')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({tasks:[{task_id:'TASK-BOARD',title:'看板卡',current_revision_no:1,lifecycle_status:'running'}]});}});
    return realFetch(u,o);
  };
  state.token='tok'; state.projectId='P1'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'}; state.view='tasks';
  state.isStale=false; state.staleReason=''; state.tasks=[]; state.allTasks=[]; state.boardTasks=[];
  state.taskSnapshots={}; state.staleTaskIds={}; state.current=null; state.activeGraph=null;
  var pendingTasks = loadTasks();
  var pendingBoardBoth = loadTaskBoard();
  await pendingBoardBoth;
  tasksRelease();
  await pendingTasks;
  out.concurrentTasksKept = (state.tasks||[]).length === 2;
  out.concurrentBoardKept = (state.boardTasks||[]).length === 1;

  /* 8. 干预在途失败换用户：不得弹错误条/亮可重试/覆写确认文案 */
  var failReject = null;
  var failGate = new Promise(function(_, j){ failReject = j; });
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/pause')>=0) return failGate.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve({});}}; });
    return realFetch(u,o);
  };
  state.token='tok-jia'; state.projectId='P-OLD'; state.actor={actor_id:'AGT-JIA',actor_type:'developer'};
  state.isStale=false; state.staleReason=''; state.current={id:'TASK-OLD',version:1,current_revision_no:1,lifecycle_status:'running',cancellation_state:'none'};
  state.taskSnapshots={}; state.staleTaskIds={}; state.allTasks=[]; state.tasks=[]; state.boardTasks=[];
  clearError();
  sessionStorage.clear();
  var retryEl = document.querySelector('[data-testid="state-retryable"]'); retryEl.hidden = true; retryEl.classList.add('hidden');
  var confirmEl = document.getElementById('task-pending-confirm'); confirmEl.textContent=''; confirmEl.hidden=true;
  var pendingFail = submitTaskIntervention('pause', state.current);
  logout();
  state.token='tok-yi'; state.actor={actor_id:'AGT-YI',actor_type:'developer'}; state.projectId='P-YI';
  failReject(new Error('boom'));
  var failRet = await pendingFail;
  out.interventionFailStaleReturn = failRet === false;
  out.interventionFailNoError = document.getElementById('error-banner').textContent === '';
  out.interventionFailNoRetry = retryEl.hidden === true;
  out.interventionFailNoConfirm = confirmEl.hidden === true;

  /* 9. 建链在途失败换用户：不得污染新用户错误条与可重试态 */
  var linkReject = null;
  var linkGate = new Promise(function(_, j){ linkReject = j; });
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/links')>=0) return linkGate.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve({});}}; });
    return realFetch(u,o);
  };
  state.token='tok-jia'; state.projectId='P-OLD'; state.actor={actor_id:'AGT-JIA',actor_type:'developer'};
  state.isStale=false; state.staleReason=''; state.current=null;
  clearError(); sessionStorage.clear();
  retryEl.hidden = true; retryEl.classList.add('hidden');
  var pendingLink = submitTaskLink('TASK-OLD','TASK-CHILD','subtask');
  logout();
  state.token='tok-yi'; state.actor={actor_id:'AGT-YI',actor_type:'developer'}; state.projectId='P-YI';
  linkReject(new Error('boom'));
  var linkRet = await pendingLink;
  out.linkStaleReturn = linkRet === false;
  out.linkStaleNoError = document.getElementById('error-banner').textContent === '';
  out.linkStaleNoRetry = retryEl.hidden === true;

  /* 10. 渲染期守卫：切项目后旧任务卡/旧图按钮/旧待验收卡点击零请求 */
  var guardCalls = [];
  globalThis.fetch = function(u,o){ var p=String(u);
    guardCalls.push(p);
    if(p.indexOf('/task-board')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({tasks:[{task_id:'T-GUARD',title:'守卫卡',current_revision_no:1,lifecycle_status:'awaiting_acceptance'}]});}});
    if(p.indexOf('/todo-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[],counts:{},total:0,timeout_auto_approve:false});}});
    if(p.indexOf('/projects/P1/tasks')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve([]);}});
    if(p.indexOf('/delivery-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    if(p.indexOf('/bug-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({});}});
  };
  state.token='tok'; state.projectId='P1'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'}; state.view='tasks';
  state.isStale=false; state.staleReason=''; state.boardTasks=[]; state.taskSnapshots={}; state.staleTaskIds={};
  state.current=null; state.allTasks=[]; state.tasks=[]; state.activeGraph=null;
  await loadTaskBoard();
  refreshAcceptancePane();
  var oldCard = cardsUnder('task-board-list')[0];
  var oldGraphBtn = oldCard ? oldCard.children.filter(function(c){ return c.tagName === 'BUTTON'; })[0] : null;
  var oldAcceptCard = cardsUnder('acceptance-pane')[0];
  switchProject('P2');
  await new Promise(function(r){ setTimeout(r, 40); });
  guardCalls.length = 0;
  if (oldCard) oldCard.dispatch('click', {});
  if (oldGraphBtn) oldGraphBtn.dispatch('click', {});
  if (oldAcceptCard) oldAcceptCard.dispatch('click', {});
  await new Promise(function(r){ setTimeout(r, 20); });
  out.guardNoOldRequests = guardCalls.length === 0;

  /* 11. 跨上下文清理：待验收区清空、确认条与可重试态隐藏 */
  state.boardTasks=[{task_id:'T-CLEAR',title:'清理卡',current_revision_no:1,lifecycle_status:'awaiting_acceptance'}];
  refreshAcceptancePane();
  confirmEl.textContent='操作已提交，等待服务端确认…'; confirmEl.hidden=false; confirmEl.classList.remove('hidden');
  retryEl.hidden=false; retryEl.classList.remove('hidden');
  clearCrossContextState();
  out.clearAcceptEmptied = cardsUnder('acceptance-pane').length === 0;
  out.clearAcceptEmptyShown = document.getElementById('acceptance-empty').hidden === false;
  out.clearConfirmHidden = confirmEl.hidden === true;
  out.clearRetryHidden = retryEl.hidden === true;

  /* 12. selectTask 快速连点：慢回包 A 不得覆写 B */
  var slowRelease = null;
  var slowGate = new Promise(function(r){ slowRelease = r; });
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/tasks/TASK-SLOW')>=0) return slowGate.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve({id:'TASK-SLOW',task_id:'TASK-SLOW',title:'慢任务',current_revision_no:1,lifecycle_status:'running'});}}; });
    if(p.indexOf('/tasks/TASK-FAST')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({id:'TASK-FAST',task_id:'TASK-FAST',title:'快任务',current_revision_no:1,lifecycle_status:'running'});}});
    return realFetch(u,o);
  };
  state.token='tok'; state.projectId='P1'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'};
  state.current=null;
  var pendingSlow = selectTask('TASK-SLOW', true);
  var fastRet = await selectTask('TASK-FAST', true);
  slowRelease();
  await pendingSlow;
  out.selectRaceKeptFast = Boolean(state.current) && state.current.id === 'TASK-FAST';

  /* 13. 跨上下文清理：六态 stale DOM、看板摘要与流转图摘要清零 */
  var staleEl2 = document.querySelector('[data-testid="state-stale"]');
  staleEl2.hidden = false; staleEl2.classList.remove('hidden');
  var summaryEl2 = document.getElementById('task-board-summary');
  summaryEl2.textContent = '待同步：三视图版本不一致';
  var traceList2 = document.getElementById('drawer-trace-list');
  traceList2.appendChild(document.createElement('li'));
  state.activeTask = { id: 'TASK-A', trace_events: [] };
  state.activeGraph = { root_consistency_key: { task_id: 'TASK-A', current_revision_no: 1, lifecycle_status: 'running' } };
  clearCrossContextState();
  out.clearStaleHidden = staleEl2.hidden === true;
  out.clearSummaryReset = summaryEl2.textContent === '任务中台就绪。';
  out.clearTraceEmptied = traceList2.children.length === 0;

  /* 14. 流转图摘要只跟随当前任务的根节点 */
  state.activeTask = { id: 'TASK-A', trace_events: [] };
  state.activeGraph = { root_consistency_key: { task_id: 'TASK-B', current_revision_no: 1, lifecycle_status: 'running' } };
  traceList2.appendChild(document.createElement('li'));
  renderDrawerTrace();
  out.traceClearedOnGraphMismatch = traceList2.children.length === 0;
  state.activeTask = { id: 'TASK-B', trace_events: [] };
  state.activeGraph = { root_consistency_key: { task_id: 'TASK-B', current_revision_no: 1, lifecycle_status: 'running' } };
  traceList2.appendChild(document.createElement('li'));
  renderDrawerTrace();
  out.traceKeptOnGraphMatch = traceList2.children.length === 1;

  /* 15. 干预后续发门闩：loadTaskBoard 在途切项目，不得续发旧任务流转图 */
  var pauseRelease3 = null;
  var pauseGate3 = new Promise(function(r){ pauseRelease3 = r; });
  var boardRelease3 = null;
  var boardGate3 = new Promise(function(r){ boardRelease3 = r; });
  var followup3 = [];
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/pause')>=0) return pauseGate3.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-OLD',task_id:'TASK-OLD',current_revision_no:2,lifecycle_status:'paused',version:2,cancellation_state:'none'}});}}; });
    if(p.indexOf('/task-board')>=0) return boardGate3.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve({tasks:[]});}}; });
    if(p.indexOf('/todo-center')>=0 || p.indexOf('/inbox')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[],counts:{},total:0,timeout_auto_approve:false});}});
    followup3.push(p);
    return realFetch(u,o);
  };
  state.token='tok-jia'; state.projectId='P-OLD'; state.actor={actor_id:'AGT-JIA',actor_type:'developer'};
  state.view='inbox'; state.isStale=false; state.staleReason='';
  state.current={id:'TASK-OLD',version:1,current_revision_no:1,lifecycle_status:'running',cancellation_state:'none'};
  state.taskSnapshots={}; state.staleTaskIds={}; state.allTasks=[]; state.tasks=[]; state.boardTasks=[];
  sessionStorage.clear();
  var pendingIv = submitTaskIntervention('pause', state.current);
  pauseRelease3();
  await new Promise(function(r){ setTimeout(r, 20); });
  switchProject('P-NEW');
  boardRelease3();
  await pendingIv;
  out.interventionFollowupBlocked = !followup3.some(function(p){ return p.indexOf('/graph')>=0; });

  /* 16. selectTask 跨任务不串写旧任务私有字段 */
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/tasks/TASK-B')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({id:'TASK-B',task_id:'TASK-B',title:'乙',current_revision_no:1,lifecycle_status:'running'});}});
    return realFetch(u,o);
  };
  state.token='tok'; state.projectId='P1'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'};
  state.current={id:'TASK-A',version:9,current_revision_no:5,lifecycle_status:'running',cancellation_state:'stopping'};
  state.isStale=false; state.staleReason='';
  await selectTask('TASK-B', true);
  out.selectTaskNoBleed = Boolean(state.current) && state.current.id === 'TASK-B'
    && state.current.cancellation_state === undefined && state.current.version === undefined;

  /* 17. performTransition 同步更新 boardTasks 后再重绘 */
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/transitions')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-A',task_id:'TASK-A',title:'甲',current_revision_no:2,lifecycle_status:'verifying',version:2,cancellation_state:'none'}});}});
    return realFetch(u,o);
  };
  state.current={id:'TASK-A',current_revision_no:1,lifecycle_status:'running',version:1,cancellation_state:'none'};
  state.boardTasks=[{task_id:'TASK-A',id:'TASK-A',title:'甲',current_revision_no:1,lifecycle_status:'running'}];
  state.taskSnapshots={}; state.staleTaskIds={}; state.isStale=false; state.staleReason='';
  renderTaskBoard(state.boardTasks);
  await performTransition('start');
  var boardCard2 = cardsUnder('task-board-list')[0];
  out.transitionBoardSynced = state.boardTasks[0].current_revision_no === 2
    && Boolean(boardCard2) && boardCard2.getAttribute('data-revision-no') === '2';

  /* 18. performTransition 成功须清 cross-view 并放行下一次 POST */
  var transPosts18 = [];
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/transitions')>=0){ transPosts18.push(p); return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-A',task_id:'TASK-A',title:'甲',current_revision_no:2,lifecycle_status:'verifying',version:2,cancellation_state:'none'}});}}); }
    return realFetch(u,o);
  };
  resetCenter();
  state.current={id:'TASK-A',current_revision_no:1,lifecycle_status:'running',version:1,cancellation_state:'none'};
  state.boardTasks=[{task_id:'TASK-A',id:'TASK-A',title:'甲',current_revision_no:1,lifecycle_status:'running'}];
  renderTaskBoard(state.boardTasks);
  var tr1 = await performTransition('start');
  out.transitionClearsStale = tr1 === true && state.isStale === false && state.staleReason === '';
  var tr2 = await performTransition('verify');
  out.transitionSecondPostAllowed = tr2 === true && transPosts18.length === 2;

  /* 19. patchTask 成功须清 cross-view 并放行下一次 POST */
  var patchPosts19 = 0; var patchTransPosts19 = 0;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/transitions')>=0){ patchTransPosts19 += 1; return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-A',task_id:'TASK-A',title:'甲改',current_revision_no:3,lifecycle_status:'running',version:3,cancellation_state:'none'}});}}); }
    if(p.indexOf('/tasks/TASK-A')>=0 && m==='PATCH'){ patchPosts19 += 1; return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-A',task_id:'TASK-A',title:'甲改',current_revision_no:2,lifecycle_status:'running',version:2,cancellation_state:'none'}});}}); }
    return realFetch(u,o);
  };
  resetCenter();
  state.current={id:'TASK-A',current_revision_no:1,lifecycle_status:'running',version:1,cancellation_state:'none'};
  state.boardTasks=[{task_id:'TASK-A',id:'TASK-A',title:'甲',current_revision_no:1,lifecycle_status:'running'}];
  renderTaskBoard(state.boardTasks);
  document.getElementById('patch-title').value='甲改';
  var pk = await patchTask({preventDefault:function(){}});
  out.patchClearsStale = pk === true && state.isStale === false && state.staleReason === '';
  var afterPatchTrans = await performTransition('start');
  out.patchNextPostAllowed = afterPatchTrans === true && patchTransPosts19 === 1;

  /* 20. selectTask 须同步 boardTasks 重绘并清 cross-view */
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/tasks/TASK-A')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({id:'TASK-A',task_id:'TASK-A',title:'甲',current_revision_no:4,lifecycle_status:'verifying',version:4,cancellation_state:'none'});}});
    return realFetch(u,o);
  };
  resetCenter();
  state.boardTasks=[{task_id:'TASK-A',id:'TASK-A',title:'甲',current_revision_no:1,lifecycle_status:'running'}];
  renderTaskBoard(state.boardTasks);
  var st = await selectTask('TASK-A', true);
  out.selectTaskClearsStale = Boolean(st) && state.isStale === false && state.staleReason === '';
  out.selectTaskSyncsBoard = (state.boardTasks[0]||{}).current_revision_no === 4
    && Boolean(cardsUnder('task-board-list')[0]) && cardsUnder('task-board-list')[0].getAttribute('data-revision-no') === '4';

  /* 21. loadTaskGraph 旧看板卡时须同步看板并清 cross-view，不得整台锁死 */
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/graph')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({root_task_id:'TASK-A',root_consistency_key:{task_id:'TASK-A',current_revision_no:2,lifecycle_status:'verifying'},nodes:[{node_type:'task',task_id:'TASK-A',current_revision_no:2,lifecycle_status:'verifying'}],edges:[]});}});
    return realFetch(u,o);
  };
  resetCenter();
  state.boardTasks=[{task_id:'TASK-A',id:'TASK-A',title:'甲',current_revision_no:1,lifecycle_status:'running'}];
  renderTaskBoard(state.boardTasks);
  var g = await loadTaskGraph('TASK-A');
  out.graphClearsStale = Boolean(g) && state.isStale === false && state.staleReason === '';
  out.graphSyncsBoard = (state.boardTasks[0]||{}).current_revision_no === 2
    && Boolean(cardsUnder('task-board-list')[0]) && cardsUnder('task-board-list')[0].getAttribute('data-revision-no') === '2';

  /* 22. loadTaskBoard 被门闩拒绝的旧回包不得进入 boardTasks/待验收面板 */
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/task-board')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({tasks:[{task_id:'TASK-A',title:'旧回包',current_revision_no:3,lifecycle_status:'awaiting_acceptance'}]});}});
    return realFetch(u,o);
  };
  resetCenter();
  state.taskSnapshots={ 'TASK-A': {revision_no:5, attempt_id:'', lifecycle_status:'test_passed', version:5} };
  state.boardTasks=[];
  await loadTaskBoard();
  out.staleBoardDropped = (state.boardTasks||[]).length === 0;
  out.staleBoardAcceptEmpty = cardsUnder('acceptance-pane').length === 0;
  out.staleBoardReasonKept = state.staleReason === 'stale-result';

  /* 23. 打开活跃流转图后 performTransition 须同步图根/节点并清 cross-view，放行下一次 POST */
  var trPosts23 = [];
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/transitions')>=0){ trPosts23.push(p); return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-G',task_id:'TASK-G',title:'图任务',current_revision_no:2,lifecycle_status:'verifying',version:2,cancellation_state:'none'}});}}); }
    if(p.indexOf('/graph')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({root_task_id:'TASK-G',root_consistency_key:{task_id:'TASK-G',current_revision_no:1,lifecycle_status:'running'},nodes:[{node_type:'task',task_id:'TASK-G',current_revision_no:1,lifecycle_status:'running'}],edges:[]});}});
    return realFetch(u,o);
  };
  resetCenter();
  state.current={id:'TASK-G',current_revision_no:1,lifecycle_status:'running',version:1,cancellation_state:'none'};
  state.allTasks=[{id:'TASK-G',current_revision_no:1,lifecycle_status:'running'}];
  state.tasks=[{id:'TASK-G',current_revision_no:1,lifecycle_status:'running'}];
  await loadTaskGraph('TASK-G');
  var tr23 = await performTransition('start');
  var panelKey23 = document.getElementById('task-graph-panel').getAttribute('data-root-consistency-key');
  var gnode23 = document.getElementById('task-graph-nodes').querySelector('[data-task-id="TASK-G"]');
  var root23 = state.activeGraph && state.activeGraph.root_consistency_key;
  out.graphActiveSyncTransition = tr23 === true && state.isStale === false && state.staleReason === ''
    && panelKey23 === 'TASK-G|2|verifying'
    && Boolean(gnode23) && gnode23.getAttribute('data-revision-no') === '2' && gnode23.getAttribute('data-status') === 'verifying'
    && Boolean(root23) && root23.current_revision_no === 2;
  var tr23b = await performTransition('verify');
  out.graphActiveTransitionSecondPost = tr23b === true && trPosts23.length === 2;

  /* 24. 打开活跃流转图后 patchTask 须同步图根并清 cross-view，放行下一次 POST */
  var patchPosts24 = 0; var trPosts24 = 0;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/transitions')>=0){ trPosts24 += 1; return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-G',task_id:'TASK-G',title:'图任务改',current_revision_no:3,lifecycle_status:'running',version:3,cancellation_state:'none'}});}}); }
    if(p.indexOf('/tasks/TASK-G')>=0 && m==='PATCH'){ patchPosts24 += 1; return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-G',task_id:'TASK-G',title:'图任务改',current_revision_no:2,lifecycle_status:'verifying',version:2,cancellation_state:'none'}});}}); }
    if(p.indexOf('/graph')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({root_task_id:'TASK-G',root_consistency_key:{task_id:'TASK-G',current_revision_no:1,lifecycle_status:'running'},nodes:[{node_type:'task',task_id:'TASK-G',current_revision_no:1,lifecycle_status:'running'}],edges:[]});}});
    return realFetch(u,o);
  };
  resetCenter();
  state.current={id:'TASK-G',current_revision_no:1,lifecycle_status:'running',version:1,cancellation_state:'none'};
  state.allTasks=[{id:'TASK-G',current_revision_no:1,lifecycle_status:'running'}];
  state.tasks=[{id:'TASK-G',current_revision_no:1,lifecycle_status:'running'}];
  await loadTaskGraph('TASK-G');
  document.getElementById('patch-title').value='图任务改';
  var pk24 = await patchTask({preventDefault:function(){}});
  out.graphActiveSyncPatch = pk24 === true && state.isStale === false && state.staleReason === ''
    && document.getElementById('task-graph-panel').getAttribute('data-root-consistency-key') === 'TASK-G|2|verifying'
    && Boolean(state.activeGraph) && state.activeGraph.root_consistency_key.current_revision_no === 2;
  var tr24 = await performTransition('start');
  out.graphActivePatchNextPost = tr24 === true && trPosts24 === 1;

  /* 25. loadTaskGraph 须条件同步 allTasks/tasks/current，boardTasks 空时不清空看板 */
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/graph')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({root_task_id:'TASK-G',root_consistency_key:{task_id:'TASK-G',current_revision_no:2,lifecycle_status:'verifying'},nodes:[{node_type:'task',task_id:'TASK-G',current_revision_no:2,lifecycle_status:'verifying'}],edges:[]});}});
    return realFetch(u,o);
  };
  resetCenter();
  state.current={id:'TASK-G',current_revision_no:1,lifecycle_status:'running'};
  state.allTasks=[{id:'TASK-G',current_revision_no:1,lifecycle_status:'running'}];
  state.tasks=[{id:'TASK-G',current_revision_no:1,lifecycle_status:'running'}];
  state.boardTasks=[];
  renderWorkbench(); renderTaskList();
  var otherCard = document.createElement('div');
  otherCard.setAttribute('data-task-id','TASK-OTHER'); otherCard.setAttribute('data-revision-no','1'); otherCard.setAttribute('data-status','running');
  document.getElementById('task-board-list').appendChild(otherCard);
  var g25 = await loadTaskGraph('TASK-G');
  out.graphSyncListsCurrent = Boolean(g25) && state.isStale === false && state.staleReason === ''
    && (state.allTasks[0]||{}).current_revision_no === 2
    && (state.tasks[0]||{}).current_revision_no === 2
    && Boolean(state.current) && state.current.current_revision_no === 2
    && Boolean(cardsUnder('workbench-list')[0]) && cardsUnder('workbench-list')[0].getAttribute('data-revision-no') === '2'
    && Boolean(cardsUnder('task-list')[0]) && cardsUnder('task-list')[0].getAttribute('data-revision-no') === '2';
  out.graphEmptyBoardKept = cardsUnder('task-board-list').length === 1
    && cardsUnder('task-board-list')[0].getAttribute('data-task-id') === 'TASK-OTHER'
    && (state.boardTasks || []).length === 0;

  /* 26. [P1-1] 生产嵌套流转图含 attempt/gate/agent_instance 节点时不得误锁 cross-view */
  var panel26 = document.getElementById('task-graph-panel');
  var nodes26 = document.getElementById('task-graph-nodes');
  if (nodes26.parentNode !== panel26) { panel26.appendChild(nodes26); }
  var trPosts26 = [];
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/transitions')>=0){ trPosts26.push(p); return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-G',task_id:'TASK-G',title:'图任务',current_revision_no:2,lifecycle_status:'running',version:2,cancellation_state:'none'}});}}); }
    if(p.indexOf('/graph')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({root_task_id:'TASK-G',root_consistency_key:{task_id:'TASK-G',current_revision_no:1,lifecycle_status:'running'},nodes:[{node_type:'task',task_id:'TASK-G',node_id:'N-TASK-G',current_revision_no:1,lifecycle_status:'running'},{node_type:'attempt',task_id:'TASK-G',node_id:'ATT-1',revision_no:1,status:'running'},{node_type:'gate',task_id:'TASK-G',node_id:'GATE-1',revision_no:0,status:'pending'},{node_type:'agent_instance',task_id:'TASK-G',node_id:'AI-1',revision_no:0,status:'idle'}],edges:[]});}});
    return realFetch(u,o);
  };
  resetCenter();
  state.current={id:'TASK-G',current_revision_no:1,lifecycle_status:'running',version:1,cancellation_state:'none'};
  state.allTasks=[{id:'TASK-G',current_revision_no:1,lifecycle_status:'running'}];
  state.tasks=[{id:'TASK-G',current_revision_no:1,lifecycle_status:'running'}];
  var g26 = await loadTaskGraph('TASK-G');
  var gn26 = document.getElementById('task-graph-nodes');
  var taskNode26 = gn26.querySelector('[data-task-id="TASK-G"]');
  var attemptNode26 = gn26.querySelector('[data-node-id="ATT-1"]');
  var gateNode26 = gn26.querySelector('[data-node-id="GATE-1"]');
  var instNode26 = gn26.querySelector('[data-node-id="AI-1"]');
  out.graphMixedNodesNoCrossView = Boolean(g26) && state.isStale === false && state.staleReason === '';
  out.graphMixedNodesTypeAttrs = Boolean(taskNode26) && taskNode26.getAttribute('data-node-type') === 'task'
    && taskNode26.getAttribute('data-node-id') === 'N-TASK-G'
    && Boolean(attemptNode26) && attemptNode26.getAttribute('data-node-type') === 'attempt'
    && attemptNode26.getAttribute('data-task-id') === null
    && Boolean(gateNode26) && gateNode26.getAttribute('data-node-type') === 'gate'
    && gateNode26.getAttribute('data-task-id') === null
    && Boolean(instNode26) && instNode26.getAttribute('data-node-type') === 'agent_instance'
    && instNode26.getAttribute('data-task-id') === null;
  var p26 = await performTransition('start');
  out.graphMixedNodesNextPost = p26 === true && trPosts26.length === 1
    && attemptNode26.getAttribute('data-revision-no') === null
    && attemptNode26.getAttribute('data-status') === null
    && gateNode26.getAttribute('data-revision-no') === null
    && instNode26.getAttribute('data-revision-no') === null;

  /* 27. [P1-2] 混合看板回包须保持 stale-result，锁期间切任务不得清锁，整板洁净才恢复 */
  function clearTaskFilters27() {
    ['task-filter-member','task-filter-profile','task-filter-priority','task-filter-status','task-filter-from','task-filter-to'].forEach(function(id){ var e=document.getElementById(id); if(e){ e.value=''; } });
  }
  var posts27 = [];
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/task-board')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({tasks:[{task_id:'TASK-A',title:'甲',current_revision_no:3,lifecycle_status:'awaiting_acceptance'},{task_id:'TASK-B',title:'乙',current_revision_no:2,lifecycle_status:'running'}]});}});
    if(p.indexOf('/transitions')>=0){ posts27.push(p); return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-A',task_id:'TASK-A',title:'甲',current_revision_no:6,lifecycle_status:'running',version:6,cancellation_state:'none'}});}}); }
    if(p.indexOf('/tasks/TASK-B')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({id:'TASK-B',task_id:'TASK-B',title:'乙',current_revision_no:4,lifecycle_status:'running'});}});
    return realFetch(u,o);
  };
  resetCenter(); clearTaskFilters27();
  state.taskSnapshots={ 'TASK-A':{revision_no:5,attempt_id:'',lifecycle_status:'test_passed',version:5}, 'TASK-B':{revision_no:1,attempt_id:'',lifecycle_status:'running',version:1} };
  state.boardTasks=[{task_id:'TASK-A',id:'TASK-A',title:'甲',current_revision_no:5,lifecycle_status:'test_passed'},{task_id:'TASK-B',id:'TASK-B',title:'乙',current_revision_no:1,lifecycle_status:'running'}];
  renderTaskBoard(state.boardTasks);
  await loadTaskBoard();
  out.mixedBoardDropped = !(state.boardTasks||[]).some(function(r){ return r && (r.task_id==='TASK-A'||r.id==='TASK-A'); });
  out.mixedBoardAcceptEmpty = cardsUnder('acceptance-pane').filter(function(c){ return c.getAttribute('data-task-id')==='TASK-A'; }).length === 0;
  out.mixedBoardStaleKept = state.isStale === true && state.staleReason === 'stale-result' && Boolean(state.staleTaskIds) && state.staleTaskIds['TASK-A'] === true;
  state.current={id:'TASK-A',current_revision_no:5,lifecycle_status:'test_passed',version:5,cancellation_state:'none'};
  var pA27 = await performTransition('start');
  out.mixedBoardNextPostBlocked = pA27 === false && posts27.length === 0;
  var b27 = await selectTask('TASK-B', true);
  out.lockSelectOtherKept = state.isStale === true && state.staleReason === 'stale-result' && Boolean(state.staleTaskIds) && state.staleTaskIds['TASK-A'] === true;
  state.current={id:'TASK-B',current_revision_no:4,lifecycle_status:'running',version:4,cancellation_state:'none'};
  var pB27 = await performTransition('start');
  out.lockSelectOtherPostBlocked = pB27 === false && posts27.length === 0;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/task-board')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({tasks:[{task_id:'TASK-A',title:'甲',current_revision_no:5,lifecycle_status:'test_passed'},{task_id:'TASK-B',title:'乙',current_revision_no:4,lifecycle_status:'running'}]});}});
    if(p.indexOf('/transitions')>=0){ posts27.push(p); return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-B',task_id:'TASK-B',title:'乙',current_revision_no:5,lifecycle_status:'verifying',version:5,cancellation_state:'none'}});}}); }
    return realFetch(u,o);
  };
  await loadTaskBoard();
  out.cleanBoardRecovered = state.isStale === false && state.staleReason === '' && Object.keys(state.staleTaskIds||{}).length === 0;
  state.current={id:'TASK-B',current_revision_no:4,lifecycle_status:'running',version:4,cancellation_state:'none'};
  var pC27 = await performTransition('start');
  out.cleanBoardNextPostAllowed = pC27 === true && posts27.length === 1;

  /* 28. [P1] 无筛选洁净回包遗漏过期任务须清锁；带筛选回包须保持 stale-result */
  function seedMixedLock28() {
    globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
      if(p.indexOf('/task-board')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({tasks:[{task_id:'TASK-A',title:'甲',current_revision_no:3,lifecycle_status:'awaiting_acceptance'},{task_id:'TASK-B',title:'乙',current_revision_no:2,lifecycle_status:'running'}]});}});
      return realFetch(u,o);
    };
    resetCenter(); clearTaskFilters27();
    state.taskSnapshots={ 'TASK-A':{revision_no:5,attempt_id:'',lifecycle_status:'test_passed',version:5}, 'TASK-B':{revision_no:1,attempt_id:'',lifecycle_status:'running',version:1} };
    state.boardTasks=[{task_id:'TASK-A',id:'TASK-A',title:'甲',current_revision_no:5,lifecycle_status:'test_passed'},{task_id:'TASK-B',id:'TASK-B',title:'乙',current_revision_no:1,lifecycle_status:'running'}];
    renderTaskBoard(state.boardTasks);
    return loadTaskBoard();
  }
  await seedMixedLock28();
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/task-board')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({tasks:[{task_id:'TASK-B',title:'乙',current_revision_no:2,lifecycle_status:'running'}]});}});
    return realFetch(u,o);
  };
  clearTaskFilters27();
  await loadTaskBoard();
  out.cleanOmitsUnlocks = state.isStale === false && state.staleReason === '' && Object.keys(state.staleTaskIds||{}).length === 0;
  await seedMixedLock28();
  document.getElementById('task-filter-status').value='running';
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/task-board')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({tasks:[{task_id:'TASK-B',title:'乙',current_revision_no:2,lifecycle_status:'running'}]});}});
    return realFetch(u,o);
  };
  await loadTaskBoard();
  out.filteredOmitsLocked = state.isStale === true && state.staleReason === 'stale-result' && Boolean(state.staleTaskIds) && state.staleTaskIds['TASK-A'] === true;
  clearTaskFilters27();

  /* 29. [P1] selectTask 收到过期回包（快照 rev5 收到 rev3）须返回 null 且不覆写，保持 stale-result */
  await seedMixedLock28();
  state.current={id:'TASK-A',current_revision_no:5,lifecycle_status:'test_passed',version:5,cancellation_state:'none'};
  state.allTasks=[{id:'TASK-A',task_id:'TASK-A',title:'甲',current_revision_no:5,lifecycle_status:'test_passed'}];
  state.tasks=[{id:'TASK-A',task_id:'TASK-A',title:'甲',current_revision_no:5,lifecycle_status:'test_passed'}];
  state.boardTasks=[{task_id:'TASK-A',id:'TASK-A',title:'甲',current_revision_no:5,lifecycle_status:'test_passed'}];
  renderTaskBoard(state.boardTasks);
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/tasks/TASK-A')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({id:'TASK-A',task_id:'TASK-A',title:'甲过期',current_revision_no:3,lifecycle_status:'running'});}});
    return realFetch(u,o);
  };
  var selStale29 = await selectTask('TASK-A', true);
  out.selectStaleReturnsNull = selStale29 === null;
  out.selectStaleNoOverwriteCurrent = !state.current || state.current.current_revision_no === 5;
  out.selectStaleNoOverwriteAll = (state.allTasks[0]||{}).current_revision_no === 5;
  out.selectStaleNoOverwriteBoard = (state.boardTasks[0]||{}).current_revision_no === 5;
  out.selectStaleKeepsLock = state.isStale === true && state.staleReason === 'stale-result';

  /* 30. [P1] submitTaskIntervention 收到过期回包（快照 rev5 收到 rev3）须在门闩前拦截 */
  function seedInterv30() {
    resetCenter(); clearTaskFilters27();
    state.current={id:'TASK-A',task_id:'TASK-A',current_revision_no:5,lifecycle_status:'test_passed',version:5,attempt_id:'ATT-OLD',cancellation_state:'none'};
    state.taskSnapshots={ 'TASK-A':{revision_no:5,attempt_id:'ATT-OLD',lifecycle_status:'test_passed',version:5} };
    state.allTasks=[{id:'TASK-A',task_id:'TASK-A',title:'甲',current_revision_no:5,lifecycle_status:'test_passed',version:5}];
    state.tasks=[{id:'TASK-A',task_id:'TASK-A',title:'甲',current_revision_no:5,lifecycle_status:'test_passed',version:5}];
    state.boardTasks=[{task_id:'TASK-A',id:'TASK-A',title:'甲',current_revision_no:5,lifecycle_status:'test_passed',version:5}];
    renderWorkbench(); renderTaskList(); renderTaskBoard(state.boardTasks);
    try { sessionStorage.setItem('imperial-req-pending-intervention-TASK-A-pause', 'IDEM-30'); } catch (_) {}
  }
  var intervCalls30 = [];
  var trPost30 = [];
  seedInterv30();
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/pause')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-A',task_id:'TASK-A',current_revision_no:3,lifecycle_status:'running',version:3,cancellation_state:'none'}});}});
    if(p.indexOf('/transitions')>=0){ trPost30.push(p); return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-A',task_id:'TASK-A',current_revision_no:6,lifecycle_status:'running',version:6,cancellation_state:'none'}});}}); }
    intervCalls30.push(p);
    return Promise.resolve({ok:false,status:500,json:function(){return Promise.resolve({error:{message:'boom'}});}});
  };
  var ret30 = await submitTaskIntervention('pause', state.current);
  out.intervStaleReturnsFalse = ret30 === false;
  out.intervStaleCurrentRev5 = Boolean(state.current) && state.current.current_revision_no === 5 && state.current.version === 5;
  out.intervStaleAllVersion5 = (state.allTasks[0]||{}).version === 5;
  var wb30 = cardsUnder('workbench-list')[0];
  out.intervStaleWorkbench5 = Boolean(wb30) && wb30.getAttribute('data-revision-no') === '5' && wb30.getAttribute('data-status') === 'test_passed';
  out.intervStaleReason = state.staleReason === 'stale-result';
  var idemKept30 = false; try { idemKept30 = sessionStorage.getItem('imperial-req-pending-intervention-TASK-A-pause') !== null; } catch (_) {}
  out.intervIdemKept = idemKept30;
  out.intervNoFollowup = !intervCalls30.some(function(p){ return p.indexOf('/task-board')>=0 || p.indexOf('/graph')>=0; });
  state.current={id:'TASK-A',task_id:'TASK-A',current_revision_no:5,lifecycle_status:'test_passed',version:5,attempt_id:'ATT-OLD',cancellation_state:'none'};
  var pTrans30 = await performTransition('start');
  out.intervStaleNextPostBlocked = pTrans30 === false && trPost30.length === 0;

  /* 30b. [P1] 过期暂停后洁净恢复，下一次流转 expected_version 必须为 5 */
  var body30b = null; var trPost30b = 0;
  seedInterv30();
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/pause')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-A',task_id:'TASK-A',current_revision_no:3,lifecycle_status:'running',version:3,cancellation_state:'none'}});}});
    if(p.indexOf('/task-board')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({tasks:[{task_id:'TASK-A',title:'甲',current_revision_no:5,lifecycle_status:'test_passed'}]});}});
    if(p.indexOf('/graph')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({root_task_id:'TASK-A',root_consistency_key:{task_id:'TASK-A',current_revision_no:5,lifecycle_status:'test_passed'},nodes:[{node_type:'task',task_id:'TASK-A',current_revision_no:5,lifecycle_status:'test_passed'}],edges:[]});}});
    return realFetch(u,o);
  };
  var ret30b = await submitTaskIntervention('pause', state.current);
  await loadTaskBoard();
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/transitions')>=0){ trPost30b += 1; try { body30b = JSON.parse((o&&o.body)||'{}'); } catch (_) { body30b = null; } return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({task:{id:'TASK-A',task_id:'TASK-A',current_revision_no:6,lifecycle_status:'running',version:6,cancellation_state:'none'}});}}); }
    return realFetch(u,o);
  };
  var pT30b = await performTransition('start');
  out.intervStaleNextExpected5 = pT30b === true && trPost30b === 1 && Boolean(body30b) && body30b.expected_version === 5;

  globalThis.fetch = realFetch;
  return out;
})();
`;

try {
  vm.runInContext(appSrc + '\n' + tasksSrc + '\n' + checks, sandbox, { filename: 'app_tasks_center.js' });
  sandbox.__RUN.then(
    (out) => process.stdout.write(JSON.stringify({ ok: true, out })),
    (e) => process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }))
  );
} catch (e) {
  process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }));
}
