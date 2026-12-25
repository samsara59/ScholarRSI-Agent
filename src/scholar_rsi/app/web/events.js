'use strict';
const modal=$('#modal');
let timer, onForm, request;
function notify(text){
 const out=modal.open?$('#message'):$('#notice');
 out.textContent=text;out.classList.add('visible');
 if(modal.open)out.scrollIntoView({block:'nearest'});
 clearTimeout(timer);timer=setTimeout(()=>out.classList.remove('visible'),4500)
}
const check=(key,value,t,selected=false)=>`<label class="check"><input type="checkbox" name="${key}" value="${esc(value)}" ${selected?'checked':''}><span>${esc(t)}</span></label>`;
const note=t=>`<div class="note prose">${esc(t)}</div>`;
const groups=()=>state.projects.filter(p=>p.id!==state.inbox);
const groupChecks=ids=>groups().map(g=>check('groups',g.id,g.name,ids.includes(g.id))).join('');
const chooseProject=()=>select('存放项目','project',state.projects.map(g=>[g.id,g.name]),page==='group'?id:state.inbox);
const optional=(t,k,v='',long=false)=>field(t,k,v,long,false);
function dialog(title,body,label='',submit=null){
 onForm=submit;
 modal.innerHTML=`<div class="dialoginner"><div class="spread"><h2 id="dialog-title">${esc(title)}</h2>${ib('close','X','关闭')}</div>
 <form data-form="dialog" class="stack">${body}<div id="message" role="alert"></div>
 ${label?`<div class="controls"><span class="spacer"></span>${btn('close','取消')}<button class="btn primary">${esc(label)}</button></div>`:''}</form></div>`;
 if(!modal.open)modal.showModal();
 modal.scrollTop=0
}
async function refresh(key=detail?.part.section_key){
 state=await api('state');
 detail=page==='doc'?await api('detail',{id,key}):null;
 modal.close();draw()
}
async function go(where,target='',key='',sectionTab=''){
 if(draft&&!confirm('放弃尚未保存的修订建议？'))return;
 const next=where==='doc'?await api('detail',{id:target,key}):null;
 page=where;id=target;detail=next;tab=sectionTab;answer='';draft=null;fly=show=false;
 modal.close();draw()
}
async function save(action,data,key){
 const value=await api(action,data);
 await refresh(key);
 notify('已保存');return value
}
function create(){
 const types=Object.entries(state.kinds).map(([k,v])=>[k,v[0]]);
 const kind=page==='papers'&&tab==='项目'?'project':types.find(([,t])=>tab===t)?.[0]||'CONFERENCE_PAPER';
 dialog('新建项目或论文',select('类型','type',[['project','项目'],...types],kind)+field('名称','title')+
 `<div id="goal">${optional('研究目标','goal','',true)}</div><div id="fields" class="stack">
 ${optional('投稿目标或学位要求','venue')}${optional('首节标题','chapter','引言')}${optional('正文','text','',true)}
 ${groups().length?'<h4>关联项目（可留空）</h4>'+groupChecks(page==='group'?[id]:[]):''}</div>`,
 '创建',async(d,f)=>{
  const isProject=d.type==='project';
  const row=await api(isProject?'project':'new',{...d,groups:f.getAll('groups')});
  state=await api('state');await go(isProject?'group':'doc',row.id)
 });
 const type=$('[name=type]');
 type.onchange=()=>{$('#goal').hidden=type.value!=='project';$('#fields').hidden=type.value==='project'};
 type.onchange()
}
function formulaRow(v={}){
 return `<fieldset class="math-edit">${field('改动位置或符号','symbol',v.symbol)}
 ${Object.entries(pathFields).map(([k,t])=>optional(t,k,v[k],true)).join('')}${btn('removePart','移除此项')}</fieldset>`
}
function formulaEdit(proposal){
 const f=detail.formula,p=proposal||f?.plan||{parts:[{}]};
 dialog(proposal?'核对主公式提纲 · Codex 建议':'主公式与创新',field('研究问题','question',p.question,true)+field('主公式','formula',p.formula,true)+
  optional('符号与作用对象','legend',p.legend,true)+optional('比较基线与不变条件','baseline',p.baseline,true)+
  '<div class="stack" id="math-parts">'+p.parts.map(formulaRow).join('')+'</div>'+btn('addPart','增加一处改动','Plus'),
  '保存提纲',d=>{
   const parts=Array.from(modal.querySelectorAll('.math-edit'),el=>Object.fromEntries(Array.from(el.querySelectorAll('[name]'),w=>[w.name,w.value])));
   return save('formula',{id,version:detail.paper.current_version_no,rev:f?.rev,plan:{question:d.question,formula:d.formula,legend:d.legend,baseline:d.baseline,parts}})
  })
}
function settings(){
 const p=paper(id);
 dialog('稿件设置',optional('投稿目标或学位要求','venue',p.target_venue)+optional('投稿要求与时间安排','plan',p.profile.plan,true)+
 (p.profile.paper_family_id?note('已关联原始研究 · '+p.profile.paper_family_id):optional('同一研究的不同版本请填相同研究名','family',p.profile.family))+
 '<h4>关联项目</h4>'+groupChecks(p.groups),'保存',(d,f)=>save('profile',{...d,id,groups:f.getAll('groups')}))
}
function mapping(){
 const options=[['','独立撰写'],...state.papers.filter(p=>p.kind!=='博士论文').map(p=>[p.id,p.title])];
 const old=paper(id).profile.mapping||{};
 dialog('标记各章的成果来源',detail.paper.sections.map((s,i)=>select(esc(s.title),'m'+i,options,old[s.section_key])).join(''),
 '保存',d=>save('profile',{id,mapping:Object.fromEntries(detail.paper.sections.map((s,i)=>[s.section_key,d['m'+i]]).filter(([,v])=>v))}))
}
function review(){
 dialog('记录人工评审意见',select('问题类型','category',[['OTHER','其他（不参与自动总结）'],...state.categories.map(c=>[c,c])])+
 optional('评审人或来源','reviewer')+optional('轮次','round')+optional('引用本节原文','quote','',true)+field('评审意见','comment','',true),
 '确认记录',d=>save('review',{...d,id,key:detail.part.section_key,version:detail.paper.current_version_no}))
}
async function reply(key){
 const r=byID(state.reviews,key);
 if(r.status==='PENDING'&&['PDF','DOCX'].includes(r.source_type)){
  const b=(await api('detail',{id:r.manuscript_id})).paper;
  return dialog('核实导入批注',note([b.title,r.source_name,r.source_locator,r.reviewer].filter(Boolean).join(' · '))+
   note(r.comment)+(r.quote?note(r.quote):note('未提取到原句，请与原文件核对。'))+
   `<label>批注针对的稿件版本<input required type="number" min="1" max="${b.current_version_no}" name="version" value="${r.manuscript_version_no}"></label>`+
   select('对应章节','key',b.sections.map(s=>[s.section_key,s.title]),r.section_key)+
   select('核实结果','status',[['CONFIRMED','确认这条评审意见'],['REJECTED','忽略这条批注']])+
   note('确认后可继续回复。复盘主题需另行核对，忽略的批注保留原记录。'),
   '保存核实结果',async d=>{await save('verify',{...d,id:key});if(d.status==='CONFIRMED')return reply(key)})
 }
 dialog('逐条回复',note([r.reviewer||r.source_type,r.round,'v'+r.manuscript_version_no,r.comment].filter(Boolean).join(' · '))+(r.quote?note(r.quote):'')+'<div class="wrap">'+traceLink(key)+link(openDoc(r.manuscript_id,r.section_key),'打开正文','FileText')+'</div>'+
 (r.status==='CONFIRMED'||r.status==='RESOLVED'?btn('labelReview:'+key,'复盘主题 · '+(esc(r.topic)||'未归类')):'')+
 (r.reply?.history||[]).slice().reverse().map(v=>`<details><summary>${esc(v.round||'历史回复')} · v${v.version} · ${v.checked?'已复核':'待核对'}</summary>${note([v.decision,v.text].filter(Boolean).join('\n'))}</details>`).join('')+
 optional('当前回复轮次','round',r.reply?.round||r.round)+optional('编辑决定及剩余争议','decision',r.reply?.decision,true)+
 (r.stale?note('稿件已变动，需重新核对。'):'')+field('回复与修改位置','text',r.reply?.text,true)+
 check('checked','yes','我已在 v'+r.current_version_no+' 核对修改',r.reply?.checked&&!r.stale),
 '保存回复',d=>save('reply',{...d,id:key,version:r.current_version_no,checked:!!d.checked}))
}
function historyDialog(){
 dialog('章节历史 · 恢复会创建新版本',detail.versions.map((v,i)=>`<details><summary>v${v.version_no} · ${esc(v.change_reason)}</summary>
 <p class="prose">${esc(v.content)}</p>${v.version_no!==detail.part.current_version_no?btn('restore:'+i,'预览恢复'):''}</details>`).join('')||empty('还没有版本'))
}
function previewEdit(text,reason){
 draft={text,reason};tab='';modal.close();show=false;draw()
}
async function exportFile(){
 const url=URL.createObjectURL(new Blob([(await api('export',{id})).text],{type:'text/markdown;charset=utf-8'}));
 const a=document.createElement('a');a.href=url;a.download=paper(id).title+'.md';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000)
}
function importFile(annotations=false){
 const choices=annotations?note('从带批注的 PDF 或 Word 提取文字和定位信息，请自行保留原文件。仅导入有文字的批注。')+
  select('若未定位到章节，暂放在','key',detail.paper.sections.map(s=>[s.section_key,s.title]),detail.part.section_key)+
  note('暂按当前稿件 v'+detail.paper.current_version_no+' 导入。确认时可以逐条校正版本与章节。'):chooseProject();
 dialog(annotations?'导入评审批注':'导入文献',choices+
  `<label>文件（最大 28 MB）<input name="file" type="file" required accept="${annotations?'.pdf,.docx':'.txt,.pdf,.docx,.md'}"></label>`,
 annotations?'提取为待核实意见':'导入并解析',async({project,file,key})=>{
  if(file.size>28*1024**2)throw Error('请使用 28 MB 以内的文件');
  const data=await new Promise((ok,fail)=>{const r=new FileReader();r.onload=()=>ok(r.result.split(',')[1]);r.onerror=fail;r.readAsDataURL(file)});
  if(annotations){
   const out=await save('importReviews',{id,key,version:detail.paper.current_version_no,data,name:file.name});
   return notify('新增 '+out.imported_count+' 条待核实意见，跳过 '+out.duplicate_count+' 条重复批注')
  }
  const item=await save('import',{project,data,name:file.name});await source(item.id)
 })
}
async function source(key){
 const r=await api('source',{id:key});
 dialog(r.title,r.sections.map((s,i)=>`<details ${i?'':'open'}><summary>${esc(s.heading||'段落 '+(i+1))}</summary>
 <p class="prose">${esc(s.content)}</p>${page==='doc'?btn('cite:'+key+':'+i,'核对本节与此段证据'):''}</details>`).join('')||empty('没有可提取的正文，请检查原文件。'))
}
function experiment(idea){
 const form=idea?note('来源选题 · '+idea.title+'\n项目 · '+project(idea.project_id).name):chooseProject();
 dialog('新建实验方案',form+field('名称','title',idea?.title)+field('待检验的假设','hypothesis','',true)+
  optional('数据来源与划分单位','dataset','',true)+optional('实验流程、基线与对照','method','',true)+
  optional('评价指标，用逗号分隔','metrics')+optional('已有依据与待补材料','notes',idea?.content,true),
  '保存方案',async d=>{
   const plan=await save('experiment',idea?{...d,project:idea.project_id,idea_id:idea.id}:d);
   record(plan.id)
  })
}
function record(key){
 const p=byID(state.plans,key);
 dialog(p.title,(byID(state.ideas,p.idea_id)?link('readIdea:'+p.idea_id,'查看来源选题','Lightbulb'):'')+
  note('待检验的假设\n'+p.hypothesis)+(p.notes?note(p.notes):'')+'<h4>实验结果与证据</h4>'+
  (p.records.length?p.records.map(note).join(''):note('尚未记录结果。'))+
 btn('analyze:'+key,'请助手检查方案与结果')+field('本次实验结果与证据位置','text','',true),'追加记录',d=>save('record',{...d,id:key}))
}
function search(){
 dialog('搜索项目与资料',optional('标题或关键词','query')+'<div class="items" id="results"></div>');
 const input=$('[name=query]');
 input.oninput=()=>{
  const match=t=>t.toLowerCase().includes(input.value.toLowerCase());
  $('#results').innerHTML=list([...groups().filter(p=>match(p.name)).map(groupRow),...state.papers.filter(p=>match(p.title)).map(paperRow),
   ...state.sourceList.filter(s=>match(s.title)).map(s=>line('source:'+s.id,s.title,'文献','BookOpen')),
   ...state.lessons.filter(l=>match(l.change.rule)).map(l=>line('lesson:'+l.id,l.change.rule,'经验','Layers'))].slice(0,60),'没有找到匹配内容')
 };input.oninput();input.focus()
}

function summarize(){
 dialog('选择多篇材料',select('来源类型','kind',[['revision','我的论文与修改意见'],['reading','外部范文']])+'<div id="choices"></div>',
 '选取具体章节',async(d,f)=>{
  const kind=d.kind, keys=f.getAll('sources');
  if(keys.length<2)throw Error('请勾选至少两篇独立研究');
  const fields=[];
  for(const key of keys){
   const r=await api(kind==='reading'?'source':'detail',{id:key}), doc=r.paper||r;
   if(!doc.sections.length)throw Error(doc.title+' 没有章节');
   fields.push(select(esc(doc.title),'s'+fields.length,doc.sections.map((s,i)=>kind==='reading'?[s.id,s.heading||'段落 '+(i+1)]:[s.section_key,s.title])))
  }
  dialog('指定总结依据',fields.join('')+field('总结目标','task','提炼一个可复用且有例外条件的检查动作',true)+
   note('每节最多取前 4000 个字符。个人稿件会附上一版节选和近期评审意见。'),
   '预览请求',v=>preview({skill:'cross-paper-lessons',task:v.task,sources:keys.map((id,i)=>({id,kind,section:v['s'+i]}))}))
 });
 const pick=$('[name=kind]');
 pick.onchange=()=>{$('#choices').innerHTML=(pick.value==='reading'?state.sourceList:state.papers).map(r=>check('sources',r.id,r.title)).join('')||empty('尚无可选材料')};
 pick.onchange()
}
async function preview(payload){
 const data=await api('preview',payload);
 request={...payload,digest:data.digest,recapDigest:data.recapDigest};
 dialog('确认发送给 Codex',note('调用本机已登录的 Codex，使用账户额度。请核对下方内容，移除不宜发送的材料。')+
 `<details><summary>技能说明 · ${esc(payload.skill)}</summary><pre>${esc(data.system)}</pre></details><pre>${esc(data.prompt)}</pre>`,
 '确认调用',async()=>{
  $('#message').textContent='正在等待 Codex 回复…';$('#message').classList.add('visible');
  const result=await api('invoke',request);
  if(request.mode==='formulaDraft')return formulaEdit(result.plan);
  if(request.mode==='study')return recapNote(request.review_ids,result.text,request.recapDigest,result.checks);
  if(request.mode==='recheck')return dialog('本稿核查 · Codex 建议',note(result.text)+btn('memo:'+request.memo,'返回复盘笔记'));
  if(request.trial)return dialog('本节核查 · Codex 建议',note(result.text)+
   note('请核对证据后再登记。助手回复不会自动计为验证。')+primary('feedback:'+request.trial,'记录人工判断','MessageSquareText'));
  if(request.mode==='topics')return confirmTopics(request.review_ids,result.topics);
  if(request.lesson){
   const key=request.lesson,c=lessonById(key).change;
   if(lessonById(key).status==='DRAFT')return lesson(key,result.fields);
   await decisions(key,'revise',{fields:result.fields,origin:'Codex 建议',proposal_id:c.pending?.id});
   return pendingRevision(key)
  }
  if(request.mode==='recap')return recapNote(request.review_ids,result.text,request.recapDigest);
  if(request.sources){page='lessons';tab='';await refresh();lesson(result.candidate);return}
  if(request.mode==='rewrite'){previewEdit(result.text,'采纳 Codex 修订建议');return}
  answer=result.text;modal.close();folded=false;show=true;draw()
 })
}
function ask(task,mode='ask',evidence){
 const skill=$('[name=activeSkill]').value;
 if(!skill)throw Error('请先启用并选择一个技能');
 if(draft)throw Error('请先采纳或取消本节的修订预览');
 return preview({skill,mode,task,evidence,...(page==='doc'?{paper:id,key:detail.part.section_key}:{})})
}
async function act(action,element){
 const [a,k,i]=action.split(':');
 const part=detail?.part;
 switch(a){
 case 'close':return modal.close();
 case 'go':return go(k);
 case 'doc':return go('doc',k,decodeURIComponent(i||''));
 case 'group':return go('group',k);
 case 'tab':return go(page,id,part?.section_key,k);
 case 'menu':if(innerWidth<=840)fly=!fly;else compact=!compact;break;
 case 'toggle':if(innerWidth<=1090)show=!show;else folded=!folded;break;
 case 'new':if(draft)throw Error('请先采纳或取消本节的修订预览');return create();
 case 'search':return search();
 case 'formulaEdit':return formulaEdit();
 case 'addPart':$('#math-parts').insertAdjacentHTML('beforeend',formulaRow());return $('#math-parts').lastElementChild.querySelector('input').focus();
 case 'removePart':{
  if(modal.querySelectorAll('.math-edit').length<=1)throw Error('至少保留一处改动');
  element.closest('fieldset').remove();return
 }
 case 'formulaDraft':return preview({paper:id,key:part.section_key,mode:'formulaDraft',skill:'formula-led-writing',
  task:'给这篇论文提取研究问题、主公式，按实际改动拆分创新点并标出缺少的证据。'});
 case 'formulaAsk':return preview({paper:id,key:part.section_key,skill:'formula-led-writing',
  task:'从这一节和已有提纲定位主公式。逐项核对引言、方法、证明和实验，标出当前材料不能判断的部分，给出可写入论文的一段改稿及最小对照。'});
 case 'settings':return settings();
 case 'mapping':return mapping();
 case 'projectEdit':return dialog('编辑项目',field('名称','title',project(id).name)+optional('研究目标','goal',project(id).description,true),'保存',d=>save('project',{id,...d}));
 case 'attach':return dialog('管理关联论文',state.papers.map(x=>check('docs',x.id,x.title,x.groups.includes(id))).join('')||empty('请先建立论文。'),'保存',async(d,f)=>{
  const docs=f.getAll('docs');
  for(const x of state.papers)if(docs.includes(x.id)!==x.groups.includes(id))
   await api('profile',{id:x.id,groups:docs.includes(x.id)?[...x.groups,id]:x.groups.filter(g=>g!==id)});
  await refresh()
 });
 case 'section':return dialog('新增章节',field('章节名','title'),'添加',async d=>refresh((await api('addSection',{...d,id})).section_key));
 case 'edit':return dialog('编辑 · '+part.title,field('正文','content',draft?.text??part.content,true)+optional('修改原因','reason',draft?.reason||''),'预览修改',
  d=>previewEdit(d.content,d.reason||'手动修订'));
 case 'cancel':draft=null;break;
 case 'accept':await api('save',{id,key:part.section_key,version:part.current_version_no,content:draft.text,reason:draft.reason});draft=null;answer='';return refresh();
 case 'history':return historyDialog();
 case 'restore':return previewEdit(detail.versions[k].content,'恢复 v'+detail.versions[k].version_no);
 case 'export':return exportFile();
 case 'thesisPlan':{
  const v=paper(id).profile;
  return dialog('研究主线',optional('总研究问题','research_question',v.research_question,true)+
   optional('各章贡献与个人工作','contributions',v.contributions,true)+optional('共用样本、署名与复用许可','reuse',v.reuse,true)+
   optional('局限与未解决的问题','gaps',v.gaps,true),'保存主线',d=>save('profile',{id,...d}))
 }
 case 'synthesis':return preview({paper:id,key:part.section_key,skill:'dissertation-synthesis',outline:true,
   task:'基于研究主线与各章节选核查贡献、术语、证据、共用数据和复用许可，标明不能由节选判断的事项。'});
 case 'selection':{
  const selection=window.getSelection();
  if(!selection.rangeCount||!$('#manuscript-text').contains(selection.getRangeAt(0).commonAncestorContainer)||!selection.toString().trim())
    throw Error('请先在本节正文中选中一段文字');
  return preview({paper:id,key:part.section_key,skill:$('[name=activeSkill]').value,selection:selection.toString(),
   task:'评审选中的段落，检查主张、依据与表述边界。'})
 }
 case 'labelReview':{
  const r=reviewById(k);
  return dialog('核对复盘主题',note(r.comment)+select('问题类型','topic',classificationOptions(r),r.topic)+
    optional('或输入新主题','custom'),'保存分类',d=>save('classify',{ids:[k],topic:d.custom.trim()||d.topic}))
 }
 case 'review':return review();
 case 'reply':return reply(k);
 case 'importReviews':return importFile(true);
 case 'import':return importFile();
 case 'source':return source(k);
 case 'evidence':return dialog('选择文献核对本节',detail.links.map(l=>note(l.quote||l.title||l.source_id)).join('')+
  list(state.sourceList.map(r=>line('source:'+r.id,r.title,'选取具体段落','BookOpen')),'请先导入文献。')+btn('import','导入文献'));
 case 'cite':{
  const ref=await api('source',{id:k}),row=ref.sections[i];
  return ask('核对本节与文献原文的支持关系，指出证据不足的具体位置。','ask',{title:ref.title,paragraph:Number(i)+1,text:row.content})
 }
 case 'idea':return dialog('新增选题',chooseProject()+field('研究问题','title')+field('依据与验证方案','content','',true),'保存',d=>save('idea',d));
 case 'readIdea':{
  const v=byID(state.ideas,k);
  const linked=state.plans.filter(p=>p.idea_id===k).map(p=>line('record:'+p.id,p.title,'查看已有实验方案','FlaskConical'));
  return dialog(v.title,note(v.content)+linked.join('')+btn('experiment:'+k,'转为实验方案','FlaskConical'),
   '预览选题评估请求',()=>ask('评估这个选题，建议可证伪的实验。','ask',{title:v.title,text:v.content}))
 }
 case 'experiment':return experiment(byID(state.ideas,k));
 case 'record':return record(k);
 case 'analyze':{const {title,hypothesis,notes,records}=byID(state.plans,k);return ask('评审实验设计，区分已有结果和待验证假设。','ask',{title,hypothesis,notes,records})}
 case 'lesson':return lesson(k);
 case 'reject':case 'revoke':return decisions(k,a);
 case 'feedback':return feedback(k);
 case 'auto':return save('auto',{enabled:!state.auto});
 case 'summarize':return summarize();
 case 'refresh':return refresh();
 case 'inspect':return dialog(k,note(state.skills.find(s=>s.name===k).text));
 case 'skill':return save('skill',{name:k,enabled:!state.skills.find(s=>s.name===k).enabled});
 case 'rewrite':return ask('请修订当前章节，保留可核实的原意。','rewrite');
 case 'critique':return ask('评审当前章节的论证、贡献与实验依据，引用原句并给出修改建议。');
 case 'defend':return ask('模拟博士答辩，针对本节提出问题，指出所需证据与回答边界。');
 default:return evolutionAction(a,k,i,element?.nextElementSibling)
 }
 draw()
}
async function run(fn){
 if(busy)return;
 busy=true;document.body.classList.add('busy');
 try{await fn()}catch(err){notify(err.message)}finally{busy=false;document.body.classList.remove('busy')}
}
document.addEventListener('mousedown',e=>{if(e.target.closest('[data-a="selection"]'))e.preventDefault()});
document.addEventListener('click',e=>{const a=e.target.closest('[data-a]');if(a)run(()=>act(a.dataset.a,a))});
document.addEventListener('change',e=>{
 if(e.target.hasAttribute('data-check'))run(()=>save('profile',{id,checks:Array.from(document.querySelectorAll('[data-check]:checked'),n=>n.dataset.check)}))
});
document.addEventListener('submit',e=>{
 e.preventDefault();
 const f=new FormData(e.target), data=Object.fromEntries(f);
 run(()=>e.target.dataset.form==='ask'?ask(data.task):onForm?.(data,f))
});
document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&!modal.open&&!busy){e.preventDefault();search()}});
modal.addEventListener('cancel',e=>{if(busy)e.preventDefault()});
window.addEventListener('beforeunload',e=>{if(draft||busy||modal.open){e.preventDefault();e.returnValue=''}});
async function start(){
 try{await refresh()}
 catch(err){
  $('#app').innerHTML=`<section class="block"><h2>资料库加载失败</h2>${note(err.message)}${btn('refresh','重新加载','RotateCcw')}</section>`
 }
}
run(start)
