'use strict';

window.MaterialReview = (() => {
  const base = '/guiguillm/api/materials';
  const pageSize = 30;
  let request, expired, userEpoch = 0, listVersion = 0, previewVersion = 0, commentVersion = 0;
  let active = false, loaded = false, loading = false, query = '', cursors = [null], next = null, total = 0;
  let works = [], totals = null, kind = '', coverage = '', showPinned = false;
  let detailVersion = 0, selectedId = '', lastCatalogId = '', detail = null;
  let busyRatings = new Set(), jobs = [], transfer = null, uploading = false;
  let previewRow = null, previewOffsets = [0], commentRow = null, commentCursor = null, savingComment = false;
  let commentKey = null, drafts = new Map(), previewMedia = null;
  const g = id => document.getElementById(id);
  const node = (tag, cls, text) => {
    const item = document.createElement(tag);
    if (cls) item.className = cls;
    if (text !== undefined) item.textContent = String(text);
    return item;
  };
  const button = (text, cls, fn) => {
    const b = node('button',cls,text); b.type = 'button'; b.addEventListener('click',fn); return b;
  };
  const itemPath = (row, suffix = '') => '/materials/' + encodeURIComponent(row.id) + suffix;
  const itemUrl = (row, suffix) => base + '/' + encodeURIComponent(row.id) + suffix;
  const dateFormat = new Intl.DateTimeFormat('zh-CN', {year:'numeric',month:'2-digit',day:'2-digit'});
  const timeFormat = new Intl.DateTimeFormat('zh-CN', {year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});
  const numberFormat = new Intl.NumberFormat('zh-CN');
  const pretty = x => numberFormat.format(Number(x) || 0);
  function date(raw, time = false) {
    if (!raw) return '—';
    const parsed = new Date(raw);
    return isNaN(parsed.getTime()) ? String(raw) : (time ? timeFormat : dateFormat).format(parsed);
  }
  function bytes(value) {
    if (!Number.isFinite(Number(value))) return '';
    const n = Number(value);
    if (n < 1024) return n + ' B';
    if (n < 1024**2) return (n/1024).toFixed(1) + ' KiB';
    if (n < 1024**3) return (n/1024**2).toFixed(1) + ' MiB';
    return (n/1024**3).toFixed(2) + ' GiB';
  }
  function status(msg = '', error = false) {
    const b = g('mat-status'); b.textContent = msg; b.dataset.kind = error ? 'error' : 'info'; b.hidden = !msg;
  }
  function feedback(msg = '', error = false) {
    const b = g('mat-comment-status'); b.textContent = msg; b.dataset.kind = error ? 'error' : 'info';
  }
  function errorText(e) { return e?.message || '操作失败，请重试。'; }
  function setPaging() {
    g('mat-prev').disabled = loading || cursors.length < 2;
    g('mat-next').disabled = loading || !next;
    g('mat-table-wrap').setAttribute('aria-busy', String(loading));
  }
  async function fetchList({scroll = true} = {}) {
    const ver = ++listVersion;
    const params = new URLSearchParams({limit:String(pageSize)});
    if (query) params.set('q',query);
    if (kind) params.set('kind',kind);
    if (coverage) params.set('coverage',coverage);
    const cursor = cursors.at(-1);
    if (cursor) params.set('cursor',cursor);
    loading = true; setPaging();
    try {
      const data = await request('/materials/works?' + params);
      if (ver !== listVersion) return;
      works = data.works; totals = data.totals; total = data.total; next = data.next_cursor;
      loaded = true; renderList();
      if (scroll) g('mat-table-wrap').scrollTop = 0;
    } catch(e) {
      if(ver !== listVersion) return;
      loaded = false; works=[]; next=null; total=0; renderList();
      g('mat-empty').replaceChildren(node('p','',errorText(e)),button('重新加载','link',()=>fetchList())); g('mat-empty').hidden=false;
      g('mat-total').textContent=''; g('mat-range').textContent='';
    } finally { if(ver === listVersion){loading = false; setPaging();} }
  }
  const kinds = {book:'书籍',article:'文章',other:'其他资料',unassigned:'未归并'};
  function rangeLabel(value, type) {
    if (value === 'full') return {book:'有整本',article:'有全文'}[type] || '完整收录';
    if (value === 'partial') return type==='article' ? '仅有节录' : '部分收录';
    return '完整性待核';
  }
  function rangeChip(value, type) {
    const chip = node('span','mat-range-chip',rangeLabel(value,type));
    chip.dataset.coverage = value;
    return chip;
  }
  function reviewStatus(count) {
    const badge = node('span','mat-review-status',count ? '有评注 · '+pretty(count) : '未评注');
    badge.dataset.reviewed=String(count>0);
    return badge;
  }
  function workCounts(work) {
    return work.kind==='unassigned' ? '1 份资料' :
      pretty(work.edition_count)+' 个版本 · '+pretty(work.material_count)+' 份资料';
  }
  function renderList() {
    const body = g('mat-works');
    body.replaceChildren(...works.map(work=>{
      const tr = node('tr');
      const title = button(work.title,'mat-work-link',()=>openFromCatalog(work));
      title.dataset.work = work.id;
      tr.append(cell('作品名称',title),cell('类型',node('span','mat-work-kind',kinds[work.kind])),
        cell('收录范围',rangeChip(work.coverage,work.kind)),cell('版本与资料',node('span','mat-work-count',workCounts(work))),
        cell('评注状态',reviewStatus(work.comment_count)));
      return tr;
    }));
    if (totals) {
      const text=[pretty(totals.book)+' 部书',pretty(totals.article)+' 篇文章',pretty(totals.other)+' 项其他资料'];
      if(totals.unassigned)text.push(pretty(totals.unassigned)+' 份未归并');
      g('mat-total').textContent=text.join(' · ')+'，共 '+pretty(totals.materials)+' 份资料';
    }
    const offset = (cursors.length - 1)*pageSize;
    g('mat-range').textContent = works.length ? '第 ' + pretty(offset + 1) + '–' + pretty(offset + works.length) + ' 项，共 ' + pretty(total) + ' 项' : '';
    g('mat-empty').hidden = works.length > 0;
    g('mat-empty').textContent = query || kind || coverage ? '没有符合条件的资料。' : '暂无资料。';
    updateFilters();setPaging();
  }
  function updateFilters() {
    for(const b of g('mat-kinds').querySelectorAll('[data-kind]')){
      b.setAttribute('aria-pressed',String(b.dataset.kind===kind));
    }
    g('mat-coverage').value=coverage;
  }
  function atWork(id, fromCatalog = false) {
    const url = new URL(location.href);
    const hash = new URLSearchParams(url.hash.slice(1));
    hash.set('page','materials');
    if(id) hash.set('work',id); else hash.delete('work');
    url.hash=hash.toString();
    if(fromCatalog) history.pushState({materialWork:id},'',url);
    else history.replaceState(null,'',url);
  }
  function openFromCatalog(work) {
    lastCatalogId=work.id;
    atWork(work.id,true);
    showDetail(work.id,work.title);
  }
  function showCatalog(restoreFocus=false) {
    detailVersion++;selectedId='';detail=null;
    g('mat-detail').hidden=true;g('mat-catalog').hidden=false;g('mat-search-form').hidden=false;
    g('mat-editions').replaceChildren();g('mat-work-note').textContent='';
    if(showPinned){
      showPinned=false;
      requestAnimationFrame(()=>{ g('mat-table-wrap').scrollTop=0; });
    }
    if(restoreFocus && active){
      const backTo=Array.from(g('mat-works').querySelectorAll('[data-work]')).find(b=>b.dataset.work===lastCatalogId);
      (backTo || g('mat-query')).focus({preventScroll:true});
    }
  }
  async function showDetail(id, title='') {
    const ver=++detailVersion;
    selectedId=id;detail=null;
    g('mat-catalog').hidden=true;g('mat-detail').hidden=false;g('mat-search-form').hidden=true;
    g('mat-work-title').textContent=title || '载入作品…';g('mat-work-title').focus({preventScroll:true});
    g('mat-work-range').replaceChildren();g('mat-work-note').textContent='';
    const container=g('mat-editions');container.replaceChildren(node('p','empty','正在载入资料…'));
    container.setAttribute('aria-busy','true');container.scrollTop=0;
    try {
      const data=await request('/materials/works/'+encodeURIComponent(id));
      if(ver!==detailVersion) return;
      detail=data;
      g('mat-work-title').textContent=data.title;
      g('mat-work-range').replaceChildren(node('span','mat-work-kind',kinds[data.kind]),rangeChip(data.coverage,data.kind));
      g('mat-work-note').textContent=data.note || '';
      renderEditions(data.editions);
    } catch(e) {
      if(ver!==detailVersion) return;
      g('mat-work-title').textContent=title || '作品详情';
      container.replaceChildren(node('p','error',errorText(e)),button('重新加载','link',()=>showDetail(id,title)));
    } finally { if(ver===detailVersion) container.setAttribute('aria-busy','false'); }
  }
  function renderEditions(editions) {
    const needle=query.toLocaleLowerCase();
    const matches=editions.map(ed=>Boolean(needle) && [ed.title,...ed.items.flatMap(i=>[i.label,i.note,i.material.name,i.material.relative_path])]
      .some(v=>String(v||'').toLocaleLowerCase().includes(needle)));
    g('mat-editions').replaceChildren(...editions.map((ed,index)=>{
      const group=node('details','mat-edition');
      group.open=matches[index] || (!matches.some(Boolean) && index===0);
      const summary=node('summary');
      summary.append(node('strong','',ed.title),node('span','mat-edition-count',pretty(ed.items.length)+' 项'),
        reviewStatus(ed.comment_count));
      const table=node('table','mat-table');table.setAttribute('aria-label',ed.title+'的原件与章节');
      const head=table.createTHead().insertRow();
      for(const label of ['名字与章节','日期','格式','来源','重要等级','评注状态','评注']){
        const th=node('th','',label);th.scope='col';head.append(th);
      }
      const body=table.createTBody();body.append(...ed.items.map(makeRow));
      group.append(summary,table);return group;
    }));
  }
  function cell(label, ...children) {
    const td = node('td'); td.dataset.label = label; td.append(...children); return td;
  }
  function scoreControl(row, title) {
    const group = node('div','mat-score'); group.setAttribute('role','group');
    group.setAttribute('aria-label','给「' + title + '」评定重要等级');
    const my = Number(row.my_rating) || 0;
    for (let i = 1; i <= 5; i++) {
      const b = button(i <= my ? '★' : '☆','',()=>saveRating(row,i,title));
      b.dataset.lit = String(i <= my); b.dataset.stars = i;
      b.setAttribute('aria-label', i + ' 星'); b.setAttribute('aria-pressed',String(i === my));
      b.title = '评为 ' + i + ' 星'; b.disabled=busyRatings.has(row.id); group.append(b);
    }
    return group;
  }
  function makeRow(item) {
    const row=item.material;
    const tr = node('tr'); tr.dataset.id = row.id;
    const label=item.label || row.name;
    const title=detail.title===label ? label : detail.title+' · '+label;
    const name = button(label,'mat-name',()=>openPreview(row,title));
    name.title = '预览 ' + title;
    const dt = node('time','mat-date',date(row.date)); dt.title = date(row.date,true);
    if(row.date) dt.dateTime=String(row.date);
    const origin = [document.createTextNode(row.source ? row.source.username : '/')];
    if(row.source) origin.push(node('time','mat-secondary',date(row.source.date,true)));
    const avg = row.rating_count ? '均分 ' + Number(row.rating_average).toFixed(1) + ' · ' + pretty(row.rating_count) + ' 人' : '尚无评分';
    const discussion = button(row.comment_count ? '查看 ' + pretty(row.comment_count) + ' 条评注' : '写评注','mat-comment-open',()=>openComments(row,title));
    const comments = [discussion];
    const latest = row.latest_comment?.content;
    if (latest) {
      const snippet = node('span','mat-secondary mat-ellip',latest); snippet.title = latest; comments.push(snippet);
    }
    const description=[name,rangeChip(item.coverage)];
    if(item.note) description.push(node('span','mat-scope-note',item.note));
    tr.append(cell('名字与章节',...description),cell('日期',dt),cell('格式',node('span','mat-format',row.format || '—')),
      cell('来源',...origin),cell('重要等级',scoreControl(row,title),node('span','mat-secondary',avg)),
      cell('评注状态',reviewStatus(row.comment_count)),cell('评注',...comments));
    return tr;
  }
  function replaceRow(row, focusStars) {
    if(!detail) return;
    const entries = detail.editions.flatMap(ed=>ed.items).filter(item=>item.material.id===row.id);
    const rendered = Array.from(g('mat-editions').querySelectorAll('tr[data-id]')).filter(tr=>tr.dataset.id===String(row.id));
    entries.forEach((item,index)=>{
      item.material=row;
      const tr=rendered[index];
      if(!tr) return;
      const visible=Boolean(tr.offsetHeight);
      const replacement=makeRow(item);tr.replaceWith(replacement);
      if(focusStars && visible) replacement.querySelector('[data-stars="'+focusStars+'"]')?.focus({preventScroll:true});
    });
  }
  async function saveRating(row, stars, title) {
    if(busyRatings.has(row.id)) return;
    const epoch=userEpoch; busyRatings.add(row.id);
    replaceRow(row); status('');
    try {
      const data=await request(itemPath(row,'/rating'),'PUT',{stars});
      if(epoch!==userEpoch) return;
      busyRatings.delete(row.id);
      if(data.id && String(data.id)===String(row.id)) replaceRow({...row,...data},stars);
      else replaceRow(await request(itemPath(row)),stars);
      status('已为「' + title + '」保存 ' + stars + ' 星。');
    } catch(e) {
      if(epoch!==userEpoch) return;
      busyRatings.delete(row.id); replaceRow(row,stars); status(errorText(e),true);
    }
  }
  function closeMedia() {
    if(previewMedia){
      if(previewMedia.tagName==='AUDIO'||previewMedia.tagName==='VIDEO') previewMedia.pause();
      previewMedia.removeAttribute('src'); previewMedia.remove(); previewMedia=null;
    }
  }
  function contentUrl(raw,row) {
    if(!raw) return null;
    try {
      const url = new URL(raw,location.origin);
      const q=Array.from(url.searchParams);
      const pageOK=q.length===0 || (q.length===1 && q[0][0]==='page' && /^[1-9]\d{0,7}$/.test(q[0][1]));
      if(url.origin!==location.origin || url.username || url.password || url.pathname!==itemUrl(row,'/content') || url.hash || !pageOK) return null;
      return url.pathname+url.search;
    } catch { return null; }
  }
  function openPreview(row,title) {
    previewRow=row; previewOffsets=[0];
    g('mat-preview-title').textContent=title; g('mat-preview-path').textContent='档案路径　'+row.relative_path;
    g('mat-download').href=itemUrl(row,'/download');
    g('mat-preview-info').textContent=[row.format,bytes(row.size)].filter(Boolean).join(' · ');
    if(!g('mat-preview').open) g('mat-preview').showModal();
    loadPreview(1,0);
  }
  async function loadPreview(page,offset) {
    if(!previewRow) return;
    const row=previewRow; const ver=++previewVersion; const area=g('mat-preview-body');
    closeMedia(); area.replaceChildren(node('p','muted','正在载入预览…'));
    const params=new URLSearchParams();
    if(page>1) params.set('page',String(page));
    if(offset) params.set('offset',String(offset));
    try {
      const preview=await request(itemPath(row,'/preview')+(params.size?'?'+params:''));
      if(ver!==previewVersion || !g('mat-preview').open) return;
      area.replaceChildren();
      if(preview.kind==='text') {
        area.append(node('pre','',preview.text || '（这段内容为空）'));
      } else {
        const src=contentUrl(preview.url,row);
        if (src && ['image','video','audio'].includes(preview.kind)) {
          const tag={image:'img',video:'video',audio:'audio'}[preview.kind];
          const media=node(tag); previewMedia=media;
          if(tag==='img') media.alt=g('mat-preview-title').textContent;
          if(tag==='video'||tag==='audio'){media.controls=true;media.preload='metadata';}
          media.addEventListener('error',()=>{
            if(ver===previewVersion) area.replaceChildren(node('p','muted','此文件未能在浏览器中显示，可下载原文件查看。'));
          });
          media.src=src; area.append(media);
        } else area.append(node('p','muted',preview.message || '此格式暂不支持在线预览，可下载原文件查看。'));
      }
      if(preview.message && preview.kind!=='unavailable') area.append(node('p','muted',preview.message));
      const here=Number(preview.page) || page;
      const pages=Number(preview.pages);
      const more=preview.next_offset!=null && Number.isSafeInteger(preview.next_offset) && preview.next_offset>offset;
      if(pages>1 || previewOffsets.length>1 || more){
        const bar=node('div','mat-preview-pages'); const isPaged=pages>1;
        const prev=button(isPaged?'上一页':'上一段','secondary',()=>{
          if(isPaged) loadPreview(here-1,0);
          else {previewOffsets.pop();loadPreview(1,previewOffsets.at(-1));}
        });
        prev.disabled=isPaged?here<=1:previewOffsets.length<=1;
        const forward=button(isPaged?'下一页':'下一段','secondary',()=>{
          if(isPaged) loadPreview(here+1,0);
          else {previewOffsets.push(preview.next_offset);loadPreview(1,preview.next_offset);}
        });
        forward.disabled=isPaged?here>=pages:!more;
        bar.append(prev,node('span','muted',isPaged?(here+' / '+pages):('第 '+previewOffsets.length+' 段')),forward); area.append(bar);
      }
      area.scrollTop=0;
    } catch(e) {
      if(ver!==previewVersion) return;
      area.replaceChildren(node('p','error',errorText(e)),button('重新加载','link',()=>loadPreview(page,offset)));
    }
  }
  function commentLine(item) {
    const article=node('article','mat-detail-comment'); const by=node('div','mat-comment-by');
    const stamp=node('time','',date(item.created_at,true)); stamp.dateTime=item.created_at || '';
    by.append(node('strong','',item.username || '测试者'),stamp);
    article.append(by,node('p','',item.content)); return article;
  }
  function openComments(row,title) {
    commentRow=row; commentCursor=null; savingComment=false; commentKey=null;
    g('mat-comment-file').textContent=title; g('mat-comment-path').textContent='档案路径　'+row.relative_path;
    g('mat-comment-body').value=drafts.get(row.id) || '';
    g('mat-comment-body').disabled=false; g('mat-add-comment').disabled=!g('mat-comment-body').value.trim(); feedback();
    if(!g('mat-comments').open) g('mat-comments').showModal();
    loadComments();
  }
  async function loadComments(append=false) {
    if(!commentRow) return;
    const row=commentRow; const ver=++commentVersion;
    const params=new URLSearchParams({limit:'20'});
    if(append && commentCursor) params.set('cursor',commentCursor);
    if(!append) {commentCursor=null;g('mat-comment-list').replaceChildren();g('mat-comment-count').textContent='正在载入评注…';}
    g('mat-more-comments').disabled=true;
    try {
      const data=await request(itemPath(row,'/comments')+'?'+params);
      if(ver!==commentVersion || !g('mat-comments').open) return;
      const list=g('mat-comment-list');
      if(!append) list.replaceChildren();
      for(const item of data.comments || []) list.append(commentLine(item));
      g('mat-comment-count').textContent=data.total?'共 '+pretty(data.total)+' 条评注':'还没有评注。';
      commentCursor=data.next_cursor || null;
      g('mat-more-comments').hidden=!commentCursor; g('mat-more-comments').disabled=false;
      if(!append) g('mat-comment-scroll').scrollTop=0;
    } catch(e) {
      if(ver!==commentVersion) return;
      g('mat-comment-count').textContent=errorText(e);
      g('mat-more-comments').hidden=true;
      const retry=button('重新载入评注','link',()=>{retry.remove();loadComments(append);});
      g('mat-comment-list').append(retry);
    }
  }
  async function saveComment() {
    if(savingComment || !commentRow) return;
    const row=commentRow; const text=g('mat-comment-body').value.trim();
    const workId=selectedId;
    if(!text) return;
    const epoch=userEpoch;
    if(!commentKey || commentKey.text!==text) commentKey={text,id:crypto.randomUUID()};
    const attempt=commentKey;
    savingComment=true;g('mat-add-comment').disabled=true;g('mat-comment-body').disabled=true;feedback('正在保存…');
    try {
      await request(itemPath(row,'/comments'),'POST',{content:text,client_id:attempt.id});
      if(epoch!==userEpoch) return;
      drafts.delete(row.id);
      if(commentRow?.id===row.id) {
        commentKey=null; g('mat-comment-body').value=''; feedback('评注已保存。'); await loadComments();
      }
      if(epoch!==userEpoch) return;
      cursors=[null];showPinned=Boolean(selectedId);
      fetchList();
      if(workId && selectedId===workId) await showDetail(workId,detail?.title);
    } catch(e){ if(epoch===userEpoch && commentRow?.id===row.id) feedback(errorText(e),true); }
    finally {
      if(epoch===userEpoch && commentRow?.id===row.id){
        savingComment=false;g('mat-comment-body').disabled=false;g('mat-add-comment').disabled=!g('mat-comment-body').value.trim();
      }
    }
  }
  function showJobs() {
    g('mat-uploads').hidden=!jobs.length;
    const list=g('mat-upload-list'); list.replaceChildren();
    for(const job of jobs){
      const li=node('li','mat-upload-row');
      const filename=node('span','',job.name); filename.title=job.name;
      li.append(filename);
      if(job.state==='sending'){
        const bar=node('progress');bar.setAttribute('aria-label','上传进度');bar.max=job.size || 1;
        bar.value=job.sent || 0;li.append(bar);
      }
      const label=node('span','',job.message); if(job.state==='error') label.dataset.kind='error';li.append(label);
      if(job.state==='error' && job.file){
        li.append(button('重试','link',()=>{job.state='queued';job.message='等待上传';pumpJobs();}));
      }
      list.append(li);
    }
    const pending=jobs.some(j=>j.state==='sending'||j.state==='queued');
    g('mat-hide-uploads').disabled=pending;
    g('mat-hide-uploads').textContent='收起';
  }
  function sendFile(job) {
    return new Promise((resolve,reject)=>{
      const xhr=new XMLHttpRequest(); transfer=xhr;
      xhr.open('POST',base+'/upload');
      xhr.setRequestHeader('Accept','application/json');xhr.setRequestHeader('Content-Type','application/octet-stream');
      xhr.setRequestHeader('X-Filename',encodeURIComponent(job.name));
      xhr.setRequestHeader('X-Client-Id',job.id);
      xhr.upload.onprogress=event=>{
        job.sent=event.loaded;
        job.message=event.lengthComputable && event.loaded<event.total ? Math.round(event.loaded/event.total*100)+'%' : '服务器处理中…';
        showJobs();
      };
      xhr.onload=()=>{
        let body;
        try{body=JSON.parse(xhr.responseText);}catch{body={};}
        if(xhr.status===401){expired(); reject(new Error('登录已过期。'));return;}
        if(xhr.status>=200 && xhr.status<300){resolve(body);return;}
        const fallback=xhr.status===413?'文件超过服务器允许的大小。':'上传失败（'+xhr.status+'）。';
        reject(new Error(body.error?.message || fallback));
      };
      xhr.onerror=()=>reject(new Error('网络中断，可点击重试。'));
      xhr.onabort=()=>reject(new Error('上传已中断。'));
      xhr.send(job.file);
    });
  }
  async function pumpJobs() {
    if(uploading) return;
    const epoch=userEpoch;uploading=true;let changed=false;
    try{
      while(userEpoch===epoch){
        const job=jobs.find(x=>x.state==='queued'); if(!job) break;
        job.state='sending';job.sent=0;job.message='正在上传…';showJobs();
        try{
          await sendFile(job);
          if(epoch!==userEpoch) break;
          job.state='done';job.message='已上传';job.file=null;changed=true;
        }catch(e){
          if(epoch!==userEpoch) break;
          job.state='error';job.message=errorText(e);
        }finally{if(epoch===userEpoch) transfer=null;}
        showJobs();
      }
      if(changed && epoch===userEpoch) {
        query='';coverage='';kind='unassigned';cursors=[null];g('mat-query').value='';updateFilters();
        if(active) { atWork('');showCatalog();await fetchList(); }
        else loaded=false;
      }
    }finally{if(epoch===userEpoch){uploading=false;showJobs();}}
  }
  function setup({api,onExpired}) {
    request=api;expired=onExpired;
    g('mat-kinds').addEventListener('click',event=>{
      const tab=event.target.closest('button[data-kind]');if(!tab || tab.dataset.kind===kind) return;
      kind=tab.dataset.kind;cursors=[null];updateFilters();fetchList();
    });
    g('mat-coverage').addEventListener('change',()=>{
      coverage=g('mat-coverage').value;cursors=[null];fetchList();
    });
    g('mat-back').addEventListener('click',()=>{
      if(history.state?.materialWork===selectedId) history.back();
      else {atWork('');showCatalog(true);}
    });
    window.addEventListener('popstate',()=>{
      if(!active) return;
      const id=new URLSearchParams(location.hash.slice(1)).get('work');
      if(id && id!==selectedId)showDetail(id);
      if(!id)showCatalog(true);
    });
    g('mat-search-form').addEventListener('submit',event=>{
      event.preventDefault();query=g('mat-query').value.trim();cursors=[null];status();fetchList();
    });
    g('mat-query').addEventListener('search',()=>{
      if(!g('mat-query').value && query){query='';cursors=[null];fetchList();}
    });
    g('mat-prev').addEventListener('click',()=>{if(cursors.length>1 && !loading){cursors.pop();fetchList();}});
    g('mat-next').addEventListener('click',()=>{if(next && !loading){cursors.push(next);fetchList();}});
    g('mat-upload').addEventListener('click',()=>g('mat-files').click());
    g('mat-files').addEventListener('change',event=>{
      for(const file of event.target.files) jobs.push({id:crypto.randomUUID(),name:file.name,file,size:file.size,state:'queued',message:'等待上传'});
      event.target.value='';showJobs();pumpJobs();
    });
    g('mat-hide-uploads').addEventListener('click',()=>{g('mat-uploads').hidden=true;});
    for(const b of document.querySelectorAll('[data-mat-close]')) b.addEventListener('click',()=>g(b.dataset.matClose).close());
    g('mat-preview').addEventListener('close',()=>{
      if(g('mat-preview').open) return; // A later file may already have reopened this dialog.
      previewVersion++;previewRow=null;closeMedia();g('mat-preview-body').replaceChildren();g('mat-download').removeAttribute('href');
    });
    g('mat-comments').addEventListener('close',()=>{
      if(g('mat-comments').open) return;
      if(commentRow) {
        const txt=g('mat-comment-body').value;
        if(txt) drafts.set(commentRow.id,txt); else drafts.delete(commentRow.id);
      }
      commentVersion++;commentRow=null;g('mat-comment-list').replaceChildren();g('mat-comment-body').value='';
    });
    g('mat-comment-body').addEventListener('input',()=>{
      if(commentRow) drafts.set(commentRow.id,g('mat-comment-body').value);
      g('mat-add-comment').disabled=savingComment||!g('mat-comment-body').value.trim();
    });
    g('mat-comment-form').addEventListener('submit',event=>{event.preventDefault();saveComment();});
    g('mat-more-comments').addEventListener('click',()=>loadComments(true));
  }
  function enter() {
    active=true;
    const id=new URLSearchParams(location.hash.slice(1)).get('work');
    if(id && (!detail || id!==selectedId)) showDetail(id);
    else if(!id) showCatalog();
    if(!loaded && !loading)return fetchList();
  }
  function leave() {
    active=false;loaded=false;
    for(const id of ['mat-preview','mat-comments']) if(g(id).open)g(id).close();
  }
  function reset() {
    leave();userEpoch++;listVersion++;previewVersion++;commentVersion++;
    if(transfer)transfer.abort();
    transfer=null;uploading=false;loading=false;loaded=false;
    query='';kind='';coverage='';showPinned=false;cursors=[null];next=null;total=0;works=[];totals=null;lastCatalogId='';showCatalog();updateFilters();busyRatings.clear();jobs=[];drafts.clear();
    previewRow=null;commentRow=null;commentKey=null;savingComment=false;closeMedia();
    g('mat-query').value=g('mat-files').value=g('mat-comment-body').value='';
    for(const id of ['mat-total','mat-works','mat-work-title','mat-work-range','mat-comment-list','mat-preview-body','mat-upload-list'])g(id).replaceChildren();
    status();g('mat-uploads').hidden=true;
  }
  return {setup,enter,leave,reset};
})();
