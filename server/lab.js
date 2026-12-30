'use strict';

const BASE = '/guiguillm/api';
const $ = (id) => document.getElementById(id);
const columns = {year: '年', month: '月', day: '日', hour: '时'};
const state = {
  user: null, scope: 'self', area: 'chat', initialSession: null, total: 0, sessions: [], cursor: null, detail: null, turnId: null,
  registering: false, writing: false, loading: false, selection: null, epoch: 0,
  drafts: new Map(), sendDrafts: new Map(), requests: new Map()
};
const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};
const makeButton = (label, cls, action) => {
  const b = el('button', cls, label); b.type = 'button'; b.addEventListener('click', action); return b;
};
const blank = (title, help = '') => {
  const box = el('div', 'empty'); box.append(el('strong', '', title), document.createTextNode(help)); return box;
};
const current = () => state.detail?.session || null;
const viewingAll = () => state.scope === 'all';
const readOnly = () => !!current() && viewingAll() && current().username !== state.user.username;
const admin = () => state.user?.role === 'admin';
const pathFor = (id, tail = '') => (viewingAll() && (!tail || tail === '/export') ? '/admin/sessions/' : '/sessions/') + encodeURIComponent(id) + tail;
const when = (at) => {
  if (!at) return '';
  const date = new Date(at);
  return Number.isNaN(date.getTime()) ? '' : new Intl.DateTimeFormat('zh-CN', {
    year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false
  }).format(date);
};
const compact = (value, n = 30) => Array.from(String(value || '').replace(/\s+/g, ' ').trim()).slice(0, n).join('');
const errorText = (e) => e?.message || '操作失败，请重试。';

async function api(path, method = 'GET', body) {
  let res;
  try {
    res = await fetch(BASE + path, {
      method, credentials:'same-origin', cache:'no-store',
      headers: body === undefined ? {Accept:'application/json'} : {'Content-Type':'application/json',Accept:'application/json'},
      body: body === undefined ? undefined : JSON.stringify(body)
    });
  } catch { throw new Error('网络连接中断，请重试。'); }
  let data = {};
  try { data = await res.json(); } catch { if (res.ok) throw new Error('服务器返回了无法读取的结果。'); }
  if (!res.ok) {
    const err = new Error(data.error?.message || ('请求失败（' + res.status + '）。'));
    err.status = res.status;
    err.code = data.error?.code;
    if (res.status === 401 && state.user && !['/login', '/register', '/logout'].includes(path)) signedOut();
    throw err;
  }
  return data;
}

function showNotice(message, isError = false) {
  const box = $('notice');
  box.textContent = message; box.hidden = !message; box.dataset.kind = isError ? 'error' : 'info';
}
function showError(id, message) {
  $(id).textContent = message; $(id).hidden = !message;
}
function switchAuth(registering) {
  state.registering = registering;
  $('auth-title').textContent = registering ? '注册测试账号' : '登录调试台';
  $('auth-intro').textContent = registering ? '调试台和癸癸 App 共用账号。已在 App 注册？请直接返回登录。' : '使用癸癸 App 的手机号、用户名和密码登录，无需重复注册。';
  $('auth-submit').textContent = registering ? '注册并进入' : '登录';
  $('auth-switch-label').textContent = registering ? '已有账号？' : '还没有账号？';
  $('auth-switch').textContent = registering ? '返回登录' : '注册账号';
  $('password').autocomplete = registering ? 'new-password' : 'current-password';
  $('password').value = '';
  showError('auth-error', '');
}
function signedOut() {
  state.epoch++; state.user = null; state.scope = 'self'; state.sessions = []; state.cursor = null;
  state.detail = null; state.turnId = null; state.selection = null; state.writing = false; state.loading = false;
  state.drafts.clear(); state.sendDrafts.clear(); state.requests.clear(); closeMenu();
  state.area = 'chat'; state.initialSession = null; window.MaterialReview.reset();
  window.DaoDesk.reset(); $('dao-desk').hidden = true;
  $('materials-desk').hidden = $('main-nav').hidden = true; document.body.classList.remove('signed-in');
  for (const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
  $('edit-comment-text').value = $('session-title-input').value = '';
  for (const id of ['chat-list','comment-list','history-list','chart-values','turn-picker']) $(id).replaceChildren();
  $('prompt').value = $('comment').value = $('account-name').textContent = '';
  $('account-tools').hidden = $('desk').hidden = $('startup').hidden = true;
  $('auth-screen').hidden = false;
  switchAuth(false);
}
function setPane(name) {
  $('workspace').dataset.pane = name;
  const target = $(name === 'chat' ? 'chat-list' : 'comment-list');
  if (target.dataset.pendingTarget) scrollToItem(target, target.dataset.pendingTarget);
  for (const b of $('dash-tabs').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.pane === name));
}
function setControls() {
  const locked = state.writing || state.loading;
  const enabled = !!current() && !readOnly();
  const active = enabled && !!state.turnId;
  const session = current();
  $('history-panel').hidden = !!session;
  $('dash-tabs').hidden = $('workspace').hidden = !session;
  $('back-history').hidden = !session;
  $('back-history').disabled = $('refresh-history').disabled = locked;
  $('refresh-history').hidden = !!session;
  $('rename-session').hidden = !enabled;
  $('rename-session').disabled = locked;
  $('new-session').hidden = readOnly();
  $('new-session').disabled = $('more-sessions').disabled = $('logout').disabled = locked;
  for (const b of $('scope-tabs').querySelectorAll('button')) {
    b.disabled = locked; b.setAttribute('aria-pressed', String(b.dataset.scope === state.scope));
  }
  $('scope-tabs').hidden = !admin() || !!session;
  $('export-all').hidden = !viewingAll() || !!session;
  $('export-session').hidden = !admin() || !session;
  if (admin() && session) $('export-session').href = BASE + '/admin/sessions/' + session.id + '/export';
  else $('export-session').removeAttribute('href');
  $('more-sessions').hidden = !state.cursor;
  $('send-area').hidden = $('comment-area').hidden = readOnly();
  $('edit-chart').hidden = readOnly();
  $('edit-chart').disabled = !enabled || locked;
  $('prompt').disabled = !enabled || locked;
  $('send').disabled = !enabled || locked || !recentPrompt();
  $('comment').disabled = !active || locked;
  $('save-comment').disabled = !active || locked || !$('comment').value.trim();
  $('insert-ref').disabled = !active || locked || !state.detail?.anchors?.length;
  $('turn-picker').disabled = !state.turnId;
  $('goto-turn').disabled = !state.turnId;
}
function recentPrompt() { return $('prompt').value.trim().length > 0; }

async function startUser(user) {
  state.user = user; const initial = new URLSearchParams(location.hash.slice(1));
  state.scope = admin() && initial.get('scope') !== 'self' ? 'all' : 'self';
  $('account-name').textContent = user.username;
  $('auth-screen').hidden = $('startup').hidden = true;
  $('learning-link').hidden = !admin();
  $('account-tools').hidden = $('main-nav').hidden = false; document.body.classList.add('signed-in');
  state.initialSession = initial.get('session');
  setPane('chat');
  await switchArea(['dao','materials'].includes(initial.get('page')) ? initial.get('page') : 'chat');
}
async function switchArea(area) {
  if (!state.user) return;
  if (state.area === 'dao' && area !== 'dao') window.DaoDesk.leave();
  state.area = area;
  const materials = area === 'materials';
  $('desk').hidden = area !== 'chat'; $('materials-desk').hidden = !materials;
  $('dao-desk').hidden = area !== 'dao';
  for (const button of $('main-nav').querySelectorAll('[data-area]')) {
    button.setAttribute('aria-pressed', String(button.dataset.area === area));
  }
  if (area === 'dao') {
    closeMenu(); window.MaterialReview.leave();
    await window.DaoDesk.enter(state.user);
    return;
  }
  syncHash();
  if (materials) {
    closeMenu(); await window.MaterialReview.enter();
  } else {
    window.MaterialReview.leave();
    if (!current() && !state.loading) await loadSessions(state.initialSession);
  }
}
function rememberDrafts() {
  if (!current() || readOnly()) return;
  const sid = current().id;
  state.sendDrafts.set(sid, $('prompt').value);
  if (state.turnId) state.drafts.set(sid + '/' + state.turnId, $('comment').value);
}
function syncHash() {
  if (state.area === 'dao') return;
  const hash = new URLSearchParams({scope:state.scope});
  if (state.area === 'materials') {
    hash.set('page','materials');
    const work=new URLSearchParams(location.hash.slice(1)).get('work');
    if(work) hash.set('work',work);
  }
  if (current() || state.initialSession) hash.set('session', current()?.id || state.initialSession);
  history.replaceState(state.area === 'materials' ? history.state : null, '', location.pathname + '#' + hash);
}
function latestTag(label = '最新') {
  return el('span', 'latest-tag', label);
}
function paintSessions() {
  const list = $('history-list');
  list.replaceChildren();
  $('history-empty').hidden = state.sessions.length > 0;
  $('history-empty').textContent = state.loading ? '正在读取测试历史…' : '暂无测试记录，点击「新建会话」开始测试。';
  $('history-count').textContent = '共 ' + state.total + ' 个会话';
  state.sessions.forEach((session, index) => {
    const tr = el('tr');
    tr.dataset.session = session.id;
    const title = el('td', 'history-name');
    const name = makeButton(session.title || '测试会话', 'history-title', () => selectSession(session.id));
    title.append(name);
    if (session.first_question && !session.first_question.startsWith(session.title)) {
      title.append(el('div','history-question',session.first_question));
    }
    const updated = el('td', 'history-time');
    const at = el('time', '', when(session.updated_at));
    at.dateTime = session.updated_at;
    updated.append(at);
    if (index === 0) {
      const tag = latestTag();
      const actions = {title:'修改会话名', chart:'调整八字', comment:'更新评注', anchor:'新增标注', turn:'更新对话', created:'新建会话'};
      tag.title = actions[session.latest_activity?.type] || '最近更新';
      updated.append(tag);
    }
    const count = el('td', 'history-comments', session.comment_count ? session.comment_count + ' 条' : '暂无评注');
    if (session.comment_count) count.classList.add('has-comments');
    tr.append(el('td', 'history-user', session.username), title, updated,
      el('td', 'history-turns', session.turn_count + ' 轮'), count);
    tr.addEventListener('click', event => {
      if (!event.target.closest('button') && !window.getSelection()?.toString()) selectSession(session.id);
    });
    list.append(tr);
  });
}
function paintHeader() {
  const session = current();
  const title = $('desk-title');
  title.textContent = session ? session.title : '测试历史';
  title.title = title.textContent;
  title.classList.toggle('detail-title', !!session);
  $('session-owner').hidden = !session;
  $('session-owner').textContent = session ? session.username : '';
}
function resetDetail() {
  state.detail = null; state.turnId = null; state.selection = null;
  $('prompt').value = $('comment').value = ''; closeMenu(); paintHeader();
}
async function loadSessions(preferId = '', append = false) {
  rememberDrafts();
  const epoch = ++state.epoch;
  state.initialSession = null;
  state.loading = true;
  if (!append) {
    resetDetail(); state.sessions = []; state.cursor = null; state.total = 0;
    $('history-scroll').scrollTop = 0;
    paintSessions();
    if (!preferId) syncHash();
  }
  setControls(); showNotice('');
  const endpoint = viewingAll() ? '/admin/sessions' : '/sessions';
  try {
    const data = await api(endpoint + (append && state.cursor ? '?cursor=' + encodeURIComponent(state.cursor) : ''));
    if (epoch !== state.epoch) return;
    const already = new Set(state.sessions.map(x => x.id));
    state.sessions.push(...data.sessions.filter(s => !already.has(s.id)));
    state.cursor = data.next_cursor; state.total = data.total;
    if (preferId) await fetchDetail(preferId, {scroll:'latest'});
  } catch (e) {
    if (epoch === state.epoch) { showNotice(errorText(e), true); syncHash(); }
  } finally {
    if (epoch === state.epoch) { state.loading = false; paintSessions(); setControls(); }
  }
}

async function fetchDetail(id, options = {}) {
  const epoch = state.epoch; const data = await api(pathFor(id));
  if (epoch === state.epoch) installDetail(data, options);
}
function installDetail(data, options = {}) {
  if (!data?.session?.id) throw new Error('无法读取测试会话。请刷新重试。');
  const previous = current()?.id;
  state.detail = data;
  if (previous !== data.session.id) {
    state.turnId = null; state.selection = null; closeMenu();
    $('prompt').value = state.sendDrafts.get(data.session.id) || '';
  }
  const turns = data.turns || [];
  const requested = options.turnId || (options.scroll === 'latest' && data.session.latest_activity?.turn_id) || state.turnId;
  state.turnId = turns.find(t => t.id === requested)?.id || turns.at(-1)?.id || null;
  $('comment').value = state.drafts.get(data.session.id + '/' + state.turnId) || '';
  paintHeader(); setControls();
  if (previous !== data.session.id) {
    setPane(options.scroll === 'latest' && data.session.latest_activity?.type === 'comment' ? 'comments' : 'chat');
  }
  render(options); syncHash();
}
async function selectSession(id) {
  if (state.writing || state.loading || !id) return;
  rememberDrafts(); closeMenu(); state.epoch++; state.loading = true; setControls(); showNotice('');
  try { await fetchDetail(id, {scroll:'latest'}); }
  catch (e) { showNotice(errorText(e), true); }
  finally { state.loading = false; setControls(); }
}
async function mutation(operation) {
  if (state.writing || state.loading || readOnly()) return false;
  rememberDrafts(); state.writing = true; setControls(); showNotice('');
  try { await operation(); return true; }
  catch (e) { showNotice(errorText(e), true); return false; }
  finally { state.writing = false; setControls(); }
}
// Retain a request key across a failed response. The server checks it before inserting another item.
function requestKey(key, payload) {
  const canonical = JSON.stringify(payload); const row = state.requests.get(key);
  if (row && row.payload === canonical) return row.id;
  const id = crypto.randomUUID(); state.requests.set(key, {payload:canonical, id}); return id;
}
function showChart() {
  const box = $('chart-values'); box.replaceChildren();
  const p = current()?.pillars || {};
  if (!p.year) { box.append(el('span','muted',current() ? '尚未填写' : '—')); return; }
  for (const [key,label] of Object.entries(columns)) {
    const group = el('span','pillar'); group.append(el('small','',label),document.createTextNode(p[key] || '未知')); box.append(group);
  }
  if (current().chart_source === 'manual' && !readOnly()) {
    box.append(el('span','pillar',({male:'男命',female:'女命'})[current().gender] || '性别未知'));
  }
}
function setTurn(id, {toChat = false, toComments = false} = {}) {
  if (!state.detail?.turns.some(t => t.id === id)) return;
  rememberDrafts(); state.turnId = id;
  $('comment').value = state.drafts.get(current().id + '/' + id) || '';
  syncTurnStyles(); setControls();
  if (toChat) { setPane('chat'); scrollToItem($('chat-list'), 'turn-' + id); }
  if (toComments) { setPane('comments'); scrollToItem($('comment-list'), 'review-' + id); }
}
function scrollToItem(container, id) {
  const node = $(id);
  if (!node) return;
  if (!container.clientHeight) {
    container.dataset.pendingTarget = id;
    return;
  }
  delete container.dataset.pendingTarget;
  container.scrollTop += node.getBoundingClientRect().top - container.getBoundingClientRect().top - 8;
}
function syncTurnStyles() {
  $('turn-picker').value = state.turnId || '';
  for (const b of document.querySelectorAll('.round-button[data-turn]')) b.setAttribute('aria-current', String(b.dataset.turn === state.turnId));
  for (const box of $('comment-list').children) box.classList.toggle('active-review', box.dataset.turn === state.turnId);
  $('comment').placeholder = state.turnId ? '写下本轮的测试评注…' : '发送第一条消息后可评注';
}
function appendMarked(block, source, anchors) {
  const good = anchors.filter(a => Number.isInteger(a.start) && Number.isInteger(a.end) &&
    a.start >= 0 && a.end > a.start && a.end <= source.length && source.slice(a.start,a.end) === a.quote);
  const starts = new Map(); const ends = new Map();
  for (const a of good) {
    if (!starts.has(a.start)) starts.set(a.start, []);
    if (!ends.has(a.end)) ends.set(a.end, []);
    starts.get(a.start).push(a); ends.get(a.end).push(a);
  }
  const boundaries = Array.from(new Set([0,source.length,...starts.keys(),...ends.keys()])).sort((a,b)=>a-b);
  let active = 0;
  for (let i=0;i<boundaries.length;i++) {
    const offset = boundaries[i];
    const finished = ends.get(offset) || [];
    for (const a of finished.sort((one,two) => one.number-two.number)) {
      const mark = makeButton('', 'marker', () => focusAnchor(a.number, true));
      mark.dataset.number = String(a.number); mark.id = 'marker-' + a.number;
      mark.title = '查看标注 #' + a.number; mark.setAttribute('aria-label', mark.title);
      block.append(mark);
    }
    active += (starts.get(offset)?.length || 0) - finished.length;
    const next = boundaries[i+1];
    if (next !== undefined && next > offset) {
      const txt = source.slice(offset,next);
      block.append(active ? el('mark','',txt) : document.createTextNode(txt));
    }
  }
}
function textSelection() {
  const selection = window.getSelection();
  if (!selection?.rangeCount || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  const ancestor = (node) => (node.nodeType === 1 ? node : node.parentElement)?.closest('.message-text');
  const block = ancestor(range.startContainer);
  if (!block || ancestor(range.endContainer) !== block || !$('chat-list').contains(block)) return null;
  const turn = state.detail?.turns.find(t => t.id === block.dataset.turn);
  const side = block.dataset.role;
  const original = turn?.[side];
  if (typeof original !== 'string') return null;
  // Number buttons use CSS-generated labels, so range lengths equal the UTF-16 offsets of the original text.
  const prefix = document.createRange(); prefix.selectNodeContents(block); prefix.setEnd(range.startContainer,range.startOffset);
  const start = prefix.toString().length;
  const quote = range.toString(); const end = start + quote.length;
  if (!quote.trim() || original.slice(start,end) !== quote) return null;
  return {turn_id:turn.id,role:side,start,end,quote};
}
function markSelection(turnId, role) {
  const selected = textSelection() || state.selection;
  if (!selected || selected.turn_id !== turnId || selected.role !== role) {
    showNotice('先在这条消息中选中要标注的原文。', true); return;
  }
  return createAnchor(selected);
}
async function createAnchor(selected) {
  const sid = current()?.id;
  if (!sid) return;
  const key = 'anchor/' + sid + '/' + selected.turn_id + '/' + selected.role + '/' + selected.start + '/' + selected.end;
  await mutation(async () => {
    const existing = state.detail.anchors.find(a => a.turn_id === selected.turn_id && a.role === selected.role &&
      a.start === selected.start && a.end === selected.end && a.quote === selected.quote);
    if (!existing) {
      await api(pathFor(sid,'/anchors'),'POST',{...selected,client_id: requestKey(key,selected)});
      await fetchDetail(sid, {turnId:selected.turn_id}); state.requests.delete(key);
    }
    const anchor = state.detail.anchors.find(a => a.turn_id === selected.turn_id && a.role === selected.role &&
      a.start === selected.start && a.end === selected.end && a.quote === selected.quote);
    if (anchor) {
      setTurn(selected.turn_id);
      showNotice('标注 #' + anchor.number + ' 已保存，可在评注中插入。');
    }
    state.selection = null; window.getSelection()?.removeAllRanges();
  });
}
function renderMessage(turn, role, anchors) {
  const text = turn[role] || '';
  const area = el('div','turn-message ' + role); const head = el('div','message-head');
  head.append(el('strong','',role === 'user' ? '测试者' : '癸癸'));
  if (text && !readOnly() && role === 'user') {
    const retest = makeButton('修改后重测','link retest',() => {
      if (state.writing || state.loading) return;
      const input = $('prompt');
      if (input.value.trim() && input.value !== text) {
        showNotice('输入框里有草稿，请先发送或清空后再重测。', true);
        input.focus(); return;
      }
      input.value = text;
      rememberDrafts(); setControls(); input.focus();
      showNotice('编辑下方提问并发送，将按当前八字新增一轮测试。');
    });
    head.append(retest);
  }
  if (text && !readOnly()) {
    const button = makeButton('标注选区','link annotate-btn',() => markSelection(turn.id,role));
    button.addEventListener('pointerdown',() => { const s = textSelection(); if (s) state.selection = s; });
    head.append(button);
  }
  area.append(head);
  if (text) {
    const body = el('div','message-text'); body.dataset.turn = turn.id; body.dataset.role = role;
    appendMarked(body,text,anchors.filter(a=>a.role === role)); area.append(body);
    if (role === 'assistant' && turn.citations?.length) {
      const sources = el('details','answer-sources');
      sources.append(el('summary','','出处'));
      for (const {book, chapter, source_kind, quote} of turn.citations) {
        const rule = source_kind === 'rule' || book === '癸癸风水规则';
        const title = rule ? book : '《' + book + '》';
        sources.append(el('div','source-title',[title, chapter].filter(Boolean).join(' · ')));
        if (!rule && quote) sources.append(el('div','source-quote','「' + quote + '」'));
      }
      area.append(sources);
    }
    if (role === 'assistant' && turn.detail) {
      const analysis = el('details','answer-analysis');
      analysis.append(el('summary','','详细分析'), el('div','',turn.detail));
      area.append(analysis);
    }
  } else if (role === 'assistant') {
    area.append(el('p','muted',turn.status === 'failed' ? '回复未完成。' : '正在生成回复…'));
    if (!readOnly() && ['running','failed'].includes(turn.status)) {
      area.append(makeButton(turn.status === 'failed' ? '重试此轮' : '检查回复','link',() => retryTurn(turn)));
    }
  }
  return area;
}
function focusAnchor(number, toComments = false) {
  const a = state.detail?.anchors.find(a => a.number === number);
  if (!a) return;
  if (toComments) {
    setTurn(a.turn_id,{toComments:true});
    const group = $('review-' + a.turn_id);
    const target = group?.querySelector('[data-anchor="' + Number(number) + '"]');
    flash(target || group);
  } else {
    setTurn(a.turn_id,{toChat:true});
    const marker = $('marker-' + a.number);
    if (marker) { scrollToItem($('chat-list'), marker.id); flash(marker); }
  }
}
function flash(node) {
  if (!node) return;
  node.classList.add('pulse'); setTimeout(()=>node.classList.remove('pulse'),1400);
}
function commentContent(content, refs) {
  const p = el('p','comment-body');
  const known = new Set((refs || []).map(Number));
  const regex = /#([1-9][0-9]*)/g; let index = 0;
  for (const m of content.matchAll(regex)) {
    const num = Number(m[1]);
    if (!known.has(num)) continue;
    p.append(document.createTextNode(content.slice(index,m.index)));
    const b = makeButton('#' + num,'ref-link',()=>focusAnchor(num)); b.title = '定位标注 #' + num; p.append(b);
    index = m.index + m[0].length;
  }
  p.append(document.createTextNode(content.slice(index))); return p;
}
function groupByTurn(items) {
  const grouped = new Map();
  for (const item of items || []) {
    if (!grouped.has(item.turn_id)) grouped.set(item.turn_id,[]);
    grouped.get(item.turn_id).push(item);
  }
  return grouped;
}
function render(options = {}) {
  const talk = $('chat-list'), review = $('comment-list'), picker = $('turn-picker');
  const previousTalk = talk.scrollTop, previousReview = review.scrollTop;
  const detail = state.detail || {turns:[],anchors:[],comments:[]};
  const anchors = groupByTurn(detail.anchors), comments = groupByTurn(detail.comments);
  const latest = detail.session?.latest_activity;
  const lastComment = newestComment();
  $('latest-turn').hidden = !detail.turns.length;
  $('latest-comment').hidden = !lastComment;
  talk.replaceChildren(); review.replaceChildren(); picker.replaceChildren();
  delete talk.dataset.pendingTarget; delete review.dataset.pendingTarget;
  $('turn-count').textContent = detail.turns.length + ' 轮';
  $('comment-count').textContent = detail.comments.length + ' 条';
  showChart();
  if (!detail.turns.length) {
    talk.append(blank(current() ? '开始一轮测试对话' : '暂无测试会话', readOnly() ? '' : '在下方输入第一条测试消息。'));
    review.append(blank('暂无评注','每轮对话的原文标注和评注将显示在这里。'));
    picker.add(new Option('暂无轮次',''));
  }
  detail.turns.forEach((turn,idx) => {
    const label = '第 ' + (idx + 1) + ' 轮';
    const perAnchors = anchors.get(turn.id) || [], perComments = comments.get(turn.id) || [];
    picker.add(new Option(label + ' · ' + compact(turn.user,18), turn.id));
    const section = el('article','turn'); section.id = 'turn-' + turn.id;
    const head = el('div','row-head');
    const tag = makeButton(label,'round-button',()=>setTurn(turn.id,{toComments:true}));
    tag.dataset.turn = turn.id; tag.title = '查看本轮评注';
    head.append(tag,el('time','',when(turn.created_at)));
    if (idx === detail.turns.length - 1) head.append(latestTag('最新对话'));
    const p = turn.pillars || turn.chart || {};
    const display = Object.keys(columns).map(k=>p[k]).filter(Boolean).join(' ');
    if (display) head.append(el('span','turn-chart',display));
    section.append(head,renderMessage(turn,'user',perAnchors),renderMessage(turn,'assistant',perAnchors)); talk.append(section);
    const side = el('article','review-turn'); side.id = 'review-' + turn.id; side.dataset.turn = turn.id;
    const top = el('div','row-head');
    const sideTag = makeButton(label,'round-button',()=>{setTurn(turn.id); $('comment').focus();});
    sideTag.dataset.turn = turn.id; sideTag.title = '选择本轮评注';
    top.append(sideTag,el('span','excerpt',compact(turn.user,32)));
    side.append(top);
    if (perAnchors.length) {
      const list = el('div','anchor-list');
      for (const a of perAnchors) {
        const b = makeButton('#' + a.number + ' ' + compact(a.quote,22),'anchor-chip',()=>focusAnchor(a.number));
        b.dataset.anchor = a.number; b.title = a.quote; list.append(b);
        if (latest?.type === 'anchor' && latest.number === a.number) {
          b.classList.add('latest-anchor'); b.prepend('最新标注 · ');
          $('marker-' + a.number)?.classList.add('latest-anchor');
        }
      }
      side.append(list);
    }
    for (const c of perComments) {
      const card = el('div','comment-card');
      card.id = 'comment-' + c.id;
      const meta = el('div','comment-meta');
      const stamp = when(c.edited_at || c.created_at) + (c.edited_at ? ' · 已修改' : '');
      const byline = el('span','',[c.username || detail.session?.username, stamp].filter(Boolean).join(' · '));
      byline.title = '创建于 ' + when(c.created_at);
      meta.append(byline);
      if (c.id === lastComment?.id) {
        meta.append(latestTag('最新评注')); card.classList.add('latest-card');
      }
      if (!readOnly()) meta.append(makeButton('修改', 'link edit-comment', () => editComment(c)));
      card.append(meta,commentContent(c.content || '',c.refs));
      side.append(card);
    }
    if (!perComments.length) side.append(el('p','muted','暂无评注'));
    side.addEventListener('click', (event) => { if (!event.target.closest('button')) setTurn(turn.id); });
    review.append(side);
  });
  syncTurnStyles(); setControls();
  if (options.scroll === 'latest' && state.turnId) {
    scrollToItem(talk, latest?.type === 'anchor' ? 'marker-' + latest.number : 'turn-' + state.turnId);
    scrollToItem(review, latest?.comment_id ? 'comment-' + latest.comment_id : 'review-' + state.turnId);
  } else if (options.scroll === 'end' && detail.turns.length) {
    const last = detail.turns.at(-1);
    scrollToItem(talk, 'turn-' + last.id);
    scrollToItem(review, 'review-' + last.id);
  }
  else { talk.scrollTop = previousTalk; review.scrollTop = previousReview; }
}

let menuReturn = null;
function closeMenu(restore = false) {
  const menu = $('context-menu');
  if (menu.hidden) return;
  menu.hidden = true; menu.replaceChildren();
  const previous = menuReturn; menuReturn = null;
  if (restore && previous?.isConnected) previous.focus();
}
function openMenu(items, x, y) {
  closeMenu(); if (!items.length) return;
  const menu = $('context-menu'); menuReturn = document.activeElement;
  for (const item of items) {
    const btn = makeButton(item.label,'',() => {closeMenu(); item.run();});
    btn.setAttribute('role','menuitem'); if (item.title) btn.title = item.title; menu.append(btn);
  }
  menu.hidden = false;
  const rect = menu.getBoundingClientRect();
  menu.style.left = Math.max(4,Math.min(Math.max(0,x),innerWidth-rect.width-5)) + 'px';
  menu.style.top = Math.max(4,Math.min(Math.max(0,y),innerHeight-rect.height-5)) + 'px';
  menu.firstElementChild.focus();
}
function openReferences(x,y,fromButton = false) {
  if (readOnly() || !current() || !state.turnId) return;
  const input = $('comment');
  const caret = {start:input.selectionStart,end:input.selectionEnd};
  const anchors = state.detail.anchors;
  if (!anchors.length) { showNotice('先在左栏选中原文并建立标注。'); return; }
  if (fromButton) {
    const bounds = $('insert-ref').getBoundingClientRect(); x = bounds.left; y = bounds.top;
  }
  openMenu(anchors.map(a => ({
    label:'#' + a.number + '  ' + compact(a.quote,28), title:a.quote,
    run:() => {
      const value = '#' + a.number;
      const suffix = /[0-9]/.test(input.value[caret.end] || '') ? ' ' : '';
      input.setRangeText(value + suffix,caret.start,caret.end,'end');
      input.focus(); rememberDrafts(); setControls();
    }
  })),x,y);
}

async function submitTurn(text, key, retryId) {
  if (!current() || !text.trim()) return;
  const sid = current().id; const content = text.trim();
  const keyBody = {content}; const clientId = retryId || requestKey(key,keyBody);
  const noLocalDraft = $('prompt').value.trim() === content;
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Shanghai';
  await mutation(async () => {
    $('send').textContent = '生成中…';
    $('send-hint').textContent = '正在等待模型回复…';
    try {
      await api(pathFor(sid,'/turns'),'POST',{client_id:clientId,content,timezone:tz});
      await fetchDetail(sid,{scroll:'end'});
      const row = state.detail.turns.find(t=>t.client_id === clientId);
      if (row?.status === 'completed') {
        state.requests.delete(key);
        if (noLocalDraft) { $('prompt').value = ''; state.sendDrafts.delete(sid); }
        setTurn(row.id);
      } else {
        if (row) setTurn(row.id);
        showNotice('该轮仍在处理或尚未完成，可点击“检查回复”或重试。');
      }
    } catch (e) {
      // A disconnect can occur after commit. Reconcile by the same stored client id.
      try {
        await fetchDetail(sid,{scroll:'end'});
        const row = state.detail.turns.find(t=>t.client_id === clientId);
        if (row?.status === 'completed') {
          if (noLocalDraft) { $('prompt').value = ''; state.sendDrafts.delete(sid); }
          state.requests.delete(key); setTurn(row.id); return;
        }
        if (row) setTurn(row.id);
      } catch { /* Keep the draft and its request key for the next attempt. */ }
      throw e;
    } finally {
      $('send').textContent = '发送'; $('send-hint').textContent = '⌘ / Ctrl + Enter 发送';
    }
  });
}
async function retryTurn(turn) {
  if (!current()) return;
  const sid = current().id;
  if (turn.status === 'running') {
    try {
      await fetchDetail(sid,{turnId:turn.id});
      const fresh = state.detail.turns.find(t=>t.id === turn.id);
      if (fresh?.status === 'completed') { showNotice('回复已更新。'); return; }
    } catch (e) { showNotice(errorText(e),true); return; }
  }
  await submitTurn(turn.user,'send/' + sid,turn.client_id);
}

function newestComment() {
  const comments = state.detail?.comments || [];
  const activity = current()?.latest_activity;
  if (activity?.comment_id) return comments.find(c => c.id === activity.comment_id);
  return comments.reduce((latest, item) => {
    const at = Date.parse(item.edited_at || item.created_at);
    return !latest || at >= Date.parse(latest.edited_at || latest.created_at) ? item : latest;
  }, null);
}
function commentRefs(content, errorId) {
  const refs = [...new Set(Array.from(content.matchAll(/#([1-9][0-9]*)/g), m => Number(m[1])))];
  const known = new Set(state.detail.anchors.map(a => a.number));
  const missing = refs.find(n => !known.has(n));
  if (!missing) return refs;
  const message = '本次会话没有标注 #' + missing + '，请核对编号。';
  if (errorId) showError(errorId, message);
  else showNotice(message, true);
  return null;
}
function editComment(comment) {
  if (state.writing || state.loading || readOnly()) return;
  const dialog = $('edit-comment-dialog');
  dialog.dataset.comment = comment.id;
  $('edit-comment-text').value = comment.content;
  const choices = $('edit-comment-ref');
  choices.replaceChildren(new Option('插入标注…', ''));
  for (const a of state.detail.anchors) choices.add(new Option('#' + a.number + ' ' + compact(a.quote), a.number));
  choices.hidden = !state.detail.anchors.length;
  showError('edit-comment-error','');
  dialog.showModal();
}
$('edit-comment-ref').addEventListener('change', event => {
  const input = $('edit-comment-text');
  const select = event.target;
  if (!select.value) return;
  const space = /[0-9]/.test(input.value[input.selectionEnd] || '') ? ' ' : '';
  input.setRangeText('#' + select.value + space, input.selectionStart, input.selectionEnd, 'end');
  input.focus(); select.value = '';
});
$('rename-session').addEventListener('click', () => {
  if (!current() || readOnly()) return;
  $('session-title-input').value = current().title;
  showError('rename-error','');
  $('rename-dialog').showModal(); $('session-title-input').select();
});
async function saveEdit(event, dialogName, submit) {
  event.preventDefault();
  if (!current() || readOnly() || state.writing || state.loading) return;
  const dialog = $(dialogName + '-dialog');
  const button = event.currentTarget.querySelector('[type=submit]');
  button.disabled = true;
  rememberDrafts(); state.writing = true; setControls();
  try {
    await submit(current().id);
    dialog.close();
  } catch (e) {
    if (dialog.open) showError(dialogName + '-error', errorText(e));
    else showNotice(errorText(e), true);
  } finally {
    button.disabled = false;
    state.writing = false; setControls();
  }
}
$('rename-form').addEventListener('submit', event => saveEdit(event, 'rename', async sid => {
  const title = $('session-title-input').value.trim();
  if (!title) throw new Error('请输入会话名。');
  const data = await api(pathFor(sid, '/title'), 'POST', {title});
  installDetail(data); showNotice('会话名已更新。');
}));
$('edit-comment-form').addEventListener('submit', event => {
  const content = $('edit-comment-text').value.trim();
  const refs = commentRefs(content, 'edit-comment-error');
  if (!refs) { event.preventDefault(); return; }
  saveEdit(event, 'edit-comment', async sid => {
    if (!content) throw new Error('请输入评注内容。');
    const cid = $('edit-comment-dialog').dataset.comment;
    const edited = await api(pathFor(sid, '/comments/' + cid), 'POST', {content, refs});
    await fetchDetail(sid, {turnId:edited.turn_id});
    scrollToItem($('comment-list'), 'comment-' + cid);
    showNotice('评注已修改。');
  });
});

window.MaterialReview.setup({api, onExpired:signedOut});
$('main-nav').addEventListener('click',event=>{
  const button=event.target.closest('[data-area]');
  if (!button) return;
  if (state.area !== button.dataset.area) switchArea(button.dataset.area);
  else if (state.area === 'dao') window.DaoDesk.home();
  else if (state.area === 'chat' && !state.writing && !state.loading) loadSessions();
});
$('auth-switch').addEventListener('click',()=>{
  switchAuth(!state.registering);
  if (!state.registering && $('phone').value && $('username').value) $('password').focus();
});
$('auth-form').addEventListener('submit',async(event)=>{
  event.preventDefault(); const registering = state.registering;
  const payload = {phone:$('phone').value.trim(),username:$('username').value.trim(),password:$('password').value};
  $('auth-submit').disabled = $('auth-switch').disabled = true; showError('auth-error','');
  try {
    const signed = await api(registering ? '/register' : '/login','POST',payload);
    const user = signed.user || (await api('/me')).user;
    $('password').value = ''; await startUser(user);
  } catch(e) {
    showError('auth-error', registering && e.code === 'identity_in_use'
      ? '用户名或手机号不可用。已有账号请点「返回登录」，输入原密码。首次注册请核对手机号或换个用户名。'
      : errorText(e));
  }
  finally { $('auth-submit').disabled = $('auth-switch').disabled = false; }
});
$('logout').addEventListener('click',async()=>{
  try { await api('/logout','POST',{}); signedOut(); history.replaceState(null,'',location.pathname); }
  catch (e) { showNotice(errorText(e),true); }
});
$('scope-tabs').addEventListener('click',event=>{
  const b = event.target.closest('[data-scope]');
  if (!b || state.loading || state.writing || b.dataset.scope === state.scope) return;
  rememberDrafts(); resetDetail(); state.scope = b.dataset.scope; loadSessions();
});
$('back-history').addEventListener('click',()=>loadSessions());
$('refresh-history').addEventListener('click',()=>loadSessions());
$('latest-turn').addEventListener('click',()=>{
  const turn = state.detail.turns.at(-1);
  if (turn) {
    setTurn(turn.id, {toChat:true});
    scrollToItem($('comment-list'), 'review-' + turn.id);
  }
});
$('latest-comment').addEventListener('click',()=>{
  const c = newestComment();
  if (c) {
    setTurn(c.turn_id,{toComments:true});
    scrollToItem($('comment-list'),'comment-' + c.id);
    scrollToItem($('chat-list'),'turn-' + c.turn_id);
  }
});
$('more-sessions').addEventListener('click',()=>loadSessions('',true));
$('new-session').addEventListener('click',()=>mutation(async()=>{
  const data = await api('/sessions','POST',{}); installDetail(data,{scroll:'end'}); setPane('chat');
  showNotice('已新建测试会话。');
}));
$('dash-tabs').addEventListener('click',event=>{ const tab=event.target.closest('[data-pane]'); if(tab) setPane(tab.dataset.pane); });
const chartForm = $('chart-form');
const branches = '子丑寅卯辰巳午未申酉戌亥';
const cycle = Array.from({length:60}, (_,i) => '甲乙丙丁戊己庚辛壬癸'[i%10] + branches[i%12]);
const pillarKeys = Object.keys(columns);
function choices(select, values, value, placeholder, label = String) {
  select.replaceChildren(...values.map(v=>new Option(label(v), String(v))));
  if (placeholder) select.prepend(new Option(placeholder, ''));
  select.value = String(value ?? '');
  if (select.selectedIndex < 0 && (placeholder || values.length === 1)) select.selectedIndex = 0;
}
function fillPillars(pillars) {
  for (const k of pillarKeys) chartForm.elements[k].value = pillars[k] || '';
}
for (const key of pillarKeys) {
  choices(chartForm.elements[key], cycle, '', key === 'hour' ? '未知' : '请选择');
  chartForm.elements[key].addEventListener('change',()=>{ $('chart-paste').value = ''; });
}
$('chart-clear').addEventListener('click',()=>{
  fillPillars({}); $('chart-paste').value = ''; $('manual-gender').value = ''; showError('chart-error','');
});
function pastedPillars() {
  const clean = $('chart-paste').value.replace(/[\s，、,。/｜|年月日时時柱：:]+/g,'');
  const parts = clean.match(/../g) || [];
  if (![6,8].includes(clean.length) || !parts.every(v=>cycle.includes(v))) return null;
  return Object.fromEntries(parts.map((v,i)=>[pillarKeys[i], v]));
}
$('chart-paste').addEventListener('input',()=>{
  const values = pastedPillars();
  if (values) fillPillars(values);
  showError('chart-error','');
});

let birthOptions, birthRegions, birthRequest = 0;
const birthField = key => $('birth-' + key);
const numbers = (count, start=0) => Array.from({length:count}, (_,i)=>i+start);
function updateBirthDate(month = birthField('month').value, day = birthField('day').value) {
  const year = birthField('year').value, lunar = birthField('calendar').value === 'lunar';
  // A negative month is the leap occurrence of the preceding month in the same lunar year.
  const lengths = new Map();
  if (year && lunar) {
    let ordinal = 0;
    for (const len of birthOptions.lunar_months[year][1]) lengths.set(len < 0 ? -ordinal : ++ordinal, Math.abs(len));
  } else if (year) {
    for (const m of numbers(12,1)) lengths.set(m, new Date(Date.UTC(Number(year),m,0)).getUTCDate());
  }
  const lunarNames = ['正','二','三','四','五','六','七','八','九','十','冬','腊'];
  choices(birthField('month'), [...lengths.keys()], month, '选择', m=>
    (lunar ? (m < 0 ? '闰' : '') + lunarNames[Math.abs(m)-1] : m) + '月');
  birthField('month').disabled = !year;
  const count = lengths.get(Number(birthField('month').value)) || 0;
  choices(birthField('day'), numbers(count,1), day, '选择', d=>d+'日');
  birthField('day').disabled = !count;
}
function updateBirthTime() {
  const unknown = birthField('hour').value === '';
  birthField('minute').disabled = unknown;
  if (unknown) birthField('minute').value = '';
}
function updateAddress(saved={}) {
  let level = birthRegions;
  for (const key of ['province','city','district']) {
    const select = birthField(key), names = Object.keys(level || {});
    if (birthField('country').value !== 'CN') names.sort((a,b)=>a.localeCompare(b));
    // An empty district key is a valid city-level entry in the world catalogue.
    select.required = !names.includes('');
    choices(select, names, saved['birth_'+key], names.length === 1 || !select.required ? '' : '请选择',
      name => name || '不分区县');
    select.disabled = !names.length;
    level = level?.[select.value];
  }
  const place = new Set(['province','city','district'].map(key=>birthField(key).value).filter(Boolean));
  birthField('zone').textContent = level ? [...place,level.zone].join(' · ') : '按出生地的当地时间排盘，时区自动匹配。';
}
function fillBirthFields(saved) {
  const names = new Intl.DisplayNames('zh-CN',{type:'region'});
  const countries = birthOptions.countries.filter(c=>c!=='CN').sort((a,b)=>names.of(a).localeCompare(names.of(b),'zh-CN'));
  choices(birthField('country'), ['CN',...countries], saved.birth_country || 'CN', '', code=>names.of(code));
  birthField('calendar').value = saved.calendar || 'solar';
  birthField('gender').value = saved.gender || '';
  const years = Object.keys(birthOptions.lunar_months).filter(y=>Number(y)<=birthOptions.max_year).reverse();
  choices(birthField('year'), years, saved.year, '选择', y=>y+'年');
  updateBirthDate(saved.leap_month ? -saved.month : saved.month, saved.day);
  choices(birthField('hour'), numbers(24), saved.hour_known ? saved.hour : '', '未知',
    h=>h+' 时 · '+branches[Math.floor((h+1)/2)%12]);
  choices(birthField('minute'), numbers(60), saved.minute, '请选择', m=>m+' 分');
  updateBirthTime();
}
async function loadBirthOptions(saved) {
  const request = ++birthRequest;
  birthRegions = null;
  $('chart-birth').disabled = $('chart-save').disabled = true;
  birthField('zone').textContent = '正在加载出生地和历法…';
  showError('chart-error','');
  try {
    birthOptions ||= await api('/chart-options');
    if (request !== birthRequest) return;
    if (saved) fillBirthFields(saved);
    const country = birthField('country').value;
    const regions = country === 'CN' ? birthOptions.regions : (await api('/chart-options?country='+country)).regions;
    if (request !== birthRequest) return;
    birthRegions = regions;
    updateAddress(saved);
    if (!$('chart-birth').hidden) $('chart-birth').disabled = $('chart-save').disabled = false;
  } catch(e) {
    if (request !== birthRequest) return;
    birthField('zone').textContent = '';
    if (!$('chart-birth').hidden) showError('chart-error',errorText(e)+' 请再点一次「按出生信息排盘」重试。');
  }
}
function birthPayload() {
  const value = key => birthField(key).value;
  const hour_known = value('hour') !== '';
  return {calendar:value('calendar'),year:+value('year'),month:Math.abs(+value('month')),day:+value('day'),
    leap_month:+value('month')<0,hour_known,hour:hour_known ? +value('hour') : 12,minute:+value('minute'),
    gender:value('gender'),birth_country:value('country'),birth_province:value('province'),
    birth_city:value('city'),birth_district:value('district')};
}
for (const key of ['year','month','calendar']) birthField(key).addEventListener('change',()=>updateBirthDate());
birthField('hour').addEventListener('change',updateBirthTime);
birthField('country').addEventListener('change',()=>loadBirthOptions());
for (const key of ['province','city','district']) birthField(key).addEventListener('change',()=>{
  const saved = {birth_province:birthField('province').value};
  if (key !== 'province') saved.birth_city = birthField('city').value;
  if (key === 'district') saved.birth_district = birthField('district').value;
  updateAddress(saved);
});
// Share the full calendar/region editor. The preview never mutates the ordinary test chart.
let daoEditor = null;
const chartIntro = $('chart-dialog').querySelector('p.muted');
const normalIntro = chartIntro.textContent;
function daoBirthEditor(seed, onSave) {
  daoEditor = {seed, onSave};
  birthRequest++; birthRegions = null; chartForm.reset();
  $('chart-heading').textContent = '按出生信息排盘';
  chartIntro.textContent = '按出生地当地时间填写。本次论道独立使用，不改个人档案。';
  $('chart-manual-mode').parentElement.hidden = true;
  setChartMode(true); $('chart-save').textContent = '排盘并填入';
  $('chart-dialog').showModal();
}
$('chart-dialog').addEventListener('close', () => {
  birthRequest++; daoEditor = null;
  $('chart-heading').textContent = '调整测试八字';
  chartIntro.textContent = normalIntro;
  $('chart-manual-mode').parentElement.hidden = false;
});
function setChartMode(birth) {
  showError('chart-error','');
  $('chart-manual-mode').setAttribute('aria-pressed',String(!birth));
  $('chart-birth-mode').setAttribute('aria-pressed',String(birth));
  $('chart-manual').hidden = $('chart-manual').disabled = $('chart-clear').hidden = birth;
  $('chart-birth').hidden = $('chart-birth').disabled = !birth;
  $('chart-save').textContent = birth ? '排盘并保存' : '保存八字';
  $('chart-save').disabled = false;
  if (birth && !birthRegions) loadBirthOptions(daoEditor ? (daoEditor.seed || {}) : (current()?.birth || {}));
}
$('chart-birth-mode').addEventListener('click',()=>setChartMode(true));
$('chart-manual-mode').addEventListener('click',()=>setChartMode(false));
$('edit-chart').addEventListener('click',()=>{
  birthRequest++; birthRegions = null;
  chartForm.reset();
  fillPillars(current().pillars);
  $('manual-gender').value = current().gender || '';
  setChartMode(current().chart_source === 'birth');
  $('chart-dialog').showModal();
});
chartForm.addEventListener('submit', async event => {
  if (!daoEditor) return;
  event.preventDefault(); event.stopImmediatePropagation();
  if (!birthRegions || $('chart-save').disabled) return;
  const editor = daoEditor, birth = birthPayload();
  $('chart-save').disabled = true;
  try {
    const result = await api('/dao/chart', 'POST', {birth});
    if (daoEditor === editor) { editor.onSave(birth, result); $('chart-dialog').close(); }
  } catch (e) { if (daoEditor === editor) showError('chart-error',errorText(e)); }
  finally { if (daoEditor === editor) $('chart-save').disabled = false; }
});
chartForm.addEventListener('submit',event=>saveEdit(event,'chart',async sid=>{
  let payload;
  if (!$('chart-birth').hidden) {
    if (!birthRegions) throw new Error('请等待出生地加载完成。');
    payload = {birth:birthPayload()};
  } else {
    if ($('chart-paste').value.trim() && !pastedPillars()) throw new Error('请按年、月、日、时的顺序输入三柱或四柱干支。');
    const pillars = Object.fromEntries(pillarKeys.map(k=>[k,chartForm.elements[k].value]).filter(([,v])=>v));
    if (Object.keys(pillars).length && !(pillars.year && pillars.month && pillars.day)) {
      throw new Error('请选择年、月、日三柱，时柱可留空。');
    }
    payload = {pillars,gender:$('manual-gender').value};
  }
  const data = await api(pathFor(sid,'/chart'),'PUT',payload);
  installDetail(data); showNotice('本次测试八字已保存。');
}));
for (const button of document.querySelectorAll('[data-close]')) button.addEventListener('click',()=>$(button.dataset.close).close());
$('send-form').addEventListener('submit',event=>{
  event.preventDefault(); if (current() && !readOnly() && !state.writing) submitTurn($('prompt').value,'send/' + current().id);
});
$('prompt').addEventListener('input',()=>{rememberDrafts();setControls();});
$('prompt').addEventListener('keydown',event=>{
  if ((event.metaKey || event.ctrlKey) && event.key === 'Enter' && !event.isComposing && !$('send').disabled) {
    event.preventDefault(); $('send-form').requestSubmit();
  }
});
$('turn-picker').addEventListener('change',event=>setTurn(event.currentTarget.value,{toComments:true}));
$('goto-turn').addEventListener('click',()=>setTurn(state.turnId,{toChat:true}));
$('comment').addEventListener('input',()=>{rememberDrafts();setControls();});
$('comment-form').addEventListener('submit',event=>{
  event.preventDefault(); if (!current() || !state.turnId || readOnly()) return;
  const sid=current().id, turnId=state.turnId;
  const content=$('comment').value.trim(); if (!content) return;
  const refs = commentRefs(content);
  if (!refs) return;
  const key='comment/' + sid + '/' + turnId;
  const payload={turn_id:turnId,content,refs};
  mutation(async()=>{
    await api(pathFor(sid,'/comments'),'POST',{...payload,client_id:requestKey(key,payload)});
    await fetchDetail(sid,{turnId});
    state.requests.delete(key); state.drafts.delete(sid+'/'+turnId); $('comment').value='';
    scrollToItem($('comment-list'),'comment-'+newestComment().id); showNotice('评注已保存。');
  });
});
$('comment').addEventListener('contextmenu',event=>{
  if (!state.detail?.anchors?.length) return;
  event.preventDefault(); openReferences(event.clientX,event.clientY);
});
$('insert-ref').addEventListener('click',()=>openReferences(0,0,true));
document.addEventListener('selectionchange',()=>{
  const selected = textSelection();
  if(selected) state.selection=selected;
});
$('chat-list').addEventListener('pointerup',event=>{
  const message = event.target.closest('.message-text');
  if (message && !event.target.closest('button') && message.dataset.turn !== state.turnId) {
    setTurn(message.dataset.turn);
    scrollToItem($('comment-list'),'review-' + message.dataset.turn);
  }
});
$('chat-list').addEventListener('contextmenu',event=>{
  if(readOnly() || state.writing || state.loading) return;
  const selected=textSelection();
  if(!selected || !event.target.closest('.message-text')) return;
  event.preventDefault(); state.selection=selected;
  openMenu([{label:'建立标注',run:()=>createAnchor(selected)}],event.clientX,event.clientY);
});
document.addEventListener('pointerdown',event=>{
  if(!$('context-menu').hidden && !$('context-menu').contains(event.target)) closeMenu();
});
document.addEventListener('keydown',event=>{
  const menu=$('context-menu'); if(menu.hidden) return;
  if(event.key==='Escape'){event.preventDefault();closeMenu(true);return;}
  if(event.key==='Tab'){closeMenu(true);return;}
  if(!['ArrowDown','ArrowUp','Home','End'].includes(event.key)) return;
  event.preventDefault(); const items=[...menu.children];
  const index=items.indexOf(document.activeElement);
  const next=event.key==='Home' ? 0 : event.key==='End' ? items.length-1 :
    (index + (event.key==='ArrowDown' ? 1 : -1) + items.length) % items.length;
  items[next].focus();
});
window.addEventListener('resize',()=>closeMenu());
window.DaoDesk.setup({api, when, el, makeButton, cycle, choices, daoBirthEditor, signedOut});

(async()=>{
  try { const response=await api('/me'); await startUser(response.user); }
  catch(e) { signedOut(); if(e.status!==401) showError('auth-error',errorText(e)); }
})();
