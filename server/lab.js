'use strict';

const BASE = '/guiguillm/api';
const $ = (id) => document.getElementById(id);
const columns = {year: '年', month: '月', day: '日', hour: '时'};
const state = {
  user: null, scope: 'self', area: 'chat', initialSession: null, sessions: [], cursor: null, detail: null, turnId: null,
  registering: false, writing: false, loading: false, selection: null, epoch: 0,
  drafts: new Map(), sendDrafts: new Map(), requests: new Map(), flashTimer: null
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
const idString = (id) => String(id || '');
const current = () => state.detail?.session || null;
const readOnly = () => state.scope === 'all';
const admin = () => state.user?.role === 'admin';
const pathFor = (id, tail = '') => (readOnly() ? '/admin/sessions/' : '/sessions/') + encodeURIComponent(id) + tail;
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
  $('auth-intro').textContent = registering ? '注册癸癸账号后即可开始测试和评注。' : '使用已有的癸癸账号进入测试工作区。';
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
  $('materials-desk').hidden = $('main-nav').hidden = true; document.body.classList.remove('signed-in');
  if ($('chart-dialog').open) $('chart-dialog').close();
  for (const id of ['chat-list','comment-list','sessions','chart-values','turn-picker']) $(id).replaceChildren();
  $('prompt').value = $('comment').value = $('account-name').textContent = '';
  $('account-tools').hidden = $('desk').hidden = $('startup').hidden = true;
  $('auth-screen').hidden = false;
  switchAuth(false);
}
function setPane(name) {
  $('workspace').dataset.pane = name;
  for (const b of $('dash-tabs').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.pane === name));
}
function setControls() {
  const locked = state.writing || state.loading;
  const enabled = !!current() && !readOnly();
  const active = enabled && !!state.turnId;
  $('sessions').disabled = locked || !state.sessions.length;
  $('new-session').disabled = $('more-sessions').disabled = locked;
  $('logout').disabled = locked;
  for (const b of $('scope-tabs').querySelectorAll('button')) {
    b.disabled = locked; b.setAttribute('aria-pressed', String(b.dataset.scope === state.scope));
  }
  $('scope-tabs').hidden = !admin();
  $('new-session').hidden = readOnly();
  $('export-all').hidden = !readOnly();
  $('export-session').hidden = !readOnly() || !current();
  if (readOnly() && current()) $('export-session').href = BASE + pathFor(current().id, '/export');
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
  state.scope = admin() && initial.get('scope') === 'all' ? 'all' : 'self';
  $('account-name').textContent = user.username;
  $('auth-screen').hidden = $('startup').hidden = true;
  $('account-tools').hidden = $('main-nav').hidden = false; document.body.classList.add('signed-in');
  state.initialSession = initial.get('session');
  setPane('chat');
  await switchArea(initial.get('page') === 'materials' ? 'materials' : 'chat');
}
async function switchArea(area) {
  if (!state.user) return;
  state.area = area;
  const materials = area === 'materials';
  $('desk').hidden = materials; $('materials-desk').hidden = !materials;
  for (const button of $('main-nav').querySelectorAll('[data-area]')) {
    button.setAttribute('aria-pressed', String(button.dataset.area === area));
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
  const hash = new URLSearchParams({scope:state.scope});
  if (state.area === 'materials') {
    hash.set('page','materials');
    const work=new URLSearchParams(location.hash.slice(1)).get('work');
    if(work) hash.set('work',work);
  }
  if (current() || state.initialSession) hash.set('session', current()?.id || state.initialSession);
  history.replaceState(state.area === 'materials' ? history.state : null, '', location.pathname + '#' + hash);
}
function paintSessions() {
  const list = $('sessions');
  list.replaceChildren();
  for (const s of state.sessions) {
    const date = when(s.created_at);
    const title = compact(s.title) || '测试会话';
    const owner = readOnly() ? String(s.username || '') : '';
    const option = new Option([owner, title, date].filter(Boolean).join(' · '), s.id);
    list.add(option);
  }
  if (!list.length) list.add(new Option('暂无会话', ''));
  if (current()) list.value = current().id;
}
function resetDetail() {
  state.detail = null; state.turnId = null; state.selection = null;
  $('prompt').value = $('comment').value = ''; closeMenu();
}
async function loadSessions(preferId = '', append = false) {
  rememberDrafts();
  const epoch = ++state.epoch;
  const scope = state.scope;
  if (!append) { resetDetail(); state.sessions = []; state.cursor = null; paintSessions(); render(); }
  state.loading = true; setControls(); showNotice('');
  const endpoint = readOnly() ? '/admin/sessions' : '/sessions';
  try {
    const data = await api(endpoint + (append && state.cursor ? '?cursor=' + encodeURIComponent(state.cursor) : ''));
    if (epoch !== state.epoch || scope !== state.scope) return;
    const already = new Set(state.sessions.map(x => x.id));
    const incoming = (data.sessions || []).filter(s => !already.has(s.id));
    state.sessions = [...state.sessions, ...incoming]; state.cursor = data.next_cursor || null; paintSessions();
    if (append) { showNotice(incoming.length ? '已加载更多测试会话。' : '已显示全部会话。'); return; }
    const target = preferId || state.sessions[0]?.id;
    if (target) {
      try { await fetchDetail(target, {scroll:'end'}); }
      catch (e) {
        if (preferId && e.status === 404 && preferId !== state.sessions[0]?.id) {
          if (state.sessions[0]) await fetchDetail(state.sessions[0].id, {scroll:'end'}); else render();
        } else throw e;
      }
    } else if (!readOnly()) {
      const created = await api('/sessions', 'POST', {});
      if (epoch === state.epoch) installDetail(created, {scroll:'end'});
    } else { render(); syncHash(); }
  } catch (e) { if (epoch === state.epoch) showNotice(errorText(e), true); }
  finally { if (epoch === state.epoch) { state.loading = false; setControls(); } }
}

async function fetchDetail(id, options = {}) {
  const epoch = state.epoch; const data = await api(pathFor(id));
  if (epoch === state.epoch) installDetail(data, options);
}
function installDetail(data, options = {}) {
  if (!data?.session?.id) throw new Error('无法读取测试会话。请刷新重试。');
  const previous = current()?.id;
  state.detail = data;
  const item = state.sessions.find(x => x.id === data.session.id);
  if (item) Object.assign(item, data.session);
  else state.sessions.unshift(data.session);
  if (previous !== data.session.id) {
    state.turnId = null; state.selection = null; closeMenu();
    $('prompt').value = state.sendDrafts.get(data.session.id) || '';
  }
  const turns = data.turns || [];
  const requested = options.turnId || state.turnId;
  state.turnId = turns.find(t => t.id === requested)?.id || turns.at(-1)?.id || null;
  $('comment').value = state.drafts.get(data.session.id + '/' + state.turnId) || '';
  paintSessions(); render(options); syncHash();
}
async function selectSession(id) {
  if (state.writing || state.loading || !id) return;
  rememberDrafts(); closeMenu(); state.epoch++; state.loading = true; setControls(); showNotice('');
  try { await fetchDetail(id, {scroll:'end'}); }
  catch (e) { paintSessions(); showNotice(errorText(e), true); }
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
  if (text && !readOnly()) {
    const button = makeButton('标注选区','link annotate-btn',() => markSelection(turn.id,role));
    button.addEventListener('pointerdown',() => { const s = textSelection(); if (s) state.selection = s; });
    head.append(button);
  }
  area.append(head);
  if (text) {
    const body = el('div','message-text'); body.dataset.turn = turn.id; body.dataset.role = role;
    appendMarked(body,text,anchors.filter(a=>a.role === role)); area.append(body);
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
  talk.replaceChildren(); review.replaceChildren(); picker.replaceChildren();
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
      }
      side.append(list);
    }
    for (const c of perComments) {
      const card = el('div','comment-card');
      card.append(el('p','comment-meta',[c.username || detail.session?.username,when(c.created_at)].filter(Boolean).join(' · ')),commentContent(c.content || '',c.refs));
      side.append(card);
    }
    if (!perComments.length) side.append(el('p','muted','暂无评注'));
    side.addEventListener('click', (event) => { if (!event.target.closest('button')) setTurn(turn.id); });
    review.append(side);
  });
  syncTurnStyles(); setControls();
  if (options.scroll === 'end') { talk.scrollTop = talk.scrollHeight; review.scrollTop = review.scrollHeight; }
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

window.MaterialReview.setup({api, onExpired:signedOut});
$('main-nav').addEventListener('click',event=>{
  const button=event.target.closest('[data-area]');
  if(button && state.area!==button.dataset.area) switchArea(button.dataset.area);
});
$('auth-switch').addEventListener('click',()=>switchAuth(!state.registering));
$('auth-form').addEventListener('submit',async(event)=>{
  event.preventDefault(); const registering = state.registering;
  const payload = {phone:$('phone').value.trim(),username:$('username').value.trim(),password:$('password').value};
  $('auth-submit').disabled = $('auth-switch').disabled = true; showError('auth-error','');
  try {
    const signed = await api(registering ? '/register' : '/login','POST',payload);
    const user = signed.user || (await api('/me')).user;
    $('password').value = ''; await startUser(user);
  } catch(e) { showError('auth-error',errorText(e)); }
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
$('sessions').addEventListener('change',event=>selectSession(event.currentTarget.value));
$('more-sessions').addEventListener('click',()=>loadSessions('',true));
$('new-session').addEventListener('click',()=>mutation(async()=>{
  const data = await api('/sessions','POST',{}); installDetail(data,{scroll:'end'}); setPane('chat');
  showNotice('已新建测试会话。');
}));
$('dash-tabs').addEventListener('click',event=>{ const tab=event.target.closest('[data-pane]'); if(tab) setPane(tab.dataset.pane); });
$('edit-chart').addEventListener('click',()=>{
  const p=current()?.pillars || {};
  for (const key of Object.keys(columns)) $('chart-form').elements[key].value=p[key] || '';
  showError('chart-error',''); $('chart-dialog').showModal();
});
$('chart-form').addEventListener('submit',async(event)=>{
  event.preventDefault(); if (!current() || state.writing || state.loading) return;
  const sid=current().id; const fields=$('chart-form').elements;
  const pillars = Object.fromEntries(Object.keys(columns).map(k=>[k,fields[k].value.trim()]).filter(([,v])=>v));
  const stems='甲乙丙丁戊己庚辛壬癸', branches='子丑寅卯辰巳午未申酉戌亥';
  if (Object.keys(pillars).length && !(pillars.year && pillars.month && pillars.day)) {
    showError('chart-error','请填齐年、月、日三柱，时柱可留空。'); return;
  }
  for (const [k,v] of Object.entries(pillars)) {
    if (v.length !== 2 || !stems.includes(v[0]) || !branches.includes(v[1]) || stems.indexOf(v[0]) % 2 !== branches.indexOf(v[1]) % 2) {
      showError('chart-error','请检查' + columns[k] + '柱的干支组合。'); return;
    }
  }
  const save=$('chart-form').querySelector('[type=submit]');
  save.disabled=true;
  try {
    await api(pathFor(sid,'/chart'),'PUT',{pillars}); await fetchDetail(sid);
    $('chart-dialog').close(); showNotice('本次测试八字已保存。');
  } catch(e) { showError('chart-error',errorText(e)); }
  finally { save.disabled=false; }
});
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
  const refs=Array.from(new Set(Array.from(content.matchAll(/#([1-9][0-9]*)/g),m=>Number(m[1]))));
  const known=new Set(state.detail.anchors.map(a=>a.number));
  const missing=refs.filter(n=>!known.has(n));
  if(missing.length){showNotice('本次会话没有标注 #' + missing[0] + '，请核对编号。',true);return;}
  const key='comment/' + sid + '/' + turnId;
  const payload={turn_id:turnId,content,refs};
  mutation(async()=>{
    await api(pathFor(sid,'/comments'),'POST',{...payload,client_id:requestKey(key,payload)});
    await fetchDetail(sid,{turnId});
    state.requests.delete(key); state.drafts.delete(sid+'/'+turnId); $('comment').value='';
    scrollToItem($('comment-list'),'review-'+turnId); showNotice('评注已保存。');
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

(async()=>{
  try { const response=await api('/me'); await startUser(response.user); }
  catch(e) { signedOut(); if(e.status!==401) showError('auth-error',errorText(e)); }
})();
