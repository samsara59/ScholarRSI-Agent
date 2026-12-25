'use strict';
let state, detail, page='home', tab='', id='', answer='', draft=null, busy=false;
let compact=false, fly=false, show=false, folded=false;
const navs=[
 ['home','研究工作台','House'],['papers','项目与论文','FolderOpen'],['library','文献与选题','BookOpen'],
 ['experiments','实验记录','FlaskConical'],['reviews','审稿与回复','MessagesSquare'],
 ['lessons','跨论文经验','Layers'],['skills','技能库','Boxes']
];
const byID=(rows,key)=>rows.find(r=>r.id===key);
const paper=key=>byID(state.papers,key);
const project=key=>byID(state.projects,key);
const pending=r=>r.stale||(!r.reply?.checked&&r.status!=='RESOLVED');
const list=(rows,note)=>rows.length?`<div class="list">${rows.join('')}</div>`:empty(note);
const tone=doc=>({DISSERTATION:'blue',CONFERENCE_PAPER:'purple',JOURNAL_ARTICLE:'green'})[doc.document_type];
const openDoc=(mid,key='')=>'doc:'+mid+':'+encodeURIComponent(key);
const groupRow=g=>line('group:'+g.id,g.name,'关联 '+state.papers.filter(p=>p.groups.includes(g.id)).length+' 篇论文','Folder','amber',tag('项目','amber'));
const paperRow=p=>line(openDoc(p.id),p.title,[p.groups.map(g=>project(g)?.name).filter(Boolean).join('、')||'独立稿件',p.target_venue,'v'+p.current_version_no].filter(Boolean).join(' · '),
 p.kind==='博士论文'?'GraduationCap':'FileText',tone(p),tag(p.kind,tone(p)));
const cross=()=>state.skills.find(s=>s.name==='cross-paper-lessons')?.enabled;
const enabledSkills=()=>state.skills.filter(s=>s.enabled&&s.name!=='cross-paper-lessons');
const skillLabel=s=>({'conference-paper':'会议论文投稿','journal-paper':'期刊投稿与返修',
 'formula-led-writing':'用主公式组织论文','dissertation-synthesis':'博士论文统稿','idea-literature-mining':'文献调研与选题','cross-paper-lessons':'跨论文经验总结'})[s.name]||s.name;

async function api(action,args={}){
 const r=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json','X-Workspace':$('meta[name=workspace]').content},
  body:JSON.stringify({action,args})});
 if(!(r.headers.get('content-type')||'').includes('application/json'))throw Error('本地服务未响应，请重新打开工作台');
 const result=await r.json();
 if(!r.ok)throw Error(result.error||'加载失败');
 return result.result
}

function home(){
 const last=state.last, doc=paper(last?.[0])||state.papers[0], open=state.reviews.filter(pending);
 const tasks=[];
 const revise=state.lessons.filter(l=>!l.invalid&&l.change.pending).length;
 if(revise)tasks.push(line('go:lessons','复核 '+revise+' 条经验修订','查看误报或遗漏如何影响下一版提醒','Layers','purple',tag('待修订','amber')));
 const count=state.lessons.filter(l=>l.status==='DRAFT'&&!l.invalid).length;
 if(count)tasks.push(line('go:lessons','核对 '+count+' 条新经验','查看来源、例外与适用稿件','Layers','purple',tag('待确认','purple')));
 if(open.length)tasks.push(line('go:reviews',open.length+' 条意见需要处理',open[0].comment.slice(0,85),'MessagesSquare','blue',tag('待复核','amber')));
 const latest=state.papers.slice(0,4).map(paperRow);
 if(state.projects.length>1)latest.unshift(groupRow(state.projects.find(p=>p.id!==state.inbox)));
 return head('研究工作台','从上次停下的地方，继续推进你的课题。')+`
 <section class="hero">${terrain()}<div class="copy"><div class="path">${ic('History',15)} ${doc?'继续上次工作':'开始一项研究'}</div>
 <h2>${doc?esc(doc.title):'把第一篇论文放进工作台'}</h2>
 <p>${doc?doc.kind+' · 当前版本 v'+doc.current_version_no:'从已有材料开始，或先写下研究问题。'}</p>
 <div class="controls">${primary(doc?openDoc(doc.id,doc.id===last?.[0]?last[1]:''):'new',doc?'继续写作':'新建项目或论文','ArrowRight')}
 ${link('import','导入文献','Upload')}</div></div></section>`+
 section('待我处理',link('go:lessons','查看经验库','ArrowRight'),tasks.length)+list(tasks,'暂时没有待处理的意见。')+
 section('项目与论文',link('go:papers','查看全部','ArrowRight'))+list(latest,'新建稿件后可在这里继续写作。')
}
function collection(){
 const rows=[];
 if(!tab||tab==='项目')rows.push(...state.projects.filter(x=>x.id!==state.inbox).map(groupRow));
 rows.push(...state.papers.filter(p=>!tab||p.kind===tab).map(paperRow));
 return head('项目与论文','集中管理课题和稿件。论文可独立撰写，也可关联到多个项目。')+
 tabs([['','全部'],...['项目','博士论文','会议论文','期刊论文'].map(k=>[k,k])],tab)+list(rows,'当前分类为空，可用右上角的新建按钮添加。')
}
function groupPage(){
 const g=project(id);
 return link('go:papers','项目与论文','ArrowLeft')+head(esc(g.name),'研究项目',btn('projectEdit','编辑项目','Pencil'))+
 `<div class="strip"><h3>研究目标</h3>${esc(g.description||'尚未填写')}</div>`+
 section('关联论文',link('attach','管理关联','Link2'))+
 list(state.papers.filter(p=>p.groups.includes(id)).map(paperRow),'可关联已有稿件或在项目中新建。')+
 `<div class="mt">${btn('new','在项目中新建论文','Plus')}</div>`+
 section('实验方案',link('experiment','新增方案','FlaskConical'))+experimentRows(id)
}

const pathFields={gap:'引言 · 现有缺口',change:'方法 · 改动位置',proof:'理论 · 能证明什么',experiment:'实验 · 单独验证',evidence:'已有证据与缺口'};
function formulaPage(){
 const f=detail.formula;
 if(!f)return `<div class="strip"><h3>先找出创新改变了公式的哪一部分</h3>
 <p>写出最接近的基线，再逐项标出失效条件、公式变动、可证明的结论和检验方法。</p>
 ${primary('formulaEdit','填写主公式','Pencil')} ${btn('formulaDraft','从当前章节提炼','Sparkles')}</div>`;
 const p=f.plan;
 const missing=p.parts.reduce((n,v)=>n+Object.keys(pathFields).filter(k=>!v[k]).length,0);
 return `<section class="math-plan"><div class="spread"><h3>${esc(p.question)}</h3>${tag(f.version!==detail.paper.current_version_no?'原稿有更新':f.draft?'复盘建议 · 待核对':'已保存 · v'+f.version,f.draft?'amber':'blue')}</div>
 <div class="math-equation">${esc(p.formula)}</div><p class="prose">${esc(p.legend||'符号含义待补充')}</p>
 <p class="prose"><b>基线与对照　</b>${esc(p.baseline||'尚未指定基线')}</p>
 <div class="wrap">${btn('formulaEdit','编辑提纲','Pencil')}${primary('formulaAsk','核对当前章节','Sparkles')}</div></section>`+
 section('逐项核对',tag(missing?missing+' 处待填写':'需核对证明和实验','blue'))+
 p.parts.map((v,i)=>`<details class="math-step" ${i===0?'open':''}><summary>${i+1}　${esc(v.symbol)}</summary>${Object.entries(pathFields).map(([key,t])=>'<div><b>'+t+'</b><p class="prose">'+esc(v[key]||'待补充')+'</p></div>').join('')}</details>`).join('')
}

function docPage(){
 const p=paper(id), b=detail.paper, s=detail.part, thesis=p.kind==='博士论文', journal=p.kind==='期刊论文';
 const opts=thesis?[['','章节写作'],['outline','研究主线'],['defense','答辩准备']]:[['','稿件写作'],['submit','投稿检查']];
 opts.splice(1,0,['formula','主公式与创新']);
 opts.push(['reply',journal?'返修与回复':'审稿与回复']);
 const heading=head(esc(b.title),p.kind+' · '+(esc(b.target_venue)||'v'+b.current_version_no),btn('settings','稿件设置','SlidersHorizontal'))+tabs(opts,tab);
 if(tab==='formula')return heading+formulaPage();
 if(tab==='reply')return heading+section('评审意见',`<div class="wrap">${btn('review','记录意见','MessageSquarePlus')}${btn('importReviews','导入批注','Upload')}</div>`)+reviewRows(id);
 if(tab==='submit'){
  const todo=journal?['核对文章类型、期刊范围与作者指南','核对会议稿重叠内容、增量和复用许可','核对投稿信、伦理、数据与利益声明','按编辑决定逐项复核本轮修改和回复']:
   ['核对本届赛道、截稿时间、模板与页数','核对作者信息、匿名附件与外部链接','逐条核对主要主张、基线、消融与证据','核对补充材料、引用和回复限制'];
  return heading+`<div class="strip prose">${esc(p.profile.plan||'可在稿件设置中录入本轮投稿要求。')}</div>`+
   section('投稿前自查',tag('人工核对'))+`<div class="box">${todo.map((t,i)=>`<label class="check"><input type="checkbox" data-check="${i}" ${p.profile.checks?.includes(String(i))?'checked':''}>${t}</label>`).join('')}</div>`
 }
 if(tab==='outline')return heading+`<div class="block stack"><div class="spread"><h3>总问题与贡献</h3>${link('thesisPlan','编辑','Pencil')}</div>
 <p class="prose">${esc(p.profile.research_question||'记录论文总问题、个人贡献、局限与复用许可。')}</p>
 ${['contributions','reuse','gaps'].map(k=>p.profile[k]?`<p class="prose">${esc(({contributions:'贡献与分工',reuse:'复用许可',gaps:'未解问题'})[k])}　${esc(p.profile[k])}</p>`:'').join('')}
 ${btn('synthesis','跨章检查主线与证据','Sparkles')}</div>`+section('章节与成果',link('mapping','关联成果','Link2'))+
 list(b.sections.map(x=>line(openDoc(id,x.section_key),x.title,paper(p.profile.mapping?.[x.section_key])?.title||'独立撰写','BookOpen')),'暂无章节');
 if(tab==='defense')return heading+`<div class="box stack"><h2>答辩准备</h2><p>各章如何共同回答总问题？个人贡献、共用数据与证据边界是什么？</p>${primary('defend','基于本节拟答辩问题','Presentation')}</div>`;
 const back=state.papers.flatMap(other=>Object.entries(other.profile.mapping||{}).filter(([,v])=>v===id).map(([key])=>link(openDoc(other.id,key),esc(other.title),'Link2')));
 const mapped=paper(p.profile.mapping?.[s.section_key]);
 const text=draft?`<del>${esc(s.content)}</del>\n<ins>${esc(draft.text)}</ins>`:esc(s.content||'还没有正文。点击编辑，写下这一节的第一段。');
 return heading+`<div class="chips">${b.sections.map(x=>btn(openDoc(id,x.section_key),esc(x.title),'','chip '+(x.id===s.id?'on':''))).join('')}${btn('section','新增章节','Plus','chip')}</div>
 ${warningRows(detail.warnings)}
 ${state.recaps.filter(m=>m.paper===id&&m.card_count).slice(0,1).map(m=>link('memo:'+m.id,'本稿自查 · '+m.card_count+' 项','History')).join('')}
 ${detail.rules.map(r=>`<div class="note mt">自查 · ${esc(r.rule)} <details><summary>适用范围与例外</summary>${esc(r.scope)}<br>例外　${esc(r.exception)}</details> ${link('trial:'+r.id,'核查本节','FileSearch')} ${link('feedback:'+r.id,'反馈','MessageSquareText')}</div>`).join('')}
 <article class="article"><div class="spread"><div class="scope">${ic('FileText')} ${draft?'修订预览':'本节 v'+s.current_version_no}</div>
 <div class="controls">${ib('history','History','历史版本')}${ib('export','Download','导出 Markdown')}</div></div>
 <h2>${esc(s.title)}</h2><p class="prose" id="manuscript-text">${text}</p><hr><div class="spread">
 ${link('evidence','核对证据','BookOpenText')}
 <div class="controls">${draft?btn('cancel','取消')+btn('edit','再编辑')+primary('accept','采纳并保存','Check'):
 btn('review','记录意见','MessageSquarePlus')+primary('edit','编辑正文','Pencil')}</div></div></article>
 <div class="wrap mt">${link('history','修订记录 ('+detail.versions.length+')','History')}${link('rewrite','建议修订','Sparkles')}
 ${link('critique','段落评审','MessageSquareText')}${draft?'':link('selection','评审选中内容','FileSearch')}${mapped?link(openDoc(mapped.id),'来源 · '+esc(mapped.title),'Link2'):''}</div>
 ${back.length?`<div class="wrap mt">引用此稿的章节 ${back.join('')}</div>`:''}
 <div class="wrap mt">${link('go:papers','项目与论文','ArrowLeft')}${p.groups.map(k=>link('group:'+k,esc(project(k)?.name),'Folder')).join('')}</div>`
}
function reviewRows(mid){
 return list(state.reviews.filter(r=>!mid||r.manuscript_id===mid).map(r=>line('reply:'+r.id,r.comment.slice(0,140),
  [paper(r.manuscript_id)?.title,r.reviewer||r.source_type,r.round,r.topic,r.source_locator||r.section_key,'v'+r.manuscript_version_no].filter(Boolean).join(' · '),
  'MessageSquareText','blue',tag(r.status==='PENDING'?'待核实':r.stale?'正文已变动':pending(r)?'待处理':'已复核',pending(r)?'amber':'green'))),'尚无评审意见。打开稿件可记录意见。')
}
function experimentRows(pid){
 return list(state.plans.filter(p=>!pid||p.project_id===pid).map(p=>line('record:'+p.id,p.title,p.hypothesis,
  'FlaskConical','green',tag(p.records.length?'已记录 '+p.records.length+' 次':'仅有方案'))),'尚无方案。先写下假设和用于检验它的对照。')
}
function library(){
 return head('文献与选题','保留材料出处和独立的研究问题。',btn('import','导入文献','Upload'))+
 section('选题记录',link('idea','新增选题','Lightbulb'))+
 list(state.ideas.map(i=>line('readIdea:'+i.id,i.title,i.content.slice(0,80),'Lightbulb')),'暂无选题记录')+
 section('文献库','',state.sourceList.length)+list(state.sourceList.map(r=>line('source:'+r.id,r.title,
 [project(r.project_id)?.name,r.publication_year,r.doi].filter(Boolean).join(' · '),'BookOpen')),'可以导入 PDF、DOCX、Markdown 或纯文本。')
}
function skills(){
 return head('技能库','自动读取项目 skills 目录下的 SKILL.md 文件。',btn('refresh','重新扫描','RotateCcw'))+
 `<div class="strip">在 skills 下添加独立技能目录后重新扫描。可按需加入 CCFA-Skills 或 P-Accept 的具体技能。仅向 Codex 提供所选说明，配套脚本不自动运行。</div>`+
 section('本地技能','',state.skills.length)+`<div class="stack">${state.skills.map(s=>`<div class="block"><div class="spread">
 <h3>${esc(skillLabel(s))}</h3>${btn('skill:'+s.name,s.enabled?'已启用':'已停用',s.enabled?'CircleCheck':'Circle','chip '+(s.enabled?'on':''))}</div>
 <p>${esc(s.description)}</p>${link('inspect:'+s.name,'查看技能说明','FileText')}</div>`).join('')||empty('没有可识别的技能。')}</div>`
}
function assistant(){
 const opts=enabledSkills(), p=page==='doc'?paper(id):null;
 return `<div class="assistanthead"><strong>${ic('Sparkles',16)} 科研助手</strong>${tag(state.codex?'Codex CLI':'未找到 CLI',state.codex?'blue':'amber')}${ib('toggle','X','关闭侧栏')}</div>
 <div class="sidebody"><div class="scope">${ic('Link2',15)} ${p?esc(detail.part.title):'仅使用明确选择的材料'}</div>
 ${answer?`<p class="prose">${esc(answer)}</p>`:`<div class="as-title">${p?'检查这一节':'从一个具体问题开始'}</div>
 <p>${p?'核对论点与证据，查看修改建议，再决定是否采纳。':'选择需要的技能，写下任务。每次调用前都可以查看将发送的内容。'}</p>
 ${p?btn('critique','检查论证和实验依据','FileSearch','prompt')+btn('rewrite','提出本节修订稿','FilePenLine','prompt'):''}
 ${btn('go:lessons','总结多篇论文的经验','Layers','prompt')}${btn('go:experiments','整理实验记录','FlaskConical','prompt')}`}</div>
 <div class="chatfooter">${select('调用技能','activeSkill',[...(!opts.some(s=>s.name===(p?.skill||'idea-literature-mining'))?[['','请选择技能']]:[]),...opts.map(s=>[s.name,skillLabel(s)])],p?.skill||'idea-literature-mining')}
 <form class="composer mt" data-form="ask"><textarea name="task" required rows="3" placeholder="描述要完成的科研任务…"></textarea>
 <div class="spread"><small>${p?'本节正文与自查项':'只发送本次输入'}</small><button class="send" aria-label="预览请求">${ic('ArrowUp')}</button></div></form>
 <div class="meta mt8">发送前可预览 · 使用本机 Codex 登录</div></div>`
}
function draw(){
 const current=['group','doc'].includes(page)?'papers':page;
 const body={home,papers:collection,doc:docPage,group:groupPage,library,lessons,skills,
  reviews:()=>head('审稿与回复','每条回复关联当前稿件版本，正文更新后请重新核对。')+reviewRows(),
  experiments:()=>head('实验记录','区分设计方案、执行结果和需要补充的验证。',primary('experiment','新建方案','Plus'))+experimentRows()}[page]();
 $('#app').innerHTML=`<div class="shell${compact?' compact':''}${fly?' fly':''}"><button class="scrim" data-a="menu" aria-label="收起导航"></button>
 <nav class="rail" aria-label="主导航">${btn('go:home',mark+'<div>Scholar<span>RSI</span></div>','','brand')}
 ${navs.map(([k,t,i])=>(k==='papers'?'<div class="navcap">研究</div>':k==='lessons'?'<div class="navcap">经验与技能</div>':'')+btn('go:'+k,t,i,'nav'+(current===k?' on':''))).join('')}
 <div class="spacer"></div><div class="railfoot flex"><span class="user">研</span><div><h4>个人工作空间</h4><small>本机资料库</small></div></div></nav>
 <div class="stage"><header class="toolbar">${ib('menu','PanelLeft','切换导航')}<span class="divider"></span><span class="crumb">${navs.find(n=>n[0]===current)[1]}</span><span class="spacer"></span>
 ${btn('search','<span>搜索项目与资料</span><kbd>Ctrl K</kbd>','Search','search','aria-label="搜索"')}${primary('new','新建','Plus')}${ib('toggle','PanelRight','切换科研助手')}</header>
 <div class="work${folded?' focus':''}${show?' show':''}"><main><div class="content">${body}</div></main><aside class="side">${assistant()}</aside></div></div></div>`
}
