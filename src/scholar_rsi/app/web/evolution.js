'use strict';
const lessonById=k=>byID(state.lessons,k);
const labels={DRAFT:'待确认',APPROVED:'已确认',ROLLED_BACK:'已撤回',REJECTED:'未采用'};
const fields={rule:'检查动作',scope:'适用范围',exception:'例外条件',test:'验证方法'};
const topicOptions=()=>[...new Set([...state.categories,...state.observations.map(o=>o.topic)])]
 .filter(t=>t!=='待归类').map(t=>[t,t]);
const traceLink=key=>link('trace:'+key,'版本与修改依据','History');
const canLearn=()=>cross()&&state.auto;
const reviewById=key=>byID(state.reviews,key);
const decisions=(key,event,options={})=>save('decision',{id:key,event,options:{edition:lessonById(key).change.edition,...options}});
const formatFields=(v,edit=false)=>Object.entries(fields).map(([k,t])=>edit?field(t,k,v[k],true):
 `<div><h4>${t}</h4><p class="prose">${esc(v[k])}</p></div>`).join('');
const validation=l=>{
 const v=l.validation;
 return !Object.values(v).some(Boolean)?'尚未在独立研究验证':
  '独立研究 · 命中 '+v['命中']+' · 误报 '+v['误报']+' · 遗漏 '+v['遗漏']
};
function lessons(){
 const observations=state.observations;
 const queue=state.lessons.filter(l=>l.change.pending&&!l.invalid).length;
 const entries=state.lessons.filter(l=>!tab||l.status===tab||(tab==='pending'&&l.change.pending&&!l.invalid));
 const options=[['','全部'],['DRAFT','待确认'],['APPROVED','已确认'],['pending','待修订 '+queue],['ROLLED_BACK','已撤回'],['REJECTED','未采用']];
 const groups=new Set(observations.flatMap(o=>o.ids.map(k=>reviewById(k).manuscript_id)));
 return head('跨论文经验','先核对修订经过，再决定哪些提醒值得带到下一篇。',
  primary('summarize','选取多篇材料','Layers',cross()?'':'disabled'))+
 `<div class="evolution-summary"><div class="spread"><strong>${ic('Sparkles')} 自动进化</strong>
 <div class="controls">${canLearn()?link('scan','重新扫描','RotateCcw'):''}
 ${btn('auto',!cross()?'随技能暂停':state.auto?'已开启':'已暂停',canLearn()?'CircleCheck':'Circle','chip '+(canLearn()?'on':''),cross()?'':'disabled')}</div></div>
 <p>${canLearn()?'在本机整理评审意见。同一项目或独立稿件区内，两项不同研究确认同一主题后生成候选。':'自动生成已暂停。仍可查看此前的经验和复盘材料。'}
 ${cross()?'':link('go:skills','打开技能库')}</p>
 <div class="spread"><span>${groups.size} 篇稿件 · ${observations.reduce((n,o)=>n+o.ids.length,0)} 条复盘线索</span>
 <div class="wrap">${groups.size?btn('localRecap','整篇复盘','History'):''}${link('topics','按主题复盘','ArrowRight')}</div></div></div>`+
 (state.recaps.length?section('单篇复盘笔记','',state.recaps.length)+
  list(state.recaps.map(r=>line('memo:'+r.id,r.title,(paper(r.paper)?.title||'历史稿件')+' · v'+r.version+' · '+r.count+' 条依据 · '+(r.card_count?r.card_count+' 项自查 · ':'')+r.saved.slice(0,10),'FileText'))):'')+
 section('经验库',queue?tag(queue+' 条修订待核对','amber'):'',state.lessons.length)+tabs(options,tab)+
 list(entries.map(l=>{
  const c=l.change;
  return line('lesson:'+l.id,c.rule,`第 ${c.edition} 版 · ${c.sources.length} 份依据 · 已用于 ${l.invalid?0:c.targets.length} 篇 · ${l.invalid||validation(l)}`,
   'Layers','purple',tag(l.invalid?'依据变动':c.pending?'待修订':labels[l.status],l.status==='APPROVED'&&!c.pending&&!l.invalid?'green':'amber'))
 }),tab?'此分类暂无经验。':'还没有跨论文经验。可先从下方的一篇稿件开始复盘。')+
 section('评审意见与修订',link('go:reviews','全部意见','ArrowRight'))+
 list(observations.map((o,i)=>line('topic:'+i,o.topic,
  `${o.ids.length} 条意见 · ${o.families} 项研究 · ${o.accepted} 项已确认分类`,'MessagesSquare','blue',
  tag(o.pending?o.pending+' 条待归类':o.families<2?'单篇观察':'跨篇对照',o.pending?'amber':'blue'))),'确认评审意见后，这里会按主题整理修订线索。')
}
function localRecap(){
 const docs=[...new Set(state.reviews.filter(r=>r.topic).map(r=>r.manuscript_id))];
 if(docs.length===1)return reportFor(docs[0]);
 dialog('选择一篇稿件',list(docs.map(k=>line('reportFor:'+k,paper(k).title,'查看历次评审与修改','History'))))
}
function reportFor(k){
 return recapNote(state.reviews.filter(r=>r.topic&&r.manuscript_id===k).map(r=>r.id))
}
function warningRows(warnings=[]){
 return warnings.map(w=>`<details class="paper-warning"><summary>${esc(w.message)}</summary>
  ${note((w.equation?'分支条件一':'图注摘录')+'\n'+w.caption)}${note((w.equation?'分支条件二':'正文摘录')+'\n'+w.mention)}<small>文本自动检查，请核对原稿和实现。</small></details>`).join('')
}
async function recapNote(ids,suggestion='',expected='',checks=[]){
 const report=await api('recap',{review_ids:ids}),rows=report.observations;
 if(expected&&report.digest!==expected)throw Error('复盘材料已变化，请重新核对');
 const versions=new Set(rows.map(r=>r.version)),topics=new Map();
 const checked=rows.filter(r=>!reviewById(r.id).stale&&reviewById(r.id).reply?.checked).length;
 const located=rows.filter(r=>['已定位','手动定位'].includes(r.anchor)).length;
 const revised=rows.filter(r=>r.next_version).length;
 const copies=rows.filter(r=>r.thread&&ids.includes(r.thread));
 const figures=rows.filter(r=>r.anchor_mode==='FIGURE_CAPTION'&&r.anchor==='已定位').length;
 const suggested=checks.map((c,i)=>`<details><summary>${i+1} · ${esc(c.rule)}</summary>${note(c.basis)}${formatFields(c)}
  ${check('keep',i,'随笔记保存这条自查建议',true)}</details>`).join('');
 const analyse=!suggestion&&cross()&&ids.length<=200?btn('study','提炼本稿自查项','Sparkles'):'';

 for(const row of rows){
  if(!topics.has(row.topic))topics.set(row.topic,[]);
  topics.get(row.topic).push(row)
 }
 const timeline=Array.from(topics,([topic,items])=>`<details><summary>${esc(topic)} · ${items.length} 条 · ${new Set(items.map(r=>r.version)).size} 个版本</summary>
  <div class="trace-list">${items.sort((a,b)=>a.version-b.version).map(r=>'<div>'+line('inlineTrace:'+r.id,reviewById(r.id).comment.slice(0,120),
  '稿件 v'+r.version+' · '+r.anchor+(r.thread?' · 可能沿用 v'+reviewById(r.thread)?.manuscript_version_no:'')+(r.next_version?' · 本节后续修订 v'+r.next_version:' · 本节无后续修订'),'History')+'<div id="excerpt-'+esc(r.id)+'"></div></div>').join('')}</div></details>`).join('');
 dialog(suggestion?'单篇修订复盘 · Codex 建议':'整篇复盘 · 本机整理',
  note(paper(report.paper).title+'\n'+rows.length+' 条意见，涉及 '+versions.size+' 个稿件版本。定位 '+(located-figures)+' 处正文和 '+figures+' 处图注，'+(rows.length-located)+' 条未定位到原句。\n'+
   revised+' 条意见所在章节有后续修改，'+checked+' 条回复已在当前稿复核。章节有改动不代表意见已解决。')+
  (copies.length?note('发现 '+new Set(copies.map(r=>r.thread)).size+' 组可能沿用的意见，保留每轮变化，避免重复计为新问题。'):'')+
  warningRows(report.warnings)+analyse+suggested+timeline+field('笔记标题','title','修订复盘 · v'+report.version)+
  field(suggestion?'核对并编辑建议':'我的复盘与下一步','text',suggestion,true)+
  note('笔记只保存在本机，关联所选意见，不计为跨论文经验。'),'保存单篇笔记',
  (d,f)=>save('saveRecap',{...d,review_ids:ids,digest:report.digest,checks:f.getAll('keep').map(n=>checks[Number(n)])}))
 const study=modal.querySelector('[data-a="study"]');
 if(study)study.dataset.ids=JSON.stringify(ids)
}
async function memo(id){
 const m=await api('openRecap',{id}),b=paper(m.paper),cards=m.checks||[];
 const inline=(k,n)=>reviewById(k)?'<div>'+line('inlineTrace:'+k,'#'+n+' · '+reviewById(k).comment.slice(0,130),
  'v'+reviewById(k).manuscript_version_no+(reviewById(k).page?' · 第 '+reviewById(k).page+' 页':'')+
  (m.interpretations?.[n-1]?' · 解读建议　'+m.interpretations[n-1]:''),'History')+'<div class="trace-body"></div></div>':'';
 const cardsHTML=cards.map((c,i)=>{
  const history=(m.judgements||[]).filter(v=>v.index===i).reverse(),last=history[0];
  const label=!last?'待核对':last.version===b?.current_version_no?last.judgement:'新版待复核';
  return `<details class="paper-check"><summary>${i+1} · ${esc(c.rule)} ${tag(label,label==='已核实'?'green':'amber')}</summary>
    ${note(c.basis)}<p class="prose"><b>适用时机　</b>${esc(c.scope)}<br><b>例外　</b>${esc(c.exception)}<br><b>验证　</b>${esc(c.test)}</p>
    <details><summary>查看 ${c.refs.length} 条依据</summary><div class="trace-list">${c.refs.map(n=>inline(m.review_ids[n-1],n)).join('')}</div></details>
    ${history.map(h=>note('v'+h.version+' · '+h.judgement+'\n'+h.note)).join('')}
    <div class="wrap">${b?btn('judgeCheck:'+id+':'+i,'登记核对结果')+btn('recheck:'+id+':'+i,'核查当前稿','Sparkles'):''}</div></details>`
 }).join('');
 dialog(m.title,(m.stale?note('原稿、意见或回复已更新。这份历史笔记保留保存时的内容。'):'')+note(m.text)+warningRows(m.warnings)+
  (cards.length?'<h4>本稿自查 · '+cards.length+' 项</h4><small>展开可看依据和验证方式。仅供本论文使用，不计为跨篇验证。</small>'+cardsHTML:'')+
  '<details><summary>查看所选意见 · '+m.count+' 条</summary><div class="trace-list">'+
  m.review_ids.map((k,i)=>inline(k,i+1)).join('')+'</div></details>')
}
async function checkDialog(id,index,send=false){
 const m=await api('openRecap',{id}),p=paper(m.paper),card=m.checks[index];
 const data={memo:id,index,paper:m.paper,version:p.current_version_no};
 if(send){
  const doc=await api('detail',{id:m.paper});
  return dialog('核查当前稿 · v'+data.version,note(card.rule)+select('选择发送的章节','key',doc.paper.sections.map(s=>[s.section_key,s.title]))+
   note('只使用这一项检查和所选章节，不附上原批注。'), '预览请求',d=>preview({...data,key:d.key,mode:'recheck',skill:p.skill,task:'按检查条件核对本节，指出有证据的变化与遗留问题。'}))
 }
 dialog('登记本稿核对 · v'+data.version,note(card.rule+'\n'+card.test)+
  select('人工判断','judgement',['仍有问题','已核实','不适用'].map(t=>[t,t]))+field('证据位置与判断依据','note','',true),
  '保存判断',async d=>{await save('judgeCheck',{...data,...d});return memo(id)})
}
function topics(){
 dialog('选择复盘主题',list(state.observations.map((o,i)=>line('topic:'+i,o.topic,
  o.ids.length+' 条意见 · '+o.families+' 项研究','Layers')),'暂无已确认意见'))
}
const classificationOptions=r=>[...(r.topic==='待归类'?[['待归类','请选择主题或填写新主题']]:[]),...topicOptions(),['','不参与自动总结']];
function topic(i){
 const o=state.observations[i], rows=o.ids.map(reviewById);
 dialog(o.topic+' · 复盘线索',note('同一研究的不同版本只计一次。自动建议的主题需要人工确认。勾选同一篇的意见可以单独复盘。')+
  '<div class="trace-list">'+rows.map(r=>`<div class="trace-item">
   ${check('ids',r.id,r.comment.slice(0,180))}
   <div class="spread"><small>${esc(paper(r.manuscript_id)?.title)} · v${r.manuscript_version_no} · ${r.accepted?'已归类':'待归类'}</small>${traceLink(r.id)}</div></div>`).join('')+'</div>'+
   '<div class="wrap">'+btn('recap','用 Codex 复盘','Sparkles','btn',cross()?'':'disabled')+
   (o.pending?btn('firstBatch','勾选前 20 条待归类')+btn('suggestTopics','建议分类','Sparkles','btn',cross()?'':'disabled'):'')+'</div>'+
   select('给勾选的意见指定主题','topic',classificationOptions(o),o.topic)+
   optional('也可以输入新的研究主题','custom'),'保存分类',(d,f)=>save('classify',{ids:f.getAll('ids'),topic:d.custom.trim()||d.topic}))
}
function traceBlock(s){
 return `<h4>评审意见 · v${s.version} ${s.page?' · 第 '+esc(s.page)+' 页':''}</h4>${note(s.comment)}
 ${s.quote?note('来源摘录\n'+s.quote):''}
 <div class="spread">${tag(s.anchor,['手动定位','已定位'].includes(s.anchor)?'green':'amber')}${link('snapshot:'+s.id+':'+s.version,'查看所标版本','FileText')}</div>
 ${s.aligned_quote?note('手动核对的引文\n'+s.aligned_quote):''}
 ${s.anchor!=='已定位'&&s.anchor!=='未找到所标注的稿件版本'?link('align:'+s.id,'手动定位原句','Pencil'):''}
 ${s.before?note(s.before):''}
 <div class="spread"><h4>${esc(s.comparison)}</h4>${s.next_version?link('snapshot:'+s.id+':'+(s.comparison_version||s.next_version),'查看 v'+(s.comparison_version||s.next_version),'FileText'):''}</div>
 ${s.after?note(s.after):''}
 ${s.reply?note('回复 v'+s.reply.version+' · '+(s.stale?'正文已变动':s.reply.checked?'本人已复核':'尚未复核')+'\n'+s.reply.text):note('尚未记录回复，不能判断是否解决。')}`
}
async function traceReview(key){
 const s=await api('trace',{id:key});
 dialog('修改依据 · '+s.title,traceBlock(s)+'<div class="wrap">'+btn('reply:'+key,'逐条回复')+link(openDoc(s.paper,s.key),'当前正文','ArrowRight')+'</div>')
}
function evidenceRows(c){
 return c.sources.map(s=>`<details><summary>${esc(s.title)} · ${esc(s.locator)} ${s.version?'v'+s.version:''}</summary>
 ${s.before?note('上版\n'+s.before):''}${note(s.text)}${(s.comments||[]).map(note).join('')}
 ${reviewById(s.id)?traceLink(s.id):''}</details>`).join('')
}
const historyRows=feedbacks=>feedbacks.map(f=>note((paper(f.paper)?.title||'稿件')+' v'+f.version+' · '+f.verdict+
 (f.independent?' · 提交时为新研究':' · 参与过归纳')+'\n'+[f.note,f.condition].filter(Boolean).join('\n'))).join('');
const refineButton=key=>btn('refine:'+key,'结合修订与反馈改进','Sparkles','btn',cross()?'':'disabled');
function lesson(key,suggestion=null){
 const l=lessonById(key),c=l.change,open=l.status==='DRAFT',active=l.status==='APPROVED',usable=active&&!l.invalid;
 const info=tag('第 '+c.edition+' 版','purple')+tag(c.revision_origin||c.origin)+tag(labels[l.status]);
 const prior=c.history.map(v=>`<details><summary>第 ${v.edition} 版 · ${esc(v.origin)} · ${v.feedback.length} 条验证记录</summary>
  ${formatFields(v)}${historyRows(v.feedback)}${usable&&!c.pending?btn('recoverRule:'+key+':'+v.edition,'以此版起草修订'):''}</details>`).join('');
 const controls=open?btn('reject:'+key,'不采用')+(l.invalid?'':refineButton(key)):
  active?btn('revoke:'+key,'撤回经验')+(usable&&!c.pending?btn('revise:'+key,'手动修订')+refineButton(key):''):'';
 dialog('核对跨论文经验',`<div class="wrap">${info}</div>`+
  (l.invalid?note('提醒已暂停 · '+l.invalid):'')+
  (suggestion?note('以下由 Codex 建议，请逐项核对。'):'')+
  (usable&&c.pending?primary('pending:'+key,'核对修订建议','ArrowRight'):'')+
  (active?`<div class="spread">${tag(validation(l),'blue')}${usable&&c.targets.length?btn('feedback:'+key,'记录反馈'):''}</div>`:'')+
  formatFields(suggestion||c,open&&!l.invalid)+'<h4>来源与原文</h4>'+evidenceRows(c)+
  (usable?'<h4>应用到指定稿件</h4>'+state.papers.map(p=>check('targets',p.id,p.title,c.targets.includes(p.id))).join(''):'')+
  historyRows(c.feedback)+prior+'<div class="wrap">'+controls+'</div>',
  open&&!l.invalid?'确认经验':usable?'保存应用范围':'',
  async(d,f)=>{await decisions(key,open?'approve':'apply',open?{fields:d}:{targets:f.getAll('targets')});if(open)lesson(key)})
}
function pendingRevision(key){
 const c=lessonById(key).change,p=c.pending;
 dialog('修订经验 · 第 '+(c.edition+1)+' 版',note(p.origin+'。确认后保留旧版和反馈，清空应用范围，并重新验证。')+
  '<details><summary>对照当前规则</summary>'+formatFields(c)+'</details>'+historyRows(c.feedback)+
  formatFields(p.fields,true)+'<div class="wrap">'+refineButton(key)+btn('discardRule:'+key,'放弃建议')+'</div>',
  '确认新版本',async d=>{await decisions(key,'accept',{proposal_id:p.id,fields:d});lesson(key)})
}
function feedback(key){
 const c=lessonById(key).change;
 const targets=page==='doc'&&c.targets.includes(id)?[id]:c.targets;
 dialog('记录验证结果',select('稿件','paper',targets.map(t=>[t,paper(t)?.title+' · v'+paper(t)?.current_version_no]),targets[0])+
  select('判断','verdict',['命中','误报','遗漏'].map(v=>[v,v]))+
  optional('验证依据与位置（仅作反馈记录）','note','',true)+
  optional('建议增加的例外或适用条件（不含原文）','condition')+
  note('误报或遗漏会暂停该稿件的提醒。开启自动进化时生成修订建议。同一研究只取最近一次独立验证。'),
  '提交反馈',async d=>{
   await decisions(key,'feedback',{...d,version:paper(d.paper).current_version_no});
   if(d.verdict!=='命中'&&lessonById(key).change.pending)notify('已暂停该稿提醒，修订建议待核对')
  })
}
async function evolutionAction(a,k,i,inlineTarget){
 const c=lessonById(k)?.change;
 switch(a){
 case 'trial':{
  if(draft)throw Error('请先处理当前修订预览');
  return preview({paper:id,key:detail.part.section_key,trial:k,version:detail.paper.current_version_no,
   edition:c.edition,skill:paper(id).skill,task:'这条提醒对当前章节是否适用？请给出原文依据和例外。'})
 }
 case 'scan':{const out=await api('scan');await refresh();notify('扫描完成，新增 '+out.added+' 条候选');return}
 case 'study':{
  const ids=JSON.parse(modal.querySelector('[data-a="study"]').dataset.ids);
  if(modal.querySelector('[name=text]').value.trim())throw Error('请先保存已填写的笔记，再单独提炼检查项');
  return preview({mode:'study',skill:'cross-paper-lessons',review_ids:ids,task:'提炼本稿下一版最值得核对的事项，区分实际证据、推断和建议。'})
 }
 case 'recheck':case 'judgeCheck':return checkDialog(k,Number(i),a==='recheck');
 case 'inlineTrace':{
  const target=inlineTarget||document.getElementById('excerpt-'+k);
  if(target.innerHTML){target.replaceChildren();return}
  const r=await api('trace',{id:k});
  target.innerHTML=note(r.comment)+note(r.before||r.quote||r.anchor)+
   note(r.comparison+(r.after?'\n'+r.after:''))+(r.reply?note('回复 v'+r.reply.version+'\n'+r.reply.text):'');
  return
 }
 case 'localRecap':return localRecap();
 case 'reportFor':return reportFor(k);
 case 'memo':return memo(k);
 case 'topics':return topics();
 case 'topic':return topic(k);
 case 'trace':return traceReview(k);
 case 'align':{
  const r=await api('trace',{id:k}),s=await api('snapshot',{id:r.paper,key:r.key,version:r.version});
  return dialog('手动定位 · 稿件 v'+r.version,note(r.comment)+note(s.content)+
   optional('从上方原版复制能唯一定位的引文，留空可清除手动定位','quote',r.aligned_quote,true)+
   note('保留文件中的原始引文。手动定位仅用于回看和复盘。'),'保存定位',async d=>{
    await save('align',{id:k,quote:d.quote});return traceReview(k)
   })
 }
 case 'snapshot':{
  const r=reviewById(k),s=await api('snapshot',{id:r.manuscript_id,key:r.section_key,version:i});
  return dialog(s.title+' · 稿件 v'+i,traceLink(k)+note(s.content))
 }
 case 'firstBatch':{
  let left=20;
  for(const box of modal.querySelectorAll('[name=ids]'))box.checked=!reviewById(box.value).accepted && left-- > 0;
  return
 }
 case 'suggestTopics':return preview({skill:'cross-paper-lessons',mode:'topics',
   task:'逐条判断主要问题，不确定的留空。',review_ids:new FormData($('#modal form')).getAll('ids')});
 case 'recap':{
  const ids=new FormData($('#modal form')).getAll('ids');
  if(!ids.length)throw Error('请先勾选一篇稿件中的意见');
  return preview({skill:'cross-paper-lessons',mode:'recap',task:'按版本复盘选中意见和实际修改，列出证据与仍需核对的事项。',review_ids:ids})
 }
 case 'refine':return preview({skill:'cross-paper-lessons',task:'以原始依据和反例修正现有自查项，区分适用条件和应当跳过的情形。',lesson:k});
 case 'pending':return pendingRevision(k);
 case 'discardRule':await decisions(k,'discard',{proposal_id:c.pending.id});return lesson(k);
 case 'recoverRule':await decisions(k,'restore',{restore:Number(i)});return pendingRevision(k);
 case 'revise':await decisions(k,'revise');return pendingRevision(k);
 default:throw Error('无法识别操作')
 }
}

function confirmTopics(keys,proposed){
 const rows=keys.map((key,i)=>`<div class="trace-item">
  ${check('approved',key,reviewById(key).comment)}
  ${optional('建议主题（可修改）','v'+i,proposed[i])}</div>`);
 dialog('逐项核对 Codex 建议',note('仅保存勾选项。尚无依据的意见请保持未勾选。')+rows.join(''),
 '确认勾选的主题',async(d,f)=>{
  const topics={};
  for(const key of f.getAll('approved')){
   const t=d['v'+keys.indexOf(key)].trim();
   if(!t)throw Error('请为勾选的意见填入主题');
   topics[key]=t
  }
  await save('classify',{topics})
 })
}
