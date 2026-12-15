// 论道与普通测试共用登录，草稿、会话、命盘和记录分别管理。
(() => {
  'use strict';
  const g = id => document.getElementById('dao-' + id);
  const titles = {basic:'基础论道', pair:'多人匹配论道'};
  const scenes = {general:'综合关系',partners:'伴侣相处',team:'团队协作'};
  const genders = {unknown:'性别未知', male:'男命', female:'女命'};
  const draft = new Map();
  let api, when, el, makeButton, cycle, choices, daoBirthEditor, voice;
  let viewer, scope='self', mode, session, turns=[], people=[], cursor=null, running=false;
  let epoch=0, poll, notice, via='text', voiceDraft='', fromBoard=null;
  const active = v => viewer && v===epoch;
  const shared = () => scope==='all' && viewer?.role==='admin';
  const readOnly = () => !!session && session.username!==viewer?.username;
  const path = () => (shared()?'/admin':'') + '/dao/sessions';
  const detailPath = id => path() + '/' + encodeURIComponent(id);
  const text = (id,s) => { g(id).textContent = s; };
  const button = (label,cls,fn) => makeButton(label,cls,fn);
  const showError = (err, quiet=false) => {
    if(!viewer) return;
    clearTimeout(notice); g('message').hidden=false;
    text('message', err?.message||String(err)); g('message').classList.toggle('good',quiet);
    notice=setTimeout(()=>{g('message').hidden=true;},quiet?3600:8000);
  };
  const remember = () => {
    if (session && !readOnly()) draft.set(session.id,{value:g('input').value,via,voiceDraft,at:g('at').value});
  };
  function leave() {
    remember(); epoch++; clearTimeout(poll); clearTimeout(notice);
    voice.cancel(); running=false; g('message').hidden=true; viewer=null;
    session=null; turns=[]; people=[];
  }
  function reset() {
    leave(); draft.clear(); scope='self'; fromBoard=null; cursor=null;
    for(const id of ['transcript','people','boards','latest','list','mini','room-title','readonly','message']) g(id).replaceChildren();
    for(const id of ['input','at','filter','title','new-name']) g(id).value='';
    g('export').removeAttribute('href'); voiceDraft=''; via='text';
  }
  function show(page, fields={}) {
    remember(); clearTimeout(poll); voice.cancel(); g('message').hidden=true;
    session=null; turns=[]; running=false; people=[];
    for(const id of ['home','setup','room']) g(id).hidden=page!==id;
    const hash=new URLSearchParams({page:'dao', ...fields});
    if(shared()) hash.set('view','all');
    history.replaceState(null,'',location.pathname+'#'+hash);
    g('desk').scrollTop=0; return ++epoch;
  }
  async function enter(user) {
    viewer=user;
    const params=new URLSearchParams(location.hash.slice(1));
    scope=user.role==='admin' && params.get('view')==='all'?'all':'self';
    const id=params.get('dao'), target=params.get('mode');
    if(id && /^[0-9a-f-]{36}$/i.test(id)) return open(id);
    if(['basic','pair'].includes(target)) return prepare(target);
    return home();
  }
  async function home(append=false) {
    if(!viewer) return;
    const v = append ? ++epoch : show('home');
    if(!append){
      cursor=null; g('list').replaceChildren(el('p','dao-empty','正在读取记录…'));
      g('scope').hidden=viewer.role!=='admin'; g('export-all').hidden=!shared();
      for(const b of g('scope').children) b.setAttribute('aria-pressed',String(b.dataset.dscope===scope));
      g('more').hidden=true; text('count','');
    }
    g('more').disabled=true;
    const query=new URLSearchParams({limit:'30'});
    if(g('filter').value) query.set('mode',g('filter').value);
    if(cursor) query.set('cursor',cursor);
    try {
      const data=await api(path()+'?'+query);
      if(!active(v)) return;
      if(!append) g('list').replaceChildren();
      text('count',String(data.total)); cursor=data.next_cursor;
      if(!data.total) {
        const blank=el('div','dao-empty');
        blank.append(el('strong','',g('filter').value?'暂无此类记录':'还没有论道记录'),
          el('p','','从上方选一种方式，下一次可以接着聊。'));
        g('list').append(blank);
      }
      for(const row of data.sessions) {
        const b=button('','dao-log-row',()=>open(row.id));
        const info=el('span','dao-log-name');
        info.append(el('strong','',row.title),el('small','',row.people.map(p=>p.pillars.join(' ')).join('　/　')));
        b.append(el('span','dao-kind '+row.mode,row.mode==='basic'?'单盘':'合盘'),info,
          el('span','dao-who',row.username),el('span','dao-meta',row.turn_count+' 轮'),
          el('time','',when(row.updated_at)),el('span','dao-go','›'));
        g('list').append(b);
      }
      g('more').hidden=!cursor;
    } catch(e) {
      if(!active(v))return;
      if(!append) g('list').replaceChildren(button('重新读取记录','link',()=>home()));
      showError(e);
    } finally {if(active(v))g('more').disabled=false;}
  }

  function prepare(type, prior=null) {
    scope='self'; const v=show('setup',{mode:type}); mode=type;
    const pair=mode==='pair';
    text('setup-heading',titles[type]);
    text('setup-lead',pair?'分开填两张盘，看彼此如何作用。':'选择四柱，或按出生信息排盘。时柱不详可以留空。');
    g('new').reset(); g('people').replaceChildren();
    g('scene-field').hidden=!pair; g('scene').value=prior?.scene||'general';
    g('create').disabled=false;
    for(let i=0;i<(pair?2:1);i++) {
      const side=pair?(i?'乙方':'甲方'):'本盘';
      const editor=personCard(side,v);
      people.push(editor); g('people').append(editor.node);
      const seed=prior?.people[i];
      if(seed) editor.set(seed,seed.birth?{birth:seed.birth}:null);
    }
  }
  function personCard(side,v) {
    const node=el('section','dao-person');
    const top=el('div','dao-row'), badges=el('div','dao-actions');
    const from=el('small','dao-origin','手填四柱');
    const title=el('h2','',side); badges.append(title,from);
    const actions=el('div','dao-actions');
    const name=el('input'); name.placeholder=side; name.maxLength=40; name.setAttribute('aria-label',side+'代号');
    const gender=el('select'); gender.setAttribute('aria-label',side+'性别');
    choices(gender,['unknown','male','female'],'unknown','',k=>genders[k]);
    const inputs=el('div','dao-fields');
    const n=el('label','','代号'); n.append(name);
    const sex=el('label','','排运性别'); sex.append(gender); inputs.append(n,sex);
    const row=el('div','dao-picks');
    const paste=el('input'); paste.placeholder='也可粘贴整组，如 丙戌 庚子 己亥 癸酉';
    paste.maxLength=72; paste.setAttribute('aria-label',side+'粘贴八字');
    let source=null, revision=0;
    const manual=()=>{source=null; revision++; from.textContent='手填四柱';};
    const picks=Array.from('年月日时',(label,i)=>{
      const t=el('label','',label+'柱'), select=el('select');
      select.setAttribute('aria-label',side+label+'柱');
      choices(select,cycle,'',i===3?'未知':'请选择'); t.append(select); row.append(t);
      select.addEventListener('change',()=>{manual();paste.value='';paste.setCustomValidity('');});
      return select;
    });
    function set(p,data=null) {
      manual(); source=data; paste.value=''; paste.setCustomValidity('');
      if(p.name) name.value=p.name;
      gender.value=p.gender||'unknown';
      picks.forEach((field,i)=>{field.value=p.pillars[i]||'';});
      from.textContent=data?.birth?'出生排盘':data?.profile?'个人档案':'手填四柱';
    }
    paste.addEventListener('input',()=>{
      const clean=paste.value.replace(/[\s，、,。/｜|年月日时時柱：:]+/g,'');
      const values=clean.match(/../g)||[];
      const ok=[6,8].includes(clean.length) && values.every(a=>cycle.includes(a));
      paste.setCustomValidity(!clean||ok?'':'请按年、月、日、时顺序填写三柱或四柱。');
      if(ok) {manual(); picks.forEach((p,j)=>{p.value=values[j]||'';});}
    });
    gender.addEventListener('change',()=>{
      if(source?.birth) source.birth.gender=gender.value==='unknown'?'':gender.value;
      else manual();
    });
    const mine=button('用我的盘','link',async()=>{
      const r=++revision; mine.disabled=true;
      try {
        const p=await api('/dao/chart','POST',{profile:true});
        if(active(v)&&r===revision)set(p,{profile:true});
      } catch(e){if(active(v))showError(e);}
      finally {mine.disabled=false;}
    });
    const birth=button('按生辰排盘','secondary',()=>{
      const seed=source?.birth||{gender:gender.value==='unknown'?'':gender.value};
      daoBirthEditor(seed,(birth,result)=>{if(active(v))set(result,{birth});});
    });
    actions.append(mine,birth); top.append(badges,actions); node.append(top,inputs,row,paste);
    return {node,set,read(){
      if(picks.slice(0,3).some(p=>!p.value)) {
        picks.find(p=>!p.value).focus();
        throw new Error('请先填好'+side+'的年、月、日柱。');
      }
      return {name:name.value.trim()||side,...(source||{gender:gender.value,pillars:picks.map(p=>p.value).filter(Boolean)})};
    }};
  }
  async function create(event) {
    event.preventDefault();
    if(g('create').disabled)return;
    const v=epoch;
    try {
      const body={mode,scene:g('scene').value,people:people.map(p=>p.read())};
      const title=g('title').value.trim();
      body.title=title||body.people.map((p,i)=>p.name+' · '+people[i].node.querySelectorAll('.dao-picks select')[2].value+'日').join(' 与 ');
      g('create').disabled=true;
      const data=await api('/dao/sessions','POST',body);
      if(active(v))renderRoom(data);
    }catch(e){if(active(v))showError(e);}
    finally{if(active(v))g('create').disabled=false;}
  }
  async function open(id) {
    const v=++epoch;
    try {
      const data=await api(detailPath(id));
      if(active(v))renderRoom(data);
    } catch(e) {if(active(v)){await home();showError(e);}}
  }
  const element = c => '甲乙寅卯'.includes(c)?'wood':'丙丁巳午'.includes(c)?'fire':'戊己辰戌丑未'.includes(c)?'earth':'庚辛申酉'.includes(c)?'metal':'water';
  function board(p,i) {
    const box=el('div','dao-board');
    const head=el('div','dao-row');
    const who=mode==='pair'?(i?'乙方':'甲方'):'本盘';
    head.append(el('strong','',(p.name===who?'':who+' · ')+p.name),el('small','',genders[p.gender]));
    const grid=el('div','dao-columns');
    Array.from('年月日时').forEach((letter,j)=>{
      const col=el('div',j===2?'is-day':'');
      col.append(el('small','',letter+'柱'));
      for(const ch of (p.pillars[j]||'──'))col.append(el('b',p.pillars[j]?element(ch):'na',ch));
      grid.append(col);
    });
    box.append(head,grid); return box;
  }
  function renderRoom(data) {
    const v=show('room',{dao:data.session.id});
    session=data.session; turns=data.turns; mode=session.mode; fromBoard=null;
    text('room-title',session.title); g('room-title').title=session.title;
    text('room-type',titles[mode]); text('scene-tag', mode==='pair'?scenes[session.scene]:'单人命盘');
    text('mini',session.people.map(p=>p.pillars.join(' ')).join(' / '));
    g('collapse').setAttribute('aria-expanded','false');
    g('export').href='/guiguillm/api'+detailPath(session.id)+'/export';
    g('boards').replaceChildren(...session.people.map(board));
    const readonly=readOnly();
    g('time').hidden=g('composer').hidden=g('rename').hidden=g('recast').hidden=readonly;
    g('readonly').hidden=!readonly;
    text('readonly',readonly?'正在查阅 '+session.username+' 的论道记录 · 只读':'');
    const saved=draft.get(session.id);
    g('input').value=saved?.value||''; g('at').value=saved?.at||'';
    via=saved?.via||'text'; voiceDraft=saved?.voiceDraft||'';
    updateTime(); resize(); renderLog(true); refreshIfRunning(v);
  }
  function updateTime() {
    text('at-note',g('at').value?'已固定此时间，后续提问沿用':'默认每轮按当前时间起流盘');
    g('now').disabled=!g('at').value;
  }
  function refreshIfRunning(v) {
    clearTimeout(poll);
    if(!active(v)||turns.at(-1)?.status!=='running')return;
    poll=setTimeout(async()=>{
      if(!active(v))return;
      try {
        const data=await api(detailPath(session.id));
        if(!active(v))return;
        const done=data.turns.at(-1)?.status!=='running';
        turns=data.turns;
        if(done)renderLog(true);else refreshIfRunning(v);
      }catch(e){if(active(v))showError(e);}
    },3500);
  }
  function resize(){
    const area=g('input');
    area.rows=Math.min(6,Math.max(2,area.value.split('\n').reduce((sum,line)=>sum+Math.max(1,Math.ceil(line.length/Math.max(15,area.clientWidth/16))),0)));
  }
  function controls(){
    const blocked=running||turns.at(-1)?.status==='running';
    const recording=voice.state!=='idle';
    g('send').disabled=blocked||recording||!g('input').value.trim();
    g('mic').disabled=['requesting','transcribing'].includes(voice.state);
    g('at').disabled=blocked; g('now').disabled=blocked||!g('at').value;
    g('recast').disabled=blocked;
    g('send').title=blocked?'正在整理上一轮回答':'发送，Shift + Enter 换行';
  }
  function voiceState(state,seconds){
    text('mic-label',({idle:'语音输入',requesting:'请允许录音',recording:'结束 · '+Math.floor(seconds)+'s',transcribing:'转写中…'})[state]);
    g('mic').classList.toggle('listening',state==='recording');
    g('mic').setAttribute('aria-pressed',String(state==='recording'));
    g('cancel').hidden=state==='idle';
    text('voice-info',state==='recording'?'最多 60 秒，录音不留存':'语音转文字后可校对');
    if(voice)controls();
  }
  function dictated(transcript) {
    if(!viewer||!session||readOnly())return;
    const area=g('input'), before=area.value;
    if(before.length+transcript.length>6000){showError('转写后超出 6000 字，请分开录制。');return;}
    const a=area.selectionStart, b=area.selectionEnd;
    area.setRangeText(transcript,a,b,'end');
    via=before?'mixed':'voice'; voiceDraft=area.value;
    resize(); controls(); area.focus(); remember();
    text('voice-info','已转写，发送前请核对干支');
  }
  function facts(display,owner) {
    const wrap=el('div','dao-evidence');
    const clock=display.clock;
    if(!clock)return wrap;
    const target=typeof display.target==='string'?display.target:'';
    wrap.append(el('strong','',target||('观测 · '+clock.at.slice(0,16).replace('T',' '))));
    if(!target)wrap.append(el('p','dao-flow',Object.values(clock.pillars).join('　')));
    display.charts.forEach(c=>{
      const title=(display.charts.length===1?'':c.name+' · ')+(c.seat?'日支本气 '+c.seat:'');
      wrap.append(el('strong','',title));
      const pair=[c.natal?'本命 '+(c.natal.join('、')||'无增补'):'时柱待补'];
      if(!target&&c.current)pair.push('此刻 '+(c.current.join('、')||'无增补'));
      if(!target)pair.push(c.luck?'大运 '+c.luck:'未排大运');
      wrap.append(el('p','',pair.join('　')));
      if(c.relations?.length)wrap.append(el('p','',c.relations.join('。')));
      const d=el('details','dao-stems');
      d.append(el('summary','','明干、藏干与出处'));
      for(const [star,positions] of Object.entries(c.stars||{}))d.append(el('p','',star+'　'+positions.join('、')));
      if(c.month_stages){
        const names=Object.entries(c.month_stages).map(([stem,state])=>stem+'见'+c.pillars[1][1]+state);
        d.append(el('strong','','月支十二宫'),el('p','',names.join('、')));
      }
      if(c.locator?.['书']){
        const loc=c.locator;
        const label=loc['与原文关系']==='explicit_pair'?'原文明列尊佐':'章节线索，取法由规则归纳';
        d.append(el('small','dao-locator','《'+loc['书']+'》 '+loc['章']+' · '+label+(loc['行']?' · 工作录文第 '+loc['行']+' 行':'')));
      }
      if(c.rule)d.append(el('small','',c.rule));
      wrap.append(d);
    });
    for(const dir of display.directions||[]){
      const range=dir.fit_range;
      wrap.append(el('strong','',dir.source+' → '+dir.receiver+' · '+dir.day_role));
      const desc=range?'时柱待定，'+display.samples+' 组范围 '+range.low.toFixed(3)+' 至 '+range.high.toFixed(3)
        +(range.signs.length>1?'，方向会变':''):dir.label;
      wrap.append(el('p','',range?desc:'本命 · '+desc));
      if(!target&&dir.at_label)wrap.append(el('p','','此刻 · '+dir.at_label));
    }
    if(display.directions?.length)wrap.append(el('small','','双向对照仅供讨论，数值为相对变化。'));
    if(!owner)wrap.append(el('small','',Object.values(display.versions||{}).join(' · ')));
    return wrap;
  }
  function showBoard(turn) {
    fromBoard=turn.id;
    const label=turns.findIndex(t=>t.id===turn.id)+1;
    g('latest').replaceChildren(el('h3','','第 '+label+' 轮依据'),facts(turn.display,true));
  }
  function renderLog(scroll) {
    const area=g('transcript');
    area.replaceChildren(); g('latest').replaceChildren();
    if(!turns.length) {
      const welcome=el('div','dao-welcome');
      welcome.append(el('div','dao-mark','癸'),el('h2','',mode==='pair'?'先从哪一方看起？':'从哪里起论？'),
        el('p','','说说你的判断，或选一个问题，让癸癸先谈。'));
      const suggestions = mode==='pair'?[
        '先从甲看乙，再从乙看甲，哪一处最不对称？',
        '哪些组合有合的条件，哪些还谈不上成化？',
        '把两张盘放到此刻的流盘里，彼此的作用变了吗？'
      ]:[
        '你先说说，这张盘取喜用的关键在哪一柱？',
        '从日支本气和藏干出发，哪些判断需要再核对？',
        '把本命和此刻的流年、流月、流日分开看。'
      ];
      if(!readOnly())for(const question of suggestions)welcome.append(button(question+'　↗','dao-question',()=>{
        g('input').value=question; via='text'; voiceDraft=''; g('input').focus();resize();controls();
      }));
      area.append(welcome);
    }
    turns.forEach((turn,i)=>{
      const box=el('article','dao-round');
      const head=el('div','dao-row dao-turn-head');
      head.append(el('span','','第 '+(i+1)+' 轮　'+when(turn.created_at)),el('span','',turn.input_mode==='voice'?'语音转写':turn.input_mode==='mixed'?'语音与文字':''));
      const user=el('div','dao-speech dao-human');
      user.append(el('strong','',session.username),el('p','',turn.user)); box.append(head,user);
      const answer=el('div','dao-speech dao-answer'); answer.append(el('strong','','癸癸'));
      if(turn.status==='completed') {
        answer.append(el('p','',turn.assistant));
        for(const row of turn.citations||[]) answer.append(el('small','dao-book','《'+row.book+'》　'+row.chapter));
        const actions=el('div','dao-actions dao-basis');
        if(turn.display?.clock){
          const d=el('details');
          const summary=el('summary','','查看本轮依据');
          const evidence=facts(turn.display,false);
          const note=turn.insights;
          if(note?.quote && ['纠正','补充条件','反例','经验'].includes(note.kind)){
            const excerpt=el('div','dao-evidence');
            excerpt.append(el('strong','',note.kind+' · 待复核'),el('p','','发言原文　'+note.quote));
            if(note.point)excerpt.append(el('p','','模型摘记　'+note.point));
            evidence.prepend(excerpt);
          }
          d.append(summary,evidence);
          d.addEventListener('toggle',()=>{if(d.open)showBoard(turn);}); actions.append(d);
        }
        if(turn.response_ms)actions.append(el('small','',(turn.response_ms/1000).toFixed(1)+' 秒'));
        answer.append(actions);
      } else if(turn.status==='running') answer.append(el('p','dao-wait','正在核对盘面与依据…'));
      else {
        answer.append(el('p','error','本轮没有完成，发言已保留。'));
        if(!readOnly()&&i===turns.length-1)answer.append(button('重新回答','secondary',()=>send(turn)));
      }
      box.append(answer); area.append(box);
    });
    const latest=turns.find(t=>t.id===fromBoard)||[...turns].reverse().find(t=>t.display?.clock);
    if(latest)showBoard(latest);
    controls();
    if(scroll)requestAnimationFrame(()=>{
      if(!session)return;
      const answer=area.lastElementChild?.querySelector('.dao-answer');
      area.scrollTop=area.scrollHeight;
      if(answer && answer.offsetHeight>area.clientHeight-15){
        area.scrollTop+=answer.getBoundingClientRect().top-area.getBoundingClientRect().top;
      }
    });
  }
  async function send(retry=null) {
    if(!session||readOnly()||running||turns.at(-1)?.status==='running'||voice.state!=='idle')return;
    const content=retry?retry.user:g('input').value.trim();
    if(!content)return;
    const v=epoch,id=session.id, before=turns, index=turns.length;
    const body=retry?{content,client_id:retry.client_id}:{content,client_id:crypto.randomUUID(),input_mode:via,timezone:'Asia/Shanghai'};
    if(!retry&&g('at').value) {
      if(!g('at').reportValidity())return;
      body.at=g('at').value+':00+08:00';
    }
    if(!retry) {
      g('input').value=''; via='text'; voiceDraft=''; resize(); remember();
      text('voice-info','语音转文字后可校对');
    }
    const item={user:content,client_id:body.client_id,status:'running',created_at:retry?.created_at||new Date().toISOString(),input_mode:retry?.input_mode||body.input_mode};
    turns=[...before.slice(0,retry?index-1:index),item];
    running=true; renderLog(true);
    try {
      const result=await api('/dao/sessions/'+id+'/turns','POST',body);
      if(!active(v))return;
      turns[turns.length-1]=result; fromBoard=null;
    } catch(e) {
      if(!active(v))return;
      turns=before;
      try {
        const latest=await api(detailPath(id));
        if(!active(v))return;
        turns=latest.turns;
      } catch { if(!active(v))return; }
      if(!turns.some(t=>t.client_id===body.client_id)&&!retry){
        g('input').value=content+(g('input').value?'\n'+g('input').value:'');
        via=body.input_mode; resize(); remember();
      }
      showError(e);
    } finally {
      if(active(v)){running=false;renderLog(true);refreshIfRunning(v);}
    }
  }
  function setup(deps) {
    ({api,when,el,makeButton,cycle,choices,daoBirthEditor}=deps);
    voice=window.DaoVoice({onState:voiceState,onText:dictated,onError:showError,onUnauthorized:deps.signedOut});
    for(const b of document.querySelectorAll('[data-dao-new]'))b.onclick=()=>prepare(b.dataset.daoNew);
    for(const b of document.querySelectorAll('.dao-back'))b.onclick=()=>home();
    for(const b of g('scope').children)b.onclick=()=>{scope=b.dataset.dscope;home();};
    // An expanded card can start just above the composer. Keep its title and
    // first lines visible, even when the card itself is taller than the pane.
    g('room').addEventListener('toggle',({target})=>{
      if(!target.open || target.tagName!=='DETAILS')return;
      const pane=target.closest('#dao-transcript, #dao-side');
      if(!pane)return;
      const view=pane.getBoundingClientRect(), card=target.getBoundingClientRect();
      if(card.bottom>view.bottom-10 || card.top<view.top)
        pane.scrollTop+=card.top-view.top-10;
    },true);
    g('filter').onchange=()=>home(); g('more').onclick=()=>home(true);
    g('example').onclick=()=>{
      const samples=[['丙戌 庚子 己亥 癸酉','male'],['甲子 癸酉 戊辰 戊午','female']];
      people.forEach((p,i)=>p.set({pillars:samples[i][0].split(' '),gender:samples[i][1]}));
    };
    g('new').onsubmit=create;
    g('collapse').onclick=()=>{
      const b=g('collapse'); b.setAttribute('aria-expanded',String(b.getAttribute('aria-expanded')!=='true'));
    };
    g('recast').onclick=()=>prepare(mode,session);
    g('now').onclick=()=>{g('at').value=''; updateTime();remember();};
    g('at').onchange=()=>{updateTime(); remember();};
    g('input').oninput=()=>{
      if(!g('input').value) {via='text';voiceDraft='';}
      else if(voiceDraft&&g('input').value!==voiceDraft)via='mixed';
      resize(); controls(); remember();
    };
    g('input').onkeydown=e=>{
      if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229&&
        (e.metaKey||e.ctrlKey||!window.matchMedia('(pointer:coarse)').matches)){
        e.preventDefault(); send();
      }
    };
    g('composer').onsubmit=e=>{e.preventDefault();send();};
    g('mic').onclick=()=>voice.state==='recording'?voice.stop():voice.start();
    g('cancel').onclick=()=>voice.cancel();
    g('rename').onclick=()=>{
      g('new-name').value=session.title;g('name-dialog').showModal();g('new-name').select();
    };
    g('name-form').onsubmit=async e=>{
      e.preventDefault(); const v=epoch;
      try{
        const data=await api('/dao/sessions/'+session.id+'/title','POST',{title:g('new-name').value.trim()});
        if(!active(v))return;
        session=data.session;text('room-title',session.title);g('room-title').title=session.title;g('name-dialog').close();
      }catch(err){g('name-dialog').close();if(active(v))showError(err);}
    };
  }
  window.DaoDesk={setup,enter,leave,reset,home};
})();
