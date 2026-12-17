'use strict';
/* R2-A1 团队群聊 + 活 Bug 卡 + 待我处理 模块装配层离线 Node 回归：
 * 真实加载 app.js + team_inbox.js（同一 vm context），fetch 桩按真实后端路由返回字段。
 * 覆盖：频道列表/切换/新建、消息渲染、@提及/引用、通知增量去重未读、read/dismiss 幂等槽位、
 * read-cursor、活 Bug 卡去重来源数与 5 步、报为 Bug 前置 8 字校验正负、待我处理分页与处理流、
 * 切项目 stale 回包丢弃。纯离线，无网络。 */
const fs = require('fs');
const vm = require('vm');

const appPath = process.argv[2];
const teamPath = process.argv[3];
if (!appPath || !teamPath) {
  process.stdout.write(JSON.stringify({ ok: false, error: 'missing app.js/team_inbox.js path' }));
  process.exit(1);
}
const vmPath = appPath.replace(/app\.js$/, 'view_model.js');

function makeEl(tag) {
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    _handlers: {}, children: [], dataset: {}, _attrs: {},
    hidden: false, value: '', textContent: '', _focused: false,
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
function getEl(id) { if (!els[id]) { const e = makeEl('div'); e.id = id; els[id] = e; } return els[id]; }

const VIEWS = {};
['workbench', 'team', 'inbox', 'tasks', 'console', 'restricted', 'governance'].forEach((k) => {
  const e = makeEl('section'); e.setAttribute('data-view', k); e.dataset.view = k; VIEWS[k] = e;
});
const NAVS = ['workbench', 'team', 'inbox', 'tasks', 'console'].map((k) => {
  const e = makeEl('button'); e.dataset.nav = k; e.dataset.view = k; e.setAttribute('data-nav', k); return e;
});

function storage() { const m = {}; return { getItem(k) { return k in m ? m[k] : null; }, setItem(k, v) { m[k] = String(v); }, removeItem(k) { delete m[k]; } }; }

const document = {
  getElementById: getEl,
  querySelector(sel) { return String(sel).indexOf('pro-detail') >= 0 ? getEl('pro-detail') : null; },
  querySelectorAll(sel) {
    if (sel === '.view[data-view]') return Object.keys(VIEWS).map((k) => VIEWS[k]);
    if (sel === '.nav-item[data-nav]' || sel === '[data-nav]' || sel === '.nav-tab') return NAVS;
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
  document, localStorage: storage(), sessionStorage: storage(),
  setTimeout: setTimeout, clearTimeout: clearTimeout
};
sandbox.window = sandbox; sandbox.globalThis = sandbox;
sandbox.getEl = getEl;
sandbox.VIEWS = VIEWS;
sandbox.navigator = {};
sandbox.crypto = { randomUUID: () => 'uuid-' + (Math.random().toString(16).slice(2)) };
sandbox.TextEncoder = TextEncoder;
vm.createContext(sandbox);

try { vm.runInContext(fs.readFileSync(vmPath, 'utf8'), sandbox, { filename: 'view_model.js' }); } catch (e) { /* optional */ }

const appSrc = fs.readFileSync(appPath, 'utf8');
const teamSrc = fs.readFileSync(teamPath, 'utf8');

const checks = `
function textOf(el){ var s=''; function walk(n){ if(!n) return; s+=String(n.textContent||''); (n.children||[]).forEach(walk); } walk(el); return s; }
var __calls = [];
function callsBy(m,frag){ return __calls.filter(function(c){ return c.method===m && c.path.indexOf(frag)>=0; }); }
globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET'; __calls.push({path:p,method:m,body:o&&o.body});
  var body = {};
  if (p.indexOf('/auth/me')>=0) body = {actor_type:'developer', name:'D', gui_capabilities:[]};
  else if (p.indexOf('/team-channels')>=0 && m==='GET' && p.indexOf('/messages')<0) body = {channels:[
    {channel_id:'TCH-1',channel_key:'general',display_name:'综合群',status:'active',version:1},
    {channel_id:'TCH-2',channel_key:'dev',display_name:'研发群',status:'active',version:1}]};
  else if (p.indexOf('/team-channels/TCH-1/messages')>=0 && m==='GET') body = {channel_id:'TCH-1',messages:[
    {event_id:'EVT-0001',seq_id:1,speaker_kind:'human',sender_actor_id:'AGT-A',body:'你好',mention_actor_ids:[],attachment_artifact_ids:[]},
    {event_id:'EVT-0002',seq_id:2,speaker_kind:'cabinet',sender_actor_id:'AGT-CAB',body:'收到需求',mention_actor_ids:[],attachment_artifact_ids:[]}]};
  else if (p.indexOf('/team-channels/TCH-2/messages')>=0 && m==='GET') body = {channel_id:'TCH-2',messages:[]};
  else if (p.indexOf('/team-channels')>=0 && m==='POST') body = {channel:{channel_id:'TCH-3',channel_key:'brand-new',display_name:'新群',status:'active',version:1}};
  else if (p.indexOf('/team-channels/TCH-1/messages')>=0 && m==='POST') body = {message:{event_id:'EVT-0009'}};
  else if (p.indexOf('/read-cursor')>=0) body = {cursor:{last_read_seq:2,version:1}};
  else if (p.indexOf('/dismiss')>=0) body = {notification:{notification_id:'NTF-2',status:'dismissed',version:2}};
  else if (p.indexOf('/notifications/NTF-1/read')>=0) body = {notification:{notification_id:'NTF-1',status:'read',version:2}};
  else if (p.indexOf('/notifications')>=0 && m==='GET') body = {notifications:[
    {notification_id:'NTF-1',seq_id:1,status:'pending',version:1,last_read_seq:0,is_unread:true,notification_kind:'human_action_required',event_id:'EVT-0001'},
    {notification_id:'NTF-2',seq_id:2,status:'pending',version:1,last_read_seq:0,is_unread:true,notification_kind:'human_action_required',event_id:'EVT-0002'}],limit:50,offset:0};
  else if (p.indexOf('/bug-center')>=0) body = {items:[
    {case_id:'CASE-1',module_key:'login',title:'登录页按钮错位两个像素',status:'fixing',target_env:'staging'},
    {case_id:'CASE-2',module_key:'login',title:'登录页按钮错位',status:'retesting',target_env:'staging'},
    {case_id:'CASE-3',module_key:'pay',title:'支付金额显示错误超过八',status:'fixing',target_env:'staging'}],total:3};
  else if (p.indexOf('/bug-reports')>=0) body = {id:'BUG-1'};
  else if (p.indexOf('/todo-center')>=0) { var mm=/offset=(\\d+)/.exec(p); var off=mm?Number(mm[1]):0;
    if (off===0) body = {project_id:'P1',items:[
      {todo_id:'TODO-acceptance-T1',kind:'acceptance',title:'验收任务甲',task_id:'T1',status:'waiting',timeout_auto_approve:false,is_overdue:false},
      {todo_id:'TODO-merge_approval-T2',kind:'merge_approval',title:'合并任务乙',task_id:'T2',status:'waiting',timeout_auto_approve:false,is_overdue:true}],
      counts:{acceptance:1,merge_approval:1},total:3,limit:20,offset:0,timeout_auto_approve:false};
    else body = {project_id:'P1',items:[
      {todo_id:'TODO-release_approval-T3',kind:'release_approval',title:'发布任务丙',task_id:'T3',status:'waiting',timeout_auto_approve:false,is_overdue:false}],
      counts:{release_approval:1},total:3,limit:20,offset:2,timeout_auto_approve:false};
  }
  return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve(body);}});
};

globalThis.__RUN = (async function(){
  var out = {};
  state.token = 'tok'; state.projectId = 'P1'; state.restrictedTester = false; state.notifications = []; state.teamNotifyAfterSeq = 0;
  state.actor = {actor_id:'AGT-DEV', actor_type:'developer'};

  /* ---------- 团队群聊：频道列表 / 自动选中首频道 / 消息渲染 / read-cursor ---------- */
  await loadTeamView();
  out.channelsRendered = getEl('team-channel-list').children.length === 2;
  out.channelItemTestid = getEl('team-channel-list').children[0].getAttribute('data-testid') === 'team-channel-item';
  out.messagesRendered = getEl('team-message-list').children.length === 2;
  out.speakerCabinetLabel = textOf(getEl('team-message-list')).indexOf('内阁') >= 0;
  out.readCursorPosted = callsBy('POST','/read-cursor').length >= 1;

  /* ---------- 通知增量合并去重未读 + 徽章 ---------- */
  out.notifCount = state.notifications.length;
  out.notifUnread = state.notifications.filter(function(n){ return n.is_unread; }).length;
  out.notifBadge = String(getEl('team-notification-badge').textContent);

  /* ---------- read：幂等槽位 2xx 后清除 ---------- */
  var n1 = state.notifications.filter(function(n){ return n.notification_id === 'NTF-1'; })[0];
  var readOk = await readTeamNotification(n1);
  out.notifReadOk = readOk === true;
  out.notifReadPosted = callsBy('POST','/notifications/NTF-1/read').length === 1;
  out.notifReadCleared = sessionStorage.getItem('pending-notify-read-NTF-1') === null;
  out.notifUnreadAfterRead = state.notifications.filter(function(n){ return n.is_unread; }).length;

  /* ---------- dismiss ---------- */
  var n2 = state.notifications.filter(function(n){ return n.notification_id === 'NTF-2'; })[0];
  var dismissOk = await dismissTeamNotification(n2);
  out.notifDismissOk = dismissOk === true;
  out.notifDismissPosted = callsBy('POST','/notifications/NTF-2/dismiss').length === 1;
  out.notifRemoved = state.notifications.filter(function(n){ return n.notification_id === 'NTF-2'; }).length === 0;

  /* ---------- 活 Bug 卡：去重来源数 / 5 步 / 活跃条数 ---------- */
  out.liveBugCount = String(getEl('team-live-bug-count').textContent);
  out.liveBugCards = getEl('team-live-bugs').children.length;
  out.liveBugDedup = textOf(getEl('team-live-bugs')).indexOf('来源 2 处') >= 0;
  var firstCard = getEl('team-live-bugs').children[0];
  out.liveBugSteps = firstCard.children.some(function(c){ return String(c.className||'').indexOf('bug-live-steps') >= 0 && c.children.length === 5; });

  /* ---------- 报为 Bug 负向：symptom<8 阻断不发；正向合法发 ---------- */
  var beforeReport = callsBy('POST','/bug-reports').length;
  clearError();
  var shortGroup = dedupeBugGroups([{case_id:'X',module_key:'q',title:'太短',status:'fixing'}])[0];
  var shortRet = await reportLiveBug(shortGroup);
  out.reportShortBlocked = shortRet === false && callsBy('POST','/bug-reports').length === beforeReport;
  out.reportShortBanner = String(getEl('error-banner').textContent || '').length > 0;
  var posGroup = { key:'login', module_key:'login', title:'登录页按钮错位两个像素', targetEnv:'staging' };
  var posRet = await reportLiveBug(posGroup);
  var reportCalls = callsBy('POST','/bug-reports');
  out.reportOk = posRet === true && reportCalls.length === beforeReport + 1 &&
    (function(){ var b=JSON.parse(String(reportCalls[reportCalls.length-1].body||'{}')); return b.module_key==='login' && String(b.symptom).length>=8 && !!b.target_env; })();

  /* ---------- 发送消息：@提及 / 引用 随载荷发出 ---------- */
  state.teamChannelId = 'TCH-1'; state.teamMentions = ['AGT-B']; state.teamReferences = ['EVT-0001'];
  getEl('chan-input').value = '@B 请看这版';
  var beforeMsg = callsBy('POST','/team-channels/TCH-1/messages').length;
  var sendRet = await sendTeamMessage();
  var msgCalls = callsBy('POST','/team-channels/TCH-1/messages');
  out.sendPosted = sendRet === true && msgCalls.length === beforeMsg + 1;
  out.sendMentions = msgCalls.length ? JSON.parse(String(msgCalls[msgCalls.length-1].body||'{}')).mention_actor_ids[0] === 'AGT-B' : false;
  out.sendRefs = msgCalls.length ? JSON.parse(String(msgCalls[msgCalls.length-1].body||'{}')).reference_event_ids[0] === 'EVT-0001' : false;

  /* ---------- 发送表单唯一绑定：点击 #team-send（type=submit）只发一次 POST ---------- */
  bindTeamInbox();
  state.teamChannelId = 'TCH-1'; state.teamMentions = []; state.teamReferences = []; state.teamPendingAttachments = [];
  getEl('chan-input').value = '单次提交流程校验消息';
  var beforeSingle = callsBy('POST','/team-channels/TCH-1/messages').length;
  getEl('team-send').dispatch('click', {});
  getEl('chan-form').dispatch('submit', {preventDefault:function(){}});
  await new Promise(function(res){ setTimeout(res, 40); });
  out.chanFormSinglePost = callsBy('POST','/team-channels/TCH-1/messages').length === beforeSingle + 1;

  /* ---------- 待我处理：分页 / 徽章 / 铃铛 / 超时提示 / 处理流 ---------- */
  state.projectId = 'P1'; state.todoItems = []; state.todoOffset = 0; state.todoSelectedId = '';
  await loadInboxView();
  out.inboxRendered = getEl('inbox-todo-list').children.length === 2;
  out.inboxBadge = String(getEl('inbox-badge').textContent);
  out.inboxHasMore = getEl('inbox-load-more').hidden === false;
  out.inboxBell = String(getEl('pending-bell-count').textContent);
  out.inboxNoAutoApprove = textOf(getEl('inbox-desc')).indexOf('超时不会自动批准') >= 0;
  await loadMoreInbox();
  out.inboxAppended = getEl('inbox-todo-list').children.length === 3;

  /* "稍后处理"：严禁删除条目或减少徽章/铃铛，只保留诚实提示文案 */
  var firstTodoId = state.todoItems[0].todo_id;
  selectInboxItem(firstTodoId);
  var laterRet = await handleInboxAction('later');
  out.inboxLaterKept = laterRet === 'deferred' &&
    state.todoItems.filter(function(it){ return it.todo_id === firstTodoId; }).length === 1;
  out.inboxLaterBadge = String(getEl('inbox-badge').textContent);
  out.inboxLaterBell = String(getEl('pending-bell-count').textContent);
  out.inboxLaterHonest = textOf(getEl('inbox-desc')).indexOf('已保留在待我处理中') >= 0;

  /* "去处理"：真实完成前不得删除待办或归零计数；缺完整证据时按 P2-1 返回 missing_evidence 也不得假删除 */
  selectInboxItem(firstTodoId);
  var procRet = await handleInboxAction('process');
  out.inboxProcessKept = (procRet === 'routed' || procRet === 'missing_evidence') &&
    state.todoItems.filter(function(it){ return it.todo_id === firstTodoId; }).length === 1;
  out.inboxProcessBadge = String(getEl('inbox-badge').textContent);

  /* 真实完成后 markInboxCompleted 移除并 counts.total 递减（Math.max(0, total-1)） */
  var completeOk = markInboxCompleted(firstTodoId);
  out.inboxCompleteRemoved = completeOk === true &&
    state.todoItems.filter(function(it){ return it.todo_id === firstTodoId; }).length === 0;
  out.inboxCompleteBadge = String(getEl('inbox-badge').textContent);
  out.inboxCompleteTotal = state.todoCounts.total;
  out.inboxCompleteBell = String(getEl('pending-bell-count').textContent);

  /* ---------- stale 回包丢弃：切项目后旧频道回包不渲染 ---------- */
  var realFetch = globalThis.fetch;
  var resolveTeam = null;
  var pendingTeam = new Promise(function(res){ resolveTeam = res; });
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if (p.indexOf('/team-channels')>=0 && m==='GET' && p.indexOf('/messages')<0) {
      return pendingTeam.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve({channels:[{channel_id:'TCH-STALE',display_name:'旧项目群',status:'active'}]});}}; });
    }
    return realFetch(u,o);
  };
  state.projectId = 'P1'; state.teamChannelId = ''; state.teamChannels = [];
  var pendingLoad = loadTeamChannels();
  state.projectId = 'P2';
  resolveTeam();
  await pendingLoad;
  out.staleDropped = !Array.prototype.some.call(getEl('team-channel-list').children, function(c){
    return String(c.getAttribute('data-channel-id')) === 'TCH-STALE';
  });
  globalThis.fetch = realFetch;

  /* ---------- logout 触发 resetTeamInbox：登出后旧频道回包须丢弃 ---------- */
  var realFetch3 = globalThis.fetch;
  var resolveLogoutTeam = null;
  var pendingLogoutTeam = new Promise(function(res){ resolveLogoutTeam = res; });
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if (p.indexOf('/team-channels')>=0 && m==='GET' && p.indexOf('/messages')<0) {
      return pendingLogoutTeam.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve({channels:[{channel_id:'TCH-LOGOUT',display_name:'登出前群',status:'active'}]});}}; });
    }
    return realFetch3(u,o);
  };
  state.projectId = 'P1'; state.teamChannelId = ''; state.teamChannels = [];
  var pendingLogoutLoad = loadTeamChannels();
  try { logout(); } catch (e) { /* exitApp/renderSession 副作用不影响 epoch 递增 */ }
  resolveLogoutTeam();
  await pendingLogoutLoad;
  out.logoutStaleDropped = !Array.prototype.some.call(getEl('team-channel-list').children, function(c){
    return String(c.getAttribute('data-channel-id')) === 'TCH-LOGOUT';
  });
  globalThis.fetch = realFetch3;

  /* ================= P1-1：login() 切新用户前清空旧用户残留 ================= */
  state.token = 'tok'; state.projectId = 'P-OLD'; state.actor = {actor_id:'AGT-OLD', actor_type:'developer'}; state.restrictedTester = false;
  state.todoItems = [{todo_id:'TODO-RESIDUE',kind:'acceptance',title:'旧用户验收',task_id:'T9',status:'waiting'}];
  state.todoCounts = {total:1}; state.todoSelected = null; state.todoSelectedId = '';
  state.notifications = [{notification_id:'NTF-RESIDUE',is_unread:true,status:'pending',seq_id:1}];
  state.teamChannels = [{channel_id:'TCH-RESIDUE',display_name:'旧群'}];
  state.teamLiveBugs = [{case_id:'C1',module_key:'m',title:'旧问题超过八个字',status:'fixing'}];
  renderTeamChannels(state.teamChannels);
  var realFetchLogin = globalThis.fetch;
  globalThis.fetch = function(u,o){ var p=String(u); if(p.indexOf('/auth/me')>=0){ return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({actor_type:'developer',name:'新用户',gui_capabilities:[]});}}); } return realFetchLogin(u,o); };
  try { await login(); } catch (e) { /* enterApp 等 DOM 副作用不影响 resetTeamInbox */ }
  out.loginTodoEmpty = (state.todoItems||[]).length === 0;
  out.loginNoteEmpty = (state.notifications||[]).length === 0;
  out.loginChannelEmpty = (state.teamChannels||[]).length === 0;
  out.loginBugEmpty = (state.teamLiveBugs||[]).length === 0;
  out.loginBell = String(getEl('pending-bell-count').textContent);
  out.loginNavBadge = String(getEl('nav-inbox-badge').textContent);
  globalThis.fetch = realFetchLogin;

  /* ================= P1-1：logout 后挂起的频道/待办/通知/活 Bug 回包全部丢弃 ================= */
  state.token='tok'; state.projectId='P-OLD'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'}; state.restrictedTester=false;
  resetTeamInbox();
  var realFetchLo = globalThis.fetch;
  var lo = {};
  function pendLo(key, body){ return new Promise(function(res){ lo[key]=function(){ res({ok:true,status:200,json:function(){return Promise.resolve(body);}}); }; }); }
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/team-channels')>=0 && m==='GET' && p.indexOf('/messages')<0) return pendLo('ch',{channels:[{channel_id:'TCH-LEAK',display_name:'旧项目群',status:'active'}]});
    if(p.indexOf('/todo-center')>=0) return pendLo('todo',{items:[{todo_id:'TODO-LEAK',kind:'acceptance',title:'旧用户验收',task_id:'T1',status:'waiting',is_overdue:false}],counts:{acceptance:1},total:1,timeout_auto_approve:false});
    if(p.indexOf('/notifications')>=0 && m==='GET') return pendLo('note',{notifications:[{notification_id:'NTF-LEAK',seq_id:1,status:'pending',version:1,last_read_seq:0,is_unread:true,notification_kind:'human_action_required',event_id:'EVT-LEAK'}]});
    if(p.indexOf('/bug-center')>=0) return pendLo('bug',{items:[{case_id:'CASE-LEAK',module_key:'leak',title:'旧用户登录问题超过八字',status:'fixing',target_env:'staging'}]});
    return realFetchLo(u,o);
  };
  state.teamChannelId=''; state.teamChannels=[];
  var pCh = loadTeamChannels();
  var pTodo = loadInboxView();
  var pNote = pullTeamNotifications();
  var pBug = loadBugLiveCards();
  try { logout(); } catch (e) { /* 不清 projectId，仅靠 epoch/actor 门闩 */ }
  if(lo.ch) lo.ch(); if(lo.todo) lo.todo(); if(lo.note) lo.note(); if(lo.bug) lo.bug();
  await Promise.all([pCh,pTodo,pNote,pBug]);
  out.afterLogoutTodoIds = (state.todoItems||[]).map(function(it){return it.todo_id;});
  out.afterLogoutNoteIds = (state.notifications||[]).map(function(n){return n.notification_id;});
  out.afterLogoutChannelLeak = Array.prototype.some.call(getEl('team-channel-list').children, function(c){return c.getAttribute('data-channel-id')==='TCH-LEAK';});
  out.afterLogoutBugCards = getEl('team-live-bugs').children.length;
  out.afterLogoutBell = String(getEl('pending-bell-count').textContent);
  out.afterLogoutNavBadge = String(getEl('nav-inbox-badge').textContent);
  out.afterLogoutInboxBadge = String(getEl('inbox-badge').textContent);
  globalThis.fetch = realFetchLo;

  /* ================= P1-2：切项目后旧频道 DOM 立即清空 + 当前视图自动重载 ================= */
  state.token='tok'; state.projectId='P-A'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'}; state.restrictedTester=false; state.view='team';
  state.teamChannels=[{channel_id:'TCH-A',display_name:'A群'}]; renderTeamChannels(state.teamChannels);
  var realFetchSw = globalThis.fetch;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/team-channels')>=0 && m==='GET' && p.indexOf('/messages')<0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({channels:[{channel_id:'TCH-NEW',display_name:'新项目群',status:'active'}]});}});
    if(p.indexOf('/team-channels/TCH-NEW/messages')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({channel_id:'TCH-NEW',messages:[]});}});
    if(p.indexOf('/notifications')>=0 && m==='GET') return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({notifications:[]});}});
    if(p.indexOf('/bug-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    return realFetchSw(u,o);
  };
  var selP = getEl('project-select'); selP.value='P-B';
  switchProject();
  out.switchProjectOldCleared = !Array.prototype.some.call(getEl('team-channel-list').children, function(c){return c.getAttribute('data-channel-id')==='TCH-A';});
  await new Promise(function(res){ setTimeout(res, 50); });
  out.switchProjectReloaded = Array.prototype.some.call(getEl('team-channel-list').children, function(c){return c.getAttribute('data-channel-id')==='TCH-NEW';});
  globalThis.fetch = realFetchSw;

  /* ================= P2-1：去处理完整取证 → submitAccept 真实 POST → 2xx 回收待办 ================= */
  state.token='tok'; state.projectId='P1'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'}; state.restrictedTester=false; state.view='inbox';
  state.todoItems=[{todo_id:'TODO-acceptance-T1',kind:'acceptance',title:'验收任务甲',task_id:'T1',status:'waiting',is_overdue:false}];
  state.todoCounts={total:1}; state.todoSelectedId=''; state.todoSelected=null;
  renderInboxQueue(state.todoItems, state.todoCounts, false, false);
  var realFetchAc = globalThis.fetch;
  var accPost = 0;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/tasks/T1/git-deliveries')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[{delivery_id:'DEL-1',attempt_id:'ATT-1',revision_id:'REV-1',revision_no:2,base_sha:'a'.repeat(40),head_sha:'b'.repeat(40),branch_name:'feat/x'}]});}});
    if(p.indexOf('/attempts/ATT-1')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({evidence:{commands:[{command:'pytest',working_dir:'/w',exit_code:0,output_summary:'ok',env_summary:'py3',started_at:'2026-01-01T00:00:00Z',finished_at:'2026-01-01T00:01:00Z'}]}});}});
    if(p.indexOf('/tasks/T1/acceptance-reviews')>=0 && m==='POST'){ accPost++; return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({review_id:'AR-1'});}}); }
    return realFetchAc(u,o);
  };
  selectInboxItem('TODO-acceptance-T1');
  var procAc = await handleInboxAction('process');
  out.acceptanceRouted = procAc === 'routed';
  out.acceptanceDrawerTaskId = (state.activeTask && state.activeTask.id) || '';
  await submitAccept(true);
  out.acceptancePosted = accPost === 1;
  out.acceptanceTodoEmpty = (state.todoItems||[]).length === 0;
  out.acceptanceBell = String(getEl('pending-bell-count').textContent);
  out.acceptanceTotal = state.todoCounts.total;
  globalThis.fetch = realFetchAc;

  /* ================= R2-A1 第 3 轮回归：P1-1/P1-2/P1-3/P2-1/P2-2/P2-3 ================= */

  /* ---- P1-1：去处理 + loadTasks 在途回包登出后丢弃；下一用户 login 关闭抽屉 ---- */
  state.token='tok'; state.projectId='P-OLD'; state.actor={actor_id:'AGT-JIA',actor_type:'developer'}; state.restrictedTester=false; state.view='inbox';
  state.todoItems=[{todo_id:'TODO-PROC',kind:'acceptance',title:'旧用户验收',task_id:'T-OLD',status:'waiting',is_overdue:false}];
  state.todoCounts={total:1}; state.todoSelectedId=''; state.todoSelected=null; state.tasks=[]; state.activeTask=null;
  renderInboxQueue(state.todoItems, state.todoCounts, false, false);
  selectInboxItem('TODO-PROC');
  var realFetchP11 = globalThis.fetch;
  var gate11Resolve = null;
  var gate11 = new Promise(function(res){ gate11Resolve = res; });
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    var bodyFn = function(){
      if(p.indexOf('/tasks/T-OLD/git-deliveries')>=0) return {items:[{delivery_id:'DEL-OLD',attempt_id:'ATT-OLD',revision_id:'REV-OLD',revision_no:1,base_sha:'a'.repeat(40),head_sha:'b'.repeat(40),branch_name:'feat/old'}]};
      if(p.indexOf('/attempts/ATT-OLD')>=0) return {evidence:{commands:[{command:'pytest',working_dir:'/w',exit_code:0,output_summary:'ok',env_summary:'py3',started_at:'2026-01-01T00:00:00Z',finished_at:'2026-01-01T00:01:00Z'}]}};
      if(p.indexOf('/projects/P-OLD/tasks')>=0) return {items:[{id:'TASK-LEAK',title:'旧任务'}]};
      return {};
    };
    var gated = p.indexOf('/tasks/T-OLD/git-deliveries')>=0 || p.indexOf('/attempts/ATT-OLD')>=0 || (p.indexOf('/projects/P-OLD/tasks')>=0 && m==='GET');
    if(gated) return gate11.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve(bodyFn());}}; });
    return realFetchP11(u,o);
  };
  var pProc11 = handleInboxAction('process');
  var pTasks11 = loadTasks();
  try { logout(); } catch(e) { /* exitApp 等 DOM 副作用不影响门闩 */ }
  gate11Resolve();
  await Promise.all([pProc11, pTasks11]);
  out.p11TasksClean = (state.tasks||[]).length === 0;
  out.p11NoDrawer = (state.activeTask === null) && (getEl('detail-root').hidden !== false);
  out.p11ProcStale = (await pProc11) === 'stale';
  globalThis.fetch = realFetchP11;
  /* 下一用户 login：遗留在途抽屉/任务须被关闭清空 */
  state.token='tok2';
  state.activeTask={id:'T-OLD',title:'旧用户验收'}; state.tasks=['TASK-LEAK'];
  try { openDrawer(state.activeTask); } catch(e) {}
  var realFetchLogin2 = globalThis.fetch;
  globalThis.fetch = function(u,o){ var p=String(u); if(p.indexOf('/auth/me')>=0){ return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({actor_type:'developer',name:'乙',gui_capabilities:[]});}}); } return realFetchLogin2(u,o); };
  try { await login(); } catch(e) {}
  out.p11LoginDrawerClosed = getEl('detail-root').hidden !== false;
  out.p11LoginTaskCleared = (state.activeTask === null) && (state.tasks||[]).length === 0;
  globalThis.fetch = realFetchLogin2;

  /* ---- P1-2：甲挂起验收 2xx，登出→乙登录，放行甲 2xx 不得删乙待办/关乙抽屉 ---- */
  state.token='tok'; state.projectId='P-A'; state.actor={actor_id:'AGT-JIA',actor_type:'developer'}; state.restrictedTester=false; state.view='inbox';
  state.todoItems=[]; state.todoCounts={total:0}; state.todoSelectedId=''; state.todoSelected=null;
  var realFetchP12 = globalThis.fetch;
  var p12Release = null;
  var p12Gate = new Promise(function(res){ p12Release = res; });
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/tasks/T-OLD/acceptance-reviews')>=0 && m==='POST'){ return p12Gate.then(function(){ return {ok:true,status:200,json:function(){return Promise.resolve({review_id:'AR-X'});}}; }); }
    return realFetchP12(u,o);
  };
  state.activeTask={id:'T-OLD', title:'甲的任务', __inboxTodoId:'TODO-JIA', current_revision_id:'REV-1', current_revision_no:1, attempt_id:'ATT-1', base_sha:'a'.repeat(40), head_sha:'b'.repeat(40), branch_name:'feat/x', commands:[{command:'pytest',working_dir:'/w',exit_code:0,output_summary:'ok',env_summary:'py3',started_at:'2026-01-01T00:00:00Z',finished_at:'2026-01-01T00:01:00Z'}]};
  var p12Submit = submitAccept(true);
  try { logout(); } catch(e) {}
  state.token='tok2';
  var realFetchLoginB = globalThis.fetch;
  globalThis.fetch = function(u,o){ var p=String(u); if(p.indexOf('/auth/me')>=0){ return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({actor_type:'developer',name:'乙',gui_capabilities:[]});}}); } return realFetchLoginB(u,o); };
  try { await login(); } catch(e) {}
  globalThis.fetch = realFetchLoginB;
  state.projectId='P-B'; state.actor={actor_id:'AGT-YI',actor_type:'developer'};
  state.todoItems=[{todo_id:'TODO-OLD',kind:'acceptance',title:'乙的待办',task_id:'T-YI',status:'waiting',is_overdue:false}];
  state.todoCounts={total:1}; state.todoSelectedId=''; renderInboxQueue(state.todoItems, state.todoCounts, false, false);
  state.activeTask={id:'T-YI', title:'乙的抽屉'}; try { openDrawer(state.activeTask); } catch(e) {}
  p12Release();
  await p12Submit;
  out.p12YiTodoKept = (state.todoItems||[]).some(function(it){return it.todo_id==='TODO-OLD';});
  out.p12YiTotal = state.todoCounts.total;
  out.p12YiDrawerOpen = getEl('detail-root').hidden === false && !!state.activeTask && state.activeTask.id==='T-YI';
  globalThis.fetch = realFetchP12;

  /* ---- P1-3：真实派发 #project-select change 关闭抽屉，之后 submitAccept(true) 0 次 POST 旧任务 ---- */
  try { bind(); } catch(e) { /* 注册 project-select/change 等生产绑定 */ }
  state.token='tok'; state.projectId='P-OLD'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'}; state.restrictedTester=false; state.view='tasks';
  state.activeTask={id:'T-OLD', title:'旧项目任务', __inboxTodoId:'TODO-OLD', current_revision_id:'REV-1', current_revision_no:1, attempt_id:'ATT-1', base_sha:'a'.repeat(40), head_sha:'b'.repeat(40), branch_name:'feat/x', commands:[{command:'pytest',working_dir:'/w',exit_code:0,output_summary:'ok',env_summary:'py3',started_at:'2026-01-01T00:00:00Z',finished_at:'2026-01-01T00:01:00Z'}]};
  try { openDrawer(state.activeTask); } catch(e) {}
  var realFetchP13 = globalThis.fetch;
  var p13OldPost = 0;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/tasks/T-OLD/acceptance-reviews')>=0 && m==='POST'){ p13OldPost++; return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({review_id:'AR-OLD'});}}); }
    if(p.indexOf('/todo-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[{todo_id:'TODO-NEW',kind:'acceptance',title:'新项目',task_id:'T-NEW',status:'waiting',is_overdue:false}],counts:{acceptance:1},total:1,timeout_auto_approve:false});}});
    return realFetchP13(u,o);
  };
  var sel13=getEl('project-select'); sel13.value='P-B';
  sel13.dispatch('change',{target:{value:'P-B'}});
  await new Promise(function(res){setTimeout(res,30);});
  out.p13DrawerClosed = getEl('detail-root').hidden !== false;
  out.p13ActiveTaskCleared = state.activeTask === null;
  await submitAccept(true);
  out.p13NoOldPost = p13OldPost === 0;
  globalThis.fetch = realFetchP13;

  /* ---- P2-1：取证 404/缺证据绝不开抽屉，直接 missing_evidence 并保留待办 ---- */
  state.token='tok'; state.projectId='P1'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'}; state.restrictedTester=false; state.view='inbox';
  state.todoItems=[{todo_id:'TODO-BARE',kind:'acceptance',title:'只有标题',task_id:'T-BARE',status:'waiting',is_overdue:false}];
  state.todoCounts={total:1}; state.todoSelectedId=''; state.todoSelected=null; state.activeTask=null;
  try { closeDrawer(); } catch(e) {}
  renderInboxQueue(state.todoItems, state.todoCounts, false, false);
  selectInboxItem('TODO-BARE');
  clearError();
  var realFetchP21 = globalThis.fetch;
  globalThis.fetch = function(u,o){ var p=String(u);
    if(p.indexOf('/tasks/T-BARE/git-deliveries')>=0) return Promise.resolve({ok:false,status:404,json:function(){return Promise.resolve({error:{code:'not_found',message:'missing'}});}});
    return realFetchP21(u,o);
  };
  var procBare = await handleInboxAction('process');
  out.p21NotOpened = getEl('detail-root').hidden !== false && state.activeTask === null;
  out.p21Banner = String(getEl('error-banner').textContent||'').indexOf('缺少验收证据') >= 0;
  out.p21Kept = (state.todoItems||[]).some(function(it){return it.todo_id==='TODO-BARE';});
  out.p21ProcMissing = procBare === 'missing_evidence';
  globalThis.fetch = realFetchP21;

  /* ---- P2-2：bug_retest 先拉 detail，锁定 CASE-B 不被列表 CASE-OTHER 覆盖；关错不销、关对才销 ---- */
  state.token='tok'; state.projectId='P1'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'}; state.restrictedTester=false; state.view='inbox';
  state.todoItems=[{todo_id:'TODO-BUG',kind:'bug_retest',title:'待复测问题',case_id:'CASE-B',retest_id:'RT-B',object_id:'CASE-B',status:'waiting',is_overdue:false}];
  state.todoCounts={total:1}; state.todoSelectedId=''; state.todoSelected=null; state.__inboxBugTodo=null; state.__pinnedBugCaseId='';
  renderInboxQueue(state.todoItems, state.todoCounts, false, false);
  selectInboxItem('TODO-BUG');
  var realFetchP22 = globalThis.fetch;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/bug-cases/CASE-B/detail')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({case:{case_id:'CASE-B',title:'登录崩溃问题',status:'retesting',version:2},retests:[{retest_id:'RT-B',retest_round:1}]});}});
    if(p.indexOf('/projects/P1/bug-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[{case_id:'CASE-OTHER',title:'别的案子',status:'retesting',version:1}]});}});
    if(p.indexOf('/bug-cases/CASE-B/close')>=0 && m==='POST') return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({case:{case_id:'CASE-B',status:'closed'}});}});
    if(p.indexOf('/bug-cases/CASE-OTHER/close')>=0 && m==='POST') return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({case:{case_id:'CASE-OTHER',status:'closed'}});}});
    return realFetchP22(u,o);
  };
  var pbugProc = await handleInboxAction('process');
  out.p22DetailBound = state.activeBugCaseId === 'CASE-B' && state.__pinnedBugCaseId === 'CASE-B' && !!state.__inboxBugTodo && state.__inboxBugTodo.caseId==='CASE-B';
  await loadBugCenter();
  out.p22NotOverridden = state.activeBugCaseId === 'CASE-B';
  /* 关错案子：关闭目标 CASE-OTHER ≠ 待办锁定 CASE-B，不得销待办 */
  state.activeBugCaseId='CASE-OTHER'; state.activeRetestId='RT-X'; state.activeBugCaseVersion=1;
  getEl('bug-retest-evidence-sha').value='a'.repeat(64);
  getEl('bug-retest-fix-task').value='T-FIX'; getEl('bug-retest-env').value='staging';
  var p22WrongClose = await runBugOneClick('close');
  out.p22WrongCloseKept = (state.todoItems||[]).some(function(it){return it.todo_id==='TODO-BUG';});
  /* 关对案子：CASE-B 2xx 才回收 */
  state.activeBugCaseId='CASE-B'; state.activeRetestId='RT-B'; state.activeBugCaseVersion=2;
  var p22CloseOk = await runBugOneClick('close');
  out.p22Closed = p22CloseOk === true;
  out.p22TodoRemoved = !(state.todoItems||[]).some(function(it){return it.todo_id==='TODO-BUG';});
  globalThis.fetch = realFetchP22;

  /* ---- P2-3：team 视图 #project-select change 切项目后重拉 todo-center 恢复红点与铃铛 ---- */
  state.token='tok'; state.projectId='P-A'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'}; state.restrictedTester=false; state.view='team';
  state.governancePendingTotal=4; getEl('nav-inbox-badge').textContent='4'; setPendingBellCount(4);
  var realFetchP23 = globalThis.fetch;
  var p23TodoCalls = 0;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/team-channels')>=0 && m==='GET' && p.indexOf('/messages')<0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({channels:[{channel_id:'TCH-C',display_name:'C群',status:'active'}]});}});
    if(p.indexOf('/team-channels/TCH-C/messages')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({channel_id:'TCH-C',messages:[]});}});
    if(p.indexOf('/notifications')>=0 && m==='GET') return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({notifications:[]});}});
    if(p.indexOf('/bug-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    if(p.indexOf('/todo-center')>=0){ p23TodoCalls++; return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[{todo_id:'T1',kind:'acceptance',title:'x',task_id:'T1',status:'waiting',is_overdue:false}],counts:{acceptance:4},total:4,timeout_auto_approve:false});}}); }
    return realFetchP23(u,o);
  };
  var selP23=getEl('project-select'); selP23.value='P-C';
  selP23.dispatch('change',{target:{value:'P-C'}});
  await new Promise(function(res){setTimeout(res,60);});
  out.p23TodoRequested = p23TodoCalls >= 1;
  out.p23NavBadge = String(getEl('nav-inbox-badge').textContent);
  out.p23Bell = String(getEl('pending-bell-count').textContent);
  out.p23Channel = Array.prototype.some.call(getEl('team-channel-list').children, function(c){return c.getAttribute('data-channel-id')==='TCH-C';});
  globalThis.fetch = realFetchP23;

  /* ================= R2-A1 第 3 轮（grok 第 3 轮）：跨上下文零残留 ================= */
  function buttonsUnder(rootId){
    var acc = [];
    (function walk(n){ (n.children||[]).forEach(function(c){ if(String(c.tagName)==='BUTTON') acc.push(c); walk(c); }); })(getEl(rootId));
    return acc;
  }

  /* ---- P3-1（P1-1 + P2-1）：tasks 视图切项目，旧任务/成果按钮立即清零、旧按钮引用也不得再发 POST，并自动拉新项目任务 ---- */
  state.token='tok'; state.projectId='P-OLD'; state.actor={actor_id:'AGT-DEV',actor_type:'developer'}; state.restrictedTester=false; state.view='tasks';
  state.activeTask=null;
  state.tasks=[{id:'T-OLD',title:'旧项目任务',lifecycle_status:'doing',version:1,current_revision_id:'REV-OLD',current_revision_no:1,attempt_id:'ATT-OLD',base_sha:'a'.repeat(40),head_sha:'b'.repeat(40),branch_name:'feat/old',commands:[{command:'pytest',working_dir:'/w',exit_code:0,output_summary:'ok',env_summary:'py3',started_at:'2026-01-01T00:00:00Z',finished_at:'2026-01-01T00:01:00Z'}]}];
  renderHumanGroups();
  renderOutcomes({items:[{task_id:'T-OLD',delivery_id:'DEL-OLD',lifecycle_status:'doing',plain_summary:'旧项目成果'}]});
  var oldPause = buttonsUnder('human-task-groups').filter(function(b){ return String(b.textContent)==='暂停一下'; })[0];
  var oldPatch = buttonsUnder('human-task-groups').filter(function(b){ return String(b.textContent)==='改需求'; })[0];
  var oldAccept = buttonsUnder('outcome-list').filter(function(b){ return String(b.textContent)==='确认满意'; })[0];
  out.p31ButtonsBefore = !!oldPause && !!oldPatch && !!oldAccept;
  var realFetchP31 = globalThis.fetch;
  var p31OldPosts = 0; var p31TaskCalls = 0;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/projects/P-B/tasks')>=0 && m==='GET'){ p31TaskCalls++; return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[{id:'T-NEW',title:'新项目任务',lifecycle_status:'doing',version:1}]});}}); }
    if(p.indexOf('/projects/P-B/delivery-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    if(p.indexOf('/projects/P-B/bug-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    if(p.indexOf('/todo-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[],counts:{},total:0,timeout_auto_approve:false});}});
    if(p.indexOf('/tasks/T-OLD/pause')>=0 && m==='POST'){ p31OldPosts++; return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({});}}); }
    if(p.indexOf('/tasks/T-OLD/acceptance-reviews')>=0 && m==='POST'){ p31OldPosts++; return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({review_id:'AR-OLD'});}}); }
    if(p.indexOf('/tasks/T-OLD/git-deliveries')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[{delivery_id:'DEL-OLD',attempt_id:'ATT-OLD',revision_id:'REV-OLD',revision_no:1,base_sha:'a'.repeat(40),head_sha:'b'.repeat(40),branch_name:'feat/old'}]});}});
    if(p.indexOf('/attempts/ATT-OLD')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({evidence:{commands:[{command:'pytest',working_dir:'/w',exit_code:0,output_summary:'ok',env_summary:'py3',started_at:'2026-01-01T00:00:00Z',finished_at:'2026-01-01T00:01:00Z'}]}});}});
    return realFetchP31(u,o);
  };
  var sel31=getEl('project-select'); sel31.value='P-B';
  sel31.dispatch('change',{target:{value:'P-B'}});
  out.p31OldButtonsAfter = buttonsUnder('human-task-groups').filter(function(b){
      return String(b.textContent)==='暂停一下' || String(b.textContent)==='改需求';
    }).length === 0
    && buttonsUnder('outcome-list').filter(function(b){ return String(b.textContent)==='确认满意'; }).length === 0;
  await new Promise(function(res){setTimeout(res,50);});
  out.p31TasksRequested = p31TaskCalls >= 1;
  if(oldPause) oldPause.dispatch('click',{});
  if(oldPatch) oldPatch.dispatch('click',{});
  if(oldAccept) oldAccept.dispatch('click',{});
  await submitAccept(true);
  await new Promise(function(res){setTimeout(res,60);});
  out.p31NoOldPosts = p31OldPosts === 0;
  out.p31DrawerClosed = getEl('detail-root').hidden !== false && state.activeTask === null;
  globalThis.fetch = realFetchP31;

  /* ---- P3-2（P1-2）：切项目 / 登出 / 换用户登录均清零 Bug 与复测上下文，旧案子不可再关闭 ---- */
  state.token='tok'; state.projectId='P-A'; state.actor={actor_id:'AGT-JIA',actor_type:'developer'}; state.restrictedTester=false; state.view='tasks';
  setActiveBugCase({case_id:'CASE-A',version:3,retest_id:'RT-A',title:'旧案子',status:'retesting',current_fix_task_id:'T-FIX'});
  getEl('bug-retest-fix-task').value='T-FIX';
  getEl('bug-retest-evidence-sha').value='a'.repeat(64);
  getEl('bug-retest-sha').value='b'.repeat(40);
  getEl('bug-retest-evidence').value='EVID-1';
  out.p32BoundBefore = state.activeBugCaseId==='CASE-A' && state.activeRetestId==='RT-A'
    && String(getEl('res-case-id').value)==='CASE-A' && String(getEl('bug-retest-fix-task').value)==='T-FIX';
  var realFetchP32 = globalThis.fetch;
  var p32ClosePosts = 0;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/bug-cases/CASE-A/close')>=0 && m==='POST'){ p32ClosePosts++; return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({case:{case_id:'CASE-A',status:'closed'}});}}); }
    if(p.indexOf('/projects/P-C/tasks')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    if(p.indexOf('/projects/P-C/delivery-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    if(p.indexOf('/projects/P-C/bug-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    if(p.indexOf('/todo-center')>=0) return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[],counts:{},total:0,timeout_auto_approve:false});}});
    return realFetchP32(u,o);
  };
  var sel32=getEl('project-select'); sel32.value='P-C';
  sel32.dispatch('change',{target:{value:'P-C'}});
  await new Promise(function(res){setTimeout(res,50);});
  out.p32ProjectCleared = state.activeBugCaseId==='' && state.activeRetestId===''
    && String(getEl('res-case-id').value)==='' && String(getEl('bug-retest-fix-task').value)===''
    && String(getEl('bug-retest-evidence-sha').value)==='';
  var p32CloseAfterProject = await runBugOneClick('close');
  out.p32CloseNoPost = p32ClosePosts === 0 && p32CloseAfterProject === false;
  /* 再次选定案子后 logout → 乙 login，仍须清零 */
  setActiveBugCase({case_id:'CASE-A',version:3,retest_id:'RT-A',title:'旧案子',status:'retesting',current_fix_task_id:'T-FIX'});
  getEl('bug-retest-fix-task').value='T-FIX';
  getEl('bug-retest-evidence-sha').value='a'.repeat(64);
  getEl('bug-retest-sha').value='b'.repeat(40);
  getEl('bug-retest-evidence').value='EVID-1';
  try { logout(); } catch(e) {}
  out.p32LogoutCleared = state.activeBugCaseId==='' && state.activeRetestId===''
    && String(getEl('res-case-id').value)==='' && String(getEl('bug-retest-fix-task').value)==='';
  state.token='tok2';
  var realFetchLoginP32 = globalThis.fetch;
  globalThis.fetch = function(u,o){ var p=String(u); if(p.indexOf('/auth/me')>=0){ return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({actor_id:'AGT-YI',actor_type:'developer',name:'乙',gui_capabilities:[]});}}); } return realFetchLoginP32(u,o); };
  try { await login(); } catch(e) {}
  globalThis.fetch = realFetchP32;
  out.p32LoginCleared = state.activeBugCaseId==='' && state.activeRetestId===''
    && String(getEl('res-case-id').value)==='' && String(getEl('bug-retest-fix-task').value)===''
    && String(getEl('bug-retest-evidence-sha').value)==='';
  var p32CloseAfterLogin = await runBugOneClick('close');
  out.p32LoginCloseNoPost = p32ClosePosts === 0 && p32CloseAfterLogin === false;

  /* ================= R2-A1 第 4 轮（grok P1-1）：在途成果验收换用户/切项目门闩 ================= */
  /* 场景 A：点「确认满意」→ GET /git-deliveries/DEL-OLD 携带 tok-jia 停住 → logout() → tok-yi login() → 放行 */
  state.token='tok-jia'; state.projectId='P-OLD'; state.actor={actor_id:'AGT-JIA',actor_type:'developer'}; state.restrictedTester=false; state.view='tasks';
  clearError();
  renderOutcomes({items:[{task_id:'T-OLD',delivery_id:'DEL-OLD',lifecycle_status:'doing',plain_summary:'甲的旧成果'}]});
  var p41Btn = buttonsUnder('outcome-list').filter(function(b){ return String(b.textContent)==='确认满意'; })[0];
  var realFetchP41 = globalThis.fetch;
  var p41ReleaseDelivery = null;
  var p41DeliveryGate = new Promise(function(res){ p41ReleaseDelivery = res; });
  var p41DeliverySeen = false;
  var p41DeliveryAuth = '';
  var p41AttemptCalls = 0;
  var p41AcceptPosts = 0;
  var p41OldTasksReloads = 0;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET'; var auth=(o&&o.headers&&(o.headers['X-Actor-Token']||o.headers.Authorization))||'';
    if(p.indexOf('/git-deliveries/DEL-OLD')>=0 && m==='GET'){
      p41DeliverySeen = true; p41DeliveryAuth = auth;
      return p41DeliveryGate.then(function(){
        return {ok:true,status:200,json:function(){return Promise.resolve({delivery:{delivery_id:'DEL-OLD',attempt_id:'ATT-OLD',revision_id:'REV-OLD',revision_no:1,base_sha:'a'.repeat(40),head_sha:'b'.repeat(40),branch_name:'feat/old'}});}};
      });
    }
    if(p.indexOf('/attempts/ATT-OLD')>=0){
      p41AttemptCalls++;
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({evidence:{commands:[{command:'pytest',working_dir:'/w',exit_code:0,output_summary:'ok',env_summary:'py3',started_at:'2026-01-01T00:00:00Z',finished_at:'2026-01-01T00:01:00Z'}]}});}});
    }
    if(p.indexOf('/tasks/T-OLD/acceptance-reviews')>=0 && m==='POST'){
      p41AcceptPosts++;
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({review_id:'AR-STALE'});}});
    }
    if(p.indexOf('/projects/P-OLD/tasks')>=0 && m==='GET'){
      p41OldTasksReloads++;
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    }
    if(p.indexOf('/auth/me')>=0){
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({actor_id:'AGT-YI',actor_type:'developer',name:'乙',gui_capabilities:[]});}});
    }
    if(p.indexOf('/projects')>=0 && m==='GET'){
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    }
    return realFetchP41(u,o);
  };
  if(p41Btn) p41Btn.dispatch('click',{});
  await new Promise(function(res){setTimeout(res,20);});
  try { logout(); } catch(e) {}
  state.token='tok-yi';
  try { await login(); } catch(e) {}
  clearError();
  p41ReleaseDelivery();
  await new Promise(function(res){setTimeout(res,60);});
  out.p41DeliveryPaused = p41DeliverySeen && p41DeliveryAuth === 'tok-jia';
  out.p41NoFollowupAttempt = p41AttemptCalls === 0;
  out.p41NoAcceptPost = p41AcceptPosts === 0;
  out.p41NoStaleReload = p41OldTasksReloads === 0;
  out.p41NoErrorBanner = String(getEl('error-banner').textContent||'').trim() === '';
  globalThis.fetch = realFetchP41;

  /* 场景 B：GET /attempts/ATT-OLD 停住期间切项目到 P-B，放行后不得发 POST /acceptance-reviews */
  state.token='tok-jia'; state.projectId='P-OLD'; state.actor={actor_id:'AGT-JIA',actor_type:'developer'}; state.restrictedTester=false; state.view='tasks';
  clearError();
  var realFetchP41B = globalThis.fetch;
  var p41BReleaseAttempt = null;
  var p41BAttemptGate = new Promise(function(res){ p41BReleaseAttempt = res; });
  var p41BAttemptSeen = false;
  var p41BAcceptPosts = 0;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET';
    if(p.indexOf('/git-deliveries/DEL-OLD')>=0 && m==='GET'){
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({delivery:{delivery_id:'DEL-OLD',attempt_id:'ATT-OLD',revision_id:'REV-OLD',revision_no:1,base_sha:'a'.repeat(40),head_sha:'b'.repeat(40),branch_name:'feat/old'}});}});
    }
    if(p.indexOf('/attempts/ATT-OLD')>=0 && m==='GET'){
      p41BAttemptSeen = true;
      return p41BAttemptGate.then(function(){
        return {ok:true,status:200,json:function(){return Promise.resolve({evidence:{commands:[{command:'pytest',working_dir:'/w',exit_code:0,output_summary:'ok',env_summary:'py3',started_at:'2026-01-01T00:00:00Z',finished_at:'2026-01-01T00:01:00Z'}]}});}};
      });
    }
    if(p.indexOf('/tasks/T-OLD/acceptance-reviews')>=0 && m==='POST'){
      p41BAcceptPosts++;
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({review_id:'AR-STALE-B'});}});
    }
    if(p.indexOf('/projects/P-B/')>=0 || p.indexOf('/todo-center')>=0){
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[],counts:{},total:0,timeout_auto_approve:false});}});
    }
    return realFetchP41B(u,o);
  };
  var p41BReview = submitOutcomeReview({task_id:'T-OLD',delivery_id:'DEL-OLD'}, true);
  await new Promise(function(res){setTimeout(res,20);});
  var sel41B = getEl('project-select'); sel41B.value='P-B';
  sel41B.dispatch('change',{target:{value:'P-B'}});
  clearError();
  p41BReleaseAttempt();
  await p41BReview;
  await new Promise(function(res){setTimeout(res,40);});
  out.p41BAttemptPaused = p41BAttemptSeen === true;
  out.p41BNoAcceptPost = p41BAcceptPosts === 0;
  out.p41BNoErrorBanner = String(getEl('error-banner').textContent||'').trim() === '';
  globalThis.fetch = realFetchP41B;

  /* ================= R2-A1 第 5 轮（grok P1-1 / P1-2）：工作台登出清 DOM 与在途项目/会话回包门闩 ================= */
  /* P5-1（P1-1）：登出清工作台 DOM + 旧对话按钮/在途 loadConversations/selectConversation 不得泄密或用乙令牌拉旧会话 */
  state.token='tok-jia'; state.projectId='P-OLD'; state.actor={actor_id:'AGT-JIA',actor_type:'developer',name:'甲'}; state.restrictedTester=false; state.view='workbench';
  state.conversations=[{id:'CONV-OLD',title:'甲的旧对话'}];
  state.messages=[{role:'user',body:'甲的秘密内容'}];
  renderConversations();
  renderMessages();
  out.p51DomBefore = textOf(getEl('session-list')).indexOf('甲的旧对话')>=0
    && textOf(getEl('chat-log')).indexOf('甲的秘密内容')>=0;
  var p51OldConvBtn = buttonsUnder('session-list')[0] || null;
  var realFetchP51 = globalThis.fetch;
  var p51ReleaseConvs = null;
  var p51ConvsGate = new Promise(function(res){ p51ReleaseConvs = res; });
  var p51ReleaseMsgs = null;
  var p51MsgsGate = new Promise(function(res){ p51ReleaseMsgs = res; });
  var p51OldMsgCallsByYi = 0;
  var p51OldConvCallsByYi = 0;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET'; var auth=(o&&o.headers&&(o.headers['X-Actor-Token']||o.headers.Authorization))||'';
    if(p.indexOf('/projects/P-OLD/workbench/conversations')>=0 && m==='GET'){
      if(auth==='tok-yi') p51OldConvCallsByYi++;
      return p51ConvsGate.then(function(){
        return {ok:true,status:200,json:function(){return Promise.resolve({items:[{id:'CONV-OLD',title:'甲的旧对话'}]});}};
      });
    }
    if(p.indexOf('/workbench/conversations/CONV-OLD/messages')>=0 && m==='GET'){
      if(auth==='tok-yi') p51OldMsgCallsByYi++;
      return p51MsgsGate.then(function(){
        return {ok:true,status:200,json:function(){return Promise.resolve({items:[{role:'user',body:'甲的秘密内容'}]});}};
      });
    }
    if(p.indexOf('/auth/me')>=0){
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({actor_id:'AGT-YI',actor_type:'developer',name:'乙',gui_capabilities:[]});}});
    }
    if(p==='/api/v1/projects' && m==='GET'){
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[{id:'P-YI',name:'乙项目'}]});}});
    }
    if(p.indexOf('/projects/P-YI/workbench/conversations')>=0 && m==='GET'){
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    }
    return realFetchP51(u,o);
  };
  var p51InflightConvs = loadConversations();
  var p51InflightMsgs = selectConversation('CONV-OLD');
  await new Promise(function(res){setTimeout(res,20);});
  logout();
  out.p51LogoutDomCleared = state.conversations.length===0 && state.messages.length===0
    && textOf(getEl('session-list')).indexOf('甲的旧对话')<0
    && textOf(getEl('chat-log')).indexOf('甲的秘密内容')<0;
  state.token='tok-yi';
  await login();
  await new Promise(function(res){setTimeout(res,20);});
  p51ReleaseConvs();
  p51ReleaseMsgs();
  await Promise.all([p51InflightConvs.catch(function(){}), p51InflightMsgs.catch(function(){})]);
  if(p51OldConvBtn) p51OldConvBtn.dispatch('click',{});
  await new Promise(function(res){setTimeout(res,40);});
  out.p51YiNoOldConvLeak = textOf(getEl('session-list')).indexOf('甲的旧对话')<0
    && state.conversations.every(function(c){ return c.id!=='CONV-OLD'; });
  out.p51YiNoOldMsgLeak = textOf(getEl('chat-log')).indexOf('甲的秘密内容')<0
    && state.messages.length===0;
  out.p51YiNoOldConvGet = p51OldMsgCallsByYi === 0 && p51OldConvCallsByYi === 0;
  globalThis.fetch = realFetchP51;

  /* P5-2（P1-2）：两条 GET /api/v1/projects 并发挂起（甲旧回包先放行、乙回包后放行），不得把乙的 projectId 写成 P-OLD */
  state.token='tok-jia'; state.projectId=''; state.projects=[]; state.actor={actor_id:'AGT-JIA',actor_type:'developer',name:'甲'}; state.restrictedTester=false; state.view='workbench';
  var realFetchP52 = globalThis.fetch;
  var p52ReleaseOldProj = null;
  var p52OldProjGate = new Promise(function(res){ p52ReleaseOldProj = res; });
  var p52ReleaseYiProj = null;
  var p52YiProjGate = new Promise(function(res){ p52ReleaseYiProj = res; });
  var p52OldProjSeen = false;
  var p52YiProjSeen = false;
  var p52OldTasksCalls = 0;
  var p52YiTasksCalls = 0;
  globalThis.fetch = function(u,o){ var p=String(u); var m=(o&&o.method)||'GET'; var auth=(o&&o.headers&&(o.headers['X-Actor-Token']||o.headers.Authorization))||'';
    if(p==='/api/v1/projects' && m==='GET'){
      if(auth==='tok-jia'){
        p52OldProjSeen = true;
        return p52OldProjGate.then(function(){
          return {ok:true,status:200,json:function(){return Promise.resolve({items:[{id:'P-OLD',name:'甲旧项目'}]});}};
        });
      }
      if(auth==='tok-yi'){
        p52YiProjSeen = true;
        return p52YiProjGate.then(function(){
          return {ok:true,status:200,json:function(){return Promise.resolve({items:[{id:'P-YI',name:'乙项目'}]});}};
        });
      }
    }
    if(p.indexOf('/auth/me')>=0){
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({actor_id:'AGT-YI',actor_type:'developer',name:'乙',gui_capabilities:[]});}});
    }
    if(p.indexOf('/projects/P-OLD/tasks')>=0 && m==='GET'){
      p52OldTasksCalls++;
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    }
    if(p.indexOf('/projects/P-YI/tasks')>=0 && m==='GET'){
      p52YiTasksCalls++;
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    }
    if(p.indexOf('/delivery-center')>=0 || p.indexOf('/bug-center')>=0 || p.indexOf('/workbench/conversations')>=0){
      return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve({items:[]});}});
    }
    return realFetchP52(u,o);
  };
  var p52OldLoad = loadProjects();
  await new Promise(function(res){setTimeout(res,20);});
  logout();
  state.token='tok-yi';
  await login();
  await new Promise(function(res){setTimeout(res,20);});
  p52ReleaseOldProj();
  await new Promise(function(res){setTimeout(res,25);});
  p52ReleaseYiProj();
  await p52OldLoad.catch(function(){});
  await new Promise(function(res){setTimeout(res,40);});
  out.p52BothProjectsPaused = p52OldProjSeen && p52YiProjSeen;
  out.p52ProjectsOnlyYi = state.projects.map(function(x){return x.id;}).join(',') === 'P-YI';
  out.p52ProjectIdIsYi = state.projectId === 'P-YI';
  switchView('tasks');
  await new Promise(function(res){setTimeout(res,40);});
  out.p52NoOldTasksGet = p52OldTasksCalls === 0;
  out.p52YiTasksRequested = p52YiTasksCalls >= 1;
  globalThis.fetch = realFetchP52;

  return out;
})();
`;

try {
  vm.runInContext(appSrc + '\n' + teamSrc + '\n' + checks, sandbox, { filename: 'app_team_inbox.js' });
  sandbox.__RUN.then(
    (out) => process.stdout.write(JSON.stringify({ ok: true, out })),
    (e) => process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }))
  );
} catch (e) {
  process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.stack) || e) }));
}
