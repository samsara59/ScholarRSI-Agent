'use strict';
const isNew=id=>id!=='D'&&id.length>1;
function documentPage(){
 const id=st.id,phd=isThesis(id),p=find(id);
 let h=head(phd?'博士论文':esc(p.title),phd?esc(nameOf(id)):shortName(id)+'  ·  '+p.type+'  /  '+esc(p.venue),phd?btn('map','关联成果','Link2'):btn('venue','投稿设置','SlidersHorizontal'));
 h+=tabs(phd?[['outline','研究主线'],['write','章节写作'],['defend','答辩准备']]:[['write','稿件写作'],['submit','投稿检查'],['reply',isJournal(id)?'返修与回复':'审稿与回复']],st.tab);
 if(st.tab==='write')return h+writing();
 if(st.tab==='reply')return h+reviewBody(p);
 if(st.tab==='submit')return h+submission(p);
 if(phd&&id!=='D'){
  if(st.tab==='defend')return h+section('答辩自查')+checks(['每章是否回答总问题的一部分？','能否区分个人贡献与共同成果？','结论是否超出实验支持的范围？'],'defense-'+id);
  return h+section('研究主线',btn('chapter','新增章节','Plus'))+'<div class="list">'+rows(id).map((r,i)=>line(editAction(id,i),r[0],mapOf()[i]?'关联 '+nameOf(mapOf()[i]):'独立撰写','BookOpen')).join('')+'</div>';
 }
 if(st.tab==='defend')return h+defense();
 return h+`<div class="strip"><h3>总研究问题</h3>当类别构成和采集中心发生变化时，怎样判断模型的识别表现与置信度是否仍然可靠？</div>`+
 section('章节与研究贡献',link('map','编辑关联','Pencil'))+
 st.chapters.map((r,i)=>{
 const src=st.maps[i],diff=src&&src!==({2:'A',3:'B',4:'C'})[i];
 return `<div class="chap"><div class="circle">${i+1}</div><div class="block"><div class="spread"><h3>${esc(r[0])}</h3>${link(editAction('D',i),'打开章节','FilePenLine')}</div><p>${esc(r[1].split('。')[0])}。</p>
 <div class="wrap">${src?btn(editAction(src),shortName(src)+' · '+esc(find(src).title),'Link2','chip')+tag(diff?'重新核对来源':'核对复用范围','amber'):tag('独立撰写')}${i===3?link('task:1','待补外部验证','FlaskConical'):''}</div></div></div>`}).join('')
}
function defense(){
 return `<div class="strip">按研究贡献准备答辩。展开问题后，可回到对应章节检查论据。</div>`+section('模拟答辩')+
 [[0,'论文的三个研究如何回答同一个问题？','以评价结果的适用范围为主线。分别说明类别比例、采集中心、置信度改变时，哪些推断仍然成立。'],[3,'患者留出能说明新中心的表现吗？','患者留出控制了同一患者的重复出现。未见中心仍是待验证条件，需要额外的中心级留出实验。'],[5,'相较于已发表的小论文，博士论文新增了什么？','指出统一评价协议、跨任务比较及其证据。若尚未完成联合验证，将其明确列入研究局限。']].map(([n,q,a],i)=>`<details class="block mb"><summary>${i+1}. ${q}</summary><p>${a}</p>${link(editAction('D',n),'核对第 '+(n+1)+' 章','BookOpen')}</details>`).join('')+checks(['已核对个人贡献和共同作者分工','已依据本校文件核对格式、成果归属与复用许可','已将未完成的实验写入研究边界'],'defense')
}
function writing(){
 const r=docRow(),id=st.id,at=st.sec,orig=current(),diff=st.preview,done=historyOf().length;
 const sec=rows(id).map((v,j)=>btn(editAction(id,j),isThesis(id)?'第 '+(j+1)+' 章':esc(v[0]),'','chip '+(j===at?'on':''))).join('');
 const txt=diff?`<del>${esc(orig)}</del> <ins>${esc(r[3])}</ins>`:done?esc(orig):`<mark>${esc(orig)}</mark>`;
 const linkID=isThesis(id)?mapOf()[at]:'';
 const refsHere=isThesis(id)?[]:referencesTo(id);
 const rules=st.lessons.filter(l=>l.targets.includes(id));
 return `<div class="chips">${sec}</div>${rules.map(l=>`<div class="note mt">已加入自查 · ${esc(l.rule)} ${link('go:lessons','查看来源')}</div>`).join('')}
 <div class="article ${isThesis(id)?'':'en'}"><div class="spread">
 <div class="scope">${ic('FileText',15)} ${diff?'修订预览':'稿件 v'+(done+1)} · ${shortName(id)}</div>
 <div class="controls gap6">${ib('history','History','历史版本')}${ib('manual','Pencil','手动编辑段落')}${ib('export','Download','导出当前稿件')}</div></div>
 <h2>${isThesis(id)?'第 '+(at+1)+' 章　':''}${esc(r[0])}</h2>
 ${r[1]?`<p>${esc(r[1])}</p>`:''}<p>${txt}</p>
 <hr><div class="spread"><div class="wrap">${link('pane:proof','核对证据','BookOpenText')}${linkID?link(editAction(linkID),'关联论文 '+linkID,'Link2'):''}</div>
 ${diff?`<div class="controls">${btn('cancel','取消')}${primary('accept','采纳修改','Check')}</div>`:btn('pane:review','段落评审','MessageSquareText')}</div></div>
 <div class="spread mt">${link('history','查看修订记录 ('+done+')','History')}${link('manual','编辑段落','Pencil')}</div>
 ${refsHere.length?`<div class="wrap mt"><span class="meta">引用此稿的章节</span>${refsHere.join('')}</div>`:''}
 <div class="wrap mt">${link('go:papers','项目与论文','ArrowLeft')}${groupsFor(id).map(g=>link('project:'+g.id,esc(g.title),'Folder')).join('')}</div>`
}
const baseChecklist=['已对照本轮官方页面核对篇幅、模板及补充材料要求','已按目标要求检查身份信息、致谢、文件属性与链接','核心结论能追溯到原始实验、图表或文献','所有作者已核对贡献及相关稿件的重叠内容','参考文献、附录编号及最终导出的文件已人工核对'];
function checklist(p){
 return isJournal(p.id)?[
 '已核对期刊范围、文章类型、字数和图表要求',
 '如有相关会议稿，已标明重叠内容、新增贡献及复用许可',
 ...baseChecklist.slice(2),
 '已按指南核对投稿信、利益声明、伦理及数据可用性说明',
 '若为返修，已逐条对照编辑决定、回复信和本轮修改稿'
 ]:baseChecklist
}
function submission(p){
 const items=checklist(p),plan=st.plan[p.id],k='submit-'+p.id,count=items.filter((_,i)=>st.checks[k+'-'+i]).length;
 return `<div class="box"><div class="spread"><h2>${esc(p.venue)}</h2>${link('venue','编辑要求','Pencil')}</div>
 <p class="dim mt8">${plan?esc(plan):isJournal(p.id)?'待补充作者指南、文章类型、投稿材料及本轮返修要求。':'尚未录入本轮官方要求。年份、赛道、篇幅与匿名方式均待确认。'}</p>
 <div class="mt8">${tag(!plan?'要求待补充':count<items.length?'人工核对中':'清单已勾选','amber')}</div></div>
 ${section('投稿前自查',tag(count+' / '+items.length,'blue'))}<div class="box">${checks(items,k)}</div>
 <div class="note mt">勾选仅记录你的自查进度。不会提交稿件，也不会调用外部模型。</div>
 ${isJournal(p.id)?btn('tab:reply','核对本轮返修意见','MessagesSquare','btn mt'):`${section('评审工具')}<div class="list">${line('go:skills','P-Accept · 同领域对比','需提前核对参考集与模型提供方','FileSearch','purple',tag('未连接'))}</div>`}`
}
function reviews(){
 const p=find(st.tab)||st.papers[0];
 return head('审稿与回复','逐条核对问题、修改位置与待补证据。')+
 tabs(st.papers.filter(v=>!isThesis(v.id)).map(v=>[v.id,shortName(v.id)]),p.id)+reviewBody(p)
}
function reviewBody(p){
 const id=p.id,r=p.sections[0],a=st.replies[id],ok=st.resolved[id];
 if(isNew(id))return `<div class="box"><h2>${esc(p.title)}</h2><p class="mt8 dim">暂无评审记录，可在稿件写作页先做人工修订。</p>${link(editAction(id),'进入稿件')}</div>`;
 return `<div class="box"><div class="spread"><div class="scope">${ic('MessageSquareText')} ${esc(p.title)} · ${id==='A'?'导师批注':'模拟审稿'}</div>${tag(ok?'已复核':a?'回复草稿':'待处理',ok?'green':'amber')}</div>
 <h2 class="mt">${esc(r[4])}</h2><div class="note mt8">${esc(r[5])}</div>
 <p class="mt dim s13">对应段落 · ${esc(r[0])} · v${historyOf(id+'-0').length+1}</p><p class="prose en mt8">${esc(valueAt(id,0))}</p>
 <div class="wrap">${btn(editAction(id),'检查稿件','FilePenLine')}${btn('task:'+papers.findIndex(x=>x.id===id),'实验依据','FlaskConical')}</div></div>
 ${section('回复草稿',a?tag('关联 v'+a.v):'')}
 <div class="box">${a?`<p style="white-space:pre-wrap">${esc(a.text)}</p><p class="dim s13 mt8">修改依据 · ${esc(a.source)}</p>`:'<p class="dim">说明哪些地方已经改动，哪些验证仍在计划中。</p>'}
 ${a&&a.v!==historyOf(id+'-0').length+1?'<div class="note warm mt8">正文已变动。请重新核对回复和引用位置。</div>':''}
 <div class="controls mt">${primary('reply:'+id,a?'编辑回复':'撰写回复','Pencil')}
 ${a?btn('resolve:'+id,ok?'重新打开':'确认已核对','CheckCheck','btn',a.v!==historyOf(id+'-0').length+1?'disabled':''):''}</div></div>`
}
function library(){
 const f=st.tab||'refs';
 return head('文献与选题','让每个选题都能回到支持材料和反例。')+tabs([['refs','文献库'],['idea','选题论证']],f)+
 (f==='refs'?`<div class="list">${refs.map(([id,t,l,_,p],i)=>line('ref:'+i,t,id+'  ·  '+l,'BookOpen','blue',tag('论文 '+p))).join('')}</div><p class="meta mt">这些摘录用于演示定位过程，不可作为真实引用。</p>`:
 `<div class="box"><div class="scope">${ic('Lightbulb')} 候选选题 · 论文 B</div><h2 class="mt8">不同采集中心的类别构成会改变模型排名吗？</h2>
 ${section('支持理由')}<p>不同类别构成可能改变总体指标。分层比较可以检查这种差异。</p>${link('ref:0','查看 R01','Link2')}
 ${section('反例与替代解释')}<p>中心之间的设备差异也可能改变排名。需要同时控制类别比例与采集条件。</p>${link('ref:1','查看 R02','Link2')}
 <div class="note mt">目前只能形成候选问题。新颖性仍需查证，可先设计中心留出实验检验假设。</div>
 <div class="wrap mt">${primary('idea',st.idea?'查看验证计划':'确认进入实验设计','ArrowRight')}${st.idea?link('undoidea','撤回决定'):''}</div></div>`)
}
function experiments(){
 return head('实验记录','记录设计、已有结果和仍缺少的证据。',btn('newtask','新建方案','Plus'))+
 `<div class="stack">${st.tasks.map(([id,t,x,m,r],i)=>`<div class="box"><div class="spread"><h2>${esc(t)}</h2>${tag(shortName(id),'blue')}</div><p class="dim mt8 s13">${esc(x)}</p>
 <div class="note mt">${esc(r)}</div><div class="spread mt8">${link('task:'+i,'查看方案','ClipboardList')}${link('record:'+i,'更新记录','Pencil')}</div></div>`).join('')}</div>`
}
const exemplars=[
 ['X1','X','范文 X · 示例','结果 § 3','先定义比较条件，再给出结果，最后说明适用范围。','段落内明确划分条件。'],
 ['Y1','Y','范文 Y · 示例','讨论 § 5','先说明适用范围，再讨论可能的例外。','跨段说明研究边界。'],
 ['Z1','Z','范文 Z · 示例','方法 § 2','比较条件见协议图，正文不重复。','图表也可以承担限制说明。']
];
const pool=()=>st.reading?exemplars:versions;
const chosen=()=>pool().filter(v=>st.picked.includes(v[0]));
function proposalBlock(x,approved){
 const items=[...versions,...exemplars].filter(v=>x.refs.includes(v[0]));
 const k=st.lessons.indexOf(x);
 return `<div class="box mb"><div class="spread">${tag(x.reading?'范文归纳':'个人复盘',x.reading?'purple':'blue')}${tag(approved?'已确认 · 个人经验':'候选 · 待核对',approved?'green':'amber')}</div><h2 class="mt">${esc(x.rule)}</h2>
 <p class="dim s13 mt8">适用范围 · ${esc(x.scope)}</p><p class="dim s13 mt8">例外 · ${esc(x.limit)}</p>
 <div class="wrap mt">${items.map(v=>btn('evidence:'+v[0],v[2],'Quote','chip')).join('')}</div>
 <div class="note mt">${esc(x.test)}</div>
 ${approved&&x.targets.length?`<p class="s13 mt8">已应用到 ${x.targets.map(i=>link(editAction(i,i==='D'?3:0),shortName(i))).join('、')}</p>`:''}
 <div class="controls mt">${approved?primary('apply:'+k,'应用到稿件','ClipboardCheck')+link('unapprove:'+k,'撤回经验'):primary('approve','确认存入经验库','Check')+btn('amend','编辑规则','Pencil')+link('discard','放弃')}</div></div>`
}
function lessons(){
 const sel=chosen(),n=new Set(sel.map(v=>v[1])).size;
 const f=st.tab||'choose';
 const h=head('跨论文经验','对照原文和修订结果，筛选值得在下一篇复用的做法。')+tabs([['choose','新建复盘'],['saved','个人经验库 ('+st.lessons.length+')']],f);
 if(f==='saved')return h+(st.lessons.map(l=>proposalBlock(l,true)).join('')||empty('还没有确认过的经验。')+primary('tab:choose','开始复盘','Plus'));
 if(st.proposal)return h+proposalBlock(st.proposal,false)+link('discard','重新选择材料','ArrowLeft');
 return h+`<div class="chips">${btn('mode:own','我的论文与修订','Files','chip '+(!st.reading?'on':''))}${btn('mode:read','外部范文','BookOpen','chip '+(st.reading?'on':''))}</div>
 ${section('选择对照材料',tag(sel.length+' 份材料 · '+n+' 篇独立论文','blue'))}
 <div class="stack">${pool().map(([id,p,title,loc])=>`<label class="pick"><input type="checkbox" data-pick="${id}" ${st.picked.includes(id)?'checked':''}><span class="grow"><b>${title}</b><small class="subtitle">${loc}</small></span>${id==='A2'?tag('与 A 初稿同源'):''}${ib('evidence:'+id,'FileSearch','查看摘录')}</label>`).join('')}</div>
 <div class="note mt">${n<2?'至少选择两篇不同论文。同一论文的初稿与修订稿只计一次。':st.reading?'提炼组织论证的方法，保留不同写法。范文的做法不代表录用原因。':'同稿修订合并为一条证据链。候选经验需要你核对后才能用于其他稿件。'}</div>
 <div class="controls mt">${primary('synthesize','生成候选经验','Sparkles',n<2||st.off.includes(2)?'disabled':'')}${st.off.includes(2)?link('go:skills','请先启用跨论文经验总结'):''}</div>`
}
function skills(){
 return head('技能库','控制示例流程的技能入口，查看每项能力的使用范围。',btn('import','登记本地技能','Plus'))+
 `<div class="strip">当前仅演示技能选择与结果回写。登记文件只解析名称和描述，不执行代码或连接模型。</div>
 ${section('项目技能','',skillCatalog.length+st.skills.length)}
 <div class="stack">${[...skillCatalog,...st.skills].map(([name,key,d,path,i],n)=>{
 const off=st.off.includes(n);
 return `<div class="block"><div class="flex">${tile(i)}<div class="grow"><h4>${esc(name)}</h4><small>${esc(key)}</small></div>${btn('enable:'+n,off?'已停用':'已启用',off?'Circle':'CircleCheck','chip '+(off?'':'on'),`aria-pressed="${!off}"`)}</div><p>${esc(d)}</p>
 <div class="spread">${path?link('go:'+path,'查看工作区','ArrowUpRight'):tag('仅登记')}${path?`<a class="s13" href="../../skills/${key}/SKILL.md" target="_blank" rel="noopener">查看定义 ${ic('ExternalLink',13)}</a>`:link('remove:'+n,'移除登记')}</div></div>`}).join('')}</div>
 ${section('可选扩展')}
 <div class="list">${extSkills.map(([name,d,url])=>`<div class="item">${tile('PackageOpen','purple')}<div class="grow"><strong>${name}</strong><small class="subtitle">${d}</small></div>${tag('未连接')}<a href="${url}" target="_blank" rel="noopener" aria-label="查看 ${name} 仓库">${ic('ExternalLink')}</a></div>`).join('')}</div>`
}
