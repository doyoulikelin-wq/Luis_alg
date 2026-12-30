'use strict';

const $ = id => document.getElementById(id);
let main;
const standalone = location.protocol === 'file:' || 'LEARNING_REPORT' in window;
const splitNames = {dev:'公开题', feedback:'反馈题', reviewed:'复盘题', holdout:'盲测', probe:'试问'};
const statusNames = {ok:'完成', error:'异常', review:'待复核', skip:'跳过'};
const stageNames = new Map(Object.entries({session:'会话协作',case:'单题复核',check:'能力复核',compare:'逐题对照',
  before:'改前',after:'改后',baseline:'基线',candidate:'候选',finish:'完成',review:'复核'}));
const blindNames = {before:'改前胜',after:'改后胜',tie:'平手',neither:'均未达标',split:'分歧'};
const auditFlags = ['答复疑点','轨迹疑点'];
const fields = {
  intent:{action:{chat:'日常聊天', personal:'个人命盘', feng_shui:'风水', theory:'理论', profile:'个人资料', pair:'双人合盘', clarify:'澄清'}},
  context:{subject:{self:'本人', other:'他人', pair:'双方', none:'无对象'}, continuity:{continue:'承接', switch:'切换', clarify:'澄清', end:'结束'}},
  tools:{window:{today:'今天', tomorrow:'明天', this_month:'本月', next_month:'下月', this_year:'今年', next_year:'明年', next_12_months:'未来十二个月', none:'不查盘'}},
  consistency:{decision:{keep:'保留', verify:'核实', correct:'纠正', clarify:'澄清'}},
  memory:{decision:{recall:'取回', silent:'不提及', update:'更新', forget:'忘记'}},
  voice:{decision:{keep:'保留', revise:'改写'}},
  care:{decision:{greet:'问候', followup:'跟进', silent:'不打扰'}}
};
const fieldNames = {action:'意图', subject:'对象', continuity:'话题', window:'时间范围', decision:'处理方式',
  draft:'回答草稿', facts:'已核实事实', event:'近期事件', mentioned:'已提及次数', owner:'记忆归属',
  spirit:'精灵名', hours:'距上次问候的小时数', opt_out:'已拒绝主动问候'};
const hints = {consistency:'draft 为草稿，facts 为已核实的事实对象。', memory:'event 为记忆文本，mentioned 为提及次数，owner 取 self 或 other。',
  voice:'draft 为草稿，spirit 为精灵名。', care:'event 为近期事件，hours 为距上次主动问候的小时数，opt_out 为是否拒绝，mentioned 为提及次数。'};
let report, axes, online, page, split, selected, roundIndex;
const feedback = new Map();
let probes = [], curveMode = 'common';
const isMap = v => Boolean(v) && typeof v === 'object' && !Array.isArray(v);
const string = v => typeof v === 'string';
const strings = a => Array.isArray(a) && a.every(string);
const named = (v, ...keys) => isMap(v) && keys.every(k => string(v[k]) && v[k].trim());
const duration = n => Number.isFinite(n) && n >= 0;
const date = t => string(t) && Number.isFinite(Date.parse(t));
const unique = list => new Set(list.map(x => x.id)).size === list.length;

function validResult(r) {
  return isMap(r) && isMap(r.actual) && string(r.output) && [true,false,null].includes(r.pass) &&
    duration(r.ms) && (r.error == null || string(r.error)) && (r.evidence == null || isMap(r.evidence)) &&
    Array.isArray(r.trace) && r.trace.every(t => named(t,'step') && string(t.detail) && (t.ms == null || duration(t.ms)));
}
function validCheck(c,results = [c.before,c.after,...Object.values(c.versions || {}).filter(r => Object.hasOwn(r,'contentPass'))]) {
  const rule = c.check;
  if (rule == null) return results.every(r => r.contentPass == null);
  const {requires = [],excludes = [],evidence = {}} = rule;
  if (!named(rule,'label') || !strings(requires) || !strings(excludes) || !isMap(evidence) ||
      !(requires.length || excludes.length || Object.keys(evidence).length)) return false;
  return results.every(r => {
    const match = !r.error && requires.every(s => r.output.includes(s)) &&
      excludes.every(s => !r.output.includes(s)) &&
      Object.entries(evidence).every(([k,v]) => r.evidence?.[k] === v);
    return r.contentPass === match;
  });
}
function actionMatches(r,expect) {
  if (!expect || !Object.keys(expect).length) return r.pass === null;
  const same = !r.error && Object.keys(r.actual).length === Object.keys(expect).length &&
    Object.entries(expect).every(([k,v]) => r.actual[k] === v);
  return r.pass === same;
}
function validCase(c, axisMap) {
  return named(c,'id','axis','inputHash') && axisMap.has(c.axis) && Object.hasOwn(splitNames,c.split) &&
    (c.audit == null || (named(c.audit,'agent') && string(c.audit.note) &&
      ['动作未过','未另标疑点',...auditFlags].includes(c.audit.flag))) &&
    (c.probeVersion == null || named(c,'probeVersion','probeBaseline')) &&
    string(c.question) && strings(c.history) && isMap(c.context) && (isMap(c.expect) || (c.split === 'probe' && c.expect == null)) &&
    validResult(c.before) && validResult(c.after) &&
    actionMatches(c.before,c.expect) && actionMatches(c.after,c.expect) &&
    (c.versions == null || (isMap(c.versions) && Object.values(c.versions).every(r => validResult(r) && actionMatches(r,c.expect)))) &&
    validCheck(c) && (c.samples == null || (isMap(c.samples) &&
      ['before','after','source','review'].every(k => string(c.samples[k])) &&
      (c.samples.verdict == null || Object.hasOwn(blindNames,c.samples.verdict))));
}
function validRounds(data) {
  const middle = new Set(data.rounds.slice(1,-1).map(r => r.id));
  if (data.cases.some(c => Object.keys(c.versions || {}).some(id => c.split === 'holdout' || !middle.has(id)))) return false;
  return data.rounds.every((round,i) => {
    const totals = new Map(data.axes.map(a => [a.id,{passed:0,total:0}]));
    for (const c of data.cases) {
      if (c.split === 'probe') continue;
      const result = resultAt(c,i,data.rounds);
      if (result?.pass == null) continue;
      const score = totals.get(c.axis);
      score.total++;
      if (result.pass) score.passed++;
    }
    for (const [id,score] of totals) {
      const count = round.counts[id];
      if ((count?.passed ?? 0) !== score.passed || (count?.total ?? 0) !== score.total) return false;
    }
    return true;
  });
}
const replayLabel = rounds => rounds.length === 7 ? '六版复测' : '同题复测';
const versionNo = i => report.rounds[i].id.slice(1);
// 补跑只属于开封后的复测，不能混入上方各轮原始计数。
function validReplay(data) {
  if (!Object.hasOwn(data,'replay')) return data.cases.every(c => !Object.hasOwn(c,'replay'));
  const {replay,rounds} = data;
  const versions = rounds.slice(1);
  if (!isMap(replay) || replay.split !== 'holdout' || !date(replay.at) || !/^\d{4}-\d\d-\d\dT/.test(replay.at) ||
      !isMap(replay.versions) || !versions.length || Object.keys(replay.versions).length !== versions.length ||
      rounds[0].id !== 'r0' || rounds[0].version !== data.baseline || versions.at(-1).version !== data.candidate ||
      !versions.every(({id,version}) => /^r[1-9]\d*$/.test(id) && /^[a-f0-9]{64}$/i.test(version) &&
        replay.versions[id] === version)) return false;
  const earlier = versions.slice(0,-1);
  const fresh = data.cases.filter(c => c.split === replay.split);
  if (!fresh.length || data.cases.some(c => c.split !== replay.split && Object.hasOwn(c,'replay'))) return false;
  return fresh.every(c => {
    if (!scored(c) || !isMap(c.replay) ||
        Object.keys(c.replay).length !== earlier.length) return false;
    const results = earlier.map(({id}) => c.replay[id]);
    const keys = Object.keys(fields[c.axis]);
    return named(c.expect,...keys) && results.every(r => validResult(r) && actionMatches(r,c.expect)) &&
      [c.before,...results,c.after].every(r => r.error || named(r.actual,...keys)) &&
      validCheck(c,results);
  });
}
const groupRoles = {base:'原问',variant:'换个说法',contrast:'对照'};
function validGroups(data) {
  if (!Object.hasOwn(data,'groups')) return true;
  if (!Array.isArray(data.groups)) return false;
  if (!data.groups.length) return true;
  const available = new Map(data.cases.filter(c => c.split === 'holdout').map(c => [c.id,c]));
  return data.groups.every(g => {
    if (!named(g,'axis','family','reason',...Object.keys(groupRoles))) return false;
    const expected = [];
    for (const role of Object.keys(groupRoles)) {
      const c = available.get(g[role]);
      if (!c || c.axis !== g.axis || !scored(c)) return false;
      available.delete(c.id);
      const labels = fields[c.axis];
      if (Object.keys(c.expect).length !== Object.keys(labels).length ||
          !Object.keys(labels).every(k => string(c.expect[k]) && Object.hasOwn(labels[k],c.expect[k]))) return false;
      expected.push(encode(c.expect));
    }
    return expected[0] === expected[1] && expected[0] !== expected[2];
  }) && available.size === 0;
}
function validate(data) {
  if (!named(data,'runId','baseline','candidate','dataset') || data.schema !== 1 || !date(data.createdAt) ||
      (data.reviews != null && (!Array.isArray(data.reviews) || !data.reviews.every(v =>
        named(v,'id','inputHash') && Object.hasOwn(voteNames,v.vote) && string(v.note)))) ||
      !strings(data.notes) || !Array.isArray(data.axes) || !data.axes.every(a => named(a,'id','name','agent') &&
        Object.hasOwn(fields,a.id) && string(a.change) && string(a.baseline) && string(a.metric)) || !unique(data.axes)) return false;
  const index = new Map(data.axes.map(a => [a.id,a]));
  return Array.isArray(data.cases) && data.cases.every(c => validCase(c,index)) && unique(data.cases) && validGroups(data) &&
    Array.isArray(data.events) && data.events.every(e => named(e,'id','agent','stage','title') &&
      date(e.at) && duration(e.ms) && string(e.detail) && Object.hasOwn(statusNames,e.status) &&
      ['axis','caseId','parent'].every(k => e[k] == null || string(e[k]))) && unique(data.events) &&
    Array.isArray(data.rounds) && data.rounds.every(r => named(r,'id','label','version') && string(r.detail) &&
      (!r.at || date(r.at)) && isMap(r.counts) && Object.entries(r.counts).every(([id,v]) =>
        index.has(id) && isMap(v) && Number.isInteger(v.total) && Number.isInteger(v.passed) &&
        v.passed >= 0 && v.total >= v.passed)) && unique(data.rounds) && validRounds(data);
}

function el(tag, cls = '', text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}
function group(cls, ...children) {
  const box = el('div',cls);
  box.append(...children);
  return box;
}
function button(text, fn, cls = 'text') {
  const b = el('button',cls,text);
  b.type = 'button';
  b.onclick = fn;
  return b;
}
function choices(select, first, entries) {
  select.replaceChildren();
  if (first) select.add(new Option(first,''));
  for (const [value,label] of entries) select.add(new Option(label,value));
}
function fold(label, ...content) {
  const node = el('details');
  node.append(el('summary','',label),...content);
  return node;
}
function pairs(entries) {
  const dl = el('dl');
  for (const [name,value] of entries) {
    const dd = el('dd');
    dd.append(value);
    dl.append(el('dt','',name),dd);
  }
  return dl;
}
function record(value) {
  if (Array.isArray(value)) {
    const list = el('ol');
    for (const item of value) {
      const li = el('li');
      li.append(record(item));
      list.append(li);
    }
    return value.length ? list : '无';
  }
  if (isMap(value)) return Object.keys(value).length ? pairs(Object.entries(value).map(([k,v]) =>
    [Object.hasOwn(fieldNames,k) ? fieldNames[k] : k,record(v)])) : '无';
  if (typeof value === 'boolean') return value ? '是' : '否';
  return String(value ?? '—');
}
const time = t => new Date(t).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
const clockTime = t => time(t).split(' ').pop();
const ms = n => n >= 1000 ? (n / 1000).toFixed(2) + ' 秒' : Number(n.toFixed(2)) + ' ms';
const empty = text => el('p','empty',text);
const chip = (text,kind = '') => el('span','chip ' + kind,text);
const goTop = () => window.scrollTo(0,0);
const percent = (n,total) => total ? +(n / total * 100).toFixed(1) + '%' : '—';
const ratio = (n,total) => n + ' / ' + total;
const allCases = () => report.cases.concat(probes);
const subset = () => allCases().filter(c => !split || c.split === split);
const questionLabel = c => c.question || (c.axis === 'care' ? '打开首页，尚未发话' : '（空输入）');
const improved = c => c.before.pass === false && c.after.pass === true;
const worse = c => c.before.pass === true && c.after.pass === false;
const scored = c => c.split !== 'probe' && c.before.pass !== null && c.after.pass !== null;
function notify(message = '') {
  $('error').textContent = message;
  $('error').hidden = !message;
}
function download(name, data) {
  const link = el('a');
  link.href = URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
  link.download = name + '.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href),1000);
}
async function request(path, body) {
  const response = await fetch(path,body ? {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
  } : {cache:'no-store'});
  if (response.status === 401) throw new Error('登录已过期，请返回调试台登录。');
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(string(error?.error?.message) ? error.error.message : string(error?.error) ? error.error : '请求失败（' + response.status + '），请稍后再试。');
  }
  return response.json();
}
// 对齐 learning_lab.encode，按键名排序，保留列表（含题目）的原顺序。
function encode(value) {
  if (Array.isArray(value)) return '[' + value.map(encode).join(',') + ']';
  if (!isMap(value)) return JSON.stringify(value);
  return '{' + Object.keys(value).sort().map(k => JSON.stringify(k) + ':' + encode(value[k])).join(',') + '}';
}
async function digest(value) {
  const bytes = new TextEncoder().encode(encode(value));
  const hash = await window.crypto.subtle.digest('SHA-256',bytes);
  return Array.from(new Uint8Array(hash),b => b.toString(16).padStart(2,'0')).join('');
}
async function verifyImport(data) {
  const fingerprint = /^[0-9a-f]{64}$/i;
  if (!fingerprint.test(data.dataset) && !fingerprint.test(data.candidate)) return;
  if (!window.crypto?.subtle) throw new Error('当前浏览器无法核对报告指纹，请在本机或 HTTPS 页面导入。');
  const rows = data.cases.filter(c => c.split !== 'probe');
  const manifest = rows.map(c => [c.id,c.split,c.inputHash,c.expect,...(Object.hasOwn(c,'check') ? [c.check] : [])]);
  if (await digest(data.groups?.length ? [manifest,data.groups] : manifest) !== data.dataset) {
    throw new Error('题集指纹不一致，请核对题号、分组、顺序、输入指纹、预期和内容核对规则。');
  }
  if (Object.hasOwn(data,'sources') && (!isMap(data.sources) || await digest(data.sources) !== data.candidate)) {
    throw new Error('候选版本与来源文件指纹不一致，请重新导出原报告。');
  }
  const inputs = await Promise.all(rows.map(({axis,question,history,context}) => digest([axis,{question,history,context}])));
  const mismatch = rows.find((c,i) => c.inputHash !== inputs[i]);
  if (mismatch) throw new Error('题目 ' + mismatch.id + ' 的输入指纹不一致，请核对能力、问题、前文和补充资料。');
}
function openReport(data, live) {
  $('variants')?.remove();
  probes = data.cases.filter(c => c.split === 'probe');
  report = probes.length ? {...data,cases:data.cases.filter(c => c.split !== 'probe')} : data;
  axes = new Map(data.axes.map(a => [a.id,a]));
  online = live;
  updateProbeExport();
  split = selected = '';
  roundIndex = data.rounds.length - 1;
  curveMode = 'common';
  feedback.clear();
  for (const c of report.cases) readFeedback(c);
  updateExport();
  $('mode').textContent = live ? '离线评测' : '本地快照';
  $('restore').textContent = '回到实验';
  $('restore').hidden = live || standalone;
  $('try').hidden = !live || !axes.size;
  $('rerun').hidden = !live;
  $('download').disabled = false;
  $('stamp').replaceChildren(el('span','',time(report.createdAt) + ' 北京时间'),
    el('span','',report.baseline.slice(0,10) + ' → ' + report.candidate.slice(0,10)));
  $('metadata').replaceChildren(pairs([['运行编号',report.runId],['报告时间',time(report.createdAt) + ' 北京时间'],
    ['改前版本',report.baseline],['候选版本',report.candidate],['题集指纹',report.dataset]]),
    ...report.notes.map(note => el('p','prose',note)),...report.axes.map(a => fold(a.agent + '　' + a.name,scope(a))));
  $('foot').textContent = '本页只评测合成案例，不会更改正式服务。反馈保存在当前浏览器。' +
    (live ? ' 可导出有预期的试问，供下一轮复验。' : ' 在模型调试台的学习实验室中可重跑公开题或试问。');
  const entries = report.axes.map(a => [a.id,a.name]);
  for (const id of ['axis','ability','eventAxis']) choices($(id),'全部能力',entries);
  choices($('probeAxis'),'',entries);
  for (const [id,title] of [['stage','全部阶段'],['agent','全部 Agent']]) {
    const values = new Set(report.events.map(e => e[id]));
    choices($(id),title,Array.from(values,v => [v,id === 'stage' ? stageNames.get(v) || v : v]));
  }
  choices($('status'),'全部状态',Object.entries(statusNames));
  const checked = report.cases.some(c => c.check);
  choices($('outcome'),'全部结果',Object.entries(outcomes)
    .filter(([key,[,matches]]) => (checked || !key.startsWith('content')) &&
      (!key.startsWith('audit-') || report.cases.some(matches)) &&
      (!key.startsWith('blind-') || report.cases.some(matches))).map(([k,[name]]) => [k,name]));
  renderSessions();
  renderJourney();
  document.title = ['癸癸 · 学习实验室',report.rounds.at(-1)?.label,
    sessions.size && sessions.size + ' 个协作会话'].filter(Boolean).join(' · ');
  resetEvents();
  resetCases();
  $('answers').hidden = !report.cases.some(c => c.samples);
  $('answerSplit').onchange = null;
  $('answerList').replaceChildren();
  main.hidden = false;
  openLink();
}
async function loadReport(source, message) {
  notify();
  $('loading').textContent = message;
  $('loading').hidden = false;
  main.inert = true;
  for (const id of ['rerun','import','restore','try']) $(id).disabled = true;
  try {
    const live = source === 'get' || source === 'run';
    const data = live ? await request('api/learning',source === 'run' ? {} : undefined) :
      source instanceof File ? JSON.parse(await source.text()) : window.LEARNING_REPORT;
    if (!validate(data)) throw new Error('无法识别这份报告。请检查 v1 格式、逐题结果与各轮统计是否一致。');
    if (!validReplay(data)) throw new Error(replayLabel(data.rounds) + '数据不完整或不一致，请核对复测时间、版本指纹、盲测题和逐题动作命中结果。');
    if (source instanceof File) await verifyImport(data);
    openReport(data,live);
  } catch (err) {
    notify(err instanceof SyntaxError ? 'JSON 格式有误，请检查报告文件。' : err.message);
    if (!report && !standalone) {
      $('restore').textContent = '重新加载';
      $('restore').hidden = false;
    }
  } finally {
    $('loading').hidden = true;
    main.inert = false;
    for (const id of ['rerun','import','restore','try']) $(id).disabled = false;
  }
}
function openLink() {
  if (!report) return;
  const target = location.hash.slice(1);
  if (target === 'holdout') {
    setSplit(report.cases.some(c => c.split === 'holdout') ? 'holdout' : '');
  } else if (target === 'overview') setSplit('');
  if (target === 'trace') resetEvents();
  if (target === 'answers' && !$('answers').hidden) switchPage('answers');
  else switchPage(target === 'trace' ? 'trace' : 'overview');
}
function setSplit(id) {
  split = id;
  if (report.replay) curveMode = id === 'holdout' ? 'replay' : 'common';
}
function chooseSplit(id) {
  setSplit(id);
  selected = '';
  $('cases').classList.remove('reading');
  switchPage(page);
}
function switchPage(next) {
  page = next;
  const hash = page === 'overview' && split === 'holdout' ? '#holdout' :
    (page === 'trace' || page === 'answers' ? '#' + page : '#overview');
  if (location.hash !== hash && (location.hash || hash !== '#overview')) history.replaceState(null,'',hash);
  for (const [key,section] of [['overview','dashboard'],['compare','cases'],['answers','reader'],['trace','timeline']]) {
    $(key).setAttribute('aria-pressed',page === key);
    $(section).hidden = page !== key;
  }
  // 事件有整轮、能力和单题三种范围，不能用题集筛选整轮事件。
  $('splits').hidden = page === 'trace' || page === 'answers';
  $('reviewedNote').hidden = $('splits').hidden || split !== 'reviewed';
  $('splits').replaceChildren();
  for (const [id,name] of Object.entries({'':'全部',...splitNames})) {
    const count = allCases().filter(c => !id || c.split === id).length;
    if (id && !count) continue;
    const b = button(name + ' ' + count,() => chooseSplit(id),'');
    b.setAttribute('aria-pressed',id === split);
    $('splits').append(b);
  }
  if (page === 'overview') overview();
  if (page === 'compare') renderList();
  if (page === 'answers') renderAnswers();
  if (page === 'trace') renderEvents();
  goTop();
}
function scope(a) {
  const entries = [['改前路径',a.baseline],['改动',a.change],['判定标准',a.metric]];
  if (a.assessment) entries.push(['实验结论',a.assessment]);
  return pairs(entries);
}

function overview() {
  const rows = subset();
  const measured = rows.filter(scored);
  const total = measured.length;
  const before = measured.filter(c => c.before.pass).length;
  const after = measured.filter(c => c.after.pass).length;
  const fresh = split ? [] : measured.filter(c => c.split === 'holdout');
  const summary = $('holdoutScore');
  summary.hidden = !fresh.length;
  if (fresh.length) {
    const old = fresh.filter(c => c.before.pass).length;
    const current = fresh.filter(c => c.after.pass).length;
    const gain = current - old;
    summary.replaceChildren(
      group('freshTitle',el('b','','本轮全新盲测'),el('span','',fresh.length + ' 题')),
      group('freshValue',el('small','','改前命中'),el('strong','',old + '/' + fresh.length),el('span','',percent(old,fresh.length))),
      group('freshValue',el('small','','改后命中'),el('strong','',current + '/' + fresh.length),el('span','',percent(current,fresh.length))),
      group('freshValue',el('small','','净增题数'),el('strong','',(gain > 0 ? '+' : '') + gain)),
      el('span','freshLink','查看盲测 →'));
  }
  const audited = measured.filter(c => c.audit);
  const audit = $('auditSummary');
  audit.hidden = !audited.length;
  audit.replaceChildren();
  if (audited.length) {
    const hits = audited.filter(c => c.after.pass).length;
    audit.append(el('b','','独立复核 ' + audited.length + ' 题 · 其中 ' + hits + ' 题动作命中'));
    for (const flag of auditFlags) {
      const key = 'audit-' + flag;
      const n = audited.filter(outcomes[key][1]).length;
      const link = button(flag + ' ' + n + (n ? ' →' : ''),() => showCases('',key));
      link.disabled = !n;
      audit.append(link);
    }
  }
  const checks = rows.filter(c => c.check && c.split !== 'probe');
  $('checks').hidden = !checks.length;
  if (checks.length) {
    const old = checks.filter(c => c.before.contentPass).length;
    const current = checks.filter(c => c.after.contentPass).length;
    $('checks').replaceChildren(
      button('内容核对（' + checks.length + ' 题）',() => showCases('','content'),'text checkTitle'),
      group('row',el('span','','改前通过 ' + ratio(old,checks.length)),el('b','','改后通过 ' + ratio(current,checks.length))),
      button('未通过 ' + (checks.length - current) + ' 题 →',() => showCases('','contentMiss')));
  }
  const samples = rows.filter(c => c.samples);
  $('sampleSummary').hidden = !samples.length;
  $('samples').textContent = '文字盲评 ' + samples.length + ' 题 →';
  const verdicts = $('verdicts');
  verdicts.replaceChildren();
  const judged = samples.filter(c => c.samples.verdict);
  verdicts.hidden = !judged.length;
  if (judged.length) {
    verdicts.append(el('small','','双评一致 ' + judged.filter(c => c.samples.verdict !== 'split').length));
    for (const [key,label] of Object.entries(blindNames)) {
      const count = judged.filter(c => c.samples.verdict === key).length;
      const b = button(label + ' ' + count,() => showCases('','blind-' + key));
      b.disabled = !count;
      if (key === 'split') b.classList.add('disagreement');
      verdicts.append(b);
    }
    if (judged.length < samples.length) verdicts.append(el('small','','未标注 ' + (samples.length - judged.length)));
  }
  const scores = $('scores');
  scores.replaceChildren();
  if (total) {
    scores.append(group('mainScore',el('small','',fresh.length ? '全部题改后动作命中率' : '改后动作命中率'),
      group('row',el('strong','',percent(after,total)),el('span','',ratio(after,total) + ' 题')),
      group('row baseline',el('small','','改前 ' + percent(before,total)),el('small','',ratio(before,total) + ' 题'))));
    for (const [label,key,count,desc,tone] of [
      ['改善','improved',measured.filter(improved).length,'未过 → 通过','good'],
      ['未通过','miss',total - after,'含回退题','bad'],
      ['回退','worse',measured.filter(worse).length,'通过 → 未过','bad']
    ]) {
      const b = button('',() => showCases('',key),'score');
      b.append(el('small','',label + ' ↗'),el('strong',count ? tone : '',count),el('small','',desc));
      scores.append(b);
    }
  }
  if (rows.length !== total || !total) {
    scores.append(button(rows.length ? '查看 ' + (rows.length - total) + ' 道试问或未计分题 →' : '本次报告还没有案例',
      () => showCases('','unscored'),'text unscored'));
  }
  const table = $('abilities');
  table.replaceChildren(group('columns labels',el('span','','能力'),el('span','','动作命中率'),el('span','','命中数'),el('span','','净增')));
  for (const a of report.axes) {
    const items = measured.filter(c => c.axis === a.id);
    const n = items.length;
    if (!n && split === 'holdout') {
      table.append(group('columns axis',el('span','',a.name),el('small','untested','本轮无新题')));
      continue;
    }
    const b = button('',() => showCases(a.id),'columns axis');
    const bars = group('bars'), counts = group('counts');
    const passed = ['before','after'].map(k => items.filter(c => c[k].pass).length);
    for (const value of passed) {
      const bar = el('meter');
      bar.hidden = !n;
      bar.max = n || 1;
      bar.value = value;
      bar.setAttribute('aria-label',a.name + (bars.childNodes.length ? '改后' : '改前') + percent(value,n));
      bars.append(bar);
      counts.append(el('span','',n ? value + '/' + n : '—'));
    }
    const diff = passed[1] - passed[0];
    b.append(el('span','',a.name),bars,counts,el('b',diff < 0 ? 'bad' : diff ? 'good' : '',n ? (diff > 0 ? '+' : '') + diff : '—'));
    table.append(b);
  }
  if (!report.axes.length) table.replaceChildren(empty('没有可比较的能力'));
  renderChart();
  const latest = report.events.slice(-4);
  $('recent').replaceChildren(...latest.map(e => {
    const b = button('',() => showEvents('',e.id),'preview');
    b.append(el('time','',clockTime(e.at)),el('b','',e.agent),el('span','',e.title),chip(statusNames[e.status],e.status));
    return b;
  }));
  if (!latest.length) $('recent').append(empty('本轮未记录事件'));
}

// 历史轮次只统计当时实际执行过的题。
function resultAt(c,i,rounds = report.rounds) {
  if (i === 0) return c.before;
  if (i === rounds.length - 1) return c.after;
  return c.versions?.[rounds[i].id];
}
function svg(tag,attrs,text) {
  const node = document.createElementNS('http://www.w3.org/2000/svg',tag);
  for (const [k,v] of Object.entries(attrs)) node.setAttribute(k,v);
  if (text != null) node.textContent = text;
  return node;
}
function renderGroups(axis) {
  const previous = $('variants');
  if (previous && previous.dataset.axis === axis && split === 'holdout') return;
  previous?.remove();
  if (split !== 'holdout' || !report.groups?.length) return;
  const groups = report.groups.filter(g => !axis || g.axis === axis);
  if (!groups.length) return;
  const cases = new Map(report.cases.map(c => [c.id,c]));
  const last = report.rounds.length - 1;
  const replay = report.replay && last > 1;
  const prior = c => replay ? c.replay[report.rounds[last-1].id] : c.before;
  const old = replay ? '第 ' + versionNo(last-1) + ' 版' : '基线';
  const current = report.replay ? '第 ' + versionNo(last) + ' 版' : '改后';
  let before = 0, after = 0;
  const rows = groups.map(g => {
    const items = Object.keys(groupRoles).map(role => cases.get(g[role]));
    const hits = items.filter(c => prior(c).pass).length;
    const now = items.filter(c => c.after.pass).length;
    if (hits === 3) before++;
    if (now === 3) after++;
    const row = fold(axes.get(g.axis).name + ' · ' + g.family,el('p','muted',g.reason));
    row.firstChild.append(el('span',now === 3 ? 'good' : 'bad','　' + hits + '/3 → ' + now + '/3'));
    items.forEach((c,i) => {
      const link = button('',() => showCases(c.axis,'',c),'variantCase');
      link.append(group('between',el('b','',Object.values(groupRoles)[i] + ' · 预期 ' + decision(c.axis,c.expect)),
        el('small','',(prior(c).pass ? '命中' : '未中') + ' → ' + (c.after.pass ? '命中' : '未中'))),
        el('span','',questionLabel(c) + ' →'));
      row.append(link);
    });
    return row;
  });
  const box = fold('换个说法还能答对吗？',el('p','muted','前两问意思相同，对照题应换个动作。三题动作都命中才算整组通过。'),...rows);
  box.id = 'variants';
  box.dataset.axis = axis;
  const score = el('span','groupScore');
  score.append(el('span','','整组通过'),el('span','',old + ' ' + before + '/' + groups.length),
    el('span','','→ ' + current + ' ' + after + '/' + groups.length + ' 组'));
  box.firstChild.append(score);
  $('chart').after(box);
}
function renderChart() {
  renderGroups($('ability').value);
  const chart = $('chart');
  const rounds = report.rounds;
  $('replay').hidden = !report.replay || Boolean(split && split !== report.replay.split);
  if (!$('replay').hidden) $('replay').textContent = replayLabel(rounds);
  const replay = !$('replay').hidden && curveMode === 'replay';
  chart.classList.toggle('replaying',replay);
  $('curveMode').hidden = true;
  if (!rounds.length || split === 'probe') {
    chart.replaceChildren(empty(split === 'probe' ? '试问不计入学习曲线' : '尚无可比较的学习轮次'));
    return;
  }
  const axis = $('ability').value;
  const history = subset().filter(c => scored(c) && (!axis || c.axis === axis));
  const common = history.filter(c => rounds.every((_,i) => resultAt(c,i)?.pass != null));
  const matched = curveMode === 'common' && common.length > 0;
  $('curveMode').hidden = !history.length;
  $('common').disabled = !common.length;
  $('common').textContent = common.length ? '各轮同题 ' + common.length + ' 题' : '各轮同题';
  $('common').setAttribute('aria-pressed',matched);
  $('observed').setAttribute('aria-pressed',!matched && !replay);
  $('replay').setAttribute('aria-pressed',replay);
  const rows = replay ? history.filter(c => c.split === report.replay.split) : history;
  if (replay && !rows.length) {
    chart.replaceChildren(empty('这项能力没有可复测的盲测题'));
    return;
  }
  const sameSet = replay || common.length === rows.length;
  const measured = matched ? common : rows;
  const read = (c,i) => replay && i > 0 && i < rounds.length - 1 ? c.replay[rounds[i].id] : resultAt(c,i);
  const label = i => replay && i ? '第 ' + versionNo(i) + ' 版' : rounds[i].label;
  const observations = rounds.map((_,i) => {
    const results = measured.map(c => read(c,i)).filter(r => r?.pass != null);
    return {total:results.length,passed:results.filter(r => r.pass).length,missing:measured.length - results.length};
  });
  // 七个节点起把命中数、实测数拆成两行，手机可完整看清每列。
  const compact = rounds.length >= 7;
  const wideCount = observations.some(o => o.total >= 1000);
  const inset = compact ? 21 : wideCount ? 36 : 26;
  const left = compact ? 56 : 64;
  const height = compact ? 230 : 212;
  const width = Math.max(280,left + inset + (rounds.length - 1) * 2 * inset);
  const step = (width - left - inset) / Math.max(1,rounds.length - 1);
  const hitWidth = Math.min(2 * inset,step);
  const plot = svg('svg',{viewBox:'0 0 ' + width + ' ' + height,width,role:'group',
    'aria-label':(replay ? replayLabel(rounds) : '各轮') + '动作命中率，选择数据点查看详情'});
  if (rounds.length > 7) plot.classList.add('wide');
  if (compact) {
    plot.classList.add('compact');
    ['命中',replay ? '题数' : '实测',replay ? '版本' : '轮次'].forEach((text,i) => plot.append(svg('text',{x:16,y:184 + i*17},text)));
  }
  for (const value of [0,25,50,75,100]) {
    const y = 144 - value * 1.28;
    plot.append(svg('line',{x1:40,x2:width - 12,y1:y,y2:y,class:'grid'}),svg('text',{x:16,y:y+4},value+'%'));
  }
  let previous;
  const points = [];
  for (const [i,{passed,total,missing}] of observations.entries()) {
    const x = rounds.length === 1 ? width / 2 : left + step * i;
    const y = total ? 144 - 128 * passed / total : 144;
    const value = percent(passed,total);
    const name = label(i);
    const shortName = name.replace(/\s/g,'');
    const count = total ? passed + '/' + total : missing ? '未测' : '—';
    const point = svg('g',{role:'button',tabindex:0,'aria-label':name + ' ' + value + ' ' + count});
    const select = () => { roundIndex = i; describe(); };
    point.addEventListener('click',select);
    point.addEventListener('keydown',event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(); }
    });
    point.append(svg('rect',{x:x - hitWidth / 2,y:1,width:hitWidth,height:height-3,rx:7}));
    if (compact) {
      point.append(svg('text',{x,y:184},total ? passed : count),svg('text',{x,y:201},total || '—'),
        svg('text',{x,y:218},i === 0 ? '基线' : replay ? versionNo(i) : i));
    } else {
      point.append(svg('text',{x,y:184},count),svg('text',{x,y:201},shortName.length > 4 ? shortName.slice(0,3) + '…' : shortName));
    }
    if (total) {
      if ((matched || sameSet) && previous && previous.total === total) {
        plot.append(svg('line',{class:'segment',x1:previous.x,x2:x,y1:previous.y,y2:y}));
      }
      // 百分比在绘图区下方单列一行，陡升、陡降时也不与折线相交。
      point.append(svg('circle',{cx:x,cy:y,r:5}),svg('text',{x,y:167,class:'mark'},value));
      previous = missing ? null : {x,y,total};
    } else {
      previous = null;
    }
    points.push(point);
  }
  plot.append(...points);
  const info = group('roundInfo');
  const scroll = group('scroll',plot);
  chart.replaceChildren(scroll,info);
  if (replay) {
    const n = report.cases.filter(c => c.split === report.replay.split).length;
    const scope = axis ? ' · ' + axes.get(axis).name + ' ' + rows.length + ' 题' : '';
    scroll.before(group('replayNote',
      el('b','','固定 ' + n + ' 道新盲测题' + scope),
      el('small','','复测于 ' + time(report.replay.at) + ' 北京时间'),
      group('row',el('span','','开封后用同一批新题回放历版代码。'),el('span','','各轮实测保留原记录。'))));
  } else if (!sameSet && observations.slice(1,-1).every(o => !o.total)) {
    const first = observations[0], last = observations[observations.length - 1];
    scroll.after(el('small','coverage','基线与末轮命中 ' +
      first.passed + '/' + first.total + ' → ' + last.passed + '/' + last.total + '。'));
  } else if (!sameSet) {
    const hint = matched ? '共 ' + rows.length + ' 题，其中 ' + common.length + ' 题每轮都测过。' :
      common.length ? '各轮实测题目不同，分开显示各轮的命中数和实测题数。' : '没有各轮都测过的题，分开显示各轮实测结果。';
    scroll.after(el('small','coverage',hint));
  }
  if (rounds.length >= 3) {
    const last = c => read(c,rounds.length-2)?.pass;
    const pairs = rows.filter(c => last(c) != null && c.after.pass != null);
    if (pairs.length) {
      const old = pairs.filter(last).length;
      const added = pairs.filter(c => !last(c) && c.after.pass).length;
      const lost = pairs.filter(c => last(c) && !c.after.pass).length;
      const n = pairs.length;
      const title = replay ? '第 ' + versionNo(rounds.length-2) + ' → ' + versionNo(rounds.length-1) + ' 版' : '最近两轮同题';
      info.before(group('recentPair',el('span','',title),
        el('b','',old + '/' + n + ' → ' + (old + added - lost) + '/' + n),
        el('span','','新增命中 ' + added + ' · 回退 ' + lost)));
    }
  }
  function describe() {
    const r = rounds[roundIndex];
    const {passed,total,missing} = observations[roundIndex];
    points.forEach((p,i) => p.setAttribute('aria-pressed',roundIndex === i));
    const summary = [total && '命中 ' + ratio(passed,total) + ' 题',missing && '缺测 ' + missing + ' 题']
      .filter(Boolean).join('，') || '无计分题';
    const source = replay ? (roundIndex && roundIndex < rounds.length - 1 ? '开封后复测' : '沿用本轮实测') :
      r.at && time(r.at) + ' 北京时间';
    info.replaceChildren(group('between',el('b','',label(roundIndex)),el('span','',summary)),
      group('roundMeta',el('small','',r.version.slice(0,12)),source ? el('small','',source) : ''));
    if (!replay) info.append(el('p','prose',(split || axis || !sameSet ? '整轮记录　' : '') + r.detail));
    if (axis) {
      const a = axes.get(axis);
      info.append(fold(a.name + '的改动与判定标准',scope(a)));
    }
  }
  describe();
  if (scroll.scrollWidth > scroll.clientWidth) {
    // 首屏保留完整的数据列，避免边缘只露出半个百分比。
    const columns = Math.floor(scroll.clientWidth / step);
    const first = Math.min(rounds.length - columns,roundIndex - Math.floor(columns / 2));
    const origin = left - step / 2;
    const end = first < 0 ? origin + Math.floor((scroll.clientWidth - origin) / step) * step : columns * step;
    scroll.style.maxWidth = end + 'px';
    scroll.scrollLeft = Math.max(0,origin + first * step);
    const labels = replay ? '命中数、题数、版本' : '命中数、实测数、轮次';
    scroll.before(el('small','panHint','左右滑动查看各轮' + (compact ? ' · 图下依次为' + labels : '')));
  }
}

const voteNames = {agree:'赞同',issue:'有问题'};
const outcomes = {
  miss:['未通过（含回退）',c => scored(c) && !c.after.pass],
  worse:['回退',c => scored(c) && worse(c)],
  improved:['改善',c => scored(c) && improved(c)],
  stable:['两版动作命中',c => scored(c) && c.before.pass && c.after.pass],
  unscored:['未计分',c => !scored(c)],
  issue:['标为有问题',c => feedback.get(c.id)?.vote === 'issue'],
  agree:['标为赞同',c => feedback.get(c.id)?.vote === 'agree'],
  unseen:['未标记',c => c.split !== 'probe' && !feedback.get(c.id)?.vote],
  content:['有内容核对',c => c.check && c.split !== 'probe'],
  contentMiss:['内容未通过',c => c.check && !c.after.contentPass && c.split !== 'probe'],
  ...Object.fromEntries(auditFlags.map(flag =>
    ['audit-' + flag,['命中 · ' + flag,c => scored(c) && c.after.pass && c.audit?.flag === flag]])),
  sample:['有文字盲评',c => c.samples],
  ...Object.fromEntries(Object.entries(blindNames).map(([key,label]) =>
    ['blind-' + key,['盲评 · ' + label,c => c.samples?.verdict === key]]))
};
function badge(c) {
  if (!scored(c)) return chip('未计分');
  if (worse(c)) return chip('回退','error');
  if (improved(c)) return chip('改善','ok');
  return c.after.pass ? chip('两版命中') : chip('动作未命中','error');
}
function verdict(result) {
  if (result.error) return chip('异常','error');
  if (result.pass === null) return chip('未计分');
  return result.pass ? chip('动作命中','ok') : chip('动作未命中','error');
}
function decision(axis,actual) {
  if (!actual || !Object.keys(actual).length) return '未设置';
  return Object.entries(actual).map(([k,v]) => {
    const values = fields[axis][k];
    return values && Object.hasOwn(values,v) ? values[v] : String(v);
  }).join(' · ');
}
function resetCases() {
  selected = $('axis').value = $('outcome').value = $('search').value = '';
  $('cases').classList.remove('reading');
}
function showCases(axis = '',outcome = '',c) {
  resetCases();
  $('axis').value = axis;
  $('outcome').value = outcome;
  if (c) {
    if (split && c.split !== split) setSplit(c.split);
    selected = c.id;
    $('cases').classList.add('reading');
  }
  switchPage('compare');
  if (c) revealRow();
}
function revealRow() {
  const row = $('list').querySelector('[aria-current=true]');
  if (row) $('list').scrollTop = row.offsetTop - row.offsetHeight;
}
function historyTurns(c) {
  return c.history.map((line,j) => group('turn',el('b','',j%2 ? '癸癸' : '用户'),el('span','prose',line)));
}
function sampleText(c,side) {
  return c.samples[side] || (c.axis === 'care' ? '未发起额外问候' : '无回答原文');
}
function renderAnswers() {
  const cards = $('answerList');
  if (cards.childElementCount) return;
  const rows = report.cases.filter(c => c.samples).sort((a,b) => Number(b.split === 'holdout') - Number(a.split === 'holdout'));
  const filter = $('answerSplit');
  const groups = new Map();
  for (const c of rows) groups.set(c.split,(groups.get(c.split) || 0) + 1);
  const groupName = id => id === 'holdout' ? '新盲测' : splitNames[id] || '全部';
  filter.hidden = groups.size < 2;
  choices(filter,'全部 ' + rows.length + ' 组',Array.from(groups,([id,n]) =>
    [id,groupName(id) + ' ' + n + ' 组']));
  $('answerStamp').replaceChildren(el('span','',time(report.createdAt) + ' 北京时间'),
    el('span','','改前 ' + report.baseline.slice(0,12)),el('span','','改后 ' + report.candidate.slice(0,12)));
  const jump = $('answerJump');
  const entries = rows.map(c => {
    const s = c.samples;
    const index = el('b','answerIndex');
    const axis = axes.get(c.axis).name;
    const question = questionLabel(c);
    const card = el('article','answer panel');
    card.tabIndex = -1;
    const identity = group('row',index,el('h3','',axis),el('small','',groupName(c.split) + ' · ' + c.id));
    const verdict = s.verdict ? blindNames[s.verdict] : s.review ? '已评阅' : '待评阅';
    const context = fold('前文和资料',...historyTurns(c),pairs([['补充资料',record(c.context)]]));
    if (!c.history.length) context.querySelector('summary').after(el('small','','无历史对话'));
    card.append(group('between answerHead',identity,chip(verdict,s.verdict === 'after' ? 'ok' : '')),
      group('answerColumns',
        group('prompt',el('b','','原问题'),el('p','prose',question),context),
        group('original',el('b','','改前原文'),el('p','prose',sampleText(c,'before'))),
        group('candidate',el('b','','改后原文'),el('p','prose',sampleText(c,'after')))));
    if (s.review) card.append(group('judgment',el('b','','盲评意见'),el('p','prose',s.review)));
    card.append(group('between source',el('small','','来源 · ' + s.source),button('同题对照与反馈 →',() => showCases('','',c))),
      fold('处理步骤与证据',group('parallel',resultPanel('改前',c.before,c.axis,c.check),resultPanel('改后',c.after,c.axis,c.check))));
    return {card,index,group:c.split,verdict:s.verdict,label:axis + ' · ' + question.slice(0,28)};
  });
  const table = $('answerVerdicts');
  table.replaceChildren(table.caption);
  table.hidden = !entries.some(e => e.verdict);
  let active;
  if (!table.hidden) {
    const columns = {...blindNames};
    if (entries.some(e => !e.verdict)) columns.pending = '未评';
    const head = table.createTHead().insertRow();
    for (const name of ['题集',...Object.values(columns)]) head.append(el('th','',name));
    const body = table.createTBody();
    const totals = groups.size > 1 ? [['',rows.length],...groups] : groups;
    for (const [id,n] of totals) {
      const line = body.insertRow();
      const label = el('th','',groupName(id) + ' ' + n);
      label.scope = 'row';
      line.append(label);
      const set = entries.filter(e => !id || e.group === id);
      for (const [key,name] of Object.entries(columns)) {
        const count = set.filter(e => (e.verdict || 'pending') === key).length;
        const cell = line.insertCell();
        if (!count) { cell.textContent = '0'; continue; }
        const b = button(String(count),() => {
          filter.value = id;
          display(active === b ? null : b);
          goTop();
        },'');
        b.value = key;
        b.setAttribute('aria-label',groupName(id) + ' · ' + name + ' ' + count + ' 组');
        b.setAttribute('aria-pressed','false');
        cell.append(b);
      }
    }
  }
  function display(choice) {
    active?.setAttribute('aria-pressed','false');
    active = choice;
    active?.setAttribute('aria-pressed','true');
    const visible = entries.filter(e => (!filter.value || e.group === filter.value) &&
      (!active || (e.verdict || 'pending') === active.value));
    const result = active ? blindNames[active.value] || '未评' : '合成案例';
    $('answerTotal').textContent = visible.length + ' 组 · ' + result;
    choices(jump,'跳到题目',visible.map(({index,label},i) => {
      index.textContent = String(i+1).padStart(2,'0');
      return [i,index.textContent + ' · ' + label];
    }));
    cards.replaceChildren(...visible.map(entry => entry.card));
  }
  display();
  filter.onchange = () => { display(); goTop(); };
  jump.onchange = () => {
    if (!jump.value) return;
    const card = cards.children[Number(jump.value)];
    card.focus({preventScroll:true});
    card.scrollIntoView({block:'start'});
    jump.value = '';
  };
}

function renderList() {
  const query = $('search').value.trim().toLowerCase();
  const filter = outcomes[$('outcome').value];
  const rows = subset().filter(c => (!$('axis').value || c.axis === $('axis').value) && (!filter || filter[1](c)) &&
    (!query || [c.id,questionLabel(c),...c.history,c.before.output,c.after.output,feedback.get(c.id)?.note].join(' ').toLowerCase().includes(query)));
  $('found').textContent = rows.length + ' 道题';
  const list = $('list');
  list.replaceChildren();
  if (!rows.length) {
    selected = '';
    $('cases').classList.remove('reading');
    list.append(empty('没有匹配的案例'));
    $('detail').replaceChildren(empty('请切换题集或清空筛选'));
    return;
  }
  const entries = [];
  function read(i,focus) {
    const c = rows[i];
    selected = c.id;
    entries.forEach((entry,j) => entry.setAttribute('aria-current',i === j));
    const detail = $('detail');
    const tools = group('row');
    if (online) tools.append(button('复制试改',() => openProbe(c)));
    if (report.events.some(e => e.caseId === c.id)) tools.append(button('相关事件',() => showEvents('','',c.id)));
    tools.append(button('能力轨迹',() => showEvents(c.axis)));
    const back = button('← 题目列表',() => {
      $('cases').classList.remove('reading');
      entries[i].focus({preventScroll:true});
      entries[i].scrollIntoView({block:'center'});
    },'mobile text');
    const earlier = button('上一题',() => read(i-1,true));
    const later = button('下一题',() => read(i+1,true));
    earlier.disabled = !i;
    later.disabled = i === rows.length - 1;
    const a = axes.get(c.axis);
    const title = el('h2','prose',questionLabel(c));
    title.tabIndex = -1;
    detail.replaceChildren(group('between pager',group('row',back,badge(c),el('small','',a.name + ' · ' + splitNames[c.split] + ' · ' + c.id)),
      group('row',earlier,el('small','',ratio(i+1,rows.length)),later)),title,
      group('between',el('b','goal','预期动作　' + decision(c.axis,c.expect)),tools),
      fold('共同输入 · ' + c.history.length + ' 条历史与补充信息',
        ...historyTurns(c),
        pairs([['补充信息',record(c.context)],['预期字段',record(c.expect)],['输入指纹',c.inputHash]])),
      fold(a.agent + ' · 改了什么，如何判定',scope(a)));
    if (c.split === 'probe' && c.probeVersion) {
      const versions = fold('试问基线 ' + c.probeBaseline.slice(0,12) + ' → 当前版本 ' + c.probeVersion.slice(0,12),
        pairs([['试问基线',c.probeBaseline],['试问版本',c.probeVersion],['报告版本',report.candidate]]));
      const box = group('probeVersion',versions);
      if (c.probeVersion !== report.candidate) box.append(el('p','bad','与当前报告不同，不计入原分数。'));
      title.after(box);
    }
    if (c.audit && c.split !== 'probe') {
      const {agent,flag,note} = c.audit;
      const review = group('auditNote',el('b','','独立复核 · ' + agent + ' · ' + flag));
      if (note) review.append(el('p','prose',note));
      title.after(review);
    }
    if (c.check) {
      const rule = c.check;
      detail.append(fold('内容核对 · ' + rule.label,pairs([
        ['必须包含',record(rule.requires || [])],['不可出现',record(rule.excludes || [])],
        ['预期证据',record(rule.evidence || {})]
      ])));
    }
    detail.append(group('parallel',resultPanel('改前',c.before,c.axis,c.check),resultPanel('改后',c.after,c.axis,c.check)));
    for (let j = 1; j < report.rounds.length - 1; j++) {
      const r = report.rounds[j];
      const result = resultAt(c,j);
      if (result) detail.append(fold(r.label + ' · ' + decision(c.axis,result.actual),resultPanel(r.version.slice(0,12),result,c.axis,c.check && result.contentPass != null)));
      else if (scored(c)) detail.append(el('small','missing',r.label + ' · 本题未测'));
    }
    if (c.replay && report.replay && report.rounds.length > 2) {
      const runs = report.rounds.slice(1,-1).map(({id,version},i) => {
        const result = c.replay[id];
        const outcome = result.pass ? '动作命中' : '动作未命中';
        return fold('第 ' + versionNo(i + 1) + ' 版 · ' + outcome + ' · ' + decision(c.axis,result.actual),
          resultPanel(version.slice(0,12),result,c.axis,c.check));
      });
      const replays = fold('开封后复测 · ' + runs.length + ' 个历史版本',
        el('small','','复测于 ' + time(report.replay.at) + ' 北京时间'),...runs);
      replays.className = 'replayDetails';
      detail.append(replays);
    }
    if (c.samples) {
      const s = c.samples;
      const name = s.verdict ? ' · ' + blindNames[s.verdict] : ' · 单列，不计分';
      const sample = fold('回答原文与盲评' + name,el('small','',s.source),
        group('parallel',group('example',el('b','','改前'),el('p','prose',sampleText(c,'before'))),
          group('example',el('b','','改后'),el('p','prose',sampleText(c,'after')))),
        el('p','prose','盲评　' + s.review));
      sample.open = $('outcome').value === 'sample' || $('outcome').value.startsWith('blind-');
      detail.append(sample);
    }
    const history = report.reviews?.filter(r => r.id === c.id && r.inputHash === c.inputHash) || [];
    for (const mark of history) {
      detail.append(group('historical',el('b','','历史标注 · ' + voteNames[mark.vote]),el('p','prose',mark.note)));
    }
    if (c.split !== 'probe') detail.append(feedbackForm(c,entries[i].querySelector('.vote')));
    else detail.append(el('p','historical',hasExpected(c) ?
      '已填写预期。请导出试问，纳入下一轮复验后再标记反馈。' :
      '未填写预期，本次不计分、不导出。可复制试改，补充预期后再运行。'));
    if (focus) {
      $('cases').classList.add('reading');
      title.focus({preventScroll:true});
      detail.scrollIntoView({block:'start'});
      revealRow();
    }
  }
  rows.forEach((c,i) => {
    const entry = button('',() => read(i,true),'entry');
    const vote = feedback.get(c.id)?.vote;
    entry.append(group('row',badge(c),el('small','',axes.get(c.axis).name),el('small','vote',voteNames[vote])),
      el('span','question',questionLabel(c)),el('small','',splitNames[c.split] + ' · ' + c.id));
    if (c.split !== 'probe' && auditFlags.includes(c.audit?.flag)) entry.firstChild.append(chip(c.audit.flag,'review'));
    if (c.after.contentPass === false) entry.firstChild.append(chip('内容未过','error'));
    entries.push(entry);
  });
  list.append(...entries);
  read(Math.max(rows.findIndex(c => c.id === selected),0),false);
  revealRow();
}
function resultPanel(label,r,axis,check) {
  const pane = el('section','result');
  pane.append(group('between',group('row',el('h3','',label),verdict(r)),el('small','',ms(r.ms))));
  if (check) pane.append(group('contentResult',r.contentPass ? chip('内容核对通过','ok') : chip('内容核对未通过','error')));
  if (Object.keys(r.actual).length) pane.append(el('b','decision',decision(axis,r.actual)));
  if (r.error) pane.append(el('p','prose bad',r.error));
  if (r.output) pane.append(el('p','prose output',r.output));
  else if (!r.error) pane.append(el('p','muted','无输出'));
  const trail = el('ol','steps');
  for (const t of r.trace) {
    const li = el('li');
    li.append(group('between',el('b','',t.step),el('small','',t.ms == null ? '' : ms(t.ms))),el('p','prose',t.detail));
    trail.append(li);
  }
  if (r.trace.length) pane.append(trail);
  pane.append(fold('实际字段与证据',record(r.actual),r.evidence ? record(r.evidence) : ''));
  return pane;
}

function feedbackKey(c) {
  return 'learning.v1.' + JSON.stringify([report.runId,report.candidate,c.id,c.inputHash]);
}
function readFeedback(c) {
  try {
    const stored = JSON.parse(localStorage.getItem(feedbackKey(c)));
    if (isMap(stored) && string(stored.note) && (!stored.vote || Object.hasOwn(voteNames,stored.vote))) {
      feedback.set(c.id,{vote:stored.vote,note:stored.note});
    }
  } catch {
    notify('当前浏览器无法读取本地反馈。请在离开前导出本次标记。');
  }
}
function feedbackItems() {
  const items = [];
  for (const {id,inputHash} of report.cases) {
    const mark = feedback.get(id);
    if (mark?.vote) items.push({id,inputHash,vote:mark.vote,note:mark.note});
  }
  return items;
}
function updateExport() {
  const count = feedbackItems().length;
  $('export').textContent = '导出反馈 ' + count;
  $('export').disabled = !count;
}
function feedbackForm(c,indicator) {
  const mark = feedback.get(c.id) || {vote:'',note:''};
  const status = el('small');
  status.setAttribute('role','status');
  const note = el('textarea');
  note.rows = 2;
  note.value = mark.note;
  note.placeholder = '备注（选填）';
  note.setAttribute('aria-label','反馈备注');
  const votes = group('row',el('b','','本次评价'));
  for (const [key,label] of Object.entries(voteNames)) {
    const b = button(label,() => {
      mark.vote = mark.vote === key ? '' : key;
      save();
    },'');
    b.value = key;
    votes.append(b);
  }
  function refresh() {
    for (const b of votes.querySelectorAll('button')) b.setAttribute('aria-pressed',mark.vote === b.value);
    indicator.textContent = voteNames[mark.vote] || '';
    status.textContent = mark.vote ? '已标记，可随反馈导出' : '选中一项后可随反馈导出';
  }
  function save() {
    mark.note = note.value;
    feedback.set(c.id,mark);
    refresh();
    updateExport();
    try {
      localStorage.setItem(feedbackKey(c),JSON.stringify(mark));
    } catch {
      status.textContent = '本地保存失败，请在离开前导出已标记的反馈。';
    }
  }
  note.oninput = save;
  refresh();
  return group('review',group('between',votes,status),note);
}

// 每条带的左右端点来自同一时间坐标。零耗时只画一个时刻。
const sessions = new Map();
function sessionType(e,index) {
  if (/返工|修复|修正|补做/.test(e.title)) return 'rework';
  if (/验收|复验|复核|审核|评测|审查/.test(e.title)) return 'inspect';
  return index ? 'repeat' : 'work';
}
function sessionTime(e,from,to) {
  return clockTime(from) + (e.ms ? ' – ' + clockTime(to) + '　' + ms(e.ms) : '');
}
function renderSessions() {
  sessions.clear();
  const events = report.events.filter(e => e.stage === 'session');
  $('sessions').hidden = !events.length;
  if (!events.length) return;
  let start = Infinity, end = 0;
  for (const e of events) {
    const from = Date.parse(e.at), to = from + e.ms;
    start = Math.min(start,from);
    end = Math.max(end,to);
    if (!sessions.has(e.agent)) sessions.set(e.agent,[]);
    sessions.get(e.agent).push({e,from,to});
  }
  const dates = [start,end].map(t => time(t).split(' ')[0]);
  $('sessionDate').textContent = [...new Set(dates)].join(' – ') + ' 北京时间';
  $('sessionCount').textContent = sessions.size + ' 个会话 · ' + events.length + ' 次协作';
  const ticks = group('ticks',el('span','',clockTime(start)));
  if (end > start) {
    if (end - start >= 2000) ticks.append(el('span','',clockTime((start + end) / 2)));
    ticks.append(el('span','',clockTime(end)));
  }
  $('lanes').replaceChildren(group('lane scale',el('small','','会话'),ticks));
  for (const [agent,spans] of sessions) {
    const lane = button('',() => {
      const clear = $('agent').value === agent;
      resetEvents();
      if (!clear) $('agent').value = agent;
      renderEvents();
    },'lane');
    lane.value = agent;
    const name = spans[0].e.title.split('·')[0].trim();
    const label = group('laneName',el('b','',agent));
    if (name !== agent) label.append(el('small','',name));
    const track = svg('svg',{width:'100%',height:30,'aria-hidden':true});
    for (const x of ['0%','50%','100%']) track.append(svg('line',{x1:x,x2:x,y1:0,y2:30,class:'grid'}));
    const lines = [];
    for (const [i,{e,from,to}] of spans.entries()) {
      const x = end > start ? 100 * (from - start) / (end - start) + '%' : '0%';
      const cls = sessionType(e,i);
      const mark = e.ms ? svg('rect',{x,y:8,width:100 * e.ms / (end - start) + '%',height:14,rx:3,class:cls}) :
        svg('line',{x1:x,x2:x,y1:8,y2:22,class:cls});
      track.append(mark);
      lines.push(e.title + '　' + sessionTime(e,from,to));
    }
    lane.title = lines.join('\n');
    lane.setAttribute('aria-label',agent + '，筛选会话。' + lines.join('。'));
    lane.append(label,track);
    $('lanes').append(lane);
  }
}
function selectSession(agent) {
  if (!sessions.size) return;
  for (const lane of $('lanes').querySelectorAll('button')) lane.setAttribute('aria-pressed',lane.value === agent);
  const info = $('sessionDetail');
  info.replaceChildren();
  const spans = sessions.get(agent);
  if (!spans) {
    info.append(el('small','','选择横条查看起止时间，并筛选下方事件。'));
    return;
  }
  for (const {e,from,to} of spans) {
    info.append(group('between',el('b','',agent + ' · ' + e.title),
      el('span','',sessionTime(e,from,to))));
  }
}

const milestoneStages = new Set(['封存','实验轮次','反馈','长对话','原文盲评']);
function renderJourney() {
  const stages = new Map(report.events.map(e => [e.id,e.stage]));
  // 长对话的逐条检查点没有 caseId，仍属于同一阶段的子事件。
  const events = report.events.filter(e => milestoneStages.has(e.stage) && !e.caseId &&
    stages.get(e.parent) !== e.stage && !/\bchain-/i.test(e.title));
  $('journey').hidden = !events.length;
  $('milestones').replaceChildren();
  if (!events.length) return;
  $('journeyCount').textContent = events.length + ' 个关键事件 · 北京时间';
  $('toSessions').hidden = !sessions.size;
  const oneDay = time(events[0].at).split(' ')[0] === time(events.at(-1).at).split(' ')[0];
  for (const e of events) {
    const item = el('li');
    const row = button('',() => showEvents('',e.id),'milestone');
    const stamp = el('time','',oneDay ? clockTime(e.at) : time(e.at));
    stamp.dateTime = e.at;
    row.append(group('when',stamp,chip(e.stage,e.stage === '反馈' ? 'review' : e.stage === '实验轮次' ? 'ok' : '')),
      group('milestoneBody',el('b','',e.title),el('span','prose',e.detail)));
    item.append(row);
    $('milestones').append(item);
  }
}
function resetEvents() {
  $('agent').value = $('stage').value = $('status').value = $('eventAxis').value = $('eventSearch').value = '';
}
function focusEvents() {
  $('eventAxis').focus({preventScroll:true});
  $('eventCount').closest('.heading').scrollIntoView();
}
function showEvents(axis = '',target = '',caseId = '') {
  resetEvents();
  $('eventAxis').value = axis;
  $('eventSearch').value = caseId;
  switchPage('trace');
  if (!target && (axis || caseId)) focusEvents();
  if (target) {
    const nodes = Array.from($('events').children);
    const node = nodes.find(n => n.dataset.id === target);
    if (node) {
      node.open = true;
      const replies = nodes.filter(n => n.dataset.feedbackParent === target);
      for (const child of replies) child.open = true;
      node.querySelector('summary').focus({preventScroll:true});
      node.scrollIntoView({block:replies.length ? 'start' : 'center'});
    }
  }
}
function renderEvents() {
  const query = $('eventSearch').value.trim().toLowerCase();
  selectSession($('agent').value);
  const cases = new Map(report.cases.map(c => [c.id,c]));
  const byId = query && report.cases.some(c => c.id.toLowerCase() === query);
  const all = new Map(report.events.map(e => [e.id,e]));
  const rows = report.events.filter(e => {
    const axis = e.axis || cases.get(e.caseId)?.axis;
    return (!$('eventAxis').value || axis === $('eventAxis').value) &&
      ['agent','stage','status'].every(k => !$(k).value || $(k).value === e[k]) &&
      (byId ? e.caseId?.toLowerCase() === query : [e.title,e.detail,e.caseId,e.id,cases.get(e.caseId)?.question].join(' ').toLowerCase().includes(query));
  });
  $('eventCount').textContent = rows.length + ' 条事件 · 北京时间';
  const list = $('events');
  list.replaceChildren();
  for (const e of rows) {
    const c = cases.get(e.caseId);
    const a = axes.get(e.axis || c?.axis);
    const node = el('details','event');
    node.dataset.id = e.id;
    const summary = el('summary');
    const isFeedback = e.stage === '反馈' && c;
    const title = isFeedback ? '原问题 · ' + questionLabel(c) : e.title;
    summary.append(group('eventTime',el('time','',time(e.at)),e.ms ? el('small','',ms(e.ms)) : ''),
      group('eventBody',el('small','',[e.agent,stageNames.get(e.stage) || e.stage,a?.name,e.caseId].filter(Boolean).join('　')),el('b','prose',title)),
      chip(statusNames[e.status],e.status));
    const links = group('row');
    const parent = all.get(e.parent);
    if (parent) links.append(button('上级事件 · ' + parent.title,() => showEvents('',parent.id)));
    if (a) links.append(button('查看' + a.name + '轨迹',() => showEvents(a.id)));
    if (c) links.append(button('同题对照 →',() => showCases('','',c)));
    else if (a) links.append(button('该能力的案例 →',() => { setSplit(''); showCases(a.id); }));
    const body = group('eventDetail');
    if (isFeedback) {
      if (e.parent) node.dataset.feedbackParent = e.parent;
      const result = c.after;
      const output = result.error || result.output || (c.axis === 'care' && result.actual.decision === 'silent' ? '未发起额外问候' : '无输出');
      body.append(pairs([['当时反馈',e.detail]]),
        group('row',el('b','','本轮结果'),verdict(result),el('span','',decision(c.axis,result.actual))),
        el('p','prose',output));
    } else {
      body.append(el('p','prose',e.detail));
    }
    if (!$('journey').hidden && milestoneStages.has(e.stage) && !e.caseId && parent?.stage !== e.stage) {
      links.append(button('返回学习过程 ↑',goTop));
    }
    node.append(summary,body);
    body.append(links);
    list.append(node);
  }
  if (!rows.length) list.append(empty('没有匹配的事件'));
}
const hasExpected = c => c.expect && Object.keys(c.expect).length;
function updateProbeExport() {
  const count = probes.filter(hasExpected).length;
  $('exportProbes').hidden = $('pending').hidden = !probes.length;
  $('exportProbes').disabled = !count;
  $('exportProbes').textContent = '导出试问 ' + count;
  $('pending').textContent = '试问 ' + probes.length + ' 题，' + count + ' 题可导出。' +
    (count < probes.length ? '未填预期的题不计分、不导出，可复制试改补充预期。' : '') +
    '重跑、刷新或切换报告前请先导出试问。';
}
function exportProbes() {
  const dataset = {};
  for (const {axis,id,question,history,context,expect} of probes.filter(hasExpected)) {
    (dataset[axis] ||= []).push({id,question,history,context,expect});
  }
  download('试问题集-' + report.runId,dataset);
}
function refreshRoles() {
  const turns = $('history').children;
  $('roleHint').hidden = !turns.length;
  Array.from(turns).forEach((row,i) => {
    const role = i % 2 ? '癸癸' : '用户';
    row.children[0].textContent = role;
    row.children[1].setAttribute('aria-label',role + '的历史对话');
  });
}
function addTurn(line = '') {
  const t = el('textarea');
  t.rows = 2;
  t.value = line;
  t.required = true;
  const row = group('turn',el('span'),t,button('移除',() => {
    row.remove();
    refreshRoles();
  }));
  $('history').append(row);
  refreshRoles();
  if (!line) t.focus();
}
function setFields(expect = {}) {
  const axis = $('probeAxis').value;
  $('question').required = axis !== 'care';
  $('question').placeholder = axis === 'care' ? '留空表示打开首页，尚未发话' : '';
  $('hint').textContent = hints[axis] || '可留空或从现有题复制。';
  $('expected').replaceChildren();
  for (const [key,values] of Object.entries(fields[axis])) {
    const select = el('select');
    choices(select,'不指定' + fieldNames[key],Object.entries(values));
    select.name = key;
    select.setAttribute('aria-label','预期' + fieldNames[key]);
    if (expect?.[key]) select.value = expect[key];
    $('expected').append(select);
  }
}
function clearProbeError() {
  $('probeError').hidden = true;
  $('probeError').textContent = '';
}
function openProbe(c) {
  $('probeAxis').value = c?.axis || $('axis').value || report.axes[0].id;
  $('question').value = c?.question || '';
  $('history').replaceChildren();
  $('roleHint').hidden = true;
  for (const line of c?.history || []) addTurn(line);
  $('context').value = JSON.stringify(c?.context || {},null,2);
  clearProbeError();
  setFields(c?.expect);
  $('probe').showModal();
  $('question').focus();
}
async function probe(event) {
  event.preventDefault();
  const payload = {axis:$('probeAxis').value,question:$('question').value,
    history:Array.from($('history').querySelectorAll('textarea'),t => t.value)};
  const expect = Object.fromEntries(Array.from($('expected').children).filter(s => s.value).map(s => [s.name,s.value]));
  const error = $('probeError');
  clearProbeError();
  try {
    if (payload.axis !== 'care' && !payload.question.trim()) throw new Error('请填写本轮问题。');
    payload.context = JSON.parse($('context').value.trim() || '{}');
    if (!isMap(payload.context)) throw new Error('补充信息应为 JSON 对象。');
    if (Object.keys(expect).length) {
      if (Object.keys(expect).length !== $('expected').childElementCount) throw new Error('请同时选择对象和话题，或将两项都留空。');
      payload.expect = expect;
    }
    $('submit').disabled = true;
    $('submit').textContent = '正在试问…';
    $('probe').querySelector('.close').disabled = true;
    $('editor').inert = true;
    const c = await request('api/learning/probe',payload);
    if (!validCase(c,axes) || c.split !== 'probe') throw new Error('试问返回的案例格式有误。');
    if (report.cases.some(item => item.id === c.id)) throw new Error('试问题号与报告中的案例重复。');
    probes = probes.filter(item => item.id !== c.id);
    probes.push(c);
    updateProbeExport();
    $('probe').close();
    setSplit('probe');
    showCases('','',c);
  } catch (err) {
    error.textContent = err instanceof SyntaxError ? '请检查 JSON 格式。' : err.message;
    error.hidden = false;
    error.scrollIntoView({block:'nearest'});
  } finally {
    $('submit').disabled = false;
    $('submit').textContent = '运行同题对照';
    $('probe').querySelector('.close').disabled = false;
    $('editor').inert = false;
  }
}

function init() {
  main = document.querySelector('main');
  window.addEventListener('hashchange',openLink);
  $('answerInfo').onclick = () => $('info').showModal();
  $('top').onclick = goTop;
  for (const id of ['overview','compare','answers','trace']) $(id).onclick = () => switchPage(id);
  for (const id of ['axis','outcome','search']) $(id).oninput = () => { selected = ''; renderList(); };
  for (const id of ['agent','stage','eventAxis','status','eventSearch']) $(id).oninput = renderEvents;
  for (const b of document.querySelectorAll('.close')) b.onclick = () => b.closest('dialog').close();
  $('about').onclick = () => $('info').showModal();
  $('holdoutScore').onclick = () => chooseSplit('holdout');
  $('samples').onclick = () => showCases('','sample');
  $('allEvents').onclick = () => showEvents();
  $('toSessions').onclick = () => {
    $('sessions').open = true;
    $('sessions').querySelector('summary').focus({preventScroll:true});
    $('sessions').scrollIntoView();
  };
  $('toEvents').onclick = () => {
    resetEvents();
    renderEvents();
    focusEvents();
  };
  $('ability').onchange = renderChart;
  for (const id of ['common','observed','replay']) $(id).onclick = () => { curveMode = id; renderChart(); };
  $('clear').onclick = () => { resetCases(); renderList(); };
  $('reset').onclick = () => { resetEvents(); renderEvents(); };
  $('exportProbes').onclick = exportProbes;
  $('try').onclick = () => openProbe();
  $('probeAxis').onchange = () => setFields();
  $('addTurn').onclick = () => addTurn();
  $('editor').oninput = clearProbeError;
  $('editor').onsubmit = probe;
  $('probe').oncancel = e => { if ($('submit').disabled) e.preventDefault(); };
  $('import').onclick = () => $('file').click();
  $('file').onchange = () => {
    const file = $('file').files[0];
    if (file) loadReport(file,'正在读取本地报告…');
    $('file').value = '';
  };
  $('download').onclick = () => download('学习报告-' + report.runId,report);
  $('export').onclick = () => download('实验反馈-' + report.runId,{schema:1,runId:report.runId,candidate:report.candidate,items:feedbackItems()});
  $('rerun').onclick = () => loadReport('run','正在重跑全部公开题，约需 1–20 秒…');
  $('restore').onclick = () => loadReport('get','正在读取实验报告…');
  $('back').hidden = standalone || ['127.0.0.1','localhost','[::1]'].includes(location.hostname);
  if (standalone && !window.LEARNING_REPORT) notify('本地快照 · 请导入学习实验室导出的报告 JSON。');
  else loadReport(standalone ? 'snapshot' : 'get','正在读取实验报告…');
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',init);
else init();
